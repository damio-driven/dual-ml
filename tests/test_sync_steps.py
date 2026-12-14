"""The sync step a loaded world needs: recipe, block to write and verdict (steps)."""
import dataclasses
import datetime
import struct
import unittest
from unittest import mock

from dualml.sync import SyncError, aimoves, clubs, deals, gate, layout, overlay, returnb, steps, transplant, usertables, verify
from tests import golden, syncfake
from tests import test_sync_birth as diff
from tests import test_sync_cups as cupsdata
from tests import test_sync_deals as dl
from tests import test_sync_loop as loop
from tests import test_sync_returnb as ret

D = datetime.date
A, B, C, E = diff.A, diff.B, diff.C, diff.E
LB = diff.LB
B_MATCH = loop.B_MATCH                   # B - E on 22/08/2026, first matchday of LB
CUP = loop.CUP
CONTRACT_END_REL = 0x108                 # date4, class c (sec 2.1): a renewal changes it
FORM_REL = 0x10E                         # inside PLAYER_TIME: the world's own time


def codes(step):
    return [(f.code, f.kind, f.data) for f in step.verdict.findings]


def dated(master_date, slave_date):
    """`test_sync_loop.loop_pair` (different leagues) at the given dates."""
    master, slave = loop.loop_pair()
    syncfake.set_date(master, master_date)
    syncfake.set_date(slave, slave_date)
    return master, slave


def with_b_players(master, slave):
    """B's players 77 (slot 5) and 78 (slot 6) in both blocks, same records."""
    for block in (master, slave):
        syncfake.put_player(block, 5, 77, B)
        syncfake.put_player(block, 6, 78, B)
        syncfake.put_squad(block, B, [(5, 77), (6, 78)])


def record(block, slot):
    lo, hi = layout.player_own_range(slot)     # stage 11: the bytes the player owns, not the stride
    return bytes(block[lo:hi])


def lone_cup_pair():
    """`test_sync_returnb.cup_pair` with the master two days ahead and only the
    placement of #5480 left: the slave's other later-round sides of B's tie emptied.
    The master's earlier-round #5470 gets E as the slave has it: with its home side
    empty on 25/08 it is a cup hole, a stop of its own (`CupHoleStepTest`)."""
    master, slave = ret.cup_pair()
    syncfake.set_date(master, D(2026, 9, 12))
    for number, side in ((5481, layout.RECORD_AWAY), (5482, layout.RECORD_HOME), (5483, layout.RECORD_HOME)):
        rec = ret.CUP_MD + 2 * layout.MATCHDAY_STRIDE + layout.MATCHDAY_RECORDS \
            + (number - 5480) * layout.MATCHDAY_RECORD_STRIDE + side
        struct.pack_into("<I", slave, rec, layout.NO_TOKEN)
    struct.pack_into("<I", master, ret.CUP_MD + layout.MATCHDAY_RECORDS + layout.RECORD_HOME, E)
    struct.pack_into("<I", master, layout.detail_off(5470) + layout.DETAIL_HOME, E)
    return master, slave


NEXT = 5480                              # B - C, the round after #5473 B - E


def next_round_pair():
    """(master, slave) at 25/09/2026: B won #5473 (01/09) and played #5480 (20/09) in
    the slave; the master has #5473 unplayed and #5480 with its home side empty."""
    master, slave = dated(D(2026, 9, 25), D(2026, 9, 25))
    for block, home in ((slave, B), (master, layout.NO_TOKEN)):
        syncfake.put_matchday(block, ret.CUP_MD, CUP, 0, [(5473, B, E)])
        syncfake.put_detail(block, 5473, CUP, 0, D(2026, 9, 1), B, E)
        syncfake.put_matchday(block, ret.CUP_MD + layout.MATCHDAY_STRIDE, CUP, 1, [(NEXT, home, C)])
        syncfake.put_detail(block, NEXT, CUP, 1, D(2026, 9, 20), home, C)
    loop.play(slave, 5473, 2, 0, entry=0x11)
    loop.play(slave, NEXT, 1, 0, entry=0x12)
    return master, slave


class MasterStepTest(unittest.TestCase):
    def test_master_step_returns_results_before_the_slave_date_without_players(self):
        master, slave = dated(D(2026, 8, 1), D(2026, 8, 25))
        ret.with_player(master, slave)                        # the slave's version of player 77
        loop.play(slave, B_MATCH, 2, 1, entry=0x33)
        m0, s0 = bytes(master), bytes(slave)
        step = steps.master_step(m0, s0, A, B)
        self.assertEqual((step.recipe, step.verdict.kind, step.b_digest, step.keep_b),
                         ("return_b", gate.GO, None, False))
        self.assertEqual(codes(step), [("match_returned", gate.NOTE, (B_MATCH, D(2026, 8, 22), B, E, 2, 1)),
                                       ("table_recomputed", gate.NOTE, (LB,))])
        self.assertIsInstance(step.block, bytes)
        self.assertEqual(step.block, bytes(returnb.return_b(m0, s0, A, B).block))
        self.assertEqual(ret.result_bytes(step.block, B_MATCH), ret.result_bytes(s0, B_MATCH))
        self.assertEqual(record(step.block, 5), record(m0, 5))   # no player at different dates
        self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def test_master_step_copies_players_at_the_same_date_and_gives_the_digest(self):
        master, slave = dated(D(2026, 8, 25), D(2026, 8, 25))
        ret.with_player(master, slave)
        step = steps.master_step(bytes(master), bytes(slave), A, B)
        self.assertEqual((step.recipe, step.verdict.kind), ("return_b", gate.GO))
        self.assertEqual(codes(step), [("players_returned", gate.NOTE, ())])
        self.assertEqual(record(step.block, 5), record(slave, 5))
        self.assertEqual(step.b_digest, overlay.club_digest(bytes(slave), B))
        self.assertEqual(overlay.club_digest(step.block, B), step.b_digest)   # B as the slave has it

    def test_master_step_gives_no_digest_with_a_stop(self):
        master, slave = dated(D(2026, 8, 25), D(2026, 8, 25))
        loop.play(master, B_MATCH, 1, 0, entry=0x44)          # the master's AI result
        loop.play(slave, B_MATCH, 0, 2, entry=0x55)
        step = steps.master_step(bytes(master), bytes(slave), A, B)
        self.assertEqual((step.recipe, step.verdict.kind, step.block, step.b_digest),
                         ("return_b", gate.STOP, None, None))
        self.assertIn(("master_played_b", gate.STOP, (B_MATCH,)), codes(step))

    def test_master_step_only_places_cups_when_the_master_is_ahead(self):
        master, slave = lone_cup_pair()
        loop.play(slave, B_MATCH, 2, 1, entry=0x33)           # a result: not returned from behind
        # F-3 correction (ii) (T19; before: the cup winners placed): the master ahead lacks it
        step = steps.master_step(bytes(master), bytes(slave), A, B)
        self.assertEqual((step.recipe, step.block, codes(step)),
                         ("none", None, [("result_not_in_master", gate.STOP, (B_MATCH,))]))
        loop.play(master, B_MATCH, 2, 1, entry=0x33)          # the same result in the master
        m0 = bytes(master)
        step = steps.master_step(m0, bytes(slave), A, B)
        self.assertEqual((step.recipe, step.verdict.kind, step.b_digest), ("place_cup", gate.GO, None))
        self.assertEqual(codes(step), [("cup_placed", gate.NOTE, (1,))])
        self.assertEqual(syncfake.diff_ranges(step.block, m0), ret.placement_ranges())

    def test_master_step_runs_return_twice_for_a_next_round_match(self):
        master, slave = next_round_pair()
        m0, s0 = bytes(master), bytes(slave)
        once = returnb.return_b(m0, s0, A, B)                 # F14: #5480 waits for its side
        self.assertEqual((once.matches, once.cup_placements, once.skipped), ((5473,), 1, (NEXT,)))
        step = steps.master_step(m0, s0, A, B)
        self.assertEqual((step.recipe, step.verdict.kind), ("return_b", gate.GO))
        self.assertEqual(codes(step), [("match_returned", gate.NOTE, (5473, D(2026, 9, 1), B, E, 2, 0)),
                                       ("match_returned", gate.NOTE, (NEXT, D(2026, 9, 20), B, C, 1, 0)),
                                       ("players_returned", gate.NOTE, ()),
                                       ("cup_placed", gate.NOTE, (1,))])
        for number in (5473, NEXT):
            self.assertEqual(ret.result_bytes(step.block, number), ret.result_bytes(s0, number))
        self.assertTrue(step.block[layout.detail_off(NEXT) + layout.DETAIL_FLAGS] & layout.FLAG_PLAYED)
        home = layout.detail_off(NEXT) + layout.DETAIL_HOME
        self.assertEqual(struct.unpack_from("<I", step.block, home)[0], B)

    def test_master_step_keeps_a_result_the_first_return_overwrote(self):
        # F14 merge: the master's own result of #5473 is overwritten by the first call
        # only; the second call (after the cup side is placed) sees nothing to overwrite
        master, slave = next_round_pair()
        loop.play(master, 5473, 0, 3, entry=0x44)             # the master's AI result
        m0, s0 = bytes(master), bytes(slave)
        once = returnb.return_b(m0, s0, A, B)
        self.assertEqual(([o.number for o in once.overwritten], once.cup_placements, once.skipped),
                         ([5473], 1, (NEXT,)))
        twice = returnb.return_b(bytes(once.block), s0, A, B)
        self.assertEqual(twice.overwritten, ())
        step = steps.master_step(m0, s0, A, B)
        self.assertEqual((step.verdict.kind, step.block, step.b_digest), (gate.STOP, None, None))
        self.assertIn(("master_played_b", gate.STOP, (5473,)), codes(step))

    def test_master_step_nothing_to_do_gives_no_block(self):
        master, slave = dated(D(2026, 8, 25), D(2026, 8, 25))
        step = steps.master_step(bytes(master), bytes(slave), A, B)
        self.assertEqual((step.recipe, step.block, step.verdict.kind), ("return_b", None, gate.GO))
        self.assertEqual(step.b_digest, overlay.club_digest(bytes(slave), B))
        syncfake.set_date(master, D(2026, 8, 27))             # ahead, nothing to place
        step = steps.master_step(bytes(master), bytes(slave), A, B)
        self.assertEqual(step, steps.Step("place_cup", None, gate.verdict([])))

    def test_master_step_on_a_moved_player(self):
        master, slave = ret.bought_from_c()                   # the slave bought player 88 from C
        base = bytearray(slave)
        syncfake.put_squad(base, B, [(5, 77)])                # the slave received B without him
        # without a base: a stop, no recipe
        with mock.patch.object(returnb, "return_b") as recipe:
            step = steps.master_step(bytes(master), bytes(slave), A, B, None)
        recipe.assert_not_called()
        self.assertEqual((step.recipe, step.block, step.verdict.kind, step.b_digest),
                         ("none", None, gate.STOP, None))
        self.assertEqual(codes(step), [("ai_move_no_base", gate.STOP, (1,))])
        # R167: with the base, the slave's purchase is carried (before: the stop `slave_arrival`)
        for block in (master, slave):
            for token in (B, C, layout.USER_SHEET):
                entry = layout.sheet_off(token)
                struct.pack_into("<I", block, entry + layout.SHEET_INDEX, token & layout.CLUB_INDEX_MASK)
        step = steps.master_step(bytes(master), bytes(slave), A, B, bytes(base), accept_b_market=True)
        self.assertEqual((step.recipe, step.verdict.kind), ("return_b", gate.GO))
        self.assertEqual(codes(step)[0], ("market_carried", gate.NOTE, (88, "arrival", C, B)))
        self.assertEqual((clubs.squad(step.block, C), clubs.squad(step.block, B)), ([], [(5, 77), (8, 88)]))


class SlaveStepTest(unittest.TestCase):
    def step(self, master, slave, digest):
        return steps.slave_step(bytes(master), bytes(slave), A, B, digest)

    def test_slave_step_none_when_the_slave_is_ahead(self):
        master, slave = dated(D(2026, 8, 20), D(2026, 8, 25))
        self.assertEqual(self.step(master, slave, None), steps.Step("none", None, gate.Verdict(gate.GO, ())))

    def test_slave_step_stops_when_the_master_passed_a_b_match(self):
        # Review Focus 4: the user played on in the master past B's match of 22/08
        master, slave = dated(D(2026, 8, 26), D(2026, 8, 20))
        loop.play(master, B_MATCH, 1, 1, entry=0x55)
        with mock.patch.object(transplant, "loop_slave") as recipe:
            step = self.step(master, slave, overlay.club_digest(bytes(slave), B))
        recipe.assert_not_called()
        self.assertEqual((step.recipe, step.block, step.verdict.kind), ("loop_slave", None, gate.STOP))
        self.assertEqual(codes(step), [("master_played_b", gate.STOP, (B_MATCH,))])

    def test_slave_step_stops_on_a_moved_player(self):
        master, slave = ret.moved_to_c()                      # the master's AI moved player 77
        digest = overlay.club_digest(bytes(slave), B)
        for base, want in ((bytes(slave), ("ai_moves_to_undo", gate.STOP, (1,))),   # R11: the master undoes it
                           (None, ("ai_move_no_base", gate.STOP, (1,)))):
            with self.subTest(base=base is not None):
                step = steps.slave_step(bytes(master), bytes(slave), A, B, digest, base)
                self.assertEqual((step.recipe, step.block), ("loop_slave", None))
                self.assertEqual(codes(step), [want])

    def test_slave_step_same_date_needs_the_digest(self):
        master, slave = dated(D(2026, 8, 25), D(2026, 8, 25))
        with_b_players(master, slave)
        stale = overlay.club_digest(bytes(slave), B)
        slave[layout.player_off(6) + CONTRACT_END_REL] = 9    # renewed in the slave after that digest
        for digest in (None, stale):
            with self.subTest(digest=digest):
                with mock.patch.object(transplant, "loop_slave") as recipe:
                    step = self.step(master, slave, digest)
                recipe.assert_not_called()
                self.assertEqual(step, steps.Step("loop_slave", None,
                                                  gate.verdict([gate.Finding("b_not_returned", gate.STOP)])))

    def test_slave_step_same_date_with_digest_gives_the_loop_block(self):
        master, slave = dated(D(2026, 8, 25), D(2026, 8, 25))
        with_b_players(master, slave)
        m0, s0 = bytes(master), bytes(slave)
        step = self.step(master, slave, overlay.club_digest(s0, B))
        self.assertEqual((step.recipe, step.verdict, step.keep_b, step.b_digest),
                         ("loop_slave", gate.Verdict(gate.GO, ()), False, None))
        self.assertEqual(step.block, bytes(transplant.loop_slave(m0, s0, A, B).block))
        self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def jump_pair(self):
        master, slave = dated(D(2026, 8, 13), D(2026, 8, 10))
        with_b_players(master, slave)
        return master, slave

    def jump_codes(self, step):
        """The findings other than the jump's ask and note, which are checked."""
        found = codes(step)
        jump = ("jump", "jump_losses")
        self.assertEqual([f for f in found if f[0] in jump],
                         [("jump", gate.ASK, (3, D(2026, 8, 10), D(2026, 8, 13))),
                          ("jump_losses", gate.NOTE, (3,))])
        return [f for f in found if f[0] not in jump]

    def test_slave_step_jump_keeps_b_when_the_master_never_got_it(self):
        master, slave = self.jump_pair()
        slave[layout.player_off(6) + CONTRACT_END_REL] = 9    # renewed in the slave, never returned
        step = self.step(master, slave, None)
        self.assertEqual((step.recipe, step.verdict.kind, step.keep_b), ("loop_slave", gate.ASK, True))
        self.assertEqual(self.jump_codes(step), [("b_kept", gate.NOTE, ())])
        for slot in (5, 6):
            self.assertEqual(record(step.block, slot), record(slave, slot))
        self.assertEqual(step.block, bytes(transplant.loop_slave(bytes(master), bytes(slave), A, B,
                                                                  keep_b_players=True).block))

    def test_slave_step_jump_takes_the_master_records_when_returned(self):
        master, slave = self.jump_pair()
        master[layout.player_off(6) + FORM_REL] = 7           # the master's own three days
        step = self.step(master, slave, overlay.club_digest(bytes(slave), B))
        self.assertEqual((step.recipe, step.verdict.kind, step.keep_b), ("loop_slave", gate.ASK, False))
        self.assertEqual(self.jump_codes(step), [])
        self.assertEqual(record(step.block, 6), record(master, 6))

    def test_slave_step_jump_falls_back_to_keep_b_when_the_ai_renewed_a_contract(self):
        master, slave = self.jump_pair()
        struct.pack_into("<HBB", master, layout.player_off(6) + CONTRACT_END_REL, 2029, 6, 30)
        step = self.step(master, slave, overlay.club_digest(bytes(slave), B))
        self.assertEqual((step.recipe, step.verdict.kind, step.keep_b), ("loop_slave", gate.ASK, True))
        self.assertEqual(self.jump_codes(step),
                         [("ai_touched_b", gate.NOTE, (1,)), ("b_kept", gate.NOTE, ())])
        self.assertEqual(record(step.block, 6), record(slave, 6))

    def test_slave_step_jump_ignores_the_masters_renewal_of_a_loan_from_a(self):
        # R151: not `ai_touched_b`: the master owns the contract of A's player on loan at B
        master, slave = ret.loan_pair(A, B)
        syncfake.set_date(master, D(2026, 8, 13))
        syncfake.set_date(slave, D(2026, 8, 10))
        ret.renew(master, ret.LOAN_SLOT)
        step = self.step(master, slave, overlay.club_digest(bytes(slave), B))
        self.assertEqual((step.recipe, step.keep_b), ("loop_slave", False))
        self.assertEqual(self.jump_codes(step), [])
        self.assertEqual(ret.owned(step.block, ret.LOAN_SLOT), ret.owned(master, ret.LOAN_SLOT))

    def test_slave_step_same_date_loan_renewals_in_their_owner_worlds(self):
        # R151: A's renewal of its player at B is not `b_not_returned`; B's renewal of its
        # player at A is kept in the slave and is not `outside_overlay`
        master, slave = ret.loan_pair(A, B)
        ret.loaned(master, 8, 92, B, A)
        ret.loaned(slave, 8, 92, B, A)
        syncfake.put_squad(master, A, [(8, 92)])
        syncfake.put_squad(slave, A, [(8, 92)])
        for block in (master, slave):
            syncfake.set_date(block, D(2026, 8, 25))
        ret.renew(master, ret.LOAN_SLOT)
        ret.renew(slave, 8, 2031, 5000)
        step = self.step(master, slave, overlay.club_digest(bytes(slave), B))
        self.assertEqual((step.recipe, step.verdict.kind, codes(step)), ("loop_slave", gate.GO, []))
        self.assertEqual(ret.owned(step.block, ret.LOAN_SLOT), ret.owned(master, ret.LOAN_SLOT))
        self.assertEqual(ret.owned(step.block, 8), ret.owned(slave, 8))

    def test_slave_step_stops_outside_the_overlay(self):
        master, slave = dated(D(2026, 8, 25), D(2026, 8, 25))
        digest = overlay.club_digest(bytes(slave), B)
        with mock.patch.object(verify, "outside_overlay", return_value=[(0x10, 0x12), (0x40, 0x41)]):
            step = self.step(master, slave, digest)
        self.assertEqual(step, steps.Step("loop_slave", None, gate.verdict([gate.Finding(
            "outside_overlay", gate.STOP, (2,))])))

    def test_slave_step_kept_result_is_also_outside_the_overlay(self):
        master, slave = dated(D(2026, 8, 25), D(2026, 8, 25))
        loop.play(slave, B_MATCH, 2, 1, entry=0x33)           # kept by the loop: B's league changes
        step = self.step(master, slave, overlay.club_digest(bytes(slave), B))
        self.assertEqual((step.block, step.verdict.kind), (None, gate.STOP))
        self.assertEqual([f[0] for f in codes(step)], ["result_not_returned", "outside_overlay"])
        self.assertGreater(codes(step)[-1][2][0], 0)


class CupHoleStepTest(unittest.TestCase):
    """Review Focus 4: a block to write that holds a cup record with one empty side on a
    day the game will process before its next stop is a stop."""

    def hole_pair(self):
        """Both at 25/08 (next stops 27/08); in the master an AI tie #6002 on 26/08 with
        its home side empty, its feeders played on 20/08."""
        master, slave = dated(D(2026, 8, 25), D(2026, 8, 25))
        with_b_players(master, slave)
        cupsdata.bracket(master, md=ret.CUP_MD, feed_day=D(2026, 8, 20), day=D(2026, 8, 26))
        return master, slave

    def test_transplant_carrying_a_hole_is_a_stop(self):
        master, slave = self.hole_pair()
        step = steps.slave_step(bytes(master), bytes(slave), A, B, overlay.club_digest(bytes(slave), B))
        self.assertEqual((step.recipe, step.block, step.verdict.kind), ("loop_slave", None, gate.STOP))
        self.assertEqual(codes(step), [("cup_hole", gate.STOP, ((cupsdata.HOLE,), D(2026, 8, 26), "slave"))])

    def test_return_carrying_a_hole_is_a_stop(self):
        master, slave = self.hole_pair()
        step = steps.master_step(bytes(master), bytes(slave), A, B)
        self.assertEqual((step.recipe, step.block, step.verdict.kind, step.b_digest),
                         ("return_b", None, gate.STOP, None))
        self.assertEqual(codes(step), [("players_returned", gate.NOTE, ()),
                                       ("cup_hole", gate.STOP, ((cupsdata.HOLE,), D(2026, 8, 26), "master"))])


    def test_return_of_a_lost_tie_with_the_next_round_before_the_next_stop_is_a_stop(self):
        # R4: B loses #5473 to E on the master's date; the placement waits for the round
        # gate, and the master's game never places a winner written from outside
        master, slave = dated(D(2026, 8, 25), D(2026, 8, 25))
        with_b_players(master, slave)
        for block, home in ((slave, E), (master, layout.NO_TOKEN)):
            syncfake.put_matchday(block, ret.CUP_MD, CUP, 46, [(5473, B, E)])
            syncfake.put_detail(block, 5473, CUP, 46, D(2026, 8, 25), B, E)
            syncfake.put_matchday(block, ret.CUP_MD + layout.MATCHDAY_STRIDE, CUP, 47, [(NEXT, home, C)])
            syncfake.put_detail(block, NEXT, CUP, 47, D(2026, 8, 26), home, C)
        loop.play(slave, 5473, 0, 2, entry=0x11)
        step = steps.master_step(bytes(master), bytes(slave), A, B)
        self.assertEqual((step.recipe, step.block, step.verdict.kind, step.b_digest),
                         ("return_b", None, gate.STOP, None))
        self.assertEqual(codes(step), [("match_returned", gate.NOTE, (5473, D(2026, 8, 25), B, E, 0, 2)),
                                       ("players_returned", gate.NOTE, ()),
                                       ("cup_hole", gate.STOP, ((NEXT,), D(2026, 8, 26), "master"))])


class SyncErrorTest(unittest.TestCase):
    def test_sync_error_becomes_a_stop_with_no_block(self):
        # F-3: the jump out of a deadline day of this test (before: the transplant's refusal) is
        # now W2's walk (giro) or the named stop `deadline_jump`; any other SyncError of a recipe
        # is still a stop `sync_error` with no block
        master, slave = dated(D(2026, 8, 25), D(2026, 8, 25))
        with_b_players(master, slave)
        with mock.patch.object(transplant, "loop_slave", side_effect=SyncError("a broken block")):
            step = steps.slave_step(bytes(master), bytes(slave), A, B, overlay.club_digest(bytes(slave), B))
        self.assertEqual((step.recipe, step.block, step.verdict.kind), ("loop_slave", None, gate.STOP))
        self.assertEqual(codes(step), [("sync_error", gate.STOP, ("a broken block",))])

    def test_a_pair_that_is_not_one_is_a_sync_error(self):
        master, slave = dated(D(2026, 8, 25), D(2026, 8, 25))
        for step in (steps.master_step(bytes(slave), bytes(master), A, B),
                     steps.slave_step(bytes(slave), bytes(master), A, B, None)):
            self.assertEqual((step.recipe, step.block, step.verdict.kind), ("none", None, gate.STOP))
            self.assertEqual(step.verdict.findings[0].code, "sync_error")


# the deadline days of `transplant.loop_slave`'s refusal, each with a later master
DEADLINE_JUMPS = ((D(2026, 9, 3), D(2026, 8, 31)), (D(2027, 2, 4), D(2027, 1, 31)))


class SlaveLivesDayTest(unittest.TestCase):
    """F-2 (stage 19, D4; ruling R65): a slave on a transfer deadline day with a later
    master is the jump `transplant.loop_slave` refuses; where the turn rule says the slave
    lives that day alone (`giro`, row 6), the slave's step has nothing to write and says
    so in a note, no `sync_error`. Ruling R69 (1): every lived day F of the jump the turn
    rule names (`gate.lived_day_crossed`, `ds <= F < dm`). The stops before the loop keep
    their priority (R66)."""

    def step(self, master, slave, digest="own", base=None, pending=()):
        digest = overlay.club_digest(bytes(slave), B) if digest == "own" else digest
        return steps.slave_step(bytes(master), bytes(slave), A, B, digest, base, pending)

    def test_deadline_day_with_a_later_master_is_nothing_to_write(self):
        from dualml.sync import giro
        for master_date, slave_date in DEADLINE_JUMPS:
            for digest in ("own", None):
                with self.subTest(slave=slave_date, digest=digest):
                    master, slave = dated(master_date, slave_date)
                    with_b_players(master, slave)
                    m0, s0 = bytes(master), bytes(slave)
                    move = giro.next_move(m0, s0, A, B, None)
                    self.assertEqual((move.world, move.reason, move.data), ("slave", "boundary", (slave_date,)))
                    # R70: the loop runs once, as a dry probe that may leave the deadline day
                    with mock.patch.object(transplant, "loop_slave", wraps=transplant.loop_slave) as probe:
                        step = self.step(m0, s0, digest)
                    self.assertEqual(probe.call_count, 1)
                    self.assertTrue(probe.call_args.kwargs["allow_deadline_jump"])
                    self.assertEqual(step, steps.Step("none", None, gate.verdict(
                        [gate.Finding("slave_lives_day", gate.NOTE, (slave_date,))])))
                    self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def test_the_stops_before_the_loop_keep_their_priority(self):
        from tests import test_sync_aimoves as ai
        master_date, slave_date = DEADLINE_JUMPS[1]
        # a deal written in the master (R66: deal_needs_same_date first)
        master, slave = dated(master_date, slave_date)
        step = self.step(master, slave, pending=[a_deal(deals.SALE_AB, "master_written")])
        self.assertEqual((step.recipe, step.block, codes(step)),
                         ("loop_slave", None, [("deal_needs_same_date", gate.STOP, (1,))]))
        # the master's AI played B's match
        master, slave = dated(master_date, slave_date)
        loop.play(master, B_MATCH, 1, 1, entry=0x55)
        self.assertEqual(codes(self.step(master, slave)), [("master_played_b", gate.STOP, (B_MATCH,))])
        # a loan ending between the two dates (R40, R66: loan_end_jump): F-3 (T17) holds it while
        # the slave walks its lived day first; with no walk day the stop
        end = D(2027, 2, 1)
        master, slave = ai.loan_world(master_date, slave_date, end)
        self.assertEqual(codes(self.step(master, slave)), [("slave_lives_day", gate.NOTE, (slave_date,))])
        with mock.patch.object(steps, "_walk", return_value=(None, None)):
            self.assertEqual(codes(self.step(master, slave)), [("loan_end_jump", gate.STOP, (90, end))])
        # the master's AI moves on B: F-3 (T5, W1): the walk's note after the dry probe (before:
        # the stop `ai_move_jump`); with the turn rule saying otherwise the stop stays
        master, slave, base = ai.ai_world(master_date, slave_date)
        self.assertEqual(codes(self.step(master, slave, base=base)),
                         [("ai_moves_meet", gate.NOTE, (2, master_date))])
        with mock.patch.object(steps, "_walk", return_value=(None, None)):
            self.assertEqual(codes(self.step(master, slave, base=base)), [("ai_move_jump", gate.STOP, (2,))])

    def test_a_turn_rule_that_disagrees_keeps_the_transplants_stop(self):
        from dualml.sync import giro
        master, slave = dated(*DEADLINE_JUMPS[0])
        with_b_players(master, slave)
        others = (giro.Move("master", "clash", True, None, None),
                  giro.Move("master", "", False, None, None, "cup_hole", ()),
                  giro.Move("slave", "boundary", True, None, None, data=(D(2026, 12, 31),)),
                  giro.Move("slave", "b_match_first", True, None, None),
                  SyncError("no row"))
        for other in others:
            with self.subTest(other=other):
                how = {"side_effect": other} if isinstance(other, Exception) else {"return_value": other}
                with mock.patch.object(giro, "next_move", **how):
                    step = self.step(master, slave)
                # F-3 (R90 (b), s11): the named stop `deadline_jump`, never the English
                # `sync_error` of the transplant's refusal (before: `sync_error`)
                self.assertEqual((step.recipe, step.block, codes(step)),
                                 ("loop_slave", None, [("deadline_jump", gate.STOP, DEADLINE_JUMPS[0][::-1])]))

    def test_every_lived_day_the_turn_rule_names_in_the_jump(self):
        # R69 (1): 31/12 and a lived day strictly inside the jump (before: `jump_across`)
        from dualml.sync import giro
        for master_date, slave_date, lived in ((D(2027, 1, 3), D(2026, 12, 31), D(2026, 12, 31)),
                                               (D(2027, 1, 3), D(2026, 12, 29), D(2026, 12, 31)),
                                               (D(2027, 2, 4), D(2027, 1, 30), D(2027, 1, 31)),
                                               (D(2026, 9, 3), D(2026, 8, 28), D(2026, 8, 31))):
            with self.subTest(slave=slave_date, master=master_date):
                master, slave = dated(master_date, slave_date)
                with_b_players(master, slave)
                move = giro.next_move(bytes(master), bytes(slave), A, B, None)
                self.assertEqual((move.world, move.reason, move.data), ("slave", "boundary", (lived,)))
                with mock.patch.object(transplant, "loop_slave", wraps=transplant.loop_slave) as probe:
                    step = self.step(master, slave)
                self.assertEqual(probe.call_count, 1)                 # R70: the dry probe
                self.assertEqual(step, steps.Step("none", None, gate.verdict(
                    [gate.Finding("slave_lives_day", gate.NOTE, (lived,))])))

    def test_mocked_turns_name_each_condition(self):
        # R69 (3): each part of the turn's answer is needed; the same date never asks
        from dualml.sync import giro
        lived = D(2027, 1, 31)
        master, slave = dated(D(2027, 2, 4), D(2027, 1, 30))
        with_b_players(master, slave)
        note = steps.Step("none", None, gate.verdict([gate.Finding("slave_lives_day", gate.NOTE, (lived,))]))
        cases = ((giro.Move("slave", "boundary", True, None, None, data=(lived,)), True),
                 (giro.Move("master", "boundary", True, None, None, data=(lived,)), False),
                 (giro.Move("slave", "cup_day", True, None, None, data=(lived,)), False),
                 (giro.Move("slave", "boundary", False, None, None, "season_end", (lived,)), False),
                 (giro.Move("slave", "boundary", True, None, None, data=(D(2027, 2, 4),)), False),
                 (giro.Move("slave", "boundary", True, None, None, data=(D(2027, 1, 30),)), False))
        for move, lives in cases:
            with self.subTest(move=move):
                with mock.patch.object(giro, "next_move", return_value=move):
                    step = self.step(master, slave)
                if lives:
                    self.assertEqual(step, note)
                else:
                    self.assertEqual((step.block, codes(step)), (None, [("jump_across", gate.STOP, (lived,))]))
        # the same date: the loop, whatever the turn rule and the lived-day rule say
        master, slave = dated(D(2027, 1, 31), D(2027, 1, 31))
        with_b_players(master, slave)
        with mock.patch.object(giro, "next_move",
                               return_value=giro.Move("slave", "boundary", True, None, None, data=(lived,))), \
                mock.patch.object(gate, "lived_day_crossed", return_value=lived):
            step = self.step(master, slave)
        self.assertEqual((step.recipe, step.verdict.kind), ("loop_slave", gate.GO))
        self.assertIsNotNone(step.block)

    def test_the_clash_case_now_lives_the_day_first(self):
        # F-3 case (i) (T8, W2; before: `align_before_clash` and the passage refused): the master
        # at a clash date with the slave before a lived day: the slave lives 31/08 first, the
        # clash's date in the data (+ dc); its step is the walk's note
        from dualml.sync import giro
        from tests import test_sync_giro as giro_t
        for slave_date in (D(2026, 8, 31), D(2026, 8, 30)):
            with self.subTest(slave=slave_date):
                master, slave = giro_t.at(D(2026, 9, 1), slave_date)    # B's league played to then
                with_b_players(master, slave)
                giro_t.cup((master, slave), giro_t.CLASH, D(2026, 9, 1), B, A)
                move = giro.next_move(bytes(master), bytes(slave), A, B, None)
                self.assertEqual((move.world, move.reason, move.data),
                                 ("slave", "boundary", (D(2026, 8, 31), D(2026, 9, 1))))
                step = self.step(master, slave)
                self.assertEqual(step, steps.Step("none", None, gate.verdict(
                    [gate.Finding("slave_lives_day", gate.NOTE, (D(2026, 8, 31),))])))

    def test_the_loops_check_on_the_input_worlds_still_stops(self):
        # R70: B's match played in the slave only (a skipped return), or in both worlds with
        # other results: the loop's check judges the two input worlds, so its stops come
        # back in place of the note (the jump's own stops with them), no block
        cases = ((D(2027, 1, 3), D(2026, 12, 31)), (D(2027, 1, 3), D(2026, 12, 29)),
                 (D(2027, 2, 4), D(2027, 1, 31)), (D(2026, 9, 3), D(2026, 8, 31)))
        for master_date, slave_date in cases:
            for how in ("slave only", "both"):
                with self.subTest(slave=slave_date, how=how):
                    master, slave = dated(master_date, slave_date)
                    with_b_players(master, slave)
                    loop.play(slave, B_MATCH, 2, 1, entry=0x33)
                    if how == "both":
                        loop.play(master, B_MATCH, 0, 0, entry=0x44)
                    step = self.step(master, slave)
                    stops = [f.code for f in step.verdict.findings if f.kind == gate.STOP]
                    self.assertEqual((step.recipe, step.block, step.verdict.kind), ("loop_slave", None, gate.STOP))
                    self.assertNotIn("slave_lives_day", [f.code for f in step.verdict.findings])
                    # F-3 (R-m3): on a jump the slave's result the master lacks is `result_not_in_master`
                    want = "result_not_in_master" if how == "slave only" else "master_played_b"
                    self.assertIn(want, stops)
                    self.assertIn("jump_across", stops)
                    self.assertTrue(set(stops) - {"jump_across", "sync_error"})
                    if master_date.month in (2, 9):         # the transplant's time-state stop too
                        self.assertIn(gate.TIMESTATE_ERROR, step.verdict.findings)

    def test_the_jumps_own_stops(self):
        # R70: the stops that never take the note away: the lived day crossed, and the
        # transplant's time-state stop of a jump out of a deadline day; R76 (M-4): the lived
        # day crossed is F itself, and the constant nobody read is gone
        self.assertFalse(hasattr(steps, "JUMP_OWN_STOPS"))
        self.assertEqual(gate.TIMESTATE_ERROR.code, "sync_error")
        self.assertIn("TIMESTATE", gate.TIMESTATE_ERROR.data[0])
        lived = D(2027, 1, 31)
        ds, dm = D(2027, 1, 30), D(2027, 2, 4)          # F-3: the jump's first lived day is 31/01
        own = gate.Finding("jump_across", gate.STOP, (lived,))
        other_error = gate.sync_error(SyncError("the loop recomputed competitions 0x52 without "
                                                "keeping a result of club B"))
        for found, lives in (([own], True), ([own, gate.TIMESTATE_ERROR], True), ([], True),
                             ([own, other_error], False),
                             ([own, gate.Finding("result_not_returned", gate.STOP, (B_MATCH,))], False),
                             ([own, gate.Finding("fixture_lost", gate.STOP, (5,))], False),
                             ([gate.Finding("jump_across", gate.STOP, (D(2027, 2, 1),))], False),
                             ([gate.Finding("jump_across", gate.STOP, ())], False)):
            with self.subTest(found=[(f.code, f.data) for f in found]):
                self.assertEqual(steps._jump_only(found, ds, dm), lives)
        # F-3 (Part 3.2): no lived day in the jump: a `jump_across` is never forgiven, the
        # time-state stop still is
        for found, lives in (([own], False), ([gate.TIMESTATE_ERROR], True), ([], True)):
            with self.subTest(no_lived_day=[f.code for f in found]):
                self.assertEqual(steps._jump_only(found, D(2027, 2, 1), D(2027, 2, 4)), lives)

    def test_a_jump_across_another_day_keeps_its_stop(self):
        # R76 (M-4, parked (a) of F-2): the loop's check stopping `jump_across` on a day that
        # is not the F the turn rule names gives no note
        lived = D(2027, 1, 31)
        master, slave = dated(D(2027, 2, 4), D(2027, 1, 30))
        with_b_players(master, slave)
        for day, lives in ((D(2027, 2, 1), False), (lived, True)):
            with self.subTest(day=day):
                across = gate.Finding("jump_across", gate.STOP, (day,))
                with mock.patch.object(gate, "check_loop", return_value=[across]):
                    step = self.step(master, slave)
                if lives:
                    self.assertEqual(step, steps.Step("none", None, gate.verdict(
                        [gate.Finding("slave_lives_day", gate.NOTE, (lived,))])))
                else:
                    self.assertEqual((step.recipe, step.block, codes(step)),
                                     ("loop_slave", None, [("jump_across", gate.STOP, (day,))]))

    def test_a_loan_end_on_the_lived_day_gives_the_note(self):
        # R76 (A-I-3): the loan end that gave `loan_end_jump` is the lived day F the turn rule
        # names and the dry probe confirms: the slave lives F alone and its game ends the loan
        # there too (stage 18 sec 3.2), so the note, not the stop (before: `loan_end_jump`)
        from tests import test_sync_aimoves as ai
        lived = D(2026, 12, 31)
        note = steps.Step("none", None, gate.verdict([gate.Finding("slave_lives_day", gate.NOTE, (lived,))]))
        for kind in ("deal", "ai"):
            for master_date in (D(2027, 1, 1), D(2027, 1, 3)):
                with self.subTest(kind=kind, master=master_date):
                    master, slave = ai.loan_world(master_date, lived, lived, kind)
                    self.assertEqual(aimoves.loan_ends(bytes(master), bytes(slave), A, B)[2],
                                     (gate.Finding("loan_end_jump", gate.STOP, (90, lived)),))
                    for base in (None, bytes(slave)):
                        self.assertEqual(self.step(master, slave, base=base), note)
                        # R77: the master's step mirrors it, nothing written (before:
                        # `loan_end_jump`)
                        self.assertEqual(steps.master_step(bytes(master), bytes(slave), A, B, base),
                                         steps.Step("none", None, gate.verdict(
                                             [gate.Finding("slave_day_first", gate.NOTE, (lived,))])))
        # the dry probe that does not confirm: the loan's stop comes back, no note
        master, slave = ai.loan_world(D(2027, 1, 3), lived, lived)
        other = gate.Finding("result_not_returned", gate.STOP, (B_MATCH,))
        with mock.patch.object(gate, "check_loop",
                               return_value=[gate.Finding("jump_across", gate.STOP, (lived,)), other]):
            step = self.step(master, slave)
        self.assertEqual((step.recipe, step.block, step.verdict.kind), ("loop_slave", None, gate.STOP))
        self.assertIn(("loan_end_jump", gate.STOP, (90, lived)), codes(step))
        self.assertIn(other, step.verdict.findings)
        self.assertNotIn("slave_lives_day", [f.code for f in step.verdict.findings])
        # R77: the master's step runs the slave's step, so it keeps R40's stop too
        with mock.patch.object(gate, "check_loop",
                               return_value=[gate.Finding("jump_across", gate.STOP, (lived,)), other]):
            step = steps.master_step(bytes(master), bytes(slave), A, B)
        self.assertEqual(step, steps.Step("none", None, gate.verdict(
            [gate.Finding("loan_end_jump", gate.STOP, (90, lived))])))
        # a turn rule that names another day: the stop as before, the loop never run
        with mock.patch.object(steps, "_walk", return_value=(None, None)), \
                mock.patch.object(transplant, "loop_slave", side_effect=AssertionError("loop")):
            self.assertEqual(codes(self.step(master, slave)), [("loan_end_jump", gate.STOP, (90, lived))])

    def test_a_loan_end_that_is_not_the_lived_day_is_walked_first(self):
        # F-3 (T17, Part 3.4; before: `loan_end_jump`, the loop never run): the turn rule sends the
        # slave to live the walk day X first (W2: the loan day 30/12, or the lived day F that comes
        # first or ties), every loan stop lies in [X, dm): the stop is held, the dry probe confirms,
        # the note `slave_lives_day` (X); the master's step mirrors it (`slave_day_first` (X))
        from tests import test_sync_aimoves as ai
        for master_date, slave_date, end, walk in (
                (D(2027, 1, 3), D(2026, 12, 29), D(2026, 12, 30), D(2026, 12, 30)),
                (D(2027, 1, 3), D(2026, 12, 31), D(2027, 1, 1), D(2026, 12, 31)),
                (D(2027, 2, 4), D(2027, 1, 31), D(2027, 2, 1), D(2027, 1, 31))):
            with self.subTest(slave=slave_date, end=end):
                master, slave = ai.loan_world(master_date, slave_date, end)
                step = self.step(master, slave)
                here = steps.master_step(bytes(master), bytes(slave), A, B)
                self.assertEqual(step, steps.Step("none", None, gate.verdict(
                    [gate.Finding("slave_lives_day", gate.NOTE, (walk,))])))
                self.assertEqual(here, steps.Step("none", None, gate.verdict(
                    [gate.Finding("slave_day_first", gate.NOTE, (walk,))])))
        # a walk day after the loan's end (the turn rule mocked): the stop, the loop never run
        master, slave = ai.loan_world(D(2027, 1, 3), D(2026, 12, 29), D(2026, 12, 30))
        with mock.patch.object(steps, "_walk", return_value=(D(2026, 12, 31), None)),                 mock.patch.object(transplant, "loop_slave", side_effect=AssertionError("loop")):
            self.assertEqual(codes(self.step(master, slave)),
                             [("loan_end_jump", gate.STOP, (90, D(2026, 12, 30)))])

    def test_the_same_date_is_as_before(self):
        # on the deadline day at the master's date: the loop as before
        master, slave = dated(D(2027, 1, 31), D(2027, 1, 31))
        with_b_players(master, slave)
        m0, s0 = bytes(master), bytes(slave)
        step = self.step(m0, s0)
        self.assertEqual((step.recipe, step.verdict.kind), ("loop_slave", gate.GO))
        self.assertEqual(step.block, bytes(transplant.loop_slave(m0, s0, A, B).block))


class RealSlaveLivesDayTest(unittest.TestCase):
    """F-2 on stage 19's own pair J (Roma master, Cagliari slave; spike dumps read in
    place, skipped without them): master 04/02/2027 with the slave on deadline day 31/01
    (the window's refused passage, D4) gives nothing to write with the note; the slave
    at 01/02 gives the jump as on the game that night."""
    A, B = 0x001F4023, 0x00500016                   # AS Roma, Cagliari Calcio
    NAMES = ("m5_2027-02-04", "s4_2027-01-31", "s6_2027-02-01")

    @classmethod
    def setUpClass(cls):
        from tests.test_sync_turns import real_spike_dir
        spike = real_spike_dir()
        paths = {n: spike / "dumps19" / (n + ".bin.z") for n in cls.NAMES} if spike else {}
        bases = sorted((spike / "stage19" / "app_J" / "sync").glob("base-*.bin.z")) if spike else []
        if not paths or not all(p.is_file() for p in paths.values()) or len(bases) != 1:
            raise unittest.SkipTest("stage-19 dumps not available")
        cls.paths, cls.base_path = paths, bases[0]

    @staticmethod
    def unz(path):
        import zlib
        return zlib.decompress(path.read_bytes())

    def test_a_lived_day_inside_the_jump_and_31_12(self):
        # R69 (1) on saved pairs (before: `jump_across`): stage 19 master 04/02 with the
        # slave at 28/01 (31/01 inside the jump), stage 13 master 01/01 with the slave on
        # 31/12; no base (as the scan of every saved pair, f2b_pairs.py), and the slave as the
        # base (R78: stage 19's loan between the clubs, 160615, Roma's at Cagliari, untouched,
        # passes either way)
        from tests.test_sync_turns import real_spike_dir
        from dualml import blockmap
        from dualml.sync import giro
        spike = real_spike_dir()
        for folder, m, s, lived in (
                ("dumps19", "m6_2027-02-04", "s3_2027-01-28", D(2027, 1, 31)),
                ("dumps13", "m17_0103w_20270101_10", "0075_20261231_s", D(2026, 12, 31))):
            with self.subTest(master=m, slave=s):
                paths = [spike / folder / (n + ".bin.z") for n in (m, s)]
                if not all(p.is_file() for p in paths):
                    self.skipTest("%s dumps not available" % folder)
                master, slave = (self.unz(p) for p in paths)
                a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
                move = giro.next_move(master, slave, a, b, None)
                # F-3: the clash of 01/02 ahead adds its date to the data (+ dc)
                self.assertEqual((move.world, move.reason, move.data[:1]), ("slave", "boundary", (lived,)))
                note = steps.Step("none", None, gate.verdict([gate.Finding("slave_lives_day", gate.NOTE, (lived,))]))
                for base in (slave, None):
                    self.assertEqual(steps.slave_step(master, slave, a, b, None, base), note)

    def test_deadline_day_gives_nothing_to_write(self):
        from dualml.sync import giro
        master, slave = self.unz(self.paths["m5_2027-02-04"]), self.unz(self.paths["s4_2027-01-31"])
        base = self.unz(self.base_path)
        move = giro.next_move(master, slave, self.A, self.B, None)
        self.assertEqual((move.world, move.reason, move.may_advance, move.data),
                         ("slave", "boundary", True, (D(2027, 1, 31), D(2027, 2, 1))))   # F-3: + dc
        for b in (base, None):
            with self.subTest(base=b is not None):
                step = steps.slave_step(master, slave, self.A, self.B, None, b)
                self.assertEqual(step, steps.Step("none", None, gate.verdict(
                    [gate.Finding("slave_lives_day", gate.NOTE, (D(2027, 1, 31),))])))
        # the master's own step there: the cup winners only, nothing to write (as that night)
        step = steps.master_step(master, slave, self.A, self.B, base)
        self.assertEqual((step.recipe, step.block, step.verdict.kind), ("place_cup", None, gate.GO))

    def test_the_day_after_gives_the_jump(self):
        master, slave = self.unz(self.paths["m5_2027-02-04"]), self.unz(self.paths["s6_2027-02-01"])
        step = steps.slave_step(master, slave, self.A, self.B, None, self.unz(self.base_path))
        self.assertEqual((step.recipe, step.verdict.kind, step.keep_b), ("loop_slave", gate.ASK, True))
        self.assertIsNotNone(step.block)
        # R90 (1) (stage 21 D11, latent in stage 19): the clash of 01/02 is played in the master
        # and B's records are kept from the slave: the ask comes with the jump's
        self.assertEqual(codes(step), [("jump", gate.ASK, (3, D(2027, 2, 1), D(2027, 2, 4))),
                                       ("jump_losses", gate.NOTE, (3,)), ("b_kept", gate.NOTE, ()),
                                       ("clash_kept_b", gate.ASK, (D(2027, 2, 1), 620))])


def noisy(block, edits):
    """A copy of `block` with the bytes at `edits` (offsets) flipped."""
    out = bytearray(block)
    for off in edits:
        out[off] ^= 0x18
    return bytes(out)


class PendingStateTest(unittest.TestCase):
    """Review Focus 2: a write whose reload check never ran is classified at the next start."""

    def setUp(self):
        master, slave = loop.loop_pair()
        for block, value in ((master, 5), (slave, 6)):        # C's player: each world's own
            syncfake.put_player(block, 9, 99, C)
            block[layout.player_off(9) + 0x30] = value
        self.before = bytes(slave)
        self.written = bytes(transplant.loop_slave(bytes(master), self.before, A, B).block)
        self.noise = [layout.POINTER[0] + 2, layout.player_off(5) + layout.PLAYER_FLAGS_REL]
        self.assertNotEqual(verify.unexpected_after_reload(self.written, self.before), [])

    def test_pending_state_not_reloaded(self):
        live = bytearray(self.written)
        self.assertEqual(steps.pending_state(self.written, self.before, live), "not_reloaded")

    def test_pending_state_verified_with_pointer_and_0x113_noise(self):
        live = noisy(self.written, self.noise)
        self.assertEqual(steps.pending_state(self.written, self.before, live), "verified")

    def test_pending_state_lost_when_the_world_is_the_one_before(self):
        live = noisy(self.before, self.noise)
        self.assertEqual(steps.pending_state(self.written, self.before, live), "lost")
        self.assertEqual(steps.pending_state(self.written, self.before, self.before), "lost")

    def test_pending_state_differs(self):
        live = noisy(self.written, self.noise + [layout.player_off(5) + 0x30])
        self.assertEqual(steps.pending_state(self.written, self.before, live), "differs")

    # M1: `saved` (the world's slot file changed since the write was recorded)
    def cases(self):
        """(name, written, live): the four reloads of the tests above, and a write
        whose ranges lie only in sec 6 bytes reloaded as the block before it."""
        only_noise = noisy(self.before, [layout.player_off(7) + layout.PLAYER_FLAGS_REL])
        return (("as_written", self.written, bytes(self.written)),
                ("written_reloaded", self.written, noisy(self.written, self.noise)),
                ("before_reloaded", self.written, noisy(self.before, self.noise)),
                ("other", self.written, noisy(self.written, self.noise + [layout.player_off(5) + 0x30])),
                ("noise_only_write", only_noise, self.before))

    def test_not_saved_is_never_verified(self):
        # a write whose ranges lie only in sec 6 bytes, reloaded without a save:
        # today "verified" (the reload differs from it only as sec 6 expects)
        only_noise = noisy(self.before, [layout.player_off(7) + layout.PLAYER_FLAGS_REL])
        self.assertEqual(steps.pending_state(only_noise, self.before, self.before), "verified")
        self.assertEqual(steps.pending_state(only_noise, self.before, self.before, saved=False), "lost")
        want = {"as_written": "not_reloaded", "written_reloaded": "differs",
                "before_reloaded": "lost", "other": "differs", "noise_only_write": "lost"}
        for name, written, live in self.cases():
            with self.subTest(name=name):
                got = steps.pending_state(written, self.before, live, saved=False)
                self.assertEqual(got, want[name])

    def test_saved_is_never_lost(self):
        want = {"as_written": "not_reloaded", "written_reloaded": "verified",
                "before_reloaded": "differs", "other": "differs", "noise_only_write": "verified"}
        for name, written, live in self.cases():
            with self.subTest(name=name):
                self.assertEqual(steps.pending_state(written, self.before, live, saved=True), want[name])

    def test_unknown_keeps_todays_order(self):
        want = {"as_written": "not_reloaded", "written_reloaded": "verified",
                "before_reloaded": "lost", "other": "differs", "noise_only_write": "verified"}
        for name, written, live in self.cases():
            with self.subTest(name=name):
                self.assertEqual(steps.pending_state(written, self.before, live), want[name])
                self.assertEqual(steps.pending_state(written, self.before, live, saved=None), want[name])


# ---------------------------------------------------------------- deals (Task 13)

DEAL_DAY = D(2026, 8, 1)                 # the date of `loop.loop_pair`
BORN = D(2026, 7, 1)                       # the birth season of the pair: no season change in these tests (T12 review S1)


def _graft(block, source):
    """`source`'s deal-world parts (`test_sync_deals.deal_world`) into `block`: the records
    of A's and B's six players, the squad parts of A and B, the team sheets of A, B and the
    user formation, the user tables and the budget."""
    ranges = [layout.player_own_range(slot) for first in (dl.A_SLOT, dl.B_SLOT) for slot in range(first, first + 6)]
    for club in (A, B):
        ranges += [(layout.club_off(club) + lo, layout.club_off(club) + hi) for lo, hi in layout.SQUAD_PARTS_REL]
    for index in (A & layout.CLUB_INDEX_MASK, B & layout.CLUB_INDEX_MASK, layout.USER_SHEET):
        entry = layout.SHEET_OFF + index * layout.SHEET_STRIDE
        ranges.append((entry, entry + layout.SHEET_STRIDE))
    ranges += [(s, s + st * n) for s, st, n, _ in layout.USER_TABLES]
    ranges.append((layout.BUDGET_OFF, layout.BUDGET_OFF + 4))
    for lo, hi in ranges:
        block[lo:hi] = source[lo:hi]


def deal_pair(owner=None):
    """(master, slave) of `loop.loop_pair` (01/08/2026) with the deal worlds of
    `test_sync_deals` grafted in: A's players and tables in the master, B's in the slave;
    `owner` "a" / "b": the worlds after a loan with option (`loaned_world`, `loaned_slave`)."""
    master, slave = loop.loop_pair()
    if owner is None:
        _graft(master, dl.deal_world(DEAL_DAY))
        _graft(slave, dl.as_slave(dl.deal_world(DEAL_DAY)))
    else:
        _graft(master, dl.loaned_world(owner))
        _graft(slave, dl.loaned_slave(owner))
    return master, slave


def a_deal(kind, state="new", **kw):
    """A deal of `kind` dated `DEAL_DAY` (`test_sync_deals.slave_deal`)."""
    return dl.slave_deal(kind, **{"date": DEAL_DAY, "state": state, **kw})


def option_deals(owner, state="new"):
    """(the loan with option, its option dated `DEAL_DAY`) of `owner`."""
    loan = dl.loan_with_option(deals.LOAN_AB if owner == "a" else deals.LOAN_BA)
    return loan, dl.option_of(loan, date=DEAL_DAY, state=state)


def written_pair(kind_or_owner):
    """(master after the deal's master write, slave before, the deal in `master_written`,
    every deal): a kind, or an option of owner "a" / "b"."""
    if kind_or_owner in ("a", "b"):
        master, slave = deal_pair(kind_or_owner)
        loan, d = option_deals(kind_or_owner, "master_written")
        after = deals.master_side(bytes(master), bytes(slave), A, B, d, loan)
        return bytes(after), bytes(slave), d, [loan, d]
    master, slave = deal_pair()
    d = a_deal(kind_or_owner, "master_written")
    after = deals.master_side(bytes(master), bytes(slave), A, B, d)
    return bytes(after), bytes(slave), d, [d]


class DealMasterStepTest(unittest.TestCase):
    def test_master_step_writes_a_new_deal_after_the_return(self):
        for kind in (deals.SALE_AB, deals.SALE_BA, deals.SWAP, deals.LOAN_AB, deals.LOAN_BA):
            with self.subTest(kind):
                master, slave = deal_pair()
                m0, s0 = bytes(master), bytes(slave)
                d = a_deal(kind)
                self.assertIsNone(steps.master_step(m0, s0, A, B).block)        # B returned
                step = steps.master_step(m0, s0, A, B, None, [d])
                self.assertEqual((step.recipe, step.verdict, step.b_digest),
                                 ("deal", gate.Verdict(gate.GO, ()), overlay.club_digest(s0, B)))
                self.assertEqual(step.block, bytes(deals.master_side(m0, s0, A, B, d)))
                self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def test_master_step_returns_first_when_b_is_not_returned(self):
        master, slave = deal_pair()
        slave[layout.player_off(dl.B_SLOT + 2) + CONTRACT_END_REL] = 9   # renewed in the slave
        m0, s0 = bytes(master), bytes(slave)
        today = steps.master_step(m0, s0, A, B)
        self.assertIsNotNone(today.block)
        with mock.patch.object(deals, "master_side", side_effect=AssertionError("deal written")):
            step = steps.master_step(m0, s0, A, B, None, [a_deal(deals.SALE_AB)])
        self.assertEqual(step, today)

    def test_master_step_passes_the_loan_of_an_option(self):
        for owner in ("a", "b"):
            with self.subTest(owner):
                master, slave = deal_pair(owner)
                m0, s0 = bytes(master), bytes(slave)
                loan, d = option_deals(owner)
                real = deals.master_side
                with mock.patch.object(deals, "master_side", side_effect=real) as side:
                    step = steps.master_step(m0, s0, A, B, None, [loan, d])
                self.assertEqual(side.call_args.args, (m0, s0, A, B, d, loan))
                self.assertEqual(side.call_args.kwargs, {})
                self.assertEqual((step.recipe, step.verdict.kind), ("deal", gate.GO))
                self.assertEqual(step.block, bytes(real(m0, s0, A, B, d, loan)))

    def test_master_step_with_a_master_written_deal(self):
        after, slave, d, every = written_pair(deals.SALE_AB)
        new = a_deal(deals.SALE_BA, number=2)
        # R38 as amended by R66 (1): the same date - recipe none, no block, no stop and no
        # digest (the pair keeps the verified deal step's); the new deal waits
        with mock.patch.object(deals, "master_side", side_effect=AssertionError("deal written")):
            for pending in (every, every + [new]):
                step = steps.master_step(after, slave, A, B, None, pending)
                self.assertEqual(step, steps.Step("none", None, gate.Verdict(gate.GO, ()), b_digest=None))
        # without the deal the master step stops: the moved player
        self.assertIn("user_clubs_deal", [f.code for f in steps.master_step(after, slave, A, B).verdict.findings])
        # master later (R38) and master behind the slave (R63 (2))
        for days in (1, -1):
            with self.subTest(days=days):
                m = bytearray(after)
                syncfake.set_date(m, DEAL_DAY + datetime.timedelta(days))
                for version in (None, 7):
                    pending = [dataclasses.replace(d, slave_version=version), new]
                    step = steps.master_step(bytes(m), slave, A, B, None, pending, born_on=BORN)
                    self.assertEqual(step, steps.Step("none", None, gate.verdict(
                        [gate.Finding("deal_needs_same_date", gate.STOP, (1,))])))

    def test_master_step_written_deal_and_ai_moves_stop(self):
        # R66 (3): no AI undo over a deal that waits for the slave, never `sync_error`
        after, slave, d, every = written_pair(deals.SALE_AB)
        moves = (aimoves.AiMove(dl.B_SLOT + 3, dl.B_PLAYER + 3, "departure", C, B),
                 aimoves.AiMove(dl.B_SLOT + 4, dl.B_PLAYER + 4, "departure", C, B))
        cases = (("the deal at the master's date", every,
                  gate.Finding("deal_waits_ai_moves", gate.STOP, (1, 2))),
                 ("the deal at another date", [dataclasses.replace(d, date=DEAL_DAY - datetime.timedelta(1))],
                  gate.Finding("deal_needs_same_date", gate.STOP, (1,))),
                 ("the second deal at another date", [dataclasses.replace(d, number=4),
                                                      dataclasses.replace(d, number=6, date=DEAL_DAY + datetime.timedelta(1))],
                  gate.Finding("deal_needs_same_date", gate.STOP, (6,))))
        for name, pending, want in cases:
            with self.subTest(name):
                with mock.patch.object(aimoves, "classify", return_value=(moves, ())), \
                        mock.patch.object(aimoves, "undo", side_effect=AssertionError("undone")), \
                        mock.patch.object(returnb, "return_b", side_effect=AssertionError("returned")):
                    step = steps.master_step(after, slave, A, B, None, pending)
                self.assertEqual(step, steps.Step("none", None, gate.verdict([want])))

    def test_master_step_new_deal_waits_at_another_date(self):
        master, slave = dated(D(2026, 8, 3), DEAL_DAY)
        _graft(master, dl.deal_world(DEAL_DAY))
        _graft(slave, dl.as_slave(dl.deal_world(DEAL_DAY)))
        with mock.patch.object(deals, "master_side", side_effect=AssertionError("deal written")):
            step = steps.master_step(bytes(master), bytes(slave), A, B, None, [a_deal(deals.SALE_AB)])
        self.assertEqual(step, steps.master_step(bytes(master), bytes(slave), A, B))

    def test_master_step_writes_the_lowest_new_deal_first(self):
        master, slave = deal_pair()
        m0, s0 = bytes(master), bytes(slave)
        first, second = a_deal(deals.SALE_BA, number=4), a_deal(deals.SALE_AB, number=9)
        step = steps.master_step(m0, s0, A, B, None, [second, first])
        self.assertEqual(step.block, bytes(deals.master_side(m0, s0, A, B, first)))

    def test_master_step_checks_the_cup_hole_on_the_deal_block(self):
        # Task 4's check (ledger line 343) on every block the master step returns
        master, slave = deal_pair()
        m0, s0 = bytes(master), bytes(slave)
        d = a_deal(deals.SALE_AB)
        hole = gate.Finding("cup_hole", gate.STOP, ((5497,), DEAL_DAY, "master"))
        calls = []

        def check(block, world, outside=None):
            calls.append((bytes(block), world, outside))
            return [hole] if len(calls) == 2 else []
        with mock.patch.object(steps, "_cup_hole", side_effect=check):
            step = steps.master_step(m0, s0, A, B, None, [d])
        self.assertEqual(calls[1], (bytes(deals.master_side(m0, s0, A, B, d)), "master", B))
        self.assertEqual(step, steps.Step("deal", None, gate.verdict([hole])))

    def test_master_step_deal_refused_by_master_side_is_a_stop(self):
        master, slave = deal_pair()
        d = a_deal(deals.SALE_AB, date=DEAL_DAY + datetime.timedelta(1))     # R61 (3)
        step = steps.master_step(bytes(master), bytes(slave), A, B, None, [d])
        self.assertEqual((step.recipe, step.block, step.verdict.kind, step.b_digest), ("deal", None, gate.STOP, None))
        self.assertEqual([f.code for f in step.verdict.findings], ["sync_error"])

    def exercised_in_the_slave(self, owner):
        """`deal_pair(owner)` (a loan with option, done) whose option the slave exercised in
        the game's menus: the player's +0x11A 0 and loan end none in the slave only."""
        master, slave = deal_pair(owner)
        slot = dl.A_SLOT if owner == "a" else dl.B_SLOT
        p = layout.player_off(slot)
        slave[p + layout.PLAYER_LOAN_FLAG] = 0
        slave[p + layout.PLAYER_LOAN_END:p + layout.PLAYER_LOAN_END + 4] = layout.LOAN_END_NONE
        loan = dataclasses.replace(option_deals(owner)[0], state="done")
        return bytes(master), bytes(slave), [loan]

    def test_master_step_stops_a_loan_that_differs_before_the_return(self):
        # R67 (1): an owner-A option exercised in the slave's menus (A's player at B): the
        # return would copy the slave's record into the master (GO, digest stamped) and
        # leave A's tables and budget as they were; it stops, nothing written, no digest.
        # The same check sees an owner-B option exercised there (one rule, both owners)
        for owner, player, club in (("a", dl.A_PLAYER, A), ("b", dl.B_PLAYER, B)):
            with self.subTest(owner):
                m0, s0, pending = self.exercised_in_the_slave(owner)
                with mock.patch.object(returnb, "return_b", side_effect=AssertionError("returned")), \
                        mock.patch.object(deals, "master_side", side_effect=AssertionError("deal written")):
                    step = steps.master_step(m0, s0, A, B, None, pending)
                self.assertEqual(step, steps.Step("none", None, gate.verdict(
                    [gate.Finding("loan_differs", gate.STOP, (player, club))])))
                # the same loan untouched: the step as before (no stop)
                master, slave = deal_pair(owner)
                step = steps.master_step(bytes(master), bytes(slave), A, B, None, pending)
                self.assertNotEqual(step.verdict.kind, gate.STOP)
                self.assertNotIn("loan_differs", [f.code for f in step.verdict.findings])

    def test_master_step_does_not_check_loans_across_dates(self):
        # R67: as R66 (2), no loan check on a date jump (master later or behind)
        for days in (3, -3):
            with self.subTest(days=days):
                m0, s0, pending = self.exercised_in_the_slave("a")
                m = bytearray(m0)
                syncfake.set_date(m, DEAL_DAY + datetime.timedelta(days))
                with mock.patch.object(gate, "loans_differ", side_effect=AssertionError("checked")):
                    step = steps.master_step(bytes(m), s0, A, B, None, pending)
                self.assertNotIn("loan_differs", [f.code for f in step.verdict.findings])


class DealSlaveStepTest(unittest.TestCase):
    def step(self, master, slave, pending, base=None, **known):
        return steps.slave_step(master, slave, A, B, overlay.club_digest(slave, B), base, pending, **known)

    def test_slave_step_receives_the_deal_without_a_moved_player_stop(self):
        for kind in (deals.SALE_AB, deals.SALE_BA, deals.SWAP, deals.LOAN_AB, deals.LOAN_BA, "a", "b"):
            with self.subTest(kind):
                after, slave, d, every = written_pair(kind)
                step = self.step(after, slave, every)
                self.assertEqual((step.recipe, step.keep_b, step.verdict),
                                 ("loop_slave", False, gate.verdict(
                                     [gate.Finding("deal_received", gate.NOTE, (d.number, d.kind, d.player))])))
                r = transplant.loop_slave(after, slave, A, B)
                deals.slave_side(r.block, slave, A, B, [d], every)
                self.assertEqual(step.block, bytes(r.block))
                # without the deal: the moved player stops; an owner-B option moves no B
                # player and changes no B record, but his loan fields stop it (R66 (2))
                self.assertEqual(self.step(after, slave, ()).verdict.kind, gate.STOP)

    def test_slave_edit_after_the_master_write_stops(self):
        # R66 (1): a change made to club B in the slave after the master's deal write. The
        # master step while the deal waits gives no digest, so the pair keeps the verified
        # deal step's (what `_nothing` keeps), and the delivery stops: nothing is lost
        def shirt(block, index):
            block[layout.club_off(B) + layout.SHIRTS_REL + 2 * index] ^= 0x07

        def contract(block, slot):
            struct.pack_into("<HBB", block, layout.player_off(slot) + CONTRACT_END_REL, 2031, 6, 30)
        edits = [("shirt of another B player", lambda s: shirt(s, 3)),
                 ("squad-part byte +0x295", lambda s: s.__setitem__(layout.club_off(B) + 0x295,
                                                                    s[layout.club_off(B) + 0x295] ^ 0x07)),
                 ("contract of another B player", lambda s: contract(s, dl.B_SLOT + 3))]
        cases = [(kind, name, edit) for kind in (deals.SALE_AB, deals.SALE_BA, deals.SWAP, "a", "b")
                 for name, edit in edits]
        own = {deals.SALE_BA: dl.B_SLOT, deals.SWAP: dl.B_SLOT, "a": dl.A_SLOT}     # at B in the slave
        cases += [(kind, "contract of the deal's own B player", lambda s, slot=slot: contract(s, slot))
                  for kind, slot in own.items()]
        for kind, name, edit in cases:
            with self.subTest(kind, edit=name):
                after, slave, d, every = written_pair(kind)
                kept = overlay.club_digest(slave, B)           # the digest the deal step gave
                s = bytearray(slave)
                edit(s)
                self.assertNotEqual(overlay.club_digest(bytes(s), B), kept)
                master = steps.master_step(after, bytes(s), A, B, None, every)
                self.assertEqual(master, steps.Step("none", None, gate.Verdict(gate.GO, ()), b_digest=None))
                digest = kept if master.b_digest is None else master.b_digest   # the caller's rule
                step = steps.slave_step(after, bytes(s), A, B, digest, None, every)
                self.assertEqual((step.block, step.verdict.kind), (None, gate.STOP))
                self.assertIn("b_not_returned", [f.code for f in step.verdict.findings])
                self.assertNotIn("deal_received", [f.code for f in step.verdict.findings])

    def test_owner_b_option_the_step_was_not_told_of_stops(self):
        # R66 (2): the master holds the option, the slave's step has no `master_written`
        # record of it (none, or still `new`), or it was exercised in the game's menus
        after, slave, d, every = written_pair("b")
        stop = gate.Finding("loan_differs", gate.STOP, (dl.B_PLAYER, B))
        for name, pending in (("no deal record", ()),
                              ("the option still new", [every[0], dataclasses.replace(d, state="new")]),
                              ("the loan only", [every[0]])):
            with self.subTest(name):
                with mock.patch.object(deals, "slave_side", side_effect=AssertionError("delivered")):
                    step = self.step(after, slave, pending)
                self.assertEqual((step.recipe, step.block, step.verdict.kind), ("loop_slave", None, gate.STOP))
                self.assertIn(stop, step.verdict.findings)
        # the same option with its `master_written` record: delivered as before
        step = self.step(after, slave, every)
        self.assertEqual(step.verdict, gate.verdict([gate.Finding("deal_received", gate.NOTE,
                                                                  (d.number, d.kind, d.player))]))
        self.assertNotIn(stop, step.verdict.findings)

    def test_unrelated_b_loan_out_does_not_stop(self):
        # R66 (2): a player B loaned to another club, his loan fields the same in both
        # worlds, stops nothing; the same player's loan end changed in the master stops
        slot, player = 300, 7000                        # B's player at C on loan, in both worlds
        master, slave = deal_pair()
        for block in (master, slave):
            p = layout.player_off(slot)
            syncfake.put_player(block, slot, player, C)
            struct.pack_into("<I", block, p + layout.PLAYER_PREV_CLUB, B)
            block[p + layout.PLAYER_LOAN_FLAG] = 1
            struct.pack_into("<HBB", block, p + layout.PLAYER_LOAN_END, 2027, 6, 30)
        m0, s0 = bytes(master), bytes(slave)
        no_deal = steps.slave_step(m0, s0, A, B, overlay.club_digest(s0, B))
        self.assertEqual(no_deal.verdict.kind, gate.GO)
        d = a_deal(deals.SALE_AB, "master_written")
        after = bytes(deals.master_side(m0, s0, A, B, d))
        self.assertEqual(self.step(after, s0, [d]).verdict,
                         gate.verdict([gate.Finding("deal_received", gate.NOTE, (d.number, d.kind, d.player))]))
        for name, offset, value in (("loan end", layout.PLAYER_LOAN_END, b"\xeb\x07\x01\x1f"),
                                    ("owner", layout.PLAYER_PREV_CLUB, struct.pack("<I", C)),
                                    ("loan flag", layout.PLAYER_LOAN_FLAG, b"\x00")):
            with self.subTest(name):
                m = bytearray(after)
                m[layout.player_off(slot) + offset:layout.player_off(slot) + offset + len(value)] = value
                step = self.step(bytes(m), s0, [d])
                self.assertEqual((step.block, step.verdict.kind), (None, gate.STOP))
                self.assertIn(gate.Finding("loan_differs", gate.STOP, (player, B)), step.verdict.findings)

    def test_slave_step_writes_option_owner_b_after_the_transplant(self):
        after, slave, d, every = written_pair("b")
        step = self.step(after, slave, every)
        self.assertEqual(step.verdict.kind, gate.GO)
        self.assertEqual(usertables.rows_of(step.block, dl.B_SLOT, dl.B_PLAYER), [dl.STATUS_TABLE])
        [k] = dl.rows_keyed(step.block, dl.STATUS_TABLE, dl.B_SLOT, dl.B_PLAYER)
        self.assertEqual(step.block[dl.STATUS_TABLE + 0x10 * k + layout.STATUS_REL], layout.STATUS_LEFT)
        self.assertEqual(dl.b_budget(step.block), dl.B_BUDGET0 + d.fee // layout.MONEY_UNIT)

    def test_slave_step_passes_only_master_written_deals(self):
        after, slave, d, every = written_pair(deals.SALE_AB)
        others = [dataclasses.replace(a_deal(deals.SALE_BA), number=2),                  # new
                  dataclasses.replace(a_deal(deals.LOAN_BA), number=3, state="done")]   # delivered
        real = deals.slave_side
        with mock.patch.object(deals, "slave_side", side_effect=real) as side:
            step = self.step(after, slave, others + every)
        self.assertEqual(side.call_args.args[4], [d])
        self.assertEqual(side.call_args.args[5], others + every)
        self.assertEqual(side.call_args.kwargs, {})
        self.assertEqual(step.verdict.findings, (gate.Finding("deal_received", gate.NOTE, (1, d.kind, d.player)),))

    def test_slave_step_explains_only_the_delivered_deals(self):
        after, slave, d, every = written_pair(deals.SALE_AB)
        others = [dataclasses.replace(a_deal(deals.SALE_BA), number=2),
                  dataclasses.replace(a_deal(deals.LOAN_BA, player=dl.B_PLAYER + 3), number=3, state="done")]
        real = gate.check_loop
        with mock.patch.object(gate, "check_loop", side_effect=real) as check:
            self.step(after, slave, others + every)
        self.assertEqual(check.call_args.kwargs, {"explained": frozenset({dl.A_PLAYER})})

    def test_slave_step_other_b_player_still_stops(self):
        after, slave, d, every = written_pair(deals.SALE_AB)
        m = bytearray(after)
        struct.pack_into("<HBB", m, layout.player_off(dl.B_SLOT + 2) + CONTRACT_END_REL, 2029, 6, 30)
        step = self.step(bytes(m), slave, every)
        self.assertEqual((step.block, step.verdict.kind), (None, gate.STOP))
        self.assertIn(gate.Finding("b_not_returned", gate.STOP, (dl.B_SLOT + 2,)), step.verdict.findings)

    def test_slave_step_post_check_stops_a_deal_player_that_differs(self):
        # R63 (1): after the delivery the plain comparison (nothing explained) between the
        # master and the slave's output must pass; a deal player's record that differs stops
        after, slave, d, every = written_pair(deals.SALE_AB)
        real = deals.slave_side

        def spoiled(out, *args, **kw):
            notes = real(out, *args, **kw)
            struct.pack_into("<HBB", out, layout.player_off(dl.A_SLOT) + CONTRACT_END_REL, 2031, 6, 30)
            return notes
        with mock.patch.object(deals, "slave_side", side_effect=spoiled):
            step = self.step(after, slave, every)
        self.assertEqual((step.block, step.verdict.kind), (None, gate.STOP))
        self.assertIn(gate.Finding("b_not_returned", gate.STOP, (dl.A_SLOT,)), step.verdict.findings)

        def squad_spoiled(out, *args, **kw):
            notes = real(out, *args, **kw)
            out[layout.club_off(B) + 0x29A] ^= 0x7
            return notes
        with mock.patch.object(deals, "slave_side", side_effect=squad_spoiled):
            step = self.step(after, slave, every)
        self.assertIn(gate.Finding("b_not_returned", gate.STOP, ()), step.verdict.findings)

    def test_slave_step_stops_a_deal_of_another_date(self):
        # R63 (5): at the same date, a master_written deal dated another day stops first
        after, slave, d, every = written_pair(deals.SALE_AB)
        for days in (-1, 1):
            with self.subTest(days=days):
                late = dataclasses.replace(d, date=DEAL_DAY + datetime.timedelta(days))
                with mock.patch.object(deals, "slave_side", side_effect=AssertionError("delivered")), \
                        mock.patch.object(transplant, "loop_slave", side_effect=AssertionError("loop")):
                    step = self.step(after, slave, [late])
                self.assertEqual(step, steps.Step("loop_slave", None, gate.verdict(
                    [gate.Finding("deal_needs_same_date", gate.STOP, (1,))])))

    def test_slave_step_sync_error_of_the_slave_side_is_a_stop(self):
        after, slave, d, every = written_pair(deals.SALE_AB)
        with mock.patch.object(deals, "slave_side", side_effect=SyncError("table_full 0x1674DA8")):
            step = self.step(after, slave, every)
        self.assertEqual(step, steps.Step("loop_slave", None, gate.verdict(
            [gate.Finding("sync_error", gate.STOP, ("table_full 0x1674DA8",))])))

    def test_deal_and_a_jump_stop(self):
        after, slave, d, every = written_pair(deals.SALE_AB)
        m = bytearray(after)
        syncfake.set_date(m, DEAL_DAY + datetime.timedelta(3))
        for version in (None, 7):
            with self.subTest(slave_version=version):
                pending = [dataclasses.replace(d, slave_version=version)]
                with mock.patch.object(transplant, "loop_slave", side_effect=AssertionError("loop")):
                    there = self.step(bytes(m), slave, pending)
                here = steps.master_step(bytes(m), slave, A, B, None, pending)
                for step in (there, here):
                    self.assertEqual((step.block, codes(step)),
                                     (None, [("deal_needs_same_date", gate.STOP, (1,))]))

    def test_slave_ahead_with_a_written_deal_stops(self):
        # R76 (A-I-4): the written deal is checked before `dm < ds` (before: recipe none, GO)
        after, slave, d, every = written_pair(deals.SALE_AB)
        s = bytearray(slave)
        syncfake.set_date(s, DEAL_DAY + datetime.timedelta(2))
        for pending in (every, [dataclasses.replace(d, slave_version=7)]):
            with mock.patch.object(transplant, "loop_slave", side_effect=AssertionError("loop")):
                step = self.step(after, bytes(s), pending)
            self.assertEqual(step, steps.Step("none", None, gate.verdict(
                [gate.Finding("deal_needs_same_date", gate.STOP, (1,))])))
        # the slave at the deal's own date, the master behind it (a master copy restored)
        m = bytearray(after)
        syncfake.set_date(m, DEAL_DAY - datetime.timedelta(1))
        self.assertEqual(self.step(bytes(m), slave, every, born_on=BORN), steps.Step("none", None, gate.verdict(
            [gate.Finding("deal_needs_same_date", gate.STOP, (1,))])))
        # without a written deal the slave ahead still receives nothing
        self.assertEqual(self.step(after, bytes(s), [dataclasses.replace(d, state="done")]),
                         steps.Step("none", None, gate.verdict([])))

    def test_slave_step_accepts_a_set_slave_version(self):
        # R54: back in `master_written` after a one-slot restore, delivered again
        after, slave, d, every = written_pair(deals.SWAP)
        again = [dataclasses.replace(d, slave_version=7)]
        self.assertEqual(self.step(after, slave, again), self.step(after, slave, every))

    def test_no_deals_no_change(self):
        cases = [dated(D(2026, 8, 25), D(2026, 8, 25)), dated(D(2026, 8, 1), D(2026, 8, 25)),
                 dated(D(2026, 8, 13), D(2026, 8, 10)), deal_pair()]
        master, slave = dated(D(2026, 8, 25), D(2026, 8, 25))
        with_b_players(master, slave)
        slave[layout.player_off(6) + CONTRACT_END_REL] = 9
        cases.append((master, slave))
        done = [a_deal(deals.SALE_AB, "done")]
        for i, (master, slave) in enumerate(cases):
            m0, s0 = bytes(master), bytes(slave)
            digest = overlay.club_digest(s0, B)
            with self.subTest(i):
                for pending in ((), done):
                    self.assertEqual(steps.master_step(m0, s0, A, B, None, pending), steps.master_step(m0, s0, A, B))
                    self.assertEqual(steps.slave_step(m0, s0, A, B, digest, None, pending),
                                     steps.slave_step(m0, s0, A, B, digest))


class GoldenDealStepTest(unittest.TestCase):
    """The whole slave step on the two stage-8 slave goldens with their deals."""

    def run_case(self, cid):
        if not golden.available(cid):
            self.skipTest("golden case %s not available" % cid)
        c = golden.case(cid)
        m, x = golden.load(c["master"]), golden.load(c["live_before"])
        pending, every = dl.slave_golden_deals(c, x)
        step = steps.slave_step(m, x, c["a"], c["b"], overlay.club_digest(x, c["b"]), None, every)
        # the product's slave side (no template: R58) on the golden `out`
        out = dl.slave_golden_out(c)
        deals.slave_side(out, x, c["a"], c["b"], pending, every)
        return c, m, x, pending, step, out

    def received(self, pending):
        return [gate.Finding("deal_received", gate.NOTE, (d.number, d.kind, d.player)) for d in pending]

    def test_deal_s8_slave(self):
        c, m, x, pending, step, out = self.run_case("deal_s8_slave")
        self.assertEqual((step.recipe, step.keep_b, step.verdict), ("loop_slave", False, gate.verdict(self.received(pending))))
        self.assertEqual(dl.user_side(step.block), dl.user_side(out))
        # R76 (M-2): the whole step writes nothing besides the loop but `slave_side`'s regions
        plain = bytes(transplant.loop_slave(m, x, c["a"], c["b"]).block)
        regions = deals._user_side_ranges(x)
        for lo, hi in syncfake.diff_ranges(plain, step.block):
            self.assertTrue(any(r_lo <= lo and hi <= r_hi for r_lo, r_hi in regions), hex(lo))

    def test_deal_s8_slave_loans(self):
        # measured 03/12: a cup hole of the loop's block (#5483, 17/10/2026, the slave), not
        # the deal's: the loop's block without the deals holds it too
        c, m, x, pending, step, out = self.run_case("deal_s8_slave_loans")
        hole = gate.Finding("cup_hole", gate.STOP, ((5483,), D(2026, 10, 17), "slave"))
        self.assertEqual((step.recipe, step.keep_b, step.block), ("loop_slave", False, None))
        self.assertEqual(step.verdict, gate.verdict(self.received(pending) + [hole]))
        plain = transplant.loop_slave(m, x, c["a"], c["b"])
        self.assertEqual(steps._cup_hole(plain.block, "slave"), [hole])
        with mock.patch.object(steps, "_cup_hole", return_value=[]):
            step = steps.slave_step(m, x, c["a"], c["b"], overlay.club_digest(x, c["b"]), None, pending)
        self.assertEqual(step.verdict, gate.verdict(self.received(pending)))
        self.assertEqual(dl.user_side(step.block), dl.user_side(out))


# -- R76, W-A: the master's world without the deal; a loan changed across a jump ---------

LATER = D(2026, 8, 5)                   # DEAL_DAY + 4: no lived day, no deadline day


def not_in_master(number, version):
    return steps.Step("loop_slave", None, gate.verdict(
        [gate.Finding("deal_not_in_master", gate.STOP, (number, version))]))


class DealNotInMasterTest(unittest.TestCase):
    """R76 (A-I-1): a delivery whose master's world does not hold the deal's write is one
    named stop, `deal_not_in_master` (number, master_version), nothing written."""

    def step(self, master, slave, pending):
        return steps.slave_step(bytes(master), bytes(slave), A, B, overlay.club_digest(bytes(slave), B),
                                None, pending)

    def test_an_option_the_master_does_not_hold(self):
        # the reviewer's case (probe_option_unwritten.py): before, GO `deal_received` with B's
        # status (owner A) or kept rows (owner B) and B's budget written
        for owner in ("a", "b"):
            for version in (12, None):
                with self.subTest(owner, version=version):
                    master, slave = deal_pair(owner)
                    loan, d = option_deals(owner, "master_written")
                    d = dataclasses.replace(d, master_version=version)
                    self.assertEqual(self.step(master, slave, [loan, d]), not_in_master(d.number, version))

    def test_each_field_of_the_exercise(self):
        # the master's record must show the exercise as `master_side` writes it
        fields = (("+0x11A", layout.PLAYER_LOAN_FLAG, b"\x01"),
                  ("+0x13C", layout.PLAYER_LOAN_END, b"\xea\x07\x0c\x1f"),
                  ("+0x108", layout.PLAYER_CONTRACT_END, b"\xed\x07\x06\x1e"),
                  ("+0x12C", layout.PLAYER_WAGE, struct.pack("<I", 3199)),
                  ("+0x138", layout.PLAYER_JOINED, b"\xea\x07\x07\x1f"))
        for owner in ("a", "b"):
            after, slave, d, every = written_pair(owner)
            d = dataclasses.replace(d, master_version=12)
            every = [every[0], d]
            p = layout.player_off(dl.A_SLOT if owner == "a" else dl.B_SLOT)
            self.assertEqual(self.step(after, slave, every).verdict.kind, gate.GO)
            for name, off, value in fields:
                with self.subTest(owner, field=name):
                    m = bytearray(after)
                    self.assertNotEqual(bytes(m[p + off:p + off + len(value)]), value)
                    m[p + off:p + off + len(value)] = value
                    self.assertEqual(self.step(m, slave, every), not_in_master(2, 12))

    def test_the_five_other_kinds_without_the_write(self):
        # before: a technical `sync_error` ("slot ... of the delivered block holds ...")
        for kind in (deals.SALE_AB, deals.SALE_BA, deals.SWAP, deals.LOAN_AB, deals.LOAN_BA):
            for version in (12, None):
                with self.subTest(kind, version=version):
                    master, slave = deal_pair()
                    d = a_deal(kind, "master_written", master_version=version)
                    self.assertEqual(self.step(master, slave, [d]), not_in_master(1, version))

    def test_the_lowest_failing_deal_is_named(self):
        # two deals delivered at once, the master holding only the first
        master, slave = deal_pair()
        first = a_deal(deals.SALE_AB, "master_written", master_version=12)
        second = a_deal(deals.SALE_BA, "master_written", number=2, master_version=13)
        after = deals.master_side(bytes(master), bytes(slave), A, B, first)
        self.assertEqual(self.step(after, slave, [first, second]), not_in_master(2, 13))


class JumpLoanTest(unittest.TestCase):
    """R76 (A-I-2): on a date jump the loan fields (+0x130, +0x13C, +0x11A) of every player on
    loan between the two clubs, both directions, in the master and in the base (the world the
    slave last received) are compared: a difference stops `loan_differs`, nothing written;
    without a base such a loan stops `ai_move_no_base` (count, "loans")."""

    def step(self, master, slave, base, pending):
        slave = bytes(slave)
        return steps.slave_step(bytes(master), slave, A, B, overlay.club_digest(slave, B), base, pending)

    def jumped(self, owner, edit=None):
        """(master at LATER, slave, the loan `done`): `deal_pair(owner)`, the master's record
        of the loaned player changed by `edit` (a function of the master and his offset)."""
        master, slave = deal_pair(owner)
        loan = option_deals(owner)[0]
        if edit is not None:
            edit(master, layout.player_off(dl.A_SLOT if owner == "a" else dl.B_SLOT))
        syncfake.set_date(master, LATER)
        return master, bytes(slave), [loan]

    def test_option_exercised_in_the_masters_menus_then_a_jump(self):
        # the reviewer's case (probe_option_menus_jump.py, owner b: A's user exercises the
        # option in the master's menus, then plays on to 05/08): before, the plain `jump` ASK
        master0, slave = deal_pair("b")
        loan, opt = option_deals("b")
        m = bytearray(deals.master_side(bytes(master0), bytes(slave), A, B, opt, loan))
        syncfake.set_date(m, LATER)
        stop = steps.Step("loop_slave", None, gate.verdict(
            [gate.Finding("loan_differs", gate.STOP, (dl.B_PLAYER, B))]))
        with mock.patch.object(transplant, "loop_slave", side_effect=AssertionError("loop")):
            self.assertEqual(self.step(m, slave, bytes(slave), [loan]), stop)

    def test_each_loan_field_in_both_directions(self):
        def flag(m, p):
            m[p + layout.PLAYER_LOAN_FLAG] = 0
            m[p + layout.PLAYER_LOAN_END:p + layout.PLAYER_LOAN_END + 4] = layout.LOAN_END_NONE

        def end(m, p):
            struct.pack_into("<HBB", m, p + layout.PLAYER_LOAN_END, 2027, 6, 30)

        def owner_field(m, p):
            struct.pack_into("<I", m, p + layout.PLAYER_PREV_CLUB, C)
        for owner, player, club in (("a", dl.A_PLAYER, A), ("b", dl.B_PLAYER, B)):
            for name, edit in (("exercised", flag), ("loan end", end), ("owner", owner_field)):
                with self.subTest(owner, edit=name):
                    master, slave, pending = self.jumped(owner, edit)
                    step = self.step(master, slave, slave, pending)
                    self.assertEqual(step, steps.Step("loop_slave", None, gate.verdict(
                        [gate.Finding("loan_differs", gate.STOP, (player, club))])))

    def test_an_untouched_loan_jumps_as_before(self):
        for owner in ("a", "b"):
            with self.subTest(owner):
                master, slave, pending = self.jumped(owner)
                step = self.step(master, slave, slave, pending)
                self.assertEqual((step.recipe, step.verdict.kind), ("loop_slave", gate.ASK))
                self.assertIsNotNone(step.block)
                self.assertIn(("jump", gate.ASK, (4, DEAL_DAY, LATER)), codes(step))
                self.assertNotIn("loan_differs", [f.code for f in step.verdict.findings])

    def test_without_a_base_an_untouched_loan_jumps(self):
        # R78 (the review's control): with no base the master is compared with the slave; an
        # untouched loan between the clubs passes (W-A: `ai_move_no_base` "loans", a dead end)
        for owner in ("a", "b"):
            with self.subTest(owner):
                master, slave, pending = self.jumped(owner)
                step = self.step(master, slave, None, pending)
                self.assertEqual(step, self.step(master, slave, slave, pending))
                self.assertEqual((step.recipe, step.verdict.kind), ("loop_slave", gate.ASK))
                self.assertIn(("jump", gate.ASK, (4, DEAL_DAY, LATER)), codes(step))
        # no loan between the clubs: the jump as before
        master, slave = deal_pair()
        syncfake.set_date(master, LATER)
        step = self.step(master, slave, None, ())
        self.assertEqual((step.recipe, step.verdict.kind), ("loop_slave", gate.ASK))

    def test_without_a_base_a_changed_loan_stops(self):
        # R78: the constructed case with no base - an option exercised in the game's menus of
        # the master (owner b: the slave still shows the loan) or of the slave (owner a: the
        # master still shows it), then a jump: `loan_differs`, nothing written
        master0, slave0 = deal_pair("b")
        loan, opt = option_deals("b")
        m = bytearray(deals.master_side(bytes(master0), bytes(slave0), A, B, opt, loan))
        syncfake.set_date(m, LATER)
        cases = [("owner b, the master's menus", m, bytes(slave0), (dl.B_PLAYER, B), [loan])]
        master0, slave0 = deal_pair("a")
        loan = option_deals("a")[0]
        s = bytearray(slave0)
        p = layout.player_off(dl.A_SLOT)
        s[p + layout.PLAYER_LOAN_FLAG] = 0
        s[p + layout.PLAYER_LOAN_END:p + layout.PLAYER_LOAN_END + 4] = layout.LOAN_END_NONE
        usertables.set_status(s, dl.A_SLOT, loan.player, layout.STATUS_BOUGHT)
        usertables.budget_add(s, -loan.option_fee)
        syncfake.set_date(master0, LATER)
        cases.append(("owner a, the slave's menus", master0, bytes(s), (dl.A_PLAYER, A), [loan]))
        for name, master, slave, data, pending in cases:
            with self.subTest(name):
                with mock.patch.object(transplant, "loop_slave", side_effect=AssertionError("loop")):
                    step = self.step(master, slave, None, pending)
                self.assertEqual(step, steps.Step("loop_slave", None, gate.verdict(
                    [gate.Finding("loan_differs", gate.STOP, data)])))

    def test_a_loan_with_another_club_is_not_compared(self):
        # B's player on loan at C (not between the two clubs) changed in the master: not this
        # check's (the classification and R40 judge B's squad)
        master, slave = deal_pair()
        slot, player = 300, 7000
        for block in (master, slave):
            p = layout.player_off(slot)
            syncfake.put_player(block, slot, player, C)
            struct.pack_into("<I", block, p + layout.PLAYER_PREV_CLUB, B)
            block[p + layout.PLAYER_LOAN_FLAG] = 1
            struct.pack_into("<HBB", block, p + layout.PLAYER_LOAN_END, 2027, 6, 30)
        struct.pack_into("<HBB", master, layout.player_off(slot) + layout.PLAYER_LOAN_END, 2027, 1, 31)
        syncfake.set_date(master, LATER)
        step = self.step(master, slave, bytes(slave), ())
        self.assertEqual((step.recipe, step.verdict.kind), ("loop_slave", gate.ASK))

    def test_the_same_date_is_not_this_check(self):
        # at one date `gate.loans_differ` compares the master with the slave (R66 (2), R67)
        master, slave = deal_pair("b")
        loan = option_deals("b")[0]
        with mock.patch.object(gate, "loans_moved", side_effect=AssertionError("checked")):
            step = self.step(master, slave, None, [loan])
        self.assertEqual(step.verdict.kind, gate.GO)


# ---------------------------------------------------------------- F-7 (stage 21, R90 (1))

# stage 21's pair J: AS Roma (master), Cagliari Calcio (slave); its dumps are read in place
# from the spike folder (`dumps21`), skipped without them (git-ignored data, as stage 19's)
RA, RB = 0x001F4023, 0x00500016
CLASH = 620                              # Cagliari - Roma (or Roma - Cagliari) of 01/02/2027


def stage21(*names):
    """The decompressed stage-21 dumps `names` (`dumps21\\<name>.bin.z` of the spike folder);
    SkipTest when the folder or a file is missing."""
    import zlib
    from tests.test_sync_turns import real_spike_dir
    spike = real_spike_dir()
    paths = [spike / "dumps21" / (n + ".bin.z") for n in names] if spike else []
    if not paths or not all(p.is_file() for p in paths):
        raise unittest.SkipTest("stage-21 dumps not available")
    return tuple(zlib.decompress(p.read_bytes()) for p in paths)


def sheet_list(index):
    """The squad-index list area of team-sheet entry `index` (`verify.drop_reload_noise`'s)."""
    start = layout.SHEET_OFF + index * layout.SHEET_STRIDE
    return start + layout.SHEET_LIST_REL, start + layout.SHEET_STRIDE


class NoiseOnlyStepTest(unittest.TestCase):
    """F-7 (stage 21, D7; ruling R90 (1)): a slave step whose block differs from the live slave
    only by what `verify.drop_reload_noise` excuses writes nothing (verdict unchanged). The
    slave here has already received the loop (`slave_go`'s block): the game's load then
    changes bytes the loop takes from the master again."""

    def setUp(self):
        master, slave = dated(D(2026, 8, 25), D(2026, 8, 25))
        with_b_players(master, slave)
        self.master = bytes(master)
        self.looped = bytes(transplant.loop_slave(self.master, bytes(slave), A, B).block)

    def step(self, slave):
        return steps.slave_step(self.master, slave, A, B, overlay.club_digest(slave, B))

    def edited(self, *offsets):
        out = bytearray(self.looped)
        for off in offsets:
            out[off] ^= 0x5A
        return bytes(out)

    def test_the_looped_slave_itself_gets_nothing(self):
        self.assertEqual(self.step(self.looped), steps.Step("loop_slave", None, gate.verdict([])))

    def test_one_clubs_sheet_list_or_a_flag_byte_is_noise(self):
        lo, hi = sheet_list(C & layout.CLUB_INDEX_MASK)
        flag = layout.player_off(9) + layout.PLAYER_FLAGS_REL        # C's player, not B's
        for name, slave in (("one sheet list", self.edited(lo, lo + 7, hi - 1)),
                            ("a flag byte", self.edited(flag)),
                            ("both", self.edited(lo, flag))):
            with self.subTest(name):
                self.assertNotEqual(bytes(transplant.loop_slave(self.master, slave, A, B).block), slave)
                self.assertEqual(self.step(slave), steps.Step("loop_slave", None, gate.verdict([])))

    def test_two_clubs_sheet_lists_are_written(self):
        # `drop_reload_noise` excuses at most one entry's list: two are no noise
        (c_lo, _), (e_lo, _) = sheet_list(C & layout.CLUB_INDEX_MASK), sheet_list(E & layout.CLUB_INDEX_MASK)
        slave = self.edited(c_lo, e_lo)
        step = self.step(slave)
        self.assertEqual((step.recipe, step.verdict), ("loop_slave", gate.verdict([])))
        self.assertEqual(step.block, bytes(transplant.loop_slave(self.master, slave, A, B).block))
        self.assertEqual(syncfake.diff_ranges(step.block, slave), [(c_lo, c_lo + 1), (e_lo, e_lo + 1)])

    def test_one_byte_that_is_no_noise_is_written(self):
        entry = layout.SHEET_OFF + (C & layout.CLUB_INDEX_MASK) * layout.SHEET_STRIDE
        lo, _ = sheet_list(C & layout.CLUB_INDEX_MASK)
        for name, off in (("a sheet entry's head", entry + 0x10),
                          ("a byte of C's player record", layout.player_off(9) + 0x30)):
            with self.subTest(name):
                slave = self.edited(off, lo)            # with one sheet list beside it
                want = bytes(transplant.loop_slave(self.master, slave, A, B).block)
                self.assertNotEqual(want[off], slave[off])
                step = self.step(slave)
                self.assertEqual(step.block, want)
                self.assertEqual(step.verdict, gate.verdict([]))
        # F-1 (R65): the time-state stop byte the reload check excuses after a jump is no noise
        # here (`drop_reload_noise` does not excuse it; a jump is never judged, above)
        ts = (layout.TIME_STATE_STOP_BYTE_OFF, layout.TIME_STATE_STOP_BYTE_OFF + 1)
        self.assertEqual(verify.drop_reload_noise([ts]), [ts])

    def test_the_verdict_is_kept(self):
        # no block, the findings of the step as they were (a note here, then an ask)
        lo, _ = sheet_list(C & layout.CLUB_INDEX_MASK)
        slave = self.edited(lo)
        for finding in (gate.Finding("draw_replaced", gate.NOTE, (5480,)),
                        gate.Finding("friendly_lost", gate.ASK, (9, D(2026, 9, 1)))):
            with self.subTest(finding.code):
                with mock.patch.object(gate, "check_loop", return_value=[finding]):
                    step = self.step(slave)
                self.assertEqual(step, steps.Step("loop_slave", None, gate.verdict([finding])))

    def test_a_stop_is_unchanged(self):
        lo, _ = sheet_list(C & layout.CLUB_INDEX_MASK)
        slave = self.edited(lo)
        step = steps.slave_step(self.master, slave, A, B, None)       # no digest: b_not_returned
        self.assertEqual(step, steps.Step("loop_slave", None, gate.verdict(
            [gate.Finding("b_not_returned", gate.STOP)])))

    def test_a_stop_of_the_loop_is_kept_on_the_noise_path(self):
        # F-8 (F-7 M-2, the reviewer's mutant N18): with the digest the step reaches the noise
        # rule; a stop of the loop's check (here a cup hole's kind, forced) stays in the verdict
        lo, _ = sheet_list(C & layout.CLUB_INDEX_MASK)
        slave = self.edited(lo)
        stop = gate.Finding("outside_overlay", gate.STOP, (3,))
        for found in ([stop], [gate.Finding("draw_replaced", gate.NOTE, (5480,)), stop]):
            with self.subTest(len(found)):
                with mock.patch.object(gate, "check_loop", return_value=list(found)):
                    step = self.step(slave)
                self.assertEqual(step, steps.Step("loop_slave", None, gate.verdict(found)))
                self.assertEqual(step.verdict.kind, gate.STOP)

    def test_a_jump_is_never_judged(self):
        # at another date the block's date is no noise: the check is not even run there (a
        # jump's block of stage 21 differs in 121956 ranges: 0.5 s more per step otherwise)
        master, slave = dated(D(2026, 8, 13), D(2026, 8, 10))
        with_b_players(master, slave)
        with mock.patch.object(verify, "drop_reload_noise", side_effect=AssertionError("judged")):
            step = steps.slave_step(bytes(master), bytes(slave), A, B, overlay.club_digest(bytes(slave), B))
        self.assertIsNotNone(step.block)
        self.assertEqual(step.verdict.kind, gate.ASK)

    def test_a_deal_delivery_is_never_judged_noise(self):
        # R90 (1): a delivery block is written even if it differed from the live slave only in
        # noise (here forced: the loop's block made the live slave plus one flag byte)
        after, slave, d, every = written_pair(deals.SALE_AB)
        real = transplant.loop_slave(after, slave, A, B)
        out = bytearray(slave)
        out[layout.player_off(dl.B_SLOT) + layout.PLAYER_FLAGS_REL] ^= 0x40
        forced = dataclasses.replace(real, block=out)
        self.assertEqual(verify.drop_reload_noise(verify.diff_ranges(bytes(out), slave)), [])
        with mock.patch.object(transplant, "loop_slave", return_value=forced), \
                mock.patch.object(deals, "slave_side", return_value=[]), \
                mock.patch.object(gate, "check_loop", return_value=[]), \
                mock.patch.object(gate, "check_delivered", return_value=[]), \
                mock.patch.object(verify, "outside_overlay", return_value=[]):
            step = steps.slave_step(after, slave, A, B, overlay.club_digest(slave, B), None, every)
        self.assertEqual((step.recipe, step.block, step.verdict), ("loop_slave", bytes(out), gate.verdict([])))


class SkippedBaseTest(unittest.TestCase):
    """F-7: a step that writes nothing leaves the base as it was (no verified write makes a new
    one). The base and the block not written differ only in reload noise; nothing that reads
    the base (the classification of the master AI's moves, their undo, the jump's loan check)
    nor club B's digest (the deals' and the turn's) reads those bytes."""

    def noisy_base(self, base, b):
        out = bytearray(base)
        out[layout.POINTER[0]:layout.POINTER[1]] = bytes(x ^ 0xFF for x in out[layout.POINTER[0]:layout.POINTER[1]])
        for slot in range(layout.PLAYER_COUNT):        # every player's volatile byte
            out[layout.player_off(slot) + layout.PLAYER_FLAGS_REL] ^= 0xFF
        lo, hi = sheet_list(b & layout.CLUB_INDEX_MASK)  # B's own sheet list, the one list excused
        out[lo:hi] = bytes(x ^ 0xFF for x in out[lo:hi])
        self.assertEqual(verify.drop_reload_noise(verify.diff_ranges(bytes(out), base)), [])
        return bytes(out)

    def test_the_readers_of_the_base_ignore_the_noise(self):
        import tests.test_sync_aimoves as aimoves_t
        master, slave, base = (bytes(x) for x in aimoves_t.ai_world())
        noisy = self.noisy_base(base, B)
        moves, stops = aimoves.classify(master, slave, base, A, B)
        self.assertEqual(len(moves), 2)
        self.assertEqual(aimoves.classify(master, slave, noisy, A, B), (moves, stops))
        self.assertEqual(aimoves.undo(master, slave, noisy, A, B, moves), aimoves.undo(master, slave, base, A, B, moves))
        self.assertEqual(gate.loans_moved(master, noisy, slave, A, B), gate.loans_moved(master, base, slave, A, B))
        self.assertEqual(overlay.club_digest(noisy, B), overlay.club_digest(base, B))
        for m in (master, bytes(aimoves.undo(master, slave, base, A, B, moves)[0])):
            self.assertEqual(steps.master_step(m, slave, A, B, noisy), steps.master_step(m, slave, A, B, base))

    def test_on_stage_21s_pair(self):
        master, written, reload = stage21("0003_20270103_s", "p1_s_0103_scritto", "p1_s_0103_reload")
        would = bytes(transplant.loop_slave(master, reload, RA, RB).block)
        self.assertEqual(verify.drop_reload_noise(verify.diff_ranges(would, written)), [])
        self.assertEqual(overlay.club_digest(would, RB), overlay.club_digest(reload, RB))
        self.assertEqual(aimoves.classify(master, reload, written, RA, RB),
                         aimoves.classify(master, reload, would, RA, RB))
        self.assertEqual(gate.loans_moved(master, written, reload, RA, RB),
                         gate.loans_moved(master, would, reload, RA, RB))
        noisy = self.noisy_base(written, RB)
        self.assertEqual(aimoves.classify(master, reload, noisy, RA, RB),
                         aimoves.classify(master, reload, written, RA, RB))


class RealNoiseOnlyStepTest(unittest.TestCase):
    """F-7 on stage 21's pair J at 03/01/2027 (both worlds; Cagliari plays AC Monza that day):
    after the verified loop of p1 (and before it, and after p2's) the loop would write the same
    5 ranges / 21 bytes of AC Monza's team-sheet list (entry 32) that every reload puts back:
    no block now, recipe and verdict as before."""

    def test_the_same_date_loop_writes_nothing(self):
        master, written, reload, before, reload2 = stage21(
            "0003_20270103_s", "p1_s_0103_scritto", "p1_s_0103_reload", "0005_20270103_s", "p2_s_0103_reload")
        for name, slave in (("p1 reload", reload), ("before p1", before), ("p2 reload", reload2)):
            with self.subTest(name):
                r = transplant.loop_slave(master, slave, RA, RB)
                ranges = verify.diff_ranges(bytes(r.block), slave)
                self.assertEqual((len(ranges), sum(hi - lo for lo, hi in ranges)), (5, 21))
                lo, hi = sheet_list(32)
                self.assertTrue(all(lo <= a and b <= hi for a, b in ranges), ranges)
                self.assertEqual(verify.drop_reload_noise(ranges), [])
                step = steps.slave_step(master, slave, RA, RB, overlay.club_digest(slave, RB), written)
                self.assertEqual(step, steps.Step("loop_slave", None, gate.verdict([])))


def master_holding_b(master, slave, b):
    """`master` holding club B's records as the slave has them except the time bytes
    (`layout.PLAYER_TIME`, `+0x10C` bits 6-7 included): what a same-date return before the
    clash leaves, then the clash and three days lived in the master."""
    out = bytearray(master)
    time = {i for lo, hi in layout.PLAYER_TIME for i in range(lo, hi)}
    for slot in clubs.club_player_slots(slave, master, b):
        p = layout.player_off(slot)
        for i in range(layout.PLAYER_NEXT_REL):
            if i == 0x10C:
                out[p + i] = (master[p + i] & 0xC0) | (slave[p + i] & 0x3F)
            elif i not in time:
                out[p + i] = slave[p + i]
    return bytes(out)


class ClashKeptBTest(unittest.TestCase):
    """R90 (1), stage 21 D11: a jump that keeps club B's records from the slave (`keep_b`) while
    the master's world holds the clash played that the slave holds unplayed (the match
    `giro._effective_b_match` leaves out) asks first: the clash's appearances of B's players
    stay in the master only. No merge; a no changes nothing."""

    def test_the_keep_b_jump_across_the_clash_asks(self):
        master, slave = stage21("m14_2027-02-04", "J_s_0201_jump_pre")
        jump = [("jump", gate.ASK, (3, D(2027, 2, 1), D(2027, 2, 4))), ("jump_losses", gate.NOTE, (3,))]
        ask = ("clash_kept_b", gate.ASK, (D(2027, 2, 1), CLASH))
        # a stale digest (the night's), none, and the slave's own: the slave renewed contracts on
        # 31/01 that the master never got (+0x108, 9 players), so even the slave's digest keeps B
        # (`ai_touched_b`): the clash's appearances would be lost the same way. R151 (10/12/2026):
        # the tenth was Pisilli (slot 1191), on loan from Roma, renewed by the master's user to
        # 2030 (the slave 2027): the master's own contract, not the AI's touch
        for name, digest, touched in (("stale", "stale", []), ("none", None, []),
                                      ("the slave's", overlay.club_digest(slave, RB),
                                       [("ai_touched_b", gate.NOTE, (9,))])):
            with self.subTest(name):
                step = steps.slave_step(master, slave, RA, RB, digest)
                self.assertEqual((step.recipe, step.keep_b, step.verdict.kind), ("loop_slave", True, gate.ASK))
                self.assertIsNotNone(step.block)
                self.assertEqual(codes(step), touched + jump + [("b_kept", gate.NOTE, ()), ask])

    def test_the_master_holding_the_slaves_b_jumps_without_the_ask(self):
        master, slave = stage21("m14_2027-02-04", "J_s_0201_jump_pre")
        held = master_holding_b(master, slave, RB)
        step = steps.slave_step(held, slave, RA, RB, overlay.club_digest(slave, RB))
        self.assertEqual((step.recipe, step.keep_b), ("loop_slave", False))
        self.assertIsNotNone(step.block)
        self.assertEqual(codes(step), [("jump", gate.ASK, (3, D(2027, 2, 1), D(2027, 2, 4))),
                                       ("jump_losses", gate.NOTE, (3,))])

    def test_which_match_is_the_clash_in_the_master(self):
        from dualml.sync import bmatches
        m14, m13, slave = stage21("m14_2027-02-04", "m13_2027-02-01", "J_s_0201_jump_pre")
        world = bmatches.master_world(m14, slave, RA, RB)[0]
        found = steps._clash_in_master(world, slave, RA, RB)
        self.assertEqual((found.number, found.date, found.played), (CLASH, D(2027, 2, 1), False))
        # before the clash (the master on 01/02 not played yet): none; the clash of 03/10/2026,
        # played in both worlds, is never named
        self.assertIsNone(steps._clash_in_master(bmatches.master_world(m13, slave, RA, RB)[0], slave, RA, RB))
        # the same number with other clubs in the master's world: not that match
        other = bytearray(world)
        off = layout.detail_off(CLASH)
        home, away = other[off + layout.DETAIL_HOME:off + layout.DETAIL_HOME + 4], \
            other[off + layout.DETAIL_AWAY:off + layout.DETAIL_AWAY + 4]
        other[off + layout.DETAIL_HOME:off + layout.DETAIL_HOME + 4] = away
        other[off + layout.DETAIL_AWAY:off + layout.DETAIL_AWAY + 4] = home
        self.assertIsNone(steps._clash_in_master(bytes(other), slave, RA, RB))

    def test_the_clash_is_judged_on_the_masters_world_not_its_raw_block(self):
        # F-8 (F-7 M-3, the reviewer's mutant N13): the slave's step looks for the clash in the
        # master's world numbered as the slave (`bmatches.master_world`), never in the master's
        # raw block. Stage 21 keeps number 620 in both, so the world is changed here, seen by the
        # step only: the clash only in the world asks, the clash only in the raw block does not
        from dualml.sync import bmatches
        master, slave = stage21("m14_2027-02-04", "J_s_0201_jump_pre")
        world = bmatches.master_world(master, slave, RA, RB)[0]
        off = layout.detail_off(CLASH)
        h, a_ = slice(off + layout.DETAIL_HOME, off + layout.DETAIL_HOME + 4), \
            slice(off + layout.DETAIL_AWAY, off + layout.DETAIL_AWAY + 4)

        def swapped(block):
            out = bytearray(block)
            out[h], out[a_] = block[a_], block[h]
            return bytes(out)

        class World:                            # `bmatches` as `steps` sees it, its world given
            def __init__(self, given):
                self.given = given

            def __getattr__(self, name):
                return getattr(bmatches, name)

            def master_world(self, *args):
                return (self.given,) + tuple(bmatches.master_world(*args)[1:])

        for name, raw, given, asks in (("only in the world", swapped(master), world, True),
                                       ("only in the raw block", master, swapped(world), False)):
            with self.subTest(name):
                with mock.patch.object(steps, "bmatches", World(given)):
                    step = steps.slave_step(raw, slave, RA, RB, "stale")
                self.assertTrue(step.keep_b)
                self.assertEqual("clash_kept_b" in [f.code for f in step.verdict.findings], asks)

    def test_a_b_match_against_another_club_is_no_clash(self):
        master, slave = dated(D(2026, 8, 25), D(2026, 8, 20))
        loop.play(master, B_MATCH, 1, 1, entry=0x55)          # B - E, played in the master only
        self.assertIsNone(steps._clash_in_master(bytes(master), bytes(slave), A, B))

    def test_a_keep_b_jump_without_a_clash_does_not_ask(self):
        master, slave = dated(D(2026, 8, 13), D(2026, 8, 10))
        with_b_players(master, slave)
        step = steps.slave_step(bytes(master), bytes(slave), A, B, None)
        self.assertTrue(step.keep_b)
        self.assertNotIn("clash_kept_b", [f.code for f in step.verdict.findings])


# ---------------------------------------------------------------- golden

class GoldenStepTest(unittest.TestCase):
    """The step on the proven writes gives the written block; blocks are never printed."""

    def load(self, case_id):
        if not golden.available(case_id):
            self.skipTest("golden case %s not available" % case_id)
        c = golden.case(case_id)
        return c, golden.load(c["live_before"]), golden.load(c["written"])

    def assert_block(self, step, want):
        self.assertNotEqual(step.verdict.kind, gate.STOP, step.verdict.findings)
        self.assertIsNotNone(step.block)
        self.assertEqual(syncfake.diff_ranges(step.block, want), [])

    def slave_case(self, case_id, digest, keep_b):
        c, live, written = self.load(case_id)
        # stage 11: master and written as the stage-11 unit leaves club B (the spike's
        # whole-stride copies missed the abilities of a B player whose slot s-1 is not B)
        master = golden.stage11_loop(case_id, "master")
        digest = overlay.club_digest(live, c["b"]) if digest else None
        step = steps.slave_step(master, live, c["a"], c["b"], digest)
        self.assertEqual((step.recipe, step.keep_b), ("loop_slave", keep_b))
        self.assert_block(step, golden.stage11_loop(case_id, "written"))
        return step

    def test_slave_step_loop_same_date_diff_r3(self):
        self.assertEqual(self.slave_case("loop_same_date_diff_r3", True, False).verdict.kind, gate.GO)

    def test_slave_step_loop_same_date_same(self):
        self.assertEqual(self.slave_case("loop_same_date_same", True, False).verdict.kind, gate.GO)

    def test_slave_step_loop_jump_clash(self):
        self.assertEqual(self.slave_case("loop_jump_clash", True, False).verdict.kind, gate.ASK)

    def test_slave_step_loop_jump_keep_b(self):
        self.assertEqual(self.slave_case("loop_jump_keep_b", False, True).verdict.kind, gate.ASK)

    def master_case(self, case_id):
        c, live, written = self.load(case_id)
        slave = golden.load(c["slave"])
        step = steps.master_step(live, slave, c["a"], c["b"])
        self.assertEqual(step.recipe, "return_b")
        return c, live, slave, written, step

    def test_master_step_return_league_same(self):
        c, live, slave, written, step = self.master_case("return_league_same")
        # stage 11: `slsync clubb` copied whole strides; the step copies the bytes each player owns
        self.assert_block(step, golden.stage11_unit(written, live, slave, c["b"]))
        self.assertEqual(step.b_digest, overlay.club_digest(slave, c["b"]))

    def test_master_step_return_cup_with_cupfix(self):
        c, _, slave, written, step = self.master_case("return_cup_with_cupfix")
        self.assert_block(step, written)
        self.assertEqual(step.b_digest, overlay.club_digest(slave, c["b"]))

    def test_master_step_return_league_diff_r3(self):
        # R18: no players at different dates; written with the master's bytes back in
        # every range of B's player copy (as `test_sync_returnb`)
        c, live, slave, written, step = self.master_case("return_league_diff_r3")
        expected = bytearray(written)
        base = layout.club_off(c["b"])
        ranges = [(layout.player_off(s), layout.player_off(s + 1))
                  for s in clubs.club_player_slots(slave, live, c["b"])]
        ranges += [(base + lo, base + hi) for lo, hi in layout.SQUAD_PARTS_REL]
        for lo, hi in ranges:
            expected[lo:hi] = live[lo:hi]
        self.assert_block(step, bytes(expected))
        self.assertIsNone(step.b_digest)


# ---------------------------------------------------------------- F-3 (R13, design O-new-3)

def spike_dumps(folder, *names):
    """The decompressed dumps `names` of the spike folder's `folder`; SkipTest when missing."""
    import zlib
    from tests.test_sync_turns import real_spike_dir
    spike = real_spike_dir()
    paths = [spike / folder / (n + ".bin.z") for n in names] if spike else []
    if not paths or not all(p.is_file() for p in paths):
        raise unittest.SkipTest("%s dumps not available" % folder)
    return tuple(zlib.decompress(p.read_bytes()) for p in paths)


class RealClashLegTimeBytesTest(unittest.TestCase):
    """R13 (design O-new-3, review A.1): across stage 22's three clash legs (Roma master,
    Cagliari, 01/02 -> 04/02) club B's records differ from the world before the clash only in
    the time bytes, and B's squad parts are equal: by the advice the post-clash jump has
    `keep_b` False and no ask."""

    def test_the_three_legs_change_only_the_time_bytes(self):
        (pre,) = spike_dumps("dumps22", "q22_m_0201_before")
        for name in ("q22_w1_stop_20270204_live", "q22_w1e_stop_20270204_live",
                     "q22_w2_stop_20270204_live"):
            with self.subTest(leg=name):
                (post,) = spike_dumps("dumps22", name)
                slots = clubs.club_player_slots(post, pre, RB)
                self.assertTrue(slots)
                self.assertEqual(overlay.club_record_differences(
                    post, pre, slots, layout.PLAYER_TIME, layout.PLAYER_TIME_MASKS), [])
                self.assertFalse(overlay.squad_parts_differ(post, pre, RB))


# ---------------------------------------------------------------- F-3 steps (design sec 8: s8-s13)

def g():
    from tests import test_sync_giro as giro_t
    return giro_t


def p_state(code):
    """(master, slave, base, giro's blocked data) of the state after a clash whose row C (or row
    1's P3 variant) gives `code` (the giro tests' fixtures)."""
    gt = g()
    u = D(2026, 9, 25)
    base = None
    if code == "clash_on_lived_day":
        u = D(2027, 1, 31)
        master, slave = gt.after_clash(u, D(2027, 2, 6))
        data = (u,)
    elif code == "clash_leg_lived_day":
        u = D(2027, 1, 29)
        master, slave = gt.after_clash(u, D(2027, 2, 4),
                                       {gt.A_LEAGUE[23]: D(2027, 2, 4), gt.B_LEAGUE[23]: D(2027, 2, 7)})
        data = (u, D(2027, 1, 31))
    elif code == "clash_leg_b_match":
        master, slave = gt.after_clash(u, D(2026, 9, 29), {gt.A_LEAGUE[5]: D(2026, 9, 29)})
        loop.play(master, gt.B_LEAGUE[5], 0, 1)
        data = (u, (gt.B_LEAGUE[5],), D(2026, 9, 26))
    elif code == "clash_leg_loan_end":
        master, slave = gt.after_clash(u, D(2026, 9, 29), {gt.A_LEAGUE[5]: D(2026, 9, 29),
                                                           gt.B_LEAGUE[5]: D(2026, 10, 1)})
        gt.b_loan(master, slave, D(2026, 9, 27))
        data = (u, D(2026, 9, 27), 90)
    elif code == "clash_leg_passed":
        u = D(2027, 1, 28)
        master, slave = gt.after_clash(u, D(2027, 2, 2), {gt.B_LEAGUE[23]: D(2027, 2, 9)})
        data = (u, D(2027, 1, 30))
    else:                                               # clash_ai_moves
        master, slave = gt.after_clash(u, D(2026, 9, 26))
        base = gt.with_moves(master, slave)
        data = (2, u)
    return bytes(master), bytes(slave), base, data


NAMED = ("clash_on_lived_day", "clash_leg_lived_day", "clash_leg_b_match", "clash_leg_loan_end",
         "clash_leg_passed", "clash_ai_moves")


class RowCStepTest(unittest.TestCase):
    """g31-g35's step halves and s13: each named stop of row C (and row 1's P3 variant) is the
    slave step's stop, with giro's data, before `master_played_b`, the loan branch, classify and
    the loop: never the note `slave_lives_day`, never `sync_error`, never `deadline_jump`."""

    def test_each_named_stop_comes_first_with_giros_data(self):
        from dualml.sync import giro
        for code in NAMED:
            with self.subTest(code=code):
                master, slave, base, data = p_state(code)
                move = giro.next_move(master, slave, A, B, None, base=base)
                self.assertEqual((move.blocked, move.data), (code, data))
                for digest in (None, overlay.club_digest(slave, B)):
                    with mock.patch.object(transplant, "loop_slave", side_effect=AssertionError("loop")), \
                            mock.patch.object(steps, "_walk", side_effect=AssertionError("walk")), \
                            mock.patch.object(gate, "loans_moved", side_effect=AssertionError("loans")):
                        step = steps.slave_step(master, slave, A, B, digest, base)
                    self.assertEqual((step.recipe, step.block, codes(step)),
                                     ("loop_slave", None, [(code, gate.STOP, data)]))

    def test_s12_moves_after_the_clash_stop_both_steps(self):              # T10d
        master, slave, base, data = p_state("clash_ai_moves")
        self.assertEqual(codes(steps.master_step(master, slave, A, B, base)),
                         [("clash_ai_moves", gate.STOP, data)])
        self.assertEqual(codes(steps.slave_step(master, slave, A, B, None, base)),
                         [("clash_ai_moves", gate.STOP, data)])

    def test_s8_the_jump_after_a_same_date_return_keeps_no_b(self):        # T10b
        gt = g()
        master, slave = gt.after_clash(D(2026, 9, 25), D(2026, 9, 26))
        with_b_players(master, slave)
        m0, s0 = bytes(master), bytes(slave)
        step = steps.slave_step(m0, s0, A, B, overlay.club_digest(s0, B))
        self.assertEqual((step.recipe, step.keep_b, step.verdict.kind), ("loop_slave", False, gate.ASK))
        self.assertIsNotNone(step.block)
        self.assertNotIn("clash_kept_b", [f.code for f in step.verdict.findings])
        self.assertIn(("jump", gate.ASK, (1, D(2026, 9, 25), D(2026, 9, 26))), codes(step))
        # the clash played in the master reaches the slave with the jump
        self.assertTrue(step.block[layout.detail_off(gt.CLASH) + layout.DETAIL_FLAGS] & layout.FLAG_PLAYED)


class AcceptPathTest(unittest.TestCase):
    """g33's step halves and a12's core: [Q2-A] behind `proven.CLASH_LEG_ACCEPT` (off) or the
    acceptance flag (`accept_clash_leg`); [Q2-S] otherwise."""

    def state(self, changed=False):
        master, slave, base, data = p_state("clash_leg_b_match")
        master, slave = bytearray(master), bytearray(slave)
        with_b_players(master, slave)
        if changed:                     # the simulated match changed a non-time byte of B (S4)
            master[layout.player_off(5) + CONTRACT_END_REL] ^= 0x01
        return bytes(master), bytes(slave), data

    def test_the_switch_is_off(self):
        from dualml.sync import proven
        self.assertIs(proven.CLASH_LEG_ACCEPT, False)

    def test_switch_off_the_named_stop_and_no_accept_flag(self):
        master, slave, data = self.state()
        with mock.patch.object(transplant, "loop_slave", wraps=transplant.loop_slave) as loop_call:
            step = steps.slave_step(master, slave, A, B, overlay.club_digest(slave, B))
        self.assertEqual(codes(step), [("clash_leg_b_match", gate.STOP, data)])
        self.assertFalse(any(c.kwargs.get("accept_ai_played") for c in loop_call.call_args_list))

    def run_accept(self, master, slave, how):
        from dualml.sync import proven
        with mock.patch.object(transplant, "loop_slave", wraps=transplant.loop_slave) as loop_call:
            if how == "switch":
                with mock.patch.object(proven, "CLASH_LEG_ACCEPT", True):
                    step = steps.slave_step(master, slave, A, B, overlay.club_digest(slave, B))
            else:
                step = steps.slave_step(master, slave, A, B, overlay.club_digest(slave, B),
                                        accept_clash_leg=True)
        return step, loop_call

    def test_switch_on_or_the_flag_the_ask_with_the_accepted_block(self):
        # no step of the path reads a test-pair mark: the owner's own pair takes it the same way
        master, slave, data = self.state()
        u, numbers, first = data
        for how in ("switch", "flag"):
            with self.subTest(how=how):
                step, loop_call = self.run_accept(master, slave, how)
                self.assertEqual(step.verdict.kind, gate.ASK)
                self.assertIn(("clash_leg_b_match", gate.ASK, (u, numbers, first)), codes(step))
                self.assertNotIn("master_played_b", [f.code for f in step.verdict.findings])
                self.assertIn(("jump", gate.ASK, (4, u, D(2026, 9, 29))), codes(step))
                self.assertIsNotNone(step.block)
                self.assertTrue(loop_call.call_args.kwargs.get("accept_ai_played"))
                expected = transplant.loop_slave(master, slave, A, B, accept_ai_played=True)
                self.assertEqual(step.block, bytes(expected.block))

    def test_a_different_ai_played_set_stops(self):
        from dualml.sync import proven
        master, slave, _ = self.state()
        real = transplant.loop_slave

        def other(*args, **kw):
            r = real(*args, **kw)
            return dataclasses.replace(r, ai_played_b_matches=r.ai_played_b_matches + (9999,))
        with mock.patch.object(proven, "CLASH_LEG_ACCEPT", True), \
                mock.patch.object(transplant, "loop_slave", side_effect=other):
            step = steps.slave_step(master, slave, A, B, overlay.club_digest(slave, B))
        self.assertEqual(step.verdict.kind, gate.STOP)
        self.assertIsNone(step.block)
        self.assertEqual([f.code for f in step.verdict.findings], ["master_played_b"])

    def test_s4_with_clash_kept_b_both_asks(self):
        master, slave, data = self.state(changed=True)
        step, _ = self.run_accept(master, slave, "switch")
        found = [f.code for f in step.verdict.findings if f.kind == gate.ASK]
        self.assertTrue(step.keep_b)
        self.assertIn("clash_leg_b_match", found)
        self.assertIn("clash_kept_b", found)

    def test_prova_slave_step_returns_the_product_step_in_p3(self):          # m7
        from dualml import syncstep
        from dualml.sync import proven
        master, slave, _ = self.state()
        digest = overlay.club_digest(slave, B)
        for on in (False, True):
            with self.subTest(switch=on), mock.patch.object(proven, "CLASH_LEG_ACCEPT", on):
                self.assertEqual(syncstep.prova_slave_step(master, slave, A, B, digest),
                                 steps.slave_step(master, slave, A, B, digest))


class F3StepTest(unittest.TestCase):
    """The walk with moves (T5, S2), correction (ii) (T19), s11 (R90 (b))."""

    def test_t5_the_walks_note_in_both_steps(self):
        from tests import test_sync_aimoves as ai
        master, slave, base = ai.ai_world(D(2026, 9, 27), D(2026, 9, 24))
        master, slave = bytes(master), bytes(slave)
        note = steps.Step("none", None, gate.verdict([gate.Finding("ai_moves_meet", gate.NOTE,
                                                                   (2, D(2026, 9, 27)))]))
        with mock.patch.object(transplant, "loop_slave", wraps=transplant.loop_slave) as probe:
            self.assertEqual(steps.slave_step(master, slave, A, B, None, base), note)
        self.assertTrue(probe.call_args.kwargs["allow_deadline_jump"])
        self.assertFalse(probe.call_args.kwargs["keep_b_players"])
        self.assertEqual(steps.master_step(master, slave, A, B, base), note)

    def test_correction_ii_overwritten_is_master_played_b(self):
        master, slave = lone_cup_pair()
        loop.play(slave, B_MATCH, 2, 1, entry=0x33)
        loop.play(master, B_MATCH, 0, 0, entry=0x44)          # another result in the master
        step = steps.master_step(bytes(master), bytes(slave), A, B)
        self.assertEqual(codes(step), [("master_played_b", gate.STOP, (B_MATCH,))])
        self.assertIsNone(step.block)



class RealF3Test(unittest.TestCase):
    """F-3 on real pairs, spike dumps read in place (design sec 8 "Real data"; brief Part 7).
    Pair J: AS Roma (master), Cagliari Calcio (slave); the clash #620 of 01/02/2027."""

    def move(self, master, slave, base=None):
        from dualml.sync import giro
        return giro.next_move(master, slave, RA, RB, None, base=base)

    def base19(self):
        import zlib
        from tests.test_sync_turns import real_spike_dir
        spike = real_spike_dir()
        bases = sorted((spike / "stage19" / "app_J" / "sync").glob("base-*.bin.z")) if spike else []
        if len(bases) != 1:
            raise unittest.SkipTest("stage-19 base not available")
        return zlib.decompress(bases[0].read_bytes())

    # -- stage 19 (D2; the walk of copy 12, case (i), the clash)
    def test_r1_copy_12_the_master_ahead_with_three_moves_walks(self):
        master, slave = spike_dumps("dumps19", "J_m_0131_jump", "s3_2027-01-28")
        base = self.base19()
        m = self.move(master, slave, base)
        self.assertEqual((m.world, m.reason, m.blocked), ("slave", "ai_moves_meet", ""))
        self.assertEqual(m.data[:2], (3, D(2027, 1, 31)))
        note = steps.Step("none", None, gate.verdict([gate.Finding("ai_moves_meet", gate.NOTE,
                                                                   (3, D(2027, 1, 31)))]))
        self.assertEqual(steps.slave_step(master, slave, RA, RB, None, base), note)
        self.assertEqual(steps.master_step(master, slave, RA, RB, base), note)

    def test_r2_case_i_the_master_on_the_clash_day(self):
        master, slave = spike_dumps("dumps19", "0106_20270201_s", "s4_2027-01-31")
        m = self.move(master, slave)
        self.assertEqual((m.world, m.reason, m.data),
                         ("slave", "boundary", (D(2027, 1, 31), D(2027, 2, 1))))
        self.assertEqual(steps.slave_step(master, slave, RA, RB, None), steps.Step("none", None, gate.verdict(
            [gate.Finding("slave_lives_day", gate.NOTE, (D(2027, 1, 31),))])))

    def test_r3_the_slave_on_its_clash_day_after_the_clash(self):
        master, slave = spike_dumps("dumps19", "m5_2027-02-04", "s6_2027-02-01")
        base = self.base19()
        m = self.move(master, slave, base)
        self.assertEqual((m.world, m.reason, m.may_advance, m.data),
                         ("slave", "clash_jump", False, (D(2027, 2, 1), D(2027, 2, 4))))
        self.assertEqual(m.ahead, ())

    # -- stage 21 (brief Part 7.3)
    def test_r8_r9_r10_r11_the_lone_day_before_the_clash(self):
        lone = ("slave", "boundary", (D(2027, 1, 31), D(2027, 2, 1)))
        for m_name, s_name in (("m6_2027-01-31", "s4_2027-01-28"), ("m8_2027-02-01", "s4_2027-01-28"),
                               ("m12_2027-01-31", "s5_2027-01-31"), ("m13_2027-02-01", "s6_2027-01-31")):
            with self.subTest(master=m_name, slave=s_name):
                master, slave = stage21(m_name, s_name)
                m = self.move(master, slave)
                self.assertEqual((m.world, m.reason, m.data), lone)

    def test_r8_the_slave_step_is_the_jump_to_31_01(self):
        master, slave = stage21("m6_2027-01-31", "s4_2027-01-28")
        step = steps.slave_step(master, slave, RA, RB, overlay.club_digest(slave, RB))
        self.assertIn(("jump", gate.ASK, (3, D(2027, 1, 28), D(2027, 1, 31))), codes(step))

    def test_r9_r11_the_slave_step_is_the_note(self):
        for m_name, s_name in (("m8_2027-02-01", "s4_2027-01-28"), ("m13_2027-02-01", "s6_2027-01-31")):
            with self.subTest(master=m_name):
                master, slave = stage21(m_name, s_name)
                self.assertEqual(steps.slave_step(master, slave, RA, RB, None),
                                 steps.Step("none", None, gate.verdict(
                                     [gate.Finding("slave_lives_day", gate.NOTE, (D(2027, 1, 31),))])))

    def test_r11_s11_deadline_jump_never_sync_error(self):
        from dualml.sync import giro
        master, slave = stage21("m13_2027-02-01", "s6_2027-01-31")
        align = giro.Move("slave", "align_before_clash", False, D(2027, 2, 1), D(2027, 2, 4))
        with mock.patch.object(giro, "next_move", return_value=align):
            step = steps.slave_step(master, slave, RA, RB, None)
        self.assertEqual(codes(step), [("deadline_jump", gate.STOP, (D(2027, 1, 31), D(2027, 2, 1)))])

    def test_r12_after_the_clash_the_jump(self):
        master, slave = stage21("m14_2027-02-04", "J_s_0201_jump_pre")
        m = self.move(master, slave)
        self.assertEqual((m.world, m.reason, m.may_advance, m.blocked, m.data),
                         ("slave", "clash_jump", False, "", (D(2027, 2, 1), D(2027, 2, 4))))

    def test_copies_16_and_18_through_their_dumps(self):
        import hashlib
        p13, s5 = stage21("p13_2027-01-31", "s5_2027-01-31")
        p10, s4 = stage21("p10_2027-01-28", "s4_2027-01-28")
        self.assertTrue(hashlib.sha256(p13).hexdigest().startswith("d1218bff"))
        self.assertTrue(hashlib.sha256(p10).hexdigest().startswith("3f78aa7a"))
        m = self.move(p13, s5)                                 # copy 18
        self.assertEqual((m.world, m.reason, m.data), ("slave", "boundary", (D(2027, 1, 31), D(2027, 2, 1))))
        # copy 16: the brief's «master `clash`, may advance» was variant 1's answer; with variant 2
        # (R137 (1): in January the master never passes the slave's date) G1's window term sends
        # the slave first, the clash's date in the data (T21)
        m = self.move(p10, s4)
        self.assertEqual((m.world, m.reason, m.may_advance, m.data),
                         ("slave", "window_slave_first", True, (D(2027, 1, 28), D(2027, 2, 1))))

    def test_r14_no_early_warning_on_the_real_calendars(self):
        from dualml import blockmap
        from dualml.sync import aimoves, giro
        master, slave = stage21("m12_2027-01-31", "s5_2027-01-31")
        self.assertEqual(giro.ahead(master, slave, RA, RB), ())
        # P4 (fail-safe) checked: Cagliari's only running loan ends on 30/06/2027
        self.assertEqual([end for _, end in aimoves.loan_days(slave, RA, RB)], [D(2027, 6, 30)])
        m, sl = spike_dumps("dumps20", "b_M_0131", "b_S_0131")
        self.assertEqual(giro.ahead(m, sl, blockmap.user_club_token(m), blockmap.user_club_token(sl)), ())


if __name__ == "__main__":
    unittest.main()
