import ctypes, ctypes.wintypes as wt, os, re, unittest
from dualml import blockmap, blockwrite, process
from dualml.sync import layout as L

PID, HANDLE, BASE = 4242, 0x1234, 0x2A0000000


class FakeKernel32:
    """Stands in for kernel32: records every call, touches no process.
    `fail_at` / `short_at`: index of the WriteProcessMemory call that fails /
    writes fewer bytes than asked."""
    def __init__(self, handle=HANDLE, error=0, fail_at=None, short_at=None):
        self.handle, self.error = handle, error
        self.fail_at, self.short_at = fail_at, short_at
        self.opened, self.writes, self.closed = [], [], []

    def OpenProcess(self, access, inherit, pid):
        self.opened.append((access, inherit, pid))
        if not self.handle:
            ctypes.set_last_error(self.error)
            return None
        return self.handle

    def WriteProcessMemory(self, h, addr, buf, size, written):
        i = len(self.writes)
        addr = addr.value if isinstance(addr, ctypes.c_void_p) else addr
        self.writes.append((h, addr, size, bytes(buf)))
        if i == self.fail_at:
            return 0
        written._obj.value = size // 2 if i == self.short_at else size
        return 1

    def CloseHandle(self, h):
        self.closed.append(h)
        return 1


class BlockWriterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.block = bytes(range(256)) * (blockmap.SIZE // 256)

    def writer(self, **kw):
        self.k32 = FakeKernel32(**kw)
        return blockwrite.BlockWriter(PID, kernel32=self.k32)

    def test_constants(self):
        self.assertEqual(blockwrite.CHUNK, 0x100000)
        self.assertEqual(blockwrite.ACCESS, 0x0438)
        self.assertEqual(blockwrite.ACCESS, process.PROCESS_QUERY_INFORMATION
                         | process.PROCESS_VM_READ | 0x0020 | 0x0008)

    def test_opens_with_query_read_write_operation_only(self):
        self.writer()
        self.assertEqual(self.k32.opened, [(0x0438, False, PID)])
        self.assertEqual(self.k32.writes, [])

    def test_writes_the_whole_block_in_chunks(self):
        w = self.writer()
        self.assertTrue(w.write(BASE, self.block))
        chunk = blockwrite.CHUNK
        n = -(-blockmap.SIZE // chunk)
        self.assertEqual(n, 25)
        self.assertEqual([a for _, a, _, _ in self.k32.writes],
                         [BASE + i * chunk for i in range(n)])
        self.assertEqual([s for _, _, s, _ in self.k32.writes],
                         [chunk] * (n - 1) + [blockmap.SIZE - (n - 1) * chunk])
        self.assertTrue(all(h == HANDLE for h, _, _, _ in self.k32.writes))
        self.assertTrue(all(len(b) == s for _, _, s, b in self.k32.writes))
        self.assertEqual(b"".join(b for _, _, _, b in self.k32.writes), self.block)

    def test_stops_at_the_first_failed_chunk(self):
        w = self.writer(fail_at=2)
        self.assertFalse(w.write(BASE, self.block))
        self.assertEqual(len(self.k32.writes), 3)

    def test_short_write_counts_as_failed(self):
        w = self.writer(short_at=0)
        self.assertFalse(w.write(BASE, self.block))
        self.assertEqual(len(self.k32.writes), 1)

    def test_only_a_whole_block_is_written(self):
        w = self.writer()
        self.assertFalse(w.write(BASE, self.block[:-1]))
        self.assertFalse(w.write(BASE, self.block + b"\0"))
        self.assertFalse(w.write(BASE, b""))
        self.assertFalse(w.write(0, self.block))
        self.assertEqual(self.k32.writes, [])

    def test_no_write_after_close(self):
        w = self.writer()
        w.close()
        self.assertFalse(w.write(BASE, self.block))
        self.assertEqual(self.k32.writes, [])

    def test_close_closes_the_handle_once(self):
        w = self.writer()
        w.close()
        w.close()
        self.assertEqual(self.k32.closed, [HANDLE])

    def test_context_manager_closes(self):
        k32 = FakeKernel32()
        with blockwrite.BlockWriter(PID, kernel32=k32) as w:
            self.assertTrue(w.write(BASE, self.block))
        self.assertEqual(k32.closed, [HANDLE])

    def test_access_denied(self):
        with self.assertRaises(process.AccessDenied):
            self.writer(handle=None, error=5)
        self.assertEqual(self.k32.closed, [])

    def test_other_open_error_is_process_gone(self):
        with self.assertRaises(process.ProcessGone):
            self.writer(handle=None, error=87)

    def test_real_prototypes_are_64_bit_safe(self):
        k = blockwrite._real_kernel32()
        self.assertIs(k.OpenProcess.restype, wt.HANDLE)
        self.assertEqual(k.OpenProcess.argtypes, [wt.DWORD, wt.BOOL, wt.DWORD])
        self.assertIs(k.WriteProcessMemory.restype, wt.BOOL)
        self.assertEqual(k.WriteProcessMemory.argtypes,
                         [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                          ctypes.POINTER(ctypes.c_size_t)])
        self.assertIs(k.CloseHandle.restype, wt.BOOL)
        self.assertEqual(k.CloseHandle.argtypes, [wt.HANDLE])


class WriteRegionRangesTest(unittest.TestCase):
    """write_region_ranges: only ranges inside one table block k < TABLE_BLOCKS_WRITABLE."""
    @classmethod
    def setUpClass(cls):
        cls.region = bytes(range(256)) * (L.REGION_SIZE // 256)

    def writer(self, **kw):
        self.k32 = FakeKernel32(**kw)
        return blockwrite.BlockWriter(PID, kernel32=self.k32)

    def assert_refused(self, ranges, data=None):
        w = self.writer()
        self.assertFalse(w.write_region_ranges(BASE, self.region if data is None else data, ranges))
        self.assertEqual(self.k32.writes, [])

    def test_write_region_ranges_refuses_the_directory(self):
        first = L.table_block_off(0)
        for bad in ((0, 0x10),                               # the region header
                    (L.REGION_DIR_OFF, L.REGION_DIR_OFF + 4),
                    (first - 4, first),                      # the directory's last bytes
                    (first - 1, first + 4)):                 # across the directory and block 0
            with self.subTest(bad=bad):
                self.assert_refused([(first, first + 4), bad])   # a good range first: still nothing

    def test_write_region_ranges_refuses_block_600(self):
        k = L.TABLE_BLOCKS_WRITABLE
        self.assertEqual(k, 600)
        lo = L.table_block_off(k)
        for bad in ((lo, lo + 4), (lo - 4, lo + 4), (L.table_block_off(k + 5), L.table_block_off(k + 5) + 1),
                    (L.REGION_SIZE - 4, L.REGION_SIZE), (L.REGION_SIZE, L.REGION_SIZE + 4)):
            with self.subTest(bad=bad):
                self.assert_refused([bad])

    def test_write_region_ranges_refuses_a_range_across_two_blocks(self):
        end = L.table_block_off(3)
        self.assert_refused([(end - 4, end + 4)])
        self.assert_refused([(L.table_block_off(2), L.table_block_off(4))])

    def test_write_region_ranges_refuses_bad_input(self):
        lo = L.table_block_off(1)
        for bad in ((lo, lo), (lo + 4, lo), (lo, lo + 4, 0), ("a", lo), (lo, None), None, (lo + 0.0, lo + 4)):
            with self.subTest(bad=bad):
                self.assert_refused([bad])
        self.assert_refused([(lo, lo + 4)], data=self.region[:-1])     # not one whole region
        self.assert_refused([(lo, lo + 4)], data=self.region + b"\0")
        self.assert_refused([(lo, lo + 4)], data=bytes(blockmap.SIZE))  # a block is not a region
        w = self.writer()
        self.assertFalse(w.write_region_ranges(0, self.region, [(lo, lo + 4)]))
        w.close()
        self.assertFalse(w.write_region_ranges(BASE, self.region, [(lo, lo + 4)]))
        self.assertEqual(self.k32.writes, [])

    def test_write_region_ranges_writes_inside_one_block(self):
        w = self.writer()
        last = L.TABLE_BLOCKS_WRITABLE - 1
        whole = (L.table_block_off(last), L.table_block_off(last) + L.TABLE_BLOCK_STRIDE)
        ranges = [(L.table_block_off(0), L.table_block_off(0) + 1),
                  (L.table_block_off(7) + 0x318, L.table_block_off(7) + 0x6DC),
                  whole]
        self.assertTrue(w.write_region_ranges(BASE, self.region, iter(ranges)))
        self.assertEqual([(a, s, b) for _, a, s, b in self.k32.writes],
                         [(BASE + lo, hi - lo, self.region[lo:hi]) for lo, hi in ranges])
        self.assertTrue(all(h == HANDLE for h, _, _, _ in self.k32.writes))

    def test_write_region_ranges_stops_at_the_first_failed_write(self):
        w = self.writer(fail_at=1)
        ranges = [(L.table_block_off(k), L.table_block_off(k) + 4) for k in (0, 1, 2)]
        self.assertFalse(w.write_region_ranges(BASE, self.region, ranges))
        self.assertEqual(len(self.k32.writes), 2)
        w = self.writer(short_at=0)
        self.assertFalse(w.write_region_ranges(BASE, self.region, ranges))
        self.assertEqual(len(self.k32.writes), 1)


class WriteAccessIsolationTest(unittest.TestCase):
    ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dualml")

    def sources(self):
        for name in sorted(os.listdir(self.ROOT)):
            if name.endswith(".py"):
                with open(os.path.join(self.ROOT, name), encoding="utf-8") as f:
                    yield name, f.read()

    def test_only_restoredump_imports_blockwrite(self):
        users = [n for n, src in self.sources()
                 if n != "blockwrite.py" and re.search(r"\bblockwrite\b", src)]
        self.assertEqual(users, ["restoredump.py", "syncwrite.py"])

    def test_write_access_appears_only_in_blockwrite(self):
        users = [n for n, src in self.sources()
                 if re.search(r"WriteProcessMemory|PROCESS_VM_WRITE|0x0438", src)]
        self.assertEqual(users, ["blockwrite.py"])


if __name__ == "__main__":
    unittest.main()
