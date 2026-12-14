import datetime
import unittest

from dualml import blockmap
from dualml.sync import birthcheck, clubs, layout
from dualml.sync.birthcheck import Refusal
from tests import golden, syncfake
from tests import test_sync_birth as diff
from tests.test_sync_birth import A, B, C, LA, LB, ROUNDS, md_off, put_league, put_list

D = datetime.date


def fresh():
    master, slave = diff.pair()
    return master, slave


def squad_pair():
    """`fresh()` with real squads in both worlds: B holds players 1-3, C player 4 (B is a user club, C an AI club)."""
    master, slave = fresh()
    for block in (master, slave):
        for slot, club in ((1, B), (2, B), (3, B), (4, C)):
            syncfake.put_player(block, slot, 1000 + slot, club)
        syncfake.put_squad(block, B, [(1, 1001), (2, 1002), (3, 1003)])
        syncfake.put_squad(block, C, [(4, 1004)])
    return master, slave


def refuse(master, slave):
    return birthcheck.refusals(bytes(master), bytes(slave), A, B)


def pointer_noise(block):
    """What a reload may change: the live pointer and one player's +0x113 byte."""
    out = bytearray(block)
    out[layout.POINTER[0]:layout.POINTER[1]] = bytes.fromhex("3333333333330000")
    out[layout.PLAYERS_OFF + layout.PLAYER_FLAGS_REL] ^= 0xC0
    return out


class RefusalsTest(unittest.TestCase):
    def test_equal_day_zero_pair_has_no_refusal(self):
        self.assertEqual(refuse(*fresh()), [])

    def test_template_block_is_structure_only(self):
        master, slave = fresh()
        found = birthcheck.refusals(bytes(blockmap.SIZE), bytes(slave), A, B)
        self.assertEqual([r.code for r in found], ["structure"])
        self.assertIsInstance(found[0].data[0], str)

    def test_dates_differ(self):
        master, slave = fresh()
        syncfake.set_date(slave, D(2026, 8, 2))
        self.assertEqual(refuse(master, slave), [Refusal("dates_differ", (D(2026, 8, 1), D(2026, 8, 2)))])

    def test_played_match_is_not_day_zero(self):
        master, slave = fresh()
        syncfake.put_detail(master, 380, LA, 0, D(2026, 8, 22), A, C, played=True, goals=(1, 0))
        self.assertEqual(refuse(master, slave), [Refusal("not_day_zero", (A,))])

    def test_date_on_or_after_the_first_match_is_not_day_zero(self):
        master, slave = fresh()
        syncfake.set_date(master, D(2026, 8, 22))
        syncfake.set_date(slave, D(2026, 8, 22))
        self.assertEqual(refuse(master, slave), [Refusal("not_day_zero", (A,)), Refusal("not_day_zero", (B,))])
        syncfake.set_date(master, D(2026, 8, 21))
        syncfake.set_date(slave, D(2026, 8, 21))
        self.assertEqual(refuse(master, slave), [])

    def test_other_player_id_in_a_slot_is_different_setup(self):
        master, slave = fresh()
        syncfake.put_player(slave, 1, 77, 0x4000)
        self.assertEqual(refuse(master, slave), [Refusal("different_setup")])

    def test_ml_default_squad_is_different_setup(self):
        # 13/12 first run: the slave career made with the Master League default squad: the same
        # player ids in the slots, but other players at the user club B
        master, slave = squad_pair()
        self.assertEqual(refuse(master, slave), [])
        syncfake.put_player(slave, 3, 1003, C)
        syncfake.put_squad(slave, B, [(1, 1001), (2, 1002)])
        syncfake.put_squad(slave, C, [(4, 1004), (3, 1003)])
        self.assertEqual(refuse(master, slave), [Refusal("different_setup")])

    def test_other_squad_list_is_different_setup(self):
        master, slave = squad_pair()
        syncfake.put_squad(slave, B, [(1, 1001)])
        self.assertEqual(refuse(master, slave), [Refusal("different_setup")])

    def test_an_ai_clubs_other_squad_is_not(self):
        # two real careers differ in the AI clubs by the game's own day-zero transfers
        master, slave = squad_pair()
        syncfake.put_squad(slave, C, [])
        self.assertEqual(refuse(master, slave), [])

    def test_other_set_of_clubs_is_different_setup(self):
        master, slave = fresh()
        syncfake.put_club(slave, 0x00300007, "Extra")
        self.assertEqual(refuse(master, slave), [Refusal("different_setup")])

    def test_club_with_29_league_records_is_no_league(self):
        master, slave = fresh()
        syncfake.put_matchday(master, md_off(ROUNDS - 1), LA, ROUNDS - 1, [])
        self.assertEqual(refuse(master, slave), [Refusal("no_league", (A,))])

    def test_two_leagues_is_structure(self):
        master, slave = fresh()
        put_league(slave, 0x13, 3 * ROUNDS, 5000, B, C)
        found = refuse(master, slave)
        self.assertEqual([r.code for r in found], ["structure"])
        self.assertIn("not one", found[0].data[0])

    def test_members_differ(self):
        master, slave = fresh()
        last = 3684 + ROUNDS - 1
        syncfake.put_matchday(master, md_off(2 * ROUNDS - 1), LB, ROUNDS - 1,
                              [(last, diff.E, B), (last + 1, C, diff.E)])
        syncfake.put_detail(master, last + 1, LB, ROUNDS - 1, D(2027, 3, 1), C, diff.E)
        put_list(master, diff.LIST_B, [diff.E, B, C])
        self.assertEqual(refuse(master, slave), [Refusal("members_differ", (B,))])

    def test_a_league_whose_order_list_moved_is_structure(self):
        master, slave = fresh()
        put_list(slave, diff.LIST_B, [0, 0])
        found = refuse(master, slave)
        self.assertEqual([r.code for r in found], ["structure"])

    def test_a_league_with_a_gap_in_its_match_numbers_is_structure(self):
        master, slave = fresh()
        syncfake.put_matchday(slave, md_off(2 * ROUNDS - 1), LB, ROUNDS - 1, [(9000, diff.E, B)])
        syncfake.put_detail(slave, 9000, LB, ROUNDS - 1, D(2027, 3, 1), diff.E, B)
        found = refuse(master, slave)
        self.assertEqual([r.code for r in found], ["structure"])

    def test_reasons_come_in_the_stated_order(self):
        master, slave = fresh()
        syncfake.set_date(slave, D(2026, 8, 22))
        syncfake.put_player(slave, 1, 77, 0x4000)
        syncfake.put_matchday(master, md_off(ROUNDS - 1), LA, ROUNDS - 1, [])
        found = refuse(master, slave)
        self.assertEqual([r.code for r in found], ["dates_differ", "not_day_zero", "different_setup", "no_league"])


class SettledTest(unittest.TestCase):
    def test_settled_true_with_pointer_noise_false_with_a_changed_club_record(self):
        master, _ = fresh()
        self.assertTrue(birthcheck.settled(bytes(master), bytes(pointer_noise(master))))
        changed = bytearray(master)
        changed[layout.club_off(A) + layout.CLUB_NAME_FIELD] ^= 1
        self.assertFalse(birthcheck.settled(bytes(master), bytes(changed)))


class BornCheckTest(unittest.TestCase):
    def test_born_check_allows_0x113_and_one_sheet_list(self):
        master, slave = fresh()
        born = bytearray(master)
        born[layout.TAIL[0]] ^= 0xFF                       # user overlay is allowed
        born = pointer_noise(born)
        sheet = layout.SHEET_OFF + 5 * layout.SHEET_STRIDE + layout.SHEET_LIST_REL + 4
        born[sheet] ^= 0xFF
        self.assertEqual(birthcheck.born_check(bytes(master), bytes(born), A, B), [])

    def test_born_check_reports_a_player_record(self):
        master, _ = fresh()
        born = bytearray(master)
        off = layout.player_off(0) + 8
        born[off] ^= 0xFF
        self.assertEqual(birthcheck.born_check(bytes(master), bytes(born), A, B), [(off, off + 1)])

    def test_born_check_two_sheet_lists_are_reported(self):
        master, _ = fresh()
        born = bytearray(master)
        for index in (5, 6):
            born[layout.SHEET_OFF + index * layout.SHEET_STRIDE + layout.SHEET_LIST_REL + 4] ^= 0xFF
        self.assertEqual(len(birthcheck.born_check(bytes(master), bytes(born), A, B)), 2)


def load(name):
    return golden.load(name)


class GoldenBirthRefusalsTest(unittest.TestCase):
    def check_clean(self, case_id):
        c = golden.case(case_id)
        self.assertEqual(birthcheck.refusals(load(c["master"]), load(c["live_before"]), c["a"], c["b"]), [])

    @golden.needs("birth_slave_diff")
    def test_birth_slave_diff_has_no_refusal(self):
        self.check_clean("birth_slave_diff")

    @golden.needs("birth_slave_same")
    def test_birth_slave_same_has_no_refusal(self):
        self.check_clean("birth_slave_same")

    @golden.needs("birth_slave_brentford")
    def test_birth_slave_brentford_has_no_refusal(self):
        self.check_clean("birth_slave_brentford")

    @golden.needs("loop_same_date_diff_r3")
    def test_a_loop_pair_is_not_day_zero(self):
        c = golden.case("loop_same_date_diff_r3")
        found = birthcheck.refusals(load(c["master"]), load(c["live_before"]), c["a"], c["b"])
        self.assertIn("not_day_zero", [r.code for r in found])


class GoldenBornCheckTest(unittest.TestCase):
    def check_born(self, master_case, slave_case):
        m, s = golden.case(master_case), golden.case(slave_case)
        self.assertEqual(birthcheck.born_check(load(m["written"]), load(s["reloaded"]), m["a"], m["b"]), [])

    @golden.needs("birth_master_diff")
    @golden.needs("birth_slave_diff")
    def test_born_pair_of_different_leagues(self):
        self.check_born("birth_master_diff", "birth_slave_diff")

    @golden.needs("birth_master_same")
    @golden.needs("birth_slave_same")
    def test_born_pair_of_the_same_league(self):
        self.check_born("birth_master_same", "birth_slave_same")


if __name__ == "__main__":
    unittest.main()
