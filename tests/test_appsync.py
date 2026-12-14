"""The window's sync controller: whose turn it is and why (read side), and the
stages of a click (write side) (appsync)."""
import dataclasses
import datetime
import hashlib
import json
import os
import pathlib
import struct
import tempfile
import types
import unittest
from unittest import mock

from dualml import (advisor, appsync, autoswitch, backups, blockmap, config, fileio, menustate, monitor,
                    pair, predump, snapshots, syncchain, synctext, worldstate)
from dualml.sync import (SyncError, birthcheck, gate, giro, layout, overlay, proven, standings, steps,
                         transplant, verify)
from tests import golden, syncfake
from tests import test_fileio as fio
from tests import test_pair as pair_t
from tests import test_sync_aimoves as aimoves_t
from tests import test_sync_birth as birth_t
from tests import test_syncstep as sstep
from tests import test_sync_giro as giro_t
from tests import test_sync_loop as loop
from tests import test_sync_steps as stp
from tests.test_syncwrite import BASE, REGION_BASE, FakeBackups, FakeGame, RegionGame, tables_pair

D = datetime.date
KNOWN = {"base_date": None, "born_on": D(2026, 8, 1)}      # what the pair tells the turn rule (T12 review S1)
A, B = stp.A, stp.B
SHA_M, SHA_S, SHA_OLD = "a" * 64, "b" * 64, "0" * 64
CURRENT = {"master": SHA_M, "slave": SHA_S}
# both slot files after the user saved (M1: a write is verified only after its world was saved)
SAVED = {"master": "c" * 64, "slave": "d" * 64}


def saved(role, current=None):
    """`current` (default CURRENT) once `role`'s world was saved: its slot hash is SAVED's."""
    return dict(current or CURRENT, **{role: SAVED[role]})
TAKEN = datetime.datetime(2026, 12, 1, 10, 0)


def cfg():
    c = config.default_config(".")
    c = config.register(c, "master", A, "AS Roma")
    return config.register(c, "slave", B, "Frosinone")


def names():
    return synctext.Names("AS Roma", "Frosinone")


def loaded(role, date=D(2026, 8, 25)):
    return monitor.Status(monitor.LOADED, role, blockmap.Club(1, 1, 1, "x"), date, ())


NO_GAME = monitor.Status(monitor.NO_GAME)


class Died(BaseException):
    """DualML killed inside a call: not an Exception, nothing catches it."""


class FakeMonitor:
    def __init__(self, block=None, exc=None):
        self.block, self.exc, self.reads = block, exc, 0

    def read_loaded_block(self):
        self.reads += 1
        if self.exc is not None:
            raise self.exc
        return self.block


class FakeSnaps:
    """Photographs by role: (block, save_sha256); `regions`: role -> save_sha256 of
    the region's photograph."""
    def __init__(self, **photos):
        self.photos = photos
        self.infos, self.loads = [], []
        self.regions, self.region_infos = {}, []

    def _info(self, role):
        block, sha = self.photos[role]
        return snapshots.SnapshotInfo(role, D(2026, 8, 25), sha, TAKEN)

    def info(self, role):
        self.infos.append(role)
        return self._info(role) if role in self.photos else None

    def region_info(self, role):
        self.region_infos.append(role)
        if role not in self.regions:
            return None
        return snapshots.SnapshotInfo(role, D(2026, 8, 25), self.regions[role], TAKEN)

    def load(self, role):
        self.loads.append(role)
        return (self.photos[role][0], self._info(role)) if role in self.photos else None


class NoCopies:
    """A backup store that lists no copy (R79 (5): a restore is unknown only when the listing
    raises and no safety copy was made)."""
    def list(self):
        return []


class ControllerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.pair_path = os.path.join(self.dir, "coppia.json")

    def born(self, **fields):
        p = pair.Pair(a=A, b=B, born=True, born_on=D(2026, 8, 1), **fields)
        pair.save(p, self.pair_path)
        return p

    def make(self, mon=None, snaps=None):
        self.mon = mon or FakeMonitor()
        self.snaps = snaps if snaps is not None else FakeSnaps()
        return appsync.SyncController(
            cfg(), pair_path=self.pair_path, written=pair.WrittenStore(os.path.join(self.dir, "sync")),
            snaps=self.snaps, predumps=object(), backups=NoCopies(), mon=self.mon, game=object())

    def test_an_old_pair_file_gets_its_base_date_from_the_base_block(self):
        """T12 review S1: a file with a base and no date loads, and the date is filled from the base
        file when it can be read; with the base file gone the field stays empty."""
        block = bytearray(syncfake.blank_block())
        syncfake.set_date(block, D(2027, 6, 29))
        sha = pair.base_store(pair.WrittenStore(os.path.join(self.dir, "sync"))).save(bytes(block))
        self.born(base_sha256=sha, bases=((3, sha),))
        c = self.make()
        self.assertEqual(c.pair.base_date, D(2027, 6, 29))
        self.assertEqual(pair.load(self.pair_path).base_date, D(2027, 6, 29))
        self.born(base_sha256="e" * 64, bases=((3, "e" * 64),))
        self.assertIsNone(self.make().pair.base_date)
        self.born()
        self.assertIsNone(self.make().pair.base_date)

    def test_a_base_date_that_cannot_be_saved_is_no_unsaved_stop(self):
        """T12 re-check minor 1: the first start fills `base_date` quietly. A pair file that cannot be
        written for it alone leaves the date in memory and no «non salvata» stop."""
        block = bytearray(syncfake.blank_block())
        syncfake.set_date(block, D(2027, 6, 29))
        sha = pair.base_store(pair.WrittenStore(os.path.join(self.dir, "sync"))).save(bytes(block))
        self.born(base_sha256=sha, bases=((3, sha),))
        real = pair.save

        def save(p, path):                       # only the write that carries the date fails
            if p.base_date is not None:
                raise OSError("locked")
            return real(p, path)
        with mock.patch.object(pair, "save", save):
            c = self.make()
        self.assertEqual((c.unsaved, c.pair.base_date), ("", D(2027, 6, 29)))
        self.assertIsNone(pair.load(self.pair_path).base_date)              # not on disk yet

    def test_view_records_timings(self):
        self.born()
        c = self.make(FakeMonitor(bytes(syncfake.blank_block())), FakeSnaps(slave=(b"s", SHA_S)))
        ticks = iter(i * 0.5 for i in range(1, 100))
        c.clock = lambda: next(ticks)
        none = {"poll": [], "refresh": [], "photo": []}       # the window records these (I-1)
        self.assertEqual(c.timings, dict(none, read=[], key=[], compute=[]))
        with mock.patch.object(appsync.SyncController, "_compute", return_value="out"):
            self.assertEqual(c.view(loaded("master"), CURRENT), "out")
            self.assertEqual(c.timings, dict(none, read=[0.5], key=[0.5], compute=[0.5]))
            c.view(loaded("master"), CURRENT)               # cached: read + key again, no compute
        self.assertEqual(c.timings, dict(none, read=[0.5, 0.5], key=[0.5, 0.5], compute=[0.5]))
        self.assertEqual(self.mon.reads, 2)                 # timing adds no read

    def test_timings_keep_the_last_200(self):
        c = self.make()
        for what in ("read", "key", "compute", "poll", "refresh", "photo"):
            with self.subTest(what=what):
                for i in range(250):
                    c.record_time(what, float(i))
                self.assertEqual(c.timings[what], [float(i) for i in range(50, 250)])
        self.assertEqual(sorted(c.timings), ["compute", "key", "photo", "poll", "read", "refresh"])

    def test_not_born_gives_none(self):
        c = self.make()
        self.assertIsNone(c.view(loaded("master"), CURRENT))
        pair.save(pair.Pair(a=A, b=B, birth_stage="slave_done"), self.pair_path)
        c = self.make()
        self.assertIsNone(c.view(loaded("master"), CURRENT))
        self.assertIsNone(c.view(NO_GAME, CURRENT))
        self.assertEqual((self.mon.reads, self.snaps.infos, self.snaps.loads), (0, [], []))

    def test_not_born_has_a_view_key(self):
        # stage 25 F-3 (R90 (a)): a refused birth (`not_day_zero`) keeps «Fai nascere la coppia»
        # off while the view's key is the same; a pair not born had no key (None), so the
        # window let the button back at the next refresh. The key follows the loaded world, its
        # date and the two slot files; nothing is read for it
        c = self.make()
        self.assertIsNone(c.view(loaded("master"), CURRENT))
        k1 = c.view_key()
        self.assertIsNotNone(k1)
        c.view(loaded("master"), dict(CURRENT))
        self.assertEqual(c.view_key(), k1)
        for status, current in ((loaded("master", D(2026, 8, 26)), CURRENT),
                                (loaded("slave"), CURRENT),
                                (NO_GAME, CURRENT),
                                (loaded("master"), dict(CURRENT, slave=SHA_OLD))):
            with self.subTest(status=status.state, role=status.role, current=current["slave"][:1]):
                c.view(loaded("master"), CURRENT)
                self.assertIsNone(c.view(status, current))
                self.assertNotEqual(c.view_key(), k1)
        self.assertEqual((self.mon.reads, self.snaps.infos, self.snaps.loads), (0, [], []))

    def test_photo_current_tells_a_photograph_of_the_file_in_the_slot(self):
        # stage 25 F-1: the birth chain loads a slot the window never saw saved, when its
        # photograph belongs to the file in the slot now; info only, no block unpacked
        c = self.make(snaps=FakeSnaps(slave=(b"s", SHA_S)))
        self.assertTrue(c.photo_current("slave", SHA_S))
        self.assertFalse(c.photo_current("slave", SHA_OLD))
        self.assertFalse(c.photo_current("slave", None))
        self.assertFalse(c.photo_current("master", SHA_M))          # no photograph
        self.assertEqual(self.snaps.loads, [])

    # -- Review Focus 3: the photograph of the other world ------------------
    def no_snapshot(self, role):
        w = cfg().master if role == "master" else cfg().slave
        return synctext.blocked("no_snapshot", names(), (w.club_name, w.slot))

    def test_missing_photograph_blocks_with_no_snapshot_text(self):
        self.born()
        with mock.patch.object(giro, "next_move") as move, \
                mock.patch.object(steps, "master_step") as m_step, \
                mock.patch.object(steps, "slave_step") as s_step:
            c = self.make(FakeMonitor(bytes(syncfake.blank_block())))
            view = c.view(loaded("master"), CURRENT)
            self.assertEqual(view.blocked, self.no_snapshot("slave"))
            self.assertEqual(view.blocked, "Non ho la fotografia aggiornata di Frosinone: con la "
                                           "finestra di DualML aperta, carica lo slot %d e salvalo "
                                           "nello stesso slot." % cfg().slave.slot)
            # no world loaded: both photographs are needed, the master's first
            c = self.make(snaps=FakeSnaps(slave=(b"s", SHA_S)))
            self.assertEqual(c.view(NO_GAME, CURRENT).blocked, self.no_snapshot("master"))
            c = self.make(snaps=FakeSnaps(master=(b"m", SHA_M)))
            self.assertEqual(c.view(NO_GAME, CURRENT).blocked, self.no_snapshot("slave"))
            # a slot file not hashed (yet): no photograph matches it
            c = self.make(snaps=FakeSnaps(master=(b"m", SHA_M), slave=(b"s", SHA_S)))
            self.assertEqual(c.view(NO_GAME, {"master": SHA_M, "slave": None}).blocked,
                             self.no_snapshot("slave"))
        # no turn from dates, no recipe
        move.assert_not_called(); m_step.assert_not_called(); s_step.assert_not_called()
        # and the window shows the request, not a date-rule advice
        a = advisor.advise(cfg(), worldstate.State(), CURRENT, NO_GAME, True, sync=view)
        self.assertEqual(a, advisor.Advice(advisor.BLOCKED, self.no_snapshot("slave")))

    def test_photograph_of_an_older_save_blocks(self):
        self.born()
        with mock.patch.object(giro, "next_move") as move, \
                mock.patch.object(steps, "slave_step") as s_step:
            snaps = FakeSnaps(master=(b"m", SHA_OLD))         # saved since, with DualML closed
            c = self.make(FakeMonitor(bytes(syncfake.blank_block())), snaps)
            self.assertEqual(c.view(loaded("slave"), CURRENT).blocked, self.no_snapshot("master"))
            self.assertEqual(snaps.loads, [])                 # the stale block is not even unpacked
            snaps = FakeSnaps(master=(b"m", SHA_M), slave=(b"s", SHA_OLD))
            c = self.make(snaps=snaps)
            self.assertEqual(c.view(NO_GAME, CURRENT).blocked, self.no_snapshot("slave"))
        move.assert_not_called(); s_step.assert_not_called()

    # -- the turn and the step ----------------------------------------------
    def test_view_for_the_master_with_a_result_to_return_needs_a_step(self):
        self.born()
        master, slave = stp.dated(D(2026, 8, 1), D(2026, 8, 25))
        loop.play(slave, stp.B_MATCH, 2, 1, entry=0x33)     # B's result, not in the master yet
        master, slave = bytes(master), bytes(slave)
        c = self.make(FakeMonitor(master), FakeSnaps(slave=(slave, SHA_S)))
        view = c.view(loaded("master", D(2026, 8, 1)), CURRENT)
        move = giro.next_move(master, slave, A, B, None)
        self.assertEqual(view, advisor.SyncView(world="master", text=synctext.reason(move, names()),
                                                step_needed=True))
        self.assertIsNotNone(steps.master_step(master, slave, A, B).block)
        a = advisor.advise(cfg(), worldstate.State(), CURRENT,
                           loaded("master", D(2026, 8, 1)), True, sync=view)
        self.assertEqual(a, advisor.Advice(advisor.SYNC, synctext.SYNC_NEEDED, "master"))

    def scripted(self, move, step=None):
        """giro and the steps replaced: (patches, Move, Step)."""
        step = step or steps.Step("none", None, gate.verdict([]))
        return (mock.patch.object(giro, "next_move", return_value=move),
                mock.patch.object(steps, "master_step", return_value=step),
                mock.patch.object(steps, "slave_step", return_value=step))

    def test_a_reason_that_asks_for_the_press_is_shown_whole_in_the_window(self):
        # stage 24 D-c: with the loaded master's step writing, the window shows the reasons that
        # ask for the press themselves (161, 169, 167, the deals') as `stato` does; the decision
        # is the move's reason, not its words: the clash-day text (170) says «lì premi» for after
        # the match, so with a step to write it gives way to SYNC_NEEDED (review of d3da28f)
        self.born()
        writes = steps.Step("return_b", bytes(syncfake.blank_block()), gate.verdict([]))
        day, after = D(2027, 2, 1), D(2027, 2, 4)
        cases = [("ai_moves_undo", (3,), None, True), ("return_before_clash", (), None, True),
                 ("clash_jump", (day, after), None, True), ("deal_to_write", (1,), None, True),
                 ("deal_to_slave", (1,), None, True), ("clash", (), after, False),
                 ("master_catches_up", (), None, False)]
        for reason, data, stop, asked in cases:
            with self.subTest(reason=reason):
                move = giro.Move("master", reason, False, day, stop, "", data)
                p_move, p_master, p_slave = self.scripted(move, writes)
                with p_move, p_master, p_slave:
                    c = self.make(FakeMonitor(bytes(syncfake.blank_block())),
                                  FakeSnaps(slave=(bytes(syncfake.blank_block()), SHA_S)))
                    view = c.view(loaded("master"), CURRENT)
                self.assertTrue(view.step_needed)
                self.assertEqual(view.press_asked, asked)
                a = advisor.advise(cfg(), worldstate.State(), CURRENT, loaded("master"), True,
                                   sync=view)
                self.assertEqual(a.kind, advisor.SYNC)
                self.assertEqual(a.text, view.text if asked else synctext.SYNC_NEEDED)
        self.assertIn("premi «Esegui passaggio»", synctext.reason(
            giro.Move("master", "clash", True, day, after), names()))

    def test_step_stop_is_shown_as_blocked_with_its_first_stop(self):
        self.born()
        first = gate.Finding("b_not_returned", gate.STOP)
        stop = steps.Step("loop_slave", None, gate.verdict(
            [gate.Finding("jump", gate.ASK, (3, D(2026, 8, 2), D(2026, 8, 5))), first,
             gate.Finding("outside_overlay", gate.STOP, (4,))]))
        p_move, p_master, p_slave = self.scripted(giro.Move("slave", "boundary", True, None, None),
                                                  stop)
        with p_move, p_master, p_slave:
            c = self.make(FakeMonitor(bytes(syncfake.blank_block())),
                          FakeSnaps(master=(bytes(syncfake.blank_block()), SHA_M)))
            view = c.view(loaded("slave"), CURRENT)
        self.assertEqual(view.blocked, synctext.finding(first, names()))

    def test_a_stale_digest_alone_is_no_stop_in_the_view(self):
        # ruling F1: the slave's step stopped only by b_not_returned: no transplant now
        self.born()
        move = giro.Move("slave", "b_match_first", True, D(2026, 8, 30), None)
        stale = steps.Step("loop_slave", None, gate.verdict(
            [gate.Finding("jump", gate.ASK, (3, D(2026, 8, 2), D(2026, 8, 5))),
             gate.Finding("b_not_returned", gate.STOP)]))
        p_move, p_master, p_slave = self.scripted(move, stale)
        with p_move, p_master, p_slave:
            c = self.make(FakeMonitor(bytes(syncfake.blank_block())),
                          FakeSnaps(master=(bytes(syncfake.blank_block()), SHA_M)))
            view = c.view(loaded("slave"), CURRENT)
        self.assertEqual(view, advisor.SyncView(world="slave", text=synctext.reason(move, names())))
        a = advisor.advise(cfg(), worldstate.State(), CURRENT, loaded("slave"), True, sync=view)
        self.assertNotEqual(a.kind, advisor.BLOCKED)

    def test_a_blocked_move_is_shown_as_blocked(self):
        self.born()
        p_move, p_master, p_slave = self.scripted(
            giro.Move("master", "", False, None, None, "master_played_b", (3684,)))
        with p_move, p_master as m_step, p_slave:
            c = self.make(FakeMonitor(bytes(syncfake.blank_block())),
                          FakeSnaps(slave=(bytes(syncfake.blank_block()), SHA_S)))
            view = c.view(loaded("master"), CURRENT)
        self.assertEqual(view.blocked, synctext.blocked("master_played_b", names(), (3684,)))
        m_step.assert_not_called()

    def test_leaving_the_slave_runs_no_slave_step(self):
        # the slave's step is the one of a world that stays (Task 12 preflight)
        self.born()
        p_move, p_master, p_slave = self.scripted(
            giro.Move("master", "master_catches_up", True, None, None))
        with p_move, p_master as m_step, p_slave as s_step:
            c = self.make(FakeMonitor(bytes(syncfake.blank_block())),
                          FakeSnaps(master=(bytes(syncfake.blank_block()), SHA_M)))
            view = c.view(loaded("slave"), CURRENT)
        s_step.assert_not_called(); m_step.assert_not_called()
        self.assertEqual((view.world, view.step_needed, view.blocked), ("master", False, ""))
        self.assertEqual(view.text, "Tocca alla master: avanza con AS Roma.")

    def test_view_is_cached_until_something_changes(self):
        self.born()
        live, photo = bytes(syncfake.blank_block()), bytes(syncfake.blank_block())
        p_move, p_master, p_slave = self.scripted(
            giro.Move("master", "master_catches_up", True, None, None))
        with p_move as move, p_master as m_step, p_slave:
            c = self.make(FakeMonitor(live), FakeSnaps(master=(photo, SHA_OLD), slave=(photo, SHA_S)))
            first = c.view(loaded("master"), CURRENT)
            self.assertEqual(c.view(loaded("master"), dict(CURRENT)), first)
            # the live block is read for its fingerprint; no photograph, no giro, no step
            self.assertEqual((self.mon.reads, self.snaps.infos, self.snaps.loads), (2, ["slave"], ["slave"]))
            self.assertEqual((move.call_count, m_step.call_count), (1, 1))
            c.view(loaded("master", D(2026, 8, 26)), CURRENT)               # the date moved
            self.assertEqual((len(self.snaps.loads), move.call_count), (2, 2))
            c.view(loaded("master", D(2026, 8, 26)), {"master": SHA_OLD, "slave": SHA_S})   # a save
            self.assertEqual((len(self.snaps.loads), move.call_count), (3, 3))
            c.view(loaded("slave", D(2026, 8, 26)), {"master": SHA_OLD, "slave": SHA_S})    # a load
            self.assertEqual((len(self.snaps.loads), move.call_count), (4, 4))
            c.pair = pair.Pair(a=A, b=B, born=True, b_digest="d")            # the pair changed
            c.view(loaded("slave", D(2026, 8, 26)), {"master": SHA_OLD, "slave": SHA_S})
            self.assertEqual((len(self.snaps.loads), move.call_count), (5, 5))
            c.view(loaded("slave", D(2026, 8, 26)), {"master": SHA_OLD, "slave": SHA_S})
            self.assertEqual((len(self.snaps.loads), move.call_count, self.mon.reads), (5, 5, 7))
            # no world loaded: nothing to read, nothing recomputed
            c.view(NO_GAME, {"master": SHA_OLD, "slave": SHA_S})
            c.view(NO_GAME, {"master": SHA_OLD, "slave": SHA_S})
            self.assertEqual((self.snaps.loads[5:], move.call_count, self.mon.reads),
                             (["master", "slave"], 6, 7))

    def test_a_match_played_today_refreshes_the_view(self):
        # same role, date, slot hashes and pair: only the loaded world's matches changed
        master, slave = giro_t.at(D(2026, 9, 11), D(2026, 9, 11), {giro_t.B_LEAGUE[3]: D(2026, 9, 11)})
        self.born(b_digest=overlay.club_digest(bytes(slave), B))
        c = self.make(FakeMonitor(bytes(slave)), FakeSnaps(master=(bytes(master), SHA_M)))
        status = loaded("slave", D(2026, 9, 11))
        before = c.view(status, CURRENT)
        self.assertEqual((before.world, before.blocked), ("slave", ""))
        self.assertEqual(before.text, "Frosinone gioca il 11/09/2026: prima la slave.")
        loop.play(slave, giro_t.B_LEAGUE[3], 1, 0)               # B's match played in the slave
        self.mon.block = bytes(slave)
        after = c.view(status, CURRENT)
        move = giro.next_move(bytes(master), bytes(slave), A, B, c.pair.b_digest)
        self.assertEqual(after, advisor.SyncView(world="master", text=synctext.reason(move, names())))
        self.assertTrue(after.text.startswith("Non avanzare con AS Roma"))
        self.assertEqual((self.mon.reads, len(self.snaps.loads)), (2, 2))

    def test_snapshot_store_error_is_not_cached(self):
        self.born()
        p_move, p_master, p_slave = self.scripted(
            giro.Move("master", "master_catches_up", True, None, None))
        with p_move, p_master, p_slave:
            snaps = FakeSnaps(slave=(bytes(syncfake.blank_block()), SHA_S))
            c = self.make(FakeMonitor(bytes(syncfake.blank_block())), snaps)
            with mock.patch.object(snaps, "load", side_effect=OSError("disco occupato")):
                view = c.view(loaded("master"), CURRENT)
            self.assertEqual(view.blocked, synctext.blocked("unreadable", names(), ("disco occupato",)))
            with mock.patch.object(snaps, "info", side_effect=OSError("disco occupato")):
                self.assertEqual(c.view(loaded("master"), CURRENT), view)
            view = c.view(loaded("master"), CURRENT)
        self.assertEqual((view.world, view.blocked), ("master", ""))

    def test_unreadable_live_block_is_read_again(self):
        self.born()
        p_move, p_master, p_slave = self.scripted(
            giro.Move("master", "master_catches_up", True, None, None))
        with p_move, p_master, p_slave:
            c = self.make(FakeMonitor(None), FakeSnaps(slave=(bytes(syncfake.blank_block()), SHA_S)))
            view = c.view(loaded("master"), CURRENT)
            self.assertTrue(view.blocked.startswith("I due mondi non si possono confrontare"))
            self.mon.block = bytes(syncfake.blank_block())
            view = c.view(loaded("master"), CURRENT)
        self.assertEqual((view.world, view.blocked, self.mon.reads), ("master", "", 2))

    # -- stops that win ------------------------------------------------------
    def test_pair_blocked_wins(self):
        self.born(blocked="reload_differs", blocked_detail=appsync.encode_detail((3,), 12),
                  pending=pair.Pending("master", "return_b", "f" * 64, 4, 12, None))
        c = self.make()
        view = c.view(loaded("master"), CURRENT)
        self.assertEqual(view, advisor.SyncView(
            blocked=synctext.blocked("reload_differs", names(), (3,), 12)))
        self.assertIn("(3 differenze impreviste)", view.blocked)
        self.assertIn("la copia n. 12", view.blocked)
        self.assertEqual(c.view(NO_GAME, CURRENT), view)
        self.assertEqual((self.mon.reads, self.snaps.infos), (0, []))
        # any value is a stop, with a sentence
        for code, detail in (("write_failed", appsync.encode_detail((2,))), ("altro", ""),
                             ("unreadable", "non json")):
            with self.subTest(code):
                self.born(blocked=code, blocked_detail=detail)
                text = self.make().view(NO_GAME, CURRENT).blocked
                self.assertTrue(text)
                self.assertEqual(text, synctext.blocked(code, names(), *appsync.decode_detail(detail)))
        self.assertEqual(appsync.decode_detail("non json"), (("non json",), None))
        self.assertEqual(appsync.decode_detail(""), ((), None))

    def test_exception_inside_gives_unreadable_not_a_crash(self):
        self.born()
        photo = (bytes(syncfake.blank_block()), SHA_S)
        with mock.patch.object(giro, "next_move", side_effect=SyncError("clash #5473 still unplayed")):
            c = self.make(FakeMonitor(bytes(syncfake.blank_block())), FakeSnaps(slave=photo))
            view = c.view(loaded("master"), CURRENT)
        self.assertEqual(view, advisor.SyncView(
            blocked=synctext.blocked("unreadable", names(), ("clash #5473 still unplayed",))))
        c = self.make(FakeMonitor(exc=RuntimeError("lettura")), FakeSnaps(slave=photo))
        self.assertEqual(c.view(loaded("master"), CURRENT).blocked,
                         synctext.blocked("unreadable", names(), ("lettura",)))
        # real blocks that are not a pair: the core raises, the view stops
        c = self.make(FakeMonitor(bytes(syncfake.blank_block())), FakeSnaps(slave=photo))
        self.assertTrue(c.view(loaded("master"), CURRENT).blocked.startswith(
            "I due mondi non si possono confrontare: nessun consiglio. Dettaglio tecnico: "))

    def test_pending_for_the_loaded_world_needs_a_step(self):
        self.born(pending=pair.Pending("slave", "loop_slave", "f" * 64, 4, None, None))
        with mock.patch.object(giro, "next_move") as move:
            c = self.make(FakeMonitor(bytes(syncfake.blank_block())))
            view = c.view(loaded("slave"), CURRENT)
            self.assertEqual(view, advisor.SyncView(world="slave", text=synctext.SYNC_NEEDED,
                                                    step_needed=True))
            self.assertEqual((self.mon.reads, self.snaps.infos), (0, []))
            # another world loaded: the pending stops the view (Review Focus 2)
            elsewhere = synctext.PENDING_ELSEWHERE % ("slave", cfg().slave.slot)
            self.assertEqual(c.view(loaded("master"), CURRENT), advisor.SyncView(blocked=elsewhere))
            # no world loaded: load the pending's slot, no stop
            self.assertEqual(c.view(NO_GAME, CURRENT),
                             advisor.SyncView(world="slave", text=synctext.PENDING_LOAD % "slave"))
        move.assert_not_called()
        a = advisor.advise(cfg(), worldstate.State(), CURRENT, loaded("slave"), True, sync=view)
        self.assertEqual(a, advisor.Advice(advisor.SYNC, synctext.SYNC_NEEDED, "slave"))

    def test_pending_of_the_world_not_loaded_stops_the_view(self):
        # the save handler may already hold the unverified block as the master's photograph
        self.born(pending=pair.Pending("master", "return_b", "f" * 64, 4, 12, "d"))
        block = bytes(syncfake.blank_block())
        with mock.patch.object(giro, "next_move") as move:
            c = self.make(FakeMonitor(block), FakeSnaps(master=(block, SHA_M)))
            view = c.view(loaded("slave"), CURRENT)
        move.assert_not_called()
        self.assertEqual(view.blocked, synctext.PENDING_ELSEWHERE % ("master", cfg().master.slot))
        a = advisor.advise(cfg(), worldstate.State(), CURRENT, loaded("slave"), True, sync=view)
        self.assertEqual(a.kind, advisor.BLOCKED)

    def test_pending_with_no_world_loaded_asks_to_load_its_slot(self):
        self.born(pending=pair.Pending("master", "return_b", "f" * 64, 4, 12, "d"))
        with mock.patch.object(giro, "next_move") as move,                 mock.patch.object(steps, "master_step") as m_step:
            c = self.make()
            for status in (NO_GAME, monitor.Status(monitor.NO_ML)):
                with self.subTest(status.state):
                    view = c.view(status, CURRENT)
                    self.assertEqual(view, advisor.SyncView(
                        world="master", text=synctext.PENDING_LOAD % "master", step_needed=False))
                    a = advisor.advise(cfg(), worldstate.State(), CURRENT, status, True, sync=view)
                    self.assertEqual((a.kind, a.role), (advisor.LOAD, "master"))
                    self.assertTrue(a.text.endswith(synctext.PENDING_LOAD % "master"))
        move.assert_not_called(); m_step.assert_not_called()
        self.assertEqual((self.mon.reads, self.snaps.infos, self.snaps.loads), (0, [], []))

    # -- changes of the pair ---------------------------------------------------
    def test_forget_and_restored_are_saved_at_once(self):
        self.born(b_digest="d", blocked="write_failed", blocked_detail=appsync.encode_detail((1,)),
                  pending=pair.Pending("master", "return_b", "f" * 64, 4, 12, "d"))
        c = self.make()
        c.restored()
        want = pair.Pair(a=A, b=B, born=True, born_on=D(2026, 8, 1))
        self.assertEqual((c.pair, pair.load(self.pair_path)), (want, want))
        self.assertIsNotNone(c.view(NO_GAME, CURRENT))
        c.forget()
        self.assertEqual((c.pair, pair.load(self.pair_path)), (pair.Pair(), pair.Pair()))
        self.assertIsNone(c.view(NO_GAME, CURRENT))

    def test_restored_passes_the_version(self):
        self.born(born_version=20)
        c = self.make()
        c.restored(21)
        self.assertTrue(pair.load(self.pair_path).born)
        c.restored(20)                                  # the files before the birth
        self.assertEqual((c.pair, pair.load(self.pair_path)), (pair.Pair(), pair.Pair()))
        self.assertIsNone(c.view(NO_GAME, CURRENT))

    def test_a_broken_pair_file_is_told_and_holds(self):
        # M6: a corrupt coppia.json is no silent "not born"
        with open(self.pair_path, "w", encoding="utf-8") as f:
            f.write("{non json")
        c = self.make()
        self.assertEqual((c.pair, c.broken, c.notice), (pair.Pair(), True, synctext.PAIR_BROKEN))
        self.assertEqual(c.birth_preflight(loaded("master"), CURRENT),
                         appsync.Preflight((), stop=synctext.PAIR_BROKEN))
        self.assertEqual(c.do_write(loaded("master"), frozenset(), CURRENT),
                         ("failed", [synctext.PAIR_BROKEN]))
        c.restored(5)
        self.assertEqual((c.broken, c.notice), (False, ""))
        with open(self.pair_path, "w", encoding="utf-8") as f:
            f.write("{non json")
        c = self.make()
        c.forget()
        self.assertFalse(c.broken)
        # a good file or none: nothing to tell
        self.assertEqual((self.make().broken, self.make().notice), (False, ""))

    def test_rotto_on_disk_holds_after_restart_and_forget_and_restore_clear_it(self):
        # Task 20: the .rotto file holds across restarts, until a forget or a restore
        rotto = self.pair_path + ".rotto"
        for end in ("forget", "restored"):
            with self.subTest(end=end):
                with open(rotto, "w", encoding="utf-8") as f:
                    f.write("{non json")
                c = self.make()                                  # a restart: no coppia.json
                self.assertEqual((c.pair, c.broken, c.notice),
                                 (pair.Pair(), True, synctext.PAIR_BROKEN))
                self.assertEqual(c.do_write(loaded("master"), frozenset(), CURRENT),
                                 ("failed", [synctext.PAIR_BROKEN]))
                getattr(c, end)()
                self.assertEqual((c.broken, c.notice), (False, ""))
                self.assertFalse(os.path.exists(rotto))          # renamed, not deleted
                self.assertEqual((self.make().broken, self.make().notice), (False, ""))
        self.assertTrue(os.path.exists(rotto + ".1"))
        self.assertTrue(os.path.exists(rotto + ".2"))            # the second gets the next number

    def test_a_pair_file_that_cannot_be_read_now_holds_this_run_only(self):
        # R30: an OSError on open is no broken file: not renamed, the run held in memory
        p = self.born(b_digest="ab" * 32)
        before = pair_t.folder_state(self.dir)
        with pair_t.unreadable(self.pair_path):
            c = self.make()
        unreadable = synctext.PAIR_UNREADABLE.format(detail="[Errno 13] file in uso da un altro processo")
        self.assertEqual((c.pair, c.broken, c.notice), (pair.Pair(), True, unreadable))
        self.assertNotIn("Errno", c.notice)                      # m-1 (R76): the plain text only
        self.assertEqual(c.do_write(loaded("master"), frozenset(), CURRENT), ("failed", [unreadable]))
        self.assertEqual(c.birth_preflight(loaded("master"), CURRENT),
                         appsync.Preflight((), stop=unreadable))
        with mock.patch.object(proven, "TABLE_COPY", True):
            self.assertEqual(c.do_tables(loaded("slave"), CURRENT), ("failed", [unreadable]))
        # no restore may write a pair made from the failed read: refused, nothing written
        with self.assertRaises(OSError):
            c.restored(5)
        self.assertEqual((c.broken, c.notice), (True, unreadable))
        self.assertEqual(pair_t.folder_state(self.dir), before)          # the file not touched
        self.assertFalse(os.path.exists(self.pair_path + ".rotto"))
        # the next start reads the file again
        fresh = self.make()
        self.assertEqual((fresh.pair, fresh.broken, fresh.notice), (p, False, ""))

    def test_forget_ends_the_hold_of_an_unreadable_file(self):
        # a new registration: nothing about the old pair holds, so its file may be replaced
        self.born()
        with pair_t.unreadable(self.pair_path):
            c = self.make()
        self.assertTrue(c.broken)
        c.forget()
        self.assertEqual((c.broken, c.notice, c.pair), (False, "", pair.Pair()))
        self.assertEqual(pair.load_checked(self.pair_path), (pair.Pair(), False))

    def test_window_logs_the_digest_reset_once(self):
        # an old pair file: the digest is dropped and the notice is set for the window's one log
        self.born(b_digest="ab" * 32)
        with open(self.pair_path, encoding="utf-8") as f:
            raw = json.load(f)
        del raw["digest_unit"]
        with open(self.pair_path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        c = self.make()
        self.assertIsNone(c.pair.b_digest)
        self.assertFalse(c.broken)
        self.assertEqual(c.notice, synctext.DIGEST_RESET.format(b=c.cfg.slave.club_name))
        pair.save(c.pair, self.pair_path)                 # the next save marks the unit
        self.assertEqual(self.make().notice, "")

    def test_set_config_renames_the_clubs(self):
        self.born()
        c = self.make(FakeMonitor(bytes(syncfake.blank_block())))
        self.assertIn("Frosinone", c.view(loaded("master"), CURRENT).blocked)
        c.set_config(config.register(cfg(), "slave", B, "Latina"))
        self.assertIn("Latina", c.view(loaded("master"), CURRENT).blocked)


# -- write side (Task 12) ------------------------------------------------------------

def block_names(block):
    return synctext.Names("AS Roma", "Frosinone",
                          {t: c.name for t, c in blockmap.clubs(block).items()})


def step_of(block, *findings, recipe="return_b", digest=None):
    return steps.Step(recipe, block, gate.verdict(findings), b_digest=digest)


def edited(block, slot=3, player=55):
    """A copy of `block` with one more player record: a block to write."""
    out = bytearray(block)
    syncfake.put_player(out, slot, player, blockmap.user_club_token(out))
    return bytes(out)


JUMP = gate.Finding("jump", gate.ASK, (3, D(2026, 8, 10), D(2026, 8, 13)))
FRIENDLY = gate.Finding("friendly_lost", gate.ASK, (5400, D(2026, 8, 11)))


class PreflightTest(ControllerTest):
    """What one click plans: fresh reads, giro and the steps of both worlds."""

    def setUp(self):
        super().setUp()
        self.live = bytes(syncfake.blank_block())
        self.photo = edited(self.live, 4, 66)

    def ctl(self, role="master", **pair_fields):
        self.born(**pair_fields)
        other = "slave" if role == "master" else "master"
        return self.make(FakeMonitor(self.live), FakeSnaps(**{other: (self.photo, CURRENT[other])}))

    def patched(self, move, here=None, there=None):
        """giro and the steps replaced; the master's step is `here` from the
        master, the slave's `there` (and the other way round from the slave)."""
        none = steps.Step("none", None, gate.verdict([]))
        return (mock.patch.object(giro, "next_move", return_value=move),
                mock.patch.object(steps, "master_step", return_value=here or none),
                mock.patch.object(steps, "slave_step", return_value=there or none))

    def test_preflight_master_to_slave_plans_seven_stages(self):
        c = self.ctl()
        out = edited(self.live)
        p_move, p_master, p_slave = self.patched(giro.Move("slave", "b_match_first", True, None, None),
                                                 step_of(out), step_of(edited(self.photo), recipe="loop_slave"))
        with p_move, p_master, p_slave, mock.patch.object(proven, "TABLE_COPY", False):   # the chain without the copy
            pre = c.preflight(loaded("master"), CURRENT)
        self.assertEqual(pre, appsync.Preflight(syncchain.plan("master", "slave", True)))
        self.assertEqual(len(pre.stages), 7)
        self.assertEqual([(s.kind, s.role) for s in pre.stages],
                         [("write", "master"), ("reload", "master"), ("verify", "master"),
                          ("switch", "slave"), ("write", "slave"), ("reload", "slave"),
                          ("verify", "slave")])

    def test_preflight_reads_fresh_every_time(self):
        c = self.ctl()
        p_move, p_master, p_slave = self.patched(giro.Move("slave", "b_match_first", True, None, None))
        with p_move as move, p_master, p_slave:
            c.preflight(loaded("master"), CURRENT)
            c.preflight(loaded("master"), CURRENT)
        self.assertEqual((self.mon.reads, self.snaps.loads, move.call_count), (2, ["slave", "slave"], 2))

    def test_preflight_stop_plans_nothing(self):
        stop = gate.Finding("b_not_returned", gate.STOP)
        stopped = steps.Step("loop_slave", None, gate.verdict([JUMP, stop]))
        to_slave = giro.Move("slave", "b_match_first", True, None, None)
        cases = {
            "blocked move": (giro.Move("master", "", False, None, None, "master_played_b", (3684,)),
                             None, None, synctext.blocked("master_played_b", names(), (3684,))),
            "stop here": (to_slave, stopped, None, synctext.finding(stop, names())),
            "stop predicted there": (to_slave, step_of(edited(self.live)), stopped,
                                     synctext.finding(stop, names())),
        }
        for name, (move, here, there, text) in cases.items():
            with self.subTest(name):
                c = self.ctl()
                p_move, p_master, p_slave = self.patched(move, here, there)
                with p_move, p_master, p_slave:
                    pre = c.preflight(loaded("master"), CURRENT)
                self.assertEqual(pre, appsync.Preflight((), stop=text))
        # stops of the pair and of the photographs: no recipe at all
        with mock.patch.object(giro, "next_move") as move:
            c = self.ctl(blocked="write_failed", blocked_detail=appsync.encode_detail((2,)))
            self.assertEqual(c.preflight(loaded("master"), CURRENT).stop,
                             synctext.blocked("write_failed", names(), (2,)))
            c = self.ctl()
            self.assertEqual(c.preflight(loaded("master"), {"master": SHA_M, "slave": SHA_OLD}),
                             appsync.Preflight((), stop=self.no_snapshot("slave")))
            self.assertEqual(c.preflight(NO_GAME, CURRENT),
                             appsync.Preflight((), stop=synctext.write_refusal("no_world")))
            self.mon.exc = RuntimeError("lettura")
            self.assertEqual(c.preflight(loaded("master"), CURRENT),
                             appsync.Preflight((), stop=synctext.blocked("unreadable", names(), ("lettura",))))
        move.assert_not_called()

    def test_preflight_staying_in_the_slave_with_a_stale_digest_plans_nothing(self):
        # ruling F1: no transplant now, no stop; another stop beside it still stops
        stale = gate.Finding("b_not_returned", gate.STOP)
        outside = gate.Finding("outside_overlay", gate.STOP, (4,))
        stay = giro.Move("slave", "b_match_first", True, None, None)
        for findings, want in (([JUMP, stale], appsync.Preflight(())),
                               ([stale, outside], appsync.Preflight((), stop=synctext.finding(stale, names()))),
                               ([outside, stale], appsync.Preflight((), stop=synctext.finding(outside, names())))):
            with self.subTest(codes=[f.code for f in findings]):
                c = self.ctl("slave")
                p_move, p_master, p_slave = self.patched(
                    stay, None, steps.Step("loop_slave", None, gate.verdict(findings)))
                with p_move, p_master, p_slave:
                    self.assertEqual(c.preflight(loaded("slave"), CURRENT), want)

    def test_preflight_collects_the_jump_question(self):
        c = self.ctl()
        here = step_of(edited(self.live), gate.Finding("players_returned", gate.NOTE))
        there = step_of(edited(self.photo), JUMP, gate.Finding("jump_losses", gate.NOTE, (3,)),
                        FRIENDLY, recipe="loop_slave")
        p_move, p_master, p_slave = self.patched(giro.Move("slave", "boundary", True, None, None),
                                                 here, there)
        with p_move, p_master, p_slave:
            pre = c.preflight(loaded("master"), CURRENT)
        self.assertEqual(len(pre.stages), 7)
        self.assertEqual(pre.stop, "")
        self.assertEqual(pre.question, synctext.question([JUMP, FRIENDLY], names()))
        self.assertTrue(pre.question.endswith("Passo lo stesso?"))
        self.assertEqual(pre.accepted, frozenset({"jump", "friendly_lost"}))

    # -- T12 review S1, S4, S5: what the pair tells the season rows, the copy, the advice ----
    def test_the_turn_rule_and_the_steps_get_what_the_pair_knows_of_the_season(self):
        """The pair's base date stands in for a base file that is gone; the base block's own date wins."""
        c = self.ctl(base_date=D(2027, 6, 30), base_sha256="f" * 64)
        p_move, p_master, p_slave = self.patched(giro.Move("master", "master_catches_up", True, None, None))
        with p_move as move, p_master as m_step, p_slave:
            c.view(loaded("master"), CURRENT)
        self.assertEqual({k: move.call_args.kwargs[k] for k in ("base_date", "born_on")},
                         {"base_date": D(2027, 6, 30), "born_on": D(2026, 8, 1)})
        self.assertEqual(m_step.call_args.kwargs["base_date"], D(2027, 6, 30))
        base = bytearray(self.live)
        syncfake.set_date(base, D(2027, 6, 29))
        sha = pair.base_store(pair.WrittenStore(os.path.join(self.dir, "sync"))).save(bytes(base))
        c = self.ctl(base_date=D(2027, 6, 30), base_sha256=sha)
        p_move, p_master, p_slave = self.patched(giro.Move("master", "master_catches_up", True, None, None))
        with p_move as move, p_master, p_slave:
            c.view(loaded("master"), CURRENT)
        self.assertEqual(move.call_args.kwargs["base_date"], D(2027, 6, 29))

    def test_season_sync_copy_is_the_base_entry_of_the_30_06_passage(self):
        p = pair.Pair(a=A, b=B, born=True, base_sha256=SHA_S, bases=((4, SHA_OLD), (9, SHA_S)))
        end = D(2027, 6, 30)
        self.assertEqual(appsync.season_sync_copy(p, end, Listed(2, 4, 9, 11)), 9)
        self.assertIsNone(appsync.season_sync_copy(p, end, Listed(2, 4, 11)))          # the copy is gone
        self.assertIsNone(appsync.season_sync_copy(p, D(2027, 6, 29), Listed(9)))      # not the 30/06 base
        self.assertIsNone(appsync.season_sync_copy(p, None, Listed(9)))
        self.assertIsNone(appsync.season_sync_copy(dataclasses.replace(p, base_sha256=None), end, Listed(9)))
        self.assertIsNone(appsync.season_sync_copy(p, end, NoCopies()))

    def test_the_restore_stop_of_the_season_names_that_copy(self):
        base = bytearray(self.live)
        syncfake.set_date(base, D(2027, 6, 30))
        sha = pair.base_store(pair.WrittenStore(os.path.join(self.dir, "sync"))).save(bytes(base))
        c = self.ctl(base_sha256=sha, bases=((9, sha),), base_date=D(2027, 6, 30))
        c.backups = Listed(9, 12)
        stop = giro.Move("master", "", False, None, None, "season_master_past_meeting", (D(2027, 7, 5),))
        p_move, p_master, p_slave = self.patched(stop)
        with p_move, p_master, p_slave:
            view = c.view(loaded("master"), CURRENT)
            pre = c.preflight(loaded("master"), CURRENT)
        self.assertIn("la copia n. 9 (i due slot insieme, l'ultima fatta prima del passaggio del 30/06)",
                      view.blocked)
        self.assertEqual(pre.stop, view.blocked)

    def test_the_26_06_advice_goes_with_the_dates_of_the_worlds(self):
        c = self.ctl()
        move = giro.Move("slave", "boundary", True, None, None, "", (D(2027, 6, 28),))
        p_move, p_master, p_slave = self.patched(move)
        with p_move, p_master, p_slave, mock.patch.object(
                synctext, "with_sacking_advice", wraps=synctext.with_sacking_advice) as spy:
            c.view(loaded("master"), CURRENT)
        self.assertEqual(spy.call_args.args[1:], (blockmap.current_date(self.live), blockmap.current_date(self.photo)))

    def test_preflight_predicts_the_slave_step_on_the_master_block_to_be_written(self):
        c = self.ctl(b_digest="old")
        out = edited(self.live)
        to_slave = giro.Move("slave", "b_match_first", True, None, None)
        p_move, p_master, p_slave = self.patched(to_slave, step_of(out, digest="new"))
        with p_move, p_master as m_step, p_slave as s_step:
            c.preflight(loaded("master"), CURRENT)
        m_step.assert_called_once_with(self.live, self.photo, A, B, None, pending_deals=(), **KNOWN, after_change=False)
        s_step.assert_called_once_with(out, self.photo, A, B, "new", None, pending_deals=(), **KNOWN)
        # nothing to write in the master: the slave's step runs on the live block
        p_move, p_master, p_slave = self.patched(to_slave, step_of(None))
        with p_move, p_master, p_slave as s_step:
            pre = c.preflight(loaded("master"), CURRENT)
        s_step.assert_called_once_with(self.live, self.photo, A, B, "old", None, pending_deals=(), **KNOWN)
        self.assertEqual(pre.stages, syncchain.plan("master", "slave", False))
        # leaving the slave: no slave step, the master's predicted on its photograph
        c = self.ctl("slave", b_digest="old")
        p_move, p_master, p_slave = self.patched(giro.Move("master", "master_catches_up", True, None, None))
        with p_move, p_master as m_step, p_slave as s_step:
            pre = c.preflight(loaded("slave"), CURRENT)
        s_step.assert_not_called()
        m_step.assert_called_once_with(self.photo, self.live, A, B, None, pending_deals=(), **KNOWN, after_change=False)
        self.assertEqual(pre.stages, syncchain.plan("slave", "master", False))

    def test_master_step_in_the_window_passes_the_base(self):
        base = bytes(edited(self.live, 7, 99))
        store = pair.base_store(pair.WrittenStore(os.path.join(self.dir, "sync")))
        sha = store.save(base)
        to_slave = giro.Move("slave", "b_match_first", True, None, None)
        stay = giro.Move("master", "clash", True, None, None)
        # the view and a click from the master: both steps get the base
        c = self.ctl(b_digest="old", base_sha256=sha)
        p_move, p_master, p_slave = self.patched(to_slave)
        with p_move, p_master as m_step, p_slave as s_step:
            c.view(loaded("master"), CURRENT)
            c.preflight(loaded("master"), CURRENT)
        self.assertEqual([call.args for call in m_step.call_args_list],
                         [(self.live, self.photo, A, B, base)] * 2)
        self.assertEqual(s_step.call_args.args, (self.live, self.photo, A, B, "old", base))
        # leaving the slave: the master's step predicted with the base
        c = self.ctl("slave", base_sha256=sha)
        p_move, p_master, p_slave = self.patched(giro.Move("master", "master_catches_up", True, None, None))
        with p_move, p_master as m_step, p_slave:
            c.preflight(loaded("slave"), CURRENT)
        self.assertEqual(m_step.call_args.args, (self.photo, self.live, A, B, base))
        # a base file gone or of another hash: no base (the AI's moves then stop)
        for given in ("0" * 64, None):
            with self.subTest(sha=given):
                c = self.ctl(base_sha256=given)
                p_move, p_master, p_slave = self.patched(stay)
                with p_move, p_master as m_step, p_slave:
                    c.preflight(loaded("master"), CURRENT)
                self.assertIsNone(m_step.call_args.args[4])

    def test_preflight_plans_a_write_that_only_stores_the_digest(self):
        c = self.ctl(b_digest="old")
        stay = giro.Move("master", "clash", True, None, None)
        for digest, stages in (("new", syncchain.plan("master", "master", True)),
                               ("old", ()), (None, ())):
            with self.subTest(digest=digest):
                p_move, p_master, p_slave = self.patched(stay, step_of(None, digest=digest))
                with p_move, p_master, p_slave:
                    self.assertEqual(c.preflight(loaded("master"), CURRENT).stages, stages)

    def test_preflight_on_real_blocks_stays_in_the_master_with_its_step(self):
        master, slave = stp.dated(D(2026, 8, 1), D(2026, 8, 25))
        loop.play(slave, stp.B_MATCH, 2, 1, entry=0x33)     # B's result, not in the master yet
        self.born()
        c = self.make(FakeMonitor(bytes(master)), FakeSnaps(slave=(bytes(slave), SHA_S)))
        pre = c.preflight(loaded("master", D(2026, 8, 1)), CURRENT)
        self.assertEqual(pre, appsync.Preflight(syncchain.plan("master", "master", True)))

    def test_a_deadline_day_the_slave_lives_alone_is_a_switch_not_a_refusal(self):
        # F-2 (stage 19, D4): master at 04/02, the slave on 31/01; the view offers the
        # slave ("deve passarlo da sola") and the click now only switches to it
        master, slave = stp.dated(D(2027, 2, 4), D(2027, 1, 31))
        stp.with_b_players(master, slave)
        master, slave = bytes(master), bytes(slave)
        text = synctext.reason(giro.next_move(master, slave, A, B, None), block_names(master))
        self.assertIn("Il 31/01/2027 la slave deve passarlo da sola", text)
        self.born()
        c = self.make(FakeMonitor(master), FakeSnaps(slave=(slave, SHA_S)))
        self.assertEqual(c.view(loaded("master", D(2027, 2, 4)), CURRENT),
                         advisor.SyncView(world="slave", text=text, step_needed=False))
        self.assertEqual(c.preflight(loaded("master", D(2027, 2, 4)), CURRENT),
                         appsync.Preflight(syncchain.plan("master", "slave", False)))
        # in the slave: the same advice, nothing to write, no stage; R79 (6): the turn's
        # sentence once (the step's `slave_lives_day` note is said at the press only)
        c = self.make(FakeMonitor(slave), FakeSnaps(master=(master, SHA_M)))
        self.assertEqual(c.view(loaded("slave", D(2027, 1, 31)), CURRENT),
                         advisor.SyncView(world="slave", text=text, step_needed=False))
        self.assertEqual(c.preflight(loaded("slave", D(2027, 1, 31)), CURRENT), appsync.Preflight(()))

    def test_view_names_the_jump_before_b_match(self):
        # F-4 (D6): the slave loaded, its step a jump: the advice says the passage comes first
        master, slave = sstep.slave_jump()
        self.born()
        c = self.make(FakeMonitor(slave), FakeSnaps(master=(master, SHA_M)))
        move = giro.next_move(master, slave, A, B, None)
        self.assertEqual((move.world, move.reason), ("slave", "b_match_first"))
        view = c.view(loaded("slave", D(2026, 8, 10)), CURRENT)
        text = synctext.reason(move, block_names(master), (D(2026, 8, 10), D(2026, 8, 13)))
        self.assertEqual(view, advisor.SyncView(world="slave", text=text, step_needed=True))
        self.assertIn("prima il passaggio nella slave (salto dal 10/08/2026 al 13/08/2026)", view.text)
        # the master loaded: the slave's step is not computed there, the advice as before
        c = self.make(FakeMonitor(master), FakeSnaps(slave=(slave, SHA_S)))
        self.assertEqual(c.view(loaded("master", D(2026, 8, 13)), CURRENT).text,
                         synctext.reason(move, block_names(master)))

    # -- Task 9: the tables with the transplant there ----------------------------------
    def tables_ctl(self, region_sha=SHA_M):
        """The master loaded and photographed (with its region of `region_sha`, None:
        none); the click goes to the slave, whose loop writes a block."""
        c = self.ctl()
        self.snaps.photos["master"] = (self.live, SHA_M)
        if region_sha is not None:
            self.snaps.regions["master"] = region_sha
        to_slave = giro.Move("slave", "b_match_first", True, None, None)
        return c, self.patched(to_slave, None, step_of(edited(self.photo), recipe="loop_slave"))

    def test_switch_off_plans_no_tables(self):
        c, (p_move, p_master, p_slave) = self.tables_ctl()
        with p_move, p_master, p_slave, mock.patch.object(proven, "TABLE_COPY", False):
            pre = c.preflight(loaded("master"), CURRENT)
        self.assertEqual(pre, appsync.Preflight(syncchain.plan("master", "slave", False)))
        self.assertEqual(self.snaps.region_infos, [])          # not even looked at
        # switched on (only here, by the test): the tables come after the slave's write
        c, (p_move, p_master, p_slave) = self.tables_ctl()
        with p_move, p_master, p_slave, mock.patch.object(proven, "TABLE_COPY", True):
            pre = c.preflight(loaded("master"), CURRENT)
        self.assertEqual(pre, appsync.Preflight(syncchain.plan("master", "slave", False,
                                                               tables_there=True)))
        self.assertIn(syncchain.Stage(syncchain.TABLES, "slave"), pre.stages)
        # a step there that is not a loop, or that stays: no tables
        c = self.ctl("slave")
        stay = giro.Move("slave", "b_match_first", True, None, None)
        p_move, p_master, p_slave = self.patched(stay, None, step_of(edited(self.live), recipe="loop_slave"))
        with p_move, p_master, p_slave, mock.patch.object(proven, "TABLE_COPY", True):
            self.assertEqual(c.preflight(loaded("slave"), CURRENT).stages,
                             syncchain.plan("slave", "slave", True))
        c = self.ctl()
        p_move, p_master, p_slave = self.patched(giro.Move("slave", "b_match_first", True, None, None),
                                                 None, step_of(edited(self.photo), recipe="return_b"))
        with p_move, p_master, p_slave, mock.patch.object(proven, "TABLE_COPY", True):
            self.assertEqual(c.preflight(loaded("master"), CURRENT).stages,
                             syncchain.plan("master", "slave", False))

    def test_old_region_photograph_plans_no_tables_and_says_so(self):
        note = synctext.finding(gate.Finding("tables_no_photo", gate.NOTE), names())
        for region_sha in (SHA_OLD, None):
            with self.subTest(region=region_sha):
                c, (p_move, p_master, p_slave) = self.tables_ctl(region_sha)
                with p_move, p_master, p_slave, mock.patch.object(proven, "TABLE_COPY", True):
                    pre = c.preflight(loaded("master"), CURRENT)
                self.assertEqual(pre, appsync.Preflight(syncchain.plan("master", "slave", False),
                                                        notes=(note,)))
        self.assertEqual(note, "Manca la fotografia delle classifiche della master: nella slave "
                               "restano indietro fino alla prossima giornata.")

    # -- Review Focus 2: a pending write at the click ---------------------------------
    def test_preflight_sends_a_pending_write_to_its_check(self):
        written = pair.WrittenStore(os.path.join(self.dir, "sync"))
        sha = written.save(self.live)
        pend = pair.Pending("master", "return_b", sha, 4, 12, None)
        with mock.patch.object(giro, "next_move") as move:
            c = self.ctl(pending=pend)
            # not saved and reloaded yet: save, reload, check
            self.assertEqual(c.preflight(loaded("master"), CURRENT),
                             appsync.Preflight((syncchain.Stage("reload", "master"),
                                                syncchain.Stage("verify", "master"))))
            self.mon.block = edited(self.live)                 # reloaded: only the check
            self.assertEqual(c.preflight(loaded("master"), CURRENT),
                             appsync.Preflight((syncchain.Stage("verify", "master"),)))
            # the other world loaded: no write anywhere before the check
            c = self.ctl("slave", pending=pend)
            self.assertEqual(c.preflight(loaded("slave"), CURRENT),
                             appsync.Preflight((), stop=synctext.PENDING_ELSEWHERE % ("master", cfg().master.slot)))
        move.assert_not_called()


class WriteMonitor:
    """monitor.Monitor of the write side: `poll` answers `status` (logged in the
    game's log); the loaded block is the game's memory."""
    region = (0x7FF4E5240000, sstep.REGION)      # read_region: (base, region) or None

    def __init__(self, game, status):
        self.game, self.status, self.reads = game, status, 0

    def poll(self):
        self.game.log.append("poll")
        return self.status

    def read_loaded_block(self):
        self.reads += 1
        return self.game.memory.get(self.game.base)

    def read_region(self):
        return self.region


class WriteSideTest(ControllerTest):
    """do_write and do_verify through the real write gate on a fake game."""

    def ctl(self, live, role, other, game=None, **game_kw):
        self.log = []
        self.game = game or FakeGame(self.log, live, **game_kw)
        self.mon = WriteMonitor(self.game, loaded(role, blockmap.current_date(live)))
        self.snaps = snapshots.SnapshotStore(os.path.join(self.dir, "snapshots"))
        other_role = "slave" if role == "master" else "master"
        self.snaps.save(other_role, other, blockmap.current_date(other), CURRENT[other_role])
        self.predumps = predump.PreDumpStore(os.path.join(self.dir, "predump"))
        self.backups = FakeBackups(self.log)
        self.written = pair.WrittenStore(os.path.join(self.dir, "sync"))
        return self.controller()

    def controller(self):
        return appsync.SyncController(cfg(), pair_path=self.pair_path, written=self.written,
                                      snaps=self.snaps, predumps=self.predumps, backups=self.backups,
                                      mon=self.mon, game=self.game)

    def slave_ready(self, pair_pair=None):
        """The slave loaded, its loop due; the pair holds club B's digest."""
        self.master, self.slave = pair_pair or sstep.slave_go()
        self.born(b_digest=overlay.club_digest(self.slave, B))
        self.expected = bytes(transplant.loop_slave(self.master, self.slave, A, B).block)
        return self.ctl(self.slave, "slave", self.master)

    def status(self, role="slave"):
        return self.mon.status

    def assert_no_write(self):
        self.assertEqual(self.game.writes, [])
        self.assertNotIn("write_ranges", self.log)
        self.assertEqual(self.backups.created, [])
        self.assertEqual(self.predumps.list(), [])

    def test_do_write_saves_pending_before_returning(self):
        c = self.slave_ready()
        got = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual(got, ("ok", [synctext.safety_done(1, 12)]))
        want = pair.Pending("slave", "loop_slave", hashlib.sha256(self.expected).hexdigest(), 1, 12,
                            overlay.club_digest(self.expected, B),   # ruling F1: B as written
                            slot_sha256=SHA_S)                       # M1: the slot file then
        # on disk when do_write returns: the pair file and the written block
        self.assertEqual(pair.load(self.pair_path).pending, want)
        self.assertEqual(self.written.load(want.written_sha256), self.expected)
        self.assertEqual(self.predumps.load(1)[0], self.slave)
        self.assertEqual(self.game.memory[BASE], self.expected)
        # the monitor polled before the step is built and again right before the gate
        self.assertEqual(self.log, ["poll", "loaded", "poll", "loaded", "menu", "backup create",
                                    "loaded", "menu", "write_ranges", "read_block"])
        # never a second write over the unverified one
        self.log.clear()
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT),
                         ("failed", [synctext.PENDING_NOT_CHECKED % "slave"]))
        self.assertEqual(self.log, [])

    def test_do_write_announces_only_a_write_that_starts(self):
        # F-8 (stage 21, D12): `announce` («Scrivo nel gioco…» in the window) is called once,
        # right before the first byte (after the copies and the intent record), never on a
        # passage that writes nothing or is refused
        seen = []
        c = self.slave_ready()
        got = c.do_write(self.status(), frozenset(), CURRENT,
                         announce=lambda: seen.append((list(self.log), pair.load(self.pair_path).pending)))
        self.assertEqual(got[0], "ok")
        self.assertEqual(len(seen), 1)
        log_then, pending_then = seen[0]
        self.assertEqual(log_then, ["poll", "loaded", "poll", "loaded", "menu", "backup create",
                                    "loaded", "menu"])                  # the write comes next
        self.assertIsNotNone(pending_then)                              # on record first
        # refused (the pending above): not called
        seen.clear()
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT, announce=lambda: seen.append(1))[0],
                         "failed")
        # no block (the master's step of a looped pair): not called
        master, slave = sstep.slave_go()
        self.born()
        c = self.ctl(master, "master", slave)
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT, announce=lambda: seen.append(2)),
                         ("nothing", []))
        # a block equal to the live one (the gate finds nothing to write): not called
        self.born()
        c = self.ctl(master, "master", slave)
        same = steps.Step("return_b", master, gate.verdict([]))
        with mock.patch.object(steps, "master_step", return_value=same):
            self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT,
                                        announce=lambda: seen.append(3))[0], "nothing")
        # the intent record fails: refused, not called
        c = self.slave_ready()
        with mock.patch.object(pair, "save", side_effect=OSError("disco pieno")):
            self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT,
                                        announce=lambda: seen.append(4))[0], "failed")
        self.assertEqual(seen, [])

    def test_a_raising_announce_never_stops_a_recorded_write(self):
        # F-9 (review of F-8, m-2, mutant K4): `announce` raising right before the first byte
        # (the pending already on disk) is swallowed; the write goes on as without it
        def boom():
            raise RuntimeError("la finestra non risponde")
        c = self.slave_ready()
        got = c.do_write(self.status(), frozenset(), CURRENT, announce=boom)
        log, writes = list(self.log), list(self.game.writes)
        self.assertEqual(got, ("ok", [synctext.safety_done(1, 12)]))
        self.assertIn("write_ranges", log)
        self.assertEqual(len(writes), 1)
        self.assertIsNotNone(pair.load(self.pair_path).pending)       # recorded, left for its check
        c = self.slave_ready()                                         # the same write, no announce
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT),
                         ("ok", [synctext.safety_done(2, 12)]))         # the next dump number
        self.assertEqual((self.log, self.game.writes), (log, writes))

    def test_do_write_lines_carry_the_notes(self):
        master, slave = sstep.master_go()
        self.born()
        c = self.ctl(master, "master", slave)
        step = steps.master_step(master, slave, A, B)
        notes = [synctext.finding(f, block_names(master)) for f in step.verdict.findings
                 if f.kind == gate.NOTE]
        result, lines = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual(result, "ok")
        self.assertEqual(lines, [synctext.safety_done(1, 12)] + [t for t in notes if t])
        self.assertGreater(len(lines), 1)
        self.assertEqual(pair.load(self.pair_path).pending.recipe, "return_b")

    def test_do_write_refuses_a_new_ask_not_accepted(self):
        c = self.slave_ready(sstep.slave_jump())
        step = steps.slave_step(self.master, self.slave, A, B, c.pair.b_digest)
        jump = next(f for f in step.verdict.findings if f.kind == gate.ASK)
        self.assertEqual(jump.code, "jump")
        for accepted in (frozenset(), frozenset({"friendly_lost"})):
            with self.subTest(accepted=accepted):
                got = c.do_write(self.status(), accepted, CURRENT)
                self.assertEqual(got, ("failed", [synctext.finding(jump, block_names(self.master))]))
                self.assert_no_write()
                self.assertIsNone(pair.load(self.pair_path).pending)
        self.assertEqual(c.do_write(self.status(), frozenset({"jump"}), CURRENT)[0], "ok")
        self.assertEqual(len(self.game.writes), 1)

    def test_do_write_refuses_a_stop_and_a_stale_photograph(self):
        master, slave = sstep.slave_go()
        self.born()                                     # no digest: b_not_returned
        c = self.ctl(slave, "slave", master)
        got = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual(got, ("failed", [synctext.finding(gate.Finding("b_not_returned", gate.STOP),
                                                           block_names(master))]))
        c = self.slave_ready()
        got = c.do_write(self.status(), frozenset(), {"master": SHA_OLD, "slave": SHA_S})
        self.assertEqual(got, ("failed", [synctext.blocked("no_snapshot", names(),
                                                           ("AS Roma", cfg().master.slot))]))
        self.assert_no_write()

    # -- Review Focus 1: the game changed since the click --------------------------------
    def test_do_write_refuses_when_the_game_changed(self):
        c = self.slave_ready()
        self.mon.status = loaded("master")              # another world found by the poll
        self.assertEqual(c.do_write(loaded("slave"), frozenset(), CURRENT),
                         ("failed", [synctext.write_refusal("no_world")]))
        self.assert_no_write()
        # the live block changed between the step's read and the gate
        other = edited(self.slave)
        c = self.slave_ready()
        self.game.loads = [(BASE, self.slave), (BASE, other)]
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT),
                         ("failed", [synctext.write_refusal("changed")]))
        self.assert_no_write()
        # the window's status shows no world of the pair
        self.assertEqual(c.do_write(NO_GAME, frozenset(), CURRENT),
                         ("failed", [synctext.write_refusal("no_world")]))
        self.assertIsNone(pair.load(self.pair_path).pending)

    def test_do_write_exceptions_write_nothing(self):
        c = self.slave_ready()
        with mock.patch.object(self.game, "menu", side_effect=OSError("menu")):
            result, lines = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual(result, "failed")
        self.assertIn("menu", lines[0])
        self.assert_no_write()
        with mock.patch.object(self.mon, "poll", side_effect=OSError("processo")):
            self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT)[0], "failed")
        self.assert_no_write()
        # Review Focus 5: a safety copy that cannot be made
        self.backups.exc = OSError("unità scollegata")
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT),
                         ("failed", [synctext.write_refusal("safety", "unità scollegata")]))
        self.assertEqual(self.game.writes, [])
        p = pair.load(self.pair_path)
        self.assertEqual((p.pending, p.blocked), (None, ""))

    def test_do_write_failed_blocks_the_pair(self):
        c = self.slave_ready()
        slot = cfg().slave.slot
        self.game.write_ok = False
        got = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual(got, ("failed", [synctext.write_refusal("write_failed", slot=slot)]))
        p = pair.load(self.pair_path)
        want = pair.Pending("slave", "loop_slave", hashlib.sha256(self.expected).hexdigest(), 1, 12,
                            overlay.club_digest(self.expected, B),   # ruling F1: B as written
                            slot_sha256=SHA_S)                       # M1: the slot file then
        # ruling F3: the pending recorded before the write stays
        self.assertEqual((p.blocked, p.blocked_detail, p.pending),
                         ("write_failed", appsync.encode_detail((slot,)), want))
        self.assertEqual(self.written.load(want.written_sha256), self.expected)
        self.assertIn("esci dal gioco senza salvare", got[1][0])
        self.assertEqual(c.view(self.status(), CURRENT).blocked,
                         synctext.blocked("write_failed", names(), (slot,)))
        # the block or the pending cannot be stored: refused before the first byte
        c = self.slave_ready()
        with mock.patch.object(self.written, "save", side_effect=OSError("disco pieno")):
            got = c.do_write(self.status(), frozenset(), CURRENT)
        # F-5b: the record of the write is not called a safety copy
        self.assertEqual(got, ("failed", [synctext.write_refusal("record", "disco pieno")]))
        self.assertEqual(self.game.writes, [])
        p = pair.load(self.pair_path)
        self.assertEqual((p.blocked, p.pending, c.pair.pending), ("", None, None))
        c = self.slave_ready()
        with mock.patch.object(pair, "save", side_effect=OSError("sola lettura")):
            got = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual(got, ("failed", [synctext.write_refusal("record", "sola lettura")]))
        self.assertEqual(self.game.writes, [])
        self.assertEqual((pair.load(self.pair_path).pending, c.pair.pending), (None, None))
        # the pair file cannot be written after a failed write: one more line says so
        c = self.slave_ready()
        self.game.write_ok = False
        real, calls = pair.save, []

        def save_once(p, path):
            calls.append(p)
            if len(calls) > 1:
                raise OSError("sola lettura")
            real(p, path)
        with mock.patch.object(pair, "save", side_effect=save_once):
            got = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual(got, ("failed", [synctext.write_refusal("write_failed", slot=slot),
                                          synctext.pair_not_saved(OSError("sola lettura"))]))
        # the predump store is the same folder: its number grows with each write
        self.assertEqual(dataclasses.replace(pair.load(self.pair_path).pending, dump=1), want)

    def test_do_write_records_the_write_before_the_first_byte(self):
        # ruling F3: the written block and the Pending are on disk when write_ranges runs
        c = self.slave_ready()
        seen = []
        real = self.game.write_ranges

        def write_ranges(base, data, ranges):
            seen.append((pair.load(self.pair_path).pending, self.written.load(
                hashlib.sha256(self.expected).hexdigest())))
            return real(base, data, ranges)
        self.game.write_ranges = write_ranges
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT)[0], "ok")
        want = pair.Pending("slave", "loop_slave", hashlib.sha256(self.expected).hexdigest(), 1, 12,
                            overlay.club_digest(self.expected, B),   # ruling F1: B as written
                            slot_sha256=SHA_S)                       # M1: the slot file then
        self.assertEqual(seen, [(want, self.expected)])

    def test_a_write_that_raises_leaves_the_pending_and_blocks(self):
        c = self.slave_ready()
        self.game.write_exc = OSError("parziale")
        result, lines = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual(result, "failed")
        p = pair.load(self.pair_path)
        self.assertEqual((p.blocked, p.pending.role, p.pending.recipe), ("write_failed", "slave", "loop_slave"))
        self.assertEqual(self.written.load(p.pending.written_sha256), self.expected)

    def test_dualml_dying_inside_the_write_leaves_the_pending_on_disk(self):
        c = self.slave_ready()
        real = self.game.write_ranges

        def write_then_die(base, data, ranges):
            real(base, data, ranges)                  # every byte in, then killed
            raise Died()
        self.game.write_ranges = write_then_die
        with self.assertRaises(Died):
            c.do_write(self.status(), frozenset(), CURRENT)
        p = pair.load(self.pair_path)
        self.assertEqual((p.pending.role, p.pending.recipe, p.blocked), ("slave", "loop_slave", ""))
        self.assertEqual(self.written.load(p.pending.written_sha256), self.expected)
        # the next start finds it: the check first (not reloaded: save, reload, check)
        fresh = self.controller()
        self.assertEqual(fresh.preflight(self.status(), CURRENT).stages,
                         (syncchain.Stage("reload", "slave"), syncchain.Stage("verify", "slave")))

    def test_do_write_nothing_stores_the_digest(self):
        master, slave = sstep.slave_go()
        self.born()
        c = self.ctl(master, "master", slave)
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("nothing", []))
        p = pair.load(self.pair_path)
        self.assertEqual((p.b_digest, p.pending), (overlay.club_digest(slave, B), None))
        self.assert_no_write()

    # -- Review Focus 2: the check after the reload ---------------------------------------
    def pending_ready(self, live, recipe="loop_slave"):
        """A pending loop of the slave written into `self.written_block` (from
        `self.before`), with the loaded block `live`."""
        c = self.ctl(live, "slave", self.master)
        number = self.predumps.save("slave", B, "Frosinone", self.before,
                                    blockmap.current_date(self.before)).number
        self.pending = pair.Pending("slave", recipe, self.written.save(self.written_block),
                                    number, 12, "digest-of-the-step")
        self.born(b_digest="old", pending=self.pending)
        return self.controller()

    def setUp(self):
        super().setUp()
        self.master, self.before = sstep.slave_go()
        self.written_block = bytes(transplant.loop_slave(self.master, self.before, A, B).block)
        self.noise = [layout.POINTER[0] + 2, layout.player_off(5) + layout.PLAYER_FLAGS_REL]

    def test_do_verify_verified_stores_photograph_and_digest(self):
        live = stp.noisy(self.written_block, self.noise)
        self.assertEqual(steps.pending_state(self.written_block, self.before, live), "verified")
        c = self.pending_ready(live)
        got = c.do_verify(self.status(), CURRENT)
        self.assertEqual(got, ("ok", [synctext.transplant_done(names(), D(2026, 8, 25))]))
        block, info = self.snaps.load("slave")
        self.assertEqual((block, info.date, info.save_sha256), (live, D(2026, 8, 25), SHA_S))
        p = pair.load(self.pair_path)
        self.assertEqual((p.pending, p.b_digest, p.blocked), (None, "digest-of-the-step", ""))
        self.assertIsNone(self.written.load(self.pending.written_sha256))
        self.assertEqual(self.game.writes, [])
        # a return of the master is told plainly, and keeps the digest it has
        c = self.pending_ready(live, recipe="return_b")
        self.born(b_digest="old", pending=dataclasses.replace(self.pending, b_digest=None))
        c = self.controller()
        self.assertEqual(c.do_verify(self.status(), CURRENT), ("ok", [synctext.VERIFIED]))
        self.assertEqual(pair.load(self.pair_path).b_digest, "old")

    def test_verify_takes_both_photographs(self):
        live = stp.noisy(self.written_block, self.noise)
        c = self.pending_ready(live)
        self.assertEqual(c.do_verify(self.status(), CURRENT)[0], "ok")
        region, info = self.snaps.load_region("slave")
        self.assertEqual((region, info.date, info.save_sha256), (sstep.REGION, D(2026, 8, 25), SHA_S))
        self.assertEqual(self.snaps.info("slave").save_sha256, SHA_S)

    def test_missing_region_keeps_the_block_photograph(self):
        live = stp.noisy(self.written_block, self.noise)
        c = self.pending_ready(live)
        self.mon.region = None                           # zero or several regions found
        got = c.do_verify(self.status(), CURRENT)
        self.assertEqual(got, ("ok", [synctext.REGION_MISSING,
                                      synctext.transplant_done(names(), D(2026, 8, 25))]))
        self.assertEqual(self.snaps.load("slave")[0], live)
        self.assertIsNone(self.snaps.load_region("slave"))
        self.assertIsNone(pair.load(self.pair_path).pending)

    def test_verified_slave_transplant_stores_the_base(self):
        c = self.pending_ready(stp.noisy(self.written_block, self.noise))
        self.assertEqual(c.do_verify(self.status(), CURRENT)[0], "ok")
        p = pair.load(self.pair_path)
        self.assertEqual(p.base_sha256, hashlib.sha256(self.written_block).hexdigest())
        self.assertEqual(pair.base_store(self.written).load(p.base_sha256), self.written_block)
        self.assertIsNone(self.written.load(self.pending.written_sha256))   # the base stays
        # the master's step of a later click gets that base
        c = self.ctl(self.master, "master", self.before)
        none = steps.Step("none", None, gate.verdict([]))
        with mock.patch.object(steps, "master_step", return_value=none) as m_step:
            self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("nothing", []))
        self.assertEqual(m_step.call_args.args, (self.master, self.before, A, B, self.written_block))
        # a verified write of another recipe keeps the pair's base
        c = self.pending_ready(stp.noisy(self.written_block, self.noise), recipe="return_b")
        self.born(pending=self.pending, base_sha256="77" * 32)
        self.assertEqual(self.controller().do_verify(self.status(), CURRENT)[0], "ok")
        self.assertEqual(pair.load(self.pair_path).base_sha256, "77" * 32)

    def test_do_verify_lost_clears_the_pending(self):
        c = self.pending_ready(stp.noisy(self.before, self.noise))
        self.assertEqual(c.do_verify(self.status(), CURRENT), ("failed", [synctext.WRITE_LOST]))
        p = pair.load(self.pair_path)
        self.assertEqual((p.pending, p.blocked, p.b_digest), (None, "", "old"))
        self.assertIsNone(self.written.load(self.pending.written_sha256))
        self.assertIsNone(self.snaps.load("slave"))

    def test_do_verify_differs_blocks_with_the_backup_number(self):
        player = layout.player_off(5) + 0x30
        club = layout.club_off(stp.C) + 0x40
        c = self.pending_ready(stp.noisy(self.written_block, self.noise + [player, club]))
        text = synctext.blocked("reload_differs", names(), (2,), 12)
        self.assertEqual(c.do_verify(self.status(), CURRENT), ("failed", [text]))
        self.assertIn("la copia n. 12", text)
        p = pair.load(self.pair_path)
        self.assertEqual((p.blocked, p.blocked_detail, p.pending),
                         ("reload_differs", appsync.encode_detail((2,), 12), self.pending))
        self.assertIsNone(self.snaps.load("slave"))
        self.assertEqual(c.view(self.status(), CURRENT).blocked, text)

    # -- F-5 (ruling R72): coppia.json held by another program ------------------------------
    def test_a_stop_whose_pair_file_cannot_be_written_holds_and_reaches_the_disk_later(self):
        player = layout.player_off(5) + 0x30
        club = layout.club_off(stp.C) + 0x40
        c = self.pending_ready(stp.noisy(self.written_block, self.noise + [player, club]))
        text = synctext.blocked("reload_differs", names(), (2,), 12)
        with fio.held("coppia.json"):
            self.assertEqual(c.do_verify(self.status(), CURRENT), ("failed", [synctext.PAIR_NOT_SAVED]))
            self.assertEqual(c.pair.blocked, "reload_differs")         # the stop holds in memory
            p = pair.load(self.pair_path)
            self.assertEqual((p.blocked, p.pending), ("", self.pending))   # the disk: as before
            self.assertEqual(c.view(self.status(), CURRENT).blocked, synctext.PAIR_NOT_SAVED)
            # the next press tries again: still held, still the same stop, nothing else done
            self.assertEqual(c.preflight(self.status(), CURRENT),
                             appsync.Preflight((), stop=synctext.PAIR_NOT_SAVED))
            self.assertEqual(c.birth_preflight(self.status(), CURRENT).stop, synctext.PAIR_NOT_SAVED)
            self.assertEqual(c.do_verify(self.status(), CURRENT), ("failed", [synctext.PAIR_NOT_SAVED]))
        # the other program let go: the next action writes the stop decided, then tells it
        self.assertEqual(c.preflight(self.status(), CURRENT).stop, text)
        p = pair.load(self.pair_path)
        self.assertEqual((p.blocked, p.blocked_detail, p.pending),
                         ("reload_differs", appsync.encode_detail((2,), 12), self.pending))
        self.assertEqual((c.unsaved, c.pair), ("", p))
        self.assertEqual(c.view(self.status(), CURRENT).blocked, text)

    def test_a_failed_write_whose_stop_cannot_be_written_keeps_the_stop(self):
        c = self.slave_ready()
        slot = cfg().slave.slot
        self.game.write_ok = False
        with fio.held("coppia.json", after=1):      # the pending is recorded, the stop is not
            got = c.do_write(self.status(), frozenset(), CURRENT)
            self.assertEqual(got, ("failed", [synctext.write_refusal("write_failed", slot=slot),
                                              synctext.PAIR_NOT_SAVED]))
            self.assertEqual(c.pair.blocked, "write_failed")
            on_disk = pair.load(self.pair_path)
            self.assertEqual((on_disk.blocked, on_disk.pending.recipe), ("", "loop_slave"))
            writes = self.log.count("write_ranges")
            self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT),
                             ("failed", [synctext.PAIR_NOT_SAVED]))
            self.assertEqual(self.log.count("write_ranges"), writes)  # no second write
        self.assertEqual(c.retry_save(), "")
        p = pair.load(self.pair_path)
        self.assertEqual((p.blocked, p.blocked_detail, p.pending), (
            "write_failed", appsync.encode_detail((slot,)), on_disk.pending))
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT),
                         ("failed", [synctext.blocked("write_failed", names(), (slot,))]))

    def test_a_check_whose_pair_file_cannot_be_written_runs_again_at_the_next_start(self):
        live = stp.noisy(self.written_block, self.noise)
        c = self.pending_ready(live)
        with fio.held("coppia.json"):
            self.assertEqual(c.do_verify(self.status(), CURRENT), ("failed", [synctext.PAIR_NOT_SAVED]))
        self.assertIsNone(c.pair.pending)                                   # decided in memory
        self.assertEqual(pair.load(self.pair_path).pending, self.pending)   # not on disk
        self.assertEqual(self.written.load(self.pending.written_sha256), self.written_block)
        # DualML closed while the file was held: the next start finds the pending and checks again
        fresh = self.controller()
        self.assertEqual(fresh.unsaved, "")
        self.assertEqual(fresh.do_verify(self.status(), CURRENT)[0], "ok")
        self.assertIsNone(pair.load(self.pair_path).pending)

    def test_every_action_refuses_while_the_pair_file_is_not_written(self):
        # F-5b (R73 (6)): the guards of do_tables and do_born (and do_write, do_verify)
        c = self.slave_ready()
        with fio.held("coppia.json"):
            with self.assertRaises(fileio.Busy):
                c._set_pair(dataclasses.replace(c.pair, b_digest="decided"))
            stop = ("failed", [synctext.PAIR_NOT_SAVED])
            with mock.patch.object(proven, "TABLE_COPY", True):
                self.assertEqual(c.do_tables(self.status(), CURRENT), stop)
            self.assertEqual(c.do_born(CURRENT), stop)
            self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), stop)
            self.assertEqual(c.do_verify(self.status(), CURRENT), stop)
        self.assert_no_write()
        self.assertEqual(c.retry_save(), "")
        self.assertEqual(pair.load(self.pair_path).b_digest, "decided")

    def test_a_written_block_or_predump_that_cannot_be_read_now_is_no_reload_differs(self):
        # F-5b (R73 (2)): a store another program holds is a plain stop, the pending kept;
        # never "missing", which would block the pair reload_differs on disk
        cases = (("written", stp.noisy(self.written_block, self.noise),
                  lambda: self.written._path()),
                 ("predump", stp.noisy(self.before, self.noise),
                  lambda: os.path.join(self.dir, "predump", "%06d.bin.z" % self.pending.dump)))
        for name, live, path in cases:
            with self.subTest(store=name):
                c = self.pending_ready(live)
                r = fio.Reader(path(), deny_read=True)
                try:
                    with mock.patch.object(fileio.time, "sleep"):
                        got = c.do_verify(self.status(), CURRENT)
                finally:
                    r.done()
                self.assertEqual(got, ("failed", [synctext.FILE_UNREADABLE.format(
                    name=os.path.basename(path()), again=synctext.AGAIN_WINDOW)]))
                p = pair.load(self.pair_path)
                self.assertEqual((p.blocked, p.pending), ("", self.pending))
                self.assertEqual(c.unsaved, "")

    def test_a_written_block_held_after_a_verified_check_is_only_told(self):
        # F-5b (R73 (3)): the check is done and saved; a written block another program
        # holds stays behind (harmless), one plain line, no failure
        c = self.pending_ready(stp.noisy(self.written_block, self.noise))
        r = fio.Reader(self.written._path())
        try:
            with mock.patch.object(fileio.time, "sleep"):
                result, lines = c.do_verify(self.status(), CURRENT)
        finally:
            r.done()
        self.assertEqual(result, "ok")
        self.assertIn(synctext.FILE_NOT_REMOVED.format(name=os.path.basename(self.written._path())),
                      lines)
        self.assertIsNone(pair.load(self.pair_path).pending)

    def test_a_file_held_while_the_window_saves_is_waited_for(self):
        c = self.pending_ready(stp.noisy(self.written_block, self.noise))
        r = fio.Reader(self.pair_path, secs=0.5)            # a real reader, e.g. `syncstep stato`
        try:
            got = c.do_verify(self.status(), CURRENT)
        finally:
            r.done()
        self.assertEqual(got[0], "ok")
        self.assertIsNone(pair.load(self.pair_path).pending)

    def test_do_verify_not_reloaded_or_unreadable_keeps_the_pending(self):
        c = self.pending_ready(self.written_block)              # not saved and reloaded
        result, lines = c.do_verify(self.status(), CURRENT)
        self.assertEqual((result, lines), ("failed", [synctext.NOT_RELOADED]))
        with mock.patch.object(steps, "pending_state", side_effect=SyncError("block not whole")):
            result, lines = c.do_verify(self.status(), CURRENT)
        self.assertEqual(result, "failed")
        self.assertIn("block not whole", lines[0])
        self.mon.status = loaded("master")                      # another world found by the poll
        self.assertEqual(c.do_verify(loaded("slave"), CURRENT),
                         ("failed", [synctext.write_refusal("no_world")]))
        p = pair.load(self.pair_path)
        self.assertEqual((p.pending, p.blocked), (self.pending, ""))
        self.assertIsNone(self.snaps.load("slave"))

    def test_do_verify_without_the_written_block_blocks_with_the_copy(self):
        c = self.pending_ready(stp.noisy(self.written_block, self.noise))
        self.written.clear()                                    # the written block is gone
        text = synctext.blocked("reload_differs", names(), (0,), 12)
        self.assertEqual(c.do_verify(self.status(), CURRENT), ("failed", [text]))
        p = pair.load(self.pair_path)
        self.assertEqual((p.blocked, p.blocked_detail, p.pending),
                         ("reload_differs", appsync.encode_detail((0,), 12), self.pending))
        self.assertIn("ripristina la copia n. 12", text)

    def test_do_verify_without_the_predump_never_says_lost(self):
        live = stp.noisy(self.written_block, self.noise)
        c = self.pending_ready(live)
        os.remove(os.path.join(self.dir, "predump", "%06d.json" % self.pending.dump))
        self.assertEqual(c.do_verify(self.status(), CURRENT)[0], "ok")     # still verified
        c = self.pending_ready(stp.noisy(self.before, self.noise))         # would be "lost"
        os.remove(os.path.join(self.dir, "predump", "%06d.json" % self.pending.dump))
        result, lines = c.do_verify(self.status(), CURRENT)
        self.assertEqual(result, "failed")
        p = pair.load(self.pair_path)
        self.assertEqual((p.blocked, p.pending), ("reload_differs", self.pending))
        self.assertEqual(lines, [synctext.blocked("reload_differs", names(),
                                                  *appsync.decode_detail(p.blocked_detail))])
        # M1: nor when the world was not saved since the write (the written block, the
        # one standing for the block before it, reloaded)
        c = self.pending_ready(stp.noisy(self.written_block, self.noise))
        self.born(b_digest="old", pending=dataclasses.replace(self.pending, slot_sha256=SHA_S))
        os.remove(os.path.join(self.dir, "predump", "%06d.json" % self.pending.dump))
        result, lines = self.controller().do_verify(self.status(), CURRENT)
        self.assertEqual(result, "failed")
        self.assertNotIn(synctext.WRITE_LOST, lines)
        # R31 (A): it looks reloaded as written, and the save did not change
        self.assertEqual(pair.load(self.pair_path).blocked, "reload_not_saved")
        self.assertEqual(lines, [synctext.blocked("reload_not_saved", names(), (), 12)])

    # -- M1: verified only after the world was saved ---------------------------------------
    def test_pending_records_the_slot_sha(self):
        # the slot hash of the window's tracker, recorded with the pending before the first byte
        c = self.slave_ready()
        seen = []
        real = self.game.write_ranges

        def write_ranges(base, data, ranges):
            seen.append(pair.load(self.pair_path).pending.slot_sha256)
            return real(base, data, ranges)
        self.game.write_ranges = write_ranges
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT)[0], "ok")
        self.assertEqual(seen, [SHA_S])
        # the slot file being written (the tracker has no hash): not known
        c = self.slave_ready()
        self.assertEqual(c.do_write(self.status(), frozenset(), dict(CURRENT, slave=None))[0], "ok")
        self.assertIsNone(pair.load(self.pair_path).pending.slot_sha256)

    def test_not_saved_is_never_verified(self):
        live = stp.noisy(self.written_block, self.noise)
        c = self.pending_ready(live)
        self.born(b_digest="old", pending=dataclasses.replace(self.pending, slot_sha256=SHA_S))
        c = self.controller()
        # the slot file as it was at the write: no save, so no verified write. R31 (A): the
        # block looks reloaded as written: its own stop, no count of unexpected differences
        text = synctext.blocked("reload_not_saved", names(), (), 12)
        self.assertEqual(c.do_verify(self.status(), CURRENT), ("failed", [text]))
        p = pair.load(self.pair_path)
        self.assertEqual((p.blocked, p.blocked_detail, p.pending.written_sha256),
                         ("reload_not_saved", appsync.encode_detail((), 12),
                          self.pending.written_sha256))
        self.assertEqual(c.view(self.status(), CURRENT).blocked, text)
        self.assertIsNone(self.snaps.load("slave"))
        # saved since: verified
        self.born(b_digest="old", pending=dataclasses.replace(self.pending, slot_sha256=SHA_S))
        c = self.controller()
        self.assertEqual(c.do_verify(self.status(), SAVED)[0], "ok")
        self.assertEqual(self.snaps.info("slave").save_sha256, SAVED["slave"])

    def test_saved_is_never_lost(self):
        c = self.pending_ready(stp.noisy(self.before, self.noise))
        self.born(b_digest="old", pending=dataclasses.replace(self.pending, slot_sha256=SHA_S))
        c = self.controller()
        result, lines = c.do_verify(self.status(), SAVED)
        self.assertEqual(result, "failed")
        self.assertNotIn(synctext.WRITE_LOST, lines)
        # R31 (B): reloaded without the write, then saved: its own stop
        text = synctext.blocked("reload_reverted", names(), (), 12)
        self.assertEqual(lines, [text])
        p = pair.load(self.pair_path)
        self.assertEqual((p.blocked, p.blocked_detail, p.pending.written_sha256),
                         ("reload_reverted", appsync.encode_detail((), 12),
                          self.pending.written_sha256))
        self.assertEqual(c.view(self.status(), CURRENT).blocked, text)

    def test_check_pending_tells_the_two_reloads_apart(self):
        # R31: the codes of `check_pending`, shared by the window and `syncstep verifica`
        player = layout.player_off(5) + 0x30
        self.pending_ready(self.written_block)                  # the stores, the predump
        pend, dumps = self.pending, self.predumps
        number = pend.dump
        as_written = stp.noisy(self.written_block, self.noise)
        as_before = stp.noisy(self.before, self.noise)
        cases = [
            (as_written, False, "differs", "reload_not_saved"),     # (A)
            (as_before, True, "differs", "reload_reverted"),        # (B)
            (as_written, True, "verified", ""),
            (as_before, False, "lost", ""),
            (as_before, None, "lost", ""),
            (stp.noisy(self.before, self.noise + [player]), True, "differs", "reload_differs"),
            (stp.noisy(self.written_block, self.noise + [player]), False, "differs", "reload_differs"),
            (stp.noisy(self.written_block, self.noise + [player]), None, "differs", "reload_differs"),
        ]
        for live, saved_, state, code in cases:
            with self.subTest(saved=saved_, state=state, code=code):
                check = appsync.check_pending(pend, self.written, dumps, live, saved_)
                self.assertEqual((check.state, check.code), (state, code))
        # without the predump (B) cannot be told: the written block stands for it
        os.remove(os.path.join(self.dir, "predump", "%06d.json" % number))
        check = appsync.check_pending(pend, self.written, dumps, as_before, True)
        self.assertEqual((check.state, check.code), ("differs", "reload_differs"))
        check = appsync.check_pending(pend, self.written, dumps, as_written, False)
        self.assertEqual((check.state, check.code), ("differs", "reload_not_saved"))
        # the written block gone: nothing to tell
        self.written.clear()
        check = appsync.check_pending(pend, self.written, dumps, as_written, False)
        self.assertEqual((check.state, check.code), ("differs", "reload_differs"))

    def test_check_pending_names_the_time_state_reset(self):
        # R65 (F-1): the load's reset of byte 0x17894AA (time-state date behind the block's
        # date, reloaded 0x1D) is accepted and named in `notes`; the outcome is as without it
        w = self.written_block
        byte = layout.TIME_STATE_STOP_BYTE_OFF
        self.assertNotEqual(w[layout.TIME_STATE_DATE_OFF:layout.TIME_STATE_DATE_OFF + 4],
                            w[layout.DATE_OFF:layout.DATE_OFF + 4])
        self.assertNotEqual(w[byte], 0x1D)
        self.pending_ready(w)
        pend, dumps = self.pending, self.predumps
        player = layout.player_off(5) + 0x30

        def reset(block):
            out = bytearray(block)
            out[byte] = 0x1D
            return bytes(out)

        as_written = stp.noisy(w, self.noise)
        check = appsync.check_pending(pend, self.written, dumps, reset(as_written), True)
        self.assertEqual((check.state, check.code, check.notes), ("verified", "", (verify.TIME_STATE_RESET,)))
        check = appsync.check_pending(pend, self.written, dumps, as_written, True)
        self.assertEqual((check.state, check.notes), ("verified", ()))
        with_player = reset(stp.noisy(w, self.noise + [player]))
        check = appsync.check_pending(pend, self.written, dumps, with_player, True)
        self.assertEqual((check.state, check.code, check.unexpected, check.notes),
                         ("differs", "reload_differs", ((player, player + 1),), (verify.TIME_STATE_RESET,)))
        # the window: GO as without the reset, the note in the Registro (F-4) before the
        # last line
        c = self.pending_ready(reset(as_written))
        self.assertEqual(c.do_verify(self.status(), CURRENT),
                         ("ok", [synctext.TIME_STATE_RESET_NOTE,
                                 synctext.transplant_done(names(), D(2026, 8, 25))]))
        c = self.pending_ready(reset(as_written), recipe="return_b")
        self.assertEqual(c.do_verify(self.status(), CURRENT),
                         ("ok", [synctext.TIME_STATE_RESET_NOTE, synctext.VERIFIED]))
        # "differs": the note, then the stop as without it
        c = self.pending_ready(with_player)
        text = synctext.blocked("reload_differs", names(), (1,), 12)
        self.assertEqual(c.do_verify(self.status(), CURRENT),
                         ("failed", [synctext.TIME_STATE_RESET_NOTE, text]))
        self.assertEqual(pair.load(self.pair_path).blocked, "reload_differs")
        # without the reset: no note
        c = self.pending_ready(as_written)
        self.assertEqual(c.do_verify(self.status(), CURRENT),
                         ("ok", [synctext.transplant_done(names(), D(2026, 8, 25))]))

    def test_unknown_keeps_todays_order(self):
        # no slot hash recorded (a pending of before M1), or none read now: today's order
        live = stp.noisy(self.written_block, self.noise)
        for recorded, now in ((None, SAVED), (None, CURRENT), (SHA_S, dict(CURRENT, slave=None))):
            with self.subTest(recorded=recorded, now=now):
                c = self.pending_ready(stp.noisy(self.before, self.noise))
                self.born(b_digest="old", pending=dataclasses.replace(self.pending,
                                                                      slot_sha256=recorded))
                c = self.controller()
                self.assertEqual(c.do_verify(self.status(), now), ("failed", [synctext.WRITE_LOST]))
        c = self.pending_ready(live)
        self.assertEqual(c.do_verify(self.status(), CURRENT)[0], "ok")

    def test_resume_after_kill_without_save_says_lost(self):
        # a write whose ranges lie only in sec 6 bytes; DualML killed after it; the
        # user reloads without saving: never "verified"
        c = self.slave_ready()
        only = stp.noisy(self.slave, [layout.player_off(7) + layout.PLAYER_FLAGS_REL])
        step = steps.Step(steps.LOOP_SLAVE, only, gate.verdict([]))
        real = self.game.write_ranges

        def write_then_die(base, data, ranges):
            real(base, data, ranges)
            raise Died()
        self.game.write_ranges = write_then_die
        with mock.patch.object(steps, "slave_step", return_value=step), self.assertRaises(Died):
            c.do_write(self.status(), frozenset(), CURRENT)
        reloaded = stp.noisy(self.slave, [layout.POINTER[0] + 2])
        self.assertEqual(steps.pending_state(only, self.slave, reloaded), "verified")   # today's
        self.game.memory[BASE] = reloaded
        fresh = self.controller()
        self.assertEqual(fresh.preflight(self.status(), CURRENT).stages,
                         (syncchain.Stage("verify", "slave"),))
        self.assertEqual(fresh.do_verify(self.status(), CURRENT), ("failed", [synctext.WRITE_LOST]))
        p = pair.load(self.pair_path)
        self.assertEqual((p.pending, p.blocked, p.base_sha256), (None, "", None))
        self.assertIsNone(self.snaps.load("slave"))

    def test_controller_built_with_a_pending_on_disk_asks_for_the_step(self):
        c = self.slave_ready()
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT)[0], "ok")
        # DualML closed and opened again: a new controller on the same folder
        fresh = self.controller()
        self.assertEqual(fresh.view(self.status(), CURRENT),
                         advisor.SyncView(world="slave", text=synctext.SYNC_NEEDED, step_needed=True))
        self.assertEqual(fresh.preflight(self.status(), CURRENT).stages,
                         (syncchain.Stage("reload", "slave"), syncchain.Stage("verify", "slave")))
        # saved and reloaded meanwhile: only the check, which then finds it good
        self.game.memory[BASE] = stp.noisy(self.expected, self.noise)
        self.assertEqual(fresh.preflight(self.status(), CURRENT).stages,
                         (syncchain.Stage("verify", "slave"),))
        self.assertEqual(fresh.do_verify(self.status(), saved("slave"))[0], "ok")
        self.assertIsNone(pair.load(self.pair_path).pending)

    # -- ruling R10: the base follows a restore --------------------------------------------
    def listing(self, *numbers):
        """The backups the store lists now (newest first)."""
        self.backups.list = lambda: [types.SimpleNamespace(number=n) for n in numbers]

    def transplant_verified(self, previous):
        """A verified slave transplant (its copy n. 12) over a pair whose base was
        `previous` (copy n. 5); the controller."""
        c = self.pending_ready(stp.noisy(self.written_block, self.noise))
        prev = pair.base_store(self.written).save(previous)
        self.born(b_digest="old", pending=self.pending, base_sha256=prev, bases=((5, prev),))
        c = self.controller()
        self.assertEqual(c.do_verify(self.status(), CURRENT)[0], "ok")
        p = pair.load(self.pair_path)
        self.assertEqual((p.base_sha256, p.bases),
                         (sha(self.written_block), ((5, prev), (12, sha(self.written_block)))))
        return c

    def test_a_restore_of_the_last_copy_undoes_the_ai_moves_against_the_base_before(self):
        master, slave, previous = aimoves_t.ai_world()
        c = self.transplant_verified(previous)
        c.restored(12)                                # the copy made before the transplant
        self.assertEqual(pair.load(self.pair_path).base_sha256, sha(previous))
        # the master's AI moved B's players: undone, not `ai_move_no_base`
        c = self.ctl(master, "master", slave)
        result, lines = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual(result, "ok")
        self.assertIn(synctext.finding(gate.Finding("ai_undone", gate.NOTE, (88, "arrival", B, stp.C)),
                                       c._names(master)), lines)
        undone = steps.master_step(master, slave, A, B, previous)
        self.assertEqual(self.game.memory[BASE], undone.block)

    def test_a_restore_older_than_every_base_or_unknown_stops_ai_move_no_base(self):
        master, slave, previous = aimoves_t.ai_world()
        for version in (5, 2, None):
            with self.subTest(version=version):
                c = self.transplant_verified(previous)
                c.restored(version)
                self.assertIsNone(pair.load(self.pair_path).base_sha256)
                c = self.ctl(master, "master", slave)
                stop = synctext.finding(gate.Finding("ai_move_no_base", gate.STOP, (2,)),
                                        block_names(master))
                self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("failed", [stop]))
                self.assertEqual(self.game.writes, [])

    def test_a_restore_two_transplants_back_gives_the_base_before_that(self):
        master, slave, previous = aimoves_t.ai_world()
        c = self.transplant_verified(previous)
        older = pair.base_store(self.written).save(master)
        p = pair.load(self.pair_path)
        self.born(b_digest="old", base_sha256=p.base_sha256, bases=((3, older),) + p.bases)
        c = self.controller()
        self.listing(14, 13, 12, 5, 4)
        c.restored(5)
        p = pair.load(self.pair_path)
        # 6..14 are copies of the world left behind; 14 the newest after the restore
        self.assertEqual((p.base_sha256, p.bases), (older, ((3, older), (5, None), (14, older))))
        self.assertEqual(c._base(), master)

    def test_a_one_slot_restore_of_a_copy_older_than_the_transplant_gives_no_base(self):
        # R16: «Recupera slot» of copy 12 (before the transplant): the other world was not
        # restored, its base is not known; the next AI move stops
        master, slave, previous = aimoves_t.ai_world()
        c = self.transplant_verified(previous)
        self.listing(14, 13, 12)
        c.restored(12, partial=True)
        p = pair.load(self.pair_path)
        self.assertEqual((p.base_sha256, p.bases[-2:]), (None, ((12, None), (14, None))))
        c = self.ctl(master, "master", slave)
        stop = synctext.finding(gate.Finding("ai_move_no_base", gate.STOP, (2,)), c._names(master))
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("failed", [stop]))
        self.assertEqual(self.game.writes, [])

    def test_a_one_slot_restore_of_the_latest_copy_keeps_the_base(self):
        # R16: a failed write (its copy 14 made after the transplant), then «Recupera slot»
        # of copy 14: no base dropped, the base stays
        master, slave, previous = aimoves_t.ai_world()
        c = self.transplant_verified(previous)
        self.listing(15, 14, 13, 12)
        c.restored(14, partial=True)
        p = pair.load(self.pair_path)
        self.assertEqual(p.base_sha256, sha(self.written_block))
        self.assertEqual(c._base(), self.written_block)
        # a full restore of copy 12 is unchanged: the base before it
        c = self.transplant_verified(previous)
        c.restored(12)
        self.assertEqual(c._base(), previous)

    def test_storing_a_base_prunes_the_bases_no_copy_needs(self):
        master, slave, previous = aimoves_t.ai_world()
        c = self.pending_ready(stp.noisy(self.written_block, self.noise))
        prev = pair.base_store(self.written).save(previous)
        self.born(b_digest="old", pending=self.pending, base_sha256=prev, bases=((5, prev),))
        c = self.controller()
        self.listing(13)                              # copies 1..12 rotated away
        self.assertEqual(c.do_verify(self.status(), CURRENT)[0], "ok")
        p = pair.load(self.pair_path)
        self.assertEqual(p.bases, ((12, sha(self.written_block)),))
        self.assertEqual(os.listdir(os.path.join(self.dir, "sync")),
                         ["base-%s.bin.z" % sha(self.written_block)])

    def test_a_write_with_no_new_copy_records_the_newest_copy(self):
        # the save files already had their copy (n. 7): the base's version is that copy
        c = self.slave_ready()
        self.backups.none = True
        self.listing(7, 6)
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT)[0], "ok")
        self.assertEqual(pair.load(self.pair_path).pending.version, 7)

    # -- Task 9: the master's tables copied after the transplant ---------------------------
    def tables_ready(self, master_region, live_region, region_sha=None, **game_kw):
        """The slave's transplant written (its pending on disk), the live region
        `live_region` in the game, the master's region photographed with the hash
        `region_sha` (default: its photograph's save file)."""
        self.master, self.slave = sstep.slave_go()
        self.born(b_digest=overlay.club_digest(self.slave, B))
        self.expected = bytes(transplant.loop_slave(self.master, self.slave, A, B).block)
        game = RegionGame([], self.slave, live_region)
        c = self.ctl(self.slave, "slave", self.master, game=game)
        game.log = self.log
        self.snaps.save_region("master", master_region, blockmap.current_date(self.master),
                               region_sha or CURRENT["master"])
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT)[0], "ok")
        for name, value in game_kw.items():          # the game as the tables find it
            setattr(game, name, list(value) if isinstance(value, list) else value)
        self.log.clear()
        self.backups.created.clear()
        self.block_pending = pair.load(self.pair_path).pending
        return c

    def tables_stores(self):
        root = os.path.join(self.dir, "sync")
        return (pair.WrittenStore(root, "tabelle.bin.z", size=layout.REGION_SIZE),
                pair.WrittenStore(root, "tabelle_prima.bin.z", size=layout.REGION_SIZE))

    def assert_no_region_write(self, live_region):
        self.assertEqual(self.game.region_writes, [])
        self.assertNotIn("write_region_ranges", self.log)
        self.assertEqual(self.game.memory[REGION_BASE], live_region)
        # the pair as the block write left it: the transplant's pending, no tables
        self.assertEqual(pair.load(self.pair_path).pending, self.block_pending)
        self.assertEqual(pair.load(self.pair_path).blocked, "")

    @golden.needs("tables_copy_s14")
    def test_do_tables_writes_the_rule_and_records_the_pending(self):
        case = golden.case("tables_copy_s14")
        master_region, live_region = golden.load(case["master"]), golden.load(case["live_before"])
        written = golden.load(case["written"])
        c = self.tables_ready(master_region, live_region)
        with mock.patch.object(proven, "TABLE_COPY", True):
            got = c.do_tables(self.status(), CURRENT)
        n = synctext.finding(gate.Finding("tables_copied", gate.NOTE, (111,)), names())
        self.assertEqual(got, ("ok", [n]))
        self.assertIn("(111 competizioni)", n)
        # the region in the game is the one the rule writes, byte for byte
        self.assertEqual(self.game.memory[REGION_BASE], written)
        # the region read for the copy, then the gate's two readings and (ruling R23) the
        # slave polled again right before the write
        self.assertEqual(self.log, ["poll", "region", "region", "menu", "backup create", "region", "menu",
                                    "poll", "write_region_ranges", "read_region"])
        copied = sorted(v.index for v in standings.plan_copy(master_region, live_region)
                        if v.verdict == standings.COPY)
        self.assertEqual(len(copied), 111)
        offs = [layout.table_block_off(k) for k in copied]
        self.assertEqual(self.game.region_writes,
                         [(REGION_BASE, [(o, o + layout.TABLE_BLOCK_STRIDE) for o in offs])])
        # the pending of the block write gains the tables; the written region and the
        # whole region before the write are on disk
        p = pair.load(self.pair_path)
        self.assertEqual(p.pending, dataclasses.replace(self.block_pending, region_sha256=sha(written),
                                                        region_blocks=tuple(copied)))
        tables, before = self.tables_stores()
        self.assertEqual(tables.load(sha(written)), written)
        self.assertEqual(before.load(sha(live_region)), live_region)
        self.assertEqual(c.pair, p)
        # a second copy over the one written is refused
        with mock.patch.object(proven, "TABLE_COPY", True):
            self.assertEqual(c.do_tables(self.status(), CURRENT)[0], "failed")
        self.assertEqual(len(self.game.region_writes), 1)

    def test_do_tables_notes_and_nothing(self):
        master_region, live_region, out = tables_pair()
        c = self.tables_ready(master_region, live_region)
        with mock.patch.object(proven, "TABLE_COPY", True):
            got = c.do_tables(self.status(), CURRENT)
        # COPY 3, 5, 7; COPY_DIR 9 and SKIP 11 have no place in the slave
        self.assertEqual(got, ("ok", [synctext.finding(gate.Finding("tables_copied", gate.NOTE, (3,)), names()),
                                      synctext.finding(gate.Finding("tables_not_copied", gate.NOTE, (2,)),
                                                       names())]))
        self.assertEqual(self.game.memory[REGION_BASE], out)
        self.assertEqual(pair.load(self.pair_path).pending.region_blocks, (3, 5, 7))
        # the slave already holds the master's tables: nothing written, no copy made
        os.remove(os.path.join(self.dir, "sync", "tabelle_prima.bin.z"))
        c = self.tables_ready(master_region, out)
        with mock.patch.object(proven, "TABLE_COPY", True):
            got = c.do_tables(self.status(), CURRENT)
        self.assertEqual(got, ("nothing", [synctext.finding(
            gate.Finding("tables_not_copied", gate.NOTE, (2,)), names())]))
        self.assert_no_region_write(out)
        self.assertEqual(self.backups.created, [])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "sync", "tabelle_prima.bin.z")))

    def test_do_tables_without_the_masters_region_photograph_writes_nothing(self):
        master_region, live_region, _out = tables_pair()
        note = synctext.finding(gate.Finding("tables_no_photo", gate.NOTE), names())
        c = self.tables_ready(master_region, live_region, region_sha=SHA_OLD)
        with mock.patch.object(proven, "TABLE_COPY", True):
            self.assertEqual(c.do_tables(self.status(), CURRENT), ("nothing", [note]))
        self.assert_no_region_write(live_region)

    def test_do_tables_refusals_write_no_region_byte(self):
        # Review Focus 2: the region not found, moved, changed; the switch off; the world changed
        master_region, live_region, _out = tables_pair()
        other = bytearray(live_region)
        other[layout.table_block_off(3) + 0x100] ^= 0xFF
        # ruling R24 (a): after a refusal, what to do with the transplant written
        skipped = [synctext.TABLES_SKIPPED]

        def unreadable():
            raise OSError("lettura")
        cases = {
            # ruling R22: the region's own line, at the copy's read and at the gate's
            "not found": ({"regions": [None]}, [synctext.TABLES_NO_REGION]),
            "not found by the gate": ({"regions": [(REGION_BASE, live_region), None]},
                                      [synctext.TABLES_NO_REGION]),
            # ruling R21: moved with the same bytes before the gate's first reading
            "moved before the gate": ({"regions": [(REGION_BASE, live_region),
                                                   (REGION_BASE + 0x10000, live_region)]},
                                      [synctext.write_refusal("changed")] + skipped),
            "moved": ({"regions": [(REGION_BASE, live_region)] * 2 + [(REGION_BASE + 0x10000, live_region)]},
                      [synctext.write_refusal("changed")] + skipped),
            "changed after the copy": ({"regions": [(REGION_BASE, live_region)] * 2
                                                   + [(REGION_BASE, bytes(other))]},
                                       [synctext.write_refusal("changed")] + skipped),
            "menu": ({"menus": [menustate.UNKNOWN]}, [synctext.write_refusal("menu")] + skipped),
            "technical": ({"region": unreadable},
                          [synctext.finding(gate.Finding("sync_error", gate.STOP, ("lettura",)),
                                            names())] + skipped),
        }
        for name, (kw, lines) in cases.items():
            with self.subTest(name):
                c = self.tables_ready(master_region, live_region, **kw)
                with mock.patch.object(proven, "TABLE_COPY", True):
                    self.assertEqual(c.do_tables(self.status(), CURRENT), ("failed", lines))
                self.assert_no_region_write(live_region)
        # the safety copy not made
        c = self.tables_ready(master_region, live_region)
        self.backups.exc = OSError("unità assente")
        with mock.patch.object(proven, "TABLE_COPY", True):
            self.assertEqual(c.do_tables(self.status(), CURRENT),
                             ("failed", [synctext.write_refusal("safety", "unità assente")] + skipped))
        self.assert_no_region_write(live_region)
        # switched off: refused before anything is read
        c = self.tables_ready(master_region, live_region)
        with mock.patch.object(proven, "TABLE_COPY", False):
            result, lines = c.do_tables(self.status(), CURRENT)
        self.assertEqual((result, self.log), ("failed", []))
        self.assertNotIn(synctext.TABLES_SKIPPED, lines)
        self.assert_no_region_write(live_region)
        # the slave no longer holds the block just written (saved and reloaded meanwhile)
        c = self.tables_ready(master_region, live_region)
        self.game.memory[BASE] = stp.noisy(self.expected, self.noise)
        with mock.patch.object(proven, "TABLE_COPY", True):
            self.assertEqual(c.do_tables(self.status(), CURRENT),
                             ("failed", [synctext.write_refusal("changed")] + skipped))
        self.assert_no_region_write(live_region)
        # another world found by the poll: the slave's transplant is not what is loaded
        c = self.tables_ready(master_region, live_region)
        self.mon.status = loaded("master")
        with mock.patch.object(proven, "TABLE_COPY", True):
            self.assertEqual(c.do_tables(loaded("slave"), CURRENT),
                             ("failed", [synctext.write_refusal("no_world")]))
        self.assert_no_region_write(live_region)

    def test_do_tables_block_reloaded_inside_the_gate_writes_no_region_byte(self):
        # ruling R23: the slave's own save reloaded after the safety copy gives back the
        # same region at the same base, but not the transplant
        master_region, live_region, _out = tables_pair()
        c = self.tables_ready(master_region, live_region)
        create = self.backups.create

        def reload_meanwhile(reason):
            self.game.memory[BASE] = stp.noisy(self.slave, self.noise)
            return create(reason)
        self.backups.create = reload_meanwhile
        with mock.patch.object(proven, "TABLE_COPY", True):
            got = c.do_tables(self.status(), CURRENT)
        self.assertEqual(got, ("failed", [synctext.write_refusal("changed"), synctext.TABLES_SKIPPED]))
        self.assert_no_region_write(live_region)
        # the slave polled again right before the write, after the gate's second reading
        self.assertEqual(self.log, ["poll", "region", "region", "menu", "backup create", "region",
                                    "menu", "poll"])

    def test_do_tables_write_failed_blocks_the_pair(self):
        master_region, live_region, _out = tables_pair()
        c = self.tables_ready(master_region, live_region, region_ok=False)
        slot = cfg().slave.slot
        with mock.patch.object(proven, "TABLE_COPY", True):
            got = c.do_tables(self.status(), CURRENT)
        self.assertEqual(got, ("failed", [synctext.write_refusal("write_failed", slot=slot)]))
        p = pair.load(self.pair_path)
        self.assertEqual((p.blocked, p.blocked_detail), ("write_failed", appsync.encode_detail((slot,))))
        # recorded before the first byte: the pending names the tables
        self.assertEqual(p.pending.region_blocks, (3, 5, 7))

    def test_a_click_in_the_slave_plans_and_runs_the_tables(self):
        # ruling R24 (b): a transplant written by a click in the slave (a manual load, a
        # retry after a failed chain, after WRITE_LOST) is followed by the tables too
        master_region, live_region, out = tables_pair()
        self.master, self.slave = sstep.slave_go()
        self.born(b_digest=overlay.club_digest(self.slave, B))
        game = RegionGame([], self.slave, live_region)
        c = self.ctl(self.slave, "slave", self.master, game=game)
        game.log = self.log
        self.snaps.save_region("master", master_region, blockmap.current_date(self.master),
                               CURRENT["master"])
        stay = giro.Move("slave", "b_match_first", True, None, None)
        with mock.patch.object(giro, "next_move", return_value=stay):
            # switched off: no tables
            with mock.patch.object(proven, "TABLE_COPY", False):
                self.assertEqual(c.preflight(self.status(), CURRENT),
                                 appsync.Preflight(syncchain.plan("slave", "slave", True)))
            with mock.patch.object(proven, "TABLE_COPY", True):
                pre = c.preflight(self.status(), CURRENT)
                self.assertEqual(pre, appsync.Preflight(syncchain.plan("slave", "slave", True,
                                                                       tables_here=True)))
                chain = syncchain.Chain(pre.stages)
                self.assertEqual(c.do_write(self.status(), pre.accepted, CURRENT)[0], "ok")
                chain.done("ok")
                self.assertEqual(chain.current(), syncchain.Stage(syncchain.TABLES, "slave"))
                got = c.do_tables(self.status(), CURRENT)
        self.assertEqual(got[0], "ok")
        chain.done(got[0])
        self.assertEqual(chain.current(), syncchain.Stage(syncchain.RELOAD, "slave"))
        self.assertEqual(self.game.memory[REGION_BASE], out)
        self.assertEqual(pair.load(self.pair_path).pending.region_blocks, (3, 5, 7))
        # without the master's region photograph of its save now: the note, no tables
        self.snaps.save_region("master", master_region, blockmap.current_date(self.master), SHA_OLD)
        self.born(b_digest=overlay.club_digest(self.slave, B))
        self.game.memory[BASE] = self.slave
        c = self.controller()
        note = synctext.finding(gate.Finding("tables_no_photo", gate.NOTE), names())
        with mock.patch.object(giro, "next_move", return_value=stay), \
                mock.patch.object(proven, "TABLE_COPY", True):
            pre = c.preflight(self.status(), CURRENT)
        self.assertEqual(pre, appsync.Preflight(syncchain.plan("slave", "slave", True), notes=(note,)))

    def tables_verify_ready(self, live_region, region_blocks=(3, 5, 7)):
        """A pending transplant with the tables written (`tables_pair`), saved and
        reloaded: the live block verifies, the live region is `live_region`."""
        _master, _before, out = tables_pair()
        c = self.pending_ready(stp.noisy(self.written_block, self.noise))
        tables, _before_store = self.tables_stores()
        self.pending = dataclasses.replace(self.pending, region_sha256=tables.save(out),
                                           region_blocks=region_blocks)
        self.born(b_digest="old", pending=self.pending)
        self.mon.region = (REGION_BASE, live_region)
        return self.controller(), out

    def test_do_verify_checks_the_copied_blocks(self):
        _master, before, out = tables_pair()
        c, out = self.tables_verify_ready(out)
        got = c.do_verify(self.status(), CURRENT)
        self.assertEqual(got, ("ok", [synctext.transplant_done(names(), D(2026, 8, 25), tables=True)]))
        p = pair.load(self.pair_path)
        self.assertEqual((p.pending, p.blocked), (None, ""))
        self.assertIsNone(self.tables_stores()[0].load(sha(out)))           # cleared
        self.assertEqual(self.snaps.load_region("slave")[0], out)            # photographed
        # one byte different in a copied block: blocked, the copy of the pending to restore
        changed = bytearray(out)
        changed[layout.table_block_off(5) + 0x700] ^= 0x01
        c, out = self.tables_verify_ready(bytes(changed))
        text = synctext.blocked("tables_differ", names(), (), 12)
        self.assertEqual(c.do_verify(self.status(), CURRENT), ("failed", [text]))
        p = pair.load(self.pair_path)
        self.assertEqual((p.blocked, p.blocked_detail, p.pending),
                         ("tables_differ", appsync.encode_detail((), 12), self.pending))
        self.assertIn("ripristina la copia n. 12", text)
        self.assertEqual(c.view(self.status(), CURRENT).blocked, text)
        # a byte outside the copied blocks is the game's: not compared
        elsewhere = bytearray(out)
        for at in (layout.table_block_off(9) + 0x10, layout.REGION_DIR_OFF + 0x40,
                   layout.table_block_off(layout.TABLE_BLOCKS_WRITABLE) + 4):
            elsewhere[at] ^= 0x01
        c, out = self.tables_verify_ready(bytes(elsewhere))
        self.assertEqual(c.do_verify(self.status(), CURRENT)[0], "ok")
        # the written region gone: nothing to check against, blocked
        c, out = self.tables_verify_ready(out)
        self.tables_stores()[0].clear()
        self.assertEqual(c.do_verify(self.status(), CURRENT), ("failed", [text]))
        # ruling R19: the region not found after the reload (zero or several) blocks,
        # with the copy to restore; ruling R25: with its own code and text
        c, out = self.tables_verify_ready(out)
        self.mon.region = None
        unchecked = synctext.blocked("tables_unchecked", names(), (), 12)
        self.assertEqual(c.do_verify(self.status(), CURRENT), ("failed", [unchecked]))
        p = pair.load(self.pair_path)
        self.assertEqual((p.blocked, p.blocked_detail, p.pending),
                         ("tables_unchecked", appsync.encode_detail((), 12), self.pending))
        self.assertEqual(c.view(self.status(), CURRENT).blocked, unchecked)
        self.assertIn("non si trovano in memoria", unchecked)

    def test_tables_check_tells_not_found_from_differs(self):
        _master, _before, out = tables_pair()
        tables, _before_store = self.tables_stores()
        pend = pair.Pending("slave", "loop_slave", "0" * 64, 1, 12, None,
                            region_sha256=tables.save(out), region_blocks=(3, 5, 7))
        self.assertEqual(appsync.tables_check(pend, tables, (REGION_BASE, out)), "ok")
        self.assertEqual(appsync.tables_check(pend, tables, None), "not_found")
        changed = bytearray(out)
        changed[layout.table_block_off(5)] ^= 0x01
        self.assertEqual(appsync.tables_check(pend, tables, (REGION_BASE, bytes(changed))), "differs")

    def test_do_verify_lost_clears_the_tables_too(self):
        _master, _before, out = tables_pair()
        c, out = self.tables_verify_ready(out)
        self.game.memory[BASE] = stp.noisy(self.before, self.noise)     # never saved
        self.assertEqual(c.do_verify(self.status(), CURRENT), ("failed", [synctext.WRITE_LOST]))
        self.assertIsNone(pair.load(self.pair_path).pending)
        self.assertIsNone(self.tables_stores()[0].load(sha(out)))

    # -- I3: the master's cup-hole check after the placement it would make ----------------
    def test_a_hole_the_masters_step_fills_lets_the_step_write_the_placement(self):
        master, slave = (bytes(x) for x in giro_t.returned_tie_pair(D(2026, 9, 3)))
        self.born()
        c = self.ctl(master, "master", slave)
        view = c.view(self.status(), CURRENT)
        self.assertEqual((view.blocked, view.step_needed), ("", True))
        step = steps.master_step(master, slave, A, B)
        self.assertEqual(step.recipe, "place_cup")
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT)[0], "ok")
        self.assertEqual(self.game.memory[BASE], step.block)

    # -- ruling R11: AI moves seen by the slave's step at an equal date --------------------
    def test_ai_moves_seen_by_the_slave_step_block_the_slave(self):
        master, slave, base = aimoves_t.ai_world()
        self.ctl(slave, "slave", master)
        self.born(b_digest=overlay.club_digest(slave, B),
                  base_sha256=pair.base_store(self.written).save(base))
        c = self.controller()
        text = synctext.finding(gate.Finding("ai_moves_to_undo", gate.STOP, (2,)), c._names(master))
        # the slave is the world to be in: a real stop, not "no transplant now"
        to_slave = giro.Move("slave", "b_match_first", True, None, None)
        with mock.patch.object(giro, "next_move", return_value=to_slave):
            view = c.view(self.status(), CURRENT)
            pre = c.preflight(self.status(), CURRENT)
        self.assertEqual(view, advisor.SyncView(world="slave", blocked=text))
        self.assertEqual(pre, appsync.Preflight((), stop=text))
        # a write refuses it
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("failed", [text]))
        self.assertEqual(self.game.writes, [])


# -- birth of the pair (Task 14) -----------------------------------------------------

    # -- T14, Task 18: the season chain -------------------------------------------------------
    def season_move(self, reason, world="slave"):
        return giro.Move(world, reason, False, None, None)

    def season_ctl(self, role, reason):
        """A controller whose turn rule is in the season move `reason` (the rows themselves are
        giro's own tests), the step recipes mocked to give `self.written_block`."""
        live, other = (self.before, self.master) if role == "slave" else (self.master, self.before)
        self.born(b_digest="old", base_sha256="e" * 64)
        return self.ctl(live, role, other)

    def test_do_write_runs_the_season_step_of_the_world_the_move_names(self):
        c = self.season_ctl("slave", "season_transplant")
        step = steps.Step(steps.SEASON_SLAVE, self.written_block, gate.verdict([]))
        with mock.patch.object(giro, "season_move", return_value=self.season_move("season_transplant")), \
                mock.patch.object(steps, "season_step", return_value=step) as season_step, \
                mock.patch.object(steps, "slave_step", side_effect=AssertionError("the loop ran")):
            got = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual(got[0], "ok", got)
        self.assertEqual(season_step.call_args.args[:5], (self.master, self.before, A, B, None))
        pend = pair.load(self.pair_path).pending
        self.assertEqual((pend.role, pend.recipe), ("slave", "season_slave"))
        self.assertEqual(pend.b_digest, overlay.club_digest(self.written_block, B))   # B is the master's

    def test_do_write_of_the_carry_is_the_masters_and_the_slave_holds(self):
        reason = self.season_move("season_carry", "master")
        c = self.season_ctl("master", "season_carry")
        carried = bytearray(self.master)
        carried[layout.player_off(5) + 0x20] ^= 1                  # a master block that differs
        step = steps.Step(steps.SEASON_CARRY, bytes(carried), gate.verdict([]))
        with mock.patch.object(giro, "season_move", return_value=reason), \
                mock.patch.object(steps, "season_carry_step", return_value=step) as carry:
            got = c.do_write(self.status("master"), frozenset(), CURRENT)
        self.assertEqual(got[0], "ok", got)
        self.assertEqual(pair.load(self.pair_path).pending.recipe, "season_carry")
        self.assertEqual(carry.call_args.args[:4], (self.master, self.before, A, B))
        # the slave loaded in the same move: the loop's own step (a hold), never the carry
        c = self.season_ctl("slave", "season_carry")
        none = steps.Step("none", None, gate.verdict([]))
        with mock.patch.object(giro, "season_move", return_value=reason), \
                mock.patch.object(steps, "season_carry_step", side_effect=AssertionError("wrong world")), \
                mock.patch.object(steps, "slave_step", return_value=none):
            self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("nothing", []))

    def test_a_blocked_season_move_runs_no_season_step(self):
        c = self.season_ctl("slave", "")
        blocked = giro.Move("master", "", False, None, None, "season_change_unproven")
        none = steps.Step("none", None, gate.verdict([]))
        with mock.patch.object(giro, "season_move", return_value=blocked), \
                mock.patch.object(steps, "season_step", side_effect=AssertionError("blocked move")), \
                mock.patch.object(steps, "slave_step", return_value=none):
            self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("nothing", []))

    def test_m7_do_write_with_the_switch_off_runs_no_season_step_and_writes_nothing(self):
        """T14 fix round, m7 (mutant M16): the real turn rule, not a mock. Both worlds at 01/07 and a
        base of the old season: with `proven.SEASON_CHANGE` off the move is blocked, so `do_write`
        takes the loop's step and neither season step runs."""
        master, slave, base = bytearray(self.master), bytearray(self.before), bytearray(self.before)
        syncfake.set_date(master, D(2027, 7, 1))
        syncfake.set_date(slave, D(2027, 7, 1))
        syncfake.set_date(base, D(2027, 6, 30))
        none = steps.Step("none", None, gate.verdict([]))
        for role in ("master", "slave"):
            with self.subTest(role=role):
                live, other = (bytes(master), bytes(slave)) if role == "master" else (bytes(slave), bytes(master))
                self.born(b_digest="old", base_sha256="e" * 64)
                c = self.ctl(live, role, other)
                armed = giro.season_move(bytes(master), bytes(slave), A, B, bytes(base), season_change=True)
                self.assertEqual((armed.reason, armed.blocked), ("season_transplant", ""))   # the switch alone holds it
                with mock.patch.object(proven, "SEASON_CHANGE", False), \
                        mock.patch.object(appsync.SyncController, "_base", return_value=bytes(base)), \
                        mock.patch.object(steps, "season_step", side_effect=AssertionError("season step")), \
                        mock.patch.object(steps, "season_carry_step", side_effect=AssertionError("season carry")), \
                        mock.patch.object(steps, "season_master_step", side_effect=AssertionError("master leg")), \
                        mock.patch.object(steps, "master_step", return_value=none), \
                        mock.patch.object(steps, "slave_step", return_value=none):
                    got = c.do_write(self.status(role), frozenset(), CURRENT)
                self.assertEqual(got, ("nothing", []))
                self.assertEqual(self.game.writes, [])

    def test_n1_a_season_step_with_nothing_to_write_in_the_other_world_says_it_in_italian(self):
        c = self.season_ctl("master", "season_transplant")
        none = steps.Step(steps.NONE, None, gate.verdict([]))
        with mock.patch.object(giro, "next_move", return_value=self.season_move("season_transplant")), \
                mock.patch.object(steps, "season_step", return_value=none):
            got = c.preflight(self.status("master"), CURRENT)
        self.assertEqual(got.stages, ())
        self.assertIn("non ha niente da scrivere", got.stop)
        self.assertNotIn("has nothing to write", got.stop)

    def test_n3_with_new_base_and_no_store_clears_the_after_change_flag_too(self):
        p = pair.with_base(pair.Pair(a=A, b=B, born=True), "e" * 64, 9, date=D(2027, 7, 1), after_change=True)
        q = appsync.with_new_base(p, None, b"", None, backups=None)
        self.assertEqual((q.base_sha256, q.base_date, q.base_after_change), (None, None, False))

    def test_n6_the_view_runs_the_season_step_only_in_its_own_world(self):
        """T14 fix round, n6 (mutant M20): the carry is the master's step, the transplant the slave's;
        the other world loaded gets no season step in the view."""
        for reason, own, other in (("season_carry", "master", "slave"), ("season_transplant", "slave", "master")):
            for loaded in (own, other):
                with self.subTest(reason=reason, loaded=loaded):
                    c = self.season_ctl(loaded, reason)
                    live = self.master if loaded == "master" else self.before
                    none = steps.Step("none", None, gate.verdict([]))
                    move = self.season_move(reason, own)
                    with mock.patch.object(giro, "next_move", return_value=move), \
                            mock.patch.object(steps, "season_step", return_value=none) as season, \
                            mock.patch.object(steps, "season_carry_step", return_value=none) as carry, \
                            mock.patch.object(steps, "master_step", return_value=none), \
                            mock.patch.object(steps, "slave_step", return_value=none):
                        c._compute(loaded, live, CURRENT)
                    ran = (season.called, carry.called)
                    want = (reason == "season_transplant", reason == "season_carry") if loaded == own else (False, False)
                    self.assertEqual(ran, want)

    def test_the_stages_of_the_season_moves(self):
        tr, ca = steps.SEASON_SLAVE, steps.SEASON_CARRY
        step = lambda recipe: steps.Step(recipe, self.written_block, gate.verdict([]))
        W, T, R, V, S = (syncchain.WRITE, syncchain.TABLES, syncchain.RELOAD, syncchain.VERIFY, syncchain.SWITCH)
        cases = (("slave", "season_transplant", tr, True, [(W, "slave"), (T, "slave"), (R, "slave"), (V, "slave")]),
                 ("slave", "season_transplant", tr, False, [(W, "slave"), (R, "slave"), (V, "slave")]),
                 ("master", "season_transplant", tr, True, [(S, "slave"), (W, "slave"), (T, "slave"), (R, "slave"), (V, "slave")]),
                 ("master", "season_carry", ca, True, [(W, "master"), (R, "master"), (V, "master")]),
                 ("slave", "season_carry", ca, True, [(S, "master"), (W, "master"), (R, "master"), (V, "master")]))
        for role, reason, recipe, table_copy, want in cases:
            with self.subTest(role=role, reason=reason, tables=table_copy):
                c = self.season_ctl(role, reason)
                move = self.season_move(reason, "master" if reason == "season_carry" else "slave")
                with mock.patch.object(giro, "next_move", return_value=move), \
                        mock.patch.object(steps, "season_step", return_value=step(recipe)), \
                        mock.patch.object(steps, "season_carry_step", return_value=step(recipe)), \
                        mock.patch.object(proven, "TABLE_COPY", table_copy), \
                        mock.patch.object(appsync.SyncController, "_master_tables_photographed", return_value=True):
                    got = c.preflight(self.status(role), CURRENT)
                self.assertEqual((got.stop, [(x.kind, x.role) for x in got.stages]), ("", want))

    def test_a_season_step_stop_gives_no_stages(self):
        c = self.season_ctl("slave", "season_transplant")
        stop = steps.Step(steps.NONE, None, gate.verdict([gate.Finding("season_no_tables", gate.STOP)]))
        with mock.patch.object(giro, "next_move", return_value=self.season_move("season_transplant")), \
                mock.patch.object(steps, "season_step", return_value=stop):
            got = c.preflight(self.status("slave"), CURRENT)
        self.assertEqual((got.stages, got.stop), ((), synctext.finding(stop.verdict.findings[0], names())))
        self.assertIn("classifiche", got.stop)

    def test_the_season_write_is_the_base_after_change_for_one_league_only(self):
        """Task 18: `base_after_change` when both legs are verified. Same league (one leg): the
        season write alone; different leagues: not yet (the master leg sets it)."""
        live = stp.noisy(self.written_block, self.noise)
        for same, want in ((True, True), (False, False)):
            with self.subTest(same_league=same):
                c = self.pending_ready(live, recipe="season_slave")
                with mock.patch.object(appsync.matches, "league_of",
                                       side_effect=lambda block, club: 0x12 if same or club == A else 0x11):
                    self.assertEqual(c.do_verify(self.status(), CURRENT)[0], "ok")
                p = pair.load(self.pair_path)
                self.assertEqual((p.base_sha256 == hashlib.sha256(self.written_block).hexdigest(),
                                  p.base_after_change), (True, want))
        # a later loop's base is not after the change
        c = self.pending_ready(live)
        self.born(pending=self.pending, base_after_change=True)
        self.assertEqual(self.controller().do_verify(self.status(), CURRENT)[0], "ok")
        self.assertFalse(pair.load(self.pair_path).base_after_change)

    def test_the_master_leg_is_checked_after_its_reload(self):
        c = self.ctl(self.master, "master", self.before)
        self.born(base_sha256="e" * 64, bases=((9, "e" * 64),), base_date=D(2027, 7, 1))
        c = self.controller()
        self.assertEqual(c._master_leg_verified(["x"], []), ("ok", ["x", synctext.VERIFIED]))
        self.assertTrue(pair.load(self.pair_path).base_after_change)
        bad = [gate.Finding("league_not_equal", gate.STOP, (0x11,))]
        with mock.patch.object(appsync, "season_sync_copy", return_value=9):
            got = c._master_leg_verified([], bad)
        text = synctext.blocked("league_not_equal", names(), (0x11,), 9)
        self.assertEqual(got, ("failed", [text]))
        self.assertIn("copia n. 9", text)
        p = pair.load(self.pair_path)
        self.assertEqual((p.blocked, appsync.decode_detail(p.blocked_detail)), ("league_not_equal", ((0x11,), 9)))

    def master_leg_ready(self):
        """T14 fix round (m3, m6): a pending `season_master` write of the master, loaded, with the
        slave's photograph held; the check of the pending is mocked to a good reload."""
        c = self.ctl(self.master, "master", self.before)
        number = self.predumps.save("master", A, "Roma", self.master, blockmap.current_date(self.master)).number
        self.pending = pair.Pending("master", steps.SEASON_MASTER, self.written.save(self.master), number, 12,
                                    "digest")
        self.born(b_digest="old", pending=self.pending, base_sha256="e" * 64, bases=((9, "e" * 64),),
                  base_date=D(2027, 7, 1))
        good = appsync.PendingCheck("verified", self.master)
        return self.controller(), mock.patch.object(appsync, "check_pending", return_value=good)

    def test_m6_do_verify_of_the_master_leg_runs_the_league_check_and_blocks_on_failure(self):
        """The dispatch from `do_verify` to the master leg's league check: a reload that is good but
        a league that is not equal blocks the pair `league_not_equal`; equal sets `base_after_change`."""
        c, check = self.master_leg_ready()
        bad = [gate.Finding("league_not_equal", gate.STOP, (0x11,))]
        with check, mock.patch.object(steps, "league_check", return_value=bad) as called, \
                mock.patch.object(appsync, "season_sync_copy", return_value=9):
            got = c.do_verify(self.status("master"), CURRENT)
        called.assert_called_once()
        self.assertEqual(got[0], "failed")
        self.assertIn(synctext.blocked("league_not_equal", names(), (0x11,), 9), got[1])
        p = pair.load(self.pair_path)
        self.assertEqual((p.blocked, p.pending, p.base_after_change), ("league_not_equal", None, False))
        c, check = self.master_leg_ready()
        with check, mock.patch.object(steps, "league_check", return_value=[]) as called:
            got = c.do_verify(self.status("master"), CURRENT)
        called.assert_called_once()
        self.assertEqual(got[0], "ok")
        self.assertTrue(pair.load(self.pair_path).base_after_change)

    def test_m3_an_unreadable_slave_photograph_keeps_the_pending(self):
        """The league check is decided before the pending is cleared: with no photograph of the slave
        the command fails and nothing is saved, so the check can run again."""
        c, check = self.master_leg_ready()
        c.snaps = snapshots.SnapshotStore(os.path.join(self.dir, "empty_snapshots"))   # nothing held
        before = pair.load(self.pair_path)
        with check, mock.patch.object(steps, "league_check") as called:
            got = c.do_verify(self.status("master"), CURRENT)
        called.assert_not_called()
        self.assertEqual(got[0], "failed")
        self.assertEqual(pair.load(self.pair_path), before)
        self.assertEqual(pair.load(self.pair_path).pending, self.pending)

    def test_the_masters_step_gets_after_change(self):
        for flag in (False, True):
            with self.subTest(after_change=flag):
                self.born(b_digest="old", base_after_change=flag)
                c = self.ctl(self.master, "master", self.before)
                none = steps.Step("none", None, gate.verdict([]))
                with mock.patch.object(steps, "master_step", return_value=none) as m_step:
                    c.do_write(self.status("master"), frozenset(), CURRENT)
                self.assertIs(m_step.call_args.kwargs["after_change"], flag)

    def test_a_season_write_waits_for_its_tables_like_a_loop(self):
        pend = pair.Pending("slave", "season_slave", "f" * 64, 1, 12, "d")
        self.assertEqual(appsync.tables_due(pend), appsync.DUE)
        self.assertEqual(appsync.tables_due(dataclasses.replace(pend, region_sha256="a" * 64)), appsync.COPIED)
        self.assertEqual(appsync.tables_due(dataclasses.replace(pend, recipe="season_carry")), "")
        self.assertEqual(appsync.tables_due(dataclasses.replace(pend, recipe="season_master", role="master")), "")


SHA_X = "c" * 64
NOISE = [layout.POINTER[0] + 2, layout.player_off(5) + layout.PLAYER_FLAGS_REL]   # a reload's


def day_zero():
    """A synthetic day-zero pair (master, slave) at 01/08/2026 with no refusal."""
    master, slave = birth_t.pair()
    return bytes(master), bytes(slave)


def sha(block):
    return hashlib.sha256(block).hexdigest()


class BirthTest(ControllerTest):
    """birth_preflight, the settle, the birth writes and checks, do_born."""

    def setUp(self):
        super().setUp()
        self.master, self.slave = day_zero()
        self.log = []
        self.snaps = snapshots.SnapshotStore(os.path.join(self.dir, "snapshots"))
        self.predumps = predump.PreDumpStore(os.path.join(self.dir, "predump"))
        self.backups = FakeBackups(self.log)
        self.written = pair.WrittenStore(os.path.join(self.dir, "sync"))

    def ctl(self, p=None, role="master", block=None):
        """A controller of a pair not born (or `p`), `block` loaded in `role`."""
        pair.save(p or pair.Pair(), self.pair_path)
        self.game = FakeGame(self.log, self.master)
        self.mon = WriteMonitor(self.game, loaded(role))
        c = appsync.SyncController(cfg(), pair_path=self.pair_path, written=self.written,
                                   snaps=self.snaps, predumps=self.predumps, backups=self.backups,
                                   mon=self.mon, game=self.game)
        self.load(c, role, block if block is not None else self.master)
        return c

    def load(self, c, role, block):
        """`block` loaded in `role`'s world (a game of its own); its status."""
        self.game = FakeGame(self.log, block)
        self.mon.game, self.mon.status = self.game, loaded(role, blockmap.current_date(block))
        c.game = self.game
        return self.mon.status

    def photo(self, role, block, save_sha=None):
        self.snaps.save(role, block, blockmap.current_date(block), save_sha or CURRENT[role])

    def assert_no_write(self):
        self.assertEqual(self.game.writes, [])
        self.assertEqual(self.backups.created, [])
        self.assertEqual(self.predumps.list(), [])

    # -- birth_preflight -----------------------------------------------------------
    def test_birth_preflight_lists_every_refusal_in_italian(self):
        slave = bytearray(self.slave)
        syncfake.set_date(slave, D(2026, 8, 2))
        syncfake.put_player(slave, 1, 77, 0x4000)
        slave = bytes(slave)
        c = self.ctl()
        self.photo("master", self.master)
        self.photo("slave", slave)
        found = birthcheck.refusals(self.master, slave, A, B)
        self.assertEqual([r.code for r in found], ["dates_differ", "different_setup"])
        texts = [synctext.refusal(r, block_names(self.master)) for r in found]
        self.assertEqual(c.birth_preflight(self.mon.status, CURRENT),
                         appsync.Preflight((), stop="\n".join(texts)))
        self.assertIn("I due mondi non sono alla stessa data (01/08/2026 e 02/08/2026)", texts[0])
        # members_differ of a league both clubs play comes twice: one line
        twice = [birthcheck.Refusal("members_differ", (A,))] * 2 + [birthcheck.Refusal("different_setup")]
        with mock.patch.object(birthcheck, "refusals", return_value=twice):
            stop = c.birth_preflight(self.mon.status, CURRENT).stop
        self.assertEqual(stop.split("\n"), [synctext.refusal(twice[0], block_names(self.master)),
                                            synctext.refusal(twice[2], block_names(self.master))])
        self.assert_no_write()
        self.assertEqual(pair.load(self.pair_path), pair.Pair())

    def test_birth_preflight_needs_the_master_loaded(self):
        c = self.ctl()
        self.photo("master", self.master)
        self.photo("slave", self.slave)
        hint = synctext.birth_hint(cfg().master.slot)
        for status in (loaded("slave"), NO_GAME, monitor.Status(monitor.NO_ML)):
            with self.subTest(status=status.state):
                self.assertEqual(c.birth_preflight(status, CURRENT), appsync.Preflight((), stop=hint))
        self.assertEqual(c.birth_preflight(self.mon.status, CURRENT),
                         appsync.Preflight(syncchain.birth_plan("")))
        self.assertEqual(len(c.birth_preflight(self.mon.status, CURRENT).stages), 11)
        # both photographs belong to their save files now (as in the view)
        for role in config.ROLES:
            with self.subTest(stale=role):
                current = dict(CURRENT, **{role: SHA_OLD})
                self.assertEqual(c.birth_preflight(self.mon.status, current),
                                 appsync.Preflight((), stop=self.no_snapshot(role)))
        # a world not registered: the advice's own text
        c.set_config(dataclasses.replace(cfg(), slave=config.World(cfg().slave.slot)))
        text = advisor.advise(c.cfg, worldstate.State(), CURRENT, None, False).text
        self.assertTrue(text.startswith("Registra la slave"))
        self.assertEqual(c.birth_preflight(self.mon.status, CURRENT), appsync.Preflight((), stop=text))
        self.assert_no_write()

    def test_birth_preflight_already_born(self):
        c = self.ctl(pair.Pair(a=A, b=B, born=True, born_on=D(2026, 8, 1)))
        self.photo("master", self.master)
        self.photo("slave", self.slave)
        reads = self.mon.reads
        self.assertEqual(c.birth_preflight(self.mon.status, CURRENT),
                         appsync.Preflight((), stop="La coppia è già nata."))
        self.assertEqual(self.mon.reads, reads)
        # a birth stopped by a stop of the pair: its text
        c = self.ctl(pair.Pair(a=A, b=B, birth_stage="slave_done", blocked="birth_differs",
                               blocked_detail=appsync.encode_detail((3,), 12)))
        self.assertEqual(c.birth_preflight(self.mon.status, CURRENT).stop,
                         synctext.blocked("birth_differs", names(), (3,), 12))

    # -- the settle ---------------------------------------------------------------
    def test_do_settle_ok_again(self):
        c = self.ctl()
        st = self.mon.status
        self.assertTrue(c.begin_settle(st))
        reloaded = stp.noisy(self.master, NOISE)          # a reload: only its noise
        self.game.memory[BASE] = reloaded
        self.assertEqual(c.do_settle(st, {"master": SHA_X, "slave": SHA_S}), ("ok", []))
        block, info = self.snaps.load("master")
        self.assertEqual((block, info.save_sha256, info.date), (reloaded, SHA_X, D(2026, 8, 1)))
        # the world still changes at a reload: again, no new photograph
        self.assertTrue(c.begin_settle(st))
        self.game.memory[BASE] = stp.noisy(reloaded, [layout.club_off(stp.C) + 0x40])
        self.assertEqual(c.do_settle(st, CURRENT), ("again", []))
        self.assertEqual(self.snaps.load("master")[0], reloaded)
        # a check with no settle begun, or in another world: failed
        self.assertEqual(c.do_settle(st, CURRENT)[0], "failed")
        self.assertTrue(c.begin_settle(st))
        self.assertEqual(c.do_settle(loaded("slave"), CURRENT)[0], "failed")
        self.assert_no_write()

    def test_settle_takes_both_photographs(self):
        c = self.ctl()
        st = self.mon.status
        self.assertTrue(c.begin_settle(st))
        self.assertEqual(c.do_settle(st, {"master": SHA_X, "slave": SHA_S}), ("ok", []))
        region, info = self.snaps.load_region("master")
        self.assertEqual((region, info.save_sha256, info.date), (sstep.REGION, SHA_X, D(2026, 8, 1)))
        # no region: the block photograph alone, said once
        self.mon.region = None
        self.assertTrue(c.begin_settle(st))
        self.assertEqual(c.do_settle(st, CURRENT), ("ok", [synctext.REGION_MISSING]))
        self.assertEqual(self.snaps.info("master").save_sha256, SHA_M)
        self.assertEqual(self.snaps.region_info("master").save_sha256, SHA_X)   # the old one, kept apart

    def test_birth_verify_takes_both_photographs(self):
        c = self.ctl()
        self.photo("master", self.master)
        self.photo("slave", self.slave)
        st = self.load(c, "slave", self.slave)
        want = bytes(transplant.birth_slave(self.master, self.slave, A, B))
        self.assertEqual(c.do_write(st, frozenset(), CURRENT)[0], "ok")
        self.game.memory[BASE] = stp.noisy(want, NOISE)
        self.mon.region = None
        now = saved("slave")                                # saved and reloaded
        self.assertEqual(c.do_verify(st, now), ("ok", [synctext.REGION_MISSING, synctext.VERIFIED]))
        self.assertIsNone(self.snaps.load_region("slave"))
        self.assertEqual(self.snaps.load("slave")[0], stp.noisy(want, NOISE))
        st = self.load(c, "master", self.master)
        self.mon.region = WriteMonitor.region
        self.assertEqual(c.do_write(st, frozenset(), now)[0], "ok")
        self.game.memory[BASE] = stp.noisy(self.game.memory[BASE], NOISE)
        self.assertEqual(c.do_verify(st, saved("master", now)), ("ok", [synctext.VERIFIED]))
        self.assertEqual(self.snaps.load_region("master")[0], sstep.REGION)

    def test_begin_settle_unreadable_block_fails_the_stage(self):
        c = self.ctl()
        st = self.mon.status
        with mock.patch.object(self.mon, "read_loaded_block", side_effect=OSError("lettura")):
            self.assertFalse(c.begin_settle(st))
        with mock.patch.object(self.mon, "read_loaded_block", return_value=None):
            self.assertFalse(c.begin_settle(st))
        self.assertFalse(c.begin_settle(NO_GAME))
        self.game.memory[BASE] = self.slave                 # the club of the other world
        self.assertFalse(c.begin_settle(st))
        self.assertEqual(c.do_settle(st, CURRENT)[0], "failed")
        self.assertIsNone(self.snaps.load("master"))

    # -- the writes -----------------------------------------------------------------
    def test_birth_write_slave_then_master_blocks_equal_the_recipes(self):
        c = self.ctl()
        self.photo("master", self.master)                   # taken at the master's settle
        self.photo("slave", self.slave)
        st = self.load(c, "slave", self.slave)
        want = bytes(transplant.birth_slave(self.master, self.slave, A, B))
        self.assertEqual(c.do_write(st, frozenset(), CURRENT), ("ok", [synctext.safety_done(1, 12)]))
        self.assertEqual(self.game.memory[BASE], want)
        p = pair.load(self.pair_path)
        self.assertEqual(p.pending, pair.Pending("slave", "birth_slave", sha(want), 1, 12, None,
                                                 slot_sha256=SHA_S))
        self.assertEqual((p.born, p.birth_stage, p.born_version), (False, "", 12))
        self.assertEqual(self.written.load(sha(want)), want)
        # never a second write over the unverified one
        self.assertEqual(c.do_write(st, frozenset(), CURRENT),
                         ("failed", [synctext.PENDING_NOT_CHECKED % "slave"]))
        self.assertEqual(len(self.game.writes), 1)
        # saved and reloaded: the check binds the clubs, the slave is born
        reloaded = stp.noisy(want, NOISE)
        self.game.memory[BASE] = reloaded
        now = saved("slave")
        self.assertEqual(c.do_verify(st, now), ("ok", [synctext.VERIFIED]))
        p = pair.load(self.pair_path)
        self.assertEqual((p.a, p.b, p.birth_stage, p.pending, p.born), (A, B, "slave_done", None, False))
        self.assertEqual(self.snaps.load("slave")[0], reloaded)
        self.assertIsNone(self.written.load(sha(want)))
        self.assertEqual(p.base_sha256, sha(want))          # the slave's birth block is the base
        self.assertEqual(pair.base_store(self.written).load(sha(want)), want)
        self.assertIsNone(c.view(st, CURRENT))              # still the old advice
        # the master: its block given to the game is birth_master's
        st = self.load(c, "master", self.master)
        want_m = bytes(transplant.birth_master(self.master, reloaded, A, B))
        self.assertEqual(c.do_write(st, frozenset(), now), ("ok", [synctext.safety_done(2, 12)]))
        self.assertEqual(self.game.memory[BASE], want_m)
        self.assertEqual(pair.load(self.pair_path).pending,
                         pair.Pending("master", "birth_master", sha(want_m), 2, 12, None,
                                      slot_sha256=SHA_M))
        self.assertEqual(pair.load(self.pair_path).born_version, 12)   # the slave's, kept

    def test_birth_without_a_new_copy_records_the_newest_version(self):
        # Task 20: the save files already had their copy (n. 7): the birth's copy is that one
        c = self.ctl()
        self.photo("master", self.master)
        st = self.load(c, "slave", self.slave)
        self.backups.none = True
        self.backups.list = lambda: [types.SimpleNamespace(number=n) for n in (7, 6)]
        self.assertEqual(c.do_write(st, frozenset(), CURRENT)[0], "ok")
        p = pair.load(self.pair_path)
        self.assertEqual((p.pending.version, p.born_version), (7, 7))

    def test_a_birth_write_announces_its_write_only(self):
        # F-8 (D12): the birth write says «Scrivo nel gioco…» (through `announce`) right before
        # its first byte; the birth with nothing to write never says it
        seen = []
        c = self.ctl()
        self.photo("master", self.master)
        st = self.load(c, "slave", self.slave)
        self.assertEqual(c.do_write(st, frozenset(), CURRENT, announce=lambda: seen.append(
            len(self.game.writes)))[0], "ok")
        self.assertEqual(seen, [0])                         # once, before the write

    def test_a_birth_with_nothing_to_write_announces_nothing(self):
        seen = [0]
        born = bytes(transplant.birth_slave(self.master, self.slave, A, B))
        c = self.ctl()
        self.photo("master", self.master)
        st = self.load(c, "slave", born)
        self.assertEqual(c.do_write(st, frozenset(), CURRENT, announce=lambda: seen.append("x")),
                         ("nothing", []))
        self.assertEqual(seen, [0])

    def test_restore_of_that_version_forgets_the_pair(self):
        c = self.ctl()
        self.photo("master", self.master)
        st = self.load(c, "slave", self.slave)
        self.backups.none = True
        self.backups.list = lambda: [types.SimpleNamespace(number=n) for n in (7, 6)]
        self.assertEqual(c.do_write(st, frozenset(), CURRENT)[0], "ok")
        c.restored(7)                       # the files before the birth: the pair goes
        self.assertEqual((c.pair, pair.load(self.pair_path)), (pair.Pair(), pair.Pair()))

    def test_a_slave_birth_with_nothing_to_write_stores_the_base(self):
        # I1: the live slave already holds its birth block: it is the base, with the
        # version of the newest copy at that moment
        born = bytes(transplant.birth_slave(self.master, self.slave, A, B))
        c = self.ctl()
        self.photo("master", self.master)
        self.backups.list = lambda: [types.SimpleNamespace(number=n) for n in (9, 8)]
        st = self.load(c, "slave", born)
        self.assertEqual(c.do_write(st, frozenset(), CURRENT), ("nothing", []))
        p = pair.load(self.pair_path)
        self.assertEqual((p.a, p.b, p.birth_stage, p.base_sha256, p.bases),
                         (A, B, "slave_done", sha(born), ((9, sha(born)),)))
        self.assertEqual(pair.base_store(self.written).load(sha(born)), born)
        self.assert_no_write()

    def test_a_failed_birth_write_keeps_its_pending_and_blocks(self):
        c = self.ctl()
        self.photo("master", self.master)
        st = self.load(c, "slave", self.slave)
        self.game.write_ok = False
        want = bytes(transplant.birth_slave(self.master, self.slave, A, B))
        self.assertEqual(c.do_write(st, frozenset(), CURRENT),
                         ("failed", [synctext.write_refusal("write_failed", slot=cfg().slave.slot)]))
        p = pair.load(self.pair_path)
        self.assertEqual((p.pending, p.blocked),
                         (pair.Pending("slave", "birth_slave", sha(want), 1, 12, None,
                                       slot_sha256=SHA_S), "write_failed"))
        self.assertEqual(self.written.load(sha(want)), want)

    def test_birth_write_refusals_and_order(self):
        # the slave's write checks the refusals again, on the live slave
        c = self.ctl()
        self.photo("master", self.master)
        changed = bytearray(self.slave)
        syncfake.put_player(changed, 1, 77, 0x4000)
        st = self.load(c, "slave", bytes(changed))
        self.assertEqual(c.do_write(st, frozenset(), CURRENT),
                         ("failed", [synctext.refusal(birthcheck.Refusal("different_setup"), names())]))
        # a SyncError of the recipe: the sync_error text
        st = self.load(c, "slave", self.slave)
        with mock.patch.object(transplant, "birth_slave", side_effect=SyncError("lista")):
            self.assertEqual(c.do_write(st, frozenset(), CURRENT),
                             ("failed", [synctext.finding(gate.Finding("sync_error", gate.STOP,
                                                                       ("lista",)), names())]))
        # the master before the slave is born, the slave after: nothing written
        self.photo("slave", self.slave)
        st = self.load(c, "master", self.master)
        self.assertEqual(c.do_write(st, frozenset(), CURRENT)[0], "failed")
        c = self.ctl(pair.Pair(a=A, b=B, birth_stage="slave_done"), "slave", self.slave)
        self.assertEqual(c.do_write(self.mon.status, frozenset(), CURRENT)[0], "failed")
        # the other world's photograph must belong to its save file now
        c = self.ctl(role="slave", block=self.slave)
        self.assertEqual(c.do_write(self.mon.status, frozenset(), {"master": SHA_OLD, "slave": SHA_S}),
                         ("failed", [self.no_snapshot("master")]))
        self.assert_no_write()
        self.assertIsNone(pair.load(self.pair_path).pending)

    def test_master_changed_since_its_settle_refuses(self):
        born_slave = stp.noisy(bytes(transplant.birth_slave(self.master, self.slave, A, B)), NOISE)
        c = self.ctl(pair.Pair(a=A, b=B, birth_stage="slave_done"))
        self.photo("master", self.master)                   # the master's settle
        self.photo("slave", born_slave)
        st = self.load(c, "master", edited(self.master))   # changed since
        self.assertEqual(c.do_write(st, frozenset(), CURRENT),
                         ("failed", [synctext.write_refusal("changed")]))
        self.assert_no_write()
        self.assertEqual(pair.load(self.pair_path).pending, None)
        # its photograph gone stale: no_snapshot
        st = self.load(c, "master", self.master)
        self.assertEqual(c.do_write(st, frozenset(), {"master": SHA_OLD, "slave": SHA_S}),
                         ("failed", [self.no_snapshot("master")]))
        self.assert_no_write()
        # reload noise only: the write goes
        st = self.load(c, "master", stp.noisy(self.master, NOISE))
        self.assertEqual(c.do_write(st, frozenset(), CURRENT)[0], "ok")

    # -- do_born --------------------------------------------------------------------
    def master_verified(self, c, slave_photo):
        """The slave born (`slave_photo`), the master written and checked: the
        block written."""
        self.photo("master", self.master)
        self.photo("slave", slave_photo)
        st = self.load(c, "master", self.master)
        self.assertEqual(c.do_write(st, frozenset(), CURRENT)[0], "ok")
        written = self.game.memory[BASE]
        self.game.memory[BASE] = stp.noisy(written, NOISE)
        # saved and reloaded: the master's photograph now holds its new slot hash
        self.assertEqual(c.do_verify(st, saved("master")), ("ok", [synctext.VERIFIED]))
        return written

    def test_do_born_sets_the_pair_born_with_digest(self):
        born_slave = stp.noisy(bytes(transplant.birth_slave(self.master, self.slave, A, B)), NOISE)
        c = self.ctl(pair.Pair(a=A, b=B, birth_stage="slave_done"))
        written = self.master_verified(c, born_slave)
        self.assertEqual(self.written.load(sha(written)), written)     # kept for do_born
        self.assertEqual(pair.load(self.pair_path).pending, None)
        self.assertEqual(c.do_born(CURRENT), ("ok", [synctext.birth_done(names())]))
        p = pair.load(self.pair_path)
        self.assertEqual(p, pair.Pair(a=A, b=B, born=True, born_on=D(2026, 8, 1), birth_stage="",
                                      b_digest=overlay.club_digest(born_slave, B)))
        self.assertIsNone(self.written.load(sha(written)))              # cleared
        self.assertIsNotNone(c.view(self.mon.status, CURRENT))           # the sync advice now
        self.assertEqual(c.do_born(CURRENT)[0], "failed")                       # nothing to check again
        self.assertTrue(pair.load(self.pair_path).born)

    # -- R84 (m-1): the settle and the born check refuse a pair held in the middle of a chain --
    def held_mid_chain(self, c):
        """The settings changed under `c` (the slave's slot moved to 9): the hold's text."""
        moved = dataclasses.replace(cfg(), slave=dataclasses.replace(cfg().slave, slot=9))
        self.assertEqual(c.set_config(moved), [])
        hold = synctext.binding_hold(("slots",), pair.binding_of(cfg()), moved)
        self.assertEqual(c.foreign, hold)
        return hold

    def test_the_settle_does_not_start_over_a_held_pair(self):
        c = self.ctl(pair.Pair(a=A, b=B, birth_stage="slave_done"))
        st = self.mon.status
        self.held_mid_chain(c)
        self.assertFalse(c.begin_settle(st))
        self.assertIsNone(c._settle)
        c.set_config(cfg())                                  # the settings put back: it starts
        self.assertTrue(c.begin_settle(st))

    def test_a_settle_begun_takes_no_photograph_once_the_pair_is_held(self):
        c = self.ctl(pair.Pair(a=A, b=B, birth_stage="slave_done"))
        st = self.mon.status
        self.assertTrue(c.begin_settle(st))
        hold = self.held_mid_chain(c)
        self.assertEqual(c.do_settle(st, {"master": SHA_X, "slave": SHA_S}), ("failed", [hold]))
        self.assertIsNone(self.snaps.info("master"))         # no photograph saved
        self.assertIsNone(self.snaps.region_info("master"))
        self.assert_no_write()

    def test_the_born_check_refuses_a_pair_held_after_the_masters_check(self):
        born_slave = stp.noisy(bytes(transplant.birth_slave(self.master, self.slave, A, B)), NOISE)
        c = self.ctl(pair.Pair(a=A, b=B, birth_stage="slave_done"))
        self.master_verified(c, born_slave)
        before = pair.load(self.pair_path)
        hold = self.held_mid_chain(c)
        self.assertEqual(c.do_born(CURRENT), ("failed", [hold]))
        p = pair.load(self.pair_path)
        self.assertEqual((p, p.born, p.birth_stage), (before, False, "slave_done"))

    def test_do_born_needs_the_slave_photograph_of_its_save_file(self):
        # M4: the photograph checked against the slot's hash, as everywhere else
        born_slave = stp.noisy(bytes(transplant.birth_slave(self.master, self.slave, A, B)), NOISE)
        for current in ({"master": SHA_M, "slave": SHA_OLD}, {"master": SHA_M, "slave": None}):
            with self.subTest(current=current):
                c = self.ctl(pair.Pair(a=A, b=B, birth_stage="slave_done"))
                self.master_verified(c, born_slave)
                self.assertEqual(c.do_born(current), ("failed", [self.no_snapshot("slave")]))
                p = pair.load(self.pair_path)
                self.assertEqual((p.born, p.blocked, p.birth_stage), (False, "", "slave_done"))

    def test_a_restart_between_the_master_check_and_born_ends_born(self):
        born_slave = stp.noisy(bytes(transplant.birth_slave(self.master, self.slave, A, B)), NOISE)
        c = self.ctl(pair.Pair(a=A, b=B, birth_stage="slave_done"))
        written = self.master_verified(c, born_slave)
        self.assertIsNone(pair.load(self.pair_path).pending)
        # DualML closed and opened again: a new controller on the same folder
        fresh = appsync.SyncController(cfg(), pair_path=self.pair_path, written=self.written,
                                       snaps=self.snaps, predumps=self.predumps,
                                       backups=self.backups, mon=self.mon, game=self.game)
        st = self.load(fresh, "master", self.game.memory[BASE])       # the master as reloaded
        now = saved("master")
        pre = fresh.birth_preflight(st, now)
        S = syncchain.Stage
        self.assertEqual(pre.stages, (S("write", "master"), S("reload", "master"),
                                      S("verify", "master"), S("born", "master")))
        chain = syncchain.Chain(pre.stages)
        result, lines = fresh.do_write(st, frozenset(), now)
        self.assertEqual((result, lines), ("nothing", []))
        chain.done(result)
        self.assertEqual(chain.current(), S("born", "master"))
        self.assertEqual(fresh.do_born(now), ("ok", [synctext.birth_done(names())]))
        self.assertTrue(pair.load(self.pair_path).born)
        self.assertEqual(self.game.memory[BASE], stp.noisy(written, NOISE))   # nothing written again

    def test_do_born_differences_block_the_pair(self):
        born_slave = stp.noisy(bytes(transplant.birth_slave(self.master, self.slave, A, B)), NOISE)
        other = stp.noisy(born_slave, [layout.club_off(stp.C) + 0x40])  # outside the user part
        c = self.ctl(pair.Pair(a=A, b=B, birth_stage="slave_done"))
        self.master_verified(c, other)
        text = synctext.blocked("birth_differs", names(), (1,), 12)
        self.assertEqual(c.do_born(CURRENT), ("failed", [text]))
        self.assertIn("ripristina la copia n. 12", text)
        p = pair.load(self.pair_path)
        self.assertEqual((p.born, p.blocked, p.blocked_detail, p.birth_stage),
                         (False, "birth_differs", appsync.encode_detail((1,), 12), "slave_done"))
        self.assertEqual(c.birth_preflight(self.mon.status, CURRENT).stop, text)
        # the pair cannot be read (no league): the same stop, the technical detail first
        c = self.ctl(pair.Pair(a=A, b=B, birth_stage="slave_done"))
        self.master_verified(c, born_slave)
        with mock.patch.object(birthcheck, "born_check", side_effect=SyncError("no league")):
            got = c.do_born(CURRENT)
        error = synctext.finding(gate.Finding("sync_error", gate.STOP, ("no league",)), names())
        self.assertEqual(got, ("failed", [error, synctext.blocked("birth_differs", names(), (), 12)]))
        p = pair.load(self.pair_path)
        self.assertEqual((p.born, p.blocked, p.blocked_detail),
                         (False, "birth_differs", appsync.encode_detail((), 12)))

    # -- Review Focus 2: resume ------------------------------------------------------
    def test_birth_resumes_from_slave_done(self):
        born_slave = stp.noisy(bytes(transplant.birth_slave(self.master, self.slave, A, B)), NOISE)
        c = self.ctl(pair.Pair(a=A, b=B, birth_stage="slave_done"))
        self.photo("master", self.master)
        self.photo("slave", born_slave)
        pre = c.birth_preflight(self.mon.status, CURRENT)
        self.assertEqual(pre, appsync.Preflight(syncchain.birth_plan("slave_done")))
        self.assertEqual([(s.kind, s.role) for s in pre.stages],
                         [("write", "master"), ("reload", "master"), ("verify", "master"),
                          ("born", "master")])
        S = syncchain.Stage
        rest_after_slave = (S("switch", "master"),) + syncchain.birth_plan("slave_done")
        # a pending write of the slave: its check first, then the rest of the birth
        written_s = bytes(transplant.birth_slave(self.master, self.slave, A, B))
        pend = pair.Pending("slave", "birth_slave", self.written.save(written_s), 1, 12, None)
        c = self.ctl(pair.Pair(pending=pend), "slave", written_s)
        self.assertEqual(c.birth_preflight(self.mon.status, CURRENT).stages,
                         (S("reload", "slave"), S("verify", "slave")) + rest_after_slave)
        self.load(c, "slave", born_slave)
        self.assertEqual(c.birth_preflight(self.mon.status, CURRENT).stages,
                         (S("verify", "slave"),) + rest_after_slave)
        for status in (loaded("master"), NO_GAME):
            with self.subTest(status=status.state):
                self.assertEqual(c.birth_preflight(status, CURRENT),
                                 appsync.Preflight((), stop=synctext.BIRTH_PENDING
                                                   % ("slave", cfg().slave.slot)))
        # never a second write over it, in either world
        for role, block in (("slave", born_slave), ("master", self.master)):
            st = self.load(c, role, block)
            self.assertEqual(c.do_write(st, frozenset(), CURRENT),
                             ("failed", [synctext.PENDING_NOT_CHECKED % "slave"]))
            self.assert_no_write()
        # a pending write of the master: its check, then the born check
        pend = pair.Pending("master", "birth_master", self.written.save(self.master), 1, 12, None)
        c = self.ctl(pair.Pair(a=A, b=B, birth_stage="slave_done", pending=pend))
        self.assertEqual(c.birth_preflight(self.mon.status, CURRENT).stages,
                         (S("reload", "master"), S("verify", "master"), S("born", "master")))


class MemSnaps:
    """snapshots.SnapshotStore in memory (golden blocks need no packing here)."""
    def __init__(self):
        self.photos = {}
    def save(self, role, block, date, save_sha):
        self.photos[role] = (bytes(block), snapshots.SnapshotInfo(role, date, save_sha, TAKEN))
    def info(self, role):
        return self.photos[role][1] if role in self.photos else None
    def load(self, role):
        return self.photos.get(role)
    def save_region(self, role, region, date, save_sha):
        self.photos[role + "_tabelle"] = (bytes(region), snapshots.SnapshotInfo(role, date, save_sha, TAKEN))


class MemDumps:
    """predump.PreDumpStore in memory."""
    def __init__(self):
        self.blocks = []
    def save(self, role, token, name, block, date):
        self.blocks.append(bytes(block))
        return predump.DumpInfo(len(self.blocks), role, token, name, date, TAKEN)
    def load(self, number):
        return (self.blocks[number - 1], None) if 0 < number <= len(self.blocks) else None


class MemWritten:
    """pair.WrittenStore in memory."""
    def __init__(self):
        self.block = None
    def save(self, block):
        self.block = bytes(block)
        return sha(self.block)
    def load(self, sha256):
        return self.block if self.block is not None and sha(self.block) == sha256 else None
    def clear(self):
        self.block = None


class CaptureGame(FakeGame):
    """FakeGame that keeps the data given to `write_ranges`."""
    def write_ranges(self, base, data, ranges):
        self.given = (bytes(data), list(ranges))
        return super().write_ranges(base, data, ranges)


class GoldenBirthControllerTest(unittest.TestCase):
    """The controller drives the proven births of the spike: the block given to
    the game reproduces the block the spike wrote, on every range written."""

    def drive(self, slave_case, master_case):
        s, m = golden.case(slave_case), golden.case(master_case)
        a, b = s["a"], s["b"]
        c0 = config.register(config.default_config("."), "master", a, "Master")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log = []
        snaps = MemSnaps()
        snaps.save("master", golden.load(s["master"]), None, SHA_M)       # the master's settle
        snaps.save("slave", golden.load(s["live_before"]), None, SHA_S)   # the slave's settle
        game = CaptureGame(log, golden.load(s["live_before"]))
        mon = WriteMonitor(game, loaded("slave"))
        c = appsync.SyncController(config.register(c0, "slave", b, "Slave"),
                                   pair_path=os.path.join(tmp.name, "coppia.json"),
                                   written=MemWritten(), snaps=snaps, predumps=MemDumps(),
                                   backups=FakeBackups(log), mon=mon, game=game)
        now = dict(CURRENT)                                             # the slot hashes
        for case, role in ((s, "slave"), (m, "master")):
            if role == "master":
                game = CaptureGame(log, golden.load(case["live_before"]))
                c.game = mon.game = game
                mon.status = loaded("master")
            self.assertEqual(c.do_write(mon.status, frozenset(), now)[0], "ok", role)
            data, ranges = game.given
            written = golden.load(case["written"])
            self.assertTrue(ranges)
            self.assertEqual([r for r in ranges if data[r[0]:r[1]] != written[r[0]:r[1]]], [], role)
            game.memory[BASE] = golden.load(case["reloaded"])          # saved and reloaded
            now = saved(role, now)
            self.assertEqual(c.do_verify(mon.status, now), ("ok", [synctext.VERIFIED]), role)
        # the slave's photograph is its reloaded block, the one the master's write took
        self.assertEqual(snaps.load("slave")[0], golden.load(m["slave"]))
        self.assertEqual(c.do_born(now)[0], "ok")
        self.assertTrue(c.pair.born)
        self.assertEqual(c.pair.b_digest, overlay.club_digest(golden.load(s["reloaded"]), b))

    @golden.needs("birth_slave_diff")
    @golden.needs("birth_master_diff")
    def test_birth_of_different_leagues(self):
        self.drive("birth_slave_diff", "birth_master_diff")

    @golden.needs("birth_slave_same")
    @golden.needs("birth_master_same")
    def test_birth_of_the_same_league(self):
        self.drive("birth_slave_same", "birth_master_same")


LOOPS = ("loop_same_date_diff_r3", "loop_same_date_same", "loop_jump_keep_b", "loop_jump_clash")


class GoldenStaleDigestTest(unittest.TestCase):
    """Ruling F1: at an equal date a digest left stale by a transplant is no stop
    in the view; the write still refuses it; a verified loop stores the digest
    of the live slave."""

    def ctl(self, case, master, slave, b_digest, game=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        a, b = case["a"], case["b"]
        c0 = config.register(config.default_config("."), "master", a, "Master")
        self.cfg = config.register(c0, "slave", b, "Slave")
        path = os.path.join(tmp.name, "coppia.json")
        pair.save(pair.Pair(a=a, b=b, born=True, born_on=D(2026, 8, 1), b_digest=b_digest), path)
        self.snaps = MemSnaps()
        self.snaps.save("master", master, None, SHA_M)
        self.log = []
        self.game = game or CaptureGame(self.log, slave)
        self.mon = WriteMonitor(self.game, loaded("slave"))
        return appsync.SyncController(self.cfg, pair_path=path, written=MemWritten(),
                                      snaps=self.snaps, predumps=MemDumps(),
                                      backups=FakeBackups(self.log), mon=self.mon, game=self.game)

    def check_view(self, case_id, master_name, slave_name, digest):
        case = golden.case(case_id)
        master, slave = golden.load(case[master_name]), golden.load(case[slave_name])
        c = self.ctl(case, master, slave, digest)
        view = c.view(loaded("slave"), CURRENT)
        move = giro.next_move(master, slave, case["a"], case["b"], digest)
        self.assertEqual(view, advisor.SyncView(world=move.world,
                                                text=synctext.reason(move, c._names(master))),
                         case_id)
        return c, master, slave

    @golden.needs(LOOPS[0])
    @golden.needs(LOOPS[1])
    @golden.needs(LOOPS[2])
    @golden.needs(LOOPS[3])
    def test_view_after_each_loop_is_not_blocked(self):
        for case_id in LOOPS:
            with self.subTest(case_id):
                case = golden.case(case_id)
                stale = overlay.club_digest(golden.load(case["live_before"]), case["b"])
                self.check_view(case_id, "master", "reloaded", stale)

    @golden.needs("return_league_same")
    @golden.needs("return_cup_with_cupfix")
    def test_view_before_a_return_is_not_blocked_and_the_write_refuses(self):
        for case_id in ("return_league_same", "return_cup_with_cupfix"):
            with self.subTest(case_id):
                c, master, slave = self.check_view(case_id, "live_before", "slave", None)
                self.assertEqual(giro.next_move(master, slave, golden.case(case_id)["a"],
                                                golden.case(case_id)["b"], None).world, "slave")
                # the click plans nothing and stops nothing; the write itself still refuses
                self.assertEqual(c.preflight(loaded("slave"), CURRENT), appsync.Preflight(()))
                result, lines = c.do_write(loaded("slave"), frozenset(), CURRENT)
                self.assertEqual((result, lines),
                                 ("failed", [synctext.finding(gate.Finding("b_not_returned", gate.STOP),
                                                              c._names(master))]))
                self.assertEqual(self.game.writes, [])

    @golden.needs(LOOPS[0])
    @golden.needs(LOOPS[1])
    @golden.needs(LOOPS[2])
    @golden.needs(LOOPS[3])
    def test_a_verified_loop_stores_the_digest_of_the_live_slave(self):
        for case_id in LOOPS:
            with self.subTest(case_id):
                case = golden.case(case_id)
                a, b = case["a"], case["b"]
                before = golden.load(case["live_before"])
                # stage 11: master, written and reload as the stage-11 unit leaves club B
                # (the spike's whole-stride copies missed the abilities of a B player
                # whose slot s-1 is not B)
                master = golden.stage11_loop(case_id, "master")
                digest = overlay.club_digest(before, b)
                step = steps.slave_step(master, before, a, b, digest)
                c = self.ctl(case, master, before, digest)
                asks = frozenset(f.code for f in step.verdict.findings if f.kind == gate.ASK)
                self.assertEqual(c.do_write(loaded("slave"), asks, CURRENT)[0], "ok")
                self.assertEqual(self.game.given[0], golden.stage11_loop(case_id, "written"))
                reloaded = golden.stage11_loop(case_id, "reloaded")
                self.game.memory[BASE] = reloaded                    # saved and reloaded
                self.assertEqual(c.do_verify(loaded("slave"), saved("slave"))[0], "ok")
                want = digest if step.keep_b else overlay.club_digest(reloaded, b)
                self.assertEqual(c.pair.b_digest, want)
                self.assertEqual(pair.load(c.pair_path).b_digest, want)
                self.assertEqual(step.keep_b, case_id == "loop_jump_keep_b")
                # and the view of the slave just written agrees with the turn rule
                view = c.view(loaded("slave"), saved("slave"))
                self.assertEqual(view.blocked, "")


class NoiseOnlyControllerTest(unittest.TestCase):
    """F-7 (stage 21, D7; ruling R90 (1)) in the window: a slave whose loop would write only
    reload noise needs no passage - the view, the click and the write agree, and nothing of
    the pair changes (digest, base, pending); R90 (1)'s D11 ask comes with the click's
    question and is refused by the write until accepted."""

    def ctl(self, a, b, master, slave, b_digest, name_a="AS Roma", name_b="Cagliari Calcio", p=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        c0 = config.register(config.default_config("."), "master", a, name_a)
        self.cfg = config.register(c0, "slave", b, name_b)
        self.path = os.path.join(tmp.name, "coppia.json")
        p = p or pair.Pair(a=a, b=b, born=True, born_on=D(2026, 8, 1), b_digest=b_digest)
        pair.save(dataclasses.replace(p, binding=pair.binding_of(self.cfg)), self.path)
        self.snaps = MemSnaps()
        self.snaps.save("master", master, None, SHA_M)
        self.log = []
        self.game = CaptureGame(self.log, slave)
        self.mon = WriteMonitor(self.game, loaded("slave"))
        return appsync.SyncController(self.cfg, pair_path=self.path, written=MemWritten(),
                                      snaps=self.snaps, predumps=MemDumps(),
                                      backups=FakeBackups(self.log), mon=self.mon, game=self.game)

    def assert_nothing_to_do(self, c, master, slave, a, b):
        before = c.pair
        move = giro.next_move(master, slave, a, b, before.b_digest)
        self.assertEqual(move.world, "slave")
        view = c.view(loaded("slave"), CURRENT)
        self.assertEqual(view, advisor.SyncView(world="slave", text=synctext.reason(move, c._names(master)),
                                                step_needed=False))
        self.assertEqual(c.preflight(loaded("slave"), CURRENT), appsync.Preflight(()))
        self.assertEqual(c.do_write(loaded("slave"), frozenset(), CURRENT), ("nothing", []))
        self.assertEqual(self.game.writes, [])
        self.assertEqual((c.pair, pair.load(self.path)), (before, before))   # digest, base, no pending
        self.assertIsNone(c.pair.pending)

    def test_stage_21_at_03_01_needs_no_passage(self):
        master, reload = stp.stage21("0003_20270103_s", "p1_s_0103_reload")
        c = self.ctl(stp.RA, stp.RB, master, reload, overlay.club_digest(reload, stp.RB))
        self.assert_nothing_to_do(c, master, reload, stp.RA, stp.RB)
        self.assertEqual(c.view(loaded("slave"), CURRENT).text,
                         "Cagliari Calcio gioca il 03/01/2027: prima la slave.")

    def test_right_after_a_birth_on_a_day_b_plays(self):
        # the born pair (its check excuses the same noise) on the birth date: the slave's load
        # rebuilt one other club's team sheet; the first same-date loop writes nothing
        master, slave = stp.dated(D(2026, 8, 22), D(2026, 8, 22))       # B - E on 22/08
        stp.with_b_players(master, slave)
        master = bytes(master)
        out = bytearray(transplant.loop_slave(master, bytes(slave), A, B).block)
        lo, _ = stp.sheet_list(stp.C & layout.CLUB_INDEX_MASK)
        out[lo] ^= 0x5A
        slave = bytes(out)
        born, lines = appsync.born_pair(pair.Pair(a=A, b=B), master, slave, A, B, 3, names())
        self.assertTrue(born.born, lines)
        self.assertEqual(born.b_digest, overlay.club_digest(slave, B))
        c = self.ctl(A, B, master, slave, born.b_digest, "AS Roma", "Frosinone", p=born)
        self.assertEqual(giro.next_move(master, slave, A, B, born.b_digest).reason, "b_match_first")
        self.assert_nothing_to_do(c, master, slave, A, B)

    def test_the_clash_ask_comes_with_the_question(self):
        master, slave = stp.stage21("m14_2027-02-04", "J_s_0201_jump_pre")
        c = self.ctl(stp.RA, stp.RB, master, slave, SHA_OLD)       # the digest of 31/01, stale
        names = c._names(master)
        step = steps.slave_step(master, slave, stp.RA, stp.RB, SHA_OLD)
        asks = [f for f in step.verdict.findings if f.kind == gate.ASK]
        clash = gate.Finding("clash_kept_b", gate.ASK, (D(2027, 2, 1), stp.CLASH))
        self.assertEqual([f.code for f in asks], ["jump", "clash_kept_b"])
        with mock.patch.object(proven, "TABLE_COPY", False):                # the plan without the copy
            pre = c.preflight(loaded("slave"), CURRENT)
        self.assertEqual(pre, appsync.Preflight(syncchain.plan("slave", "slave", True),
                                                question=synctext.question(asks, names),
                                                accepted=frozenset({"jump", "clash_kept_b"})))
        self.assertIn("Lo scontro diretto del 01/02/2027 è nella master: con la versione della slave "
                      "dei giocatori di Cagliari Calcio, le loro presenze di quella partita non "
                      "arrivano nella slave. " + synctext.CLASH_KEPT_B_NO + " Passo lo stesso?",
                      pre.question)                                   # F-8 (M-1)
        # the jump alone accepted: the write refuses with the clash's line, nothing written
        before = c.pair
        self.assertEqual(c.do_write(loaded("slave"), frozenset({"jump"}), CURRENT),
                         ("failed", [synctext.finding(clash, names)]))
        self.assertEqual((self.game.writes, c.pair), ([], before))

    def test_without_the_clash_no_ask(self):
        master, slave = stp.stage21("m14_2027-02-04", "J_s_0201_jump_pre")
        held = stp.master_holding_b(master, slave, stp.RB)
        c = self.ctl(stp.RA, stp.RB, held, slave, overlay.club_digest(slave, stp.RB))
        with mock.patch.object(proven, "TABLE_COPY", False):
            pre = c.preflight(loaded("slave"), CURRENT)
        self.assertEqual((pre.stop, pre.accepted), ("", frozenset({"jump"})))
        self.assertNotIn("scontro diretto", pre.question)


class ProvenTest(unittest.TestCase):
    def test_table_copy_is_on_the_other_switches_are_off_and_the_module_imports_nothing(self):
        import ast
        import inspect
        self.assertIs(proven.TABLE_COPY, True)           # on the owner's word of 13/12/2026 (T-1, T-2)
        self.assertEqual(proven.DEAL_KINDS, frozenset())
        self.assertIs(proven.SEASON_CHANGE, False)
        self.assertIs(proven.CLASH_LEG_ACCEPT, False)
        tree = ast.parse(inspect.getsource(proven))
        self.assertFalse([n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))])


class PendingPairTest(unittest.TestCase):
    def test_the_slave_birth_write_stores_the_copy_before_the_birth(self):
        block = bytes(syncfake.blank_block())
        old = pair.Pair(a=A, b=B, born_version=3)
        for recipe, version, want in ((appsync.BIRTH_SLAVE, 9, 9), (appsync.BIRTH_SLAVE, None, None),
                                      (appsync.BIRTH_MASTER, 9, 3), (steps.RETURN_B, 9, 3)):
            with self.subTest(recipe=recipe, version=version):
                step = steps.Step(recipe, block, gate.verdict([]), b_digest="d")
                got = appsync.pending_pair(old, "slave", step, "s" * 64, 4, version)
                self.assertEqual(got.born_version, want)
                self.assertEqual(got.pending, pair.Pending("slave", recipe, "s" * 64, 4, version,
                                                           appsync.pending_digest(step, B)))


class PendingDigestTest(unittest.TestCase):
    def test_the_digest_a_write_will_store(self):
        block = bytes(syncfake.blank_block())
        loop_kept = steps.Step(steps.LOOP_SLAVE, block, gate.verdict([]), keep_b=True)
        loop = steps.Step(steps.LOOP_SLAVE, block, gate.verdict([]), keep_b=False)
        ret = steps.Step(steps.RETURN_B, block, gate.verdict([]), b_digest="d")
        birth = steps.Step(appsync.BIRTH_SLAVE, block, gate.verdict([]))
        self.assertIsNone(appsync.pending_digest(loop_kept, B))
        self.assertEqual(appsync.pending_digest(loop, B), overlay.club_digest(block, B))
        self.assertEqual(appsync.pending_digest(ret, B), "d")
        self.assertIsNone(appsync.pending_digest(birth, B))


# ---------------------------------------------------------------- deals (Task 14-2)

from dualml.sync import deals as deals_mod, usertables          # noqa: E402
from tests import test_sync_deals as dl                         # noqa: E402

AP, BP = dl.A_PLAYER, dl.B_PLAYER
DEAL_DAY = stp.DEAL_DAY
ON = frozenset(deals_mod.FUNCTIONS)
RELOAD_NOISE = [layout.POINTER[0] + 2]            # a reload's change the check accepts
STEP_CALLS = ("master_step", "slave_step", "next_move", "prova_slave_step")


def step_callers(paths) -> list[tuple[str, int]]:
    """(file name, line) of every call of a step or of the turn rule (`STEP_CALLS`) in
    `paths` that does not pass the keyword `pending_deals` (a `**` call counts as not
    passing it: the scan cannot see inside)."""
    import ast
    import pathlib
    hits = []
    for path in paths:
        path = pathlib.Path(path)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                f = node.func
                name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
                if name in STEP_CALLS and not any(k.arg == "pending_deals" for k in node.keywords):
                    hits.append((path.name, node.lineno))
    return sorted(hits)


def deal_new(kind, number=1, **kw):
    """A `new` deal of `kind` dated `DEAL_DAY` (`test_sync_steps.a_deal`)."""
    return stp.a_deal(kind, "new", number=number, **kw)


def full_names(block):
    """The controller's names for a deal world: the registered clubs, the block's clubs and
    players."""
    return synctext.Names("AS Roma", "Frosinone", {t: c.name for t, c in blockmap.clubs(block).items()},
                          synctext.player_names(block))


class Listed:
    """backups.BackupStore's `list`: the numbers given (newest first does not matter)."""
    def __init__(self, *numbers):
        self.numbers = numbers

    def list(self):
        return [types.SimpleNamespace(number=n) for n in self.numbers]


class CallerScanTest(unittest.TestCase):
    def test_every_step_and_turn_call_passes_the_deals(self):
        import pathlib
        import tempfile as tf
        # RED: the scan finds a call without the keyword (a temporary tree)
        with tf.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp, "caller.py")
            path.write_text("from dualml.sync import giro, steps\n"
                            "steps.master_step(m, s, a, b, base, pending_deals=p.deals)\n"
                            "steps.slave_step(m, s, a, b, d, base)\n"
                            "giro.next_move(m, s, a, b, d, **kw)\n"
                            "prova_slave_step(m, s, a, b, d, base, pending_deals=())\n"
                            "next_move(m, s, a, b, d)\n", encoding="utf-8")
            self.assertEqual(step_callers([path]), [("caller.py", 3), ("caller.py", 4), ("caller.py", 6)])
        root = pathlib.Path(appsync.__file__).parent
        self.assertEqual(step_callers([root / "appsync.py", root / "syncstep.py"]), [])


class DealCase(unittest.TestCase):
    """`ControllerTest`'s set-up and helpers without its tests."""
    setUp = ControllerTest.setUp
    born = ControllerTest.born
    make = ControllerTest.make


class DealControllerTest(DealCase):
    """The controller with deals on the deal worlds of `test_sync_steps.deal_pair`
    (01/08/2026, the window open), through the real write gate on a fake game."""

    def ctl(self, live, role, other, current=None, backups=None):
        current = current or CURRENT
        self.log = []
        self.game = FakeGame(self.log, live)
        self.mon = WriteMonitor(self.game, loaded(role, blockmap.current_date(live)))
        self.snaps = snapshots.SnapshotStore(os.path.join(self.dir, "snapshots"))
        other_role = "slave" if role == "master" else "master"
        if other is not None:
            self.snaps.save(other_role, other, blockmap.current_date(other), current[other_role])
        self.predumps = predump.PreDumpStore(os.path.join(self.dir, "predump"))
        self.backups = backups or FakeBackups(self.log)
        self.written = pair.WrittenStore(os.path.join(self.dir, "sync"))
        return self.controller()

    def controller(self):
        return appsync.SyncController(cfg(), pair_path=self.pair_path, written=self.written,
                                      snaps=self.snaps, predumps=self.predumps, backups=self.backups,
                                      mon=self.mon, game=self.game)

    def status(self):
        return self.mon.status

    def assert_no_write(self):
        self.assertEqual(self.game.writes, [])
        self.assertNotIn("write_ranges", self.log)
        self.assertEqual(self.backups.created, [])

    def pair_now(self):
        return pair.load(self.pair_path)

    def worlds(self, owner=None):
        master, slave = stp.deal_pair(owner)
        return bytes(master), bytes(slave)

    def born_with(self, slave, deals_, **fields):
        fields.setdefault("b_digest", overlay.club_digest(slave, B))
        fields.setdefault("next_deal", max((d.number for d in deals_), default=0) + 1)
        return self.born(deals=tuple(deals_), **fields)


class DealWiringTest(DealControllerTest):
    """R66 (6): every step and turn call passes the pair's deals; the hand-over; the two
    presses (the owner's decision on OPEN-6)."""

    def test_window_master_step_with_a_written_deal_does_not_return_b(self):
        after, slave, d, every = stp.written_pair(deals_mod.SALE_AB)
        digest = overlay.club_digest(slave, B)
        self.born_with(slave, every, b_digest=digest)
        c = self.ctl(after, "master", slave)
        n = full_names(after)
        move = giro.next_move(after, slave, A, B, digest, pending_deals=every)
        self.assertEqual(c.view(self.status(), CURRENT),
                         advisor.SyncView(world="slave", text=synctext.reason(move, n), step_needed=False,
                                          press_asked=True))
        # nothing written, the digest of the deal's step kept (no return over the deal)
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("nothing", []))
        self.assert_no_write()
        self.assertEqual(self.pair_now().b_digest, digest)
        # without the deals the same master step stops: the moved player
        self.assertIn("user_clubs_deal", [f.code for f in steps.master_step(after, slave, A, B).verdict.findings])

    def test_window_slave_step_delivers_an_owner_b_option(self):
        after, slave, d, every = stp.written_pair("b")
        self.born_with(slave, every)
        c = self.ctl(slave, "slave", after)
        result, lines = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual(result, "ok")
        received = synctext.finding(gate.Finding("deal_received", gate.NOTE, (d.number, d.kind, d.player)),
                                    full_names(after))
        self.assertIn(received, lines)
        # without the deals the slave step delivers nothing (since R67 it stops on the loan)
        plain = steps.slave_step(after, slave, A, B, overlay.club_digest(slave, B))
        self.assertNotIn("deal_received", [f.code for f in plain.verdict.findings])
        self.assertEqual(plain.verdict.kind, gate.STOP)

    def test_preflight_hands_the_written_deal_to_the_slave_step(self):
        for kind in (deals_mod.SALE_AB, "b"):
            with self.subTest(kind):
                if kind == "b":
                    master, slave = self.worlds("b")
                    loan, d = stp.option_deals("b")
                    every = (loan, d)
                else:
                    master, slave = self.worlds()
                    loan, d = None, deal_new(kind)
                    every = (d,)
                self.born_with(slave, every)
                real, seen = steps.slave_step, []

                def spy(*args, **kw):
                    step = real(*args, **kw)
                    seen.append((kw.get("pending_deals"), step))
                    return step
                to_slave = giro.Move("slave", "b_match_first", True, None, None)
                with mock.patch.object(proven, "DEAL_KINDS", ON), \
                        mock.patch.object(giro, "next_move", return_value=to_slave), \
                        mock.patch.object(steps, "slave_step", side_effect=spy):
                    c = self.ctl(master, "master", slave)
                    pre = c.preflight(self.status(), CURRENT)
                self.assertEqual(pre.stop, "")
                self.assertEqual(pre.stages, syncchain.plan("master", "slave", True))
                handed, step = seen[-1]
                self.assertEqual({x.number: x.state for x in handed}[d.number], "master_written")
                self.assertIn("deal_received", [f.code for f in step.verdict.findings])
                # the deal states as the pair holds them (no hand-over): no delivery, a stop
                # (task-13-report's silent GO of an owner-B option is a `loan_differs` stop since R67)
                after = bytes(deals_mod.master_side(master, slave, A, B, d, loan))
                plain = real(after, slave, A, B, overlay.club_digest(slave, B), None, pending_deals=every)
                codes = [f.code for f in plain.verdict.findings]
                self.assertEqual((plain.verdict.kind, "deal_received" in codes), (gate.STOP, False))
                self.assertIn("loan_differs" if kind == "b" else "user_clubs_deal", codes)
                self.assertEqual(self.pair_now().deals, every)          # the pair untouched

    def test_two_presses_for_a_deal(self):
        master, slave = self.worlds()
        d = deal_new(deals_mod.SALE_AB)
        digest = overlay.club_digest(slave, B)
        self.born_with(slave, (d,))
        with mock.patch.object(proven, "DEAL_KINDS", frozenset({"sale_ab"})):
            c = self.ctl(master, "master", slave)
            n = full_names(master)
            move = giro.next_move(master, slave, A, B, digest, pending_deals=(d,))
            self.assertEqual((move.world, move.reason, move.may_advance), ("master", "deal_to_write", False))
            self.assertEqual(c.view(self.status(), CURRENT),
                             advisor.SyncView(world="master", text=synctext.reason(move, n), step_needed=True,
                                              press_asked=True))
            # first press: write, reload, check, in the master only
            pre = c.preflight(self.status(), CURRENT)
            self.assertEqual([(s.kind, s.role) for s in pre.stages],
                             [("write", "master"), ("reload", "master"), ("verify", "master")])
            result, _lines = c.do_write(self.status(), frozenset(), CURRENT)
            self.assertEqual(result, "ok")
            pend = self.pair_now().pending
            written = self.written.load(pend.written_sha256)
            self.assertEqual((pend.recipe, pend.b_digest), ("deal", digest))
            self.assertEqual(written, bytes(deals_mod.master_side(master, slave, A, B, d)))
            self.assertEqual(self.pair_now().deals, (d,))               # moves only at the check
            reloaded = stp.noisy(written, RELOAD_NOISE)
            self.game.memory[BASE] = reloaded
            got = c.do_verify(self.status(), saved("master"))
        self.assertEqual(got, ("ok", [synctext.deal_event("deal_master_written", 1, AP, full_names(reloaded)),
                                      synctext.VERIFIED]))
        p = self.pair_now()
        self.assertEqual(p.deals, (dataclasses.replace(d, state="master_written", master_version=12,
                                                       master_digest=digest),))
        self.assertEqual((p.pending, p.b_digest), (None, digest))
        # the advice: the second press, to the slave
        current = saved("master")
        move = giro.next_move(reloaded, slave, A, B, digest, pending_deals=p.deals)
        self.assertEqual((move.world, move.reason, move.may_advance), ("slave", "deal_to_slave", False))
        self.assertEqual(c.view(self.status(), current),
                         advisor.SyncView(world="slave", text=synctext.reason(move, full_names(reloaded)),
                                          step_needed=False, press_asked=True))
        pre = c.preflight(self.status(), current)
        self.assertEqual([(s.kind, s.role) for s in pre.stages],
                         [("switch", "slave"), ("write", "slave"), ("tables", "slave"),   # TABLE_COPY on (13/12/2026)
                          ("reload", "slave"), ("verify", "slave")])
        # second press, in the slave, whatever the deal switch (R42): delivered and checked
        c = self.ctl(slave, "slave", reloaded, current)
        result, lines = c.do_write(self.status(), frozenset(), current)
        self.assertEqual(result, "ok")
        self.assertIn(synctext.finding(gate.Finding("deal_received", gate.NOTE, (1, d.kind, AP)),
                                       full_names(reloaded)), lines)
        pend = self.pair_now().pending
        self.assertEqual(pend.recipe, "loop_slave")
        self.game.memory[BASE] = stp.noisy(self.written.load(pend.written_sha256), RELOAD_NOISE)
        result, lines = c.do_verify(self.status(), saved("slave", current))
        self.assertEqual(result, "ok")
        self.assertIn(synctext.deal_event("deal_done", 1, AP, full_names(self.game.memory[BASE])), lines)
        self.assertEqual(self.pair_now().deals[0].state, "done")
        self.assertEqual((self.pair_now().deals[0].slave_version, self.pair_now().pending), (12, None))


class DealSwitchTest(DealControllerTest):
    """Ruling R42: the window writes a `new` deal only when its function is on."""

    def test_window_master_step_stops_a_deal_whose_function_is_off(self):
        cases = {
            "function off": (None, deal_new(deals_mod.SALE_AB), frozenset(),
                             lambda n: synctext.deal_not_proven_step(1, "sale_ab", n)),
            "an option off": ("b", stp.option_deals("b")[1], frozenset(),
                              lambda n: synctext.deal_not_proven_step(2, "option_owner_b", n)),
            "a term set": (None, deal_new(deals_mod.SALE_AB, bonus_win=5), ON,
                           lambda n: synctext.deal_refusal("term_not_proven", n, ("bonus_win",))),
        }
        for name, (owner, d, kinds, text) in cases.items():
            with self.subTest(name):
                master, slave = self.worlds(owner)
                every = (stp.option_deals("b")[0], d) if owner == "b" else (d,)
                self.born_with(slave, every)
                with mock.patch.object(proven, "DEAL_KINDS", kinds):
                    c = self.ctl(master, "master", slave)
                    want = text(full_names(master))
                    self.assertEqual(c.view(self.status(), CURRENT).blocked, want)
                    self.assertEqual(c.preflight(self.status(), CURRENT), appsync.Preflight((), stop=want))
                    self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("failed", [want]))
                self.assert_no_write()
                self.assertEqual((self.pair_now().pending, self.pair_now().deals), (None, every))

    def test_window_writes_a_deal_whose_function_is_on(self):
        master, slave = self.worlds()
        d = deal_new(deals_mod.SALE_BA)
        self.born_with(slave, (d,))
        with mock.patch.object(proven, "DEAL_KINDS", frozenset({"sale_ba"})):
            c = self.ctl(master, "master", slave)
            self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT)[0], "ok")
        self.assertEqual(self.pair_now().pending.recipe, "deal")
        self.assertEqual(self.game.memory[BASE], bytes(deals_mod.master_side(master, slave, A, B, d)))

    def test_slave_receives_a_master_written_deal_whatever_the_switch(self):
        for kinds in (frozenset(), ON):
            with self.subTest(on=bool(kinds)):
                after, slave, d, every = stp.written_pair(deals_mod.SALE_BA)
                self.born_with(slave, every)
                with mock.patch.object(proven, "DEAL_KINDS", kinds):
                    c = self.ctl(slave, "slave", after)
                    self.assertTrue(c.view(self.status(), CURRENT).step_needed)
                    self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT)[0], "ok")
                self.assertEqual(self.pair_now().pending.recipe, "loop_slave")

    def test_deal_switch_stop_reads_the_lowest_new_deal(self):
        first, second = deal_new(deals_mod.SALE_BA, number=3), deal_new(deals_mod.SALE_AB, number=7)
        step = steps.Step("deal", b"x", gate.verdict([]))
        n = names()
        self.assertEqual(appsync.deal_switch_stop(step, (second, first), n, frozenset({"sale_ab"}), frozenset()),
                         synctext.deal_not_proven_step(3, "sale_ba", n))
        self.assertEqual(appsync.deal_switch_stop(step, (second, first), n, frozenset({"sale_ba"}), frozenset()), "")
        self.assertEqual(appsync.deal_switch_stop(steps.Step("return_b", b"x", gate.verdict([])), (first,), n,
                                                  frozenset(), frozenset()), "")
        self.assertTrue(appsync.deal_switch_stop(step, (), n, ON, frozenset()).startswith(
            "Sincronizzazione non possibile"))


class DealVerifyTest(DealControllerTest):
    """Ruling R39: the deal states move at the verification, only on "verified"."""

    def verify_ready(self, role, before, written, other, deals_, recipe, live=None, digest="step-digest"):
        c = self.ctl(stp.noisy(written, RELOAD_NOISE) if live is None else live, role, other)
        number = self.predumps.save(role, A if role == "master" else B, "x", before,
                                    blockmap.current_date(before)).number
        self.pend = pair.Pending(role, recipe, self.written.save(written), number, 12, digest)
        self.born(b_digest="old", pending=self.pend, deals=tuple(deals_), next_deal=9)
        return self.controller()

    def test_verified_deal_write_moves_the_lowest_new_deal(self):
        master, slave = self.worlds()
        low, high = deal_new(deals_mod.SALE_AB, number=2), deal_new(deals_mod.SALE_BA, number=5)
        written = bytes(deals_mod.master_side(master, slave, A, B, low))
        c = self.verify_ready("master", master, written, slave, (high, low), "deal")
        result, lines = c.do_verify(self.status(), saved("master"))
        self.assertEqual(result, "ok")
        self.assertEqual(lines, [synctext.deal_event("deal_master_written", 2, AP,
                                                     full_names(stp.noisy(written, RELOAD_NOISE))),
                                 synctext.VERIFIED])
        p = self.pair_now()
        self.assertEqual(p.deals, (high, dataclasses.replace(low, state="master_written", master_version=12,
                                                             master_digest="step-digest")))
        self.assertEqual((p.b_digest, p.pending), ("step-digest", None))

    def test_verified_delivery_moves_every_master_written_deal(self):
        master, slave = self.worlds("a")
        loan, option = stp.option_deals("a", "master_written")
        sale = stp.a_deal(deals_mod.SALE_BA, "master_written", number=3)
        written = edited(slave)
        c = self.verify_ready("slave", slave, written, master, (loan, option, sale), "loop_slave")
        result, lines = c.do_verify(self.status(), saved("slave"))
        self.assertEqual(result, "ok")
        n = full_names(stp.noisy(written, RELOAD_NOISE))
        self.assertEqual(lines[:-1], [synctext.deal_event("deal_exercised", 1, AP, n, "Frosinone"),
                                      synctext.deal_event("deal_done", 2, AP, n),
                                      synctext.deal_event("deal_done", 3, BP, n)])
        self.assertEqual([(x.number, x.state, x.slave_version) for x in self.pair_now().deals],
                         [(1, "exercised", None), (2, "done", 12), (3, "done", 12)])

    def test_lost_differs_and_failed_move_no_deal(self):
        master, slave = self.worlds()
        d = deal_new(deals_mod.SALE_AB)
        written = bytes(deals_mod.master_side(master, slave, A, B, d))
        cases = {
            "lost": stp.noisy(master, RELOAD_NOISE),
            "differs": stp.noisy(written, RELOAD_NOISE + [layout.club_off(stp.C) + 0x40]),
            "not reloaded": written,
        }
        for name, live in cases.items():
            with self.subTest(name):
                c = self.verify_ready("master", master, written, slave, (d,), "deal", live=live)
                self.assertEqual(c.do_verify(self.status(), saved("master"))[0], "failed")
                self.assertEqual(self.pair_now().deals, (d,))
        with self.subTest("failed"):
            c = self.verify_ready("master", master, written, slave, (d,), "deal")
            with mock.patch.object(appsync, "check_pending", side_effect=SyncError("not whole")):
                self.assertEqual(c.do_verify(self.status(), saved("master"))[0], "failed")
            self.assertEqual((self.pair_now().deals, self.pair_now().pending), ((d,), self.pend))
        with self.subTest("a deal write with no new deal: the pending kept"):
            c = self.verify_ready("master", master, written, slave, (), "deal")
            self.assertEqual(c.do_verify(self.status(), saved("master"))[0], "failed")
            self.assertEqual(self.pair_now().pending, self.pend)

    def test_ended_at_a_verified_check(self):
        master, slave = self.worlds()
        loan = dataclasses.replace(dl.loan_with_option(deals_mod.LOAN_BA), option_fee=None)
        written = edited(master)
        c = self.verify_ready("master", master, written, slave, (loan,), "return_b")
        seen = []

        def state(m, s, deal):
            seen.append((m, s, deal))
            return "ended"
        with mock.patch.object(deals_mod, "loan_state", side_effect=state):
            result, lines = c.do_verify(self.status(), saved("master"))
        live = stp.noisy(written, RELOAD_NOISE)
        self.assertEqual((result, lines), ("ok", [synctext.deal_event("deal_ended", 1, BP, full_names(live),
                                                                      "Frosinone"), synctext.VERIFIED]))
        self.assertEqual(seen, [(live, slave, loan)])
        self.assertEqual(self.pair_now().deals, (dataclasses.replace(loan, state="ended"),))

    def test_ended_waits_without_the_other_photograph(self):
        master, slave = self.worlds()
        loan = dl.loan_with_option(deals_mod.LOAN_AB)
        written = edited(master)
        c = self.verify_ready("master", master, written, slave, (loan,), "return_b")
        with mock.patch.object(deals_mod, "loan_state", side_effect=AssertionError("read")):
            self.assertEqual(c.do_verify(self.status(), {"master": SAVED["master"], "slave": SHA_OLD}),
                             ("ok", [synctext.VERIFIED]))
        self.assertEqual(self.pair_now().deals, (loan,))


def sale(player=AP, **kw):
    return appsync.DealForm("sale", player, **{"fee": 10_000_000, "wage": 1_000_000, "contract_years": 3, **kw})


def loan_form(player=AP, **kw):
    return appsync.DealForm("loan", player, **{"fee": 1_000_000, "months": 6, **kw})


def swap_form(**kw):
    return appsync.DealForm("swap", AP, **{"other_player": BP, "fee": -5_000_000, "wage": 1_000_000,
                                           "contract_years": 2, "other_wage": 2_000_000,
                                           "other_contract_years": 4, **kw})


def on_loan(block, slot):
    out = bytearray(block)
    p = layout.player_off(slot)
    out[p + layout.PLAYER_LOAN_FLAG] = 1
    return bytes(out)


class RecordingBase(DealCase):
    """The controller on the deal worlds with a fake monitor and photographs (no game)."""

    def rec(self, master=None, slave=None, *, deals_=(), **fields):
        if master is None:
            master, slave = map(bytes, stp.deal_pair())
        fields.setdefault("b_digest", overlay.club_digest(slave, B))
        self.born(deals=tuple(deals_), next_deal=fields.pop("next_deal", len(deals_) + 1), **fields)
        self.master, self.slave = master, slave
        return self.make(FakeMonitor(master), FakeSnaps(slave=(slave, SHA_S)))

    def st(self):
        return loaded("master", blockmap.current_date(self.master))

    def pair_now(self):
        return pair.load(self.pair_path)

    def lines(self, c, *items):
        n = c._names(self.master)
        return [appsync.refusal_text(item, n, A, B) for item in items]


class DealRecordingTest(RecordingBase):
    """Recording a deal from the window (plan L604-L609, R42, R51, R60, R64 OPEN-9)."""

    def test_deal_check_lists_every_reason(self):
        forms = {
            "form_player_missing": (sale(None), [("form_player_missing", ())]),
            "form_player_unknown": (sale(4321), [("form_player_unknown", (4321,))]),
            "form_swap_sides": (swap_form(other_player=AP + 1), [("form_swap_sides", ())]),
            "form_fee_missing": (sale(fee=None), [("form_fee_missing", ())]),
            "form_fee_negative": (sale(fee=-1), [("form_fee_negative", ())]),
            "form_wage_missing": (sale(wage=None), [("form_wage_missing", (AP,))]),
            "form_years": (sale(contract_years=6), [("form_years", (AP,))]),
            "form_years of the other": (swap_form(other_contract_years=0), [("form_years", (BP,))]),
            "form_months": (loan_form(months=3), [("form_months", ())]),
            "form_option_not_loan": (sale(option_fee=5), [("form_option_not_loan", ())]),
            "form_option_half": (loan_form(option_fee=5), [("form_option_half", ())]),
            "option_years_missing": (loan_form(option_fee=5, option_wage=5), [("option_years_missing", ())]),
            "form_term_negative": (sale(solidarity=-1), [("form_term_negative", ("solidarity",))]),
        }
        with mock.patch.object(proven, "DEAL_KINDS", ON):
            for code, (form, want) in forms.items():
                with self.subTest(code):
                    c = self.rec()
                    self.assertEqual(c.deal_check(form, self.st(), CURRENT), self.lines(c, *want))
            with self.subTest("player_on_loan, A's player in the master"):
                master, slave = map(bytes, stp.deal_pair())
                c = self.rec(on_loan(master, dl.A_SLOT), slave)
                self.assertEqual(c.deal_check(sale(), self.st(), CURRENT),
                                 self.lines(c, ("player_on_loan", (AP,))))
            with self.subTest("player_on_loan, B's player in the slave"):
                master, slave = map(bytes, stp.deal_pair())
                c = self.rec(master, on_loan(slave, dl.B_SLOT))
                self.assertEqual(c.deal_check(sale(BP), self.st(), CURRENT),
                                 self.lines(c, ("player_on_loan", (BP,))))
            with self.subTest("term_not_proven"):
                c = self.rec()
                self.assertEqual(c.deal_check(sale(bonus_win=5, release_fee=1), self.st(), CURRENT),
                                 self.lines(c, ("term_not_proven", ("release_fee",)),
                                            ("term_not_proven", ("bonus_win",))))
            with self.subTest("pair_busy"):
                c = self.rec(deals_=(deal_new(deals_mod.SALE_BA),))
                self.assertEqual(c.deal_check(sale(), self.st(), CURRENT), self.lines(c, ("pair_busy", ())))
            with self.subTest("dates_differ"):
                master, slave = stp.deal_pair()
                syncfake.set_date(slave, DEAL_DAY + datetime.timedelta(1))
                c = self.rec(bytes(master), bytes(slave))
                self.assertEqual(c.deal_check(sale(), self.st(), CURRENT), self.lines(c, ("dates_differ", ())))
            with self.subTest("b_not_returned"):
                c = self.rec(b_digest=None)
                self.assertEqual(c.deal_check(sale(), self.st(), CURRENT),
                                 self.lines(c, ("b_not_returned", ())))
            with self.subTest("window_closed"):
                master, slave = stp.deal_pair()
                for block in (master, slave):
                    syncfake.set_date(block, datetime.date(2026, 9, 15))
                c = self.rec(bytes(master), bytes(slave))
                for form in (sale(), loan_form()):
                    self.assertEqual(c.deal_check(form, self.st(), CURRENT),
                                     self.lines(c, ("window_closed", ())))
            with self.subTest("club_entries_unknown"):
                c = self.rec()
                with mock.patch.object(deals_mod, "club_entries", side_effect=SyncError("club_entries")):
                    got = c.deal_check(sale(), self.st(), CURRENT)
                self.assertEqual(got, self.lines(c, ("club_entries_unknown", (B,))))
                # R74 (6): the registered name, not the block's
                self.assertIn("competizioni di Frosinone:", got[0])
            with self.subTest("table_full and newcomer_has_rows, from the details"):
                c = self.rec()
                details = [("table_full", B, ("full", layout.SHORT_TABLE)), ("table_full", A, ("table", 7)),
                           ("newcomer_has_rows", B, (AP,))]
                with mock.patch.object(deals_mod, "newcomer_refusals",
                                       return_value=["table_full", "newcomer_has_rows"]), \
                        mock.patch.object(deals_mod, "newcomer_details", return_value=details):
                    self.assertEqual(c.deal_check(sale(), self.st(), CURRENT),
                                     self.lines(c, ("table_full", (B, "full")), ("table_full", (A, "table")),
                                                ("newcomer_has_rows", (B, AP))))
        with self.subTest("kind_not_proven"):
            c = self.rec()
            self.assertEqual(c.deal_check(sale(), self.st(), CURRENT),
                             self.lines(c, ("kind_not_proven", ("sale_ab",))))
        with self.subTest("no_option"):
            c = self.rec(deals_=(dataclasses.replace(deal_new(deals_mod.SALE_AB), state="done"),))
            self.assertEqual(c.record_option(1, self.st(), CURRENT),
                             ("failed", self.lines(c, ("no_option", ()))))
        with self.subTest("a form that is whole: no line"):
            with mock.patch.object(proven, "DEAL_KINDS", ON):
                c = self.rec()
                for form in (sale(), sale(BP), swap_form(), loan_form(), loan_form(BP, months=12),
                             loan_form(option_fee=50_000, option_wage=37_500, option_contract_years=2)):
                    self.assertEqual(c.deal_check(form, self.st(), CURRENT), [])

    def test_newcomer_refusals_syncerror_is_a_stop_line(self):
        with mock.patch.object(proven, "DEAL_KINDS", ON):
            c = self.rec()
            with mock.patch.object(deals_mod, "newcomer_refusals", side_effect=SyncError("player 6000 gone")):
                self.assertEqual(c.deal_check(sale(BP), self.st(), CURRENT),
                                 self.lines(c, ("sync_error", ("player 6000 gone",))))
                self.assertEqual(c.record_deal(sale(BP), self.st(), CURRENT)[0], "failed")
        self.assertEqual(self.pair_now().deals, ())

    def test_deal_commands_refuse_before_the_master(self):
        c = self.rec()
        refusal = synctext.DEAL_NEEDS_MASTER.format(slot=cfg().master.slot)
        self.assertEqual(c.deal_check(sale(), loaded("slave"), CURRENT), [refusal])
        self.assertEqual(c.record_deal(sale(), NO_GAME, CURRENT), ("failed", [refusal]))
        self.assertEqual(c.deal_check(sale(), self.st(), {"master": SHA_M, "slave": SHA_OLD}),
                         [synctext.blocked("no_snapshot", names(), ("Frosinone", cfg().slave.slot))])
        # the hold of an unknown restore (R53): its text, every deal command
        held = synctext.blocked("deals_unknown", names(), (3,), 12)
        c = self.rec(blocked=pair.DEALS_UNKNOWN, blocked_detail=appsync.encode_detail((3,), 12))
        self.assertEqual(c.deal_check(sale(), self.st(), CURRENT), [held])
        self.assertEqual(c.record_deal(sale(), self.st(), CURRENT), ("failed", [held]))
        self.assertEqual(c.record_option(3, self.st(), CURRENT), ("failed", [held]))
        self.assertEqual(c.cancel_deal(3), ("failed", [held]))

    def test_record_deal_reads_the_rows_from_the_world_he_leaves(self):
        master, slave = map(bytes, stp.deal_pair())
        a_rows = usertables.own_rows(master, dl.A_SLOT, AP)
        b_rows = usertables.own_rows(slave, dl.B_SLOT, BP)
        self.assertNotEqual(a_rows, b_rows)
        cases = {"sale_ab": (sale(), a_rows, None), "sale_ba": (sale(BP), b_rows, None),
                 "swap": (swap_form(), a_rows, b_rows), "loan_ba": (loan_form(BP), b_rows, None)}
        with mock.patch.object(proven, "DEAL_KINDS", ON):
            for name, (form, rows, other) in cases.items():
                with self.subTest(name):
                    c = self.rec(master, slave)
                    result, lines = c.record_deal(form, self.st(), CURRENT)
                    self.assertEqual(result, "ok")
                    d = self.pair_now().deals[0]
                    self.assertEqual((d.kind, d.state, d.number, d.rows, d.other_rows),
                                     (name, "new", 1, rows, other))
                    self.assertEqual(lines, [synctext.DEAL_RECORDED,
                                             synctext.deal_line(1, appsync.deal_function(d, (d,)), d.player,
                                                                c._names(master))])
                    self.assertEqual(self.pair_now().next_deal, 2)

    def test_record_deal_sets_contract_loan_and_option_ends(self):
        cases = (
            (datetime.date(2026, 8, 10), datetime.date(2029, 8, 31), datetime.date(2027, 6, 30),
             1, datetime.date(2028, 8, 31), 3),
            (datetime.date(2027, 1, 15), datetime.date(2029, 8, 31), datetime.date(2027, 12, 31),
             3, datetime.date(2030, 8, 31), 2),
        )
        for date, contract, loan_end, years, option_end, sale_years in cases:
            with self.subTest(date=date):
                master, slave = stp.deal_pair()
                for block in (master, slave):
                    syncfake.set_date(block, date)
                # +0x108 of A's player (his contract end in the game): never read
                master[layout.player_off(dl.A_SLOT) + 0x108:layout.player_off(dl.A_SLOT) + 0x10C] = \
                    bytes([0xE8, 0x07, 1, 1])
                master, slave = bytes(master), bytes(slave)
                d = appsync.deal_of(sale(contract_years=sale_years), master, slave, A, B, 4, rows=False)
                self.assertEqual((d.date, d.contract_end, d.number), (date, contract, 4))
                d = appsync.deal_of(loan_form(months=12, option_fee=5, option_wage=6,
                                              option_contract_years=years), master, slave, A, B, 4, rows=False)
                self.assertEqual((d.loan_end, d.option_end, d.option_fee, d.option_wage),
                                 (loan_end, option_end, 5, 6))
                # through the window: the recorded deal holds the same ends
                with mock.patch.object(proven, "DEAL_KINDS", ON):
                    c = self.rec(master, slave)
                    self.assertEqual(c.record_deal(sale(contract_years=sale_years), self.st(), CURRENT)[0], "ok")
                self.assertEqual(self.pair_now().deals[0].contract_end, contract)

    def test_option_end_preview_shows_the_date_to_be_written(self):
        c = self.rec()
        st = self.st()
        self.assertEqual(c.option_end_preview(loan_form(months=12, option_fee=5, option_wage=5,
                                                        option_contract_years=1), st),
                         datetime.date(2028, 8, 31))
        self.assertEqual(c.option_end_preview(loan_form(option_fee=5, option_wage=5, option_contract_years=2), st),
                         datetime.date(2028, 8, 31))
        for form in (sale(), loan_form(option_fee=5, option_wage=5), loan_form(),
                     loan_form(option_fee=5, option_wage=5, option_contract_years=6)):
            self.assertIsNone(c.option_end_preview(form, st))
        self.assertIsNone(c.option_end_preview(loan_form(option_fee=5, option_wage=5, option_contract_years=1),
                                               loaded("slave")))

    def test_record_deal_refused_while_function_off(self):
        c = self.rec()
        before = pathlib.Path(self.pair_path).read_bytes()
        for form, function in ((sale(), "sale_ab"), (sale(BP), "sale_ba"), (swap_form(), "swap"),
                               (loan_form(), "loan_ab_1231"), (loan_form(BP, months=12), "loan_ba_0630")):
            with self.subTest(function):
                self.assertEqual(c.record_deal(form, self.st(), CURRENT),
                                 ("failed", self.lines(c, ("kind_not_proven", (function,)))))
        self.assertEqual(pathlib.Path(self.pair_path).read_bytes(), before)

    def test_term_refused_while_off(self):
        with mock.patch.object(proven, "DEAL_KINDS", ON):
            c = self.rec()
            self.assertEqual(c.record_deal(sale(bonus_appearance=3), self.st(), CURRENT),
                             ("failed", self.lines(c, ("term_not_proven", ("bonus_appearance",)))))
            with mock.patch.object(proven, "DEAL_TERMS", frozenset({"bonus_appearance"})):
                self.assertEqual(c.record_deal(sale(bonus_appearance=37_500), self.st(), CURRENT)[0], "ok")
        self.assertEqual(self.pair_now().deals[0].bonus_appearance, 37_500)

    def test_recorded_deal_becomes_the_master_step(self):
        with mock.patch.object(proven, "DEAL_KINDS", ON):
            c = self.rec()
            self.assertEqual(c.record_deal(sale(), self.st(), CURRENT)[0], "ok")
            view = c.view(self.st(), CURRENT)
        p = self.pair_now()
        move = giro.next_move(self.master, self.slave, A, B, p.b_digest, pending_deals=p.deals)
        self.assertEqual(move.reason, "deal_to_write")
        self.assertEqual(view, advisor.SyncView(world="master", text=synctext.reason(move, c._names(self.master)),
                                                step_needed=True, press_asked=True))

    def test_pair_busy_follows_r51(self):
        d = deal_new(deals_mod.SALE_AB)
        for state, busy in (("new", True), ("master_written", True), ("done", False), ("ended", False),
                            ("exercised", False)):
            with self.subTest(state):
                self.assertEqual(appsync.pair_busy(pair.Pair(deals=(dataclasses.replace(d, state=state),))), busy)
        with self.subTest("a pending write"):
            self.assertTrue(appsync.pair_busy(pair.Pair(pending=pair.Pending("master", "return_b", "x", 1, 2, None))))
        with self.subTest("a blocked pair"):
            self.assertTrue(appsync.pair_busy(pair.Pair(blocked="write_failed")))
        self.assertFalse(appsync.pair_busy(pair.Pair()))

    def test_running_loan_player_refused_at_recording_and_a_stop_at_the_write(self):
        master, slave = map(bytes, stp.deal_pair())
        loaned = on_loan(master, dl.A_SLOT)
        with mock.patch.object(proven, "DEAL_KINDS", ON):
            c = self.rec(loaned, slave)
            self.assertEqual(c.record_deal(sale(), self.st(), CURRENT),
                             ("failed", self.lines(c, ("player_on_loan", (AP,)))))
            # recorded before the loan (another way): the master's step stops (R61 (5)), no write
            step = steps.master_step(loaned, slave, A, B, None, pending_deals=(deal_new(deals_mod.SALE_AB),))
            self.assertEqual((step.recipe, step.block, [f.code for f in step.verdict.findings]),
                             ("deal", None, ["sync_error"]))
            c = self.rec(loaned, slave, deals_=(deal_new(deals_mod.SALE_AB),))
            self.assertEqual(c.view(self.st(), CURRENT).blocked, appsync._step_stop(step, c._names(loaned)))

    def test_cancel_refused_while_a_write_waits(self):
        d = deal_new(deals_mod.SALE_AB)
        c = self.rec(deals_=(d,), pending=pair.Pending("master", "return_b", "x", 1, 2, None))
        self.assertEqual(c.cancel_deal(1), ("failed", [synctext.cancel_refusal("cancel_pending", 1)]))
        self.assertEqual(self.pair_now().deals, (d,))

    def test_cancel_retires_the_number(self):
        d = deal_new(deals_mod.SALE_AB)
        written = stp.a_deal(deals_mod.SALE_BA, "master_written", number=2)
        c = self.rec(deals_=(d, written), next_deal=3)
        self.assertEqual(c.cancel_deal(2), ("failed", [synctext.cancel_refusal("cancel_not_new", 2)]))
        self.assertEqual(c.cancel_deal(9), ("failed", [synctext.cancel_refusal("cancel_unknown", 9)]))
        self.assertEqual(c.cancel_deal(1), ("ok", [synctext.deal_event("deal_cancelled", 1, None, names())]))
        p = self.pair_now()
        self.assertEqual((p.deals, p.next_deal), ((written,), 3))
        # the next deal takes number 3, never 1 again
        c = self.rec(deals_=(), next_deal=3)
        with mock.patch.object(proven, "DEAL_KINDS", ON):
            self.assertEqual(c.record_deal(sale(), self.st(), CURRENT)[0], "ok")
        self.assertEqual([x.number for x in self.pair_now().deals], [3])

    def test_record_option_for_a_loan_of_either_direction(self):
        for owner, function in (("a", "option_owner_a"), ("b", "option_owner_b")):
            with self.subTest(owner):
                master, slave = map(bytes, stp.deal_pair(owner))
                loan = dl.loan_with_option(deals_mod.LOAN_AB if owner == "a" else deals_mod.LOAN_BA)
                c = self.rec(master, slave, deals_=(loan,))
                self.assertEqual(c.record_option(1, self.st(), CURRENT),
                                 ("failed", self.lines(c, ("kind_not_proven", (function,)))))
                with mock.patch.object(proven, "DEAL_KINDS", frozenset({function})):
                    result, lines = c.record_option(1, self.st(), CURRENT)
                self.assertEqual(result, "ok")
                d = self.pair_now().deals[1]
                self.assertEqual(d, appsync.option_deal(loan, 2, DEAL_DAY))
                self.assertEqual(lines, [synctext.DEAL_RECORDED,
                                         synctext.deal_line(2, function, loan.player, c._names(master))])
                # an option already recorded, or a loan not done: no_option
                self.assertEqual(c.record_option(1, self.st(), CURRENT),
                                 ("failed", self.lines(c, ("no_option", ()))))

    def test_record_option_only_for_a_running_done_loan_with_an_option(self):
        master, slave = map(bytes, stp.deal_pair("a"))
        loan = dl.loan_with_option(deals_mod.LOAN_AB)
        cases = {"written, not done": dataclasses.replace(loan, state="master_written"),
                 "exercised": dataclasses.replace(loan, state="exercised"),
                 "no option fee": dataclasses.replace(loan, option_fee=None),
                 "a sale": dataclasses.replace(deal_new(deals_mod.SALE_AB), state="done")}
        with mock.patch.object(proven, "DEAL_KINDS", ON):
            for name, d in cases.items():
                with self.subTest(name):
                    c = self.rec(master, slave, deals_=(d,))
                    self.assertEqual(c.record_option(1, self.st(), CURRENT),
                                     ("failed", self.lines(c, ("no_option", ()))))
            for state in ("ended", "not_ended"):
                with self.subTest(loan_state=state):
                    c = self.rec(master, slave, deals_=(loan,))
                    with mock.patch.object(deals_mod, "loan_state", return_value=state):
                        self.assertEqual(c.record_option(1, self.st(), CURRENT),
                                         ("failed", self.lines(c, ("no_option", ()))))
            c = self.rec(master, slave, deals_=(loan,))
            self.assertEqual(c.record_option(1, self.st(), CURRENT)[0], "ok")


class DealRestoreTest(DealControllerTest):
    """The restore rule's controller side (R41, R54, R71 (4)): step 0 before any file
    moves, the Registro lines after, a hold when the rule still raises."""

    def written_deal(self, **kw):
        return stp.a_deal(deals_mod.SALE_AB, "master_written", master_version=12, master_digest="D", **kw)

    def test_restore_check_refuses_a_master_only_restore_across_a_deal(self):
        self.born(deals=(self.written_deal(),), next_deal=2)
        c = self.make()
        before = pathlib.Path(self.pair_path).read_bytes()
        self.assertEqual(c.restore_check(12, "master"), synctext.recover_deal_refused(12, (1,)))
        self.assertEqual(c.restore_check(13, "master"), "")
        self.assertEqual(c.restore_check(12, None), "")
        self.assertEqual(c.restore_check(12, "slave"), "")
        # the dry run of the rule raises: refused too, nothing changed
        with mock.patch.object(pair, "after_restore", side_effect=ValueError("orphan option 4")):
            self.assertEqual(c.restore_check(13, None), c._error("orphan option 4"))
        self.assertEqual(pathlib.Path(self.pair_path).read_bytes(), before)
        # a pair file not written first (F-5)
        c.unsaved = "non scritto"
        with mock.patch.object(pair, "save", side_effect=fileio.Busy("coppia.json")):
            self.assertTrue(c.restore_check(13, None))

    def test_restored_returns_the_registro_lines(self):
        new = deal_new(deals_mod.SALE_BA)
        done = stp.a_deal(deals_mod.SALE_AB, "done", number=2, master_version=15, slave_version=20,
                          master_digest="D2")
        self.born(deals=(new, done), next_deal=3, b_digest="after")
        c = self.make()
        lines = c.restored(20)
        self.assertEqual(lines, [synctext.restore_line("deal_dropped_restore", 1, 20, names()),
                                 synctext.restore_line("deal_rolled_back", 2, 20, names())])
        p = self.pair_now()
        self.assertEqual([(x.number, x.state) for x in p.deals], [(2, "master_written")])
        self.assertEqual((p.b_digest, p.next_deal, p.blocked), ("D2", 3, ""))
        # «Recupera slot» of the slave passes its world: a known one-slot restore
        self.born(deals=(new, done), next_deal=3, b_digest="after")
        c = self.make()
        self.assertEqual(c.restored(20, partial=True, role="slave"), lines)
        self.assertEqual(self.pair_now().blocked, "")
        # without the world: an unknown copy (R53): nothing rolled back, no digest; a done
        # sale alone holds nothing (R64 OPEN-3), a written deal holds
        self.born(deals=(new, done), next_deal=3, b_digest="after")
        c = self.make()
        c.restored(20, partial=True)
        p = self.pair_now()
        self.assertEqual(([(x.number, x.state) for x in p.deals], p.b_digest, p.blocked), ([(2, "done")], None, ""))
        self.born(deals=(self.written_deal(),), next_deal=2, b_digest="after")
        c = self.make()
        c.restored(20, partial=True)
        self.assertEqual(self.pair_now().blocked, pair.DEALS_UNKNOWN)

    def test_restored_holds_when_the_rule_still_raises(self):
        d = self.written_deal()
        self.born(deals=(d,), next_deal=2, b_digest="D", base_sha256="77" * 32,
                  bases=((10, "77" * 32),), pending=pair.Pending("slave", "loop_slave", "x", 1, 2, None))
        c = self.make()
        with mock.patch.object(pair, "after_restore", side_effect=ValueError("restore_refused")):
            lines = c.restored(12, partial=True, role="master")
        p = self.pair_now()
        self.assertEqual(lines, [synctext.blocked(pair.DEALS_UNKNOWN, names(), (1,), 12)])
        self.assertEqual((p.blocked, appsync.decode_detail(p.blocked_detail)), (pair.DEALS_UNKNOWN, ((1,), 12)))
        self.assertEqual((p.deals, p.next_deal, p.b_digest, p.base_sha256, p.bases, p.pending, p.born),
                         ((d,), 2, None, None, (), None, True))
        self.assertEqual(c.view(loaded("master"), CURRENT).blocked, lines[0])

    def test_copy_without_the_master_write_above_master_version_stops(self):
        # "Before Task 14" case (a): copy 13 of the master lacks the deal's master write
        # (written at 12); the restore keeps the deal written and its digest; the delivery stops
        master, slave = self.worlds()
        d = stp.a_deal(deals_mod.SALE_AB, "done", master_version=12, slave_version=14,
                       master_digest=overlay.club_digest(slave, B))
        self.born_with(slave, (d,), b_digest="after the delivery")
        c = self.ctl(master, "master", slave)
        c.restored(13)
        p = self.pair_now()
        self.assertEqual((p.deals[0].state, p.b_digest), ("master_written", overlay.club_digest(slave, B)))
        pre = c.preflight(self.status(), CURRENT)
        self.assertEqual(pre.stages, ())
        # R76 (A-I-1): the named stop with its way out (before: the technical `sync_error`)
        want = synctext.finding(gate.Finding("deal_not_in_master", gate.STOP, (d.number, 12)), names())
        self.assertIn(want, pre.stop)
        c = self.ctl(slave, "slave", master)
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT)[0], "failed")
        self.assert_no_write()

    def test_restore_of_the_pre_restore_copy_with_an_unchecked_deal_stops(self):
        # case (c): the deal's write saved but not checked, a restore of copy 10 (its
        # "prima del ripristino" copy 11 holds the write), then a restore of copy 11
        master, slave = self.worlds()
        d = deal_new(deals_mod.SALE_AB)
        after = bytes(deals_mod.master_side(master, slave, A, B, d))
        self.born_with(slave, (d,), pending=pair.Pending("master", "deal", "x", 1, 10, "D"))
        c = self.ctl(after, "master", slave, backups=Listed(10, 11))
        self.assertEqual(c.restored(10), [synctext.restore_line("deal_dropped_restore", 1, 10, names())])
        c.restored(11)
        p = self.pair_now()
        # R76 (B-I-1): copy 11 is the safety copy of the restore of copy 10, made while the
        # deal's write waited for its check: the deal comes back and the pair holds
        # `deals_unknown` (before: no deal, and the master's step stopped `user_clubs_deal`,
        # «passato … nei menu del gioco», false)
        self.assertEqual((p.deals, p.pending, p.next_deal, p.blocked), ((d,), None, 2, pair.DEALS_UNKNOWN))
        c = self.ctl(after, "master", slave)
        want = c._blocked_text()
        self.assertIn("l'affare n. 1", want)
        self.assertEqual(c.view(self.status(), CURRENT).blocked, want)
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("failed", [want]))
        self.assert_no_write()


class SyncCodesShownTest(DealControllerTest):
    """R76 (W-B item 2): the window shows the sync layer's new codes of W-A through synctext -
    the turn row `deal_needs_same_date` (number, master_version), the slave's stop
    `deal_not_in_master` (number, master_version), the notes `slave_day_first` (F) of a master
    step that writes nothing and `slave_lives_day` (F) - in the view and at the press."""
    F = D(2026, 12, 31)
    SAME_DATE = ("L'affare n. 1 è scritto nella master, ma la master e la slave non sono più insieme "
                 "alla data dell'affare: si porta nella slave solo con i due mondi a quella data. "
                 "Nessuna scrittura: chiudi il gioco, ripristina la copia n. 12 (di prima che "
                 "l'affare fosse scritto nella master) e registra di nuovo l'affare.")
    NOT_IN_MASTER = ("L'affare n. 1 risulta scritto nella master, ma il mondo della master non "
                     "contiene la sua scrittura (per esempio dopo un ripristino della master): non si "
                     "può portare nella slave. Nessuna scrittura: chiudi il gioco, ripristina la copia "
                     "n. 12 (di prima che l'affare fosse scritto nella master) e registra di nuovo "
                     "l'affare.")
    DAY_FIRST = "La slave deve prima passare da sola il 31/12/2026: per ora non porto nulla nella master."
    LIVES_DAY = "Il 31/12/2026 la slave deve passarlo da sola: per ora non porto nulla dalla master."

    def setUp(self):
        super().setUp()
        self.master, self.slave = self.worlds()
        self.born_with(self.slave, ())

    def boundary(self):
        return giro.Move("slave", "boundary", True, None, None, data=(self.F,))

    def test_the_turn_row_deal_needs_same_date(self):
        move = giro.Move("master", "", False, None, None, "deal_needs_same_date", (1, 12))
        for role, live, other in (("master", self.master, self.slave), ("slave", self.slave, self.master)):
            with self.subTest(role=role):
                c = self.ctl(live, role, other)
                with mock.patch.object(giro, "next_move", return_value=move):
                    self.assertEqual(c.view(self.status(), CURRENT).blocked, self.SAME_DATE)
                    self.assertEqual(c.preflight(self.status(), CURRENT).stop, self.SAME_DATE)

    def test_the_slave_stop_deal_not_in_master(self):
        move = giro.Move("slave", "deal_to_slave", False, None, None, data=(1,))
        step = steps.Step(steps.LOOP_SLAVE, None, gate.verdict(
            [gate.Finding("deal_not_in_master", gate.STOP, (1, 12))]))
        c = self.ctl(self.slave, "slave", self.master)
        with mock.patch.object(giro, "next_move", return_value=move), \
                mock.patch.object(steps, "slave_step", return_value=step):
            self.assertEqual(c.view(self.status(), CURRENT).blocked, self.NOT_IN_MASTER)
            self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("failed", [self.NOT_IN_MASTER]))
        self.assert_no_write()

    def test_the_master_note_slave_day_first(self):
        step = steps.Step(steps.NONE, None, gate.verdict([gate.Finding("slave_day_first", gate.NOTE, (self.F,))]))
        c = self.ctl(self.master, "master", self.slave)
        with mock.patch.object(giro, "next_move", return_value=self.boundary()), \
                mock.patch.object(steps, "master_step", return_value=step):
            view = c.view(self.status(), CURRENT)
            self.assertEqual((view.blocked, view.step_needed), ("", False))
            self.assertEqual(view.text, synctext.reason(self.boundary(), full_names(self.master)) + " " + self.DAY_FIRST)
            # at the press: nothing written, the note in the Registro (6366d0d: no line at all)
            self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("nothing", [self.DAY_FIRST]))
        self.assert_no_write()

    def test_the_slave_note_slave_lives_day(self):
        step = steps.Step(steps.NONE, None, gate.verdict([gate.Finding("slave_lives_day", gate.NOTE, (self.F,))]))
        c = self.ctl(self.slave, "slave", self.master)
        with mock.patch.object(giro, "next_move", return_value=self.boundary()), \
                mock.patch.object(steps, "slave_step", return_value=step):
            view = c.view(self.status(), CURRENT)
            # R79 (6): the turn's sentence once in the view; the note at the press
            self.assertEqual(view.text, synctext.reason(self.boundary(), full_names(self.master)))
            self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("nothing", [self.LIVES_DAY]))
        # a step that writes, or stops: its notes are not told this way
        for other in (steps.Step(steps.NONE, b"x", step.verdict),
                      steps.Step(steps.NONE, None, gate.verdict(list(step.verdict.findings) + [
                          gate.Finding("sync_error", gate.STOP, ("x",))]))):
            self.assertEqual(appsync.told_notes(other, names()), [])



class F3ViewTest(SyncCodesShownTest):
    """F-3: text 160 (the master behind with moves waiting: `ai_moves_waiting` in the view,
    whatever the master's step writes; R144), a11 (a P-state: the blocked text as the advice and
    the press's stop; the early warnings with the option-due line), a12 ([Q2-A]: the ask in the
    press's question), `view_key`."""
    WAITING = gate.Finding("ai_moves_waiting", gate.NOTE, (2, D(2026, 9, 26)))

    def master_view(self, step, reason="window_slave_first"):
        data = (2, D(2026, 9, 26)) if reason == "ai_moves_meet" else (D(2026, 9, 26),)
        move = giro.Move("slave", reason, True, None, None, data=data)
        c = self.ctl(self.master, "master", self.slave)
        with mock.patch.object(giro, "next_move", return_value=move),                 mock.patch.object(steps, "master_step", return_value=step):
            return c.view(self.status(), CURRENT), move

    def test_text_160_the_waiting_note_with_or_without_a_block(self):
        line = synctext.finding(self.WAITING, full_names(self.master))
        for block in (None, b"x"):                    # nothing to copy / B's matches to copy
            with self.subTest(block=block is not None):
                step = steps.Step(steps.RETURN_B, block, gate.verdict([self.WAITING]))
                view, move = self.master_view(step)
                self.assertEqual(view.blocked, "")
                self.assertTrue(view.text.endswith(" " + line))
        # `slave_day_first` keeps today's rule: not shown when the step writes
        first = gate.Finding("slave_day_first", gate.NOTE, (self.F,))
        view, _ = self.master_view(steps.Step(steps.RETURN_B, b"x", gate.verdict([first])))
        self.assertNotIn(self.DAY_FIRST, view.text)
        # `told_notes`' rule unchanged: a step that writes tells nothing through it
        self.assertEqual(appsync.told_notes(steps.Step(steps.RETURN_B, b"x", gate.verdict([self.WAITING])),
                                            names(), appsync.VIEW_NOTES), [])
        self.assertIn("ai_moves_waiting", appsync.VIEW_NOTES)
        self.assertNotIn("ai_moves_waiting", appsync.TOLD_NOTES)
        self.assertIn("ai_moves_meet", appsync.TOLD_NOTES)

    def test_r167_the_market_waiting_note_in_the_view(self):
        # R167 (text 196): club B's market waiting for the same date, said as text 160 is,
        # with or without a block, and with the `ai_moves_meet` reason too
        waiting = gate.Finding("b_market_waiting", gate.NOTE, (5, D(2026, 9, 26)))
        line = synctext.finding(waiting, full_names(self.master))
        for reason in ("window_slave_first", "ai_moves_meet"):
            for block in (None, b"x"):
                with self.subTest(reason=reason, block=block is not None):
                    view, _ = self.master_view(steps.Step(steps.RETURN_B, block, gate.verdict([waiting])), reason)
                    self.assertTrue(view.text.endswith(" " + line))
        self.assertNotIn("b_market_waiting", appsync.TOLD_NOTES)
        # M6 review D1: the turn rule's market reasons already say it: not told twice
        for reason in ("b_market_meet", "b_market_carry"):
            for block in (None, b"x"):
                with self.subTest(reason=reason, block=block is not None):
                    view, _ = self.master_view(steps.Step(steps.RETURN_B, block, gate.verdict([waiting])), reason)
                    self.assertNotIn(line, view.text)
        self.assertIn("b_market_meet", appsync.TOLD_NOTES)

    def test_text_160_is_not_said_twice_with_the_meet_reason(self):
        # m1: the `ai_moves_meet` sentence (master behind) already says the moves and the date
        # the master must not pass; the waiting note is left out, with or without a block
        for block in (None, b"x"):
            with self.subTest(block=block is not None):
                step = steps.Step(steps.RETURN_B, block, gate.verdict([self.WAITING]))
                view, move = self.master_view(step, "ai_moves_meet")
                self.assertEqual(view.text, synctext.reason(move, full_names(self.master), None,
                                                            blockmap.current_date(self.master)))
                self.assertEqual(view.text.count("La master non deve superare il"), 1)

    def test_a11_a_permanent_stop_is_the_advice_and_the_press_stop(self):
        move = giro.Move("master", "", False, None, None, "clash_on_lived_day", (D(2027, 1, 31),),
                         ahead=(("ahead_clash_on_lived_day", (D(2027, 1, 31),)),))
        c = self.ctl(self.slave, "slave", self.master)
        text = synctext.blocked("clash_on_lived_day", full_names(self.master), (D(2027, 1, 31),))
        with mock.patch.object(giro, "next_move", return_value=move):
            view = c.view(self.status(), CURRENT)
            self.assertEqual(view.blocked, text)
            self.assertEqual(view.warning, synctext.ahead(move, full_names(self.master))[0])
            self.assertEqual(c.preflight(self.status(), CURRENT).stop, text)
        self.assertIsNotNone(c.view_key())

    def test_a11_the_early_warning_with_the_option_due_line(self):
        move = giro.Move("slave", "boundary", True, None, None, data=(self.F,), warning="option_due",
                         warning_data=(3, 88, D(2027, 1, 30)),
                         ahead=(("ahead_clash_leg_b_match", (D(2027, 3, 14), D(2027, 3, 17), D(2027, 3, 18))),))
        c = self.ctl(self.slave, "slave", self.master)
        n = full_names(self.master)
        with mock.patch.object(giro, "next_move", return_value=move):
            view = c.view(self.status(), CURRENT)
        self.assertEqual(view.warning.splitlines(), [synctext.warning(move, n)] + synctext.ahead(move, n))

    def test_a12_the_q2a_ask_in_the_presss_question(self):
        u, dm = D(2027, 3, 14), D(2027, 3, 18)
        move = giro.Move("slave", "clash_jump", False, None, None, data=(u, dm, (6073,)))
        asks = [gate.Finding("jump", gate.ASK, (4, u, dm)),
                gate.Finding("clash_leg_b_match", gate.ASK, (u, (6073,), D(2027, 3, 17)))]
        for kept in (False, True):
            with self.subTest(clash_kept_b=kept):
                found = asks + ([gate.Finding("clash_kept_b", gate.ASK, (u, 680))] if kept else [])
                step = steps.Step(steps.LOOP_SLAVE, b"x", gate.verdict(found))
                c = self.ctl(self.slave, "slave", self.master)
                with mock.patch.object(giro, "next_move", return_value=move),                         mock.patch.object(steps, "slave_step", return_value=step):
                    pre = c.preflight(self.status(), CURRENT)
                self.assertEqual(pre.stop, "")
                self.assertIn("Accetti quella partita come l'ha simulata il gioco?", pre.question)
                self.assertIn("clash_leg_b_match", pre.accepted)
                self.assertEqual("anche all'altra domanda" in pre.question, kept)
                # «No» (the ask not accepted): nothing written
                with mock.patch.object(giro, "next_move", return_value=move),                         mock.patch.object(steps, "slave_step", return_value=step):
                    got = c.do_write(self.status(), frozenset({"jump", "clash_kept_b"}), CURRENT)
                self.assertEqual(got[0], "failed")
                self.assert_no_write()


class HeldRottoTest(DealCase):
    """R76 (review B m-8): after a restore or a registration coppia.json is written; a
    coppia.json.rotto another program holds is named (not «coppia.json non scritto») and
    renamed at the next action."""

    def test_a_held_rotto_is_named_and_renamed_later(self):
        for action in ("restored", "forget"):
            with self.subTest(action=action):
                self.born()
                rotto = self.pair_path + ".rotto"
                pathlib.Path(rotto).write_text("{rotto", encoding="utf-8")
                c = self.make()
                self.assertTrue(c.broken)
                reader = fio.Reader(rotto)                 # others may read it, not rename it
                try:
                    with mock.patch.object(fileio.time, "sleep"):
                        lines = getattr(c, action)()       # 6366d0d: `fileio.Busy` raised
                finally:
                    reader.close()
                self.assertEqual(lines, [synctext.ROTTO_NOT_RENAMED])
                self.assertIn("coppia.json.rotto", synctext.ROTTO_NOT_RENAMED)
                self.assertEqual((c.broken, c.unsaved, os.path.exists(rotto)), (False, "", True))
                self.assertTrue(os.path.exists(self.pair_path))
                self.assertEqual(c.retry_save(), "")       # the next action renames it
                self.assertFalse(os.path.exists(rotto))
                for old in pathlib.Path(self.dir).glob("coppia.json.rotto.*"):
                    old.unlink()


class StoppedPairDealTest(DealControllerTest):
    """R76 (review B m-5): a pair stopped by any stop tells that stop in the deal window, never
    «C'è ancora un passaggio da finire: prima «Esegui passaggio»», which only shows it again."""

    def test_every_deal_action_says_the_stop(self):
        master, slave = self.worlds("a")
        loan = dl.loan_with_option(deals_mod.LOAN_AB)
        self.born_with(slave, (loan,), blocked="write_failed", blocked_detail=appsync.encode_detail((3,)))
        c = self.ctl(master, "master", slave)
        stop = synctext.blocked("write_failed", names(), (3,))
        busy = synctext.deal_refusal("pair_busy", names())
        self.assertEqual(c.deal_form_refusals(self.status(), CURRENT), [stop])     # 6366d0d: [busy]
        self.assertEqual(c.deal_check(loan_form(), self.status(), CURRENT), [stop])
        self.assertEqual(c.record_deal(loan_form(), self.status(), CURRENT), ("failed", [stop]))
        self.assertEqual(c.option_check(1, self.status(), CURRENT), [stop])
        self.assertEqual(c.record_option(1, self.status(), CURRENT), ("failed", [stop]))
        self.assertEqual(self.pair_now().deals, (loan,))
        # a pending write, or a deal in course: «Esegui passaggio» is the way, as before
        self.born_with(slave, (loan, deal_new(deals_mod.SALE_BA, number=2)))
        c = self.ctl(master, "master", slave)
        self.assertIn(busy, c.deal_form_refusals(self.status(), CURRENT))


class HeldFileViewTest(DealControllerTest):
    """F-5 gaps (R76, W-B item 4; review B m-1, m-2, m-3): a file of DualML held by a real
    second handle (nobody else may read it) is the plain FILE_UNREADABLE stop - never «no
    photograph», never «[Errno 13] …» - and the view does not keep it once the file is free."""

    def setUp(self):
        super().setUp()
        self.master, self.slave = self.worlds()
        self.born_with(self.slave, ())

    def held_view(self, c, path):
        reader = fio.Reader(path, deny_read=True)
        try:
            with mock.patch.object(fileio.time, "sleep"):          # the retries take no real time
                return (c.view(self.status(), CURRENT), c.preflight(self.status(), CURRENT),
                        c.do_write(self.status(), frozenset(), CURRENT))
        finally:
            reader.close()

    def test_a_held_photograph(self):
        self.ctl(self.master, "master", self.slave)
        free = self.controller().view(self.status(), CURRENT)
        self.assertFalse(free.blocked)
        for name in ("slave.json", "slave.bin.z"):
            with self.subTest(held=name):
                c = self.controller()
                view, pre, got = self.held_view(c, os.path.join(self.dir, "snapshots", name))
                want = synctext.FILE_UNREADABLE.format(name=name, again=synctext.AGAIN_WINDOW)
                # 6366d0d: `no_snapshot` («carica lo slot … e salvalo»), kept until the key changed
                self.assertEqual((view.blocked, pre.stop, got), (want, want, ("failed", [want])))
                self.assertEqual(c.view(self.status(), CURRENT), free)         # not cached
        self.assert_no_write()

    def test_a_held_base(self):
        self.ctl(self.master, "master", self.slave)
        sha = pair.base_store(self.written).save(self.slave)
        self.born_with(self.slave, (), base_sha256=sha)
        free = self.controller().view(self.status(), CURRENT)
        c = self.controller()
        name = "base-%s.bin.z" % sha
        view, pre, got = self.held_view(c, os.path.join(self.dir, "sync", name))
        want = synctext.FILE_UNREADABLE.format(name=name, again=synctext.AGAIN_WINDOW)
        # 6366d0d: «I due mondi non si possono confrontare … Dettaglio tecnico: il file …», cached
        self.assertEqual((view.blocked, pre.stop, got), (want, want, ("failed", [want])))
        self.assertEqual(c.view(self.status(), CURRENT), free)
        self.assert_no_write()

    def test_a_held_pair_file_says_it_plainly(self):
        reader = fio.Reader(self.pair_path, deny_read=True)
        try:
            with mock.patch.object(fileio.time, "sleep"):
                c = self.make()
        finally:
            reader.close()
        self.assertEqual((c.unreadable, c.hold), (True, synctext.PAIR_UNREADABLE))
        self.assertNotIn("Errno", c.hold)                      # m-1: 6366d0d «[Errno 13] … 'C:\\…'»
        self.assertNotIn(os.path.dirname(self.pair_path), c.hold)


class RestoreStore(Listed):
    """`backups.BackupStore` as `restored` reads it: the copies listed and the safety copy the
    last restore made (`last_safety_version`)."""
    def __init__(self, *numbers, safety=None):
        super().__init__(*numbers)
        self.last_safety_version = safety

    def restore(self, number, safety):
        """One more restore: `safety` made, now the newest."""
        self.numbers += (safety,)
        self.last_safety_version = safety


class RestoreMarkControllerTest(DealControllerTest):
    """R76 (B-I-1), the controller on the deal worlds: the reviewer's two measured sequences
    (`probe_q1.py`), «Ripristina» copy 11 (safety copy 15), then «Ripristina» copy 15."""

    def test_safety_copy_of_a_loan_with_option(self):
        master, slave = self.worlds("a")
        loan = dl.loan_with_option(deals_mod.LOAN_AB, master_version=12, slave_version=13)
        self.born_with(slave, (loan,), bases=((9, "9" * 64),))
        store = RestoreStore(*range(1, 15))
        c = self.ctl(master, "master", slave, backups=store)
        store.restore(11, 15)
        self.assertEqual(c.restored(11), [synctext.restore_line("deal_dropped_restore", 1, 11, names())])
        store.restore(15, 16)
        lines = c.restored(15)
        p = self.pair_now()
        # 6366d0d: deals=(), no hold, «Esercita il riscatto» `no_option` for ever
        self.assertEqual((p.deals, p.blocked, p.b_digest), ((loan,), "", overlay.club_digest(slave, B)))
        self.assertEqual(lines, [synctext.restore_line("deal_back_restore", 1, 15, names())])
        self.assertEqual(lines, ["Affare n. 1: rimesso com'è nella copia di sicurezza n. 15."])
        deal, refused = appsync.option_refusals(1, master, slave, p, A, B, ON, frozenset())
        self.assertIsNotNone(deal)
        self.assertNotIn(("no_option", ()), refused)

    def test_safety_copy_of_a_sale_written_in_the_master(self):
        after, slave, d, every = stp.written_pair(deals_mod.SALE_AB)
        d = dataclasses.replace(d, master_version=12, master_digest=overlay.club_digest(slave, B))
        self.born_with(slave, (d,), bases=((9, "9" * 64),))
        store = RestoreStore(*range(1, 15))
        c = self.ctl(after, "master", slave, backups=store)
        store.restore(11, 15)
        c.restored(11)
        self.assertEqual(self.pair_now().deals, ())
        store.restore(15, 16)
        c.restored(15)
        p = self.pair_now()
        self.assertEqual((p.deals, p.blocked), ((d,), ""))
        # 6366d0d: the master's step stopped `user_clubs_deal` («passato … nei menu del gioco»,
        # false: DualML moved him); now the turn rule hands the deal to the slave
        view = self.ctl(after, "master", slave, backups=store).view(self.status(), CURRENT)
        self.assertEqual(view.blocked, "")
        self.assertNotIn("nei menu del gioco", view.text)
        self.assertEqual(view.text, synctext.reason(
            giro.next_move(after, slave, A, B, p.b_digest, pending_deals=p.deals), full_names(after)))
        self.assertIn("Affare n. 1 scritto nella master", view.text)

    def test_newest_copy_is_the_stores_safety_copy(self):
        # the restore's own safety copy, even when the listing reads one short or not at all
        loan = dl.loan_with_option(deals_mod.LOAN_AB, master_version=12, slave_version=13)
        for listing in ((1, 2, 3, 13), None):
            with self.subTest(listing=listing):
                self.born(deals=(loan,), next_deal=2, bases=((9, "9" * 64),))
                store = RestoreStore(*(listing or ()), safety=15)
                if listing is None:
                    store.list = mock.Mock(side_effect=fileio.Unreadable("meta.json"))
                c = self.make()
                c.backups = store
                c.restored(11)
                self.assertEqual([m.copy for m in self.pair_now().restores], [15])

    def test_newest_not_known_holds(self):
        # R79 (5): the listing raises and the restore made no safety copy: an unknown restore
        loan = dl.loan_with_option(deals_mod.LOAN_AB, master_version=12, slave_version=13)
        self.born(deals=(loan,), next_deal=2, bases=((9, "9" * 64),))
        store = RestoreStore(safety=None)
        store.list = mock.Mock(side_effect=fileio.Unreadable("meta.json"))
        c = self.make()
        c.backups = store
        c.restored(11)
        p = self.pair_now()
        self.assertEqual((p.deals, p.blocked, p.restores), ((loan,), pair.DEALS_UNKNOWN, ()))   # 96bb8e2: deals ()

    def test_recover_slot_of_the_safety_copy_is_refused_before_any_file(self):
        loan = dl.loan_with_option(deals_mod.LOAN_AB, master_version=12, slave_version=13)
        self.born(deals=(loan,), next_deal=2, bases=((9, "9" * 64),))
        c = self.make()
        c.backups = store = RestoreStore(*range(1, 15))
        store.restore(11, 15)
        c.restored(11)
        before = pathlib.Path(self.pair_path).read_bytes()
        for role in ("master", "slave"):
            with self.subTest(role=role):
                self.assertEqual(c.restore_check(15, role), synctext.recover_timeline_refused(15, (1,)))
        self.assertEqual(c.restore_check(15, None), "")
        self.assertEqual(pathlib.Path(self.pair_path).read_bytes(), before)


class DealDigestTest(DealControllerTest):
    """R66 (1), R68: what the advice shows while a deal waits, and after a restore."""

    def changed(self, slave):
        out = bytearray(slave)
        out[layout.player_off(dl.B_SLOT + 2) + stp.CONTRACT_END_REL] = 9      # renewed in the slave
        return bytes(out)

    def test_slave_edit_after_the_deal_write_shows_slave_changed_not_a_dead_press(self):
        after, slave, d, every = stp.written_pair(deals_mod.SALE_AB)
        d = dataclasses.replace(d, master_version=12)
        self.born_with(slave, (d,))
        edited_slave = self.changed(slave)
        want = synctext.blocked("deal_slave_changed", full_names(after), (1, 12))
        c = self.ctl(after, "master", edited_slave)
        self.assertEqual(c.view(self.status(), CURRENT).blocked, want)
        self.assertEqual(c.preflight(self.status(), CURRENT), appsync.Preflight((), stop=want))
        c = self.ctl(edited_slave, "slave", after)
        self.assertEqual(c.view(self.status(), CURRENT).blocked, want)
        self.assertEqual(c.preflight(self.status(), CURRENT), appsync.Preflight((), stop=want))

    def delivered_pair(self, slave):
        d = stp.a_deal(deals_mod.SALE_AB, "done", master_version=12, slave_version=20,
                       master_digest=overlay.club_digest(slave, B))
        self.born_with(slave, (d,), b_digest="the delivered block's")
        return d

    def test_restored_slave_matching_master_digest_is_delivered_again(self):
        after, slave, _d, _every = stp.written_pair(deals_mod.SALE_AB)
        for name, how in (("one slot, the slave", dict(partial=True, role="slave")), ("whole copy", {})):
            with self.subTest(name):
                d = self.delivered_pair(slave)
                c = self.ctl(after, "master", slave)
                self.assertEqual(c.restored(20, **how),
                                 [synctext.restore_line("deal_rolled_back", 1, 20, names())])
                p = self.pair_now()
                self.assertEqual((p.deals[0].state, p.b_digest), ("master_written", d.master_digest))
                move = giro.next_move(after, slave, A, B, p.b_digest, pending_deals=p.deals)
                self.assertEqual(move.reason, "deal_to_slave")
                self.assertEqual(c.view(self.status(), CURRENT).world, "slave")
                c = self.ctl(slave, "slave", after)
                result, lines = c.do_write(self.status(), frozenset(), CURRENT)
                self.assertEqual(result, "ok")
                self.assertIn(synctext.finding(gate.Finding("deal_received", gate.NOTE, (1, "sale_ab", AP)),
                                               full_names(after)), lines)
                self.game.memory[BASE] = stp.noisy(self.written.load(self.pair_now().pending.written_sha256),
                                                   RELOAD_NOISE)
                result, lines = c.do_verify(self.status(), saved("slave"))
                self.assertEqual(result, "ok")
                self.assertEqual((self.pair_now().deals[0].state, self.pair_now().deals[0].slave_version),
                                 ("done", 12))

    def test_restored_slave_differing_from_master_digest_still_stops_slave_changed(self):
        after, slave, _d, _every = stp.written_pair(deals_mod.SALE_AB)
        edited_slave = self.changed(slave)
        for name, how in (("one slot, the slave", dict(partial=True, role="slave")), ("whole copy", {})):
            with self.subTest(name):
                self.delivered_pair(slave)
                c = self.ctl(after, "master", edited_slave)
                c.restored(20, **how)
                want = synctext.blocked("deal_slave_changed", full_names(after), (1, 12))
                self.assertEqual(c.view(self.status(), CURRENT).blocked, want)
                with mock.patch.object(deals_mod, "slave_side", side_effect=AssertionError("delivered")):
                    c = self.ctl(edited_slave, "slave", after)
                    self.assertEqual(c.view(self.status(), CURRENT).blocked, want)
                    self.assertEqual(c.preflight(self.status(), CURRENT), appsync.Preflight((), stop=want))
                    self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT)[0], "failed")
                self.assert_no_write()


class DealRegistroTest(DealControllerTest):
    """The Registro lines at the write (R61 (4), R63 (6), R66 (7))."""

    def test_market_row_overwritten_logged_in_the_master(self):
        master, slave = self.worlds()
        d = deal_new(deals_mod.SALE_BA)
        self.born_with(slave, (d,))
        block = bytes(deals_mod.master_side(master, slave, A, B, d))
        rows = [(31, (77, 9001), (dl.B_SLOT, BP))]
        with mock.patch.object(proven, "DEAL_KINDS", ON), \
                mock.patch.object(usertables, "overwritten_market_rows", return_value=rows) as found:
            c = self.ctl(master, "master", slave)
            result, lines = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual(result, "ok")
        found.assert_called_once_with(master, block, A)
        self.assertEqual(lines[-1], synctext.market_row_overwritten("AS Roma", 9001, BP, full_names(master)))

    def test_market_row_overwritten_logged_in_the_slave(self):
        after, slave, d, every = stp.written_pair(deals_mod.SALE_AB)
        self.born_with(slave, every)
        real = steps.slave_step(after, slave, A, B, overlay.club_digest(slave, B), None, pending_deals=every)
        rows = [(4, (88, 9002), (dl.A_SLOT, AP))]
        with mock.patch.object(usertables, "overwritten_market_rows", return_value=rows) as found:
            c = self.ctl(slave, "slave", after)
            result, lines = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual(result, "ok")
        found.assert_called_once_with(slave, real.block, B)
        self.assertEqual(lines[-1], synctext.market_row_overwritten("Frosinone", 9002, AP, full_names(after)))

    def test_no_market_line_for_a_free_row(self):
        master, slave = self.worlds()
        d = deal_new(deals_mod.SALE_BA)
        self.born_with(slave, (d,))
        with mock.patch.object(proven, "DEAL_KINDS", ON):
            c = self.ctl(master, "master", slave)
            result, lines = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual((result, lines), ("ok", [synctext.safety_done(1, 12)]))
        # a loop with no deal to deliver never reads the market rows
        master, slave = sstep.slave_go()
        self.born(b_digest=overlay.club_digest(slave, B))
        with mock.patch.object(usertables, "overwritten_market_rows", side_effect=AssertionError("read")):
            c = self.ctl(slave, "slave", master)
            self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT)[0], "ok")

    def test_loan_end_notes_and_stops_reach_the_window_without_deals(self):
        # R66 (7): a written master step's note `loan_end_waits` is logged; `loan_end_jump`
        # is the advice's stop
        master, slave = sstep.master_go()
        self.born()
        waits = gate.Finding("loan_end_waits", gate.NOTE, (AP, datetime.date(2026, 12, 31)))
        out = edited(master)
        with mock.patch.object(steps, "master_step", return_value=step_of(out, waits)):
            c = self.ctl(master, "master", slave)
            result, lines = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual(result, "ok")
        self.assertIn(synctext.finding(waits, block_names(master)), lines)
        jump = gate.Finding("loan_end_jump", gate.STOP, (AP, datetime.date(2026, 12, 31)))
        self.born()
        with mock.patch.object(steps, "master_step", return_value=steps.Step("none", None, gate.verdict([jump]))):
            c = self.ctl(master, "master", slave)
            self.assertEqual(c.view(self.status(), CURRENT).blocked, synctext.finding(jump, block_names(master)))


class EverythingOffWindowTest(RecordingBase):
    """What the owner sees with every switch off (points 2, 5, 6, 7 of the brief)."""

    def test_everything_off_record_deal_and_record_option_refuse_every_function(self):
        self.assertEqual((proven.DEAL_KINDS, proven.DEAL_TERMS), (frozenset(), frozenset()))
        seen = set()
        for date in (DEAL_DAY, datetime.date(2027, 1, 15)):
            master, slave = stp.deal_pair()
            for block in (master, slave):
                syncfake.set_date(block, date)
            master, slave = bytes(master), bytes(slave)
            for form in (sale(), sale(BP), swap_form(), loan_form(), loan_form(BP), loan_form(months=12),
                         loan_form(BP, months=12)):
                c = self.rec(master, slave)
                function = appsync.deal_function(appsync.deal_of(form, master, slave, A, B, 1, rows=False), ())
                seen.add(function)
                with self.subTest(function=function, date=date):
                    self.assertEqual(c.record_deal(form, self.st(), CURRENT),
                                     ("failed", self.lines(c, ("kind_not_proven", (function,)))))
                    self.assertEqual(self.pair_now().deals, ())
        for owner in ("a", "b"):
            master, slave = map(bytes, stp.deal_pair(owner))
            loan = dl.loan_with_option(deals_mod.LOAN_AB if owner == "a" else deals_mod.LOAN_BA)
            c = self.rec(master, slave, deals_=(loan,))
            function = "option_owner_" + owner
            seen.add(function)
            self.assertEqual(c.record_option(1, self.st(), CURRENT),
                             ("failed", self.lines(c, ("kind_not_proven", (function,)))))
            self.assertEqual(self.pair_now().deals, (loan,))
        self.assertEqual(seen, set(deals_mod.FUNCTIONS))

    def test_everything_off_a_new_deal_is_never_written_from_the_window(self):
        master, slave = map(bytes, stp.deal_pair())
        d = deal_new(deals_mod.SALE_AB)
        c = self.rec(master, slave, deals_=(d,))
        want = synctext.deal_not_proven_step(1, "sale_ab", c._names(master))
        self.assertEqual(c.view(self.st(), CURRENT).blocked, want)
        self.assertEqual(c.preflight(self.st(), CURRENT), appsync.Preflight((), stop=want))
        # from the slave: the step predicted in the master stops the click
        c = self.make(FakeMonitor(slave), FakeSnaps(master=(master, SHA_M)))
        self.assertEqual(c.preflight(loaded("slave", DEAL_DAY), CURRENT), appsync.Preflight((), stop=want))
        self.assertEqual(self.pair_now().deals, (d,))

    def test_everything_off_a_written_deal_is_delivered(self):
        after, slave, d, every = stp.written_pair(deals_mod.SALE_AB)
        c = self.rec(after, slave, deals_=every)
        c = self.make(FakeMonitor(slave), FakeSnaps(master=(after, SHA_M)))
        view = c.view(loaded("slave", DEAL_DAY), CURRENT)
        self.assertEqual((view.world, view.blocked, view.step_needed), ("slave", "", True))
        pre = c.preflight(loaded("slave", DEAL_DAY), CURRENT)
        self.assertEqual([(s.kind, s.role) for s in pre.stages],
                         [("write", "slave"), ("reload", "slave"), ("verify", "slave")])

    def test_everything_off_cancel_works(self):
        d = deal_new(deals_mod.SALE_AB)
        c = self.rec(deals_=(d,))
        self.assertEqual(c.cancel_deal(1)[0], "ok")
        self.assertEqual(self.pair_now().deals, ())



def fill_a(master, case):
    """`master` with club A's tables leaving no place for a newcomer (R74 (1)): "table" (a
    fill table), "full" (40 own rows in the short table), "unknown" (rows of no player)."""
    out = bytearray(master)
    if case == "table":
        dl.fill_table(out)
        return bytes(out)
    start, stride, n, _ = next(t for t in layout.USER_TABLES if t[3] == "short")
    for k in range(n):
        if case == "full":
            syncfake.put_player(out, 400 + k, 90_000 + k, A)
            struct.pack_into("<II", out, start + stride * k, 400 + k, 90_000 + k)
        else:
            struct.pack_into("<II", out, start + stride * k, 5 + k, 0)
    return bytes(out)


class DealTableStopTest(DealControllerTest):
    """R74 (1): a recorded deal's newcomer finds no place in the world about to be written
    (club A filled in the master's menus after the recording): a plain stop, no write."""

    def stops(self, master, slave, every, want):
        self.born_with(slave, every)
        with mock.patch.object(proven, "DEAL_KINDS", ON):
            c = self.ctl(master, "master", slave)
            self.assertEqual(c.view(self.status(), CURRENT).blocked, want)
            self.assertEqual(c.preflight(self.status(), CURRENT), appsync.Preflight((), stop=want))
            self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("failed", [want]))
        self.assert_no_write()
        self.assertEqual((self.pair_now().pending, self.pair_now().deals), (None, tuple(every)))

    def test_club_a_filled_after_the_recording_stops_plainly_at_the_write(self):
        for kind in (deals_mod.SALE_BA, deals_mod.LOAN_BA, deals_mod.SWAP):
            for case in ("table", "full", "unknown"):
                with self.subTest(kind, case=case):
                    master, slave = self.worlds()
                    filled = fill_a(master, case)
                    want = synctext.deal_write_refusal("table_full", full_names(filled), 1, "AS Roma", (case,))
                    self.assertTrue(want.startswith("L'affare n. 1 non si può scrivere"))
                    self.assertIn("rosa di AS Roma", want)
                    self.stops(filled, slave, (deal_new(kind),), want)
        with self.subTest("the newcomer's rows kept in A"):
            master, slave = self.worlds()
            kept = bytearray(master)
            dl.keep_status_row(kept, dl.B_SLOT, BP)
            kept = bytes(kept)
            want = synctext.deal_write_refusal("newcomer_has_rows", full_names(kept), 1, "AS Roma", (BP,))
            self.stops(kept, slave, (deal_new(deals_mod.SALE_BA),), want)

    def test_an_option_of_owner_b_adds_no_row_and_is_written(self):
        master, slave = self.worlds("b")
        loan, d = stp.option_deals("b")
        self.born_with(slave, (loan, d))
        with mock.patch.object(proven, "DEAL_KINDS", ON):
            c = self.ctl(fill_a(master, "table"), "master", slave)
            self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT)[0], "ok")
        self.assertEqual(self.pair_now().pending.recipe, "deal")

    def test_club_b_without_a_place_at_the_delivery_stops_plainly(self):
        after, slave, d, every = stp.written_pair(deals_mod.SALE_AB)
        d = dataclasses.replace(d, master_version=12)
        filled = bytearray(slave)
        dl.fill_table(filled)
        filled = bytes(filled)
        self.assertEqual(overlay.club_digest(filled, B), overlay.club_digest(slave, B))  # B's records unchanged
        self.born_with(filled, (d,))
        want = synctext.deal_write_refusal("table_full", full_names(after), 1, "Frosinone", ("table",),
                                           "slave", 12)
        self.assertIn("ripristina la copia n. 12", want)
        c = self.ctl(filled, "slave", after)
        self.assertEqual(c.view(self.status(), CURRENT).blocked, want)
        self.assertEqual(c.preflight(self.status(), CURRENT), appsync.Preflight((), stop=want))
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("failed", [want]))
        self.assert_no_write()
        # predicted from the master's press too
        c = self.ctl(after, "master", filled)
        self.assertEqual(c.preflight(self.status(), CURRENT), appsync.Preflight((), stop=want))

    def test_the_write_check_is_quiet_when_there_is_a_place(self):
        master, slave = self.worlds()
        d = deal_new(deals_mod.SALE_BA)
        step = steps.master_step(master, slave, A, B, None, pending_deals=(d,))
        self.assertEqual(appsync.deal_table_stop(step, "master", master, slave, (d,), A, B, names()), "")
        self.assertEqual(appsync.deal_table_stop(step, "slave", master, slave, (d,), A, B, names()), "")


class FixRoundMinorTest(DealControllerTest):
    """R74 (2), (4), (5)."""

    def test_a_held_photograph_at_the_check_is_no_change(self):
        master, slave = self.worlds()
        loan = dataclasses.replace(dl.loan_with_option(deals_mod.LOAN_BA), option_fee=None)
        written = edited(master)
        c = self.ctl(stp.noisy(written, RELOAD_NOISE), "master", slave)
        number = self.predumps.save("master", A, "x", master, blockmap.current_date(master)).number
        pend = pair.Pending("master", "return_b", self.written.save(written), number, 12, None)
        self.born(b_digest="old", pending=pend, deals=(loan,), next_deal=2)
        # R76 (W-B item 4): the slave's photograph held by a real second handle (nobody else
        # may read it), the raise the real store makes (`fileio.Unreadable`), its retries with
        # no real wait; the JSON or the packed block
        for name in ("slave.json", "slave.bin.z"):
            with self.subTest(held=name):
                pend = pair.Pending("master", "return_b", self.written.save(written), number, 12, None)
                self.born(b_digest="old", pending=pend, deals=(loan,), next_deal=2)
                c = self.controller()
                reader = fio.Reader(os.path.join(self.dir, "snapshots", name), deny_read=True)
                try:
                    with self.assertRaises(fileio.Unreadable), mock.patch.object(fileio.time, "sleep"):
                        self.snaps.load("slave")
                    with mock.patch.object(fileio.time, "sleep"), \
                            mock.patch.object(deals_mod, "loan_state", side_effect=AssertionError("read")):
                        self.assertEqual(c.do_verify(self.status(), saved("master")), ("ok", [synctext.VERIFIED]))
                finally:
                    reader.close()
                self.assertEqual((self.pair_now().deals, self.pair_now().pending), ((loan,), None))

    def test_the_hold_after_a_raise_only_with_deals(self):
        self.born(b_digest="D", base_sha256="77" * 32)
        c = self.make()
        before = pathlib.Path(self.pair_path).read_bytes()
        with mock.patch.object(pair, "after_restore", side_effect=ValueError("role 'x'")):
            with self.assertRaises(ValueError):
                c.restored(12, partial=True, role="master")
        self.assertEqual(pathlib.Path(self.pair_path).read_bytes(), before)

    def test_a_negative_option_fee_has_its_own_line(self):
        self.assertEqual(appsync.form_errors(loan_form(option_fee=-1, option_wage=5, option_contract_years=1),
                                             bytes(stp.deal_pair()[0]), A, B),
                         [("form_option_fee_negative", ())])
        self.assertEqual(synctext.deal_refusal("form_option_fee_negative", names()),
                         "Costo del riscatto: il valore non può essere negativo.")



def b_without_place(slave, case, leaver_keeps=True):
    """`slave` with club B's tables leaving no place: every free row of the points table
    ("table") or of the short table ("unknown") keyed by no player, B's own players keeping
    their rows; `leaver_keeps` False: B's deal player (a swap's leaver) loses his row there
    too, so his leaving frees nothing."""
    out = bytearray(slave)
    table = next(t for t in layout.USER_TABLES if (t[0] == dl.POINTS_TABLE if case == "table" else t[3] == "short"))
    start, stride, n, _ = table
    for k in range(n):
        off = start + stride * k
        key = struct.unpack_from("<II", out, off)
        if key in layout.ROW_FREE_KEYS or (not leaver_keeps and key == (dl.B_SLOT, BP)):
            struct.pack_into("<II", out, off, 7000 + k, 0)
    assert usertables.missing_tables(bytes(out), B), case
    return bytes(out)


class DealTableStopSlaveTest(DealControllerTest):
    """R74 (1) at the slave's delivery, rule by rule (re-review of f6d0aa3)."""

    def delivery(self, kind, slave_of):
        after, slave, d, every = stp.written_pair(kind)
        d = dataclasses.replace(d, master_version=12)
        other = [x for x in every if x.number != d.number]
        changed = slave_of(slave)
        self.assertEqual(overlay.club_digest(changed, B), overlay.club_digest(slave, B))
        self.born_with(changed, other + [d], b_digest=overlay.club_digest(slave, B))
        return after, changed, d

    def test_loan_ab_and_swap_are_judged_at_the_delivery(self):
        for kind in (deals_mod.LOAN_AB, deals_mod.SWAP):
            for case in ("table", "unknown"):
                with self.subTest(kind, case=case):
                    after, filled, d = self.delivery(kind, lambda s: b_without_place(s, case, False))
                    want = synctext.deal_write_refusal("table_full", full_names(after), 1, "Frosinone", (case,),
                                                       "slave", 12)
                    c = self.ctl(filled, "slave", after)
                    self.assertEqual(c.view(self.status(), CURRENT).blocked, want)
                    self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("failed", [want]))
                    self.assert_no_write()

    def test_the_swaps_b_player_leaves_before_the_place_is_counted(self):
        for case in ("table", "unknown"):
            with self.subTest(case):
                after, filled, d = self.delivery(deals_mod.SWAP, lambda s: b_without_place(s, case))
                self.assertTrue(usertables.missing_tables(filled, B))       # full while he is there
                self.assertEqual(appsync._arrivals_in_b(after, filled, B, [d]), [])
                c = self.ctl(filled, "slave", after)
                view = c.view(self.status(), CURRENT)
                self.assertEqual((view.blocked, view.step_needed), ("", True))
                self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT)[0], "ok")

    def test_newcomer_with_rows_in_b_stops_at_the_delivery(self):
        def kept(slave):
            out = bytearray(slave)
            dl.keep_status_row(out, dl.A_SLOT, AP)
            return bytes(out)
        after, slave, d = self.delivery(deals_mod.SALE_AB, kept)
        want = synctext.deal_write_refusal("newcomer_has_rows", full_names(after), 1, "Frosinone", (AP,),
                                           "slave", 12)
        c = self.ctl(slave, "slave", after)
        self.assertEqual(c.view(self.status(), CURRENT).blocked, want)
        self.assertEqual(c.do_write(self.status(), frozenset(), CURRENT), ("failed", [want]))
        self.assert_no_write()

    def test_a_press_from_the_slave_stops_before_switching_to_the_master(self):
        master, slave = self.worlds()
        filled = fill_a(master, "table")
        self.born_with(slave, (deal_new(deals_mod.SALE_BA),))
        want = synctext.deal_write_refusal("table_full", full_names(filled), 1, "AS Roma", ("table",))
        with mock.patch.object(proven, "DEAL_KINDS", ON):
            c = self.ctl(slave, "slave", filled)
            self.assertEqual(c.preflight(self.status(), CURRENT), appsync.Preflight((), stop=want))
        self.assert_no_write()


class DealAmountTest(RecordingBase):
    """Ruling R75 (1): amounts in yen as the game shows them; one that is not a multiple of
    ¥12.500 (the game's unit) is refused at recording, never floored; 0 only for a fee."""

    def test_an_amount_not_of_the_game_is_refused_never_floored(self):
        option = dict(option_contract_years=1)
        cases = {
            "wage 46": (sale(wage=46), ("amount_not_unit", ("wage", 46))),
            "fee 46": (sale(fee=46), ("amount_not_unit", ("fee", 46))),
            "fee 46.012": (sale(fee=46_012), ("amount_not_unit", ("fee", 46_012))),
            "the swap's cash paid by B": (swap_form(fee=-46), ("amount_not_unit", ("fee", -46))),
            "the other wage": (swap_form(other_wage=12_501), ("amount_not_unit", ("other_wage", 12_501))),
            "the option fee": (loan_form(option_fee=5_000_001, option_wage=1_000_000, **option),
                               ("amount_not_unit", ("option_fee", 5_000_001))),
            "the option wage": (loan_form(option_fee=5_000_000, option_wage=46, **option),
                                ("amount_not_unit", ("option_wage", 46))),
            "a wage of 0": (sale(wage=0), ("amount_zero", ("wage",))),
            "an option wage of 0": (loan_form(option_fee=0, option_wage=0, **option), ("amount_zero", ("option_wage",))),
        }
        with mock.patch.object(proven, "DEAL_KINDS", ON):
            for name, (form, item) in cases.items():
                with self.subTest(name):
                    c = self.rec()
                    want = self.lines(c, item)
                    self.assertEqual(c.deal_check(form, self.st(), CURRENT), want)
                    self.assertEqual(c.record_deal(form, self.st(), CURRENT), ("failed", want))
                    self.assertEqual(self.pair_now().deals, ())

    def test_an_amount_of_the_game_is_recorded_as_given(self):
        with mock.patch.object(proven, "DEAL_KINDS", ON):
            c = self.rec()
            self.assertEqual(c.record_deal(sale(wage=46_012_500), self.st(), CURRENT)[0], "ok")
            d = self.pair_now().deals[0]
            self.assertEqual((d.wage, d.wage % layout.MONEY_UNIT, d.wage // layout.MONEY_UNIT),
                             (46_012_500, 0, 3681))
            for form in (sale(fee=0), loan_form(fee=0), swap_form(fee=0),
                         loan_form(option_fee=0, option_wage=12_500, option_contract_years=1)):
                with self.subTest(form=form):
                    c = self.rec()
                    self.assertEqual(c.deal_check(form, self.st(), CURRENT), [])

    def test_terms_switched_on_are_checked_too(self):
        with mock.patch.object(proven, "DEAL_KINDS", ON), \
                mock.patch.object(proven, "DEAL_TERMS", frozenset({"bonus_win"})):
            c = self.rec()
            self.assertEqual(c.deal_check(sale(bonus_win=46), self.st(), CURRENT),
                             self.lines(c, ("amount_not_unit", ("bonus_win", 46))))
            self.assertEqual(c.deal_check(sale(bonus_win=50_000), self.st(), CURRENT), [])

    def test_riscatto_refuses_an_option_amount_not_of_the_game(self):
        master, slave = map(bytes, stp.deal_pair("a"))
        for field in ("option_fee", "option_wage"):
            with self.subTest(field):
                loan = dl.loan_with_option(deals_mod.LOAN_AB, **{field: 40_000_001})
                c = self.rec(master, slave, deals_=(loan,))
                want = self.lines(c, ("amount_not_unit", (field, 40_000_001)))
                with mock.patch.object(proven, "DEAL_KINDS", ON):
                    self.assertEqual(c.option_check(1, self.st(), CURRENT), want)
                    self.assertEqual(c.record_option(1, self.st(), CURRENT), ("failed", want))
                self.assertEqual(self.pair_now().deals, (loan,))


class DealWindowChecksTest(RecordingBase):
    """Task 14-3: the read-only checks the deal window needs (R64 OPEN-11, R51), and the
    `option_due` warning in the view."""

    def test_deal_form_refusals_are_the_common_refusals(self):
        c = self.rec()
        self.assertEqual(c.deal_form_refusals(self.st(), CURRENT), [])
        master, slave = map(bytes, stp.deal_pair())

        def dated(block, date):
            out = bytearray(block)
            syncfake.set_date(out, date)
            return bytes(out)
        cases = {
            "pair_busy": dict(deals_=(deal_new(deals_mod.SALE_AB),)),
            "pair_busy, a write to check": dict(pending=pair.Pending("master", "deal", "x" * 64, 1, 12, None)),
            "dates_differ": dict(master=master, slave=dated(slave, D(2026, 7, 30))),
            "b_not_returned": dict(b_digest="another"),
            "window_closed": dict(master=dated(master, D(2026, 9, 10)), slave=dated(slave, D(2026, 9, 10))),
        }
        for name, kw in cases.items():
            with self.subTest(name):
                c = self.rec(kw.pop("master", None), kw.pop("slave", None), **kw)
                before = self.pair_now()
                self.assertEqual(c.deal_form_refusals(self.st(), CURRENT), self.lines(c, (name.split(",")[0], ())))
                self.assertEqual(self.pair_now(), before)
        # a deal action refused before the worlds are read: that line alone
        c = self.rec()
        self.assertEqual(c.deal_form_refusals(loaded("slave", DEAL_DAY), CURRENT),
                         [synctext.DEAL_NEEDS_MASTER.format(slot=cfg().master.slot)])
        # a SyncError of the common refusals is one technical stop line (R60)
        with mock.patch.object(deals_mod, "common_refusals", side_effect=SyncError("boom")):
            self.assertEqual(c.deal_form_refusals(self.st(), CURRENT),
                             self.lines(c, ("sync_error", ("boom",))))

    def test_option_check_is_record_options_refusals(self):
        for owner, function in (("a", "option_owner_a"), ("b", "option_owner_b")):
            with self.subTest(owner):
                master, slave = map(bytes, stp.deal_pair(owner))
                loan = dl.loan_with_option(deals_mod.LOAN_AB if owner == "a" else deals_mod.LOAN_BA)
                c = self.rec(master, slave, deals_=(loan,))
                self.assertEqual(c.option_check(1, self.st(), CURRENT),
                                 self.lines(c, ("kind_not_proven", (function,))))
                with mock.patch.object(proven, "DEAL_KINDS", frozenset({function})):
                    self.assertEqual(c.option_check(1, self.st(), CURRENT), [])
                    self.assertEqual(c.option_check(9, self.st(), CURRENT), self.lines(c, ("no_option", ())))
                    self.assertEqual(self.pair_now().deals, (loan,))          # a check writes nothing
                    self.assertEqual(c.record_option(1, self.st(), CURRENT)[0], "ok")
                    self.assertEqual(c.option_check(1, self.st(), CURRENT), self.lines(c, ("no_option", ())))
                self.assertEqual(c.option_check(1, loaded("slave", DEAL_DAY), CURRENT),
                                 [synctext.DEAL_NEEDS_MASTER.format(slot=cfg().master.slot)])

    def test_view_carries_the_option_due_warning(self):
        master, slave = map(bytes, stp.deal_pair())
        move = giro.Move("master", "master_catches_up", True, None, None, warning="option_due",
                         warning_data=(1, AP, D(2026, 8, 20)))
        cases = {"a move": move,
                 "a stop": dataclasses.replace(move, may_advance=False, blocked="season_end"),
                 "no warning": dataclasses.replace(move, warning="", warning_data=())}
        for name, m in cases.items():
            with self.subTest(name):
                c = self.rec(master, slave)
                with mock.patch.object(giro, "next_move", return_value=m):
                    view = c.view(self.st(), CURRENT)
                self.assertEqual(view.warning, synctext.warning(m, c._names(master)))
                self.assertEqual(bool(view.blocked), name == "a stop")
        self.assertTrue(synctext.warning(move, c._names(master)).startswith("Il prestito di "))
        # a step's stop keeps it too
        c = self.rec(master, slave)
        stop = steps.Step("none", None, gate.verdict([gate.Finding("sync_error", gate.STOP, ("x",))]))
        with mock.patch.object(giro, "next_move", return_value=move), \
                mock.patch.object(steps, "master_step", return_value=stop):
            view = c.view(self.st(), CURRENT)
        self.assertTrue(view.blocked)
        self.assertEqual(view.warning, synctext.warning(move, c._names(master)))


# -- F-6 (ruling R82): the pair bound to the folder, the slots and the clubs it was made for ----
def binding_json(c=None, **over):
    """The `binding` object of a pair file made for config `c` (default `cfg()`), with `over`."""
    c = c or cfg()
    b = {"save_dir": os.path.abspath(c.save_dir), "master_slot": c.master.slot,
         "slave_slot": c.slave.slot, "master_file": backups.slot_filename(c.master.slot),
         "slave_file": backups.slot_filename(c.slave.slot), "master_club": c.master.club_token,
         "slave_club": c.slave.club_token, "master_name": c.master.club_name,
         "slave_name": c.slave.club_name}
    b.update(over)
    return b


def bind_file(path, **over):
    """Put a `binding` into the pair file at `path` as the new code writes it (a test file)."""
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    raw["binding"] = binding_json(**over)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(raw, f)


SLAVE_9 = {"slave_slot": 9, "slave_file": "ML00000008"}       # the pair made for slots 1 and 9


def was_binding(**over):
    return pair.Binding(**binding_json(**over))


class BindingCase(unittest.TestCase):
    """The helpers of `ControllerTest` and `PreflightTest`, without their tests."""
    born = ControllerTest.born
    make = ControllerTest.make
    no_snapshot = ControllerTest.no_snapshot
    patched = PreflightTest.patched

    def setUp(self):
        ControllerTest.setUp(self)
        self.live = bytes(syncfake.blank_block())
        self.photo = edited(self.live, 4, 66)


class BindingHoldTest(BindingCase):
    """R82 (1): the pair file names the folder, the slots, their files and the clubs it was made
    for; any difference from the config is a hold that changes nothing."""

    def read(self):
        with open(self.pair_path, "rb") as f:
            return f.read()

    def hold(self, diffs=("slots",), **over):
        return synctext.binding_hold(diffs, was_binding(**(over or SLAVE_9)), cfg())

    def test_w1_one_slot_number_changed_no_passage_writes_into_the_new_slot(self):
        # the pair was made for master slot 1 and slave slot 9; the config now says slot 2 for the
        # slave (a hand edit, a config put back); the master's photograph still matches slot 1
        self.born()
        bind_file(self.pair_path, **SLAVE_9)
        c = self.make(FakeMonitor(self.live), FakeSnaps(master=(self.photo, SHA_M)))
        to_master = giro.Move("master", "master_catches_up", True, None, None)
        p_move, p_master, p_slave = self.patched(to_master)
        with p_move, p_master, p_slave:
            pre = c.preflight(loaded("slave"), CURRENT)
            view = c.view(loaded("slave"), CURRENT)
        self.assertEqual(pre.stages, (), "a passage now saves the slave's world into slot %d "
                                         "(autoswitch keys %s), a slot the pair was never made for"
                         % (cfg().slave.slot, autoswitch.save_keys(cfg().slave.slot)[-6:]))
        self.assertEqual(pre.stop, self.hold())
        self.assertEqual(view, advisor.SyncView(blocked=self.hold()))
        a = advisor.advise(cfg(), worldstate.State(), CURRENT, loaded("slave"), True, sync=view)
        self.assertEqual(a.kind, advisor.BLOCKED)

    def test_w2_a_pending_write_still_live_is_not_saved_into_a_changed_slot(self):
        written = pair.WrittenStore(os.path.join(self.dir, "sync"))
        sha = written.save(self.live)
        self.born(pending=pair.Pending("slave", "loop_slave", sha, 4, 12, None, slot_sha256=SHA_OLD))
        bind_file(self.pair_path, **SLAVE_9)
        before = self.read()
        c = self.make(FakeMonitor(self.live), FakeSnaps())
        pre = c.preflight(loaded("slave"), CURRENT)
        self.assertEqual(pre.stages, (), "the reload saves the slave's world into slot %d (the pair's "
                                         "slave is slot 9) before the pending write is checked"
                         % cfg().slave.slot)
        self.assertEqual(pre.stop, self.hold())
        self.assertEqual(c.view(loaded("slave"), CURRENT), advisor.SyncView(blocked=self.hold()))
        self.assertEqual(c.do_verify(loaded("slave"), saved("slave")), ("failed", [self.hold()]))
        self.assertEqual(self.read(), before)               # no pair change, no block written

    def test_every_difference_holds_and_changes_nothing(self):
        other_dir = os.path.join(self.dir, "altra cartella")
        cases = {"folder": ({"save_dir": other_dir}, ("folder",)),
                 "master slot": ({"master_slot": 3, "master_file": "ML00000002"}, ("slots",)),
                 "slave slot": (SLAVE_9, ("slots",)),
                 "clubs": ({"master_club": 0x05ED410F, "master_name": "Wrexham AFC"}, ("clubs",)),
                 "all": (dict(SLAVE_9, save_dir=other_dir, slave_club=0x05ED410F,
                              slave_name="Wrexham AFC"), ("folder", "slots", "clubs"))}
        for name, (over, diffs) in cases.items():
            with self.subTest(name):
                self.born()
                bind_file(self.pair_path, **over)
                before = self.read()
                c = self.make(FakeMonitor(self.live), FakeSnaps(slave=(self.photo, SHA_S)))
                text = synctext.binding_hold(diffs, was_binding(**over), cfg())
                self.assertEqual(c.view(loaded("master"), CURRENT).blocked, text)
                self.assertEqual(c.preflight(loaded("master"), CURRENT), appsync.Preflight((), stop=text))
                self.assertEqual(c.do_write(loaded("master"), frozenset(), CURRENT), ("failed", [text]))
                self.assertEqual(c.restore_check(12), text)
                self.assertEqual(c.restore_check(12, "slave"), text)
                with self.assertRaises(OSError):
                    c.restored(12)
                self.assertEqual(c.birth_preflight(loaded("master"), CURRENT).stop, text)
                self.assertEqual(c.deal_check(sale(), loaded("master"), CURRENT), [text])
                self.assertEqual(c.notice, text)                      # logged once at the start
                self.assertEqual(self.read(), before)

    def test_the_table_copy_refuses_a_held_pair_first(self):
        # R84 (m-1): the hold before the world loaded and before a stop of the pair
        self.born()
        bind_file(self.pair_path, **SLAVE_9)
        before = self.read()
        with mock.patch.object(proven, "TABLE_COPY", True):
            self.assertEqual(self.make().do_tables(loaded("master"), CURRENT), ("failed", [self.hold()]))
            self.born(blocked="write_failed", blocked_detail=appsync.encode_detail((2,)))
            bind_file(self.pair_path, **SLAVE_9)
            before = self.read()
            self.assertEqual(self.make().do_tables(loaded("slave"), CURRENT), ("failed", [self.hold()]))
        self.assertEqual(self.read(), before)

    def test_the_hold_comes_before_every_other_answer(self):
        # a pending write, a stop of the pair, a club not registered: the hold is said first
        self.born(pending=pair.Pending("master", "return_b", "f" * 64, 4, 12, None))
        bind_file(self.pair_path, **SLAVE_9)
        c = self.make()
        self.assertEqual(c.do_write(loaded("master"), frozenset(), CURRENT), ("failed", [self.hold()]))
        self.born(blocked="write_failed", blocked_detail=appsync.encode_detail((2,)))
        bind_file(self.pair_path, **SLAVE_9)
        self.assertEqual(self.make().do_write(loaded("master"), frozenset(), CURRENT),
                         ("failed", [self.hold()]))
        self.born()
        bind_file(self.pair_path)
        unreg = dataclasses.replace(cfg(), slave=config.World(cfg().slave.slot))
        c = appsync.SyncController(unreg, pair_path=self.pair_path,
                                   written=pair.WrittenStore(os.path.join(self.dir, "sync")),
                                   snaps=FakeSnaps(), predumps=object(), backups=NoCopies(),
                                   mon=FakeMonitor(), game=object())
        held = synctext.binding_hold(("clubs",), was_binding(), unreg)
        self.assertEqual(c.birth_preflight(loaded("master"), CURRENT).stop, held)

    def test_a_pair_made_for_these_settings_runs_as_before(self):
        self.born()
        bind_file(self.pair_path)
        c = self.make(FakeMonitor(self.live), FakeSnaps(slave=(self.photo, SHA_S)))
        p_move, p_master, p_slave = self.patched(giro.Move("slave", "b_match_first", True, None, None),
                                                 step_of(edited(self.live)))
        with p_move, p_master, p_slave:
            pre = c.preflight(loaded("master"), CURRENT)
        self.assertEqual(pre.stop, "")
        self.assertTrue(pre.stages)
        self.assertEqual(c.pair.binding, was_binding())
        # the same folder written another way is the same folder (Windows: case, a trailing sep)
        self.born()
        bind_file(self.pair_path, save_dir=os.path.abspath(cfg().save_dir).upper() + os.sep)
        self.assertEqual(self.make().notice, "")

    def test_the_hold_ends_only_by_ending_the_pair(self):
        self.born()
        bind_file(self.pair_path, **SLAVE_9)
        c = self.make()
        self.assertEqual(c.set_config(cfg()), [])           # the same settings: still held
        self.assertEqual(c.view(NO_GAME, CURRENT).blocked, self.hold())
        put_back = dataclasses.replace(cfg(), slave=dataclasses.replace(cfg().slave, slot=9))
        c.set_config(put_back)                              # the settings put back as they were
        self.assertNotEqual(c.view(NO_GAME, CURRENT).blocked, self.hold())
        c.set_config(cfg())
        c.forget()                                          # the pair ended on purpose
        self.assertEqual(pair.load(self.pair_path), pair.Pair())
        self.assertIsNone(c.view(NO_GAME, CURRENT))
        self.assertEqual(c.birth_preflight(NO_GAME, CURRENT).stop, synctext.birth_hint(cfg().master.slot))


class BindingAdoptTest(BindingCase):
    """R82 (5): a pair file without the binding (written by earlier code) takes the settings of
    its first load once, with one Registro line; never from settings with a club not registered."""

    def raw(self):
        with open(self.pair_path, encoding="utf-8") as f:
            return json.load(f)

    def test_an_old_pair_file_takes_the_registered_settings_once(self):
        self.born()
        self.assertIsNone(self.raw().get("binding"))
        c = self.make()
        self.assertEqual(self.raw()["binding"], binding_json())
        self.assertEqual(c.adopted, synctext.binding_adopted(was_binding()))
        self.assertEqual(c.notice, "")
        self.assertEqual(c.view(NO_GAME, CURRENT).blocked, self.no_snapshot("master"))   # not held
        self.assertEqual(self.make().adopted, "")           # once: the file now holds it

    def test_no_adoption_while_a_club_is_not_registered(self):
        self.born()
        before = self.raw()
        half = config.register(config.default_config("."), "master", A, "AS Roma")
        c = appsync.SyncController(half, pair_path=self.pair_path,
                                   written=pair.WrittenStore(os.path.join(self.dir, "sync")),
                                   snaps=FakeSnaps(), predumps=object(), backups=NoCopies(),
                                   mon=FakeMonitor(), game=object())
        self.assertEqual((c.adopted, c.notice), ("", ""))
        self.assertEqual(self.raw(), before)
        # registered later (the "Registra…" state ends): the binding is taken then, once
        self.assertEqual(c.set_config(cfg()), [synctext.binding_adopted(was_binding())])
        self.assertEqual(self.raw()["binding"], binding_json())

    def test_no_restore_over_an_old_pair_file_while_a_club_is_not_registered(self):
        # R84 (m-4): the pair file of before F-6 does not say its slots yet; a restore would
        # move its bases and marks for slots it may never have been made for
        self.born()
        before = self.raw()
        half = config.register(config.default_config("."), "master", A, "AS Roma")
        c = appsync.SyncController(half, pair_path=self.pair_path,
                                   written=pair.WrittenStore(os.path.join(self.dir, "sync")),
                                   snaps=FakeSnaps(), predumps=object(), backups=NoCopies(),
                                   mon=FakeMonitor(), game=object())
        self.assertEqual(c.restore_check(12), synctext.RESTORE_NOT_BOUND)
        self.assertEqual(c.restore_check(12, "slave"), synctext.RESTORE_NOT_BOUND)
        self.assertEqual(c.restore_check(12, "master"), synctext.RESTORE_NOT_BOUND)
        self.assertEqual(self.raw(), before)
        # registered: the binding taken, the restore judged as before
        self.assertEqual(c.set_config(cfg()), [synctext.binding_adopted(was_binding())])
        self.assertEqual(c.restore_check(12), "")
        # no pair at all: nothing to guard
        pair.save(pair.Pair(), self.pair_path)
        empty = appsync.SyncController(half, pair_path=self.pair_path,
                                       written=pair.WrittenStore(os.path.join(self.dir, "sync")),
                                       snaps=FakeSnaps(), predumps=object(), backups=NoCopies(),
                                       mon=FakeMonitor(), game=object())
        self.assertEqual(empty.restore_check(12), "")

    def test_an_old_pair_of_other_clubs_holds_and_adopts_nothing(self):
        pair.save(pair.Pair(a=0x05ED410F, b=B, born=True, born_on=D(2026, 8, 1)), self.pair_path)
        before = self.raw()
        c = self.make()
        self.assertEqual(c.adopted, "")
        self.assertEqual(c.notice, synctext.binding_hold(("clubs",), None, cfg()))
        self.assertEqual(c.preflight(loaded("master"), CURRENT).stop, c.notice)
        self.assertEqual(self.raw(), before)

    def test_a_new_pair_is_written_with_the_binding(self):
        c = self.make()
        c._set_pair(pair.Pair(pending=pair.Pending("slave", "birth_slave", "f" * 64, 1, 3, None)))
        self.assertEqual(self.raw()["binding"], binding_json())
        c.forget()
        self.assertIsNone(self.raw().get("binding"))        # an empty pair needs none
        # the intent record of a birth write over that empty pair (no new settings given since)
        c._record("slave", steps.Step("birth_slave", bytes(syncfake.blank_block()), gate.verdict([])),
                  1, 3, None)
        self.assertEqual(self.raw()["binding"], binding_json())
        self.assertEqual(self.raw()["pending"]["recipe"], "birth_slave")


class RegistrationQuestionTest(BindingCase):
    """R82 (3): registering over a pair asks to end it unless the club is the pair's own."""

    WREX = 0x05ED410F

    def test_the_pairs_own_club_asks_nothing_another_ends_the_pair(self):
        self.born()
        c = self.make()
        self.assertEqual(c.registration_question("master", A, "AS Roma"), "")
        self.assertEqual(c.registration_question("slave", B, "Frosinone"), "")
        ask = synctext.register_ends_pair("AS Roma", 1, "Frosinone", 2, "Wrexham AFC", "master")
        self.assertEqual(c.registration_question("master", self.WREX, "Wrexham AFC"), ask)

    def test_no_pair_no_question(self):
        c = self.make()
        self.assertEqual(c.registration_question("master", self.WREX, "Wrexham AFC"), "")

    def test_a_held_pair_on_other_slots_ends_with_any_registration(self):
        self.born()
        bind_file(self.pair_path, **SLAVE_9)
        c = self.make()
        self.assertEqual(c.registration_question("master", A, "AS Roma"),
                         synctext.register_ends_pair("AS Roma", 1, "Frosinone", 9, "AS Roma", "master"))

    def test_a_hold_of_clubs_only_lets_the_pairs_own_club_be_registered_again(self):
        self.born()
        bind_file(self.pair_path)
        unreg = dataclasses.replace(cfg(), slave=config.World(cfg().slave.slot))
        c = appsync.SyncController(unreg, pair_path=self.pair_path,
                                   written=pair.WrittenStore(os.path.join(self.dir, "sync")),
                                   snaps=FakeSnaps(), predumps=object(), backups=NoCopies(),
                                   mon=FakeMonitor(), game=object())
        self.assertTrue(c.notice)                           # held: the slave's club is not registered
        self.assertEqual(c.registration_question("slave", B, "Frosinone"), "")
        self.assertEqual(c.set_config(cfg()), [])
        self.assertEqual(c.notice, "")
        self.assertEqual(c.view(NO_GAME, CURRENT).blocked, self.no_snapshot("master"))   # not held


def tree_state(root):
    """{relative path: bytes} of every file under `root` (None for a folder)."""
    out = {}
    for folder, dirs, files in os.walk(root):
        for name in dirs:
            out[os.path.relpath(os.path.join(folder, name), root)] = None
        for name in files:
            full = os.path.join(folder, name)
            out[os.path.relpath(full, root)] = pathlib.Path(full).read_bytes()
    return out


class ForgetDealsControllerTest(DealControllerTest):
    """Part 14-4 (OPEN-2, the owner's decision of 05/12, option 1): «Dimentica gli affari» through
    the controller - offered and run only during the `deals_unknown` hold (R53), never under the
    F-6 hold, a stopped, unsaved, set-aside or unreadable pair; only coppia.json changes; one
    Registro line per deal forgotten."""

    def setUp(self):
        super().setUp()
        self.master, self.slave = self.worlds("a")
        self.loan = dl.loan_with_option(deals_mod.LOAN_AB, master_version=12, slave_version=13)
        self.sale = stp.a_deal(deals_mod.SALE_BA, "master_written", number=2, master_version=31,
                               master_digest="D2")
        self.every = (self.loan, self.sale)

    def held(self, backups=None, **fields):
        fields.setdefault("blocked", pair.DEALS_UNKNOWN)
        fields.setdefault("blocked_detail", appsync.encode_detail((1, 2), None))
        self.born_with(self.slave, self.every, b_digest=None, next_deal=5, **fields)
        return self.ctl(self.master, "master", self.slave, backups=backups or Listed(*range(1, 16)))

    def names(self):
        """The names the forget's texts use: a photograph's players (the game is not read)."""
        return full_names(self.slave)

    def lines(self):
        n = self.names()
        return [synctext.deal_forgotten(d.number, appsync.deal_function(d, self.every), d.player, d.state, n)
                for d in self.every]

    def question(self):
        n = self.names()
        return synctext.forget_question(
            [(d.number, appsync.deal_function(d, self.every), d.player, d.state) for d in self.every], n)

    def read(self):
        return pathlib.Path(self.pair_path).read_bytes()

    def test_forget_deals_logs_one_line_per_deal(self):
        c = self.held()
        self.assertTrue(c.forget_offered())
        self.assertEqual(c.forget_question(), (True, self.question()))
        result, lines = c.forget_deals()
        self.assertEqual((result, lines), ("ok", self.lines()))
        self.assertEqual(len(lines), 2)
        self.assertIn("Affare n. 1 dimenticato", lines[0])
        self.assertIn("Affare n. 2 dimenticato", lines[1])
        p = self.pair_now()
        self.assertEqual((p.deals, p.blocked, p.blocked_detail, p.next_deal), ((), "", "", 5))
        self.assertEqual(p.restores, (pair.RestoreMark(15, self.every, None, True, self.every),))
        # the hold has ended: the view no longer shows it, the button is no longer offered
        self.assertFalse(c.forget_offered())
        self.assertNotIn("ATTENZIONE: la copia ripristinata", c.view(self.status(), CURRENT).blocked)
        self.assertEqual(self.log, [])                     # the game was not read nor written

    def test_forget_deals_only_during_the_hold(self):
        cases = {
            "no stop": dict(blocked="", blocked_detail=""),
            "another stop": dict(blocked="write_failed", blocked_detail=appsync.encode_detail((3,))),
        }
        for name, fields in cases.items():
            with self.subTest(name):
                c = self.held(**fields)
                before = tree_state(self.dir)
                self.assertFalse(c.forget_offered())
                self.assertEqual(c.forget_question(), (False, synctext.FORGET_NOT_HELD))
                self.assertEqual(c.forget_deals(), ("failed", [synctext.FORGET_NOT_HELD]))
                self.assertEqual(tree_state(self.dir), before)

    def test_refused_under_every_other_hold(self):
        # F-6: made for other settings (the hold of `foreign`, R86: nothing may change)
        self.held()
        bind_file(self.pair_path, **SLAVE_9)
        c = self.controller()
        text = synctext.binding_hold(("slots",), was_binding(**SLAVE_9), cfg())
        self.assertEqual(c.foreign, text)
        before = tree_state(self.dir)
        self.assertFalse(c.forget_offered())
        self.assertEqual(c.forget_question(), (False, text))
        self.assertEqual(c.forget_deals(), ("failed", [text]))
        self.assertEqual(tree_state(self.dir), before)
        # a pair file set aside (coppia.json.rotto) or not readable now
        self.held()
        pathlib.Path(self.pair_path + ".rotto").write_text("{rotto", encoding="utf-8")
        c = self.controller()
        before = tree_state(self.dir)
        self.assertFalse(c.forget_offered())
        self.assertEqual(c.forget_deals(), ("failed", [synctext.PAIR_BROKEN]))
        self.assertEqual(tree_state(self.dir), before)
        os.remove(self.pair_path + ".rotto")
        self.held()
        with pair_t.unreadable(self.pair_path):
            c = self.controller()
        self.assertTrue(c.unreadable)
        before = tree_state(self.dir)
        self.assertFalse(c.forget_offered())
        self.assertEqual(c.forget_deals(), ("failed", [c.hold]))
        self.assertEqual(tree_state(self.dir), before)
        # a pair decided in memory and not yet written (F-5): its line, nothing forgotten
        c = self.held()
        c.unsaved = "coppia.json non scritto (prova)"
        before = tree_state(self.dir)
        self.assertFalse(c.forget_offered())
        with fio.held("coppia.json"):
            self.assertEqual(c.forget_deals(), ("failed", [synctext.PAIR_NOT_SAVED]))
            self.assertEqual(c.forget_question(), (False, synctext.PAIR_NOT_SAVED))
        self.assertEqual(c.unsaved, synctext.PAIR_NOT_SAVED)     # the F-5 stop stands
        self.assertEqual(c.pair.deals, self.every)
        self.assertEqual(tree_state(self.dir), before)

    def test_the_question_changes_nothing(self):
        c = self.held()
        before = tree_state(self.dir)
        for _ in range(3):
            self.assertEqual(c.forget_question()[0], True)
        self.assertEqual(tree_state(self.dir), before)
        self.assertEqual(c.pair.blocked, pair.DEALS_UNKNOWN)

    def test_only_the_pair_file_changes(self):
        c = self.held()
        # every other file of DualML and of the game: a written block, a base, a photograph (made
        # by `ctl`), a predump, a backup copy, the two save slots
        self.written.save(self.master)
        pair.base_store(self.written).save(self.slave)
        os.makedirs(os.path.join(self.dir, "predump"), exist_ok=True)
        pathlib.Path(self.dir, "predump", "master.bin.z").write_bytes(b"predump")
        os.makedirs(os.path.join(self.dir, "backups", "0015"))
        pathlib.Path(self.dir, "backups", "0015", "meta.json").write_text("{}", encoding="utf-8")
        os.makedirs(os.path.join(self.dir, "save"))
        for name in ("ML00000000", "ML00000001"):
            pathlib.Path(self.dir, "save", name).write_bytes(name.encode() * 100)
        before = tree_state(self.dir)
        self.assertEqual(c.forget_deals()[0], "ok")
        after = tree_state(self.dir)
        self.assertEqual(set(before), set(after))           # nothing made, nothing removed
        self.assertEqual({k for k in before if before[k] != after[k]}, {"coppia.json"})
        self.assertEqual(self.game.writes, [])              # the game neither written nor read
        self.assertEqual(self.log, [])

    def test_doing_it_twice_is_harmless(self):
        c = self.held()
        self.assertEqual(c.forget_deals()[0], "ok")
        before = tree_state(self.dir)
        self.assertEqual(c.forget_deals(), ("failed", [synctext.FORGET_NOT_HELD]))
        self.assertEqual(self.controller().forget_deals(), ("failed", [synctext.FORGET_NOT_HELD]))
        self.assertEqual(tree_state(self.dir), before)

    def test_a_pair_file_that_cannot_be_written_keeps_the_hold(self):
        c = self.held()
        before = self.read()
        with fio.held("coppia.json"):
            result, lines = c.forget_deals()
        self.assertEqual((result, lines), ("failed", [synctext.forget_not_written(
            fileio.Busy(self.pair_path), synctext.AGAIN_WINDOW)]))
        self.assertIn("Affari non dimenticati, niente è cambiato", lines[0])
        # the hold ends only once coppia.json says so: memory as the file, no F-5 stop left
        self.assertEqual((c.pair.blocked, c.pair.deals, c.unsaved), (pair.DEALS_UNKNOWN, self.every, ""))
        self.assertEqual(self.read(), before)
        self.assertTrue(c.forget_offered())
        self.assertEqual(c.forget_deals()[0], "ok")         # the other program let go

    def test_copies_not_listed_refuse(self):
        store = Listed()
        store.list = mock.Mock(side_effect=fileio.Unreadable("meta.json"))
        c = self.held(backups=store)
        before = tree_state(self.dir)
        self.assertEqual(c.forget_deals(), ("failed", [synctext.FORGET_NO_LIST.format(
            again=synctext.AGAIN_WINDOW)]))
        self.assertEqual(tree_state(self.dir), before)
        # no copy at all: nothing to remember, the deals are forgotten with no mark
        c = self.held(backups=Listed())
        self.assertEqual(c.forget_deals()[0], "ok")
        self.assertEqual(self.pair_now().restores, ())

    def test_a_crash_after_the_write_leaves_a_consistent_pair(self):
        # DualML killed right after coppia.json is written, before any Registro line
        c = self.held()
        real = appsync.SyncController._set_pair

        def write_then_die(ctl, p):
            real(ctl, p)
            raise Died()
        with mock.patch.object(appsync.SyncController, "_set_pair", write_then_die):
            with self.assertRaises(Died):
                c.forget_deals()
        p = self.pair_now()
        self.assertEqual((p.deals, p.blocked, p.next_deal), ((), "", 5))
        self.assertEqual(p.restores, (pair.RestoreMark(15, self.every, None, True, self.every),))
        again = self.controller()                          # the next start reads it whole
        self.assertEqual((again.broken, again.unsaved, again.pair), (False, "", p))
        self.assertFalse(again.forget_offered())
        # killed inside the write, before the replace: the file of before, still held
        c = self.held()
        before = self.read()
        with mock.patch.object(fileio, "replace", side_effect=Died()):
            with self.assertRaises(Died):
                c.forget_deals()
        self.assertEqual(self.read(), before)
        self.assertTrue(self.controller().forget_offered())

    def test_a_later_restore_of_a_copy_that_knew_the_deals(self):
        # R76 / R79: the forget is remembered by copy 15 (the newest), held: an older copy brings
        # the deals back by the versions, the Registro says so; copy 15 itself holds again
        store = RestoreStore(*range(1, 16))
        c = self.held(backups=store)
        self.assertEqual(c.forget_deals()[0], "ok")
        store.restore(14, 16)
        lines = c.restored(14)
        p = self.pair_now()
        self.assertEqual(([(d.number, d.state) for d in p.deals], p.blocked), ([(1, "done")], ""))
        self.assertEqual(lines, [synctext.restore_line("deal_back_restore", 1, 14, names())])
        c = self.held(backups=RestoreStore(*range(1, 16)))
        c.forget_deals()
        c.backups.restore(15, 16)
        c.restored(15)
        self.assertEqual((self.pair_now().deals, self.pair_now().blocked), (self.every, pair.DEALS_UNKNOWN))
        self.assertTrue(c.forget_offered())

    def test_recover_slot_after_the_forget_is_refused_before_any_file(self):
        # R87 (MUST-1, SHOULD-1): every copy up to the forget's (15); the text names the forget
        c = self.held(backups=RestoreStore(*range(1, 16)))
        self.assertEqual(c.forget_deals()[0], "ok")
        before = tree_state(self.dir)
        for role in pair.ROLES:
            for version in (15, 14, 12, 2):
                with self.subTest(role=role, version=version):
                    # SHOULD-1: copy 15 (the forget's, held) is never offered whole: it holds again
                    self.assertEqual(c.restore_check(version, role),
                                     synctext.recover_forgotten_refused(version, (1, 2), 15, version != 15))
        self.assertEqual(c.restore_check(14, None), "")         # «Ripristina»: judged on the mark
        # R88 (m-c, the review's N17): a dry run of the whole restore that raises never offers it
        with mock.patch.object(pair, "after_restore", side_effect=ValueError("boom")):
            self.assertEqual(c.restore_check(14, "slave"),
                             synctext.recover_forgotten_refused(14, (1, 2), 15, False))
        self.assertEqual(tree_state(self.dir), before)

    def test_a_stop_on_a_forgotten_deals_player_names_the_forget(self):
        # R87: the step's `user_clubs_deal` on a player of a forgotten deal does not say he was
        # moved «nei menu del gioco» as a fact
        c = self.held(backups=RestoreStore(*range(1, 16)))
        self.assertEqual(c.forget_deals()[0], "ok")
        names = c._names(self.master)
        self.assertEqual(names.forgotten, {self.loan.player: (1, 15), self.sale.player: (2, 15)})
        stop = gate.Finding("user_clubs_deal", gate.STOP, (self.sale.player, B, A))
        step = types.SimpleNamespace(verdict=types.SimpleNamespace(kind=gate.STOP, findings=(stop,)))
        text = appsync._step_stop(step, names)
        self.assertEqual(text, synctext.finding(stop, names))
        self.assertIn("dell'affare n. 2, che hai fatto dimenticare a DualML", text)
        self.assertIn("una copia di sicurezza fatta prima della n. 15", text)


# -- the "coppia di prova" marker (owner's decision of 05/12, R91) --------------------------

MARKED_ON = D(2026, 12, 5)


class ProvaCase(unittest.TestCase):
    """A pair file in a folder of its own (DualML's folder: `self.dir`) under `cfg()`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.abspath(tmp.name)
        self.pair_path = os.path.join(self.dir, "coppia.json")
        self.other_dir = os.path.join(self.dir, "altra")
        os.makedirs(self.other_dir)

    def mark(self, origin="birth", seed="", **over):
        b = pair.binding_of(cfg())
        fields = dict(origin=origin, marked_on=MARKED_ON, seed=seed, pair_dir=self.dir,
                      save_dir=b.save_dir, master_slot=b.master_slot, slave_slot=b.slave_slot,
                      master_club=b.master_club, slave_club=b.slave_club)
        fields.update(over)
        return pair.ProvaMark(**fields)

    def save(self, mark=None, **fields):
        """A born pair of the two clubs bound to `cfg()`, marked `mark` (default the birth mark)."""
        fields.setdefault("binding", pair.binding_of(cfg()))
        base = dict(a=A, b=B, born=True, born_on=D(2026, 8, 1))
        base.update(fields)
        p = pair.Pair(prova_mark=mark or self.mark(), **base)
        pair.save(p, self.pair_path)
        return p

    def controller(self, c=None, backups=None):
        return appsync.SyncController(c or cfg(), pair_path=self.pair_path,
                                      written=pair.WrittenStore(os.path.join(self.dir, "sync")),
                                      snaps=FakeSnaps(), predumps=object(),
                                      backups=backups or NoCopies(), mon=FakeMonitor(), game=object())

    def read(self):
        with open(self.pair_path, "rb") as f:
            return f.read()

    def hold(self, diffs, p, c=None, pair_dir=None):
        return synctext.prova_hold(diffs, p.prova_mark, p.binding, c or cfg(), pair_dir or self.dir)


SLOT_9 = dataclasses.replace(cfg(), slave=dataclasses.replace(cfg().slave, slot=9))
INTER_CFG = config.register(cfg(), "master", 0x0000AAAA, "Inter")


class ProvaMarkControllerTest(ProvaCase):
    """C1-C8 of the marker design: the window's controller keeps the mark, never adds it, holds
    a mark that does not fit where it is read (F-6's `foreign`), and shows it (`prova_banner`)."""

    # -- C1, C2, C6: kept by the restores and the forget of deals, gone with the pair ----------
    def test_c1_restores_keep_the_mark(self):
        p = self.save()
        c = self.controller()
        c.restored(12)
        self.assertEqual((c.pair.prova_mark, pair.load(self.pair_path).prova_mark), (p.prova_mark,) * 2)
        # the fallback (after_restore raised over deals): the pair held, its mark kept
        p = self.save(deals=(stp.a_deal(deals_mod.SALE_AB, "master_written", master_version=11),),
                      next_deal=2)
        c = self.controller()
        with mock.patch.object(pair, "after_restore", side_effect=ValueError("rotto")):
            c.restored(12)
        got = pair.load(self.pair_path)
        self.assertEqual((got.blocked, got.prova_mark), (pair.DEALS_UNKNOWN, p.prova_mark))

    def test_c2_forget_ends_the_mark_with_the_pair(self):
        self.save()
        c = self.controller()
        c.forget()
        self.assertEqual(pair.load(self.pair_path), pair.Pair())
        self.assertIsNone(pair.load(self.pair_path).prova_mark)
        self.assertEqual(c.prova_banner(), ("", ""))

    def test_c6_forget_deals_keeps_the_mark(self):
        deal = stp.a_deal(deals_mod.SALE_AB, "master_written", master_version=11)
        p = self.save(deals=(deal,), next_deal=2, blocked=pair.DEALS_UNKNOWN,
                      blocked_detail=appsync.encode_detail((1,), None))
        c = self.controller(backups=Listed(*range(1, 16)))
        self.assertEqual(c.forget_deals()[0], "ok")
        got = pair.load(self.pair_path)
        self.assertEqual((got.deals, got.blocked, got.prova_mark), ((), "", p.prova_mark))

    # -- C4: the banner ---------------------------------------------------------------------
    def test_c4_banner_valid_for_a_birth_and_a_seed(self):
        for mark in (self.mark(), self.mark("seed", "seed_f3.py")):
            with self.subTest(origin=mark.origin):
                p = self.save(mark)
                c = self.controller()
                self.assertEqual(c.foreign, "")
                self.assertEqual(c.prova_banner(), ("valid", synctext.prova_pair_text(mark, p.binding)))

    def test_c4_no_banner_for_an_unmarked_set_aside_or_unreadable_pair(self):
        pair.save(pair.Pair(a=A, b=B, born=True, binding=pair.binding_of(cfg())), self.pair_path)
        self.assertEqual(self.controller().prova_banner(), ("", ""))
        self.save()
        with pair_t.unreadable(self.pair_path):
            c = self.controller()
        self.assertTrue(c.unreadable)
        self.assertEqual(c.prova_banner(), ("", ""))
        with open(self.pair_path + ".rotto", "w", encoding="utf-8") as f:
            f.write("{rotto")
        c = self.controller()
        self.assertTrue(c.broken)
        self.assertEqual(c.prova_banner(), ("", ""))

    def test_c4_banner_held_elsewhere_and_held_for_the_settings(self):
        elsewhere = self.save(self.mark(pair_dir=self.other_dir))
        c = self.controller()
        self.assertEqual(c.foreign, self.hold(("dualml_folder",), elsewhere))
        self.assertEqual(c.prova_banner(), ("held", synctext.TEST_PAIR_HELD_ELSEWHERE_BANNER))
        other_save = dataclasses.replace(cfg(), save_dir=os.path.join(self.dir, "altri salvataggi"))
        unreg = dataclasses.replace(cfg(), slave=config.World(cfg().slave.slot))
        for name, c_now, code in (("slots", SLOT_9, "slots"), ("clubs", INTER_CFG, "clubs"),
                                  ("not registered", unreg, "clubs"),
                                  ("save folder", other_save, "save_folder")):
            with self.subTest(name):
                p = self.save()
                c = self.controller(c_now)
                self.assertEqual(c.foreign, self.hold((code,), p, c_now))
                self.assertEqual(c.prova_banner(), ("held", synctext.TEST_PAIR_HELD_SETTINGS_BANNER))
        p = self.save(binding=None)                               # no binding: changed by hand
        c = self.controller()
        self.assertEqual(c.foreign, self.hold(("no_binding",), p))
        self.assertEqual(c.prova_banner(), ("held", synctext.TEST_PAIR_HELD_SETTINGS_BANNER))

    def test_c4_banner_held_for_a_marked_pair_held_by_f6_only(self):
        # m-c: the mark fits the settings, the binding was edited by hand: F-6's own hold
        self.save()
        bind_file(self.pair_path, **SLAVE_9)
        c = self.controller()
        self.assertEqual(c.foreign, synctext.binding_hold(("slots",), was_binding(**SLAVE_9), cfg()))
        self.assertEqual(c.prova_banner(), ("held", synctext.TEST_PAIR_HELD_SETTINGS_BANNER))

    def test_c4_no_banner_after_a_restore_before_the_birth(self):
        self.save(born_version=5)
        c = self.controller()
        self.assertEqual(c.prova_banner()[0], "valid")
        c.restored(5)
        self.assertEqual((c.pair, c.prova_banner()), (pair.Pair(), ("", "")))

    # -- C5: the mark hold is F-6's `foreign` ---------------------------------------------------
    def test_c5_a_mark_that_does_not_fit_holds_and_changes_nothing(self):
        other_save = dataclasses.replace(cfg(), save_dir=os.path.join(self.dir, "altri salvataggi"))
        cases = (("slots", None, SLOT_9, ("slots",)), ("save folder", None, other_save, ("save_folder",)),
                 ("clubs", None, INTER_CFG, ("clubs",)),
                 ("DualML folder", self.mark(pair_dir=self.other_dir), cfg(), ("dualml_folder",)))
        for name, mark, c_now, diffs in cases:
            with self.subTest(name):
                p = self.save(mark)
                before = self.read()
                c = self.controller(c_now)
                text = self.hold(diffs, p, c_now)
                self.assertEqual((c.foreign, c.hold, c.notice, c.broken), (text, text, text, True))
                self.assertEqual(c.view(NO_GAME, CURRENT), advisor.SyncView(blocked=text))
                self.assertEqual(c.restore_check(12), text)
                self.assertEqual(self.read(), before)               # the mark stays on disk

    def test_c5_with_no_folder_a_marked_pair_is_held(self):
        # F-8 (marker review m-1, mutant R20): `bind_check` without DualML's folder (the default
        # None: not known) holds a marked pair that fits everything else; with its folder it is valid
        p = self.save()
        self.assertEqual(appsync.bind_check(p, cfg(), self.dir), (p, "", ""))
        for got in (appsync.bind_check(p, cfg()), appsync.bind_check(p, cfg(), None)):
            self.assertEqual(got, (p, "", synctext.prova_hold(("dualml_folder",), p.prova_mark, p.binding,
                                                              cfg(), None)))
            self.assertTrue(got[2])

    def test_c5_the_settings_put_back_end_the_hold(self):
        p = self.save()
        c = self.controller(SLOT_9)
        self.assertEqual(c.foreign, self.hold(("slots",), p, SLOT_9))
        self.assertEqual(c.set_config(cfg()), [])
        self.assertEqual((c.foreign, c.hold, c.broken), ("", "", False))
        self.assertEqual(c.prova_banner()[0], "valid")

    def test_c5_a_marked_pair_with_nothing_else_is_held_never_bound_again(self):
        # m4: the "lost" birth leaves the binding and the mark only; compare=True keeps it a pair
        b = pair.binding_of(cfg())
        p = pair.Pair(binding=b, prova_mark=self.mark())
        pair.save(p, self.pair_path)
        got, adopted, hold = appsync.bind_check(p, SLOT_9, self.dir)
        self.assertEqual((got.binding, adopted, hold), (b, "", self.hold(("slots",), p, SLOT_9)))
        c = self.controller(SLOT_9)
        self.assertEqual((c.foreign, c.pair.binding), (self.hold(("slots",), p, SLOT_9), b))
        # in its own place: valid, still bound to the marking settings; registering another club
        # asks to end it (it is a pair)
        c = self.controller()
        self.assertEqual((c.foreign, c.pair, c.pair.binding), ("", p, b))
        self.assertEqual(c.prova_banner()[0], "valid")
        self.assertTrue(c.registration_question("master", 0x0000AAAA, "Inter"))

    def test_c5_the_mark_check_comes_before_the_adoption(self):
        p = pair.Pair(a=A, b=B, born=True, prova_mark=self.mark())    # a mark and no binding
        pair.save(p, self.pair_path)
        before = self.read()
        self.assertEqual(appsync.bind_check(p, cfg(), self.dir), (p, "", self.hold(("no_binding",), p)))
        c = self.controller()
        self.assertEqual((c.foreign, c.adopted), (self.hold(("no_binding",), p), ""))
        self.assertIsNone(c.pair.binding)
        self.assertEqual(self.read(), before)                        # never adopted

    def test_c5_the_controller_passes_its_folder(self):
        self.assertEqual(self.controller()._pair_dir(), self.dir)
        self.save()
        with mock.patch.object(appsync, "bind_check", wraps=appsync.bind_check) as bind:
            self.controller()
        self.assertEqual(bind.call_args.args[2:] + tuple(bind.call_args.kwargs.values()), (self.dir,))

    # -- C7: the unmarked guarantee -------------------------------------------------------
    def test_c7_an_unmarked_pair_never_meets_the_mark_hold(self):
        b = pair.binding_of(cfg())
        held = dict(blocked=pair.DEALS_UNKNOWN, blocked_detail=appsync.encode_detail((1,), None),
                    deals=(stp.a_deal(deals_mod.SALE_AB, "master_written", master_version=11),), next_deal=2)
        states = {"empty": pair.Pair(),
                  "mid-birth": pair.Pair(a=A, b=B, birth_stage="slave_done", born_version=4, binding=b),
                  "born": pair.Pair(a=A, b=B, born=True, born_on=D(2026, 8, 1), binding=b),
                  "deals_unknown": pair.Pair(a=A, b=B, born=True, born_on=D(2026, 8, 1), binding=b, **held),
                  "before F-6": pair.Pair(a=A, b=B, born=True, born_on=D(2026, 8, 1)),
                  "F-6 foreign": pair.Pair(a=A, b=B, born=True, born_on=D(2026, 8, 1),
                                           binding=was_binding(**SLAVE_9))}
        for name, p in states.items():
            for pair_dir in (self.dir, self.other_dir, None):
                with self.subTest(name, pair_dir=pair_dir):
                    self.assertEqual(pair.prova_differences(p, cfg(), pair_dir), ())
                    want = appsync.bind_check(p, cfg())                   # F-6 as before
                    with mock.patch.object(synctext, "prova_hold",
                                           side_effect=AssertionError("the mark hold on an unmarked pair")):
                        self.assertEqual(appsync.bind_check(p, cfg(), pair_dir), want)
                        pair.save(p, self.pair_path)
                        c = self.controller()
                        self.assertEqual(c.foreign, want[2])
                        self.assertEqual(c.prova_banner(), ("", ""))
                        self.assertNotIn("COPPIA DI PROVA", c.notice)
        self.assertEqual(appsync.bind_check(states["F-6 foreign"], cfg(), None)[2],
                         synctext.binding_hold(("slots",), was_binding(**SLAVE_9), cfg()))

    # -- C8: during the mark hold nothing moves ---------------------------------------------
    def test_c8_restores_birth_and_tables_refused_during_the_mark_hold(self):
        p = self.save(self.mark(pair_dir=self.other_dir))
        before = self.read()
        c = self.controller()
        text = self.hold(("dualml_folder",), p)
        self.assertEqual(c.restore_check(12), text)
        self.assertEqual(c.restore_check(12, "slave"), text)
        with self.assertRaises(OSError):
            c.restored(12)
        self.assertEqual(c.birth_preflight(loaded("master"), CURRENT).stop, text)
        with mock.patch.object(proven, "TABLE_COPY", True):
            self.assertEqual(c.do_tables(loaded("slave"), CURRENT), ("failed", [text]))
        self.assertEqual(self.read(), before)


class ProvaBirthWindowTest(ProvaCase):
    """C3: the window's birth never marks; a birth begun marked on the command line keeps it."""

    def setUp(self):
        super().setUp()
        self.master, self.slave = day_zero()
        self.log = []
        self.snaps = snapshots.SnapshotStore(os.path.join(self.dir, "snapshots"))
        self.predumps = predump.PreDumpStore(os.path.join(self.dir, "predump"))
        self.backups = FakeBackups(self.log)
        self.written = pair.WrittenStore(os.path.join(self.dir, "sync"))

    def ctl(self, p, role, block):
        pair.save(p, self.pair_path)
        self.game = FakeGame(self.log, block)
        self.mon = WriteMonitor(self.game, loaded(role, blockmap.current_date(block)))
        return appsync.SyncController(cfg(), pair_path=self.pair_path, written=self.written,
                                      snaps=self.snaps, predumps=self.predumps, backups=self.backups,
                                      mon=self.mon, game=self.game)

    def raw(self):
        with open(self.pair_path, encoding="utf-8") as f:
            return json.load(f)

    def test_c3_the_window_birth_saves_no_mark(self):
        self.snaps.save("master", self.master, blockmap.current_date(self.master), CURRENT["master"])
        c = self.ctl(pair.Pair(), "slave", self.slave)
        self.assertEqual(c.do_write(self.mon.status, frozenset(), CURRENT)[0], "ok")
        raw = self.raw()
        self.assertIsNotNone(raw["pending"])
        self.assertIn("test_pair", raw)
        self.assertIsNone(raw["test_pair"])
        # the slave already at its birth block (`_birth_nothing`): no mark either
        born = bytes(transplant.birth_slave(self.master, self.slave, A, B))
        os.remove(self.pair_path)
        c = self.ctl(pair.Pair(), "slave", born)
        self.assertEqual(c.do_write(self.mon.status, frozenset(), CURRENT), ("nothing", []))
        raw = self.raw()
        self.assertEqual((raw["birth_stage"], raw["test_pair"]), ("slave_done", None))

    def test_c3_a_marked_birth_keeps_its_mark_in_the_window(self):
        want = bytes(transplant.birth_slave(self.master, self.slave, A, B))
        sha_w = self.written.save(want)
        mark = self.mark()
        p = pair.Pair(pending=pair.Pending("slave", "birth_slave", sha_w, 1, 12, None, slot_sha256=SHA_S),
                      born_version=12, binding=pair.binding_of(cfg()), prova_mark=mark)
        c = self.ctl(p, "slave", stp.noisy(want, NOISE))
        self.assertEqual(c.prova_banner()[0], "valid")
        self.assertEqual(c.do_verify(self.mon.status, saved("slave")), ("ok", [synctext.VERIFIED]))
        got = pair.load(self.pair_path)
        self.assertEqual((got.birth_stage, got.pending, got.prova_mark), ("slave_done", None, mark))


class ProvaStructureTest(unittest.TestCase):
    """F1, F2 of the marker design: an AST scan of `dualml/`."""

    @staticmethod
    def calls(paths, name):
        import ast
        out = []
        for path in paths:
            path = pathlib.Path(path)
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    f = node.func
                    called = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
                    if called == name:
                        out.append((path.name, node))
        return out

    @staticmethod
    def without_mark(found):
        """(file, line) of every `Pair(` call with arguments that does not pass `prova_mark=`
        by name (a `**` call counts as not passing it)."""
        return sorted((name, node.lineno) for name, node in found
                      if (node.args or node.keywords)
                      and not any(k.arg == "prova_mark" for k in node.keywords))

    def test_f1_every_pair_built_with_arguments_names_the_mark(self):
        import tempfile as tf
        with tf.TemporaryDirectory() as tmp:            # RED: the scan finds what it must
            path = pathlib.Path(tmp, "caller.py")
            path.write_text("pair.Pair()\n"
                            "pair.Pair(a=1, prova_mark=None)\n"
                            "Pair(a=1, b=2)\n"
                            "Pair(**fields)\n"
                            "Pair(**fields, prova_mark=m)\n", encoding="utf-8")
            self.assertEqual(self.without_mark(self.calls([path], "Pair")), [("caller.py", 3), ("caller.py", 4)])
        root = pathlib.Path(appsync.__file__).parent
        paths = sorted(root.rglob("*.py"))
        self.assertEqual(self.without_mark(self.calls(paths, "Pair")), [])
        self.assertGreaterEqual(len([1 for _n, node in self.calls(paths, "Pair") if node.keywords]), 4)

    def test_f2_who_calls_what(self):
        root = pathlib.Path(appsync.__file__).parent
        paths = sorted(root.rglob("*.py"))
        where = lambda name: sorted({n for n, _node in self.calls(paths, name)})
        self.assertEqual(where("mark_prova"), ["syncstep.py"])
        self.assertEqual(where("ProvaMark"), ["pair.py"])
        self.assertEqual(where("seeded_prova_pair"), [])
        self.assertEqual(where("save_seeded"), [])
        for name in ("mark_prova", "seeded_prova_pair", "save_seeded", "ProvaMark"):
            for module in ("app.py", "appsync.py"):
                self.assertNotIn(name, (root / module).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
