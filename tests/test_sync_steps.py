"""The sync step a loaded world needs: recipe, block to write and verdict (steps)."""
import datetime
import struct
import unittest
from unittest import mock

from dualml.sync import clubs, gate, layout, overlay, returnb, steps, transplant, verify
from tests import golden, syncfake
from tests import test_sync_birth as diff
from tests import test_sync_cups as cupsdata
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

    def test_master_step_stops_on_a_moved_player_without_a_block(self):
        master, slave = ret.bought_from_c()                   # the slave bought player 88 from C
        base = bytearray(slave)
        syncfake.put_squad(base, B, [(5, 77)])                # the slave received B without him
        for given, want in ((bytes(base), ("slave_arrival", gate.STOP, (88, C))),
                            (None, ("ai_move_no_base", gate.STOP, (1,)))):
            with self.subTest(base=given is not None):
                with mock.patch.object(returnb, "return_b") as recipe:
                    step = steps.master_step(bytes(master), bytes(slave), A, B, given)
                recipe.assert_not_called()
                self.assertEqual((step.recipe, step.block, step.verdict.kind, step.b_digest),
                                 ("none", None, gate.STOP, None))
                self.assertEqual(codes(step), [want])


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
        master, slave = dated(D(2026, 9, 3), D(2026, 8, 31))   # a jump out of deadline day
        step = steps.slave_step(bytes(master), bytes(slave), A, B, overlay.club_digest(bytes(slave), B))
        self.assertEqual((step.recipe, step.block, step.verdict.kind), ("loop_slave", None, gate.STOP))
        self.assertEqual([(f.code, f.kind) for f in step.verdict.findings], [("sync_error", gate.STOP)])
        self.assertIn("deadline", step.verdict.findings[0].data[0])

    def test_a_pair_that_is_not_one_is_a_sync_error(self):
        master, slave = dated(D(2026, 8, 25), D(2026, 8, 25))
        for step in (steps.master_step(bytes(slave), bytes(master), A, B),
                     steps.slave_step(bytes(slave), bytes(master), A, B, None)):
            self.assertEqual((step.recipe, step.block, step.verdict.kind), ("none", None, gate.STOP))
            self.assertEqual(step.verdict.findings[0].code, "sync_error")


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


if __name__ == "__main__":
    unittest.main()
