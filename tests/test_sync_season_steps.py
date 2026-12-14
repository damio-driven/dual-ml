"""T14 (Phase 4, Task 18): the season steps - the carry before the transplant (R187 (c)), the
slave's season step, the master leg and its check. Real data (stage 20e, stage 17) read in place."""
import datetime
import unittest
from unittest import mock

from dualml.sync import SyncError, clubs, deals, gate, giro, layout, matches, steps, season, transplant, usertables
from tests import syncfake
from tests.test_sync_season import dump17, dump20, needs20

D = datetime.date
ROMA, WREXHAM, CAGLIARI = 0x001F4023, 0x05ED410F, 0x00500016
AGREEMENT_20E = (151994, 176879, 178371)
AGREEMENT_17 = (157850, 178091, 178092, 184567)
NAMES20 = ("e_M_0701", "e_S_0701", "e_S_0630_synced", "e_M_0701_snap_region", "e_S_0701_snap_region")


def codes(step):
    return [(f.code, f.kind) for f in step.verdict.findings]


class Real20eTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not all(dump20(n) is not None for n in NAMES20):
            raise unittest.SkipTest("stage-20 dumps not available")
        (cls.master, cls.slave, cls.base, cls.mreg, cls.sreg) = (dump20(n) for n in NAMES20)
        cls.carry = steps.season_carry_step(cls.master, cls.slave, ROMA, WREXHAM, cls.base)

    @classmethod
    def tearDownClass(cls):
        cls.master = cls.slave = cls.base = cls.mreg = cls.sreg = cls.carry = None

    def season(self, master=None, slave=None, **kw):
        return steps.season_step(self.master if master is None else master,
                                 self.slave if slave is None else slave, ROMA, WREXHAM, self.base,
                                 kw.get("mreg", self.mreg), kw.get("sreg", self.sreg), kw.get("deals", ()))

    # -- the carry --------------------------------------------------------------------------
    def test_the_carry_writes_the_three_departures_into_the_master(self):
        c = self.carry
        self.assertEqual((c.recipe, c.verdict.kind), (steps.SEASON_CARRY, gate.GO))
        self.assertIsNotNone(c.block)
        self.assertEqual(sorted(f.data[0] for f in c.verdict.findings if f.code == "market_carried"),
                         sorted(AGREEMENT_20E))
        for pid in AGREEMENT_20E:
            self.assertNotIn(pid, [p for _, p in clubs.squad(c.block, WREXHAM)])

    def test_after_the_carry_nothing_is_left_to_carry(self):
        self.assertEqual(season.departures(self.carry.block, self.slave, self.base, WREXHAM), ())
        again = steps.season_carry_step(self.carry.block, self.slave, ROMA, WREXHAM, self.base)
        self.assertEqual((again.recipe, again.block, again.verdict.kind), (steps.NONE, None, gate.GO))

    def test_the_carry_moves_only_the_departures_and_B_s_squad(self):
        out = syncfake.diff_ranges(self.master, self.carry.block)
        self.assertTrue(out)
        # nothing in the user's tail, the calendar or the date unit
        self.assertEqual([r for r in out if r[0] >= layout.TAIL[0] and r[1] <= layout.TAIL[1]], [])
        self.assertEqual(blockmap_date(self.carry.block), blockmap_date(self.master))

    def test_R1_chain_carry_then_transplant_the_players_do_not_come_back(self):
        """T13 review M1 / re-check R1: the 20e pair at 01/07, the carry first, then the season step:
        Ekomié, Cleworth and Aaron James are not in Wrexham's squad, and what the slave holds of them
        (its own user rows, status 0xC3) is left as the slave has it; without the carry the same step
        stops and never writes the lone 0xC3 row back."""
        step = self.season(master=self.carry.block)
        self.assertEqual((step.recipe, step.verdict.kind), (steps.SEASON_SLAVE, gate.GO), codes(step))
        self.assertIsNotNone(step.block)
        slots = {p: s for s, p in clubs.squad(self.master, WREXHAM)}
        for pid in AGREEMENT_20E:
            with self.subTest(pid):
                self.assertNotIn(pid, [p for _, p in clubs.squad(step.block, WREXHAM)])
                slot = slots[pid]
                self.assertEqual(usertables.rows_of(step.block, slot, pid),
                                 usertables.rows_of(self.slave, slot, pid))
        raw = self.season()
        self.assertEqual((raw.block, [c for c, _ in codes(raw)]), (None, ["season_carry_missing"]))
        self.assertEqual(raw.verdict.findings[0].data, AGREEMENT_20E)

    def test_the_season_step_is_the_transplant_of_the_carried_master(self):
        step = self.season(master=self.carry.block)
        want = transplant.season_slave(self.carry.block, self.slave, ROMA, WREXHAM, keep_b_players=False)
        self.assertEqual(step.block, bytes(want.block))
        self.assertIn(("season_received", gate.NOTE), codes(step))
        self.assertNotIn(("outside_overlay", gate.STOP), codes(step))

    # -- the stops, in order ----------------------------------------------------------------
    def test_a_region_missing_is_season_no_tables(self):
        step = self.season(master=self.carry.block, mreg=None)
        self.assertEqual((step.block, codes(step)), (None, [("season_no_tables", gate.STOP)]))

    def test_the_worlds_at_two_dates_are_season_past_meeting(self):
        later = dump20("e_M_first")
        if later is None:
            self.skipTest("e_M_first not available")
        step = self.season(master=later)
        self.assertEqual([c for c, _ in codes(step)], ["season_past_meeting"])
        self.assertIsNone(step.block)

    def test_promotions_that_differ_are_named(self):
        with mock.patch.object(season, "same_promotions", return_value=[0x11]):
            step = self.season(master=self.carry.block)
        self.assertEqual((step.block, [(f.code, f.data) for f in step.verdict.findings]),
                         (None, [("promotions_differ", (0x11,))]))

    def test_a_table_that_moved_is_named(self):
        with mock.patch.object(season.standings, "plan_copy",
                               return_value=[mock.Mock(verdict=season.standings.SKIP)]):
            step = self.season(master=self.carry.block)
        self.assertEqual([(f.code, f.data) for f in step.verdict.findings], [("season_tables_moved", (1,))])

    def test_m6_change_check_comes_after_the_sacked_check_and_before_the_transplant(self):
        sacked = bytearray(self.slave)
        sacked[layout.SPELL_SACKED_OFF] |= layout.SPELL_SACKED_BIT
        with mock.patch.object(season, "change_check", side_effect=AssertionError("read before sacked")):
            step = self.season(master=self.carry.block, slave=bytes(sacked))
        self.assertEqual([(f.code, f.data) for f in step.verdict.findings], [("sacked", ("slave",))])
        with mock.patch.object(transplant, "season_slave", side_effect=AssertionError("ran after a stop")):
            step = self.season(master=self.carry.block, mreg=None)
        self.assertEqual([c for c, _ in codes(step)], ["season_no_tables"])

    def test_a_coach_at_another_club_is_named_before_the_pair_check(self):
        other = bytearray(self.slave)
        syncfake.set_user(other, 0x040F40C6)
        step = self.season(master=self.carry.block, slave=bytes(other))
        self.assertEqual([(f.code, f.data) for f in step.verdict.findings],
                         [("coach_changed_club", ("slave", 0x040F40C6))])

    def test_a_relegated_club_is_named_and_nothing_is_written(self):
        """The case is read by `season.case_stops` (its own real-data tests); here: the step passes it
        on, before the comparison and before any transplant."""
        stop = gate.Finding("season_case_unseen", gate.STOP, ("slave", WREXHAM))
        with mock.patch.object(season, "case_stops", return_value=[stop]), \
                mock.patch.object(season, "change_check", side_effect=AssertionError("read after a case stop")):
            for step in (self.season(master=self.carry.block),
                         steps.season_carry_step(self.master, self.slave, ROMA, WREXHAM, self.base)):
                self.assertEqual((step.block, step.verdict.findings), (None, (stop,)))

    def test_a_play_off_club_ends_the_pair(self):
        with mock.patch.object(season, "playoffs_stop",
                               return_value=[gate.Finding("playoffs_not_covered", gate.STOP, ("slave",))]):
            step = self.season(master=self.carry.block)
        self.assertEqual([(f.code, f.data) for f in step.verdict.findings], [("playoffs_not_covered", ("slave",))])

    # -- T14 fix round, M1: the base is gone, the base date is kept ----------------------------
    def test_M1_no_base_the_carry_and_the_season_step_stop_and_write_nothing(self):
        """The 20e pair with equal squads (after the carry) and no base: the plan's relegation and
        league-case stops cannot be read, so nothing is written."""
        for name, step in (("carry", steps.season_carry_step(self.master, self.slave, ROMA, WREXHAM, None)),
                           ("season", self.season_no_base(self.carry.block))):
            with self.subTest(name):
                self.assertEqual((step.recipe, step.block is None, step.verdict.kind),
                                 (steps.NONE, True, gate.STOP))
                self.assertEqual(codes(step), [("season_base_unknown", gate.STOP)])

    def season_no_base(self, master):
        return steps.season_step(master, self.slave, ROMA, WREXHAM, None, self.mreg, self.sreg)

    def test_M1_no_base_row_3c_blocks_instead_of_offering_the_transplant(self):
        m = giro.next_move(self.carry.block, self.slave, ROMA, WREXHAM, None, base=None,
                           base_date=D(2027, 6, 30), season_change=True)
        self.assertEqual((m.world, m.reason, m.may_advance, m.blocked),
                         ("master", "", False, "season_base_unknown"))

    def test_a_june_loan_that_did_not_end_stops_and_one_that_ended_goes(self):
        loan = deals.Deal(number=3, kind=deals.LOAN_AB, date=D(2026, 12, 1), player=5003, fee=1,
                          months=6, loan_end=D(2027, 6, 30), state="done")
        with mock.patch.object(deals, "loan_state", return_value="not_ended"):
            step = self.season(master=self.carry.block, deals=[loan])
        self.assertEqual([(f.code, f.data) for f in step.verdict.findings],
                         [("loan_not_ended", (3, 5003, D(2027, 6, 30)))])
        with mock.patch.object(deals, "loan_state", return_value="ended"):
            step = self.season(master=self.carry.block, deals=[loan])
        self.assertIsNotNone(step.block)
        loan_other = deals.Deal(number=4, kind=deals.LOAN_AB, date=D(2026, 12, 1), player=5003, fee=1,
                                months=6, loan_end=D(2026, 12, 31), state="done")
        with mock.patch.object(deals, "loan_state", side_effect=AssertionError("another end")):
            self.assertIsNotNone(self.season(master=self.carry.block, deals=[loan_other]).block)

    def test_the_carry_refuses_more_than_the_agreement_players(self):
        # an AI move besides the agreements is not carried by this step
        real_diff = steps.aimoves.differences(self.master, self.slave, self.base, ROMA, WREXHAM)
        fake = real_diff.__class__(ai=(mock.Mock(),), market=real_diff.market, stops=(), notes=())
        with mock.patch.object(steps.aimoves, "differences", return_value=fake):
            step = steps.season_carry_step(self.master, self.slave, ROMA, WREXHAM, self.base)
        self.assertEqual(([c for c, _ in codes(step)], step.block), (["sync_error"], None))
        self.assertIn("agreement players", step.verdict.findings[0].data[0])

    def test_the_carry_waits_for_the_market_switch(self):
        with mock.patch.object(steps.proven, "B_MARKET", False):
            off = steps.season_carry_step(self.master, self.slave, ROMA, WREXHAM, self.base)
            on = steps.season_carry_step(self.master, self.slave, ROMA, WREXHAM, self.base,
                                         accept_b_market=True)
        self.assertEqual(([c for c, _ in codes(off)], off.block), (["b_market_not_proven"], None))
        self.assertIsNotNone(on.block)

    def test_minor_5_a_base_file_gone_the_date_kept(self):
        """T12 re-check minor 5: both worlds at 30/06, the base block gone but its date kept by the
        pair: the turn rule offers the master's change (the slave's sync was done and verified)."""
        m, s = dump20("e_M_0630"), dump20("e_S_0630_synced")
        if m is None:
            self.skipTest("e_M_0630 not available")
        digest = steps.overlay.club_digest(s, WREXHAM)
        move = giro.next_move(m, s, ROMA, WREXHAM, digest, base=None, base_date=D(2027, 6, 30))
        self.assertEqual((move.world, move.reason, move.blocked), ("master", "season_master_change", ""))

    def test_without_the_base_a_difference_in_B_s_squad_is_a_named_stop(self):
        """The transplant needs the base to tell the departures from the master AI's moves: with the base
        file gone, `season_base_unknown` (T14 fix round, M1), nothing written (the carry and the season
        step alike); `ai_move_no_base` stays the squad rule's own stop."""
        for step in (steps.season_carry_step(self.master, self.slave, ROMA, WREXHAM, None),
                     self.season_with_no_base()):
            self.assertEqual((step.block, [c for c, _ in codes(step)]), (None, ["season_base_unknown"]))
        self.assertEqual([f.code for f in season.squad_change(self.master, self.slave, None, WREXHAM)[1]],
                         ["ai_move_no_base"])

    def season_with_no_base(self):
        return steps.season_step(self.master, self.slave, ROMA, WREXHAM, None, self.mreg, self.sreg)

    def test_the_carry_needs_one_date(self):
        later = dump20("e_M_first")
        if later is None:
            self.skipTest("e_M_first not available")
        step = steps.season_carry_step(later, self.slave, ROMA, WREXHAM, self.base)
        self.assertIsNone(step.block)
        self.assertEqual(step.verdict.kind, gate.STOP)

    # -- the turn rule offers them in order -------------------------------------------------
    def move(self, master, slave, **kw):
        return giro.next_move(master, slave, ROMA, WREXHAM, None, base=self.base, season_change=True, **kw)

    def test_the_turn_rule_offers_the_carry_then_the_transplant(self):
        first = self.move(self.master, self.slave)
        self.assertEqual((first.world, first.reason, first.may_advance, first.blocked),
                         ("master", "season_carry", False, ""))
        after = self.move(self.carry.block, self.slave)
        self.assertEqual((after.world, after.reason, after.blocked), ("slave", "season_transplant", ""))

    def test_with_the_switch_off_the_carry_is_never_offered(self):
        m = giro.next_move(self.master, self.slave, ROMA, WREXHAM, None, base=self.base, season_change=False)
        self.assertEqual((m.reason, m.blocked), ("", "season_change_unproven"))

    def test_the_turn_rule_names_the_cases_of_task_18a_before_any_write(self):
        """Behind the switch: a coach at another club, a play-off club, a relegation at the change."""
        other = bytearray(self.slave)
        syncfake.set_user(other, 0x040F40C6)
        m = giro.next_move(self.master, bytes(other), ROMA, WREXHAM, None, base=self.base, season_change=True)
        self.assertEqual((m.world, m.may_advance, m.blocked, m.data), ("master", False, "coach_changed_club",
                                                                       ("slave", 0x040F40C6)))
        with self.assertRaises(SyncError):                      # switch off: the old plain error stands
            giro.next_move(self.master, bytes(other), ROMA, WREXHAM, None, base=self.base, season_change=False)
        po = [gate.Finding("playoffs_not_covered", gate.STOP, ("master",))]
        with mock.patch.object(season, "playoffs_stop", return_value=po) as called:
            m = giro.next_move(self.master, self.slave, ROMA, WREXHAM, None, base=self.base, season_change=True)
            self.assertEqual((m.blocked, m.data), ("playoffs_not_covered", ("master",)))
            # R190 (T14 fix round, M2): the play-off stop is read only, it applies with the switch off too
            m = giro.next_move(self.master, self.slave, ROMA, WREXHAM, None, base=self.base, season_change=False)
            self.assertEqual((m.blocked, m.data), ("playoffs_not_covered", ("master",)))
        down = [gate.Finding("season_case_unseen", gate.STOP, ("slave", WREXHAM))]
        with mock.patch.object(season, "case_stops", return_value=down):
            m = giro.next_move(self.master, self.slave, ROMA, WREXHAM, None, base=self.base, season_change=True)
            self.assertEqual((m.world, m.blocked, m.data), ("master", "season_case_unseen", ("slave", WREXHAM)))
            m = giro.next_move(self.master, self.slave, ROMA, WREXHAM, None, base=self.base, season_change=False)
            self.assertEqual(m.blocked, "season_change_unproven")

    def test_a_slave_sacked_is_still_the_first_stop_with_the_switch_on(self):
        sacked = bytearray(self.slave)
        sacked[layout.SPELL_SACKED_OFF] |= layout.SPELL_SACKED_BIT
        m = giro.next_move(self.master, bytes(sacked), ROMA, WREXHAM, None, base=self.base, season_change=True)
        self.assertEqual((m.blocked, m.data), ("sacked", ("slave",)))


def codes_of(step):
    return [c for c, _ in codes(step)]


def blockmap_date(block):
    from dualml import blockmap
    return blockmap.current_date(block)


class Real17Test(unittest.TestCase):
    """The same-league pair of stage 17 (Roma + Cagliari): four agreement players."""

    @classmethod
    def setUpClass(cls):
        names = ("M_first_block", "S_first_block", "s18_0630_synced_written", "M_first_region", "S_first_region")
        if not all(dump17(n) is not None for n in names):
            raise unittest.SkipTest("stage-17 dumps not available")
        (cls.master, cls.slave, cls.base, cls.mreg, cls.sreg) = (dump17(n) for n in names)

    @classmethod
    def tearDownClass(cls):
        cls.master = cls.slave = cls.base = cls.mreg = cls.sreg = None

    def test_the_four_agreement_players_are_carried_and_the_season_step_goes(self):
        pisilli = deals.Deal(number=1, kind=deals.LOAN_AB, date=D(2026, 12, 1), player=160615, fee=1,
                             months=6, loan_end=D(2027, 6, 30), state="done")
        # without the June loan explained: Pisilli is the stop `user_clubs_deal` (T14 fix round, n4)
        bare = steps.season_carry_step(self.master, self.slave, ROMA, CAGLIARI, self.base)
        self.assertEqual((bare.block is None, bare.verdict.kind, [f.code for f in bare.verdict.findings]),
                         (True, gate.STOP, ["user_clubs_deal"]))
        carry = steps.season_carry_step(self.master, self.slave, ROMA, CAGLIARI, self.base, [pisilli])
        self.assertEqual((carry.recipe, carry.verdict.kind), (steps.SEASON_CARRY, gate.GO), codes(carry))
        self.assertEqual(sorted(f.data[0] for f in carry.verdict.findings if f.code == "market_carried"),
                         sorted(AGREEMENT_17))
        step = steps.season_step(carry.block, self.slave, ROMA, CAGLIARI, self.base, self.mreg, self.sreg, [pisilli])
        self.assertEqual((step.recipe, step.verdict.kind), (steps.SEASON_SLAVE, gate.GO), codes(step))
        for pid in AGREEMENT_17:
            self.assertNotIn(pid, [p for _, p in clubs.squad(step.block, CAGLIARI)])

    def test_without_the_carry_the_season_step_stops(self):
        step = steps.season_step(self.master, self.slave, ROMA, CAGLIARI, self.base, self.mreg, self.sreg)
        self.assertEqual((step.block, codes_of(step)), (None, ["season_carry_missing"]))


class SeasonRefusedTest(unittest.TestCase):
    def test_the_refusals_of_the_master_leg_are_named_stops(self):
        err = transplant.SeasonRefused("season_not_masters_draw", (WREXHAM, 0x11), "x")
        found = gate.sync_error(err)
        self.assertEqual((found.code, found.kind, found.data), ("season_not_masters_draw", gate.STOP, (WREXHAM, 0x11)))
        plain = gate.sync_error(SyncError("boom"))
        self.assertEqual((plain.code, plain.data), ("sync_error", ("boom",)))


@unittest.skipUnless(dump20("f_M_0701_s1m_pre") is not None and dump20("f_S_ssn_reload") is not None,
                     "stage-20f dumps not available")
class MasterLegTest(unittest.TestCase):
    def setUp(self):
        self.master, self.slave = dump20("f_M_0701_s1m_pre"), dump20("f_S_ssn_reload")
        self.written = dump20("f_M_0701_s1m_written")

    def test_the_master_leg_is_the_block_the_game_took(self):
        step = steps.season_master_step(self.master, self.slave, ROMA, WREXHAM)
        self.assertEqual((step.recipe, step.verdict.kind), (steps.SEASON_MASTER, gate.GO), codes(step))
        self.assertEqual(step.block, self.written)

    def test_league_check_passes_on_the_reloaded_master_and_names_the_failure(self):
        reload_m = dump20("f_M_ssn_reload")
        self.assertEqual(steps.league_check(reload_m, self.slave, WREXHAM), [])
        found = steps.league_check(self.master, self.slave, WREXHAM)
        self.assertEqual([(f.code, f.kind) for f in found], [("league_not_equal", gate.STOP)])
        self.assertEqual(found[0].data, (matches.league_of(self.slave, WREXHAM),))

    def test_league_check_needs_bytes_not_only_pairings(self):
        with mock.patch.object(season, "league_equal", return_value=True), \
                mock.patch.object(season, "league_bytes_equal", return_value=False):
            found = steps.league_check(dump20("f_M_ssn_reload"), self.slave, WREXHAM)
        self.assertEqual([f.code for f in found], ["league_not_equal"])

    def test_master_leg_refused_when_the_master_moved_past_the_block_date(self):
        later = dump20("e_M_first")
        if later is None:
            self.skipTest("e_M_first not available")
        step = steps.season_master_step(later, self.slave, ROMA, WREXHAM)
        self.assertEqual((step.recipe, step.block, step.verdict.kind), (steps.SEASON_MASTER, None, gate.STOP))

    def test_the_master_leg_is_for_different_leagues_only(self):
        """A pair in one league never has a master leg: the step stops, nothing written."""
        m, s = dump17("M_first_block"), dump17("S_first_block")
        if m is None or s is None:
            self.skipTest("stage-17 dumps not available")
        step = steps.season_master_step(m, s, ROMA, CAGLIARI)
        self.assertEqual((step.block, step.verdict.kind), (None, gate.STOP))

    def test_a_wrong_source_is_a_named_stop_not_a_write(self):
        own = dump20("f_S_0701_ssn_pre")             # the slave's own draw
        step = steps.season_master_step(self.master, own, ROMA, WREXHAM)
        self.assertEqual((step.block, codes_of(step)), (None, ["season_not_masters_draw"]))


if __name__ == "__main__":
    unittest.main()
