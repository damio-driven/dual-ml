"""Command line for one sync step (syncstep): fakes only, no process is ever touched."""
import dataclasses
import datetime
import hashlib
import os
import tempfile
import types
import unittest
from unittest import mock

from dualml import backups, blockmap, config, menustate, monitor, pair, predump, restoredump, snapshots
from dualml import appsync, fileio, instance, syncstep, synctext, syncwrite
from dualml.sync import SyncError, birthcheck, gate, giro, layout, overlay, steps, transplant, verify
from tests import syncfake
from tests import test_pair as pair_t
from tests import test_sync_aimoves as aimoves_t
from tests import test_sync_birth as birth_t
from tests import test_sync_loop as loop
from tests import test_sync_steps as ts
from tests.test_process import region_bytes
from tests.test_syncwrite import BASE, FakeBackups, FakeGame, FakePreDumps, RegionGame, tables_pair

D = datetime.date
A, B, C = ts.A, ts.B, ts.C
NOW = 1_800_000_000.0
MASTER_SLOT, SLAVE_SLOT = 3, 8
DUMP, VERSION = 7, 12                      # numbers the store fakes give
NAMES = synctext.Names("A", "B")
REGION = region_bytes()                    # an outside region: right size, right magic
REGION_BASE = 0x7FF4E5240000


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def slave_go():
    """(master, slave) at 25/08/2026 with B's players equal: the loop gives a block, no finding."""
    master, slave = ts.dated(D(2026, 8, 25), D(2026, 8, 25))
    ts.with_b_players(master, slave)
    return bytes(master), bytes(slave)


def slave_jump():
    """(master, slave) with the master three days ahead: the loop asks `jump`."""
    master, slave = ts.dated(D(2026, 8, 13), D(2026, 8, 10))
    ts.with_b_players(master, slave)
    return bytes(master), bytes(slave)


def master_go():
    """(master, slave): the slave played B's match of 22/08, the master is behind: a return."""
    master, slave = ts.dated(D(2026, 8, 1), D(2026, 8, 25))
    loop.play(slave, loop.B_MATCH, 2, 1, entry=0x33)
    return bytes(master), bytes(slave)


def prova_pair(master_date=D(2026, 8, 25)):
    """Acceptance check 10: B's match played in both worlds with other results."""
    master, slave = ts.dated(master_date, D(2026, 8, 25))
    loop.play(slave, loop.B_MATCH, 2, 1, entry=0x33)
    loop.play(master, loop.B_MATCH, 0, 0, entry=0x44)      # the master's AI result
    return bytes(master), bytes(slave)


def loaded(role):
    return monitor.Status(monitor.LOADED, role=role)


class FakePoll:
    """Stands in for monitor.Monitor.poll: one answer per call, the last one repeated."""
    def __init__(self, log, statuses):
        self.log, self.statuses = log, list(statuses)

    def __call__(self):
        self.log.append("poll")
        return self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]


class RaisingGame(FakeGame):
    """A FakeGame whose `loaded()` (or `menu()`) raises from call number `at` on."""
    def __init__(self, log, block, what="loaded", at=1, **kw):
        super().__init__(log, block, **kw)
        self.what, self.at, self.calls = what, at, 0

    def _maybe(self, what):
        if what == self.what:
            self.calls += 1
            if self.calls >= self.at:
                raise OSError("lettura fallita")

    def loaded(self):
        self._maybe("loaded")
        return super().loaded()

    def menu(self):
        self._maybe("menu")
        return super().menu()


class Died(BaseException):
    """The command line killed inside a call: not an Exception, nothing catches it."""


class SyncStepCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.save_dir = os.path.join(self.root, "save")
        os.makedirs(self.save_dir)
        self.cfg = config.Config(save_dir=self.save_dir, backup_dir=os.path.join(self.root, "backups"),
                                 master=config.World(MASTER_SLOT, A, "A"),
                                 slave=config.World(SLAVE_SLOT, B, "B"))
        self.slot_bytes = {"master": b"salvataggio della master", "slave": b"salvataggio della slave"}
        for role, data in self.slot_bytes.items():
            self.write_slot(role, data)
        self.lock = os.path.join(self.root, "auto.lock")
        patcher = mock.patch.object(syncstep, "LOCK_PATH", self.lock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.pair_path = os.path.join(self.root, "coppia.json")
        self.snaps = snapshots.SnapshotStore(os.path.join(self.root, "snapshots"))
        self.written = pair.WrittenStore(os.path.join(self.root, "sync"))
        self.log, self.out, self.prompts, self.answers = [], [], [], []
        self.taken = False                       # someone else (the window) holds the instance mutex
        self.acquired = 0                        # times the mutex was taken
        self.released = []                       # handles given back
        self.held = False
        self.region = (REGION_BASE, REGION)      # what env.region() finds; None: no region

    def acquire(self):
        if self.taken:
            return None
        self.acquired += 1
        self.held = True
        return 77

    def release(self, handle):
        self.released.append(handle)
        self.held = False

    # -- set-up helpers ----------------------------------------------------------

    def slot_path(self, role):
        world = self.cfg.master if role == "master" else self.cfg.slave
        return os.path.join(self.save_dir, backups.slot_filename(world.slot))

    def write_slot(self, role, data):
        with open(self.slot_path(role), "wb") as f:
            f.write(data)

    def save_in_game(self, role):
        """The user saved `role`'s world: its slot file changes (M1)."""
        self.slot_bytes[role] += b", salvato di nuovo"
        self.write_slot(role, self.slot_bytes[role])

    def photograph(self, role, block, save_sha=None):
        self.snaps.save(role, block, blockmap.current_date(block),
                        save_sha or sha(self.slot_bytes[role]))

    def set_pair(self, **fields):
        if getattr(self, "MARKED", False):        # before the binding default: seeded_prova_pair binds
            p = pair.seeded_prova_pair(self.cfg, os.path.dirname(os.path.abspath(self.pair_path)),
                                       "test_fixture.py", D(2026, 12, 5),
                                       a=A, b=B, born=True, born_on=D(2026, 8, 1), **fields)
            pair.save(p, self.pair_path)
            return p
        # F-6: a pair file as the code writes it now, bound to the test's settings (a file of
        # before F-6, without it, is `BindingStepTest`'s)
        fields.setdefault("binding", pair.binding_of(self.cfg))
        p = pair.Pair(a=A, b=B, born=True, born_on=D(2026, 8, 1), **fields)
        pair.save(p, self.pair_path)
        return p

    def env(self, live, role, other=None, *, game=None, statuses=None, predumps=None, **game_kw):
        """The loaded world `live` in `role`; `other` (the other world's block) is
        photographed with the hash of its slot file when given."""
        if other is not None:
            self.photograph("slave" if role == "master" else "master", other)
        self.game = game or FakeGame(self.log, live, **game_kw)
        self.predumps = predumps or FakePreDumps(self.log)
        self.backups = FakeBackups(self.log)
        self.poll = FakePoll(self.log, statuses or [loaded(role)])
        self.e = syncstep.Env(cfg=self.cfg, game=self.game, snaps=self.snaps, predumps=self.predumps,
                              backups=self.backups, pair_path=self.pair_path, written=self.written,
                              poll=self.poll, region=lambda: self.region, acquire=self.acquire,
                              release=self.release)
        return self.e

    def ask(self, prompt):
        self.prompts.append(prompt)
        if not self.answers:
            raise EOFError
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer

    def run_cmd(self, argv, answers=(), out=None):
        self.answers = list(answers)
        return syncstep.run(argv, env=self.e, out=out or self.out.append, ask=self.ask,
                            clock=lambda: NOW)

    # -- assertions ----------------------------------------------------------------

    def assert_no_write(self):
        self.assertEqual(self.game.writes, [])
        self.assertNotIn("write_ranges", self.log)
        self.assertEqual(self.predumps.saved, [])
        self.assertEqual(self.backups.created, [])

    def assert_said(self, line):
        self.assertIn(line, self.out)

    def pair_now(self):
        return pair.load(self.pair_path)


class UsageTest(SyncStepCase):
    def test_usage(self):
        self.env(slave_go()[1], "slave")
        for argv in ([], ["boh"], ["stato", "--si"], ["esegui", "--si", "--si"], ["esegui", "--boh"],
                     ["verifica", "x"], ["fotografa", "--si"], ["nascita", "--prova-passi-6-7"],
                     ["--si", "esegui"], ["ESEGUI"]):
            with self.subTest(argv=argv):
                self.out.clear()
                self.assertEqual(self.run_cmd(argv), 2)
                self.assertEqual(self.out, [syncstep.USAGE])
        self.assertEqual(self.log, [])                     # nothing was read
        self.assertFalse(os.path.exists(self.pair_path))

    def test_nascita_is_available(self):
        self.assertFalse(hasattr(syncstep, "NASCITA_UNAVAILABLE"))
        self.assertIn("nascita [--si]", syncstep.USAGE)


class MutexTest(SyncStepCase):
    """One writer at a time: a command takes DualML's single-instance mutex (the
    window's own) while it runs; the commands that only read take none."""

    def setUp(self):
        super().setUp()
        self.master, self.slave = slave_go()
        self.set_pair(b_digest=overlay.club_digest(self.slave, B))
        self.env(self.slave, "slave", self.master)

    def test_command_holds_the_mutex_while_it_runs(self):
        seen = []
        real = syncstep._RUN["verifica"]

        def probe(env, flags, say, ask, clock):
            seen.append((self.held, self.released[:]))
            return real(env, flags, say, ask, clock)
        with mock.patch.dict(syncstep._RUN, {"verifica": probe}):
            self.run_cmd(["verifica"])
        self.assertEqual(seen, [(True, [])])
        self.assertEqual((self.acquired, self.released, self.held), (1, [77], False))

    def test_every_command_but_the_read_only_ones_takes_it(self):
        self.assertEqual(syncstep._READ_ONLY, frozenset({"stato", "misura"}))
        for argv in (["esegui", "--si"], ["verifica"], ["nascita", "--si"], ["fotografa"], ["tabelle"]):
            with self.subTest(argv=argv):
                before = self.acquired
                self.run_cmd(argv)
                self.assertEqual(self.acquired, before + 1)
                self.assertFalse(self.held)

    def test_mutex_taken_refuses_the_command(self):
        self.taken = True
        before = self.pair_now()
        for argv in (["esegui", "--si"], ["verifica"], ["nascita", "--si"], ["fotografa"], ["tabelle"]):
            with self.subTest(argv=argv):
                self.log.clear()
                self.out.clear()
                self.assertEqual(self.run_cmd(argv), 1)
                self.assertEqual(self.out, [syncstep.WINDOW_OPEN])
                self.assertEqual(self.log, [])                    # nothing read from the game
                self.assertEqual(self.pair_now(), before)
        self.assert_no_write()
        self.assertIn("chiudi", syncstep.WINDOW_OPEN.lower())
        self.assertEqual(self.released, [])                       # nothing was taken, nothing to give back

    def test_stato_needs_no_mutex(self):
        self.taken = True
        self.assertEqual(self.run_cmd(["stato"]), 0)
        self.assertNotIn(syncstep.WINDOW_OPEN, self.out)
        self.assertEqual((self.acquired, self.released), (0, []))

    def test_misura_needs_no_mutex(self):
        """Ruling R28: `misura` only reads, so it takes no mutex (and runs with the window open)."""
        self.taken = True
        self.assertEqual(self.run_cmd(["misura"]), 0)
        self.assertNotIn(syncstep.WINDOW_OPEN, self.out)
        self.assertEqual((self.acquired, self.released), (0, []))
        self.assert_no_write()

    def test_mutex_released_after_an_exception(self):
        def boom(env, flags, say, ask, clock):
            raise RuntimeError("boom")
        with mock.patch.dict(syncstep._RUN, {"verifica": boom}):
            with self.assertRaises(RuntimeError):
                self.run_cmd(["verifica"])
        self.assertEqual((self.acquired, self.released, self.held), (1, [77], False))

    def test_mutex_released_after_a_refusal(self):
        self.write_slot("slave", b"")                     # any refusal path: exit code 1
        with mock.patch.object(syncstep, "_young", return_value=False),                 mock.patch.dict(syncstep._RUN, {"esegui": lambda *a: 1}):
            self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertEqual((self.acquired, self.released), (1, [77]))

    def test_mutex_released_when_the_pair_file_is_broken(self):
        with open(self.pair_path, "w") as f:
            f.write("{ not json")
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertEqual(self.out, [synctext.PAIR_BROKEN])
        self.assertEqual((self.acquired, self.released), (1, [77]))

    def test_an_acquire_that_fails_refuses(self):
        self.e.acquire = mock.Mock(side_effect=OSError("mutex"))
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertEqual(self.out, [syncstep.WINDOW_OPEN])
        self.assert_no_write()

    def test_a_release_that_fails_does_not_change_the_result(self):
        self.e.release = mock.Mock(side_effect=OSError("close"))
        with mock.patch.dict(syncstep._RUN, {"verifica": lambda *a: 0}):
            self.assertEqual(self.run_cmd(["verifica"]), 0)

    def test_main_uses_the_window_mutex(self):
        seen = {}

        def run(argv, *, env, out, ask, clock):
            seen["env"] = env
            return 0
        with mock.patch.object(syncstep.config, "load", return_value=self.cfg),                 mock.patch.object(syncstep.monitor, "Monitor"),                 mock.patch.object(syncstep.backups, "BackupStore"),                 mock.patch.object(syncstep.snapshots, "SnapshotStore"),                 mock.patch.object(syncstep.predump, "PreDumpStore"),                 mock.patch.object(syncstep, "run", side_effect=run):
            self.assertEqual(syncstep.main(["stato"]), 0)
        self.assertIs(seen["env"].acquire, instance.acquire)
        self.assertIs(seen["env"].release, instance.release)


class BlockedDetailTest(unittest.TestCase):
    """The JSON of `pair.blocked_detail`: the command line uses `appsync.encode_detail`
    / `appsync.decode_detail` (no copy of its own)."""

    def test_exact_json_of_reload_differs_and_write_failed(self):
        self.assertEqual(appsync.encode_detail((4,), 12), '{"data": [4], "version": 12}')
        self.assertEqual(appsync.encode_detail((SLAVE_SLOT,)), '{"data": [8], "version": null}')
        self.assertEqual(appsync.decode_detail('{"data": [4], "version": 12}'), ((4,), 12))
        self.assertEqual(appsync.decode_detail('{"data": [8], "version": null}'), ((8,), None))

    def test_a_detail_of_another_shape_is_the_data_itself(self):
        for detail, want in (("", ((), None)), ("non json", (("non json",), None)),
                             ('{"data": 3}', (('{"data": 3}',), None)),
                             ('{"data": [1], "version": true}',
                              (('{"data": [1], "version": true}',), None))):
            with self.subTest(detail=detail):
                self.assertEqual(appsync.decode_detail(detail), want)

    def test_no_local_copy_of_the_format(self):
        self.assertFalse(hasattr(syncstep, "blocked_detail"))
        self.assertFalse(hasattr(syncstep, "blocked_data"))


class StatoTest(SyncStepCase):
    def test_stato_prints_move_and_step_and_writes_nothing(self):
        master, slave = master_go()
        p = self.set_pair()
        self.env(master, "master", slave)
        self.assertEqual(self.run_cmd(["stato"]), 0)
        names = synctext.Names("A", "B", {t: c.name for t, c in blockmap.clubs(master).items()})
        move = giro.next_move(master, slave, A, B, None)
        step = steps.master_step(master, slave, A, B)
        n = len(verify.diff_ranges(master, step.block))
        nbytes = sum(hi - lo for lo, hi in verify.diff_ranges(master, step.block))
        self.assert_said(syncstep.IN_GAME % ("master", "A", "01/08/2026"))
        self.assert_said(syncstep.PHOTO_LINE % ("slave", "B", "25/08/2026"))
        self.assert_said(syncstep.MOVE_LINE % (move.world, synctext.reason(move, names)))
        self.assert_said(syncstep.STEP_LINE % ("master", "return_b", n, nbytes))
        for f in step.verdict.findings:
            self.assert_said(syncstep.FINDING_LINE % ("nota", f.code, synctext.finding(f, names) or "-"))
        self.assertEqual(self.game.writes, [])
        self.assertEqual((self.predumps.saved, self.backups.created), ([], []))
        self.assertEqual(self.pair_now(), p)
        self.assertFalse(os.path.exists(os.path.join(self.root, "sync")))

    def test_stato_on_a_deadline_day_the_slave_lives_alone(self):
        # F-2 (stage 19, D4): no `sync_error` beside the advice to advance the slave
        master, slave = ts.dated(D(2027, 2, 4), D(2027, 1, 31))
        ts.with_b_players(master, slave)
        master, slave = bytes(master), bytes(slave)
        self.set_pair()
        self.env(slave, "slave", master)
        self.assertEqual(self.run_cmd(["stato"]), 0)
        names = synctext.Names("A", "B", {t: c.name for t, c in blockmap.clubs(slave).items()})
        move = giro.next_move(master, slave, A, B, None)
        note = gate.Finding("slave_lives_day", gate.NOTE, (D(2027, 1, 31),))
        self.assertEqual(self.out[-3:], [syncstep.MOVE_LINE % ("slave", synctext.reason(move, names)),
                                         syncstep.STEP_NOTHING % ("slave", "none"),
                                         syncstep.FINDING_LINE % ("nota", "slave_lives_day",
                                                                  synctext.finding(note, names))])
        self.assertEqual(self.game.writes, [])

    def test_stato_prints_no_turn_when_the_step_stops(self):
        # F-4 (D6): as the window, a step's stop takes the place of the turn's advice
        master, slave, _base = aimoves_t.ai_world(D(2026, 8, 27), D(2026, 8, 25))
        master, slave = bytes(master), bytes(slave)
        self.set_pair()                                        # no base: the AI's moves stop
        self.env(master, "master", slave)
        self.assertEqual(self.run_cmd(["stato"]), 0)
        self.assertFalse(giro.next_move(master, slave, A, B, None).blocked)
        step = steps.master_step(master, slave, A, B)
        self.assertEqual(step.verdict.kind, gate.STOP)
        self.assertFalse([line for line in self.out if line.startswith("Turno:")])
        names = synctext.Names("A", "B", {t: c.name for t, c in blockmap.clubs(master).items()})
        self.assertEqual(self.out[-2:], [syncstep.STEP_NOTHING % ("master", "none"),
                                         syncstep.FINDING_LINE % ("stop", "ai_move_no_base",
                                                                  synctext.finding(step.verdict.findings[0],
                                                                                   names))])

    def test_stato_keeps_the_turn_where_the_window_keeps_it(self):
        # the slave's stale digest (ruling F1) is no stop for the window: the turn stays
        master, slave = slave_go()
        self.set_pair()
        self.env(slave, "slave", master)
        self.assertEqual(self.run_cmd(["stato"]), 0)
        move = giro.next_move(master, slave, A, B, None)
        self.assertEqual(move.world, "slave")
        self.assertEqual([f.code for f in steps.slave_step(master, slave, A, B, None).verdict.findings],
                         ["b_not_returned"])
        names = synctext.Names("A", "B", {t: c.name for t, c in blockmap.clubs(slave).items()})
        self.assert_said(syncstep.MOVE_LINE % ("slave", synctext.reason(move, names)))

    def test_stato_hides_the_stale_digest_stop_only_on_the_slaves_turn(self):
        # F-8 (D15, mutant MB5): the stop is left out only where the window hides the slave's step
        # (the slave loaded and its turn); on the master's turn the slave's step still prints it
        master, slave = slave_go()
        self.set_pair()
        real = giro.next_move(master, slave, A, B, None)
        stop = gate.Finding("b_not_returned", gate.STOP)
        names = synctext.Names("A", "B", {t: c.name for t, c in blockmap.clubs(slave).items()})
        line = syncstep.FINDING_LINE % ("stop", "b_not_returned", synctext.finding(stop, names))
        for world, said in (("slave", False), ("master", True)):
            with self.subTest(world=world):
                self.out.clear()
                self.env(slave, "slave", master)
                with mock.patch.object(giro, "next_move", return_value=dataclasses.replace(real, world=world)):
                    self.assertEqual(self.run_cmd(["stato"]), 0)
                self.assertEqual(line in self.out, said)
                self.assertEqual(self.out[-1 - said], syncstep.STEP_NOTHING % ("slave", "loop_slave"))

    def test_stato_keeps_the_notes_beside_the_hidden_stale_stop(self):
        # F-9 (review of F-8, m-3, mutant K5): only the `b_not_returned` stop is left out on the
        # slave's turn; a note of the same step is still printed, after the step line
        master, slave = slave_go()
        self.set_pair()
        real = giro.next_move(master, slave, A, B, None)
        note = gate.Finding("jump_losses", gate.NOTE, (3,))
        stop = gate.Finding("b_not_returned", gate.STOP)
        step = steps.Step("loop_slave", None, gate.verdict([note, stop]))
        names = synctext.Names("A", "B", {t: c.name for t, c in blockmap.clubs(slave).items()})
        note_line = syncstep.FINDING_LINE % ("nota", "jump_losses", synctext.finding(note, names))
        stop_line = syncstep.FINDING_LINE % ("stop", "b_not_returned", synctext.finding(stop, names))
        self.assertTrue(synctext.finding(note, names))
        self.env(slave, "slave", master)
        with mock.patch.object(giro, "next_move", return_value=dataclasses.replace(real, world="slave")), \
                mock.patch.object(syncstep, "_step", return_value=step):
            self.assertEqual(self.run_cmd(["stato"]), 0)
        self.assertEqual(self.out[-2:], [syncstep.STEP_NOTHING % ("slave", "loop_slave"), note_line])
        self.assertNotIn(stop_line, self.out)

    def test_stato_names_the_jump_before_b_match(self):
        # F-4 (D6): "prima la slave" with a jump due in the slave says the passage comes first
        master, slave = slave_jump()
        self.set_pair()
        self.env(slave, "slave", master)
        self.assertEqual(self.run_cmd(["stato"]), 0)
        move = giro.next_move(master, slave, A, B, None)
        self.assertEqual((move.world, move.reason), ("slave", "b_match_first"))
        names = synctext.Names("A", "B", {t: c.name for t, c in blockmap.clubs(slave).items()})
        text = synctext.reason(move, names, (D(2026, 8, 10), D(2026, 8, 13)))
        self.assertIn("prima il passaggio nella slave (salto dal 10/08/2026 al 13/08/2026)", text)
        self.assert_said(syncstep.MOVE_LINE % ("slave", text))

    def test_stato_without_a_loaded_world(self):
        self.set_pair()
        self.env(slave_go()[1], "slave", statuses=[monitor.Status(monitor.NO_ML)])
        self.assertEqual(self.run_cmd(["stato"]), 1)
        self.assertEqual(self.out, [syncstep.NO_WORLD % monitor.NO_ML])


class EseguiTest(SyncStepCase):
    def slave_env(self, pair_pair=None, **kw):
        master, slave = pair_pair or slave_go()
        self.master, self.slave = master, slave
        self.set_pair(b_digest=overlay.club_digest(slave, B))
        self.expected = bytes(transplant.loop_slave(master, slave, A, B).block)
        return self.env(slave, "slave", master, **kw)

    def test_a_write_with_no_new_copy_records_the_newest_copy(self):
        # ruling R10: the save files already had their copy (n. 7): the pending's version
        self.slave_env()
        self.backups.none = True
        self.backups.list = lambda: [types.SimpleNamespace(number=n) for n in (7, 6)]
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 0)
        self.assertEqual(self.pair_now().pending.version, 7)

    def test_esegui_stop_exits_1_without_a_write(self):
        master, slave = slave_go()
        self.set_pair()                                       # no digest: b_not_returned
        self.env(slave, "slave", master)
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        stop = gate.Finding("b_not_returned", gate.STOP)
        self.assert_said(syncstep.FINDING_LINE % ("stop", stop.code, synctext.finding(stop, NAMES)))
        self.assert_no_write()
        self.assertEqual(self.prompts, [])
        self.assertIsNone(self.pair_now().pending)

    def test_esegui_needs_the_word_sincronizza(self):
        for answer in ("", "sincronizz", "ripristina", "sì", EOFError(), KeyboardInterrupt()):
            with self.subTest(answer=answer):
                self.log.clear()
                self.out.clear()
                self.slave_env()
                self.assertEqual(self.run_cmd(["esegui"], [answer]), 1)
                self.assertEqual(self.prompts[-1], syncstep.PROMPT)
                self.assert_said(restoredump.CANCELLED)
                self.assert_no_write()
        self.log.clear()
        self.slave_env()
        self.assertEqual(self.run_cmd(["esegui"], [" sincronizza "]), 0)
        self.assertEqual(len(self.game.writes), 1)
        self.assertEqual(self.game.memory[BASE], self.expected)

    def test_esegui_ask_needs_si(self):
        for answers, flags in ((["no"], ["--si"]), (["si"], ["--si"]), ([""], ["--si"]), ([], ["--si"]),
                               (["sì", "no"], [])):
            with self.subTest(answers=answers, flags=flags):
                self.log.clear()
                self.out.clear()
                self.slave_env(slave_jump())
                self.assertEqual(self.run_cmd(["esegui", *flags], answers), 1)
                self.assert_said(restoredump.CANCELLED)
                self.assert_no_write()
        self.log.clear()
        self.out.clear()
        self.prompts.clear()
        self.slave_env(slave_jump())
        step = steps.slave_step(self.master, self.slave, A, B, overlay.club_digest(self.slave, B))
        asks = [f for f in step.verdict.findings if f.kind == gate.ASK]
        self.assertEqual([f.code for f in asks], ["jump"])
        self.assertEqual(self.run_cmd(["esegui", "--si"], ["sì"]), 0)
        self.assert_said(synctext.question(asks, synctext.Names("A", "B", {A: "A", B: "B"})))
        self.assertEqual(self.prompts, [syncstep.ASK_PROMPT])  # --si: no word, the ask stays
        self.assertEqual(len(self.game.writes), 1)

    def test_esegui_stores_pending_and_written_block(self):
        self.slave_env()
        seen = []

        def out(line):
            self.out.append(line)
            if line == synctext.safety_done(DUMP, VERSION):  # stored before the success lines
                seen.append((self.pair_now().pending, self.written.load(sha(self.expected))))
        self.assertEqual(self.run_cmd(["esegui", "--si"], out=out), 0)
        want = pair.Pending("slave", "loop_slave", sha(self.expected), DUMP, VERSION,
                            overlay.club_digest(self.expected, B),   # ruling F1
                            slot_sha256=sha(self.slot_bytes["slave"]))   # M1
        self.assertEqual(seen, [(want, self.expected)])
        self.assertEqual(self.out[-2:], [synctext.safety_done(DUMP, VERSION), syncstep.SAVE_NOW % SLAVE_SLOT])
        self.assertIn("Ora salva nello slot 8, torna al menu principale, ricarica lo slot, poi: "
                      "python -m dualml.syncstep verifica", self.out)
        self.assertEqual(self.game.memory[BASE], self.expected)
        self.assertEqual(self.predumps.saved[0][:3], ("slave", B, "B"))
        # the monitor is polled before the step and again right before the write
        self.assertEqual(self.log[:3], ["poll", "loaded", "poll"])
        self.assertEqual(self.log.count("poll"), 2)
        self.assertEqual(self.log[3:], ["loaded", "menu", "predump save", "backup create",
                                        "loaded", "menu", "write_ranges", "read_block"])

    def test_esegui_master_return_carries_the_digest_in_the_pending(self):
        master, slave = ts.dated(D(2026, 8, 25), D(2026, 8, 25))
        ts.with_b_players(master, slave)
        slave[layout.player_off(6) + ts.CONTRACT_END_REL] = 9      # renewed in the slave
        master, slave = bytes(master), bytes(slave)
        self.set_pair()
        self.env(master, "master", slave)
        step = steps.master_step(master, slave, A, B)
        self.assertIsNotNone(step.b_digest)
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 0)
        self.assertEqual(self.pair_now().pending,
                         pair.Pending("master", "return_b", sha(step.block), DUMP, VERSION, step.b_digest,
                                      slot_sha256=sha(self.slot_bytes["master"])))
        self.assert_said(syncstep.SAVE_NOW % MASTER_SLOT)

    def test_esegui_nothing_to_write_stores_the_digest(self):
        master, slave = slave_go()
        self.set_pair()
        self.env(master, "master", slave)
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 0)
        self.assert_said(syncstep.NOTHING)
        self.assert_no_write()
        self.assertEqual(self.pair_now().b_digest, overlay.club_digest(slave, B))
        self.assertIsNone(self.pair_now().pending)

    def test_young_lock_refuses(self):
        for content in (repr(NOW - 299), repr(NOW + 5)):
            with open(self.lock, "w", encoding="utf-8") as f:
                f.write(content)
            for argv in (["esegui", "--si"], ["verifica"], ["fotografa"]):
                with self.subTest(content=content, argv=argv):
                    self.log.clear()
                    self.out.clear()
                    self.slave_env()
                    before = self.pair_now()
                    self.assertEqual(self.run_cmd(argv), 1)
                    self.assertEqual(self.out, [restoredump.AUTO_RUNNING])
                    self.assertEqual(self.log, [])
                    self.assertEqual(self.pair_now(), before)
        with open(self.lock, "w", encoding="utf-8") as f:
            f.write(repr(NOW - 301))                           # a leftover
        self.log.clear()
        self.slave_env()
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 0)

    def test_young_lock_at_the_write_refuses(self):
        self.slave_env()

        def ask(prompt):
            with open(self.lock, "w", encoding="utf-8") as f:   # a run started while asking
                f.write(repr(NOW))
            return "sincronizza"
        self.assertEqual(syncstep.run(["esegui"], env=self.e, out=self.out.append, ask=ask,
                                      clock=lambda: NOW), 1)
        self.assertEqual(self.out[-1], restoredump.AUTO_RUNNING)
        self.assert_no_write()

    # Review Focus 3: the photograph of the other world

    def test_missing_photograph_refuses(self):
        master, slave = slave_go()
        self.set_pair(b_digest=overlay.club_digest(slave, B))
        self.env(slave, "slave")                                # no photograph of the master
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertEqual(self.out[-1], synctext.blocked("no_snapshot", NAMES, ("A", MASTER_SLOT)))
        self.assert_no_write()

    def test_photograph_of_an_older_save_refuses(self):
        self.slave_env()
        self.write_slot("master", b"salvato di nuovo senza DualML")
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertEqual(self.out[-1], synctext.blocked("no_snapshot", NAMES, ("A", MASTER_SLOT)))
        self.assert_no_write()
        os.remove(self.slot_path("master"))                     # slot file gone: same
        self.out.clear()
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertEqual(self.out[-1], synctext.blocked("no_snapshot", NAMES, ("A", MASTER_SLOT)))

    def test_blocked_pair_refuses(self):
        cases = {"reload_differs": appsync.encode_detail((4,), 9),
                 "write_failed": appsync.encode_detail((SLAVE_SLOT,)),
                 "birth_differs": "", "qualcosa": "non json"}
        for code, detail in cases.items():
            with self.subTest(code=code):
                self.log.clear()
                self.out.clear()
                master, slave = slave_go()
                self.set_pair(blocked=code, blocked_detail=detail)
                self.env(slave, "slave", master)
                self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
                self.assertEqual(len(self.out), 1)
                self.assert_no_write()
        self.assertEqual(self.out, [synctext.blocked("qualcosa", NAMES)])
        self.set_pair(blocked="reload_differs", blocked_detail=appsync.encode_detail((4,), 9))
        self.out.clear()
        self.run_cmd(["esegui", "--si"])
        self.assertEqual(self.out, [synctext.blocked("reload_differs", NAMES, (4,), version=9)])

    def test_pending_refuses_a_second_write(self):
        self.slave_env()
        p = self.set_pair(pending=pair.Pending("slave", "loop_slave", "x", 3, None, None))
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertEqual(self.out, [syncstep.PENDING_FIRST % "slave"])
        self.assert_no_write()
        self.assertEqual(self.pair_now(), p)

    def test_pair_not_born_refuses(self):
        master, slave = slave_go()
        pair.save(pair.Pair(a=A, b=B, binding=pair.binding_of(self.cfg)), self.pair_path)   # F-6: as written now
        self.env(slave, "slave", master)
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertEqual(self.out, [syncstep.NOT_BORN])
        self.assert_no_write()

    # Review Focus 1 and 5, and the carries of Task 2

    def test_exception_of_the_game_writes_nothing(self):
        for what, at in (("loaded", 1), ("loaded", 2), ("loaded", 3), ("menu", 1), ("menu", 2)):
            with self.subTest(what=what, at=at):
                self.log.clear()
                self.out.clear()
                master, slave = slave_go()
                game = RaisingGame(self.log, slave, what, at)
                self.slave_env(game=game)
                self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
                self.assertEqual(self.out[-1], syncstep.READ_FAILED % "lettura fallita")
                self.assertEqual(game.writes, [])
                self.assertIsNone(self.pair_now().pending)

    def test_world_gone_before_the_write_refuses(self):
        for second in (monitor.Status(monitor.NO_ML), monitor.Status(monitor.BAD_LAYOUT),
                       loaded("master"), loaded("sconosciuto")):
            with self.subTest(second=second):
                self.log.clear()
                self.out.clear()
                self.slave_env(statuses=[loaded("slave"), second])
                self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
                self.assertIn(self.out[-1], (syncstep.NO_WORLD % second.state,
                                             syncstep.NO_WORLD % syncstep.UNREGISTERED,
                                             synctext.write_refusal("changed")))
                self.assert_no_write()

    def test_write_refusal_is_told_and_leaves_the_pair(self):
        self.slave_env(menus=[menustate.MenuState(False, None, None)])
        before = self.pair_now()
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertEqual(self.out[-1], synctext.write_refusal("menu"))
        self.assertEqual(self.pair_now(), before)
        self.assertEqual(self.game.writes, [])

    def want_pending(self):
        return pair.Pending("slave", "loop_slave", sha(self.expected), DUMP, VERSION,
                            overlay.club_digest(self.expected, B),   # ruling F1
                            slot_sha256=sha(self.slot_bytes["slave"]))   # M1

    def test_write_failed_blocks_the_pair(self):
        for kw in ({"write_ok": False}, {"write_exc": OSError("parziale")}):
            with self.subTest(**kw):
                self.log.clear()
                self.out.clear()
                self.slave_env(**kw)
                self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
                self.assertEqual(self.out[-1], synctext.write_refusal("write_failed", slot=SLAVE_SLOT))
                p = self.pair_now()
                # ruling F3: the pending recorded before the write stays
                self.assertEqual((p.blocked, p.pending), ("write_failed", self.want_pending()))
                self.assertEqual(p.blocked_detail, '{"data": [8], "version": null}')
                self.assertEqual(self.written.load(sha(self.expected)), self.expected)
                self.assertEqual(len(self.game.writes), 1)              # no second attempt

    def test_the_write_is_recorded_before_the_first_byte(self):
        self.slave_env()
        seen = []
        real = self.game.write_ranges

        def write_ranges(base, data, ranges):
            seen.append((self.pair_now().pending, self.written.load(sha(self.expected))))
            return real(base, data, ranges)
        self.game.write_ranges = write_ranges
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 0)
        self.assertEqual(seen, [(self.want_pending(), self.expected)])

    def test_a_verified_loop_stores_the_digest_of_the_live_slave(self):
        # ruling F1: after the loop the master holds club B as the slave now has it
        self.slave_env(predumps=predump.PreDumpStore(os.path.join(self.root, "predump")))
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 0)
        live = ts.noisy(self.expected, [layout.POINTER[0] + 2,
                                        layout.player_off(5) + layout.PLAYER_FLAGS_REL])
        self.save_in_game("slave")
        self.env(live, "slave", predumps=self.predumps)
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assertEqual(self.pair_now().b_digest, overlay.club_digest(live, B))
        self.assertIsNone(self.pair_now().pending)

    def test_dying_inside_the_write_leaves_the_pending_on_disk(self):
        self.slave_env()
        real = self.game.write_ranges

        def write_then_die(base, data, ranges):
            real(base, data, ranges)
            raise Died()
        self.game.write_ranges = write_then_die
        with self.assertRaises(Died):
            self.run_cmd(["esegui", "--si"])
        self.assertEqual(self.pair_now().pending, self.want_pending())
        self.assertEqual(self.written.load(sha(self.expected)), self.expected)

    # -- M1: verified only after the world was saved ---------------------------------------
    def test_pending_records_the_slot_sha(self):
        # the sha256 of the slot file when the write is recorded, before the first byte
        self.slave_env()
        seen = []
        real = self.game.write_ranges

        def write_ranges(base, data, ranges):
            seen.append(self.pair_now().pending.slot_sha256)
            return real(base, data, ranges)
        self.game.write_ranges = write_ranges
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 0)
        self.assertEqual(seen, [sha(self.slot_bytes["slave"])])
        # a slot file that cannot be read: not known
        self.out.clear()
        self.slave_env()
        os.remove(self.slot_path("slave"))
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 0)
        self.assertIsNone(self.pair_now().pending.slot_sha256)

    def test_resume_after_kill_without_save_says_lost(self):
        # a write whose ranges lie only in sec 6 bytes; the command killed after it;
        # the user reloads without saving: never "verified"
        self.slave_env(predumps=predump.PreDumpStore(os.path.join(self.root, "predump")))
        only = ts.noisy(self.slave, [layout.player_off(7) + layout.PLAYER_FLAGS_REL])
        step = steps.Step(steps.LOOP_SLAVE, only, gate.verdict([]))
        real = self.game.write_ranges

        def write_then_die(base, data, ranges):
            real(base, data, ranges)
            raise Died()
        self.game.write_ranges = write_then_die
        with mock.patch.object(steps, "slave_step", return_value=step), self.assertRaises(Died):
            self.run_cmd(["esegui", "--si"])
        reloaded = ts.noisy(self.slave, [layout.POINTER[0] + 2])
        self.assertEqual(steps.pending_state(only, self.slave, reloaded), "verified")   # today's
        self.out.clear()
        self.env(reloaded, "slave", predumps=self.predumps)
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertEqual(self.out, [synctext.WRITE_LOST, syncstep.RUN_AGAIN % "esegui"])
        p = self.pair_now()
        self.assertEqual((p.pending, p.blocked, p.base_sha256), (None, "", None))
        self.assertIsNone(self.snaps.load("slave"))

    def test_store_failure_refuses_before_the_write(self):
        # ruling F3: the intent record cannot be stored: nothing is written
        self.slave_env()
        before = self.pair_now()
        with mock.patch.object(self.written, "save", side_effect=OSError("disco pieno")):
            self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertEqual(self.game.writes, [])
        self.assertEqual(self.out[-1], synctext.write_refusal("record", "disco pieno"))
        self.assertEqual(self.pair_now(), before)
        # the pair file cannot be written: the same refusal, the pair as it was
        self.log.clear()
        self.out.clear()
        self.slave_env()
        with mock.patch.object(pair, "save", side_effect=OSError("sola lettura")):
            self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertEqual(self.game.writes, [])
        self.assertEqual(self.out[-1], synctext.write_refusal("record", "sola lettura"))
        self.assertEqual(self.pair_now(), before)


class ProvaTest(SyncStepCase):
    MARKED = True                          # a test pair: --prova-passi-6-7 passes the gate (T2)
    def prova_env(self, digest=True, master_date=D(2026, 8, 25), **kw):
        self.master, self.slave = prova_pair(master_date)
        self.set_pair(b_digest=overlay.club_digest(self.slave, B) if digest else None)
        return self.env(self.slave, "slave", self.master, **kw)

    def test_prova_passi_6_7_lets_kept_results_through_and_says_it_is_a_test(self):
        self.prova_env()
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)   # the product stops
        self.assert_no_write()
        r = transplant.loop_slave(self.master, self.slave, A, B)
        self.assertEqual((r.kept_b_matches, tuple(o.number for o in r.replaced_master_results)),
                         ((loop.B_MATCH,), (loop.B_MATCH,)))
        self.out.clear()
        self.log.clear()
        with mock.patch.object(transplant, "loop_slave", wraps=transplant.loop_slave) as recipe:
            self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-passi-6-7"]), 0)
        for call in recipe.call_args_list:                       # no core flag is passed
            self.assertNotIn("accept_ai_played", call.kwargs)
            self.assertNotIn("allow_deadline_jump", call.kwargs)
        self.assertEqual(self.out[0], syncstep.PROVA % "B")
        # ruling P16: the findings let through are a neutral note naming the matches,
        # not the product texts that say "nessuna scrittura" / "Non salvare"
        for code in ("result_not_returned", "master_played_b"):
            self.assert_said(syncstep.FINDING_LINE % ("nota", code, syncstep.PROVA_KEPT % loop.B_MATCH))
        self.assertIn(str(loop.B_MATCH), syncstep.PROVA_KEPT % loop.B_MATCH)
        self.assertFalse([line for line in self.out
                          if "nessuna scrittura" in line or "Non salvare" in line])
        self.assertFalse(any("outside_overlay" in line for line in self.out))
        self.assertEqual(self.game.memory[BASE], bytes(r.block))   # steps 6-7 written
        self.assertEqual(self.pair_now().pending.written_sha256, sha(bytes(r.block)))

    def test_prova_passi_6_7_lets_results_through_with_the_master_ahead(self):
        # D1: on a jump (master 27/08, slave 25/08) the slave's result the master lacks is
        # `result_not_in_master`; the test flag lets it through like `result_not_returned`
        self.prova_env(master_date=D(2026, 8, 27))
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)   # the product stops
        self.assert_no_write()
        r = transplant.loop_slave(self.master, self.slave, A, B)
        self.out.clear()
        self.log.clear()
        self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-passi-6-7"], ["sì"]), 0)   # the jump ask
        for code in ("result_not_in_master", "master_played_b"):
            self.assert_said(syncstep.FINDING_LINE % ("nota", code, syncstep.PROVA_KEPT % loop.B_MATCH))
        self.assertFalse(any("outside_overlay" in line for line in self.out))
        self.assertEqual(self.game.memory[BASE], bytes(r.block))

    def test_prova_other_stops_still_stop(self):
        # no digest at the same date: b_not_returned before the loop
        self.prova_env(digest=False)
        self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-passi-6-7"]), 1)
        self.assert_no_write()
        # a byte outside the overlay that steps 6-7 do not explain
        self.log.clear()
        self.prova_env()
        with mock.patch.object(verify, "outside_overlay", return_value=[(0x10, 0x12)]):
            self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-passi-6-7"]), 1)
        self.assert_said(syncstep.FINDING_LINE % ("stop", "outside_overlay", synctext.finding(
            gate.Finding("outside_overlay", gate.STOP, (1,)), NAMES)))
        self.assert_no_write()
        # the master's AI played a B match the slave did not play: still a stop
        self.log.clear()
        master, slave = ts.dated(D(2026, 8, 26), D(2026, 8, 20))
        loop.play(master, loop.B_MATCH, 1, 1, entry=0x55)
        self.set_pair(b_digest=overlay.club_digest(bytes(slave), B))
        self.env(bytes(slave), "slave", bytes(master))
        self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-passi-6-7"]), 1)
        self.assert_no_write()

    def test_prova_only_with_the_slave(self):
        master, slave = prova_pair()
        self.set_pair()
        self.env(master, "master", slave)
        self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-passi-6-7"]), 1)
        self.assertEqual(self.out[-1], syncstep.PROVA_SLAVE_ONLY)
        self.assert_no_write()

    def test_prova_step_equals_the_product_step_without_kept_results(self):
        for pair_ in (slave_go(), slave_jump()):
            master, slave = pair_
            digest = overlay.club_digest(slave, B)
            self.assertEqual(syncstep.prova_slave_step(master, slave, A, B, digest),
                             steps.slave_step(master, slave, A, B, digest))


class Stage21Test(SyncStepCase):
    """F-7 and R90 (1) on stage 21's pair J (AS Roma master, Cagliari Calcio slave; spike dumps
    read in place, skipped without them): at 03/01/2027 `stato` and `esegui` say there is
    nothing to write (D7); on the jump of 01/02 the clash's ask is put before the write, and
    a no writes nothing (D11)."""

    def setUp(self):
        super().setUp()
        self.cfg = dataclasses.replace(self.cfg, master=config.World(MASTER_SLOT, ts.RA, "AS Roma"),
                                       slave=config.World(SLAVE_SLOT, ts.RB, "Cagliari Calcio"))

    def real_pair(self, b_digest):
        p = pair.Pair(a=ts.RA, b=ts.RB, born=True, born_on=D(2026, 12, 1), b_digest=b_digest,
                      binding=pair.binding_of(self.cfg))
        pair.save(p, self.pair_path)
        return p

    def names(self, *blocks):
        clubs = {}
        for block in blocks:
            clubs.update({t: c.name for t, c in blockmap.clubs(block).items()})
        return synctext.Names("AS Roma", "Cagliari Calcio", clubs)

    def test_stato_and_esegui_at_03_01_write_nothing(self):
        master, reload = ts.stage21("0003_20270103_s", "p1_s_0103_reload")
        p = self.real_pair(overlay.club_digest(reload, ts.RB))
        self.env(reload, "slave", master)
        self.assertEqual(self.run_cmd(["stato"]), 0)
        move = giro.next_move(master, reload, ts.RA, ts.RB, p.b_digest)
        self.assertEqual(self.out[-2:], [
            syncstep.MOVE_LINE % ("slave", "Cagliari Calcio gioca il 03/01/2027: prima la slave."),
            syncstep.STEP_NOTHING % ("slave", "loop_slave")])
        self.assertEqual(synctext.reason(move, self.names(reload, master)),
                         "Cagliari Calcio gioca il 03/01/2027: prima la slave.")
        self.out.clear()
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 0)
        self.assertEqual(self.out, [syncstep.STEP_NOTHING % ("slave", "loop_slave"), syncstep.NOTHING])
        self.assert_no_write()
        self.assertEqual(self.pair_now(), p)
        # acceptance check 10's step (`--prova-passi-6-7`) is the product's here: nothing either
        self.assertEqual(syncstep.prova_slave_step(master, reload, ts.RA, ts.RB, p.b_digest),
                         steps.Step("loop_slave", None, gate.verdict([])))

    def test_stato_after_the_jump_prints_no_stop_under_the_turn(self):
        # F-8 (stage 21, D15): on 04/02 after the jump the slave's step stops only on the stale
        # digest (ruling F1): the turn says to play the slave, as the window does, and no stop
        # line follows it (the window hides that step)
        master, reload = ts.stage21("m14_2027-02-04", "J_s_0204_jump_reload")
        p = self.real_pair("0" * 64)
        step = steps.slave_step(master, reload, ts.RA, ts.RB, p.b_digest)
        self.assertEqual(step, steps.Step("loop_slave", None, gate.verdict(
            [gate.Finding("b_not_returned", gate.STOP)])))
        self.env(reload, "slave", master)
        self.assertEqual(self.run_cmd(["stato"]), 0)
        self.assertEqual(self.out[-2:], [
            syncstep.MOVE_LINE % ("slave", "Cagliari Calcio gioca il 04/02/2027: prima la slave."),
            syncstep.STEP_NOTHING % ("slave", "loop_slave")])
        self.assertFalse([line for line in self.out if "stop" in line or "b_not_returned" in line])

    def test_esegui_asks_before_the_jump_across_the_clash(self):
        master, slave = ts.stage21("m14_2027-02-04", "J_s_0201_jump_pre")
        p = self.real_pair("0" * 64)                       # the digest of 31/01, stale
        step = steps.slave_step(master, slave, ts.RA, ts.RB, p.b_digest)
        asks = [f for f in step.verdict.findings if f.kind == gate.ASK]
        self.assertEqual([f.code for f in asks], ["jump", "clash_kept_b"])
        names = self.names(slave, master)
        clash = gate.Finding("clash_kept_b", gate.ASK, (D(2027, 2, 1), ts.CLASH))
        for answers in (["no"], [""], []):
            with self.subTest(answers=answers):
                self.out.clear()
                self.prompts.clear()
                self.env(slave, "slave", master)
                self.assertEqual(self.run_cmd(["esegui", "--si"], answers), 1)
                self.assert_said(syncstep.FINDING_LINE % ("domanda", "clash_kept_b", synctext.finding(clash, names)))
                self.assert_said(synctext.question(asks, names))
                self.assertTrue([line for line in self.out if line.endswith(
                    " Lo scontro diretto del 01/02/2027 è nella master: con la versione della slave "
                    "dei giocatori di Cagliari Calcio, le loro presenze di quella partita non "
                    "arrivano nella slave. Se rispondi no non cambia nulla e la stessa domanda torna "
                    "al prossimo passaggio: l'unica altra strada è riportare la master a una copia "
                    "di sicurezza di prima dello scontro. Passo lo stesso?")])     # F-8 (M-1)
                self.assertEqual(self.prompts, [syncstep.ASK_PROMPT])
                self.assert_said(restoredump.CANCELLED)
                self.assert_no_write()
                self.assertEqual(self.pair_now(), p)


class TabelleTest(SyncStepCase):
    """Acceptance check T-1: `esegui`, `tabelle --prova-tabelle`, save, reload, `verifica`."""
    MARKED = True                          # a test pair: --prova-tabelle passes the gate (T2)

    def tabelle_env(self, region_sha=None):
        """The slave's transplant written by `esegui` (its pending on disk, the
        written block live); the live region and the master's region photograph
        of `tables_pair`."""
        self.master_region, self.live_region, self.out_region = tables_pair()
        self.master, self.slave = slave_go()
        self.set_pair(b_digest=overlay.club_digest(self.slave, B))
        game = RegionGame(self.log, self.slave, self.live_region)
        self.env(self.slave, "slave", self.master, game=game,
                 predumps=predump.PreDumpStore(os.path.join(self.root, "predump")))
        self.snaps.save_region("master", self.master_region, blockmap.current_date(self.master),
                               region_sha or sha(self.slot_bytes["master"]))
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 0)
        self.written_block = game.memory[BASE]
        game.loads = [(BASE, self.written_block)]          # the transplant in the game, not reloaded
        self.block_pending = self.pair_now().pending
        self.log.clear()
        self.out.clear()
        self.backups.created.clear()
        return game

    def test_tabelle_refused_while_switched_off(self):
        game = self.tabelle_env()
        for argv in (["tabelle"], ["tabelle", "--si"]):
            with self.subTest(argv=argv), mock.patch.object(syncstep.proven, "TABLE_COPY", False):
                self.out.clear()
                self.assertEqual(self.run_cmd(argv), 1)
                self.assertEqual(self.out, [synctext.NOT_PROVEN])
        self.assertEqual(self.log, [])                     # nothing read from the game
        self.assertEqual(game.region_writes, [])
        self.assertEqual(self.pair_now().pending, self.block_pending)
        # the flag belongs to `tabelle` only
        self.assertEqual(self.run_cmd(["esegui", "--prova-tabelle"]), 2)

    def test_tabelle_prova_writes_and_asks_for_the_reload(self):
        game = self.tabelle_env()
        self.assertEqual(self.run_cmd(["tabelle", "--prova-tabelle"], answers=["sincronizza"]), 0)
        self.assertEqual(self.out[0], syncstep.PROVA_TABELLE)
        self.assert_said(syncstep.TABLES_LINE % (3, 2))
        self.assertEqual(self.prompts, [syncstep.PROMPT])
        names = synctext.Names("A", "B")
        self.assertEqual(self.out[-3:], [
            synctext.finding(gate.Finding("tables_copied", gate.NOTE, (3,)), names),
            synctext.finding(gate.Finding("tables_not_copied", gate.NOTE, (2,)), names),
            syncstep.SAVE_NOW % SLAVE_SLOT])
        self.assertEqual(game.memory[REGION_BASE], self.out_region)
        self.assertEqual(self.backups.created, [syncwrite.BACKUP_REASON])
        p = self.pair_now()
        self.assertEqual(p.pending, dataclasses.replace(self.block_pending,
                                                        region_sha256=sha(self.out_region),
                                                        region_blocks=(3, 5, 7)))
        root = os.path.join(self.root, "sync")
        self.assertEqual(pair.WrittenStore(root, "tabelle.bin.z", size=layout.REGION_SIZE)
                         .load(sha(self.out_region)), self.out_region)
        self.assertEqual(pair.WrittenStore(root, "tabelle_prima.bin.z", size=layout.REGION_SIZE)
                         .load(sha(self.live_region)), self.live_region)
        # once is enough: a second copy over the one written is refused
        self.out.clear()
        self.assertEqual(self.run_cmd(["tabelle", "--si", "--prova-tabelle"]), 1)
        self.assertEqual(len(game.region_writes), 1)
        # saved and reloaded: `verifica` checks the block and the copied blocks
        self.save_in_game("slave")
        game.loads = [(BASE, ts.noisy(self.written_block, [layout.POINTER[0] + 2]))]
        self.region = (REGION_BASE, self.out_region)
        self.out.clear()
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assert_said(synctext.VERIFIED)
        self.assertIsNone(self.pair_now().pending)
        self.assertEqual(self.snaps.load_region("slave")[0], self.out_region)

    def test_tabelle_refusals(self):
        # Review Focus 2: no region byte written, a message, the pair as it was
        game = self.tabelle_env()
        game.regions = [None]
        self.assertEqual(self.run_cmd(["tabelle", "--si", "--prova-tabelle"]), 1)
        self.assertEqual(self.out[-1], synctext.TABLES_NO_REGION)         # ruling R22
        # ruling R24 (a): after a refusal, what to do with the transplant written
        changed = [synctext.write_refusal("changed"), synctext.TABLES_SKIPPED]
        # ruling R21: moved with the same bytes before the gate's first reading
        game.regions = [(REGION_BASE, self.live_region)] * 2 + [(REGION_BASE + 0x10000, self.live_region)]
        self.assertEqual(self.run_cmd(["tabelle", "--si", "--prova-tabelle"]), 1)
        self.assertEqual(self.out[-2:], changed)
        # moved between the gate's two readings (the copy's read, the check after the word,
        # then the gate's)
        game.regions = [(REGION_BASE, self.live_region)] * 3 + [(REGION_BASE + 0x10000, self.live_region)]
        self.assertEqual(self.run_cmd(["tabelle", "--si", "--prova-tabelle"]), 1)
        self.assertEqual(self.out[-2:], changed)
        game.regions = None
        self.backups.created.clear()
        # reloaded while the command waited for the word: the region moved

        def reload_meanwhile(prompt):
            game.regions = [(REGION_BASE + 0x10000, self.live_region)]
            return syncstep.CONFIRM_WORD
        self.assertEqual(syncstep.run(["tabelle", "--prova-tabelle"], env=self.e, out=self.out.append,
                                      ask=reload_meanwhile, clock=lambda: NOW), 1)
        self.assertEqual(self.out[-2:], changed)
        self.assertEqual(self.backups.created, [])           # refused before the gate
        game.regions = None
        # the word not given
        self.assertEqual(self.run_cmd(["tabelle", "--prova-tabelle"], answers=["no"]), 1)
        self.assertEqual(self.out[-2:], [restoredump.CANCELLED, synctext.TABLES_SKIPPED])
        # the master's region photograph of another save
        self.snaps.save_region("master", self.master_region, D(2026, 8, 25), "0" * 64)
        self.assertEqual(self.run_cmd(["tabelle", "--si", "--prova-tabelle"]), 1)
        self.assertEqual(self.out[-2:], [synctext.finding(gate.Finding("tables_no_photo", gate.NOTE),
                                                          NAMES), synctext.TABLES_SKIPPED])
        self.snaps.save_region("master", self.master_region, D(2026, 8, 25),
                               sha(self.slot_bytes["master"]))
        # the transplant saved and reloaded already
        game.loads = [(BASE, ts.noisy(self.written_block, [layout.POINTER[0] + 2]))]
        self.assertEqual(self.run_cmd(["tabelle", "--si", "--prova-tabelle"]), 1)
        self.assertEqual(self.out[-1], syncstep.TABLES_NOT_NOW)
        self.assertEqual(game.region_writes, [])
        self.assertEqual(game.memory[REGION_BASE], self.live_region)
        self.assertEqual(self.pair_now().pending, self.block_pending)
        # no transplant pending at all
        self.set_pair(b_digest="x")
        self.assertEqual(self.run_cmd(["tabelle", "--si", "--prova-tabelle"]), 1)
        self.assertEqual(self.out[-1], syncstep.TABLES_NOT_NOW)
        self.assertEqual(game.region_writes, [])

    def test_tabelle_block_reloaded_inside_the_gate_writes_no_region_byte(self):
        # ruling R23: the slave's own save reloaded after the safety copy gives back the
        # same region at the same base, but not the transplant
        game = self.tabelle_env()
        create = self.backups.create

        def reload_meanwhile(reason):
            game.loads = [(BASE, ts.noisy(self.slave, [layout.POINTER[0] + 2]))]
            return create(reason)
        self.backups.create = reload_meanwhile
        self.assertEqual(self.run_cmd(["tabelle", "--si", "--prova-tabelle"]), 1)
        self.assertEqual(self.out[-2:], [synctext.write_refusal("changed"), synctext.TABLES_SKIPPED])
        self.assertEqual(self.backups.created, [syncwrite.BACKUP_REASON])   # inside the gate
        self.assertEqual(game.region_writes, [])
        self.assertNotIn("write_region_ranges", self.log)
        self.assertEqual(game.memory[REGION_BASE], self.live_region)
        self.assertEqual(self.pair_now().pending, self.block_pending)
        # the slave polled and its block read again after the gate's second reading
        self.assertEqual(self.log[-5:], ["backup create", "region", "menu", "poll", "loaded"])

    def test_tabelle_write_failed_blocks_the_pair(self):
        game = self.tabelle_env()
        game.region_ok = False
        self.assertEqual(self.run_cmd(["tabelle", "--si", "--prova-tabelle"]), 1)
        self.assertEqual(self.out[-1], synctext.write_refusal("write_failed", slot=SLAVE_SLOT))
        self.assertNotIn(synctext.TABLES_SKIPPED, self.out)       # blocked: no "salva" here
        self.assertEqual(len(game.region_writes), 1)
        # the pair re-read from disk (the pending with its tables, recorded before the
        # first byte) and blocked
        p = self.pair_now()
        self.assertEqual((p.blocked, p.blocked_detail),
                         ("write_failed", appsync.encode_detail((SLAVE_SLOT,))))
        self.assertEqual(p.pending, dataclasses.replace(self.block_pending,
                                                        region_sha256=sha(self.out_region),
                                                        region_blocks=(3, 5, 7)))

    def test_tabelle_write_failed_never_reads_the_pair_file_again(self):
        # R30: the pair blocked is the one recorded before the first byte, never one made
        # from a read of coppia.json that failed (an empty pair over the real one)
        game = self.tabelle_env()
        game.region_ok = False
        with mock.patch.object(syncstep.pair, "load", return_value=pair.Pair()):
            self.assertEqual(self.run_cmd(["tabelle", "--si", "--prova-tabelle"]), 1)
        p = self.pair_now()
        self.assertEqual((p.born, p.blocked), (True, "write_failed"))
        self.assertEqual(p.pending, dataclasses.replace(self.block_pending,
                                                        region_sha256=sha(self.out_region),
                                                        region_blocks=(3, 5, 7)))

    def test_tabelle_safety_failure_leaves_the_pair(self):
        game = self.tabelle_env()
        before = self.pair_now()
        self.backups.exc = OSError("unità assente")
        self.assertEqual(self.run_cmd(["tabelle", "--si", "--prova-tabelle"]), 1)
        self.assertEqual(self.out[-2:], [synctext.write_refusal("safety", "unità assente"),
                                         synctext.TABLES_SKIPPED])
        self.assertEqual(game.region_writes, [])
        self.assertEqual(game.memory[REGION_BASE], self.live_region)
        self.assertEqual(self.pair_now(), before)

    def test_verifica_checks_the_copied_blocks(self):
        game = self.tabelle_env()
        self.assertEqual(self.run_cmd(["tabelle", "--si", "--prova-tabelle"]), 0)
        pend = self.pair_now().pending
        self.save_in_game("slave")
        game.loads = [(BASE, ts.noisy(self.written_block, [layout.POINTER[0] + 2]))]
        changed = bytearray(self.out_region)
        changed[layout.table_block_off(7) + 0x30] ^= 0x01
        self.region = (REGION_BASE, bytes(changed))
        self.out.clear()
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        text = synctext.blocked("tables_differ", NAMES, (), pend.version)
        self.assertEqual(self.out[-1], text)
        p = self.pair_now()
        self.assertEqual((p.blocked, p.pending), ("tables_differ", pend))
        self.assertIsNone(self.snaps.load("slave"))
        # ruling R19: the region not found after the reload blocks; ruling R25: with its
        # own code and text
        self.set_pair(b_digest="x", pending=pend)
        self.region = None
        self.out.clear()
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertEqual(self.out[-1], synctext.blocked("tables_unchecked", NAMES, (), pend.version))
        p = self.pair_now()
        self.assertEqual((p.blocked, p.blocked_detail, p.pending),
                         ("tables_unchecked", appsync.encode_detail((), pend.version), pend))
        self.assertIsNone(self.snaps.load("slave"))

    def test_tabelle_after_the_copy_says_it_is_done(self):
        # M3: the tables already copied over this transplant: save, reload, «verifica»
        game = self.tabelle_env()
        self.assertEqual(self.run_cmd(["tabelle", "--si", "--prova-tabelle"]), 0)
        p = self.pair_now()
        self.out.clear()
        self.log.clear()
        self.backups.created.clear()
        self.assertEqual(self.run_cmd(["tabelle", "--si", "--prova-tabelle"]), 1)
        self.assertEqual(self.out, [synctext.TABLES_ALREADY])
        self.assertEqual((self.log, self.backups.created), ([], []))     # nothing read or copied
        self.assertEqual(len(game.region_writes), 1)
        self.assertEqual(self.pair_now(), p)


class VerificaTest(SyncStepCase):
    def setUp(self):
        super().setUp()
        self.master, self.before = slave_go()
        self.written_block = bytes(transplant.loop_slave(self.master, self.before, A, B).block)
        self.dumps = predump.PreDumpStore(os.path.join(self.root, "predump"))
        number = self.dumps.save("slave", B, "B", self.before, blockmap.current_date(self.before)).number
        self.pending = pair.Pending("slave", "loop_slave", self.written.save(self.written_block),
                                    number, VERSION, "digest-of-the-step")
        self.set_pair(b_digest="old", pending=self.pending)
        self.noise = [layout.POINTER[0] + 2, layout.player_off(5) + layout.PLAYER_FLAGS_REL]

    def verify_env(self, live, **kw):
        return self.env(live, "slave", predumps=self.dumps, **kw)

    def test_verifica_refuses_a_blocked_pair_and_keeps_everything(self):
        # after a failed write the pending stays with the block: a reload that
        # happens to match must not clear either (only a restore does)
        p = self.set_pair(b_digest="old", pending=self.pending, blocked="write_failed",
                          blocked_detail=appsync.encode_detail((SLAVE_SLOT,)))
        self.verify_env(ts.noisy(self.written_block, self.noise))
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertEqual(self.out, [synctext.blocked("write_failed", NAMES, (SLAVE_SLOT,))])
        self.assertEqual(self.pair_now(), p)
        self.assertIsNotNone(self.written.load(self.pending.written_sha256))
        self.assertIsNone(self.snaps.load("slave"))
        self.assertEqual(self.game.writes, [])

    def test_verifica_verified_clears_pending_and_saves_the_photograph(self):
        live = ts.noisy(self.written_block, self.noise)
        self.assertEqual(steps.pending_state(self.written_block, self.before, live), "verified")
        self.verify_env(live)
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assert_said(syncstep.ZERO_DIFF)
        self.assertIn("0 differenze impreviste", syncstep.ZERO_DIFF)
        block, info = self.snaps.load("slave")
        self.assertEqual((block, info.date, info.save_sha256),
                         (live, D(2026, 8, 25), sha(self.slot_bytes["slave"])))
        p = self.pair_now()
        self.assertEqual((p.pending, p.b_digest, p.blocked), (None, "digest-of-the-step", ""))
        self.assertIsNone(self.written.load(self.pending.written_sha256))
        self.assertEqual(self.game.writes, [])

    # -- F-5 (ruling R72): coppia.json held by another program ------------------------------
    def test_verifica_with_the_pair_file_held_says_so_plainly_and_keeps_the_pending(self):
        from tests import test_fileio as fio
        self.verify_env(ts.noisy(self.written_block, self.noise))
        with fio.held("coppia.json"):
            self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertEqual(self.out[-1], synctext.FILE_BUSY.format(name="coppia.json",
                                                                 again=synctext.AGAIN_COMMAND))
        self.assertFalse(any("WinError" in line or "Errno" in line for line in self.out))
        self.assertEqual(self.pair_now().pending, self.pending)            # nothing lost
        self.assertIsNotNone(self.written.load(self.pending.written_sha256))
        self.out.clear()
        self.assertEqual(self.run_cmd(["verifica"]), 0)                    # run again: verified
        self.assertIsNone(self.pair_now().pending)

    def test_verifica_with_the_written_block_unreadable_now_stops_plainly(self):
        # F-5b (R73 (2)): not "missing" -> reload_differs on disk; a plain stop, nothing changed
        from tests import test_fileio as fio
        self.verify_env(ts.noisy(self.written_block, self.noise))
        before = self.pair_now()
        r = fio.Reader(self.written._path(), deny_read=True)
        try:
            with mock.patch.object(fileio.time, "sleep"):
                self.assertEqual(self.run_cmd(["verifica"]), 1)
        finally:
            r.done()
        self.assertEqual(self.out, [synctext.FILE_UNREADABLE.format(
            name=os.path.basename(self.written._path()), again=synctext.AGAIN_COMMAND)])
        self.assertEqual(self.pair_now(), before)

    def test_verifica_with_the_written_block_held_verifies_and_says_so(self):
        # F-5b (R73 (3)): the verified pair is saved; the block left behind is one plain line
        from tests import test_fileio as fio
        self.verify_env(ts.noisy(self.written_block, self.noise))
        r = fio.Reader(self.written._path())
        try:
            with mock.patch.object(fileio.time, "sleep"):
                self.assertEqual(self.run_cmd(["verifica"]), 0)
        finally:
            r.done()
        self.assert_said(synctext.FILE_NOT_REMOVED.format(name=os.path.basename(self.written._path())))
        self.assert_said(synctext.VERIFIED)
        self.assertIsNone(self.pair_now().pending)

    def test_verifica_waits_for_a_reader_of_the_pair_file(self):
        from tests import test_fileio as fio
        self.verify_env(ts.noisy(self.written_block, self.noise))
        r = fio.Reader(self.pair_path, secs=0.5)              # e.g. `syncstep stato` reading it
        try:
            self.assertEqual(self.run_cmd(["verifica"]), 0)
        finally:
            r.done()
        self.assertIsNone(self.pair_now().pending)

    def test_verifica_takes_both_photographs(self):
        live = ts.noisy(self.written_block, self.noise)
        self.verify_env(live)
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        region, info = self.snaps.load_region("slave")
        self.assertEqual((region, info.date, info.save_sha256),
                         (REGION, D(2026, 8, 25), sha(self.slot_bytes["slave"])))
        self.assertNotIn(synctext.REGION_MISSING, self.out)

    def test_missing_region_keeps_the_block_photograph(self):
        live = ts.noisy(self.written_block, self.noise)
        self.verify_env(live)
        self.region = None
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assertEqual(self.out.count(synctext.REGION_MISSING), 1)
        self.assertEqual(self.snaps.load("slave")[0], live)
        self.assertIsNone(self.snaps.load_region("slave"))
        self.assertIsNone(self.pair_now().pending)
        self.assert_said(synctext.VERIFIED)

    def test_verified_slave_transplant_stores_the_base(self):
        self.verify_env(ts.noisy(self.written_block, self.noise))
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        p = self.pair_now()
        self.assertEqual(p.base_sha256, sha(self.written_block))
        self.assertEqual(pair.base_store(self.written).load(p.base_sha256), self.written_block)
        self.assertIsNone(self.written.load(self.pending.written_sha256))   # the base stays
        # the master's step of a later esegui gets that base
        self.out.clear()
        self.env(self.master, "master", self.before)
        none = steps.Step("none", None, gate.verdict([]))
        with mock.patch.object(steps, "master_step", return_value=none) as m_step:
            self.assertEqual(self.run_cmd(["esegui", "--si"]), 0)
        self.assertEqual(m_step.call_args.args, (self.master, self.before, A, B, self.written_block))
        # a verified write of another recipe keeps the pair's base
        self.set_pair(pending=dataclasses.replace(self.pending, recipe="return_b"),
                      base_sha256="77" * 32)
        self.written.save(self.written_block)
        self.verify_env(ts.noisy(self.written_block, self.noise))
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assertEqual(self.pair_now().base_sha256, "77" * 32)

    # -- ruling R10: the base follows a restore --------------------------------------------
    def transplant_verified(self, previous):
        """`verifica` of the slave transplant (copy VERSION) over a pair whose base was
        `previous` (copy 5)."""
        prev = pair.base_store(self.written).save(previous)
        self.set_pair(b_digest="old", pending=self.pending, base_sha256=prev, bases=((5, prev),))
        self.verify_env(ts.noisy(self.written_block, self.noise))
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assertEqual(self.pair_now().bases, ((5, prev), (VERSION, sha(self.written_block))))
        self.out.clear()
        return prev

    def test_a_restore_of_the_last_copy_undoes_the_ai_moves_against_the_base_before(self):
        master, slave, previous = aimoves_t.ai_world()
        prev = self.transplant_verified(previous)
        # the window restored the copy made before the transplant
        pair.save(pair.after_restore(self.pair_now(), VERSION), self.pair_path)
        self.assertEqual(self.pair_now().base_sha256, prev)
        self.env(master, "master", slave)
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 0)
        self.assertEqual(self.game.memory[BASE], steps.master_step(master, slave, A, B, previous).block)
        self.assertTrue(any("(ai_undone)" in line for line in self.out))

    def test_a_restore_older_than_every_base_or_unknown_stops_ai_move_no_base(self):
        master, slave, previous = aimoves_t.ai_world()
        self.transplant_verified(previous)
        verified = self.pair_now()
        for version in (5, 2, None):
            with self.subTest(version=version):
                pair.save(pair.after_restore(verified, version), self.pair_path)
                self.assertIsNone(self.pair_now().base_sha256)
                self.out.clear()
                self.env(master, "master", slave)
                self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
                self.assertTrue(any("(ai_move_no_base)" in line for line in self.out))
                self.assert_no_write()

    def test_storing_a_base_prunes_the_bases_no_copy_needs(self):
        prev = pair.base_store(self.written).save(aimoves_t.ai_world()[2])
        self.set_pair(b_digest="old", pending=self.pending, base_sha256=prev, bases=((5, prev),))
        self.verify_env(ts.noisy(self.written_block, self.noise))
        self.backups.list = lambda: [types.SimpleNamespace(number=13)]   # 1..12 rotated away
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assertEqual(self.pair_now().bases, ((VERSION, sha(self.written_block)),))
        self.assertEqual(os.listdir(os.path.join(self.root, "sync")),
                         ["base-%s.bin.z" % sha(self.written_block)])

    def test_verifica_keeps_the_digest_when_the_step_had_none(self):
        self.set_pair(b_digest="old", pending=dataclasses.replace(self.pending, b_digest=None))
        self.verify_env(ts.noisy(self.written_block, self.noise))
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assertEqual(self.pair_now().b_digest, "old")

    def test_verifica_names_the_player_who_owns_the_byte(self):
        # stage 11: P(s)+0x14F..+0x17B are player s+1's; the last stride's tail is no player's
        p5 = layout.player_off(5)
        tail = layout.player_off(layout.PLAYER_COUNT) - 1
        live = ts.noisy(self.written_block, self.noise + [p5 + 0x14E, p5 + 0x150, tail])
        self.verify_env(live)
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertEqual(self.out[:3], [syncstep.DIFF_LINE % ("record giocatore n. 5", p5 + 0x14E, p5 + 0x14F, 1),
                                        syncstep.DIFF_LINE % ("record giocatore n. 6", p5 + 0x150, p5 + 0x151, 1),
                                        syncstep.DIFF_LINE % (syncstep.REGION_NO_PLAYER, tail, tail + 1, 1)])

    def test_verifica_names_each_piece_by_its_owner(self):
        # one range across P(9)+0x14E/+0x14F: two owners, two lines
        p9 = layout.player_off(9)
        live = ts.noisy(self.written_block, self.noise + [p9 + 0x14E, p9 + 0x14F])
        self.verify_env(live)
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertEqual(self.out[:2], [syncstep.DIFF_LINE % ("record giocatore n. 9", p9 + 0x14E, p9 + 0x14F, 1),
                                        syncstep.DIFF_LINE % ("record giocatore n. 10", p9 + 0x14F, p9 + 0x150, 1)])

    def test_verifica_differs_blocks_the_pair_and_lists_ranges(self):
        player = layout.player_off(5) + 0x30
        club = layout.club_off(C) + 0x40
        live = ts.noisy(self.written_block, self.noise + [player, club])
        self.assertEqual(steps.pending_state(self.written_block, self.before, live), "differs")
        self.verify_env(live)
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertEqual(self.out[:2], [syncstep.DIFF_LINE % ("record giocatore n. 5", player, player + 1, 1),
                                        syncstep.DIFF_LINE % ("record club n. 5", club, club + 1, 1)])
        self.assertEqual(self.out[-1], synctext.blocked("reload_differs", NAMES, (2,), version=VERSION))
        p = self.pair_now()
        self.assertEqual((p.blocked, p.pending), ("reload_differs", self.pending))
        self.assertEqual(p.blocked_detail, '{"data": [2], "version": 12}')
        self.assertIsNone(self.snaps.load("slave"))

    def test_verifica_tells_the_time_state_reset(self):
        # F-4 (F-1's note, ruling R65): the load's reset after a date jump is told between
        # "0 differenze impreviste" and the verified line, and before a stop's line
        byte = layout.TIME_STATE_STOP_BYTE_OFF
        self.assertNotEqual(self.written_block[byte], 0x1D)

        def reset(block):
            out = bytearray(block)
            out[byte] = 0x1D
            return bytes(out)
        self.verify_env(reset(ts.noisy(self.written_block, self.noise)))
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assertEqual(self.out, [syncstep.ZERO_DIFF, synctext.TIME_STATE_RESET_NOTE, synctext.VERIFIED])
        self.assertIsNone(self.pair_now().pending)
        # "differs": the ranges, the note, then the stop
        self.out.clear()
        self.set_pair(b_digest="old", pending=self.pending)
        self.written.save(self.written_block)
        player = layout.player_off(5) + 0x30
        self.verify_env(reset(ts.noisy(self.written_block, self.noise + [player])))
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertEqual(self.out, [syncstep.DIFF_LINE % ("record giocatore n. 5", player, player + 1, 1),
                                    synctext.TIME_STATE_RESET_NOTE,
                                    synctext.blocked("reload_differs", NAMES, (1,), version=VERSION)])
        self.assertEqual(self.pair_now().blocked, "reload_differs")
        # without the reset: no note
        self.out.clear()
        self.set_pair(b_digest="old", pending=self.pending)
        self.verify_env(ts.noisy(self.written_block, self.noise))
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assertEqual(self.out, [syncstep.ZERO_DIFF, synctext.VERIFIED])

    def test_verifica_lost_clears_pending(self):
        live = ts.noisy(self.before, self.noise)
        self.verify_env(live)
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        # ruling P16: the command line does not redo the write: it says how
        self.assertEqual(self.out, [synctext.WRITE_LOST, syncstep.RUN_AGAIN % "esegui"])
        self.assertIn("python -m dualml.syncstep esegui", syncstep.RUN_AGAIN % "esegui")
        self.assertEqual(self.game.writes, [])
        p = self.pair_now()
        self.assertEqual((p.pending, p.b_digest, p.blocked), (None, "old", ""))
        self.assertIsNone(self.written.load(self.pending.written_sha256))
        self.assertIsNone(self.snaps.load("slave"))

    def test_verifica_not_reloaded(self):
        self.verify_env(self.written_block)
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertEqual(self.out, [syncstep.NOT_RELOADED % SLAVE_SLOT])
        self.assertEqual(self.pair_now().pending, self.pending)

    def test_verifica_fails_closed(self):
        live = ts.noisy(self.written_block, self.noise)
        # pending_state raises on a block that is not whole
        self.verify_env(live)
        with mock.patch.object(steps, "pending_state", side_effect=SyncError("reloaded block: size")):
            self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertEqual(self.out[-1], synctext.blocked("unreadable", NAMES, ("reloaded block: size",)))
        self.assertEqual(self.pair_now().pending, self.pending)
        # another world loaded
        self.out.clear()
        self.env(self.master, "master", predumps=self.dumps)
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertEqual(self.out, [syncstep.WRONG_WORLD % ("slave", SLAVE_SLOT)])
        self.assertIsNone(self.snaps.load("slave"))

    def test_verifica_without_the_written_block_blocks_as_the_window(self):
        # M3: the window's rule (appsync.check_pending): nothing to check against, ever
        self.verify_env(ts.noisy(self.written_block, self.noise))
        self.written.clear()
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        text = synctext.blocked("reload_differs", NAMES, (0,), version=VERSION)
        self.assertEqual(self.out, [text])
        p = self.pair_now()
        self.assertEqual((p.blocked, p.blocked_detail, p.pending),
                         ("reload_differs", '{"data": [0], "version": 12}', self.pending))

    def test_verifica_without_the_predump_never_says_lost(self):
        # M3: the written block stands for the block before the write, as in the window
        live = ts.noisy(self.written_block, self.noise)
        os.remove(os.path.join(self.root, "predump", "%06d.json" % self.pending.dump))
        self.verify_env(live)
        self.assertEqual(self.run_cmd(["verifica"]), 0)                 # still verified
        self.assertIsNone(self.pair_now().pending)
        self.set_pair(b_digest="old", pending=self.pending)
        self.out.clear()
        self.verify_env(ts.noisy(self.before, self.noise))              # would be "lost"
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        p = self.pair_now()
        self.assertEqual((p.blocked, p.pending), ("reload_differs", self.pending))
        self.assertNotIn(synctext.WRITE_LOST, self.out)
        self.assertEqual(self.out[-1], synctext.blocked("reload_differs", NAMES,
                                                        *appsync.decode_detail(p.blocked_detail)))

    def test_not_saved_is_never_verified(self):
        # M1: the slot file as it was when the write was recorded: no save, never verified
        recorded = dataclasses.replace(self.pending, slot_sha256=sha(self.slot_bytes["slave"]))
        self.set_pair(b_digest="old", pending=recorded)
        self.verify_env(ts.noisy(self.written_block, self.noise))
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        # R31 (A): reloaded as written, the save unchanged: its own stop, no count of
        # "differenze impreviste"
        self.assertEqual(self.out, [synctext.blocked("reload_not_saved", NAMES, (), version=VERSION)])
        p = self.pair_now()
        self.assertEqual((p.blocked, p.blocked_detail, p.pending),
                         ("reload_not_saved", '{"data": [], "version": 12}', recorded))
        self.assertIsNone(self.snaps.load("slave"))
        # saved since: verified, the photograph with the slot file as it is now
        self.set_pair(b_digest="old", pending=recorded)
        self.save_in_game("slave")
        self.out.clear()
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assertEqual(self.snaps.info("slave").save_sha256,
                         sha(self.slot_bytes["slave"]))

    def test_saved_is_never_lost(self):
        recorded = dataclasses.replace(self.pending, slot_sha256=sha(self.slot_bytes["slave"]))
        self.set_pair(b_digest="old", pending=recorded)
        self.save_in_game("slave")
        self.verify_env(ts.noisy(self.before, self.noise))
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertNotIn(synctext.WRITE_LOST, self.out)
        # R31 (B): reloaded without the write, then saved: its own stop, the write's own
        # ranges not listed as unexpected differences
        self.assertEqual(self.out, [synctext.blocked("reload_reverted", NAMES, (), version=VERSION)])
        p = self.pair_now()
        self.assertEqual((p.blocked, p.blocked_detail, p.pending),
                         ("reload_reverted", '{"data": [], "version": 12}', recorded))
        # the window's view of the blocked pair: the same text
        self.out.clear()
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertEqual(self.out, [synctext.blocked("reload_reverted", NAMES, (), version=VERSION)])

    def test_other_differences_keep_reload_differs(self):
        # saved, and the reload is neither the written block nor the one before it
        recorded = dataclasses.replace(self.pending, slot_sha256=sha(self.slot_bytes["slave"]))
        self.set_pair(b_digest="old", pending=recorded)
        self.save_in_game("slave")
        player = layout.player_off(5) + 0x30
        self.verify_env(ts.noisy(self.before, self.noise + [player]))
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertEqual(self.pair_now().blocked, "reload_differs")
        self.assertTrue(self.out[-1].startswith("ATTENZIONE: dopo il ricaricamento il mondo non è"))
        # not saved, and not the written block either
        self.set_pair(b_digest="old", pending=dataclasses.replace(recorded, slot_sha256=sha(
            self.slot_bytes["slave"])))
        self.verify_env(ts.noisy(self.written_block, self.noise + [player]))
        self.out.clear()
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertEqual(self.pair_now().blocked, "reload_differs")
        self.assertEqual(self.out[0], syncstep.DIFF_LINE % ("record giocatore n. 5", player, player + 1, 1))

    def test_unknown_keeps_todays_order(self):
        # a slot hash recorded but the slot file unreadable now: today's order ("lost")
        recorded = dataclasses.replace(self.pending, slot_sha256=sha(self.slot_bytes["slave"]))
        self.set_pair(b_digest="old", pending=recorded)
        os.remove(self.slot_path("slave"))
        self.verify_env(ts.noisy(self.before, self.noise))
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertEqual(self.out, [synctext.WRITE_LOST, syncstep.RUN_AGAIN % "esegui"])

    def test_no_text_for_a_write_that_cannot_be_checked(self):
        self.assertFalse(hasattr(syncstep, "NOT_VERIFIABLE"))

    def test_verifica_without_a_pending(self):
        self.set_pair()
        self.verify_env(self.written_block)
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertEqual(self.out, [syncstep.NO_PENDING])


class NascitaTest(SyncStepCase):
    """`nascita`: the birth of the pair, the slave first, then the master."""

    def setUp(self):
        super().setUp()
        master, slave = birth_t.pair()
        self.master, self.slave = bytes(master), bytes(slave)
        self.dumps = predump.PreDumpStore(os.path.join(self.root, "predump"))
        self.noise = [layout.POINTER[0] + 2, layout.player_off(5) + layout.PLAYER_FLAGS_REL]

    def test_nascita_slave_then_master_then_born(self):
        # the slave, with the master photographed after a load and a save
        self.env(self.slave, "slave", self.master, predumps=self.dumps)
        self.assertEqual(self.run_cmd(["nascita"], ["sincronizza"]), 0)
        self.assertEqual(self.prompts, [syncstep.PROMPT])
        want = bytes(transplant.birth_slave(self.master, self.slave, A, B))
        self.assertEqual(self.game.memory[BASE], want)
        self.assertEqual(self.pair_now().pending,
                         pair.Pending("slave", "birth_slave", sha(want), 1, VERSION, None,
                                      slot_sha256=sha(self.slot_bytes["slave"])))
        n = len(verify.diff_ranges(self.slave, want))
        self.assert_said(syncstep.STEP_LINE % ("slave", "birth_slave", n,
                                               sum(hi - lo for lo, hi in verify.diff_ranges(self.slave, want))))
        self.assertEqual(self.out[-2:], [synctext.safety_done(1, VERSION), syncstep.SAVE_NOW % SLAVE_SLOT])
        self.assertTrue(n > 0)
        # a second nascita before the check: refused
        self.out.clear()
        self.assertEqual(self.run_cmd(["nascita", "--si"]), 1)
        self.assertEqual(self.out, [syncstep.PENDING_FIRST % "slave"])
        self.assertEqual(len(self.game.writes), 1)
        # saved and reloaded: verifica binds the clubs and photographs the slave
        reloaded = ts.noisy(want, self.noise)
        self.save_in_game("slave")
        self.out.clear()
        self.env(reloaded, "slave", predumps=self.dumps)
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assertEqual(self.out, [syncstep.ZERO_DIFF, synctext.VERIFIED,
                                    syncstep.NASCITA_MASTER % MASTER_SLOT])
        p = self.pair_now()
        self.assertEqual((p.a, p.b, p.birth_stage, p.born, p.pending), (A, B, "slave_done", False, None))
        self.assertEqual(self.snaps.load("slave")[0], reloaded)
        self.assertEqual(self.snaps.load_region("slave")[0], REGION)   # with its region's photograph
        self.assertEqual(p.base_sha256, sha(want))            # the slave's birth block is the base
        self.assertEqual(pair.base_store(self.written).load(sha(want)), want)
        # the master, photographed after its own load and save
        self.photograph("master", self.master)
        self.out.clear()
        self.env(self.master, "master", predumps=self.dumps)
        self.assertEqual(self.run_cmd(["nascita", "--si"]), 0)
        want_m = bytes(transplant.birth_master(self.master, reloaded, A, B))
        self.assertEqual(self.game.memory[BASE], want_m)
        self.assertEqual(self.pair_now().pending,
                         pair.Pending("master", "birth_master", sha(want_m), 2, VERSION, None,
                                      slot_sha256=sha(self.slot_bytes["master"])))
        # saved and reloaded: verifica checks the born pair
        self.save_in_game("master")
        self.out.clear()
        self.env(ts.noisy(want_m, self.noise), "master", predumps=self.dumps)
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assertEqual(self.out, [syncstep.ZERO_DIFF, synctext.VERIFIED, synctext.birth_done(NAMES)])
        self.assertEqual(self.pair_now(), pair.Pair(a=A, b=B, born=True, born_on=D(2026, 8, 1),
                                                    b_digest=overlay.club_digest(reloaded, B),
                                                    born_version=VERSION,   # ruling F4
                                                    base_sha256=sha(want), base_date=D(2026, 8, 1),
                                                    bases=((VERSION, sha(want)),)))   # ruling R10
        self.assertIsNone(self.written.load(sha(want_m)))
        # born: nascita refuses, esegui now works on the pair
        self.out.clear()
        self.assertEqual(self.run_cmd(["nascita", "--si"]), 1)
        self.assertEqual(self.out, [synctext.BIRTH_ALREADY])

    def test_a_slave_birth_with_nothing_to_write_stores_the_base(self):
        # I1: the live slave already holds its birth block: it is the base, with the
        # version of the newest copy at that moment
        born = bytes(transplant.birth_slave(self.master, self.slave, A, B))
        self.env(born, "slave", self.master, predumps=self.dumps)
        self.backups.list = lambda: [types.SimpleNamespace(number=n) for n in (9, 8)]
        self.assertEqual(self.run_cmd(["nascita", "--si"]), 0)
        self.assert_said(syncstep.NOTHING)
        p = self.pair_now()
        self.assertEqual((p.a, p.b, p.birth_stage, p.base_sha256, p.bases),
                         (A, B, "slave_done", sha(born), ((9, sha(born)),)))
        self.assertEqual(pair.base_store(self.written).load(sha(born)), born)
        self.assertEqual((self.game.writes, self.backups.created, self.dumps.list()), ([], [], []))

    def test_nascita_refuses(self):
        # the master first: the slave is born first
        self.env(self.master, "master", self.slave)
        self.assertEqual(self.run_cmd(["nascita", "--si"]), 1)
        self.assertEqual(self.out[-1], syncstep.NASCITA_SLAVE_FIRST % SLAVE_SLOT)
        # the refusals of the pair, every one in Italian
        slave = bytearray(self.slave)
        syncfake.set_date(slave, D(2026, 8, 2))
        syncfake.put_player(slave, 1, 77, 0x4000)
        self.out.clear()
        self.env(bytes(slave), "slave", self.master)
        self.assertEqual(self.run_cmd(["nascita", "--si"]), 1)
        names = synctext.Names("A", "B", {t: c.name for t, c in blockmap.clubs(bytes(slave)).items()})
        self.assertEqual(self.out, [synctext.refusal(r, names) for r in
                                    birthcheck.refusals(self.master, bytes(slave), A, B)])
        self.assertEqual(len(self.out), 2)
        # the master changed since its photograph
        pair.save(pair.Pair(a=A, b=B, birth_stage="slave_done"), self.pair_path)
        changed = bytearray(self.master)
        syncfake.put_player(changed, 3, 55, A)
        self.photograph("master", self.master)
        self.photograph("slave", bytes(transplant.birth_slave(self.master, self.slave, A, B)))
        self.out.clear()
        self.env(bytes(changed), "master")
        self.assertEqual(self.run_cmd(["nascita", "--si"]), 1)
        self.assertEqual(self.out[-1], synctext.write_refusal("changed"))
        # the slave again after its birth
        self.out.clear()
        self.env(self.slave, "slave")
        self.assertEqual(self.run_cmd(["nascita", "--si"]), 1)
        self.assertEqual(self.out[-1], syncstep.NASCITA_MASTER % MASTER_SLOT)
        self.assertEqual(self.game.writes, [])
        self.assertIsNone(self.pair_now().pending)


class FotografaTest(SyncStepCase):
    def test_fotografa_saves_the_photograph_with_the_slot_hash(self):
        master, _ = slave_go()
        self.env(master, "master")
        self.assertEqual(self.run_cmd(["fotografa"]), 0)
        block, info = self.snaps.load("master")
        self.assertEqual((block, info.date, info.save_sha256),
                         (master, D(2026, 8, 25), sha(self.slot_bytes["master"])))
        self.assertEqual(self.out, [syncstep.PHOTO_DONE % ("master", "A", "25/08/2026")])
        self.assertEqual(self.game.writes, [])

    def test_fotografa_takes_both_photographs(self):
        master, _ = slave_go()
        self.env(master, "master")
        self.assertEqual(self.run_cmd(["fotografa"]), 0)
        region, info = self.snaps.load_region("master")
        self.assertEqual((region, info.date, info.save_sha256),
                         (REGION, D(2026, 8, 25), sha(self.slot_bytes["master"])))

    def test_fotografa_without_a_region_keeps_the_block_photograph(self):
        master, _ = slave_go()
        self.env(master, "master")
        self.region = None
        self.assertEqual(self.run_cmd(["fotografa"]), 0)
        self.assertEqual(self.out, [synctext.REGION_MISSING,
                                    syncstep.PHOTO_DONE % ("master", "A", "25/08/2026")])
        self.assertEqual(self.snaps.load("master")[0], master)
        self.assertIsNone(self.snaps.load_region("master"))

    def test_fotografa_refuses_with_a_pending_or_no_slot_file(self):
        master, _ = slave_go()
        self.set_pair(pending=pair.Pending("slave", "loop_slave", "x", 3, None, None))
        self.env(master, "master")
        self.assertEqual(self.run_cmd(["fotografa"]), 1)
        self.assertEqual(self.out, [syncstep.PENDING_FIRST % "slave"])
        self.set_pair()
        os.remove(self.slot_path("master"))
        self.out.clear()
        self.assertEqual(self.run_cmd(["fotografa"]), 1)
        self.assertEqual(self.out, [syncstep.SLOT_UNREADABLE % MASTER_SLOT])
        self.assertIsNone(self.snaps.load("master"))

    def test_syncstep_refuses_while_broken(self):
        # Task 20: a .rotto beside the pair file (a restart, or a file just found broken)
        # stops every command that writes; nothing is written, nothing renamed or deleted
        master, slave = slave_go()
        self.set_pair()
        with open(self.pair_path + ".rotto", "w", encoding="utf-8") as f:
            f.write("{rotto")
        for argv in (["esegui", "--si"], ["nascita", "--si"], ["tabelle", "--si"]):
            with self.subTest(argv=argv):
                self.env(slave, "slave", master)
                self.out.clear()
                code = self.run_cmd(argv)
                self.assertEqual((code, self.out), (1, [synctext.PAIR_BROKEN]))
                self.assert_no_write()
        self.assertEqual(os.listdir(self.root).count("coppia.json.rotto"), 1)
        # a file found broken now is set aside, and holds the same way
        os.remove(self.pair_path + ".rotto")
        with open(self.pair_path, "w", encoding="utf-8") as f:
            f.write("{non json")
        self.env(slave, "slave", master)
        self.out.clear()
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertEqual(self.out, [synctext.PAIR_BROKEN])
        self.assertTrue(os.path.exists(self.pair_path + ".rotto"))
        # until a forget: then the commands answer for the pair again
        pair.clear_broken(self.pair_path)
        self.out.clear()
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertEqual(self.out, [syncstep.NOT_BORN])


class PairHoldTest(SyncStepCase):
    """R30 and M-2: a pair file held (`.rotto` on disk) or not readable now is told first
    by every command; the ones that take the mutex then refuse, `stato` and `misura`
    show what they can without a pair; no command renames a file it could not read."""
    WRITERS = (["esegui", "--si"], ["nascita", "--si"], ["tabelle", "--si", "--prova-tabelle"],
               ["verifica"], ["fotografa"])

    def setUp(self):
        super().setUp()
        self.master, self.slave = slave_go()
        self.born = self.set_pair(b_digest=overlay.club_digest(self.slave, B))
        self.env(self.slave, "slave", self.master)
        self.e.perf = FakeClock(0.01)

    def hold_with_rotto(self):
        with open(self.pair_path + ".rotto", "w", encoding="utf-8") as f:
            f.write("{rotto")

    def refused(self, text, argv):
        self.env(self.slave, "slave", self.master)
        self.log.clear()
        self.out.clear()
        before = pair_t.folder_state(self.root)
        snaps = pair_t.folder_state(os.path.join(self.root, "snapshots"))
        self.assertEqual(self.run_cmd(argv), 1)
        self.assertEqual(self.out, [text])
        self.assertEqual(self.log, [])                     # nothing read from the game
        self.assert_no_write()
        self.assertEqual(pair_t.folder_state(self.root), before)
        self.assertEqual(pair_t.folder_state(os.path.join(self.root, "snapshots")), snaps)

    def test_every_writer_refuses_while_held(self):
        self.hold_with_rotto()
        for argv in self.WRITERS:
            with self.subTest(argv=argv):
                self.refused(synctext.PAIR_BROKEN, argv)

    def test_every_writer_refuses_a_file_that_cannot_be_read_now(self):
        text = synctext.PAIR_UNREADABLE.format(detail="[Errno 13] file in uso da un altro processo")
        with pair_t.unreadable(self.pair_path):
            for argv in self.WRITERS:
                with self.subTest(argv=argv):
                    self.refused(text, argv)
        self.assertFalse(os.path.exists(self.pair_path + ".rotto"))     # not set aside
        self.assertEqual(self.pair_now(), self.born)                    # the next run reads it

    def test_stato_tells_the_hold_and_never_says_not_born(self):
        cases = {"held": synctext.PAIR_BROKEN, "invalid": synctext.PAIR_BROKEN,
                 "unreadable": synctext.PAIR_UNREADABLE.format(
                     detail="[Errno 13] file in uso da un altro processo")}
        for case, text in cases.items():
            with self.subTest(case=case):
                self.set_pair(b_digest=overlay.club_digest(self.slave, B))
                if case == "held":
                    self.hold_with_rotto()
                elif case == "invalid":
                    with open(self.pair_path, "w", encoding="utf-8") as f:
                        f.write("{ non json")
                before = pair_t.folder_state(self.root)
                self.out.clear()
                if case == "unreadable":
                    with pair_t.unreadable(self.pair_path):
                        code = self.run_cmd(["stato"])
                else:
                    code = self.run_cmd(["stato"])
                self.assertEqual(code, 0)
                self.assertEqual(self.out, [
                    text, syncstep.IN_GAME % ("slave", "B", "25/08/2026"),
                    syncstep.PHOTO_LINE % ("master", "A", "25/08/2026")])
                self.assertNotIn(syncstep.NOT_BORN, self.out)
                self.assertEqual(pair_t.folder_state(self.root), before)   # `stato` renames nothing
                if case == "held":
                    os.remove(self.pair_path + ".rotto")

    def test_misura_measures_without_a_pair(self):
        self.hold_with_rotto()
        before = pair_t.folder_state(self.root)
        self.assertEqual(self.run_cmd(["misura", "--volte", "2"]), 0)
        self.assertEqual(self.out, [
            synctext.PAIR_BROKEN,
            synctext.MISURA_POLL % (10.0, 10.0),
            synctext.MISURA_READ % (10.0, 10.0, 2),
            synctext.MISURA_KEY % (10.0, 10.0),
            synctext.MISURA_REGION % (10.0, 10.0),
            synctext.MISURA_NO_PAIR,
            synctext.MISURA_VERDICT % (30.0, 30.0, synctext.MISURA_WITHIN, 250, 1000)])
        self.assertEqual(pair_t.folder_state(self.root), before)
        os.remove(self.pair_path + ".rotto")
        self.out.clear()
        with pair_t.unreadable(self.pair_path):
            self.assertEqual(self.run_cmd(["misura", "--volte", "1"]), 0)
        self.assertEqual(self.out[0], synctext.PAIR_UNREADABLE.format(
            detail="[Errno 13] file in uso da un altro processo"))
        self.assertIn(synctext.MISURA_NO_PAIR, self.out)
        self.assert_no_write()

    def test_misura_reads_the_pair_through_peek(self):
        self.assertFalse(hasattr(syncstep, "_read_pair_only"))
        with mock.patch.object(syncstep.pair, "peek_detail", wraps=pair.peek_detail) as peek:
            self.assertEqual(self.run_cmd(["misura", "--volte", "1"]), 0)
        peek.assert_called_once_with(self.pair_path)
        self.assertIn(synctext.MISURA_COMPUTE % (10.0, 10.0), self.out)

    def test_window_open_text(self):
        self.assertEqual(syncstep.WINDOW_OPEN,
                         "DualML è già in uso (la finestra aperta o un altro comando syncstep): "
                         "chiudi la finestra o aspetta che il comando finisca. Con la finestra "
                         "aperta funzionano solo «stato» e «misura».")



class FakeClock:
    """`perf`: every call is `step` seconds after the one before; no real time."""
    def __init__(self, step):
        self.step, self.now = step, 0.0

    def __call__(self):
        self.now += self.step
        return self.now


class MisuraTest(SyncStepCase):
    def setUp(self):
        super().setUp()
        self.master, self.slave = slave_go()
        self.set_pair(b_digest=overlay.club_digest(self.slave, B))
        self.env(self.slave, "slave", self.master)

    def snapshot_state(self):
        with open(self.pair_path, "rb") as f:
            raw = f.read()
        return (self.pair_now(), raw, sorted(os.listdir(self.root)))

    def test_misura_prints_median_and_max(self):
        self.e.perf = FakeClock(0.01)
        before = self.snapshot_state()
        self.assertEqual(self.run_cmd(["misura", "--volte", "3"]), 0)
        self.assertEqual(self.out, [
            synctext.MISURA_POLL % (10.0, 10.0),
            synctext.MISURA_READ % (10.0, 10.0, 3),
            synctext.MISURA_KEY % (10.0, 10.0),
            synctext.MISURA_REGION % (10.0, 10.0),
            synctext.MISURA_COMPUTE % (10.0, 10.0),
            synctext.MISURA_VERDICT % (30.0, 30.0, synctext.MISURA_WITHIN, 250, 1000)])
        self.assertEqual(self.log.count("poll"), 1 + 3)        # `_loaded`'s, then one per round
        self.assert_no_write()
        self.assertEqual(self.snapshot_state(), before)

    def test_misura_says_over_the_threshold(self):
        self.e.perf = FakeClock(0.6)                # poll + read + key = 1.8 s: over on both
        self.assertEqual(self.run_cmd(["misura", "--volte", "2"]), 0)
        self.assertIn(synctext.MISURA_OVER, self.out[-1])
        self.assertNotIn(synctext.MISURA_WITHIN, self.out[-1])

    def ticks(self, steps_):
        total, out = 0.0, []
        for d in steps_:
            total += d
            out.append(total)
        it = iter(out)
        return lambda: next(it)

    def test_misura_judges_poll_read_and_key_together(self):
        # I-1: read + key = 0.2 s is within the threshold, the poll before them makes it 0.3 s
        # per round: poll t0, t1 (0.1), read t2 (0.1), key t3 (0.1), region t0, t1; then compute
        steps_ = []
        for _ in range(3):
            steps_ += [0.0, 0.1, 0.1, 0.1, 0.0, 0.01]
        steps_ += [0.0, 0.01]
        self.e.perf = self.ticks(steps_)
        self.assertEqual(self.run_cmd(["misura", "--volte", "3"]), 0)
        self.assertEqual(self.out[0], synctext.MISURA_POLL % (100.0, 100.0))
        self.assertEqual(self.out[-1], synctext.MISURA_VERDICT % (300.0, 300.0, synctext.MISURA_OVER,
                                                                  250, 1000))

    def test_misura_a_slow_maximum_alone_is_over(self):
        # per round: poll t0, t1 (0), read t2 (`r`), key t3 (0.01), region t0, t1; then compute
        steps_ = []
        for r in (0.01, 0.01, 1.5):                    # the median is fine, the maximum is not
            steps_ += [0.0, 0.0, r, 0.01, 0.0, 0.01]
        steps_ += [0.0, 0.01]
        total, ticks = 0.0, []
        for d in steps_:
            total += d
            ticks.append(total)
        it = iter(ticks)
        self.e.perf = lambda: next(it)
        self.run_cmd(["misura", "--volte", "3"])
        self.assertIn(synctext.MISURA_OVER, self.out[-1])
        self.assertIn("mediana 20.0 ms, massimo 1510.0 ms", self.out[-1])

    def test_misura_default_is_20_reads(self):
        self.e.perf = FakeClock(0.001)
        self.run_cmd(["misura"])
        self.assertEqual(self.out[1], synctext.MISURA_READ % (1.0, 1.0, 20))

    def test_misura_usage(self):
        for argv in (["misura", "--volte"], ["misura", "--volte", "0"], ["misura", "--volte", "x"],
                     ["misura", "--volte", "-1"], ["misura", "3"], ["misura", "--si"]):
            with self.subTest(argv=argv):
                self.out.clear()
                self.assertEqual(self.run_cmd(argv), 2)
                self.assertEqual(self.out, [syncstep.USAGE])

    def test_misura_region_not_found_is_a_result(self):
        self.region = None
        self.e.perf = FakeClock(0.01)
        self.assertEqual(self.run_cmd(["misura", "--volte", "2"]), 0)
        self.assertIn(synctext.MISURA_REGION_MISSING, self.out)
        self.assertFalse(any(line.startswith("Lettura della zona") and "mediana" in line
                             for line in self.out))

    def test_misura_without_a_world_loaded_says_so(self):
        self.env(self.slave, "slave", self.master, statuses=[monitor.Status(monitor.NO_GAME)])
        self.assertEqual(self.run_cmd(["misura"]), 1)

    def test_misura_with_no_pair_leaves_the_compute_unmeasured(self):
        os.remove(self.pair_path)
        self.e.perf = FakeClock(0.01)
        self.assertEqual(self.run_cmd(["misura", "--volte", "1"]), 0)
        self.assertIn(synctext.MISURA_NO_COMPUTE, self.out)
        self.assertFalse(os.path.exists(self.pair_path))

    def test_misura_does_not_set_a_broken_pair_file_aside(self):
        with open(self.pair_path, "w") as f:
            f.write("{ not json")
        self.e.perf = FakeClock(0.01)
        self.assertEqual(self.run_cmd(["misura", "--volte", "1"]), 0)
        self.assertTrue(os.path.exists(self.pair_path))
        self.assertFalse(os.path.exists(self.pair_path + ".rotto"))


# ---------------------------------------------------------------- deals (Task 14-2)

from dualml.sync import deals, proven, usertables                    # noqa: E402
from tests import test_sync_deals as dl                              # noqa: E402
from tests import test_fileio as fio                                 # noqa: E402

AP, BP = dl.A_PLAYER, dl.B_PLAYER
SALE = ["affare", "cessione", str(AP), "--costo", "10000000", "--ingaggio", "1000000", "--anni", "3"]


def deal_names(cfg, *blocks):
    return syncstep._names(cfg, *blocks)


def prova_said(out):
    return any(line.startswith("PROVA DI ACCETTAZIONE (--prova-affari)") for line in out)


class DealUsageTest(SyncStepCase):
    def test_usage_names_the_deal_commands(self):
        self.assertEqual(syncstep.USAGE, (
            "Uso: python -m dualml.syncstep stato [--prova-stagione] | esegui [--si] [--prova-passi-6-7] "
            "[--prova-stagione] [--prova-affari [--conferma-slot N]] | "
            "verifica | fotografa | nascita [--si] [--coppia-di-prova [--conferma-slot N]] | "
            "tabelle [--si] [--prova-tabelle] | misura [--volte N] | "
            "affare cessione GIOCATORE --costo N --ingaggio N --anni N [--si] [--prova-affari "
            "[--conferma-slot N]] | "
            "affare scambio GIOCATORE_A GIOCATORE_B --costo N --ingaggio N --anni N --ingaggio-altro N "
            "--anni-altro N [--si] [--prova-affari [--conferma-slot N]] | affare prestito GIOCATORE --costo N "
            "--mesi 6|12 [--riscatto N --ingaggio-riscatto N --anni-riscatto N] [--si] [--prova-affari "
            "[--conferma-slot N]] | affare annulla NUMERO [--si] | affare dimentica [--si] | "
            "riscatto NUMERO [--si] [--prova-affari "
            "[--conferma-slot N]]\n"
            "Clausole (ancora spente): --rescissione N --bonus-presenze N --bonus-vittoria N --zero-gol N "
            "--solidarieta N"))

    def test_wrong_deal_usages(self):
        self.env(slave_go()[1], "slave")
        for argv in (["affare"], ["affare", "boh"], ["affare", "cessione"], ["affare", "cessione", "x"],
                     ["affare", "cessione", "5000", "--costo"], ["affare", "cessione", "5000", "--costo", "-5"],
                     ["affare", "cessione", "5000", "--costo", "1", "--costo", "2"],
                     ["affare", "cessione", "5000", "5001"], ["affare", "cessione", "5000", "--mesi", "6"],
                     ["affare", "cessione", "5000", "--si", "--si"], ["affare", "cessione", "5000", "--boh"],
                     ["affare", "scambio", "5000", "--costo", "1"], ["affare", "scambio", "5000", "6000", "--anni", "-1"],
                     ["affare", "prestito", "5000", "--costo", "1.5"], ["affare", "annulla", "1", "--prova-affari"],
                     ["affare", "annulla"], ["riscatto"], ["riscatto", "1", "2"], ["riscatto", "1", "--costo", "3"],
                     ["riscatto", "-1"], ["affare", "cessione", "５"]):
            with self.subTest(argv=argv):
                self.out.clear()
                self.assertEqual(self.run_cmd(argv), 2)
                self.assertEqual(self.out, [syncstep.USAGE])
        self.assertEqual(self.log, [])
        self.assertFalse(os.path.exists(self.pair_path))

    def test_deal_usages_parsed(self):
        self.assertEqual(syncstep._parse(["affare", "scambio", "5000", "6000", "--costo", "-5", "--si"]),
                         ("affare", frozenset({"@sub=scambio", "@0=5000", "@1=6000", "--costo=-5", "--si"})))
        self.assertEqual(syncstep._parse(["riscatto", "3", "--prova-affari"]),
                         ("riscatto", frozenset({"@0=3", "--prova-affari"})))
        flags = syncstep._parse(SALE + ["--bonus-vittoria", "4"])[1]
        self.assertEqual(syncstep._form(flags), appsync.DealForm("sale", AP, fee=10_000_000, wage=1_000_000,
                                                                 contract_years=3, bonus_win=4))
        flags = syncstep._parse(["affare", "prestito", "6000", "--costo", "1", "--mesi", "12", "--riscatto", "2",
                                 "--ingaggio-riscatto", "3", "--anni-riscatto", "4"])[1]
        self.assertEqual(syncstep._form(flags), appsync.DealForm("loan", BP, fee=1, months=12, option_fee=2,
                                                                 option_wage=3, option_contract_years=4))


class DealCommandTest(SyncStepCase):
    MARKED = True                          # a test pair: --prova-affari passes the gate

    def setUp(self):
        super().setUp()
        self.deal_env()

    def deal_env(self, owner=None, deals_=(), role="master", worlds=None, **fields):
        self.master, self.slave = worlds or map(bytes, ts.deal_pair(owner))
        fields.setdefault("b_digest", overlay.club_digest(self.slave, B))
        self.born = self.set_pair(deals=tuple(deals_), next_deal=fields.pop("next_deal", len(deals_) + 1),
                                  **fields)
        if role == "master":
            self.env(self.master, "master", self.slave)
        else:
            self.env(self.slave, "slave", self.master)
        self.names = deal_names(self.cfg, self.master, self.slave)

    def record_warning(self):
        return syncstep.PROVA_AFFARI_RECORD % (MASTER_SLOT, "A", SLAVE_SLOT, "B")

    def test_affare_without_prova_says_not_proven_deal(self):
        self.assertEqual(self.run_cmd(SALE + ["--si"]), 1)
        self.assertEqual(self.out, [synctext.NOT_PROVEN_DEAL])
        self.assertEqual(self.pair_now(), self.born)
        self.assert_no_write()

    def test_affare_prova_records_and_esegui_writes(self):
        self.assertEqual(self.run_cmd(SALE + ["--si", "--prova-affari", "--conferma-slot", "3"]), 0)
        d = self.pair_now().deals[0]
        self.assertEqual((d.kind, d.state, d.number, d.player, d.fee, d.wage, d.contract_end),
                         ("sale_ab", "new", 1, AP, 10_000_000, 1_000_000, D(2029, 8, 31)))
        self.assertEqual(d.rows, usertables.own_rows(self.master, dl.A_SLOT, AP))
        line = synctext.deal_line(1, "sale_ab", AP, self.names)
        self.assertEqual(self.out, [line, self.record_warning(), synctext.DEAL_RECORDED])
        self.assertEqual((self.pair_now().next_deal, self.game.writes), (2, []))
        # esegui: written only with --prova-affari (R42)
        self.out.clear()
        self.env(self.master, "master", self.slave)
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertEqual(self.out[-2:], [line, synctext.NOT_PROVEN_DEAL])
        self.assert_no_write()
        self.assertIsNone(self.pair_now().pending)
        self.out.clear()
        self.env(self.master, "master", self.slave)
        self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-affari", "--conferma-slot", "3"]), 0)
        self.assertEqual(self.game.memory[BASE], bytes(deals.master_side(self.master, self.slave, A, B, d)))
        self.assertEqual(self.pair_now().pending.recipe, "deal")
        self.assertIn(syncstep.PROVA_AFFARI_WRITE % (MASTER_SLOT, "A", SLAVE_SLOT, "B"), self.out)

    def test_affare_records_with_the_function_on_without_prova(self):
        with mock.patch.object(proven, "DEAL_KINDS", frozenset({"sale_ba"})):
            self.assertEqual(self.run_cmd(["affare", "cessione", str(BP), "--costo", "0", "--ingaggio", "62500",
                                           "--anni", "1", "--si"]), 0)
        d = self.pair_now().deals[0]
        self.assertEqual((d.kind, d.rows), ("sale_ba", usertables.own_rows(self.slave, dl.B_SLOT, BP)))
        self.assertFalse(prova_said(self.out))

    def test_affare_prova_refuses_a_function_not_probed(self):
        with mock.patch.object(proven, "PROBED_DEALS", proven.PROBED_DEALS - {"sale_ab"}):
            self.assertEqual(self.run_cmd(SALE + ["--si", "--prova-affari", "--conferma-slot", "3"]), 1)
        self.assertEqual(self.out, [synctext.NOT_PROBED])
        loan = dl.loan_with_option(deals.LOAN_BA)
        self.deal_env("b", (loan,))
        self.out.clear()
        with mock.patch.object(proven, "PROBED_DEALS", proven.PROBED_DEALS - {"option_owner_b"}):
            self.assertEqual(self.run_cmd(["riscatto", "1", "--si", "--prova-affari", "--conferma-slot", "3"]), 1)
        self.assertEqual(self.out, [synctext.NOT_PROBED])
        self.assertEqual(self.pair_now(), self.born)

    def test_affare_anni_riscatto_sets_option_end(self):
        argv = ["affare", "prestito", str(AP), "--costo", "1000000", "--mesi", "6", "--riscatto", "400000000",
                "--ingaggio-riscatto", "40000000", "--si", "--prova-affari", "--conferma-slot", "3"]
        self.assertEqual(self.run_cmd(argv), 1)
        self.assertEqual(self.out, [synctext.deal_refusal("option_years_missing", self.names)])
        self.assertEqual(self.pair_now(), self.born)
        self.out.clear()
        self.assertEqual(self.run_cmd(argv + ["--anni-riscatto", "1"]), 0)
        d = self.pair_now().deals[0]
        self.assertEqual((d.kind, d.loan_end, d.option_end), ("loan_ab", D(2026, 12, 31), D(2027, 8, 31)))
        self.assertIn(synctext.option_end_shown(D(2027, 8, 31)), self.out)

    def test_affare_prova_refuses_terms(self):
        self.assertEqual(self.run_cmd(SALE + ["--bonus-vittoria", "5", "--si", "--prova-affari", "--conferma-slot", "3"]), 1)
        self.assertEqual(self.out, [synctext.deal_refusal("term_not_proven", self.names, ("bonus_win",))])
        self.assertIn("Bonus vittoria: non ancora provato sul gioco", self.out[0])
        self.assertEqual(self.pair_now(), self.born)

    def test_affare_lines_are_the_windows(self):
        self.assertEqual(self.run_cmd(["affare", "cessione", str(AP), "--costo", "1", "--anni", "9",
                                       "--si", "--prova-affari", "--conferma-slot", "3"]), 1)
        self.assertEqual(self.out, [synctext.deal_refusal("form_wage_missing", self.names, (AP,)),
                                    synctext.deal_refusal("form_years", self.names, (AP,))])
        self.deal_env(b_digest=None)
        self.out.clear()
        self.assertEqual(self.run_cmd(SALE + ["--si", "--prova-affari", "--conferma-slot", "3"]), 1)
        self.assertEqual(self.out, [synctext.deal_refusal("b_not_returned", self.names)])

    def test_affare_refuses_an_amount_not_of_the_game(self):
        """R75 (1): the controller's check, so `syncstep affare` refuses as the window does."""
        argv = ["affare", "cessione", str(AP), "--costo", "10000000", "--ingaggio", "46", "--anni", "3",
                "--si", "--prova-affari", "--conferma-slot", "3"]
        self.assertEqual(self.run_cmd(argv), 1)
        self.assertEqual(self.out, [synctext.deal_refusal("amount_not_unit", self.names, ("wage", 46))])
        self.assertEqual(self.pair_now(), self.born)
        self.assert_no_write()
        self.out.clear()
        argv[6] = "46012500"
        self.assertEqual(self.run_cmd(argv), 0)
        self.assertEqual(self.pair_now().deals[0].wage, 46_012_500)

    def test_riscatto_refuses_an_option_amount_not_of_the_game(self):
        loan = dl.loan_with_option(deals.LOAN_AB, option_wage=40_000_001)
        self.deal_env("a", (loan,))
        self.out.clear()
        self.assertEqual(self.run_cmd(["riscatto", "1", "--si", "--prova-affari", "--conferma-slot", "3"]), 1)
        self.assertEqual(self.out, [synctext.deal_refusal("amount_not_unit", self.names, ("option_wage", 40_000_001))])
        self.assertEqual(self.pair_now(), self.born)

    def test_riscatto_for_a_loan_of_either_direction(self):
        for owner, function in (("a", "option_owner_a"), ("b", "option_owner_b")):
            with self.subTest(owner):
                loan = dl.loan_with_option(deals.LOAN_AB if owner == "a" else deals.LOAN_BA)
                self.deal_env(owner, (loan,))
                self.out.clear()
                self.assertEqual(self.run_cmd(["riscatto", "1", "--si"]), 1)
                self.assertEqual(self.out, [synctext.NOT_PROVEN_DEAL])
                self.out.clear()
                self.assertEqual(self.run_cmd(["riscatto", "1", "--si", "--prova-affari", "--conferma-slot", "3"]), 0)
                d = self.pair_now().deals[1]
                self.assertEqual(d, appsync.option_deal(loan, 2, ts.DEAL_DAY))
                self.assertEqual(self.out, [synctext.deal_line(2, function, loan.player, self.names),
                                            self.record_warning(), synctext.DEAL_RECORDED])
                self.out.clear()
                self.assertEqual(self.run_cmd(["riscatto", "1", "--si", "--prova-affari", "--conferma-slot", "3"]), 1)
                self.assertEqual(self.out, [synctext.deal_refusal("no_option", self.names)])

    def test_affare_asks_unless_si(self):
        # with the function on (no --prova-affari): the plain question, skipped by --si
        with mock.patch.object(proven, "DEAL_KINDS", frozenset({"sale_ab"})):
            for answers in (["no"], [""], [EOFError()]):
                with self.subTest(answers=answers):
                    self.out.clear()
                    self.assertEqual(self.run_cmd(SALE, answers), 1)
                    self.assertEqual(self.out[-1], restoredump.CANCELLED)
                    self.assertEqual(self.pair_now(), self.born)
            self.prompts.clear()
            self.assertEqual(self.run_cmd(SALE, ["sì"]), 0)
            self.assertEqual(self.prompts, [syncstep.ASK_PROMPT])
            self.assertEqual(len(self.pair_now().deals), 1)
            self.deal_env()
            self.prompts.clear()
            self.assertEqual(self.run_cmd(SALE + ["--si"]), 0)
            self.assertEqual(self.prompts, [])

    def test_prova_affari_needs_the_masters_slot(self):
        # R74 (7): --si never skips it; a wrong number refused; the right one goes
        wrong = syncstep.PROVA_SLOT_WRONG % MASTER_SLOT
        commands = {"affare": SALE, "riscatto": ["riscatto", "1"]}
        for name, argv in commands.items():
            loan = dl.loan_with_option(deals.LOAN_AB)
            for answers, extra in ((["sì"], ["--si"]), ([], ["--si"]), (["8"], ["--si"]),
                                   ([], ["--si", "--conferma-slot", "8"]), (["3"], ["--conferma-slot", "4"])):
                with self.subTest(name, answers=answers, extra=extra):
                    self.deal_env("a" if name == "riscatto" else None, (loan,) if name == "riscatto" else ())
                    self.out.clear()
                    self.prompts.clear()
                    self.assertEqual(self.run_cmd(argv + ["--prova-affari"] + extra, answers), 1)
                    self.assertEqual(self.out[-2:], [self.record_warning(), wrong])
                    self.assertEqual(self.pair_now(), self.born)
                    self.assertEqual(self.prompts, [] if "--conferma-slot" in extra else [syncstep.PROVA_SLOT_PROMPT])
            for answers, extra in ((["3"], ["--si"]), ([" 3 "], []), ([], ["--conferma-slot", "3"])):
                with self.subTest(name, answers=answers, extra=extra):
                    self.deal_env("a" if name == "riscatto" else None, (loan,) if name == "riscatto" else ())
                    self.assertEqual(self.run_cmd(argv + ["--prova-affari"] + extra, answers), 0)
                    self.assertEqual(len(self.pair_now().deals), len(self.born.deals) + 1)
        # esegui: the write's warning, the same rule
        for answers, extra, code in ((["sì"], ["--si"], 1), ([], ["--si", "--conferma-slot", "9"], 1),
                                     (["3"], ["--si"], 0)):
            with self.subTest("esegui", answers=answers, extra=extra):
                self.deal_env(deals_=(ts.a_deal(deals.SALE_AB, "new"),))
                self.out.clear()
                self.assertEqual(self.run_cmd(["esegui", "--prova-affari"] + extra, answers), code)
                self.assertIn(syncstep.PROVA_AFFARI_WRITE % (MASTER_SLOT, "A", SLAVE_SLOT, "B"), self.out)
                if code:
                    self.assertEqual(self.out[-1], wrong)
                    self.assert_no_write()
                else:
                    self.assertEqual(len(self.game.writes), 1)
        # --conferma-slot only with --prova-affari
        for argv in (SALE + ["--conferma-slot", "3"], ["esegui", "--conferma-slot", "3"],
                     ["esegui", "--prova-affari", "--conferma-slot"], ["riscatto", "1", "--conferma-slot", "3"]):
            self.assertIsNone(syncstep._parse(argv))

    def test_affare_needs_the_master_and_a_current_photograph(self):
        self.deal_env(role="slave")
        self.assertEqual(self.run_cmd(SALE + ["--si", "--prova-affari", "--conferma-slot", "3"]), 1)
        self.assertEqual(self.out[-1], synctext.DEAL_NEEDS_MASTER.format(slot=MASTER_SLOT))
        self.deal_env()
        self.save_in_game("slave")                         # the photograph is of an older save
        self.out.clear()
        self.assertEqual(self.run_cmd(SALE + ["--si", "--prova-affari", "--conferma-slot", "3"]), 1)
        self.assertTrue(self.out[-1].startswith("Non ho la fotografia aggiornata"))
        self.assertEqual(self.pair_now(), self.born)

    def test_deal_commands_stop_on_the_hold_of_an_unknown_restore(self):
        detail = appsync.encode_detail((2,), 12)
        self.deal_env(blocked=pair.DEALS_UNKNOWN, blocked_detail=detail)
        held = synctext.blocked(pair.DEALS_UNKNOWN, deal_names(self.cfg), (2,), 12)
        for argv in (SALE + ["--si", "--prova-affari", "--conferma-slot", "3"], ["riscatto", "2", "--si"], ["affare", "annulla", "2", "--si"]):
            with self.subTest(argv=argv):
                self.out.clear()
                self.assertEqual(self.run_cmd(argv), 1)
                self.assertEqual(self.out, [held])
        self.assertEqual(self.pair_now(), self.born)

    def test_affare_annulla(self):
        d, w = ts.a_deal(deals.SALE_AB, "new"), ts.a_deal(deals.SALE_BA, "master_written", number=2)
        self.deal_env(deals_=(d, w), next_deal=5)
        self.assertEqual(self.run_cmd(["affare", "annulla", "2", "--si"]), 1)
        self.assertEqual(self.out, [synctext.cancel_refusal("cancel_not_new", 2)])
        self.out.clear()
        self.assertEqual(self.run_cmd(["affare", "annulla", "7", "--si"]), 1)
        self.assertEqual(self.out, [synctext.cancel_refusal("cancel_unknown", 7)])
        self.out.clear()
        self.assertEqual(self.run_cmd(["affare", "annulla", "1"], ["no"]), 1)
        self.assertEqual(self.pair_now(), self.born)
        self.out.clear()
        self.assertEqual(self.run_cmd(["affare", "annulla", "1", "--si"]), 0)
        names = deal_names(self.cfg)
        self.assertEqual(self.out, [synctext.deal_line(1, "sale_ab", AP, names),
                                    synctext.deal_event("deal_cancelled", 1, AP, names)])
        self.assertEqual((self.pair_now().deals, self.pair_now().next_deal), ((w,), 5))
        self.assertEqual(self.log, [])                     # no game needed
        # a write waiting for its check
        self.deal_env(deals_=(d,), pending=pair.Pending("master", "return_b", "x", 1, 2, None))
        self.out.clear()
        self.assertEqual(self.run_cmd(["affare", "annulla", "1", "--si"]), 1)
        self.assertEqual(self.out, [synctext.cancel_refusal("cancel_pending", 1)])
        self.assertEqual(self.pair_now(), self.born)

    def test_everything_off_affare_records_only_with_prova(self):
        # point 4: without --prova-affari nothing; with it every function in PROBED_DEALS, terms at «No»
        self.assertEqual((proven.DEAL_KINDS, proven.DEAL_TERMS), (frozenset(), frozenset()))
        commands = {
            "sale_ab": SALE,
            "sale_ba": ["affare", "cessione", str(BP), "--costo", "12500", "--ingaggio", "25000", "--anni", "1"],
            "swap": ["affare", "scambio", str(AP), str(BP), "--costo", "-37500", "--ingaggio", "25000", "--anni", "1",
                     "--ingaggio-altro", "25000", "--anni-altro", "2"],
            "loan_ab_1231": ["affare", "prestito", str(AP), "--costo", "12500", "--mesi", "6"],
            "loan_ba_0630": ["affare", "prestito", str(BP), "--costo", "12500", "--mesi", "12"],
        }
        for function, argv in commands.items():
            with self.subTest(function):
                self.deal_env()
                self.out.clear()
                self.assertEqual(self.run_cmd(argv + ["--si"]), 1)
                self.assertEqual(self.out, [synctext.NOT_PROVEN_DEAL])
                self.assertEqual(self.pair_now(), self.born)
                self.out.clear()
                self.assertEqual(self.run_cmd(argv + ["--si", "--prova-affari", "--conferma-slot", "3"]), 0)
                d = self.pair_now().deals[0]
                self.assertEqual((appsync.deal_function(d, (d,)), deals.terms_of(d)), (function, frozenset()))


class DealMutexTest(SyncStepCase):
    """R27: `affare` (every sub-command) and `riscatto` take the mutex and refuse a held or
    unreadable pair file first."""
    MARKED = True                          # a test pair: --prova-affari passes the gate
    COMMANDS = (SALE + ["--si", "--prova-affari", "--conferma-slot", "3"], ["riscatto", "1", "--si"], ["affare", "annulla", "1", "--si"])

    def setUp(self):
        super().setUp()
        self.master, self.slave = map(bytes, ts.deal_pair())
        self.born = self.set_pair(b_digest=overlay.club_digest(self.slave, B),
                                  deals=(ts.a_deal(deals.SALE_AB, "new"),), next_deal=2)
        self.env(self.master, "master", self.slave)

    def test_affare_takes_the_mutex(self):
        for argv in self.COMMANDS:
            with self.subTest(argv=argv):
                seen = []
                real = syncstep._RUN[argv[0]]

                def probe(env, flags, say, ask, clock, real=real):
                    seen.append(self.held)
                    return real(env, flags, say, ask, clock)
                before = self.acquired
                with mock.patch.dict(syncstep._RUN, {argv[0]: probe}):
                    self.run_cmd(argv)
                self.assertEqual((seen, self.acquired, self.held), ([True], before + 1, False))
        self.taken = True
        for argv in self.COMMANDS:
            with self.subTest("taken", argv=argv):
                self.out.clear()
                self.assertEqual(self.run_cmd(argv), 1)
                self.assertEqual(self.out, [syncstep.WINDOW_OPEN])

    def refused(self, text, argv):
        self.env(self.master, "master", self.slave)
        self.out.clear()
        before = pair_t.folder_state(self.root)
        self.assertEqual(self.run_cmd(argv), 1)
        self.assertEqual(self.out, [text])
        self.assertEqual(self.log, [])
        self.assertEqual(pair_t.folder_state(self.root), before)

    def test_affare_refuses_a_held_pair(self):
        with open(self.pair_path + ".rotto", "w", encoding="utf-8") as f:
            f.write("{rotto")
        for argv in self.COMMANDS:
            with self.subTest(argv=argv):
                self.refused(synctext.PAIR_BROKEN, argv)

    def test_affare_refuses_an_unreadable_pair(self):
        text = synctext.PAIR_UNREADABLE.format(detail="[Errno 13] file in uso da un altro processo")
        with pair_t.unreadable(self.pair_path):
            for argv in self.COMMANDS:
                with self.subTest(argv=argv):
                    self.refused(text, argv)
        self.assertEqual(self.pair_now(), self.born)


def tree_state(root):
    """{relative path: bytes} of every file under `root` (None for a folder)."""
    out = {}
    for folder, dirs, files in os.walk(root):
        for name in dirs:
            out[os.path.relpath(os.path.join(folder, name), root)] = None
        for name in files:
            full = os.path.join(folder, name)
            with open(full, "rb") as f:
                out[os.path.relpath(full, root)] = f.read()
    return out


class DealForgetTest(SyncStepCase):
    """Part 14-4 (OPEN-2, the owner's decision of 05/12, option 1): `affare dimentica [--si]`, the
    command-line form of «Dimentica gli affari»: only during the `deals_unknown` hold (R53); the
    mutex and the held-pair refusals as `affare`; only coppia.json changes."""
    DIMENTICA = ["affare", "dimentica", "--si"]

    def setUp(self):
        super().setUp()
        self.master, self.slave = map(bytes, ts.deal_pair("a"))
        self.loan = dl.loan_with_option(deals.LOAN_AB, master_version=12, slave_version=13)
        self.sale = ts.a_deal(deals.SALE_BA, "master_written", number=2, master_version=31)
        self.every = (self.loan, self.sale)
        self.hold()

    def hold(self, **fields):
        fields.setdefault("blocked", pair.DEALS_UNKNOWN)
        fields.setdefault("blocked_detail", appsync.encode_detail((1, 2), None))
        self.born = self.set_pair(deals=self.every, next_deal=5, **fields)
        self.env(self.master, "master", self.slave)
        self.backups.list = lambda: [types.SimpleNamespace(number=n) for n in range(1, 16)]
        self.log.clear()

    def names(self):
        """The names the command uses: the photographs' players (the game is not read)."""
        return deal_names(self.cfg, self.slave)

    def items(self):
        return [(d.number, appsync.deal_function(d, self.every), d.player, d.state) for d in self.every]

    def test_affare_dimentica(self):
        n = self.names()
        question = synctext.forget_question(self.items(), n)
        lines = [synctext.deal_forgotten(*item, n) for item in self.items()]
        before = tree_state(self.root)
        # without --si the question, and «no» changes nothing
        self.assertEqual(self.run_cmd(["affare", "dimentica"], ["no"]), 1)
        self.assertEqual(self.out, [question, restoredump.CANCELLED])
        self.assertEqual(self.prompts, [syncstep.ASK_PROMPT])
        self.assertEqual(tree_state(self.root), before)
        self.out.clear()
        self.assertEqual(self.run_cmd(["affare", "dimentica"], ["sì"]), 0)
        self.assertEqual(self.out, [question] + lines)
        p = self.pair_now()
        self.assertEqual((p.deals, p.blocked, p.next_deal), ((), "", 5))
        self.assertEqual(p.restores, (pair.RestoreMark(15, self.every, None, True, self.every),))
        after = tree_state(self.root)
        self.assertEqual({k for k in set(before) | set(after) if before.get(k) != after.get(k)}, {"coppia.json"})
        self.assertEqual(self.log, [])                      # the game was not read
        self.assert_no_write()
        # twice: refused, nothing changed
        self.out.clear()
        self.assertEqual(self.run_cmd(self.DIMENTICA), 1)
        self.assertEqual(self.out, [synctext.FORGET_NOT_HELD])
        self.assertEqual(tree_state(self.root), after)

    def test_a_stop_on_a_forgotten_deals_player_names_the_forget(self):
        # R87: after the forget, `stato` and `esegui` say the step's `user_clubs_deal` on a player
        # of a forgotten deal with its own text, not «nei menu del gioco» as a fact
        self.assertEqual(self.run_cmd(["affare", "dimentica", "--si"]), 0)
        stop = gate.Finding("user_clubs_deal", gate.STOP, (self.sale.player, ts.B, ts.A))
        fake = steps.Step("none", None, gate.verdict([stop]))
        for command in (["stato"], ["esegui"]):
            with self.subTest(command=command):
                self.out.clear()
                with mock.patch.object(syncstep, "_step", return_value=fake):
                    self.run_cmd(command)
                text = " | ".join(self.out)
                self.assertIn("dell'affare n. 2, che hai fatto dimenticare a DualML", text)
                self.assertNotIn("nei menu del gioco: gli affari", text)

    def test_affare_dimentica_only_during_the_hold(self):
        for name, fields in (("no stop", dict(blocked="", blocked_detail="")),
                             ("another stop", dict(blocked="write_failed",
                                                   blocked_detail=appsync.encode_detail((3,))))):
            with self.subTest(name):
                self.hold(**fields)
                self.out.clear()
                before = tree_state(self.root)
                self.assertEqual(self.run_cmd(self.DIMENTICA), 1)
                self.assertEqual(self.out, [synctext.FORGET_NOT_HELD])
                self.assertEqual(tree_state(self.root), before)
                self.assertEqual(self.log, [])

    def test_affare_dimentica_takes_the_mutex_and_refuses_a_held_pair(self):
        seen = []
        real = syncstep._RUN["affare"]

        def probe(env, flags, say, ask, clock):
            seen.append(self.held)
            return real(env, flags, say, ask, clock)
        with mock.patch.dict(syncstep._RUN, {"affare": probe}):
            self.run_cmd(self.DIMENTICA)
        self.assertEqual((seen, self.acquired, self.held), ([True], 1, False))
        cases = []
        self.hold()
        self.taken = True                                   # the window open (its mutex)
        cases.append(("taken", syncstep.WINDOW_OPEN))
        for name, text in cases:
            with self.subTest(name):
                self.out.clear()
                before = tree_state(self.root)
                self.assertEqual(self.run_cmd(self.DIMENTICA), 1)
                self.assertEqual(self.out, [text])
                self.assertEqual(tree_state(self.root), before)
        self.taken = False
        # a run of the window going on (auto.lock young)
        with open(self.lock, "w", encoding="utf-8") as f:
            f.write("x")
        with mock.patch.object(syncstep, "_young", return_value=True):
            self.out.clear()
            before = tree_state(self.root)
            self.assertEqual(self.run_cmd(self.DIMENTICA), 1)
            self.assertEqual(self.out, [restoredump.AUTO_RUNNING])
            self.assertEqual(tree_state(self.root), before)
        os.remove(self.lock)
        # a pair file set aside, not readable, or made for other settings (F-6: nothing may change)
        self.hold()
        with open(self.pair_path + ".rotto", "w", encoding="utf-8") as f:
            f.write("{rotto")
        self.out.clear()
        before = tree_state(self.root)
        self.assertEqual(self.run_cmd(self.DIMENTICA), 1)
        self.assertEqual(self.out, [synctext.PAIR_BROKEN])
        self.assertEqual(tree_state(self.root), before)
        os.remove(self.pair_path + ".rotto")
        text = synctext.PAIR_UNREADABLE.format(detail="[Errno 13] file in uso da un altro processo")
        with pair_t.unreadable(self.pair_path):
            self.out.clear()
            before = tree_state(self.root)
            self.assertEqual(self.run_cmd(self.DIMENTICA), 1)
            self.assertEqual(self.out, [text])
            self.assertEqual(tree_state(self.root), before)
        other = dataclasses.replace(self.cfg, slave=dataclasses.replace(self.cfg.slave, slot=9))
        self.hold(binding=pair.binding_of(other))
        self.out.clear()
        before = tree_state(self.root)
        self.assertEqual(self.run_cmd(self.DIMENTICA), 1)
        self.assertEqual(self.out, [synctext.binding_hold(("slots",), pair.binding_of(other), self.cfg)])
        self.assertEqual(tree_state(self.root), before)
        self.assertEqual(self.pair_now().blocked, pair.DEALS_UNKNOWN)

    def test_copies_not_listed_or_pair_not_written(self):
        def unreadable():
            raise fileio.Unreadable("meta.json")
        self.backups.list = unreadable
        before = tree_state(self.root)
        self.assertEqual(self.run_cmd(self.DIMENTICA), 1)
        self.assertEqual(self.out[-1], synctext.FORGET_NO_LIST.format(again=synctext.AGAIN_COMMAND))
        self.assertEqual(tree_state(self.root), before)
        self.hold()
        self.out.clear()
        before = tree_state(self.root)
        with fio.held("coppia.json"):
            self.assertEqual(self.run_cmd(self.DIMENTICA), 1)
        self.assertEqual(self.out[-1], synctext.forget_not_written(fileio.Busy(self.pair_path),
                                                                   synctext.AGAIN_COMMAND))
        self.assertEqual(tree_state(self.root), before)
        self.assertEqual(self.pair_now().blocked, pair.DEALS_UNKNOWN)

    def test_usage(self):
        self.assertEqual(syncstep._parse(["affare", "dimentica"]), ("affare", frozenset({"@sub=dimentica"})))
        self.assertEqual(syncstep._parse(["affare", "dimentica", "--si"]),
                         ("affare", frozenset({"@sub=dimentica", "--si"})))
        for argv in (["affare", "dimentica", "1"], ["affare", "dimentica", "--prova-affari"],
                     ["affare", "dimentica", "--si", "--si"], ["affare", "dimentica", "--conferma-slot", "3"]):
            with self.subTest(argv=argv):
                self.out.clear()
                self.assertEqual(self.run_cmd(argv), 2)
                self.assertEqual(self.out, [syncstep.USAGE])
        self.assertIn("| affare dimentica [--si] |", syncstep.USAGE)


class DealEseguiTest(SyncStepCase):
    MARKED = True                          # a test pair: --prova-affari passes the gate

    def ready(self, deal, owner=None, kinds=None):
        self.master, self.slave = map(bytes, ts.deal_pair(owner))
        every = deal if isinstance(deal, tuple) else (deal,)
        self.set_pair(b_digest=overlay.club_digest(self.slave, B), deals=every, next_deal=9)
        self.env(self.master, "master", self.slave)
        self.names = deal_names(self.cfg, self.master, self.slave)

    def test_esegui_writes_a_deal_off_only_with_prova_affari(self):
        d = ts.a_deal(deals.SALE_BA, "new")
        self.ready(d)
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertEqual(self.out[-2:], [synctext.deal_line(1, "sale_ba", BP, self.names),
                                         synctext.NOT_PROVEN_DEAL])
        self.assert_no_write()
        self.ready(d)
        self.out.clear()
        self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-affari", "--conferma-slot", "3"]), 0)
        self.assertEqual(self.game.memory[BASE], bytes(deals.master_side(self.master, self.slave, A, B, d)))
        # with the function on, no flag needed
        self.ready(d)
        self.out.clear()
        with mock.patch.object(proven, "DEAL_KINDS", frozenset({"sale_ba"})):
            self.assertEqual(self.run_cmd(["esegui", "--si"]), 0)
        self.assertFalse(prova_said(self.out))

    def test_esegui_prova_affari_refuses_a_function_not_probed(self):
        loan, option = ts.option_deals("a")
        self.ready((loan, option), "a")
        with mock.patch.object(proven, "PROBED_DEALS", proven.PROBED_DEALS - {"option_owner_a"}):
            self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-affari", "--conferma-slot", "3"]), 1)
        self.assertEqual(self.out[-2:], [synctext.deal_line(2, "option_owner_a", AP, self.names),
                                         synctext.NOT_PROBED])
        self.assert_no_write()
        # a term set: refused with --prova-affari (R64 OPEN-12)
        self.ready(ts.a_deal(deals.SALE_AB, "new", bonus_win=3))
        self.out.clear()
        self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-affari", "--conferma-slot", "3"]), 1)
        self.assertEqual(self.out[-1], synctext.deal_refusal("term_not_proven", self.names, ("bonus_win",)))
        self.assert_no_write()

    def test_esegui_says_the_market_row_and_its_detail(self):
        d = ts.a_deal(deals.SALE_BA, "new")
        self.ready(d)
        block = bytes(deals.master_side(self.master, self.slave, A, B, d))
        rows = [(31, (77, 9001), (dl.B_SLOT, BP))]
        with mock.patch.object(usertables, "overwritten_market_rows", return_value=rows) as found:
            self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-affari", "--conferma-slot", "3"]), 0)
        found.assert_called_once_with(self.master, block, A)
        i = self.out.index(synctext.market_row_overwritten("A", 9001, BP, self.names))
        self.assertEqual(self.out[i + 1:], [syncstep.MARKET_DETAIL % (31, 77, 9001), syncstep.SAVE_NOW % MASTER_SLOT])
        self.assertEqual(syncstep.MARKET_DETAIL % (31, 77, 9001), "Dettaglio tecnico: riga 31, slot 77, id 9001.")

    def test_esegui_delivers_a_written_deal_whatever_the_switch(self):
        after, slave, d, every = ts.written_pair(deals.SALE_AB)
        self.set_pair(b_digest=overlay.club_digest(slave, B), deals=tuple(every), next_deal=2)
        self.env(slave, "slave", after)
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 0)
        names = deal_names(self.cfg, slave, after)
        received = gate.Finding("deal_received", gate.NOTE, (1, "sale_ab", AP))
        self.assertIn(syncstep.FINDING_LINE % ("nota", "deal_received", synctext.finding(received, names)), self.out)
        self.assertEqual(self.pair_now().pending.recipe, "loop_slave")

    def test_prova_passi_never_rebuilds_a_delivery(self):
        # --prova-passi-6-7 reruns the loop without `slave_side`: never over a deal to deliver
        after, slave, d, every = ts.written_pair(deals.SALE_AB)
        kept = steps.Step("loop_slave", None, gate.verdict(
            [gate.Finding("result_not_returned", gate.STOP, (3684,))]))
        with mock.patch.object(steps, "slave_step", return_value=kept), \
                mock.patch.object(transplant, "loop_slave", side_effect=AssertionError("rebuilt")):
            self.assertIs(syncstep.prova_slave_step(after, slave, A, B, "x", None, pending_deals=every), kept)
            with self.assertRaises(AssertionError):           # without a deal the shortcut runs
                syncstep.prova_slave_step(after, slave, A, B, "x", None, pending_deals=())

    def test_stato_and_esegui_show_loan_differs_and_deal_waits_ai_moves(self):
        loan = dataclasses.replace(ts.option_deals("a")[0], state="done")
        master, slave = map(bytes, ts.deal_pair("a"))
        s = bytearray(slave)
        p = layout.player_off(dl.A_SLOT)
        s[p + layout.PLAYER_LOAN_FLAG] = 0
        s[p + layout.PLAYER_LOAN_END:p + layout.PLAYER_LOAN_END + 4] = layout.LOAN_END_NONE
        slave = bytes(s)
        self.set_pair(b_digest=overlay.club_digest(slave, B), deals=(loan,), next_deal=2)
        self.env(master, "master", slave)
        names = deal_names(self.cfg, master, slave)
        differs = gate.Finding("loan_differs", gate.STOP, (AP, A))
        line = syncstep.FINDING_LINE % ("stop", "loan_differs", synctext.finding(differs, names))
        for argv in (["stato"], ["esegui", "--si"]):
            with self.subTest(argv=argv):
                self.out.clear()
                self.run_cmd(argv)
                self.assertIn(line, self.out)
        self.assert_no_write()
        # a written deal and the master's AI moves on B at the same date (R66 (3))
        after, slave, d, every = ts.written_pair(deals.SALE_AB)
        self.set_pair(b_digest=overlay.club_digest(slave, B), deals=tuple(every), next_deal=2)
        self.env(after, "master", slave)
        names = deal_names(self.cfg, after, slave)
        waits = gate.Finding("deal_waits_ai_moves", gate.STOP, (1, 2))
        moves = (ts.aimoves.AiMove(dl.B_SLOT + 3, BP + 3, "departure", C, B),
                 ts.aimoves.AiMove(dl.B_SLOT + 4, BP + 4, "departure", C, B))
        for argv in (["stato"], ["esegui", "--si"]):
            with self.subTest(argv=argv):
                self.out.clear()
                with mock.patch.object(ts.aimoves, "classify", return_value=(moves, ())):
                    self.run_cmd(argv)
                self.assertIn(syncstep.FINDING_LINE % ("stop", "deal_waits_ai_moves", synctext.finding(waits, names)),
                              self.out)
        self.assert_no_write()


class DealStatoTest(SyncStepCase):
    def test_stato_lists_the_deals_and_the_warning(self):
        master, slave = ts.deal_pair("a")
        for block in (master, slave):
            syncfake.set_date(block, D(2026, 12, 15))          # 16 days before the loan's end
        master, slave = bytes(master), bytes(slave)
        loan = dl.loan_with_option(deals.LOAN_AB)
        sale = ts.a_deal(deals.SALE_BA, "new", number=3)
        self.set_pair(b_digest=overlay.club_digest(slave, B), deals=(sale, loan), next_deal=4)
        self.env(master, "master", slave)
        self.assertEqual(self.run_cmd(["stato"]), 0)
        names = deal_names(self.cfg, master, slave)
        i = self.out.index(syncstep.DEALS_HEADER)
        self.assertEqual(self.out[i:i + 3], [
            syncstep.DEALS_HEADER,
            "  n. 1 %s, %s: fatto" % (synctext.function_name("loan_ab_1231", names), names.player(AP)),
            "  n. 3 %s, %s: registrato" % (synctext.function_name("sale_ba", names), names.player(BP))])
        move = giro.next_move(master, slave, A, B, overlay.club_digest(slave, B), pending_deals=(sale, loan))
        self.assertEqual(move.warning, "option_due")
        self.assertIn(synctext.warning(move, names), self.out)
        self.assertIn("con diritto di riscatto finisce il 31/12/2026", synctext.warning(move, names))
        # the new reasons and blocked codes of the deals: the deal's date passed (R64 OPEN-7)
        self.assertIn(syncstep.MOVE_BLOCKED % synctext.reason(move, names), self.out)
        self.assertEqual(move.blocked, "deal_date_passed")


class DealVerificaTest(SyncStepCase):
    """Ruling R39 in `verifica`: the same moves as the window's check."""

    def ready(self, role, before, written, other, deals_, recipe, live=None):
        self.dumps = predump.PreDumpStore(os.path.join(self.root, "predump"))
        number = self.dumps.save(role, A if role == "master" else B, "x", before,
                                 blockmap.current_date(before)).number
        self.pending = pair.Pending(role, recipe, self.written.save(written), number, VERSION, "step-digest")
        self.born = self.set_pair(b_digest="old", pending=self.pending, deals=tuple(deals_), next_deal=9)
        self.env(ts.noisy(written, [layout.POINTER[0] + 2]) if live is None else live, role, other,
                 predumps=self.dumps)
        return ts.noisy(written, [layout.POINTER[0] + 2]) if live is None else live

    def test_verifica_moves_the_states(self):
        master, slave = map(bytes, ts.deal_pair())
        low, high = ts.a_deal(deals.SALE_AB, "new", number=2), ts.a_deal(deals.SALE_BA, "new", number=5)
        written = bytes(deals.master_side(master, slave, A, B, low))
        live = self.ready("master", master, written, slave, (high, low), "deal")
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assertEqual(self.pair_now().deals, (high, dataclasses.replace(
            low, state="master_written", master_version=VERSION, master_digest="step-digest")))
        self.assertIn(synctext.deal_event("deal_master_written", 2, AP, deal_names(self.cfg, live)), self.out)
        self.assertEqual(self.out[-1], synctext.VERIFIED)

    def test_verifica_delivery_moves_every_master_written_deal(self):
        master, slave = map(bytes, ts.deal_pair("a"))
        loan, option = ts.option_deals("a", "master_written")
        sale = ts.a_deal(deals.SALE_BA, "master_written", number=3)
        written = bytes(bytearray(slave[:-1]) + b"\x01")
        live = self.ready("slave", slave, written, master, (loan, option, sale), "loop_slave")
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assertEqual([(x.number, x.state, x.slave_version) for x in self.pair_now().deals],
                         [(1, "exercised", None), (2, "done", VERSION), (3, "done", VERSION)])
        n = deal_names(self.cfg, live)
        for line in (synctext.deal_event("deal_exercised", 1, AP, n, "B"), synctext.deal_event("deal_done", 2, AP, n),
                     synctext.deal_event("deal_done", 3, BP, n)):
            self.assertIn(line, self.out)

    def test_verifica_lost_differs_and_failed_move_no_deal(self):
        master, slave = map(bytes, ts.deal_pair())
        d = ts.a_deal(deals.SALE_AB, "new")
        written = bytes(deals.master_side(master, slave, A, B, d))
        for name, live in (("lost", ts.noisy(master, [layout.POINTER[0] + 2])),
                           ("differs", ts.noisy(written, [layout.POINTER[0] + 2, layout.club_off(C) + 0x40])),
                           ("not reloaded", written)):
            with self.subTest(name):
                self.ready("master", master, written, slave, (d,), "deal", live=live)
                self.assertEqual(self.run_cmd(["verifica"]), 1)
                self.assertEqual(self.pair_now().deals, (d,))
        with self.subTest("a deal write with no new deal"):
            self.ready("master", master, written, slave, (), "deal")
            self.out.clear()
            self.assertEqual(self.run_cmd(["verifica"]), 1)
            self.assertEqual(self.pair_now(), self.born)
            self.assertTrue(self.out[-1].startswith("Sincronizzazione non possibile"))

    def test_verifica_ended_and_waits_without_the_photograph(self):
        master, slave = map(bytes, ts.deal_pair())
        loan = dataclasses.replace(dl.loan_with_option(deals.LOAN_BA), option_fee=None)
        written = bytes(bytearray(master[:-1]) + b"\x01")
        live = self.ready("master", master, written, slave, (loan,), "return_b")
        seen = []

        def state(m, s, deal):
            seen.append((m, s, deal))
            return "ended"
        with mock.patch.object(deals, "loan_state", side_effect=state):
            self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assertEqual(seen, [(live, slave, loan)])
        self.assertEqual(self.pair_now().deals, (dataclasses.replace(loan, state="ended"),))
        self.assertIn(synctext.deal_event("deal_ended", 1, BP, deal_names(self.cfg, live), "B"), self.out)
        # no current photograph of the other world: no change
        self.ready("master", master, written, slave, (loan,), "return_b")
        self.save_in_game("slave")
        with mock.patch.object(deals, "loan_state", side_effect=AssertionError("read")):
            self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assertEqual(self.pair_now().deals, (loan,))



class DealFixRoundTest(SyncStepCase):
    """R74 (1) and (3) in `syncstep`."""
    MARKED = True                          # a test pair: --prova-affari passes the gate

    def test_esegui_stops_plainly_when_club_a_has_no_place(self):
        master, slave = map(bytes, ts.deal_pair())
        filled = bytearray(master)
        dl.fill_table(filled)
        filled = bytes(filled)
        self.set_pair(b_digest=overlay.club_digest(slave, B), deals=(ts.a_deal(deals.SALE_BA, "new"),), next_deal=2)
        self.env(filled, "master", slave)
        self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-affari", "--conferma-slot", "3"]), 1)
        want = synctext.deal_write_refusal("table_full", deal_names(self.cfg, filled, slave), 1, "A", ("table",))
        self.assertEqual(self.out[-1], want)
        self.assert_no_write()

    def test_esegui_prova_passi_delivers_a_written_deal(self):
        # R74 (3): the --prova-passi-6-7 step gets the pair's deals (the product step, delivered)
        after, slave, d, every = ts.written_pair(deals.SALE_AB)
        self.set_pair(b_digest=overlay.club_digest(slave, B), deals=tuple(every), next_deal=2)
        self.env(slave, "slave", after)
        self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-passi-6-7"]), 0)
        names = deal_names(self.cfg, slave, after)
        received = gate.Finding("deal_received", gate.NOTE, (1, "sale_ab", AP))
        self.assertIn(syncstep.FINDING_LINE % ("nota", "deal_received", synctext.finding(received, names)), self.out)
        self.assertEqual(len(self.game.writes), 1)

    def test_misura_computes_with_the_deals(self):
        after, slave, d, every = ts.written_pair(deals.SALE_AB)
        p = self.set_pair(b_digest=overlay.club_digest(slave, B), deals=tuple(every), next_deal=2)
        self.env(slave, "slave", after)
        real_move, real_step = giro.next_move, steps.slave_step
        seen = []

        def move(*args, **kw):
            seen.append(("giro", kw.get("pending_deals")))
            return real_move(*args, **kw)

        def step(*args, **kw):
            seen.append(("step", kw.get("pending_deals")))
            return real_step(*args, **kw)
        with mock.patch.object(giro, "next_move", side_effect=move),                 mock.patch.object(steps, "slave_step", side_effect=step):
            self.assertIsNotNone(syncstep._measure_compute(self.e, "slave", slave, p))
        self.assertEqual(seen, [("giro", p.deals), ("step", p.deals)])



class ProvaAffariOtherStepsTest(SyncStepCase):
    """`--prova-affari` on a step that is not the master's deal write: no question, no
    warning (re-review of f6d0aa3)."""
    MARKED = True                          # a test pair: --prova-affari passes the gate

    def runs_as_without_the_flag(self):
        self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-affari"]), 0)
        self.assertEqual(self.prompts, [])
        self.assertFalse(prova_said(self.out))
        self.assertNotIn(syncstep.PROVA_SLOT_WRONG % MASTER_SLOT, self.out)
        self.assertEqual(len(self.game.writes), 1)

    def test_a_slave_delivery(self):
        after, slave, d, every = ts.written_pair(deals.SALE_AB)
        self.set_pair(b_digest=overlay.club_digest(slave, B), deals=tuple(every), next_deal=2)
        self.env(slave, "slave", after)
        self.runs_as_without_the_flag()
        self.assertEqual(self.pair_now().pending.recipe, "loop_slave")

    def test_a_master_step_that_is_no_deal(self):
        master, slave = master_go()
        self.set_pair()
        self.env(master, "master", slave)
        self.runs_as_without_the_flag()
        self.assertEqual(self.pair_now().pending.recipe, "return_b")

    def test_the_masters_deal_write_asks(self):
        master, slave = map(bytes, ts.deal_pair())
        self.set_pair(b_digest=overlay.club_digest(slave, B), deals=(ts.a_deal(deals.SALE_AB, "new"),), next_deal=2)
        self.env(master, "master", slave)
        self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-affari"], ["3"]), 0)
        self.assertEqual(self.prompts, [syncstep.PROVA_SLOT_PROMPT])
        self.assertIn(syncstep.PROVA_AFFARI_WRITE % (MASTER_SLOT, "A", SLAVE_SLOT, "B"), self.out)


class SameRulesTest(SyncStepCase):
    """R76 (W-B items 2 and 3; review B m-5, m-6): `esegui` asks the turn rule's deal rows and
    says their stops with the window's texts; `stato` shows the R42 / R74 stops the window
    shows; the sync layer's new codes of W-A through synctext; a stopped pair is told its stop
    by the deal commands."""
    F = D(2026, 12, 31)

    def deal_worlds(self, deals_, live="master", worlds=None, digest=None):
        master, slave = worlds or tuple(map(bytes, ts.deal_pair()))
        self.set_pair(b_digest=digest or overlay.club_digest(slave, B), deals=tuple(deals_),
                      next_deal=max((d.number for d in deals_), default=0) + 1)
        self.env(master if live == "master" else slave, live, slave if live == "master" else master)
        return master, slave, deal_names(self.cfg, master, slave)

    def test_esegui_a_new_deal_whose_date_passed(self):
        d = ts.a_deal(deals.SALE_BA, "new", date=D(2026, 7, 31))
        master, slave, names = self.deal_worlds((d,))
        with mock.patch.object(proven, "DEAL_KINDS", frozenset({"sale_ba"})):
            self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        want = synctext.blocked("deal_date_passed", names, (1, D(2026, 7, 31), "master"))
        self.assertEqual(self.out[-1], syncstep.MOVE_BLOCKED % want)
        # 6366d0d: the master's step, its technical `sync_error` ("deal date")
        self.assertFalse([line for line in self.out if "Dettaglio tecnico" in line])
        self.assert_no_write()

    def test_esegui_a_slave_changed_after_the_master_write(self):
        after, slave, d, every = ts.written_pair(deals.SALE_AB)
        d = dataclasses.replace(d, master_version=12)
        self.deal_worlds((d,), "slave", (after, slave), digest="ff" * 32)
        names = deal_names(self.cfg, after, slave)
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        want = synctext.blocked("deal_slave_changed", names, (1, 12))
        self.assertEqual(self.out[-1], syncstep.MOVE_BLOCKED % want)
        # 6366d0d: `b_not_returned` («prima il ritorno nella master»), a loop: the master's
        # step gives no digest
        self.assertFalse([line for line in self.out if "b_not_returned" in line])
        self.assert_no_write()

    def test_esegui_a_deal_to_write_from_the_slave(self):
        master, slave, names = self.deal_worlds((ts.a_deal(deals.SALE_AB, "new"),), "slave")
        self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        move = giro.next_move(master, slave, A, B, overlay.club_digest(slave, B),
                              pending_deals=(ts.a_deal(deals.SALE_AB, "new"),))
        self.assertEqual((move.world, move.reason), ("master", "deal_to_write"))
        self.assertEqual(self.out[-1], syncstep.MOVE_LINE % ("master", synctext.reason(move, names)))
        self.assert_no_write()

    def test_esegui_and_stato_say_every_blocked_deal_row(self):
        master, slave, names = self.deal_worlds(())
        for code, data in (("loan_not_ended", (1, AP, D(2026, 12, 31))), ("deal_needs_same_date", (1, 12)),
                           ("deal_slave_changed", (1, 12)), ("deal_date_passed", (1, D(2026, 7, 31), "slave"))):
            move = giro.Move("master", "", False, None, None, code, data)
            want = syncstep.MOVE_BLOCKED % synctext.blocked(code, names, data)
            for argv in (["esegui", "--si"], ["stato"]):
                with self.subTest(code=code, argv=argv):
                    self.out.clear()
                    with mock.patch.object(giro, "next_move", return_value=move):
                        self.run_cmd(argv)
                    self.assertIn(want, self.out)
                    self.assertFalse([line for line in self.out if "Sincronizzazione non possibile" in line])
        self.assertEqual(syncstep.MOVE_BLOCKED % synctext.blocked("deal_needs_same_date", names, (1, 12)),
                         "Turno: fermo. " + SyncCodesText.SAME_DATE)
        self.assert_no_write()

    def test_stato_shows_the_window_switch_and_table_stops(self):
        d = ts.a_deal(deals.SALE_BA, "new")
        master, slave, names = self.deal_worlds((d,))
        self.assertEqual(self.run_cmd(["stato"]), 0)
        # R42: the function off - the window's stop takes the turn's place (6366d0d: the turn
        # line and «deal, N intervalli» for a deal the window may not write)
        want = synctext.deal_not_proven_step(1, "sale_ba", names)
        self.assertIn(syncstep.MOVE_BLOCKED % want, self.out)
        self.assertFalse([line for line in self.out if line.startswith("Turno: master.")])
        # R74 (1): with the function on, club A's tables without a place
        self.out.clear()
        refused = synctext.deal_write_refusal("table_full", names, 1, "A", ("full",))
        with mock.patch.object(proven, "DEAL_KINDS", frozenset({"sale_ba"})), \
                mock.patch.object(appsync, "deal_table_stop", return_value=refused) as table:
            self.assertEqual(self.run_cmd(["stato"]), 0)
        step = table.call_args.args[0]
        self.assertEqual((step.recipe, table.call_args.args[1:]),
                         (steps.DEAL, ("master", master, slave, (d,), A, B, names)))
        self.assertIn(syncstep.MOVE_BLOCKED % refused, self.out)
        self.assertFalse([line for line in self.out if line.startswith("Turno: master.")])
        self.assert_no_write()

    def test_the_new_codes_of_the_sync_layer(self):
        master, slave, names = self.deal_worlds(())
        boundary = giro.Move("slave", "boundary", True, None, None, data=(self.F,))
        cases = (
            ("master", "master_step", gate.Finding("slave_day_first", gate.NOTE, (self.F,)), SyncCodesText.DAY_FIRST),
            ("slave", "slave_step", gate.Finding("slave_lives_day", gate.NOTE, (self.F,)), SyncCodesText.LIVES_DAY),
            ("slave", "slave_step", gate.Finding("deal_not_in_master", gate.STOP, (1, 12)), SyncCodesText.NOT_IN_MASTER))
        for role, function, finding, text in cases:
            step = steps.Step(steps.NONE if finding.kind == gate.NOTE else steps.LOOP_SLAVE, None,
                              gate.verdict([finding]))
            self.env(master if role == "master" else slave, role, slave if role == "master" else master)
            for argv in (["stato"], ["esegui", "--si"]):
                with self.subTest(code=finding.code, argv=argv):
                    self.out.clear()
                    with mock.patch.object(giro, "next_move", return_value=boundary), \
                            mock.patch.object(steps, function, return_value=step):
                        self.run_cmd(argv)
                    kind = "nota" if finding.kind == gate.NOTE else "stop"
                    self.assertIn(syncstep.FINDING_LINE % (kind, finding.code, text), self.out)
        self.assert_no_write()

    def test_a_stopped_pair_is_told_its_stop_by_the_deal_commands(self):
        # m-5: never «C'è ancora un passaggio da finire: prima «Esegui passaggio»», which only
        # shows the stop again
        master, slave = map(bytes, ts.deal_pair())
        self.set_pair(b_digest=overlay.club_digest(slave, B), blocked="write_failed",
                      blocked_detail=appsync.encode_detail((MASTER_SLOT,)))
        self.env(master, "master", slave)
        stop = synctext.blocked("write_failed", deal_names(self.cfg, master, slave), (MASTER_SLOT,))
        self.assertEqual(self.run_cmd(SALE + ["--si"]), 1)
        self.assertIn(stop, self.out)
        self.assertNotIn(synctext.deal_refusal("pair_busy", deal_names(self.cfg)), self.out)
        self.assert_no_write()


class SyncCodesText:
    """The literal texts of the W-A codes (synctext; the same in both front ends)."""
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


if __name__ == "__main__":
    unittest.main()


# -- F-6 (ruling R82): the pair bound to the folder, the slots and the clubs it was made for ----
class BindingStepTest(SyncStepCase):
    """Every command compares the pair's binding with the settings: a difference is a plain
    stop that changes nothing; an old pair file takes the settings once; missing settings
    next to a pair stop the command."""
    WRITERS = PairHoldTest.WRITERS + (["affare", "annulla", "1", "--si"], ["riscatto", "1", "--si"])

    def setUp(self):
        super().setUp()
        self.master, self.slave = slave_go()
        self.set_pair(b_digest=overlay.club_digest(self.slave, B), binding=None)   # before F-6
        self.env(self.slave, "slave", self.master)

    def binding(self, **over):
        c = self.cfg
        b = {"save_dir": os.path.abspath(c.save_dir), "master_slot": c.master.slot,
             "slave_slot": c.slave.slot, "master_file": backups.slot_filename(c.master.slot),
             "slave_file": backups.slot_filename(c.slave.slot), "master_club": A, "slave_club": B,
             "master_name": "A", "slave_name": "B"}
        b.update(over)
        return b

    def bind(self, **over):
        import json
        with open(self.pair_path, encoding="utf-8") as f:
            raw = json.load(f)
        raw["binding"] = self.binding(**over)
        with open(self.pair_path, "w", encoding="utf-8") as f:
            json.dump(raw, f)

    def raw(self):
        import json
        with open(self.pair_path, encoding="utf-8") as f:
            return json.load(f)

    def test_every_command_holds_on_a_pair_made_for_other_slots(self):
        over = {"slave_slot": 9, "slave_file": "ML00000008"}
        self.bind(**over)
        text = synctext.binding_hold(("slots",), pair.Binding(**self.binding(**over)), self.cfg)
        for argv in self.WRITERS:
            with self.subTest(argv=argv):
                PairHoldTest.refused(self, text, argv)

    def test_stato_tells_the_hold_and_no_pair(self):
        over = {"save_dir": os.path.join(self.root, "altra")}
        self.bind(**over)
        before = pair_t.folder_state(self.root)
        self.assertEqual(self.run_cmd(["stato"]), 0)
        self.assertEqual(self.out, [
            synctext.binding_hold(("folder",), pair.Binding(**self.binding(**over)), self.cfg),
            syncstep.IN_GAME % ("slave", "B", "25/08/2026"),
            syncstep.PHOTO_LINE % ("master", "A", "25/08/2026")])
        self.assertEqual(pair_t.folder_state(self.root), before)

    def test_an_old_pair_file_takes_the_settings_once(self):
        self.assertIsNone(self.raw().get("binding"))
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        adopted = synctext.binding_adopted(pair.Binding(**self.binding()))
        self.assertEqual(self.out, [adopted, syncstep.NO_PENDING])
        self.assertEqual(self.raw()["binding"], self.binding())
        self.out.clear()
        self.assertEqual(self.run_cmd(["verifica"]), 1)
        self.assertEqual(self.out, [syncstep.NO_PENDING])
        # `stato` reads only: it never writes the adoption
        os.remove(self.pair_path)
        self.set_pair(b_digest=overlay.club_digest(self.slave, B), binding=None)   # before F-6
        self.out.clear()
        self.run_cmd(["stato"])
        self.assertIsNone(self.raw().get("binding"))
        self.assertNotIn(adopted, self.out)

    def test_a_new_pair_is_written_with_the_binding(self):
        os.remove(self.pair_path)
        p = syncstep._load(self.e, self.out.append)
        self.assertEqual(p, pair.Pair())
        self.assertEqual(p.binding, pair.Binding(**self.binding()))

    def test_missing_settings_next_to_a_pair_stop_the_command(self):
        app_dir = os.path.join(self.root, "programma")
        os.makedirs(app_dir)
        with open(os.path.join(app_dir, "coppia.json"), "w") as f:
            f.write("{}")
        out = []
        with mock.patch.object(syncstep, "CFG_PATH", os.path.join(app_dir, "dualml.json")), \
                mock.patch.object(syncstep, "APP_DIR", app_dir), \
                mock.patch.object(syncstep.monitor, "Monitor") as mon, \
                mock.patch("builtins.print", side_effect=out.append):
            self.assertEqual(syncstep.main(["stato"]), 1)
        mon.assert_not_called()                       # nothing started on the default slots
        self.assertEqual(out, [synctext.CONFIG_MISSING.format(again=synctext.AGAIN_COMMAND)])


# ---------------------------------------------------------------- the "coppia di prova" marker

PROVA_FLAGS = ["--si", "--prova-affari", "--conferma-slot", "3"]
SWAP = ["affare", "scambio", str(AP), str(BP), "--costo", "-37500", "--ingaggio", "25000", "--anni", "1",
        "--ingaggio-altro", "25000", "--anni-altro", "2"]
LOAN = ["affare", "prestito", str(AP), "--costo", "12500", "--mesi", "6"]


class ProvaCaseMixin:
    """Helpers of the marker's tests (no test of its own)."""

    def here(self):
        return os.path.dirname(os.path.abspath(self.pair_path))

    def seeded(self, pair_dir=None, cfg=None, **fields):
        """A pair as a seed script writes it, for DualML's folder `pair_dir` (default: this one)."""
        base = dict(a=A, b=B, born=True, born_on=D(2026, 8, 1))
        base.update(fields)
        return pair.seeded_prova_pair(cfg or self.cfg, pair_dir or self.here(), "seed_prova.py",
                                      D(2026, 12, 5), **base)

    def file_bytes(self):
        with open(self.pair_path, "rb") as f:
            return f.read()


class ProvaGateTest(ProvaCaseMixin, SyncStepCase):
    """B1, B3, B12: `--prova-affari` only on a test pair; the gate before the game is read."""
    deal_env = DealCommandTest.deal_env

    def refused_unmarked(self, argv):
        before = pair_t.folder_state(self.root)
        self.log.clear()
        self.out.clear()
        self.prompts.clear()
        self.assertEqual(self.run_cmd(argv, ["3"]), 1)
        flag = next(f for f in argv if f in syncstep._GATED)
        self.assertEqual(self.out, [synctext.TEST_NOT_MARKED.format(flag=flag)])   # names the flag refused
        self.assertEqual(self.prompts, [])                  # no slot asked
        self.assertEqual(self.log, [])                      # no poll, no game read
        self.assert_no_write()
        self.assertFalse(prova_said(self.out))
        self.assertEqual(pair_t.folder_state(self.root), before)

    def test_b1_prova_affari_refused_on_an_unmarked_pair(self):
        cases = {
            "esegui, the master's deal write": (
                lambda: self.deal_env(deals_=(ts.a_deal(deals.SALE_AB, "new"),)), ["esegui"] + PROVA_FLAGS),
            "affare cessione": (lambda: self.deal_env(), SALE + PROVA_FLAGS),
            "affare scambio": (lambda: self.deal_env(), SWAP + PROVA_FLAGS),
            "affare prestito": (lambda: self.deal_env(), LOAN + PROVA_FLAGS),
            "riscatto": (lambda: self.deal_env("b", (dl.loan_with_option(deals.LOAN_BA),)),
                         ["riscatto", "1"] + PROVA_FLAGS),
        }
        for name, (ready, argv) in cases.items():
            with self.subTest(name):
                ready()
                self.refused_unmarked(argv)
        with self.subTest("esegui, a master step that is no deal"):
            master, slave = master_go()
            self.set_pair()
            self.env(master, "master", slave)
            self.refused_unmarked(["esegui", "--si", "--prova-affari"])
        with self.subTest("esegui, a slave delivery"):
            after, slave, _d, every = ts.written_pair(deals.SALE_AB)
            self.set_pair(b_digest=overlay.club_digest(slave, B), deals=tuple(every), next_deal=2)
            self.env(slave, "slave", after)
            self.refused_unmarked(["esegui", "--si", "--prova-affari"])

    def test_b3_the_gate_comes_before_not_born(self):
        master, slave = slave_go()
        self.env(slave, "slave", master)
        self.refused_unmarked(["esegui", "--si", "--prova-affari"])        # no pair at all
        # a test pair not born yet: the gate lets it through, NOT_BORN as before
        pair.save(self.seeded(born=False, born_on=None, birth_stage="slave_done"), self.pair_path)
        self.out.clear()
        self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-affari"]), 1)
        self.assertEqual(self.out, [syncstep.NOT_BORN])         # no new line on a valid test pair

    def test_b2_the_gate_checks_the_place_again(self):
        # defensive: a held pair never reaches it, but a direct call still refuses a mark
        # that does not fit, and lets a valid one and a run without a gated flag through
        self.env(slave_go()[1], "slave")
        gated = frozenset({syncstep.PROVA_AFFARI_FLAG})
        elsewhere = self.seeded(pair_dir=os.path.join(self.root, "altra"))
        self.assertFalse(syncstep._gate_ok(elsewhere, gated, self.e, self.out.append))
        self.assertEqual(self.out, [synctext.TEST_NOT_MARKED.format(flag=syncstep.PROVA_AFFARI_FLAG)])
        self.out.clear()
        self.assertTrue(syncstep._gate_ok(self.seeded(), gated, self.e, self.out.append))
        self.assertTrue(syncstep._gate_ok(pair.Pair(), frozenset({"--si"}), self.e, self.out.append))
        self.assertEqual(self.out, [])

    def test_m2_a_future_command_that_forgets_the_gate_fails_closed(self):
        # F-8 (marker review m-2): the gate runs once for every command whose flags meet _GATED,
        # right after the pair is read (`_guarded`): a new command that takes --prova-affari and
        # never calls `_gate_ok` is still refused on a pair that is not a valid test pair; a
        # command that takes no mutex is refused with a gated flag at all
        master, slave = slave_go()
        body = mock.Mock(return_value=0)
        argv = ["nuovo", syncstep.PROVA_AFFARI_FLAG]
        with mock.patch.dict(syncstep._COMMANDS, {"nuovo": (syncstep.PROVA_AFFARI_FLAG,)}), \
                mock.patch.dict(syncstep._RUN, {"nuovo": body}):
            for read_only in (False, True):
                with self.subTest(read_only=read_only), \
                        mock.patch.object(syncstep, "_READ_ONLY",
                                          syncstep._READ_ONLY | ({"nuovo"} if read_only else set())):
                    self.set_pair(b_digest=overlay.club_digest(slave, B))
                    self.env(slave, "slave", master)
                    self.refused_unmarked(argv)
                    body.assert_not_called()
            # a valid test pair: the command runs
            pair.save(self.seeded(), self.pair_path)
            self.env(slave, "slave", master)
            self.out.clear()
            self.assertEqual(self.run_cmd(argv), 0)
            body.assert_called_once()
            self.assertEqual(self.out, [])

    def test_m2_the_deal_pair_needs_its_flags(self):
        # F-8 (m-2): `_deal_pair` has no default for `flags`: a deal command that forgets them
        # raises instead of passing the gate by
        master, slave = slave_go()
        self.set_pair(b_digest=overlay.club_digest(slave, B))
        self.env(slave, "slave", master)
        with self.assertRaises(TypeError):
            syncstep._deal_pair(self.e, self.out.append)
        with self.assertRaises(TypeError):
            syncstep._deal_pair(self.e, self.out.append, any_stop=False)

    PROVA_ARGV = {syncstep.PROVA_FLAG: ["esegui", "--si", "--prova-passi-6-7"],
                  syncstep.PROVA_TABELLE_FLAG: ["tabelle", "--si", "--prova-tabelle"],
                  # F-3 [Q2-A] (Part 3.10): the acceptance-only accept path
                  syncstep.PROVA_PARTITA_FLAG: ["esegui", "--si", "--prova-partita-simulata"],
                  # R167 (M6 review D3): the acceptance-only market carry
                  syncstep.PROVA_MERCATO_FLAG: ["esegui", "--si", "--prova-mercato"],
                  # T14, Task 18: the acceptance-only season change
                  syncstep.PROVA_STAGIONE_FLAG: ["esegui", "--si", "--prova-stagione"]}

    def test_b12_every_test_flag_is_gated(self):
        # T2 (R137 (4)): the two flags that were left out are in the gate now
        self.assertEqual(syncstep._GATED, frozenset({syncstep.PROVA_AFFARI_FLAG, syncstep.PROVA_FLAG,
                                                     syncstep.PROVA_TABELLE_FLAG,
                                                     syncstep.PROVA_PARTITA_FLAG,
                                                     syncstep.PROVA_MERCATO_FLAG,
                                                     syncstep.PROVA_STAGIONE_FLAG}))
        self.assertIn(syncstep.PROVA_STAGIONE_FLAG, syncstep._COMMANDS["esegui"])
        self.assertIn(syncstep.PROVA_STAGIONE_FLAG, syncstep._COMMANDS["stato"])
        self.assertIn(syncstep.PROVA_PARTITA_FLAG, syncstep._COMMANDS["esegui"])
        self.assertIn(syncstep.PROVA_MERCATO_FLAG, syncstep._COMMANDS["esegui"])

    def test_r167_the_market_flag_reaches_the_master_step_only(self):
        # M6 review D3: `--prova-mercato` passes `accept_b_market` to the master's step; the
        # window never does
        from dualml.sync import steps as st
        p = pair.Pair(a=A, b=B, born=True)
        with mock.patch.object(st, "master_step", return_value="step") as step:
            syncstep._step("master", b"live", b"photo", p, False, None, False, True)
        self.assertTrue(step.call_args.kwargs["accept_b_market"])
        with mock.patch.object(st, "master_step", return_value="step") as step:
            syncstep._step("master", b"live", b"photo", p, False, None)
        self.assertFalse(step.call_args.kwargs["accept_b_market"])

    def test_f3_the_accept_flag_reaches_the_slave_step_only(self):
        # F-3 [Q2-A]: `--prova-partita-simulata` passes `accept_clash_leg` to the slave's step;
        # the window never does (appsync passes no such argument)
        from dualml.sync import steps as st
        p = pair.Pair(a=A, b=B, born=True)
        with mock.patch.object(st, "slave_step", return_value="step") as step:
            syncstep._step("slave", b"live", b"photo", p, False, None, True)
        self.assertTrue(step.call_args.kwargs["accept_clash_leg"])
        with mock.patch.object(st, "slave_step", return_value="step") as step:
            syncstep._step("slave", b"live", b"photo", p, False, None)
        self.assertFalse(step.call_args.kwargs["accept_clash_leg"])

    def test_b12_no_mark_is_refused_before_anything_is_read_or_written(self):
        master, slave = slave_go()
        self.set_pair(b_digest=overlay.club_digest(slave, B))
        for flag, argv in self.PROVA_ARGV.items():
            with self.subTest(flag):
                self.env(slave, "slave", master)
                self.refused_unmarked(argv)

    def test_b12_a_fitting_mark_runs_as_before(self):
        master, slave = slave_go()
        for flag, argv in self.PROVA_ARGV.items():
            with self.subTest(flag):
                pair.save(self.seeded(b_digest=overlay.club_digest(slave, B)), self.pair_path)
                self.env(slave, "slave", master)
                self.out.clear()
                self.run_cmd(argv)
                self.assertNotIn(synctext.TEST_NOT_MARKED.format(flag=flag), self.out)

    def test_b12_the_mark_of_another_pair_is_refused(self):
        master, slave = slave_go()
        self.env(slave, "slave", master)
        elsewhere = self.seeded(pair_dir=os.path.join(self.root, "altra"))
        for flag in self.PROVA_ARGV:
            with self.subTest(flag, how="gate"):
                self.out.clear()
                self.assertFalse(syncstep._gate_ok(elsewhere, frozenset({flag}), self.e, self.out.append))
                self.assertEqual(self.out, [synctext.TEST_NOT_MARKED.format(flag=flag)])
        for flag, argv in self.PROVA_ARGV.items():          # through the command: held, nothing done
            with self.subTest(flag, how="command"):
                pair.save(elsewhere, self.pair_path)
                self.env(slave, "slave", master)
                self.log.clear()
                self.out.clear()
                self.assertEqual(self.run_cmd(argv), 1)
                self.assertEqual(self.log, [])
                self.assert_no_write()


class ProvaHoldStepTest(ProvaCaseMixin, SyncStepCase):
    """B2, B10, B11: a mark that does not fit the place where it is read holds the pair in
    every command (F-6's hold); `stato` shows the mark; an unmarked pair is never held by it."""
    WRITERS = PairHoldTest.WRITERS + (
        ["nascita", "--coppia-di-prova", "--si"], ["affare", "annulla", "1", "--si"], ["riscatto", "1", "--si"],
        SALE + PROVA_FLAGS, ["affare", "dimentica", "--si"], ["esegui"] + PROVA_FLAGS)

    def setUp(self):
        super().setUp()
        self.master, self.slave = slave_go()
        self.env(self.slave, "slave", self.master)

    def test_b2_a_pair_file_made_for_another_dualml_folder_holds_every_command(self):
        p = self.seeded(pair_dir=os.path.join(self.root, "altra"), b_digest=overlay.club_digest(self.slave, B))
        pair.save(p, self.pair_path)
        text = synctext.prova_hold(("dualml_folder",), p.prova_mark, p.binding, self.cfg, self.here())
        for argv in self.WRITERS:
            with self.subTest(argv=argv):
                PairHoldTest.refused(self, text, argv)

    def test_b2_a_pair_file_made_for_other_slots_holds_every_command(self):
        nine = dataclasses.replace(self.cfg, slave=dataclasses.replace(self.cfg.slave, slot=9))
        p = self.seeded(cfg=nine, b_digest=overlay.club_digest(self.slave, B))
        pair.save(p, self.pair_path)
        text = synctext.prova_hold(("slots",), p.prova_mark, p.binding, self.cfg, self.here())
        for argv in self.WRITERS:
            with self.subTest(argv=argv):
                PairHoldTest.refused(self, text, argv)

    def test_b10_stato_shows_the_mark_or_its_hold(self):
        for seed in (False, True):
            with self.subTest(seed=seed):
                p = self.seeded(b_digest=overlay.club_digest(self.slave, B))
                if not seed:
                    p = dataclasses.replace(p, prova_mark=dataclasses.replace(p.prova_mark, origin="birth", seed=""))
                pair.save(p, self.pair_path)
                line = synctext.prova_pair_text(p.prova_mark, p.binding)
                self.env(self.slave, "slave", self.master)
                self.out.clear()
                self.assertEqual(self.run_cmd(["stato"]), 0)
                self.assertEqual(self.out[:2], [line, syncstep.IN_GAME % ("slave", "B", "25/08/2026")])
                self.assertEqual(self.out.count(line), 1)
                # no world loaded: the line still comes first
                self.env(self.slave, "slave", statuses=[monitor.Status(monitor.NO_GAME)])
                self.out.clear()
                self.assertEqual(self.run_cmd(["stato"]), 1)
                self.assertEqual(self.out, [line, syncstep.NO_WORLD % monitor.NO_GAME])
        # held: the hold text first, nothing of the pair
        p = self.seeded(pair_dir=os.path.join(self.root, "altra"))
        pair.save(p, self.pair_path)
        before = pair_t.folder_state(self.root)
        self.env(self.slave, "slave", self.master)
        self.out.clear()
        self.assertEqual(self.run_cmd(["stato"]), 0)
        self.assertEqual(self.out, [
            synctext.prova_hold(("dualml_folder",), p.prova_mark, p.binding, self.cfg, self.here()),
            syncstep.IN_GAME % ("slave", "B", "25/08/2026"), syncstep.PHOTO_LINE % ("master", "A", "25/08/2026")])
        self.assertEqual(pair_t.folder_state(self.root), before)
        # unmarked: nothing new
        self.set_pair(b_digest=overlay.club_digest(self.slave, B))
        self.out.clear()
        self.run_cmd(["stato"])
        self.assertEqual(self.out[0], syncstep.IN_GAME % ("slave", "B", "25/08/2026"))
        self.assertFalse(any("COPPIA DI PROVA" in line for line in self.out))

    def test_b11_an_unmarked_pair_in_another_folder_runs_as_today(self):
        other = os.path.join(self.root, "altra")
        os.makedirs(other)
        born = self.set_pair(b_digest=overlay.club_digest(self.slave, B))
        os.replace(self.pair_path, os.path.join(other, "coppia.json"))
        self.pair_path = os.path.join(other, "coppia.json")
        self.env(self.slave, "slave", self.master)
        with mock.patch.object(synctext, "prova_hold",
                               side_effect=AssertionError("the mark hold on an unmarked pair")):
            self.assertEqual(syncstep._load(self.e, self.out.append), born)
            self.assertEqual(syncstep._peek(self.e), (born, ""))
            self.assertEqual(self.run_cmd(["esegui", "--si"]), 0)
        self.assertEqual(len(self.game.writes), 1)
        self.assertIsNone(self.pair_now().prova_mark)


class ProvaBirthStepTest(ProvaCaseMixin, SyncStepCase):
    """B4-B9: `nascita --coppia-di-prova` marks an empty pair at its first save, after the folder
    line, the warning and the master's slot number; nothing else ever marks."""

    def setUp(self):
        super().setUp()
        master, slave = birth_t.pair()
        self.master, self.slave = bytes(master), bytes(slave)
        self.dumps = predump.PreDumpStore(os.path.join(self.root, "predump"))
        self.noise = [layout.POINTER[0] + 2, layout.player_off(5) + layout.PLAYER_FLAGS_REL]

    def birth_mark(self, on=None):
        return pair.ProvaMark("birth", on or datetime.date.fromtimestamp(NOW), "", self.here(),
                              os.path.abspath(self.save_dir), MASTER_SLOT, SLAVE_SLOT, A, B)

    def warning(self):
        return synctext.TEST_BIRTH_WARNING % (MASTER_SLOT, "A", SLAVE_SLOT, "B")

    def slave_birth(self, argv, answers):
        self.env(self.slave, "slave", self.master, predumps=self.dumps)
        return self.run_cmd(argv, answers)

    def assert_no_write(self):
        # the birth's predumps are a real store (as `NascitaTest`'s)
        self.assertEqual((self.game.writes, self.backups.created, self.dumps.list()), ([], [], []))

    def assert_no_pair_file(self):
        self.assertFalse(os.path.exists(self.pair_path))
        self.assert_no_write()

    def test_b4_the_folder_line_the_warning_then_the_slot(self):
        self.assertEqual(self.slave_birth(["nascita", "--coppia-di-prova"], ["3", "sincronizza"]), 0)
        self.assertEqual(self.prompts, [syncstep.PROVA_SLOT_PROMPT, syncstep.PROMPT])
        want = bytes(transplant.birth_slave(self.master, self.slave, A, B))
        n = verify.diff_ranges(self.slave, want)
        step = syncstep.STEP_LINE % ("slave", "birth_slave", len(n), sum(hi - lo for lo, hi in n))
        folder = synctext.TEST_BIRTH_FOLDER % self.here()
        self.assertEqual(self.out, [step, folder, self.warning(), synctext.safety_done(1, VERSION),
                                    syncstep.SAVE_NOW % SLAVE_SLOT])
        p = self.pair_now()
        self.assertEqual(p.prova_mark, self.birth_mark())
        self.assertEqual(p.pending.recipe, "birth_slave")
        self.assertEqual(p.binding, pair.binding_of(self.cfg))
        self.assertEqual(self.game.memory[BASE], want)

    def test_b4_si_never_skips_the_slot_and_conferma_slot_gives_it(self):
        self.assertEqual(self.slave_birth(["nascita", "--coppia-di-prova", "--si"], ["3"]), 0)
        self.assertEqual(self.prompts, [syncstep.PROVA_SLOT_PROMPT])
        self.assertEqual(self.pair_now().prova_mark, self.birth_mark())
        os.remove(self.pair_path)
        self.prompts.clear()
        self.out.clear()
        self.assertEqual(self.slave_birth(["nascita", "--coppia-di-prova", "--si", "--conferma-slot", "3"], []), 0)
        self.assertEqual(self.prompts, [])
        self.assertEqual(self.pair_now().prova_mark, self.birth_mark())

    def test_b4_the_birth_with_nothing_to_write_carries_the_mark(self):
        born = bytes(transplant.birth_slave(self.master, self.slave, A, B))
        self.env(born, "slave", self.master, predumps=self.dumps)
        self.assertEqual(self.run_cmd(["nascita", "--coppia-di-prova", "--conferma-slot", "3"]), 0)
        self.assertIn(syncstep.NOTHING, self.out)
        p = self.pair_now()
        self.assertEqual((p.birth_stage, p.prova_mark), ("slave_done", self.birth_mark()))
        self.assertEqual(self.game.writes, [])

    def test_b5_a_wrong_slot_or_no_answer_writes_nothing(self):
        for answers in (["4"], ["tre"], []):
            with self.subTest(answers=answers):
                self.out.clear()
                self.assertEqual(self.slave_birth(["nascita", "--coppia-di-prova", "--si"], answers), 1)
                self.assertEqual(self.out[-1], syncstep.PROVA_SLOT_WRONG % MASTER_SLOT)
                self.assert_no_pair_file()
        self.out.clear()
        self.assertEqual(self.slave_birth(["nascita", "--coppia-di-prova", "--si", "--conferma-slot", "8"], []), 1)
        self.assertEqual(self.out[-1], syncstep.PROVA_SLOT_WRONG % MASTER_SLOT)
        self.assert_no_pair_file()

    def test_b5_a_cancel_or_a_refusal_before_the_record_leaves_no_mark(self):
        self.assertEqual(self.slave_birth(["nascita", "--coppia-di-prova"], ["3", "no"]), 1)
        self.assertEqual(self.out[-1], restoredump.CANCELLED)
        self.assert_no_pair_file()
        self.out.clear()
        self.env(self.slave, "slave", self.master, predumps=self.dumps,
                 menus=[menustate.MenuState(False, None, None)])
        self.assertEqual(self.run_cmd(["nascita", "--coppia-di-prova", "--si", "--conferma-slot", "3"]), 1)
        self.assertEqual(self.out[-1], synctext.write_refusal("menu"))
        self.assert_no_pair_file()

    def test_b5_a_failed_write_keeps_the_mark_on_the_blocked_pair(self):
        self.env(self.slave, "slave", self.master, predumps=self.dumps, write_ok=False)
        self.assertEqual(self.run_cmd(["nascita", "--coppia-di-prova", "--si", "--conferma-slot", "3"]), 1)
        p = self.pair_now()
        self.assertEqual((p.blocked, p.prova_mark), ("write_failed", self.birth_mark()))

    def test_b6_a_birth_already_begun_is_never_marked(self):
        b = pair.binding_of(self.cfg)
        states = {"slave_done": pair.Pair(a=A, b=B, birth_stage="slave_done", binding=b),
                  "pending": pair.Pair(pending=pair.Pending("slave", "birth_slave", "x" * 64, 1, 12, None),
                                       born_version=12, binding=b),
                  "born": pair.Pair(a=A, b=B, born=True, born_on=D(2026, 8, 1), binding=b),
                  "blocked": pair.Pair(blocked="write_failed", blocked_detail=appsync.encode_detail((8,)),
                                       binding=b),
                  "only born_version": pair.Pair(born_version=12, binding=b)}
        for name, p in states.items():
            with self.subTest(name):
                pair.save(p, self.pair_path)
                before = self.file_bytes()
                self.env(self.slave, "slave", self.master, predumps=self.dumps)
                self.log.clear()
                self.out.clear()
                self.assertEqual(self.run_cmd(["nascita", "--coppia-di-prova", "--si", "--conferma-slot", "3"]), 1)
                self.assertEqual(self.out, [synctext.TEST_BIRTH_LATE])
                self.assertEqual((self.file_bytes(), self.log), (before, []))
                self.assert_no_write()

    def test_b6_the_existing_refusals_come_first_and_leave_no_file(self):
        flags = ["nascita", "--coppia-di-prova", "--si", "--conferma-slot", "3"]
        # the holds of the pair file
        with open(self.pair_path + ".rotto", "w", encoding="utf-8") as f:
            f.write("{rotto")
        self.env(self.slave, "slave", self.master, predumps=self.dumps)
        self.assertEqual(self.run_cmd(flags), 1)
        self.assertEqual(self.out, [synctext.PAIR_BROKEN])
        os.remove(self.pair_path + ".rotto")
        nine = dataclasses.replace(self.cfg, slave=dataclasses.replace(self.cfg.slave, slot=9))
        pair.save(pair.Pair(a=A, b=B, born=True, binding=pair.binding_of(nine)), self.pair_path)
        self.out.clear()
        self.assertEqual(self.run_cmd(flags), 1)
        self.assertEqual(self.out, [synctext.binding_hold(("slots",), pair.binding_of(nine), self.cfg)])
        os.remove(self.pair_path)
        # the master first; a world not registered; a refusal of the birth check
        self.out.clear()
        self.env(self.master, "master", self.slave, predumps=self.dumps)
        self.assertEqual(self.run_cmd(flags), 1)
        self.assertEqual(self.out[-1], syncstep.NASCITA_SLAVE_FIRST % SLAVE_SLOT)
        self.assert_no_pair_file()
        unreg = dataclasses.replace(self.cfg, slave=config.World(SLAVE_SLOT))
        self.cfg = unreg
        self.out.clear()
        self.env(self.slave, "slave", self.master, predumps=self.dumps)
        self.assertEqual(self.run_cmd(flags), 1)
        self.assertEqual(self.out[-1], syncstep.NO_WORLD % syncstep.UNREGISTERED)
        self.assert_no_pair_file()
        self.cfg = dataclasses.replace(unreg, slave=config.World(SLAVE_SLOT, B, "B"))
        slave = bytearray(self.slave)
        syncfake.set_date(slave, D(2026, 8, 2))
        self.out.clear()
        self.env(bytes(slave), "slave", self.master, predumps=self.dumps)
        self.assertEqual(self.run_cmd(flags), 1)
        self.assertTrue(self.out)
        self.assertNotIn(synctext.TEST_BIRTH_FOLDER % self.here(), self.out)
        self.assert_no_pair_file()

    def test_b7_the_birth_goes_on_marked_without_a_new_question(self):
        self.assertEqual(self.slave_birth(["nascita", "--coppia-di-prova", "--si", "--conferma-slot", "3"], []), 0)
        mark = self.birth_mark()
        want = bytes(transplant.birth_slave(self.master, self.slave, A, B))
        reloaded = ts.noisy(want, self.noise)
        self.save_in_game("slave")
        self.env(reloaded, "slave", predumps=self.dumps)
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        self.assertEqual((self.pair_now().birth_stage, self.pair_now().prova_mark), ("slave_done", mark))
        line = synctext.prova_pair_text(mark, pair.binding_of(self.cfg))
        # the master without the flag: the mark said once, no slot question, kept
        self.photograph("master", self.master)
        self.out.clear()
        self.prompts.clear()
        self.env(self.master, "master", predumps=self.dumps)
        self.assertEqual(self.run_cmd(["nascita", "--si"]), 0)
        self.assertEqual((self.out.count(line), self.out[0], self.prompts), (1, line, []))
        self.assertEqual(self.pair_now().prova_mark, mark)
        want_m = bytes(transplant.birth_master(self.master, reloaded, A, B))
        self.save_in_game("master")
        self.out.clear()
        self.env(ts.noisy(want_m, self.noise), "master", predumps=self.dumps)
        self.assertEqual(self.run_cmd(["verifica"]), 0)
        p = self.pair_now()
        self.assertEqual((p.born, p.prova_mark), (True, mark))

    def test_b7_the_flag_on_a_marked_pair_changes_nothing(self):
        mark = self.birth_mark(on=D(2026, 12, 1))
        b = pair.binding_of(self.cfg)
        # m4: the "lost" birth left the binding and the mark only; the birth goes on
        pair.save(pair.Pair(binding=b, prova_mark=mark), self.pair_path)
        self.assertEqual(self.slave_birth(["nascita", "--coppia-di-prova", "--si"], []), 0)
        self.assertEqual(self.prompts, [])
        self.assertEqual(self.out[0], synctext.prova_pair_text(mark, b))
        self.assertNotIn(self.warning(), self.out)
        p = self.pair_now()
        self.assertEqual((p.prova_mark, p.pending.recipe), (mark, "birth_slave"))
        # the master's step of a marked slave_done pair, with the flag: no question either
        pair.save(pair.Pair(a=A, b=B, birth_stage="slave_done", binding=b, prova_mark=mark), self.pair_path)
        self.photograph("master", self.master)
        self.photograph("slave", bytes(transplant.birth_slave(self.master, self.slave, A, B)))
        self.prompts.clear()
        self.out.clear()
        self.env(self.master, "master", predumps=self.dumps)
        self.assertEqual(self.run_cmd(["nascita", "--coppia-di-prova", "--si"]), 0)
        self.assertEqual(self.prompts, [])
        self.assertEqual(self.pair_now().prova_mark, mark)

    def test_b8_without_the_flag_no_mark(self):
        self.assertEqual(self.slave_birth(["nascita", "--si"], []), 0)
        with open(self.pair_path, encoding="utf-8") as f:
            import json
            raw = json.load(f)
        self.assertIn("test_pair", raw)
        self.assertIsNone(raw["test_pair"])
        self.assertFalse(any(line.startswith("Cartella di DualML") for line in self.out))

    def test_b9_parse(self):
        self.assertEqual(syncstep._parse(["nascita", "--coppia-di-prova", "--conferma-slot", "3"]),
                         ("nascita", frozenset({"--coppia-di-prova", "--conferma-slot=3"})))
        self.assertEqual(syncstep._parse(["nascita", "--si", "--coppia-di-prova"]),
                         ("nascita", frozenset({"--si", "--coppia-di-prova"})))
        self.assertEqual(syncstep._parse(["esegui", "--prova-affari", "--conferma-slot", "4"]),
                         ("esegui", frozenset({"--prova-affari", "--conferma-slot=4"})))
        self.assertEqual(syncstep.TEST_BIRTH_FLAG, "--coppia-di-prova")
        self.assertIn("nascita [--si] [--coppia-di-prova [--conferma-slot N]]", syncstep.USAGE)
        self.env(self.slave, "slave")
        for argv in (["nascita", "--conferma-slot", "3"], ["esegui", "--coppia-di-prova"],
                     SALE + ["--coppia-di-prova"], ["riscatto", "1", "--coppia-di-prova"],
                     ["nascita", "--coppia-di-prova", "--coppia-di-prova"],
                     ["nascita", "--coppia-di-prova", "--conferma-slot", "3", "--conferma-slot", "3"],
                     ["nascita", "--coppia-di-prova", "--conferma-slot"],
                     ["nascita", "--coppia-di-prova", "--conferma-slot", "x"],
                     ["nascita", "--prova-affari"], ["esegui", "--conferma-slot", "3"],
                     ["tabelle", "--coppia-di-prova"], ["stato", "--coppia-di-prova"]):
            with self.subTest(argv=argv):
                self.out.clear()
                self.assertEqual(self.run_cmd(argv), 2)
                self.assertEqual(self.out, [syncstep.USAGE])
        self.assertEqual(self.log, [])
        self.assertFalse(os.path.exists(self.pair_path))


class SeasonStepTest(ProvaCaseMixin, SyncStepCase):
    """T14, Task 18: `--prova-stagione` runs the season step as the window builds it; without it a
    season state is refused; the write is verified and becomes the base."""

    def setUp(self):
        super().setUp()
        self.master, self.slave = slave_go()
        self.block = bytes(transplant.loop_slave(self.master, self.slave, A, B).block)  # a valid slave block
        self.move = giro.Move("slave", "season_transplant", False, None, None)

    def marked(self, **fields):
        pair.save(self.seeded(b_digest=overlay.club_digest(self.slave, B), **fields), self.pair_path)

    def season_patches(self):
        step = steps.Step(steps.SEASON_SLAVE, self.block, gate.verdict([]))
        return (mock.patch.object(giro, "next_move", return_value=self.move),
                mock.patch.object(steps, "season_step", return_value=step))

    def test_esegui_prova_stagione_writes_the_season_step(self):
        self.marked()
        self.env(self.slave, "slave", self.master)
        move_patch, step_patch = self.season_patches()
        with move_patch as nm, step_patch as season_step:
            self.assertEqual(self.run_cmd(["esegui", "--si", "--prova-stagione"]), 0, self.out)
        self.assertTrue(nm.call_args.kwargs["season_change"])
        season_step.assert_called_once()
        p = self.pair_now()
        self.assertEqual((p.pending.role, p.pending.recipe), ("slave", "season_slave"))
        self.assertEqual(self.game.memory[self.game.base], self.block)

    def test_esegui_without_the_flag_refuses_a_season_state(self):
        self.marked()
        self.env(self.slave, "slave", self.master)
        blocked = giro.Move("master", "", False, None, None, "season_change_unproven")
        with mock.patch.object(giro, "next_move", return_value=blocked) as nm, \
                mock.patch.object(steps, "season_step", side_effect=AssertionError("step built")):
            self.assertEqual(self.run_cmd(["esegui", "--si"]), 1)
        self.assertIsNone(nm.call_args.kwargs["season_change"])          # the switch decides
        self.assertIn(synctext.NOT_PROVEN_SEASON, self.out)
        self.assert_no_write()

    def test_stato_prova_stagione_shows_the_season_move(self):
        self.marked()
        for flag, want in (("--prova-stagione", True), (None, None)):
            with self.subTest(flag=flag):
                self.env(self.slave, "slave", self.master)
                self.out.clear()
                move_patch, step_patch = self.season_patches()
                with move_patch as nm, step_patch as season_step:
                    self.assertEqual(self.run_cmd(["stato"] + ([flag] if flag else [])), 0)
                self.assertEqual(nm.call_args.kwargs["season_change"], want)
                self.assertEqual(season_step.called, True)
                self.assertTrue(any(synctext.reason(self.move, NAMES) in line for line in self.out), self.out)

    def test_stato_asks_the_master_step_for_nothing_in_a_season_move_of_the_slave(self):
        self.marked()
        self.env(self.master, "master", self.slave)
        none = steps.Step("none", None, gate.verdict([]))
        move_patch, step_patch = self.season_patches()
        with move_patch, step_patch as season_step, \
                mock.patch.object(steps, "master_step", return_value=none) as m_step:
            self.run_cmd(["stato", "--prova-stagione"])
        season_step.assert_not_called()
        self.assertIs(m_step.call_args.kwargs["accept_season"], True)

    def test_the_flag_reaches_the_masters_undo_only_with_the_flag(self):
        p = pair.Pair(a=A, b=B, born=True, base_after_change=True)
        with mock.patch.object(steps, "master_step", return_value="step") as m_step:
            syncstep._step("master", b"live", b"photo", p, False, None)
            self.assertEqual((m_step.call_args.kwargs["after_change"], m_step.call_args.kwargs["accept_season"]),
                             (True, False))
            syncstep._step("master", b"live", b"photo", p, False, None, season=True)
            self.assertIs(m_step.call_args.kwargs["accept_season"], True)

    def test_a_pending_season_write_waits_for_its_tables_like_a_loop(self):
        pend = pair.Pending("slave", "season_slave", self.written.save(self.block), 1, 12, "d")
        self.marked(pending=pend)
        self.env(self.block, "slave", self.master)
        self.run_cmd(["tabelle", "--si"])
        self.assertNotIn(syncstep.TABLES_NOT_NOW, self.out)
        other = dataclasses.replace(pend, recipe="season_carry", role="master")
        self.marked(pending=other)
        self.out.clear()
        self.run_cmd(["tabelle", "--si"])
        self.assertIn(syncstep.TABLES_NOT_NOW, self.out)

    def test_verifica_of_the_season_write_is_the_base_after_change_for_one_league(self):
        dumps = predump.PreDumpStore(os.path.join(self.root, "predump"))
        number = dumps.save("slave", B, "B", self.slave, blockmap.current_date(self.slave)).number
        pending = pair.Pending("slave", "season_slave", self.written.save(self.block), number, VERSION, "digest")
        noise = [layout.POINTER[0] + 2, layout.player_off(5) + layout.PLAYER_FLAGS_REL]
        for same, want in ((True, True), (False, False)):
            with self.subTest(same_league=same):
                self.set_pair(b_digest="old", pending=pending)
                self.env(ts.noisy(self.block, noise), "slave", predumps=dumps)
                self.save_in_game("slave")
                with mock.patch.object(syncstep.matches, "league_of",
                                       side_effect=lambda block, club: 0x12 if same or club == A else 0x11):
                    self.assertEqual(self.run_cmd(["verifica"]), 0, self.out)
                p = self.pair_now()
                self.assertEqual((p.base_sha256, p.base_after_change), (sha(self.block), want))
                self.written.save(self.block)

    def test_the_master_leg_is_checked_after_its_reload(self):
        self.set_pair(base_sha256="e" * 64, bases=((9, "e" * 64),), base_date=D(2027, 7, 1))
        self.env(self.master, "master", self.slave)
        p = self.pair_now()
        self.assertEqual(syncstep._master_leg_verified(self.e, p, [], NAMES, self.out.append), 0)
        self.assertTrue(self.pair_now().base_after_change)
        bad = [gate.Finding("league_not_equal", gate.STOP, (0x11,))]
        with mock.patch.object(appsync, "season_sync_copy", return_value=9):
            self.out.clear()
            self.assertEqual(syncstep._master_leg_verified(self.e, self.pair_now(), bad, NAMES,
                                                           self.out.append), 1)
        q = self.pair_now()
        self.assertEqual((q.blocked, appsync.decode_detail(q.blocked_detail)), ("league_not_equal", ((0x11,), 9)))
        self.assertEqual(self.out, [synctext.blocked("league_not_equal", NAMES, (0x11,), 9)])


class MasterLegVerificaTest(ProvaCaseMixin, SyncStepCase):
    """T14 fix round (m3, m6): `verifica` of a pending `season_master` write: the league check is run
    from `verifica` itself, before the pending is cleared."""

    def setUp(self):
        super().setUp()
        self.master, self.slave = slave_go()

    def pending_master_leg(self):
        dumps = predump.PreDumpStore(os.path.join(self.root, "predump"))
        number = dumps.save("master", A, "A", self.master, blockmap.current_date(self.master)).number
        pending = pair.Pending("master", steps.SEASON_MASTER, self.written.save(self.master), number, VERSION,
                               "digest")
        self.set_pair(b_digest="old", pending=pending, base_sha256="e" * 64, bases=((9, "e" * 64),),
                      base_date=D(2027, 7, 1))
        self.env(self.master, "master", self.slave, predumps=dumps)
        self.save_in_game("master")
        return pending, mock.patch.object(appsync, "check_pending",
                                          return_value=appsync.PendingCheck("verified", self.master))

    def test_m6_verifica_runs_the_league_check_and_blocks_on_failure(self):
        _pending, good = self.pending_master_leg()
        bad = [gate.Finding("league_not_equal", gate.STOP, (0x11,))]
        with good, mock.patch.object(steps, "league_check", return_value=bad) as called, \
                mock.patch.object(appsync, "season_sync_copy", return_value=9):
            self.assertEqual(self.run_cmd(["verifica"]), 1, self.out)
        called.assert_called_once()
        q = self.pair_now()
        self.assertEqual((q.blocked, q.pending, q.base_after_change), ("league_not_equal", None, False))
        self.assertIn(synctext.blocked("league_not_equal", NAMES, (0x11,), 9), self.out)
        _pending, good = self.pending_master_leg()
        with good, mock.patch.object(steps, "league_check", return_value=[]) as called:
            self.assertEqual(self.run_cmd(["verifica"]), 0, self.out)
        called.assert_called_once()
        self.assertTrue(self.pair_now().base_after_change)

    def test_m3_an_unreadable_slave_photograph_keeps_the_pending(self):
        pending, good = self.pending_master_leg()
        self.snaps.save("slave", self.slave, blockmap.current_date(self.slave), "0" * 64)   # not the slot file's
        before = self.pair_now()
        with good, mock.patch.object(steps, "league_check") as called:
            self.assertEqual(self.run_cmd(["verifica"]), 1)
        called.assert_not_called()
        self.assertEqual(self.pair_now(), before)
        self.assertEqual(self.pair_now().pending, pending)
