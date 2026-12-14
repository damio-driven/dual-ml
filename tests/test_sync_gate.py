"""Classification of every report channel of the sync recipes (gate: note / ask / stop)."""
import datetime
import functools
import struct
import unittest
from unittest import mock

from dualml.sync import SyncError, bmatches, clubs, gate, layout, matches, overlay, returnb, transplant
from tests import golden, syncfake
from tests import test_sync_birth as diff
from tests import test_sync_loop as loop
from tests import test_sync_returnb as ret
from tests import test_sync_same_league as same

D = datetime.date
A, B, C, E = diff.A, diff.B, diff.C, diff.E
LB = diff.LB
B_MATCH = loop.B_MATCH                   # B - E, first matchday of LB (unplayed)
CUP = loop.CUP                           # a national cup: not B's league
FRIENDLY_MATCH = 10277
CONTRACT_END_REL = 0x108                 # date4, class c (sec 2.1): a renewal changes it


@functools.lru_cache(maxsize=1)
def _pristine():
    master, slave = loop.loop_pair()
    return bytes(master), bytes(slave)


def pair():
    """(master, slave) as `test_sync_loop.loop_pair`: different leagues, both at 01/08/2026."""
    master, slave = _pristine()
    return bytearray(master), bytearray(slave)


def loop_result(block, **fields):
    """A LoopResult with every channel empty, `fields` replacing some."""
    values = dict(block=bytearray(block), days_jumped=0, kept_b_matches=(), daycal_changed=0,
                  agenda_changed=0, recomputed=(), skipped_b_matches=(), ai_played_b_matches=(),
                  lost_cup_placements=(), b_records_differ=0, b_squad_differs=False,
                  replaced_master_results=(), needs_timestate=False)
    values.update(fields)
    return transplant.LoopResult(**values)


def return_result(block, **fields):
    """A ReturnResult with every channel empty, `fields` replacing some."""
    values = dict(block=bytearray(block), matches=(), overwritten=(), recomputed=(),
                  players_copied=False, cup_placements=0, skipped=(), cup_not_placed=())
    values.update(fields)
    return returnb.ReturnResult(**values)


def codes(findings):
    return [(f.code, f.kind, f.data) for f in findings]


def play_with_extra_time(block, number, regular, extra, shootout):
    """Mark detail `number` played after extra time: goals in regular time, in extra
    time and in the shoot-out, home and away."""
    loop.play(block, number, *regular)
    off = layout.detail_off(number)
    block[off + layout.DETAIL_HOME_EXTRA_GOALS], block[off + layout.DETAIL_AWAY_EXTRA_GOALS] = extra
    block[off + layout.DETAIL_HOME_EXTRA_GOALS + 1], block[off + layout.DETAIL_AWAY_EXTRA_GOALS + 1] = shootout


def with_b_players(master, slave):
    """B's players 77 (slot 5) and 78 (slot 6) in both blocks, same records."""
    for block in (master, slave):
        syncfake.put_player(block, 5, 77, B)
        syncfake.put_player(block, 6, 78, B)
        syncfake.put_squad(block, B, [(5, 77), (6, 78)])


class VerdictTest(unittest.TestCase):
    def test_verdict_stop_beats_ask_beats_go(self):
        note = gate.Finding("table_recomputed", gate.NOTE)
        ask = gate.Finding("jump", gate.ASK, (3, D(2026, 8, 23), D(2026, 8, 26)))
        stop = gate.Finding("fixture_lost", gate.STOP, (3684,))
        self.assertEqual((gate.NOTE, gate.ASK, gate.STOP, gate.GO), ("note", "ask", "stop", "go"))
        self.assertEqual(gate.verdict([]), gate.Verdict(gate.GO, ()))
        self.assertEqual(gate.verdict([note]).kind, gate.GO)
        self.assertEqual(gate.verdict([note, ask]).kind, gate.ASK)
        self.assertEqual(gate.verdict([ask, stop, note]), gate.Verdict(gate.STOP, (ask, stop, note)))

    def test_finding_has_empty_data_by_default_and_is_frozen(self):
        f = gate.Finding("players_returned", gate.NOTE)
        self.assertEqual(f.data, ())
        with self.assertRaises(AttributeError):
            f.kind = gate.STOP

    def test_finding_refuses_an_unknown_kind(self):
        with self.assertRaises(ValueError):
            gate.Finding("jump", "maybe")

    def test_sync_error(self):
        f = gate.sync_error(SyncError("club 0x5 is not in the master's club records"))
        self.assertEqual((f.code, f.kind, f.data),
                         ("sync_error", gate.STOP, ("club 0x5 is not in the master's club records",)))


class MovedPlayerTest(unittest.TestCase):
    def test_moved_player_found_before_any_recipe(self):
        # Review Focus 4: the slave's user bought player 88 (slot 8) from club C
        master, slave = ret.bought_from_c()
        m0, s0 = bytes(master), bytes(slave)
        self.assertEqual(codes(gate.moved_players(m0, s0, B)), [("moved_player", gate.STOP, (8, 88, C, B))])
        with self.assertRaises(SyncError):                    # the recipe would refuse it too
            returnb.return_b(m0, s0, A, B)
        self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def test_moved_player_by_the_masters_ai(self):
        master, slave = ret.moved_to_c()
        self.assertEqual(codes(gate.moved_players(bytes(master), bytes(slave), B)),
                         [("moved_player", gate.STOP, (5, 77, C, B))])

    def test_no_moved_player_when_the_clubs_agree(self):
        master, slave = pair()
        with_b_players(master, slave)
        slave[layout.player_off(5) + CONTRACT_END_REL] = 9    # a renewal is not a move
        self.assertEqual(gate.moved_players(bytes(master), bytes(slave), B), [])


class ReturnGateTest(unittest.TestCase):
    def test_match_returned(self):
        master, slave = pair()
        loop.play(slave, B_MATCH, 2, 1)
        loop.play(slave, B_MATCH + 1, 0, 0)
        r = return_result(master, matches=(B_MATCH, B_MATCH + 1))
        self.assertEqual(codes(gate.check_return(bytes(master), bytes(slave), A, B, r)),
                         [("match_returned", gate.NOTE, (B_MATCH, D(2026, 8, 22), B, E, 2, 1)),
                          ("match_returned", gate.NOTE, (B_MATCH + 1, D(2026, 8, 29), B, E, 0, 0))])

    def test_match_returned_adds_extra_time_goals_not_penalties(self):
        master, slave = pair()
        cup = loop.CUP_MATCHES[0]
        for block in (master, slave):
            syncfake.put_detail(block, cup, CUP, 0, D(2026, 7, 29), E, B)
        play_with_extra_time(slave, cup, regular=(1, 1), extra=(0, 2), shootout=(4, 5))
        r = returnb.return_b(bytes(master), bytes(slave), A, B)
        self.assertEqual(r.matches, (cup,))
        self.assertEqual(codes(gate.check_return(bytes(master), bytes(slave), A, B, r))[0],
                         ("match_returned", gate.NOTE, (cup, D(2026, 7, 29), E, B, 1, 3)))

    def test_match_returned_reads_the_slaves_record_through_the_reorder(self):
        master, slave = loop.same_league_loop_pair()
        # C2 - B: first in the slave's order, second (same.FIRST + 1) in the master's
        struct.pack_into("<HBB", slave, layout.detail_off(same.FIRST) + layout.DETAIL_DATE, 2026, 8, 23)
        play_with_extra_time(slave, same.FIRST, regular=(2, 2), extra=(1, 0), shootout=(0, 0))
        r = returnb.return_b(bytes(master), bytes(slave), same.A, same.B)
        self.assertEqual(r.matches, (same.FIRST + 1,))
        self.assertEqual(codes(gate.check_return(bytes(master), bytes(slave), same.A, same.B, r))[0],
                         ("match_returned", gate.NOTE, (same.FIRST + 1, D(2026, 8, 23), same.C2, same.B, 3, 2)))

    def test_clash_in_slave(self):
        master, slave = pair()
        clash = loop.CUP_MATCHES[0]
        for block in (master, slave):
            syncfake.put_detail(block, clash, CUP, 0, D(2026, 8, 24), A, B)
        loop.play(slave, B_MATCH, 1, 0)
        loop.play(slave, clash, 0, 2)
        r = return_result(master, matches=(B_MATCH, clash))
        self.assertEqual(codes(gate.check_return(bytes(master), bytes(slave), A, B, r)),
                         [("match_returned", gate.NOTE, (B_MATCH, D(2026, 8, 22), B, E, 1, 0)),
                          ("clash_in_slave", gate.STOP, (clash,))])

    def test_master_played_b_from_overwritten(self):
        master, slave = pair()
        loop.play(slave, B_MATCH, 2, 1)
        r = return_result(master, matches=(B_MATCH,),
                          overwritten=(bmatches.Overwritten(B_MATCH, (0, 0), (2, 1)),))
        self.assertEqual(codes(gate.check_return(bytes(master), bytes(slave), A, B, r)),
                         [("match_returned", gate.NOTE, (B_MATCH, D(2026, 8, 22), B, E, 2, 1)),
                          ("master_played_b", gate.STOP, (B_MATCH,))])

    def test_table_recomputed(self):
        master, slave = pair()
        r = return_result(master, recomputed=(LB,))
        self.assertEqual(codes(gate.check_return(bytes(master), bytes(slave), A, B, r)),
                         [("table_recomputed", gate.NOTE, (LB,))])

    def test_players_returned(self):
        master, slave = pair()
        r = return_result(master, players_copied=True)
        self.assertEqual(codes(gate.check_return(bytes(master), bytes(slave), A, B, r)),
                         [("players_returned", gate.NOTE, ())])

    def test_cup_placed(self):
        master, slave = pair()
        r = return_result(master, cup_placements=2)
        self.assertEqual(codes(gate.check_return(bytes(master), bytes(slave), A, B, r)),
                         [("cup_placed", gate.NOTE, (2,))])
        self.assertEqual(codes(gate.check_place((5480, 5480), ())), [("cup_placed", gate.NOTE, (2,))])

    def test_friendly_stays_on_return(self):
        master, slave = pair()
        syncfake.put_detail(slave, FRIENDLY_MATCH, layout.FRIENDLY, 0, D(2026, 7, 25), B, E,
                            played=True, goals=(3, 0))
        r = return_result(master, skipped=(FRIENDLY_MATCH,))
        self.assertEqual(codes(gate.check_return(bytes(master), bytes(slave), A, B, r)),
                         [("friendly_stays", gate.NOTE, (FRIENDLY_MATCH,))])

    def test_other_skipped_match_is_a_stop_on_return(self):
        master, slave = pair()
        syncfake.put_detail(slave, FRIENDLY_MATCH, layout.FRIENDLY, 0, D(2026, 7, 25), B, E, played=True)
        for number in (5473, 5474):
            syncfake.put_detail(slave, number, CUP, 0, D(2026, 7, 28), B, E, played=True)
        r = return_result(master, skipped=(5473, FRIENDLY_MATCH, 5474))
        self.assertEqual(codes(gate.check_return(bytes(master), bytes(slave), A, B, r)),
                         [("friendly_stays", gate.NOTE, (FRIENDLY_MATCH,)),
                          ("match_not_returned", gate.STOP, (5473, 5474))])

    def test_cup_not_placed(self):
        master, slave = pair()
        r = return_result(master, cup_not_placed=(5481, 5482))
        self.assertEqual(codes(gate.check_return(bytes(master), bytes(slave), A, B, r)),
                         [("cup_not_placed", gate.STOP, (5481, 5482))])
        self.assertEqual(codes(gate.check_place((), (5481,))), [("cup_not_placed", gate.STOP, (5481,))])

    def test_check_place_on_both_channels(self):
        self.assertEqual(codes(gate.check_place((5480,), (5481,))),
                         [("cup_placed", gate.NOTE, (1,)), ("cup_not_placed", gate.STOP, (5481,))])
        self.assertEqual(gate.check_place((), ()), [])

    def test_return_with_nothing_to_report(self):
        master, slave = pair()
        self.assertEqual(gate.check_return(bytes(master), bytes(slave), A, B, return_result(master)), [])

    def test_check_return_on_a_real_return(self):
        master, slave = pair()
        loop.play(slave, B_MATCH, 2, 1, entry=0x33)
        r = returnb.return_b(bytes(master), bytes(slave), A, B)
        self.assertEqual(codes(gate.check_return(bytes(master), bytes(slave), A, B, r)),
                         [("match_returned", gate.NOTE, (B_MATCH, D(2026, 8, 22), B, E, 2, 1)),
                          ("table_recomputed", gate.NOTE, (LB,)),
                          ("players_returned", gate.NOTE, ())])


class LoopGateTest(unittest.TestCase):
    def check(self, master, slave, r, keep_b=False):
        return codes(gate.check_loop(bytes(master), bytes(slave), A, B, r, keep_b))

    def jump_pair(self, slave_date, master_date):
        master, slave = pair()
        syncfake.set_date(master, master_date)
        syncfake.set_date(slave, slave_date)
        return master, slave, loop_result(master, days_jumped=(master_date - slave_date).days)

    def test_loop_with_nothing_to_report(self):
        master, slave = pair()
        self.assertEqual(self.check(master, slave, loop_result(master)), [])

    def test_master_played_b_from_ai_played(self):
        # never returned without `accept_ai_played`; classified all the same (fail closed)
        master, slave = pair()
        r = loop_result(master, ai_played_b_matches=(B_MATCH,))
        self.assertEqual(self.check(master, slave, r), [("master_played_b", gate.STOP, (B_MATCH,))])

    def test_needs_timestate_is_a_sync_error(self):
        # never returned without `allow_deadline_jump`; classified all the same (fail closed)
        master, slave, _ = self.jump_pair(D(2026, 8, 31), D(2026, 9, 2))
        r = loop_result(master, days_jumped=2, needs_timestate=True)
        found = self.check(master, slave, r)
        self.assertEqual([(code, kind) for code, kind, _ in found],
                         [("sync_error", gate.STOP), ("jump_across", gate.STOP)])
        self.assertIn("TIMESTATE", found[0][2][0])
        self.assertEqual(found[1][2], (D(2026, 8, 31),))

    def test_jump_is_an_ask_with_days(self):
        master, slave, r = self.jump_pair(D(2026, 8, 23), D(2026, 8, 26))
        self.assertEqual(self.check(master, slave, r),
                         [("jump", gate.ASK, (3, D(2026, 8, 23), D(2026, 8, 26))),
                          ("jump_losses", gate.NOTE, (3,))])

    def test_jump_across_31_12_is_a_stop(self):
        master, slave, r = self.jump_pair(D(2026, 12, 29), D(2027, 1, 2))
        self.assertEqual(self.check(master, slave, r), [("jump_across", gate.STOP, (D(2026, 12, 31),))])

    def test_jump_from_31_12_is_across(self):
        master, slave, r = self.jump_pair(D(2026, 12, 31), D(2027, 1, 1))
        self.assertEqual(self.check(master, slave, r), [("jump_across", gate.STOP, (D(2026, 12, 31),))])

    def test_jump_ending_on_31_12_is_not_across(self):
        master, slave, r = self.jump_pair(D(2026, 12, 28), D(2026, 12, 31))
        self.assertEqual(self.check(master, slave, r),
                         [("jump", gate.ASK, (3, D(2026, 12, 28), D(2026, 12, 31))),
                          ("jump_losses", gate.NOTE, (3,))])

    def test_jump_across_the_other_period_days_and_the_season_end(self):
        for day in (D(2027, 1, 31), D(2026, 8, 31), D(2027, 6, 28), D(2027, 6, 30)):
            with self.subTest(day=day):
                master, slave, r = self.jump_pair(day - datetime.timedelta(days=1 if day.day == 30 else 2),
                                                  day + datetime.timedelta(days=1))
                self.assertEqual(self.check(master, slave, r), [("jump_across", gate.STOP, (day,))])

    def test_jump_across_28_06_is_a_stop(self):
        """T12 (Task 16): the evaluation day is lived by the slave itself, like a period's last day."""
        master, slave, r = self.jump_pair(D(2027, 6, 26), D(2027, 6, 30))
        self.assertEqual(self.check(master, slave, r), [("jump_across", gate.STOP, (D(2027, 6, 28),))])
        master, slave, r = self.jump_pair(D(2027, 6, 29), D(2027, 6, 30))
        self.assertEqual([c for c, *_ in self.check(master, slave, r)], ["jump", "jump_losses"])

    def test_jump_across_reports_the_first_day(self):
        master, slave, r = self.jump_pair(D(2027, 1, 30), D(2027, 7, 2))
        self.assertEqual(self.check(master, slave, r), [("jump_across", gate.STOP, (D(2027, 1, 31),))])

    def test_kept_b_matches_is_a_stop(self):
        master, slave = pair()
        r = loop_result(master, kept_b_matches=(B_MATCH, B_MATCH + 1), recomputed=(LB,))
        self.assertEqual(self.check(master, slave, r),
                         [("result_not_returned", gate.STOP, (B_MATCH, B_MATCH + 1))])

    def test_master_played_b_from_replaced_results(self):
        master, slave = pair()
        r = loop_result(master, kept_b_matches=(B_MATCH,), recomputed=(LB,),
                        replaced_master_results=(bmatches.Overwritten(B_MATCH, (0, 0), (2, 1)),))
        self.assertEqual(self.check(master, slave, r),
                         [("result_not_returned", gate.STOP, (B_MATCH,)),
                          ("master_played_b", gate.STOP, (B_MATCH,))])

    def test_loop_recomputed_without_kept_results_is_a_sync_error(self):
        # a stray recompute: the loop recomputes only after keeping B's results (fail closed)
        master, slave = pair()
        found = self.check(master, slave, loop_result(master, recomputed=(LB,)))
        self.assertEqual([(code, kind) for code, kind, _ in found], [("sync_error", gate.STOP)])
        self.assertIn("0x52", found[0][2][0])

    def test_friendly_lost_on_loop_is_an_ask(self):
        master, slave = pair()
        syncfake.put_detail(slave, FRIENDLY_MATCH, layout.FRIENDLY, 0, D(2026, 7, 25), B, E,
                            played=True, goals=(3, 0))
        r = loop_result(master, skipped_b_matches=(FRIENDLY_MATCH,))
        self.assertEqual(self.check(master, slave, r),
                         [("friendly_lost", gate.ASK, (FRIENDLY_MATCH, D(2026, 7, 25)))])

    def test_other_skipped_match_is_a_stop(self):
        master, slave = pair()
        syncfake.put_detail(slave, FRIENDLY_MATCH, layout.FRIENDLY, 0, D(2026, 7, 25), B, E, played=True)
        for number in (5473, 5474):
            syncfake.put_detail(slave, number, CUP, 0, D(2026, 7, 28), B, E, played=True)
        r = loop_result(master, skipped_b_matches=(5473, FRIENDLY_MATCH, 5474))
        self.assertEqual(self.check(master, slave, r),
                         [("friendly_lost", gate.ASK, (FRIENDLY_MATCH, D(2026, 7, 25))),
                          ("match_not_returned", gate.STOP, (5473, 5474))])

    def test_skipped_friendly_from_a_real_loop(self):
        master, slave = pair()
        syncfake.put_detail(slave, FRIENDLY_MATCH, layout.FRIENDLY, 0, D(2026, 7, 25), B, E,
                            played=True, goals=(3, 0))
        r = transplant.loop_slave(bytes(master), bytes(slave), A, B)
        self.assertEqual(self.check(master, slave, r),
                         [("friendly_lost", gate.ASK, (FRIENDLY_MATCH, D(2026, 7, 25)))])

    def test_cup_placement_lost_is_a_stop(self):
        master, slave = pair()
        r = loop_result(master, lost_cup_placements=(5480, 5481))
        self.assertEqual(self.check(master, slave, r), [("cup_placement_lost", gate.STOP, (5480, 5481))])

    def test_daycal_and_agenda_changes_give_no_finding(self):
        master, slave = pair()
        self.assertEqual(self.check(master, slave, loop_result(master, daycal_changed=40, agenda_changed=3)), [])


class LostFixtureTest(unittest.TestCase):
    def test_lost_b_fixtures(self):
        master, slave = pair()
        out = bytearray(master)
        loop.play(slave, B_MATCH + 1, 1, 0)                   # played: not a fixture
        loop.play(out, B_MATCH + 1, 0, 0)
        struct.pack_into("<I", out, layout.detail_off(B_MATCH) + layout.DETAIL_AWAY, C)   # other clubs
        out[layout.detail_off(B_MATCH + 2):layout.detail_off(B_MATCH + 3)] = bytes(layout.DETAIL_STRIDE)
        for block in (slave, out):                            # A - C is not B's
            syncfake.put_detail(block, 5473, CUP, 0, D(2026, 8, 24), A, C)
        out[layout.detail_off(5473):layout.detail_off(5474)] = bytes(layout.DETAIL_STRIDE)
        lost = gate.lost_b_fixtures(bytes(slave), bytes(out), B)
        self.assertEqual([d.number for d in lost], [B_MATCH, B_MATCH + 2])
        self.assertIsInstance(lost, tuple)
        self.assertEqual((lost[0].home, lost[0].away), (B, E))     # the slave's records
        self.assertEqual(gate.lost_b_fixtures(bytes(slave), bytes(slave), B), ())

    def test_draw_replaced_is_a_note(self):
        master, slave = pair()
        for number, home, away in ((5473, B, E), (5474, E, B)):
            syncfake.put_detail(slave, number, CUP, 1, D(2026, 9, 1), home, away)
            syncfake.put_detail(master, number, CUP, 1, D(2026, 9, 1), C, E)   # the master's draw
        r = loop_result(master)
        self.assertEqual(codes(gate.check_loop(bytes(master), bytes(slave), A, B, r, False)),
                         [("draw_replaced", gate.NOTE, (5473, 5474))])

    def test_league_fixture_lost_is_a_stop(self):
        master, slave = pair()
        for number in (B_MATCH, B_MATCH + 1):
            struct.pack_into("<I", master, layout.detail_off(number) + layout.DETAIL_HOME, C)
        r = loop_result(master)
        self.assertEqual(codes(gate.check_loop(bytes(master), bytes(slave), A, B, r, False)),
                         [("fixture_lost", gate.STOP, (B_MATCH, B_MATCH + 1))])

    def test_lost_fixture_without_a_league_for_b_is_a_stop(self):
        # B has no league in the slave: no lost fixture can be told a replaced draw
        master, slave = pair()
        for r in range(diff.ROUNDS):                          # the slave's LB matchdays freed
            struct.pack_into("<I", slave, diff.md_off(diff.ROUNDS + r) + layout.MATCHDAY_COMP, 0)
        self.assertIsNone(matches.league_of(bytes(slave), B))
        struct.pack_into("<I", master, layout.detail_off(B_MATCH) + layout.DETAIL_HOME, C)
        syncfake.put_detail(slave, 5473, CUP, 1, D(2026, 9, 1), B, E)
        syncfake.put_detail(master, 5473, CUP, 1, D(2026, 9, 1), C, E)
        r = loop_result(master)
        self.assertEqual(codes(gate.check_loop(bytes(master), bytes(slave), A, B, r, False)),
                         [("fixture_lost", gate.STOP, (B_MATCH, 5473))])

    def test_friendly_lost_from_a_lost_fixture(self):
        master, slave = pair()
        syncfake.put_detail(slave, FRIENDLY_MATCH, layout.FRIENDLY, 0, D(2026, 8, 5), E, B)
        r = loop_result(master)
        self.assertEqual(codes(gate.check_loop(bytes(master), bytes(slave), A, B, r, False)),
                         [("friendly_lost", gate.ASK, (FRIENDLY_MATCH, D(2026, 8, 5)))])


class BPlayersGateTest(unittest.TestCase):
    def check(self, master, slave, keep_b, days=0):
        if days:
            syncfake.set_date(master, D(2026, 8, 1) + datetime.timedelta(days=days))
        r = loop_result(master, days_jumped=days)
        return [f for f in codes(gate.check_loop(bytes(master), bytes(slave), A, B, r, keep_b))
                if f[0] not in ("jump", "jump_losses")]

    def test_b_not_returned_ignores_daily_bytes(self):
        master, slave = pair()
        with_b_players(master, slave)
        for slot in (5, 6):                                   # form, volatile, condition
            for lo, _ in layout.PLAYER_DAILY:
                slave[layout.player_off(slot) + lo] ^= 0x21
        self.assertEqual(self.check(master, slave, keep_b=False), [])

    def test_b_not_returned_on_a_contract_change(self):
        master, slave = pair()
        with_b_players(master, slave)
        struct.pack_into("<HBB", slave, layout.player_off(6) + CONTRACT_END_REL, 2029, 6, 30)
        self.assertEqual(self.check(master, slave, keep_b=False), [("b_not_returned", gate.STOP, (6,))])

    def test_b_not_returned_ignores_a_loan_from_a_renewed_in_the_master(self):
        # R151: the master owns the contract end and wage of A's player on loan at B
        master, slave = ret.loan_pair(A, B)
        ret.renew(master, ret.LOAN_SLOT)
        self.assertEqual(self.check(master, slave, keep_b=False), [])
        slave[layout.player_off(ret.LOAN_SLOT) + 0x30] = 9    # his other bytes still count
        self.assertEqual(self.check(master, slave, keep_b=False),
                         [("b_not_returned", gate.STOP, (ret.LOAN_SLOT,))])

    def test_b_not_returned_on_a_renewal_of_an_ended_loan(self):
        master, slave = ret.loan_pair(A, B, marked=False)
        ret.renew(master, ret.LOAN_SLOT)
        self.assertEqual(self.check(master, slave, keep_b=False),
                         [("b_not_returned", gate.STOP, (ret.LOAN_SLOT,))])

    def test_b_not_returned_on_squad_parts(self):
        master, slave = pair()
        with_b_players(master, slave)
        slave[layout.club_off(B) + 0x29A] = 7                 # a shirt number
        self.assertEqual(self.check(master, slave, keep_b=False), [("b_not_returned", gate.STOP, ())])

    def test_b_records_are_not_checked_on_a_jump_without_keep_b(self):
        # handled by the caller (falls back to keep_b True), not by the gate
        master, slave = pair()
        with_b_players(master, slave)
        struct.pack_into("<HBB", slave, layout.player_off(6) + CONTRACT_END_REL, 2029, 6, 30)
        self.assertEqual(self.check(master, slave, keep_b=False, days=3), [])

    def test_b_kept(self):
        master, slave = pair()
        with_b_players(master, slave)
        struct.pack_into("<HBB", slave, layout.player_off(6) + CONTRACT_END_REL, 2029, 6, 30)
        for days in (0, 3):
            with self.subTest(days=days):
                self.assertEqual(self.check(bytearray(master), slave, keep_b=True, days=days),
                                 [("b_kept", gate.NOTE, ())])


class ExplainedGateTest(unittest.TestCase):
    """Ruling R63 (1): `explained` = the players of the deals delivered in this step."""
    LOAN_END_REL = 0x13C

    def check(self, master, slave, explained=frozenset()):
        r = loop_result(master)
        return codes(gate.check_loop(bytes(master), bytes(slave), A, B, r, False, explained=explained))

    def sold_to_b(self):
        """A's player 90 (slot 9) sold to B in the master; the slave still has him at A."""
        master, slave = pair()
        with_b_players(master, slave)
        syncfake.put_player(slave, 9, 90, A)
        syncfake.put_player(master, 9, 90, B)
        syncfake.put_squad(master, B, [(5, 77), (6, 78), (9, 90)])
        return master, slave

    def test_explained_empty_is_todays_check(self):
        cases = []
        master, slave = pair()
        with_b_players(master, slave)
        cases.append(("same", master, slave))
        m2, s2 = bytearray(master), bytearray(slave)
        struct.pack_into("<HBB", s2, layout.player_off(6) + CONTRACT_END_REL, 2029, 6, 30)
        cases.append(("record", m2, s2))
        m3, s3 = bytearray(master), bytearray(slave)
        s3[layout.club_off(B) + 0x29A] = 7
        cases.append(("squad part", m3, s3))
        cases.append(("deal", *self.sold_to_b()))
        for name, m, s in cases:
            with self.subTest(name):
                r = loop_result(m)
                self.assertEqual(gate.check_loop(bytes(m), bytes(s), A, B, r, False, explained=frozenset()),
                                 gate.check_loop(bytes(m), bytes(s), A, B, r, False))
        self.assertEqual(self.check(*self.sold_to_b()), [("b_not_returned", gate.STOP, (9,))])

    def test_an_explained_record_is_left_out_another_still_stops(self):
        master, slave = pair()
        with_b_players(master, slave)
        struct.pack_into("<HBB", master, layout.player_off(6) + self.LOAN_END_REL, 2027, 6, 30)
        self.assertEqual(self.check(master, slave), [("b_not_returned", gate.STOP, (6,))])
        self.assertEqual(self.check(master, slave, frozenset({78})), [])
        # the explained player's slot left out, another B player's difference still stops
        struct.pack_into("<HBB", slave, layout.player_off(5) + CONTRACT_END_REL, 2029, 6, 30)
        self.assertEqual(self.check(master, slave, frozenset({78})), [("b_not_returned", gate.STOP, (5,))])
        # an explained id that is no B player opens nothing
        self.assertEqual(self.check(master, slave, frozenset({4242})), [("b_not_returned", gate.STOP, (5, 6))])

    def test_a_deal_moving_a_player_compares_the_squad_by_ids(self):
        master, slave = self.sold_to_b()
        self.assertEqual(self.check(master, slave, frozenset({90})), [])
        # a leaver: B's 78 sold to A in the master
        m2, s2 = pair()
        with_b_players(m2, s2)
        syncfake.put_player(m2, 6, 78, A)
        syncfake.put_squad(m2, B, [(5, 77)])
        self.assertEqual(self.check(m2, s2), [("b_not_returned", gate.STOP, (6,))])
        self.assertEqual(self.check(m2, s2, frozenset({78})), [])
        # one id more in the master's B than the deal explains
        more, s_more = bytearray(master), bytearray(slave)
        syncfake.put_player(more, 7, 91, B)
        syncfake.put_player(s_more, 7, 91, B)
        syncfake.put_squad(more, B, [(5, 77), (6, 78), (9, 90), (7, 91)])
        self.assertEqual(self.check(more, s_more, frozenset({90})), [("b_not_returned", gate.STOP, ())])
        # one id less: 78 gone from the master's B list, not explained
        less = bytearray(master)
        syncfake.put_squad(less, B, [(5, 77), (9, 90)])
        self.assertEqual(self.check(less, slave, frozenset({90})), [("b_not_returned", gate.STOP, ())])
        # another B player's record still stops while the squad passes by ids
        other = bytearray(master)
        struct.pack_into("<HBB", other, layout.player_off(5) + CONTRACT_END_REL, 2029, 6, 30)
        self.assertEqual(self.check(other, slave, frozenset({90})), [("b_not_returned", gate.STOP, (5,))])

    def test_an_option_keeps_the_byte_compare_of_the_squad(self):
        # an option: the explained player changes no club, so B's squad parts are bytes
        master, slave = pair()
        with_b_players(master, slave)
        master[layout.player_off(6) + 0x11A] = 1              # his record differs: left out
        self.assertEqual(self.check(master, slave, frozenset({78})), [])
        master[layout.club_off(B) + 0x29A] = 7                # a shirt number: still bytes
        self.assertEqual(self.check(master, slave, frozenset({78})), [("b_not_returned", gate.STOP, ())])
        # a deal that moves a player compares per id (R66 (1)): the newcomer's own shirt
        # passes there, another player's shirt (77's, entry 0) stops
        m2, s2 = self.sold_to_b()
        m2[layout.club_off(B) + 0x29A + 2 * 2] = 7
        self.assertEqual(self.check(m2, s2, frozenset({90})), [])
        m2[layout.club_off(B) + 0x29A] = 7
        self.assertEqual(self.check(m2, s2, frozenset({90})), [("b_not_returned", gate.STOP, ())])

    def test_by_ids_compares_every_player_outside_explained(self):
        # R66 (1): with a deal that moves a player, B's squad parts are compared per player
        # id for every player outside `explained`: his entry word, his shirt, his order;
        # the count byte; the bytes of the squad parts outside the per-entry arrays
        club = layout.club_off(B)
        shirts = club + layout.SHIRTS_REL

        def sold():
            m, s = self.sold_to_b()
            for blk, n in ((m, 3), (s, 2)):
                struct.pack_into("<%dH" % n, blk, shirts, *range(1, n + 1))
            m[shirts + 4] = 12                      # the newcomer's shirt: his own
            return m, s

        def left():
            m, s = pair()
            with_b_players(m, s)
            syncfake.put_player(m, 6, 78, A)
            syncfake.put_squad(m, B, [(5, 77)])
            struct.pack_into("<H", m, shirts, 1)
            struct.pack_into("<2H", s, shirts, 1, 2)
            return m, s
        for make, explained in ((sold, frozenset({90})), (left, frozenset({78}))):
            m, s = make()
            self.assertEqual(self.check(m, s, explained), [], make.__name__)
        stops = []
        m, s = sold()
        m[shirts] = 9                                   # 77's shirt in the master
        stops.append(("shirt of 77, master", m, s, frozenset({90})))
        m, s = sold()
        s[shirts + 2] = 9                               # 78's shirt in the slave
        stops.append(("shirt of 78, slave", m, s, frozenset({90})))
        m, s = sold()
        m[club + layout.SQUAD_LIST_REL + 2] = 1         # the high word of 77's entry
        stops.append(("entry word of 77", m, s, frozenset({90})))
        m, s = sold()
        syncfake.put_squad(m, B, [(6, 78), (5, 77), (9, 90)])
        struct.pack_into("<3H", m, shirts, 2, 1, 12)
        stops.append(("77 and 78 swapped, shirts with them", m, s, frozenset({90})))
        m, s = sold()
        syncfake.put_squad(m, B, [(5, 77), (6, 78), (9, 90), (5, 77)])
        stops.append(("77 twice", m, s, frozenset({90})))
        m, s = sold()
        syncfake.put_squad(m, B, [(5, 77), (6, 78), (9, 90), (9, 90)])
        stops.append(("the newcomer twice: the count byte (R67 (4))", m, s, frozenset({90})))
        for rel in (0x294, 0x295, 0x299, 0x2EA, 0x2EB):
            m, s = sold()
            m[club + rel] ^= 0x07
            stops.append(("squad-part byte +0x%X" % rel, m, s, frozenset({90})))
        m, s = left()
        m[shirts] = 9                                   # 77's shirt, a leaver's deal
        stops.append(("shirt of 77, leaver's deal", m, s, frozenset({78})))
        for name, m, s, explained in stops:
            with self.subTest(name):
                self.assertEqual(self.check(m, s, explained), [("b_not_returned", gate.STOP, ())])


class BLoansGateTest(unittest.TestCase):
    """Ruling R66 (2): at the same date the loan fields of every player B has loaned out."""
    SLOT, PLAYER = 9, 90

    def check(self, master, slave, explained=frozenset(), days=0):
        r = loop_result(master, days_jumped=days)
        return [f for f in codes(gate.check_loop(bytes(master), bytes(slave), A, B, r, False, explained=explained))
                if f[0] not in ("jump", "jump_losses")]

    def loaned(self, club=C):
        """B's player 90 (slot 9) at `club` on loan from B until 30/06/2027, in both worlds."""
        master, slave = pair()
        with_b_players(master, slave)
        for blk in (master, slave):
            p = layout.player_off(self.SLOT)
            syncfake.put_player(blk, self.SLOT, self.PLAYER, club)
            struct.pack_into("<I", blk, p + layout.PLAYER_PREV_CLUB, B)
            blk[p + layout.PLAYER_LOAN_FLAG] = 1
            struct.pack_into("<HBB", blk, p + layout.PLAYER_LOAN_END, 2027, 6, 30)
        return master, slave

    def test_the_same_loan_stops_nothing(self):
        for club in (A, C):
            self.assertEqual(self.check(*self.loaned(club)), [])

    def test_a_loan_field_that_differs_stops(self):
        p = layout.player_off(self.SLOT)
        edits = (("owner", p + layout.PLAYER_PREV_CLUB, struct.pack("<I", A)),
                 ("loan end", p + layout.PLAYER_LOAN_END, b"\xeb\x07\x01\x1f"),
                 ("no loan end", p + layout.PLAYER_LOAN_END, layout.LOAN_END_NONE),
                 ("loan flag", p + layout.PLAYER_LOAN_FLAG, b"\x00"))
        for club in (A, C):
            for world in ("master", "slave"):
                for name, off, value in edits:
                    with self.subTest(club=hex(club), world=world, field=name):
                        master, slave = self.loaned(club)
                        blk = master if world == "master" else slave
                        blk[off:off + len(value)] = value
                        stop = ("loan_differs", gate.STOP, (self.PLAYER, B))
                        self.assertEqual(self.check(master, slave), [stop])
                        # an explained player (a delivered deal) is left out; nothing on a jump
                        self.assertEqual(self.check(master, slave, frozenset({self.PLAYER})), [])
                        syncfake.set_date(master, D(2026, 8, 4))
                        self.assertEqual(self.check(master, slave, days=3), [])

    def test_an_option_exercised_in_the_menus_stops(self):
        # the master's A took B's player for good (+0x130 B as the previous club, no loan)
        master, slave = self.loaned(A)
        p = layout.player_off(self.SLOT)
        master[p + layout.PLAYER_LOAN_FLAG] = 0
        master[p + layout.PLAYER_LOAN_END:p + layout.PLAYER_LOAN_END + 4] = layout.LOAN_END_NONE
        self.assertEqual(self.check(master, slave), [("loan_differs", gate.STOP, (self.PLAYER, B))])

    def test_a_loan_seen_by_its_end_alone(self):
        # R67 (4): +0x11A 0 in both worlds, a loan end other than none: still B's loan out
        master, slave = self.loaned(C)
        p = layout.player_off(self.SLOT)
        for blk in (master, slave):
            blk[p + layout.PLAYER_LOAN_FLAG] = 0
        self.assertEqual(self.check(master, slave), [])
        struct.pack_into("<HBB", master, p + layout.PLAYER_LOAN_END, 2027, 1, 31)
        self.assertEqual(self.check(master, slave), [("loan_differs", gate.STOP, (self.PLAYER, B))])

    def test_a_loan_seen_by_bit_0_alone(self):
        # F-12 (R120 S1): no loan end in either world and +0x11A with bit 0 set (3, 5: on loan
        # and listed): still B's loan out, so a difference in its byte stops. With
        # `layout.LOAN_MARK_BIT0` False only 1 marks a loan: these are no loan, no check
        p = layout.player_off(self.SLOT)
        for mark in (True, False):
            with self.subTest(bit0=mark), mock.patch.object(layout, "LOAN_MARK_BIT0", mark):
                master, slave = self.loaned(C)
                for blk in (master, slave):
                    blk[p + layout.PLAYER_LOAN_END:p + layout.PLAYER_LOAN_END + 4] = layout.LOAN_END_NONE
                    blk[p + layout.PLAYER_LOAN_FLAG] = 3
                self.assertEqual(self.check(master, slave), [])
                master[p + layout.PLAYER_LOAN_FLAG] = 5
                self.assertEqual(self.check(master, slave),
                                 [("loan_differs", gate.STOP, (self.PLAYER, B))] if mark else [])
                self.assertEqual(gate.loans_differ(bytes(master), bytes(slave), A, B),
                                 [gate.Finding("loan_differs", gate.STOP, (self.PLAYER, B))] if mark else [])

    def a_loan_to_b(self):
        """A's player 91 (slot 7) at B on loan from A until 30/06/2027, in both worlds."""
        master, slave = pair()
        with_b_players(master, slave)
        for blk in (master, slave):
            p = layout.player_off(7)
            syncfake.put_player(blk, 7, 91, B)
            struct.pack_into("<I", blk, p + layout.PLAYER_PREV_CLUB, A)
            blk[p + layout.PLAYER_LOAN_FLAG] = 1
            struct.pack_into("<HBB", blk, p + layout.PLAYER_LOAN_END, 2027, 6, 30)
            syncfake.put_squad(blk, B, [(5, 77), (6, 78), (7, 91)])
        return master, slave

    def test_a_loan_from_a_that_differs_stops(self):
        # R67 (1): the mirror for B's players on loan from A (one code, the owner A)
        self.assertEqual(self.check(*self.a_loan_to_b()), [])
        p = layout.player_off(7)
        exercised = ((p + layout.PLAYER_LOAN_FLAG, b"\x00"), (p + layout.PLAYER_LOAN_END, layout.LOAN_END_NONE))
        edits = (("exercised in the menus", exercised),
                 ("loan end", ((p + layout.PLAYER_LOAN_END, b"\xeb\x07\x01\x1f"),)),
                 ("owner", ((p + layout.PLAYER_PREV_CLUB, struct.pack("<I", C)),)))
        for world in ("master", "slave"):
            for name, writes in edits:
                with self.subTest(world=world, edit=name):
                    master, slave = self.a_loan_to_b()
                    blk = slave if world == "slave" else master
                    for off, value in writes:
                        blk[off:off + len(value)] = value
                    found = self.check(master, slave)
                    self.assertIn(("loan_differs", gate.STOP, (91, A)), found)
                    self.assertEqual(self.check(master, slave, frozenset({91})), [])
                    syncfake.set_date(master, D(2026, 8, 4))
                    self.assertEqual(self.check(master, slave, days=3), [])
        self.assertEqual(gate.loans_differ(*self.a_loan_to_b(), A, B), [])

    def test_no_loan_of_b_no_check(self):
        # a player whose owner is another club, or B's previous player on no loan
        master, slave = self.loaned(C)
        p = layout.player_off(self.SLOT)
        for blk in (master, slave):
            struct.pack_into("<I", blk, p + layout.PLAYER_PREV_CLUB, E)
        master[p + layout.PLAYER_LOAN_FLAG] = 0
        self.assertEqual(self.check(master, slave), [])
        master, slave = self.loaned(C)
        for blk in (master, slave):
            blk[p + layout.PLAYER_LOAN_FLAG] = 0
            blk[p + layout.PLAYER_LOAN_END:p + layout.PLAYER_LOAN_END + 4] = layout.LOAN_END_NONE
        struct.pack_into("<I", master, p + layout.PLAYER_WAGE, 99)
        self.assertEqual(self.check(master, slave), [])


class PurityTest(unittest.TestCase):
    def test_checks_do_not_mutate_inputs(self):
        master, slave = pair()
        loop.play(slave, B_MATCH, 2, 1)
        m0, s0 = bytes(master), bytes(slave)
        r = loop_result(master, kept_b_matches=(B_MATCH,))
        block0 = bytes(r.block)
        gate.check_loop(master, slave, A, B, r, False)
        gate.moved_players(master, slave, B)
        gate.lost_b_fixtures(slave, master, B)
        self.assertEqual((bytes(master), bytes(slave), bytes(r.block)), (m0, s0, block0))


# ---------------------------------------------------------------- golden

class GoldenLoopGateMixin:
    """check_loop on a loop golden; blocks are never printed."""
    case_id = ""
    keep_b = False

    @classmethod
    def setUpClass(cls):
        c = golden.case(cls.case_id)
        raw, cls.slave = golden.load(c["master"]), golden.load(c["live_before"])
        cls.b = c["b"]
        # Stage 11: a same-date golden master holds B as the spike's whole-stride return
        # left it, without the abilities of a B player whose slot s-1 is not B; `found` is
        # the check on the master as the stage-11 unit leaves it, `raw_found` on the golden one
        cls.master = golden.stage11_loop(cls.case_id, "master")
        res = transplant.loop_slave(cls.master, cls.slave, c["a"], cls.b, keep_b_players=cls.keep_b)
        cls.found = gate.check_loop(cls.master, cls.slave, c["a"], cls.b, res, cls.keep_b)
        res = transplant.loop_slave(raw, cls.slave, c["a"], cls.b, keep_b_players=cls.keep_b)
        cls.raw_found = gate.check_loop(raw, cls.slave, c["a"], cls.b, res, cls.keep_b)

    @classmethod
    def tearDownClass(cls):
        cls.found = cls.raw_found = cls.master = cls.slave = None

    def kinds(self, kind):
        return [f for f in self.found if f.kind == kind]


@golden.needs("loop_same_date_diff_r3")
class GoldenGateLoopSameDateDiffTest(GoldenLoopGateMixin, unittest.TestCase):
    case_id = "loop_same_date_diff_r3"

    def test_gate_loop_same_date_diff_r3(self):
        # 11 records differ in the daily bytes only (core counter 11): not a stop
        self.assertEqual(self.found, [])
        slots = clubs.club_player_slots(self.slave, self.master, self.b)
        self.assertEqual(len(overlay.club_record_differences(self.master, self.slave, slots, ())), 11)

    def test_gate_loop_same_date_diff_r3_stops_on_the_golden_master(self):
        # stage 11: player 9808's abilities (P(9807)+0x150) never reached the golden master
        self.assertEqual(self.raw_found, [gate.Finding("b_not_returned", gate.STOP, (9808,))])


@golden.needs("loop_same_date_same")
class GoldenGateLoopSameDateSameTest(GoldenLoopGateMixin, unittest.TestCase):
    case_id = "loop_same_date_same"

    def test_gate_loop_same_date_same(self):
        self.assertEqual(self.found, [])

    def test_gate_loop_same_date_same_stops_on_the_golden_master(self):
        # stage 11: player 728's abilities (P(727)+0x155) never reached the golden master
        self.assertEqual(self.raw_found, [gate.Finding("b_not_returned", gate.STOP, (728,))])


@golden.needs("loop_jump_keep_b")
class GoldenGateLoopJumpKeepBTest(GoldenLoopGateMixin, unittest.TestCase):
    case_id = "loop_jump_keep_b"
    keep_b = True

    def test_gate_loop_jump_keep_b(self):
        self.assertEqual(self.kinds(gate.STOP), [])
        self.assertEqual(self.kinds(gate.ASK),
                         [gate.Finding("jump", gate.ASK, (3, D(2026, 8, 23), D(2026, 8, 26)))])
        self.assertEqual(codes(self.kinds(gate.NOTE)),
                         [("jump_losses", gate.NOTE, (3,)), ("b_kept", gate.NOTE, ())])


@golden.needs("loop_jump_clash")
class GoldenGateLoopJumpClashTest(GoldenLoopGateMixin, unittest.TestCase):
    case_id = "loop_jump_clash"

    def test_gate_loop_jump_clash(self):
        self.assertEqual(self.kinds(gate.STOP), [])
        self.assertEqual(self.kinds(gate.ASK),
                         [gate.Finding("jump", gate.ASK, (12, D(2026, 10, 3), D(2026, 10, 15)))])
        self.assertEqual(codes(self.kinds(gate.NOTE)), [("jump_losses", gate.NOTE, (12,))])


class GoldenReturnGateTest(unittest.TestCase):
    """check_return on the three return goldens: no stop, no ask."""

    def check_case(self, case_id):
        c = golden.case(case_id)
        master, slave = golden.load(c["live_before"]), golden.load(c["slave"])
        res = returnb.return_b(master, slave, c["a"], c["b"])
        found = gate.check_return(master, slave, c["a"], c["b"], res)
        self.assertEqual([f for f in found if f.kind != gate.NOTE], [])
        return found

    @golden.needs("return_league_diff_r3")
    def test_gate_return_league_diff_r3(self):
        self.assertEqual(codes(self.check_case("return_league_diff_r3")),
                         [("match_returned", gate.NOTE, (3694, D(2026, 9, 19), 0x0421814B, 0x0422013B, 1, 0)),
                          ("table_recomputed", gate.NOTE, (0x52,))])

    @golden.needs("return_league_same")
    def test_gate_return_league_same(self):
        self.assertEqual(codes(self.check_case("return_league_same")), [("players_returned", gate.NOTE, ())])

    @golden.needs("return_cup_with_cupfix")
    def test_gate_return_cup_with_cupfix(self):
        self.assertEqual(codes(self.check_case("return_cup_with_cupfix")),
                         [("players_returned", gate.NOTE, ()), ("cup_placed", gate.NOTE, (1,))])


if __name__ == "__main__":
    unittest.main()
