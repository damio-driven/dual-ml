import struct
import unittest

from dualml.sync import SyncError, clubs, layout, squads
from tests import syncfake

X = 0x001F4023
USER_ENTRY_OFF = layout.SHEET_OFF + layout.USER_SHEET * layout.SHEET_STRIDE


def club_block(entries, shirts=None):
    block = syncfake.blank_block()
    syncfake.put_club(block, X, "X")
    syncfake.put_squad(block, X, entries)
    shirts = shirts if shirts is not None else list(range(1, len(entries) + 1))
    base = layout.club_off(X) + layout.SHIRTS_REL
    struct.pack_into("<40H", block, base, *(shirts + [0] * (40 - len(shirts))))
    return block


def shirts_of(block):
    return list(struct.unpack_from("<40H", block, layout.club_off(X) + layout.SHIRTS_REL))


def raw_entries(block):
    base = clubs.squad_list_off(X)
    return [struct.unpack_from("<II", block, base + 8 * i) for i in range(40)]


def count_of(block):
    return block[layout.club_off(X) + layout.SQUAD_COUNT_REL]


class ClubEditTest(unittest.TestCase):
    def test_club_remove_closes_up_list_and_shirts(self):
        block = club_block([(5, 50), (6, 60), (7, 70)], [9, 8, 7])
        # the game's high word on a kept entry must survive the move
        struct.pack_into("<I", block, clubs.squad_list_off(X) + 16, 0x00010007)
        index = squads.club_remove(block, X, 60)
        self.assertEqual(index, 1)
        self.assertEqual(raw_entries(block)[:3], [(5, 50), (0x00010007, 70), (0xFFFF, 0)])
        self.assertEqual(shirts_of(block)[:3], [9, 7, 0])
        self.assertEqual(count_of(block), 2)

    def test_club_remove_missing_player_raises(self):
        block = club_block([(5, 50)])
        before = bytes(block)
        with self.assertRaises(SyncError):
            squads.club_remove(block, X, 99)
        self.assertEqual(bytes(block), before)

    def test_club_add_lowest_free_shirt(self):
        block = club_block([(5, 50), (6, 60), (7, 70)], [1, 2, 4])
        shirt = squads.club_add(block, X, 8, 80)
        self.assertEqual(shirt, 3)
        self.assertEqual(clubs.squad(bytes(block), X)[3], (8, 80))
        self.assertEqual(shirts_of(block)[:4], [1, 2, 4, 3])
        self.assertEqual(count_of(block), 4)
        self.assertEqual(squads.club_add(block, X, 9, 90, shirt=17), 17)
        self.assertEqual(shirts_of(block)[4], 17)

    def test_club_add_entry_not_free_raises(self):
        block = club_block([(5, 50)])
        struct.pack_into("<II", block, clubs.squad_list_off(X) + 8, 6, 60)   # stale entry at count
        before = bytes(block)
        with self.assertRaises(SyncError):
            squads.club_add(block, X, 8, 80)
        self.assertEqual(bytes(block), before)

    def test_club_add_of_a_player_already_in_the_squad_raises(self):
        # I5: never a duplicate entry (an AI loan whose owner keeps the entry)
        block = club_block([(5, 50), (6, 60)])
        before = bytes(block)
        with self.assertRaisesRegex(SyncError, "already"):
            squads.club_add(block, X, 8, 60)
        self.assertEqual(bytes(block), before)


class ShirtArgumentTest(unittest.TestCase):
    def test_club_add_shirt_zero_takes_the_lowest_free(self):
        block = club_block([(5, 50), (6, 60)], [1, 3])
        self.assertEqual(squads.club_add(block, X, 8, 80, shirt=0), 2)
        self.assertEqual(shirts_of(block)[2], 2)

    def test_club_add_shirt_out_of_range_raises(self):
        for bad in (-1, 100, 70000):
            block = club_block([(5, 50)])
            before = bytes(block)
            with self.assertRaises(SyncError):
                squads.club_add(block, X, 8, 80, shirt=bad)
            self.assertEqual(bytes(block), before)
        self.assertEqual(squads.club_add(club_block([(5, 50)]), X, 8, 80, shirt=99), 99)


def put_list(block, off, values):
    block[off:off + 40] = bytes(values) + bytes([layout.LIST_EMPTY]) * (40 - len(values))


def get_list(block, off):
    return list(block[off:off + 40])


def put_roles(block, list_off, six, seventh):
    entry = list_off - layout.SHEET_LIST_REL
    (a, b), (c, d) = layout.SHEET_ROLES_REL
    block[entry + a:entry + b] = bytes(six)
    block[entry + c:entry + d] = bytes([seventh])


def get_roles(block, list_off):
    entry = list_off - layout.SHEET_LIST_REL
    (a, b), (c, d) = layout.SHEET_ROLES_REL
    return list(block[entry + a:entry + b]), block[entry + c]


def players(n):
    return [(i, 100 + i) for i in range(n)]


class RemapTest(unittest.TestCase):
    def setUp(self):
        self.block = syncfake.blank_block()
        struct.pack_into("<I", self.block, USER_ENTRY_OFF + layout.SHEET_INDEX, layout.USER_SHEET)
        self.off = squads.sheet_list_off(self.block, None)

    def test_remap_xi_leaver_takes_entry_11(self):
        put_list(self.block, self.off, list(range(15)))
        old = players(15)
        new = old[:3] + old[4:]               # index 3 (in the XI) leaves
        self.assertTrue(squads.remap(self.block, self.off, old, new))
        # entry 11 (index 11) takes its place, the rest of the bench shifts, indices above 3 drop by 1
        self.assertEqual(get_list(self.block, self.off)[:15],
                         [0, 1, 2, 10, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, layout.LIST_EMPTY])

    def test_remap_bench_leaver_shifts_indices_and_role_bytes(self):
        put_list(self.block, self.off, list(range(15)))
        put_roles(self.block, self.off, [13, 12, 14, 2, 0xFF, 5], 13)
        old = players(15)
        new = old[:12] + old[13:]             # bench index 12 leaves
        self.assertTrue(squads.remap(self.block, self.off, old, new))
        self.assertEqual(get_list(self.block, self.off)[:15],
                         list(range(12)) + [12, 13, layout.LIST_EMPTY])
        # 13 > 12 becomes 12; 12 (the leaver) goes to list[0]; 14 becomes 13; 0xFF and small stay
        self.assertEqual(get_roles(self.block, self.off), ([12, 0, 13, 2, 0xFF, 5], 12))

    def test_remap_newcomer_takes_first_free_place(self):
        put_list(self.block, self.off, list(range(12)))
        old = players(12)
        new = old + [(40, 900)]
        self.assertTrue(squads.remap(self.block, self.off, old, new))
        self.assertEqual(get_list(self.block, self.off)[:14], list(range(12)) + [12, layout.LIST_EMPTY])

    def test_remap_reorder_returns_false_and_places_nothing(self):
        put_list(self.block, self.off, list(range(12)))
        before = bytes(self.block)
        old = players(12)
        new = [old[1], old[0]] + old[2:] + [(40, 900)]
        self.assertFalse(squads.remap(self.block, self.off, old, new))
        self.assertEqual(bytes(self.block), before)

    def test_remap_leaver_and_reorder_returns_false_with_the_leaver_removed(self):
        put_list(self.block, self.off, list(range(15)))
        put_roles(self.block, self.off, [13, 12, 14, 2, 0xFF, 5], 13)
        old = players(15)
        kept = old[:12] + old[13:]            # index 12 leaves ...
        new = [kept[1], kept[0]] + kept[2:] + [(40, 900)]   # ... and the kept order changes
        self.assertFalse(squads.remap(self.block, self.off, old, new))
        # the leaver is removed, the newcomer (index 14) is not placed, kept indices stay in the old order
        self.assertEqual(get_list(self.block, self.off)[:15],
                         list(range(12)) + [12, 13, layout.LIST_EMPTY])
        self.assertEqual(get_roles(self.block, self.off), ([12, 0, 13, 2, 0xFF, 5], 12))

    def test_remap_compares_by_player_id(self):
        put_list(self.block, self.off, list(range(12)))
        old = players(12)
        new = [(s + 1000, pid) for s, pid in old] + [(40, 900)]   # slots changed, ids equal
        self.assertTrue(squads.remap(self.block, self.off, old, new))
        self.assertEqual(get_list(self.block, self.off)[12], 12)


class SheetTest(unittest.TestCase):
    def test_sheet_list_off_checks_the_index_field(self):
        block = syncfake.blank_block()
        with self.assertRaises(SyncError):
            squads.sheet_list_off(block, X)
        with self.assertRaises(SyncError):
            squads.sheet_list_off(block, None)
        struct.pack_into("<I", block, layout.sheet_off(X) + layout.SHEET_INDEX, X & layout.CLUB_INDEX_MASK)
        struct.pack_into("<I", block, USER_ENTRY_OFF + layout.SHEET_INDEX, layout.USER_SHEET)
        self.assertEqual(squads.sheet_list_off(block, X), layout.sheet_off(X) + layout.SHEET_LIST_REL)
        self.assertEqual(squads.sheet_list_off(block, None), USER_ENTRY_OFF + layout.SHEET_LIST_REL)


if __name__ == "__main__":
    unittest.main()
