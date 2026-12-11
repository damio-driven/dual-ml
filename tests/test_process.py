import os, struct, subprocess, sys, unittest
from unittest import mock
from dualml import blockmap as bm, process
from dualml.sync import layout as L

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

    def test_is_block_region(self):
        # stage 24 D-d: the monitor's check of its cached base, the region test of find_blocks
        p = start(DUMP)
        try:
            with process.GameProcess(p.pid) as g:
                base = g.find_block()
                self.assertTrue(g.is_block_region(base))
                self.assertFalse(g.is_block_region(base + 0x1000))   # inside, not its start
                self.assertFalse(g.is_block_region(0x10000))           # never allocated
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


class RegionProc(process.GameProcess):
    """A GameProcess that opens nothing: committed regions and memory are given."""
    def __init__(self, regions, memory):
        self.pid, self._h = 0, None
        self.regions, self.memory = regions, memory

    def _committed_regions(self):
        yield from self.regions

    def read(self, addr, size):
        for base, data in self.memory.items():
            if base <= addr and addr + size <= base + len(data):
                return data[addr - base:addr - base + size]
        return None


def region_bytes(magic=L.REGION_MAGIC):
    data = bytearray(L.REGION_SIZE)
    struct.pack_into("<I", data, L.REGION_MAGIC_OFF, magic)
    return bytes(data)


RW, PRIVATE, MAPPED = process.PAGE_READWRITE, process.MEM_PRIVATE, 0x40000


class FindRegionTest(unittest.TestCase):
    def proc(self, regions, memory):
        return RegionProc([(b, s, prot, typ) for b, s, prot, typ in regions], memory)

    def test_find_region_one_hit(self):
        good = region_bytes()
        proc = self.proc([(0x1000000, L.REGION_SIZE, RW, PRIVATE),
                          (0x2000000, L.REGION_SIZE, RW, MAPPED),             # not private
                          (0x3000000, L.REGION_SIZE, 0x02, PRIVATE),          # read only
                          (0x4000000, L.REGION_SIZE, RW | process.PAGE_GUARD, PRIVATE),
                          (0x5000000, L.REGION_SIZE + 0x1000, RW, PRIVATE)],  # another size
                         {b: good for b in (0x1000000, 0x2000000, 0x3000000, 0x4000000)}
                         | {0x5000000: good + bytes(0x1000)})
        self.assertEqual(proc.find_regions(), [0x1000000])
        self.assertEqual(proc.find_region(), 0x1000000)
        self.assertEqual(proc.read_region(0x1000000), good)

    def test_find_region_two_hits_is_none(self):
        good = region_bytes()
        proc = self.proc([(0x1000000, L.REGION_SIZE, RW, PRIVATE),
                          (0x2000000, L.REGION_SIZE, 0x40, PRIVATE)],
                         {0x1000000: good, 0x2000000: good})
        self.assertEqual(proc.find_regions(), [0x1000000, 0x2000000])
        self.assertIsNone(proc.find_region())

    def test_find_region_wrong_magic_is_none(self):
        proc = self.proc([(0x1000000, L.REGION_SIZE, RW, PRIVATE),
                          (0x2000000, L.REGION_SIZE, RW, PRIVATE)],
                         {0x1000000: region_bytes(L.REGION_MAGIC + 1)})   # 0x2000000 unreadable
        self.assertEqual(proc.find_regions(), [])
        self.assertIsNone(proc.find_region())
        self.assertIsNone(proc.read_region(0x2000000))

    def test_no_region_without_a_handle(self):
        g = process.GameProcess.__new__(process.GameProcess)    # closed: nothing is queried
        g._h = None
        self.assertEqual(g.find_regions(), [])
        self.assertIsNone(g.find_region())
        self.assertIsNone(g.read_region(0x1000000))
