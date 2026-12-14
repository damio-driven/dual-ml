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
    sheet(slave, layout.USER_SHEET, [0, 1])          # the slave's user formation: B's line-up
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
        # the view before R167; the master's step now carries it (R167: test_sync_market)
        master, slave, base = ai_world()
        without_ai(master)                                    # no AI move in the master
        syncfake.put_player(slave, 6, 78, C)                  # the slave's user sold 78 to C
        syncfake.put_squad(slave, B, [(5, 77)])
        syncfake.put_squad(slave, C, [(8, 88), (6, 78)])
        moves, stops = aimoves.classify(bytes(master), bytes(slave), base, A, B)
        self.assertEqual((moves, codes(stops)), ((), [("slave_departure", gate.STOP, (78, C))]))
        with mock.patch.object(aimoves, "undo") as undo:
            step = steps.master_step(bytes(master), bytes(slave), A, B, base, accept_b_market=True)
        undo.assert_not_called()
        self.assertEqual((step.verdict.kind, codes(step.verdict.findings)[0]),
                         (gate.GO, ("market_carried", gate.NOTE, (78, "departure", B, C))))
        self.assertEqual(clubs.squad(step.block, C), [(8, 88), (6, 78)])

    def test_slave_arrival_is_a_stop(self):
        # the view before R167; the master's step now carries it (R167: test_sync_market)
        master, slave, base = ai_world()
        without_ai(master)
        syncfake.put_player(slave, 8, 88, B)                  # the slave's user bought 88 from C
        syncfake.put_squad(slave, B, [(5, 77), (6, 78), (8, 88)])
        syncfake.put_squad(slave, C, [])
        moves, stops = aimoves.classify(bytes(master), bytes(slave), base, A, B)
        self.assertEqual((moves, codes(stops)), ((), [("slave_arrival", gate.STOP, (88, C))]))
        step = steps.master_step(bytes(master), bytes(slave), A, B, base, accept_b_market=True)
        self.assertEqual((step.verdict.kind, codes(step.verdict.findings)[0]),
                         (gate.GO, ("market_carried", gate.NOTE, (88, "arrival", C, B))))
        self.assertEqual(clubs.squad(step.block, C), [])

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

    def test_an_arrival_gets_back_the_bases_raw_squad_word(self):
        # F-8 (stage 21, D13): the entry's first u32 has a high word (seen non-zero for 638
        # entries, meaning unknown): the undo writes the base's word, not the bare slot
        # slot 8 with a made-up high word: the high word is one value per career (0xE6FC
        # in the Roma career of stages 1-19, 0xE656 in stage 20's): no value is assumed
        word = 0x5A5A0008
        master, slave, base = ai_world()
        base = bytearray(base)
        for block in (slave, base):
            syncfake.put_squad(block, C, [(word, 88)])
        syncfake.put_squad(master, B, [(5, 77), (word, 88)])
        out, _ = aimoves.undo(bytes(master), bytes(slave), bytes(base), A, B, (ARRIVAL_88, DEPARTURE_78))
        self.assertEqual(clubs.squad_words(out, C), [(word, 88)])
        self.assertEqual(clubs.squad_words(out, C), clubs.squad_words(bytes(base), C))
        self.assertEqual(clubs.squad(out, C), [(8, 88)])

    def test_the_bases_record_word_over_a_zeroed_entry(self):
        # F-9: the game writes the record's squad word at a move (stage 13, Ciocci to
        # Udinese over Bologna's zeroed entry): so does the undo when the base's entry lost it
        master, slave, base = ai_world()
        base = bytearray(base)
        struct.pack_into("<I", base, layout.player_off(8) + layout.PLAYER_SQUAD_WORD_REL, 0x5A5A0008)  # made up
        for name, entries in (("zeroed entry", [(8, 88)]), ("not listed", [])):
            with self.subTest(name):
                syncfake.put_squad(base, C, entries)
                out, _ = aimoves.undo(bytes(master), bytes(slave), bytes(base), A, B,
                                      (ARRIVAL_88, DEPARTURE_78))
                self.assertEqual(clubs.squad_words(out, C), [(0x5A5A0008, 88)])
        # a record word of another player at that slot is not his
        syncfake.put_player(base, 8, 99, C)
        syncfake.put_squad(base, C, [(8, 88)])
        out, _ = aimoves.undo(bytes(master), bytes(slave), bytes(base), A, B, (ARRIVAL_88, DEPARTURE_78))
        self.assertEqual(clubs.squad_words(out, C), [(8, 88)])

    def test_without_the_bases_entry_the_arrival_gets_the_bare_slot(self):
        # the base's squad of the club does not list him (or lists him at another slot): the
        # bare slot, as before F-8
        for name, entries in (("not listed", []), ("another slot", [(0x5A5A0009, 88)])):
            with self.subTest(name):
                master, slave, base = ai_world()
                base = bytearray(base)
                syncfake.put_squad(base, C, entries)
                out, _ = aimoves.undo(bytes(master), bytes(slave), bytes(base), A, B,
                                      (ARRIVAL_88, DEPARTURE_78))
                self.assertEqual(clubs.squad_words(out, C), [(8, 88)])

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

    def test_after_the_change_the_undo_waits_for_the_switch(self):
        """T14, Task 18 (S-5): `after_change` (the base is the season block): with `SEASON_CHANGE` off
        the moves are the stop `ai_move_after_change` (count), nothing undone, no block; the
        acceptance flag or the switch on undo them as with any base; without `after_change`
        nothing changes."""
        master, slave, base = ai_world()
        m0, s0 = bytes(master), bytes(slave)
        plain = steps.master_step(m0, s0, A, B, base)
        self.assertEqual(plain.recipe, "return_b")
        with mock.patch.object(steps.proven, "SEASON_CHANGE", False):
            off = steps.master_step(m0, s0, A, B, base, after_change=True)
            flag = steps.master_step(m0, s0, A, B, base, after_change=True, accept_season=True)
        self.assertEqual((off.recipe, off.block, codes(off.verdict.findings)),
                         ("none", None, [("ai_move_after_change", gate.STOP, (2,))]))
        self.assertEqual((flag.recipe, flag.block), (plain.recipe, plain.block))
        with mock.patch.object(steps.proven, "SEASON_CHANGE", True):
            on = steps.master_step(m0, s0, A, B, base, after_change=True)
        self.assertEqual((on.recipe, on.block), (plain.recipe, plain.block))

    def test_after_the_change_only_the_same_date_is_stopped(self):
        """The master behind the slave keeps its note `ai_moves_waiting` and `return_b`."""
        master, slave, base = ai_world(D(2026, 8, 1), SAME)
        with mock.patch.object(steps.proven, "SEASON_CHANGE", False):
            step = steps.master_step(bytes(master), bytes(slave), A, B, base, after_change=True)
        self.assertEqual((step.recipe, codes(step.verdict.findings)[0]),
                         ("return_b", ("ai_moves_waiting", gate.NOTE, (2, SAME))))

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
        # F-3 (T5, W1; before: the stop `ai_move_jump` in both steps): the turn rule sends the
        # slave to meet the moves, its dry probe confirms: the note in both steps, nothing written
        master, slave, base = ai_world(D(2026, 8, 27), SAME)
        note = [("ai_moves_meet", gate.NOTE, (2, D(2026, 8, 27)))]
        step = steps.master_step(bytes(master), bytes(slave), A, B, base)
        self.assertEqual((step.recipe, step.block, codes(step.verdict.findings)), ("none", None, note))
        step = steps.slave_step(bytes(master), bytes(slave), A, B, None, base)
        self.assertEqual((step.block, codes(step.verdict.findings)), (None, note))
        # a turn rule that says otherwise: the stop as before, no recipe
        with mock.patch.object(steps, "_walk", return_value=(None, None)),                 mock.patch.object(returnb, "place_cup_winners") as recipe:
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


class LoanDaysTest(unittest.TestCase):
    """F-3 (O1, P4): `aimoves.loan_days`, the running loans touching club B."""

    def block(self, club, owner, mark=1, end=D(2027, 6, 30)):
        block, _ = stp.dated(SAME, SAME)
        syncfake.put_player(block, 9, 90, club)
        struct.pack_into("<I", block, layout.player_off(9) + layout.PLAYER_PREV_CLUB, owner)
        put_loan(block, 9, end)
        block[layout.player_off(9) + layout.PLAYER_LOAN_FLAG] = mark
        return bytes(block)

    def test_loans_into_out_of_and_between(self):
        end = D(2027, 6, 30)
        for label, club, owner in (("into B", B, C), ("out of B", C, B), ("A to B", B, A),
                                   ("B to A", A, B)):
            with self.subTest(label):
                self.assertEqual(aimoves.loan_days(self.block(club, owner), A, B), ((90, end),))
        self.assertEqual(aimoves.loan_days(self.block(A, C), A, B), ())          # not B's
        none, _ = stp.dated(SAME, SAME)
        self.assertEqual(aimoves.loan_days(bytes(none), A, B), ())

    def test_the_mark_is_bit_0(self):
        for mark, counted in ((1, True), (3, True), (5, True), (7, True),
                              (0, False), (2, False), (4, False), (6, False)):
            with self.subTest(mark=mark):
                found = aimoves.loan_days(self.block(C, B, mark), A, B)
                self.assertEqual(bool(found), counted)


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

    def bytes_world(self, master_date, slave_date, earlier_byte, later_byte, kind):
        """`loan_world` with the loan byte +0x11A of player 90 put to `earlier_byte` in the
        earlier world and `later_byte` in the later one."""
        master, slave = loan_world(master_date, slave_date, kind=kind)
        earlier, later = (master, slave) if master_date < slave_date else (slave, master)
        p = layout.player_off(9)
        earlier[p + layout.PLAYER_LOAN_FLAG] = earlier_byte
        later[p + layout.PLAYER_LOAN_FLAG] = later_byte
        return bytes(master), bytes(slave)

    # F-12 (R120 S1): the list bits next to the loan mark: on loan and listed (3, 5, 7) in the
    # earlier world; back home and listed (2, 4, 6: a loan cut short, or the owner listing him
    # after the return - common, F-12 review S-1) in the later
    MARKS = ((3, 0), (5, 0), (7, 0), (1, 2), (1, 4), (7, 6))

    def test_the_loan_mark_is_bit_0_of_the_loan_byte(self):
        for earlier_byte, later_byte in self.MARKS:
            for kind in ("deal", "ai"):
                with self.subTest(earlier=earlier_byte, later=later_byte, kind=kind):
                    m0, s0 = self.bytes_world(END_DAY, NEW_YEAR, earlier_byte, later_byte, kind)
                    self.assertEqual(aimoves.loan_ends(m0, s0, A, B),
                                     (frozenset({90}), (gate.Finding("loan_end_waits", gate.NOTE, (90, END_DAY)),), ()))
                    step = steps.master_step(m0, s0, A, B)
                    self.assertNotEqual(step.verdict.kind, gate.STOP)
                    self.assertIn(("loan_end_waits", gate.NOTE, (90, END_DAY)), codes(step.verdict.findings))
                    m0, s0 = self.bytes_world(NEW_YEAR, END_DAY, earlier_byte, later_byte, kind)
                    self.assertEqual(aimoves.loan_ends(m0, s0, A, B),
                                     (frozenset(), (), (gate.Finding("loan_end_jump", gate.STOP, (90, END_DAY)),)))

    def test_with_the_old_mark_those_bytes_stop_as_before_r40(self):
        # `layout.LOAN_MARK_BIT0` False: on loan only with 1, ended only with 0 - the step
        # stops on `classify`'s finding and writes nothing (fail closed, as before F-12)
        with mock.patch.object(layout, "LOAN_MARK_BIT0", False):
            for earlier_byte, later_byte in self.MARKS:
                for dates in ((END_DAY, NEW_YEAR), (NEW_YEAR, END_DAY)):
                    for kind in ("deal", "ai"):
                        with self.subTest(earlier=earlier_byte, later=later_byte, master=dates[0], kind=kind):
                            m0, s0 = self.bytes_world(*dates, earlier_byte, later_byte, kind)
                            self.assertEqual(aimoves.loan_ends(m0, s0, A, B), (frozenset(), (), ()))
                            before = codes(aimoves.classify(m0, s0, None, A, B)[1])
                            step = steps.master_step(m0, s0, A, B)
                            self.assertEqual((step.block, codes(step.verdict.findings)), (None, before))
                            self.assertEqual(step.verdict.kind, gate.STOP)
            # 1 then 0 is a loan end with either mark
            m0, s0 = self.bytes_world(END_DAY, NEW_YEAR, 1, 0, "ai")
            self.assertEqual(aimoves.loan_ends(m0, s0, A, B)[0], frozenset({90}))

    def test_a_later_world_still_marked_is_not_judged(self):
        # bit 0 still set in the later world (3 or 5: still on loan, listed): R66 (5) - not
        # shown ended, the step behaves as before R40 and stops, nothing written
        for later_byte in (1, 3, 5, 7):
            for dates in ((END_DAY, NEW_YEAR), (NEW_YEAR, END_DAY)):
                with self.subTest(later=later_byte, master=dates[0]):
                    m0, s0 = self.bytes_world(*dates, 3, later_byte, "ai")
                    self.assertEqual(aimoves.loan_ends(m0, s0, A, B), (frozenset(), (), ()))
                    step = steps.master_step(m0, s0, A, B)
                    self.assertEqual((step.block, step.verdict.kind), (None, gate.STOP))
                    self.assertEqual(codes(step.verdict.findings), [("ai_move_no_base", gate.STOP, (1,))])


def spike_dumps(folder, *names):
    """The decompressed dumps `names` (`<folder>\\<name>.bin.z` of the spike folder);
    SkipTest when the folder or a file is missing (git-ignored data)."""
    import zlib
    from tests.test_sync_turns import real_spike_dir
    spike = real_spike_dir()
    paths = [spike / folder / (n + ".bin.z") for n in names] if spike else []
    if not paths or not all(p.is_file() for p in paths):
        raise unittest.SkipTest("spike dumps %s not available" % folder)
    return tuple(zlib.decompress(p.read_bytes()) for p in paths)


JUNE_30_2027 = struct.pack("<HBB", 2027, 6, 30)        # +0x13C of a loan ending 30/06/2027


def loan_fields(block, slot):
    """(club +0xFC, owner +0x130, loan end +0x13C raw, loan byte +0x11A) of `slot`."""
    p = layout.player_off(slot)
    return (clubs.player_club(block, slot), struct.unpack_from("<I", block, p + layout.PLAYER_PREV_CLUB)[0],
            bytes(block[p + layout.PLAYER_LOAN_END:p + layout.PLAYER_LOAN_END + 4]),
            block[p + layout.PLAYER_LOAN_FLAG])


class RealLoanMarkTest(unittest.TestCase):
    """F-12 (R120 S1) on real records read in place: stage 10's master world (AS Roma) on
    30/06/2027 (`dumps10\\0030`) and on 01/07/2027 (`dumps10\\0032`, the game's own loan
    returns of that night). One world on two days, not a pair: a third club stands in for
    club B in `loan_ends`, which reads only the dates, B's squads and the records."""
    A_TOKEN = 0x001F4023
    OWNER = 0x00194000                   # four of its players on loan, ending on 30/06/2027
    # slot, id, borrower, +0x11A on 30/06 (0 on 01/07)
    LOANS = ((29, 168063, 0x001C0044, 1), (34, 178080, 0x00614011, 3),
             (31, 182243, 0x001AC001, 5), (35, 187707, 0x03F9C002, 7))
    # slot, id, club, +0x11A: no loan end, listed by their club (2 transfer, 4 loan, 6 both)
    NOT_LOANS = ((0, 101520, 0x00194000, 2), (24, 173025, 0x00194000, 4), (2, 47242, 0x00194000, 6))
    END = D(2027, 6, 30)

    @classmethod
    def setUpClass(cls):
        cls.x, cls.y = spike_dumps("dumps10", "0030_20270630_t", "0032_20270701_t")

    def test_the_records_in_place(self):
        from dualml.sync import deals
        self.assertEqual((blockmap.current_date(self.x), blockmap.current_date(self.y)), (self.END, D(2027, 7, 1)))
        for slot, pid, borrower, byte in self.LOANS:
            with self.subTest(loan=pid, byte=byte):
                p = layout.player_off(slot)
                self.assertEqual(clubs.player_id(self.x, slot), pid)
                self.assertEqual(loan_fields(self.x, slot), (borrower, self.OWNER, JUNE_30_2027, byte))
                self.assertEqual(blockmap.date_at(self.x, p + layout.PLAYER_LOAN_END), self.END)
                self.assertTrue(layout.loan_marked(byte))
                self.assertTrue(deals.on_loan(self.x, borrower, pid))
                # 01/07: back at the owner, no loan end, the byte 0
                self.assertEqual(loan_fields(self.y, slot), (self.OWNER, borrower, layout.LOAN_END_NONE, 0))
                self.assertTrue(layout.loan_cleared(self.y[p + layout.PLAYER_LOAN_FLAG]))
                with mock.patch.object(layout, "LOAN_MARK_BIT0", False):
                    self.assertEqual(layout.loan_marked(byte), byte == 1)
        for slot, pid, club, byte in self.NOT_LOANS:
            with self.subTest(not_loan=pid, byte=byte):
                self.assertEqual(clubs.player_id(self.x, slot), pid)
                self.assertEqual(loan_fields(self.x, slot)[0::2], (club, layout.LOAN_END_NONE))
                self.assertEqual(loan_fields(self.x, slot)[3], byte)
                self.assertFalse(layout.loan_marked(byte))
                self.assertFalse(deals.on_loan(self.x, club, pid))

    def test_free_agents_with_an_old_loan_date_are_no_loan(self):
        # F-12 review m-1 (R125): two game-made records hold a past date at +0x13C with no
        # club and no owner (0xFFFFFFFF) and +0x11A 0: not marked, no loan for the gate (its
        # owner is neither user club), in no squad R40 reads
        for folder, name, slot, pid, end in (("dumps17", "0223_20270827_t", 20864, 166366, D(2025, 10, 27)),
                                             ("dumps19", "0059_20270121_t", 16308, 148501, D(2023, 12, 30))):
            with self.subTest(player=pid):
                blk = spike_dumps(folder, name)[0]
                p = layout.player_off(slot)
                self.assertEqual(clubs.player_id(blk, slot), pid)
                self.assertEqual(loan_fields(blk, slot)[0:2], (layout.NO_TOKEN, layout.NO_TOKEN))
                self.assertEqual(loan_fields(blk, slot)[3], 0)
                self.assertEqual(blockmap.date_at(blk, p + layout.PLAYER_LOAN_END), end)
                self.assertFalse(layout.loan_marked(blk[p + layout.PLAYER_LOAN_FLAG]))
                user = blockmap.user_club_token(blk)
                self.assertIsNone(gate._loan_owner(blk, slot, user, self.OWNER))
                self.assertFalse([s for c in (user, self.OWNER) for s, _ in clubs.squad(blk, c) if s == slot])

    def ends(self, b, master_later=False):
        master, slave = (self.y, self.x) if master_later else (self.x, self.y)
        return aimoves.loan_ends(master, slave, self.A_TOKEN, b)

    def test_the_owners_four_loans_end(self):
        # the club as owner: its players back in its squad on 01/07 only. The bit-0 mark
        # judges all five (the four of LOANS and 182242, another loan of the same owner
        # holding 1 and ending that night); the old mark (== 1) only the two holding 1
        new = (168063, 178080, 182242, 182243, 187707)
        old = (168063, 182242)
        for mark, pids in ((True, new), (False, old)):
            with self.subTest(bit0=mark):
                with mock.patch.object(layout, "LOAN_MARK_BIT0", mark):
                    self.assertEqual(self.ends(self.OWNER),
                                     (frozenset(pids), tuple(gate.Finding("loan_end_waits", gate.NOTE, (p, self.END))
                                                             for p in sorted(pids, key=self.squad_order)), ()))
                    self.assertEqual(self.ends(self.OWNER, True),
                                     (frozenset(), (), tuple(gate.Finding("loan_end_jump", gate.STOP, (p, self.END))
                                                             for p in sorted(pids, key=self.squad_order))))

    def squad_order(self, pid):
        return [p for _, p in clubs.squad(self.y, self.OWNER)].index(pid)

    def test_a_loan_back_with_the_owners_listing(self):
        # back home with +0x11A 4 (176191: 7 on loan; 170964: 1 on loan) at their owner
        # 0x22407F, and 2 (185135, 1 on loan) seen from his borrower 0x12B0154: ended by bit 0
        # alone; the old mark (ended only with 0) judged none of them
        for b, pids in ((0x0022407F, (170964, 176191)), (0x012B0154, (185135,))):
            for mark in (True, False):
                with self.subTest(club=hex(b), bit0=mark):
                    with mock.patch.object(layout, "LOAN_MARK_BIT0", mark):
                        left, notes, stops = self.ends(b)
                        self.assertEqual((left, stops), (frozenset(pids) if mark else frozenset(), ()))
                        self.assertEqual(sorted(f.data for f in notes),
                                         sorted((p, self.END) for p in pids) if mark else [])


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

    def test_master_later_on_mannini(self):
        master, slave = self.dumps("0208_20270101_s", "0166_20261231_s")
        a, b = self.A_TOKEN, self.B_TOKEN
        self.assertEqual((blockmap.current_date(master), blockmap.current_date(slave)), (NEW_YEAR, END_DAY))
        self.assertEqual(aimoves.loan_ends(master, slave, a, b),
                         (frozenset(), (), (gate.Finding("loan_end_jump", gate.STOP, (self.MANNINI, END_DAY)),)))
        self.assert_ended(slave, master)
        # R77, R78: with or without a base the slave's step confirms the lived day, so the
        # master's step gives the note, not R40's stop
        for base in (None, slave):
            step = steps.master_step(master, slave, a, b, base)
            self.assertEqual((step.block, codes(step.verdict.findings)),
                             (None, [("slave_day_first", gate.NOTE, (END_DAY,))]))

    OLD_FINDINGS = ((147211, 0x0422013B, 0x001F4023), (166143, 0x0422013B, 0x001F4023),
                    (41011, 0x0422013B, 0x001F4023), (184019, 0x0422013B, 0x001F4023),
                    (112461, 0x0422013B, 0x001F4023), (139830, 0x001F4023, 0x0422013B),
                    (179091, 0x001F4023, 0x0422013B), (160615, 0x001F4023, 0x0422013B))

    def test_master_later_with_mannini_listed_after_his_return(self):
        # F-12 review S-2 (R125): the one stored real pair whose result F-12 changes. The
        # master on 03/01/2027 holds Mannini back at Benevento with +0x11A 6 (his owner listed
        # him after the return: bit 0 clear, not 0); the slaves of 27/12 and 31/12 hold his
        # loan to 31/12/2026 with 1. The bit-0 mark reads that as R40's loan end: stop
        # `loan_end_jump`; the old mark (ended only with 0) did not, and `classify` stopped
        # `user_clubs_deal` x8 (Mannini and seven others; R40's stop now comes first and hides
        # them). Both stop, no block, with or without a base; the slave's step stops
        # `master_played_b` with either mark
        a, b = self.A_TOKEN, self.B_TOKEN
        master = self.dumps("0000_20270103_t")[0]
        p = layout.player_off(9827)
        self.assertEqual((clubs.player_id(master, 9827), clubs.player_club(master, 9827),
                          master[p + layout.PLAYER_LOAN_FLAG]), (self.MANNINI, b, 6))
        for name in ("0160_20261227_t", "0166_20261231_s"):
            slave = self.dumps(name)[0]
            self.assertEqual((slave[p + layout.PLAYER_LOAN_FLAG],
                              blockmap.date_at(slave, p + layout.PLAYER_LOAN_END)), (1, END_DAY))
            for mark in (True, False):
                want = ([("loan_end_jump", gate.STOP, (self.MANNINI, END_DAY))] if mark else
                        [("user_clubs_deal", gate.STOP, data) for data in self.OLD_FINDINGS])
                with mock.patch.object(layout, "LOAN_MARK_BIT0", mark):
                    for base in (None, slave):
                        with self.subTest(slave=name, bit0=mark, base=base is not None):
                            step = steps.master_step(master, slave, a, b, base)
                            self.assertEqual((step.recipe, step.block, step.verdict.kind),
                                             ("none", None, gate.STOP))
                            self.assertEqual(codes(step.verdict.findings), want)
                    step = steps.slave_step(master, slave, a, b, overlay.club_digest(slave, b), slave)
                    self.assertEqual((step.block, [f[0] for f in codes(step.verdict.findings)]),
                                     (None, ["master_played_b"]))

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
        # with a base, and (R78) without one: the pair's two other loans between the clubs
        # (160615 at B, 112461 at A, both to 30/06/2027) are untouched in the master and the
        # slave, so they pass
        for d in (digest, None):
            for base in (slave, None):
                with self.subTest(digest=d is not None, base=base is not None):
                    self.assertEqual(steps.slave_step(master, slave, a, b, d, base), note)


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
            aimoves.AiMove(22191, 133191, "arrival", 0x00500016, 0x002E8015),     # Ciocci, Bologna: transfer in
            aimoves.AiMove(1303, 178103, "arrival", 0x00500016, 0x002F8026),      # Vinciati, Udinese: LOAN IN
            aimoves.AiMove(757, 178091, "departure", 0x04244147, 0x00500016))),   # Trepy, Pisa: transfer out
        "undo_ai_jan_s14": (71, False, (
            aimoves.AiMove(1303, 178103, "arrival", 0x00500016, 0x002F8026),      # Vinciati: LOAN IN
            aimoves.AiMove(817, 182259, "arrival", 0x00500016, 0x001F0018))),     # Bonanno, Fiorentina: LOAN IN
    }
    # R120: the AI's loans into club B among the undone moves (slot -> loan end in the
    # master before the undo); every other move of the two cases is a transfer
    LOANS_IN = {"undo_ai_jan_s13": {1303: D(2027, 6, 30)},
                "undo_ai_jan_s14": {1303: D(2027, 12, 31), 817: D(2027, 6, 30)}}

    def test_the_loans_in_come_back_from_the_base(self):
        # R120 (ai-loan-undo-check sec 3): before the undo each loan in is at B with its
        # owner (+0x130 = the club he goes back to), its end (+0x13C) and bit 0 of +0x11A;
        # after `master_step` all four fields are the base's (no loan: FF FF 00 00, bit 0
        # clear); the transfers carry no loan before or after
        for c in golden.cases("undo"):
            live, slave, base = (golden.load(c[k]) for k in ("live_before", "slave", "base"))
            step = steps.master_step(live, slave, c["a"], c["b"], base)
            self.assertEqual((step.recipe, step.verdict.kind), ("return_b", gate.GO))
            for mv in self.WANT[c["id"]][2]:
                with self.subTest(case=c["id"], player=mv.player):
                    club, owner, end, byte = loan_fields(live, mv.slot)
                    p = layout.player_off(mv.slot)
                    if mv.slot in self.LOANS_IN[c["id"]]:
                        self.assertEqual((club, owner), (c["b"], mv.club_back))
                        self.assertEqual(blockmap.date_at(live, p + layout.PLAYER_LOAN_END),
                                         self.LOANS_IN[c["id"]][mv.slot])
                        self.assertTrue(layout.loan_marked(byte))
                    else:
                        self.assertEqual((end, layout.loan_marked(byte)), (layout.LOAN_END_NONE, False))
                    self.assertEqual(loan_fields(step.block, mv.slot), loan_fields(base, mv.slot))
                    self.assertEqual(loan_fields(step.block, mv.slot)[2], layout.LOAN_END_NONE)
                    self.assertFalse(layout.loan_marked(loan_fields(step.block, mv.slot)[3]))

    # F-8 (D13): pqundo.py wrote Ciocci's entry at Bologna with the bare slot 0x56AF, the
    # base holds 0xE6FC56AF; the product's undo now writes the base's word: the written
    # block with that one high word put back (the only entry of the two cases whose high
    # word is not 0)
    BOLOGNA, CIOCCI = 0x002E8015, 133191

    @classmethod
    def written_with_the_bases_word(cls, case_id: str, written: bytes, base: bytes
                                    ) -> tuple[bytes, list[int]]:
        """(`written` with Ciocci's entry at Bologna holding the base's raw word, the two
        offsets of that high word) when the case undoes Ciocci's arrival and the base's word
        has a high word; else (`written`, [])."""
        if cls.CIOCCI not in [m.player for m in cls.WANT[case_id][2] if m.kind == aimoves.ARRIVAL]:
            return written, []
        word = next(w for w, p in clubs.squad_words(base, cls.BOLOGNA) if p == cls.CIOCCI)
        if word >> 16 == 0:
            return written, []
        i = [p for _, p in clubs.squad_words(written, cls.BOLOGNA)].index(cls.CIOCCI)
        off = clubs.squad_list_off(cls.BOLOGNA) + i * layout.SQUAD_ENTRY
        out = bytearray(written)
        struct.pack_into("<I", out, off, word)
        return bytes(out), [off + 2, off + 3]

    def test_manifest_holds_the_two_cases(self):
        self.assertEqual([c["id"] for c in golden.cases("undo")], list(self.WANT))

    def test_undo_gives_the_written_block(self):
        # byte for byte, but for the one non-zero high word (s13, above)
        for c in golden.cases("undo"):
            with self.subTest(case=c["id"]):
                live, written, slave, base = (golden.load(c[k]) for k in
                                              ("live_before", "written", "slave", "base"))
                count, partial, want = self.WANT[c["id"]]
                moves, stops = aimoves.classify(live, slave, base, c["a"], c["b"])
                self.assertEqual((moves, stops), (want, ()))
                out, got_partial = aimoves.undo(live, slave, base, c["a"], c["b"], moves)
                fixed, high = self.written_with_the_bases_word(c["id"], written, base)
                self.assertEqual(len(high), 2 if c["id"] == "undo_ai_jan_s13" else 0)
                self.assertEqual([hex(o) for o in ndiff(bytes(out), fixed)], [])
                self.assertEqual([hex(o) for o in ndiff(bytes(out), written)], [hex(o) for o in high])
                self.assertEqual(len(ndiff(live, written)), count)
                self.assertEqual(got_partial, partial)

    def test_with_zero_high_words_the_undo_writes_what_it_wrote_before(self):
        # F-8: the s13 base with Ciocci's high word made 0 gives pqundo's written block, byte
        # for byte (s14 has no such word: the test above already compares it whole)
        c = golden.case("undo_ai_jan_s13")
        live, written, slave, base = (golden.load(c[k]) for k in ("live_before", "written", "slave", "base"))
        zero = bytearray(base)
        i = [p for _, p in clubs.squad_words(base, self.BOLOGNA)].index(self.CIOCCI)
        off = clubs.squad_list_off(self.BOLOGNA) + i * layout.SQUAD_ENTRY
        self.assertEqual(struct.unpack_from("<I", zero, off)[0], 0xE6FC56AF)
        struct.pack_into("<I", zero, off, 0x56AF)
        # F-9: and in his record's squad word, which the undo now prefers. So this test runs
        # the undo's record path (the base's record word, 0x56AF here), not the entry path:
        # the fallback to the base's entry is pinned by the synthetic
        # test_an_arrival_gets_back_the_bases_raw_squad_word (F-9 review m-4)
        rec = layout.player_off(22191) + layout.PLAYER_SQUAD_WORD_REL
        self.assertEqual(struct.unpack_from("<I", zero, rec)[0], 0xE6FC56AF)
        struct.pack_into("<I", zero, rec, 0x56AF)
        moves, _ = aimoves.classify(live, slave, bytes(zero), c["a"], c["b"])
        out, _ = aimoves.undo(live, slave, bytes(zero), c["a"], c["b"], moves)
        self.assertEqual([hex(o) for o in ndiff(bytes(out), written)], [])

    def test_master_step_is_the_undo_then_the_product_unit(self):
        # stage-13 order: the undo, then the club-B return unit, nothing else
        c = golden.case("undo_ai_jan_s13")
        live, written, slave, base = (golden.load(c[k]) for k in ("live_before", "written", "slave", "base"))
        a, b = c["a"], c["b"]
        step = steps.master_step(live, slave, a, b, base)
        want = bytearray(self.written_with_the_bases_word(c["id"], written, base)[0])
        overlay.keep_club_players(want, slave, written, b)
        # R151: slot 1191's loan (A -> B) lasts in both worlds, so the lending world (the
        # master, `live`) owns its contract end +0x108 and wage +0x12C
        self.assertEqual(overlay.keep_loan_owners(want, live, slave, a, b), [1191])
        self.assertEqual([hex(o) for o in ndiff(step.block, bytes(want))], [])
        found = codes(step.verdict.findings)
        self.assertEqual([f for f in found if f[0] == "ai_undone"],
                         [("ai_undone", gate.NOTE, (m.player, m.kind, m.club_now, m.club_back))
                          for m in self.WANT[c["id"]][2]])
        self.assertEqual(found.count(("ai_sheet_partial", gate.NOTE, (b,))), 1)
        self.assertEqual(step.verdict.kind, gate.GO)
        self.assertEqual(step.b_digest, overlay.club_digest(slave, b))
        self.assertEqual(blockmap.current_date(step.block), blockmap.current_date(slave))


class RealUndoHighWordTest(unittest.TestCase):
    """F-8 (stage 21, D13): the product's undo of 28/01/2027 on pair J (AS Roma, Cagliari
    Calcio) wrote Ciocci's entry at Bologna as 0x000056AF; the base the slave last received
    (and the slave) hold 0xE6FC56AF. Read in place from the spike folder, skipped without
    it: the master before the undo, the slave, the base, the block the product wrote. The
    same step undoes a LOAN OUT of club B (Sulev, lent to Pisa by the master's AI; R120):
    `test_the_loan_out_of_b_comes_back_from_the_slave`."""

    BOLOGNA, CIOCCI = 0x002E8015, 133191
    BASE = "3ee718062ec026f6563c1d800361b18c48f5c952f011b7df4926753439754059"

    @classmethod
    def setUpClass(cls):
        from dualml import pair
        pre, slave, written = stp.stage21("D_m_0128_undo_pre", "s4_2027-01-28", "D_m_0128_undo_scritto")
        from tests.test_sync_turns import real_spike_dir
        base = pair.BaseStore(str(real_spike_dir() / "stage21" / "app_J" / "sync")).load(cls.BASE)
        if base is None:
            raise unittest.SkipTest("stage-21 base not available")
        cls.pre, cls.slave, cls.written, cls.base = pre, slave, written, base

    def entry(self, block):
        """(index, absolute offset, raw first u32, id) of Ciocci's entry at Bologna."""
        words = clubs.squad_words(block, self.BOLOGNA)
        i = [p for _, p in words].index(self.CIOCCI)
        return i, clubs.squad_list_off(self.BOLOGNA) + i * layout.SQUAD_ENTRY, words[i][0], words[i][1]

    def test_after_the_undo_the_entry_is_the_bases(self):
        self.assertEqual(self.entry(self.base)[2:], (0xE6FC56AF, self.CIOCCI))
        self.assertEqual(self.entry(self.written)[2:], (0x56AF, self.CIOCCI))     # stage 21's write
        step = steps.master_step(self.pre, self.slave, stp.RA, stp.RB, self.base)
        self.assertEqual((step.recipe, step.verdict.kind), ("return_b", gate.GO))
        _, off, word, pid = self.entry(step.block)
        self.assertEqual((word, pid), self.entry(self.base)[2:])                  # all 32 bits
        # nothing else changed against the block the product wrote that night
        self.assertEqual([hex(o) for o in ndiff(step.block, self.written)], [hex(off + 2), hex(off + 3)])

    def test_a_base_whose_entry_lost_the_high_word_still_gives_it_back(self):
        # F-9: a base taken after an undo of before F-8 (or stage 13's spike undo) holds
        # Ciocci's entry at Bologna as 0x000056AF; his record keeps 0xE6FC56AF, which the
        # game wrote at its own next move of him: the undo writes that too
        self.assertEqual(clubs.record_word(self.base, 22191), 0xE6FC56AF)
        zero = bytearray(self.base)
        i, off, _, _ = self.entry(self.base)
        struct.pack_into("<I", zero, off, 0x56AF)
        step = steps.master_step(self.pre, self.slave, stp.RA, stp.RB, bytes(zero))
        self.assertEqual((step.recipe, step.verdict.kind), ("return_b", gate.GO))
        self.assertEqual(self.entry(step.block)[2:], (0xE6FC56AF, self.CIOCCI))

    SULEV, SULEV_SLOT, PISA = 178092, 748, 0x04244147

    def test_the_loan_out_of_b_comes_back_from_the_slave(self):
        # R120: the same step holds a LOAN OUT of club B - the master's AI lent Sulev to Pisa
        # until 30/06/2027 (owner B at +0x130, bit 0 of +0x11A); undone as a departure, his
        # loan fields come back as the slave has them (at B, no loan), as the product wrote
        # them on the game that night
        self.assertEqual(clubs.player_id(self.pre, self.SULEV_SLOT), self.SULEV)
        club, owner, end, byte = loan_fields(self.pre, self.SULEV_SLOT)
        self.assertEqual((club, owner, end, layout.loan_marked(byte)),
                         (self.PISA, stp.RB, JUNE_30_2027, True))
        step = steps.master_step(self.pre, self.slave, stp.RA, stp.RB, self.base)
        self.assertIn(("ai_undone", gate.NOTE, (self.SULEV, aimoves.DEPARTURE, self.PISA, stp.RB)),
                      codes(step.verdict.findings))
        got = loan_fields(step.block, self.SULEV_SLOT)
        self.assertEqual(got, loan_fields(self.slave, self.SULEV_SLOT))
        self.assertEqual(got, loan_fields(self.written, self.SULEV_SLOT))
        self.assertEqual(got[:3], (stp.RB, layout.NO_TOKEN, layout.LOAN_END_NONE))
        self.assertFalse(layout.loan_marked(got[3]))


class RealAiLoanUndoTest(unittest.TestCase):
    """R120 (ai-loan-undo-check sec 2), the 20b pair read in place (AS Roma master, Wrexham
    slave, both 31/01/2027): the master's AI took two players on loan into club B (Wrexham)
    until 30/06/2027 - Ajala from West Ham, Agyei from Burnley; base = the slave of 03/01 as
    the master last received it; `pqundo`'s written block of that night for comparison."""
    A_TOKEN, B_TOKEN = 0x001F4023, 0x05ED410F
    # slot, id, owner (the club he goes back to)
    LOANS = ((8460, 182423, 0x001A410D), (7922, 160177, 0x005E80FC))

    @classmethod
    def setUpClass(cls):
        cls.pre, cls.slave, cls.base, cls.written = spike_dumps(
            "dumps20", "b_M_0131_undo_pre", "b_S_0131", "b_S_0103_synced", "b_M_0131_undo_written")

    def test_the_two_loans_in_are_undone(self):
        self.assertEqual((blockmap.current_date(self.pre), blockmap.current_date(self.slave)),
                         (D(2027, 1, 31), D(2027, 1, 31)))
        step = steps.master_step(self.pre, self.slave, self.A_TOKEN, self.B_TOKEN, self.base)
        self.assertEqual((step.recipe, step.verdict.kind), ("return_b", gate.GO))
        self.assertEqual([f for f in codes(step.verdict.findings) if f[0] == "ai_undone"],
                         [("ai_undone", gate.NOTE, (pid, aimoves.ARRIVAL, self.B_TOKEN, owner))
                          for _, pid, owner in self.LOANS])
        for slot, pid, owner in self.LOANS:
            with self.subTest(player=pid):
                self.assertEqual(clubs.player_id(self.pre, slot), pid)
                # before: at B on loan from his owner until 30/06/2027, bit 0 set
                club, prev, end, byte = loan_fields(self.pre, slot)
                self.assertEqual((club, prev, end, layout.loan_marked(byte)),
                                 (self.B_TOKEN, owner, JUNE_30_2027, True))
                # after: the base's fields - at his owner, no loan, bit 0 clear - as pqundo wrote
                got = loan_fields(step.block, slot)
                self.assertEqual(got, loan_fields(self.base, slot))
                self.assertEqual(got, loan_fields(self.written, slot))
                self.assertEqual(got[:3], (owner, layout.NO_TOKEN, layout.LOAN_END_NONE))
                self.assertFalse(layout.loan_marked(got[3]))


if __name__ == "__main__":
    unittest.main()
