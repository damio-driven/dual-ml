"""The window's sync controller, read side: whose turn it is and why (appsync)."""
import datetime
import os
import tempfile
import unittest
from unittest import mock

from dualml import advisor, appsync, blockmap, config, monitor, pair, snapshots, synctext, worldstate
from dualml.sync import SyncError, gate, giro, overlay, steps
from tests import syncfake
from tests import test_sync_giro as giro_t
from tests import test_sync_loop as loop
from tests import test_sync_steps as stp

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
            # another world loaded: the pending does not decide, the photographs do
            self.assertEqual(c.view(loaded("master"), CURRENT).blocked, self.no_snapshot("slave"))
        move.assert_not_called()
        a = advisor.advise(cfg(), worldstate.State(), CURRENT, loaded("slave"), True, sync=view)
        self.assertEqual(a, advisor.Advice(advisor.SYNC, synctext.SYNC_NEEDED, "slave"))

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


if __name__ == "__main__":
    unittest.main()
