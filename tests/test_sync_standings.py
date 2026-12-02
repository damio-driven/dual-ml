import datetime
import struct
import unittest

import collections

from dualml import sync
from dualml.sync import layout as L
from dualml.sync import standings as S
from tests import golden


FREE = (0xFFFF, 0xFFFF)


def region(blocks=None, fill=0, other=None, directory=None):
    """Synthetic region with magic, like the real one: blocks = {index: (comp, year)}
    are blocks in use; other = {index: (u16, u16)} are bare headers; every other
    position is a free block (header FFFF FFFF). directory = {year: [indices]} fills
    one season slot per year (entry i, slot 0) with those block indices."""
    r = bytearray(L.REGION_SIZE)
    struct.pack_into("<I", r, L.REGION_MAGIC_OFF, L.REGION_MAGIC)
    for k in range(L.TABLE_BLOCK_COUNT):
        struct.pack_into("<HH", r, L.table_block_off(k), *FREE)
    for k, (comp, year) in (blocks or {}).items():
        off = L.table_block_off(k)
        struct.pack_into("<HH", r, off, comp, year)
        r[off + 4:off + L.TABLE_BLOCK_STRIDE] = bytes([fill]) * (L.TABLE_BLOCK_STRIDE - 4)
    for k, header in (other or {}).items():
        struct.pack_into("<HH", r, L.table_block_off(k), *header)
    for i, (year, ks) in enumerate((directory or {}).items()):
        o = L.REGION_DIR_OFF + i * L.REGION_DIR_ENTRY + 4
        struct.pack_into("<II", r, o, 1, year)
        for j in range(L.REGION_DIR_SEASON_BLOCK_COUNT):
            v = ks[j] if j < len(ks) else 0xFFFFFFFF
            struct.pack_into("<I", r, o + L.REGION_DIR_SEASON_BLOCKS + 4 * j, v)
    return r


def block_bytes(r, k):
    o = L.table_block_off(k)
    return bytes(r[o:o + L.TABLE_BLOCK_STRIDE])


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

    def test_block_offsets(self):
        # addresses measured on the real game's blocks (layout: proven / seen)
        off = L.table_block_off(1)
        self.assertEqual(off, 0x4660 + 0x187C)
        self.assertEqual(off + L.TABLE_ROWS_REL, 0x61F4)
        self.assertEqual(off + L.PREV_ROWS_REL, 0x65B8)
        self.assertEqual(off + L.SCORERS_REL, 0x69B4)
        self.assertEqual(off + L.ASSISTS_REL, 0x6CE0)
        self.assertEqual(L.table_block_off(10) + L.TABLE_ROWS_REL, 0x13E50)
        self.assertEqual(L.table_block_off(10) + L.SCORERS_REL, 0x14610)
        self.assertEqual(L.table_block_off(10) + L.ASSISTS_REL, 0x1493C)

    def test_in_use(self):
        self.assertTrue(S.in_use((0x12, 2026)))
        for h in ((0, 2026), (0xFFFF, 2026), (0x12, 1999), (0x12, 2200), (0x12, 0xFFFF), FREE):
            self.assertFalse(S.in_use(h), h)

    def test_table_blocks_needs_a_competition_and_a_year(self):
        r = region({1: (0x12, 2026), 3: (0x11, 2026)},
                   other={5: (0, 0), 6: (0xFFFF, 2026), 7: (4, 0), 8: (0x12, 0xFFFF), 9: (0, 2026)})
        self.assertEqual([b.index for b in S.table_blocks(r)], [1, 3])

    def test_table_blocks_stop_at_the_writable_bound(self):
        r = region({1: (0x12, 2026)}, other={600: (0x12, 2026)})
        self.assertEqual([b.index for b in S.table_blocks(r)], [1])

    def test_directory_seasons(self):
        r = region(directory={2026: [3, 4, 9], 2027: [1]})
        # a second slot of entry 0 and a free-id slot
        o = L.REGION_DIR_OFF + 4 + L.REGION_DIR_SEASON
        struct.pack_into("<II", r, o, 2, 2026)
        struct.pack_into("<I", r, o + L.REGION_DIR_SEASON_BLOCKS, 20)
        struct.pack_into("<I", r, o + L.REGION_DIR_SEASON_BLOCKS + 4, 0xFFFFFFFF)
        o2 = L.REGION_DIR_OFF + 2 * L.REGION_DIR_ENTRY + 4
        struct.pack_into("<II", r, o2, L.REGION_DIR_FREE_ID, 2030)
        seasons = S.directory_seasons(r)
        self.assertEqual(seasons[2026], frozenset({3, 4, 9, 20}))
        self.assertEqual(seasons[2027], frozenset({1}))
        self.assertNotIn(2030, seasons)

    def test_bad_region_is_refused(self):
        for f in (lambda a, b: S.copy_tables(a, b), lambda a, b: S.plan_copy(a, b)):
            with self.assertRaises(sync.SyncError):
                f(bytes(10), region())
            with self.assertRaises(sync.SyncError):
                f(region(), bytes(10))
            with self.assertRaises(sync.SyncError):
                f(region(), bytes(L.REGION_SIZE))          # right size, no magic
        with self.assertRaises(sync.SyncError):
            S.directory_seasons(bytes(10))


class PlanCopyTest(unittest.TestCase):
    def verdicts(self, m, s):
        return {v.index: v.verdict for v in S.plan_copy(m, s)}

    def test_every_verdict(self):
        d = {2026: [1, 2, 3, 4, 5, 6]}
        m = region({1: (0x12, 2026), 2: (0x12, 2026), 3: (0x12, 2026), 4: (0x12, 2026),
                    5: (0x12, 2027), 6: (0x12, 2026), 8: (0x12, 2026)}, fill=0xAA, directory=d,
                   other={7: (0, 0)})
        s = region({1: (0x12, 2026), 2: (0x12, 2026), 3: (0x13, 2026), 5: (0x12, 2027),
                    7: (0x12, 2026)}, fill=0xBB, directory=d)
        s[L.table_block_off(2) + 4:L.table_block_off(3)] = m[L.table_block_off(2) + 4:L.table_block_off(3)]
        self.assertEqual(self.verdicts(m, s), {
            1: S.COPY,        # same header, listed in the directory
            2: S.SAME,        # identical block
            3: S.SKIP,        # slave holds another competition
            4: S.COPY,        # slave free, listed
            5: S.SKIP,        # year 2027 not a season of the slave's directory
            6: S.COPY,
            7: S.SKIP,        # master not in use, slave in use
            8: S.COPY_DIR})   # slave free, k not listed

    def test_verdict_fields(self):
        d = {2026: [1]}
        m = region({1: (0x12, 2026)}, directory=d)
        s = region({1: (0x12, 2026)}, fill=1, directory=d)
        self.assertEqual(S.plan_copy(m, s), [S.BlockVerdict(1, (0x12, 2026), (0x12, 2026), S.COPY)])

    def test_neither_in_use_has_no_verdict(self):
        self.assertEqual(S.plan_copy(region(other={3: (0, 0)}), region()), [])

    def test_kind_field_is_never_read(self):
        d = {2026: [1]}
        m = region({1: (0x12, 2026)}, fill=0xAA, directory=d)
        s = region({1: (0x12, 2026)}, fill=0xBB, directory=d)
        struct.pack_into("<I", m, L.table_block_off(1) + 0x08, 3)
        struct.pack_into("<I", s, L.table_block_off(1) + 0x08, 0)
        out, verdicts = S.copy_tables(m, s)
        self.assertEqual([v.verdict for v in verdicts], [S.COPY])
        self.assertEqual(block_bytes(out, 1), block_bytes(m, 1))

    def test_directory_is_never_written(self):
        # master directory differs and lists k; the slave's lists nothing for k
        m = region({1: (0x12, 2026), 2: (0x12, 2026)}, fill=0xAA, directory={2026: [1, 2]})
        s = region({1: (0x12, 2026)}, fill=0xBB, directory={2026: [1]})
        out, verdicts = S.copy_tables(m, s)
        self.assertEqual({v.index: v.verdict for v in verdicts}, {1: S.COPY, 2: S.COPY_DIR})
        self.assertEqual(out[:L.TABLE_BLOCK_OFF], s[:L.TABLE_BLOCK_OFF])
        self.assertEqual(block_bytes(out, 2), block_bytes(s, 2))

    def test_block_600_is_never_written(self):
        m = region({1: (0x12, 2026)}, fill=0xAA, other={600: (0x12, 2026)}, directory={2026: [1, 600]})
        s = region({1: (0x12, 2026)}, fill=0xBB, other={600: (0x12, 2026)}, directory={2026: [1, 600]})
        o = L.table_block_off(600)
        m[o + 4:o + 100] = b"\xCC" * 96
        out, verdicts = S.copy_tables(m, s)
        self.assertEqual([v.index for v in verdicts], [1])
        self.assertEqual(bytes(out[o:]), bytes(s[o:]))

    def test_copy_tables_changes_only_copy_blocks_and_keeps_inputs(self):
        d = {2026: [1]}
        m = region({1: (0x12, 2026), 4: (0x52, 2026)}, fill=0xAA, directory=d)
        s = region({1: (0x12, 2026), 6: (0x11, 2026)}, fill=0xBB, directory=d)
        s[-1] = 0x77
        mc, sc = bytes(m), bytes(s)
        out, verdicts = S.copy_tables(m, s)
        self.assertEqual((bytes(m), bytes(s)), (mc, sc))
        self.assertEqual({v.index: v.verdict for v in verdicts}, {1: S.COPY, 4: S.COPY_DIR, 6: S.SKIP})
        for k, src in ((1, m), (4, s), (6, s)):
            self.assertEqual(block_bytes(out, k), block_bytes(src, k), k)
        self.assertEqual(out[-1], 0x77)

    def test_copy_tables_on_itself_changes_nothing(self):
        r = region({1: (0x12, 2026)}, fill=0xAA, directory={2026: [1]})
        out, verdicts = S.copy_tables(r, r)
        self.assertEqual((bytes(out), verdicts), (bytes(r), ()))


def _counts(verdicts):
    return dict(collections.Counter(v.verdict for v in verdicts))


def _differing_blocks(a, b):
    """Indices of the blocks k < 600 where a and b differ, and whether they differ elsewhere."""
    diff = [k for k in range(L.TABLE_BLOCKS_WRITABLE) if block_bytes(a, k) != block_bytes(b, k)]
    end = L.table_block_off(L.TABLE_BLOCKS_WRITABLE)
    rest = a[:L.TABLE_BLOCK_OFF] != b[:L.TABLE_BLOCK_OFF] or a[end:] != b[end:]
    return diff, rest


class RegionGoldenTest(unittest.TestCase):
    @golden.needs("tables_copy_s14")
    def test_copy_s14_is_byte_exact(self):
        c = golden.case("tables_copy_s14")
        m, live = golden.load(c["master"]), golden.load(c["live_before"])
        written, reloaded = golden.load(c["written"]), golden.load(c["reloaded"])
        out, verdicts = S.copy_tables(m, live)
        self.assertEqual(bytes(out), written)
        self.assertEqual(written, reloaded)
        self.assertEqual(_counts(verdicts), {S.COPY: 111})
        self.assertEqual(_counts(S.plan_copy(m, live)), {S.COPY: 111, S.SAME: 13})
        self.assertEqual(c["verdicts"], {"copy": 111, "same": 13})
        diff, rest = _differing_blocks(live, written)
        self.assertEqual(len(diff), 111)
        self.assertFalse(rest)
        for k in diff:
            self.assertEqual(block_bytes(written, k), block_bytes(m, k), k)

    @golden.needs("tables_skip_s13")
    def test_skip_s13_verdicts(self):
        c = golden.case("tables_skip_s13")
        m, live = golden.load(c["master"]), golden.load(c["live_before"])
        plan = S.plan_copy(m, live)
        self.assertEqual(_counts(plan), {S.COPY: 118, S.COPY_DIR: 62, S.SAME: 6, S.SKIP: 24})
        self.assertEqual(c["verdicts"], {"copy": 118, "copy_dir": 62, "same": 6, "skip": 24})
        by = {v.index: v for v in plan}
        self.assertEqual((by[128].verdict, by[128].slave), (S.SKIP, (0x0C2C, 2027)))
        self.assertEqual((by[129].verdict, by[129].slave), (S.SKIP, (0x102C, 2027)))
        out, verdicts = S.copy_tables(m, live)
        self.assertEqual(_counts(verdicts), {S.COPY: 118, S.COPY_DIR: 62, S.SKIP: 24})
        diff, rest = _differing_blocks(live, out)
        self.assertFalse(rest)
        self.assertEqual(diff, sorted(v.index for v in plan if v.verdict == S.COPY))


if __name__ == "__main__":
    unittest.main()
