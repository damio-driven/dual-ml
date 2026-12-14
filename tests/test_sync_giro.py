"""The product's turn rule: which world now, may it advance, is the loop stopped (giro)."""
import dataclasses
import datetime
import struct
import unittest
from unittest import mock

from dualml import blockmap
from dualml.sync import SyncError, cups, deals, gate, giro, layout, overlay, returnb, steps, turns
from tests import golden, syncfake
from tests import test_sync_birth as diff
from tests import test_sync_cups as cupsdata
from tests import test_sync_loop as loop

D = datetime.date
A, B, C, E = diff.A, diff.B, diff.C, diff.E
CUP = loop.CUP
A_LEAGUE = range(380, 380 + diff.ROUNDS)      # A - C, weekly from 22/08/2026
B_LEAGUE = range(3684, 3684 + diff.ROUNDS)    # B - E, the same dates
CLASH = 5473                                  # B - A in the cup
B_CUP = 5480                                  # B - C in the cup
TIE = 5473                                    # B - E in the cup (a lost tie)


def at(dm, ds, dates=None, played_before=None):
    """`test_sync_loop.loop_pair` (different leagues) with the master at `dm` and the
    slave at `ds`; `dates` {number: date} redates detail records in both worlds;
    then A's and B's league matches dated before `played_before` (default the
    earlier of the two dates) are played in both worlds (returned)."""
    master, slave = loop.loop_pair()
    syncfake.set_date(master, dm)
    syncfake.set_date(slave, ds)
    for number, date in (dates or {}).items():
        redate((master, slave), number, date)
    cut = played_before or min(dm, ds)
    for block in (master, slave):
        for number in (*A_LEAGUE, *B_LEAGUE):
            d = layout.detail_off(number) + layout.DETAIL_DATE
            if D(*struct.unpack_from("<HBB", block, d)) < cut:
                loop.play(block, number, 1, 0)
    return master, slave


def redate(blocks, number, date):
    """Date of detail `number` in each block, the rest of the record kept."""
    for block in blocks:
        struct.pack_into("<HBB", block, layout.detail_off(number) + layout.DETAIL_DATE,
                         date.year, date.month, date.day)


def cup(blocks, number, date, home, away):
    for block in blocks:
        syncfake.put_detail(block, number, CUP, 0, date, home, away)


def move(master, slave, digest=None):
    return giro.next_move(bytes(master), bytes(slave), A, B, digest)


def returned_tie_pair(dm):
    """(master at `dm`, slave at 02/09/2026): B's tie #5473 B 0-2 E on 02/09 played in the
    slave and returned into the master; the next round's B_CUP on 04/09 has its home side
    E in the slave, empty in the master (the master's game never places a winner written
    from outside)."""
    master, slave = at(dm, D(2026, 9, 2))
    md = diff.md_off(2 * diff.ROUNDS)
    for block, home in ((slave, E), (master, layout.NO_TOKEN)):
        syncfake.put_matchday(block, md, CUP, 46, [(TIE, B, E)])
        syncfake.put_detail(block, TIE, CUP, 46, D(2026, 9, 2), B, E)
        loop.play(block, TIE, 0, 2, entry=0x11)
        syncfake.put_matchday(block, md + layout.MATCHDAY_STRIDE, CUP, 47, [(B_CUP, home, C)])
        syncfake.put_detail(block, B_CUP, CUP, 47, D(2026, 9, 4), home, C)
    return master, slave


class WrongWorldTest(unittest.TestCase):
    """Review Focus 4: the user played in the wrong world; the loop stops."""

    def test_master_past_a_b_match_blocks(self):
        master, slave = at(D(2026, 8, 25), D(2026, 8, 20), played_before=D(2026, 8, 1))
        loop.play(master, A_LEAGUE[0], 1, 0)
        loop.play(master, B_LEAGUE[0], 0, 2)          # the master's AI played B - E of 22/08
        m0, s0 = bytes(master), bytes(slave)
        self.assertEqual(giro.next_move(m0, s0, A, B, None),
                         giro.Move("master", "", False, D(2026, 8, 22), D(2026, 8, 27),
                                   "master_played_b", (B_LEAGUE[0],)))
        self.assertEqual((m0, s0), (bytes(master), bytes(slave)))

    def test_clash_played_in_the_slave_blocks(self):
        master, slave = at(D(2026, 9, 16), D(2026, 9, 16))
        cup((master, slave), CLASH, D(2026, 9, 15), B, A)
        loop.play(slave, CLASH, 1, 1)
        m = move(master, slave)
        self.assertEqual((m.blocked, m.data, m.may_advance), ("clash_in_slave", (CLASH,), False))
        # played in both worlds (played in the master, then looped): no stop
        loop.play(master, CLASH, 1, 1)
        self.assertEqual(move(master, slave).blocked, "")


class SameAsWhoseTurnTest(unittest.TestCase):
    def pairs(self):
        """Six pairs where no product rule applies: (label, master, slave)."""
        b_first = at(D(2026, 9, 10), D(2026, 9, 10), {B_LEAGUE[3]: D(2026, 9, 11)})
        b_first_today = at(D(2026, 9, 11), D(2026, 9, 10), {B_LEAGUE[3]: D(2026, 9, 11)})
        same_day = at(D(2026, 9, 10), D(2026, 9, 10))
        master_first = at(D(2026, 9, 10), D(2026, 9, 10), {B_LEAGUE[3]: D(2026, 9, 13)})
        slave_ahead = at(D(2026, 9, 6), D(2026, 9, 10), {B_LEAGUE[3]: D(2026, 9, 13)})
        no_b_left = at(D(2026, 9, 10), D(2026, 9, 10))
        for block in no_b_left:
            for number in B_LEAGUE:
                loop.play(block, number, 0, 0)
        return (("b_first", *b_first), ("b_first_today", *b_first_today), ("same_day", *same_day),
                ("master_first", *master_first), ("slave_ahead", *slave_ahead),
                ("no_b_left", *no_b_left))

    def test_same_rule_as_whose_turn_when_nothing_special(self):
        worlds = []
        for label, master, slave in self.pairs():
            with self.subTest(label):
                turn = turns.whose_turn(bytes(master), bytes(slave), A, B)
                m = move(master, slave)
                self.assertEqual((m.world, m.reason, m.b_match, m.master_stop, m.blocked),
                                 (turn.world, turn.reason, turn.b_match, turn.master_stop, ""))
                worlds.append(m.world)
        self.assertEqual(worlds, ["slave", "slave", "slave", "master", "master", "master"])


class ClashTest(unittest.TestCase):
    @golden.needs("loop_jump_clash")
    def test_clash_already_played_in_the_master_is_not_the_next_match(self):
        c = golden.case("loop_jump_clash")
        master, slave = golden.load(c["master"]), golden.load(c["live_before"])
        self.assertEqual(turns.whose_turn(master, slave, c["a"], c["b"]).reason, "clash")
        m = giro.next_move(master, slave, c["a"], c["b"], None)
        # F-3 row C6 (design O-new-14): was {master_catches_up, b_match_first}; the slave on its
        # unplayed clash day, the master at its first stop after it: the slave's jump
        self.assertEqual((m.world, m.reason, m.may_advance, m.data),
                         ("slave", "clash_jump", False, (D(2026, 10, 3), D(2026, 10, 15))))
        self.assertEqual(m.blocked, "")
        self.assertEqual(m.b_match, D(2026, 10, 17))            # the cup match after the clash

    def clash_pair(self, dm, ds):
        master, slave = at(dm, ds)
        cup((master, slave), CLASH, D(2026, 9, 15), B, A)
        return master, slave

    def test_clash_before_its_day_sends_the_master(self):
        master, slave = self.clash_pair(D(2026, 9, 13), D(2026, 9, 13))
        self.assertEqual(move(master, slave),
                         giro.Move("master", "clash", True, D(2026, 9, 15), D(2026, 9, 15)))

    def test_clash_needs_the_digest_at_the_clash_date(self):
        dc = D(2026, 9, 15)
        master, slave = self.clash_pair(dc, dc)
        digest = overlay.club_digest(bytes(slave), B)
        self.assertEqual(move(master, slave, digest),
                         giro.Move("master", "clash", True, dc, D(2026, 9, 19)))
        for wrong in (None, "0" * 64):
            with self.subTest(digest=wrong):
                self.assertEqual(move(master, slave, wrong),
                                 giro.Move("master", "return_before_clash", False, dc, D(2026, 9, 19)))
        master, slave = self.clash_pair(dc, D(2026, 9, 13))
        self.assertEqual(move(master, slave, digest),
                         giro.Move("slave", "align_before_clash", False, dc, D(2026, 9, 19)))

    def test_clash_day_passed_without_the_clash_is_a_sync_error(self):
        for dm, ds in ((D(2026, 9, 16), D(2026, 9, 13)), (D(2026, 9, 15), D(2026, 9, 16))):
            with self.subTest(dm=dm, ds=ds):
                master, slave = self.clash_pair(dm, ds)
                with self.assertRaisesRegex(SyncError, "clash"):
                    move(master, slave)

    def test_master_may_not_pass_an_unreturned_b_match_before_the_clash(self):
        """P12: B's 12/09 match played in the slave only, the master's stop 14/09
        before the clash of 15/09: row 9's "may not advance", not `clash`."""
        master, slave = at(D(2026, 9, 10), D(2026, 9, 12), {A_LEAGUE[3]: D(2026, 9, 14)})
        cup((master, slave), CLASH, D(2026, 9, 15), B, A)
        loop.play(slave, B_LEAGUE[3], 2, 0)
        self.assertEqual(move(master, slave),
                         giro.Move("master", "master_catches_up", False, D(2026, 9, 15), D(2026, 9, 14),
                                   data=(D(2026, 9, 12),)))
        loop.play(master, B_LEAGUE[3], 2, 0)                    # returned
        self.assertEqual(move(master, slave),
                         giro.Move("master", "clash", True, D(2026, 9, 15), D(2026, 9, 14)))

    def test_clash_unknown_to_the_master_is_a_fixture_conflict(self):
        """P9: the slave's draw gives B - A, the master's world has no such record."""
        for label, other in (("missing", None), ("other clubs", (B, C))):
            with self.subTest(label):
                master, slave = at(D(2026, 9, 13), D(2026, 9, 13))
                cup((slave,), CLASH, D(2026, 9, 15), B, A)
                if other is not None:
                    cup((master,), CLASH, D(2026, 9, 15), *other)
                self.assertEqual(move(master, slave),
                                 giro.Move("master", "b_fixture_unknown", False, D(2026, 9, 15),
                                           D(2026, 9, 19), "b_fixture_conflict", (CLASH,)))


class StopDayTest(unittest.TestCase):
    def test_master_on_b_match_day_with_the_match_unreturned_may_not_play(self):
        day = D(2026, 9, 23)
        master, slave = at(day, day, {A_LEAGUE[4]: day, B_LEAGUE[4]: day, B_LEAGUE[5]: D(2026, 9, 27)})
        loop.play(slave, B_LEAGUE[4], 2, 0)                   # played in the slave, not returned
        self.assertEqual(move(master, slave),
                         giro.Move("master", "master_catches_up", False, D(2026, 9, 27),
                                   D(2026, 9, 26), data=(day,)))
        loop.play(master, B_LEAGUE[4], 2, 0)                  # returned
        self.assertEqual(move(master, slave),
                         giro.Move("master", "master_catches_up", True, D(2026, 9, 27), D(2026, 9, 26)))

    def test_master_may_not_reach_a_stop_on_b_match_day(self):
        day = D(2026, 9, 23)
        master, slave = at(D(2026, 9, 22), day, {A_LEAGUE[4]: day, B_LEAGUE[4]: day})
        loop.play(slave, B_LEAGUE[4], 2, 0)
        m = move(master, slave)
        self.assertEqual((m.world, m.reason, m.master_stop, m.may_advance, m.data),
                         ("master", "master_catches_up", day, False, (day,)))
        # the core's rule allows the stop day (F17); the product's does not
        self.assertTrue(turns.master_may_advance(bytes(master), bytes(slave), A, B))

    @golden.needs("loop_same_date_same")
    def test_golden_stop_on_b_match_day_goes_to_the_slave(self):
        c = golden.case("loop_same_date_same")
        master, slave = golden.load(c["master"]), golden.load(c["live_before"])
        self.assertEqual(giro.next_move(master, slave, c["a"], c["b"], None),
                         giro.Move("slave", "b_match_first", True, D(2026, 9, 23), D(2026, 9, 23)))


class BoundaryTest(unittest.TestCase):
    def test_boundary_31_12_goes_to_the_slave_first(self):
        master, slave = at(D(2026, 12, 31), D(2026, 12, 27))
        self.assertEqual(turns.whose_turn(bytes(master), bytes(slave), A, B).world, "master")
        self.assertEqual(move(master, slave),
                         giro.Move("slave", "boundary", True, D(2027, 1, 2), D(2027, 1, 1),
                                   data=(D(2026, 12, 31),)))

    def test_boundary_not_applied_when_the_slave_is_past_it(self):
        master, slave = at(D(2026, 9, 2), D(2026, 9, 1), {B_LEAGUE[2]: D(2026, 9, 6)})
        m = move(master, slave)
        self.assertEqual((m.world, m.reason, m.data), ("master", "master_catches_up", ()))
        master, slave = at(D(2026, 12, 31), D(2027, 1, 1), played_before=D(2026, 12, 31))
        m = move(master, slave)
        self.assertEqual((m.world, m.reason, m.data), ("master", "master_catches_up", ()))

    def test_deadline_day_31_08_slave_first(self):
        for ds in (D(2026, 8, 30), D(2026, 8, 31)):
            with self.subTest(ds=ds):
                master, slave = at(D(2026, 9, 2), ds, {B_LEAGUE[2]: D(2026, 9, 6)})
                self.assertEqual(turns.whose_turn(bytes(master), bytes(slave), A, B).world, "master")
                self.assertEqual(move(master, slave),
                                 giro.Move("slave", "boundary", True, D(2026, 9, 6), D(2026, 9, 5),
                                           data=(D(2026, 8, 31),)))


class CupDayTest(unittest.TestCase):
    def test_cup_day_keeps_the_slave_until_it_advanced(self):
        day = D(2026, 9, 2)
        master, slave = at(day, day, {A_LEAGUE[2]: D(2026, 9, 4)})   # the master's stop before B's 05/09
        cup((master, slave), B_CUP, day, B, C)
        loop.play(slave, B_CUP, 1, 0)
        self.assertEqual(turns.whose_turn(bytes(master), bytes(slave), A, B).world, "master")
        self.assertEqual(move(master, slave),
                         giro.Move("slave", "cup_day", True, D(2026, 9, 5), D(2026, 9, 4)))
        syncfake.set_date(slave, D(2026, 9, 3))               # the slave advanced one date
        m = move(master, slave)
        self.assertEqual((m.world, m.reason), ("master", "master_catches_up"))

    def test_friendly_played_today_is_not_a_cup_day(self):
        """P11: a friendly is never returned and places no cup side."""
        day = D(2026, 9, 2)
        master, slave = at(day, day, {A_LEAGUE[2]: D(2026, 9, 4)})
        syncfake.put_detail(slave, B_CUP, layout.FRIENDLY, 0, day, B, C)   # the slave only
        loop.play(slave, B_CUP, 1, 0)
        self.assertEqual(move(master, slave),
                         giro.Move("master", "master_catches_up", True, D(2026, 9, 5), D(2026, 9, 4)))


class FixtureUnknownTest(unittest.TestCase):
    def pair(self, cup_date):
        """Both at 03/09; B's league match of 05/09 moved to 10/09; the slave alone
        holds B - C (#5480) at `cup_date`; the master's stop is A's 05/09."""
        master, slave = at(D(2026, 9, 3), D(2026, 9, 3), {B_LEAGUE[2]: D(2026, 9, 10)})
        cup((slave,), B_CUP, cup_date, B, C)
        return master, slave

    def test_b_fixture_unknown_sends_the_master_first(self):
        master, slave = self.pair(D(2026, 9, 7))
        self.assertEqual(move(master, slave),
                         giro.Move("master", "b_fixture_unknown", True, D(2026, 9, 7), D(2026, 9, 5)))

    def test_b_fixture_conflict_blocks(self):
        master, slave = self.pair(D(2026, 9, 5))                # the stop reaches B's match
        self.assertEqual(move(master, slave),
                         giro.Move("master", "b_fixture_unknown", False, D(2026, 9, 5), D(2026, 9, 5),
                                   "b_fixture_conflict", (B_CUP,)))
        master, slave = self.pair(D(2026, 9, 7))
        cup((master,), B_CUP + 1, D(2026, 9, 4), B, E)          # the master's own draw, before its stop
        m = move(master, slave)
        self.assertEqual((m.reason, m.may_advance, m.blocked, m.data),
                         ("b_fixture_unknown", False, "b_fixture_conflict", (B_CUP,)))

    def test_empty_cup_side_in_the_master_is_fixture_unknown(self):
        master, slave = self.pair(D(2026, 9, 7))
        cup((master,), B_CUP, D(2026, 9, 7), layout.NO_TOKEN, C)  # placement not written yet
        m = move(master, slave)
        self.assertEqual((m.world, m.reason, m.may_advance), ("master", "b_fixture_unknown", True))
        cup((master,), B_CUP, D(2026, 9, 7), B, C)                  # placed: B's next match is known
        self.assertEqual(move(master, slave).reason, "master_catches_up")


class SeasonEndTest(unittest.TestCase):
    """T12 (Task 16): the old row 3 `season_end` gave way to the 30/06 rows; what stays of it."""

    def test_30_06_is_no_longer_a_stop_the_worlds_may_reach(self):
        june = D(2027, 6, 1)
        end = D(2027, 6, 30)
        master, slave = at(june, june)
        m = move(master, slave)
        self.assertEqual((m.blocked, m.master_stop), ("", end))          # was `season_end` until T12
        syncfake.put_agenda(master, 0, layout.AGENDA_KIND_STOP, D(2027, 6, 20))
        m = move(master, slave)
        self.assertEqual((m.world, m.reason, m.may_advance, m.blocked),
                         ("master", "master_catches_up", True, ""))       # the last stop before 30/06
        for dm, ds, want in ((end, june, ("slave", "season_align", "")),
                             (june, end, ("master", "master_catches_up", "")),
                             (june, D(2027, 7, 1), ("master", "", "season_order"))):
            with self.subTest(dm=dm, ds=ds):
                master, slave = at(dm, ds)
                m = move(master, slave)
                self.assertEqual((m.world, m.reason, m.blocked), want)

    def test_slave_may_reach_30_06_and_not_pass_it(self):
        """P10 (T12: after, not on or after): the slave's next stop on 30/06 is allowed; with
        the slave on 30/06 itself its next stop (01/07) is `season_end`."""
        end = D(2027, 6, 30)
        final = D(2027, 5, 23)
        master, slave = at(final, final)
        cup((master, slave), B_CUP, final, B, C)
        loop.play(slave, B_CUP, 1, 0)
        syncfake.put_agenda(master, 0, layout.AGENDA_KIND_STOP, D(2027, 6, 1))
        self.assertEqual(turns.next_stop(bytes(slave)), end)
        self.assertEqual(move(master, slave),
                         giro.Move("slave", "cup_day", True, None, D(2027, 6, 1)))
        syncfake.put_agenda(slave, 0, layout.AGENDA_KIND_STOP, D(2027, 6, 10))
        self.assertEqual(move(master, slave),
                         giro.Move("slave", "cup_day", True, None, D(2027, 6, 1)))
        # the slave on 30/06 with a cup match of B played that day: its next stop is 01/07
        master, slave = at(D(2027, 6, 20), end)
        cup((master, slave), B_CUP, end, B, C)
        loop.play(slave, B_CUP, 1, 0)
        self.assertEqual(turns.next_stop(bytes(slave)), D(2027, 7, 1))
        self.assertEqual(move(master, slave).blocked, "season_end")

    def test_last_match_of_the_season_stays_playable(self):
        """P13: B's last match is today in the slave: the slave plays it (playing does not move
        the date); once played the master catches up (T12: not `season_end` any more)."""
        last = D(2027, 6, 1)
        master, slave = at(last, last, {B_LEAGUE[-1]: last})
        syncfake.put_agenda(master, 0, layout.AGENDA_KIND_STOP, D(2027, 6, 5))
        self.assertEqual(turns.next_stop(bytes(slave)), D(2027, 6, 30))
        self.assertEqual(move(master, slave),
                         giro.Move("slave", "b_match_first", True, last, D(2027, 6, 5)))
        loop.play(slave, B_LEAGUE[-1], 1, 0)                   # league: no slave row any more
        self.assertEqual(move(master, slave),
                         giro.Move("master", "master_catches_up", False, None, D(2027, 6, 5),
                                   data=(last,)))
        final = D(2027, 5, 23)                                   # a cup final today
        master, slave = at(final, final)
        cup((master, slave), B_CUP, final, B, C)
        syncfake.put_agenda(master, 0, layout.AGENDA_KIND_STOP, D(2027, 6, 1))
        self.assertEqual(move(master, slave),
                         giro.Move("slave", "b_match_first", True, final, D(2027, 6, 1)))
        loop.play(slave, B_CUP, 1, 0)             # played: cup_day reaches 30/06, which is allowed
        self.assertEqual(move(master, slave),
                         giro.Move("slave", "cup_day", True, None, D(2027, 6, 1)))


class CupHoleTest(unittest.TestCase):
    """Review Focus 4: a cup record with one empty side on a day the game will process
    before its next stop, in either world: the loop never lets that world advance."""

    def hole_pair(self, where, day=D(2026, 9, 4)):
        """Both at 02/09 (both next stops 05/09); in `where` an AI tie #6002 on `day`
        with its home side empty, its feeders played on 01/09."""
        master, slave = at(D(2026, 9, 2), D(2026, 9, 2))
        cupsdata.bracket({"master": master, "slave": slave}[where], md=diff.md_off(2 * diff.ROUNDS),
                         feed_day=D(2026, 9, 1), day=day)
        return master, slave

    def test_master_hole_blocks_the_master(self):
        master, slave = self.hole_pair("master")
        self.assertEqual(turns.next_stop(bytes(master)), D(2026, 9, 5))
        m = move(master, slave)
        self.assertEqual((m.world, m.may_advance, m.blocked, m.data),
                         ("master", False, "cup_hole", ((cupsdata.HOLE,), D(2026, 9, 4), "master")))
        master, slave = self.hole_pair("master", day=D(2026, 9, 6))      # after the next stop
        self.assertEqual(move(master, slave).blocked, "")

    def test_master_hole_after_a_returned_lost_tie_blocks_the_master(self):
        # R4: B's tie #5473 B 0-2 E on 02/09, played in the slave and returned into the
        # master at 02/09; the master's game never places E (written from outside)
        for next_day, blocked in ((D(2026, 9, 4), "cup_hole"), (D(2026, 9, 6), "")):
            with self.subTest(next_round=next_day):
                master, slave = at(D(2026, 9, 2), D(2026, 9, 2))
                md = diff.md_off(2 * diff.ROUNDS)
                for block, home in ((slave, E), (master, layout.NO_TOKEN)):
                    syncfake.put_matchday(block, md, CUP, 46, [(TIE, B, E)])
                    syncfake.put_detail(block, TIE, CUP, 46, D(2026, 9, 2), B, E)
                    loop.play(block, TIE, 0, 2, entry=0x11)
                    syncfake.put_matchday(block, md + layout.MATCHDAY_STRIDE, CUP, 47, [(B_CUP, home, C)])
                    syncfake.put_detail(block, B_CUP, CUP, 47, next_day, home, C)
                m = move(master, slave)
                self.assertEqual(m.blocked, blocked)
                if blocked:
                    self.assertEqual((m.may_advance, m.data), (False, ((B_CUP,), next_day, "master")))

    def test_a_master_hole_the_placement_fills_does_not_block(self):
        # I3: the master past the round gate (02/09) with the returned tie's side still
        # empty: the master's step places E, so row 2b checks the block it would write
        master, slave = returned_tie_pair(D(2026, 9, 3))
        self.assertTrue(cups.holes(bytes(master), turns.next_stop(bytes(master)), B))
        m = move(master, slave)
        self.assertNotEqual(m.blocked, "cup_hole")
        step = steps.master_step(bytes(master), bytes(slave), A, B)
        self.assertEqual((step.recipe, step.verdict.kind), ("place_cup", gate.GO))
        self.assertEqual([f.code for f in step.verdict.findings], ["cup_placed"])
        home = layout.detail_off(B_CUP) + layout.DETAIL_HOME
        self.assertEqual(struct.unpack_from("<I", step.block, home)[0], E)
        # not past the gate: the placement waits, the hole blocks
        master, slave = returned_tie_pair(D(2026, 9, 2))
        self.assertEqual(move(master, slave).blocked, "cup_hole")
        # the placement cannot be computed: the live master block decides (fail closed)
        master, slave = returned_tie_pair(D(2026, 9, 3))
        with mock.patch.object(returnb, "place_cup_winners", side_effect=SyncError("x")):
            self.assertEqual(move(master, slave).blocked, "cup_hole")

    def test_a_master_hole_the_placement_does_not_fill_still_blocks(self):
        master, slave = self.hole_pair("master")
        syncfake.set_date(master, D(2026, 9, 3))
        with mock.patch.object(returnb, "place_cup_winners", wraps=returnb.place_cup_winners) as placed:
            m = move(master, slave)
        self.assertEqual(placed.call_count, 1)
        self.assertEqual((m.blocked, m.data), ("cup_hole", ((cupsdata.HOLE,), D(2026, 9, 4), "master")))

    def test_slave_hole_blocks_the_slave(self):
        master, slave = self.hole_pair("slave")
        self.assertEqual(turns.next_stop(bytes(slave)), D(2026, 9, 5))
        m = move(master, slave)
        self.assertEqual((m.world, m.may_advance, m.blocked, m.data),
                         ("master", False, "cup_hole", ((cupsdata.HOLE,), D(2026, 9, 4), "slave")))


class EdgeTest(unittest.TestCase):
    def test_undated_b_match_does_not_stop_the_master(self):
        master, slave = at(D(2026, 9, 10), D(2026, 9, 10))
        for block in (master, slave):
            for number in B_LEAGUE:
                loop.play(block, number, 0, 0)
            syncfake.put_detail(block, B_CUP, CUP, 0, None, B, C)
        self.assertEqual(move(master, slave),
                         giro.Move("master", "master_catches_up", True, None, D(2026, 9, 12)))

    def test_a_pair_that_is_not_one_is_a_sync_error(self):
        master, slave = at(D(2026, 9, 10), D(2026, 9, 10))
        with self.assertRaises(SyncError):
            move(slave, master)


# -- Task 14-1: the turn rows of a deal (R45, R64 OPEN-7, R66 (1), R68; plan L603) --------

DAY = D(2026, 9, 10)


def dl(number, state="new", kind="sale_ab", date=DAY, **kw):
    return deals.Deal(number, kind, date, 5000 + number, 1_000_000, state=state, **kw)


def dmove(master, slave, digest=None, pending=()):
    return giro.next_move(bytes(master), bytes(slave), A, B, digest, pending_deals=tuple(pending))


def plain(m: giro.Move) -> giro.Move:
    return dataclasses.replace(m, warning="", warning_data=())


class DealRowsTest(unittest.TestCase):
    def test_new_deal_keeps_the_master_without_advance(self):
        master, slave = at(DAY, DAY)
        base = dmove(master, slave)
        got = dmove(master, slave, None, [dl(3), dl(2), dl(1, "done")])
        self.assertEqual(got, giro.Move("master", "deal_to_write", False, base.b_match, base.master_stop,
                                        "", (2,)))
        # R71 (2): at two dates the master's step never writes a deal: not `deal_to_write`
        # (a dead press) but `deal_date_passed`, the slave's variant
        for ds in (D(2026, 9, 6), D(2026, 9, 12)):
            with self.subTest(ds=ds):
                master, slave = at(DAY, ds)
                m = dmove(master, slave, None, [dl(2)])
                self.assertEqual((m.world, m.reason, m.may_advance, m.blocked, m.data),
                                 ("master", "", False, "deal_date_passed", (2, DAY, "slave")))

    def test_master_written_deal_with_the_slaves_digest_sends_to_the_slave(self):
        master, slave = at(DAY, DAY)
        base = dmove(master, slave)
        digest = overlay.club_digest(bytes(slave), B)
        got = dmove(master, slave, digest, [dl(1, "done"), dl(4, "master_written", master_version=17)])
        self.assertEqual(got, giro.Move("slave", "deal_to_slave", False, base.b_match, base.master_stop,
                                        "", (4,)))

    def test_master_written_deal_with_another_digest_stops_slave_changed(self):
        master, slave = at(DAY, DAY)
        digest = overlay.club_digest(bytes(slave), B)
        changed = bytearray(slave)
        off = layout.club_off(B) + layout.SQUAD_PARTS_REL[0][0]
        changed[off] ^= 0x01                                       # a change to club B in the slave
        self.assertNotEqual(overlay.club_digest(bytes(changed), B), digest)
        written = [dl(4, "master_written", master_version=17)]
        for label, slave_now, stored in (("B changed", changed, digest), ("no digest", slave, None),
                                         ("another digest", slave, "00" * 32)):
            with self.subTest(label):
                m = dmove(master, slave_now, stored, written)
                self.assertEqual((m.world, m.reason, m.may_advance, m.blocked, m.data),
                                 ("master", "", False, "deal_slave_changed", (4, 17)))
        # different dates: R76 (A-I-4) the blocked row `deal_needs_same_date`, whatever the
        # digest (before: no deal row, the advice fell to rows 4-9)
        master, slave = at(DAY, D(2026, 9, 6))
        for stored in (digest, None):
            m = dmove(master, slave, stored, written)
            self.assertEqual((m.world, m.reason, m.may_advance, m.blocked, m.data),
                             ("master", "", False, "deal_needs_same_date", (4, 17)))

    def test_master_written_deal_at_two_dates_blocks(self):
        # R76 (A-I-4): a written deal is delivered only at one date; at two dates, either world
        # ahead, a blocked row with the deal's number and the copy before the master's write
        for ds in (D(2026, 9, 6), D(2026, 9, 12)):
            master, slave = at(DAY, ds)
            for version in (17, None):
                with self.subTest(ds=ds, version=version):
                    written = dl(4, "master_written", master_version=version)
                    base = dmove(master, slave)
                    got = dmove(master, slave, digest_of(slave), [dl(1, "done"), written])
                    self.assertEqual(got, giro.Move("master", "", False, base.b_match, base.master_stop,
                                                    "deal_needs_same_date", (4, version)))
            # the lowest written number; a new deal waits behind it (D2 / D3 after)
            m = dmove(master, slave, None, [dl(6, "master_written", master_version=99),
                                            dl(4, "master_written", master_version=17), dl(7)])
            self.assertEqual((m.blocked, m.data), ("deal_needs_same_date", (4, 17)))
            # a done loan not ended comes first (D1)
            loan = dl(3, "done", "loan_ab", loan_end=D(2026, 9, 1), months=6)
            with mock.patch.object(giro.deals, "loan_state", return_value="not_ended"):
                m = dmove(master, slave, None, [loan, dl(4, "master_written", master_version=17)])
            self.assertEqual(m.blocked, "loan_not_ended")
        # the same date: the delivery rows as before
        master, slave = at(DAY, DAY)
        written = [dl(4, "master_written", master_version=17)]
        self.assertEqual(dmove(master, slave, digest_of(slave), written).reason, "deal_to_slave")
        self.assertEqual(dmove(master, slave, None, written).blocked, "deal_slave_changed")

    def test_deal_slave_changed_names_the_copy_before_the_master_write(self):
        master, slave = at(DAY, DAY)
        for version in (17, None):
            with self.subTest(version=version):
                m = dmove(master, slave, None, [dl(4, "master_written", master_version=version),
                                                dl(6, "master_written", master_version=99)])
                self.assertEqual((m.blocked, m.data), ("deal_slave_changed", (4, version)))

    def test_rows_1_to_3_still_come_first(self):
        hole_m, hole_s = CupHoleTest("test_master_hole_blocks_the_master").hole_pair("master")
        played_m, played_s = at(D(2026, 8, 25), D(2026, 8, 20), played_before=D(2026, 8, 1))
        loop.play(played_m, A_LEAGUE[0], 1, 0)
        loop.play(played_m, B_LEAGUE[0], 0, 2)
        for label, (master, slave), code in (("master_played_b", (played_m, played_s), "master_played_b"),
                                             ("cup_hole", (hole_m, hole_s), "cup_hole")):
            dm = blockmap.current_date(bytes(master))
            for pending in ([dl(1, date=dm)], [dl(1, date=D(2026, 1, 1))],
                            [dl(1, "master_written", master_version=3)],
                            [dl(1, "done", "loan_ab", loan_end=D(2026, 1, 1), months=6)]):
                with self.subTest(label, state=pending[0].state):
                    m = dmove(master, slave, None, pending)
                    self.assertEqual(m.blocked, code)
                    self.assertEqual(plain(m), dmove(master, slave))

    def test_the_30_06_align_row_comes_before_the_deal_rows(self):
        """T12: the master waiting on 30/06 for the slave is the row that was `season_end`; a
        deal waits behind it, as it did."""
        master, slave = at(D(2027, 6, 30), D(2027, 6, 26))
        base = dmove(master, slave)
        self.assertEqual((base.world, base.reason, base.blocked), ("slave", "season_align", ""))
        for pending in ([dl(1, date=D(2027, 6, 30))], [dl(1, date=D(2026, 1, 1))],
                        [dl(1, "master_written", master_version=3)]):
            with self.subTest(state=pending[0].state):
                self.assertEqual(plain(dmove(master, slave, None, pending)), base)

    def test_loan_not_ended_blocks(self):
        master, slave = at(DAY, DAY)
        loan = dl(3, "done", "loan_ab", loan_end=D(2026, 9, 1), months=6)
        # player 5003 is in neither squad list after the end: not ended (real loan_state)
        m = dmove(master, slave, None, [dl(1, "done"), loan])
        self.assertEqual((m.world, m.reason, m.may_advance, m.blocked, m.data),
                         ("master", "", False, "loan_not_ended", (3, 5003, D(2026, 9, 1))))
        for state, want in (("running", ""), ("ended", ""), ("not_ended", "loan_not_ended")):
            with self.subTest(state=state):
                with mock.patch.object(giro.deals, "loan_state", return_value=state) as ls:
                    self.assertEqual(dmove(master, slave, None, [loan]).blocked, want)
                ls.assert_called_once_with(bytes(master), bytes(slave), loan)
        # only a done loan is judged: ended, exercised, new and written loans are not
        for state in ("ended", "exercised", "master_written"):
            with self.subTest(other=state):
                with mock.patch.object(giro.deals, "loan_state", return_value="not_ended") as ls:
                    m = dmove(master, slave, digest_of(slave), [dataclasses.replace(loan, state=state,
                                                                                 master_version=2)])
                self.assertNotEqual(m.blocked, "loan_not_ended")
                ls.assert_not_called()
        # before the deal rows: a new deal waits behind it
        with mock.patch.object(giro.deals, "loan_state", return_value="not_ended"):
            self.assertEqual(dmove(master, slave, None, [loan, dl(5)]).blocked, "loan_not_ended")

    def test_deal_date_passed_blocks(self):
        master, slave = at(DAY, DAY)
        for date in (D(2026, 9, 9), D(2026, 9, 11)):
            with self.subTest(date=date):
                m = dmove(master, slave, None, [dl(2, date=date)])
                self.assertEqual((m.world, m.reason, m.may_advance, m.blocked, m.data),
                                 ("master", "", False, "deal_date_passed", (2, date, "master")))
        # the lowest new deal dated today is written first only when none has passed
        m = dmove(master, slave, None, [dl(2), dl(3, date=D(2026, 9, 9))])
        self.assertEqual((m.blocked, m.data), ("deal_date_passed", (3, D(2026, 9, 9), "master")))
        # the master moved too and the slave as well: the master's date is told first
        master, slave = at(DAY, D(2026, 9, 12))
        m = dmove(master, slave, None, [dl(2, date=D(2026, 9, 9))])
        self.assertEqual(m.data, (2, D(2026, 9, 9), "master"))

    def test_written_deal_is_delivered_before_a_new_one_is_written(self):
        # R71 (3): a new and a written deal at once (not reachable by recording): the
        # delivery row, not a press in the master that writes nothing
        master, slave = at(DAY, DAY)
        written = dl(1, "master_written", master_version=7)
        m = dmove(master, slave, digest_of(slave), [dl(2), written])
        self.assertEqual((m.world, m.reason, m.data), ("slave", "deal_to_slave", (1,)))
        m = dmove(master, slave, None, [dl(2), written])
        self.assertEqual((m.blocked, m.data), ("deal_slave_changed", (1, 7)))

    def test_failed_delivery_restore_gives_the_delivery_again(self):
        # R71 (1), the reviewer's path: the deal written in the master (copy 12 before the
        # write, digest of the slave the master saw); the second press fails its check and
        # the pair is blocked with the copy cut before the slave write (13); the user
        # restores copy 13: the deal is still written, its digest back
        from dualml import pair
        master, slave = at(DAY, DAY)
        seen = digest_of(slave)
        p = pair.Pair(a=A, b=B, born=True, born_version=1, bases=((5, "11" * 32),),
                      deals=(dl(1, "master_written", master_version=12, master_digest=seen),),
                      next_deal=2, blocked="reload_differs")
        r = pair.after_restore(p, 13, newest=14)
        self.assertEqual((r.blocked, r.b_digest, r.deals[0].state), ("", seen, "master_written"))
        m = dmove(master, slave, r.b_digest, r.deals)
        self.assertEqual((m.world, m.reason, m.data), ("slave", "deal_to_slave", (1,)))
        changed = bytearray(slave)
        changed[layout.club_off(B) + layout.SQUAD_PARTS_REL[0][0]] ^= 0x01
        m = dmove(master, changed, r.b_digest, r.deals)
        self.assertEqual((m.blocked, m.data), ("deal_slave_changed", (1, 12)))

    def test_option_due_warning_30_days_before(self):
        dm = D(2026, 12, 1)
        master, slave = at(dm, dm)
        base = dmove(master, slave)
        for kind in ("loan_ab", "loan_ba"):
            for days, warned in ((29, True), (30, True), (31, False)):
                end = dm + datetime.timedelta(days=days)
                loan = dl(3, "done", kind, date=D(2026, 8, 10), months=6, loan_end=end,
                          option_fee=400_000_000, option_wage=1)
                with self.subTest(kind=kind, days=days):
                    m = dmove(master, slave, None, [loan])
                    self.assertEqual(plain(m), base)
                    self.assertEqual((m.warning, m.warning_data),
                                     ("option_due", (3, 5003, end)) if warned else ("", ()))
        # without an option, or exercised: no warning
        for loan in (dl(3, "done", "loan_ab", months=6, loan_end=dm),
                     dl(3, "exercised", "loan_ab", months=6, loan_end=dm, option_fee=1, option_wage=1)):
            with self.subTest(state=loan.state, fee=loan.option_fee):
                self.assertEqual(dmove(master, slave, None, [loan]).warning, "")
        # on a blocked Move too (here a new deal whose date passed)
        loan = dl(3, "done", "loan_ab", months=6, loan_end=dm, option_fee=1, option_wage=1)
        m = dmove(master, slave, None, [loan, dl(4, date=D(2026, 11, 30))])
        self.assertEqual((m.blocked, m.warning, m.warning_data),
                         ("deal_date_passed", "option_due", (3, 5003, dm)))

    def test_option_due_counts_from_the_masters_date(self):
        # the master at 01/12, the slave behind at 25/11: a loan ending 31/12 is 30 days
        # from the master (warned), 36 from the slave
        master, slave = at(D(2026, 12, 1), D(2026, 11, 25))
        end = D(2026, 12, 31)
        loan = dl(3, "done", "loan_ab", date=D(2026, 8, 10), months=6, loan_end=end,
                  option_fee=1, option_wage=1)
        m = dmove(master, slave, None, [loan])
        self.assertEqual((m.warning, m.warning_data), ("option_due", (3, 5003, end)))
        # the option already recorded: no warning (R71 (3))
        for state in ("new", "master_written", "done"):
            with self.subTest(option=state):
                opt = dl(4, state, "option", of_deal=3, master_version=2)
                self.assertEqual(dmove(master, slave, None, [loan, opt]).warning, "")

    def test_no_deals_no_change(self):
        pairs = [p[1:] for p in SameAsWhoseTurnTest().pairs()]
        pairs += [CupHoleTest("test_master_hole_blocks_the_master").hole_pair("master"),
                  at(D(2027, 6, 1), D(2027, 6, 1)), at(DAY, D(2026, 9, 6))]
        done = [dl(1, "done", mv) for mv in ("sale_ab",)] + [dl(2, "done", "swap")]
        for i, (master, slave) in enumerate(pairs):
            for digest in (None, overlay.club_digest(bytes(slave), B)):
                with self.subTest(pair=i, digest=digest is not None):
                    base = giro.next_move(bytes(master), bytes(slave), A, B, digest)
                    self.assertEqual((base.warning, base.warning_data), ("", ()))
                    self.assertEqual(dmove(master, slave, digest, ()), base)
                    self.assertEqual(dmove(master, slave, digest, done), base)


def digest_of(slave) -> str:
    return overlay.club_digest(bytes(slave), B)


# ---------------------------------------------------------------- F-3 (design sec 2.2, 2.4, 8)

def with_moves(master, slave):
    """`test_sync_aimoves.ai_world`'s squads on a pair of `at`: B holds 77 (slot 5) and 78
    (slot 6), C holds 88 (slot 8) in both worlds; the base is the slave; then the master's AI
    bought 88 from C and sold 78 to C (n = 2). Returns the base."""
    for block in (master, slave):
        syncfake.put_player(block, 5, 77, B)
        syncfake.put_player(block, 6, 78, B)
        syncfake.put_player(block, 8, 88, C)
        syncfake.put_squad(block, B, [(5, 77), (6, 78)])
        syncfake.put_squad(block, C, [(8, 88)])
    base = bytes(slave)
    syncfake.put_player(master, 8, 88, B)
    syncfake.put_player(master, 6, 78, C)
    syncfake.put_squad(master, B, [(5, 77), (8, 88)])
    syncfake.put_squad(master, C, [(6, 78)])
    return base


def fmove(master, slave, digest=None, base=None, pending=()):
    return giro.next_move(bytes(master), bytes(slave), A, B, digest, tuple(pending), base=base)


def unplay(block, number):
    block[layout.detail_off(number) + layout.DETAIL_FLAGS] &= ~layout.FLAG_PLAYED


def after_clash(u, dm, dates=None):
    """U: the cup clash B - A on `u` played in the master only; the slave on `u`, the master
    at `dm` (its first stop after u unless the test says otherwise)."""
    master, slave = at(dm, u, dates)
    cup((master, slave), CLASH, u, B, A)
    loop.play(master, CLASH, 1, 0)
    return master, slave


def b_loan(master, slave, end, borrower=C):
    """B's player 90 (slot 9) on loan at `borrower` until `end` in the slave (+0x11A 1, owner
    B), back at B with the loan ended in the master (`aimoves.loan_ends`: a stop)."""
    from tests import test_sync_aimoves as ai
    for block, earlier in ((slave, True), (master, False)):
        syncfake.put_player(block, 9, 90, borrower if earlier else B)
        struct.pack_into("<I", block, layout.player_off(9) + layout.PLAYER_PREV_CLUB, B)
        ai.put_loan(block, 9, end if earlier else None)
        syncfake.put_squad(block, B, [] if earlier else [(9, 90)])
        syncfake.put_squad(block, borrower, [(9, 90)] if earlier else [])


def running_loan(block, end, mark=1):
    """B's player 90 (slot 9) at C on a loan ending `end`, the loan byte `mark`."""
    from tests import test_sync_aimoves as ai
    syncfake.put_player(block, 9, 90, C)
    struct.pack_into("<I", block, layout.player_off(9) + layout.PLAYER_PREV_CLUB, B)
    ai.put_loan(block, 9, end)
    block[layout.player_off(9) + layout.PLAYER_LOAN_FLAG] = mark


def far_behind():
    """R177: the master at 02/09 with A's matches of 05/09, 12/09 and 19/09 unplayed (its stops
    before 26/09), the slave at 26/09 where B's match of that day waits; the matches before 26/09
    are played in both worlds."""
    master, slave = at(D(2026, 9, 2), D(2026, 9, 26), played_before=D(2026, 9, 26))
    for number in A_LEAGUE[2:5]:
        unplay(master, number)
    return master, slave


def rw(m):
    return (m.world, m.reason, m.may_advance, m.blocked, m.data)


class MovesTest(unittest.TestCase):
    """The AI moves `n` (T2-T5, M0, G1 rank 1, W1, rows 7 and 8)."""

    def test_m0_moves_at_one_date_are_undone_by_the_master(self):           # T2
        master, slave = at(D(2026, 9, 24), D(2026, 9, 24))
        base = with_moves(master, slave)
        self.assertEqual(rw(fmove(master, slave, base=base)),
                         ("master", "ai_moves_undo", False, "", (2,)))
        # without the base no move is counted: the rule as before
        self.assertEqual(rw(fmove(master, slave)), rw(move(master, slave)))

    def test_rows_1_to_3_keep_their_priority_over_a_raising_classification(self):
        # the before/after scan (dumps21 0078 + 0005): `n` is counted only when a row reads it
        from dualml.sync import aimoves
        master, slave = at(D(2026, 8, 25), D(2026, 8, 20), played_before=D(2026, 8, 1))
        loop.play(master, A_LEAGUE[0], 1, 0)
        loop.play(master, B_LEAGUE[0], 0, 2)
        with mock.patch.object(aimoves, "classify", side_effect=SyncError("slot")):
            self.assertEqual(fmove(master, slave, base=bytes(slave)).blocked, "master_played_b")
            with self.assertRaises(SyncError):            # a row that reads `n`: the raise propagates
                fmove(*at(D(2026, 9, 24), D(2026, 9, 24)), base=bytes(slave))

    def test_t3_master_behind_its_stop_not_past_the_slave(self):
        master, slave = at(D(2026, 9, 20), D(2026, 9, 26), {B_LEAGUE[5]: D(2026, 9, 28)})
        base = with_moves(master, slave)
        self.assertEqual(rw(fmove(master, slave, base=base)),
                         ("master", "master_catches_up", True, "", ()))

    def test_t3b_b_match_on_the_slaves_day_meets(self):
        for dm in (D(2026, 9, 20), D(2026, 9, 25)):
            with self.subTest(dm=dm):
                master, slave = at(dm, D(2026, 9, 26))
                base = with_moves(master, slave)
                if dm == D(2026, 9, 25):        # the master's stop before ds (stop < ds; its next stop is 26/9 = ds)
                    cup((master, slave), B_CUP, D(2026, 9, 25), A, C)
                    unplay(master, B_CUP)
                self.assertEqual(rw(fmove(master, slave, base=base)),
                                 ("slave", "b_match_meet", False, "", (D(2026, 9, 26), 2)))

    def test_t4_g1_moves_send_the_slave_first(self):
        master, slave = at(D(2026, 9, 20), D(2026, 9, 24), {B_LEAGUE[5]: D(2026, 9, 28)})
        base = with_moves(master, slave)
        self.assertEqual(rw(fmove(master, slave, base=base)),
                         ("slave", "ai_moves_meet", True, "", (2, D(2026, 9, 24))))
        # with the clash ahead (+ dc)
        cup((master, slave), CLASH, D(2026, 9, 25), B, A)
        self.assertEqual(rw(fmove(master, slave, base=base)),
                         ("slave", "ai_moves_meet", True, "", (2, D(2026, 9, 24), D(2026, 9, 25))))

    def test_t5_w1_master_ahead_the_slave_walks(self):
        master, slave = at(D(2026, 9, 27), D(2026, 9, 24))
        base = with_moves(master, slave)
        self.assertEqual(rw(fmove(master, slave, base=base)),
                         ("slave", "ai_moves_meet", True, "", (2, D(2026, 9, 27))))

    def test_t8_case_i_with_moves_w1_carries_dc(self):
        master, slave = at(D(2027, 2, 5), D(2027, 1, 29), {B_LEAGUE[23]: D(2027, 2, 10)})
        cup((master, slave), CLASH, D(2027, 2, 5), B, A)
        base = with_moves(master, slave)
        self.assertEqual(rw(fmove(master, slave, base=base)),
                         ("slave", "ai_moves_meet", True, "", (2, D(2027, 2, 5), D(2027, 2, 5))))

    def test_row_7_waits_for_the_meeting(self):
        # B's cup match of the slave's day played (row 7, `cup_day`), the master behind with moves
        master, slave = at(D(2026, 9, 20), D(2026, 9, 24), {B_LEAGUE[5]: D(2026, 9, 28)})
        cup((master, slave), B_CUP, D(2026, 9, 24), B, C)
        loop.play(slave, B_CUP, 1, 0)
        self.assertEqual(move(master, slave).reason, "cup_day")
        base = with_moves(master, slave)
        self.assertNotEqual(fmove(master, slave, base=base).reason, "cup_day")

    def test_row_8_master_far_behind_is_told_to_advance(self):
        # R177: a master several stops behind the slave (here 5/9, 12/9, 19/9 before 26/9) is not sent
        # to the slave: row 8 is for a master one stop behind; the master advances (row 9)
        master, slave = far_behind()
        base = with_moves(master, slave)
        got = fmove(master, slave, base=base)
        self.assertEqual((got.world, got.reason, got.may_advance), ("master", "master_catches_up", True))
        self.assertEqual(got.data, ())

    def test_row_8_master_one_stop_behind_still_meets(self):
        # the master at 25/9 (stop 25/9: the cup match), the next stop after it 26/9 (= ds; `next_stop`
        # takes dates strictly after today): nothing between: row 8 as before
        master, slave = at(D(2026, 9, 25), D(2026, 9, 26))
        cup((master, slave), B_CUP, D(2026, 9, 25), A, C)
        unplay(master, B_CUP)
        base = with_moves(master, slave)
        self.assertEqual(rw(fmove(master, slave, base=base)),
                         ("slave", "b_match_meet", False, "", (D(2026, 9, 26), 2)))

    def test_row_8_next_stop_branch_meets(self):
        # R179: the master at 13/9 (stop 19/9, a stop short of ds = 26/9): the stop after it is 26/9
        # (= ds), or, A's 26/9 match moved to 2/10, jumps past ds; both meet (`first_stop_after >= ds`)
        for moved in (None, D(2026, 10, 2)):
            with self.subTest(a_26_9_moved_to=moved):
                master, slave = far_behind()
                syncfake.set_date(master, D(2026, 9, 13))
                if moved:
                    redate((master,), A_LEAGUE[5], moved)
                base = with_moves(master, slave)
                self.assertEqual(rw(fmove(master, slave, base=base)),
                                 ("slave", "b_match_meet", False, "", (D(2026, 9, 26), 2)))


def with_market(master, slave):
    """`with_moves`' squads with no AI move: the slave's user sold 78 to C after the base (one
    market move, R167). Returns the base (the slave before the sale)."""
    for block in (master, slave):
        syncfake.put_player(block, 5, 77, B)
        syncfake.put_player(block, 6, 78, B)
        syncfake.put_player(block, 8, 88, C)
        syncfake.put_squad(block, B, [(5, 77), (6, 78)])
        syncfake.put_squad(block, C, [(8, 88)])
    base = bytes(slave)
    syncfake.put_player(slave, 6, 78, C)
    struct.pack_into("<HBB", slave, layout.player_off(6) + layout.PLAYER_JOINED, 2026, 9, 1)
    syncfake.put_squad(slave, B, [(5, 77)])
    syncfake.put_squad(slave, C, [(8, 88), (6, 78)])
    return base


class MarketMovesTest(unittest.TestCase):
    """M6 review D1 (R167): club B's market moves pending in the turn rule (M0, G1 rank 1, W1,
    rows 7 and 8), counted apart from `n`."""

    def test_the_counts_are_apart(self):
        master, slave = at(D(2026, 9, 24), D(2026, 9, 24))
        base = with_market(master, slave)
        self.assertEqual(giro.ai_moves_count(bytes(master), bytes(slave), A, B, base), 0)
        self.assertEqual(giro.market_count(bytes(master), bytes(slave), A, B, base), 1)
        self.assertEqual(giro.market_count(bytes(master), bytes(slave), A, B, None), 0)

    def test_m0_at_one_date_the_master_carries(self):
        master, slave = at(D(2026, 9, 24), D(2026, 9, 24))
        base = with_market(master, slave)
        self.assertEqual(rw(fmove(master, slave, base=base)),
                         ("master", "b_market_carry", False, "", (1,)))
        # the AI's moves too: their row first (the master's step does both in one pass)
        syncfake.put_player(master, 8, 88, B)
        syncfake.put_squad(master, B, [(5, 77), (6, 78), (8, 88)])
        syncfake.put_squad(master, C, [])
        self.assertEqual(rw(fmove(master, slave, base=base))[:2], ("master", "ai_moves_undo"))

    def test_after_the_carry_the_slave_loops_before_any_advance(self):
        # review point 3 item 6 (against D2): club B returned (the digest) while the base still
        # lacks the slave's deals: the slave's press (the loop) comes first
        master, slave = at(D(2026, 9, 24), D(2026, 9, 24))
        base = with_market(master, slave)
        carried = bytearray(master)
        for lo, hi in [layout.player_own_range(6)]:
            carried[lo:hi] = slave[lo:hi]
        syncfake.put_squad(carried, B, [(5, 77)])
        syncfake.put_squad(carried, C, [(8, 88), (6, 78)])
        self.assertEqual(giro.market_count(bytes(carried), bytes(slave), A, B, base), 0)
        self.assertEqual(rw(fmove(carried, slave, digest_of(slave), base)),
                         ("slave", "b_market_loop", False, "", (1,)))
        # without the digest, or once the loop made the slave's world the base: as before
        self.assertNotEqual(fmove(carried, slave, None, base).reason, "b_market_loop")
        self.assertEqual(rw(fmove(carried, slave, digest_of(slave), bytes(slave))),
                         rw(fmove(carried, slave, digest_of(slave))))

    def test_g1_master_behind_stops_at_the_slaves_date(self):
        # off-window (V2's term 4 silent): only the market moves hold the master back
        master, slave = at(D(2026, 9, 20), D(2026, 9, 24), {B_LEAGUE[5]: D(2026, 9, 28)})
        base = with_market(master, slave)
        self.assertEqual(rw(fmove(master, slave, base=base)),
                         ("slave", "b_market_meet", True, "", (1, D(2026, 9, 24))))
        self.assertEqual(rw(fmove(master, slave)), ("master", "master_catches_up", True, "", ()))

    def test_w1_master_ahead_the_slave_walks(self):
        master, slave = at(D(2026, 9, 27), D(2026, 9, 24))
        base = with_market(master, slave)
        self.assertEqual(rw(fmove(master, slave, base=base)),
                         ("slave", "b_market_meet", True, "", (1, D(2026, 9, 27))))

    def test_row_7_waits_for_the_meeting(self):
        master, slave = at(D(2026, 9, 20), D(2026, 9, 24), {B_LEAGUE[5]: D(2026, 9, 28)})
        cup((master, slave), B_CUP, D(2026, 9, 24), B, C)
        loop.play(slave, B_CUP, 1, 0)
        self.assertEqual(move(master, slave).reason, "cup_day")
        base = with_market(master, slave)
        self.assertNotEqual(fmove(master, slave, base=base).reason, "cup_day")

    def test_row_8_b_match_on_the_slaves_day_meets(self):
        master, slave = at(D(2026, 9, 20), D(2026, 9, 26))
        base = with_market(master, slave)
        self.assertEqual(rw(fmove(master, slave, base=base)),
                         ("slave", "b_match_meet", False, "", (D(2026, 9, 26), 0, 1)))

    def test_row_8_master_far_behind_is_told_to_advance(self):
        # R177 (owner pair: master far behind, slave waiting on B's match with market moves)
        master, slave = far_behind()
        base = with_market(master, slave)
        got = fmove(master, slave, base=base)
        self.assertEqual((got.world, got.reason, got.may_advance), ("master", "master_catches_up", True))
        self.assertEqual(got.data, ())


class BarrierTest(unittest.TestCase):
    """G1's terms 2-4, W2, the guard and `+ dc` (T7, T8, T9, T11, T12, T16, T17, T21)."""

    def test_t7_g1_lived_day_before_the_clash(self):
        master, slave = at(D(2027, 1, 30), D(2027, 1, 30), played_before=D(2027, 1, 31))
        cup((master, slave), CLASH, D(2027, 2, 5), B, A)
        self.assertEqual(rw(fmove(master, slave)),
                         ("slave", "boundary", True, "", (D(2027, 1, 31), D(2027, 2, 5))))

    def test_t8_case_i_w2_the_lone_day_first(self):
        master, slave = at(D(2027, 2, 5), D(2027, 1, 29), {B_LEAGUE[23]: D(2027, 2, 10)})
        cup((master, slave), CLASH, D(2027, 2, 5), B, A)
        self.assertEqual(rw(fmove(master, slave)),
                         ("slave", "boundary", True, "", (D(2027, 1, 31), D(2027, 2, 5))))

    def test_t9_past_the_lone_day_aligns(self):
        master, slave = at(D(2027, 2, 5), D(2027, 2, 2), {B_LEAGUE[24]: D(2027, 2, 9)})
        cup((master, slave), CLASH, D(2027, 2, 5), B, A)
        self.assertEqual(rw(fmove(master, slave)), ("slave", "align_before_clash", False, "", ()))

    def test_t12_w2_no_clash(self):
        master, slave = at(D(2027, 2, 2), D(2027, 1, 29))
        self.assertEqual(rw(fmove(master, slave)),
                         ("slave", "boundary", True, "", (D(2027, 1, 31),)))

    def test_t17_w2_a_loan_end_inside_the_masters_lead(self):
        master, slave = at(D(2026, 10, 8), D(2026, 10, 4))
        b_loan(master, slave, D(2026, 10, 6))
        self.assertEqual(rw(fmove(master, slave)),
                         ("slave", "loan_end_first", True, "", (D(2026, 10, 6), 90)))

    def test_w2_the_lived_day_wins_a_tie(self):
        master, slave = at(D(2027, 2, 2), D(2027, 1, 29))
        b_loan(master, slave, D(2027, 1, 31))
        self.assertEqual(rw(fmove(master, slave)),
                         ("slave", "boundary", True, "", (D(2027, 1, 31),)))
        master, slave = at(D(2027, 2, 2), D(2027, 1, 29))
        b_loan(master, slave, D(2027, 1, 30))
        self.assertEqual(rw(fmove(master, slave)),
                         ("slave", "loan_end_first", True, "", (D(2027, 1, 30), 90)))

    def test_t16_g1_a_running_loan_ends_before_the_stop(self):
        master, slave = at(D(2026, 10, 1), D(2026, 10, 1), {B_LEAGUE[6]: D(2026, 10, 5)})
        for block in (master, slave):
            running_loan(block, D(2026, 10, 2))
        self.assertEqual(rw(fmove(master, slave)),
                         ("slave", "loan_end_first", True, "", (D(2026, 10, 2), 90)))
        # not before the stop (03/10): as before
        for block in (master, slave):
            running_loan(block, D(2026, 10, 3))
        self.assertEqual(rw(fmove(master, slave)), rw(move(master, slave)))

    def test_v2_g22_the_window_keeps_the_master_behind(self):             # T21
        for dm, ds in ((D(2026, 8, 25), D(2026, 8, 25)), (D(2026, 8, 23), D(2026, 8, 25)),
                       (D(2027, 1, 4), D(2027, 1, 5))):
            with self.subTest(dm=dm, ds=ds):
                master, slave = at(dm, ds, {B_LEAGUE[20]: D(2027, 1, 12)})
                self.assertEqual(rw(fmove(master, slave)),
                                 ("slave", "window_slave_first", True, "", (ds,)))

    def test_v2_g23_out_of_the_window_or_master_ahead_as_before(self):    # T21c
        for dm, ds in ((D(2026, 9, 21), D(2026, 9, 21)), (D(2026, 8, 25), D(2026, 8, 24)),
                       (D(2027, 2, 2), D(2027, 2, 2))):
            with self.subTest(dm=dm, ds=ds):
                master, slave = at(dm, ds)
                self.assertNotEqual(fmove(master, slave).reason, "window_slave_first")

    def test_v2_g24_the_window_ranks_last(self):                          # T21b
        # a lived day (31/01) and a loan day (02/09) rank before the window
        master, slave = at(D(2027, 1, 31), D(2027, 1, 31), played_before=D(2027, 2, 1))
        self.assertEqual(rw(fmove(master, slave)),
                         ("slave", "boundary", True, "", (D(2027, 1, 31),)))
        master, slave = at(D(2026, 8, 25), D(2026, 8, 25), {B_LEAGUE[1]: D(2026, 9, 9)})
        for block in (master, slave):
            running_loan(block, D(2026, 8, 26))
        self.assertEqual(rw(fmove(master, slave)),
                         ("slave", "loan_end_first", True, "", (D(2026, 8, 26), 90)))

    def test_row_6_guard_no_walk_past_a_clash(self):
        # ds < u <= F < stop (off the advice): row 6 gives no `boundary`
        master, slave = at(D(2026, 12, 31), D(2026, 12, 28))
        cup((master, slave), CLASH, D(2026, 12, 30), B, A)
        loop.play(master, CLASH, 1, 0)
        m = fmove(master, slave)
        self.assertNotEqual(m.reason, "boundary")
        self.assertEqual((m.world, m.reason), ("master", "master_catches_up"))


class RowCTest(unittest.TestCase):
    """After a clash by the advice (ds == u < dm): row C (g27, g28, g30-g35)."""

    def test_g30_c6_the_slaves_jump(self):
        u, s1 = D(2026, 9, 25), D(2026, 9, 26)
        cases = {
            "row 8 would": ({}, None),
            "row 9 would": ({B_LEAGUE[5]: D(2026, 10, 8), B_LEAGUE[6]: D(2026, 10, 9)}, None),
            "row 4 would": ({}, "fixture"),
        }
        for label, (dates, extra) in cases.items():
            with self.subTest(label):
                master, slave = after_clash(u, s1, dates)
                if extra:
                    cup((slave,), B_CUP, D(2026, 9, 25), B, C)
                    unplay(slave, B_CUP)
                self.assertEqual(rw(fmove(master, slave)), ("slave", "clash_jump", False, "", (u, s1)))
        # S1 is 31/12 (row 6 would have answered on 30/12)
        master, slave = after_clash(D(2026, 12, 30), D(2026, 12, 31))
        self.assertEqual(rw(fmove(master, slave)),
                         ("slave", "clash_jump", False, "", (D(2026, 12, 30), D(2026, 12, 31))))

    def test_g28_t10d_moves_after_the_clash_stop(self):
        u, s1 = D(2026, 9, 25), D(2026, 9, 26)
        master, slave = after_clash(u, s1)
        base = with_moves(master, slave)
        self.assertEqual(rw(fmove(master, slave, base=base)),
                         ("master", "", False, "clash_ai_moves", (2, u)))

    def test_g31_p1_the_clash_on_a_lived_day(self):
        for u, s1 in ((D(2027, 1, 31), D(2027, 2, 6)), (D(2026, 12, 31), D(2027, 1, 1))):
            with self.subTest(u=u):
                master, slave = after_clash(u, s1)
                self.assertEqual(rw(fmove(master, slave)),
                                 ("master", "", False, "clash_on_lived_day", (u,)))

    def test_g32_p2_a_lived_day_inside_the_leg(self):
        master, slave = after_clash(D(2027, 1, 29), D(2027, 2, 4),
                                    {A_LEAGUE[23]: D(2027, 2, 4), B_LEAGUE[23]: D(2027, 2, 7)})
        self.assertEqual(rw(fmove(master, slave)),
                         ("master", "", False, "clash_leg_lived_day", (D(2027, 1, 29), D(2027, 1, 31))))
        # 31/01 an agenda stop: S1 = 31/01, no P2 (the master stops there: C6)
        master, slave = after_clash(D(2027, 1, 29), D(2027, 1, 31),
                                    {A_LEAGUE[23]: D(2027, 2, 4), B_LEAGUE[23]: D(2027, 2, 7)})
        syncfake.put_agenda(master, 0, layout.AGENDA_KIND_STOP, D(2027, 1, 31))
        self.assertEqual(rw(fmove(master, slave)),
                         ("slave", "clash_jump", False, "", (D(2027, 1, 29), D(2027, 1, 31))))

    def p3(self):
        u, s1 = D(2026, 9, 25), D(2026, 9, 29)
        master, slave = after_clash(u, s1, {A_LEAGUE[5]: s1})
        loop.play(master, B_LEAGUE[5], 0, 1)           # B - E of 26/09, simulated by the master
        return master, slave

    def test_g33_p3_q2s_a_b_match_inside_the_leg(self):
        master, slave = self.p3()
        self.assertEqual(rw(fmove(master, slave)),
                         ("master", "", False, "clash_leg_b_match",
                          (D(2026, 9, 25), (B_LEAGUE[5],), D(2026, 9, 26))))
        self.assertFalse(giro.proven.CLASH_LEG_ACCEPT)

    def test_g33_passed_match_with_no_clash_or_before_it_is_as_before(self):
        master, slave = at(D(2026, 9, 29), D(2026, 9, 25), {A_LEAGUE[5]: D(2026, 9, 29)})
        loop.play(master, B_LEAGUE[5], 0, 1)
        self.assertEqual(fmove(master, slave).blocked, "master_played_b")
        master, slave = self.p3()
        unplay(slave, B_LEAGUE[4])                     # B's 19/09, before u, played in the master only
        # (a copy from before 19/09 helps: the restore text of `master_played_b`, not P3's)
        for accept in (False, True):
            with self.subTest(accept=accept), mock.patch.object(giro.proven, "CLASH_LEG_ACCEPT", accept):
                m = fmove(master, slave)
                self.assertEqual((m.blocked, m.data), ("master_played_b", (B_LEAGUE[4], B_LEAGUE[5])))

    def test_g33_q2a_switch_on_the_jump_with_the_numbers(self):
        master, slave = self.p3()
        with mock.patch.object(giro.proven, "CLASH_LEG_ACCEPT", True):
            self.assertEqual(rw(fmove(master, slave)),
                             ("slave", "clash_jump", False, "",
                              (D(2026, 9, 25), D(2026, 9, 29), (B_LEAGUE[5],))))

    def test_g34_p4_a_loan_end_inside_the_leg(self):
        u, s1 = D(2026, 9, 25), D(2026, 9, 29)
        master, slave = after_clash(u, s1, {A_LEAGUE[5]: s1, B_LEAGUE[5]: D(2026, 10, 1)})
        b_loan(master, slave, D(2026, 9, 27))
        self.assertEqual(rw(fmove(master, slave)),
                         ("master", "", False, "clash_leg_loan_end", (u, D(2026, 9, 27), 90)))

    def test_g35_c4_the_master_past_its_first_stop(self):
        u = D(2027, 1, 28)
        master, slave = after_clash(u, D(2027, 2, 2), {B_LEAGUE[23]: D(2027, 2, 9)})
        self.assertEqual(rw(fmove(master, slave)),
                         ("master", "", False, "clash_leg_passed", (u, D(2027, 1, 30))))

    def test_g35_q2a_a_passed_match_on_or_after_s1(self):
        u, s1 = D(2026, 9, 25), D(2026, 9, 26)
        master, slave = after_clash(u, D(2026, 10, 1), {B_LEAGUE[5]: D(2026, 9, 27)})
        loop.play(master, A_LEAGUE[5], 1, 0)
        loop.play(master, B_LEAGUE[5], 0, 1)          # on 27/09, after S1 26/09
        with mock.patch.object(giro.proven, "CLASH_LEG_ACCEPT", True):
            self.assertEqual(rw(fmove(master, slave)),
                             ("master", "", False, "clash_leg_passed", (u, s1)))
        self.assertEqual(fmove(master, slave).blocked, "master_played_b")


class AheadTest(unittest.TestCase):
    """g36: `giro.ahead` and `Move.ahead` (design sec 2.8.3)."""

    def warn(self, master, slave):
        return giro.ahead(bytes(master), bytes(slave), A, B)

    def test_p1_a_clash_on_a_lived_day(self):
        master, slave = at(D(2027, 1, 20), D(2027, 1, 20))
        cup((master, slave), CLASH, D(2027, 1, 31), B, A)
        self.assertEqual(self.warn(master, slave), (("ahead_clash_on_lived_day", (D(2027, 1, 31),)),))

    def p2(self):
        master, slave = at(D(2027, 1, 20), D(2027, 1, 20),
                           {A_LEAGUE[23]: D(2027, 2, 4), B_LEAGUE[23]: D(2027, 2, 7)})
        cup((master, slave), CLASH, D(2027, 1, 29), B, A)
        return master, slave

    def test_p2_only_with_an_informed_agenda(self):
        master, slave = self.p2()
        self.assertEqual(self.warn(master, slave), ())                   # no agenda entry
        syncfake.put_agenda(master, 0, layout.AGENDA_KIND_STOP, D(2027, 1, 10))
        self.assertEqual(self.warn(master, slave), ())                   # latest before dc
        syncfake.put_agenda(master, 1, layout.AGENDA_KIND_STOP, D(2027, 2, 20))
        self.assertEqual(self.warn(master, slave),
                         (("ahead_clash_leg_lived_day", (D(2027, 1, 29), D(2027, 1, 31), D(2027, 2, 4))),))
        syncfake.put_agenda(master, 2, layout.AGENDA_KIND_STOP, D(2027, 1, 31))   # 31/01 a stop
        self.assertEqual(self.warn(master, slave), ())

    def p3(self):
        master, slave = at(D(2026, 9, 20), D(2026, 9, 20), {A_LEAGUE[5]: D(2026, 9, 29)})
        cup((master, slave), CLASH, D(2026, 9, 25), B, A)
        return master, slave

    def test_p3_a_b_match_inside_the_leg(self):
        master, slave = self.p3()
        self.assertEqual(self.warn(master, slave),
                         (("ahead_clash_leg_b_match", (D(2026, 9, 25), D(2026, 9, 26), D(2026, 9, 29))),))
        # A gets a match on B's day (S1 = 26/09): a B match on S1 itself gives nothing
        cup((master, slave), B_CUP, D(2026, 9, 26), A, C)
        self.assertEqual(self.warn(master, slave), ())

    def test_p3_read_in_the_masters_world(self):
        master, slave = at(D(2026, 9, 20), D(2026, 9, 20),
                           {A_LEAGUE[5]: D(2026, 9, 29), B_LEAGUE[5]: D(2026, 10, 1)})
        cup((master, slave), CLASH, D(2026, 9, 25), B, A)
        self.assertEqual(self.warn(master, slave), ())
        cup((slave,), B_CUP, D(2026, 9, 27), B, C)                     # only the slave's draw
        self.assertEqual(self.warn(master, slave), ())
        master2 = bytearray(master)
        cup((master2,), B_CUP, D(2026, 9, 27), B, C)                   # only the master's
        _, plain_slave = at(D(2026, 9, 20), D(2026, 9, 20),
                            {A_LEAGUE[5]: D(2026, 9, 29), B_LEAGUE[5]: D(2026, 10, 1)})
        cup((plain_slave,), CLASH, D(2026, 9, 25), B, A)
        self.assertEqual(self.warn(master2, plain_slave), (
            ("ahead_clash_leg_b_match", (D(2026, 9, 25), D(2026, 9, 27), D(2026, 9, 29))),))

    def test_p4_a_running_loan_ending_inside_the_leg(self):
        master, slave = at(D(2026, 9, 20), D(2026, 9, 20),
                           {A_LEAGUE[5]: D(2026, 9, 29), B_LEAGUE[5]: D(2026, 10, 1)})
        cup((master, slave), CLASH, D(2026, 9, 25), B, A)
        running_loan(slave, D(2026, 9, 27))
        self.assertEqual(self.warn(master, slave),
                         (("ahead_clash_leg_loan_end", (D(2026, 9, 25), D(2026, 9, 27), 90, D(2026, 9, 29))),))

    def test_ahead_on_every_move_with_option_due_and_blocked(self):
        master, slave = self.p3()
        expected = self.warn(master, slave)
        loan = dl(3, "done", "loan_ab", months=6, loan_end=D(2026, 10, 1), option_fee=1, option_wage=1)
        m = dmove(master, slave, None, [loan])
        self.assertEqual((m.ahead, m.warning), (expected, "option_due"))
        m = dmove(master, slave, None, [loan, dl(4, date=D(2026, 9, 1))])
        self.assertEqual((m.blocked, m.ahead), ("deal_date_passed", expected))
        # no clash ahead: empty
        self.assertEqual(move(*at(D(2026, 9, 20), D(2026, 9, 20))).ahead, ())


if __name__ == "__main__":
    unittest.main()
