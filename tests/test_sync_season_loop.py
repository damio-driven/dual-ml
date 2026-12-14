"""T14 (Phase 4, Task 18 + 18a): the season loop's pure pieces: the departures carried before the
transplant (R187 (c)), the named stops of Task 18a. Real data from the spike folder, read only."""
import unittest
from unittest import mock

from dualml import blockmap
from dualml.sync import clubs, gate, giro, layout, order, season
from tests import syncfake
from tests.test_sync_season import dump17, dump20, needs20

ROMA, WREXHAM = 0x001F4023, 0x05ED410F
AGREEMENT_20E = (151994, 176879, 178371)


class DeparturesTest(unittest.TestCase):
    @needs20("e_M_0701", "e_S_0701", "e_S_0630_synced")
    def test_the_20e_agreement_players_are_the_departures(self):
        self.assertEqual(season.departures(dump20("e_M_0701"), dump20("e_S_0701"),
                                           dump20("e_S_0630_synced"), WREXHAM), AGREEMENT_20E)

    @needs20("e_M_0701", "e_S_0701")
    def test_no_base_no_departures(self):
        self.assertEqual(season.departures(dump20("e_M_0701"), dump20("e_S_0701"), None, WREXHAM), ())

    @needs20("e_M_0701", "e_S_0630_synced")
    def test_no_difference_no_departures(self):
        m = dump20("e_M_0701")
        self.assertEqual(season.departures(m, m, dump20("e_S_0630_synced"), WREXHAM), ())

    @needs20("e_M_0701", "e_S_0701", "e_S_0630_synced")
    def test_a_stop_of_squad_change_means_none(self):
        """A player of B's squad in the master only that the base never held: `ai_move_at_change`
        is the step's stop; the carry must not hide it."""
        base = dump20("e_S_0630_synced")
        agreed, stops = season.squad_change(dump20("e_M_0701"), dump20("e_S_0701"), base, WREXHAM)
        self.assertEqual((agreed, stops), (AGREEMENT_20E, ()))
        with mock.patch.object(season, "squad_change",
                               return_value=(AGREEMENT_20E, (gate.Finding("ai_move_at_change", gate.STOP, (1,)),))):
            self.assertEqual(season.departures(dump20("e_M_0701"), dump20("e_S_0701"), base, WREXHAM), ())


class CoachStopTest(unittest.TestCase):
    @needs20("e_M_0701", "e_S_0701")
    def test_bound_clubs_give_no_stop(self):
        self.assertEqual(season.coach_stop(dump20("e_M_0701"), dump20("e_S_0701"), ROMA, WREXHAM), [])

    @needs20("e_M_0701", "e_S_0701")
    def test_a_world_whose_user_club_changed_is_named_slave_first(self):
        m, s = bytearray(dump20("e_M_0701")), bytearray(dump20("e_S_0701"))
        other = 0x0040F40C6 & 0xFFFFFFFF
        syncfake.set_user(s, other)
        syncfake.set_user(m, other)
        found = season.coach_stop(bytes(m), bytes(s), ROMA, WREXHAM)
        self.assertEqual([(f.code, f.kind, f.data) for f in found],
                         [("coach_changed_club", gate.STOP, ("slave", other)),
                          ("coach_changed_club", gate.STOP, ("master", other))])

    def test_a_block_that_is_not_whole_gives_nothing(self):
        self.assertEqual(season.coach_stop(b"x", b"y", ROMA, WREXHAM), [])


class PlayoffsStopTest(unittest.TestCase):
    @needs20("c_M_0628_load", "c_S_0613")
    def test_wrexham_is_no_member_of_the_20c_playoffs(self):
        m, s = dump20("c_M_0628_load"), dump20("c_S_0613")
        self.assertTrue(any(order.members(s, c) for c in layout.PLAYOFF_COMPS))     # the comps exist
        self.assertEqual(season.playoffs_stop(m, s, ROMA, WREXHAM), [])

    @needs20("c_M_0628_load", "c_S_0613")
    def test_a_member_ends_the_pair_the_slave_first(self):
        m, s = dump20("c_M_0628_load"), dump20("c_S_0613")
        real = order.members

        def members(block, comp):
            got = list(real(block, comp))
            if comp == layout.PLAYOFF_COMPS[0]:
                got.append(ROMA if block is m else WREXHAM)
            return got
        with mock.patch.object(order, "members", members):
            found = season.playoffs_stop(m, s, ROMA, WREXHAM)
        self.assertEqual([(f.code, f.data) for f in found],
                         [("playoffs_not_covered", ("slave",)), ("playoffs_not_covered", ("master",))])


class PlayoffsSwitchOffTest(unittest.TestCase):
    """T14 fix round, R190 (M2): the play-off stop is read only and protects season 1, so the turn
    rule applies it whatever `SEASON_CHANGE` says."""

    @needs20("c_M_0628_load", "c_S_0613")
    def test_a_play_off_club_stops_the_turn_rule_with_the_switch_off(self):
        m, s = dump20("c_M_0628_load"), dump20("c_S_0613")
        real = order.members

        def members(block, comp):
            got = list(real(block, comp))
            if comp == layout.PLAYOFF_COMPS[0]:
                got.append(ROMA if block is m else WREXHAM)
            return got
        for switch in (False, True, None):
            with self.subTest(switch=switch), mock.patch.object(order, "members", members):
                move = giro.next_move(m, s, ROMA, WREXHAM, None, season_change=switch)
            self.assertEqual((move.world, move.reason, move.may_advance, move.blocked, move.data),
                             ("master", "", False, "playoffs_not_covered", ("slave",)))

    @needs20("c_M_0628_load", "c_S_0613")
    def test_no_play_off_club_leaves_the_switch_off_rule_as_it_was(self):
        m, s = dump20("c_M_0628_load"), dump20("c_S_0613")
        move = giro.next_move(m, s, ROMA, WREXHAM, None, season_change=False)
        self.assertNotEqual(move.blocked, "playoffs_not_covered")


class CaseStopsTest(unittest.TestCase):
    @needs20("e_M_0701", "e_S_0701", "e_S_0630_synced")
    def test_a_promotion_is_not_a_stop(self):
        """20e: Wrexham went up (0x4F -> 0x11, forced title), Roma stayed in Serie A."""
        self.assertEqual(season.case_stops(dump20("e_M_0701"), dump20("e_S_0630_synced"), ROMA, WREXHAM), [])

    @needs20("e_M_0701", "e_S_0630_synced")
    def test_a_relegation_is_named_season_case_unseen(self):
        """The same two worlds the other way round: Wrexham 0x11 -> 0x4F."""
        found = season.case_stops(dump20("e_S_0630_synced"), dump20("e_M_0701"), ROMA, WREXHAM)
        self.assertEqual([(f.code, f.data) for f in found], [("season_case_unseen", ("slave", WREXHAM))])

    @needs20("e_M_0701", "e_S_0630_synced")
    def test_a_league_not_in_the_table_is_unseen_when_it_changed(self):
        with mock.patch.dict(layout.LEAGUE_LEVEL, clear=True):
            found = season.case_stops(dump20("e_M_0701"), dump20("e_S_0630_synced"), ROMA, WREXHAM)
        self.assertEqual([(f.code, f.data) for f in found], [("season_case_unseen", ("slave", WREXHAM))])

    @needs20("e_M_0701", "e_S_0630_synced")
    def test_no_base_no_stops(self):
        self.assertEqual(season.case_stops(dump20("e_M_0701"), None, ROMA, WREXHAM), [])

    def test_the_stage_17_pair_stays_in_one_league(self):
        m, s = dump17("M_0701_block"), dump17("S_0701_block")
        base = dump17("s18_0630_synced_written")
        if None in (m, s, base):
            self.skipTest("stage-17 dumps not available")
        cagliari = 0x00500016
        self.assertEqual(season.case_stops(m, base, 0x001F4023, cagliari), [])

    @needs20("e_M_0701", "e_S_0630_synced")
    def test_two_clubs_that_come_to_share_a_league_are_a_case_change(self):
        m = dump20("e_M_0701")
        real = season.matches.league_of

        def league_of(block, club):
            return real(m, ROMA) if (block is m and club == WREXHAM) else real(block, club)
        with mock.patch.object(season.matches, "league_of", league_of):
            found = season.case_stops(m, dump20("e_S_0630_synced"), ROMA, WREXHAM)
        self.assertIn(("league_case_changed", (True,)), [(f.code, f.data) for f in found])


class SwitchesTest(unittest.TestCase):
    def test_season_change_needs_the_table_copy(self):
        """Plan Task 18: the switch is turned on only with the table copy already on (the walked order
        copied the tables at 30/06 and at the change). T14: both as they stand today."""
        from dualml.sync import proven
        self.assertTrue(not proven.SEASON_CHANGE or proven.TABLE_COPY)
        self.assertFalse(proven.SEASON_CHANGE)           # off until the acceptance sessions
        self.assertFalse(proven.CLASH_LEG_ACCEPT)
        self.assertEqual(proven.DEAL_KINDS, frozenset())
        self.assertTrue(proven.B_MARKET and proven.TABLE_COPY)


if __name__ == "__main__":
    unittest.main()
