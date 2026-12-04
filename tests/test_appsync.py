"""The window's sync controller: whose turn it is and why (read side), and the
stages of a click (write side) (appsync)."""
import dataclasses
import datetime
import hashlib
import json
import os
import tempfile
import types
import unittest
from unittest import mock

from dualml import (advisor, appsync, blockmap, config, fileio, menustate, monitor, pair, predump,
                    snapshots, syncchain, synctext, worldstate)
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
            snaps=self.snaps, predumps=object(), backups=object(), mon=self.mon, game=object())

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
            self.assertEqual(view.blocked, "Non ho la fotografia aggiornata di Frosinone: carica "
                                           "lo slot %d e salvalo nello stesso slot." % cfg().slave.slot)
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
        self.assertIn("non si legge ([Errno 13] file in uso", c.notice)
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
        with p_move, p_master, p_slave:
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

    def test_preflight_predicts_the_slave_step_on_the_master_block_to_be_written(self):
        c = self.ctl(b_digest="old")
        out = edited(self.live)
        to_slave = giro.Move("slave", "b_match_first", True, None, None)
        p_move, p_master, p_slave = self.patched(to_slave, step_of(out, digest="new"))
        with p_move, p_master as m_step, p_slave as s_step:
            c.preflight(loaded("master"), CURRENT)
        m_step.assert_called_once_with(self.live, self.photo, A, B, None)
        s_step.assert_called_once_with(out, self.photo, A, B, "new", None)
        # nothing to write in the master: the slave's step runs on the live block
        p_move, p_master, p_slave = self.patched(to_slave, step_of(None))
        with p_move, p_master, p_slave as s_step:
            pre = c.preflight(loaded("master"), CURRENT)
        s_step.assert_called_once_with(self.live, self.photo, A, B, "old", None)
        self.assertEqual(pre.stages, syncchain.plan("master", "slave", False))
        # leaving the slave: no slave step, the master's predicted on its photograph
        c = self.ctl("slave", b_digest="old")
        p_move, p_master, p_slave = self.patched(giro.Move("master", "master_catches_up", True, None, None))
        with p_move, p_master as m_step, p_slave as s_step:
            pre = c.preflight(loaded("slave"), CURRENT)
        s_step.assert_not_called()
        m_step.assert_called_once_with(self.photo, self.live, A, B, None)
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
        # in the slave: the same advice, nothing to write, no stage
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
        self.assertFalse(proven.TABLE_COPY)
        c, (p_move, p_master, p_slave) = self.tables_ctl()
        with p_move, p_master, p_slave:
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


class ProvenTest(unittest.TestCase):
    def test_every_switch_is_off_and_the_module_imports_nothing(self):
        import ast
        import inspect
        self.assertIs(proven.TABLE_COPY, False)
        self.assertEqual(proven.DEAL_KINDS, frozenset())
        self.assertIs(proven.SEASON_CHANGE, False)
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


if __name__ == "__main__":
    unittest.main()
