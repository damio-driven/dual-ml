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


def put_date4(block: bytearray, off: int, year: int, month: int, day: int) -> None:
    struct.pack_into("<HBB", block, off, year, month, day)


class TimeStateResetTest(unittest.TestCase):
    """Ruling R65 (F-1, D3): the game's load sets byte `0x17894AA` to `0x1D` when the
    time-state date `0x1789488` is behind the block's date (a jump transplant's state).
    Accepted only then, only that byte, only that value; the caller is told (a note)."""

    BYTE = L.TIME_STATE_STOP_BYTE_OFF

    def block(self, behind: bool, value: int) -> bytearray:
        out = bytearray(syncfake.blank_block())
        put_date4(out, L.DATE_OFF, 2027, 2, 4)
        put_date4(out, L.TIME_STATE_DATE_OFF, 2027, 2, 1 if behind else 4)
        out[self.BYTE] = value
        return out

    def reload(self, written: bytes, value: int, *also: int) -> bytes:
        out = bytearray(written)
        out[self.BYTE] = value
        for off in also:
            out[off] ^= 1
        return bytes(out)

    def test_offsets(self):
        self.assertEqual((L.TIME_STATE_DATE_OFF, L.TIME_STATE_STOP_BYTE_OFF), (0x1789488, 0x17894AA))

    def test_dates_differ_and_0x1d_is_accepted_with_a_note(self):
        for before in (0x06, 0x2D, 0x14, 0x00):
            with self.subTest(before=before):
                written = bytes(self.block(True, before))
                reloaded = self.reload(written, 0x1D)
                self.assertEqual(verify.unexpected_after_reload(written, reloaded), [])
                self.assertEqual(verify.reload_notes(written, reloaded), (verify.TIME_STATE_RESET,))

    def test_dates_differ_and_another_value_is_unexpected(self):
        written = bytes(self.block(True, 0x06))
        for value in (0x1C, 0x1E, 0x14, 0x00, 0xFF):
            with self.subTest(value=value):
                reloaded = self.reload(written, value)
                self.assertEqual(verify.unexpected_after_reload(written, reloaded),
                                 [(self.BYTE, self.BYTE + 1)])
                self.assertEqual(verify.reload_notes(written, reloaded), ())

    def test_dates_equal_and_0x1d_is_unexpected(self):
        written = bytes(self.block(False, 0x06))
        reloaded = self.reload(written, 0x1D)
        self.assertEqual(verify.unexpected_after_reload(written, reloaded), [(self.BYTE, self.BYTE + 1)])
        self.assertEqual(verify.reload_notes(written, reloaded), ())

    def test_other_bytes_stay_unexpected(self):
        """The neighbours (the stop record `0x17894A8..0x17894C4`) and a far byte."""
        written = bytes(self.block(True, 0x06))
        for other in (self.BYTE - 2, self.BYTE - 1, self.BYTE + 1, self.BYTE + 2,
                      L.TIME_STATE_DATE_OFF + 0x20, L.TIME_STATE_DATE_OFF + 0x3A, L.TAIL[0] + 8):
            with self.subTest(other=hex(other)):
                reloaded = self.reload(written, 0x1D, other)
                self.assertEqual(verify.unexpected_after_reload(written, reloaded), [(other, other + 1)])
                self.assertEqual(verify.reload_notes(written, reloaded), (verify.TIME_STATE_RESET,))
        # the time-state date itself changed by the reload: unexpected (never excused)
        reloaded = self.reload(written, 0x1D, L.TIME_STATE_DATE_OFF + 3)
        self.assertEqual(verify.unexpected_after_reload(written, reloaded),
                         [(L.TIME_STATE_DATE_OFF + 3, L.TIME_STATE_DATE_OFF + 4)])

    def test_byte_unchanged_is_nothing(self):
        for behind, value in ((True, 0x1D), (True, 0x06), (False, 0x1D), (False, 0x06)):
            with self.subTest(behind=behind, value=value):
                written = bytes(self.block(behind, value))
                reloaded = self.reload(written, value)
                self.assertEqual(verify.unexpected_after_reload(written, reloaded), [])
                self.assertEqual(verify.reload_notes(written, reloaded), ())

    def test_only_the_written_blocks_dates_count(self):
        """The rule reads the written block (the state the transplant left), not the reload."""
        written = bytes(self.block(False, 0x06))
        reloaded = bytearray(self.reload(written, 0x1D))
        put_date4(reloaded, L.DATE_OFF, 2027, 2, 5)
        got = verify.unexpected_after_reload(written, bytes(reloaded))
        self.assertIn((self.BYTE, self.BYTE + 1), got)
        self.assertEqual(verify.reload_notes(written, bytes(reloaded)), ())


class TimeStateLiveFlagTest(unittest.TestCase):
    """Ruling R182 (owner pair 14/12): byte `0x1789510` (`TIME_STATE_DATE_OFF + 0x88`) is 1
    only in a live session after advancing; the game's load clears it. Excused only for
    written 1 -> reloaded 0; every other change there, and its neighbours, stay unexpected."""

    BYTE = L.TIME_STATE_LIVE_FLAG_OFF

    def pair(self, before: int, after: int, *also: int):
        written = bytearray(syncfake.blank_block())
        written[self.BYTE] = before
        reloaded = bytearray(written)
        reloaded[self.BYTE] = after
        for off in also:
            reloaded[off] ^= 1
        return bytes(written), bytes(reloaded)

    def test_offset(self):
        self.assertEqual(self.BYTE, 0x1789510)

    def test_one_to_zero_is_excused(self):
        self.assertEqual(verify.unexpected_after_reload(*self.pair(1, 0)), [])

    def test_other_changes_are_unexpected(self):
        for before, after in ((0, 1), (1, 2), (2, 0), (0, 0x80)):
            with self.subTest(before=before, after=after):
                self.assertEqual(verify.unexpected_after_reload(*self.pair(before, after)),
                                 [(self.BYTE, self.BYTE + 1)])

    def test_neighbours_stay_unexpected(self):
        for other in (self.BYTE - 1, self.BYTE + 1, L.TIME_STATE_DATE_OFF + 0x90):
            with self.subTest(other=hex(other)):
                self.assertEqual(verify.unexpected_after_reload(*self.pair(1, 0, other)),
                                 [(other, other + 1)])


class RealJumpReloadTest(unittest.TestCase):
    """R65 on the game's own reloads (stage-19 analysis sec 2), skipped without the spike
    folder (`DUALML_SPIKE` or its place under the repo root). Jump pairs: the written
    block (date 04/02/2027, time-state date 01/02, byte `0x06`) and its reload (`0x1D`).
    Controls: same-date pairs of stage 19 (no note)."""

    JUMPS = (("dumps19", "J_s_0201_jump_scritto", "J_s_0204_jump_reload"),
             ("dumps19", "J_s_0201_jump2_scritto", "J_s_0204_jump2_reload"),
             ("dumps19", "J_s_0201_jump2_scritto", "J_s_twice1"),
             ("dumps13", "s18_0204_synced_cal_written", "s18_0204_retry_load"))
    SAME_DATE = (("dumps19", "J2_s_0103_scritto", "J2_s_0103_reload"),
                 ("dumps19", "J_m_0103_w1_scritto", "J_m_0103_w1_reload"))

    @classmethod
    def setUpClass(cls):
        from tests.test_sync_turns import real_spike_dir
        spike = real_spike_dir()
        names = {(d, n) for d, *pair in cls.JUMPS + cls.SAME_DATE for n in pair}
        paths = {k: spike / k[0] / (k[1] + ".bin.z") for k in names} if spike else {}
        if not paths or not all(p.is_file() for p in paths.values()):
            raise unittest.SkipTest("stage-19 / stage-13 jump dumps not available")
        cls.paths = paths

    def load(self, folder: str, name: str) -> bytes:
        import zlib
        return zlib.decompress(self.paths[(folder, name)].read_bytes())

    def test_jump_reloads_are_clean_with_the_note(self):
        for folder, w, r in self.JUMPS:
            with self.subTest(written=w, reloaded=r):
                written, reloaded = self.load(folder, w), self.load(folder, r)
                b = L.TIME_STATE_STOP_BYTE_OFF
                self.assertEqual((written[b], reloaded[b]), (0x06, 0x1D))
                self.assertEqual(verify.unexpected_after_reload(written, reloaded), [])
                self.assertEqual(verify.reload_notes(written, reloaded), (verify.TIME_STATE_RESET,))

    def test_same_date_reloads_stay_clean_without_a_note(self):
        for folder, w, r in self.SAME_DATE:
            with self.subTest(written=w, reloaded=r):
                written, reloaded = self.load(folder, w), self.load(folder, r)
                self.assertEqual(verify.unexpected_after_reload(written, reloaded), [])
                self.assertEqual(verify.reload_notes(written, reloaded), ())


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


class QualifierHeaderTest(unittest.TestCase):
    """T11 h6: the u16 at +0x12 of an unplayed 0x__29 detail record, written 0x1D and reloaded 0x06 or
    0x46, is the game's own load-time value; nothing wider is excused."""

    REC = L.DETAIL_OFF + 40 * L.DETAIL_STRIDE

    def pair(self, comp=0x1029, flags=L.FLAGS_UNPLAYED, was=0x1D, now=0x06, reload_flags=None):
        w = bytearray(syncfake.blank_block())
        r = bytearray(w)
        w[self.REC + L.DETAIL_COMP:self.REC + L.DETAIL_COMP + 2] = comp.to_bytes(2, "little")
        r[self.REC + L.DETAIL_COMP:self.REC + L.DETAIL_COMP + 2] = comp.to_bytes(2, "little")
        w[self.REC + L.DETAIL_FLAGS] = flags
        r[self.REC + L.DETAIL_FLAGS] = flags if reload_flags is None else reload_flags
        off = self.REC + L.DETAIL_QUALIFIER_HEADER
        w[off:off + 2] = was.to_bytes(2, "little")
        r[off:off + 2] = now.to_bytes(2, "little")
        return bytes(w), bytes(r)

    def test_the_seen_rewrite_is_excused_for_every_comp_of_the_family(self):
        for comp in (0x429, 0x829, 0xC29, 0x1029, 0x1429, 0x1829):
            for now in (0x06, 0x46):
                with self.subTest(comp=hex(comp), now=hex(now)):
                    self.assertEqual(verify.unexpected_after_reload(*self.pair(comp=comp, now=now)), [])

    def test_anything_wider_is_unexpected(self):
        off = self.REC + L.DETAIL_QUALIFIER_HEADER
        cases = {
            "another comp": self.pair(comp=0x0402),
            "a played record": self.pair(flags=L.FLAGS_PLAYED),
            "played in the reload": self.pair(reload_flags=L.FLAGS_PLAYED),
            "another written value": self.pair(was=0x1C),
            "another reloaded value": self.pair(now=0x07),
        }
        for what, (w, r) in cases.items():
            with self.subTest(what):
                self.assertTrue(verify.unexpected_after_reload(w, r), what)
        w, r = self.pair()
        w2 = bytearray(w)
        w2[off + 2] ^= 1                                  # the byte after the header
        self.assertEqual(verify.unexpected_after_reload(bytes(w2), r), [(off + 2, off + 3)])
        r2 = bytearray(r)
        r2[off + 1] = 1                                   # the high half of the u16 is not zero
        self.assertTrue(verify.unexpected_after_reload(w, bytes(r2)))

    def test_the_rewrite_of_the_s6_pair_is_excused_and_nothing_else_there(self):
        from tests.test_sync_season import dump20
        w, r = dump20("f_S_0827_synced_written"), dump20("f_S_0827_synced_reload")
        if w is None or r is None:
            self.skipTest("stage-20 dumps not available")
        self.assertEqual(verify.unexpected_after_reload(w, r), [])
        self.assertEqual(len(verify._qualifier_header_bytes(w, r, verify.diff_ranges(w, r))), 8)
        bad = bytearray(r)
        bad[verify.diff_ranges(w, r)[0][0] + 5] ^= 1      # any other byte stays a stop
        self.assertTrue(verify.unexpected_after_reload(w, bytes(bad)))
