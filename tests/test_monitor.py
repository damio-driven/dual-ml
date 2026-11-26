import datetime, os, tempfile, time, unittest
from dualml import backups, config, monitor
from tests.test_process import start, stop, DUMP

ROMA = 0x001F4023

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
