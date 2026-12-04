"""Fix F-5 (ruling R72): DualML's own files while another program holds them open
(Windows: an antivirus, an indexer, a backup program, `syncstep stato`)."""
import contextlib
import ctypes
import dataclasses
import datetime
import json
import os
import tempfile
import threading
import unittest
from unittest import mock

from tests import screenguard     # before dualml.app: no test shows a window (R75 (3))

from dualml import config, fileio, pair, restoredump, snapshots, synctext, syncstep, worldstate

ROMA, FROS = 0x001F4023, 0x04228019
D = datetime.date
_real_replace = os.replace


def busy(*_args):
    """A sharing violation (also usable as a side_effect: raised by a mock)."""
    e = PermissionError(13, "Accesso negato")
    if _args:
        raise e
    return e


def fail_first(n, names=None):
    """An os.replace that raises PermissionError the first `n` times (onto a file
    whose name is in `names`, any file when None), then replaces."""
    seen = []

    def replace(src, dst):
        if names is None or os.path.basename(dst) in names:
            seen.append(dst)
            if len(seen) <= n:
                raise busy()
        return _real_replace(src, dst)
    return replace


@contextlib.contextmanager
def held(name, after=0):
    """Another program holds the file called `name`: os.replace onto it refused, after
    `after` replaces onto it that worked; its retries take no real time (any other
    file's retries wait as usual: a real scanner may hold those too)."""
    seen, refused = [], [False]

    def replace(src, dst):
        refused[0] = False
        if os.path.basename(dst) == name:
            seen.append(dst)
            if len(seen) > after:
                refused[0] = True
                raise busy()
        return _real_replace(src, dst)
    with mock.patch("os.replace", side_effect=replace), \
            mock.patch.object(fileio.time, "sleep", side_effect=quick_after(refused)):
        yield seen


_real_sleep = fileio.time.sleep


def quick_after(flag):
    """A sleep that takes no time right after `flag[0]` was set (the patched failure),
    and the real time otherwise."""
    def sleep(secs):
        if not flag[0]:
            _real_sleep(secs)
        flag[0] = False
    return sleep


class Reader:
    """A real second handle on `path`, as another program holds it: `share` 0 lets
    nobody else even read; the default (Python's open) lets others read but not
    rename or delete; `share_delete_only` lets others rename or delete it but not read
    it. Closed by a timer after `secs` seconds (None: by close())."""

    def __init__(self, path, secs=None, deny_read=False, share_delete_only=False):
        if deny_read or share_delete_only:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateFileW.restype = ctypes.c_void_p
            self._k32 = k32
            share = 0x4 if share_delete_only else 0      # FILE_SHARE_DELETE
            self._h = k32.CreateFileW(path, 0x80000000, share, None, 3, 0x80, None)
            if self._h in (None, ctypes.c_void_p(-1).value):
                raise OSError(ctypes.get_last_error(), "CreateFileW")
            self._f = None
        else:
            self._f = open(path, "rb")
        self._lock = threading.Lock()
        self._timer = None
        if secs is not None:
            self._timer = threading.Timer(secs, self.close)
            self._timer.start()

    def close(self):
        with self._lock:
            if self._f is not None:
                self._f.close()
                self._f = None
            elif getattr(self, "_h", None):
                self._k32.CloseHandle(ctypes.c_void_p(self._h))
                self._h = None

    def done(self):
        if self._timer is not None:
            self._timer.cancel()
        self.close()


def pair_one():
    return pair.Pair(a=ROMA, b=FROS, born=True, born_on=D(2026, 8, 1))


def registered(folder):
    c = config.register(config.default_config(folder), "master", ROMA, "AS Roma")
    return config.register(c, "slave", FROS, "Frosinone")


def state_one():
    s = worldstate.State()
    return worldstate.set_last_good(s, "master", "a" * 64)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def path(self, name):
        return os.path.join(self.dir, name)

    def no_sleep(self):
        p = mock.patch.object(fileio.time, "sleep")
        p.start()
        self.addCleanup(p.stop)

    def read(self, name):
        with open(self.path(name), "rb") as f:
            return f.read()


# the four savers: (name of the file, save into `path`, the value read back)
def _savers(folder):
    return {
        "coppia.json": (lambda path: pair.save(pair_one(), path),
                        lambda path: pair.load(path), pair_one()),
        "dualml.json": (lambda path: config.save(registered(folder), path),
                        lambda path: config.load(path, folder), registered(folder)),
        "stato.json": (lambda path: worldstate.save(state_one(), path),
                       lambda path: worldstate.load(path), state_one()),
        "slave.bin.z": (lambda path: snapshots.atomic_write(path, b"photograph"),
                        lambda path: fileio.read_bytes(path), b"photograph"),
    }


class SaveRetryTest(Case):
    def test_a_replace_that_fails_twice_then_works_saves(self):
        for name, (save, load, want) in _savers(self.dir).items():
            with self.subTest(file=name):
                self.no_sleep()
                with mock.patch("os.replace", side_effect=fail_first(2)):
                    save(self.path(name))
                self.assertEqual(load(self.path(name)), want)
                self.assertEqual([n for n in os.listdir(self.dir) if n.endswith(".tmp")], [])
                os.remove(self.path(name))
                self.assertEqual(os.listdir(self.dir), [])

    def test_a_replace_that_always_fails_is_busy_and_leaves_the_old_file(self):
        for name, (save, _load, _want) in _savers(self.dir).items():
            with self.subTest(file=name):
                self.no_sleep()
                with open(self.path(name), "wb") as f:
                    f.write(b"old")
                with mock.patch("os.replace", side_effect=busy) as rep:
                    with self.assertRaises(fileio.Busy) as got:
                        save(self.path(name))
                self.assertEqual(rep.call_count, fileio.ATTEMPTS)
                self.assertEqual(got.exception.path, self.path(name))
                self.assertIsInstance(got.exception, PermissionError)     # every OSError handler
                self.assertNotIn("WinError", str(got.exception))
                self.assertNotIn("Errno", str(got.exception))
                self.assertIn(name, str(got.exception))
                self.assertEqual(self.read(name), b"old")
                self.assertEqual(os.listdir(self.dir), [name])           # no temp left
                os.remove(self.path(name))

    def test_the_waits_grow_and_stay_within_a_few_seconds(self):
        waits = []
        with mock.patch("os.replace", side_effect=busy), \
                mock.patch.object(fileio.time, "sleep", side_effect=waits.append):
            with self.assertRaises(fileio.Busy):
                pair.save(pair_one(), self.path("coppia.json"))
        # the replace's waits only (the temp file goes at the first try): 50 ms, 100 ms, ...
        self.assertEqual([round(w, 2) for w in waits],
                         [round(0.05 * n, 2) for n in range(1, fileio.ATTEMPTS)])
        self.assertLess(sum(waits), 3)

    def test_a_temp_file_that_cannot_be_removed_is_never_read_as_the_file(self):
        pair.save(pair_one(), self.path("coppia.json"))
        self.no_sleep()
        with mock.patch("os.replace", side_effect=busy), \
                mock.patch("os.remove", side_effect=busy):
            with self.assertRaises(fileio.Busy):
                pair.save(dataclasses.replace(pair_one(), blocked="write_failed"),
                          self.path("coppia.json"))
        left = [n for n in os.listdir(self.dir) if n != "coppia.json"]
        self.assertEqual(len(left), 1)
        self.assertTrue(left[0].startswith(".dualml-") and left[0].endswith(".tmp"))
        self.assertEqual(pair.load(self.path("coppia.json")), pair_one())   # the file, not the temp


class RealHandleTest(Case):
    """A real second handle on the destination (Python's open: no share-delete, as
    a scanner or `syncstep stato`), closed by a timer: the save waits and succeeds."""

    def test_pair_save_waits_for_a_reader(self):
        path = self.path("coppia.json")
        pair.save(pair.Pair(), path)
        r = Reader(path, secs=0.3)
        try:
            pair.save(pair_one(), path)
        finally:
            r.done()
        self.assertEqual(pair.load(path), pair_one())
        self.assertEqual(os.listdir(self.dir), ["coppia.json"])

    def test_atomic_write_waits_for_a_reader(self):
        path = self.path("slave_tabelle.bin.z")
        snapshots.atomic_write(path, b"old")
        r = Reader(path, secs=0.3)
        try:
            snapshots.atomic_write(path, b"new")
        finally:
            r.done()
        self.assertEqual(self.read("slave_tabelle.bin.z"), b"new")
        self.assertEqual(os.listdir(self.dir), ["slave_tabelle.bin.z"])

    def test_a_reader_that_stays_gives_busy_and_the_old_file(self):
        path = self.path("coppia.json")
        pair.save(pair.Pair(), path)
        before = self.read("coppia.json")
        self.no_sleep()
        r = Reader(path)
        try:
            with self.assertRaises(fileio.Busy):
                pair.save(pair_one(), path)
        finally:
            r.done()
        self.assertEqual(self.read("coppia.json"), before)
        self.assertEqual(os.listdir(self.dir), ["coppia.json"])

    def test_the_hold_of_a_broken_pair_is_cleared_past_a_reader(self):
        path = self.path("coppia.json")
        with open(path + ".rotto", "w") as f:
            f.write("{ not json")
        r = Reader(path + ".rotto", secs=0.3)
        try:
            pair.clear_broken(path)
        finally:
            r.done()
        self.assertEqual(sorted(os.listdir(self.dir)), ["coppia.json.rotto.1"])

    def test_invalid_content_is_set_aside_past_a_reader(self):
        path = self.path("coppia.json")
        with open(path, "w") as f:
            f.write("{ not json")
        r = Reader(path, secs=0.3)
        try:
            _p, state, _detail, _reset = pair.load_state(path)
        finally:
            r.done()
        self.assertEqual(state, pair.HELD)
        self.assertEqual(sorted(os.listdir(self.dir)), ["coppia.json.rotto"])


class StoreTest(Case):
    """F-5b (R73): the stores of a pending write. A file that exists and cannot be read
    now is no missing file (that would turn a check into `reload_differs`); a written
    block that cannot be removed now is left behind, never an error."""

    def test_a_written_block_that_cannot_be_read_now_is_unreadable_not_missing(self):
        store = pair.WrittenStore(self.dir, size=10)
        sha = store.save(b"x" * 10)
        self.no_sleep()
        r = Reader(store._path(), deny_read=True)
        try:
            with self.assertRaises(fileio.Unreadable):
                store.load(sha)
        finally:
            r.done()
        self.assertIsNotNone(store.load(sha))
        store.clear()
        self.assertIsNone(store.load(sha))                       # gone: missing, as before

    def test_a_predump_that_cannot_be_read_now_is_unreadable_not_missing(self):
        from dualml import blockmap, predump
        from tests import syncfake
        dumps = predump.PreDumpStore(self.dir)
        block = bytes(syncfake.blank_block())
        n = dumps.save("slave", 7, "B", block, blockmap.current_date(block)).number
        self.no_sleep()
        for path in dumps._paths(n):
            with self.subTest(file=os.path.basename(path)):
                r = Reader(path, deny_read=True)
                try:
                    with self.assertRaises(fileio.Unreadable):
                        dumps.load(n)
                finally:
                    r.done()
        self.assertEqual(dumps.load(n)[0], block)
        self.assertIsNone(dumps.load(n + 1))                     # missing: None, as before

    def test_a_written_block_held_open_is_left_behind_without_an_error(self):
        store = pair.WrittenStore(self.dir)
        store.save(b"x" * 10)
        r = Reader(store._path())
        try:
            with mock.patch.object(fileio.time, "sleep"):
                self.assertIs(store.clear(), False)
        finally:
            r.done()
        self.assertTrue(os.path.exists(store._path()))
        r = Reader(store._path(), secs=0.3)                     # let go in time: removed
        try:
            self.assertIs(store.clear(), True)
        finally:
            r.done()
        self.assertFalse(os.path.exists(store._path()))

    def test_a_backup_rename_that_still_fails_is_busy_and_plain(self):
        from dualml import backups
        def rename(a, b):
            raise PermissionError(13, "Accesso negato", a)
        with self.assertRaises(fileio.Busy) as got:
            backups._retry_rename("x", os.path.join("y", "000012"), rename=rename, sleep=lambda s: None)
        self.assertEqual(str(got.exception), "il file 000012 è aperto in un altro programma")


class LoadTest(Case):
    """A file that exists but cannot be read now: retried; still unreadable, a plain
    stop with the file left alone; never the defaults (slots 1 and 2: the owner's
    protected slots); only invalid content is set aside."""

    def setUp(self):
        super().setUp()
        self.cfg_path = self.path("dualml.json")
        config.save(registered(self.dir), self.cfg_path)
        self.state_path = self.path("stato.json")
        worldstate.save(state_one(), self.state_path)

    def test_config_that_cannot_be_read_now_is_a_stop_not_the_defaults(self):
        before = self.read("dualml.json")
        self.no_sleep()
        r = Reader(self.cfg_path, deny_read=True)
        try:
            with self.assertRaises(fileio.Unreadable) as got:
                config.load(self.cfg_path, self.dir)     # never a Config with slots 1 and 2
        finally:
            r.done()
        self.assertEqual(got.exception.path, self.cfg_path)
        self.assertEqual(self.read("dualml.json"), before)
        self.assertFalse(os.path.exists(self.cfg_path + ".rotto"))
        self.assertEqual(config.load(self.cfg_path, self.dir), registered(self.dir))

    def test_config_read_waits_for_the_other_program(self):
        r = Reader(self.cfg_path, secs=0.3, deny_read=True)
        try:
            c = config.load(self.cfg_path, self.dir)
        finally:
            r.done()
        self.assertEqual(c, registered(self.dir))
        self.assertEqual((c.master.club_token, c.slave.club_token), (ROMA, FROS))

    def test_state_that_cannot_be_read_now_is_a_stop_not_an_empty_state(self):
        before = self.read("stato.json")
        self.no_sleep()
        r = Reader(self.state_path, deny_read=True)
        try:
            with self.assertRaises(fileio.Unreadable):
                worldstate.load(self.state_path)
        finally:
            r.done()
        self.assertEqual(self.read("stato.json"), before)
        self.assertFalse(os.path.exists(self.state_path + ".rotto"))
        self.assertEqual(worldstate.load(self.state_path), state_one())

    def test_state_read_waits_for_the_other_program(self):
        r = Reader(self.state_path, secs=0.3, deny_read=True)
        try:
            self.assertEqual(worldstate.load(self.state_path), state_one())
        finally:
            r.done()

    def test_pair_read_waits_for_the_other_program(self):
        path = self.path("coppia.json")
        pair.save(pair_one(), path)
        r = Reader(path, secs=0.3, deny_read=True)
        try:
            self.assertEqual(pair.peek(path), (pair_one(), pair.OK))
        finally:
            r.done()

    def test_invalid_content_is_still_set_aside(self):
        for path, load in ((self.cfg_path, lambda: config.load(self.cfg_path, self.dir)),
                           (self.state_path, lambda: worldstate.load(self.state_path))):
            with self.subTest(file=os.path.basename(path)):
                with open(path, "w") as f:
                    f.write("{ not json")
                load()
                self.assertTrue(os.path.exists(path + ".rotto"))
                self.assertFalse(os.path.exists(path))

    def test_a_missing_file_still_gives_the_defaults(self):
        os.remove(self.cfg_path)
        os.remove(self.state_path)
        c = config.load(self.cfg_path, self.dir)
        self.assertEqual((c.master.slot, c.slave.slot, c.master.club_token), (1, 2, None))
        self.assertEqual(worldstate.load(self.state_path), worldstate.State())

    def test_syncstep_stops_plainly_on_settings_it_cannot_read(self):
        out = []
        self.no_sleep()
        r = Reader(self.cfg_path, deny_read=True)
        try:
            with mock.patch.object(syncstep, "CFG_PATH", self.cfg_path), \
                    mock.patch.object(syncstep.monitor, "Monitor") as mon, \
                    mock.patch("builtins.print", side_effect=out.append):
                self.assertEqual(syncstep.main(["stato"]), 1)
        finally:
            r.done()
        mon.assert_not_called()                       # nothing started on default slots
        self.assertEqual(out, [synctext.FILE_UNREADABLE.format(name="dualml.json",
                                                               again=synctext.AGAIN_COMMAND)])
        self.assertFalse(os.path.exists(self.cfg_path + ".rotto"))

    def test_the_window_does_not_start_on_a_file_it_cannot_read(self):
        from dualml import app
        for path in (self.cfg_path, self.state_path):
            with self.subTest(file=os.path.basename(path)):
                before = self.read(os.path.basename(path))
                self.no_sleep()
                r = Reader(path, deny_read=True)
                try:
                    with contextlib.ExitStack() as stack:
                        stack.enter_context(mock.patch.object(app, "APP_DIR", self.dir))
                        stack.enter_context(mock.patch.object(app.tk, "Tk"))
                        err = stack.enter_context(mock.patch.object(app.messagebox, "showerror"))
                        # nothing past the settings may run for real (a fall-back would)
                        mon = stack.enter_context(mock.patch.object(app, "monitor"))
                        win = stack.enter_context(mock.patch.object(app, "App"))
                        for mod, name in ((app.backups, "BackupStore"), (app.appsync, "SyncController"),
                                          (app.snapshots, "SnapshotStore"), (app.predump, "PreDumpStore"),
                                          (app.slots, "SlotTracker"), (app.autoswitch, "Switcher"),
                                          (app.keys, "KeySender"), (app.pair, "WrittenStore"),
                                          (app.syncwrite, "MonitorGame")):
                            stack.enter_context(mock.patch.object(mod, name))
                        app._run()
                finally:
                    r.done()
                mon.Monitor.assert_not_called()
                win.assert_not_called()
                err.assert_called_once_with("Dual Master League", synctext.FILE_UNREADABLE.format(
                    name=os.path.basename(path), again=synctext.AGAIN_START))
                self.assertEqual(self.read(os.path.basename(path)), before)
                self.assertFalse(os.path.exists(path + ".rotto"))

    def test_restoredump_role_of_leaves_unreadable_settings_alone(self):
        # a holder that lets others rename the file but not read it: settings that cannot
        # be read now are never set aside as .rotto (the old load did, and fell back)
        self.no_sleep()
        before = self.read("dualml.json")
        game = restoredump.RealGame(self.cfg_path, self.dir)
        r = Reader(self.cfg_path, share_delete_only=True)
        try:
            self.assertEqual(game.role_of(ROMA), "sconosciuto")
            self.assertTrue(os.path.exists(self.cfg_path))
            self.assertFalse(os.path.exists(self.cfg_path + ".rotto"))
        finally:
            r.done()
        self.assertEqual(self.read("dualml.json"), before)
        self.assertEqual(game.role_of(ROMA), "master")


class HeldStoreReadTest(Case):
    """R76 (W-B item 4; review B m-2, m-12): photographs and backup meta.json read through
    `fileio`: a file that exists and is held by a real second handle (nobody else may read)
    raises `fileio.Unreadable` after the retries - never "no photograph", never a listing one
    copy short; free again, it reads."""

    def test_a_held_photograph_is_unreadable_not_missing(self):
        self.no_sleep()
        snaps = snapshots.SnapshotStore(self.path("snapshots"))
        block = bytes(range(256)) * (snapshots.blockmap.SIZE // 256) + bytes(snapshots.blockmap.SIZE % 256)
        info = snaps.save("slave", block, D(2026, 8, 1), "ab" * 32)
        for name, read in (("slave.json", snaps.info), ("slave.json", snaps.load), ("slave.bin.z", snaps.load)):
            with self.subTest(held=name, read=read.__name__):
                r = Reader(os.path.join(snaps.root, name), deny_read=True)
                try:
                    with self.assertRaises(fileio.Unreadable) as e:      # 6366d0d: None
                        read("slave")
                    self.assertEqual(os.path.basename(e.exception.path), name)
                finally:
                    r.done()
                self.assertEqual(snaps.load("slave"), (block, info))
        self.assertIsNone(snaps.info("master"))                          # no file: none, as before
        self.assertIsNone(snaps.load_region("slave"))

    def test_a_held_backup_meta_never_shortens_the_listing(self):
        from dualml import appsync, backups
        self.no_sleep()
        save_dir = self.path("save")
        os.makedirs(save_dir)
        store = backups.BackupStore(self.path("backups"), save_dir, (2, 3))
        for n in range(3):
            with open(os.path.join(save_dir, backups.slot_filename(2)), "wb") as f:
                f.write(b"salvataggio %d" % n)
            store.create("manuale")
        self.assertEqual([v.number for v in store.list()], [3, 2, 1])
        r = Reader(os.path.join(store.root, "000003", "meta.json"), deny_read=True)
        try:
            with self.assertRaises(fileio.Unreadable):                    # 6366d0d: [2, 1]
                store.list()
            self.assertIsNone(appsync.newest_backup(store))                # never 2: one too low
        finally:
            r.done()
        self.assertEqual(appsync.newest_backup(store), 3)


class TextTest(unittest.TestCase):
    def test_the_plain_texts(self):
        e = fileio.Busy(os.path.join("x", "coppia.json"), busy())
        text = synctext.file_busy(e, synctext.AGAIN_COMMAND)
        self.assertTrue(text.startswith("Non riesco a scrivere il file coppia.json di DualML: "))
        self.assertIn("Non si è perso nulla.", text)
        self.assertTrue(text.endswith("e ripeti il comando."))
        u = fileio.Unreadable(os.path.join("x", "dualml.json"), busy())
        self.assertTrue(synctext.file_busy(u, synctext.AGAIN_START).startswith(
            "Non riesco a leggere il file dualml.json di DualML: "))
        self.assertEqual(synctext.pair_not_saved(e), synctext.PAIR_NOT_SAVED)
        # F-5b: a hold of another cause keeps its detail and says the same about closing
        other = synctext.pair_not_saved(OSError("sola lettura"))
        self.assertEqual(other, synctext.PAIR_SAVE_FAILED % "sola lettura" + " " + synctext.PAIR_KEPT)
        self.assertIn("Non chiudere DualML", other)
        self.assertIn("Non chiudere DualML", synctext.PAIR_KEPT)
        self.assertIn("non è ancora scritto", synctext.CLOSE_UNSAVED)
        record = synctext.write_refusal("record", "il file coppia.json è aperto in un altro programma")
        self.assertNotIn("Copia di sicurezza", record)
        self.assertTrue(record.startswith("Non riesco a registrare"))
        # m-1 (R76): coppia.json not readable at the start, whatever the system's error said
        held_pair = synctext.PAIR_UNREADABLE.format(detail="[Errno 13] Permission denied: 'C:\\x\\coppia.json'")
        self.assertIn("in questo momento non si legge: probabilmente un altro programma", held_pair)
        for t in (text, synctext.PAIR_NOT_SAVED, str(e), str(u), record, synctext.CLOSE_UNSAVED,
                  synctext.FILE_NOT_REMOVED, held_pair):
            self.assertNotIn("WinError", t)
            self.assertNotIn("Errno", t)

    def test_a_raw_sharing_violation_reads_plainly(self):
        # a copy that still fails after the retries (backups) is told as the file held
        e = PermissionError(13, "Accesso negato", os.path.join("x", "000012"))
        self.assertEqual(fileio.plain(e), "il file 000012 è aperto in un altro programma")
        self.assertEqual(fileio.plain(OSError("disco pieno")), "disco pieno")
        self.assertEqual(fileio.plain(ValueError()), "ValueError")


def tearDownModule():
    screenguard.assert_nothing_mapped()      # R75 (3): no window was shown by these tests


if __name__ == "__main__":
    unittest.main()
