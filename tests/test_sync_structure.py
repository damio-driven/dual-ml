"""Structure of the sync package: module borders and layout names."""
import ast
import datetime
import pathlib
import re
import unittest

from dualml import blockmap
from dualml.sync import layout as L

SYNC = pathlib.Path(__file__).resolve().parent.parent / "dualml" / "sync"
ALLOWED_PRIVATE: set[tuple[str, str]] = set()


def private_uses(source: str) -> list[tuple[str, str]]:
    """(module, name) of every private name imported from, or read on, another module."""
    tree = ast.parse(source)
    modules = set()
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name.startswith("_"):
                    found.append((node.module or "", alias.name))
                else:
                    modules.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                modules.add((alias.asname or alias.name).split(".")[0])
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                and node.value.id in modules and node.attr.startswith("_") \
                and not node.attr.startswith("__"):
            found.append((node.value.id, node.attr))
    return found


class ModuleBorderTest(unittest.TestCase):
    def test_no_private_name_crosses_a_module_border(self):
        for path in sorted(SYNC.glob("*.py")):
            with self.subTest(path.name):
                uses = set(private_uses(path.read_text(encoding="utf-8"))) - ALLOWED_PRIVATE
                self.assertEqual(uses, set())

    def test_the_check_sees_a_private_import(self):
        self.assertEqual(private_uses("from dualml.sync.transplant import _pairings\n"),
                         [("dualml.sync.transplant", "_pairings")])
        self.assertEqual(private_uses("from dualml import blockmap\nblockmap._date_at(b, 0)\n"),
                         [("blockmap", "_date_at")])

    def test_date_at_is_public_and_the_old_name_stays(self):
        raw = bytes(4) + bytes.fromhex("EA070C1F") + bytes.fromhex("FFFF0000")   # 31/12/2026
        self.assertEqual(blockmap.date_at(raw, 4), datetime.date(2026, 12, 31))
        self.assertIsNone(blockmap.date_at(raw, 8))
        self.assertIsNone(blockmap.date_at(raw, 10))
        self.assertIs(blockmap._date_at, blockmap.date_at)


def _inside(off: int, ranges) -> bool:
    return any(lo <= off < hi for lo, hi in ranges)


class PlayerClassesTest(unittest.TestCase):
    """PLAYER_DAILY / PLAYER_TIME against the class column of sec 2.1."""

    # class `a` and `c` fields that no comparison may leave out
    KEPT = (0x00, 0x04, 0x08, 0xFC, 0x108, 0x10A, 0x110, 0x11A, 0x12C, 0x130, 0x134, 0x138, 0x13C, 0x17A)

    def test_time_classes_leave_class_a_and_c_fields(self):
        for off in self.KEPT:
            with self.subTest(off=hex(off)):
                self.assertFalse(_inside(off, L.PLAYER_TIME))
                self.assertFalse(_inside(off, L.PLAYER_DAILY))
        self.assertTrue(_inside(L.PLAYER_FLAGS_REL, L.PLAYER_TIME))
        self.assertTrue(_inside(L.PLAYER_FLAGS_REL, L.PLAYER_DAILY))
        self.assertEqual(L.PLAYER_TIME_MASKS, ((0x10C, 0xC0),))      # bits 0-5 (flags) still compared

    def test_daily_bytes_are_time_bytes(self):
        for lo, hi in L.PLAYER_DAILY:
            for off in range(lo, hi):
                self.assertTrue(_inside(off, L.PLAYER_TIME), hex(off))
        for ranges in (L.PLAYER_DAILY, L.PLAYER_TIME):
            self.assertEqual(list(ranges), sorted(ranges))
            self.assertTrue(all(0 <= lo < hi <= L.PLAYER_STRIDE for lo, hi in ranges))


class RecordBoundaryTest(unittest.TestCase):
    """Stage 11: the last 0x2D bytes of the stride of slot s are player s+1's."""

    def test_boundary_constants(self):
        self.assertEqual((L.PLAYER_NEXT_REL, L.PLAYER_NEXT_SIZE), (0x14F, 0x2D))
        self.assertEqual(L.PLAYER_NEXT_REL + L.PLAYER_NEXT_SIZE, L.PLAYER_STRIDE)

    def test_own_range_is_the_tail_of_the_stride_before_and_the_head_of_his_own(self):
        p = L.player_off(1184)                                 # Wesley França, stage 11
        self.assertEqual(L.player_own_range(1184), (L.player_off(1183) + 0x14F, p + 0x14F))
        self.assertEqual(L.player_own_range(1184), (p - 0x2D, p + 0x14F))

    def test_slot_0_has_no_stride_before_and_takes_nothing_below_the_area(self):
        self.assertEqual(L.player_own_range(0), (L.PLAYERS_OFF, L.PLAYERS_OFF + 0x14F))

    def test_last_slot_and_the_tail_that_belongs_to_no_player(self):
        last = L.PLAYER_COUNT - 1
        self.assertEqual(L.player_own_range(last), (L.player_off(last) - 0x2D, L.player_off(last) + 0x14F))
        for off in (L.player_off(last) + 0x14F, L.player_off(L.PLAYER_COUNT) - 1):
            self.assertIsNone(L.player_owner(off), hex(off))

    def test_adjacent_ranges_touch_and_never_overlap(self):
        for s in (0, 1, 5, L.PLAYER_COUNT - 2):
            with self.subTest(slot=s):
                self.assertEqual(L.player_own_range(s)[1], L.player_own_range(s + 1)[0])

    def test_owner_of_each_byte_matches_the_own_ranges(self):
        for s in (0, 1, 1183, 1184, L.PLAYER_COUNT - 1):
            lo, hi = L.player_own_range(s)
            for off in range(lo, hi):
                self.assertEqual(L.player_owner(off), s, hex(off))
        self.assertEqual(L.player_owner(L.player_off(5) + 0x14E), 5)
        self.assertEqual(L.player_owner(L.player_off(5) + 0x14F), 6)
        self.assertEqual(L.player_owner(L.player_off(5) + 0x17B), 6)
        for off in (0, L.PLAYERS_OFF - 1, L.player_off(L.PLAYER_COUNT)):
            self.assertIsNone(L.player_owner(off), hex(off))


class CompetitionCodesTest(unittest.TestCase):
    def test_competition_codes(self):
        self.assertIn(0x18, L.NATIONAL_CUPS)                 # Coppa Italia (golden cupfix case)
        for league in (0x11, 0x12, 0x52):
            self.assertNotIn(league, L.NATIONAL_CUPS)
        self.assertNotIn(L.FRIENDLY, L.NATIONAL_CUPS)


class LayoutTest(unittest.TestCase):
    def test_values_repeated_from_blockmap_are_equal(self):
        self.assertEqual(L.POINTER, (blockmap.LIVE_POINTER_OFF,
                                     blockmap.LIVE_POINTER_OFF + blockmap.LIVE_POINTER_LEN))
        self.assertEqual(L.DATE_OFF, blockmap._DATE_OFF)
        self.assertEqual(L.USER_CLUB_OFF, blockmap._USER_CLUB_OFF)
        self.assertEqual((L.PLAYERS_OFF, L.PLAYER_STRIDE, L.PLAYER_CLUB_FIELD),
                         (blockmap._PLAYERS_OFF, blockmap._PLAYER_STRIDE, blockmap._PLAYER_CLUB_OFF))
        self.assertEqual((L.CLUBS_OFF, L.CLUB_STRIDE, L.CLUB_NAME_FIELD),
                         (blockmap._CLUBS_OFF, blockmap._CLUB_STRIDE, blockmap._CLUB_NAME_OFF))

    def test_the_loan_mark_is_bit_0_of_the_loan_byte(self):
        # F-12 (R120 S1): +0x11A bit 0 = on loan (dumps: 12,920 loans hold 1, 3, 5 or 7; not
        # one game-made record off loan has bit 0). A returned loan never holds bit 0 but often
        # other bits (F-12 review S-1: a loan cut short leaves 2 / 4 / 6 in 1,402 of 1,481, and
        # the owner may list him after the return). LOAN_MARK_BIT0 False puts back the old
        # test: on loan only with 1, ended only with 0
        from unittest import mock
        self.assertTrue(L.LOAN_MARK_BIT0)
        for value in range(256):
            with self.subTest(value=value):
                self.assertEqual(L.loan_marked(value), value & 1 == 1)
                self.assertEqual(L.loan_cleared(value), value & 1 == 0)
                with mock.patch.object(L, "LOAN_MARK_BIT0", False):
                    self.assertEqual(L.loan_marked(value), value == 1)
                    self.assertEqual(L.loan_cleared(value), value == 0)

    def test_every_layout_name_is_used(self):
        texts = [p.read_text(encoding="utf-8") for p in SYNC.glob("*.py")]
        texts += [p.read_text(encoding="utf-8")
                  for p in pathlib.Path(__file__).resolve().parent.glob("*.py")
                  if p.name != pathlib.Path(__file__).name]
        names = [n for n in vars(L) if n.isupper()]
        self.assertGreater(len(names), 50)
        for name in names:
            with self.subTest(name):
                uses = sum(len(re.findall(r"\b%s\b" % name, t)) for t in texts)
                self.assertGreaterEqual(uses, 2)    # its definition and one use


if __name__ == "__main__":
    unittest.main()
