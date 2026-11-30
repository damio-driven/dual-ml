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


class GoldenVerifyTest(unittest.TestCase):
    def test_reloads_show_only_expected_differences(self):
        for c in golden.cases():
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


if __name__ == "__main__":
    unittest.main()
