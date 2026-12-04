"""The master AI's moves on club B: classification and undo (aimoves), and the steps
that run them."""
import datetime
import struct
import unittest
from unittest import mock

from dualml import blockmap
from dualml.sync import SyncError, aimoves, clubs, gate, layout, overlay, returnb, squads, steps
from tests import golden, syncfake
from tests import test_sync_loop as loop
from tests import test_sync_steps as stp

D = datetime.date
A, B, C = stp.A, stp.B, stp.C
SAME = D(2026, 8, 25)
WAGE_REL = 0x12C                         # a move field (sec 2.1): the AI's new wage
LOAN_REL = 0x11A                         # a move field: the loan / list byte


def codes(found):
    return [(f.code, f.kind, f.data) for f in found]


def sheet(block, token, values):
    """Team sheet of `token`: its index field and its squad-index list."""
    entry = layout.sheet_off(token)
    struct.pack_into("<I", block, entry + layout.SHEET_INDEX, token & layout.CLUB_INDEX_MASK)
    lst = bytes(values) + bytes([layout.LIST_EMPTY]) * (layout.SQUAD_MAX - len(values))
    block[entry + layout.SHEET_LIST_REL:entry + layout.SHEET_LIST_REL + layout.SQUAD_MAX] = lst


def sheet_list(block, token):
    off = layout.sheet_off(token) + layout.SHEET_LIST_REL
    return list(block[off:off + layout.SQUAD_MAX])


def ai_world(master_date=SAME, slave_date=SAME):
    """(master, slave, base): B holds 77 (slot 5) and 78 (slot 6), C holds 88 (slot 8)
    in the slave and in the base; the master's AI bought 88 from C and sold 78 to C."""
    master, slave = stp.dated(master_date, slave_date)
    for block in (master, slave):
        syncfake.put_player(block, 5, 77, B)
        syncfake.put_player(block, 6, 78, B)
        syncfake.put_player(block, 8, 88, C)
        syncfake.put_squad(block, B, [(5, 77), (6, 78)])
        syncfake.put_squad(block, C, [(8, 88)])
        sheet(block, B, [0, 1])
        sheet(block, C, [0])
    base = bytes(slave)
    syncfake.put_player(master, 8, 88, B)
    syncfake.put_player(master, 6, 78, C)
    master[layout.player_off(8) + WAGE_REL] = 9
    master[layout.player_off(6) + LOAN_REL] = 1
    syncfake.put_squad(master, B, [(5, 77), (8, 88)])
    syncfake.put_squad(master, C, [(6, 78)])
    return master, slave, base


def without_ai(master):
    """`master` with the AI's two moves of `ai_world` taken back (squads as in the base)."""
    syncfake.put_player(master, 8, 88, C)
    syncfake.put_player(master, 6, 78, B)
    syncfake.put_squad(master, B, [(5, 77), (6, 78)])
    syncfake.put_squad(master, C, [(8, 88)])


ARRIVAL_88 = aimoves.AiMove(8, 88, "arrival", B, C)
DEPARTURE_78 = aimoves.AiMove(6, 78, "departure", C, B)


def move_fields(block, slot):
    p = layout.player_off(slot)
    return [bytes(block[p + lo:p + hi]) for lo, hi in layout.MOVE_FIELDS]


class ClassifyTest(unittest.TestCase):
    def test_ai_arrival_and_departure_are_moves(self):
        master, slave, base = ai_world()
        m0, s0, b0 = bytes(master), bytes(slave), base
        self.assertEqual(aimoves.classify(m0, s0, b0, A, B), ((ARRIVAL_88, DEPARTURE_78), ()))
        self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def test_same_squads_give_nothing(self):
        master, slave, base = ai_world()
        self.assertEqual(aimoves.classify(bytes(slave), bytes(slave), base, A, B), ((), ()))

    # -- Review Focus 1: moves that are not the master AI's --------------------------------
    def test_deal_made_in_the_game_menus_is_a_stop(self):
        master, slave, base = ai_world()
        without_ai(master)                                    # only the deal below
        # player 90 at A in the master (sold by B to A in the menus), at B in the slave
        syncfake.put_player(master, 9, 90, A)
        syncfake.put_player(slave, 9, 90, B)
        syncfake.put_squad(slave, B, [(5, 77), (6, 78), (9, 90)])
        moves, stops = aimoves.classify(bytes(master), bytes(slave), base, A, B)
        self.assertEqual((moves, codes(stops)), ((), [("user_clubs_deal", gate.STOP, (90, A, B))]))
        # and the other way: at B in the master, at A in the slave
        syncfake.put_player(master, 9, 90, B)
        syncfake.put_squad(master, B, [(5, 77), (6, 78), (9, 90)])
        syncfake.put_player(slave, 9, 90, A)
        syncfake.put_squad(slave, B, [(5, 77), (6, 78)])
        moves, stops = aimoves.classify(bytes(master), bytes(slave), base, A, B)
        self.assertEqual((moves, codes(stops)), ((), [("user_clubs_deal", gate.STOP, (90, B, A))]))
        step = steps.master_step(bytes(master), bytes(slave), A, B, base)
        self.assertEqual((step.recipe, step.block, step.verdict.kind), ("none", None, gate.STOP))

    def test_slave_departure_is_a_stop(self):
        master, slave, base = ai_world()
        without_ai(master)                                    # no AI move in the master
        syncfake.put_player(slave, 6, 78, C)                  # the slave's user sold 78 to C
        syncfake.put_squad(slave, B, [(5, 77)])
        moves, stops = aimoves.classify(bytes(master), bytes(slave), base, A, B)
        self.assertEqual((moves, codes(stops)), ((), [("slave_departure", gate.STOP, (78, C))]))
        with mock.patch.object(aimoves, "undo") as undo:
            step = steps.master_step(bytes(master), bytes(slave), A, B, base)
        undo.assert_not_called()
        self.assertEqual((step.block, codes(step.verdict.findings)),
                         (None, [("slave_departure", gate.STOP, (78, C))]))

    def test_slave_arrival_is_a_stop(self):
        master, slave, base = ai_world()
        without_ai(master)
        syncfake.put_player(slave, 8, 88, B)                  # the slave's user bought 88 from C
        syncfake.put_squad(slave, B, [(5, 77), (6, 78), (8, 88)])
        moves, stops = aimoves.classify(bytes(master), bytes(slave), base, A, B)
        self.assertEqual((moves, codes(stops)), ((), [("slave_arrival", gate.STOP, (88, C))]))
        step = steps.master_step(bytes(master), bytes(slave), A, B, base)
        self.assertEqual((step.block, codes(step.verdict.findings)),
                         (None, [("slave_arrival", gate.STOP, (88, C))]))

    def test_moves_without_base_stop(self):
        master, slave, base = ai_world()
        moves, stops = aimoves.classify(bytes(master), bytes(slave), None, A, B)
        self.assertEqual((moves, codes(stops)), ((), [("ai_move_no_base", gate.STOP, (2,))]))
        with mock.patch.object(returnb, "return_b") as recipe:
            step = steps.master_step(bytes(master), bytes(slave), A, B)
        recipe.assert_not_called()
        self.assertEqual((step.recipe, step.block, step.b_digest), ("none", None, None))
        self.assertEqual(codes(step.verdict.findings), [("ai_move_no_base", gate.STOP, (2,))])
        step = steps.slave_step(bytes(master), bytes(slave), A, B, None)
        self.assertEqual((step.block, codes(step.verdict.findings)),
                         (None, [("ai_move_no_base", gate.STOP, (2,))]))

    def test_explained_player_is_no_move(self):
        master, slave, base = ai_world()
        self.assertEqual(aimoves.classify(bytes(master), bytes(slave), base, A, B,
                                          explained=frozenset({88})), ((DEPARTURE_78,), ()))
        self.assertEqual(aimoves.classify(bytes(master), bytes(slave), None, A, B,
                                          explained=frozenset({88, 78})), ((), ()))

    def test_a_slot_holding_another_player_raises(self):
        master, slave, base = ai_world()
        base = bytearray(base)
        syncfake.put_player(base, 8, 99, C)
        with self.assertRaisesRegex(SyncError, "slot 8 holds player 99 in the base"):
            aimoves.classify(bytes(master), bytes(slave), bytes(base), A, B)


class UndoTest(unittest.TestCase):
    def test_undo_puts_both_moves_back(self):
        master, slave, base = ai_world()
        m0, s0 = bytes(master), bytes(slave)
        out, partial = aimoves.undo(m0, s0, base, A, B, (ARRIVAL_88, DEPARTURE_78))
        self.assertIsInstance(out, bytearray)
        self.assertFalse(partial)
        self.assertEqual(clubs.squad(out, B), [(5, 77), (6, 78)])     # B's squad parts from the slave
        self.assertEqual(clubs.squad(out, C), [(8, 88)])
        self.assertEqual(move_fields(out, 8), move_fields(base, 8))   # arrival: from the base
        self.assertEqual(move_fields(out, 6), move_fields(s0, 6))     # departure: from the slave
        self.assertEqual((clubs.player_club(out, 8), clubs.player_club(out, 6)), (C, B))
        self.assertEqual((sheet_list(out, B)[:3], sheet_list(out, C)[:2]), ([0, 1, 0xFF], [0, 0xFF]))
        shirt = struct.unpack_from("<H", out, layout.club_off(C) + layout.SHIRTS_REL)[0]
        self.assertEqual(shirt, 1)                                     # lowest free
        self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def test_undo_needs_the_same_date(self):
        master, slave, base = ai_world(D(2026, 8, 20), SAME)
        with self.assertRaisesRegex(SyncError, "same date"):
            aimoves.undo(bytes(master), bytes(slave), base, A, B, (ARRIVAL_88,))

    def test_arrival_from_a_free_agent_is_not_appended(self):
        master, slave, base = ai_world()
        base = bytearray(base)
        syncfake.put_player(base, 8, 88, layout.NO_TOKEN)     # a free agent before the AI signed him
        syncfake.put_player(slave, 8, 88, layout.NO_TOKEN)
        syncfake.put_squad(slave, C, [])
        syncfake.put_player(master, 6, 78, B)                 # only the signing
        syncfake.put_squad(master, B, [(5, 77), (6, 78), (8, 88)])
        syncfake.put_squad(master, C, [])
        sheet(master, B, [0, 1, 2])
        sheet(master, C, [])
        moves, stops = aimoves.classify(bytes(master), bytes(slave), bytes(base), A, B)
        free = aimoves.AiMove(8, 88, "arrival", B, layout.NO_TOKEN)
        self.assertEqual((moves, stops), ((free,), ()))
        out, partial = aimoves.undo(bytes(master), bytes(slave), bytes(base), A, B, moves)
        self.assertEqual(clubs.player_club(out, 8), layout.NO_TOKEN)
        self.assertEqual(clubs.squad(out, C), [])             # appended nowhere
        self.assertEqual(clubs.squad(out, B), [(5, 77), (6, 78)])
        self.assertEqual(sheet_list(out, B)[:3], [0, 1, 0xFF])   # 88's index left B's sheet
        self.assertFalse(partial)

    def test_remap_false_on_another_club_raises(self):
        master, slave, base = ai_world()
        real = squads.remap
        c_sheet = squads.sheet_list_off(bytes(master), C)

        def remap(out, list_off, old, new):
            done = real(out, list_off, old, new)
            return False if list_off == c_sheet else done     # club C's newcomers not placed
        with mock.patch.object(squads, "remap", side_effect=remap):
            with self.assertRaisesRegex(SyncError, "team sheet of club 0x%X" % C):
                aimoves.undo(bytes(master), bytes(slave), base, A, B, (ARRIVAL_88, DEPARTURE_78))
            step = steps.master_step(bytes(master), bytes(slave), A, B, base)
        self.assertEqual((step.block, step.verdict.kind), (None, gate.STOP))
        self.assertEqual(step.verdict.findings[0].code, "sync_error")

    def test_remap_false_on_b_is_the_partial_sheet(self):
        # ruling R8: B's squad parts come in the slave's order; 78 back in the middle
        master, slave, base = ai_world()
        for block in (slave,):
            syncfake.put_player(block, 7, 79, B)
            syncfake.put_squad(block, B, [(5, 77), (6, 78), (7, 79)])
        base = bytearray(slave)
        syncfake.put_player(master, 7, 79, B)
        syncfake.put_squad(master, B, [(5, 77), (7, 79), (8, 88)])
        sheet(master, B, [2, 1, 0])
        moves, stops = aimoves.classify(bytes(master), bytes(slave), bytes(base), A, B)
        self.assertEqual((moves, stops), ((ARRIVAL_88, DEPARTURE_78), ()))
        out, partial = aimoves.undo(bytes(master), bytes(slave), bytes(base), A, B, moves)
        self.assertTrue(partial)
        # leaver 88 (index 2) removed, kept indices in the old order, 78 not placed
        self.assertEqual(sheet_list(out, B)[:3], [1, 0, 0xFF])
        step = steps.master_step(bytes(master), bytes(slave), A, B, bytes(base))
        self.assertIn(("ai_sheet_partial", gate.NOTE, (B,)), codes(step.verdict.findings))

    def test_a_move_of_club_a_raises(self):
        master, slave, base = ai_world()
        with self.assertRaisesRegex(SyncError, "club A"):
            aimoves.undo(bytes(master), bytes(slave), base, A, B,
                         (aimoves.AiMove(8, 88, "arrival", B, A),))


class StepTest(unittest.TestCase):
    def test_master_step_undoes_the_moves_at_the_same_date(self):
        master, slave, base = ai_world()
        m0, s0 = bytes(master), bytes(slave)
        step = steps.master_step(m0, s0, A, B, base)
        undone, _ = aimoves.undo(m0, s0, base, A, B, (ARRIVAL_88, DEPARTURE_78))
        r = returnb.return_b(bytes(undone), s0, A, B)
        self.assertEqual((step.recipe, step.verdict.kind), ("return_b", gate.GO))
        self.assertEqual(step.block, bytes(r.block))
        self.assertEqual(codes(step.verdict.findings),
                         [("ai_undone", gate.NOTE, (88, "arrival", B, C)),
                          ("ai_undone", gate.NOTE, (78, "departure", C, B)),
                          ("players_returned", gate.NOTE, ())])
        self.assertEqual(step.b_digest, overlay.club_digest(s0, B))
        self.assertEqual(overlay.club_digest(step.block, B), step.b_digest)

    def test_master_step_checks_the_cup_hole_on_the_undone_block(self):
        master, slave, base = ai_world()
        hole = gate.Finding("cup_hole", gate.STOP, ((5497,), SAME, "master"))
        with mock.patch.object(steps, "_cup_hole", return_value=[hole]) as check:
            step = steps.master_step(bytes(master), bytes(slave), A, B, base)
        self.assertEqual(check.call_args.args[1:], ("master", B))
        undone, _ = aimoves.undo(bytes(master), bytes(slave), base, A, B, (ARRIVAL_88, DEPARTURE_78))
        self.assertEqual(bytes(check.call_args.args[0]),
                         bytes(returnb.return_b(bytes(undone), bytes(slave), A, B).block))
        self.assertEqual((step.block, step.verdict.kind), (None, gate.STOP))

    def test_moves_after_a_jump_stop(self):
        master, slave, base = ai_world(D(2026, 8, 27), SAME)
        with mock.patch.object(returnb, "place_cup_winners") as recipe:
            step = steps.master_step(bytes(master), bytes(slave), A, B, base)
        recipe.assert_not_called()
        self.assertEqual((step.recipe, step.block), ("none", None))
        self.assertEqual(codes(step.verdict.findings), [("ai_move_jump", gate.STOP, (2,))])
        step = steps.slave_step(bytes(master), bytes(slave), A, B, None, base)
        self.assertEqual((step.block, codes(step.verdict.findings)),
                         (None, [("ai_move_jump", gate.STOP, (2,))]))

    def test_moves_wait_while_the_master_is_behind(self):
        master, slave, base = ai_world(D(2026, 8, 1), SAME)
        loop.play(slave, stp.B_MATCH, 2, 1, entry=0x33)       # a result to return meanwhile
        m0, s0 = bytes(master), bytes(slave)
        step = steps.master_step(m0, s0, A, B, base)
        self.assertEqual((step.recipe, step.verdict.kind, step.b_digest), ("return_b", gate.GO, None))
        self.assertEqual(step.block, bytes(returnb.return_b(m0, s0, A, B).block))
        self.assertEqual(codes(step.verdict.findings)[0], ("ai_moves_waiting", gate.NOTE, (2, SAME)))

    def test_slave_step_at_the_same_date_waits_for_the_masters_undo(self):
        master, slave, base = ai_world()
        step = steps.slave_step(bytes(master), bytes(slave), A, B,
                                overlay.club_digest(bytes(slave), B), base)
        self.assertEqual((step.recipe, step.block), ("loop_slave", None))
        self.assertEqual(codes(step.verdict.findings), [("ai_moves_to_undo", gate.STOP, (2,))])


END_DAY, NEW_YEAR = D(2026, 12, 31), D(2027, 1, 1)


def put_loan(block, slot, end):
    """+0x11A 1 and +0x13C `end` (a loan running), or 0 and FF FF 00 00 (`end` None)."""
    p = layout.player_off(slot)
    block[p + layout.PLAYER_LOAN_FLAG] = 0 if end is None else 1
    if end is None:
        block[p + layout.PLAYER_LOAN_END:p + layout.PLAYER_LOAN_END + 4] = layout.LOAN_END_NONE
    else:
        struct.pack_into("<HBB", block, p + layout.PLAYER_LOAN_END, end.year, end.month, end.day)


def loan_world(master_date, slave_date, end=END_DAY, kind="deal"):
    """(master, slave): B holds 77 (slot 5) in both; a loan of player 90 (slot 9) ending
    `end` - "deal": B's 90 loaned to A, "ai": B's 90 loaned to C. The world at the
    earlier date has him at the borrower on that loan (+0x130 B, the owner); the later one
    back at B, no loan."""
    master, slave = stp.dated(master_date, slave_date)
    borrower = A if kind == "deal" else C
    for block, date in ((master, master_date), (slave, slave_date)):
        syncfake.put_player(block, 5, 77, B)
        earlier = date == min(master_date, slave_date)
        syncfake.put_player(block, 9, 90, borrower if earlier else B)
        struct.pack_into("<I", block, layout.player_off(9) + layout.PLAYER_PREV_CLUB, B)
        put_loan(block, 9, end if earlier else None)
        syncfake.put_squad(block, B, [(5, 77)] if earlier else [(5, 77), (9, 90)])
        syncfake.put_squad(block, borrower, [(9, 90)] if earlier else [])
    return master, slave


class LoanEndsTest(unittest.TestCase):
    """Ruling R40 (R14): a loan ending between the two dates."""

    def test_slave_later_leaves_the_player_out_with_a_note(self):
        for kind in ("deal", "ai"):
            with self.subTest(kind):
                master, slave = loan_world(END_DAY, NEW_YEAR, kind=kind)
                m0, s0 = bytes(master), bytes(slave)
                left, notes, stops = aimoves.loan_ends(m0, s0, A, B)
                self.assertEqual((left, codes(notes), stops),
                                 (frozenset({90}), [("loan_end_waits", gate.NOTE, (90, END_DAY))], ()))
                # without R40 the player is a difference of B's squads
                found = codes(aimoves.classify(m0, s0, None, A, B)[1])
                self.assertEqual(found, [("user_clubs_deal", gate.STOP, (90, A, B))] if kind == "deal"
                                 else [("ai_move_no_base", gate.STOP, (1,))])
                self.assertEqual(aimoves.classify(m0, s0, None, A, B, explained=left), ((), ()))
                step = steps.master_step(m0, s0, A, B)
                self.assertNotEqual(step.verdict.kind, gate.STOP)
                self.assertIn(("loan_end_waits", gate.NOTE, (90, END_DAY)), codes(step.verdict.findings))
                self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def test_master_later_stops(self):
        for kind in ("deal", "ai"):
            with self.subTest(kind):
                master, slave = loan_world(NEW_YEAR, END_DAY, kind=kind)
                m0, s0 = bytes(master), bytes(slave)
                self.assertEqual(aimoves.loan_ends(m0, s0, A, B),
                                 (frozenset(), (), (gate.Finding("loan_end_jump", gate.STOP, (90, END_DAY)),)))
                # R77: the master's step mirrors it: nothing written, the note that the slave
                # lives 31/12 first (before: `loan_end_jump`)
                step = steps.master_step(m0, s0, A, B)
                self.assertEqual((step.recipe, step.block, step.verdict.kind, codes(step.verdict.findings)),
                                 ("none", None, gate.GO, [("slave_day_first", gate.NOTE, (END_DAY,))]))
                # R76 (A-I-3): the loan ends on 31/12, the lived day F the slave lives alone
                # (turn rule, dry probe): the slave's step gives the note, no longer the stop
                step = steps.slave_step(m0, s0, A, B, overlay.club_digest(s0, B))
                self.assertEqual((step.block, step.verdict.kind, codes(step.verdict.findings)),
                                 (None, gate.GO, [("slave_lives_day", gate.NOTE, (END_DAY,))]))

    def test_no_effect_outside_the_two_dates(self):
        # a loan ending on the later date itself, or before the earlier date; the same date
        for master_date, slave_date, end in ((D(2026, 12, 30), END_DAY, END_DAY),
                                             (END_DAY, D(2026, 12, 30), END_DAY),
                                             (END_DAY, NEW_YEAR, D(2026, 12, 30)),
                                             (NEW_YEAR, END_DAY, D(2026, 12, 30)),
                                             (END_DAY, END_DAY, END_DAY)):
            with self.subTest(master=master_date, slave=slave_date, end=end):
                master, slave = loan_world(master_date, slave_date, end)
                self.assertEqual(aimoves.loan_ends(bytes(master), bytes(slave), A, B), (frozenset(), (), ()))

    def test_only_players_classify_examines(self):
        # a loan ending in between on a player in both B squads, or with +0x11A 0, is no case
        master, slave = loan_world(END_DAY, NEW_YEAR)
        syncfake.put_squad(master, B, [(5, 77), (9, 90)])
        self.assertEqual(aimoves.loan_ends(bytes(master), bytes(slave), A, B), (frozenset(), (), ()))
        master, slave = loan_world(END_DAY, NEW_YEAR)
        master[layout.player_off(9) + layout.PLAYER_LOAN_FLAG] = 0
        self.assertEqual(aimoves.loan_ends(bytes(master), bytes(slave), A, B), (frozenset(), (), ()))

    def later_not_ended(self, master_date, slave_date, how, kind="deal"):
        """`loan_world` whose later world does not show the loan ended: `how` "flag" - back
        at B with +0x11A still 1; "owner" - the earlier record's owner (+0x130) is C, not B,
        the club he is at in the later world."""
        master, slave = loan_world(master_date, slave_date, kind=kind)
        earlier, later = (master, slave) if master_date < slave_date else (slave, master)
        p = layout.player_off(9)
        if how == "flag":
            later[p + layout.PLAYER_LOAN_FLAG] = 1
        else:
            struct.pack_into("<I", earlier, p + layout.PLAYER_PREV_CLUB, C)
        return bytes(master), bytes(slave)

    def test_later_world_not_showing_the_end_is_as_before_r40(self):
        # R66 (5): R40 only when the later world shows the loan ended (the owner club
        # back, +0x11A 0); otherwise the step behaves as before R40 (here `classify`'s stop)
        for dates in ((END_DAY, NEW_YEAR), (NEW_YEAR, END_DAY)):
            for kind in ("deal", "ai"):
                for how in ("flag", "owner"):
                    with self.subTest(master=dates[0], kind=kind, how=how):
                        m0, s0 = self.later_not_ended(*dates, how, kind)
                        self.assertEqual(aimoves.loan_ends(m0, s0, A, B), (frozenset(), (), ()))
                        before = codes(aimoves.classify(m0, s0, None, A, B)[1])
                        self.assertEqual(before, [("user_clubs_deal", gate.STOP, (90, A, B) if dates[0] == END_DAY
                                                   else (90, B, A))] if kind == "deal"
                                         else [("ai_move_no_base", gate.STOP, (1,))])
                        step = steps.master_step(m0, s0, A, B)
                        self.assertEqual((step.block, codes(step.verdict.findings)), (None, before))
                        if dates[0] == NEW_YEAR:          # master later: the slave step too
                            step = steps.slave_step(m0, s0, A, B, overlay.club_digest(s0, B))
                            self.assertEqual((step.block, codes(step.verdict.findings)), (None, before))


class RealLoanEndsTest(unittest.TestCase):
    """Ruling R40 on stage 18's Mannini (166143, slot 9827), loan B -> A ending 31/12/2026
    (spike dumps read in place)."""
    MANNINI = 166143
    A_TOKEN, B_TOKEN = 0x001F4023, 0x0422013B

    def dumps(self, *names):
        from tests.test_sync_turns import SPIKE_ENV, real_spike_dir
        import zlib
        spike = real_spike_dir()
        paths = [spike / "dumps18" / (n + ".bin.z") for n in names] if spike else []
        if not paths or not all(p.is_file() for p in paths):
            self.skipTest("spike dumps not found (set %s)" % SPIKE_ENV)
        return [zlib.decompress(p.read_bytes()) for p in paths]

    def test_slave_later_leaves_mannini_out(self):
        master, slave = self.dumps("0206_20261231_s", "0168_20270101_s")
        a, b = self.A_TOKEN, self.B_TOKEN
        self.assertEqual((blockmap.current_date(master), blockmap.current_date(slave)), (END_DAY, NEW_YEAR))
        left, notes, stops = aimoves.loan_ends(master, slave, a, b)
        self.assertEqual((left, codes(notes), stops),
                         (frozenset({self.MANNINI}), [("loan_end_waits", gate.NOTE, (self.MANNINI, END_DAY))], ()))
        before = [f for f in aimoves.classify(master, slave, None, a, b)[1] if f.code == "user_clubs_deal"]
        self.assertEqual([f.data[0] for f in before], [self.MANNINI])
        after = aimoves.classify(master, slave, None, a, b, explained=left)[1]
        self.assertFalse([f for f in after if f.code == "user_clubs_deal" and f.data[0] == self.MANNINI])
        # R66 (5): the later world shows the loan ended (Mannini at his owner, +0x11A 0)
        self.assert_ended(master, slave)
        # the whole master step as Task 13 gave it: return_b, no block, GO with the note
        step = steps.master_step(master, slave, a, b)
        self.assertEqual((step.recipe, step.block, step.verdict.kind), ("return_b", None, gate.GO))
        self.assertIn(("loan_end_waits", gate.NOTE, (self.MANNINI, END_DAY)), codes(step.verdict.findings))

    def assert_ended(self, earlier, later):
        slot = next(s for s, pid in clubs.squad(later, self.B_TOKEN) if pid == self.MANNINI)
        p = layout.player_off(slot)
        owner = struct.unpack_from("<I", earlier, p + layout.PLAYER_PREV_CLUB)[0]
        self.assertEqual((owner, clubs.player_club(later, slot), later[p + layout.PLAYER_LOAN_FLAG]),
                         (self.B_TOKEN, self.B_TOKEN, 0))

    def test_master_later_stops_on_mannini(self):
        master, slave = self.dumps("0208_20270101_s", "0166_20261231_s")
        a, b = self.A_TOKEN, self.B_TOKEN
        self.assertEqual((blockmap.current_date(master), blockmap.current_date(slave)), (NEW_YEAR, END_DAY))
        self.assertEqual(aimoves.loan_ends(master, slave, a, b),
                         (frozenset(), (), (gate.Finding("loan_end_jump", gate.STOP, (self.MANNINI, END_DAY)),)))
        self.assert_ended(slave, master)
        # without a base the slave's step does not confirm the lived day (R76 (A-I-2)): the
        # master's step keeps R40's stop (R77)
        want = [("loan_end_jump", gate.STOP, (self.MANNINI, END_DAY))]
        step = steps.master_step(master, slave, a, b, None)
        self.assertEqual((step.block, codes(step.verdict.findings)), (None, want))

    def test_master_later_the_masters_step_waits_for_the_slaves_day(self):
        # R77, the real stage-18 pair: master 01/01, slave 31/12, Mannini's loan ending on
        # 31/12, the lived day F the turn rule names and the slave's step confirms: the
        # master's step writes nothing and says the slave lives F first (before:
        # `loan_end_jump`, whose «ripristina l'ultima copia» contradicted the turn's advice)
        master, slave = self.dumps("0208_20270101_s", "0166_20261231_s")
        a, b = self.A_TOKEN, self.B_TOKEN
        note = steps.Step("none", None, gate.verdict([gate.Finding("slave_day_first", gate.NOTE, (END_DAY,))]))
        self.assertEqual(steps.master_step(master, slave, a, b, slave), note)
        # the worlds one more day apart (slave 30/12): the turn rule names no lived day for
        # the slave (the master passed B's match), so the stop as before
        earlier = self.dumps("0164_20261230_s")[0]
        step = steps.master_step(master, earlier, a, b, earlier)
        self.assertEqual((step.recipe, step.block, codes(step.verdict.findings)),
                         ("none", None, [("loan_end_jump", gate.STOP, (self.MANNINI, END_DAY))]))

    def test_master_later_the_slave_lives_the_loan_end(self):
        # R76 (A-I-3), the reviewer's real pair (stage 18): the loan ends on 31/12, the lived
        # day F the turn rule names for the slave (boundary, may advance) and its dry probe
        # confirms: the slave's step gives the note `slave_lives_day` (before: `loan_end_jump`,
        # whose way out discarded the master's day); the master's step keeps R40's stop
        from dualml.sync import giro
        master, slave = self.dumps("0208_20270101_s", "0166_20261231_s")
        a, b = self.A_TOKEN, self.B_TOKEN
        digest = overlay.club_digest(slave, b)
        move = giro.next_move(master, slave, a, b, digest)
        self.assertEqual((move.world, move.reason, move.may_advance, move.data),
                         ("slave", "boundary", True, (END_DAY,)))
        note = steps.Step("none", None, gate.verdict([gate.Finding("slave_lives_day", gate.NOTE, (END_DAY,))]))
        for d in (digest, None):
            with self.subTest(digest=d is not None):
                self.assertEqual(steps.slave_step(master, slave, a, b, d, slave), note)
        # without a base the pair's two other loans between the clubs (160615 at B, 112461 at
        # A, both to 30/06/2027) cannot be judged on the jump (R76 (A-I-2), fail closed): the
        # held loan stop comes back with that stop
        step = steps.slave_step(master, slave, a, b, digest, None)
        self.assertEqual((step.recipe, step.block, codes(step.verdict.findings)),
                         ("loop_slave", None, [("loan_end_jump", gate.STOP, (self.MANNINI, END_DAY)),
                                               ("ai_move_no_base", gate.STOP, (2, "loans"))]))


def ndiff(x: bytes, y: bytes) -> list[int]:
    """Offsets where `x` and `y` differ (64 KiB chunks compared first)."""
    out = []
    for off in range(0, len(x), 1 << 16):
        if x[off:off + (1 << 16)] != y[off:off + (1 << 16)]:
            out += [i for i in range(off, min(off + (1 << 16), len(x))) if x[i] != y[i]]
    return out


class GoldenUndoTest(unittest.TestCase):
    """The undo run on the game (stage 13 sec 5, stage 14 sec 3), byte for byte."""

    WANT = {
        "undo_ai_jan_s13": (95, True, (
            aimoves.AiMove(22191, 133191, "arrival", 0x00500016, 0x002E8015),     # Ciocci, Bologna
            aimoves.AiMove(1303, 178103, "arrival", 0x00500016, 0x002F8026),      # Vinciati, Udinese
            aimoves.AiMove(757, 178091, "departure", 0x04244147, 0x00500016))),   # Trepy, Pisa
        "undo_ai_jan_s14": (71, False, (
            aimoves.AiMove(1303, 178103, "arrival", 0x00500016, 0x002F8026),      # Vinciati
            aimoves.AiMove(817, 182259, "arrival", 0x00500016, 0x001F0018))),     # Bonanno, Fiorentina
    }

    def test_manifest_holds_the_two_cases(self):
        self.assertEqual([c["id"] for c in golden.cases("undo")], list(self.WANT))

    def test_undo_gives_the_written_block(self):
        for c in golden.cases("undo"):
            with self.subTest(case=c["id"]):
                live, written, slave, base = (golden.load(c[k]) for k in
                                              ("live_before", "written", "slave", "base"))
                count, partial, want = self.WANT[c["id"]]
                moves, stops = aimoves.classify(live, slave, base, c["a"], c["b"])
                self.assertEqual((moves, stops), (want, ()))
                out, got_partial = aimoves.undo(live, slave, base, c["a"], c["b"], moves)
                self.assertEqual([hex(o) for o in ndiff(bytes(out), written)], [])
                self.assertEqual(len(ndiff(live, written)), count)
                self.assertEqual(got_partial, partial)

    def test_master_step_is_the_undo_then_the_product_unit(self):
        # stage-13 order: the undo, then the club-B return unit, nothing else
        c = golden.case("undo_ai_jan_s13")
        live, written, slave, base = (golden.load(c[k]) for k in ("live_before", "written", "slave", "base"))
        a, b = c["a"], c["b"]
        step = steps.master_step(live, slave, a, b, base)
        want = bytearray(written)
        overlay.keep_club_players(want, slave, written, b)
        self.assertEqual([hex(o) for o in ndiff(step.block, bytes(want))], [])
        found = codes(step.verdict.findings)
        self.assertEqual([f for f in found if f[0] == "ai_undone"],
                         [("ai_undone", gate.NOTE, (m.player, m.kind, m.club_now, m.club_back))
                          for m in self.WANT[c["id"]][2]])
        self.assertEqual(found.count(("ai_sheet_partial", gate.NOTE, (b,))), 1)
        self.assertEqual(step.verdict.kind, gate.GO)
        self.assertEqual(step.b_digest, overlay.club_digest(slave, b))
        self.assertEqual(blockmap.current_date(step.block), blockmap.current_date(slave))


if __name__ == "__main__":
    unittest.main()
