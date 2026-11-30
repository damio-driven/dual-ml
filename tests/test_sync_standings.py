import datetime
import pickle
import struct
import unittest
import zlib

from dualml import sync
from dualml.sync import layout as L
from dualml.sync import standings as S
from tests import golden


FREE = (0xFFFF, 0xFFFF)


def region(blocks=None, fill=0, other=None):
    """Synthetic region with magic, like the real one: blocks = {index: (comp, year)}
    are valid blocks (u32 1 at +0x08); other = {index: (u16, u16)} are headers that
    are no block; every other position is a free block (header FFFF FFFF)."""
    r = bytearray(L.REGION_SIZE)
    struct.pack_into("<I", r, L.REGION_MAGIC_OFF, L.REGION_MAGIC)
    for k in range(L.TABLE_BLOCK_COUNT):
        struct.pack_into("<HH", r, L.table_block_off(k), *FREE)
    for k, (comp, year) in (blocks or {}).items():
        off = L.table_block_off(k)
        struct.pack_into("<HH", r, off, comp, year)
        r[off + 4:off + L.TABLE_BLOCK_STRIDE] = bytes([fill]) * (L.TABLE_BLOCK_STRIDE - 4)
        struct.pack_into("<I", r, off + L.TABLE_BLOCK_ONE, L.TABLE_BLOCK_ONE_VALUE)
    for k, header in (other or {}).items():
        struct.pack_into("<HH", r, L.table_block_off(k), *header)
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

    def test_table_blocks_needs_a_year_and_the_fixed_word(self):
        r = region({1: (0x12, 2026), 2: (0x52, 2026), 3: (0x11, 2026)},
                   other={5: (0, 0), 6: (0xFFFF, 0), 7: (4, 0), 8: (0x12, 0xFFFF)})
        struct.pack_into("<I", r, L.table_block_off(2) + L.TABLE_BLOCK_ONE, 0)    # no fixed word
        struct.pack_into("<I", r, L.table_block_off(8) + L.TABLE_BLOCK_ONE, 1)    # no year
        self.assertEqual([b.index for b in S.table_blocks(r)], [1, 3])

    def test_copy_tables_replaces_matching_blocks_only(self):
        m = region({1: (0x12, 2026), 4: (0x52, 2026)}, fill=0xAA)
        s = region({1: (0x12, 2026), 6: (0x11, 2026)}, fill=0xBB)
        out, skipped, filled = S.copy_tables(m, s)
        self.assertEqual(skipped, [])
        self.assertEqual(filled, [S.TableBlock(4, L.table_block_off(4), 0x52, 2026)])
        n = L.TABLE_BLOCK_STRIDE
        for k, src in ((1, m), (4, m), (6, s)):
            o = L.table_block_off(k)
            self.assertEqual(bytes(out[o:o + n]), bytes(src[o:o + n]))

    def test_copy_tables_reports_header_mismatch(self):
        m = region({1: (0x12, 2026)}, fill=0xAA)
        s = region({1: (0x12, 2027)}, fill=0xBB)
        out, skipped, filled = S.copy_tables(m, s)
        self.assertEqual(skipped, [S.TableBlock(1, L.table_block_off(1), 0x12, 2026)])
        self.assertEqual((out, filled), (s, []))

    def test_copy_tables_never_touches_what_is_no_block(self):
        # master positions that are no block are not copied; a master block whose slave
        # position is no block (zero header or other data) is skipped
        other = {5: (0, 0), 6: (0xFFFF, 0), 7: (4, 0)}
        m = region({1: (0x12, 2026), 2: (0x52, 2026)}, fill=0xAA, other=other)
        s = region({1: (0x12, 2026)}, fill=0xBB, other={2: (0, 0)})
        s[L.table_block_off(5) + 4] = 0x55                 # slave data at a master "no block"
        out, skipped, filled = S.copy_tables(m, s)
        self.assertEqual(skipped, [S.TableBlock(2, L.table_block_off(2), 0x52, 2026)])
        self.assertEqual(filled, [])
        n = L.TABLE_BLOCK_STRIDE
        for k, src in ((1, m), (2, s), (5, s), (6, s), (7, s)):
            o = L.table_block_off(k)
            self.assertEqual(bytes(out[o:o + n]), bytes(src[o:o + n]), k)

    def test_copy_tables_keeps_directory_and_rest(self):
        m = region({1: (0x12, 2026)}, fill=0xAA)
        s = region({1: (0x12, 2026)}, fill=0xBB)
        m[0x10:0x20] = b"\x11" * 16
        s[0x10:0x20] = b"\x22" * 16
        s[-1] = 0x77
        s_copy, m_copy = bytes(s), bytes(m)
        out, _, _ = S.copy_tables(m, s)
        self.assertEqual(out[0x10:0x20], b"\x22" * 16)
        self.assertEqual(out[-1], 0x77)
        self.assertEqual(bytes(s), s_copy)
        self.assertEqual(bytes(m), m_copy)

    def test_copy_tables_rejects_bad_region(self):
        with self.assertRaises(sync.SyncError):
            S.copy_tables(bytes(10), region())
        with self.assertRaises(sync.SyncError):
            S.copy_tables(region(), bytes(10))
        with self.assertRaises(sync.SyncError):
            S.copy_tables(region(), bytes(L.REGION_SIZE))          # right size, no magic

    def test_copy_tables_keeps_a_slave_block_the_master_has_free(self):
        m = region({1: (0x12, 2026)}, fill=0xAA)                     # index 3 free in the master
        s = region({1: (0x12, 2026), 3: (0x52, 2027)}, fill=0xBB)
        out, skipped, filled = S.copy_tables(m, s)
        o, n = L.table_block_off(3), L.TABLE_BLOCK_STRIDE
        self.assertEqual(bytes(out[o:o + n]), bytes(s[o:o + n]))
        self.assertEqual((skipped, filled), ([], []))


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
            # pickle runs code while loading: this is only safe because the file is the
            # spike's own local snapshot. Never point this loader at a downloaded file.
            regs = pickle.loads(zlib.decompress(f.read()))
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

    def test_table_blocks_of_the_snapshot(self):
        # 0-64 allocated (year 2026), 65-599 free (FFFF FFFF), 600-613 other data.
        # The rulings expected table_blocks = 0-64; with their rule (u32 1 at +0x08)
        # only these 20 qualify: the others hold 3, 2, 6 or 0 there (see layout.py)
        years = [k for k in range(L.TABLE_BLOCK_COUNT)
                 if struct.unpack_from("<H", self.region, L.table_block_off(k) + L.TABLE_HEADER_YEAR)[0]
                 == 2026]
        self.assertEqual(years, list(range(65)))
        self.assertEqual([b.index for b in S.table_blocks(self.region)],
                         [*range(15), 16, 20, 60, 61, 64])
        free = [k for k in range(L.TABLE_BLOCK_COUNT)
                if struct.unpack_from("<HH", self.region, L.table_block_off(k)) == FREE]
        self.assertEqual(free, list(range(65, 600)))

    def test_copy_tables_on_itself_changes_nothing(self):
        out, skipped, filled = S.copy_tables(self.region, self.region)
        self.assertEqual((bytes(out) == self.region, skipped, filled), (True, [], []))


if __name__ == "__main__":
    unittest.main()
