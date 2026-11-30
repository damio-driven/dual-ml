import datetime
import pickle
import struct
import unittest
import zlib

from dualml import sync
from dualml.sync import layout as L
from dualml.sync import standings as S
from tests import golden


def region(blocks=None, fill=0):
    """Synthetic region with magic; blocks = {index: (comp, year)}."""
    r = bytearray(L.REGION_SIZE)
    struct.pack_into("<I", r, L.REGION_MAGIC_OFF, L.REGION_MAGIC)
    for k, (comp, year) in (blocks or {}).items():
        off = L.table_block_off(k)
        struct.pack_into("<HH", r, off, comp, year)
        r[off + 4:off + L.TABLE_BLOCK_STRIDE] = bytes([fill]) * (L.TABLE_BLOCK_STRIDE - 4)
    return r


class StandingsTest(unittest.TestCase):
    def test_is_region(self):
        self.assertTrue(S.is_region(region()))
        self.assertFalse(S.is_region(bytes(L.REGION_SIZE)))
        self.assertFalse(S.is_region(bytes(100)))

    def test_table_blocks_lists_headers(self):
        r = region({3: (0x12, 2026), 7: (0x52, 2027)})
        self.assertEqual(S.table_blocks(r), [
            S.TableBlock(3, 0x4660 + 3 * 0x187C, 0x12, 2026),
            S.TableBlock(7, 0x4660 + 7 * 0x187C, 0x52, 2027)])

    def test_block_for_uses_season_year(self):
        r = region({2: (0x12, 2026), 5: (0x12, 2027)})
        self.assertEqual(S.block_for(r, 0x12, datetime.date(2027, 3, 15)).index, 2)
        self.assertEqual(S.block_for(r, 0x12, datetime.date(2027, 7, 1)).index, 5)
        self.assertIsNone(S.block_for(r, 0x99, datetime.date(2027, 3, 15)))

    def test_block_for_prefers_higher_index(self):
        r = region({2: (0x12, 2026), 9: (0x12, 2026)})
        self.assertEqual(S.block_for(r, 0x12, datetime.date(2026, 8, 31)).index, 9)

    def test_copy_tables_replaces_matching_blocks_only(self):
        m = region({1: (0x12, 2026), 4: (0x52, 2026)}, fill=0xAA)
        s = region({1: (0x12, 2026), 6: (0x11, 2026)}, fill=0xBB)
        out, skipped = S.copy_tables(m, s)
        self.assertEqual(skipped, [])
        n = L.TABLE_BLOCK_STRIDE
        for k, src in ((1, m), (4, m), (6, s)):
            o = L.table_block_off(k)
            self.assertEqual(bytes(out[o:o + n]), bytes(src[o:o + n]))

    def test_copy_tables_reports_header_mismatch(self):
        m = region({1: (0x12, 2026)}, fill=0xAA)
        s = region({1: (0x12, 2027)}, fill=0xBB)
        out, skipped = S.copy_tables(m, s)
        self.assertEqual(skipped, [S.TableBlock(1, L.table_block_off(1), 0x12, 2026)])
        self.assertEqual(out, s)

    def test_copy_tables_keeps_directory_and_rest(self):
        m = region({1: (0x12, 2026)}, fill=0xAA)
        s = region({1: (0x12, 2026)}, fill=0xBB)
        m[0x10:0x20] = b"\x11" * 16
        s[0x10:0x20] = b"\x22" * 16
        s[-1] = 0x77
        s_copy, m_copy = bytes(s), bytes(m)
        out, _ = S.copy_tables(m, s)
        self.assertEqual(out[0x10:0x20], b"\x22" * 16)
        self.assertEqual(out[-1], 0x77)
        self.assertEqual(bytes(s), s_copy)
        self.assertEqual(bytes(m), m_copy)

    def test_copy_tables_rejects_bad_region(self):
        with self.assertRaises(sync.SyncError):
            S.copy_tables(bytes(10), region())


def _snapshot():
    d = golden.spike_dir()
    if d is None:
        return None
    p = d / "stage5" / "rs_open.pkz"
    return p if p.is_file() else None


@unittest.skipUnless(_snapshot(), "stage5 rs_open.pkz not available")
class StandingsGoldenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(_snapshot(), "rb") as f:
            regs = pickle.loads(zlib.decompress(f.read()))  # known local spike file
        found = [d for d in regs.values() if len(d) == L.REGION_SIZE]
        cls.region = found[0] if len(found) == 1 else None

    def test_block_offsets(self):
        r = self.region
        self.assertIsNotNone(r)
        self.assertTrue(S.is_region(r))
        b = S.block_for(r, 0x12, datetime.date(2026, 8, 31))
        self.assertEqual(b.off, 0x4660 + 1 * 0x187C)
        self.assertEqual(b.off + L.TABLE_ROWS_REL, 0x61F4)
        self.assertEqual(b.off + L.PREV_ROWS_REL, 0x65B8)
        self.assertEqual(b.off + L.SCORERS_REL, 0x69B4)
        self.assertEqual(b.off + L.ASSISTS_REL, 0x6CE0)
        blocks = {x.index: x for x in S.table_blocks(r)}
        self.assertEqual(blocks[0].off + L.TABLE_ROWS_REL, 0x4978)
        self.assertEqual(blocks[10].off + L.TABLE_ROWS_REL, 0x13E50)
        self.assertEqual(blocks[10].off + L.SCORERS_REL, 0x14610)
        self.assertEqual(blocks[10].off + L.ASSISTS_REL, 0x1493C)


if __name__ == "__main__":
    unittest.main()
