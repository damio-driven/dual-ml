"""The window's sync controller: whose turn it is and why (read side), and the
stages of a click (write side) (appsync)."""
import dataclasses
import datetime
import hashlib
import os
import tempfile
import unittest
from unittest import mock

from dualml import (advisor, appsync, blockmap, config, monitor, pair, predump, snapshots, syncchain,
                    synctext, worldstate)
from dualml.sync import SyncError, gate, giro, layout, overlay, steps, transplant
from tests import syncfake
from tests import test_syncstep as sstep
from tests import test_sync_giro as giro_t
from tests import test_sync_loop as loop
from tests import test_sync_steps as stp
from tests.test_syncwrite import BASE, FakeBackups, FakeGame

D = datetime.date
A, B = stp.A, stp.B
SHA_M, SHA_S, SHA_OLD = "a" * 64, "b" * 64, "0" * 64
CURRENT = {"master": SHA_M, "slave": SHA_S}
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


class FakeMonitor:
    def __init__(self, block=None, exc=None):
        self.block, self.exc, self.reads = block, exc, 0

    def read_loaded_block(self):
        self.reads += 1
        if self.exc is not None:
            raise self.exc
        return self.block


class FakeSnaps:
    """Photographs by role: (block, save_sha256)."""
    def __init__(self, **photos):
        self.photos = photos
        self.infos, self.loads = [], []

    def _info(self, role):
        block, sha = self.photos[role]
        return snapshots.SnapshotInfo(role, D(2026, 8, 25), sha, TAKEN)

    def info(self, role):
        self.infos.append(role)
        return self._info(role) if role in self.photos else None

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
        m_step.assert_called_once_with(self.live, self.photo, A, B)
        s_step.assert_called_once_with(out, self.photo, A, B, "new")
        # nothing to write in the master: the slave's step runs on the live block
        p_move, p_master, p_slave = self.patched(to_slave, step_of(None))
        with p_move, p_master, p_slave as s_step:
            pre = c.preflight(loaded("master"), CURRENT)
        s_step.assert_called_once_with(self.live, self.photo, A, B, "old")
        self.assertEqual(pre.stages, syncchain.plan("master", "slave", False))
        # leaving the slave: no slave step, the master's predicted on its photograph
        c = self.ctl("slave", b_digest="old")
        p_move, p_master, p_slave = self.patched(giro.Move("master", "master_catches_up", True, None, None))
        with p_move, p_master as m_step, p_slave as s_step:
            pre = c.preflight(loaded("slave"), CURRENT)
        s_step.assert_not_called()
        m_step.assert_called_once_with(self.photo, self.live, A, B)
        self.assertEqual(pre.stages, syncchain.plan("slave", "master", False))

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
    def __init__(self, game, status):
        self.game, self.status, self.reads = game, status, 0

    def poll(self):
        self.game.log.append("poll")
        return self.status

    def read_loaded_block(self):
        self.reads += 1
        return self.game.memory.get(self.game.base)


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
        want = pair.Pending("slave", "loop_slave", hashlib.sha256(self.expected).hexdigest(), 1, 12, None)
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
        self.assertEqual((p.blocked, p.blocked_detail, p.pending),
                         ("write_failed", appsync.encode_detail((slot,)), None))
        self.assertIn("esci dal gioco senza salvare", got[1][0])
        self.assertEqual(c.view(self.status(), CURRENT).blocked,
                         synctext.blocked("write_failed", names(), (slot,)))
        # written, but the pending cannot be stored: the same stop
        c = self.slave_ready()
        with mock.patch.object(self.written, "save", side_effect=OSError("disco pieno")):
            result, lines = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual(result, "failed")
        self.assertIn("esci dal gioco senza salvare", lines[0])
        self.assertEqual(pair.load(self.pair_path).blocked, "write_failed")
        # the pair file cannot be written either: one more line says so
        c = self.slave_ready()
        self.game.write_ok = False
        with mock.patch.object(pair, "save", side_effect=OSError("sola lettura")):
            got = c.do_write(self.status(), frozenset(), CURRENT)
        self.assertEqual(got, ("failed", [synctext.write_refusal("write_failed", slot=slot),
                                          synctext.PAIR_SAVE_FAILED % "sola lettura"]))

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
        self.assertEqual(fresh.do_verify(self.status(), CURRENT)[0], "ok")
        self.assertIsNone(pair.load(self.pair_path).pending)


if __name__ == "__main__":
    unittest.main()
