"""Return of club B into the master (sec 4.f)."""
import datetime
import struct
import unittest

from dualml.sync import SyncError, bmatches, clubs, layout, overlay, returnb, transplant
from tests import golden, syncfake
from tests import test_sync_birth as diff
from tests import test_sync_loop as loop
from tests import test_sync_same_league as same

D = datetime.date
A, B, C, E = diff.A, diff.B, diff.C, diff.E
LA, LB = diff.LA, diff.LB
B_MATCH = loop.B_MATCH
CUP = loop.CUP
play = loop.play
CUP_MD = diff.md_off(2 * diff.ROUNDS)    # first cup matchday slot, after both leagues


def result_bytes(block, number):
    off = layout.detail_off(number)
    lo, hi = layout.DETAIL_RESULT_REL
    return bytes(block[off + lo:off + hi])


def with_player(master, slave):
    """B's player in slot 5 in both blocks; the slave's version differs."""
    for block in (master, slave):
        syncfake.put_player(block, 5, 77, B)
        syncfake.put_squad(block, B, [(5, 77)])
    slave[layout.player_off(5) + 0x30] = 9
    slave[layout.club_off(B) + 0x29A] = 7                 # a squad-parts byte


class ReturnTest(unittest.TestCase):
    def test_return_writes_result_part_and_played_flag(self):
        master, slave = loop.loop_pair()
        play(slave, B_MATCH, 2, 1, entry=0x33)
        m0, s0 = bytes(master), bytes(slave)
        res = returnb.return_b(m0, s0, A, B)
        self.assertIsInstance(res, returnb.ReturnResult)
        self.assertIsInstance(res.block, bytearray)
        out = bytes(res.block)
        off = layout.detail_off(B_MATCH)
        self.assertEqual(result_bytes(out, B_MATCH), result_bytes(s0, B_MATCH))
        self.assertEqual(out[off + layout.DETAIL_FLAGS], m0[off + layout.DETAIL_FLAGS] | layout.FLAG_PLAYED)
        lo = layout.DETAIL_RESULT_REL[0]
        self.assertEqual(out[off:off + layout.DETAIL_FLAGS], m0[off:off + layout.DETAIL_FLAGS])
        self.assertEqual(out[off + layout.DETAIL_FLAGS + 1:off + lo], m0[off + layout.DETAIL_FLAGS + 1:off + lo])
        self.assertEqual((res.matches, res.overwritten, res.skipped), ((B_MATCH,), (), ()))
        self.assertEqual(out[layout.POINTER[0]:layout.POINTER[1]], m0[layout.POINTER[0]:layout.POINTER[1]])
        self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def test_return_recomputes_league_slots(self):
        master, slave = loop.loop_pair()
        play(slave, B_MATCH, 2, 1, entry=0x33)
        a_slot = layout.club_off(A) + layout.STAT_SLOTS_REL[0]
        master[a_slot + layout.STAT_POINTS_REL] = 7           # A's league: not recomputed
        cup_slot = layout.club_off(B) + layout.STAT_SLOTS_REL[1]
        struct.pack_into("<HB", master, cup_slot, CUP, 5)     # B's cup slot: not recomputed
        m0 = bytes(master)
        res = returnb.return_b(m0, bytes(slave), A, B)
        out = bytes(res.block)
        self.assertEqual(res.recomputed, (LB,))
        self.assertEqual(clubs.read_stat(out, B, LB), clubs.Stat(LB, 3, 1, 1, 0, 0, 0, 2, 1, 0))
        self.assertEqual(clubs.read_stat(out, E, LB), clubs.Stat(LB, 0, 1, 0, 0, 1, 0, 1, 2, 1))
        self.assertEqual(out[a_slot:a_slot + layout.STAT_SLOT_SIZE], m0[a_slot:a_slot + layout.STAT_SLOT_SIZE])
        self.assertEqual(out[cup_slot:cup_slot + layout.STAT_SLOT_SIZE],
                         m0[cup_slot:cup_slot + layout.STAT_SLOT_SIZE])

    def test_return_reports_master_ai_result(self):
        master, slave = loop.loop_pair()
        play(master, B_MATCH, 1, 0, entry=0x44)               # the master's AI result
        play(slave, B_MATCH, 0, 2, entry=0x55)
        res = returnb.return_b(bytes(master), bytes(slave), A, B)
        out = bytes(res.block)
        off = layout.detail_off(B_MATCH)
        self.assertEqual((out[off + layout.DETAIL_HOME_GOALS], out[off + layout.DETAIL_AWAY_GOALS]), (0, 2))
        self.assertEqual(result_bytes(out, B_MATCH), result_bytes(slave, B_MATCH))
        self.assertEqual(res.overwritten, (returnb.Overwritten(B_MATCH, (1, 0), (0, 2)),))
        self.assertEqual(res.matches, (B_MATCH,))
        self.assertEqual(res.recomputed, (LB,))

    def test_return_skips_identical_match(self):
        master, slave = loop.loop_pair()
        play(master, B_MATCH, 2, 1, entry=0x33)
        play(slave, B_MATCH, 2, 1, entry=0x33)
        m0 = bytes(master)
        res = returnb.return_b(m0, bytes(slave), A, B)
        self.assertEqual((res.matches, res.overwritten, res.recomputed, res.skipped), ((), (), (), ()))
        self.assertEqual(bytes(res.block), m0)

    def test_return_reports_b_match_missing_in_master(self):
        master, slave = loop.loop_pair()
        friendly, other = 10277, 10278
        syncfake.put_detail(slave, friendly, layout.FRIENDLY, 0, D(2026, 8, 5), B, E, played=True, goals=(3, 0))
        syncfake.put_detail(slave, other, layout.FRIENDLY, 0, D(2026, 8, 6), E, B, played=True, goals=(1, 1))
        syncfake.put_detail(master, other, layout.FRIENDLY, 0, D(2026, 8, 6), E, C)   # other clubs there
        m0 = bytes(master)
        res = returnb.return_b(m0, bytes(slave), A, B)
        self.assertEqual(res.skipped, (friendly, other))
        self.assertEqual((res.matches, res.recomputed), ((), ()))
        self.assertEqual(bytes(res.block), m0)

    def test_return_keeps_qualifier_leg_flags(self):
        master, slave = loop.loop_pair()
        legs = ((5473, B, E, 0x00, 0x40, 0x40), (5474, E, B, 0x10, 0x50, 0x50))
        pairs = [(n, h, w) for n, h, w, _, _, _ in legs]
        for block in (master, slave):
            syncfake.put_matchday(block, CUP_MD, CUP, 0, pairs)
            for i, (number, home, away) in enumerate(pairs):
                syncfake.put_detail(block, number, CUP, 0, D(2026, 8, 2 + i), home, away)
        for number, _, _, mf, sf, _ in legs:
            off = layout.detail_off(number)
            master[off + layout.DETAIL_FLAGS] = mf
            play(slave, number, 1, 1, entry=0x20 + number % 16)
            slave[off + layout.DETAIL_FLAGS] = sf
        res = returnb.return_b(bytes(master), bytes(slave), A, B)
        for number, _, _, _, _, want in legs:
            self.assertEqual(res.block[layout.detail_off(number) + layout.DETAIL_FLAGS], want, number)
        self.assertEqual(res.matches, (5473, 5474))
        self.assertEqual(res.recomputed, ())

    def test_return_players_only_at_same_date(self):
        master, slave = loop.loop_pair()
        with_player(master, slave)
        m0, s0 = bytes(master), bytes(slave)
        lo, hi = layout.player_own_range(5)                    # stage 11: the bytes player 5 owns
        shirt = layout.club_off(B) + 0x29A
        res = returnb.return_b(m0, s0, A, B)
        self.assertTrue(res.players_copied)
        self.assertEqual(bytes(res.block[lo:hi]), s0[lo:hi])
        self.assertEqual(res.block[shirt], s0[shirt])
        syncfake.set_date(slave, D(2026, 8, 4))               # the slave is ahead
        res = returnb.return_b(m0, bytes(slave), A, B)
        self.assertFalse(res.players_copied)
        self.assertEqual(bytes(res.block), m0)

    def test_return_refuses_master_ahead_of_slave(self):
        master, slave = loop.loop_pair()
        play(slave, B_MATCH, 2, 1)
        syncfake.set_date(master, D(2026, 8, 4))
        syncfake.set_date(slave, D(2026, 8, 1))
        m0, s0 = bytes(master), bytes(slave)
        with self.assertRaisesRegex(SyncError, "later"):
            returnb.return_b(m0, s0, A, B)
        self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def test_return_rejects_a_pair_that_is_not_one(self):
        master, slave = loop.loop_pair()
        with self.assertRaises(SyncError):
            returnb.return_b(bytes(slave), bytes(master), A, B)


def bought_from_c():
    """(master, slave): the slave's user bought player 88 (slot 8) from club C."""
    master, slave = loop.loop_pair()
    with_player(master, slave)
    syncfake.put_player(slave, 8, 88, B)
    syncfake.put_squad(slave, B, [(5, 77), (8, 88)])
    syncfake.put_player(master, 8, 88, C)
    syncfake.put_squad(master, C, [(8, 88)])
    return master, slave


def moved_to_c():
    """(master, slave): the master's AI moved B's player 77 (slot 5) to club C."""
    master, slave = loop.loop_pair()
    with_player(master, slave)
    syncfake.put_player(master, 5, 77, C)
    syncfake.put_squad(master, B, [])
    syncfake.put_squad(master, C, [(5, 77)])
    return master, slave


class CrossClubTest(unittest.TestCase):
    """A player whose club differs between the worlds stops the club-B copy (F2)."""

    def test_return_refuses_a_player_bought_from_another_club(self):
        master, slave = bought_from_c()
        with self.assertRaisesRegex(SyncError, "slot 8 .*player 88.*0x%X.*0x%X" % (B, C)):
            returnb.return_b(bytes(master), bytes(slave), A, B)

    def test_return_refuses_a_player_the_masters_ai_moved(self):
        master, slave = moved_to_c()
        with self.assertRaisesRegex(SyncError, "slot 5 .*player 77.*0x%X.*0x%X" % (B, C)):
            returnb.return_b(bytes(master), bytes(slave), A, B)

    def test_loop_keep_b_players_refuses_a_moved_player(self):
        for build in (bought_from_c, moved_to_c):
            with self.subTest(build.__name__):
                master, slave = build()
                with self.assertRaisesRegex(SyncError, "club"):
                    transplant.loop_slave(bytes(master), bytes(slave), A, B, keep_b_players=True)

    def test_births_refuse_a_moved_player(self):
        master, slave = moved_to_c()
        for recipe in (transplant.birth_slave, transplant.birth_master):
            with self.subTest(recipe.__name__):
                with self.assertRaisesRegex(SyncError, "slot 5 .*player 77"):
                    recipe(bytes(master), bytes(slave), A, B)


def cup_pair(date=D(2026, 9, 10)):
    """(master, slave) at `date` with three cup rounds of CUP.

    Round 0 (earlier): #5470 E - C in the slave, (empty) - C in the master.
    Round 1: #5473 B 0-2 E, played in both worlds (written into the master before).
    Round 2 (later), slave / master:
      #5480 E - C   / (empty) - C        array and detail home empty: filled
      #5481 C - E   / C - (empty)        array away empty, detail away holds A: left
      #5482 B - C   / A - C              home holds another club: left
      #5483 E - A   / #5484 at that place: another number: left
    """
    master, slave = loop.loop_pair()
    n = layout.NO_TOKEN
    rounds = (
        (0, D(2026, 8, 25), [(5470, E, C)], [(5470, n, C)]),
        (1, D(2026, 9, 1), [(5473, B, E)], [(5473, B, E)]),
        (2, D(2026, 9, 20), [(5480, E, C), (5481, C, E), (5482, B, C), (5483, E, A)],
         [(5480, n, C), (5481, C, n), (5482, A, C), (5484, E, A)]),
    )
    for block, which in ((slave, 0), (master, 1)):
        syncfake.set_date(block, date)
        for index, when, slave_pairs, master_pairs in rounds:
            fixtures = (slave_pairs, master_pairs)[which]
            syncfake.put_matchday(block, CUP_MD + index * layout.MATCHDAY_STRIDE, CUP, index, fixtures)
            for number, home, away in fixtures:
                syncfake.put_detail(block, number, CUP, index, when, home, away)
    struct.pack_into("<I", master, layout.detail_off(5481) + layout.DETAIL_AWAY, A)
    syncfake.put_detail(master, 5483, CUP, 2, D(2026, 9, 20), n, n)
    for block in (master, slave):
        play(block, 5473, 0, 2, entry=0x11)
    return master, slave


PLACED_RECORD = CUP_MD + 2 * layout.MATCHDAY_STRIDE + layout.MATCHDAY_RECORDS + layout.RECORD_HOME
PLACED_DETAIL = layout.detail_off(5480) + layout.DETAIL_HOME


def placement_ranges():
    return [(PLACED_RECORD, PLACED_RECORD + 4), (PLACED_DETAIL, PLACED_DETAIL + 4)]


class CupPlacementTest(unittest.TestCase):
    def test_cup_placement_only_fills_empty_sides(self):
        master, slave = cup_pair()
        m0, s0 = bytes(master), bytes(slave)
        res = returnb.return_b(m0, s0, A, B)
        self.assertEqual(res.cup_placements, 1)
        self.assertEqual((res.matches, res.overwritten, res.skipped), ((), (), ()))
        self.assertEqual(syncfake.diff_ranges(bytes(res.block), m0), placement_ranges())
        self.assertEqual(struct.unpack_from("<I", res.block, PLACED_RECORD)[0], E)
        self.assertEqual(struct.unpack_from("<I", res.block, PLACED_DETAIL)[0], E)
        # #5481 (detail side holds A), #5482 (A there) and #5483 (another number there)
        self.assertEqual(res.cup_not_placed, (5473,))
        self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def test_cup_placement_reports_a_skipped_match(self):
        master, slave = cup_pair()
        struct.pack_into("<I", master, layout.detail_off(5473) + layout.DETAIL_AWAY, C)   # other clubs
        m0 = bytes(master)
        res = returnb.return_b(m0, bytes(slave), A, B)
        self.assertEqual(res.skipped, (5473,))
        self.assertEqual((res.cup_placements, res.cup_not_placed), (0, (5473,)))
        self.assertEqual(bytes(res.block), m0)

    def test_cup_placement_waits_for_the_round_day(self):
        master, slave = cup_pair(date=D(2026, 9, 1))          # the master is on the match day
        res = returnb.return_b(bytes(master), bytes(slave), A, B)
        self.assertEqual((res.cup_placements, res.cup_not_placed), (0, ()))
        self.assertEqual(bytes(res.block), bytes(master))

    def test_place_cup_winners_with_the_master_ahead(self):
        master, slave = cup_pair()
        syncfake.set_date(master, D(2026, 9, 12))             # the master passed the slave
        m0, s0 = bytes(master), bytes(slave)
        with self.assertRaisesRegex(SyncError, "later"):
            returnb.return_b(m0, s0, A, B)
        out, placed, not_placed = returnb.place_cup_winners(m0, s0, A, B)
        self.assertIsInstance(out, bytearray)
        self.assertEqual((placed, not_placed), ((5473,), (5473,)))
        self.assertEqual(syncfake.diff_ranges(bytes(out), m0), placement_ranges())
        self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def test_place_cup_winners_requires_the_same_result_in_the_master(self):
        for name, edit in (("unplayed", lambda m: syncfake.set_detail_flags(m, 5473, layout.FLAGS_UNPLAYED)),
                           ("other result", lambda m: play(m, 5473, 1, 0, entry=0x11))):
            with self.subTest(name):
                master, slave = cup_pair()
                edit(master)
                m0 = bytes(master)
                out, placed, not_placed = returnb.place_cup_winners(m0, bytes(slave), A, B)
                self.assertEqual((placed, not_placed), ((), (5473,)))
                self.assertEqual(bytes(out), m0)

    def test_place_cup_winners_twice_places_nothing_more(self):
        master, slave = cup_pair()
        once, _, _ = returnb.place_cup_winners(bytes(master), bytes(slave), A, B)
        twice, placed, _ = returnb.place_cup_winners(bytes(once), bytes(slave), A, B)
        self.assertEqual((bytes(twice), placed), (bytes(once), ()))

    def test_place_cup_winners_rejects_a_pair_that_is_not_one(self):
        master, slave = cup_pair()
        with self.assertRaises(SyncError):
            returnb.place_cup_winners(bytes(slave), bytes(master), A, B)

    def test_loop_reports_the_placement_it_erases(self):
        master, slave = cup_pair()
        for master_date in (D(2026, 9, 10), D(2026, 9, 12)):  # same date, master ahead
            with self.subTest(master=master_date):
                syncfake.set_date(master, master_date)
                res = transplant.loop_slave(bytes(master), bytes(slave), A, B)
                self.assertEqual(res.lost_cup_placements, (5473,))
                self.assertEqual(struct.unpack_from("<I", res.block, PLACED_DETAIL)[0], layout.NO_TOKEN)

    def test_loop_after_the_return_loses_no_placement(self):
        master, slave = cup_pair()
        placed, _, _ = returnb.place_cup_winners(bytes(master), bytes(slave), A, B)
        for number, side in ((5481, layout.RECORD_AWAY), (5482, layout.RECORD_HOME),
                             (5483, layout.RECORD_HOME)):
            rec = CUP_MD + 2 * layout.MATCHDAY_STRIDE + layout.MATCHDAY_RECORDS \
                + (number - 5480) * layout.MATCHDAY_RECORD_STRIDE + side
            struct.pack_into("<I", slave, rec, layout.NO_TOKEN)        # leave only #5480 in the slave
        res = transplant.loop_slave(bytes(placed), bytes(slave), A, B)
        self.assertEqual(res.lost_cup_placements, ())


NEXT_ROUND = 5480


def cup_tie(comp, legs, next_day, master_date, slave_date):
    """(master, slave) with B's tie of `comp` and its next round.

    `legs`: (number, date, home, away) of the tie, one matchday each. The next round,
    #5480 on `next_day`: E - C in the slave (E won the tie there), (empty) - C in
    the master.
    """
    master, slave = loop.loop_pair()
    for block, winner, today in ((slave, E, slave_date), (master, layout.NO_TOKEN, master_date)):
        syncfake.set_date(block, today)
        for index, (number, when, home, away) in enumerate(legs):
            syncfake.put_matchday(block, CUP_MD + index * layout.MATCHDAY_STRIDE, comp, index,
                                  [(number, home, away)])
            syncfake.put_detail(block, number, comp, index, when, home, away)
        index = len(legs)
        syncfake.put_matchday(block, CUP_MD + index * layout.MATCHDAY_STRIDE, comp, index,
                              [(NEXT_ROUND, winner, C)])
        syncfake.put_detail(block, NEXT_ROUND, comp, index, next_day, winner, C)
    return master, slave


def next_round_home(block, index):
    rec = CUP_MD + layout.MATCHDAY_STRIDE * index + layout.MATCHDAY_RECORDS + layout.RECORD_HOME
    return (struct.unpack_from("<I", block, rec)[0],
            struct.unpack_from("<I", block, layout.detail_off(NEXT_ROUND) + layout.DETAIL_HOME)[0])


class CupRuleTest(unittest.TestCase):
    """The round gate of a two-legged tie and the national-cup scope (Plan decision 9)."""

    def test_two_legged_tie_places_only_after_the_second_leg(self):
        legs = ((5473, D(2027, 2, 10), B, E), (5474, D(2027, 2, 24), E, B))
        for master_date, placed in ((D(2027, 2, 15), 0), (D(2027, 2, 25), 1)):
            with self.subTest(master=master_date):
                master, slave = cup_tie(CUP, legs, D(2027, 3, 10), master_date, D(2027, 2, 26))
                play(slave, 5473, 1, 0, entry=0x11)
                play(slave, 5474, 2, 0, entry=0x12)          # E goes through
                play(master, 5473, 1, 0, entry=0x11)         # the first leg, returned before
                m0 = bytes(master)
                res = returnb.return_b(m0, bytes(slave), A, B)
                self.assertEqual(res.matches, (5474,))
                self.assertEqual((res.cup_placements, res.cup_not_placed), (placed, ()))
                want = (E, E) if placed else (layout.NO_TOKEN, layout.NO_TOKEN)
                self.assertEqual(next_round_home(res.block, 2), want)
                self.assertEqual(next_round_home(m0, 2), (layout.NO_TOKEN, layout.NO_TOKEN))

    def test_placement_outside_national_cups_is_not_written(self):
        supercup = 0x59
        self.assertNotIn(supercup, layout.NATIONAL_CUPS)
        self.assertIn(CUP, layout.NATIONAL_CUPS)
        legs = ((5473, D(2026, 9, 1), B, E),)
        for comp, placed, not_placed in ((supercup, (), (5473,)), (CUP, (5473,), ())):
            with self.subTest(comp=hex(comp)):
                master, slave = cup_tie(comp, legs, D(2026, 9, 20), D(2026, 9, 10), D(2026, 9, 10))
                for block in (master, slave):
                    play(block, 5473, 0, 2, entry=0x11)
                m0 = bytes(master)
                out, got_placed, got_not_placed = returnb.place_cup_winners(m0, bytes(slave), A, B)
                self.assertEqual((got_placed, got_not_placed), (placed, not_placed))
                if comp == supercup:
                    self.assertEqual(bytes(out), m0)
                else:
                    self.assertEqual(next_round_home(out, 1), (E, E))
                res = returnb.return_b(m0, bytes(slave), A, B)
                self.assertEqual((res.cup_placements, res.cup_not_placed), (len(placed), not_placed))


DEEPER = 5490
F = 0x00300007                       # an AI club of the deeper round


def lost_tie(deeper_home=None, master_date=D(2026, 9, 10)):
    """(master, slave): B's national-cup tie #5473 B 2-5 E (01/09/2026, round 46),
    played in both worlds; the slave at 25/10/2026.

    Round 47, #5480 on 20/09: E - C in the slave (its game placed E, then played
    it), (empty) - C in the master. With `deeper_home`, round 48, #5490 on 10/10:
    E - F in the slave (placed by the slave's own simulation of #5480),
    `deeper_home` - F in the master.
    """
    master, slave = loop.loop_pair()
    n = layout.NO_TOKEN
    rounds = [(46, 5473, D(2026, 9, 1), (B, E), (B, E)), (47, NEXT_ROUND, D(2026, 9, 20), (E, C), (n, C))]
    if deeper_home is not None:
        rounds.append((48, DEEPER, D(2026, 10, 10), (E, F), (deeper_home, F)))
    for block, which, today in ((slave, 0, D(2026, 10, 25)), (master, 1, master_date)):
        syncfake.set_date(block, today)
        for index, (round, number, when, *pairs) in enumerate(rounds):
            home, away = pairs[which]
            syncfake.put_matchday(block, CUP_MD + index * layout.MATCHDAY_STRIDE, CUP, round,
                                  [(number, home, away)])
            syncfake.put_detail(block, number, CUP, round, when, home, away)
        play(block, 5473, 2, 5, entry=0x11)
    play(slave, NEXT_ROUND, 1, 0, entry=0x12)
    return master, slave


def sides_of(block, index, number):
    """(array home, detail home) of the one record of the cup matchday at `index`."""
    rec = CUP_MD + index * layout.MATCHDAY_STRIDE + layout.MATCHDAY_RECORDS + layout.RECORD_HOME
    return (struct.unpack_from("<I", block, rec)[0],
            struct.unpack_from("<I", block, layout.detail_off(number) + layout.DETAIL_HOME)[0])


class FeedingRoundTest(unittest.TestCase):
    """Only the round a tie feeds is placed; deeper rounds are the slave's own simulation."""

    def test_lost_tie_places_the_winner(self):
        master, slave = lost_tie()
        m0 = bytes(master)
        out, placed, not_placed = returnb.place_cup_winners(m0, bytes(slave), A, B)
        self.assertEqual((placed, not_placed), ((5473,), ()))
        self.assertEqual(sides_of(out, 1, NEXT_ROUND), (E, E))

    def test_deeper_round_side_is_never_written(self):
        # Review Focus 4: the slave's E in round 48 comes from its own simulation of #5480
        master, slave = lost_tie(deeper_home=layout.NO_TOKEN)
        m0 = bytes(master)
        out, placed, not_placed = returnb.place_cup_winners(m0, bytes(slave), A, B)
        self.assertEqual((placed, not_placed), ((5473,), ()))
        self.assertEqual(sides_of(out, 1, NEXT_ROUND), (E, E))
        self.assertEqual(sides_of(out, 2, DEEPER), (layout.NO_TOKEN, layout.NO_TOKEN))
        self.assertEqual(syncfake.diff_ranges(bytes(out), m0), [
            (CUP_MD + layout.MATCHDAY_STRIDE + layout.MATCHDAY_RECORDS,
             CUP_MD + layout.MATCHDAY_STRIDE + layout.MATCHDAY_RECORDS + 4),
            (layout.detail_off(NEXT_ROUND) + layout.DETAIL_HOME,
             layout.detail_off(NEXT_ROUND) + layout.DETAIL_HOME + 4)])
        self.assertEqual(bmatches.lost_placements(bytes(slave), m0, B, LB), (5473,))
        self.assertEqual(bmatches.lost_placements(bytes(slave), bytes(out), B, LB), ())

    def test_deeper_round_decided_otherwise_is_no_stop(self):
        master, slave = lost_tie(deeper_home=C)                  # the master's C won #5480
        out, placed, not_placed = returnb.place_cup_winners(bytes(master), bytes(slave), A, B)
        self.assertEqual((placed, not_placed), ((5473,), ()))
        self.assertEqual(sides_of(out, 2, DEEPER), (C, C))
        res = returnb.return_b(bytes(master), bytes(slave), A, B)
        self.assertEqual((res.cup_placements, res.cup_not_placed), (1, ()))

    def test_two_legged_tie_feeds_the_round_after_the_second_leg(self):
        _, slave = loop.loop_pair()
        syncfake.set_date(slave, D(2026, 11, 1))
        rounds = ((47, 5473, D(2026, 9, 1), B, E), (48, 5474, D(2026, 9, 15), E, B),
                  (49, NEXT_ROUND, D(2026, 10, 1), E, C), (50, DEEPER, D(2026, 10, 20), E, F))
        for index, (round, number, when, home, away) in enumerate(rounds):
            syncfake.put_matchday(slave, CUP_MD + index * layout.MATCHDAY_STRIDE, CUP, round,
                                  [(number, home, away)])
            syncfake.put_detail(slave, number, CUP, round, when, home, away)
        for number in (5473, 5474, NEXT_ROUND, DEEPER):
            play(slave, number, 1, 0)
        sides = bmatches.cup_sides(bytes(slave), B, LB)
        self.assertEqual(sorted((s.match, s.number, s.club) for s in sides),
                         [(5473, NEXT_ROUND, E), (5474, NEXT_ROUND, E)])
        self.assertEqual({s.matchday_off for s in sides}, {CUP_MD + 2 * layout.MATCHDAY_STRIDE})
        self.assertEqual({s.date for s in sides}, {D(2026, 9, 15)})


class SameLeagueReturnTest(unittest.TestCase):
    def test_return_same_league_matches_b_through_reorder(self):
        master, slave = loop.same_league_loop_pair()
        play(slave, same.FIRST, 1, 0, entry=0x21)             # C2 - B, first in the slave's order
        res = returnb.return_b(bytes(master), bytes(slave), same.A, same.B)
        out = bytes(res.block)
        number = same.FIRST + 1                               # C2 - B in the master's order
        self.assertEqual(result_bytes(out, number), result_bytes(slave, same.FIRST))
        self.assertEqual(struct.unpack_from("<II", out, layout.detail_off(number) + layout.DETAIL_HOME),
                         (same.C2, same.B))
        self.assertEqual(result_bytes(out, same.FIRST), result_bytes(master, same.FIRST))
        self.assertEqual((res.matches, res.recomputed), ((number,), (same.LG,)))
        self.assertEqual(clubs.read_stat(out, same.B, same.LG).lost, 1)
        self.assertEqual(bytes(out[same.LIST:same.LIST + 16]), bytes(master[same.LIST:same.LIST + 16]))

    def test_return_same_league_aborts_on_pairing_mismatch(self):
        master, slave = loop.same_league_loop_pair()
        same.put_round(slave, 0, [(same.C1, same.B), (same.A, same.C2)], same.FIRST)
        with self.assertRaisesRegex(SyncError, "calendar"):
            returnb.return_b(bytes(master), bytes(slave), same.A, same.B)


# ---------------------------------------------------------------- golden

class GoldenReturnMixin:
    """Runs the case's return once per class; blocks are never printed."""
    case_id = ""

    @classmethod
    def setUpClass(cls):
        c = golden.case(cls.case_id)
        cls.a, cls.b = c["a"], c["b"]
        cls.master = golden.load(c["live_before"])
        cls.slave = golden.load(c["slave"])
        cls.res = returnb.return_b(cls.master, cls.slave, cls.a, cls.b)
        cls.out = bytes(cls.res.block)
        cls.written = golden.load(c["written"])
        cls.after_clubb = golden.load(c["after_clubb"]) if "after_clubb" in c else None

    @classmethod
    def tearDownClass(cls):
        cls.res = cls.out = cls.written = cls.master = cls.slave = cls.after_clubb = None

    def assert_same(self, x, y):
        ranges = syncfake.diff_ranges(x, y)
        self.assertEqual(ranges, [], "\n" + diff.describe(ranges, self.a, self.b))


@golden.needs("return_league_diff_r3")
class GoldenReturnDiffTest(GoldenReturnMixin, unittest.TestCase):
    case_id = "return_league_diff_r3"

    def test_return_league_diff_r3(self):
        # Master 19/09, slave 22/09: the stage-7 tool (`lpsync.py clubb`, before the
        # stage-8 date rule) also copied B's players. Sec 4.f step 4 now forbids it at
        # different dates, so the written block is the output plus that copy.
        self.assertFalse(self.res.players_copied)
        self.assertEqual((self.res.matches, self.res.overwritten, self.res.skipped), ((3694,), (), ()))
        self.assertEqual(self.res.recomputed, (0x52,))                  # Serie BKT
        self.assertEqual((self.res.cup_placements, self.res.cup_not_placed), (0, ()))
        with_players = bytearray(self.out)
        overlay.keep_club_players(with_players, self.slave, self.master, self.b)
        # stage 11: that copy took whole strides; the product's unit is the bytes each
        # player owns (player 9808's abilities, P(9807)+0x150, are the slave's here)
        self.assert_same(bytes(with_players), golden.stage11_unit(self.written, self.master, self.slave, self.b))
        # written with the master's bytes back in every range that copy touches
        expected = bytearray(self.written)
        base = layout.club_off(self.b)
        ranges = [(layout.player_off(s), layout.player_off(s + 1))
                  for s in clubs.club_player_slots(self.slave, self.master, self.b)]
        ranges += [(base + lo, base + hi) for lo, hi in layout.SQUAD_PARTS_REL]
        for lo, hi in ranges:
            expected[lo:hi] = self.master[lo:hi]
        self.assert_same(self.out, bytes(expected))

    def test_return_leaves_b_players_at_different_dates(self):
        slots = clubs.club_player_slots(self.slave, self.master, self.b)
        for lo, hi in syncfake.diff_ranges(self.out, self.master):
            # from the start of his own bytes (stage 11: P(s)-0x2D) to the end of his stride
            self.assertFalse(any(layout.player_own_range(s)[0] <= lo < layout.player_off(s + 1) for s in slots),
                             hex(lo))


@golden.needs("return_league_same")
class GoldenReturnSameTest(GoldenReturnMixin, unittest.TestCase):
    case_id = "return_league_same"

    def test_return_league_same(self):
        # stage 11: `slsync clubb` copied whole strides; the product copies the bytes each
        # player owns (player 728's abilities, P(727)+0x155, are the slave's here)
        self.assert_same(self.out, golden.stage11_unit(self.written, self.master, self.slave, self.b))
        self.assertNotEqual(self.out, self.written)
        self.assertTrue(self.res.players_copied)
        self.assertEqual((self.res.matches, self.res.overwritten, self.res.recomputed,
                          self.res.cup_placements, self.res.skipped, self.res.cup_not_placed),
                         ((), (), (), 0, (), ()))


@golden.needs("return_cup_with_cupfix")
class GoldenReturnCupTest(GoldenReturnMixin, unittest.TestCase):
    case_id = "return_cup_with_cupfix"

    def test_return_cup_with_cupfix(self):
        self.assert_same(self.out, self.written)
        self.assertTrue(self.res.players_copied)
        self.assertEqual((self.res.matches, self.res.overwritten, self.res.recomputed,
                          self.res.cup_placements, self.res.skipped, self.res.cup_not_placed),
                         ((), (), (), 1, (), ()))

    def test_place_cup_winners_reproduces_cupfix(self):
        out, placed, not_placed = returnb.place_cup_winners(self.after_clubb, self.slave, self.a, self.b)
        self.assertEqual((placed, not_placed), ((5480,), ()))
        self.assert_same(bytes(out), self.written)

    def test_loop_first_reports_the_erased_placement(self):
        # F1: the loop takes the master's empty side; the slave held the winner of #5480
        res = transplant.loop_slave(self.master, self.slave, self.a, self.b)
        self.assertEqual(res.lost_cup_placements, (5480,))
        self.assertEqual((res.ai_played_b_matches, res.kept_b_matches, res.skipped_b_matches), ((), (), ()))
        # and nothing is left to place after it: neither world holds the winner
        _, placed, _ = returnb.place_cup_winners(self.master, bytes(res.block), self.a, self.b)
        self.assertEqual(placed, ())

    def test_cupfix_is_the_only_change_after_clubb(self):
        ranges = syncfake.diff_ranges(self.out, self.after_clubb)
        self.assertEqual(len(ranges), 2, "\n" + diff.describe(ranges, self.a, self.b))
        self.assertEqual(sum(hi - lo for lo, hi in ranges), 8)


# R151 (owner, 10/12/2026): while a loan between the two user clubs lasts, the lending
# club's world owns the loaned player's contract end (+0x108) and wage (+0x12C)
LOAN_SLOT, LOAN_ID = 7, 91


def loaned(block, slot, pid, lender, borrower, marked=True):
    """Player `pid` in `slot` at `borrower`, owner `lender` at +0x130; loan byte 1 and a
    loan end when `marked`, else a loan that ended (byte 0, no loan end)."""
    syncfake.put_player(block, slot, pid, borrower)
    p = layout.player_off(slot)
    struct.pack_into("<I", block, p + layout.PLAYER_PREV_CLUB, lender)
    block[p + layout.PLAYER_LOAN_FLAG] = 1 if marked else 0
    block[p + layout.PLAYER_LOAN_END:p + layout.PLAYER_LOAN_END + 4] = (
        struct.pack("<HBB", 2027, 6, 30) if marked else layout.LOAN_END_NONE)
    struct.pack_into("<HBB", block, p + layout.PLAYER_CONTRACT_END, 2027, 8, 31)
    struct.pack_into("<I", block, p + layout.PLAYER_WAGE, 16223)


def renew(block, slot, year=2030, wage=18842):
    p = layout.player_off(slot)
    struct.pack_into("<HBB", block, p + layout.PLAYER_CONTRACT_END, year, 8, 31)
    struct.pack_into("<I", block, p + layout.PLAYER_WAGE, wage)


def owned(block, slot):
    """(contract end, wage) bytes of `slot`'s record."""
    p = layout.player_off(slot)
    return (bytes(block[p + layout.PLAYER_CONTRACT_END:p + layout.PLAYER_CONTRACT_END + 4]),
            bytes(block[p + layout.PLAYER_WAGE:p + layout.PLAYER_WAGE + 4]))


def loan_pair(lender, borrower, marked=True):
    """`loop.loop_pair` with B's player 77 (slot 5) and player LOAN_ID in LOAN_SLOT on loan
    from `lender` to `borrower` in both worlds, same records."""
    master, slave = loop.loop_pair()
    for block in (master, slave):
        syncfake.put_player(block, 5, 77, B)
        loaned(block, LOAN_SLOT, LOAN_ID, lender, borrower, marked)
        b_squad = [(5, 77)] + ([(LOAN_SLOT, LOAN_ID)] if borrower == B else [])
        syncfake.put_squad(block, B, b_squad)
        if borrower == A:
            syncfake.put_squad(block, A, [(LOAN_SLOT, LOAN_ID)])
    return master, slave


class LoanOwnerReturnTest(unittest.TestCase):
    """R151: the return keeps the lending world's contract end and wage of a lasting loan."""

    def test_a_loan_to_b_renewed_in_the_master_keeps_the_masters_contract(self):
        master, slave = loan_pair(A, B)
        renew(master, LOAN_SLOT)                              # A's user renewed his loaned-out player
        slave[layout.player_off(LOAN_SLOT) + 0x30] = 9        # the slave's own bytes of him
        out = returnb.return_b(bytes(master), bytes(slave), A, B).block
        self.assertEqual(owned(out, LOAN_SLOT), owned(master, LOAN_SLOT))
        self.assertEqual(out[layout.player_off(LOAN_SLOT) + 0x30], 9)
        p = layout.player_off(LOAN_SLOT)
        for lo, hi in ((0, layout.PLAYER_CONTRACT_END), (layout.PLAYER_CONTRACT_END + 4, layout.PLAYER_WAGE),
                       (layout.PLAYER_WAGE + 4, layout.PLAYER_NEXT_REL)):
            self.assertEqual(bytes(out[p + lo:p + hi]), slave[p + lo:p + hi])

    def test_b_own_player_still_follows_the_slave(self):
        master, slave = loan_pair(A, B)
        renew(slave, 5)                                       # B's own player renewed in the slave
        renew(master, 5, 2028, 100)                           # and something else in the master
        out = returnb.return_b(bytes(master), bytes(slave), A, B).block
        self.assertEqual(owned(out, 5), owned(slave, 5))

    def test_an_ended_loan_follows_the_slave(self):
        master, slave = loan_pair(A, B, marked=False)
        renew(master, LOAN_SLOT)
        out = returnb.return_b(bytes(master), bytes(slave), A, B).block
        self.assertEqual(owned(out, LOAN_SLOT), owned(slave, LOAN_SLOT))

    def test_a_b_loan_to_a_renewed_in_the_slave_reaches_the_master(self):
        master, slave = loan_pair(B, A)
        renew(slave, LOAN_SLOT)                               # B's user renewed his loaned-out player
        m0 = bytes(master)
        out = returnb.return_b(m0, bytes(slave), A, B).block
        self.assertEqual(owned(out, LOAN_SLOT), owned(slave, LOAN_SLOT))
        p = layout.player_off(LOAN_SLOT)
        differ = syncfake.diff_ranges(m0[p - 0x40:p + 0x180], bytes(out[p - 0x40:p + 0x180]))
        self.assertEqual([(lo + p - 0x40, hi + p - 0x40) for lo, hi in differ],
                         [(p + layout.PLAYER_CONTRACT_END, p + layout.PLAYER_CONTRACT_END + 1),
                          (p + layout.PLAYER_WAGE, p + layout.PLAYER_WAGE + 2)])

    def test_no_owned_field_moves_when_the_dates_differ(self):
        master, slave = loan_pair(B, A)
        syncfake.set_date(slave, D(2026, 8, 5))
        syncfake.set_date(master, D(2026, 8, 3))
        renew(slave, LOAN_SLOT)
        out = returnb.return_b(bytes(master), bytes(slave), A, B).block
        self.assertEqual(owned(out, LOAN_SLOT), owned(master, LOAN_SLOT))


class LoanOwnerLoopTest(unittest.TestCase):
    """R151 in the loop transplant (the slave's block): the lending world's contract end and
    wage of a lasting loan, whatever `keep_b_players`."""

    def test_a_b_loan_to_a_renewed_in_the_slave_keeps_its_values_in_the_slave(self):
        for keep in (False, True):
            with self.subTest(keep_b_players=keep):
                master, slave = loan_pair(B, A)
                renew(slave, LOAN_SLOT)
                out = transplant.loop_slave(bytes(master), bytes(slave), A, B, keep_b_players=keep).block
                self.assertEqual(owned(out, LOAN_SLOT), owned(slave, LOAN_SLOT))
                p = layout.player_off(LOAN_SLOT)
                self.assertEqual(out[p + 0x30], master[p + 0x30])    # the rest stays the master's

    def test_an_a_loan_to_b_renewed_in_the_master_reaches_the_slave_with_keep_b(self):
        master, slave = loan_pair(A, B)
        renew(master, LOAN_SLOT)
        slave[layout.player_off(LOAN_SLOT) + 0x30] = 9
        out = transplant.loop_slave(bytes(master), bytes(slave), A, B, keep_b_players=True).block
        self.assertEqual(owned(out, LOAN_SLOT), owned(master, LOAN_SLOT))
        self.assertEqual(out[layout.player_off(LOAN_SLOT) + 0x30], 9)

    def test_b_own_player_and_ended_loans_follow_the_old_rule(self):
        for marked in (True, False):
            with self.subTest(loan_lasts=marked):
                master, slave = loan_pair(B, A, marked=marked)
                renew(slave, 5)
                if not marked:
                    renew(slave, LOAN_SLOT)               # an ended loan: the master's A record
                out = transplant.loop_slave(bytes(master), bytes(slave), A, B, keep_b_players=True).block
                self.assertEqual(owned(out, 5), owned(slave, 5))
                if not marked:
                    self.assertEqual(owned(out, LOAN_SLOT), owned(master, LOAN_SLOT))


class RealStage24PisilliTest(unittest.TestCase):
    """Stage 24 defect D-a on its dumps (skipped without the spike folder): master `m8`
    (Roma, 01/02/2027, after Roma's renewals of 31/01), slave `s7` (Cagliari, 01/02/2027).
    Pisilli (160615, slot 1191), on loan from Roma to Cagliari, renewed in the master to
    2030-08-31, wage 18842; the slave still holds 2027-08-31, 16223."""

    NAMES = ("m8_2027-02-01.bin.z", "s7_2027-02-01.bin.z")
    A, B = 0x001F4023, 0x00500016
    PISILLI, SLOT = 160615, 1191

    @classmethod
    def setUpClass(cls):
        import zlib
        from tests.test_sync_turns import real_spike_dir
        spike = real_spike_dir()
        paths = [spike / "dumps24" / n for n in cls.NAMES] if spike else []
        if not paths or not all(p.is_file() for p in paths):
            raise unittest.SkipTest("stage-24 dumps not available")
        cls.master, cls.slave = (zlib.decompress(p.read_bytes()) for p in paths)

    def test_the_return_keeps_romas_renewal_of_pisilli(self):
        out = returnb.return_b(self.master, self.slave, self.A, self.B).block
        self.assertEqual(clubs.player_id(out, self.SLOT), self.PISILLI)
        p = layout.player_off(self.SLOT)
        end = out[p + layout.PLAYER_CONTRACT_END:p + layout.PLAYER_CONTRACT_END + 4]
        self.assertEqual(struct.unpack("<HBB", end), (2030, 8, 31))
        self.assertEqual(struct.unpack_from("<I", out, p + layout.PLAYER_WAGE)[0], 18842)
        # the rest of his record and every other B player's record are the slave's
        for slot in clubs.club_player_slots(self.slave, self.master, self.B):
            q = layout.player_off(slot)
            want = bytearray(self.slave[q:q + layout.PLAYER_NEXT_REL])
            if slot == self.SLOT:
                for lo, hi in layout.LOAN_OWNED:
                    want[lo:hi] = self.master[q + lo:q + hi]
            self.assertEqual(bytes(out[q:q + layout.PLAYER_NEXT_REL]), bytes(want), slot)


if __name__ == "__main__":
    unittest.main()
