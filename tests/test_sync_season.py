"""Phase 4, Task 15 (light) and Task 16 (T12): the sacked stop, the generic objective reminder,
the turn rule around 30/06 and 01/07. Real-data cases read the stage-20 dumps in place."""
import datetime
import unittest
import zlib
from unittest import mock

from dualml import blockmap, synctext
from dualml.sync import SyncError, gate, giro, layout, matches, overlay, season, steps, turns
from tests import syncfake
from tests import test_sync_giro as G
from tests.test_sync_turns import real_spike_dir

D = datetime.date
A, B = G.A, G.B
N = synctext.Names("Milan", "Benevento", {A: "Milan", B: "Benevento"}, {})


def dump20(name: str) -> bytes | None:
    """A stage-20 dump read in place (None when the spike folder or the file is absent)."""
    spike = real_spike_dir()
    path = spike / "dumps20" / (name + ".bin.z") if spike else None
    if path is None or not path.is_file():
        return None
    return zlib.decompress(path.read_bytes())


def needs20(*names):
    have = all(dump20(n) is not None for n in names)
    return unittest.skipUnless(have, "stage-20 dumps %s not available" % (names,))


def mark_sacked(block, on=True):
    if on:
        block[layout.SPELL_SACKED_OFF] |= layout.SPELL_SACKED_BIT
    else:
        block[layout.SPELL_SACKED_OFF] &= ~layout.SPELL_SACKED_BIT


class SackedFlagTest(unittest.TestCase):
    def test_sacked_reads_the_bit_of_the_coach_spell(self):
        block = bytearray(blockmap.SIZE)
        self.assertFalse(season.sacked(block))
        mark_sacked(block)
        self.assertTrue(season.sacked(block))
        block[layout.SPELL_SACKED_OFF] = 0x7F                      # every other bit set
        self.assertFalse(season.sacked(block))

    def test_sacked_refuses_a_block_of_the_wrong_size(self):
        with self.assertRaises(SyncError):
            season.sacked(bytes(10))

    def test_the_offset_is_the_one_the_dumps_show(self):
        self.assertEqual((layout.SPELL_SACKED_OFF, layout.SPELL_SACKED_BIT), (0x17B579B, 0x80))


class SackedStopTest(unittest.TestCase):
    def pair(self):
        return G.at(D(2026, 10, 10), D(2026, 10, 10))

    def test_sacked_slave_blocks_with_its_role(self):
        master, slave = self.pair()
        mark_sacked(slave)
        m = G.move(master, slave)
        self.assertEqual((m.blocked, m.data, m.may_advance), ("sacked", ("slave",), False))

    def test_sacked_master_blocks_and_the_slave_is_named_first(self):
        master, slave = self.pair()
        mark_sacked(master)
        self.assertEqual(G.move(master, slave).data, ("master",))
        mark_sacked(slave)
        self.assertEqual(G.move(master, slave).data, ("slave",))

    def test_not_sacked_no_stop(self):
        master, slave = self.pair()
        self.assertEqual(G.move(master, slave).blocked, "")

    def test_sacked_comes_before_any_comparison_of_the_two_worlds(self):
        """The flag is read before anything that reads the worlds' records (or a region)."""
        master, slave = self.pair()
        mark_sacked(master)
        with mock.patch.object(turns, "master_passed_b_match", side_effect=AssertionError("read")):
            self.assertEqual(G.move(master, slave).blocked, "sacked")

    def test_sacked_wins_at_the_season_end_too(self):
        master, slave = G.at(D(2027, 6, 30), D(2027, 6, 30))
        mark_sacked(slave)
        self.assertEqual(G.move(master, slave).blocked, "sacked")

    def test_the_steps_stop_on_a_sacked_world_and_write_nothing(self):
        master, slave = self.pair()
        mark_sacked(slave)
        for step in (steps.master_step(bytes(master), bytes(slave), A, B),
                     steps.slave_step(bytes(master), bytes(slave), A, B, None)):
            self.assertEqual((step.block, step.verdict.kind), (None, gate.STOP))
            self.assertEqual([f.code for f in step.verdict.findings], ["sacked"])
            self.assertEqual(step.verdict.findings[0].data, ("slave",))

    def test_sacked_text_names_the_club_and_promises_no_replay(self):
        for role, club in (("slave", "Benevento"), ("master", "Milan")):
            text = synctext.blocked("sacked", N, (role,))
            self.assertIn("l'allenatore di %s è stato esonerato" % club, text)
            self.assertIn("la coppia finisce qui", text)
            self.assertNotIn("giocale", text)
            self.assertNotIn("ripristina", text)
            self.assertIn("DualML non riscrive mai nulla per salvare l'allenatore", text)

    def test_sacked_finding_has_the_same_text(self):
        f = gate.Finding("sacked", gate.STOP, ("slave",))
        self.assertEqual(synctext.finding(f, N), synctext.blocked("sacked", N, ("slave",)))


class ObjectiveReminderTest(unittest.TestCase):
    """Q5 = B: a generic reminder at SACKING_WARN_LEFT league matches from the end."""

    @staticmethod
    def league_dates(club):
        master, slave = G.at(D(2026, 8, 1), D(2026, 8, 1))
        block = master if club == A else slave
        return [d.date for d in matches.club_details(bytes(block), club) if d.comp in
                (matches.league_of(bytes(block), club),)]

    def at_left(self, left):
        """A pair, both worlds the day after the league match that leaves `left` matches."""
        dates = self.league_dates(B)
        day = dates[len(dates) - left - 1] + datetime.timedelta(days=1) if left < len(dates) else dates[0]
        return G.at(day, day, played_before=day)

    def test_the_synthetic_league_has_enough_rounds(self):
        self.assertGreater(len(self.league_dates(B)), 12)

    def test_reminder_at_exactly_8_left_for_the_slave(self):
        master, slave = self.at_left(8)
        self.assertEqual(season.league_left(bytes(slave), B), 8)
        m = G.move(master, slave)
        self.assertEqual((m.warning, m.warning_data), ("objective_reminder", ("slave", 8)))

    def test_no_reminder_at_9_or_7_left(self):
        for left in (9, 7, 0, 20):
            with self.subTest(left=left):
                master, slave = self.at_left(left)
                self.assertEqual(G.move(master, slave).warning, "")

    def test_reminder_for_the_master_club_too(self):
        master, slave = self.at_left(8)
        slave2 = bytearray(slave)
        # B has played one more match in the slave: only A is at 8 left
        d = [x for x in matches.club_details(bytes(slave2), B) if not x.played][0]
        G.loop.play(slave2, d.number, 1, 0)
        self.assertEqual(season.league_left(bytes(slave2), B), 7)
        self.assertEqual(season.league_left(bytes(master), A), 8)
        m = giro.next_move(bytes(master), bytes(slave2), A, B, None)
        self.assertEqual((m.warning, m.warning_data), ("objective_reminder", ("master", 8)))

    def test_slave_first_when_both_clubs_are_at_8(self):
        master, slave = self.at_left(8)
        self.assertEqual(season.league_left(bytes(master), A), 8)
        self.assertEqual(G.move(master, slave).warning_data, ("slave", 8))

    def test_the_reminder_never_hides_a_buy_option_warning(self):
        master, slave = self.at_left(8)
        loan_end = blockmap.current_date(bytes(master)) + datetime.timedelta(days=10)
        loan = G.dl(3, "done", "loan_ab", months=6, loan_end=loan_end, option_fee=400_000_000, option_wage=1)
        m = G.dmove(master, slave, None, [loan])
        self.assertEqual((m.warning, m.warning_data), ("option_due", (3, 5003, loan_end)))

    def test_the_reminder_reads_no_objective_table(self):
        """Generic: the objective table (0x1818430) is neither read nor needed."""
        master, slave = self.at_left(8)
        for block in (master, slave):
            block[0x1818430:0x1818430 + 99 * 0x2C] = bytes(99 * 0x2C)
        self.assertEqual(G.move(master, slave).warning, "objective_reminder")

    def test_reminder_text_is_generic(self):
        text = synctext.warning(giro.Move("slave", "", False, None, None, "", (), "objective_reminder",
                                          ("slave", 8)), N)
        self.assertIn("Mancano 8 partite alla fine del campionato di Benevento", text)
        self.assertIn("DualML non può leggerlo", text)
        self.assertIn("filmato del 26/06", text)
        for word in ("ultimo", "posto", "play", "retroced", "esonera"):
            self.assertNotIn(word, text)
        master = synctext.warning(giro.Move("master", "", False, None, None, "", (), "objective_reminder",
                                            ("master", 8)), N)
        self.assertIn("campionato di Milan", master)

    def test_26_06_advice_line_in_the_season_end_reasons(self):
        for reason in ("season_align", "season_sync"):
            text = synctext.reason(giro.Move("slave", reason, True, None, None), N)
            self.assertIn("Se il filmato del 26/06 parla del tuo curriculum, il 28/06 l'allenatore "
                          "viene esonerato e la coppia finisce. In quel mondo, a campionato finito, "
                          "non c'è più niente da fare.", text)

    def test_the_objective_question_is_left_to_the_owner(self):
        for reason in ("season_master_change", "season_slave_change"):
            text = synctext.reason(giro.Move("master", reason, True, None, None, "", (D(2027, 7, 1),)), N)
            self.assertIn("Rispondi tu, in ciascun mondo", text)
            self.assertIn("DualML non risponde mai", text)


class ObjectiveTableUntouchedTest(unittest.TestCase):
    """R142: DualML never answers the season-start question nor overwrites the objective table."""
    LO, HI = 0x1818430, 0x1818430 + 99 * 0x2C

    @needs20("e_M_0630", "e_S_0630_synced")
    def test_the_slaves_objective_table_survives_the_overlay(self):
        master, slave = dump20("e_M_0630"), dump20("e_S_0630_synced")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        self.assertNotEqual(master[self.LO:self.HI], slave[self.LO:self.HI])   # the test can fail
        out = overlay.start_from_master(master, slave, a, b)
        self.assertEqual(bytes(out[self.LO:self.HI]), slave[self.LO:self.HI])

    def test_no_user_table_write_rule_reaches_the_objective_table(self):
        for start, stride, rows, _rule in layout.USER_TABLES:
            self.assertFalse(start < self.HI and self.LO < start + stride * rows, hex(start))

    def test_no_module_answers_the_question(self):
        """No module holds the question's words or a key press for it; only the advice text."""
        import pathlib
        root = pathlib.Path(synctext.__file__).parent
        for path in list(root.glob("*.py")) + list((root / "sync").glob("*.py")):
            if path.name == "synctext.py":
                continue
            source = path.read_text(encoding="utf-8")
            for word in ("tentare", "Che ne dici", "obiettivo"):
                if word == "obiettivo" and path.name in ("season.py", "layout.py"):
                    continue
                self.assertNotIn(word, source, "%s: %s" % (path.name, word))


class RealDataTest(unittest.TestCase):
    @needs20("c_M_0628_sacked_live", "c_S_0628_sacked_live")
    def test_20c_sacked_world_is_sacked_before_anything(self):
        """20c: Wrexham (and Roma) sacked on 28/06; the flag decides, the standings do not."""
        master, slave = dump20("c_M_0628_sacked_live"), dump20("c_S_0628_sacked_live")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        self.assertTrue(season.sacked(master) and season.sacked(slave))
        m = giro.next_move(master, slave, a, b, None)
        self.assertEqual((m.blocked, m.data), ("sacked", ("slave",)))
        for step in (steps.master_step(master, slave, a, b), steps.slave_step(master, slave, a, b, None)):
            self.assertEqual([f.code for f in step.verdict.findings], ["sacked"])

    @needs20("e_M_0630", "e_S_0630_synced")
    def test_f1_kept_at_30_06_has_bit_0_and_no_stop(self):
        master, slave = dump20("e_M_0630"), dump20("e_S_0630_synced")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        self.assertFalse(season.sacked(master) or season.sacked(slave))
        self.assertNotEqual(giro.next_move(master, slave, a, b, None).blocked, "sacked")

    @needs20("c_M_0526", "c_S_P0")
    def test_c_s_p0_wrexham_at_26_05_is_not_sacked_and_has_no_reminder(self):
        """`c_S_P0` (Wrexham last, 26/05, before the 28/06 verdict): the flag is clear, the
        place plays no part; the four records left are the play-off ones: no reminder."""
        master, slave = dump20("c_M_0526"), dump20("c_S_P0")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        self.assertEqual((blockmap.current_date(slave), season.sacked(slave), season.sacked(master)),
                         (D(2027, 5, 26), False, False))
        m = giro.next_move(master, slave, a, b, None)
        self.assertEqual((m.blocked, m.warning), ("", ""))

    @needs20("c_S_0502_ld0", "c_M_0523_load")
    def test_reminder_at_8_matches_from_the_end_on_the_real_pair(self):
        """Wrexham at 02/05/2027 has 8 championship matches left; Roma (3 left) none to remind."""
        master, slave = dump20("c_M_0523_load"), dump20("c_S_0502_ld0")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        self.assertEqual((blockmap.current_date(master), blockmap.current_date(slave)),
                         (D(2027, 5, 2), D(2027, 5, 2)))
        self.assertEqual(season.league_left(slave, b), 8)
        self.assertEqual(season.league_left(master, a), 3)
        m = giro.next_move(master, slave, a, b, None)
        self.assertEqual((m.warning, m.warning_data), ("objective_reminder", ("slave", 8)))

    @needs20("b_S_0321", "b_M_0321b")
    def test_no_reminder_at_13_left(self):
        master, slave = dump20("b_M_0321b"), dump20("b_S_0321")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        self.assertEqual(season.league_left(slave, b), 13)
        self.assertNotEqual(giro.next_move(master, slave, a, b, None).warning, "objective_reminder")


if __name__ == "__main__":
    unittest.main()
