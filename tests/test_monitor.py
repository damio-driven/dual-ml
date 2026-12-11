import datetime, inspect, os, tempfile, time, unittest
from unittest import mock
from dualml import backups, blockmap, config, menustate, monitor, process
from tests import syncfake
from tests.test_process import start, stop, DUMP

ROMA = 0x001F4023
UOFF = blockmap._USER_CLUB_OFF

class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = config.register(config.default_config(self.tmp.name), "master", ROMA, "AS Roma")

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_game(self):
        m = monitor.Monitor(self.cfg, pid_finder=lambda: None)
        self.assertEqual(m.poll().state, monitor.NO_GAME)
        self.assertFalse(m.game_running())

    def test_no_ml(self):
        p = start("--empty")
        try:
            m = monitor.Monitor(self.cfg, pid_finder=lambda: p.pid)
            self.assertEqual(m.poll().state, monitor.NO_ML)
            self.assertTrue(m.game_running())
            m.close()
        finally:
            stop(p)

    def test_loaded(self):
        p = start(DUMP)
        try:
            m = monitor.Monitor(self.cfg, pid_finder=lambda: p.pid)
            s = m.poll()
            self.assertEqual((s.state, s.role, s.club.name), (monitor.LOADED, "master", "AS Roma"))
            self.assertEqual(s.date, datetime.date(2026, 8, 1))
            self.assertEqual(len(s.roster), 33)
            m.close()
        finally:
            stop(p)

    def test_bad_layout(self):
        broken = os.path.join(self.tmp.name, "broken.bin")
        with open(DUMP, "rb") as f:
            data = bytearray(f.read())
        data[0x1642A34:0x1642A38] = b"\xff\xff\xff\xff"
        with open(broken, "wb") as f:
            f.write(data)
        p = start(broken)
        try:
            m = monitor.Monitor(self.cfg, pid_finder=lambda: p.pid)
            self.assertEqual(m.poll().state, monitor.BAD_LAYOUT)
            m.close()
        finally:
            stop(p)

    def test_main_menu_template_is_no_ml(self):
        template = os.path.join(self.tmp.name, "template.bin")
        with open(DUMP, "rb") as f:
            data = bytearray(f.read())
        data[UOFF:UOFF + 4] = b"\xff\xff\xff\xff"
        with open(template, "wb") as f:
            f.write(data)
        p = start(template)
        try:
            m = monitor.Monitor(self.cfg, pid_finder=lambda: p.pid)
            self.assertEqual(m.poll().state, monitor.NO_ML)
            m.close()
        finally:
            stop(p)

    def test_loaded_wins_over_template(self):
        p = start(DUMP, "--template")
        try:
            m = monitor.Monitor(self.cfg, pid_finder=lambda: p.pid)
            s = m.poll()
            self.assertEqual((s.state, s.role, s.club.name), (monitor.LOADED, "master", "AS Roma"))
            m.close()
        finally:
            stop(p)

    def test_two_loaded_blocks_is_bad_layout(self):
        p = start(DUMP, "--two")
        try:
            m = monitor.Monitor(self.cfg, pid_finder=lambda: p.pid)
            self.assertEqual(m.poll().state, monitor.BAD_LAYOUT)
            m.close()
        finally:
            stop(p)

    def test_game_closes_then_reopens(self):
        p = start(DUMP)
        pid = [p.pid]
        m = monitor.Monitor(self.cfg, pid_finder=lambda: pid[0])
        self.assertEqual(m.poll().state, monitor.LOADED)
        stop(p); pid[0] = None
        self.assertEqual(m.poll().state, monitor.NO_GAME)
        p2 = start(DUMP); pid[0] = p2.pid
        try:
            self.assertEqual(m.poll().state, monitor.LOADED)
            m.close()
        finally:
            stop(p2)

class SaveWatcherTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.save = os.path.join(self.tmp.name, "save"); os.mkdir(self.save)
        self.a = os.path.join(self.save, "ML00000000"); self.b = os.path.join(self.save, "ML00000001")
        for path, data in ((self.a, b"a1"), (self.b, b"b1")):
            with open(path, "wb") as f: f.write(data)
        self.store = backups.BackupStore(os.path.join(self.tmp.name, "bk"), self.save, (1, 2))
        self.w = monitor.SaveWatcher(self.store, (self.a, self.b))

    def tearDown(self):
        self.tmp.cleanup()

    def touch(self, path, data):
        with open(path, "wb") as f: f.write(data)
        t = time.time() + 5; os.utime(path, (t, t))

    def test_first_check_does_nothing(self):
        self.assertIsNone(self.w.check())

    def test_waits_until_file_is_stable(self):
        self.w.check()
        self.touch(self.a, b"a2-partial")
        self.assertIsNone(self.w.check())          # appena cambiato: aspetta
        v = self.w.check()                         # fermo da un controllo: copia
        self.assertEqual(v.reason, "automatico")
        self.assertIsNone(self.w.check())          # niente di nuovo

    def test_still_changing_file_is_not_copied(self):
        self.w.check()
        self.touch(self.a, b"a2")
        self.assertIsNone(self.w.check())
        self.touch(self.a, b"a2-more")
        self.assertIsNone(self.w.check())
        self.assertEqual(len(self.store.list()), 0)

    def test_is_current_protected(self):
        self.w.check(); self.assertFalse(self.w.is_current_protected())
        self.w.check(); self.assertTrue(self.w.is_current_protected())     # copia iniziale fatta
        self.touch(self.a, b"a2")                    # il file cambia
        self.assertFalse(self.w.is_current_protected())


class WatcherMoreTest(unittest.TestCase):
    setUp, tearDown, touch = SaveWatcherTest.setUp, SaveWatcherTest.tearDown, SaveWatcherTest.touch

    def test_initial_version_after_two_stable_checks(self):
        self.assertIsNone(self.w.check())
        v = self.w.check()
        self.assertEqual(v.reason, "automatico")
        self.assertIsNone(self.w.check())

    def test_stat_oserror_is_tolerated_and_retried(self):
        self.w.check()
        self.w.check()  # initial version made
        self.touch(self.a, b"a2")
        real = os.stat
        def failing(path, *a, **k):
            if str(path) == self.a:
                raise OSError("busy")
            return real(path, *a, **k)
        with mock.patch.object(monitor.os, "stat", failing):
            self.assertIsNone(self.w.check())      # no crash, state changed: wait
        self.assertIsNone(self.w.check())          # stat works again: changed, wait
        self.assertIsNotNone(self.w.check())       # stable: copied

    def test_create_oserror_sets_last_error_and_retries(self):
        self.w.check()
        with mock.patch.object(self.store, "create", side_effect=OSError("disk")):
            self.assertIsNone(self.w.check())
            self.assertIn("disk", self.w.last_error)
            self.assertIsNone(self.w.check())          # still failing, still retried
            self.assertIn("disk", self.w.last_error)
        self.assertIsNotNone(self.w.check())
        self.assertIsNone(self.w.last_error)

    def test_create_none_marks_signature_handled(self):
        self.w.check()
        calls = []
        def none_create(reason):
            calls.append(reason)
            return None
        with mock.patch.object(self.store, "create", none_create):
            self.assertIsNone(self.w.check())
            self.assertIsNone(self.w.check())
            self.assertIsNone(self.w.check())
        self.assertEqual(len(calls), 1)

    def test_missing_file(self):
        os.remove(self.b)
        self.w.check()
        v = self.w.check()
        self.assertEqual(v.missing, ("ML00000001",))
        self.assertIsNone(self.w.check())
        self.touch(self.b, b"b2")   # the file reappears
        self.assertIsNone(self.w.check())
        self.assertIsNotNone(self.w.check())

    def test_mark_current_as_handled_skips_restored_files(self):
        self.w.check()
        self.w.check()  # initial version
        self.touch(self.a, b"a-restored")
        self.w.mark_current_as_handled()
        self.assertIsNone(self.w.check())
        self.assertIsNone(self.w.check())
        self.assertEqual(len(self.store.list()), 1)
        self.touch(self.a, b"a-new")   # a later change is still picked up
        self.assertIsNone(self.w.check())
        self.assertIsNotNone(self.w.check())


class FakeProc:
    """Stands in for process.GameProcess: serves blocks by base address."""
    def __init__(self, blocks, found):
        self.blocks, self.found, self.finds = blocks, found, 0
        self.not_regions = set()      # bases no longer a block's own region (stage 24 D-d)
    def alive(self): return True
    def is_block_region(self, base): return base not in self.not_regions
    def close(self): pass
    def find_blocks(self):
        self.finds += 1
        return list(self.found)
    def read_block(self, base): return self.blocks.get(base)


class MonitorExtraTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(DUMP, "rb") as f:
            cls.good = f.read()

    def test_access_denied_then_retries(self):
        cfg = config.register(config.default_config("."), "master", ROMA, "AS Roma")
        m = monitor.Monitor(cfg, pid_finder=lambda: 4242)
        calls = []
        def opener(pid):
            calls.append(pid)
            if len(calls) == 1:
                raise process.AccessDenied("denied")
            return FakeProc({100: self.good}, [100])
        with mock.patch.object(monitor.process, "GameProcess", opener):
            self.assertEqual(m.poll().state, monitor.NO_ACCESS)
            self.assertEqual(m.poll().state, monitor.LOADED)
        self.assertEqual(len(calls), 2)
        self.assertIn("amministratore", monitor.NO_ACCESS)

    def test_set_config_changes_role(self):
        cfg = config.register(config.default_config("."), "master", ROMA, "AS Roma")
        m = monitor.Monitor(cfg, pid_finder=lambda: 4242)
        with mock.patch.object(monitor.process, "GameProcess",
                               lambda pid: FakeProc({100: self.good}, [100])):
            self.assertEqual(m.poll().role, "master")
            m.set_config(config.register(config.default_config("."), "slave", ROMA, "AS Roma"))
            self.assertEqual(m.poll().role, "slave")

    def test_unloaded_plus_unrecognised_is_no_ml(self):
        tpl = bytearray(self.good)
        tpl[UOFF:UOFF + 4] = b"\xff\xff\xff\xff"
        bad = bytearray(self.good)
        bad[0x1642A34:0x1642A38] = bytes([255] * 4)
        proc = FakeProc({100: bytes(tpl), 200: bytes(bad)}, [100, 200])
        m = monitor.Monitor(config.default_config("."), pid_finder=lambda: 4242)
        with mock.patch.object(monitor.process, "GameProcess", lambda pid: proc):
            self.assertEqual(m.poll().state, monitor.NO_ML)

    def test_every_read_block_none_is_no_ml(self):
        proc = FakeProc({}, [100, 200])
        m = monitor.Monitor(config.default_config("."), pid_finder=lambda: 4242)
        with mock.patch.object(monitor.process, "GameProcess", lambda pid: proc):
            self.assertEqual(m.poll().state, monitor.NO_ML)


class StaleBaseTest(unittest.TestCase):
    def setUp(self):
        self.cfg = config.register(config.default_config("."), "master", ROMA, "AS Roma")
        with open(DUMP, "rb") as f:
            self.good = f.read()
        bad = bytearray(self.good)
        bad[0x1642A34:0x1642A38] = bytes([255] * 4)
        self.bad = bytes(bad)

    def monitor(self, proc):
        m = monitor.Monitor(self.cfg, pid_finder=lambda: 4242)
        patcher = mock.patch.object(monitor.process, "GameProcess", lambda pid: proc)
        patcher.start()
        self.addCleanup(patcher.stop)
        return m

    def test_cached_base_with_inconsistent_block_searches_again(self):
        proc = FakeProc({100: self.bad}, found=[100])
        m = self.monitor(proc)
        self.assertEqual(m.poll().state, monitor.BAD_LAYOUT)
        self.assertEqual(proc.finds, 1)
        proc.blocks[200] = self.good   # the game moved the block
        proc.found = [200]
        self.assertEqual(m.poll().state, monitor.LOADED)
        self.assertEqual(proc.finds, 2)

    def test_bad_layout_searches_at_most_once_per_poll(self):
        proc = FakeProc({100: self.bad}, found=[100])
        m = self.monitor(proc)
        for i in range(1, 4):
            self.assertEqual(m.poll().state, monitor.BAD_LAYOUT)
            self.assertEqual(proc.finds, i)

    def test_template_never_cached_then_loads_among_templates(self):
        tpl = bytearray(self.good)
        tpl[UOFF:UOFF + 4] = b"\xff\xff\xff\xff"
        proc = FakeProc({100: bytes(tpl)}, found=[100])
        m = self.monitor(proc)
        for i in range(1, 4):
            self.assertEqual(m.poll().state, monitor.NO_ML)
            self.assertEqual(proc.finds, i)
        proc.blocks[100] = self.good   # the world loads in the old template region
        proc.blocks[200] = bytes(tpl)  # and a new template appears
        proc.found = [100, 200]
        self.assertEqual(m.poll().state, monitor.LOADED)
        self.assertEqual(proc.finds, 4)
        self.assertEqual(m.poll().state, monitor.LOADED)
        self.assertEqual(proc.finds, 4)  # base cached: no search


    def test_cached_base_no_longer_a_block_region_searches_again(self):
        # stage 24 D-d: after a reload the old block stayed readable and consistent at the
        # cached base, but no longer as a region a search lists; the window showed its old
        # date for about a minute while `stato`'s fresh search read the new one
        later = bytearray(self.good)
        old_date = blockmap.current_date(self.good)
        syncfake.set_date(later, old_date + datetime.timedelta(days=9))
        proc = FakeProc({100: self.good}, found=[100])
        m = self.monitor(proc)
        self.assertEqual(m.poll().date, old_date)
        self.assertEqual(proc.finds, 1)
        proc.blocks[200] = bytes(later)       # the new block; the old one left as it was
        proc.found = [200]
        self.assertEqual(m.poll().date, old_date)        # still the block's region: cached
        self.assertEqual(proc.finds, 1)
        proc.not_regions.add(100)
        st = m.poll()
        self.assertEqual((st.state, st.date), (monitor.LOADED, old_date + datetime.timedelta(days=9)))
        self.assertEqual((proc.finds, m.loaded_base()), (2, 200))
        self.assertEqual(m.read_loaded_block(), bytes(later))

    def test_read_loaded_block(self):
        proc = FakeProc({100: self.good}, found=[100])
        m = self.monitor(proc)
        self.assertIsNone(m.read_loaded_block())          # nessuna base prima del primo poll
        m.poll()
        self.assertEqual(m.read_loaded_block(), self.good)
        finds = proc.finds
        proc.blocks[100] = self.bad                       # non più coerente
        self.assertIsNone(m.read_loaded_block())
        self.assertEqual(proc.finds, finds)                # nessuna ricerca


class FakeReader:
    """Stands in for menustate.MenuReader."""
    made = []
    def __init__(self, proc, state=None, boom=False):
        self.proc, self.reads = proc, 0
        self.state = state or menustate.MenuState(True, True, True)
        self.boom = boom
        FakeReader.made.append(self)
    def read(self):
        self.reads += 1
        if self.boom:
            raise OSError("menu")
        return self.state


class MenuStatusTest(unittest.TestCase):
    def setUp(self):
        self.cfg = config.register(config.default_config("."), "master", ROMA, "AS Roma")
        with open(DUMP, "rb") as f:
            self.good = f.read()
        FakeReader.made = []
        self.pid = [4242]
        self.procs = {}
        def opener(pid):
            self.procs[pid] = FakeProc({100: self.good}, [100])
            return self.procs[pid]
        patcher = mock.patch.object(monitor.process, "GameProcess", opener)
        patcher.start()
        self.addCleanup(patcher.stop)

    def monitor(self, factory=FakeReader):
        return monitor.Monitor(self.cfg, pid_finder=lambda: self.pid[0], reader_factory=factory)

    def test_default_reader_is_menu_reader(self):
        default = inspect.signature(monitor.Monitor).parameters["reader_factory"].default
        self.assertIs(default, menustate.MenuReader)
        self.assertEqual(monitor.Status(monitor.NO_GAME).menu, menustate.UNKNOWN)

    def test_loaded_has_the_reader_state(self):
        m = self.monitor()
        s = m.poll()
        self.assertEqual(s.state, monitor.LOADED)
        self.assertEqual(s.menu, menustate.MenuState(True, True, True))
        self.assertEqual(len(FakeReader.made), 1)
        self.assertIs(FakeReader.made[0].proc, self.procs[4242])
        m.poll()
        self.assertEqual(len(FakeReader.made), 1)        # same pid: same reader
        self.assertEqual(FakeReader.made[0].reads, 2)

    def test_other_states_are_unknown_and_do_not_read(self):
        m = self.monitor()
        def empty(pid):
            self.procs[pid] = FakeProc({}, [100])
            return self.procs[pid]
        with mock.patch.object(monitor.process, "GameProcess", empty):
            s = m.poll()
        self.assertEqual((s.state, s.menu), (monitor.NO_ML, menustate.UNKNOWN))
        bad = bytearray(self.good)
        bad[0x1642A34:0x1642A38] = bytes([255] * 4)
        self.procs[4242].blocks[100] = bytes(bad)
        s = m.poll()
        self.assertEqual((s.state, s.menu), (monitor.BAD_LAYOUT, menustate.UNKNOWN))
        self.pid[0] = None
        s = m.poll()
        self.assertEqual((s.state, s.menu), (monitor.NO_GAME, menustate.UNKNOWN))
        self.assertTrue(all(r.reads == 0 for r in FakeReader.made))

    def test_reader_recreated_on_new_pid_and_dropped(self):
        m = self.monitor()
        m.poll()
        self.pid[0] = 5555
        self.assertEqual(m.poll().menu, menustate.MenuState(True, True, True))
        self.assertEqual([r.proc for r in FakeReader.made], [self.procs[4242], self.procs[5555]])
        self.pid[0] = None
        m.poll()                                          # _drop
        self.assertIsNone(m._reader)
        self.pid[0] = 5555
        m.poll()
        self.assertEqual(len(FakeReader.made), 3)         # same pid again: new reader
        m.close()
        self.assertIsNone(m._reader)

    def test_monitor_loaded_base_and_pid(self):
        m = self.monitor()
        self.assertEqual((m.loaded_base(), m.pid()), (None, None))   # no poll yet
        m.poll()
        self.assertEqual((m.loaded_base(), m.pid()), (100, 4242))
        proc = self.procs[4242]
        with mock.patch.object(proc, "find_blocks", side_effect=AssertionError("search")), \
                mock.patch.object(proc, "read_block", side_effect=AssertionError("read")):
            self.assertEqual((m.loaded_base(), m.pid()), (100, 4242))   # cached, no read
        bad = bytearray(self.good)
        bad[0x1642A34:0x1642A38] = bytes([255] * 4)
        proc.blocks[100] = bytes(bad)
        self.assertEqual(m.poll().state, monitor.BAD_LAYOUT)
        self.assertEqual((m.loaded_base(), m.pid()), (None, 4242))     # no loaded block
        proc.blocks[100] = self.good
        m.poll()
        self.pid[0] = None
        m.poll()                                          # game gone
        self.assertEqual((m.loaded_base(), m.pid()), (None, None))

    def test_raising_reader_is_unknown_and_still_loaded(self):
        m = self.monitor(lambda proc: FakeReader(proc, boom=True))
        s = m.poll()
        self.assertEqual((s.state, s.menu), (monitor.LOADED, menustate.UNKNOWN))
        self.assertEqual(s.club.name, "AS Roma")

    def test_read_menu_is_one_fresh_reading_only(self):
        finds = []
        m = monitor.Monitor(self.cfg, pid_finder=lambda: finds.append(1) or self.pid[0],
                            reader_factory=FakeReader)
        self.assertEqual(m.read_menu(), menustate.UNKNOWN)   # no process seen yet
        m.poll()
        r, proc = FakeReader.made[0], self.procs[4242]
        polls, blocks = len(finds), proc.finds
        r.state = menustate.MenuState(False, None, False)    # a submenu opened since
        with mock.patch.object(proc, "read_block", side_effect=AssertionError("block read")):
            self.assertEqual(m.read_menu(), menustate.MenuState(False, None, False))
        self.assertEqual(r.reads, 2)
        self.assertEqual((len(finds), proc.finds), (polls, blocks))   # no process or block search
        r.boom = True
        self.assertEqual(m.read_menu(), menustate.UNKNOWN)
        self.pid[0] = None
        m.poll()                                          # game gone: reader dropped
        self.assertEqual(m.read_menu(), menustate.UNKNOWN)

    def test_raising_factory_is_unknown_and_still_loaded(self):
        def factory(proc):
            raise RuntimeError("no reader")
        m = self.monitor(factory)
        s = m.poll()
        self.assertEqual((s.state, s.menu), (monitor.LOADED, menustate.UNKNOWN))

    def test_real_reader_on_fake_process_is_unknown(self):
        m = self.monitor(menustate.MenuReader)
        s = m.poll()
        self.assertEqual((s.state, s.menu), (monitor.LOADED, menustate.UNKNOWN))

    def test_real_reader_on_real_process_is_unknown(self):
        patcher = mock.patch.object(monitor.process, "GameProcess", process.GameProcess)
        patcher.start()
        self.addCleanup(patcher.stop)
        p = start(DUMP)
        try:
            m = monitor.Monitor(self.cfg, pid_finder=lambda: p.pid)
            s = m.poll()
            self.assertEqual((s.state, s.menu), (monitor.LOADED, menustate.UNKNOWN))
            m.close()
        finally:
            stop(p)


class WatcherErrorTest(unittest.TestCase):
    setUp, tearDown, touch = SaveWatcherTest.setUp, SaveWatcherTest.tearDown, SaveWatcherTest.touch

    def test_create_error_is_kept_and_cleared(self):
        self.w.check()
        self.touch(self.a, b"a2")
        self.assertIsNone(self.w.check())
        with mock.patch.object(self.store, "create", side_effect=PermissionError("locked")):
            self.assertIsNone(self.w.check())
            self.assertIn("locked", self.w.last_error)
        self.assertIsNotNone(self.w.check())
        self.assertIsNone(self.w.last_error)

    def test_save_changing_during_copy_makes_no_version(self):
        self.w.check()
        self.touch(self.a, b"a2")
        self.assertIsNone(self.w.check())
        real = self.store.create
        def racing(reason):
            v = real(reason)
            self.touch(self.a, b"a3-written-during-copy")
            return v
        with mock.patch.object(self.store, "create", racing):
            self.assertIsNone(self.w.check())
        self.assertEqual(self.store.list(), [])
        v = self.w.check()   # stable again: clean version
        self.assertIsNotNone(v)
        with open(os.path.join(v.path, "ML00000000"), "rb") as f:
            self.assertEqual(f.read(), b"a3-written-during-copy")
        self.assertEqual(len(self.store.list()), 1)


class DiscardFailureTest(unittest.TestCase):
    setUp, tearDown, touch = SaveWatcherTest.setUp, SaveWatcherTest.tearDown, SaveWatcherTest.touch

    def test_failed_discard_sets_last_error(self):
        self.w.check()
        self.touch(self.a, b"a2")
        self.w.check()
        real = self.store.create
        def create_then_change(reason):
            v = real(reason)
            self.touch(self.a, b"a3-changed-while-copying")
            return v
        with mock.patch.object(self.store, "create", create_then_change), \
             mock.patch.object(self.store, "discard", return_value=False):
            self.assertIsNone(self.w.check())
        self.assertIn("incompleta", self.w.last_error)
        self.assertIn("n. 1", self.w.last_error)

    def test_failed_discard_marks_version_incomplete(self):
        self.w.check()
        self.touch(self.a, b"a2")
        self.w.check()
        real = self.store.create
        def create_then_change(reason):
            v = real(reason)
            self.touch(self.a, b"a3-changed-while-copying")
            return v
        with mock.patch.object(self.store, "create", create_then_change), \
             mock.patch.object(self.store, "discard", return_value=False):
            self.w.check()
        self.assertTrue(self.store.list()[0].incomplete)

    def test_monitor_reports_unreadable_list(self):
        def boom(): raise OSError("snapshot")
        m = monitor.Monitor(config.default_config("."), pid_finder=boom)
        self.assertFalse(m.process_list_unreadable())
        self.assertTrue(m.game_running())
        self.assertTrue(m.process_list_unreadable())


class RegionMonitorTest(unittest.TestCase):
    """read_region: a fresh search every call (the base moves at every load, sec R 3)."""
    def setUp(self):
        with open(DUMP, "rb") as f:
            self.good = f.read()
        from tests.test_process import region_bytes
        self.region = region_bytes()

    def monitor(self, proc):
        m = monitor.Monitor(config.register(config.default_config("."), "master", ROMA, "AS Roma"),
                            pid_finder=lambda: 4242)
        patcher = mock.patch.object(monitor.process, "GameProcess", lambda pid: proc)
        patcher.start()
        self.addCleanup(patcher.stop)
        return m

    def proc(self):
        proc = FakeProc({100: self.good}, found=[100])
        proc.region_finds, proc.region_base, proc.regions = 0, 0x7000, {}
        def find_region():
            proc.region_finds += 1
            return proc.region_base
        proc.find_region = find_region
        proc.read_region = lambda base: proc.regions.get(base)
        return proc

    def test_monitor_reads_the_region_fresh_each_time(self):
        proc = self.proc()
        m = self.monitor(proc)
        self.assertIsNone(m.read_region())                  # no process before the first poll
        self.assertEqual(proc.region_finds, 0)
        self.assertEqual(m.poll().state, monitor.LOADED)
        proc.regions = {0x7000: self.region}
        self.assertEqual(m.read_region(), (0x7000, self.region))
        moved = bytearray(self.region)
        moved[0x5000] = 1
        proc.region_base, proc.regions = 0x9000, {0x9000: bytes(moved)}   # a load moved it
        self.assertEqual(m.read_region(), (0x9000, bytes(moved)))
        self.assertEqual(proc.region_finds, 2)
        self.assertEqual(proc.finds, 1)                     # the block search is not touched
        self.assertEqual(m.loaded_base(), 100)

    def test_region_not_found_or_not_whole_is_none(self):
        proc = self.proc()
        m = self.monitor(proc)
        m.poll()
        proc.region_base = None                             # zero or several regions
        self.assertIsNone(m.read_region())
        proc.region_base = 0x7000
        self.assertIsNone(m.read_region())                  # read fails
        proc.regions = {0x7000: self.region[:-1]}
        self.assertIsNone(m.read_region())                  # short
        bad = bytearray(self.region)
        bad[8] ^= 1
        proc.regions = {0x7000: bytes(bad)}
        self.assertIsNone(m.read_region())                  # magic gone since the search
        def boom():
            raise OSError("VirtualQueryEx")
        proc.find_region = boom
        self.assertIsNone(m.read_region())                  # never raises
