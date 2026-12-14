"""Italian texts of the sync: pure string tests."""
import dataclasses
import datetime
import types
import unittest

from dualml import fileio, synctext as T
from dualml.sync import birthcheck, gate, giro

D = datetime.date
A_TOK, B_TOK, C_TOK = 0x0421814B, 0x0422013B, 0x04230001
N = T.Names("Milan", "Benevento", {A_TOK: "Milan", B_TOK: "Benevento", C_TOK: "Torino"},
            {88: "Giulio Vinciati"})

# every code of Task 4's table, with the data shape the gate gives
GATE = {
    "sync_error": (gate.STOP, ("boom",)),
    "sacked": (gate.STOP, ("slave",)),
    # T14, Task 18 / 18a
    "promotions_differ": (gate.STOP, (0x11, 0x12)),
    "season_tables_moved": (gate.STOP, (3,)),
    "season_no_tables": (gate.STOP, ()),
    "season_past_meeting": (gate.STOP, (D(2027, 7, 2), D(2027, 7, 1))),
    "ai_move_at_change": (gate.STOP, (88,)),
    "ai_move_after_change": (gate.STOP, (2,)),
    "season_carry_missing": (gate.STOP, (88, 78)),
    "season_case_unseen": (gate.STOP, ("slave", B_TOK)),
    "league_case_changed": (gate.STOP, (True,)),
    "playoffs_not_covered": (gate.STOP, ("slave",)),
    "coach_changed_club": (gate.STOP, ("master", C_TOK)),
    "league_not_equal": (gate.STOP, (0x11,)),
    "season_list_shape": (gate.STOP, (A_TOK, 0x12)),
    "season_not_masters_draw": (gate.STOP, (B_TOK, 0x11)),
    "season_received": (gate.NOTE, (D(2027, 7, 1), 0x11)),
    "moved_player": (gate.STOP, (8, 88, A_TOK, C_TOK)),
    "clash_in_slave": (gate.STOP, (5,)),
    "match_returned": (gate.NOTE, (7, D(2026, 9, 19), A_TOK, B_TOK, 1, 0)),
    "master_played_b": (gate.STOP, (3, 4)),
    "table_recomputed": (gate.NOTE, (0x52,)),
    "players_returned": (gate.NOTE, ()),
    "cup_placed": (gate.NOTE, (1,)),
    "friendly_stays": (gate.NOTE, (9,)),
    "match_not_returned": (gate.STOP, (3, 4)),
    "cup_not_placed": (gate.STOP, (6,)),
    "jump_across": (gate.STOP, (D(2026, 12, 31),)),
    "jump": (gate.ASK, (3, D(2026, 8, 23), D(2026, 8, 26))),
    "jump_losses": (gate.NOTE, (3,)),
    "result_not_returned": (gate.STOP, (3,)),
    "friendly_lost": (gate.ASK, (9, D(2026, 9, 1))),
    "draw_replaced": (gate.NOTE, (3,)),
    "fixture_lost": (gate.STOP, (3, 4)),
    "cup_placement_lost": (gate.STOP, (6,)),
    "b_kept": (gate.NOTE, ()),
    "b_not_returned": (gate.STOP, ()),
    "ai_touched_b": (gate.NOTE, (2,)),
    "outside_overlay": (gate.STOP, (4,)),
    "cup_hole": (gate.STOP, ((5497, 5498), D(2027, 1, 10), "slave")),
    "ai_undone": (gate.NOTE, (88, "arrival", B_TOK, C_TOK)),
    "ai_moves_waiting": (gate.NOTE, (3, D(2027, 2, 1))),
    "ai_sheet_partial": (gate.NOTE, (B_TOK,)),
    "user_clubs_deal": (gate.STOP, (88, A_TOK, B_TOK)),
    "slave_departure": (gate.STOP, (88, C_TOK)),
    "slave_arrival": (gate.STOP, (88, C_TOK)),
    "ai_move_jump": (gate.STOP, (2,)),
    "ai_move_no_base": (gate.STOP, (2,)),
    "ai_moves_to_undo": (gate.STOP, (2,)),
    "tables_copied": (gate.NOTE, (111,)),
    "tables_not_copied": (gate.NOTE, (3,)),
    "tables_no_photo": (gate.NOTE, ()),
    "deal_received": (gate.NOTE, (3, "sale_ab", 88)),
    "deal_needs_same_date": (gate.STOP, (3,)),
    "loan_end_waits": (gate.NOTE, (88, D(2026, 12, 31))),
    "loan_end_jump": (gate.STOP, (88, D(2026, 12, 31))),
    "deal_waits_ai_moves": (gate.STOP, (3, 2)),
    "loan_differs": (gate.STOP, (88, B_TOK)),
    "slave_lives_day": (gate.NOTE, (D(2027, 1, 31),)),
    "deal_not_in_master": (gate.STOP, (3, 12)),
    "slave_day_first": (gate.NOTE, (D(2026, 12, 31),)),
    "clash_kept_b": (gate.ASK, (D(2027, 2, 1), 620)),
    # F-3 (design sec 2.3)
    "clash_on_lived_day": (gate.STOP, (D(2027, 1, 31),)),
    "clash_leg_lived_day": (gate.STOP, (D(2027, 1, 29), D(2027, 1, 31))),
    "clash_leg_b_match": (gate.STOP, (D(2027, 3, 14), (6073,), D(2027, 3, 17))),
    "clash_leg_loan_end": (gate.STOP, (D(2027, 3, 14), D(2027, 3, 16), 88)),
    "clash_leg_passed": (gate.STOP, (D(2027, 3, 14), D(2027, 3, 18))),
    "clash_ai_moves": (gate.STOP, (2, D(2027, 3, 14))),
    "ai_moves_meet": (gate.NOTE, (2, D(2027, 2, 4))),
    "result_not_in_master": (gate.STOP, (3684,)),
    "deadline_jump": (gate.STOP, (D(2027, 1, 31), D(2027, 2, 1))),
    # R167 (b-market-design.md)
    "b_market_waiting": (gate.NOTE, (5, D(2026, 8, 20))),
    "market_carried": (gate.NOTE, (88, "departure", B_TOK, C_TOK)),
    "market_not_carried": (gate.STOP, (88,)),
    "market_clash_a": (gate.STOP, (88,)),
    "market_half_written": (gate.STOP, (88, "slave")),
    "market_full": (gate.STOP, (88, C_TOK)),
    "market_future": (gate.STOP, (88, D(2026, 8, 21))),
    "b_market_to_carry": (gate.STOP, (5,)),
    "b_market_jump": (gate.STOP, (5, D(2026, 8, 27))),
    "deal_waits_b_market": (gate.STOP, (3, 5)),
    "market_master_moved": (gate.NOTE, (88,)),
    "market_not_b_deal": (gate.NOTE, (88, C_TOK)),
    "b_market_not_proven": (gate.STOP, (5,)),
    "b_market_meet": (gate.NOTE, (5, D(2026, 8, 27))),
    "market_slot_differs": (gate.NOTE, (88,)),
}
SILENT = {"friendly_stays", "table_recomputed"}


def move(reason, world="master", may=True, b_match=D(2026, 9, 19), stop=D(2026, 9, 12),
         blocked="", data=()):
    return giro.Move(world, reason, may, b_match, stop, blocked, data)


class MarketTextTest(unittest.TestCase):
    """R167 M4: texts 196-213 (testi-f3-addendum.md, sections J and K)."""

    def f(self, code, data=None, n=N):
        kind, given = GATE[code]
        return T.finding(gate.Finding(code, kind, given if data is None else data), n)

    def test_waiting(self):
        self.assertEqual(self.f("b_market_waiting"),
                         "Nella slave Benevento ha fatto affari con altri club (5 giocatori da portare "
                         "nella master): li porto quando i due mondi saranno fermi nello stesso giorno, "
                         "il 20/08/2026. La master non deve superare quella data.")
        self.assertIn("(1 giocatore da portare", self.f("b_market_waiting", (1, D(2026, 8, 20))))

    def test_one_line_per_player_carried(self):
        none = 0xFFFFFFFF
        for data, want in (
                ((88, "departure", B_TOK, C_TOK), "Giulio Vinciati passa da Benevento a Torino, come nella slave."),
                ((88, "arrival", none, B_TOK), "Giulio Vinciati, svincolato, va a Benevento, come nella slave."),
                ((88, "departure", B_TOK, none), "Giulio Vinciati lascia Benevento e resta svincolato, come "
                                                 "nella slave."),
                ((88, "arrival", C_TOK, B_TOK), "Giulio Vinciati passa da Torino a Benevento, come nella slave."),
                ((88, "transit", A_TOK, C_TOK), "Giulio Vinciati passa da Milan a Torino (Benevento lo ha preso "
                                                "e ceduto nella slave)."),
                ((88, "departure", C_TOK, C_TOK), "il nuovo contratto di Giulio Vinciati con Torino, come nella "
                                                  "slave.")):
            with self.subTest(data=data):
                self.assertEqual(self.f("market_carried", data), "Portato nella master: " + want)

    def test_stops(self):
        self.assertEqual(self.f("market_clash_a"),
                         "Giulio Vinciati è stato preso sia da Milan nella master sia da Benevento nella "
                         "slave: i due mondi non possono tenerlo tutti e due e DualML non sceglie al posto "
                         "tuo. Nessuna scrittura: ripristina una copia di sicurezza di prima dell'acquisto "
                         "nel mondo in cui vuoi annullarlo.")
        self.assertEqual(self.f("market_half_written"),
                         "Il trasferimento di Giulio Vinciati nella slave non è ancora completo: il gioco "
                         "lo finisce al cambio di giorno. Nessuna scrittura: avanza di un giorno con "
                         "Benevento e riprova.")
        self.assertIn("nella master non è ancora completo", self.f("market_half_written", (88, "master")))
        self.assertIn("avanza di un giorno con Milan", self.f("market_half_written", (88, "master")))
        self.assertEqual(self.f("market_full"),
                         "La rosa di Torino nella master è piena (40 giocatori): non posso portarci "
                         "Giulio Vinciati. Nessuna scrittura: questo caso non è ancora gestito; per "
                         "continuare ripristina una copia di sicurezza della slave di prima dell'affare.")
        self.assertEqual(self.f("b_market_to_carry"),
                         "Nella slave Benevento ha fatto affari con altri club: prima vanno portati nella "
                         "master. Carica la master ed esegui il passaggio.")
        self.assertEqual(self.f("b_market_jump"),
                         "Nella slave Benevento ha fatto affari con altri club (5 giocatori) e la master "
                         "ha superato la data della slave: si portano solo con i due mondi alla stessa "
                         "data. Nessuna scrittura: avanza con Benevento fino al 27/08/2026, la data della "
                         "master, poi esegui il passaggio nella master.")
        self.assertEqual(self.f("deal_waits_b_market"),
                         "L'affare n. 3 è scritto nella master e aspetta la slave, ma intanto nella slave "
                         "Benevento ha fatto affari con altri club. Nessuna scrittura: ripristina la copia "
                         "di sicurezza di prima che l'affare fosse scritto nella master.")
        self.assertEqual(self.f("market_not_carried"),
                         "Il trasferimento di Giulio Vinciati non risulta scritto per intero nella master: "
                         "nessuna scrittura.")
        self.assertEqual(self.f("market_future"),
                         "L'affare di Giulio Vinciati nella slave è del 21/08/2026, dopo la data della "
                         "master: nessuna scrittura.")

    def test_m6_master_moved(self):
        self.assertEqual(self.f("market_master_moved"),
                         "Giulio Vinciati nella master si è già spostato di nuovo dopo l'affare fatto "
                         "nella slave: resta come nella master.")

    def test_m6_not_b_deal(self):
        self.assertEqual(self.f("market_not_b_deal"),
                         "Nella slave Giulio Vinciati è passato a Torino, ma non riesco a capire se "
                         "l'affare è di Benevento o della IA: nella master resta com'è.")

    def test_m6_slot_differs(self):
        self.assertEqual(self.f("market_slot_differs"),
                         "Non riesco a confrontare Giulio Vinciati tra i due mondi (al suo posto nella "
                         "master c'è un altro giocatore): nella master resta com'è.")

    def test_m6_not_proven(self):
        self.assertEqual(self.f("b_market_not_proven"),
                         "Nella slave Benevento ha fatto affari con altri club (5 giocatori): portarli "
                         "nella master è pronto ma non ancora acceso, finché non sarà provato sul gioco. "
                         "Nessuna scrittura: la coppia resta a questa data; se non vuoi aspettare, "
                         "ripristina una copia di sicurezza della slave di prima degli affari.")

    def test_m6_d1_turn_rule_reasons(self):
        self.assertEqual(T.reason(move("b_market_carry", data=(2,)), N),
                         "Nella slave Benevento ha fatto affari con altri club (2 giocatori) e i due "
                         "mondi sono allo stesso giorno: premi «Esegui passaggio» (dalla slave il "
                         "programma passa prima alla master); il passaggio nella master li porta. "
                         "Non avanzare.")
        self.assertEqual(T.reason(move("b_market_loop", "slave", False, data=(2,)), N),
                         "Gli affari di Benevento con altri club sono già nella master: premi «Esegui "
                         "passaggio» per portare il mondo della master nella slave prima di avanzare. "
                         "Non avanzare in nessuno dei due mondi.")
        self.assertEqual(T.reason(move("b_market_meet", "slave", data=(1, D(2026, 9, 24))), N,
                                  master_date=D(2026, 9, 20)),
                         "Nella slave Benevento ha fatto affari con altri club (1 giocatore): si "
                         "portano nella master con i due mondi fermi nello stesso giorno. La master "
                         "non deve superare il 24/09/2026: avanza prima con Benevento fino alla "
                         "prossima fermata.")
        self.assertEqual(T.reason(move("b_market_meet", "slave", data=(2, D(2026, 9, 27))), N,
                                  master_date=D(2026, 9, 27)),
                         "Nella slave Benevento ha fatto affari con altri club (2 giocatori) e la "
                         "master è già al 27/09/2026: avanza con Benevento senza salto. Gli affari si "
                         "portano nella master nel primo giorno in cui il gioco si ferma in tutti e "
                         "due i mondi.")
        self.assertEqual(T.reason(move("b_match_meet", "slave", False, data=(D(2026, 9, 26), 0, 1)), N),
                         "Benevento gioca il 26/09/2026: gioca la partita nella slave. Dopo la partita "
                         "il gioco va avanti da solo fino alla prossima fermata: lì segui il consiglio. "
                         "Gli affari di Benevento con altri club si portano nella master nel primo "
                         "giorno in cui il gioco si ferma in tutti e due i mondi.")
        self.assertIn("Le mosse della IA su Benevento si annullano nel primo giorno",
                      T.reason(move("b_match_meet", "slave", False, data=(D(2026, 9, 26), 2, 1)), N))
        self.assertEqual(self.f("b_market_meet"),
                         "Per ora non porto nulla: gli affari di Benevento con altri club arrivano "
                         "nella master quando i due mondi saranno fermi nello stesso giorno.")
        self.assertLessEqual({"b_market_carry", "b_market_loop"}, T.PRESS_REASONS)

    def test_short_data_does_not_raise(self):
        for code in T.MARKET_CODES:
            with self.subTest(code):
                self.assertTrue(self.f(code, ()))


class TextTest(unittest.TestCase):
    def test_every_gate_code_has_a_text(self):
        for code, (kind, data) in GATE.items():
            text = T.finding(gate.Finding(code, kind, data), N)
            if code in SILENT:
                self.assertEqual(text, "", code)
            else:
                self.assertTrue(text, code)
                self.assertNotIn("Dettaglio tecnico: " + code, text, code)

    def test_T14_texts_say_what_is_not_done_and_what_to_do(self):
        """The owner's page: a stop that ends the pair says «finisce»; the others say that nothing was
        written; the date stop names both dates; the copy of the league stop is named when known."""
        f = lambda code, data=None: T.finding(gate.Finding(code, GATE[code][0], GATE[code][1] if data is None else data), N)
        for code in ("season_case_unseen", "league_case_changed", "playoffs_not_covered", "coach_changed_club"):
            with self.subTest(code):
                self.assertIn("finisce", f(code))
        for code in ("promotions_differ", "season_tables_moved", "season_no_tables", "ai_move_at_change",
                     "ai_move_after_change", "season_carry_missing", "season_list_shape",
                     "season_not_masters_draw", "season_past_meeting"):
            with self.subTest(code):
                self.assertIn("Nessuna scrittura", f(code))
        for code in ("promotions_differ", "season_tables_moved"):     # T14 fix round, m4
            self.assertIn("già portati nella master restano lì", f(code))
        self.assertIn("2 campionati", f("promotions_differ"))
        self.assertIn("3 classifiche", f("season_tables_moved"))
        self.assertIn("02/07/2027", f("season_past_meeting"))
        self.assertIn("01/07/2027", f("season_past_meeting"))
        self.assertIn(N.b, f("playoffs_not_covered"))
        # R190: the stop also holds with the switch off, so it says plainly to stop and wait for an update
        self.assertIn("aspetta un aggiornamento", f("playoffs_not_covered"))
        self.assertIn(N.a, f("coach_changed_club"))
        self.assertIn(N.b, f("season_received"))
        self.assertIn("«Esegui passaggio»", f("season_carry_missing"))
        # league_not_equal: the copy number when known, never a blank
        self.assertIn("copia n. 9", T.blocked("league_not_equal", N, (0x11,), 9))
        self.assertIn("l'ultima copia", T.blocked("league_not_equal", N, (0x11,), None))
        # the turn rule and the step say the same words
        for code in T.SEASON18_STOPS:
            with self.subTest(code):
                self.assertEqual(T.blocked(code, N, GATE[code][1]), T.finding(gate.Finding(code, gate.STOP, GATE[code][1]), N))

    def test_T14_season_reasons_ask_for_the_press(self):
        for reason, world in (("season_carry", "master"), ("season_transplant", "slave"),
                              ("season_master_league", "master")):
            with self.subTest(reason):
                self.assertIn(reason, T.PRESS_REASONS)
                text = T.reason(move(reason, world, False), N)
                self.assertIn("«Esegui passaggio»", text)

    def test_unknown_gate_code_gives_the_sync_error_text(self):
        text = T.finding(gate.Finding("no_such_code", gate.STOP), N)
        self.assertEqual(text, "Sincronizzazione non possibile: nessuna scrittura. "
                               "Dettaglio tecnico: no_such_code")

    def test_unknown_blocked_and_reason_and_write_and_refusal_do_not_raise(self):
        want = "Sincronizzazione non possibile: nessuna scrittura. Dettaglio tecnico: %s"
        self.assertEqual(T.blocked("zzz", N), want % "zzz")
        self.assertEqual(T.write_refusal("zzz"), want % "zzz")
        self.assertEqual(T.refusal(birthcheck.Refusal("zzz"), N), want % "zzz")
        self.assertEqual(T.reason(move("zzz"), N), want % "zzz")
        self.assertEqual(T.reason(move("", blocked="zzz"), N), want % "zzz")

    def test_every_move_reason_and_block_has_a_text(self):
        reasons = [
            move("b_match_first", "slave"), move("master_catches_up"),
            move("master_catches_up", may=False, data=(D(2026, 9, 23),)),
            move("clash"), move("align_before_clash", "slave", False),
            move("return_before_clash", may=False), move("boundary", "slave", data=(D(2026, 8, 31),)),
            move("cup_day", "slave"), move("b_fixture_unknown"),
        ]
        for m in reasons:
            self.assertTrue(T.reason(m, N), m)
            self.assertNotIn("Dettaglio tecnico", T.reason(m, N), m)
        for code in ("master_played_b", "clash_in_slave", "season_end", "b_fixture_conflict"):
            m = move("", may=False, blocked=code, data=(5,))
            self.assertEqual(T.reason(m, N), T.blocked(code, N), code)
        hole = ((5497,), D(2027, 1, 10), "master")
        self.assertEqual(T.reason(move("", may=False, blocked="cup_hole", data=hole), N),
                         T.blocked("cup_hole", N, hole))
        for code, data in (("no_snapshot", (B_TOK, 2)), ("reload_differs", (3,)),
                           ("write_failed", (2,)), ("unreadable", ("x",)),
                           ("not_settled", (A_TOK,)), ("birth_differs", (3,)),
                           ("tables_differ", ()), ("tables_unchecked", ()),
                           ("reload_not_saved", ()), ("reload_reverted", ())):
            text = T.blocked(code, N, data, 7)
            self.assertTrue(text)
            self.assertNotIn("Dettaglio tecnico: " + code, text)

    def test_reason_b_match_first_is_the_design_sentence(self):
        m = move("b_match_first", "slave", b_match=D(2026, 9, 19))
        self.assertEqual(T.reason(m, N), "Benevento gioca il 19/09/2026: prima la slave.")

    def test_reason_b_match_first_names_a_jump_that_comes_first(self):
        # F-4 (D6): the loaded slave's step is a jump: the passage comes before the match
        m = move("b_match_first", "slave", b_match=D(2027, 2, 4))
        jump = (D(2027, 2, 1), D(2027, 2, 4))
        self.assertEqual(T.reason(m, N, jump),
                         "Benevento gioca il 04/02/2027: prima il passaggio nella slave (salto "
                         "dal 01/02/2027 al 04/02/2027), poi si gioca nella slave.")
        self.assertEqual(T.reason(m, N, None), "Benevento gioca il 04/02/2027: prima la slave.")
        # the other reasons do not change
        for r in ("boundary", "cup_day", "master_catches_up"):
            other = move(r, "slave", data=(D(2027, 1, 31),))
            self.assertEqual(T.reason(other, N, jump), T.reason(other, N), r)
        blocked = move("", may=False, blocked="season_end")
        self.assertEqual(T.reason(blocked, N, jump), T.blocked("season_end", N))

    def test_jump_dates_of_a_step(self):
        found = (gate.Finding("jump_losses", gate.NOTE, (3,)),
                 gate.Finding("jump", gate.ASK, (3, D(2027, 2, 1), D(2027, 2, 4))))
        self.assertEqual(T.jump_dates(found), (D(2027, 2, 1), D(2027, 2, 4)))
        self.assertIsNone(T.jump_dates(()))
        self.assertIsNone(T.jump_dates((gate.Finding("jump", gate.ASK, (3,)),)))     # no dates

    def test_reason_texts_are_the_table(self):
        self.assertEqual(T.reason(move("master_catches_up", b_match=None), N),
                         "Tocca alla master: avanza con Milan.")
        self.assertEqual(T.reason(move("master_catches_up"), N),
                         "Tocca alla master: avanza con Milan. Benevento gioca il 19/09/2026.")
        # text 158 (R137 (3)): no «gioca il», the match may be played already in the slave
        self.assertEqual(
            T.reason(move("master_catches_up", may=False, data=(D(2026, 9, 23),)), N),
            "Non avanzare con Milan: la partita di Benevento del 23/09/2026 non è ancora nella "
            "master.")
        self.assertEqual(
            T.reason(move("clash", stop=D(2026, 9, 19)), N),
            "Scontro diretto il 19/09/2026: si gioca nella master. Avanza con Milan fino a "
            "quel giorno.")
        self.assertEqual(T.reason(move("clash", stop=D(2026, 9, 26)), N),       # F-3: reworded
                         "Scontro diretto oggi: giocalo nella master. Dopo la partita il gioco va "
                         "avanti da solo fino alla prossima fermata di Milan: lì premi «Esegui "
                         "passaggio», che porta Benevento a quella data con il risultato.")
        self.assertEqual(
            T.reason(move("align_before_clash", "slave", False), N),
            "Scontro diretto il 19/09/2026: prima porto Benevento a quella data. Nella slave "
            "non giocare: torna subito alla master.")
        self.assertEqual(T.reason(move("return_before_clash", may=False), N),    # F-3: reworded
                         "Scontro diretto oggi: prima premi «Esegui passaggio», che porta nella "
                         "master la rosa di Benevento con le tue ultime modifiche. Non giocare la "
                         "partita prima del passaggio.")
        self.assertEqual(
            T.reason(move("boundary", "slave", data=(D(2026, 8, 31),)), N),
            "Il 31/08/2026 la slave deve passarlo da sola: avanza con Benevento fino al "
            "giorno dopo.")
        self.assertEqual(
            T.reason(move("cup_day", "slave"), N),
            "Benevento ha appena giocato in coppa: avanza ancora di una fermata nella slave "
            "prima di passare.")
        self.assertEqual(
            T.reason(move("b_fixture_unknown"), N),
            "La prossima partita di Benevento non è ancora nel calendario della master: "
            "avanza con Milan.")

    def test_blocked_texts_are_the_table(self):
        restore = "Non salvare: chiudi il gioco e ripristina l'ultima copia di sicurezza."
        self.assertEqual(
            T.blocked("master_played_b", N),
            "ATTENZIONE: la master ha superato una partita di Benevento senza il suo "
            "risultato e il gioco l'ha simulata. " + restore)
        self.assertEqual(
            T.blocked("clash_in_slave", N),
            "ATTENZIONE: lo scontro diretto è stato giocato nella slave, ma va giocato nella "
            "master. " + restore)
        self.assertEqual(T.blocked("season_end", N),
                         "Fine stagione: il cambio di stagione non è ancora gestito. Non "
                         "avanzare oltre.")
        self.assertEqual(
            T.blocked("b_fixture_conflict", N, (5,)),
            "Il calendario di Benevento è diverso nei due mondi e la master non può avanzare "
            "senza superare una sua partita. Nessuna scrittura: serve un controllo.")
        self.assertEqual(
            T.blocked("cup_hole", N, ((5497,), D(2027, 1, 10), "master")),
            "ATTENZIONE: la partita di coppa n. 5497 del 10/01/2027 ha un posto vuoto nella "
            "master: il gioco si chiuderebbe quel giorno. Non avanzare e non salvare: nessuna "
            "scrittura. Ripristina l'ultima copia di sicurezza; se il fermo torna alla stessa "
            "data, il caso non è ancora gestito e la coppia non può superare quel giorno.")
        self.assertEqual(
            T.blocked("no_snapshot", N, (B_TOK, 2)),
            "Non ho la fotografia aggiornata di Benevento: con la finestra di DualML aperta, "
            "carica lo slot 2 e salvalo nello stesso slot.")
        self.assertEqual(
            T.blocked("reload_differs", N, (3,), 12),
            "ATTENZIONE: dopo il ricaricamento il mondo non è quello scritto (3 differenze "
            "impreviste). Non giocare: chiudi il gioco e ripristina la copia n. 12.")
        self.assertEqual(
            T.blocked("write_failed", N, (2,)),
            "Scrittura NON riuscita. Niente è stato salvato: esci dal gioco senza salvare e "
            "ricarica lo slot 2.")
        self.assertEqual(
            T.blocked("unreadable", N, ("bad date",)),
            "I due mondi non si possono confrontare: nessun consiglio. Dettaglio tecnico: "
            "bad date")
        self.assertEqual(
            T.blocked("not_settled", N, (A_TOK,)),
            "Il salvataggio di Milan cambia ancora a ogni caricamento: nascita annullata, "
            "nessuna scrittura.")
        self.assertEqual(
            T.blocked("birth_differs", N, (4,), 9),
            "ATTENZIONE: dopo la nascita i due mondi differiscono in 4 punti imprevisti. Non "
            "giocare: chiudi il gioco e ripristina la copia n. 9.")
        # R31: the two reloads a slot hash tells apart
        self.assertEqual(
            T.blocked("reload_not_saved", N, (), 12),
            "ATTENZIONE: il mondo risulta ricaricato con la scrittura, ma il salvataggio non è "
            "cambiato da quando è stata fatta: non posso confermare che sia stata salvata. Non "
            "giocare: chiudi il gioco e ripristina la copia n. 12.")
        self.assertEqual(
            T.blocked("reload_reverted", N, (), 12),
            "ATTENZIONE: il mondo è stato ricaricato senza la scrittura e poi salvato così: la "
            "scrittura non c'è più. Non giocare: chiudi il gioco e ripristina la copia n. 12, poi "
            "ripeti il passaggio.")
        # no copy known: the last one, as the other stops after a reload
        self.assertIn("ripristina l'ultima copia di sicurezza", T.blocked("reload_not_saved", N))
        self.assertIn("ripristina l'ultima copia di sicurezza, poi ripeti il passaggio.",
                      T.blocked("reload_reverted", N))

    def test_missing_data_does_not_raise(self):
        for code in ("no_snapshot", "reload_differs", "write_failed", "unreadable",
                     "not_settled", "birth_differs", "b_fixture_conflict", "cup_hole",
                     "reload_not_saved", "reload_reverted"):
            self.assertTrue(T.blocked(code, N))
        for code in GATE:
            self.assertTrue(T.finding(gate.Finding(code, gate.NOTE), N) is not None)
        self.assertTrue(T.reason(move("boundary", b_match=None), N))

    def test_ai_move_texts(self):
        def f(code):
            kind, data = GATE[code]
            return T.finding(gate.Finding(code, kind, data), N)
        self.assertEqual(f("ai_undone"), "Annullata una mossa della IA della master: Giulio "
                                         "Vinciati torna a Torino.")
        self.assertEqual(f("ai_moves_waiting"),                                  # F-3: reworded
                         "La IA della master ha spostato 3 giocatori di Benevento: si rimettono a "
                         "posto con i due mondi fermi nello stesso giorno: la master non deve "
                         "superare il 01/02/2027.")
        self.assertEqual(f("ai_sheet_partial"),
                         "Il foglio di formazione di Benevento nella master non è stato rimappato "
                         "per intero dopo l'annullamento (ordine della rosa cambiato). Nella "
                         "master Benevento è gestito dalla IA; l'effetto è ancora da controllare "
                         "sul gioco.")
        # R76 (review B m-11): not «l'ultima copia di sicurezza», which may hold the same move
        self.assertEqual(f("user_clubs_deal"),
                         "Giulio Vinciati è passato tra Milan e Benevento nei menu del gioco: gli "
                         "affari tra i due club si fanno dalla finestra di DualML. Nessuna "
                         "scrittura: ripristina una copia di sicurezza di prima di quel passaggio.")
        self.assertEqual(f("slave_departure"),
                         "Giulio Vinciati ha lasciato Benevento nella slave (accordo preso nel "
                         "mondo della slave): portarlo nella master non è ancora gestito. Nessuna "
                         "scrittura: per continuare ripristina una copia di sicurezza di prima "
                         "dell'accordo.")
        # F-9 (review of F-8, m-7): «nella rosa di» for any club name, as texts 132 / 133;
        # F-10 (F-9 review m-3): the tail true for a purchase, a loan in, a free signing and
        # a youth promotion alike (it said «di prima dell'acquisto»)
        self.assertEqual(f("slave_arrival"),
                         "Nella slave Giulio Vinciati è entrato nella rosa di Benevento: portarlo "
                         "nella master non è ancora gestito. Nessuna scrittura: per continuare "
                         "ripristina una copia di sicurezza di prima che entrasse nella rosa.")
        self.assertIn("nella rosa di AS Roma:", T.finding(gate.Finding("slave_arrival", gate.STOP, (88, C_TOK)),
                                                         T.Names("Milan", "AS Roma", N.clubs, N.players)))
        # F-4 (D5): the master passed the slave's date; the moves may be older; the last
        # copy may hold the same pair (stage 19)
        self.assertEqual(f("ai_move_jump"),
                         "La IA della master ha spostato 2 giocatori di Benevento e la master ha "
                         "superato la data della slave: quelle mosse si annullano solo con i due "
                         "mondi alla stessa data. Nessuna scrittura: ripristina una copia di "
                         "sicurezza della master di prima che la master superasse la data della "
                         "slave.")
        # R78 (carried to W-B): the way out is a whole copy; the master's slot alone drops the
        # base again
        self.assertEqual(f("ai_move_no_base"),
                         "La rosa di Benevento nella master e nella slave non coincide e manca il "
                         "mondo di partenza per capire chi ha spostato i giocatori: nessuna "
                         "scrittura. Chiudi il gioco e ripristina con «Ripristina» una copia di "
                         "sicurezza intera (i due slot insieme) di prima che la master superasse la "
                         "data della slave: il recupero della sola master non basta, perché toglie "
                         "di nuovo il mondo di partenza.")
        # a free player the AI signed for B goes back to the free list
        free = gate.Finding("ai_undone", gate.NOTE, (88, "arrival", B_TOK, 0xFFFFFFFF))
        self.assertEqual(T.finding(free, N), "Annullata una mossa della IA della master: Giulio "
                                             "Vinciati torna svincolato.")

    def test_deal_and_loan_end_texts(self):
        # Task 13: the plan's two texts (L579) and ruling R63 (3)'s two
        def f(code):
            kind, data = GATE[code]
            return T.finding(gate.Finding(code, kind, data), N)
        self.assertEqual(f("deal_received"), "Affare n. 3 portato nella slave: Giulio Vinciati.")
        # R76 (A-I-4): the way out named (the copy before the master's write, record again)
        self.assertEqual(f("deal_needs_same_date"),
                         "L'affare n. 3 è scritto nella master, ma la master e la slave non sono più "
                         "insieme alla data dell'affare: si porta nella slave solo con i due mondi a "
                         "quella data. Nessuna scrittura: chiudi il gioco, ripristina una copia di "
                         "sicurezza di prima che l'affare fosse scritto nella master e registra di "
                         "nuovo l'affare.")
        self.assertEqual(f("loan_end_waits"),
                         "Il prestito di Giulio Vinciati è finito il 31/12/2026 nella slave: nella "
                         "master finirà da solo quando la master arriverà a quella data.")
        # R76 (review B m-11): not «l'ultima copia di sicurezza» (R66 (3), R67 (3) elsewhere)
        self.assertEqual(f("loan_end_jump"),
                         "Il prestito di Giulio Vinciati finiva il 31/12/2026: la master ha già "
                         "passato quella data, la slave no. Nessuna scrittura: ripristina una copia "
                         "di sicurezza di prima che la master passasse il 31/12/2026.")
        # ruling R66 (3); rulings R66 (2), R67 (2)-(3): one code for both owners
        self.assertEqual(f("deal_waits_ai_moves"),
                         "L'affare n. 3 è scritto nella master e aspetta la slave, ma intanto la IA "
                         "della master ha spostato giocatori di Benevento. Nessuna scrittura: "
                         "ripristina la copia di sicurezza di prima che l'affare fosse scritto nella "
                         "master.")
        self.assertEqual(f("loan_differs"),
                         "Il prestito di Giulio Vinciati da Benevento non è uguale nella master e "
                         "nella slave: un affare non ancora portato nella slave o un riscatto fatto "
                         "nei menu del gioco. Nessuna scrittura: ripristina una copia di sicurezza "
                         "di prima dell'affare o del riscatto.")
        owner_a = gate.Finding("loan_differs", gate.STOP, (88, A_TOK))
        self.assertEqual(T.finding(owner_a, N),
                         "Il prestito di Giulio Vinciati da Milan non è uguale nella master e "
                         "nella slave: un affare non ancora portato nella slave o un riscatto fatto "
                         "nei menu del gioco. Nessuna scrittura: ripristina una copia di sicurezza "
                         "di prima dell'affare o del riscatto.")
        self.assertEqual(T.finding(gate.Finding("b_loan_differs", gate.STOP, (88,)), N),
                         "Sincronizzazione non possibile: nessuna scrittura. Dettaglio tecnico: "
                         "b_loan_differs")              # the old code is gone

    def test_wave_a_texts(self):
        # R76 (A-I-4): the turn row of a written deal at two dates names the copy by number
        # when known; the step's stop (no version in its data) names it generically
        row = ("L'affare n. 4 è scritto nella master, ma la master e la slave non sono più "
               "insieme alla data dell'affare: si porta nella slave solo con i due mondi a quella "
               "data. Nessuna scrittura: chiudi il gioco, ripristina la copia n. 17 (di prima che "
               "l'affare fosse scritto nella master) e registra di nuovo l'affare.")
        self.assertEqual(T.blocked("deal_needs_same_date", N, (4, 17)), row)
        self.assertEqual(T.reason(move("", may=False, blocked="deal_needs_same_date", data=(4, 17)), N), row)
        self.assertEqual(T.finding(gate.Finding("deal_needs_same_date", gate.STOP, (4, 17)), N), row)
        self.assertEqual(T.blocked("deal_needs_same_date", N, (4, None)),
                         T.finding(gate.Finding("deal_needs_same_date", gate.STOP, (4,)), N))
        # R76 (A-I-1): one named stop for a delivery the master's world does not hold
        self.assertEqual(T.finding(gate.Finding("deal_not_in_master", gate.STOP, (3, 12)), N),
                         "L'affare n. 3 risulta scritto nella master, ma il mondo della master non "
                         "contiene la sua scrittura (per esempio dopo un ripristino della master): "
                         "non si può portare nella slave. Nessuna scrittura: chiudi il gioco, "
                         "ripristina la copia n. 12 (di prima che l'affare fosse scritto nella "
                         "master) e registra di nuovo l'affare.")
        self.assertEqual(T.finding(gate.Finding("deal_not_in_master", gate.STOP, (3, None)), N),
                         "L'affare n. 3 risulta scritto nella master, ma il mondo della master non "
                         "contiene la sua scrittura (per esempio dopo un ripristino della master): "
                         "non si può portare nella slave. Nessuna scrittura: chiudi il gioco, "
                         "ripristina una copia di sicurezza di prima che l'affare fosse scritto "
                         "nella master e registra di nuovo l'affare.")
        # R78: the "loans" variant of `ai_move_no_base` is gone (one text, the squads')
        squads = T.finding(gate.Finding("ai_move_no_base", gate.STOP, (2,)), N)
        self.assertTrue(squads.startswith("La rosa di Benevento nella master e nella slave non coincide"))
        self.assertEqual(T.finding(gate.Finding("ai_move_no_base", gate.STOP, (2, "loans")), N), squads)

    def test_slave_day_first_text(self):
        # R77: the master's step when the slave must first live a day alone
        self.assertEqual(T.finding(gate.Finding("slave_day_first", gate.NOTE, (D(2026, 12, 31),)), N),
                         "La slave deve prima passare da sola il 31/12/2026: per ora non porto "
                         "nulla nella master.")

    def test_slave_lives_day_text(self):
        # F-2 (stage 19, D4): the slave's step on a deadline day it lives alone
        self.assertEqual(T.finding(gate.Finding("slave_lives_day", gate.NOTE, (D(2027, 1, 31),)), N),
                         "Il 31/01/2027 la slave deve passarlo da sola: per ora non porto nulla "
                         "dalla master.")
        self.assertEqual(T.finding(gate.Finding("slave_lives_day", gate.NOTE), N),
                         "Il ? la slave deve passarlo da sola: per ora non porto nulla dalla master.")

    def test_clash_kept_b_text(self):
        # R90 (1), stage 21 D11: the ask before a jump that keeps B's players as the slave has
        # them while the clash is played in the master only; alone, then as the question
        clash = gate.Finding("clash_kept_b", gate.ASK, (D(2027, 2, 1), 620))
        self.assertEqual(T.finding(clash, N),
                         "Lo scontro diretto del 01/02/2027 è nella master: con la versione della slave "
                         "dei giocatori di Benevento, le loro presenze di quella partita non arrivano "
                         "nella slave.")
        self.assertEqual(T.finding(gate.Finding("clash_kept_b", gate.ASK), N),
                         "Lo scontro diretto del ? è nella master: con la versione della slave dei "
                         "giocatori di Benevento, le loro presenze di quella partita non arrivano nella "
                         "slave.")
        jump = gate.Finding("jump", gate.ASK, (3, D(2027, 2, 1), D(2027, 2, 4)))
        self.assertEqual(T.question([jump, clash], N),
                         "Benevento salterà 3 giorni (dal 01/02/2027 al 04/02/2027): in quei giorni non "
                         "si allena, e una trattativa aperta nella slave che scade in quei giorni può "
                         "andare persa. Lo scontro diretto del 01/02/2027 è nella master: con la "
                         "versione della slave dei giocatori di Benevento, le loro presenze di quella "
                         "partita non arrivano nella slave. Se rispondi no non cambia nulla e la stessa "
                         "domanda torna al prossimo passaggio: l'unica altra strada è riportare la "
                         "master a una copia di sicurezza di prima dello scontro. Passo lo stesso?")
        # F-8 (F-7 M-1): what a «no» does, said in the question only (not in the finding's own
        # line, which `stato` and a refused write print without a question)
        self.assertEqual(T.CLASH_KEPT_B_NO,
                         "Se rispondi no non cambia nulla e la stessa domanda torna al prossimo "
                         "passaggio: l'unica altra strada è riportare la master a una copia di "
                         "sicurezza di prima dello scontro.")
        self.assertNotIn(T.CLASH_KEPT_B_NO, T.finding(clash, N))
        self.assertEqual(T.question([jump], N).count("Se rispondi no"), 0)
        self.assertEqual(T.question([clash], N),
                         T.finding(clash, N) + " " + T.CLASH_KEPT_B_NO + T.QUESTION_TAIL)
        # F-9 (review of F-8, m-4, mutant K15): with the clash not the last ask, the sentence
        # still comes once, after every ask
        self.assertEqual(T.question([clash, jump], N),
                         T.finding(clash, N) + " " + T.finding(jump, N) + " " + T.CLASH_KEPT_B_NO
                         + T.QUESTION_TAIL)

    def test_counts_of_one_are_singular(self):
        # R69 (2): no "1 giocatori"; every text that carries a count
        def one(code, data):
            return T.finding(gate.Finding(code, gate.NOTE, data), N)
        self.assertEqual(one("ai_move_jump", (1,)),
                         "La IA della master ha spostato 1 giocatore di Benevento e la master ha "
                         "superato la data della slave: quella mossa si annulla solo con i due "
                         "mondi alla stessa data. Nessuna scrittura: ripristina una copia di "
                         "sicurezza della master di prima che la master superasse la data della "
                         "slave.")
        self.assertEqual(one("ai_moves_waiting", (1, D(2027, 2, 1))),
                         "La IA della master ha spostato 1 giocatore di Benevento: si rimette a "
                         "posto con i due mondi fermi nello stesso giorno: la master non deve "
                         "superare il 01/02/2027.")
        self.assertEqual(one("outside_overlay", (1,)),
                         "Dopo il trapianto i due mondi differirebbero in 1 punto imprevisto: "
                         "nessuna scrittura.")
        self.assertEqual(one("jump", (1, D(2026, 8, 23), D(2026, 8, 24))),
                         "Benevento salterà 1 giorno (dal 23/08/2026 al 24/08/2026): in quel "
                         "giorno non si allena, e una trattativa aperta nella slave che scade in "
                         "quel giorno può andare persa.")
        self.assertEqual(one("jump_losses", (1,)),
                         "Salto di 1 giorno: Benevento non ha vissuto quel giorno (allenamento e "
                         "recupero non accreditati).")
        self.assertEqual(one("tables_copied", (1,)),
                         "Classifiche, marcatori e assist della master copiati nella slave "
                         "(1 competizione).")
        self.assertEqual(one("tables_not_copied", (1,)),
                         "1 classifica della master non ha un posto nella slave: lì resta quella "
                         "della slave fino alla prossima giornata.")
        self.assertEqual(T.blocked("reload_differs", N, (1,), 12),
                         "ATTENZIONE: dopo il ricaricamento il mondo non è quello scritto (1 "
                         "differenza imprevista). Non giocare: chiudi il gioco e ripristina la "
                         "copia n. 12.")
        self.assertEqual(T.blocked("birth_differs", N, (1,), 9),
                         "ATTENZIONE: dopo la nascita i due mondi differiscono in 1 punto "
                         "imprevisto. Non giocare: chiudi il gioco e ripristina la copia n. 9.")
        # any other count (and a missing one) keeps the plural
        self.assertIn("ha spostato 2 giocatori di Benevento: si rimettono",
                      one("ai_moves_waiting", (2, D(2027, 2, 1))))
        self.assertIn("(0 differenze impreviste)", T.blocked("reload_differs", N, (0,)))
        self.assertIn("ha spostato ? giocatori", one("ai_move_jump", ()))

    def test_ai_moves_to_undo_text(self):
        # ruling R11: AI moves seen by the slave's step at an equal date
        self.assertEqual(T.finding(gate.Finding("ai_moves_to_undo", gate.STOP, (2,)), N),
                         "La IA della master ha spostato giocatori di Benevento: prima vanno "
                         "rimessi a posto nella master. Carica la master ed esegui il passaggio.")

    def test_player_name_from_the_block(self):
        from dualml.sync import layout
        from tests import syncfake
        block = syncfake.blank_block()
        syncfake.put_player(block, 2, 178103, B_TOK)
        name = layout.player_off(2) + 8
        block[name:name + 40] = "Giulio Vinciati".encode("utf-8").ljust(40, b"\0")
        players = T.player_names(bytes(block))
        self.assertEqual(players[178103], "Giulio Vinciati")
        n = T.Names("Milan", "Benevento", {C_TOK: "Torino"}, players)
        undone = gate.Finding("ai_undone", gate.NOTE, (178103, "departure", C_TOK, C_TOK))
        self.assertEqual(T.finding(undone, n), "Annullata una mossa della IA della master: "
                                               "Giulio Vinciati torna a Torino.")
        self.assertEqual(n.player(999), "giocatore n. 999")      # unknown id
        self.assertEqual(T.Names("x", "y").player(178103), "giocatore n. 178103")

    def test_finding_texts_are_the_table(self):
        def f(code):
            kind, data = GATE[code]
            return T.finding(gate.Finding(code, kind, data), N)
        self.assertEqual(
            f("moved_player"),
            "Il giocatore n. 88 risulta in due club diversi nei due mondi (Milan nella "
            "master, Torino nella slave). Gli affari di Benevento con altri club e le "
            "cessioni della IA non sono ancora gestiti: nessuna scrittura.")
        self.assertEqual(
            f("match_not_returned"),
            "Una partita di Benevento (n. 3, 4) non ha un posto nell'altro mondo: nessuna "
            "scrittura.")
        self.assertEqual(f("result_not_returned"), T.finding(
            gate.Finding("fixture_lost", gate.STOP, (3,)), N))
        self.assertEqual(
            f("cup_not_placed"),
            "Il passaggio del turno dopo la partita n. 6 non si può scrivere nella master "
            "(competizione non ancora gestita o dati diversi): nessuna scrittura.")
        self.assertEqual(
            f("jump_across"),
            "Il salto di data attraverserebbe il 31/12/2026: quel giorno la slave deve "
            "passarlo da sola. Nessuna scrittura.")
        self.assertEqual(
            f("b_not_returned"),
            "La rosa di Benevento non è ancora nella master a questa data: prima il ritorno "
            "nella master.")
        self.assertEqual(
            f("outside_overlay"),
            "Dopo il trapianto i due mondi differirebbero in 4 punti imprevisti: nessuna "
            "scrittura.")
        self.assertEqual(
            f("sync_error"),
            "Sincronizzazione non possibile: nessuna scrittura. Dettaglio tecnico: boom")
        self.assertEqual(
            f("jump"),
            "Benevento salterà 3 giorni (dal 23/08/2026 al 26/08/2026): in quei giorni non "
            "si allena, e una trattativa aperta nella slave che scade in quei giorni può "
            "andare persa.")
        self.assertEqual(
            f("friendly_lost"),
            "L'amichevole di Benevento del 01/09/2026 non può essere conservata da questa "
            "versione: nella slave andrà persa.")
        self.assertEqual(f("players_returned"),
                         "Rosa e contratti di Benevento aggiornati nella master.")
        self.assertEqual(f("cup_placed"),
                         "Scritto nella master il passaggio del turno di coppa.")
        self.assertEqual(
            f("jump_losses"),
            "Salto di 3 giorni: Benevento non ha vissuto quei giorni (allenamento e recupero "
            "non accreditati).")
        self.assertEqual(f("ai_touched_b"), "Per i giocatori di Benevento vale la versione "
                                            "della slave.")
        self.assertEqual(f("b_kept"), f("ai_touched_b"))
        self.assertEqual(f("draw_replaced"),
                         "Il sorteggio di coppa della master sostituisce quello della slave.")
        self.assertEqual(
            f("cup_hole"),
            "ATTENZIONE: le partite di coppa n. 5497, 5498 del 10/01/2027 hanno un posto vuoto "
            "nella slave: il gioco si chiuderebbe quel giorno. Non avanzare e non salvare: "
            "nessuna scrittura. Ripristina l'ultima copia di sicurezza; se il fermo torna alla "
            "stessa data, il caso non è ancora gestito e la coppia non può superare quel giorno.")
        self.assertEqual(f("cup_hole"), T.blocked("cup_hole", N, GATE["cup_hole"][1]))
        self.assertEqual(f("master_played_b"), T.blocked("master_played_b", N))
        self.assertEqual(f("clash_in_slave"), T.blocked("clash_in_slave", N))

    def test_question_joins_asks_and_ends_with_passo_lo_stesso(self):
        asks = [gate.Finding("jump", gate.ASK, (3, D(2026, 8, 23), D(2026, 8, 26))),
                gate.Finding("friendly_lost", gate.ASK, (9, D(2026, 9, 1)))]
        self.assertEqual(
            T.question(asks, N),
            "Benevento salterà 3 giorni (dal 23/08/2026 al 26/08/2026): in quei giorni non "
            "si allena, e una trattativa aperta nella slave che scade in quei giorni può "
            "andare persa. L'amichevole di Benevento del 01/09/2026 non può essere "
            "conservata da questa versione: nella slave andrà persa. Passo lo stesso?")

    def test_match_returned_adds_extra_time_goals(self):
        # the finding carries regular + extra time already: printed as they are
        f = gate.Finding("match_returned", gate.NOTE, (7, D(2026, 7, 29), C_TOK, B_TOK, 1, 3))
        self.assertEqual(
            T.finding(f, N),
            "Portata nella master la partita di Benevento del 29/07/2026: Torino 1-3 "
            "Benevento.")

    def test_unknown_club_token_gives_a_name_not_a_crash(self):
        self.assertEqual(N.club(0xDEAD), "club sconosciuto")
        self.assertEqual(N.club(None), "club sconosciuto")
        f = gate.Finding("match_returned", gate.NOTE, (7, D(2026, 7, 29), 0xDEAD, B_TOK, 0, 0))
        self.assertIn("club sconosciuto 0-0 Benevento", T.finding(f, N))

    def test_write_refusals_are_the_table(self):
        self.assertEqual(T.write_refusal("menu"),
                         "Il menu della Master League non è pronto: non scrivo nulla.")
        self.assertEqual(T.write_refusal("changed"),
                         "Il gioco è cambiato mentre preparavo la scrittura: non scrivo nulla.")
        self.assertEqual(T.write_refusal("no_world"),
                         "Nessuna Master League caricata, oppure più di una: non scrivo nulla.")
        self.assertEqual(T.write_refusal("safety", "disco pieno"),
                         "Copia di sicurezza non riuscita (disco pieno): non scrivo nulla.")
        self.assertEqual(T.write_refusal("bad_block"),
                         "Blocco da scrivere non valido: non scrivo nulla.")
        self.assertEqual(T.write_refusal("write_failed", "", 3), T.blocked("write_failed", N, (3,)))

    def test_birth_refusals_are_the_table(self):
        R = birthcheck.Refusal
        self.assertEqual(
            T.refusal(R("dates_differ", (D(2026, 7, 1), D(2026, 7, 2))), N),
            "I due mondi non sono alla stessa data (01/07/2026 e 02/07/2026): la coppia nasce "
            "solo al giorno zero.")
        self.assertEqual(
            T.refusal(R("not_day_zero", (A_TOK,)), N),
            "La coppia può nascere solo al giorno zero: Milan ha già partite giocate o è già "
            "avanzato. Crea due Master League nuove e salvale senza avanzare.")
        self.assertEqual(
            T.refusal(R("different_setup"), N),
            "I due salvataggi non sono stati creati con le stesse impostazioni (club, giocatori o "
            "rose diversi). Crea le due carriere con le rose reali in tutte e due e con la stessa "
            "valuta: le rose predefinite della Master League non sono gestite.")
        self.assertEqual(
            T.refusal(R("no_league", (B_TOK,)), N),
            "Il campionato di Benevento non è ancora gestito (campionati in due fasi o su "
            "anno solare).")
        self.assertEqual(T.refusal(R("members_differ", (A_TOK,)), N),
                         "Il campionato di Milan ha squadre diverse nei due mondi.")
        self.assertEqual(
            T.refusal(R("structure", ("x",)), N),
            "Struttura del salvataggio non riconosciuta: la coppia non può nascere. "
            "Dettaglio tecnico: x")

    def test_fixed_messages(self):
        self.assertEqual(
            T.transplant_done(N, D(2026, 9, 12)),
            "Benevento ha ricevuto il mondo della master al 12/09/2026. Le classifiche a "
            "schermo si aggiornano alla prossima giornata.")
        self.assertEqual(T.safety_done(4, 5),
                         "Prima della scrittura: dump n. 4 e copia di sicurezza n. 5.")
        self.assertEqual(T.safety_done(4), "Prima della scrittura: dump n. 4.")
        self.assertEqual((T.WRITING, T.RELOADING, T.VERIFYING),
                         ("Scrivo nel gioco…", "Salvo e ricarico per controllare…",
                          "Controllo il mondo ricaricato…"))
        self.assertEqual(T.VERIFIED, "Sincronizzazione completata e controllata.")
        self.assertEqual(T.WRITE_LOST, "La scrittura di prima non era stata salvata: la rifaccio.")
        self.assertEqual(T.SYNC_NEEDED,
                         "Sincronizzazione necessaria prima di giocare: premi «Esegui passaggio».")
        # F-11 (stage 23, D23; a proposal for the owner, T4): the advice while a chain runs
        self.assertEqual(T.CHAIN_RUNNING,
                         "Passaggio in corso: aspetta la fine, non serve premere niente.")
        self.assertEqual(T.BIRTH_BUTTON, "Fai nascere la coppia")
        self.assertEqual(T.birth_hint(1),
                         "Per far nascere la coppia carica la master (slot 1) e premi «Fai "
                         "nascere la coppia».")
        self.assertEqual(T.birth_done(N),
                         "Coppia nata: i due mondi sono uguali, tranne la parte di Benevento.")

    def test_window_sync_messages(self):
        self.assertEqual(T.PENDING_ELSEWHERE % ("master", 1),
                         "C'è una scrittura nella master ancora da controllare: carica lo slot 1 "
                         "e premi «Esegui passaggio».")
        self.assertEqual(T.PENDING_LOAD % "master",
                         "C'è una scrittura nella master ancora da controllare: caricala e premi "
                         "«Esegui passaggio».")
        self.assertEqual(T.PENDING_NOT_CHECKED % "slave",
                         "C'è una scrittura nella slave ancora da controllare: non scrivo nulla.")
        self.assertEqual(T.NOT_RELOADED,
                         "Il mondo scritto non risulta salvato e ricaricato: nessun controllo. "
                         "Premi di nuovo «Esegui passaggio».")
        self.assertEqual(T.PAIR_SAVE_FAILED % "disco",
                         "Impossibile aggiornare lo stato della coppia: disco")

    def test_table_copy_texts(self):
        self.assertEqual(T.finding(gate.Finding("tables_copied", gate.NOTE, (111,)), N),
                         "Classifiche, marcatori e assist della master copiati nella slave "
                         "(111 competizioni).")
        self.assertEqual(T.finding(gate.Finding("tables_not_copied", gate.NOTE, (3,)), N),
                         "3 classifiche della master non hanno un posto nella slave: lì restano "
                         "quelle della slave fino alla prossima giornata.")
        self.assertEqual(T.finding(gate.Finding("tables_no_photo", gate.NOTE), N),
                         "Manca la fotografia delle classifiche della master: nella slave restano "
                         "indietro fino alla prossima giornata.")
        self.assertEqual(T.blocked("tables_differ", N, (), 12),
                         "ATTENZIONE: dopo il ricaricamento le classifiche della slave non sono "
                         "quelle scritte. Non giocare: chiudi il gioco e ripristina la copia n. 12.")
        self.assertEqual(T.blocked("tables_differ", N),
                         "ATTENZIONE: dopo il ricaricamento le classifiche della slave non sono "
                         "quelle scritte. Non giocare: chiudi il gioco e ripristina l'ultima copia "
                         "di sicurezza.")
        # ruling R25: the region not found after the reload is told apart from a difference
        self.assertEqual(T.blocked("tables_unchecked", N, (), 12),
                         "ATTENZIONE: dopo il ricaricamento le classifiche del gioco non si trovano "
                         "in memoria, quindi quelle scritte non si possono controllare. Non giocare: "
                         "chiudi il gioco e ripristina la copia n. 12.")
        self.assertEqual(T.blocked("tables_unchecked", N),
                         "ATTENZIONE: dopo il ricaricamento le classifiche del gioco non si trovano "
                         "in memoria, quindi quelle scritte non si possono controllare. Non giocare: "
                         "chiudi il gioco e ripristina l'ultima copia di sicurezza.")
        # M3: `syncstep tabelle` once the tables are copied
        self.assertEqual(T.TABLES_ALREADY,
                         "Le classifiche sono già state copiate: salva nel gioco, ricarica e poi "
                         "esegui «verifica».")
        self.assertEqual(T.TRANSPLANT_DONE_TABLES.format(b="Benevento", date="12/09/2026"),
                         "Benevento ha ricevuto il mondo della master al 12/09/2026, classifiche "
                         "comprese.")
        self.assertEqual(T.transplant_done(N, D(2026, 9, 12), tables=True),
                         "Benevento ha ricevuto il mondo della master al 12/09/2026, classifiche "
                         "comprese.")
        self.assertEqual(T.TABLES_NO_REGION,
                         "Classifiche del gioco non trovate in memoria: non vengono copiate. Il "
                         "trapianto è già scritto: salva nel gioco e ricarica come sempre.")
        self.assertEqual(T.TABLES_SKIPPED,
                         "Le classifiche non sono state copiate. Il trapianto è già scritto: salva "
                         "nel gioco e ricarica come sempre.")
        self.assertEqual(T.NOT_PROVEN,
                         "Questa funzione è stata provata una sola volta sul gioco: resta spenta "
                         "finché l'accettazione non la riprova. Per la prova di accettazione: "
                         "--prova-tabelle.")

    def test_reload_note_of_the_time_state_reset(self):
        # F-4 (F-1's note, ruling R65): told in the Registro and by `syncstep verifica`
        self.assertEqual(T.TIME_STATE_RESET_NOTE,
                         "Dopo il salto di data, al ricaricamento il gioco ha reimpostato da sé un "
                         "dato noto del giorno corrente: questa differenza è prevista.")
        self.assertEqual(T.reload_notes(("time_state_reset",)), [T.TIME_STATE_RESET_NOTE])
        self.assertEqual(T.reload_notes(()), [])
        self.assertEqual(T.reload_notes(("zzz",)),
                         ["Sincronizzazione non possibile: nessuna scrittura. Dettaglio tecnico: zzz"])
        self.assertNotIn("0x", T.TIME_STATE_RESET_NOTE)
        self.assertNotIn("byte", T.TIME_STATE_RESET_NOTE)

    def test_digest_reset_message(self):
        self.assertEqual(T.DIGEST_RESET.format(b="Roma"),
                         "Il controllo della rosa di Roma va rifatto dopo l'aggiornamento: alla "
                         "prossima visita alla master DualML la riporta di nuovo.")

    def test_misura_names_what_it_judges(self):
        # I-1: the verdict judges poll + read + key, the whole read of a window check
        self.assertEqual(T.MISURA_POLL % (1.0, 2.0), "Sondaggio del gioco: mediana 1.0 ms, massimo 2.0 ms.")
        self.assertEqual(T.MISURA_VERDICT % (30.0, 40.0, T.MISURA_WITHIN, 250, 1000),
                         "Lettura del gioco a ogni controllo: sondaggio + lettura + impronta, "
                         "mediana 30.0 ms, massimo 40.0 ms: entro la soglia (soglia: mediana "
                         "250 ms, massimo 1000 ms).")
        self.assertEqual((T.MISURA_WITHIN, T.MISURA_OVER), ("entro la soglia", "oltre la soglia"))

    def test_broken_pair_file_message(self):
        # R30: what each way out costs, and the one that keeps the pair
        self.assertEqual(T.PAIR_BROKEN,
                         "ATTENZIONE: il file della coppia (coppia.json) non era leggibile ed è "
                         "stato messo da parte come coppia.json.rotto. Finché è così DualML non "
                         "scrive nulla. Dalla finestra di DualML puoi ripristinare una copia di "
                         "sicurezza (a gioco chiuso) o registrare altri club, ma in entrambi i casi "
                         "la coppia di adesso finisce: a stagione iniziata non si può far rinascere. "
                         "Se invece vuoi tenerla: chiudi DualML, guarda coppia.json.rotto e, se è a "
                         "posto, rinominalo in coppia.json (un coppia.json messo accanto non conta "
                         "finché esiste il file .rotto).")

    def test_unreadable_pair_file_message(self):
        # R76 (review B m-1): no system error text; the detail given is not shown
        self.assertEqual(T.PAIR_UNREADABLE.format(detail="[Errno 13] file in uso: 'C:\\x\\coppia.json'"),
                         "ATTENZIONE: il file della coppia (coppia.json) in questo momento non si "
                         "legge: probabilmente un altro programma lo tiene aperto in questo momento "
                         "(un antivirus, un programma di backup o di sincronizzazione, un comando "
                         "syncstep). DualML non scrive nulla finché non lo legge: chiudi il programma "
                         "che lo sta usando, se lo conosci, poi chiudi DualML e riaprilo. Il file non "
                         "è stato toccato e non si è perso nulla.")
        self.assertEqual(T.ROTTO_NOT_RENAMED,
                         "Non riesco a rinominare il file coppia.json.rotto di DualML: probabilmente "
                         "un altro programma lo tiene aperto in questo momento (un antivirus, un "
                         "programma di backup o di sincronizzazione, un comando syncstep). Il file "
                         "coppia.json è scritto e non si è perso nulla; DualML riprova da solo a ogni "
                         "pulsante premuto. Se DualML viene chiuso prima, al prossimo avvio si ferma di "
                         "nuovo per quel file: allora chiudi il programma che lo usa e ripeti il "
                         "ripristino (o la registrazione).")

    def test_cup_hole_numbers_read_back_as_a_list(self):
        # R76 (review A T4): one match singular, several plural, also as a list (JSON)
        for numbers, head in (([5497], "la partita di coppa n. 5497 del 10/01/2027 ha"),
                              ([5497, 5498], "le partite di coppa n. 5497, 5498 del 10/01/2027 hanno"),
                              ((5497, 5498), "le partite di coppa n. 5497, 5498 del 10/01/2027 hanno")):
            with self.subTest(numbers=numbers):
                self.assertTrue(T.blocked("cup_hole", N, (numbers, D(2027, 1, 10), "slave"))
                                .startswith("ATTENZIONE: " + head + " un posto vuoto nella slave: "))

    def test_misura_without_a_pair_says_so(self):
        self.assertEqual(T.MISURA_NO_PAIR,
                         "Calcolo del consiglio: non misurato (il file della coppia non è "
                         "disponibile).")

    def test_birth_window_messages(self):
        self.assertEqual(T.BIRTH_ALREADY, "La coppia è già nata.")
        self.assertEqual(T.BIRTH_PENDING % ("slave", 2),
                         "C'è una scrittura nella slave ancora da controllare: carica lo slot 2 "
                         "e premi «Fai nascere la coppia».")
        self.assertEqual(T.BIRTH_PENDING_HERE % "master",
                         "C'è una scrittura nella master ancora da controllare: premi «Fai nascere "
                         "la coppia» per controllarla e continuare la nascita.")
        self.assertEqual(T.BIRTH_FINISH % 1,
                         "La slave è già nata: carica la master (slot 1) e premi «Fai nascere la "
                         "coppia» per finire la nascita.")

    def test_no_text_contains_a_token_or_offset(self):
        texts = [T.finding(gate.Finding(c, k, d), N) for c, (k, d) in GATE.items()]
        texts += [T.blocked(c, N, (B_TOK, 2), 3) for c in (
            "master_played_b", "clash_in_slave", "season_end", "b_fixture_conflict",
            "no_snapshot", "not_settled")]
        texts += [T.blocked(c, N, (4,), 3) for c in ("reload_differs", "write_failed", "birth_differs",
                                                     "reload_not_saved", "reload_reverted")]
        texts += [T.write_refusal(c, "x", 1) for c in (
            "menu", "changed", "no_world", "bad_block", "write_failed")]
        texts += [T.reason(move(r, data=(D(2026, 8, 31),)), N) for r in (
            "b_match_first", "master_catches_up", "clash", "align_before_clash",
            "return_before_clash", "boundary", "cup_day", "b_fixture_unknown")]
        texts += [T.refusal(birthcheck.Refusal(c, (A_TOK,)), N) for c in (
            "not_day_zero", "different_setup", "no_league", "members_differ")]
        texts.append(T.question([gate.Finding("jump", gate.ASK, (1, D(2026, 1, 1), D(2026, 1, 2)))], N))
        for t in texts:
            self.assertNotIn("0x", t)
            self.assertNotIn(str(A_TOK), t)
            self.assertNotIn(str(B_TOK), t)
        # a technical detail may carry anything
        self.assertIn("0x52", T.finding(gate.Finding("sync_error", gate.STOP, ("0x52 bad",)), N))


# Task 14-1: the codes the pure layer produces, with the data shape it gives
DEAL_BLOCKED = {
    "loan_not_ended": (3, 88, D(2026, 12, 31)),
    "deal_date_passed": (3, D(2026, 8, 10), "master"),
    "deal_slave_changed": (3, 17),
    "deals_unknown": (2, 4),
}
DEAL_REASONS = {"deal_to_write": ("master", (3,)), "deal_to_slave": ("slave", (3,))}
DEAL_RESTORE_LINES = ("deal_dropped_restore", "deal_rolled_back", "deal_loan_back", "deal_back_restore",
                      "deal_new_back")


def warned(code, data=()):
    """A Move with the warning `code` (Task 14-1)."""
    return dataclasses.replace(move("clash"), warning=code, warning_data=data)


# Part 14-4 (N19b): the hold's second way out, «Dimentica gli affari», with what it does not do
# R87 (m-3): first what to check in the game, then what to press
FORGET_ONE = (" Oppure puoi controllare nel gioco se l'affare c'è in tutti e due i mondi o in nessuno dei "
              "due; se è così, premi «Dimentica gli affari»: DualML lo toglie dall'elenco degli affari, ma "
              "non lo annulla nei salvataggi.")
FORGET_MANY = (" Oppure puoi controllare nel gioco se ogni affare c'è in tutti e due i mondi o in nessuno "
               "dei due; se è così, premi «Dimentica gli affari»: DualML li toglie dall'elenco degli affari, "
               "ma non li annulla nei salvataggi.")



class F3TextTest(unittest.TestCase):
    """F-3 (design sec 2.3; brief Part 4): the texts of the turn rule while the master must wait,
    after a clash, the early warnings, the ask of [Q2-A]."""
    U, S1, DM = D(2027, 3, 14), D(2027, 3, 18), D(2027, 3, 18)

    def test_permanent_stops_never_offer_a_restore(self):
        for code in T.PERMANENT_STOPS:
            with self.subTest(code=code):
                kind, data = GATE[code]
                for text in (T.blocked(code, N, data), T.finding(gate.Finding(code, kind, data), N)):
                    self.assertIn("Ripristinare una copia non serve", text)
                    self.assertNotRegex(text, "[Rr]ipristina([^a-z]|$)")
                    self.assertIn("Con il programma questa coppia non va oltre questo scontro.", text)
                    self.assertTrue(text.endswith("Nessuna scrittura."))

    def test_the_stop_texts(self):
        self.assertEqual(T.blocked("clash_on_lived_day", N, (D(2027, 1, 31),)),
                         "Lo scontro diretto del 31/01/2027 è stato giocato nella master proprio il "
                         "31/01/2027, un giorno che la slave deve passare da sola: la slave non può "
                         "passarlo senza giocare la sua copia dello scontro, e non può saltarlo." + T.PERMANENT_TAIL)
        self.assertEqual(T.blocked("clash_leg_b_match", N, GATE["clash_leg_b_match"][1]),
                         "Dopo lo scontro diretto del 14/03/2027 il gioco della master è andato "
                         "avanti da solo e ha simulato la partita di Benevento del 17/03/2027 (n. "
                         "6073)." + T.PERMANENT_TAIL)
        passed = T.blocked("clash_leg_passed", N, GATE["clash_leg_passed"][1])
        self.assertIn("Ripristina una copia di prima dello scontro", passed)     # a restore helps
        moves = T.blocked("clash_ai_moves", N, GATE["clash_ai_moves"][1])
        self.assertIn("Puoi ripristinare una copia di prima dello scontro", moves)
        self.assertTrue(moves.endswith("può succedere di nuovo."))
        self.assertIn("spostato 1 giocatore di Benevento", T.blocked("clash_ai_moves", N, (1, self.U)))
        self.assertIn("la mossa si annulla", T.blocked("clash_ai_moves", N, (1, self.U)))
        # the steps' stop findings say the turn rule's text
        for code in T.CLASH_STOPS:
            kind, data = GATE[code]
            self.assertEqual(T.finding(gate.Finding(code, kind, data), N), T.blocked(code, N, data))

    def test_the_reasons(self):
        r = lambda reason, data, **kw: T.reason(move(reason, "slave", data=data), N, **kw)
        dc = D(2027, 2, 5)
        clause = ", senza giocare lo scontro diretto del 05/02/2027 (si gioca nella master)."
        self.assertEqual(r("boundary", (D(2027, 1, 31), dc)),
                         "Il 31/01/2027 la slave deve passarlo da sola: avanza con Benevento fino al "
                         "giorno dopo" + clause)
        self.assertEqual(r("loan_end_first", (D(2027, 1, 30), 88)),
                         "Il prestito di Giulio Vinciati finisce il 30/01/2027: la slave deve "
                         "passare quel giorno prima della master. Avanza con Benevento fino al "
                         "giorno dopo.")
        self.assertTrue(r("loan_end_first", (D(2027, 1, 30), 88, dc)).endswith(clause))
        self.assertEqual(r("window_slave_first", (D(2027, 1, 5),)),
                         "Mercato aperto: la master non supera la slave. Avanza prima con Benevento "
                         "fino alla prossima fermata.")
        self.assertTrue(r("window_slave_first", (D(2027, 1, 5), dc)).endswith(clause))
        behind = r("ai_moves_meet", (2, D(2027, 1, 5)))
        self.assertEqual(behind, "La IA della master ha spostato 2 giocatori di Benevento: si "
                                 "rimettono a posto con i due mondi fermi nello stesso giorno. La "
                                 "master non deve superare il 05/01/2027: avanza prima con Benevento "
                                 "fino alla prossima fermata.")
        self.assertEqual(r("ai_moves_meet", (2, D(2027, 1, 5)), master_date=D(2027, 1, 3)), behind)
        ahead = r("ai_moves_meet", (1, D(2027, 2, 4), dc), master_date=D(2027, 2, 4))
        self.assertEqual(ahead, "La IA della master ha spostato 1 giocatore di Benevento e la master "
                                "è già al 04/02/2027: avanza con Benevento senza salto, senza giocare "
                                "lo scontro diretto del 05/02/2027 (si gioca nella master). La mossa "
                                "si annulla nel primo giorno in cui il gioco si ferma in tutti e due "
                                "i mondi.")
        self.assertEqual(T.reason(move("ai_moves_undo", may=False, data=(2,)), N),
                         "La IA della master ha spostato 2 giocatori di Benevento e i due mondi sono "
                         "allo stesso giorno: premi «Esegui passaggio» (dalla slave il programma "
                         "passa prima alla master); il passaggio nella master annulla le mosse. Non "
                         "avanzare.")
        # stage 24 D-f / D-b: the slave's date, not «oggi» (the advice shows it in the master
        # too); after the match the game goes on by itself, so the worlds meet later
        self.assertEqual(r("b_match_meet", (D(2027, 1, 5), 2)),
                         "Benevento gioca il 05/01/2027: gioca la partita nella slave. Dopo la "
                         "partita il gioco va avanti da solo fino alla prossima fermata: lì segui "
                         "il consiglio. Le mosse della IA su Benevento si annullano nel primo giorno "
                         "in cui il gioco si ferma in tutti e due i mondi.")
        self.assertTrue(r("b_match_meet", (D(2027, 1, 5), 1)).endswith(
            "La mossa della IA su Benevento si annulla nel primo giorno in cui il gioco si ferma "
            "in tutti e due i mondi."))
        self.assertEqual(r("clash_jump", (D(2027, 2, 1), D(2027, 2, 4))),
                         "Lo scontro diretto del 01/02/2027 è stato giocato nella master: premi "
                         "«Esegui passaggio», che porta Benevento al 04/02/2027 con il risultato e "
                         "le presenze (ti chiede conferma del salto). Nella slave non avanzare: lì "
                         "lo scontro non va giocato.")

    def test_the_notes(self):
        f = lambda code, data: T.finding(gate.Finding(code, gate.NOTE, data), N)
        self.assertEqual(f("ai_moves_meet", (2, D(2027, 2, 4))),
                         "Per ora non porto nulla: le mosse della IA su Benevento si annullano quando "
                         "i due mondi saranno fermi nello stesso giorno.")
        self.assertIn("la mossa della IA", f("ai_moves_meet", (1, D(2027, 2, 4))))
        self.assertEqual(T.finding(gate.Finding("result_not_in_master", gate.STOP, (3684,)), N),
                         "Una partita di Benevento (n. 3684) giocata nella slave non ha il suo "
                         "risultato nella master, che è più avanti: nessuna scrittura. Per continuare "
                         "ripristina una copia di sicurezza di prima che la master superasse la data "
                         "di quella partita.")
        self.assertEqual(T.finding(gate.Finding("deadline_jump", gate.STOP,
                                                (D(2027, 1, 31), D(2027, 2, 1))), N),
                         "Il 31/01/2027 è l'ultimo giorno di mercato: la slave deve passarlo da sola, "
                         "non si può saltare. Nessuna scrittura. Segui il consiglio; se ti manda di "
                         "nuovo qui, ripristina una copia di sicurezza di prima che la master "
                         "superasse il 31/01/2027.")

    def test_the_ahead_lines(self):
        from dualml.sync import proven
        from unittest import mock
        m = dataclasses.replace(move("clash"), ahead=(
            ("ahead_clash_on_lived_day", (D(2027, 1, 31),)),
            ("ahead_clash_leg_lived_day", (D(2027, 1, 29), D(2027, 1, 31), D(2027, 2, 4))),
            ("ahead_clash_leg_b_match", (self.U, D(2027, 3, 17), self.S1)),
            ("ahead_clash_leg_loan_end", (self.U, D(2027, 3, 16), 88, self.S1))))
        lines = T.ahead(m, N)
        self.assertEqual(lines[0], "Avviso: lo scontro diretto del 31/01/2027 cade in un giorno che "
                                   "la slave deve passare da sola. Con il programma la coppia non "
                                   "potrà andare oltre quello scontro.")
        self.assertEqual(lines[1], "Avviso: dopo lo scontro diretto del 29/01/2027 il gioco della "
                                   "master andrà avanti da solo fino al 04/02/2027, oltre il "
                                   "31/01/2027 che la slave deve passare da sola. Se il gioco non si "
                                   "ferma prima, la coppia non potrà andare oltre quello scontro.")
        self.assertEqual(lines[2], "Avviso: dopo lo scontro diretto del 14/03/2027 il gioco della "
                                   "master andrà avanti da solo fino al 18/03/2027, e il 17/03/2027 "
                                   "Benevento ha un'altra partita: la simulerà la master. Se il gioco "
                                   "non si ferma prima, la coppia non potrà andare oltre quello "
                                   "scontro.")
        self.assertEqual(lines[3], "Avviso: il prestito di Giulio Vinciati finisce il 16/03/2027, nei "
                                   "giorni che il gioco della master farà da solo dopo lo scontro "
                                   "diretto del 14/03/2027. Se il gioco non si ferma prima, la coppia "
                                   "non potrà andare oltre quello scontro.")
        with mock.patch.object(proven, "CLASH_LEG_ACCEPT", True):
            self.assertTrue(T.ahead(m, N)[2].endswith(
                "la simulerà la master, e al passaggio dopo lo scontro ti chiederò se accetti quella "
                "partita come l'ha simulata il gioco: non la giocherai tu."))
        self.assertEqual(T.ahead(move("clash"), N), [])

    def test_the_q2a_ask_in_the_question(self):
        jump = gate.Finding("jump", gate.ASK, (4, self.U, self.DM))
        ask = gate.Finding("clash_leg_b_match", gate.ASK, (self.U, (6073,), D(2027, 3, 17)))
        text = T.question([jump, ask], N)
        self.assertIn("Dopo lo scontro diretto del 14/03/2027 il gioco della master ha simulato la "
                      "partita di Benevento del 17/03/2027 (n. 6073). Accetti quella partita come "
                      "l'ha simulata il gioco? Con «Sì» porto Benevento al 18/03/2027 con quella "
                      "partita già giocata: formazione, risultato, presenze, cartellini e infortuni "
                      "sono quelli del gioco, ed è valida anche un'eventuale eliminazione. Con «No» "
                      "non scrivo niente, e la coppia resta ferma qui.", text)
        self.assertNotIn("anche all'altra domanda", text)
        kept = gate.Finding("clash_kept_b", gate.ASK, (self.U, 680))
        both = T.question([jump, ask, kept], N)
        self.assertIn("Se rispondi «Sì» anche all'altra domanda, Benevento tiene le tue modifiche "
                      "della slave e perde le presenze dello scontro e di questa partita.", both)
        self.assertIn(T.CLASH_KEPT_B_NO, both)
        self.assertNotIn("Ripristinare", T.finding(ask, N))


class ForgetTextTest(unittest.TestCase):
    """Part 14-4 (OPEN-2, the owner's decision of 05/12, option 1): every text of «Dimentica gli
    affari», verbatim; each says what the command does not do (it does not undo in the saves what a
    deal already wrote there)."""
    NAMES = T.Names("Milan", "Benevento", {}, {88: "Giulio Vinciati", 99: "Mario Rossi"})

    def test_button_and_title(self):
        self.assertEqual((T.FORGET_DEALS_BUTTON, T.FORGET_DEALS_TITLE), ("Dimentica gli affari",) * 2)

    def test_the_question(self):
        many = T.forget_question([(4, "sale_ab", 99, "master_written"), (3, "loan_ab_1231", 88, "done")],
                                 self.NAMES)
        self.assertEqual(many,
                         "Dimenticare gli affari n. 3, 4? DualML li toglie dall'elenco degli affari e smette "
                         "di seguirli, ma non li annulla nei salvataggi e non scrive nulla nel gioco: quello "
                         "che un affare ha già scritto in un mondo resta in quel mondo.\n\n"
                         "- n. 3 Prestito da Milan a Benevento fino al 31/12, Giulio Vinciati: per DualML era "
                         "«fatto».\n"
                         "- n. 4 Cessione da Milan a Benevento, Mario Rossi: per DualML era «scritto nella "
                         "master».\n\n"
                         "Se un affare è in un mondo e non nell'altro, DualML non lo porta più nell'altro "
                         "mondo, i due mondi restano diversi su quel giocatore e il prossimo passaggio può "
                         "fermarsi. Di un prestito DualML non "
                         "segue più la fine e non propone più il riscatto. Rispondi sì solo se nel gioco ogni "
                         "affare c'è in tutti e due i mondi o in nessuno dei due; altrimenti rispondi no e "
                         "ripristina un'altra copia di sicurezza. Se più avanti ripristini una copia fatta "
                         "prima di adesso, DualML può rimettere questi affari nell'elenco: il Registro lo "
                         "dirà.")
        one = T.forget_question([(4, "sale_ab", 99, "master_written")], self.NAMES)
        self.assertEqual(one,
                         "Dimenticare l'affare n. 4? DualML lo toglie dall'elenco degli affari e smette di "
                         "seguirlo, ma non lo annulla nei salvataggi e non scrive nulla nel gioco: quello che "
                         "l'affare ha già scritto in un mondo resta in quel mondo.\n\n"
                         "- n. 4 Cessione da Milan a Benevento, Mario Rossi: per DualML era «scritto nella "
                         "master».\n\n"
                         "Se l'affare è in un mondo e non nell'altro, DualML non lo porta più nell'altro "
                         "mondo, i due mondi restano diversi su quel giocatore e il prossimo passaggio può "
                         "fermarsi. Rispondi sì solo se nel "
                         "gioco l'affare c'è in tutti e due i mondi o in nessuno dei due; altrimenti rispondi "
                         "no e ripristina un'altra copia di sicurezza. Se più avanti ripristini una copia "
                         "fatta prima di adesso, DualML può rimettere l'affare nell'elenco: il Registro lo "
                         "dirà.")
        # an option, or a loan whose function is not known (its kind): the loan sentence too
        for function in ("option_owner_a", "loan_ba"):
            with self.subTest(function):
                self.assertIn("Di un prestito DualML non segue più la fine",
                              T.forget_question([(5, function, 88, "done")], self.NAMES))

    def test_the_registro_line(self):
        self.assertEqual(T.deal_forgotten(4, "sale_ab", 99, "master_written", self.NAMES),
                         "Affare n. 4 dimenticato (Cessione da Milan a Benevento, Mario Rossi; per DualML "
                         "era «scritto nella master»): DualML non lo segue più. Non è stato annullato nei "
                         "salvataggi: se un mondo lo contiene, lì resta.")
        # a player no longer in the squads read: his number, never an empty name
        self.assertIn("giocatore n. 7", T.deal_forgotten(3, "swap", 7, "done", self.NAMES))

    def test_the_refusals(self):
        # R87 (m-2): true also for a pair with deals and no hold
        self.assertEqual(T.FORGET_NOT_HELD,
                         "Non c'è niente da dimenticare con «Dimentica gli affari»: si usa solo mentre la "
                         "coppia è ferma per un ripristino che non dice quali affari contiene, e ora la coppia "
                         "non è ferma per questo. Niente è cambiato.")
        self.assertEqual(T.FORGET_NO_LIST.format(again=T.AGAIN_WINDOW),
                         "Affari non dimenticati, niente è cambiato: in questo momento non riesco a leggere "
                         "l'elenco delle copie di sicurezza, che DualML deve conoscere per ricordare quali "
                         "copie contengono ancora questi affari. Aspetta un momento e premi di nuovo il "
                         "pulsante.")
        self.assertEqual(T.forget_not_written(fileio.Busy("C:\\x\\coppia.json"), T.AGAIN_COMMAND),
                         "Affari non dimenticati, niente è cambiato: non riesco a scrivere il file "
                         "coppia.json di DualML (il file coppia.json è aperto in un altro programma). La "
                         "coppia resta ferma come prima. Se un altro programma tiene aperto coppia.json, "
                         "chiudilo; se il file è di sola lettura, togli la sola lettura. Poi ripeti il "
                         "comando.")
        # R87 (m-1): no program assumed - the write may also fail on a read-only file or a full disk
        self.assertNotIn("Chiudi il programma che lo sta usando",
                         T.forget_not_written(OSError(28, "No space left on device"), T.AGAIN_WINDOW))

    def test_recover_slot_refused_after_a_forget(self):
        # R87 (SHOULD-1): it names the forget, not «un ripristino» (true also for a copy made after
        # the forget that a later «Ripristina» of an older copy left behind), and its whole-copy way
        # out is never the way back into the hold
        self.assertEqual(T.recover_forgotten_refused(3, (1,), 5),
                         "Recupero non eseguito, niente è stato toccato. Per la copia di sicurezza n. 3 "
                         "DualML non sa più in quali mondi c'è l'affare n. 1, che gli hai fatto dimenticare: "
                         "recuperare un solo slot da questa copia potrebbe lasciarlo in un mondo e non "
                         "nell'altro. Per recuperare uno slot usa una copia fatta dopo la n. 5, se c'è; "
                         "oppure ripristina con «Ripristina» (i due slot insieme) tutta questa copia: così "
                         "torna a quella copia anche l'altro slot, e quello che hai giocato dopo in quel mondo "
                         "si perde. DualML giudica quella copia sugli affari che conosceva quando è stata "
                         "fatta, e se rimette l'affare nell'elenco il Registro lo dice.")
        # the forget's own copy: a whole restore of it holds again, so an older one is named
        self.assertEqual(T.recover_forgotten_refused(5, (1, 2), 5, whole=False),
                         "Recupero non eseguito, niente è stato toccato. Per la copia di sicurezza n. 5 "
                         "DualML non sa più in quali mondi ci sono gli affari n. 1, 2, che gli hai fatto "
                         "dimenticare: recuperare un solo slot da questa copia potrebbe lasciarne uno in un "
                         "mondo e non nell'altro. Per recuperare uno slot usa una copia fatta dopo la n. 5, "
                         "se c'è; oppure ripristina con «Ripristina» (i due slot insieme) una copia più "
                         "vecchia di questa (ripristinare tutta questa copia fermerebbe di nuovo la coppia): "
                         "così torna a quella copia anche l'altro slot, e quello che hai giocato dopo in quel "
                         "mondo si perde. DualML giudica quella copia sugli affari che conosceva quando è "
                         "stata fatta, e se rimette qualcuno di quegli affari nell'elenco il Registro lo "
                         "dice.")
        # a copy whose number is not known (never from the window): no «n. None»
        self.assertEqual(T.recover_forgotten_refused(None, (1,), 5),
                         T.recover_forgotten_refused(3, (1,), 5).replace(
                             "la copia di sicurezza n. 3", "questa copia di sicurezza"))
        self.assertNotIn("None", T.recover_forgotten_refused(None, (1,), 5))
        for text in (T.recover_forgotten_refused(3, (1,), 5), T.recover_forgotten_refused(5, (1, 2), 5)):
            self.assertNotIn("ripristino che", text)

    def test_user_clubs_deal_of_a_forgotten_deal(self):
        # R87: a player of a deal the owner made DualML forget: not «nei menu del gioco» as a fact
        n = T.Names("Milan", "Benevento", {}, {88: "Giulio Vinciati", 99: "Mario Rossi"},
                    forgotten={88: (4, 42)})
        f = gate.Finding("user_clubs_deal", gate.STOP, (88, 0x05ED410F, 0x001F4023))
        # F-8 (texts 132 / 133): «è al {a}» read wrongly with a club name («al Roma»): «nella rosa
        # di», right for any name
        self.assertEqual(T.finding(f, n),
                         "Giulio Vinciati è nella rosa di Milan in un mondo e in quella di Benevento "
                         "nell'altro, ed è il giocatore "
                         "dell'affare n. 4, che hai fatto dimenticare a DualML: forse quell'affare è rimasto "
                         "in un mondo solo, oppure il giocatore è stato spostato nei menu del gioco. Nessuna "
                         "scrittura: chiudi il gioco e ripristina con «Ripristina» (i due slot insieme) una "
                         "copia di sicurezza fatta prima della n. 42: DualML la giudica come prima di "
                         "dimenticare l'affare, e se lo rimette nell'elenco il Registro lo dice.")
        roma = T.Names("AS Roma", "Wrexham AFC", {}, {88: "Giulio Vinciati"}, forgotten={88: (4, 42)})
        self.assertTrue(T.finding(f, roma).startswith(
            "Giulio Vinciati è nella rosa di AS Roma in un mondo e in quella di Wrexham AFC nell'altro"))
        # another player: the text of before
        other = gate.Finding("user_clubs_deal", gate.STOP, (99, 0x05ED410F, 0x001F4023))
        self.assertEqual(T.finding(other, n),
                         "Mario Rossi è passato tra Milan e Benevento nei menu del gioco: gli affari tra i "
                         "due club si fanno dalla finestra di DualML. Nessuna scrittura: ripristina una copia "
                         "di sicurezza di prima di quel passaggio.")
        # the names of before (no `forgotten`): the text of before
        self.assertIn("nei menu del gioco: gli affari", T.finding(f, self.NAMES))
        # R88 (m-a): no copy from before the forget known: no copy named, a way out checked in the game
        n = T.Names("Milan", "Benevento", {}, {88: "Giulio Vinciati"}, forgotten={88: (4, None)})
        self.assertEqual(T.finding(f, n),
                         "Giulio Vinciati è nella rosa di Milan in un mondo e in quella di Benevento "
                         "nell'altro, ed è il giocatore "
                         "dell'affare n. 4, che hai fatto dimenticare a DualML: forse quell'affare è rimasto "
                         "in un mondo solo, oppure il giocatore è stato spostato nei menu del gioco. Nessuna "
                         "scrittura: controlla nel gioco in quale squadra è il giocatore nei due mondi; per "
                         "andare avanti chiudi il gioco e ripristina con «Ripristina» (i due slot insieme) una "
                         "copia di sicurezza in cui il giocatore è nella stessa squadra in tutti e due i "
                         "mondi.")

    def test_every_text_says_what_it_does_not_do(self):
        n = self.NAMES
        texts = [T.forget_question([(4, "sale_ab", 99, "master_written")], n),
                 T.forget_question([(4, "sale_ab", 99, "done"), (5, "swap", 88, "done")], n),
                 T.deal_forgotten(4, "sale_ab", 99, "done", n),
                 T.blocked("deals_unknown", n, (4,)), T.blocked("deals_unknown", n, (2, 4))]
        for text in texts:
            with self.subTest(text[:30]):
                self.assertRegex(text, r"[Nn]on è stato annullato nei salvataggi|"
                                       r"non (lo|li) annulla nei salvataggi")
                self.assertNotIn("0x", text)
                self.assertNotIn("Dettaglio tecnico", text)


class DealTextTest(unittest.TestCase):
    def test_every_deal_code_has_a_text(self):
        from dualml.sync import deals
        for code, data in DEAL_BLOCKED.items():
            with self.subTest(code):
                text = T.blocked(code, N, data, 9)
                self.assertTrue(text)
                self.assertNotIn("Dettaglio tecnico", text)
                self.assertEqual(T.reason(move("", may=False, blocked=code, data=data), N),
                                 T.blocked(code, N, data))
        for code, (world, data) in DEAL_REASONS.items():
            with self.subTest(code):
                text = T.reason(move(code, world, False, data=data), N)
                self.assertTrue(text)
                self.assertNotIn("Dettaglio tecnico", text)
        for code in DEAL_RESTORE_LINES:
            for version in (12, None):
                with self.subTest(code, version=version):
                    self.assertNotIn("Dettaglio tecnico", T.restore_line(code, 3, version, N))
        self.assertEqual(set(T.DEAL_FUNCTION_NAMES), set(deals.FUNCTIONS))
        self.assertEqual(set(T.DEAL_STATE_NAMES), set(deals.STATES))
        self.assertTrue(T.warning(warned("option_due", (3, 88, D(2026, 12, 31))), N))

    def test_deal_reason_texts(self):
        self.assertEqual(T.reason(move("deal_to_write", may=False, data=(3,)), N),
                         "Affare n. 3 registrato: premi «Esegui passaggio» per scriverlo nella master. "
                         "Non avanzare in nessuno dei due mondi.")
        self.assertEqual(T.reason(move("deal_to_slave", "slave", False, data=(3,)), N),
                         "Affare n. 3 scritto nella master: premi «Esegui passaggio» per portarlo nella "
                         "slave. Non avanzare in nessuno dei due mondi.")

    def test_deal_blocked_texts(self):
        self.assertEqual(T.blocked("loan_not_ended", N, (3, 88, D(2026, 12, 31))),
                         "Il prestito di Giulio Vinciati doveva finire il 31/12/2026, ma in un mondo non "
                         "è finito: nessuna scrittura. Chiudi il gioco e ripristina una copia di sicurezza "
                         "di prima del 31/12/2026.")
        self.assertEqual(T.blocked("deal_date_passed", N, (3, D(2026, 8, 10), "master")),
                         "L'affare n. 3 è stato registrato il 10/08/2026, ma la master ora è a un'altra "
                         "data: non si può più scrivere. Nessuna scrittura: annullalo dall'elenco degli "
                         "affari e, se vuoi, registralo di nuovo.")
        # R71 (2): the master still at the deal's date, the slave elsewhere
        self.assertEqual(T.blocked("deal_date_passed", N, (3, D(2026, 8, 10), "slave")),
                         "L'affare n. 3 è stato registrato il 10/08/2026, ma la slave ora è a un'altra "
                         "data: non si può più scrivere. Nessuna scrittura: annullalo dall'elenco degli "
                         "affari e, se vuoi, registralo di nuovo.")
        self.assertEqual(T.blocked("deal_slave_changed", N, (3, 17)),
                         "L'affare n. 3 è scritto nella master, ma la rosa di Benevento nella slave non è "
                         "più quella che la master ha visto quando l'ha scritto (cambiata nella slave, o "
                         "riportata indietro da un ripristino): non si può portare nella slave. Nessuna "
                         "scrittura: chiudi il gioco, ripristina la copia n. 17 (di prima che l'affare "
                         "fosse scritto nella master) e registra di nuovo l'affare.")
        self.assertEqual(T.blocked("deal_slave_changed", N, (3, None)),
                         "L'affare n. 3 è scritto nella master, ma la rosa di Benevento nella slave non è "
                         "più quella che la master ha visto quando l'ha scritto (cambiata nella slave, o "
                         "riportata indietro da un ripristino): non si può portare nella slave. Nessuna "
                         "scrittura: chiudi il gioco, ripristina una copia di sicurezza di prima che "
                         "l'affare fosse scritto nella master e registra di nuovo l'affare.")
        # m-4 (R76): the copies that can be restored named when known; the old flat shape (no
        # copy known) still reads
        self.assertEqual(T.blocked("deals_unknown", N, (2, 4), 25),
                         "ATTENZIONE: la copia ripristinata non dice se contiene gli affari n. 2, 4: "
                         "DualML non sa più in che stato sono e non scrive nulla. Chiudi il gioco e "
                         "ripristina con «Ripristina» un'altra copia di sicurezza dell'elenco." + FORGET_MANY)
        self.assertEqual(T.blocked("deals_unknown", N, (4,)),
                         "ATTENZIONE: la copia ripristinata non dice se contiene l'affare n. 4: DualML "
                         "non sa più in che stato è e non scrive nulla. Chiudi il gioco e ripristina "
                         "con «Ripristina» un'altra copia di sicurezza dell'elenco." + FORGET_ONE)
        self.assertEqual(T.blocked("deals_unknown", N, ([4], 13, None), 14),
                         "ATTENZIONE: la copia ripristinata non dice se contiene l'affare n. 4: DualML "
                         "non sa più in che stato è e non scrive nulla. Chiudi il gioco e ripristina "
                         "con «Ripristina» la copia di sicurezza n. 13 (i due slot insieme): di quella "
                         "DualML sa quali affari contiene." + FORGET_ONE)
        self.assertEqual(T.blocked("deals_unknown", N, ([4], 13, 15), 14),
                         "ATTENZIONE: la copia ripristinata non dice se contiene l'affare n. 4: DualML "
                         "non sa più in che stato è e non scrive nulla. Chiudi il gioco e ripristina "
                         "con «Ripristina» la copia di sicurezza n. 15, che rimette l'affare com'era "
                         "prima del ripristino che l'aveva cambiato, oppure la copia di sicurezza n. 13." + FORGET_ONE)
        self.assertEqual(T.blocked("deals_unknown", N, ([2, 4], None, 15), 14),
                         "ATTENZIONE: la copia ripristinata non dice se contiene gli affari n. 2, 4: "
                         "DualML non sa più in che stato sono e non scrive nulla. Chiudi il gioco e "
                         "ripristina con «Ripristina» la copia di sicurezza n. 15, che rimette gli "
                         "affari com'erano prima del ripristino che li aveva cambiati." + FORGET_MANY)
        # B-I-1: the timeline refusal and the deal put back
        self.assertEqual(T.recover_timeline_refused(15, (1,)),
                         "Recupero non eseguito, niente è stato toccato. La copia di sicurezza n. 15 è di "
                         "prima di un ripristino che ha cambiato l'affare n. 1: lo slot recuperato e "
                         "l'altro non sarebbero d'accordo su quell'affare. Ripristina tutta la copia con "
                         "«Ripristina» (i due slot insieme).")
        self.assertEqual(T.recover_timeline_refused(15, (1, 2)),
                         "Recupero non eseguito, niente è stato toccato. La copia di sicurezza n. 15 è di "
                         "prima di un ripristino che ha cambiato gli affari n. 1, 2: lo slot recuperato e "
                         "l'altro non sarebbero d'accordo su quegli affari. Ripristina tutta la copia con "
                         "«Ripristina» (i due slot insieme).")
        self.assertEqual(T.restore_line("deal_back_restore", 1, 15, N),
                         "Affare n. 1: rimesso com'è nella copia di sicurezza n. 15.")
        # R79 (6): a recorded deal that comes back is registered again, never "as in copy V"
        self.assertEqual(T.restore_line("deal_new_back", 1, 15, N),
                         "Affare n. 1 di nuovo registrato: non è ancora scritto nella master.")
        # the detail the pair file holds reads back into the same text (appsync's shape)
        from dualml import appsync, pair
        from dualml.sync.deals import Deal
        held = pair.after_restore(pair.Pair(a=3, b=7, born=True, deals=(
            Deal(2, "loan_ab", D(2026, 8, 10), 88, 1, months=6, state="done", master_version=1,
                 slave_version=2),), next_deal=3), None)
        data, version = appsync.decode_detail(held.blocked_detail)
        self.assertEqual(T.blocked(held.blocked, N, data, version), T.blocked("deals_unknown", N, (2,)))

    def test_option_due_warning(self):
        m = warned("option_due", (3, 88, D(2026, 12, 31)))
        self.assertEqual(T.warning(m, N),
                         "Il prestito di Giulio Vinciati con diritto di riscatto finisce il "
                         "31/12/2026: se vuoi esercitarlo, fallo prima.")
        self.assertEqual(T.warning(move("clash"), N), "")
        self.assertEqual(T.warning(warned("zzz"), N),
                         "Sincronizzazione non possibile: nessuna scrittura. Dettaglio tecnico: zzz")

    def test_deal_lines_and_states(self):
        self.assertEqual(T.deal_line(3, "sale_ab", 88, N), "Affare n. 3: Cessione da Milan a Benevento, "
                                                           "Giulio Vinciati.")
        self.assertEqual(T.deal_line(4, "loan_ba_jan_1y", 77, N),
                         "Affare n. 4: Prestito di 1 anno da Benevento a Milan chiesto a gennaio (fino al "
                         "31/12, dopo il cambio di stagione), giocatore n. 77.")
        names = {f: T.function_name(f, N) for f in T.DEAL_FUNCTION_NAMES}
        self.assertEqual(names, {
            "sale_ab": "Cessione da Milan a Benevento", "sale_ba": "Cessione da Benevento a Milan",
            "swap": "Scambio con conguaglio",
            "loan_ab_1231": "Prestito da Milan a Benevento fino al 31/12",
            "loan_ab_0630": "Prestito da Milan a Benevento fino al 30/06",
            "loan_ba_1231": "Prestito da Benevento a Milan fino al 31/12",
            "loan_ba_0630": "Prestito da Benevento a Milan fino al 30/06",
            "loan_ab_jan_1y": "Prestito di 1 anno da Milan a Benevento chiesto a gennaio (fino al 31/12, "
                              "dopo il cambio di stagione)",
            "loan_ba_jan_1y": "Prestito di 1 anno da Benevento a Milan chiesto a gennaio (fino al 31/12, "
                              "dopo il cambio di stagione)",
            "option_owner_a": "Riscatto di un giocatore prestato da Milan",
            "option_owner_b": "Riscatto di un giocatore prestato da Benevento"})
        self.assertEqual(T.function_name("zzz", N), "zzz")
        self.assertEqual([T.deal_state(s) for s in ("new", "master_written", "done", "ended", "exercised")],
                         ["registrato", "scritto nella master", "fatto", "prestito finito", "riscattato"])
        self.assertEqual(T.deal_state("zzz"), "zzz")

    def test_restore_lines(self):
        self.assertEqual(T.restore_line("deal_dropped_restore", 3, 12, N),
                         "Affare n. 3 annullato dal ripristino della copia n. 12.")
        self.assertEqual(T.restore_line("deal_dropped_restore", 3, None, N),
                         "Affare n. 3 annullato dal ripristino di una copia di sicurezza.")
        self.assertEqual(T.restore_line("deal_rolled_back", 3, 12, N),
                         "Affare n. 3: con il ripristino della copia n. 12 la slave è tornata a prima "
                         "dell'affare. Si riporta nella slave solo se la rosa di Benevento nella slave è "
                         "quella che la master ha visto; altrimenti DualML si ferma e dice quale copia "
                         "ripristinare.")
        self.assertEqual(T.restore_line("deal_loan_back", 3, 12, N),
                         "Prestito dell'affare n. 3: dopo il ripristino della copia n. 12 il riscatto non "
                         "c'è più e il prestito torna in corso.")
        self.assertIn("con il ripristino di una copia di sicurezza la slave",
                      T.restore_line("deal_rolled_back", 3, None, N))
        self.assertIn("dopo il ripristino di una copia di sicurezza il riscatto",
                      T.restore_line("deal_loan_back", 3, None, N))
        self.assertEqual(T.restore_line("zzz", 3, 12, N),
                         "Sincronizzazione non possibile: nessuna scrittura. Dettaglio tecnico: zzz")

    def test_recover_deal_refused(self):
        self.assertEqual(T.recover_deal_refused(20, (3,)),
                         "Recupero non eseguito, niente è stato toccato. La copia n. 20 è di prima "
                         "dell'affare n. 3: la master tornerebbe senza l'affare e la slave resterebbe "
                         "com'è adesso. Ripristina tutta la copia con «Ripristina» (i due slot insieme).")
        self.assertEqual(T.recover_deal_refused(20, (3, 5)),
                         "Recupero non eseguito, niente è stato toccato. La copia n. 20 è di prima "
                         "degli affari n. 3, 5: la master tornerebbe senza quegli affari e la slave "
                         "resterebbe com'è adesso. Ripristina tutta la copia con «Ripristina» (i due "
                         "slot insieme).")


# Task 14-2: every refusal of a deal's recording, with the data `appsync.deal_refusals` gives
DEAL_REFUSALS = {
    "kind_not_proven": (("sale_ab",),
                        "Cessione da Milan a Benevento: non ancora provato sul gioco. Resta spento finché "
                        "l'accettazione non lo riprova."),
    "term_not_proven": (("bonus_win",),
                        "Bonus vittoria: non ancora provato sul gioco (il gioco lo tiene fuori dalla parte "
                        "di memoria che DualML scrive, e un modo per scriverlo non è conosciuto). Per fare "
                        "l'affare lascialo a «No»."),
    "pair_busy": ((), "C'è ancora un passaggio da finire: prima «Esegui passaggio»."),
    "dates_differ": ((), "Gli affari tra i due club si fanno con i due mondi alla stessa data: prima "
                         "allinea la slave."),
    "b_not_returned": ((), "Prima riporta nella master la rosa di Benevento."),
    "window_closed": ((), "Il mercato è chiuso."),
    "club_entries_unknown": ((B_TOK,), "Non riesco a leggere da un compagno di squadra le competizioni "
                                       "di Benevento: l'affare non si registra."),
    "no_option": ((), "Questo prestito non ha un diritto di riscatto ancora valido."),
    "newcomer_has_rows": ((A_TOK, 88),
                          "Giulio Vinciati ha ancora delle righe nella rosa di Milan (c'è già stato, oppure "
                          "il gioco lo tiene lì tra i giocatori del mercato): come il gioco lo riprende in "
                          "quel club non è ancora noto. L'affare non viene registrato e niente è stato "
                          "scritto; per ora con questo giocatore non si può fare."),
    "option_years_missing": ((), "Diritto di riscatto: scegli gli anni di contratto se riscattato (da 1 a "
                                 "5). Il gioco non li mostra nella richiesta di prestito, quindi li decidi "
                                 "tu."),
    "form_player_missing": ((), "Scegli il giocatore dell'affare."),
    "form_player_unknown": ((88,), "Giulio Vinciati non è più nella rosa di Milan né in quella di "
                                   "Benevento nella master: chiudi e riapri la finestra dell'affare."),
    "form_swap_sides": ((), "Scambio: scegli un giocatore di Milan e uno di Benevento."),
    "form_fee_missing": ((), "Scrivi il costo di trasferimento (0 se il giocatore passa senza costo)."),
    "form_fee_negative": ((), "Il costo di trasferimento non può essere negativo. Solo nello scambio il "
                              "conguaglio si scrive negativo, quando lo paga Benevento."),
    "form_wage_missing": ((88,), "Scrivi l'ingaggio annuale di Giulio Vinciati."),
    "form_years": ((88,), "Anni di contratto di Giulio Vinciati: da 1 a 5."),
    "form_months": ((), "Prestito: scegli «6 mesi» o «1 anno»."),
    "form_option_not_loan": ((), "Il diritto di riscatto si mette solo in un prestito."),
    "form_option_half": ((), "Diritto di riscatto: scrivi sia il costo del riscatto sia l'ingaggio se "
                             "riscattato."),
    "form_term_negative": (("solidarity",), "Solidarietà: il valore non può essere negativo."),
    "player_on_loan": ((88,), "Giulio Vinciati è in prestito: finché il prestito non finisce, o non viene "
                              "riscattato, non si può fare un altro affare con lui."),
}
TABLE_FULL = {
    "full": "La rosa di Milan occupa già tutti i 40 posti (giocatori in squadra e in prestito altrove): "
            "cedi o svincola un giocatore, oppure attendi la fine di un prestito in entrata, poi ripeti "
            "l'affare; mandare un giocatore in prestito non libera il posto.",
    "unknown": "DualML non riesce a riconoscere con certezza un posto da liberare nella rosa di Milan: "
               "l'affare non viene registrato e niente è stato scritto. Riprova dopo la prossima "
               "giornata; se il messaggio resta, segnalalo.",
    "table": "Nella rosa di Milan una delle tabelle che DualML scrive per chi arriva non ha più posti "
             "liberi: l'affare non viene registrato e niente è stato scritto. Riprova dopo la prossima "
             "giornata; se il messaggio resta, segnalalo.",
}


class DealRecordingTextTest(unittest.TestCase):
    """Task 14-2: the texts of recording a deal, its switch and its Registro lines, verbatim."""

    def test_every_refusal_text(self):
        for code, (data, want) in DEAL_REFUSALS.items():
            with self.subTest(code):
                self.assertEqual(T.deal_refusal(code, N, data), want)
        for case, want in TABLE_FULL.items():
            with self.subTest("table_full", case=case):
                self.assertEqual(T.deal_refusal("table_full", N, (A_TOK, case)), want)
        self.assertEqual(T.deal_refusal("no_such_code", N),
                         "Sincronizzazione non possibile: nessuna scrittura. Dettaglio tecnico: no_such_code")

    def test_term_names_cover_the_terms(self):
        from dualml.sync import deals
        self.assertEqual(set(T.DEAL_TERM_NAMES), set(deals.TERMS))
        self.assertEqual(T.DEAL_TERM_NAMES, {
            "release_fee": "Costo di rescissione", "bonus_appearance": "Bonus presenze",
            "bonus_win": "Bonus vittoria", "bonus_clean_sheet": "Zero gol subiti",
            "solidarity": "Solidarietà"})

    def test_fixed_lines(self):
        self.assertEqual(T.DEAL_RECORDED, "Affare registrato: si scrive nella master con «Esegui "
                                          "passaggio», poi passa alla slave.")
        self.assertEqual(T.option_end_shown(D(2028, 8, 31)),
                         "Se riscattato, il contratto scade il 31/08/2028 (data scelta da te: la regola "
                         "del gioco non è ancora nota).")
        self.assertEqual(T.NOT_PROBED, "Questa funzione non è mai stata fatta sul gioco: non ancora provato "
                                       "sul gioco, nemmeno per la prova di accettazione. Nessuna scrittura.")
        self.assertEqual(T.NOT_PROVEN_DEAL,
                         "Questa funzione è stata provata sul gioco solo con gli strumenti di prova, mai "
                         "con DualML: resta spenta finché l'accettazione non la riprova. Per la prova di "
                         "accettazione, solo su una coppia di prova: --prova-affari.")
        self.assertEqual(T.DEAL_NEEDS_MASTER.format(slot=3),
                         "Gli affari tra i due club si registrano con la master caricata: carica lo slot 3.")

    def test_deal_not_proven_step(self):
        # R76 (review B m-10): the window never sends the owner to `syncstep`
        self.assertEqual(T.deal_not_proven_step(4, "loan_ba_1231", N),
                         "L'affare n. 4 (Prestito da Benevento a Milan fino al 31/12) non si scrive dalla "
                         "finestra: la funzione non è ancora provata sul gioco. Nessuna scrittura: "
                         "annullalo dall'elenco degli affari.")
        self.assertNotIn("syncstep", T.deal_not_proven_step(4, "loan_ba_1231", N))

    def test_deal_events(self):
        want = {
            "deal_master_written": "Affare n. 3 scritto nella master e controllato: Giulio Vinciati.",
            "deal_done": "Affare n. 3 completato in entrambi i mondi: Giulio Vinciati.",
            "deal_exercised": "Prestito dell'affare n. 3 riscattato: Giulio Vinciati resta a Benevento.",
            "deal_ended": "Prestito dell'affare n. 3 finito: Giulio Vinciati è tornato a Benevento in "
                          "entrambi i mondi.",
            "deal_cancelled": "Affare n. 3 annullato: non era ancora stato scritto nella master.",
        }
        for code, text in want.items():
            with self.subTest(code):
                self.assertEqual(T.deal_event(code, 3, 88, N, "Benevento"), text)

    def test_cancel_refusals(self):
        self.assertEqual(T.cancel_refusal("cancel_not_new", 3),
                         "L'affare n. 3 è già scritto nella master: non si può più annullare.")
        self.assertEqual(T.cancel_refusal("cancel_pending", 3),
                         "C'è una scrittura ancora da controllare: annulla l'affare dopo il controllo.")
        self.assertEqual(T.cancel_refusal("cancel_unknown", 3), "Non c'è nessun affare n. 3.")

    def test_market_row_overwritten(self):
        names = T.Names("Milan", "Benevento", {}, {88: "Giulio Vinciati", 99: "Mario Rossi"})
        self.assertEqual(T.market_row_overwritten("Milan", 99, 88, names),
                         "Nella rosa di Milan il posto di Mario Rossi (giocatore del mercato) è andato a "
                         "Giulio Vinciati.")



class DealWriteRefusalTextTest(unittest.TestCase):
    """R74 (1), (5): the texts of a deal that cannot be written, and of a negative option fee."""

    def test_deal_write_refusal(self):
        free = (" Nessuna scrittura: cedi o svincola un giocatore di Milan e premi di nuovo «Esegui "
                "passaggio», oppure annulla l'affare dall'elenco degli affari.")
        cancel = " Nessuna scrittura: annulla l'affare dall'elenco degli affari."
        want = {
            ("table_full", ("full",)): "L'affare n. 3 non si può scrivere: la rosa di Milan occupa già tutti i "
                                       "40 posti (giocatori in squadra e in prestito altrove; mandare un "
                                       "giocatore in prestito non libera il posto)." + free,
            ("table_full", ("table",)): "L'affare n. 3 non si può scrivere: nella rosa di Milan una delle "
                                        "tabelle che DualML scrive per chi arriva non ha più posti liberi." + free,
            ("table_full", ("unknown",)): "L'affare n. 3 non si può scrivere: DualML non riesce a riconoscere "
                                          "con certezza un posto da liberare nella rosa di Milan." + cancel,
            ("newcomer_has_rows", (88,)): "L'affare n. 3 non si può scrivere: Giulio Vinciati ha ancora delle "
                                          "righe nella rosa di Milan (c'è già stato, oppure il gioco lo tiene lì "
                                          "tra i giocatori del mercato) e come il gioco lo riprende in quel club "
                                          "non è ancora noto." + cancel,
        }
        for (code, data), text in want.items():
            with self.subTest(code, data=data):
                self.assertEqual(T.deal_write_refusal(code, N, 3, "Milan", data), text)
        self.assertEqual(T.deal_write_refusal("table_full", N, 3, "Benevento", ("table",), "slave", 12),
                         "L'affare n. 3 non si può scrivere: nella rosa di Benevento una delle tabelle che "
                         "DualML scrive per chi arriva non ha più posti liberi. Nessuna scrittura: chiudi il "
                         "gioco, ripristina la copia n. 12 (di prima che l'affare fosse scritto nella master) "
                         "e registra di nuovo l'affare.")
        self.assertIn("ripristina una copia di sicurezza di prima che l'affare fosse scritto nella master",
                      T.deal_write_refusal("table_full", N, 3, "Benevento", ("table",), "slave", None))

    def test_negative_option_fee(self):
        self.assertEqual(T.deal_refusal("form_option_fee_negative", N),
                         "Costo del riscatto: il valore non può essere negativo.")


class DealWindowTextTest(unittest.TestCase):
    """Task 14-3: the labels of the deal window, verbatim (plan L610, L613; N39)."""

    def test_window_labels(self):
        self.assertEqual(T.DEAL_BUTTON, "Affare tra i due club")
        self.assertEqual(T.DEAL_WINDOW_TITLE, "Affari tra i due club")
        self.assertEqual((T.DEALS_FRAME, T.NEW_DEAL_FRAME), ("Affari della coppia", "Nuovo affare"))
        self.assertEqual((T.DEAL_FUNCTIONS_FRAME, T.DEAL_TERMS_FRAME), ("Tipi di affare", "Clausole"))
        self.assertEqual((T.CANCEL_DEAL_BUTTON, T.EXERCISE_BUTTON, T.CONFIRM_BUTTON),
                         ("Annulla l'affare", "Esercita il riscatto", "Conferma"))
        self.assertEqual(T.DEAL_KIND_LABELS, {"sale": "Cessione", "swap": "Scambio", "loan": "Prestito"})
        self.assertEqual(T.LOAN_MONTH_LABELS, {6: "6 mesi", 12: "1 anno"})
        self.assertEqual((T.TERM_NO, T.TERM_YES), ("No", "Sì"))
        self.assertEqual(T.DEAL_WINDOW_ERROR % "x", "Errore nella finestra degli affari: x")
        self.assertEqual(T.DEAL_FIELD_LABELS, {
            "player": "Giocatore",
            "other_player": "Gioc. da scambiare",
            "fee": "Costo di trasferimento",
            "wage": "Ingaggio annuale",
            "contract_years": "Anni di contratto",
            "other_wage": "Ingaggio annuale (gioc. da scambiare)",
            "other_contract_years": "Anni di contratto (gioc. da scambiare)",
            "option": "Opzione di riscatto",
            "option_fee": "Costo trasfer. (riscatto)",
            "option_wage": "Ingaggio annuale (acquistando un gioc.)",
            "option_contract_years": "Anni di contratto se riscattato",
        })

    def test_amounts_of_the_game(self):
        """R75 (1): yen as the game shows them, and the refusal of an amount not of the game."""
        self.assertEqual((T.yen(46_012_500), T.yen(0), T.yen(-5_000_000), T.yen(12_500)),
                         ("¥46.012.500", "¥0", "-¥5.000.000", "¥12.500"))
        self.assertEqual(T.amount_echo(46_012_500), "= ¥46.012.500")
        self.assertEqual(T.money_label("Ingaggio annuale"), "Ingaggio annuale (¥, come nel gioco)")
        self.assertEqual(T.deal_refusal("amount_not_unit", N, ("wage", 46_012_501)),
                         "Ingaggio annuale: ¥46.012.501 non è un importo del gioco (il gioco conta il denaro "
                         "a multipli di ¥12.500). Gli importi validi più vicini sono ¥46.012.500 e "
                         "¥46.025.000: correggi la cifra. L'affare non viene registrato.")
        self.assertEqual(T.deal_refusal("amount_not_unit", N, ("fee", 46)),
                         "Costo di trasferimento: ¥46 non è un importo del gioco (il gioco conta il denaro "
                         "a multipli di ¥12.500). L'importo valido più vicino è ¥12.500: correggi la cifra. "
                         "L'affare non viene registrato.")
        self.assertEqual(T.deal_refusal("amount_not_unit", N, ("fee", -20_000)),
                         "Costo di trasferimento: -¥20.000 non è un importo del gioco (il gioco conta il "
                         "denaro a multipli di ¥12.500). Gli importi validi più vicini sono -¥12.500 e "
                         "-¥25.000: correggi la cifra. L'affare non viene registrato.")
        self.assertEqual(T.deal_refusal("amount_not_unit", N, ("bonus_win", 46)),
                         "Bonus vittoria: ¥46 non è un importo del gioco (il gioco conta il denaro a multipli "
                         "di ¥12.500). L'importo valido più vicino è ¥12.500: correggi la cifra. L'affare non "
                         "viene registrato.")
        self.assertEqual(T.deal_refusal("amount_zero", N, ("option_wage",)),
                         "Ingaggio annuale (acquistando un gioc.): scrivi l'importo, non può essere ¥0. L'affare "
                         "non viene registrato.")

    def test_deal_row_and_player_choice(self):
        names = T.Names("Milan", "Benevento", {}, {88: "Giulio Vinciati"})
        self.assertEqual(T.deal_row(3, "sale_ab", 88, "master_written", names),
                         "n. 3 Cessione da Milan a Benevento, Giulio Vinciati: scritto nella master")
        self.assertEqual(T.deal_row(4, "loan_ba_1231", 99, "new", names),
                         "n. 4 Prestito da Benevento a Milan fino al 31/12, giocatore n. 99: registrato")
        self.assertEqual(T.player_choice("Giulio Vinciati", "Milan"), "Giulio Vinciati (Milan)")



class BindingTextsTest(unittest.TestCase):
    """F-6 (ruling R82): every new text, verbatim; names, not ids; each says what to do;
    none mentions «Dimentica gli affari»."""

    WAS = types.SimpleNamespace(save_dir=r"C:\Users\x\Documents\SPGAME\Football Life\2027\save",
                                master_slot=17, slave_slot=18, master_file="ML00000010",
                                slave_file="ML00000011", master_club=0x001F4023, slave_club=0x05ED410F,
                                master_name="AS Roma", slave_name="Wrexham AFC")

    def now(self, **over):
        world = lambda slot, token, name: types.SimpleNamespace(slot=slot, club_token=token, club_name=name)
        d = dict(save_dir=r"D:\altrove\save", master=world(17, 0x001F4023, "AS Roma"),
                 slave=world(2, 0x05ED410F, "Wrexham AFC"))
        d.update(over)
        return types.SimpleNamespace(**d)

    # R84 (S-1), R86: no copy during the hold (automatic or «Copia ora»), and the text says so
    KEEP = ("Finché non coincidono DualML non scrive nel gioco, non salva, non ripristina, non fa copie "
            "dei salvataggi e non cambia nulla della coppia: non ho toccato niente. Per continuare la "
            "coppia rimetti le impostazioni com'erano e riapri DualML.")
    END = (" Se invece vuoi chiudere questa coppia di proposito, nella finestra di DualML premi «Registra "
           "come master» o «Registra come slave» e conferma: la coppia finisce e a stagione iniziata non "
           "si può far rinascere.")
    TAIL = KEEP + END

    def test_binding_hold(self):
        self.assertEqual(T.binding_hold(("slots",), self.WAS, self.now()),
                         "La coppia di salvataggi è stata fatta per gli slot 17 (master) e 18 (slave), ma "
                         "le impostazioni di DualML (dualml.json) ora indicano gli slot 17 (master) e 2 "
                         "(slave). " + self.TAIL)
        self.assertEqual(T.binding_hold(("folder",), self.WAS, self.now()),
                         "La coppia di salvataggi è stata fatta per la cartella dei salvataggi "
                         r"C:\Users\x\Documents\SPGAME\Football Life\2027\save, ma le impostazioni di "
                         r"DualML (dualml.json) ora indicano la cartella dei salvataggi D:\altrove\save. "
                         + self.TAIL)
        unreg = self.now(slave=types.SimpleNamespace(slot=18, club_token=None, club_name=""))
        self.assertEqual(T.binding_hold(("clubs",), self.WAS, unreg),
                         "La coppia di salvataggi è stata fatta per i club AS Roma (master) e Wrexham AFC "
                         "(slave), ma le impostazioni di DualML (dualml.json) ora indicano i club AS Roma "
                         "(master) e nessun club registrato (slave). " + self.KEEP
                         + " Oppure registra di nuovo Wrexham AFC come slave (carica lo slot 18 e premi "
                         "«Registra come slave»): la coppia resta com'è." + self.END)
        self.assertEqual(T.binding_hold(("folder", "slots", "clubs"), self.WAS, unreg),
                         "La coppia di salvataggi è stata fatta per la cartella dei salvataggi "
                         r"C:\Users\x\Documents\SPGAME\Football Life\2027\save, gli slot 17 (master) e 18 "
                         "(slave), i club AS Roma (master) e Wrexham AFC (slave), ma le impostazioni di "
                         r"DualML (dualml.json) ora indicano la cartella dei salvataggi D:\altrove\save, gli "
                         "slot 17 (master) e 18 (slave), i club AS Roma (master) e nessun club registrato "
                         "(slave). " + self.TAIL)
        # an old pair file of other clubs: the pair's clubs are not known by name
        self.assertEqual(T.binding_hold(("clubs",), None, self.now()),
                         "La coppia di salvataggi è stata fatta per altri club, ma le impostazioni di DualML "
                         "(dualml.json) ora indicano i club AS Roma (master) e Wrexham AFC (slave). "
                         + self.TAIL)

    def test_a_hold_of_clubs_only_names_the_pairs_own_clubs_back(self):
        # R84 (m-2): registering the pair's own club back keeps the pair; said only where it works
        world = lambda slot, token, name: types.SimpleNamespace(slot=slot, club_token=token, club_name=name)
        inter = self.now(master=world(17, 0x0000AAAA, "Inter"), slave=world(18, 0x05ED410F, "Wrexham AFC"))
        self.assertEqual(T.binding_hold(("clubs",), self.WAS, inter),
                         "La coppia di salvataggi è stata fatta per i club AS Roma (master) e Wrexham AFC "
                         "(slave), ma le impostazioni di DualML (dualml.json) ora indicano i club Inter "
                         "(master) e Wrexham AFC (slave). " + self.KEEP + " Oppure registra di nuovo AS Roma "
                         "come master (carica lo slot 17, premi «Registra come master» e alla domanda "
                         "«Sostituire…» rispondi sì): la coppia resta com'è." + self.END)
        neither = self.now(master=world(17, None, ""), slave=world(18, None, ""))
        self.assertEqual(T.binding_hold(("clubs",), self.WAS, neither),
                         "La coppia di salvataggi è stata fatta per i club AS Roma (master) e Wrexham AFC "
                         "(slave), ma le impostazioni di DualML (dualml.json) ora indicano i club nessun "
                         "club registrato (master) e nessun club registrato (slave). " + self.KEEP
                         + " Oppure registra di nuovo AS Roma come master (carica lo slot 17 e premi "
                         "«Registra come master») e Wrexham AFC come slave (carica lo slot 18 e premi "
                         "«Registra come slave»): la coppia resta com'è." + self.END)
        # the clubs swapped: registering either is refused («già registrato come l'altro mondo»)
        swapped = self.now(master=world(17, 0x05ED410F, "Wrexham AFC"), slave=world(18, 0x001F4023, "AS Roma"))
        self.assertTrue(T.binding_hold(("clubs",), self.WAS, swapped).endswith(self.TAIL))
        # the club put back elsewhere would not lift a hold of slots or folder too: not said
        for diffs in (("slots", "clubs"), ("folder", "clubs")):
            self.assertTrue(T.binding_hold(diffs, self.WAS, inter).endswith(self.TAIL))

    def test_binding_adopted(self):
        self.assertEqual(T.binding_adopted(self.WAS),
                         "Coppia legata agli slot 17 (master, AS Roma) e 18 (slave, Wrexham AFC) della "
                         r"cartella dei salvataggi C:\Users\x\Documents\SPGAME\Football Life\2027\save: da "
                         "ora DualML la usa solo con queste impostazioni.")

    # R84 (m-3): every way out that works, none that cannot
    FRESH = ("Se invece vuoi ricominciare senza questa coppia, sposta in un'altra cartella, senza "
             "cancellarli, il file coppia.json, gli eventuali file coppia.json.rotto, le cartelle sync, "
             "predump e snapshots e le cartelle numerate delle copie dentro backups, poi {again}: DualML "
             "parte con le impostazioni di base e i due club vanno registrati di nuovo.")

    def test_config_stop(self):
        missing = types.SimpleNamespace(invalid=False, set_aside=False)
        self.assertEqual(T.config_stop(missing, T.AGAIN_START),
                         "Manca il file delle impostazioni di DualML (dualml.json), ma nella cartella di "
                         "DualML ci sono, o potrebbero esserci, una coppia di salvataggi o le sue copie. DualML non parte con le "
                         "impostazioni di base, perché indicano gli slot 1 e 2, che potrebbero non essere "
                         "quelli della coppia: non ho toccato nulla. Per continuare la coppia rimetti al suo "
                         "posto il file dualml.json di prima e riapri DualML. "
                         + self.FRESH.format(again="riapri DualML"))
        aside = types.SimpleNamespace(invalid=True, set_aside=True)
        self.assertEqual(T.config_stop(aside, T.AGAIN_COMMAND),
                         "Il file delle impostazioni di DualML (dualml.json) non era valido ed è stato messo "
                         "da parte come dualml.json.rotto, ma nella cartella di DualML ci sono, o potrebbero "
                         "esserci, una coppia di salvataggi o le sue copie. DualML non parte con le impostazioni di base, perché "
                         "indicano gli slot 1 e 2, che potrebbero non essere quelli della coppia: non ho "
                         "toccato altro. Per continuare la coppia rimetti il file dualml.json di prima e "
                         "ripeti il comando (dualml.json.rotto è il file non valido: rinominalo dualml.json "
                         "solo se lo hai corretto). " + self.FRESH.format(again="ripeti il comando"))
        # missing now, set aside by an earlier start: the same text
        self.assertEqual(T.config_stop(types.SimpleNamespace(invalid=False, set_aside=True), T.AGAIN_START),
                         T.CONFIG_SET_ASIDE.format(again=T.AGAIN_START))
        kept = types.SimpleNamespace(invalid=True, set_aside=False)
        # m-a (F-6 re-check): the rename may fail for other reasons than a program holding the
        # file; nothing is said as a fact that is only a guess
        self.assertEqual(T.config_stop(kept, T.AGAIN_START),
                         "Il file delle impostazioni di DualML (dualml.json) non è valido e non sono riuscito "
                         "a metterlo da parte (forse un altro programma lo tiene aperto, o il file è di sola "
                         "lettura, o in quella cartella non si può scrivere), ma nella cartella "
                         "di DualML ci sono, o potrebbero esserci, una coppia di salvataggi o le sue copie. DualML "
                         "non parte con le impostazioni di base, perché indicano gli slot 1 e 2, che "
                         "potrebbero non essere quelli della coppia: non ho toccato nulla. Se un altro "
                         "programma tiene aperto dualml.json, prima chiudilo; se il file è di sola lettura, "
                         "togli la sola lettura. Poi, per continuare la coppia, sostituisci "
                         "dualml.json con il file di prima e riapri DualML. Se invece vuoi ricominciare senza "
                         "questa coppia, sposta in un'altra cartella, senza cancellarli, il file dualml.json, "
                         "il file coppia.json, gli eventuali file coppia.json.rotto, le cartelle sync, "
                         "predump e snapshots e le cartelle numerate delle copie dentro backups, poi riapri "
                         "DualML: DualML parte con le impostazioni di base e i due club vanno registrati di "
                         "nuovo.")

    def test_config_not_written(self):
        # R83: the first start could not write dualml.json (a Registro line)
        self.assertEqual(T.config_not_written(OSError(28, "Spazio esaurito")),
                         "Non sono riuscito a creare il file delle impostazioni di DualML (dualml.json): "
                         "[Errno 28] Spazio esaurito. Per ora DualML usa le impostazioni di base. Senza questo "
                         "file, se intanto DualML fa copie dei salvataggi, alla prossima apertura si ferma: "
                         "chiudi DualML, controlla che nella sua cartella si possa scrivere e riaprilo.")
        # a file held by another program: said plainly (`fileio.plain`), never "[Errno 13]"
        self.assertIn("(dualml.json): il file dualml.json è aperto in un altro programma. Per ora",
                      T.config_not_written(fileio.Busy("dualml.json")))

    def test_copy_held(self):
        # R86 (2): «Copia ora» pressed while the pair is held for other settings. m-b (F-6
        # re-check): true in every hold - a hold of the clubs only keeps the same slots
        self.assertEqual(T.COPY_HELD,
                         "Copia non fatta, niente è stato toccato: la coppia di salvataggi è ferma perché "
                         "le impostazioni di DualML non sono quelle per cui è stata fatta, e finché resta "
                         "ferma DualML non fa copie dei salvataggi (con le impostazioni di adesso DualML "
                         "non può sapere se quei salvataggi sono quelli della coppia). Per continuare la "
                         "coppia rimetti le impostazioni "
                         "com'erano e riapri DualML. Se ti serve una copia di quei salvataggi, copia i file "
                         "a mano dalla cartella dei salvataggi del gioco.")

    def test_restore_not_bound(self):
        # R84 (m-4): a pair file of before F-6 while a club is not registered
        self.assertEqual(T.RESTORE_NOT_BOUND,
                         "Ripristino non eseguito, niente è stato toccato: un club della coppia di salvataggi "
                         "non è registrato, e finché non lo è DualML non sa per quali slot è stata fatta la "
                         "coppia. Registra il master e lo slave (carica ogni slot e premi «Registra come "
                         "master» o «Registra come slave») e riprova.")

    def test_registration(self):
        self.assertEqual(T.register_ends_pair("AS Roma", 17, "Wrexham AFC", 18, "Inter", "master"),
                         "La coppia di salvataggi è tra AS Roma (master, slot 17) e Wrexham AFC (slave, "
                         "slot 18). Se registri Inter come master, la coppia finisce: DualML la dimentica "
                         "(le copie di sicurezza restano) e a stagione iniziata non si può far rinascere. "
                         "Far finire la coppia e registrare Inter?")
        self.assertEqual(T.register_kept("AS Roma", "Wrexham AFC"),
                         "Registrazione annullata: la coppia tra AS Roma e Wrexham AFC resta com'era e le "
                         "impostazioni non sono cambiate.")

    def test_restore_texts(self):
        self.assertEqual(T.restore_foreign(7, (8, 9), 17, 18),
                         "Ripristino non eseguito, niente è stato toccato: la copia n. 7 è stata fatta per "
                         "gli slot 8 e 9, non per gli slot 17 e 18 delle impostazioni di adesso. Scegli una "
                         "copia di questi slot.")
        self.assertEqual(T.restore_foreign(7, (8,), 17, 18),
                         "Ripristino non eseguito, niente è stato toccato: la copia n. 7 è stata fatta per "
                         "lo slot 8, non per gli slot 17 e 18 delle impostazioni di adesso. Scegli una "
                         "copia di questi slot.")
        self.assertEqual(T.safety_kept(13, (17, 18)),
                         "I salvataggi precedenti degli slot 17 e 18 sono stati conservati nella copia di "
                         "sicurezza n. 13 (prima del ripristino).")
        self.assertEqual(T.safety_kept(13, (17,)),
                         "I salvataggi precedenti dello slot 17 sono stati conservati nella copia di "
                         "sicurezza n. 13 (prima del ripristino).")

    def test_no_new_text_names_the_deals_forget(self):
        texts = [T.binding_hold(("folder", "slots", "clubs"), self.WAS, self.now()),
                 T.binding_adopted(self.WAS), T.CONFIG_MISSING, T.CONFIG_SET_ASIDE, T.CONFIG_INVALID,
                 T.register_ends_pair("a", 1, "b", 2, "c", "slave"), T.register_kept("a", "b"),
                 T.restore_foreign(1, (2,), 3, 4), T.safety_kept(1, (2,)),
                 T.config_not_written(OSError("x")), T.RESTORE_NOT_BOUND, T.COPY_HELD]
        for text in texts:
            self.assertNotIn("Dimentica gli affari", text)
            self.assertNotIn("0x", text)                    # names, never a club's token


class ProvaTextsTest(unittest.TestCase):
    """The "coppia di prova" marker (owner's decision of 05/12, R91): every new text verbatim,
    filled (E1); the settings hold never says «altrove» (MUST A)."""

    MARK_DIR = r"D:\Games\DualML\.worktrees\accettazione-3"
    SAVE = r"C:\Users\x\Documents\SPGAME\Football Life\2027\save"
    HERE = r"D:\Games\DualML"

    def mark(self, origin="birth", seed="", **over):
        d = dict(origin=origin, marked_on=D(2026, 12, 5), seed=seed, pair_dir=self.MARK_DIR,
                 save_dir=self.SAVE, master_slot=17, slave_slot=18, master_club=0x001F4023,
                 slave_club=0x05ED410F)
        d.update(over)
        return types.SimpleNamespace(**d)

    BINDING = types.SimpleNamespace(save_dir=SAVE, master_slot=17, slave_slot=18, master_file="ML00000010",
                                    slave_file="ML00000011", master_club=0x001F4023, slave_club=0x05ED410F,
                                    master_name="AS Roma", slave_name="Wrexham AFC")

    def now(self, **over):
        world = lambda slot, token, name: types.SimpleNamespace(slot=slot, club_token=token, club_name=name)
        d = dict(save_dir=self.SAVE, master=world(17, 0x001F4023, "AS Roma"),
                 slave=world(18, 0x05ED410F, "Wrexham AFC"))
        d.update(over)
        return types.SimpleNamespace(**d)

    def test_fixed_texts(self):
        self.assertEqual(T.TEST_PAIR_TITLE, "Dual Master League — COPPIA DI PROVA")
        self.assertEqual(T.TEST_PAIR_SUFFIX, " — COPPIA DI PROVA")
        self.assertEqual(T.TEST_PAIR_HELD_ELSEWHERE_BANNER,
                         "COPPIA DI PROVA FATTA ALTROVE — DualML è fermo e non scrive nulla: il motivo e cosa "
                         "fare sono nel Registro.")
        # F-8 (marker review m-8): one banner for every held-in-its-folder case (other settings,
        # no binding, F-6 only, a seed's pair «scritta» and not «nata»)
        self.assertEqual(T.TEST_PAIR_HELD_SETTINGS_BANNER,
                         "COPPIA DI PROVA FERMA — DualML non scrive nulla: il motivo e cosa fare sono nel "
                         "Registro.")
        # F-8 (m-8, m-9): the normal way named; «nessuna scrittura» was false where F-6's adoption
        # had just saved a pre-F-6 coppia.json (said by its own line): no deal, nothing in the game
        # T2: one wording for the three test flags; the flag actually refused is named
        self.assertEqual(T.TEST_NOT_MARKED.format(flag="--prova-tabelle"),
                         "Questa coppia non è una coppia di prova: --prova-tabelle vale solo su una coppia "
                         "di prova (nata con python -m dualml.syncstep nascita --coppia-di-prova, o scritta "
                         "da uno script di prova). Il segno si mette solo alla nascita: una coppia già "
                         "cominciata non può prenderlo. Niente scritto nel gioco. Senza le opzioni di "
                         "prova il comando funziona come sempre.")
        # R145 (T3): no «Niente registrato» (F-8 m-9: an adoption may just have saved a
        # coppia.json), and the last sentence names no flag (two gated flags may be given)
        self.assertNotIn("Niente registrato", T.TEST_NOT_MARKED)
        self.assertEqual(T.TEST_NOT_MARKED.count("{flag}"), 1)
        # F-9 (review of F-8, m-8): the exception after «Dettaglio tecnico», not inside the sentence
        self.assertEqual(T.TEST_PAIR_BANNER_FAILED % "rotto",
                         "La finestra non riesce a dire se questa è una coppia di prova: il titolo e la "
                         "striscia della coppia di prova sono nascosti. Per saperlo: python -m "
                         "dualml.syncstep stato. Dettaglio tecnico: rotto")
        self.assertEqual(T.TEST_BIRTH_FOLDER % self.HERE, r"Cartella di DualML: D:\Games\DualML.")
        self.assertEqual(T.TEST_BIRTH_WARNING % (8, "AS Roma", 9, "Wrexham AFC"),
                         "COPPIA DI PROVA (--coppia-di-prova): questa coppia nasce come coppia di prova e lo "
                         "resta finché esiste. Una coppia di prova ha poteri di prova: con --prova-affari si "
                         "possono registrare e scrivere nei salvataggi affari tra i due club anche quando la "
                         "loro funzione è ancora spenta nella finestra, cioè non ancora provata con DualML "
                         "(solo le funzioni già provate sul gioco con gli strumenti di prova). Mai sulla tua "
                         "carriera vera: qui la master è lo slot 8 (AS Roma), la slave lo slot 9 (Wrexham AFC).")
        self.assertEqual(T.TEST_BIRTH_LATE,
                         "La nascita di questa coppia è già cominciata senza il segno «coppia di prova»: il "
                         "segno si mette solo al primo passo della nascita, mai dopo. Nessuna scrittura: la "
                         "coppia resta com'è, non di prova. Una coppia di prova nasce da capo, con "
                         "--coppia-di-prova, dove non c'è ancora nessuna coppia.")

    def test_prova_pair_text(self):
        self.assertEqual(T.prova_pair_text(self.mark(), self.BINDING),
                         "COPPIA DI PROVA — non è la carriera vera. Nata da riga di comando il 05/12/2026 "
                         r"nella cartella di DualML D:\Games\DualML\.worktrees\accettazione-3, per gli slot "
                         "17 (AS Roma) e 18 (Wrexham AFC).")
        self.assertEqual(T.prova_pair_text(self.mark("seed", "seedpair_f3.py"), self.BINDING),
                         "COPPIA DI PROVA — non è la carriera vera. Scritta dallo script di prova "
                         "seedpair_f3.py il 05/12/2026 nella cartella di DualML "
                         r"D:\Games\DualML\.worktrees\accettazione-3, per gli slot 17 (AS Roma) e 18 "
                         "(Wrexham AFC).")
        # no binding: the clubs are not known by name
        self.assertTrue(T.prova_pair_text(self.mark(), None).endswith(
            "per gli slot 17 (club sconosciuto) e 18 (club sconosciuto)."))

    ELSEWHERE_TAIL = (". Finché è così DualML non scrive nulla e non tocca niente. Se è una prova spostata "
                      "qui da un'altra cartella: chiudi DualML, sposta questo coppia.json fuori da questa "
                      "cartella (non rinominarlo coppia.json.rotto: anche così la coppia resta ferma) e fai "
                      "nascere o scrivi di nuovo la coppia di prova qui. Se invece questa è la cartella della "
                      "tua carriera vera, questo file non è quello della tua coppia: chiudi DualML e rimetti "
                      "qui il coppia.json della tua coppia, se ne hai una copia (DualML non ne tiene). Senza "
                      "una copia la tua coppia non si può rimettere: una coppia nuova nasce solo da due "
                      "carriere al giorno zero.")
    ELSEWHERE_HEAD = ("ATTENZIONE: questo coppia.json è il file di una COPPIA DI PROVA fatta altrove: {origine} "
                      r"il 05/12/2026 per la cartella di DualML D:\Games\DualML\.worktrees\accettazione-3, gli "
                      "slot 17 (AS Roma) e 18 (Wrexham AFC). Qui ")

    def test_prova_hold_elsewhere(self):
        head = self.ELSEWHERE_HEAD.format(origine="nata da riga di comando")
        self.assertEqual(T.prova_hold(("dualml_folder",), self.mark(), self.BINDING, self.now(), self.HERE),
                         head + r"la cartella di DualML è D:\Games\DualML" + self.ELSEWHERE_TAIL)
        seed = self.ELSEWHERE_HEAD.format(origine="scritta dallo script di prova seedpair_f3.py")
        self.assertEqual(T.prova_hold(("dualml_folder",), self.mark("seed", "seedpair_f3.py"), self.BINDING,
                                      self.now(), self.HERE),
                         seed + r"la cartella di DualML è D:\Games\DualML" + self.ELSEWHERE_TAIL)
        world = lambda slot, token, name: types.SimpleNamespace(slot=slot, club_token=token, club_name=name)
        other = self.now(save_dir=r"E:\altri\save", master=world(3, 0x0000AAAA, "Inter"),
                         slave=world(9, None, ""))
        every = ("no_binding", "dualml_folder", "save_folder", "slots", "clubs")
        self.assertEqual(T.prova_hold(every, self.mark(), None, other, self.HERE),
                         self.ELSEWHERE_HEAD.format(origine="nata da riga di comando")
                         .replace("17 (AS Roma) e 18 (Wrexham AFC)", "17 (club sconosciuto) e 18 (club sconosciuto)")
                         + "il file non dice per quali impostazioni è stato fatto, la cartella di DualML è "
                         r"D:\Games\DualML, la cartella dei salvataggi è E:\altri\save, gli slot registrati "
                         "sono 3 e 9 e i club registrati sono Inter e nessun club registrato"
                         + self.ELSEWHERE_TAIL)
        # each extra code alone, in its place
        for code, phrase in (("save_folder", r"la cartella dei salvataggi è E:\altri\save"),
                             ("slots", "gli slot registrati sono 3 e 9"),
                             ("clubs", "i club registrati sono Inter e nessun club registrato")):
            with self.subTest(code):
                self.assertEqual(T.prova_hold(("dualml_folder", code), self.mark(), self.BINDING, other,
                                              self.HERE),
                                 head + r"la cartella di DualML è D:\Games\DualML e " + phrase
                                 + self.ELSEWHERE_TAIL)
        # no folder given (fail closed): not known
        self.assertIn("Qui la cartella di DualML è ?.",
                      T.prova_hold(("dualml_folder",), self.mark(), self.BINDING, self.now(), None))

    def test_prova_hold_settings_is_f6s_own_text_under_a_prefix(self):
        prefix = "Questa è una COPPIA DI PROVA (nata da riga di comando il 05/12/2026). "
        world = lambda slot, token, name: types.SimpleNamespace(slot=slot, club_token=token, club_name=name)
        cases = {"save_folder": (self.now(save_dir=r"E:\altri\save"), ("folder",)),
                 "slots": (self.now(slave=world(9, 0x05ED410F, "Wrexham AFC")), ("slots",)),
                 "clubs": (self.now(master=world(17, None, "")), ("clubs",))}
        for code, (now, f6) in cases.items():
            with self.subTest(code):
                got = T.prova_hold((code,), self.mark(), self.BINDING, now, self.MARK_DIR)
                self.assertEqual(got, prefix + T.binding_hold(f6, self.BINDING, now))
                self.assertNotIn("altrove", got)
                self.assertNotIn("sposta questo coppia.json", got)
        # a hold of the clubs only: F-6's way back (register the pair's club again) is there
        got = T.prova_hold(("clubs",), self.mark(), self.BINDING, self.now(master=world(17, None, "")),
                           self.MARK_DIR)
        self.assertIn(" Oppure registra di nuovo AS Roma come master (carica lo slot 17 e premi «Registra come "
                      "master»): la coppia resta com'è.", got)
        self.assertEqual(got, prefix + "La coppia di salvataggi è stata fatta per i club AS Roma (master) e "
                         "Wrexham AFC (slave), ma le impostazioni di DualML (dualml.json) ora indicano i club "
                         "nessun club registrato (master) e Wrexham AFC (slave). Finché non coincidono DualML "
                         "non scrive nel gioco, non salva, non ripristina, non fa copie dei salvataggi e non "
                         "cambia nulla della coppia: non ho toccato niente. Per continuare la coppia rimetti le "
                         "impostazioni com'erano e riapri DualML. Oppure registra di nuovo AS Roma come master "
                         "(carica lo slot 17 e premi «Registra come master»): la coppia resta com'è. Se invece "
                         "vuoi chiudere questa coppia di proposito, nella finestra di DualML premi «Registra "
                         "come master» o «Registra come slave» e conferma: la coppia finisce e a stagione "
                         "iniziata non si può far rinascere.")
        # several codes, a seed's mark, the pair's clubs named by the mark's values without a name
        seed = T.prova_hold(("save_folder", "slots"), self.mark("seed", "s.py"), self.BINDING,
                            self.now(save_dir=r"E:\altri\save", slave=world(9, 0x05ED410F, "Wrexham AFC")),
                            self.MARK_DIR)
        self.assertTrue(seed.startswith("Questa è una COPPIA DI PROVA (scritta dallo script di prova s.py il "
                                        "05/12/2026). La coppia di salvataggi è stata fatta per la cartella "
                                        r"dei salvataggi C:\Users\x\Documents\SPGAME\Football Life\2027\save, "
                                        "gli slot 17 (master) e 18 (slave), ma "))

    def test_prova_hold_settings_without_binding(self):
        want = ("ATTENZIONE: questo coppia.json porta il segno «coppia di prova» ma non dice per quali "
                "impostazioni è stato fatto: è stato cambiato a mano, non da DualML. Finché è così DualML non "
                "scrive nel gioco, non salva, non ripristina, non fa copie dei salvataggi e non cambia nulla "
                "della coppia: non ho toccato niente. Per continuare rimetti il coppia.json com'era, se ne hai "
                "una copia (DualML non ne tiene). Se invece vuoi chiudere questa coppia di proposito, nella "
                "finestra di DualML registra altri club: DualML chiede conferma.")
        world = lambda slot, token, name: types.SimpleNamespace(slot=slot, club_token=token, club_name=name)
        for diffs, now in ((("no_binding",), self.now()),
                           (("no_binding", "slots"), self.now(slave=world(9, 0x05ED410F, "Wrexham AFC")))):
            with self.subTest(diffs=diffs):
                got = T.prova_hold(diffs, self.mark(), None, now, self.MARK_DIR)
                self.assertEqual(got, want)
                self.assertNotIn("altrove", got)
                self.assertNotIn("sposta questo coppia.json", got)


if __name__ == "__main__":
    unittest.main()
