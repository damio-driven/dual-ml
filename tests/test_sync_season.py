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


def dump(folder: str, name: str) -> bytes | None:
    """A spike dump read in place (None when the spike folder or the file is absent)."""
    spike = real_spike_dir()
    path = spike / folder / (name + ".bin.z") if spike else None
    if path is None or not path.is_file():
        return None
    return zlib.decompress(path.read_bytes())


def dump20(name: str) -> bytes | None:
    return dump("dumps20", name)


def dump17(name: str) -> bytes | None:
    return dump("dumps17", name)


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


# ------------------------------------------------------------------------------------ Task 16

END, MEET = D(2027, 6, 30), D(2027, 7, 1)


def smove(master, slave, digest=None, **kw):
    """`giro.next_move` with the season keywords (`base_date`, `season_change`)."""
    return giro.next_move(bytes(master), bytes(slave), A, B, digest, **kw)


def base_at(slave, day):
    """A base block for a row that needs one: the slave's block dated `day` (T14 fix round, M1)."""
    base = bytearray(slave)
    syncfake.set_date(base, day)
    return bytes(base)


def pair_at(dm, ds):
    """The synthetic pair of `giro` tests with the two dates; B's digest of the slave."""
    master, slave = G.at(dm, ds)
    return master, slave, G.digest_of(slave)


class ThirtyJuneRowsTest(unittest.TestCase):
    def test_worlds_go_to_30_06_and_stop_there(self):
        master, slave, _ = pair_at(END, D(2027, 6, 26))
        m = smove(master, slave)
        self.assertEqual((m.world, m.reason, m.may_advance, m.blocked), ("slave", "season_align", True, ""))

    def test_the_master_at_30_06_never_advances_while_the_slave_is_behind(self):
        for ds in (D(2027, 5, 20), D(2027, 6, 26), D(2027, 6, 29)):
            with self.subTest(ds=ds):
                master, slave, _ = pair_at(END, ds)
                m = smove(master, slave)
                self.assertEqual(m.world, "slave")
                self.assertNotEqual(m.reason, "master_catches_up")

    def test_slave_lives_28_06_itself(self):
        master, slave, _ = pair_at(D(2027, 6, 26), D(2027, 6, 26))
        m = smove(master, slave)
        self.assertEqual((m.world, m.reason, m.data, m.may_advance, m.blocked),
                         ("slave", "boundary", (D(2027, 6, 28),), True, ""))
        master, slave, _ = pair_at(D(2027, 6, 28), D(2027, 6, 28))
        self.assertEqual(smove(master, slave).data, (D(2027, 6, 28),))        # the day itself
        master, slave, _ = pair_at(D(2027, 6, 29), D(2027, 6, 29))
        self.assertNotEqual(smove(master, slave).reason, "boundary")

    def test_sync_at_30_06_return_first(self):
        master, slave, digest = pair_at(END, END)
        for stale in (None, "old"):
            with self.subTest(digest=stale):
                m = smove(master, slave, stale, base_date=D(2027, 6, 29))
                self.assertEqual((m.world, m.reason, m.may_advance, m.blocked),
                                 ("master", "season_sync", False, ""))

    def test_sync_at_30_06_transplant_second(self):
        master, slave, digest = pair_at(END, END)
        for base_date in (D(2027, 6, 29), None):
            with self.subTest(base_date=base_date):
                m = smove(master, slave, digest, base_date=base_date)
                self.assertEqual((m.world, m.reason, m.may_advance, m.blocked),
                                 ("slave", "season_sync", False, ""))

    def test_master_changes_after_the_sync_at_30_06(self):
        master, slave, digest = pair_at(END, END)
        for switch in (False, True):
            with self.subTest(season_change=switch):
                m = smove(master, slave, digest, base_date=END, season_change=switch)
                self.assertEqual((m.world, m.reason, m.may_advance, m.blocked),
                                 ("master", "season_master_change", True, ""))

    def test_a_stale_digest_at_30_06_goes_back_to_the_return_even_with_the_base_of_the_day(self):
        master, slave, _ = pair_at(END, END)
        m = smove(master, slave, "old", base_date=END)
        self.assertEqual((m.world, m.reason), ("master", "season_sync"))

    def test_the_30_06_sync_uses_the_bases_own_date(self):
        master, slave, digest = pair_at(END, END)
        base = bytearray(slave)
        syncfake.set_date(base, END)
        self.assertEqual(smove(master, slave, digest, base=bytes(base)).reason, "season_master_change")
        syncfake.set_date(base, D(2027, 6, 29))
        self.assertEqual(smove(master, slave, digest, base=bytes(base)).reason, "season_sync")

    def test_unreturned_b_match_keeps_season_end(self):
        """A match of B the master's AI played that the slave did not: row 1 first."""
        master, slave, digest = pair_at(END, END)
        G.cup((master, slave), G.B_CUP, D(2027, 6, 10), B, G.C)
        G.loop.play(master, G.B_CUP, 1, 0)
        m = smove(master, slave, digest, base_date=END)
        self.assertEqual((m.blocked, m.data), ("master_played_b", (G.B_CUP,)))

    def test_deals_come_before_the_30_06_rows(self):
        master, slave, digest = pair_at(END, END)
        m = G.dmove(master, slave, digest, [G.dl(4, date=END)])
        self.assertEqual((m.world, m.reason), ("master", "deal_to_write"))

    def test_the_slave_waiting_at_30_06_lets_the_master_catch_up(self):
        master, slave, digest = pair_at(D(2027, 6, 1), END)
        m = smove(master, slave, digest)
        self.assertEqual((m.world, m.reason, m.blocked), ("master", "master_catches_up", ""))
        self.assertTrue(m.may_advance)

    def test_a_master_stop_after_30_06_never_blocks_before_30_06_itself(self):
        master, slave, _ = pair_at(D(2027, 6, 1), D(2027, 6, 1))
        syncfake.put_agenda(master, 0, layout.AGENDA_KIND_STOP, D(2027, 7, 3))
        self.assertEqual(turns.next_stop(bytes(master)), END)      # the fixed 30/06 comes first
        # a stop after 30/06 only exists when 30/06 is today: nothing to block before it
        self.assertEqual(smove(master, slave).blocked, "")

    def test_slave_may_reach_30_06_but_not_pass_it(self):
        """P10 (10): the slave's next stop on 30/06 is allowed; after 30/06 is season_end."""
        final = D(2027, 5, 23)
        master, slave, _ = pair_at(final, final)
        G.cup((master, slave), G.B_CUP, final, B, G.C)
        G.loop.play(slave, G.B_CUP, 1, 0)
        syncfake.put_agenda(master, 0, layout.AGENDA_KIND_STOP, D(2027, 6, 1))
        self.assertEqual(turns.next_stop(bytes(slave)), END)
        m = smove(master, slave)
        self.assertEqual((m.world, m.reason, m.blocked), ("slave", "cup_day", ""))

    def test_the_26_06_line_is_not_in_the_30_06_reasons_any_more(self):
        """T12 review S5: the line goes with the dates (`with_sacking_advice`), not with the reasons."""
        master, slave, digest = pair_at(END, D(2027, 6, 26))
        self.assertNotIn("filmato del 26/06", synctext.reason(smove(master, slave), N))
        for reason in ("season_sync", "season_align"):
            self.assertNotIn("filmato del 26/06", synctext.reason(giro.Move("master", reason, False, None, None), N))


class SeasonChangeRowsTest(unittest.TestCase):
    """Rows 3a-3c: the worlds at the season change (they come before every comparison)."""

    def test_the_master_changed_before_the_30_06_sync_is_a_stop(self):
        """T12 review S3 (plan: the sync is the precondition of the master's change): a base not
        dated 30/06, a stale or missing digest, or no base at all: `season_unsynced`, whatever the
        switch says."""
        master, slave, digest = pair_at(MEET, END)
        cases = (("base 29/06", digest, D(2027, 6, 29)),
                 ("stale digest", "old", END), ("no digest", None, END))
        for switch in (False, True):
            for what, dig, base_date in cases:
                with self.subTest(what=what, season_change=switch):
                    m = smove(master, slave, dig, base_date=base_date, season_change=switch)
                    self.assertEqual((m.world, m.blocked, m.may_advance), ("master", "season_unsynced", False))

    def test_the_master_changed_with_no_base_date_says_so_not_unsynced(self):
        """T12 re-check minor 4 (ii): with the base date lost (a restore, the base file gone) the cause
        is not known, so the stop is `season_base_unknown`, never the claim that the return was missed."""
        master, slave, digest = pair_at(MEET, END)
        for switch in (False, True):
            with self.subTest(season_change=switch):
                m = smove(master, slave, digest, base_date=None, season_change=switch)
                self.assertEqual((m.world, m.blocked, m.may_advance), ("master", "season_base_unknown", False))

    def test_the_synced_pair_goes_on_to_the_change(self):
        master, slave, digest = pair_at(MEET, END)
        self.assertEqual(smove(master, slave, digest, base_date=END, season_change=True).reason,
                         "season_slave_change")
        self.assertEqual(smove(master, slave, digest, base_date=END).blocked, "season_change_unproven")

    def test_the_sync_check_reads_the_base_block_date_too(self):
        master, slave, digest = pair_at(MEET, END)
        base = bytearray(slave)
        syncfake.set_date(base, D(2027, 6, 29))
        self.assertEqual(smove(master, slave, digest, base=bytes(base)).blocked, "season_unsynced")
        syncfake.set_date(base, END)
        self.assertEqual(smove(master, slave, digest, base=bytes(base)).blocked, "season_change_unproven")

    def test_a_master_past_the_meeting_is_named_before_the_missing_sync(self):
        master, slave, digest = pair_at(D(2027, 7, 5), END)
        self.assertEqual(smove(master, slave, "old", base_date=None).blocked, "season_master_past_meeting")

    def test_unproven_after_the_masters_change_tells_the_master_to_stay(self):
        """T12 review M4: the stop of row 3a carries data that tells it from row 3c's."""
        master, slave, digest = pair_at(MEET, END)
        a = smove(master, slave, digest, base_date=END)
        self.assertEqual((a.blocked, a.data), ("season_change_unproven", ("master",)))
        text = synctext.blocked(a.blocked, N, a.data)
        self.assertIn("nella master non avanzare oltre il 01/07", text)
        master, slave, digest = pair_at(MEET, MEET)
        c = smove(master, slave, digest, base_date=END)
        self.assertEqual((c.blocked, c.data), ("season_change_unproven", ()))
        self.assertNotIn("nella master non avanzare", synctext.blocked(c.blocked, N, c.data))
        self.assertIn("nella slave non premere «Stagione successiva»", synctext.blocked(c.blocked, N, c.data))
        self.assertIn("nella slave non premere «Stagione successiva»", text)

    def test_season_unsynced_text(self):
        text = synctext.blocked("season_unsynced", N)
        self.assertIn("«Ripristina»", text)
        self.assertIn("passaggio del 30/06", text)
        self.assertNotIn("Dettaglio tecnico", text)
        self.assertNotIn("Recupera slot", text)

    def test_the_window_shows_the_season_sync_text_when_a_step_is_due(self):
        """T12 review S3: `season_sync` is a press reason, so the generic sentence does not hide
        «Non premere «Stagione successiva»» while a step is due."""
        self.assertIn("season_sync", synctext.PRESS_REASONS)
        text = synctext.reason(giro.Move("master", "season_sync", False, None, None), N)
        self.assertIn("Non premere «Stagione successiva»", text)

    def test_master_past_its_change_blocks_while_unproven(self):
        master, slave, digest = pair_at(MEET, END)
        m = smove(master, slave, digest, base_date=END)
        self.assertEqual((m.blocked, m.may_advance), ("season_change_unproven", False))
        m = smove(master, slave, digest, base_date=END, season_change=False)
        self.assertEqual(m.blocked, "season_change_unproven")

    def test_the_switch_default_is_proven_season_change(self):
        from dualml.sync import proven
        master, slave, digest = pair_at(MEET, END)
        with mock.patch.object(proven, "SEASON_CHANGE", True):
            self.assertEqual(smove(master, slave, digest, base_date=END).reason, "season_slave_change")
        with mock.patch.object(proven, "SEASON_CHANGE", False):
            self.assertEqual(smove(master, slave, digest, base_date=END).blocked, "season_change_unproven")

    def test_master_past_its_change_sends_the_slave_when_proven(self):
        master, slave, digest = pair_at(MEET, END)
        m = smove(master, slave, digest, base_date=END, season_change=True)
        self.assertEqual((m.world, m.reason, m.data, m.may_advance, m.blocked),
                         ("slave", "season_slave_change", (MEET,), True, ""))

    def test_master_changed_before_the_slave_reached_30_06_is_a_stop(self):
        for ds in (D(2027, 6, 20), D(2027, 6, 29), D(2027, 3, 1)):
            with self.subTest(ds=ds):
                master, slave, digest = pair_at(MEET, ds)
                m = smove(master, slave, digest, season_change=True)
                self.assertEqual((m.blocked, m.may_advance), ("season_skipped_change", False))

    def test_slave_changed_first_is_a_stop(self):
        master, slave, digest = pair_at(END, MEET)
        m = smove(master, slave, digest, base_date=END, season_change=True)
        self.assertEqual((m.blocked, m.may_advance), ("season_order", False))

    def test_master_past_01_07_is_a_stop(self):
        for dm in (D(2027, 7, 2), D(2027, 7, 10), D(2027, 8, 23)):
            for switch in (False, True):
                with self.subTest(dm=dm, switch=switch):
                    master, slave, digest = pair_at(dm, END)
                    m = smove(master, slave, digest, base_date=END, season_change=switch)
                    self.assertEqual((m.blocked, m.data), ("season_master_past_meeting", (dm,)))

    def test_slave_past_01_07_is_a_stop(self):
        master, slave, digest = pair_at(MEET, D(2027, 7, 5))
        m = smove(master, slave, digest, base_date=END, season_change=True)
        self.assertEqual((m.blocked, m.data), ("season_past_meeting", ("slave",)))

    def test_both_past_01_07_name_both(self):
        master, slave, digest = pair_at(D(2027, 7, 10), D(2027, 7, 10))
        m = smove(master, slave, digest, base_date=END, season_change=True)
        self.assertEqual((m.blocked, m.data), ("season_past_meeting", ("master", "slave")))

    def test_master_alone_past_01_07_after_both_changed_names_the_master(self):
        master, slave, digest = pair_at(D(2027, 7, 2), MEET)
        m = smove(master, slave, digest, base_date=END, season_change=True)
        self.assertEqual((m.blocked, m.data), ("season_past_meeting", ("master",)))

    def test_both_at_01_07_ask_the_season_transplant(self):
        master, slave, digest = pair_at(MEET, MEET)
        base = base_at(slave, END)
        m = smove(master, slave, digest, base=base, base_date=END, season_change=True)
        self.assertEqual((m.world, m.reason, m.may_advance, m.blocked), ("slave", "season_transplant", False, ""))
        m = smove(master, slave, digest, base=base, base_date=END, season_change=False)
        self.assertEqual((m.blocked, m.may_advance), ("season_change_unproven", False))

    def test_a_base_of_the_new_season_is_no_transplant(self):
        """Rows are normal after the season transplant (the base is the season block, 01/07)."""
        master, slave, digest = pair_at(D(2027, 7, 10), D(2027, 7, 10))
        for base_date in (MEET, D(2027, 7, 10)):          # no base at all: `BaseUnknownTest`
            with self.subTest(base_date=base_date):
                m = smove(master, slave, digest, base_date=base_date, season_change=True)
                self.assertEqual(m.blocked, "", m)
                self.assertNotIn(m.reason, ("season_transplant", "season_align", "season_sync"))

    def test_season_rows_come_before_the_match_comparisons(self):
        """A record played in the master and unplayed in the slave across a change means nothing."""
        master, slave, digest = pair_at(MEET, END)
        G.unplay(master, G.B_LEAGUE[-1])
        G.loop.play(slave, G.B_LEAGUE[-1], 1, 0)
        G.unplay(slave, G.B_LEAGUE[-1])
        G.loop.play(master, G.B_LEAGUE[-1], 1, 0)
        m = smove(master, slave, digest, base_date=END, season_change=True)
        self.assertEqual((m.world, m.reason, m.blocked), ("slave", "season_slave_change", ""))

    def test_base_date_comes_from_the_base_block(self):
        master, slave, digest = pair_at(MEET, MEET)
        base = bytearray(slave)
        syncfake.set_date(base, END)
        a = smove(master, slave, digest, base=bytes(base), season_change=True)
        b = smove(master, slave, digest, base=bytes(base), base_date=END, season_change=True)
        self.assertEqual(a, b)
        self.assertEqual(a.reason, "season_transplant")
        # an explicit base_date wins over the base block's
        c = smove(master, slave, digest, base=bytes(base), base_date=MEET, season_change=True)
        self.assertNotEqual(c.reason, "season_transplant")

    def test_sacked_still_comes_first_at_the_change(self):
        master, slave, digest = pair_at(MEET, END)
        mark_sacked(master)
        self.assertEqual(smove(master, slave, digest, base_date=END, season_change=True).blocked, "sacked")

    def test_the_steps_write_nothing_in_a_season_state(self):
        for dm, ds in ((MEET, END), (END, MEET), (MEET, D(2027, 6, 20)), (D(2027, 7, 5), END)):
            with self.subTest(dm=dm, ds=ds):
                master, slave, digest = pair_at(dm, ds)
                for step in (steps.master_step(bytes(master), bytes(slave), A, B, None),
                             steps.slave_step(bytes(master), bytes(slave), A, B, digest)):
                    self.assertEqual((step.recipe, step.block), (steps.NONE, None))
                    self.assertNotEqual(step.verdict.kind, gate.ASK)

    def test_the_slave_behind_the_master_at_30_06_is_not_jumped(self):
        master, slave, digest = pair_at(END, D(2027, 6, 26))
        step = steps.slave_step(bytes(master), bytes(slave), A, B, digest)
        self.assertEqual((step.recipe, step.block, step.verdict.findings), (steps.NONE, None, ()))


class MasterLeagueLegTest(unittest.TestCase):
    """Row 3f: after the verified season write of a different-league pair, the master's league
    is not yet the slave's: the master leg first, never over a later master."""

    def test_the_synthetic_pair_has_equal_leagues(self):
        master, slave, _ = pair_at(MEET, MEET)
        self.assertTrue(season.league_equal(bytes(master), bytes(slave), B))

    def swapped(self, master):
        """A copy of `master` whose league L differs from the slave's (one fixture's clubs swapped)."""
        league = matches.league_of(bytes(master), B)
        md = matches.league_matchdays(bytes(master), league)[0]
        syncfake.put_matchday(master, md.off, league, 1,
                              [(md.fixtures[0].number, md.fixtures[0].away, md.fixtures[0].home)]
                              + [(f.number, f.home, f.away) for f in md.fixtures[1:]])
        return master

    def test_master_league_leg_before_any_advance(self):
        master, slave, digest = pair_at(MEET, MEET)
        self.swapped(master)
        self.assertFalse(season.league_equal(bytes(master), bytes(slave), B))
        m = smove(master, slave, digest, base_date=MEET, season_change=True)
        self.assertEqual((m.world, m.reason, m.may_advance, m.blocked),
                         ("master", "season_master_league", False, ""))

    def test_m2_the_master_leg_is_never_offered_with_the_switch_off(self):
        """T14 fix round, m2: a test pair after a season write, the switch off and no flag: the stop
        `season_change_unproven` (as row 3c), never the master leg and never the moved-master stop."""
        for dm in (MEET, D(2027, 7, 16)):
            master, slave, digest = pair_at(dm, MEET)
            self.swapped(master)
            for switch in (False, None):
                with self.subTest(dm=dm, switch=switch):
                    m = smove(master, slave, digest, base_date=MEET, season_change=switch)
                    self.assertEqual((m.world, m.reason, m.may_advance, m.blocked),
                                     ("master", "", False, "season_change_unproven"))

    def test_equal_leagues_make_the_rows_normal(self):
        master, slave, digest = pair_at(MEET, MEET)
        m = smove(master, slave, digest, base_date=MEET, season_change=True)
        self.assertNotEqual(m.reason, "season_master_league")
        self.assertEqual(m.blocked, "")

    def test_master_leg_refused_past_01_07(self):
        for dm in (D(2027, 7, 16), D(2027, 8, 23)):
            with self.subTest(dm=dm):
                master, slave, digest = pair_at(dm, MEET)
                self.swapped(master)
                if dm == D(2027, 8, 23):        # md1 already played in the master
                    G.loop.play(master, G.B_LEAGUE[0], 1, 0)
                m = smove(master, slave, digest, base_date=MEET, season_change=True)
                self.assertEqual((m.blocked, m.may_advance), ("season_master_moved", False))

    def test_the_master_leg_check_needs_the_base_of_the_meeting(self):
        """3f only follows the verified season write: the base is the season block of 01/07."""
        master, slave, digest = pair_at(MEET, MEET)
        self.swapped(master)
        self.assertNotEqual(smove(master, slave, digest, base_date=D(2027, 7, 5), season_change=True).reason,
                            "season_master_league")

    def test_same_league_has_no_master_leg(self):
        from tests import test_sync_same_league as same
        master, slave = same.same_league_pair()
        master, slave = bytearray(master), bytearray(slave)
        syncfake.set_date(master, MEET)
        syncfake.set_date(slave, MEET)
        a, b = same.A, same.B
        m = giro.next_move(bytes(master), bytes(slave), a, b, None, base_date=MEET, season_change=True)
        self.assertNotIn(m.reason, ("season_master_league",))
        self.assertNotEqual(m.blocked, "season_master_moved")

    def test_the_slave_may_have_moved_between_the_legs(self):
        """Not detected by 3f: it reads the base's date, not the live slave's (inferred harmless)."""
        master, slave, digest = pair_at(MEET, D(2027, 7, 3))
        self.swapped(master)
        m = smove(master, slave, digest, base_date=MEET, season_change=True)
        self.assertEqual((m.reason, m.blocked), ("season_master_league", ""))


class StepsHoldTest(unittest.TestCase):
    """T12 review S2: the steps write nothing in rows 3c and 3f, with the base the rows read, and
    a sacked master stops them as a sacked slave does."""

    @staticmethod
    def base_at(slave, day):
        base = bytearray(slave)
        syncfake.set_date(base, day)
        return bytes(base)

    def hold(self, master, slave, digest, base, **kw):
        for step in (steps.master_step(bytes(master), bytes(slave), A, B, base, **kw),
                     steps.slave_step(bytes(master), bytes(slave), A, B, digest, base, **kw)):
            self.assertEqual((step.recipe, step.block), (steps.NONE, None))
            self.assertNotEqual(step.verdict.kind, gate.ASK)

    def test_3c_both_at_01_07_with_the_base_of_30_06(self):
        master, slave, digest = pair_at(MEET, MEET)
        self.hold(master, slave, digest, self.base_at(slave, END))

    def test_3c_past_the_meeting_where_only_the_base_tells_it(self):
        """Late in the summer an unknown base is no stop (rows normal); the base of 30/06 makes the
        worlds past the meeting: the steps must be given it (the mutant that drops it writes)."""
        master, slave, digest = pair_at(D(2027, 8, 23), D(2027, 8, 23))
        base = self.base_at(slave, END)
        self.assertEqual(smove(master, slave, digest, base=base).blocked, "season_past_meeting")
        self.assertNotEqual(smove(master, slave, digest).blocked, "season_past_meeting")
        self.hold(master, slave, digest, base)

    def test_3f_the_master_league_after_the_season_write(self):
        master, slave, digest = pair_at(MEET, MEET)
        MasterLeagueLegTest.swapped(None, master)
        self.hold(master, slave, digest, self.base_at(slave, MEET))

    def test_3f_the_master_moved_past_the_meeting(self):
        master, slave, digest = pair_at(D(2027, 8, 23), D(2027, 8, 23))
        MasterLeagueLegTest.swapped(None, master)
        G.loop.play(master, G.B_LEAGUE[0], 1, 0)
        base = self.base_at(slave, MEET)
        self.assertEqual(smove(master, slave, digest, base=base, season_change=True).blocked, "season_master_moved")
        self.assertEqual(smove(master, slave, digest, base=base, season_change=False).blocked,
                         "season_change_unproven")                       # T14 fix round, m2
        self.assertIsNone(giro.season_move(bytes(master), bytes(slave), A, B), "no base: no row")
        self.hold(master, slave, digest, base)

    def test_a_sacked_master_stops_both_steps(self):
        master, slave, digest = pair_at(D(2026, 10, 10), D(2026, 10, 10))
        mark_sacked(master)
        for step in (steps.master_step(bytes(master), bytes(slave), A, B),
                     steps.slave_step(bytes(master), bytes(slave), A, B, digest)):
            self.assertEqual((step.block, step.verdict.kind), (None, gate.STOP))
            self.assertEqual([(f.code, f.data) for f in step.verdict.findings], [("sacked", ("master",))])

    def test_a_sacked_slave_is_named_before_a_sacked_master(self):
        master, slave, digest = pair_at(D(2026, 10, 10), D(2026, 10, 10))
        mark_sacked(master)
        mark_sacked(slave)
        self.assertEqual(steps.master_step(bytes(master), bytes(slave), A, B).verdict.findings[0].data, ("slave",))


class SackingAdviceTest(unittest.TestCase):
    """T12 review S5: the advice line shows when a world is on 26/06 and up to the change."""
    LINE = synctext.SACKING_ADVICE_26_06

    def test_a_world_on_26_06_or_27_06_gets_the_line(self):
        for day in (D(2027, 6, 26), D(2027, 6, 27)):
            for dm, ds in ((day, D(2027, 5, 1)), (D(2027, 5, 1), day)):
                with self.subTest(dm=dm, ds=ds):
                    self.assertEqual(synctext.with_sacking_advice("Avanza.", dm, ds), "Avanza. " + self.LINE)

    def test_no_line_before_26_06_or_once_28_06_is_reached(self):
        """T12 re-check minor 3: on 28/06 and after, with no sacking, the line would be stale."""
        for dm, ds in ((D(2027, 6, 25), D(2027, 6, 25)), (D(2027, 6, 28), D(2027, 6, 29)), (END, END),
                       (MEET, MEET), (D(2027, 10, 10), D(2027, 10, 10)),
                       (D(2026, 8, 1), D(2026, 12, 20))):
            with self.subTest(dm=dm, ds=ds):
                self.assertEqual(synctext.with_sacking_advice("Avanza.", dm, ds), "Avanza.")

    def test_no_second_line_and_none_without_a_text(self):
        day = D(2027, 6, 27)
        once = synctext.with_sacking_advice("Avanza.", day, day)
        self.assertEqual(synctext.with_sacking_advice(once, day, day), once)
        self.assertEqual(synctext.with_sacking_advice("", day, day), self.LINE)

    @needs20("0724_20270626_s", "0699_20270626_s")
    def test_on_the_real_pair_at_26_06_the_move_text_gets_the_line(self):
        master, slave = dump20("0724_20270626_s"), dump20("0699_20270626_s")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        m = giro.next_move(master, slave, a, b, None)
        self.assertEqual((m.reason, m.data), ("boundary", (D(2027, 6, 28),)))
        text = synctext.with_sacking_advice(synctext.reason(m, N), blockmap.current_date(master),
                                            blockmap.current_date(slave))
        self.assertTrue(text.endswith(self.LINE))


class SeasonTextsTest(unittest.TestCase):
    """The Italian texts of the season rows (DRAFT, on the owner's reading list)."""

    def test_every_season_stop_and_reason_has_a_text(self):
        for code, data in (("season_change_unproven", ()), ("season_skipped_change", (MEET, END)),
                           ("season_order", ()), ("season_master_past_meeting", (MEET,)),
                           ("season_past_meeting", ("master",)), ("season_master_moved", (MEET,))):
            for version in (None, 14):
                text = synctext.blocked(code, N, data, version)
                with self.subTest(code=code, version=version):
                    self.assertTrue(text)
                    self.assertNotIn("Dettaglio tecnico", text)
                    self.assertNotIn("Recupera slot", text)
        for reason in ("season_sync", "season_align", "season_master_change", "season_slave_change",
                       "season_transplant", "season_master_league"):
            text = synctext.reason(giro.Move("master", reason, True, None, None, "", (MEET,)), N)
            self.assertTrue(text)
            self.assertNotIn("Dettaglio tecnico", text, reason)

    def test_the_texts_the_plan_gives_word_for_word(self):
        self.assertEqual(synctext.blocked("season_order", N),
                         "La slave è passata alla nuova stagione prima della master: questo ordine non è "
                         "mai stato provato. Nessuna scrittura: ripristina con «Ripristina» l'ultima copia "
                         "della slave del 30/06.")
        self.assertTrue(synctext.blocked("season_skipped_change", N).startswith(
            "La master è passata alla nuova stagione mentre la slave non era al 30/06"))
        self.assertIn("nella slave non premere «Stagione successiva»", synctext.blocked("season_change_unproven", N))
        self.assertEqual(synctext.reason(giro.Move("master", "season_transplant", False, None, None), N),
                         "Cambio stagione: con la slave caricata premi «Esegui passaggio», così Benevento riceve il "
                         "mondo della nuova stagione della master. Non premere «Stagione successiva».")
        self.assertEqual(synctext.reason(giro.Move("master", "season_master_league", False, None, None), N),
                         "Con la master caricata, senza farla avanzare, premi «Esegui passaggio»: DualML scrive "
                         "nella master il calendario del campionato di Benevento nell'ordine della slave.")

    def test_restore_texts_name_the_copy_by_number_and_say_ripristina_for_both_slots(self):
        for code, data in (("season_master_past_meeting", (MEET,)), ("season_past_meeting", ("slave",)),
                           ("season_master_moved", (MEET,))):
            with self.subTest(code=code):
                with_n = synctext.blocked(code, N, data, 14)
                self.assertIn("la copia n. 14 (i due slot insieme)", with_n)
                self.assertIn("«Ripristina»", with_n)
                fallback = synctext.blocked(code, N, data, None)
                self.assertNotIn("n. ", fallback)
                self.assertIn("la copia fatta dopo il passaggio del 30/06 (i due slot insieme)", fallback)

    def test_the_30_06_copy_is_named_by_its_number(self):
        """T12 review S4: the copy recorded with the 30/06 base entry (the last one made before the
        passage's write) stands in for «la copia fatta dopo il passaggio del 30/06»."""
        for code, data, tail in (
                ("season_master_past_meeting", (MEET,), "poi rifai il passaggio del 30/06 e il cambio della master"),
                ("season_past_meeting", ("slave",), "poi rifai il passaggio del 30/06 e i due cambi di stagione")):
            with self.subTest(code=code):
                text = synctext.blocked(code, N, data, None, 9)
                self.assertIn("la copia n. 9 (i due slot insieme, l'ultima fatta prima del passaggio "
                              "del 30/06)", text)
                self.assertIn(tail, text)
                self.assertIn("«Ripristina»", text)
                self.assertNotIn("Recupera slot", text)
                self.assertNotIn("la copia fatta dopo il passaggio", text)
                # an exact copy (T14) still wins
                self.assertIn("la copia n. 4 (i due slot insieme)", synctext.blocked(code, N, data, 4, 9))
        for code in ("season_master_moved", "season_order", "season_skipped_change"):
            self.assertEqual(synctext.blocked(code, N, (MEET,), None, 9), synctext.blocked(code, N, (MEET,), None))

    def test_past_meeting_names_the_world(self):
        self.assertTrue(synctext.blocked("season_past_meeting", N, ("master",)).startswith("La master è andata"))
        self.assertTrue(synctext.blocked("season_past_meeting", N, ("slave",)).startswith("La slave è andata"))
        self.assertTrue(synctext.blocked("season_past_meeting", N, ("master", "slave")).startswith(
            "La master e la slave sono andate"))

    def test_master_moved_text_names_the_slaves_club(self):
        self.assertIn("calendario di Benevento", synctext.blocked("season_master_moved", N, (MEET,), 3))

    def test_the_26_06_advice_is_the_plans_sentence(self):
        self.assertEqual(synctext.SACKING_ADVICE_26_06,
                         "Se il filmato del 26/06 parla del tuo curriculum, il 28/06 l'allenatore viene "
                         "esonerato e la coppia finisce. In quel mondo, a campionato finito, non c'è più "
                         "niente da fare.")


class FakeStore:
    """The part of `backups.BackupStore` that `season.find_copy` reads."""

    def __init__(self, copies):
        self.copies = copies             # {number: ({name: sha}, incomplete)}

    def list(self):
        import types
        return [types.SimpleNamespace(number=n, incomplete=inc) for n, (_, inc) in self.copies.items()]

    def hashes(self, number):
        return self.copies[number][0]


class CopyFinderTest(unittest.TestCase):
    NAME = "master.sav"

    def store(self):
        return FakeStore({
            3: ({self.NAME: "h30", "slave.sav": "s30"}, False),     # the 30/06 passage
            5: ({self.NAME: "h01", "slave.sav": "s30"}, False),     # master saved at 01/07
            6: ({self.NAME: "h01", "slave.sav": "s01"}, False),     # slave saved after DualML's write
            7: ({self.NAME: "h09", "slave.sav": "s01"}, False),     # the master went on
            8: ({self.NAME: "h01", "slave.sav": "s01"}, True),      # incomplete
        })

    def test_master_moved_names_the_copy_number(self):
        """The newest complete copy after the base entry whose master file still has the
        01/07 photograph's hash."""
        self.assertEqual(season.find_copy(self.store(), self.NAME, "h01", after=5), 6)
        self.assertEqual(season.find_copy(self.store(), self.NAME, "h01"), 6)
        text = synctext.blocked("season_master_moved", N, (MEET,), season.find_copy(self.store(), self.NAME, "h01", 5))
        self.assertIn("la copia n. 6", text)

    def test_master_moved_fallback_when_no_copy(self):
        self.assertIsNone(season.find_copy(self.store(), self.NAME, "h01", after=6))
        self.assertIsNone(season.find_copy(self.store(), self.NAME, "nope"))
        text = synctext.blocked("season_master_moved", N, (MEET,), season.find_copy(self.store(), self.NAME, "nope"))
        self.assertNotIn("n. ", text)
        self.assertIn("la copia fatta dopo il passaggio del 30/06", text)

    def test_the_hash_is_checked_never_the_newest_copy_taken(self):
        self.assertNotEqual(season.find_copy(self.store(), self.NAME, "h01"), 8)    # the newest, incomplete
        self.assertNotEqual(season.find_copy(self.store(), self.NAME, "h01"), 7)    # newer, other hash

    def test_full_restore_of_the_named_copy_keeps_the_base(self):
        """`pair.after_restore`: the base after a full restore is the entry with the greatest
        version below the copy: the copy saved after DualML's season write (6) keeps the base
        recorded at the copy before the write (5); a copy older than the write drops it."""
        from dualml import pair
        p = pair.Pair(base_sha256="season", bases=((2, "older"), (5, "season")))
        kept = pair.after_restore(p, version=6, newest=8)
        self.assertEqual(kept.base_sha256, "season")
        dropped = pair.after_restore(p, version=5, newest=8)
        self.assertEqual(dropped.base_sha256, "older")
        self.assertIsNone(pair.after_restore(p, version=2, newest=8).base_sha256)


class MayRuleTest(unittest.TestCase):
    """Design sec 5.4, second bullet: no world passes a league match of B the other lacks."""

    def pair(self):
        day = D(2027, 5, 10)
        master, slave = G.at(day, day, {G.B_LEAGUE[-1]: D(2027, 5, 15)})
        for block in (master, slave):
            G.unplay(block, G.B_LEAGUE[-1])
        return master, slave

    def test_may_rule_master_never_passes_an_unreturned_league_match_in_may(self):
        master, slave = self.pair()
        G.loop.play(slave, G.B_LEAGUE[-1], 1, 0)
        syncfake.put_agenda(master, 0, layout.AGENDA_KIND_STOP, D(2027, 5, 20))
        syncfake.put_agenda(slave, 0, layout.AGENDA_KIND_STOP, D(2027, 5, 20))
        m = smove(master, slave, G.digest_of(slave))
        self.assertFalse(m.world == "master" and m.may_advance, m)

    def test_may_rule_slave_never_jumps_over_a_b_match_in_may(self):
        master, slave = self.pair()
        syncfake.put_agenda(master, 0, layout.AGENDA_KIND_STOP, D(2027, 5, 20))
        m = smove(master, slave, G.digest_of(slave))
        self.assertEqual((m.world, m.reason), ("slave", "b_match_first"))


class GateTest(unittest.TestCase):
    def test_28_06_is_a_lived_day(self):
        from dualml.sync import gate as g
        self.assertEqual(g.lived_day_crossed(D(2027, 6, 26), D(2027, 6, 30)), D(2027, 6, 28))
        self.assertEqual(g.lived_day_crossed(D(2027, 6, 28), D(2027, 6, 29)), D(2027, 6, 28))
        self.assertIsNone(g.lived_day_crossed(D(2027, 6, 29), D(2027, 6, 30)))
        self.assertIn((6, 28), layout.PERIOD_LAST_DAYS)


class JumpOnto28Test(unittest.TestCase):
    """T12 review S6: 28/06 acts on arrival (the sacked bit appears when the world reaches the
    day, dumps 0699 -> 0700), so a jump that ENDS on it skips the slave's own arrival."""

    def test_a_jump_ending_on_28_06_is_refused(self):
        for ds in (D(2027, 6, 26), D(2027, 6, 23), D(2027, 6, 27)):
            with self.subTest(ds=ds):
                master, slave = G.at(D(2027, 6, 28), ds)
                found = gate._check_jump(bytes(master), bytes(slave), 2)
                self.assertEqual([(f.code, f.kind, f.data) for f in found],
                                 [("jump_across", gate.STOP, (D(2027, 6, 28),))])

    def test_the_slave_step_writes_nothing_for_it(self):
        master, slave = G.at(D(2027, 6, 28), D(2027, 6, 26))
        step = steps.slave_step(bytes(master), bytes(slave), A, B, G.digest_of(slave))
        self.assertIsNone(step.block)
        self.assertNotIn(gate.ASK, [f.kind for f in step.verdict.findings])

    def test_other_jumps_are_asked_as_before(self):
        for dm, ds in ((D(2027, 6, 27), D(2027, 6, 26)), (D(2027, 6, 30), D(2027, 6, 29)),
                       (D(2027, 5, 10), D(2027, 5, 1))):
            with self.subTest(dm=dm, ds=ds):
                master, slave = G.at(dm, ds)
                found = gate._check_jump(bytes(master), bytes(slave), 1)
                self.assertEqual([f.code for f in found], ["jump", "jump_losses"])

    def test_a_jump_across_28_06_stays_the_same_stop(self):
        master, slave = G.at(D(2027, 6, 29), D(2027, 6, 26))
        self.assertEqual(gate._check_jump(bytes(master), bytes(slave), 3)[0].data, (D(2027, 6, 28),))


class RealSeasonRowsTest(unittest.TestCase):
    """Stage-20 (different leagues) and stage-17 (same league) dumps, in place."""

    @needs20("e_M_0701", "e_S_0701")
    def test_both_at_01_07_ask_the_transplant(self):
        master, slave = dump20("e_M_0701"), dump20("e_S_0701")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        base = base_at(slave, END)
        m = giro.next_move(master, slave, a, b, None, base=base, base_date=END, season_change=True)
        self.assertEqual((m.world, m.reason, m.may_advance, m.blocked), ("slave", "season_transplant", False, ""))
        m = giro.next_move(master, slave, a, b, None, base=base, base_date=END, season_change=False)
        self.assertEqual(m.blocked, "season_change_unproven")

    @needs20("e_M_first", "e_S_0701")
    def test_master_at_02_07_is_past_the_meeting_naming_the_master(self):
        master, slave = dump20("e_M_first"), dump20("e_S_0701")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        self.assertEqual(blockmap.current_date(master), D(2027, 7, 2))
        m = giro.next_move(master, slave, a, b, None, base_date=END, season_change=True)
        self.assertEqual((m.blocked, m.data), ("season_past_meeting", ("master",)))

    @needs20("e_M_first", "e_S_0630_tab")
    def test_master_past_the_meeting_with_the_slave_at_30_06(self):
        master, slave = dump20("e_M_first"), dump20("e_S_0630_tab")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        for switch in (False, True):
            m = giro.next_move(master, slave, a, b, None, base_date=END, season_change=switch)
            self.assertEqual(m.blocked, "season_master_past_meeting")

    @needs20("e_M_0701", "e_S_0630_tab")
    def test_master_at_01_07_sends_the_slave(self):
        master, slave = dump20("e_M_0701"), dump20("e_S_0630_tab")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        digest = overlay.club_digest(slave, b)
        m = giro.next_move(master, slave, a, b, digest, base_date=END, season_change=True)
        self.assertEqual((m.world, m.reason, m.data), ("slave", "season_slave_change", (MEET,)))
        self.assertEqual(giro.next_move(master, slave, a, b, digest, base_date=END,
                                        season_change=False).blocked, "season_change_unproven")

    @needs20("f_M_0701_s1m_pre", "f_S_ssn_reload", "f_S_0701_ssn_written")
    def test_master_league_leg_on_the_real_pair(self):
        master, slave = dump20("f_M_0701_s1m_pre"), dump20("f_S_ssn_reload")
        base = dump20("f_S_0701_ssn_written")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        self.assertEqual(blockmap.current_date(base), MEET)
        m = giro.next_move(master, slave, a, b, None, base=base, season_change=True)
        self.assertEqual((m.world, m.reason, m.may_advance, m.blocked),
                         ("master", "season_master_league", False, ""))

    @needs20("f_M_0701_s1m_written", "f_S_ssn_reload", "f_S_0701_ssn_written")
    def test_master_league_written_makes_the_rows_normal(self):
        master, slave = dump20("f_M_0701_s1m_written"), dump20("f_S_ssn_reload")
        base = dump20("f_S_0701_ssn_written")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        self.assertTrue(season.league_equal(master, slave, b))
        m = giro.next_move(master, slave, a, b, None, base=base, season_change=True)
        self.assertNotEqual(m.reason, "season_master_league")
        self.assertEqual(m.blocked, "")

    @needs20("e_M_first", "e_S_0701")
    def test_master_leg_refused_when_the_real_master_has_moved(self):
        """The master at 02/07 (past the meeting) against the slave's 01/07 season block: its
        league is not the slave's yet, so the master leg is `season_master_moved`, no write."""
        master, slave = dump20("e_M_first"), dump20("e_S_0701")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        self.assertFalse(season.league_equal(master, slave, b))
        m = giro.next_move(master, slave, a, b, None, base_date=MEET, season_change=True)
        self.assertEqual((m.blocked, m.data, m.may_advance),
                         ("season_master_moved", (D(2027, 7, 2),), False))

    @needs20("e_M_0630", "e_S_0630_synced")
    def test_f1_kept_at_30_06_both_synced(self):
        """F1 kept at 30/06 (bit 0, no stop): both worlds at 30/06 with the base of the day:
        the master changes."""
        master, slave = dump20("e_M_0630"), dump20("e_S_0630_synced")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        digest = overlay.club_digest(slave, b)
        m = giro.next_move(master, slave, a, b, digest, base_date=END)
        self.assertEqual((m.world, m.reason, m.may_advance, m.blocked), ("master", "season_master_change", True, ""))
        m = giro.next_move(master, slave, a, b, digest, base_date=D(2027, 6, 29))
        self.assertEqual((m.world, m.reason), ("slave", "season_sync"))

    @needs20("0724_20270626_s", "0699_20270626_s")
    def test_26_06_on_the_real_pair_then_the_master_waits_at_30_06(self):
        """The 20c worlds on 26/06 (kept, flag clear): the slave lives 28/06; with the master at
        30/06 (its date set, nothing else touched) the slave walks to 30/06."""
        master, slave = dump20("0724_20270626_s"), dump20("0699_20270626_s")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        m = giro.next_move(master, slave, a, b, None)
        self.assertEqual((m.world, m.reason, m.data), ("slave", "boundary", (D(2027, 6, 28),)))
        later = bytearray(master)
        syncfake.set_date(later, END)
        m = giro.next_move(bytes(later), slave, a, b, None)
        self.assertEqual((m.world, m.reason, m.may_advance), ("slave", "season_align", True))

    def test_stage_17_same_league_both_at_10_07_is_past_the_meeting(self):
        master, slave = dump17("M_first_block"), dump17("S_first_block")
        if master is None or slave is None:
            self.skipTest("stage-17 dumps not available")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        m = giro.next_move(master, slave, a, b, None, base_date=END, season_change=True)
        self.assertEqual((m.blocked, m.data), ("season_past_meeting", ("master", "slave")))

    def test_stage_17_master_first_slave_at_30_06_is_master_past_the_meeting(self):
        master, slave = dump17("M_first_block"), dump17("S_0630_rl_block")
        if master is None or slave is None:
            self.skipTest("stage-17 dumps not available")
        a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
        m = giro.next_move(master, slave, a, b, None, base_date=END, season_change=True)
        self.assertEqual(m.blocked, "season_master_past_meeting")


class BaseUnknownTest(unittest.TestCase):
    """T12 review S1: with no base and no base date, the season rows cannot be told from the normal
    ones across the change: a named stop, nothing written, never a normal transplant."""
    BORN = D(2026, 8, 1)

    def test_both_at_01_07_with_no_base_is_a_named_stop(self):
        master, slave, digest = pair_at(MEET, MEET)
        for born in (self.BORN, None):
            with self.subTest(born_on=born):
                m = smove(master, slave, digest, born_on=born)
                self.assertEqual((m.world, m.blocked, m.may_advance), ("master", "season_base_unknown", False))

    def test_the_review_case_through_the_default_switch(self):
        master, slave, digest = pair_at(MEET, MEET)
        self.assertEqual(smove(master, slave, digest, season_change=False).blocked, "season_base_unknown")

    def test_a_world_a_few_days_into_the_new_season_is_stopped_too(self):
        for dm, ds in ((D(2027, 7, 5), D(2027, 7, 5)), (D(2027, 7, 20), MEET)):
            with self.subTest(dm=dm, ds=ds):
                master, slave, digest = pair_at(dm, ds)
                self.assertEqual(smove(master, slave, digest, born_on=self.BORN).blocked, "season_base_unknown")

    def test_a_known_date_decides_as_before(self):
        master, slave, digest = pair_at(MEET, MEET)
        base = base_at(slave, END)
        self.assertEqual(smove(master, slave, digest, base=base, base_date=END).blocked, "season_change_unproven")
        self.assertEqual(smove(master, slave, digest, base=base, base_date=END, season_change=True).reason,
                         "season_transplant")

    def test_the_birth_season_needs_no_base(self):
        """Both worlds in the season the pair was born in: no change can have happened."""
        master, slave, digest = pair_at(D(2026, 7, 5), D(2026, 7, 5))
        self.assertEqual(smove(master, slave, digest, born_on=D(2026, 7, 1)).blocked, "")
        master, slave, digest = pair_at(D(2026, 10, 10), D(2026, 10, 10))
        self.assertEqual(smove(master, slave, digest, born_on=self.BORN).blocked, "")

    def test_in_season_after_a_lost_base_is_not_stuck(self):
        """A base lost in the middle of the next season (a restore) stops nothing here."""
        master, slave, digest = pair_at(D(2027, 10, 10), D(2027, 10, 10))
        self.assertEqual(smove(master, slave, digest, born_on=self.BORN).blocked, "")

    def test_the_steps_write_nothing(self):
        master, slave, digest = pair_at(MEET, MEET)
        for born in (self.BORN, None):
            with self.subTest(born_on=born):
                for step in (steps.master_step(bytes(master), bytes(slave), A, B, None, born_on=born),
                             steps.slave_step(bytes(master), bytes(slave), A, B, digest, None, born_on=born)):
                    self.assertEqual((step.recipe, step.block), (steps.NONE, None))

    def test_the_steps_write_nothing_without_the_keyword_too(self):
        master, slave, digest = pair_at(MEET, MEET)
        step = steps.slave_step(bytes(master), bytes(slave), A, B, digest, None)
        self.assertEqual((step.recipe, step.block), (steps.NONE, None))

    def test_the_steps_take_the_known_date(self):
        """A step given the base date (the pair's, the base file being gone) holds in 3c, which
        the unknown base would have stopped before: both hold, nothing is written."""
        master, slave, digest = pair_at(MEET, MEET)
        for step in (steps.master_step(bytes(master), bytes(slave), A, B, None, base_date=END),
                     steps.slave_step(bytes(master), bytes(slave), A, B, digest, None, base_date=END)):
            self.assertEqual((step.recipe, step.block), (steps.NONE, None))

    def test_next_move_hands_the_keywords_to_the_season_rows(self):
        master, slave, digest = pair_at(MEET, MEET)
        with mock.patch.object(giro, "season_move", wraps=giro.season_move) as spy:
            smove(master, slave, digest, born_on=self.BORN)
        self.assertEqual(spy.call_args.kwargs.get("born_on", spy.call_args.args[8] if len(spy.call_args.args) > 8 else None),
                         self.BORN)

    def test_the_stop_has_a_text(self):
        text = synctext.blocked("season_base_unknown", N)
        self.assertIn("Nessuna scrittura", text)
        self.assertNotIn("Dettaglio tecnico", text)



if __name__ == "__main__":
    unittest.main()
