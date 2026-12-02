"""Verification after reload (sec 6) and outside-overlay check."""
import struct
import unittest

from dualml.sync import SyncError, layout as L, matches, order, verify
from tests import golden, syncfake
from tests.test_sync_same_league import A, B, LG, LIST, three_rounds


def changed(block, edits):
    out = bytearray(block)
    for off, value in edits:
        out[off] ^= value
    return bytes(out)


THIRD = 0x00300003               # club index 3, distinct from A (35) and B (22)


class AfterReloadTest(unittest.TestCase):
    def setUp(self):
        self.base = bytes(syncfake.blank_block())

    def test_pointer_and_0x113_are_expected(self):
        edits = [(L.POINTER[0], 1), (L.POINTER[0] + 3, 7)]
        edits += [(L.player_off(s) + L.PLAYER_FLAGS_REL, 0xC0) for s in (0, 5, L.PLAYER_COUNT - 1)]
        self.assertEqual(verify.unexpected_after_reload(self.base, changed(self.base, edits)), [])

    def test_one_team_sheet_list_is_expected_two_are_not(self):
        """The list area `+0x220` to the entry end also covers the role bytes (sec 1.7)."""
        lst = L.sheet_off(39) + L.SHEET_LIST_REL
        one = [(lst + i, 1) for i in range(20)]
        self.assertEqual(verify.unexpected_after_reload(self.base, changed(self.base, one)), [])
        lst2 = L.sheet_off(40) + L.SHEET_LIST_REL
        got = verify.unexpected_after_reload(self.base, changed(self.base, one + [(lst2 + 3, 1)]))
        self.assertEqual(got, [(lst, lst + 20), (lst2 + 3, lst2 + 4)])

    def test_user_formation_entry_is_not_an_excused_sheet(self):
        lst = L.SHEET_OFF + L.CLUB_COUNT * L.SHEET_STRIDE + L.SHEET_LIST_REL
        self.assertEqual(lst, 0x0CB7D84)
        self.assertEqual(verify.unexpected_after_reload(self.base, changed(self.base, [(lst, 1)])),
                         [(lst, lst + 1)])

    def test_whole_0x113_byte_is_expected_neighbours_are_not(self):
        off = L.player_off(9) + L.PLAYER_FLAGS_REL
        for mask in (0x01, 0x08, 0x38, 0x40, 0xC0, 0xFF):
            self.assertEqual(verify.unexpected_after_reload(self.base, changed(self.base, [(off, mask)])), [])
        for rel in (off - 1, off + 1):
            self.assertEqual(verify.unexpected_after_reload(self.base, changed(self.base, [(rel, 1)])),
                             [(rel, rel + 1)])

    def test_any_other_byte_is_unexpected(self):
        p = L.player_off(3) + L.PLAYER_FLAGS_REL
        sheet = L.sheet_off(7) + L.SHEET_LIST_REL
        edits = [(p - 1, 1), (p, 0x40), (p + 1, 1), (L.POINTER[1], 1), (sheet - 1, 1), (L.TAIL[0], 1)]
        got = verify.unexpected_after_reload(self.base, changed(self.base, edits))
        self.assertEqual(got, sorted([(p - 1, p), (p + 1, p + 2), (sheet - 1, sheet),
                                      (L.TAIL[0], L.TAIL[0] + 1), (L.POINTER[1], L.POINTER[1] + 1)]))

    def test_partial_overlap_keeps_the_unexpected_part(self):
        lst = L.sheet_off(2) + L.SHEET_LIST_REL
        edits = [(lst - 2 + i, 1) for i in range(4)]
        got = verify.unexpected_after_reload(self.base, changed(self.base, edits))
        self.assertEqual(got, [(lst - 2, lst)])

    def test_diff_ranges_public(self):
        x = bytes(10)
        y = bytes([0, 1, 1, 0, 0, 0, 0, 0, 0, 9])
        self.assertEqual(verify.diff_ranges(x, y), [(1, 3), (9, 10)])
        self.assertEqual(verify.diff_ranges(x, x), [])
        edits = [(L.POINTER[0], 1), (L.TAIL[0] + 4097, 2)]
        self.assertEqual(verify.diff_ranges(self.base, changed(self.base, edits)),
                         [(L.TAIL[0] + 4097, L.TAIL[0] + 4098), (L.POINTER[0], L.POINTER[0] + 1)])

    def test_drop_reload_noise_one_sheet_list_yes_two_no(self):
        flag = L.player_off(4) + L.PLAYER_FLAGS_REL
        lst = L.sheet_off(39) + L.SHEET_LIST_REL
        lst2 = L.sheet_off(40) + L.SHEET_LIST_REL
        other = L.TAIL[0] + 8
        one = [(L.POINTER[0], L.POINTER[0] + 3), (flag - 1, flag + 2), (lst, lst + 20), (other, other + 1)]
        self.assertEqual(verify.drop_reload_noise(one), [(flag - 1, flag), (flag + 1, flag + 2),
                                                         (other, other + 1)])
        two = sorted(one + [(lst2 + 3, lst2 + 4)])
        self.assertEqual(verify.drop_reload_noise(two), [(flag - 1, flag), (flag + 1, flag + 2),
                                                         (lst, lst + 20), (lst2 + 3, lst2 + 4),
                                                         (other, other + 1)])
        self.assertEqual(verify.drop_reload_noise(two, max_sheet_lists=2),
                         [(flag - 1, flag), (flag + 1, flag + 2), (other, other + 1)])
        self.assertEqual(verify.drop_reload_noise(one, max_sheet_lists=0),
                         [(flag - 1, flag), (flag + 1, flag + 2), (lst, lst + 20), (other, other + 1)])
        self.assertEqual(verify.drop_reload_noise([]), [])

    def test_drop_reload_noise_is_one_walk(self):
        import time
        n = 100000                                   # 1-byte ranges every 4 bytes of the sheets
        ranges = [(L.SHEET_OFF + 4 * i, L.SHEET_OFF + 4 * i + 1) for i in range(n)]
        t = time.perf_counter()
        got = verify.drop_reload_noise(ranges)
        self.assertLess(time.perf_counter() - t, 2.0)
        self.assertEqual(got, ranges)                # many lists differ: none is excused

    def test_wrong_size_raises(self):
        with self.assertRaises(SyncError):
            verify.unexpected_after_reload(self.base[:-1], self.base)
        with self.assertRaises(SyncError):
            verify.unexpected_after_reload(self.base, self.base[:-1])


class OutsideOverlayTest(unittest.TestCase):
    def setUp(self):
        block = syncfake.blank_block()
        for token, name in ((A, "A"), (B, "B"), (THIRD, "Third")):
            syncfake.put_club(block, token, name)
        self.master = bytes(block)

    def test_outside_overlay_empty_for_overlay_only_diff(self):
        edits = [(L.TAIL[0] + 5, 1), (L.TAIL[1] - 1, 1), (L.FORMATION[0] + 9, 1), (L.POINTER[0], 1)]
        for club in (A, B):
            edits += [(L.club_off(club) + lo, 1) for lo, _ in L.USER_MARKERS_REL]
        slave = changed(self.master, edits)
        self.assertEqual(verify.outside_overlay(self.master, slave, A, B), [])

    def test_outside_overlay_reports_player_record(self):
        off = L.player_off(4) + 0x10
        slave = changed(self.master, [(L.TAIL[0], 1), (off, 1)])
        self.assertEqual(verify.outside_overlay(self.master, slave, A, B), [(off, off + 1)])

    def test_markers_of_a_third_club_are_not_overlay(self):
        off = L.club_off(THIRD) + L.USER_MARKERS_REL[0][0]
        slave = changed(self.master, [(off, 1)])
        self.assertEqual(verify.outside_overlay(self.master, slave, A, B), [(off, off + 1)])

    def test_same_league_allows_order_and_list(self):
        master = bytearray(three_rounds())
        members = sorted(order.members(bytes(master), LG))
        struct.pack_into("<%dI" % len(members), master, LIST, *members)
        master = bytes(master)
        slave = bytearray(order.reorder(master, LG, B))
        struct.pack_into("<%dI" % len(members), slave, LIST, *reversed(members))
        slave[L.TAIL[0] + 1] ^= 1
        self.assertEqual(verify.outside_overlay(master, bytes(slave), A, B, same_league_comp=LG), [])
        self.assertNotEqual(verify.outside_overlay(master, bytes(slave), A, B), [])

    def test_same_league_still_reports_other_bytes(self):
        master = bytearray(three_rounds())
        members = sorted(order.members(bytes(master), LG))
        struct.pack_into("<%dI" % len(members), master, LIST, *members)
        master = bytes(master)
        slave = bytearray(order.reorder(master, LG, B))
        slave[L.player_off(1)] ^= 1
        self.assertEqual(verify.outside_overlay(master, bytes(slave), A, B, same_league_comp=LG),
                         [(L.player_off(1), L.player_off(1) + 1)])

    def test_same_club_raises(self):
        with self.assertRaises(SyncError):
            verify.outside_overlay(self.master, self.master, A, A)

    def test_unknown_club_token_raises(self):
        with self.assertRaises(SyncError):
            verify.outside_overlay(self.master, self.master, A, 0x00100000 | L.CLUB_COUNT)
        with self.assertRaises(SyncError):
            verify.outside_overlay(self.master, self.master, A, B ^ 0x4000)   # right index, other token

    def test_wrong_size_raises(self):
        with self.assertRaises(SyncError):
            verify.outside_overlay(self.master, self.master[:-1], A, B)


def subtract_reference(ranges, allowed):
    """Byte-by-byte reference of `ranges` minus `allowed`."""
    covered = {i for lo, hi in allowed for i in range(lo, hi)}
    out = []
    for lo, hi in ranges:
        for i in range(lo, hi):
            if i in covered:
                continue
            if out and out[-1][1] == i:
                out[-1] = (out[-1][0], i + 1)
            else:
                out.append((i, i + 1))
    return out


class AlsoAllowedTest(unittest.TestCase):
    def setUp(self):
        block = syncfake.blank_block()
        for token, name in ((A, "A"), (B, "B"), (THIRD, "Third")):
            syncfake.put_club(block, token, name)
        self.master = bytes(block)

    def test_subtract_matches_the_byte_reference(self):
        import random
        rnd = random.Random(7)
        for _ in range(200):
            ranges, pos = [], 0
            for _ in range(rnd.randrange(0, 8)):
                pos += rnd.randrange(1, 6)
                end = pos + rnd.randrange(1, 6)
                ranges.append((pos, end))
                pos = end
            allowed = []
            for _ in range(rnd.randrange(0, 6)):
                lo = rnd.randrange(0, 60)
                allowed.append((lo, lo + rnd.randrange(0, 8)))
            self.assertEqual(verify._subtract(ranges, allowed), subtract_reference(ranges, allowed),
                             (ranges, allowed))

    def test_subtract_is_one_walk(self):
        import time
        n = 40000
        ranges = [(10 * i, 10 * i + 5) for i in range(n)]
        allowed = [(10 * i + 1, 10 * i + 2) for i in range(n)]
        t = time.perf_counter()
        got = verify._subtract(ranges, list(reversed(allowed)))
        self.assertLess(time.perf_counter() - t, 5.0)
        self.assertEqual(got[:4], [(0, 1), (2, 5), (10, 11), (12, 15)])
        self.assertEqual(len(got), 2 * n)

    def test_outside_overlay_also_allowed(self):
        off = L.player_off(4) + 0x10
        other = L.player_off(7) + 0x20
        slave = changed(self.master, [(off, 1), (other, 1)])
        self.assertEqual(verify.outside_overlay(self.master, slave, A, B,
                                                also_allowed=[(off, off + 1)]), [(other, other + 1)])
        self.assertEqual(verify.outside_overlay(self.master, slave, A, B), [(off, off + 1), (other, other + 1)])

    def test_unexpected_after_reload_also_allowed(self):
        off = L.player_off(4) + 0x10
        reloaded = changed(self.master, [(off, 1), (L.POINTER[0], 1)])
        self.assertEqual(verify.unexpected_after_reload(self.master, reloaded), [(off, off + 1)])
        self.assertEqual(verify.unexpected_after_reload(self.master, reloaded, also_allowed=[(off - 3, off + 3)]),
                         [])

    def test_club_player_ranges(self):
        block_a, block_b = bytearray(self.master), bytearray(self.master)
        syncfake.put_player(block_a, 5, 77, B)
        syncfake.put_player(block_b, 9, 99, B)
        syncfake.put_player(block_b, 6, 78, THIRD)
        got = verify.club_player_ranges(bytes(block_a), bytes(block_b), B)
        base = L.club_off(B)
        # stage 11: the bytes each player owns, P(s-1)+0x14F .. P(s)+0x14E, not the stride
        self.assertEqual(got, [(L.player_off(4) + 0x14F, L.player_off(5) + 0x14F),
                               (L.player_off(8) + 0x14F, L.player_off(9) + 0x14F)]
                         + [(base + lo, base + hi) for lo, hi in L.SQUAD_PARTS_REL])
        with self.assertRaises(SyncError):
            verify.club_player_ranges(bytes(block_a), bytes(block_b)[:-1], B)

    def test_club_player_ranges_excuse_his_own_abilities_not_the_next_players(self):
        block = bytearray(self.master)
        syncfake.put_player(block, 5, 77, B)                    # slots 4 and 6: no B player
        master = bytes(block)
        allowed = verify.club_player_ranges(master, master, B)
        own = L.player_off(4) + 0x150                           # player 5's abilities (stage 11)
        nxt = L.player_off(5) + 0x150                           # player 6's
        slave = changed(master, [(own, 1), (nxt, 1)])
        self.assertEqual(verify.outside_overlay(master, slave, A, B, also_allowed=allowed), [(nxt, nxt + 1)])
        self.assertEqual(verify.unexpected_after_reload(master, slave, also_allowed=allowed), [(nxt, nxt + 1)])


class SplitByOwnerTest(unittest.TestCase):
    def test_split_by_owner_cuts_at_0x14F(self):
        p9 = L.player_off(9)
        self.assertEqual(verify.split_by_owner([(p9 + 0x14C, p9 + 0x152)]),
                         [(p9 + 0x14C, p9 + 0x14F), (p9 + 0x14F, p9 + 0x152)])

    def test_a_range_inside_one_owner_stays_whole(self):
        p9 = L.player_off(9)
        self.assertEqual(verify.split_by_owner([(p9 + 0x10, p9 + 0x14F), (5, 9)]),
                         [(p9 + 0x10, p9 + 0x14F), (5, 9)])

    def test_cuts_at_the_player_area_ends_and_given_borders(self):
        end = L.player_off(L.PLAYER_COUNT)
        self.assertEqual(verify.split_by_owner([(L.PLAYERS_OFF - 2, L.PLAYERS_OFF + 2), (end - 2, end + 2)]),
                         [(L.PLAYERS_OFF - 2, L.PLAYERS_OFF), (L.PLAYERS_OFF, L.PLAYERS_OFF + 2),
                          (end - 2, end), (end, end + 2)])
        self.assertEqual(verify.split_by_owner([(10, 20)], [15, 10, 99]), [(10, 15), (15, 20)])

    def test_a_long_range_is_cut_at_every_record_boundary(self):
        p3, p6 = L.player_off(3), L.player_off(6)
        cut = verify.split_by_owner([(p3, p6)])
        self.assertEqual([lo for lo, _ in cut],
                         [p3] + [L.player_off(s) + 0x14F for s in (3, 4, 5)])
        self.assertEqual(cut[-1][1], p6)


class GoldenVerifyTest(unittest.TestCase):
    def test_reloads_show_only_expected_differences(self):
        for c in golden.cases("block"):
            if not c.get("reloaded") or not golden.available(c["id"]):
                continue
            with self.subTest(c["id"]):
                written, reloaded = golden.load(c["written"]), golden.load(c["reloaded"])
                self.assertEqual(verify.unexpected_after_reload(written, reloaded), [])

    @golden.needs("loop_jump_keep_b")
    def test_observation_date_jump_reload_changes_bits_3_to_5(self):
        """Documents what was seen; excuses nothing (the byte is excused as a whole)."""
        c = golden.case("loop_jump_keep_b")
        written, reloaded = golden.load(c["written"]), golden.load(c["reloaded"])
        xors = []
        for slot in range(L.PLAYER_COUNT):
            off = L.player_off(slot) + L.PLAYER_FLAGS_REL
            if written[off] != reloaded[off]:
                xors.append(written[off] ^ reloaded[off])
        self.assertEqual(len(xors), 175)
        self.assertTrue(all(x & 0xC0 == 0 and x & 0x38 for x in xors))   # bits 6-7 equal, 3-5 changed
        self.assertEqual(sorted(set(xors)), [0x08, 0x10, 0x18, 0x20, 0x28, 0x30, 0x38])

    def check_overlay(self, case_id):
        c = golden.case(case_id)
        master = golden.load(c["master"])
        comp = None
        if c["same_league"]:
            comp = matches.league_of(master, c["a"])
            self.assertIsNotNone(comp)
        got = verify.outside_overlay(master, golden.load(c["written"]), c["a"], c["b"], comp)
        self.assertEqual(got, [])

    @golden.needs("loop_same_date_diff_r3")
    def test_loop_diff_league_is_overlay_only(self):
        self.check_overlay("loop_same_date_diff_r3")

    @golden.needs("loop_same_date_same")
    def test_loop_same_league_is_overlay_only(self):
        self.check_overlay("loop_same_date_same")

    @golden.needs("loop_jump_keep_b")
    def test_loop_jump_keep_b_is_overlay_plus_b_players(self):
        c = golden.case("loop_jump_keep_b")
        master, written = golden.load(c["master"]), golden.load(c["written"])
        comp = matches.league_of(master, c["a"]) if c["same_league"] else None
        plain = verify.outside_overlay(master, written, c["a"], c["b"], comp)
        self.assertEqual((len(plain), sum(hi - lo for lo, hi in plain)), (103, 160))   # B's records only
        allowed = verify.club_player_ranges(master, written, c["b"])
        self.assertEqual(verify.outside_overlay(master, written, c["a"], c["b"], comp, also_allowed=allowed), [])


if __name__ == "__main__":
    unittest.main()
