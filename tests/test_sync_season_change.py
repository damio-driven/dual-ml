"""Phase 4, Task 17 (T13): the season-change transplant (pure), the comparison before it, club B's
squad at the change. Golden chain on the stage-20 pair, the stage-17 same-league pair and the stage-13
T3 case; real data read in place from the spike folder; synthetic cases; the objective table."""
import datetime
import hashlib
import struct
import unittest
from unittest import mock

from dualml import blockmap
from dualml.sync import (SyncError, clubs, gate, layout, matches, order, overlay, season,
                         standings, transplant, usertables, verify)
from tests import golden, syncfake
from tests.test_sync_season import dump17, dump20, needs20
from tests.test_sync_turns import real_spike_dir

D = datetime.date
ROMA, WREXHAM = 0x001F4023, 0x05ED410F          # stage 20: club A, club B (Premier League 0x11)
CAGLIARI = 0x00500016                           # stage 17: club B, same league as Roma
PREMIER = 0x11
OBJECTIVES = (0x1818430, 0x1818430 + 99 * 0x2C)   # objtab: 99 rows of 0x2C bytes


def diff_report(x: bytes, y: bytes, limit: int = 12) -> str:
    """The first differing ranges of two blocks, for a failure message (BLOCKED, never excused)."""
    ranges = syncfake.diff_ranges(x, y)
    return "%d differing ranges, %d bytes, first: %s" % (
        len(ranges), sum(hi - lo for lo, hi in ranges),
        ", ".join("0x%X-0x%X" % r for r in ranges[:limit]))


def merged(ranges, gap: int = 16):
    """The ranges the spike's tools wrote: merged when at most `gap` bytes apart (`caldump.merge`)."""
    out = []
    for lo, hi in ranges:
        if out and lo - out[-1][1] <= gap:
            out[-1] = (out[-1][0], hi)
        else:
            out.append((lo, hi))
    return out


def needs(*case_ids):
    return unittest.skipUnless(all(golden.available(c) for c in case_ids),
                               "golden cases %s not available" % (case_ids,))


class SeasonWorldTest(unittest.TestCase):
    """`season_w_s20`: different leagues, R = 36 (the written block of stage 20f-1)."""

    @classmethod
    def setUpClass(cls):
        if not golden.available("season_w_s20"):
            raise unittest.SkipTest("golden case season_w_s20 not available")
        c = golden.case("season_w_s20")
        cls.case = c
        cls.master, cls.live = golden.load(c["master"]), golden.load(c["live_before"])
        cls.written, cls.reloaded = golden.load(c["written"]), golden.load(c["reloaded"])
        cls.result = transplant.season_slave(cls.master, cls.live, c["a"], c["b"])

    @classmethod
    def tearDownClass(cls):
        cls.master = cls.live = cls.written = cls.reloaded = cls.result = None

    def test_the_block_is_the_written_block_byte_for_byte(self):
        self.assertEqual(bytes(self.result.block), self.written,
                         diff_report(bytes(self.result.block), self.written))

    def test_what_the_recipe_reports(self):
        r = self.result
        self.assertEqual((r.league, r.same_league, r.reordered, r.list_swapped),
                         (PREMIER, False, 36, True))
        self.assertEqual(r.daycal_changed, 1)          # measured: the entry the new season replaces

    def test_the_pair_of_the_case(self):
        self.assertEqual((self.case["a"], self.case["b"]), (ROMA, WREXHAM))
        self.assertEqual(blockmap.current_date(self.master), D(2027, 7, 1))
        self.assertEqual(blockmap.current_date(self.live), D(2027, 7, 1))

    def test_the_reload_differs_only_by_what_the_game_recomputes(self):
        """The written block and its reload: `+0x113` of players and the pointer (T11)."""
        self.assertEqual(verify.unexpected_after_reload(self.written, self.reloaded), [])

    def test_inputs_are_never_mutated(self):
        before = hashlib.sha256(self.live).hexdigest(), hashlib.sha256(self.master).hexdigest()
        transplant.season_slave(self.master, self.live, ROMA, WREXHAM)
        self.assertEqual((hashlib.sha256(self.live).hexdigest(), hashlib.sha256(self.master).hexdigest()),
                         before)

    def test_the_live_pointer_is_never_written(self):
        lo, hi = layout.POINTER
        self.assertEqual(bytes(self.result.block[lo:hi]), self.live[lo:hi])

    def test_the_slaves_objective_table_is_kept(self):
        """R142: the master's table is never taken (the table is in the tail the overlay keeps)."""
        lo, hi = OBJECTIVES
        self.assertEqual(bytes(self.result.block[lo:hi]), self.live[lo:hi])
        self.assertNotEqual(self.master[lo:hi], self.live[lo:hi], "the two worlds' tables are equal: "
                            "the case cannot tell the slave's from the master's")

    def test_wrexham_is_first_in_every_matchday_and_in_the_order_list(self):
        block = bytes(self.result.block)
        for md in matches.league_matchdays(block, PREMIER):
            mine = [f for f in md.fixtures if WREXHAM in (f.home, f.away)]
            self.assertEqual(mine[0].position, 0)
        lo = order.list_off(block, PREMIER)
        self.assertEqual(struct.unpack_from("<I", block, lo)[0], WREXHAM)

    def test_the_day_calendar_rebuild_changes_nothing_more(self):
        out = bytearray(self.result.block)
        self.assertEqual(overlay.rebuild_daycal(out, WREXHAM), 0)


class SeasonMasterTest(unittest.TestCase):
    """`season_master_s20`: the master leg of stage 20f-1b (S1m): 146 ranges, 1,408 bytes, no player."""

    @classmethod
    def setUpClass(cls):
        if not golden.available("season_master_s20"):
            raise unittest.SkipTest("golden case season_master_s20 not available")
        c = golden.case("season_master_s20")
        cls.case = c
        cls.live, cls.season = golden.load(c["live_before"]), golden.load(c["season_block"])
        cls.written, cls.reloaded = golden.load(c["written"]), golden.load(c["reloaded"])
        cls.out = transplant.season_master(cls.live, cls.season, c["a"], c["b"])

    @classmethod
    def tearDownClass(cls):
        cls.live = cls.season = cls.written = cls.reloaded = cls.out = None

    def test_the_block_is_the_written_block_byte_for_byte(self):
        self.assertEqual(bytes(self.out), self.written, diff_report(bytes(self.out), self.written))

    def test_146_ranges_1408_bytes_and_no_player(self):
        ranges = merged(syncfake.diff_ranges(self.live, bytes(self.out)))
        self.assertEqual((len(ranges), sum(hi - lo for lo, hi in ranges)), (146, 1408))
        # a range may start inside the league: none touches a player record or a squad part
        for lo, hi in ranges:
            self.assertTrue(self.in_league(lo, hi), "0x%X-0x%X outside the league's own bytes" % (lo, hi))

    def in_league(self, lo, hi):
        array, details = order.league_ranges(self.season, PREMIER)
        olo = order.list_off(self.season, PREMIER)
        return any(a <= lo and hi <= b for a, b in (array, details, (olo, olo + 20 * layout.ORDER_TOKEN)))

    def test_the_reload_differs_only_by_the_pointer(self):
        self.assertEqual(verify.unexpected_after_reload(bytes(self.out), self.reloaded), [])

    def test_the_league_is_then_the_slaves_in_every_byte_that_counts(self):
        self.assertTrue(season.league_bytes_equal(bytes(self.out), self.season, PREMIER))
        self.assertFalse(season.league_bytes_equal(self.live, self.season, PREMIER))

    def test_the_master_leg_refuses_a_master_past_the_season_blocks_date(self):
        later = bytearray(self.live)
        syncfake.set_date(later, D(2027, 7, 16))
        with self.assertRaises(SyncError):
            transplant.season_master(bytes(later), self.season, ROMA, WREXHAM)
        earlier = bytearray(self.live)
        syncfake.set_date(earlier, D(2027, 6, 30))
        with self.assertRaises(SyncError):
            transplant.season_master(bytes(earlier), self.season, ROMA, WREXHAM)

    def test_T13_review_S1_the_slaves_own_pre_write_draw_is_refused(self):
        """T13 review S1: the slave's block before the write holds its own draw (Wrexham - Man City),
        not the master's, B first. As the source it must stop (owner's Q1 = A: the master's calendar)."""
        if not golden.available("season_w_s20"):
            self.skipTest("golden case season_w_s20 not available")
        own_draw = golden.load(golden.case("season_w_s20")["live_before"])
        self.assertFalse(season.league_bytes_equal(self.out, own_draw, PREMIER))   # the probe can fail
        with self.assertRaises(SyncError):
            transplant.season_master(self.live, own_draw, ROMA, WREXHAM)

    def test_T13_review_S1_the_expected_league_is_the_masters_own_draw_reordered(self):
        """The guard changes no golden: the master's league, B first, equals the written source."""
        world = order.reorder(self.live, PREMIER, WREXHAM)
        expected = bytearray(world)
        transplant._swap_in_list(expected, PREMIER, int.from_bytes(
            expected[order.list_off(bytes(expected), PREMIER):][:4], "little"), WREXHAM)
        self.assertTrue(season.league_bytes_equal(bytes(expected), self.season, PREMIER))


class LeagueEqualRealTest(unittest.TestCase):
    @needs("season_w_s20", "season_master_s20")
    def test_the_reloaded_master_holds_the_slaves_league(self):
        c = golden.case("season_master_s20")
        master, slave = golden.load(c["reloaded"]), golden.load("s20_f_S_ssn_tab")
        self.assertTrue(season.league_bytes_equal(master, slave, PREMIER))
        self.assertTrue(season.league_equal(master, slave, WREXHAM))     # the turn rule's own test

    @needs("season_w_s20")
    def test_the_masters_draw_is_not_the_slaves_before_the_leg(self):
        c = golden.case("season_w_s20")
        self.assertFalse(season.league_bytes_equal(golden.load(c["master"]), golden.load(c["written"]),
                                                   PREMIER))


class SameLeagueGoldenTest(unittest.TestCase):
    """`season_t1_s17`: Roma + Cagliari, Serie A, written at 10/07/2027 (stage 17 section 2.4)."""

    @classmethod
    def setUpClass(cls):
        if not golden.available("season_t1_s17"):
            raise unittest.SkipTest("golden case season_t1_s17 not available")
        c = golden.case("season_t1_s17")
        cls.case = c
        cls.master, cls.live = golden.load(c["master"]), golden.load(c["live_before"])
        cls.written, cls.reloaded = golden.load(c["written"]), golden.load(c["reloaded"])
        cls.result = transplant.season_slave(cls.master, cls.live, c["a"], c["b"])

    @classmethod
    def tearDownClass(cls):
        cls.master = cls.live = cls.written = cls.reloaded = cls.result = None

    def test_what_the_recipe_reports(self):
        r = self.result
        self.assertEqual((r.league, r.same_league, r.reordered, r.list_swapped), (0x12, True, 36, True))

    def test_the_block_is_the_written_block_outside_the_day_calendar(self):
        """Everything outside the day calendar byte for byte; the calendar itself equals the tool's
        too, entry for entry (the test below: 0 entries differ)."""
        out = bytes(self.result.block)
        cal = (layout.DAYCAL_OFF, layout.DAYCAL_OFF + layout.DAYCAL_COUNT * layout.DAYCAL_ENTRY)
        rest = [r for r in syncfake.diff_ranges(out, self.written) if not (cal[0] <= r[0] < cal[1])]
        self.assertEqual(rest, [], "BLOCKED: bytes outside the day calendar differ: %s"
                         % diff_report(out, self.written))

    def test_the_day_calendar_against_the_tools_is_reported_never_excused(self):
        """The plan wants the day calendar equal now (Task 3b follows the game). What the data say:
        the entries that differ from the tool's, by index."""
        out = bytes(self.result.block)
        entry = layout.DAYCAL_ENTRY
        differing = [i for i in range(layout.DAYCAL_COUNT)
                     if out[layout.DAYCAL_OFF + i * entry:layout.DAYCAL_OFF + (i + 1) * entry]
                     != self.written[layout.DAYCAL_OFF + i * entry:layout.DAYCAL_OFF + (i + 1) * entry]]
        self.assertEqual(differing, self.expected_daycal_differences, "day calendar entries that differ")

    expected_daycal_differences = []

    def test_the_written_block_against_its_reload(self):
        self.assertEqual(verify.unexpected_after_reload(self.written, self.reloaded), [])

    def test_the_list_has_cagliari_first(self):
        lo = order.list_off(bytes(self.result.block), 0x12)
        self.assertEqual(struct.unpack_from("<I", bytes(self.result.block), lo)[0], CAGLIARI)


class SkippedChangeGoldenTest(unittest.TestCase):
    """`season_t3_s13`: the slave jumped from 23/06 across the change (stage 13 section 2.3)."""

    # the nine time-state ranges of `tmtransplant.TIMESTATE` (sec 1.9.5): the spike wrote them with
    # `--timestate`; the product never does, so they are read here only to be left out
    TIMESTATE = [(0x1674DA4, 0x1674DA7), (0x178948A, 0x178948C), (0x17894A8, 0x17894A9),
                 (0x17894C2, 0x17894C4), (0x1789518, 0x1789519), (0x1795D50, 0x1795D51),
                 (0x1795DCC, 0x1795DCD), (0x182447D, 0x182447F), (0x1872AB7, 0x1872AC0)]

    @classmethod
    def setUpClass(cls):
        if not golden.available("season_t3_s13"):
            raise unittest.SkipTest("golden case season_t3_s13 not available")
        c = golden.case("season_t3_s13")
        cls.case = c
        cls.master, cls.live, cls.written = (golden.load(c[k]) for k in ("master", "live_before", "written"))

    @classmethod
    def tearDownClass(cls):
        cls.master = cls.live = cls.written = None

    def test_refused_without_the_flag(self):
        with self.assertRaises(SyncError):
            transplant.season_slave(self.master, self.live, self.case["a"], self.case["b"])

    def test_the_block_is_the_written_block_outside_the_time_state(self):
        r = transplant.season_slave(self.master, self.live, self.case["a"], self.case["b"],
                                    allow_skipped_change=True)
        rest = [x for x in syncfake.diff_ranges(bytes(r.block), self.written)
                if not any(lo <= x[0] and x[1] <= hi for lo, hi in self.TIMESTATE)]
        self.assertEqual(rest, [], diff_report(bytes(r.block), self.written))
        self.assertEqual((r.reordered, r.list_swapped, r.same_league), (0, False, False))
        out = bytearray(r.block)
        self.assertEqual(overlay.rebuild_daycal(out, self.case["b"]), 0)


class TableCopyRegionTest(unittest.TestCase):
    """The table copy at the change: the region goldens of stages 17 and 20."""

    def check(self, case_id, verdicts):
        c = golden.case(case_id)
        master, live, written = (golden.load(c[k]) for k in ("master", "live_before", "written"))
        out, kept = standings.copy_tables(master, live)
        self.assertEqual(bytes(out), written)
        counts = {}
        for v in standings.plan_copy(master, live):
            counts[v.verdict] = counts.get(v.verdict, 0) + 1
        self.assertEqual(counts, verdicts)
        return master, live, out

    @needs("tables_change_s20")
    def test_stage_20_copy_24_same_162(self):
        master, live, out = self.check("tables_change_s20", {"copy": 24, "same": 162})
        self.assertTrue(any(v.verdict == standings.COPY for v in standings.plan_copy(master, live)))

    @needs("tables_change_s17")
    def test_stage_17_copy_23_same_163_with_serie_a_2027(self):
        master, live, out = self.check("tables_change_s17", {"copy": 23, "same": 163})
        copied = {v.index for v in standings.plan_copy(master, live) if v.verdict == standings.COPY}
        self.assertIn(128, copied)                       # Serie A 2027

    @needs("tables_change_s20")
    def test_the_table_copy_never_reaches_the_objective_table(self):
        """R142: the objective table is in the block's tail, the copy writes a region of its own."""
        c = golden.case("tables_change_s20")
        master, live = golden.load(c["master"]), golden.load(c["live_before"])
        out, _ = standings.copy_tables(master, live)
        self.assertEqual(len(out), len(live))
        self.assertLess(len(live), OBJECTIVES[0])        # the table's offsets are past the region
        # the copy changes the whole blocks of the plan and nothing else
        plan = {v.index for v in standings.plan_copy(master, live) if v.verdict == standings.COPY}
        for lo, hi in syncfake.diff_ranges(bytes(live), bytes(out)):
            k = (lo - layout.TABLE_BLOCK_OFF) // layout.TABLE_BLOCK_STRIDE
            self.assertIn(k, plan)


# --- real data: stage 20e (different leagues), stage 17 (same league, shape J) ---

QUALIFIER_TIES = (0x402, 0x802, 0xC02, 0x1002, 0x1402, 0x1802, 0x1C02, 0x2002)
AGREEMENT_20E = (151994, 176879, 178371)           # Wrexham's three agreement players (stage 20e)
AGREEMENT_17 = (157850, 178091, 178092, 184567)    # Kofler, Trepy, Sulev, Akarakiri (stage 17)


def all_comps(block):
    return sorted({m.comp for m in matches.matchdays(block)})


class Stage20RealTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        names = ("e_M_0701", "e_S_0701", "e_S_0630_synced", "e_M_0701_snap_region", "e_S_0701_snap_region")
        if not all(dump20(n) is not None for n in names):
            raise unittest.SkipTest("stage-20 dumps not available")
        (cls.master, cls.slave, cls.base, cls.master_region, cls.slave_region) = (dump20(n) for n in names)

    @classmethod
    def tearDownClass(cls):
        cls.master = cls.slave = cls.base = cls.master_region = cls.slave_region = None

    def test_league_comps_leaves_out_the_qualifier_ties(self):
        leagues = season.league_comps(self.master)
        for tie in QUALIFIER_TIES:
            self.assertIn(tie, all_comps(self.master))
            self.assertNotIn(tie, leagues)
        self.assertEqual(len(all_comps(self.master)), 99)
        self.assertEqual(len(leagues), 21)
        self.assertLessEqual({0x11, 0x12, 0x13, 0x14, 0x4F, 0x50, 0x51, 0x52}, set(leagues))
        self.assertEqual(season.league_comps(self.slave), leagues)

    def test_the_eight_ties_are_the_only_member_sets_that_differ(self):
        """Why the filter: all 99 competitions, the ties differ between the worlds (91 agree)."""
        self.assertEqual(season.same_promotions(self.master, self.slave, all_comps(self.master)),
                         list(QUALIFIER_TIES))
        self.assertEqual(season.same_promotions(self.master, self.slave,
                                                season.league_comps(self.master)), [])

    def test_the_comparison_holds(self):
        self.assertEqual(season.change_check(self.master, self.slave, self.master_region,
                                             self.slave_region, season.league_comps(self.master)), [])

    def test_squad_change_gives_the_three_agreement_players(self):
        self.assertEqual(season.squad_change(self.master, self.slave, self.base, WREXHAM),
                         (AGREEMENT_20E, ()))

    def test_squad_change_without_a_base_stops(self):
        agreed, stops = season.squad_change(self.master, self.slave, None, WREXHAM)
        self.assertEqual((agreed, [(f.code, f.data) for f in stops]), ((), [("ai_move_no_base", (3,))]))

    def test_the_day_calendar_rebuild_changes_nothing_on_the_games_own_worlds(self):
        for name, block, club in (("e_M_0701", self.master, ROMA), ("e_S_0701", self.slave, WREXHAM)):
            with self.subTest(name):
                out = bytearray(block)
                self.assertEqual(overlay.rebuild_daycal(out, club), 0)

    def test_the_day_calendar_rebuild_changes_nothing_on_the_2028_summer_world(self):
        block = dump20("f_S_0827")
        if block is None:
            self.skipTest("f_S_0827 not available")
        self.assertEqual(overlay.rebuild_daycal(bytearray(block), WREXHAM), 0)

    def test_no_qualifier_header_bytes_are_at_stake_at_the_change(self):
        """T11 (h6): the 0x29-family records the game's load rewrites do not exist yet at 01/07."""
        for block in (self.master, self.slave):
            self.assertEqual([d.number for d in matches.details(block) if d.comp & 0xFF == 0x29], [])

    def test_a_world_that_moved_is_a_named_stop_not_a_sync_error(self):
        later = dump20("e_M_first")
        if later is None:
            self.skipTest("e_M_first not available")
        found = season.change_check(self.master, later, self.master_region, self.slave_region, ())
        self.assertEqual([(f.code, f.kind) for f in found], [("season_past_meeting", gate.STOP)])
        self.assertEqual(found[0].data, (blockmap.current_date(later), blockmap.current_date(self.master)))

    def test_the_objective_table_of_the_result_is_the_live_slaves(self):
        """R142, on the stage-20e pair itself: the slave's table survives, the master's is not taken."""
        r = transplant.season_slave(self.master, self.slave, ROMA, WREXHAM)
        lo, hi = OBJECTIVES
        self.assertEqual(bytes(r.block[lo:hi]), self.slave[lo:hi])
        self.assertNotEqual(self.master[lo:hi], self.slave[lo:hi])

    def test_league_levels_follow_the_clubs_that_moved(self):
        """`LEAGUE_LEVEL`, read from the dumps: the clubs that went down were the last of the higher
        league's final table, the clubs that came up the first (e_M_0630 -> e_M_0701)."""
        before, after = dump20("e_M_0630"), self.master
        if before is None:
            self.skipTest("e_M_0630 not available")
        for upper, lower in ((0x11, 0x4F), (0x12, 0x52), (0x13, 0x50), (0x14, 0x51)):
            self.assertEqual((layout.LEAGUE_LEVEL[upper], layout.LEAGUE_LEVEL[lower]), (1, 2))
            table = clubs.computed_table(before, upper)
            ranked = sorted(table, key=lambda k: (-table[k].points,
                                                  -(table[k].goals_for - table[k].goals_against)))
            down = [k for k in ranked if matches.league_of(after, k) == lower]
            self.assertGreaterEqual(len(down), 2)
            self.assertEqual(sorted(ranked.index(k) for k in down),
                             list(range(len(ranked) - len(down), len(ranked))))
        self.assertEqual(set(layout.LEAGUE_LEVEL), {0x11, 0x12, 0x13, 0x14, 0x4F, 0x50, 0x51, 0x52})

    def test_T13_review_M1_PRESENT_FACT_row_1_players_come_back_with_a_0xC3_row_only(self):
        """T13 review M1, the fact as it is TODAY (R187 (c) is not built yet): the three agreement
        players left Wrexham in the slave at its own change (squad_change row 1); `season_slave` puts
        them back into B's squad, and in the slave's user tables each holds ONE row, the status 0xC3
        (STATUS_LEFT), where in the 30/06 base each held 11 rows and status 0xC0.
        T14 FLIPS THIS TEST when R187 (c) is built (the departure is carried into the master before
        the transplant, so that row 1 never fires): then they are not in the result's squad, or hold
        their own rows; change the assertions to that, do not delete them."""
        agreed, _ = season.squad_change(self.master, self.slave, self.base, WREXHAM)
        self.assertEqual(agreed, AGREEMENT_20E)
        result = bytes(transplant.season_slave(self.master, self.slave, ROMA, WREXHAM).block)
        for pid in agreed:
            with self.subTest(pid):
                self.assertNotIn(pid, [p for _, p in clubs.squad(self.slave, WREXHAM)])
                (slot,) = [sl for sl, p in clubs.squad(self.base, WREXHAM) if p == pid]
                self.assertEqual(len(usertables.rows_of(self.base, slot, pid)), 11)
                self.assertEqual(usertables.status_of(self.base, slot, pid), [0xC0])     # 0xC0: in the squad, no move
                (back,) = [sl for sl, p in clubs.squad(result, WREXHAM) if p == pid]
                self.assertEqual(len(usertables.rows_of(result, back, pid)), 1)
                self.assertEqual(usertables.status_of(result, back, pid), [layout.STATUS_LEFT])

    def test_T14_n1_one_recipe_puts_b_at_entry_0_of_the_list(self):
        """T13 re-check n1: `transplant._b_to_entry_0` is the one place the 'B at entry 0' swap is
        written; it changes the list once (second call False) and moves nothing else."""
        out = bytearray(self.master)
        before = struct.unpack_from("<I", out, order.list_off(self.master, PREMIER))[0]
        self.assertNotEqual(before, WREXHAM)
        self.assertTrue(transplant._b_to_entry_0(out, PREMIER, WREXHAM))
        self.assertEqual(struct.unpack_from("<I", out, order.list_off(bytes(out), PREMIER))[0], WREXHAM)
        self.assertFalse(transplant._b_to_entry_0(out, PREMIER, WREXHAM))
        lo = order.list_off(self.master, PREMIER)
        n = len(order.members(self.master, PREMIER))
        self.assertEqual(syncfake.diff_ranges(self.master, bytes(out)) and
                         [r for r in syncfake.diff_ranges(self.master, bytes(out))
                          if not (lo <= r[0] and r[1] <= lo + 4 * n)], [])

    def test_T13_review_S2_club_b_staying_in_the_championship_0x4F_at_01_07(self):
        """T13 review S2, offline on the master's own 01/07 world: a pair whose B plays the English
        Championship (0x4F, 46 matchdays, 24 clubs), as the owner's Wrexham does if it stays down.
        The slave is the master's block with another user (a stand-in: only the league recipe is
        looked at). Never written on the game (S5/S6 must show it)."""
        champ = 0x4F
        lo = order.list_off(self.master, champ)
        members = list(struct.unpack_from("<24I", self.master, lo))
        self.assertEqual((len(order.members(self.master, champ)), len(matches.league_matchdays(
            self.master, champ))), (24, 46))
        b = members[5]
        slave = bytearray(self.master)
        syncfake.set_user(slave, b)
        r = transplant.season_slave(self.master, bytes(slave), ROMA, b)
        block = bytes(r.block)
        first = [md for md in matches.league_matchdays(self.master, champ)
                 if not any(f.position == 0 and b in (f.home, f.away) for f in md.fixtures)]
        self.assertEqual((r.league, r.same_league, r.reordered, r.list_swapped),
                         (champ, False, len(first), True))
        self.assertGreater(r.reordered, 0)
        for md in matches.league_matchdays(block, champ):
            mine = [f for f in md.fixtures if b in (f.home, f.away)]
            self.assertEqual(mine[0].position, 0)
        for old, new in zip(matches.league_matchdays(self.master, champ),
                            matches.league_matchdays(block, champ)):
            self.assertEqual(sorted((f.home, f.away) for f in old.fixtures),
                             sorted((f.home, f.away) for f in new.fixtures))
        tokens = list(struct.unpack_from("<24I", block, order.list_off(block, champ)))
        self.assertEqual(tokens[0], b)
        self.assertEqual(sorted(tokens), sorted(members))
        self.assertEqual(tokens[5], members[0])                  # B and entry 0 swapped, no other entry
        self.assertEqual([t for i, t in enumerate(tokens) if i not in (0, 5)],
                         [t for i, t in enumerate(members) if i not in (0, 5)])
        # the reorder is final: B is first everywhere, a second reorder changes nothing
        self.assertEqual(bytes(order.reorder(block, champ, b)), block)
        # nothing outside the league, its list, the day calendar and the overlay differs
        array, details = order.league_ranges(self.master, champ)
        cal = (layout.DAYCAL_OFF, layout.DAYCAL_OFF + layout.DAYCAL_COUNT * layout.DAYCAL_ENTRY)
        allowed = [array, details, (lo, lo + 24 * layout.ORDER_TOKEN), cal]
        rest = [x for x in verify.outside_overlay(self.master, block, ROMA, b)
                if not any(a <= x[0] and x[1] <= e for a, e in allowed)]
        self.assertEqual(rest, [])

    def test_T13_review_S2_the_master_leg_takes_the_0x4F_calendar_from_the_masters_own_draw(self):
        """The master leg for a Championship B: the source is the master's own draw with B first."""
        champ = 0x4F
        lo = order.list_off(self.master, champ)
        b = struct.unpack_from("<24I", self.master, lo)[5]
        slave = bytearray(self.master)
        syncfake.set_user(slave, b)
        season_block = transplant.season_slave(self.master, bytes(slave), ROMA, b).block
        out = transplant.season_master(self.master, bytes(season_block), ROMA, b)
        self.assertTrue(season.league_bytes_equal(bytes(out), bytes(season_block), champ))


class Stage17SameLeagueRealTest(unittest.TestCase):
    """Shape J (same league) at 01/07: never written on the game, supported by the dumps only."""

    @classmethod
    def setUpClass(cls):
        names = ("M_0701_block", "S_0701_block", "M_0701_region", "S_0701_region", "M_first_block",
                 "S_first_block", "M_first_region", "S_first_region", "s18_0630_synced_written")
        if not all(dump17(n) is not None for n in names):
            raise unittest.SkipTest("stage-17 dumps not available")
        (cls.m1, cls.s1, cls.mr1, cls.sr1, cls.m10, cls.s10, cls.mr10, cls.sr10, cls.base) = (
            dump17(n) for n in names)

    @classmethod
    def tearDownClass(cls):
        cls.m1 = cls.s1 = cls.mr1 = cls.sr1 = cls.m10 = cls.s10 = cls.mr10 = cls.sr10 = cls.base = None

    def test_the_comparison_holds_at_01_07_and_at_10_07(self):
        for name, m, s, mr, sr in (("01/07", self.m1, self.s1, self.mr1, self.sr1),
                                   ("10/07", self.m10, self.s10, self.mr10, self.sr10)):
            with self.subTest(name):
                self.assertEqual(season.change_check(m, s, mr, sr, season.league_comps(m)), [])

    def test_squad_change_gives_the_four_agreement_players(self):
        for name, m, s in (("01/07", self.m1, self.s1), ("10/07", self.m10, self.s10)):
            with self.subTest(name):
                self.assertEqual(season.squad_change(m, s, self.base, CAGLIARI), (AGREEMENT_17, ()))

    def test_the_transplant_at_01_07_is_the_masters_world_with_cagliari_first(self):
        r = transplant.season_slave(self.m1, self.s1, ROMA, CAGLIARI)
        self.assertEqual((r.league, r.same_league, r.reordered, r.list_swapped), (0x12, True, 36, True))
        block = bytes(r.block)
        self.assertEqual(blockmap.current_date(block), D(2027, 7, 1))
        for md in matches.league_matchdays(block, 0x12):
            mine = [f for f in md.fixtures if CAGLIARI in (f.home, f.away)]
            self.assertEqual(mine[0].position, 0)
        lo = order.list_off(block, 0x12)
        self.assertEqual(struct.unpack_from("<I", block, lo)[0], CAGLIARI)
        # nothing but the overlay and the reordered league differs from the master
        self.assertEqual(verify.outside_overlay(self.m1, block, ROMA, CAGLIARI, same_league_comp=0x12), [])
        lo, hi = OBJECTIVES
        self.assertEqual(block[lo:hi], self.s1[lo:hi])

    def test_the_transplant_is_the_same_world_whichever_the_date(self):
        """01/07 and 10/07 are the same shape: the reorder counts are the same."""
        a = transplant.season_slave(self.m1, self.s1, ROMA, CAGLIARI)
        b = transplant.season_slave(self.m10, self.s10, ROMA, CAGLIARI)
        self.assertEqual((a.reordered, a.list_swapped), (b.reordered, b.list_swapped))


# --- synthetic worlds ---

A_, B_ = ROMA, WREXHAM
C_, E_, F_, G_ = 0x00100005, 0x00200006, 0x00300007, 0x00400008
LA_, LB_ = 0x12, 0x11
ROUNDS = layout.LEAGUE_MIN_RECORDS
LIST_ORDER = layout.ORDER_SCAN[0] + 0x2820
FIRST = 1000


def md_off(index):
    return layout.MATCHDAY_OFF + index * layout.MATCHDAY_STRIDE


def put_list(block, off, tokens):
    struct.pack_into("<%dI" % len(tokens), block, off, *tokens)


def put_rounds(block, comp, first_md, first_number, per_round):
    """`ROUNDS` matchdays of `comp`; `per_round(r)` gives its fixtures [(home, away), ...]."""
    number = first_number
    for r in range(ROUNDS):
        fixtures = []
        for home, away in per_round(r):
            fixtures.append((number, home, away))
            syncfake.put_detail(block, number, comp, r, D(2027, 8, 21) + datetime.timedelta(days=7 * r),
                                home, away)
            number += 1
        syncfake.put_matchday(block, md_off(first_md + r), comp, r, fixtures)


def season_pair(same=False, b_first=False, date=D(2027, 7, 1)):
    """(master, slave) at `date`: user A in the master, user B in the slave. Different leagues:
    A plays LA_ (with C_), B plays LB_ (E_, F_, G_ and B_: B_ at record 1, or at 0 with `b_first`).
    Same league: A_, C_, E_, B_ all play LB_ (A_ - C_ first, E_ - B_ second)."""
    blocks = []
    for user in (A_, B_):
        block = syncfake.blank_block()
        for token, name in ((A_, "A"), (B_, "B"), (C_, "C"), (E_, "E"), (F_, "F"), (G_, "G")):
            syncfake.put_club(block, token, name)
        syncfake.set_user(block, user)
        syncfake.set_date(block, date)
        blocks.append(block)
    master, slave = blocks
    if same:
        put_rounds(master, LB_, 0, FIRST, lambda r: [(A_, C_), (E_, B_)] if r % 2 else [(C_, A_), (B_, E_)])
        put_list(master, LIST_ORDER, [A_, C_, E_, B_])
    else:
        put_rounds(master, LA_, 0, FIRST, lambda r: [(A_, C_)])
        put_list(master, LIST_ORDER, [A_, C_])
        if b_first:
            put_rounds(master, LB_, ROUNDS, 3000, lambda r: [(B_, G_), (E_, F_)])
            put_list(master, LIST_ORDER + 0x100, [B_, F_, G_, E_])
        else:
            put_rounds(master, LB_, ROUNDS, 3000, lambda r: [(E_, F_), (B_, G_)])
            put_list(master, LIST_ORDER + 0x100, [E_, F_, G_, B_])
    for off, value in ((OBJECTIVES[0], b"M" * 0x2C), (layout.POINTER[0], bytes.fromhex("1111111111110000"))):
        master[off:off + len(value)] = value
    for off, value in ((OBJECTIVES[0], b"S" * 0x2C), (layout.POINTER[0], bytes.fromhex("2222222222220000"))):
        slave[off:off + len(value)] = value
    return master, slave


class SeasonSlaveSyntheticTest(unittest.TestCase):
    def run_it(self, **kw):
        master, slave = season_pair(**{k: v for k, v in kw.items() if k in ("same", "b_first", "date")})
        extra = {k: v for k, v in kw.items() if k not in ("same", "b_first", "date")}
        return master, slave, transplant.season_slave(bytes(master), bytes(slave), A_, B_, **extra)

    def test_different_league_swaps_b_with_entry_0(self):
        master, slave, r = self.run_it()
        self.assertEqual((r.league, r.same_league, r.reordered, r.list_swapped), (LB_, False, ROUNDS, True))
        lo = order.list_off(bytes(r.block), LB_)
        self.assertEqual(list(struct.unpack_from("<4I", r.block, lo)), [B_, F_, G_, E_])
        self.assertEqual(bytes(r.block[LIST_ORDER:LIST_ORDER + 8]), bytes(master[LIST_ORDER:LIST_ORDER + 8]))

    def test_same_league_swaps_a_and_b_in_the_list(self):
        master, slave, r = self.run_it(same=True)
        self.assertEqual((r.league, r.same_league, r.reordered, r.list_swapped), (LB_, True, ROUNDS, True))
        lo = order.list_off(bytes(r.block), LB_)
        self.assertEqual(list(struct.unpack_from("<4I", r.block, lo)), [B_, C_, E_, A_])

    def test_b_already_first_reorders_nothing_and_swaps_nothing(self):
        master, slave, r = self.run_it(b_first=True)
        self.assertEqual((r.reordered, r.list_swapped), (0, False))
        for lo, hi in order.league_ranges(bytes(master), LB_):
            self.assertEqual(bytes(r.block[lo:hi]), bytes(master[lo:hi]))

    def test_b_is_first_in_every_matchday_after_the_reorder(self):
        _, _, r = self.run_it()
        for md in matches.league_matchdays(bytes(r.block), LB_):
            self.assertEqual(md.fixtures[0].home, B_)
            d = matches.detail(bytes(r.block), md.fixtures[0].number)
            self.assertEqual((d.home, d.away), (B_, G_))

    def test_the_overlay_is_the_slaves_and_the_rest_the_masters(self):
        master, slave, r = self.run_it()
        out = bytes(r.block)
        lo, hi = OBJECTIVES
        self.assertEqual(out[lo:hi], bytes(slave[lo:hi]))
        self.assertEqual(out[layout.POINTER[0]:layout.POINTER[1]], bytes(slave[layout.POINTER[0]:layout.POINTER[1]]))
        self.assertEqual(blockmap.user_club_token(out), B_)

    def test_nothing_outside_the_overlay_the_league_and_the_day_calendar_differs(self):
        master, slave, r = self.run_it()
        cal = (layout.DAYCAL_OFF, layout.DAYCAL_OFF + layout.DAYCAL_COUNT * layout.DAYCAL_ENTRY)
        lo = order.list_off(bytes(master), LB_)
        allowed = [*order.league_ranges(bytes(master), LB_), (lo, lo + 4 * layout.ORDER_TOKEN), cal]
        rest = [x for x in verify.outside_overlay(bytes(master), bytes(r.block), A_, B_)
                if not any(a <= x[0] and x[1] <= b for a, b in allowed)]
        self.assertEqual(rest, [])

    def test_inputs_are_never_mutated(self):
        master, slave = season_pair()
        before = bytes(master), bytes(slave)
        transplant.season_slave(bytes(master), bytes(slave), A_, B_)
        self.assertEqual((bytes(master), bytes(slave)), before)

    def test_the_two_worlds_must_stand_at_the_same_date(self):
        master, slave = season_pair()
        syncfake.set_date(slave, D(2027, 7, 2))
        with self.assertRaises(SyncError):
            transplant.season_slave(bytes(master), bytes(slave), A_, B_)

    def test_skipped_change_refused_without_the_flag_and_allowed_with_it(self):
        master, slave = season_pair()
        syncfake.set_date(slave, D(2027, 6, 23))
        with self.assertRaises(SyncError):
            transplant.season_slave(bytes(master), bytes(slave), A_, B_)
        r = transplant.season_slave(bytes(master), bytes(slave), A_, B_, allow_skipped_change=True)
        self.assertEqual(blockmap.current_date(bytes(r.block)), D(2027, 7, 1))

    def test_the_flag_never_lets_a_master_earlier_than_the_slave_through(self):
        master, slave = season_pair()
        syncfake.set_date(master, D(2027, 6, 23))
        with self.assertRaises(SyncError):
            transplant.season_slave(bytes(master), bytes(slave), A_, B_, allow_skipped_change=True)

    def test_club_b_without_a_league_raises(self):
        master, slave = season_pair()
        for lo, hi in order.league_ranges(bytes(master), LB_):
            master[lo:hi] = bytes(hi - lo)
        with self.assertRaises(SyncError):
            transplant.season_slave(bytes(master), bytes(slave), A_, B_)

    def test_a_pair_that_is_no_pair_raises(self):
        master, slave = season_pair()
        with self.assertRaises(SyncError):
            transplant.season_slave(bytes(master), bytes(slave), A_, A_)
        with self.assertRaises(SyncError):
            transplant.season_slave(bytes(slave), bytes(master), A_, B_)

    def test_moved_player_raises_with_keep_b(self):
        master, slave = season_pair()
        syncfake.put_player(master, 5, 77, E_)
        syncfake.put_player(slave, 5, 77, B_)
        syncfake.put_squad(master, E_, [(5, 77)])
        syncfake.put_squad(slave, B_, [(5, 77)])
        with self.assertRaises(SyncError):
            transplant.season_slave(bytes(master), bytes(slave), A_, B_, keep_b_players=True)
        r = transplant.season_slave(bytes(master), bytes(slave), A_, B_)           # the product's call
        self.assertEqual(clubs.player_club(bytes(r.block), 5), E_)                  # B's records are the master's

    def test_keep_b_copies_the_slaves_records_when_no_player_moved(self):
        master, slave = season_pair()
        syncfake.put_player(master, 5, 77, B_)
        syncfake.put_player(slave, 5, 77, B_)
        syncfake.put_squad(master, B_, [(5, 77)])
        syncfake.put_squad(slave, B_, [(5, 77)])
        slave[layout.player_off(5) + 0x100] = 0x5A
        r = transplant.season_slave(bytes(master), bytes(slave), A_, B_, keep_b_players=True)
        self.assertEqual(r.block[layout.player_off(5) + 0x100], 0x5A)
        r = transplant.season_slave(bytes(master), bytes(slave), A_, B_)
        self.assertEqual(r.block[layout.player_off(5) + 0x100], 0)

    def test_T13_review_S3_same_league_with_a_not_at_entry_0_is_an_unseen_shape(self):
        """T13 review S3: only "A at entry 0" has been seen. With A elsewhere the rule A<->B and the
        rule "B with entry 0" differ and nobody knows which the game wants: stop, never guess.
        (Kills the mutant that always swaps B with entry 0 in the same-league branch.)"""
        master, slave = season_pair(same=True)
        put_list(master, LIST_ORDER, [C_, A_, E_, B_])
        with self.assertRaises(SyncError) as ctx:
            transplant.season_slave(bytes(master), bytes(slave), A_, B_)
        self.assertIn("unseen list shape", str(ctx.exception))
        put_list(master, LIST_ORDER, [A_, C_, E_, B_])             # the seen shape still runs
        r = transplant.season_slave(bytes(master), bytes(slave), A_, B_)
        self.assertEqual(list(struct.unpack_from("<4I", r.block, order.list_off(bytes(r.block), LB_))),
                         [B_, C_, E_, A_])

    def test_T13_review_m2_a_pair_that_is_no_pair_stops_before_anything_is_built(self):
        """m2: `season_slave`'s own `check_pair` (the one in `start_from_master` comes later; the
        stop must come before any league work)."""
        master, slave = season_pair()
        with mock.patch.object(overlay, "start_from_master", side_effect=AssertionError("reached")):
            with self.assertRaises(SyncError):
                transplant.season_slave(bytes(master), bytes(slave), A_, A_)

    def test_T13_review_m1_a_block_without_a_date_is_a_sync_error_not_a_world_that_moved(self):
        master, slave = season_pair()
        blank = bytearray(master)
        struct.pack_into("<HBB", blank, layout.DATE_OFF, 0, 0, 0)
        self.assertIsNone(blockmap.current_date(bytes(blank)))
        for m, s_ in ((blank, slave), (master, blank)):
            with self.assertRaises(SyncError):
                season.change_check(bytes(m), bytes(s_), None, None, ())


class SeasonMasterSyntheticTest(unittest.TestCase):
    def pair(self):
        """(live master, season block): the season block is the slave's, B first; both 01/07."""
        master, slave = season_pair()
        season_block = transplant.season_slave(bytes(master), bytes(slave), A_, B_).block
        return bytes(master), bytes(season_block)

    def test_the_master_gets_the_league_and_nothing_else(self):
        master, season_block = self.pair()
        out = transplant.season_master(master, season_block, A_, B_)
        lo = order.list_off(season_block, LB_)
        allowed = [*order.league_ranges(season_block, LB_), (lo, lo + 4 * layout.ORDER_TOKEN)]
        for x in syncfake.diff_ranges(master, bytes(out)):
            self.assertTrue(any(a <= x[0] and x[1] <= b for a, b in allowed), x)
        self.assertTrue(season.league_bytes_equal(bytes(out), season_block, LB_))
        self.assertFalse(season.league_bytes_equal(master, season_block, LB_))
        self.assertEqual(blockmap.user_club_token(bytes(out)), A_)

    def test_season_master_writes_no_player(self):
        master, season_block = self.pair()
        master = bytearray(master)
        season_block = bytearray(season_block)
        syncfake.put_player(master, 5, 77, E_)
        syncfake.put_squad(master, E_, [(5, 77)])
        syncfake.put_player(season_block, 5, 77, B_)           # the slave holds him at B
        syncfake.put_squad(season_block, B_, [(5, 77)])
        out = bytes(transplant.season_master(bytes(master), bytes(season_block), A_, B_))
        lo, hi = layout.player_off(5), layout.player_off(6)
        self.assertEqual(out[lo:hi], bytes(master[lo:hi]))
        self.assertEqual(clubs.squad(out, B_), clubs.squad(bytes(master), B_))

    def test_season_master_noop_when_b_first(self):
        master, slave = season_pair(b_first=True)
        season_block = transplant.season_slave(bytes(master), bytes(slave), A_, B_).block
        out = transplant.season_master(bytes(master), bytes(season_block), A_, B_)
        self.assertEqual(bytes(out), bytes(master))

    def test_master_leg_refuses_a_master_past_the_season_block_date(self):
        master, season_block = self.pair()
        for date in (D(2027, 7, 16), D(2027, 8, 23), D(2027, 6, 30)):
            later = bytearray(master)
            syncfake.set_date(later, date)
            with self.assertRaises(SyncError, msg=str(date)):
                transplant.season_master(bytes(later), season_block, A_, B_)

    def test_the_master_leg_is_for_different_leagues_only(self):
        master, slave = season_pair(same=True)
        season_block = transplant.season_slave(bytes(master), bytes(slave), A_, B_).block
        with self.assertRaises(SyncError):
            transplant.season_master(bytes(master), bytes(season_block), A_, B_)

    def test_inputs_are_never_mutated(self):
        master, season_block = self.pair()
        before = master, season_block
        transplant.season_master(master, season_block, A_, B_)
        self.assertEqual((master, season_block), before)

    def test_T13_review_S1_a_source_that_is_not_the_masters_own_draw_is_refused(self):
        """S1: the slave's own draw (B first, but other pairings), a source with another member
        list, and the master's own draw with B left out of first place, all stop."""
        master, slave = season_pair()
        mine = bytes(transplant.season_slave(bytes(master), bytes(slave), A_, B_).block)
        draw = bytearray(master)                                  # the slave's own draw: other opponents
        put_rounds(draw, LB_, ROUNDS, 3000, lambda r: [(B_, E_), (F_, G_)])      # B first, other pairs
        draw = transplant.season_slave(bytes(draw), bytes(slave), A_, B_).block
        self.assertNotEqual(bytes(draw), mine)
        with self.assertRaises(SyncError):
            transplant.season_master(bytes(master), bytes(draw), A_, B_)
        other_list = bytearray(mine)
        put_list(other_list, LIST_ORDER + 0x100, [B_, G_, F_, E_])   # same members, other order
        with self.assertRaises(SyncError):
            transplant.season_master(bytes(master), bytes(other_list), A_, B_)
        not_first = bytearray(master)                                # the master's draw, not reordered
        with self.assertRaises(SyncError):
            transplant.season_master(bytes(master), bytes(not_first), A_, B_)
        transplant.season_master(bytes(master), mine, A_, B_)         # the real one still goes

    def test_T13_review_m2_a_block_that_is_not_a_loaded_career_is_refused(self):
        master, season_block = self.pair()
        for what in ("master", "season block"):
            broken = bytearray(master if what == "master" else season_block)
            syncfake.set_user(broken, 0)
            self.assertFalse(blockmap.is_consistent(bytes(broken)))
            with self.assertRaises(SyncError, msg=what):
                if what == "master":
                    transplant.season_master(bytes(broken), season_block, A_, B_)
                else:
                    transplant.season_master(master, bytes(broken), A_, B_)


class LeagueBytesEqualSyntheticTest(unittest.TestCase):
    """`league_bytes_equal` looks at the array, the details and the order list, each by itself."""

    def setUp(self):
        master, slave = season_pair()
        self.block = bytes(master)
        (self.array, self.details) = order.league_ranges(self.block, LB_)
        off = order.list_off(self.block, LB_)
        self.listing = (off, off + 4 * layout.ORDER_TOKEN)

    def altered(self, name):
        """A copy with one byte of the named range changed so that the league still reads."""
        other = bytearray(self.block)
        if name == "array":                                    # a record's 0xFFFF field, not the pairing
            other[self.array[0] + layout.MATCHDAY_RECORDS + 10] ^= 1
        elif name == "details":                                # the kick-off hour of the first record
            other[self.details[0] + 0x10] ^= 1
        else:                                                  # two entries swapped: the same member set
            lo = self.listing[0]
            other[lo:lo + 8] = bytes(self.block[lo + 4:lo + 8]) + bytes(self.block[lo:lo + 4])
        return bytes(other)

    def test_equal_to_itself(self):
        self.assertTrue(season.league_bytes_equal(self.block, self.block, LB_))

    def test_each_of_the_three_ranges_counts(self):
        for name in ("array", "details", "order list"):
            with self.subTest(name):
                other = self.altered(name.split()[0])
                self.assertFalse(season.league_bytes_equal(self.block, other, LB_))
                self.assertFalse(season.league_bytes_equal(other, self.block, LB_))

    def test_a_byte_outside_the_league_does_not_count(self):
        other = bytearray(self.block)
        other[layout.POINTER[0]] ^= 1
        self.assertTrue(season.league_bytes_equal(self.block, bytes(other), LB_))

    def test_a_league_at_other_offsets_is_not_equal(self):
        master, _ = season_pair()
        other = bytearray(master)
        put_list(other, LIST_ORDER + 0x100, [0, 0, 0, 0])
        put_list(other, LIST_ORDER + 0x200, [E_, F_, G_, B_])
        self.assertFalse(season.league_bytes_equal(self.block, bytes(other), LB_))

    def test_T13_review_m2_a_league_with_more_rounds_in_one_block_is_not_equal(self):
        """m2: the ranges differ (one more matchday and two more records in the master) though every
        byte of the slave's ranges is the same in both: the offset check alone says False."""
        longer = bytearray(self.block)
        n = 3000 + 2 * ROUNDS
        syncfake.put_detail(longer, n, LB_, ROUNDS, D(2028, 1, 1), E_, F_)
        syncfake.put_detail(longer, n + 1, LB_, ROUNDS, D(2028, 1, 1), B_, G_)
        syncfake.put_matchday(longer, md_off(2 * ROUNDS), LB_, ROUNDS, [(n, E_, F_), (n + 1, B_, G_)])
        self.assertNotEqual(order.league_ranges(bytes(longer), LB_), order.league_ranges(self.block, LB_))
        lo, hi = self.array
        self.assertEqual(bytes(longer[lo:hi]), self.block[lo:hi])
        self.assertFalse(season.league_bytes_equal(bytes(longer), self.block, LB_))
        self.assertFalse(season.league_bytes_equal(self.block, bytes(longer), LB_))


class LeagueCompsSyntheticTest(unittest.TestCase):
    def test_league_comps_skips_two_club_ties(self):
        master, _ = season_pair()
        syncfake.put_matchday(master, md_off(2 * ROUNDS), 0x402, 0, [(7000, C_, E_)])
        syncfake.put_detail(master, 7000, 0x402, 0, D(2027, 8, 19), C_, E_)
        self.assertEqual(season.league_comps(bytes(master)), (LB_, LA_))
        self.assertIn(0x402, all_comps(bytes(master)))

    def test_a_cup_of_few_matchdays_is_no_league(self):
        master, _ = season_pair()
        for r in range(6):
            syncfake.put_matchday(master, md_off(2 * ROUNDS + r), 0x17, r, [(7100 + r, C_, E_)])
        self.assertNotIn(0x17, season.league_comps(bytes(master)))

    def test_same_promotions_lists_a_differing_league(self):
        master, slave = season_pair()                  # the slave holds no league at all
        self.assertEqual(season.same_promotions(bytes(master), bytes(slave), (LA_, LB_)), [LA_, LB_])

    def test_same_promotions_empty_when_equal(self):
        master, _ = season_pair()
        self.assertEqual(season.same_promotions(bytes(master), bytes(master), (LA_, LB_)), [])

    def test_same_promotions_lists_a_league_with_another_member(self):
        master, _ = season_pair()
        other = bytearray(master)
        for r in range(ROUNDS):                        # F_ is replaced by C_ in LB_'s first fixture
            syncfake.put_matchday(other, md_off(ROUNDS + r), LB_, r,
                                  [(3000 + 2 * r, E_, C_), (3001 + 2 * r, B_, G_)])
        self.assertEqual(season.same_promotions(bytes(master), bytes(other), (LA_, LB_)), [LB_])


class ChangeCheckSyntheticTest(unittest.TestCase):
    def regions(self):
        if not golden.available("tables_change_s20"):
            self.skipTest("golden case tables_change_s20 not available")
        c = golden.case("tables_change_s20")
        return golden.load(c["master"]), golden.load(c["live_before"])

    def codes(self, found):
        return [f.code for f in found]

    def test_change_check_dates_differ(self):
        master, slave = season_pair()
        syncfake.set_date(slave, D(2027, 7, 10))
        found = season.change_check(bytes(master), bytes(slave), None, None, (LA_, LB_))
        self.assertEqual([(f.code, f.kind, f.data) for f in found],
                         [("season_past_meeting", gate.STOP, (D(2027, 7, 10), D(2027, 7, 1)))])

    def test_change_check_promotions_differ(self):
        master, _ = season_pair()
        other = bytearray(master)
        put_rounds(other, LA_, 0, FIRST, lambda r: [(A_, E_)])          # E_ instead of C_ in A's league
        found = season.change_check(bytes(master), bytes(other), None, None, (LA_,))
        promo = [f for f in found if f.code == "promotions_differ"]
        self.assertEqual([(f.kind, f.data) for f in promo], [(gate.STOP, (LA_,))])

    def test_change_check_without_a_region(self):
        master, _ = season_pair()
        for none in ((None, None), (b"", None), (None, b"")):
            with self.subTest(none):
                found = season.change_check(bytes(master), bytes(master), none[0], none[1], ())
                self.assertEqual(self.codes(found), ["season_no_tables"])

    def test_change_check_skip_or_copy_dir_is_a_stop(self):
        master_region, slave_region = self.regions()
        plan = standings.plan_copy(master_region, slave_region)
        copy = next(v for v in plan if v.verdict == standings.COPY)
        bent = bytearray(slave_region)
        off = layout.table_block_off(copy.index) + layout.TABLE_HEADER_COMP     # another competition in the slave
        struct.pack_into("<H", bent, off, copy.master[0] ^ 1)
        master, _ = season_pair()
        found = season.change_check(bytes(master), bytes(master), master_region, bytes(bent), ())
        self.assertEqual([(f.code, f.kind, f.data) for f in found],
                         [("season_tables_moved", gate.STOP, (1,))])

    def test_change_check_copy_dir_is_a_stop(self):
        """A block the slave's directory does not list for the season: COPY_DIR (never written)."""
        master_region, slave_region = self.regions()
        plan = standings.plan_copy(master_region, slave_region)
        copy = next(v for v in plan if v.verdict == standings.COPY)
        bent = bytearray(slave_region)
        seasons = standings.directory_seasons(slave_region)[copy.master[1]]
        self.assertIn(copy.index, seasons)
        for i in range(layout.REGION_DIR_COUNT):             # unlist that block, wherever the directory has it
            entry = layout.REGION_DIR_OFF + i * layout.REGION_DIR_ENTRY
            for sl in range(layout.REGION_DIR_SEASONS):
                o = entry + 4 + sl * layout.REGION_DIR_SEASON + layout.REGION_DIR_SEASON_BLOCKS
                for j in range(layout.REGION_DIR_SEASON_BLOCK_COUNT):
                    if struct.unpack_from("<I", bent, o + 4 * j)[0] == copy.index:
                        struct.pack_into("<I", bent, o + 4 * j, 0xFFFFFFFF)
        after = standings.plan_copy(master_region, bytes(bent))
        verdicts = {v.index: v.verdict for v in after}
        self.assertEqual(verdicts[copy.index], standings.COPY_DIR)
        count = sum(1 for v in after if v.verdict in (standings.SKIP, standings.COPY_DIR))
        master, _ = season_pair()
        found = season.change_check(bytes(master), bytes(master), master_region, bytes(bent), ())
        self.assertEqual([(f.code, f.data) for f in found], [("season_tables_moved", (count,))])

    def test_change_check_holds_with_the_tables_as_the_game_made_them(self):
        master_region, slave_region = self.regions()
        master, _ = season_pair()
        self.assertEqual(season.change_check(bytes(master), bytes(master), master_region, slave_region,
                                             season.league_comps(bytes(master))), [])

    def test_the_stops_after_the_dates_are_all_reported(self):
        master, _ = season_pair()
        other = bytearray(master)
        put_rounds(other, LA_, 0, FIRST, lambda r: [(A_, E_)])
        found = season.change_check(bytes(master), bytes(other), None, None, (LA_,))
        self.assertEqual(self.codes(found), ["promotions_differ", "season_no_tables"])


class SquadChangeSyntheticTest(unittest.TestCase):
    PLAYERS = {1: (5, 77), 2: (6, 78), 3: (7, 79)}

    def world(self, at_b, others=()):
        """A block whose B squad holds the players `at_b` (keys of PLAYERS); the players of `others`
        stand at E_."""
        block = syncfake.blank_block()
        for token, name in ((B_, "B"), (E_, "E")):
            syncfake.put_club(block, token, name)
        for key, (slot, pid) in self.PLAYERS.items():
            syncfake.put_player(block, slot, pid, B_ if key in at_b else E_)
        syncfake.put_squad(block, B_, [self.PLAYERS[k] for k in sorted(at_b)])
        syncfake.put_squad(block, E_, [self.PLAYERS[k] for k in sorted(others)])
        return bytes(block)

    def test_squad_change_rows(self):
        cases = {
            "1: agreement executed by the slave's change": ((1, 2), (1,), (1, 2), ((78,), ())),
            "2: the AI took him": ((1,), (1, 2), (1, 2), ((), (("ai_move_at_change", (78,)),))),
            "3: the AI brought him": ((1, 2), (1,), (1,), ((), (("ai_move_at_change", (78,)),))),
            "4: an arrival in the slave": ((1,), (1, 2), (1,), ((), (("slave_arrival", (78, 0)),))),
            "no difference": ((1, 2), (1, 2), (1, 2), ((), ())),
        }
        for name, (m, s, b, want) in cases.items():
            with self.subTest(name):
                master, slave, base = self.world(m), self.world(s), self.world(b)
                if name.startswith("4"):
                    master = self.world(m, others=(2,))
                agreed, stops = season.squad_change(master, slave, base, B_)
                shown = tuple((f.code, f.data if f.code != "slave_arrival" else (f.data[0], 0)) for f in stops)
                self.assertEqual((agreed, shown), want)
                self.assertTrue(all(f.kind == gate.STOP for f in stops))

    def test_slave_arrival_carries_his_club_in_the_master(self):
        master, slave, base = self.world((1,), others=(2,)), self.world((1, 2)), self.world((1,))
        _, stops = season.squad_change(master, slave, base, B_)
        self.assertEqual([(f.code, f.data) for f in stops], [("slave_arrival", (78, E_))])

    def test_squad_change_without_base(self):
        master, slave = self.world((1, 2)), self.world((1,))
        self.assertEqual(season.squad_change(master, slave, None, B_)[1][0].data, (1,))
        agreed, stops = season.squad_change(master, slave, None, B_)
        self.assertEqual((agreed, [(f.code, f.data) for f in stops]), ((), [("ai_move_no_base", (1,))]))
        same = self.world((1, 2))
        self.assertEqual(season.squad_change(same, same, None, B_), ((), ()))

    def test_agreement_players_come_in_id_order_and_stops_in_player_order(self):
        master, slave, base = self.world((1, 2, 3)), self.world(()), self.world((1, 2, 3))
        self.assertEqual(season.squad_change(master, slave, base, B_), ((77, 78, 79), ()))
        master, slave, base = self.world((1,)), self.world((1, 2, 3)), self.world((1,))
        _, stops = season.squad_change(master, slave, base, B_)
        self.assertEqual([f.data[0] for f in stops], [78, 79])

    def test_T13_review_m2_a_slot_that_holds_another_player_raises(self):
        """m2: `_club_in`: the slave's arrival names slot 6, which holds another player in the master."""
        master, slave, base = self.world((1,), others=(2,)), self.world((1, 2)), self.world((1,))
        broken = bytearray(master)
        syncfake.put_player(broken, 6, 999, E_)
        with self.assertRaises(SyncError):
            season.squad_change(bytes(broken), slave, base, B_)


if __name__ == "__main__":
    unittest.main()
