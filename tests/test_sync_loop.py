"""Loop transplant master -> slave, same date and date jump (sec 4.d, 4.e)."""
import datetime
import struct
import unittest

from dualml.sync import SyncError, bmatches, clubs, layout, order, overlay, transplant, turns
from tests import golden, syncfake
from tests import test_sync_birth as diff
from tests import test_sync_same_league as same

D = datetime.date
A, B, C, E = diff.A, diff.B, diff.C, diff.E
LA, LB = diff.LA, diff.LB
B_MATCH = 3684                       # B - E, first matchday of LB
CUP = 0x18                           # a national cup: not B's league
CUP_MATCHES = (5473, 5474, 5475)


def set_stat_comp(block, token, comp):
    struct.pack_into("<H", block, layout.club_off(token) + layout.STAT_SLOTS_REL[0], comp)


def loop_pair():
    """(master, slave) after the births, different leagues, same date 01/08/2026.

    Both worlds hold the slave's LB draw and list (sec 4.b); every club has its
    league's stat slot; the year of the date unit is set for the day calendar.
    """
    master, slave = diff.pair()
    for lo, hi in order.league_ranges(bytes(slave), LB):
        master[lo:hi] = slave[lo:hi]
    diff.put_list(master, diff.LIST_B, [B, E])
    for block in (master, slave):
        for token, comp in ((A, LA), (C, LA), (B, LB), (E, LB)):
            set_stat_comp(block, token, comp)
        struct.pack_into("<H", block, layout.YEAR_OFF, 2026)
    return master, slave


def play(block, number, home_goals, away_goals, entry=0):
    """Mark detail `number` played with a score and one player-entry byte."""
    off = layout.detail_off(number)
    block[off + layout.DETAIL_FLAGS] |= layout.FLAG_PLAYED
    block[off + layout.DETAIL_HOME_GOALS] = home_goals
    block[off + layout.DETAIL_AWAY_GOALS] = away_goals
    block[off + 0x24] = entry


def user_ranges(a, b):
    ranges = [layout.TAIL, layout.FORMATION, layout.POINTER]
    for token in (a, b):
        ranges += [(layout.club_off(token) + lo, layout.club_off(token) + hi)
                   for lo, hi in layout.USER_MARKERS_REL]
    return ranges


class LoopTest(unittest.TestCase):
    def test_loop_refuses_backward_jump(self):
        master, slave = loop_pair()
        syncfake.set_date(master, D(2026, 8, 1))
        syncfake.set_date(slave, D(2026, 8, 4))
        with self.assertRaisesRegex(SyncError, "backward"):
            transplant.loop_slave(bytes(master), bytes(slave), A, B)

    def test_loop_same_date_takes_master_world_keeps_user_overlay(self):
        master, slave = loop_pair()
        syncfake.put_player(master, 9, 99, C)
        syncfake.put_player(slave, 9, 99, C)
        master[layout.player_off(9) + 0x30] = 5               # the master's world
        slave[layout.player_off(9) + 0x30] = 6                # the slave's own simulation
        play(master, 380, 1, 0)                               # A's match, master only
        play(slave, 380, 0, 3)
        struct.pack_into("<H", master, layout.DATE_UNIT[0], 212)   # day of year, before the tail
        slave[layout.TAIL[0] + 0x100000] = 0xAB               # user-side data of the slave
        slave[layout.FORMATION[0] + 0x10] = 0xCD
        slave[layout.club_off(A) + layout.USER_MARKERS_REL[0][0]] = 0x5A
        m0, s0 = bytes(master), bytes(slave)
        res = transplant.loop_slave(m0, s0, A, B)
        self.assertIsInstance(res, transplant.LoopResult)
        self.assertIsInstance(res.block, bytearray)
        expected = bytearray(m0)
        for lo, hi in user_ranges(A, B):
            expected[lo:hi] = s0[lo:hi]
        expected[layout.DATE_UNIT[0]:layout.DATE_UNIT[1]] = m0[layout.DATE_UNIT[0]:layout.DATE_UNIT[1]]
        changed = overlay.rebuild_daycal(expected, B)
        self.assertEqual(syncfake.diff_ranges(bytes(res.block), bytes(expected)), [])
        self.assertEqual(bytes(res.block[layout.POINTER[0]:layout.POINTER[1]]),
                         s0[layout.POINTER[0]:layout.POINTER[1]])
        self.assertEqual((res.days_jumped, res.kept_b_matches, res.recomputed, res.agenda_changed,
                          res.skipped_b_matches, res.ai_played_b_matches), (0, (), (), 0, (), ()))
        self.assertEqual((res.lost_cup_placements, res.b_records_differ, res.b_squad_differs,
                          res.replaced_master_results, res.needs_timestate), ((), 0, False, (), False))
        self.assertEqual(res.daycal_changed, changed)
        self.assertGreater(changed, 0)
        self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def test_loop_keeps_b_match_played_only_in_slave(self):
        master, slave = loop_pair()
        play(slave, B_MATCH, 2, 1, entry=0x33)
        a_slot = layout.club_off(A) + layout.STAT_SLOTS_REL[0]
        master[a_slot + layout.STAT_POINTS_REL] = 7           # A's league: not recomputed
        m0, s0 = bytes(master), bytes(slave)
        res = transplant.loop_slave(m0, s0, A, B)
        out = bytes(res.block)
        off = layout.detail_off(B_MATCH)
        lo, hi = off + layout.DETAIL_RESULT_REL[0], off + layout.DETAIL_RESULT_REL[1]
        self.assertEqual(out[lo:hi], s0[lo:hi])
        self.assertEqual(out[off + layout.DETAIL_FLAGS], m0[off + layout.DETAIL_FLAGS] | layout.FLAG_PLAYED)
        self.assertEqual(out[off:off + layout.DETAIL_FLAGS], m0[off:off + layout.DETAIL_FLAGS])
        self.assertEqual(res.kept_b_matches, (B_MATCH,))
        self.assertEqual(res.recomputed, (LB,))
        self.assertEqual(clubs.read_stat(out, B, LB), clubs.Stat(LB, 3, 1, 1, 0, 0, 0, 2, 1, 0))
        self.assertEqual(clubs.read_stat(out, E, LB), clubs.Stat(LB, 0, 1, 0, 0, 1, 0, 1, 2, 1))
        self.assertEqual(out[a_slot + layout.STAT_POINTS_REL], 7)

    def test_loop_slave_result_replaces_another_master_result(self):
        master, slave = loop_pair()
        play(slave, B_MATCH, 2, 1, entry=0x33)
        play(master, B_MATCH, 0, 0, entry=0x44)               # the master's AI result
        res = transplant.loop_slave(bytes(master), bytes(slave), A, B)
        off = layout.detail_off(B_MATCH)
        lo, hi = layout.DETAIL_RESULT_REL
        self.assertEqual(bytes(res.block[off + lo:off + hi]), bytes(slave[off + lo:off + hi]))
        self.assertEqual(res.kept_b_matches, (B_MATCH,))
        self.assertEqual(res.replaced_master_results, (bmatches.Overwritten(B_MATCH, (0, 0), (2, 1)),))

    def test_loop_master_unplayed_is_not_a_replaced_result(self):
        master, slave = loop_pair()
        play(slave, B_MATCH, 2, 1, entry=0x33)
        res = transplant.loop_slave(bytes(master), bytes(slave), A, B)
        self.assertEqual((res.kept_b_matches, res.replaced_master_results), ((B_MATCH,), ()))

    def test_loop_does_not_copy_a_match_the_master_already_holds(self):
        master, slave = loop_pair()
        play(slave, B_MATCH, 2, 1, entry=0x33)
        play(master, B_MATCH, 2, 1, entry=0x33)
        res = transplant.loop_slave(bytes(master), bytes(slave), A, B)
        self.assertEqual((res.kept_b_matches, res.recomputed), ((), ()))

    def test_loop_keeps_cup_result_part_only_and_recomputes_nothing(self):
        master, slave = loop_pair()
        cup_md = diff.md_off(2 * diff.ROUNDS)
        pairs = [(CUP_MATCHES[0], B, E), (CUP_MATCHES[1], E, B), (CUP_MATCHES[2], B, E)]
        # (master flags, slave flags, expected): M's flags with S's bit 0x40 only
        flags = ((0x10, 0x50, 0x50), (0x00, 0x40, 0x40), (0x10, 0x60, 0x50))
        cup_stat = struct.pack(layout.STAT_HEAD_FORMAT + "III", CUP, 9, 4, 3, 0, 1, 1, 8, 2, 3)
        for block, hour, extra in ((master, 17, 1), (slave, 20, 0)):
            syncfake.put_matchday(block, cup_md, CUP, 0, pairs)
            for i, (number, home, away) in enumerate(pairs):
                syncfake.put_detail(block, number, CUP, 0, D(2026, 9, 1 + i), home, away)
                off = layout.detail_off(number)
                struct.pack_into("<II", block, off + 0x0C, extra, hour)   # +0x0C, kick-off hour
            for token in (B, E):
                slot = layout.club_off(token) + layout.STAT_SLOTS_REL[1]
                block[slot:slot + layout.STAT_SLOT_SIZE] = cup_stat
        for (number, _, _), (mf, sf, _) in zip(pairs, flags):
            off = layout.detail_off(number)
            master[off + layout.DETAIL_FLAGS] = mf
            play(slave, number, 2, 1, entry=0x40 + number % 16)
            slave[off + layout.DETAIL_FLAGS] = sf
        m0, s0 = bytes(master), bytes(slave)
        res = transplant.loop_slave(m0, s0, A, B)
        out = bytes(res.block)
        lo, hi = layout.DETAIL_RESULT_REL
        for (number, _, _), (_, _, want) in zip(pairs, flags):
            off = layout.detail_off(number)
            self.assertEqual(out[off + layout.DETAIL_FLAGS], want, number)
            self.assertEqual(out[off:off + layout.DETAIL_FLAGS], m0[off:off + layout.DETAIL_FLAGS])
            self.assertEqual(out[off + layout.DETAIL_FLAGS + 1:off + lo],
                             m0[off + layout.DETAIL_FLAGS + 1:off + lo])
            self.assertEqual(out[off + lo:off + hi], s0[off + lo:off + hi])
        self.assertEqual(res.kept_b_matches, CUP_MATCHES)
        self.assertEqual(res.recomputed, ())
        for token in (B, E):
            slot = layout.club_off(token) + layout.STAT_SLOTS_REL[1]
            self.assertEqual(out[slot:slot + layout.STAT_SLOT_SIZE], cup_stat)

    def test_loop_reports_b_match_played_by_master_ai(self):
        master, slave = loop_pair()
        syncfake.set_date(master, D(2026, 8, 26))
        syncfake.set_date(slave, D(2026, 8, 23))
        play(master, B_MATCH, 1, 1, entry=0x55)               # the master's AI played B - E
        clash = CUP_MATCHES[0]
        for block in (master, slave):                         # A - B, played by the master's user
            syncfake.put_detail(block, clash, CUP, 0, D(2026, 8, 24), A, B)
        play(master, clash, 0, 2)
        m0 = bytes(master)
        with self.assertRaisesRegex(SyncError, "AI.*%d" % B_MATCH):
            transplant.loop_slave(m0, bytes(slave), A, B)
        self.assertEqual(turns.master_passed_b_match(m0, bytes(slave), A, B), (B_MATCH,))
        res = transplant.loop_slave(m0, bytes(slave), A, B, accept_ai_played=True)
        self.assertEqual(res.ai_played_b_matches, (B_MATCH,))
        self.assertEqual(res.kept_b_matches, ())
        for number in (B_MATCH, clash):                       # bytes are the master's
            off = layout.detail_off(number)
            self.assertEqual(bytes(res.block[off:off + layout.DETAIL_STRIDE]),
                             m0[off:off + layout.DETAIL_STRIDE])

    def test_loop_reports_b_match_missing_in_master(self):
        master, slave = loop_pair()
        friendly, other = 10277, 10278
        syncfake.put_detail(slave, friendly, 0x67, 0, D(2026, 8, 5), B, E, played=True, goals=(3, 0))
        syncfake.put_detail(slave, other, 0x67, 0, D(2026, 8, 6), E, B, played=True, goals=(1, 1))
        syncfake.put_detail(master, other, 0x67, 0, D(2026, 8, 6), E, C)   # other clubs there
        m0 = bytes(master)
        res = transplant.loop_slave(m0, bytes(slave), A, B)
        self.assertEqual(res.skipped_b_matches, (friendly, other))
        self.assertEqual((res.kept_b_matches, res.recomputed), ((), ()))
        for number in (friendly, other):                      # block bytes stay the master's
            off = layout.detail_off(number)
            self.assertEqual(bytes(res.block[off:off + layout.DETAIL_STRIDE]),
                             m0[off:off + layout.DETAIL_STRIDE])

    def test_loop_keep_b_players_only_when_asked(self):
        master, slave = loop_pair()
        for block in (master, slave):
            syncfake.put_player(block, 5, 77, B)
            syncfake.put_squad(block, B, [(5, 77)])
        slave[layout.player_off(5) + 0x30] = 9                # the slave's version of B's player
        slave[layout.club_off(B) + 0x29A] = 7                 # a squad-parts byte
        m0, s0 = bytes(master), bytes(slave)
        p, end = layout.player_own_range(5)                    # stage 11: the bytes player 5 owns
        shirt = layout.club_off(B) + 0x29A
        plain = transplant.loop_slave(m0, s0, A, B).block
        self.assertEqual(bytes(plain[p:end]), m0[p:end])
        self.assertEqual(plain[shirt], m0[shirt])
        kept = transplant.loop_slave(m0, s0, A, B, keep_b_players=True).block
        self.assertEqual(bytes(kept[p:end]), s0[p:end])
        self.assertEqual(kept[shirt], s0[shirt])
        differ = syncfake.diff_ranges(bytes(plain), bytes(kept))
        self.assertTrue(all(p <= lo and hi <= end or lo == shirt for lo, hi in differ))

    def test_loop_reports_b_records_that_differ(self):
        master, slave = loop_pair()
        for block in (master, slave):
            syncfake.put_player(block, 5, 77, B)
            syncfake.put_player(block, 6, 78, B)
            syncfake.put_squad(block, B, [(5, 77), (6, 78)])
        res = transplant.loop_slave(bytes(master), bytes(slave), A, B)
        self.assertEqual((res.b_records_differ, res.b_squad_differs), (0, False))
        slave[layout.player_off(6) + layout.PLAYER_FLAGS_REL] ^= 0xC0     # volatile byte: ignored
        res = transplant.loop_slave(bytes(master), bytes(slave), A, B)
        self.assertEqual((res.b_records_differ, res.b_squad_differs), (0, False))
        slave[layout.player_off(5) + 0x30] = 9                             # a renewal in the slave
        slave[layout.club_off(B) + 0x29A] = 7                              # a shirt number
        for keep in (False, True):                                          # counted before the copy
            with self.subTest(keep_b_players=keep):
                res = transplant.loop_slave(bytes(master), bytes(slave), A, B, keep_b_players=keep)
                self.assertEqual((res.b_records_differ, res.b_squad_differs), (1, True))

    def test_loop_refuses_a_jump_out_of_deadline_day(self):
        for deadline, later in ((D(2026, 8, 31), D(2026, 9, 2)), (D(2027, 1, 31), D(2027, 2, 3))):
            with self.subTest(deadline=deadline):
                master, slave = loop_pair()
                syncfake.set_date(master, later)
                syncfake.set_date(slave, deadline)
                with self.assertRaisesRegex(SyncError, "deadline"):
                    transplant.loop_slave(bytes(master), bytes(slave), A, B)
                res = transplant.loop_slave(bytes(master), bytes(slave), A, B, allow_deadline_jump=True)
                self.assertTrue(res.needs_timestate)
                self.assertEqual(res.days_jumped, (later - deadline).days)

    def test_loop_on_deadline_day_without_jump_or_from_another_day(self):
        for slave_date, master_date in ((D(2026, 8, 31), D(2026, 8, 31)), (D(2026, 8, 30), D(2026, 9, 2))):
            with self.subTest(slave=slave_date, master=master_date):
                master, slave = loop_pair()
                syncfake.set_date(master, master_date)
                syncfake.set_date(slave, slave_date)
                res = transplant.loop_slave(bytes(master), bytes(slave), A, B)
                self.assertFalse(res.needs_timestate)

    def test_loop_date_jump_takes_the_masters_date(self):
        master, slave = loop_pair()
        syncfake.set_date(master, D(2026, 8, 26))
        syncfake.set_date(slave, D(2026, 8, 23))
        res = transplant.loop_slave(bytes(master), bytes(slave), A, B)
        self.assertEqual(res.days_jumped, 3)
        lo, hi = layout.DATE_UNIT
        self.assertEqual(bytes(res.block[lo:hi]), bytes(master[lo:hi]))

    def test_loop_rejects_a_pair_that_is_not_one(self):
        master, slave = loop_pair()
        with self.assertRaises(SyncError):
            transplant.loop_slave(bytes(slave), bytes(master), A, B)


def same_league_loop_pair():
    master, slave = same.same_league_pair()
    master, slave = bytearray(master), bytearray(slave)
    for block in (master, slave):
        for token in (same.A, same.B, same.C1, same.C2):
            set_stat_comp(block, token, same.LG)
    return master, slave


class SameLeagueLoopTest(unittest.TestCase):
    def test_loop_same_league_matches_b_through_reorder(self):
        master, slave = same_league_loop_pair()
        play(slave, same.FIRST, 1, 0, entry=0x21)             # C2 - B, first in the slave's order
        res = transplant.loop_slave(bytes(master), bytes(slave), same.A, same.B)
        out = bytes(res.block)
        off = layout.detail_off(same.FIRST)
        lo, hi = layout.DETAIL_RESULT_REL
        self.assertEqual(out[off + lo:off + hi], bytes(slave[off + lo:off + hi]))
        self.assertEqual(struct.unpack_from("<II", out, off + layout.DETAIL_HOME), (same.C2, same.B))
        self.assertEqual(res.kept_b_matches, (same.FIRST,))
        self.assertEqual(res.recomputed, (same.LG,))
        self.assertEqual(clubs.read_stat(out, same.B, same.LG).lost, 1)
        self.assertEqual(bytes(out[same.LIST:same.LIST + 16]), bytes(slave[same.LIST:same.LIST + 16]))

    def test_loop_same_league_reports_ai_played_through_reorder(self):
        master, slave = same_league_loop_pair()
        play(master, same.FIRST + 1, 0, 0)                    # C2 - B, second in the master's order
        m0, s0 = bytes(master), bytes(slave)
        with self.assertRaisesRegex(SyncError, "AI.*%d" % same.FIRST):
            transplant.loop_slave(m0, s0, same.A, same.B)
        self.assertEqual(turns.master_passed_b_match(m0, s0, same.A, same.B), (same.FIRST,))
        res = transplant.loop_slave(m0, s0, same.A, same.B, accept_ai_played=True)
        self.assertEqual(res.ai_played_b_matches, (same.FIRST,))

    def test_master_passed_b_match_is_empty_without_ai_match(self):
        master, slave = same_league_loop_pair()
        play(slave, same.FIRST, 1, 0)                         # played by the slave only
        self.assertEqual(turns.master_passed_b_match(bytes(master), bytes(slave), same.A, same.B), ())
        with self.assertRaises(SyncError):
            turns.master_passed_b_match(bytes(slave), bytes(master), same.A, same.B)

    def test_loop_same_league_rejects_another_calendar(self):
        master, slave = same_league_loop_pair()
        same.put_round(slave, 0, [(same.C1, same.B), (same.A, same.C2)], same.FIRST)
        with self.assertRaisesRegex(SyncError, "calendar"):
            transplant.loop_slave(bytes(master), bytes(slave), same.A, same.B)

    def test_loop_does_not_mutate_inputs(self):
        master, slave = same_league_loop_pair()
        play(slave, same.FIRST, 1, 0)
        m0, s0 = bytes(master), bytes(slave)
        transplant.loop_slave(master, slave, same.A, same.B, keep_b_players=True)
        self.assertEqual((bytes(master), bytes(slave)), (m0, s0))


# ---------------------------------------------------------------- golden

class GoldenLoopMixin:
    """Runs the case's loop once per class; blocks are never printed."""
    case_id = ""
    keep_b = False

    @classmethod
    def setUpClass(cls):
        c = golden.case(cls.case_id)
        cls.a, cls.b = c["a"], c["b"]
        # Stage 11: the spike's club-B copies took whole strides, so a same-date golden
        # master lacks the abilities of a B player whose slot s-1 is not B (slots 728,
        # 9808) and `--keep-b` wrote them likewise: master and written as the stage-11
        # unit gives them (`golden.stage11_loop`); the rest of each case is unchanged.
        res = transplant.loop_slave(golden.stage11_loop(cls.case_id, "master"), golden.load(c["live_before"]),
                                    cls.a, cls.b, keep_b_players=cls.keep_b)
        cls.res = res
        cls.out = bytes(res.block)
        cls.written = golden.stage11_loop(cls.case_id, "written")

    @classmethod
    def tearDownClass(cls):
        cls.res = cls.out = cls.written = None

    b_records_differ = 0

    def check_written(self):
        ranges = syncfake.diff_ranges(self.out, self.written)
        self.assertEqual(ranges, [], "\n" + diff.describe(ranges, self.a, self.b))
        self.assertEqual(self.res.skipped_b_matches, ())
        self.assertEqual(self.res.ai_played_b_matches, ())
        r = self.res
        self.assertEqual((r.kept_b_matches, r.lost_cup_placements, r.b_squad_differs,
                          r.replaced_master_results, r.needs_timestate), ((), (), False, (), False))
        # measured: same date diff r3 has 11 records differing only in +0x116
        # (condition) and one also in +0x10E (form), daily dynamics of sec 1.1
        self.assertEqual(r.b_records_differ, self.b_records_differ)


@golden.needs("loop_same_date_diff_r3")
class GoldenLoopSameDateDiffTest(GoldenLoopMixin, unittest.TestCase):
    case_id = "loop_same_date_diff_r3"
    b_records_differ = 11

    def test_loop_same_date_diff_r3(self):
        self.check_written()
        self.assertEqual(self.res.days_jumped, 0)


@golden.needs("loop_same_date_same")
class GoldenLoopSameDateSameTest(GoldenLoopMixin, unittest.TestCase):
    case_id = "loop_same_date_same"

    def test_loop_same_date_same(self):
        self.check_written()
        self.assertEqual(self.res.days_jumped, 0)


@golden.needs("loop_jump_keep_b")
class GoldenLoopJumpKeepBTest(GoldenLoopMixin, unittest.TestCase):
    case_id = "loop_jump_keep_b"
    keep_b = True
    b_records_differ = 30

    def test_loop_jump_keep_b(self):
        self.check_written()
        self.assertEqual(self.res.days_jumped, 3)


@golden.needs("loop_jump_clash")
class GoldenLoopJumpClashTest(GoldenLoopMixin, unittest.TestCase):
    case_id = "loop_jump_clash"
    b_records_differ = 18

    def test_loop_jump_clash(self):
        self.check_written()
        self.assertEqual(self.res.days_jumped, 12)


if __name__ == "__main__":
    unittest.main()
