import os, subprocess, sys, unittest
from unittest import mock
from dualml import blockmap as bm, process

HERE = os.path.dirname(__file__)
DUMP = os.path.join(HERE, "..", "dumps", "roma_start.bin")

def start(*args):
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_game.py"), *args],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "READY"
    return p

def stop(p):
    p.stdin.close(); p.wait(timeout=10); p.stdout.close()

class ProcessTest(unittest.TestCase):
    def test_find_pid_missing(self):
        self.assertIsNone(process.find_pid("no_such_game_123.exe"))

    def test_read_only_access(self):
        p = start("--empty")
        try:
            with process.GameProcess(p.pid) as g:
                self.assertEqual(g.access_mask, 0x0410)
        finally:
            stop(p)

    def test_block_found_and_read(self):
        p = start(DUMP)
        try:
            with process.GameProcess(p.pid) as g:
                base = g.find_block()
                self.assertIsNotNone(base)
                block = g.read_block(base)
                self.assertEqual(len(block), bm.SIZE)
                self.assertEqual(bm.user_club_token(block), 0x001F4023)
        finally:
            stop(p)

    def test_no_block(self):
        p = start("--empty")
        try:
            with process.GameProcess(p.pid) as g:
                self.assertIsNone(g.find_block())
        finally:
            stop(p)

    def test_two_blocks_is_ambiguous(self):
        p = start(DUMP, "--two")
        try:
            with process.GameProcess(p.pid) as g:
                self.assertIsNone(g.find_block())
        finally:
            stop(p)

    def test_find_blocks_lists_every_candidate(self):
        p = start(DUMP, "--two")
        try:
            with process.GameProcess(p.pid) as g:
                bases = g.find_blocks()
                self.assertEqual(len(bases), 2)
                self.assertLess(bases[0], bases[1])  # distinct, ascending
                self.assertIsNone(g.find_block())
        finally:
            stop(p)

    def test_process_exit(self):
        p = start(DUMP)
        g = None
        try:
            g = process.GameProcess(p.pid)
            base = g.find_block()
            self.assertIsNotNone(base)
            stop(p)
            self.assertFalse(g.alive())
            self.assertIsNone(g.read(base, 16))
            self.assertIsNone(g.find_block())
        finally:
            if g is not None:
                g.close()
            if p.poll() is None:
                stop(p)

    def test_access_denied_is_distinct_from_gone(self):
        self.assertFalse(issubclass(process.AccessDenied, process.ProcessGone))
        with mock.patch.object(process._k32, "OpenProcess", return_value=None), \
                mock.patch.object(process.ctypes, "get_last_error", return_value=5):
            with self.assertRaises(process.AccessDenied):
                process.GameProcess(1234)
        with mock.patch.object(process._k32, "OpenProcess", return_value=None), \
                mock.patch.object(process.ctypes, "get_last_error", return_value=87):
            with self.assertRaises(process.ProcessGone):
                process.GameProcess(1234)

    def test_bad_pid(self):
        with self.assertRaises(process.ProcessGone):
            process.GameProcess(0x7FFFFFF0)


class FindPidSnapshotFailureTest(unittest.TestCase):
    def test_snapshot_failure_raises_oserror(self):
        from unittest import mock
        fake = mock.Mock()
        fake.CreateToolhelp32Snapshot.return_value = process.INVALID_HANDLE_VALUE
        with mock.patch.object(process, "_k32", fake):
            with self.assertRaises(OSError):
                process.find_pid()


class FindPidListFailureTest(unittest.TestCase):
    def fake(self, nxt_ok):
        fake = mock.Mock()
        fake.CreateToolhelp32Snapshot.return_value = 77
        fake.Process32FirstW.return_value = True
        fake.Process32NextW.return_value = nxt_ok
        return fake

    def test_midlist_failure_raises(self):
        with mock.patch.object(process, "_k32", self.fake(False)), \
                mock.patch.object(process.ctypes, "get_last_error", return_value=5):
            with self.assertRaises(OSError):
                process.find_pid()

    def test_normal_end_of_list_is_none(self):
        with mock.patch.object(process, "_k32", self.fake(False)), \
                mock.patch.object(process.ctypes, "get_last_error", return_value=18):
            self.assertIsNone(process.find_pid())

    def test_first_failure_raises(self):
        fake = self.fake(False)
        fake.Process32FirstW.return_value = False
        with mock.patch.object(process, "_k32", fake), \
                mock.patch.object(process.ctypes, "get_last_error", return_value=24):
            with self.assertRaises(OSError):
                process.find_pid()
