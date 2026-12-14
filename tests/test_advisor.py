import dataclasses, datetime, unittest
from dualml import advisor as ad, blockmap, config, monitor, worldstate as ws

D = datetime.date
A, B, X = "a" * 64, "b" * 64, "c" * 64
CFG = config.Config("save", "bk",
                    config.World(1, 0x1F4023, "AS Roma"),
                    config.World(2, 0x04228019, "Frosinone"))
CUR = {"master": A, "slave": B}

def state(master_date, slave_date):
    s = ws.remember(ws.State(), A, "master", master_date)
    return ws.remember(s, B, "slave", slave_date)

def loaded(role, date):
    return monitor.Status(monitor.LOADED, role=role,
                          club=blockmap.Club(1, 1, 1, "x"), date=date)

class TargetRoleTest(unittest.TestCase):
    def test_rule(self):
        self.assertEqual(ad.target_role(D(2026, 8, 4), D(2026, 8, 1)), "slave")
        self.assertEqual(ad.target_role(D(2026, 8, 1), D(2026, 8, 4)), "master")
        self.assertEqual(ad.target_role(D(2026, 8, 4), D(2026, 8, 4)), "master")   # parità

class AdviseTest(unittest.TestCase):
    def test_unregistered_pair(self):
        cfg = config.Config("s", "b", config.World(1, 0x1F4023, "AS Roma"), config.World(2))
        self.assertEqual(ad.advise(cfg, ws.State(), CUR, None, True).kind, ad.UNREGISTERED)

    def test_play_when_loaded_world_is_behind_or_tied_master(self):
        a = ad.advise(CFG, state(D(2026, 8, 1), D(2026, 8, 1)), CUR, loaded("master", D(2026, 8, 1)), True)
        self.assertEqual((a.kind, a.role), (ad.PLAY, "master"))
        self.assertIn("AS Roma", a.text)

    def test_switch_asks_to_save_first(self):
        a = ad.advise(CFG, state(D(2026, 8, 1), D(2026, 8, 1)), CUR, loaded("master", D(2026, 8, 4)), True)
        self.assertEqual((a.kind, a.role), (ad.SAVE, "master"))
        self.assertIn("slot 1", a.text)

    def test_switch_waits_for_copy_then_asks_to_load(self):
        s = state(D(2026, 8, 4), D(2026, 8, 1))             # master già salvata al 4/8
        st = loaded("master", D(2026, 8, 4))
        self.assertEqual(ad.advise(CFG, s, CUR, st, False).kind, ad.WAIT_COPY)
        a = ad.advise(CFG, s, CUR, st, True)
        self.assertEqual((a.kind, a.role), (ad.LOAD, "slave"))
        self.assertIn("slot 2", a.text); self.assertIn("Frosinone", a.text)

    def test_slave_tied_with_master_must_switch_back(self):
        a = ad.advise(CFG, state(D(2026, 8, 4), D(2026, 8, 4)), CUR, loaded("slave", D(2026, 8, 4)), True)
        self.assertEqual((a.kind, a.role), (ad.LOAD, "master"))

    def test_slave_behind_plays(self):
        a = ad.advise(CFG, state(D(2026, 8, 4), D(2026, 8, 1)), CUR, loaded("slave", D(2026, 8, 2)), True)
        self.assertEqual(a.kind, ad.PLAY)

    def test_no_world_loaded_points_to_target_slot(self):
        s = state(D(2026, 8, 4), D(2026, 8, 1))
        for st in (monitor.Status(monitor.NO_GAME), monitor.Status(monitor.NO_ML)):
            a = ad.advise(CFG, s, CUR, st, True)
            self.assertEqual((a.kind, a.role), (ad.LOAD, "slave"))
        self.assertEqual(ad.advise(CFG, s, CUR, None, True).kind, ad.BLIND)

    def test_unknown_other_slot_asks_to_learn(self):
        s = ws.remember(ws.State(), A, "master", D(2026, 8, 1))
        st = loaded("master", D(2026, 8, 1))
        a = ad.advise(CFG, s, {"master": A, "slave": X}, st, True)
        self.assertEqual((a.kind, a.role), (ad.LEARN, "slave"))
        a = ad.advise(CFG, s, {"master": A, "slave": None}, monitor.Status(monitor.NO_GAME), True)
        self.assertEqual((a.kind, a.role), (ad.LEARN, "slave"))
        a = ad.advise(CFG, ws.State(), {"master": X, "slave": X}, monitor.Status(monitor.NO_GAME), True)
        self.assertEqual((a.kind, a.role), (ad.LEARN, "master"))            # master prima

    def test_unknown_other_slot_saves_loaded_world_first(self):
        s = ws.remember(ws.State(), A, "master", D(2026, 8, 1))
        a = ad.advise(CFG, s, {"master": A, "slave": X}, loaded("master", D(2026, 8, 4)), True)
        self.assertEqual((a.kind, a.role), (ad.SAVE, "master"))

    def test_wrong_slot_wins_over_everything(self):
        s = ws.remember(state(D(2026, 8, 1), D(2026, 8, 1)), X, "master", D(2026, 8, 4))
        a = ad.advise(CFG, s, {"master": A, "slave": X}, loaded("master", D(2026, 8, 4)), True)
        self.assertEqual((a.kind, a.role), (ad.WRONG_SLOT, "slave"))
        self.assertIn("slot 2", a.text); self.assertIn("AS Roma", a.text)

    def test_foreign_world_loaded(self):
        a = ad.advise(CFG, state(D(2026, 8, 1), D(2026, 8, 1)), CUR, loaded("sconosciuto", D(2026, 8, 9)), True)
        self.assertEqual(a.kind, ad.FOREIGN)

    def test_date_not_readable_yet(self):
        a = ad.advise(CFG, state(D(2026, 8, 1), D(2026, 8, 1)), CUR, loaded("master", None), True)
        self.assertEqual(a.kind, ad.WAIT)


class FixTest(unittest.TestCase):
    TAILD = ("Lo slot 2 contiene il salvataggio più recente di AS Roma. Prima mettilo al sicuro: "
             "carica lo slot 2 e salva AS Roma nello slot 1. Poi chiudi il gioco e recupera lo slot 2.")

    def test_unreadable_states_give_no_load_advice(self):
        s = state(D(2026, 8, 4), D(2026, 8, 1))
        for stt in (monitor.NO_ACCESS, monitor.NO_LIST, monitor.BAD_LAYOUT):
            a = ad.advise(CFG, s, CUR, monitor.Status(stt), True)
            self.assertEqual((a.kind, a.role), (ad.BLIND, ""))
            self.assertEqual(a.text, "Stato del gioco non leggibile: nessun consiglio finché "
                                     "non torna leggibile.")
        for st in (monitor.Status(monitor.NO_GAME), monitor.Status(monitor.NO_ML)):
            self.assertEqual(ad.advise(CFG, s, CUR, st, True).kind, ad.LOAD)
        self.assertEqual(ad.advise(CFG, s, CUR, None, True).kind, ad.BLIND)

    def test_older_save_loaded_warns_and_never_says_save(self):
        s = state(D(2026, 8, 4), D(2026, 8, 1))
        a = ad.advise(CFG, s, CUR, loaded("master", D(2026, 8, 1)), True)
        self.assertEqual((a.kind, a.role), (ad.OLD_SAVE, "master"))
        self.assertIn("04/08/2026", a.text); self.assertIn("01/08/2026", a.text)
        self.assertIn("non salvare nello slot 1", a.text); self.assertIn("AS Roma", a.text)
        s = state(D(2026, 8, 4), D(2026, 8, 2))
        a = ad.advise(CFG, s, CUR, loaded("master", D(2026, 8, 3)), True)
        self.assertEqual(a.kind, ad.OLD_SAVE)

    def _wrong(self, status):
        s = ws.remember(state(D(2026, 8, 1), D(2026, 8, 1)), X, "master", D(2026, 8, 4))
        return ad.advise(CFG, s, {"master": A, "slave": X}, status, True)

    def test_wrong_slot_text_when_misplaced_world_loaded(self):
        a = self._wrong(loaded("master", D(2026, 8, 4)))
        self.assertEqual(a.kind, ad.WRONG_SLOT)
        self.assertTrue(a.text.startswith("ATTENZIONE: lo slot 2 contiene AS Roma, non Frosinone. "))
        # no last good for the slave and a slave save is known: recovery would be refused
        self.assertIn("Salva subito AS Roma nello slot 1. ", a.text)
        self.assertIn("Non recuperare lo slot 2", a.text)
        self.assertNotIn("poi chiudi il gioco e recupera", a.text)

    def test_wrong_slot_text_when_overwritten_world_loaded(self):
        s = ws.remember(state(D(2026, 8, 4), D(2026, 8, 1)), X, "master", D(2026, 8, 4))
        a = ad.advise(CFG, s, {"master": A, "slave": X}, loaded("slave", D(2026, 8, 1)), True)
        self.assertEqual(a.kind, ad.WRONG_SLOT)
        self.assertIn("lo rimette a posto", a.text)
        self.assertIn("Salva subito Frosinone nello slot 2", a.text)
        self.assertNotIn("chiudi il gioco", a.text.lower())

    def test_wrong_slot_text_when_nothing_loaded(self):
        for st in (None, monitor.Status(monitor.NO_ACCESS), loaded("sconosciuto", D(2026, 8, 1))):
            a = self._wrong(st)
            self.assertEqual(a.kind, ad.WRONG_SLOT)
            self.assertTrue(a.text.endswith(self.TAILD), a.text)
            self.assertFalse(a.recover)
            self.assertNotIn("Salva subito", a.text)

    def test_unregistered_wins_over_wrong_slot(self):
        cfg = config.Config("s", "b", config.World(1, 0x1F4023, "AS Roma"), config.World(2))
        s = ws.remember(state(D(2026, 8, 1), D(2026, 8, 1)), X, "master", D(2026, 8, 4))
        a = ad.advise(cfg, s, {"master": A, "slave": X}, None, True)
        self.assertEqual(a.kind, ad.UNREGISTERED)

    def test_wrong_slot_wins_over_foreign(self):
        a = self._wrong(loaded("sconosciuto", D(2026, 8, 1)))
        self.assertEqual(a.kind, ad.WRONG_SLOT)

    def test_wrong_slot_wins_over_blind(self):
        a = self._wrong(monitor.Status(monitor.BAD_LAYOUT))
        self.assertEqual(a.kind, ad.WRONG_SLOT)

    def test_wait_copy_role_when_other_unknown(self):
        s = ws.remember(ws.State(), A, "master", D(2026, 8, 1))
        a = ad.advise(CFG, s, {"master": A, "slave": X}, loaded("master", D(2026, 8, 1)), False)
        self.assertEqual((a.kind, a.role), (ad.WAIT_COPY, "master"))

    def test_empty_club_name_falls_back_to_slot(self):
        cfg = config.Config("save", "bk", config.World(1, 0x1F4023, ""), config.World(2, 0x04228019, ""))
        s = state(D(2026, 8, 4), D(2026, 8, 1))
        texts = [ad.advise(cfg, s, CUR, loaded("slave", D(2026, 8, 2)), True),
                 ad.advise(cfg, s, CUR, monitor.Status(monitor.NO_GAME), True),
                 ad.advise(cfg, s, CUR, loaded("master", D(2026, 8, 4)), True)]
        self.assertEqual([t.kind for t in texts], [ad.PLAY, ad.LOAD, ad.LOAD])
        extra = [ad.advise(cfg, s, {"master": A, "slave": X},
                           loaded("master", D(2026, 8, 4)), True)]
        s2 = ws.remember(state(D(2026, 8, 1), D(2026, 8, 1)), X, "master", D(2026, 8, 4))
        wrong = ad.advise(cfg, s2, {"master": A, "slave": X}, monitor.Status(monitor.NO_GAME), True)
        self.assertEqual(wrong.kind, ad.WRONG_SLOT)
        self.assertTrue(wrong.text.startswith("ATTENZIONE: lo slot 2 contiene slot 1, non slot 2. "))
        save = ad.advise(cfg, state(D(2026, 8, 1), D(2026, 8, 1)), CUR, loaded("slave", D(2026, 8, 4)), True)
        self.assertEqual(save.kind, ad.SAVE)
        self.assertIn("Passaggio a slot 1: salva", save.text)
        old = ad.advise(cfg, s, CUR, loaded("master", D(2026, 8, 1)), True)
        self.assertEqual(old.kind, ad.OLD_SAVE)
        for t in texts + extra + [wrong, save, old]:
            self.assertNotIn("()", t.text); self.assertNotIn("  ", t.text)
        self.assertEqual(texts[1].text, "Carica lo slot 2.")
        self.assertEqual(texts[0].text, "Gioca con slot 2.")


class PassaggioPrepositionTest(unittest.TestCase):
    """Text 157 A: «Passaggio ad AS Roma» (ad only before a name starting with a), else «a»."""
    CASES = (("AS Roma", "ad"), ("Cagliari", "a"), ("Wrexham", "a"), ("Atalanta", "ad"))

    def cfg(self, target):
        return config.Config("save", "bk", config.World(1, 0x1F4023, target),
                             config.World(2, 0x04228019, "Frosinone"))

    def test_legacy_line_without_sync_view(self):
        for name, prep in self.CASES:
            with self.subTest(name):
                a = ad.advise(self.cfg(name), state(D(2026, 8, 1), D(2026, 8, 1)), CUR,
                              loaded("slave", D(2026, 8, 4)), True)
                self.assertEqual((a.kind, a.text), (ad.SAVE, "Passaggio %s %s: salva nello slot 2." % (prep, name)))

    def test_sync_view_line(self):
        for name, prep in self.CASES:
            with self.subTest(name):
                view = ad.SyncView(world="master", text="Motivo.")
                a = ad.advise(self.cfg(name), state(D(2026, 8, 4), D(2026, 8, 10)), CUR,
                              loaded("slave", D(2026, 8, 12)), True, sync=view)
                self.assertEqual((a.kind, a.text),
                                 (ad.SAVE, "Passaggio %s %s: salva nello slot 2. Motivo." % (prep, name)))


class WrongSlotTailTest(unittest.TestCase):
    TAIL2 = "Non salvare nello slot 2. Chiudi il gioco e recupera lo slot 2."

    def _good_slave(self, slave_date=D(2026, 8, 5)):
        s = state(D(2026, 8, 4), slave_date)
        s = ws.remember(s, X, "master", D(2026, 8, 4))
        return dataclasses.replace(s, last_good=(("slave", B),))

    def test_wrong_slot_R_loaded_but_older_than_last_good(self):
        s = self._good_slave()
        for d in (D(2026, 8, 1), None):
            a = ad.advise(CFG, s, {"master": A, "slave": X}, loaded("slave", d), True)
            self.assertEqual(a.kind, ad.WRONG_SLOT)
            self.assertTrue(a.text.endswith(self.TAIL2), a.text)
            self.assertNotIn("Salva subito", a.text)

    def test_wrong_slot_R_loaded_newer_than_last_good(self):
        a = ad.advise(CFG, self._good_slave(), {"master": A, "slave": X},
                      loaded("slave", D(2026, 8, 6)), True)
        self.assertIn("lo rimette a posto", a.text)

    def test_wrong_slot_stray_older_copy_loaded(self):
        s = ws.set_last_good(ws.remember(state(D(2026, 8, 6), D(2026, 8, 1)), X, "master", D(2026, 8, 4)),
                             "slave", B)
        a = ad.advise(CFG, s, {"master": A, "slave": X}, loaded("master", D(2026, 8, 4)), True)
        self.assertEqual(a.kind, ad.WRONG_SLOT)
        self.assertTrue(a.text.endswith(self.TAIL2), a.text)
        self.assertNotIn("Salva subito", a.text)

    def test_wrong_slot_X_saved_waits_for_copy(self):
        s = ws.set_last_good(ws.remember(state(D(2026, 8, 4), D(2026, 8, 1)), X, "master", D(2026, 8, 4)),
                             "slave", B)
        cur = {"master": A, "slave": X}
        st = loaded("master", D(2026, 8, 4))
        a = ad.advise(CFG, s, cur, st, False)
        self.assertEqual(a.kind, ad.WRONG_SLOT)
        self.assertTrue(a.text.endswith("Non salvare ancora: attendi la copia di sicurezza."), a.text)
        a = ad.advise(CFG, s, cur, st, True)
        self.assertTrue(a.text.endswith(self.TAIL2), a.text)

    def test_wrong_slot_game_not_running(self):
        s = ws.remember(state(D(2026, 8, 1), D(2026, 8, 1)), X, "master", D(2026, 8, 4))
        a = ad.advise(CFG, s, {"master": A, "slave": X}, monitor.Status(monitor.NO_GAME), True)
        self.assertTrue(a.text.endswith("Poi chiudi il gioco e recupera lo slot 2."), a.text)
        self.assertNotIn(" Recupera lo slot 2.", a.text)
        self.assertFalse(a.recover)
        s = ws.set_last_good(ws.remember(state(D(2026, 8, 4), D(2026, 8, 1)), X, "master", D(2026, 8, 4)),
                             "slave", B)   # stray redundant
        a = ad.advise(CFG, s, {"master": A, "slave": X}, monitor.Status(monitor.NO_GAME), True)
        self.assertTrue(a.text.endswith(" Recupera lo slot 2."), a.text)
        self.assertTrue(a.recover)
        self.assertNotIn("Chiudi il gioco", a.text)


class WrongSlotRulesTest(unittest.TestCase):
    TAIL1 = "Non salvare ancora: attendi la copia di sicurezza."
    TAIL5 = "Non salvare nello slot 2. Chiudi il gioco e recupera lo slot 2."
    TAILD = ("Lo slot 2 contiene il salvataggio più recente di AS Roma. Prima mettilo al sicuro: "
             "carica lo slot 2 e salva AS Roma nello slot 1. Poi chiudi il gioco e recupera lo slot 2.")
    SWAP = ("ATTENZIONE: gli slot 1 e 2 sono scambiati (Frosinone nello slot 1, AS Roma nello slot 2). "
            "Non salvare su questi due slot e non recuperare. Usa un terzo slot libero del gioco: "
            "carica lo slot 1 e salvalo nel terzo slot; carica lo slot 2 e salvalo nello slot 1; "
            "carica il terzo slot e salvalo nello slot 2.")
    CUR2 = {"master": A, "slave": X}

    def _adv(self, s, cur, st, prot=True):
        a = ad.advise(CFG, s, cur, st, prot)
        self.assertEqual(a.kind, ad.WRONG_SLOT)
        return a.text

    def _base(self, slave_date, slot1_date, stray_date=D(2026, 8, 4)):
        # slot 1 = master slot1_date (A); slot 2 = stray master stray_date (X)
        s = ws.remember(ws.State(), A, "master", slot1_date)
        s = ws.remember(s, B, "slave", slave_date)
        s = ws.remember(s, X, "master", stray_date)
        return dataclasses.replace(s, last_good=(("slave", B),))

    def test_R_older_or_undated_gives_tail5(self):
        s = self._base(D(2026, 8, 5), D(2026, 8, 4))
        for d in (D(2026, 8, 1), None):
            t = self._adv(s, self.CUR2, loaded("slave", d))
            self.assertTrue(t.endswith(self.TAIL5), t)
            self.assertNotIn("Salva", t)

    def test_R_newer_but_stray_is_newest_of_X(self):
        s = self._base(D(2026, 8, 5), D(2026, 8, 4), D(2026, 8, 6))
        t = self._adv(s, self.CUR2, loaded("slave", D(2026, 8, 5)))
        self.assertTrue(t.endswith(self.TAILD), t)
        self.assertNotIn("Salva subito", t)
        self.assertFalse(ad.advise(CFG, s, self.CUR2, loaded("slave", D(2026, 8, 5)), True).recover)

    def test_R_newer_redundant_stray_rule3(self):
        s = self._base(D(2026, 8, 5), D(2026, 8, 4))
        t = self._adv(s, self.CUR2, loaded("slave", D(2026, 8, 6)))
        self.assertTrue(t.endswith("Salva subito Frosinone nello slot 2: lo rimette a posto."), t)

    def test_X_own_slot_older_unknown_equal(self):
        s = self._base(D(2026, 8, 5), D(2026, 8, 3))
        t = self._adv(s, self.CUR2, loaded("master", D(2026, 8, 4)))
        self.assertTrue(t.endswith("Salva subito AS Roma nello slot 1, poi chiudi il gioco e recupera lo slot 2."), t)
        t = self._adv(s, {"master": None, "slave": X}, loaded("master", D(2026, 8, 4)))
        self.assertIn("Salva subito AS Roma nello slot 1", t)
        s = self._base(D(2026, 8, 5), D(2026, 8, 4))
        t = self._adv(s, self.CUR2, loaded("master", D(2026, 8, 4)))
        self.assertTrue(t.endswith(self.TAIL5), t)

    def test_X_stray_older_copy_loaded(self):
        s = self._base(D(2026, 8, 5), D(2026, 8, 6), D(2026, 8, 4))
        t = self._adv(s, self.CUR2, loaded("master", D(2026, 8, 4)))
        self.assertTrue(t.endswith(self.TAIL5), t)

    def _swap(self):
        s = ws.remember(ws.State(), A, "slave", D(2026, 8, 5))
        s = ws.remember(s, B, "master", D(2026, 8, 6))
        return s, {"master": A, "slave": B}

    def test_swap(self):
        s, cur = self._swap()
        for st in (loaded("slave", D(2026, 8, 5)), loaded("master", D(2026, 8, 6)), None,
                   monitor.Status(monitor.NO_GAME), monitor.Status(monitor.NO_ACCESS)):
            a = ad.advise(CFG, s, cur, st, True)
            self.assertEqual(a.kind, ad.WRONG_SLOT)
            self.assertFalse(a.recover)
            self.assertEqual(a.text, self.SWAP)
            self.assertNotIn("Salva subito", a.text)

    def test_unprotected_gives_tail1(self):
        s = self._base(D(2026, 8, 5), D(2026, 8, 3))
        for role in ("master", "slave"):
            t = self._adv(s, self.CUR2, loaded(role, D(2026, 8, 6)), False)
            self.assertTrue(t.endswith(self.TAIL1), t)
        s, cur = self._swap()
        for role in ("master", "slave"):
            self.assertEqual(self._adv(s, cur, loaded(role, D(2026, 8, 6)), False), self.SWAP)

    def test_no_game_and_unreadable(self):
        s = self._base(D(2026, 8, 5), D(2026, 8, 3))
        for st in (monitor.Status(monitor.NO_GAME), monitor.Status(monitor.NO_ML),
                   monitor.Status(monitor.NO_ACCESS), None):
            a = ad.advise(CFG, s, self.CUR2, st, True)
            self.assertTrue(a.text.endswith(self.TAILD), a.text)
            self.assertFalse(a.recover)
            self.assertNotIn(" Recupera lo slot", a.text)
        s = self._base(D(2026, 8, 5), D(2026, 8, 4))            # stray redundant
        a = ad.advise(CFG, s, self.CUR2, monitor.Status(monitor.NO_GAME), True)
        self.assertTrue(a.text.endswith(" Recupera lo slot 2."), a.text)
        self.assertTrue(a.recover)
        for st in (monitor.Status(monitor.NO_ACCESS), None):
            self.assertTrue(self._adv(s, self.CUR2, st).endswith(self.TAIL5))

    def test_following_the_advice_makes_recover_true(self):
        s = self._base(D(2026, 8, 5), D(2026, 8, 3))             # slot 1 older than the stray
        self.assertFalse(ad.advise(CFG, s, self.CUR2, loaded("master", D(2026, 8, 4)), True).recover)
        for later in (D(2026, 8, 4), D(2026, 8, 6)):             # slot 1 now holds X at stray date or later
            s2 = ws.remember(s, "d" * 64, "master", later)
            for st in (loaded("master", later), monitor.Status(monitor.NO_GAME), None):
                a = ad.advise(CFG, s2, {"master": "d" * 64, "slave": X}, st, True)
                self.assertTrue(a.recover, (later, st))

    def test_redundant_stray_is_recoverable(self):
        self.assertTrue(ad.advise(CFG, self._base(D(2026, 8, 5), D(2026, 8, 4)), self.CUR2,
                                  None, True).recover)

    def test_unregistered_names_what_is_missing(self):
        m = config.Config("s", "b", config.World(1, 0x1F4023, "AS Roma"), config.World(2))
        self.assertEqual(ad.advise(m, ws.State(), CUR, None, True).text,
                         "Registra la slave: carica lo slot 2 e premi «Registra come slave».")
        sl = config.Config("s", "b", config.World(1), config.World(2, 0x1F4023, "AS Roma"))
        self.assertEqual(ad.advise(sl, ws.State(), CUR, None, True).text,
                         "Registra la master: carica lo slot 1 e premi «Registra come master».")
        no = config.Config("s", "b", config.World(1), config.World(2))
        self.assertEqual(ad.advise(no, ws.State(), CUR, None, True).text,
                         "Registra entrambi i mondi: carica ogni slot e premi il pulsante di registrazione.")

    def test_property_save_is_safe(self):
        dates = (D(2026, 8, 3), D(2026, 8, 5), D(2026, 8, 7))
        combos = [None] + [(r, d) for r in ("master", "slave") for d in dates]
        sha = {c: ("%02d" % i) * 32 for i, c in enumerate(combos) if c}
        s = ws.State()
        for c, h in sha.items():
            s = ws.remember(s, h, c[0], c[1])
        known_dates = {"master": [], "slave": []}
        for c in combos:
            if c:
                known_dates[c[0]].append(c[1])
        goods = {w: [None] + [sha[c] for c in combos if c and c[0] == w] for w in ("master", "slave")}
        lg_cases = [(m, sl) for m in goods["master"] for sl in goods["slave"]]
        club = {"master": "AS Roma", "slave": "Frosinone"}
        slot = {"master": 1, "slave": 2}
        hits = 0
        for lr in ("master", "slave"):
            for live in dates:
                for prot in (True, False):
                    for cm in combos:
                        for cs in combos:
                          for lgm, lgs in lg_cases:
                            with self.subTest(lr=lr, live=live, prot=prot, cm=cm, cs=cs, lg=(lgm, lgs)):
                                cur = {"master": sha.get(cm), "slave": sha.get(cs)}
                                contents = {"master": cm, "slave": cs}
                                sl = dataclasses.replace(s, last_good=tuple(
                                    (w, h) for w, h in (("master", lgm), ("slave", lgs)) if h))
                                a = ad.advise(CFG, sl, cur, loaded(lr, live), prot)
                                if a.kind != ad.WRONG_SLOT:
                                    continue
                                r = a.role
                                if a.recover:
                                    lg = ws.last_good_of(sl, r)
                                    order = [h for h, _ in sl.known]
                                    gr = ws.content_of(sl, lg)
                                    after = order[order.index(lg) + 1:] if lg in order else order
                                    for h in after:
                                        c = ws.content_of(sl, h)
                                        if c.role == r:
                                            self.assertTrue(gr is not None and gr.date >= c.date, (a.text, c))
                                o_r = "slave" if r == "master" else "master"
                                says_now = ("Recupera lo slot %d." % slot[r] in a.text
                                            or ". Chiudi il gioco e recupera lo slot %d" % slot[r] in a.text)
                                if says_now or a.recover:
                                    stray, ownx = contents[r], contents[o_r]
                                    self.assertTrue(stray is not None and stray[0] == o_r)
                                    self.assertTrue(ownx is not None and ownx[0] == o_r
                                                    and ownx[1] >= stray[1], a.text)
                                    self.assertTrue(a.recover)
                                for w in ("master", "slave"):
                                    if "Salva subito %s nello slot %d" % (club[w], slot[w]) not in a.text:
                                        continue
                                    hits += 1
                                    o = "slave" if w == "master" else "master"
                                    self.assertTrue(prot)
                                    self.assertEqual(lr, w)
                                    c = contents[w]
                                    if c is None or (c[0] == w and c[1] <= live):
                                        continue
                                    co = contents[o]
                                    self.assertEqual(c[0], o)
                                    self.assertTrue(co is not None and co[0] == o and co[1] >= c[1])
        self.assertGreater(hits, 0)


class SwapProcedureTest(unittest.TestCase):
    """The documented swapped-slots procedure, step by step."""
    SA, MB, S0, M0, C = "1" * 64, "2" * 64, "3" * 64, "4" * 64, "5" * 64

    def _start(self):
        s = ws.remember(ws.State(), self.S0, "slave", D(2026, 8, 2))
        s = ws.remember(s, self.M0, "master", D(2026, 8, 3))
        s = ws.remember(s, self.SA, "slave", D(2026, 8, 5))
        s = ws.remember(s, self.MB, "master", D(2026, 8, 6))
        s = ws.set_last_good(s, "slave", self.S0)
        return ws.set_last_good(s, "master", self.M0)

    def _step2(self):
        s = ws.remember(self._start(), self.C, "master", D(2026, 8, 6))
        s = ws.set_last_good(s, "master", self.C)
        return s, {"master": self.C, "slave": self.MB}

    def test_step2_never_says_recover_now(self):
        s, cur = self._step2()
        for st in (monitor.Status(monitor.NO_GAME), monitor.Status(monitor.NO_ML),
                   loaded("master", D(2026, 8, 6)), loaded("slave", D(2026, 8, 5))):
            a = ad.advise(CFG, s, cur, st, True)
            self.assertEqual(a.kind, ad.WRONG_SLOT)
            self.assertFalse(a.recover, st)
            self.assertNotIn("Recupera lo slot", a.text)
            self.assertNotIn("e recupera lo slot", a.text)
        a = ad.advise(CFG, s, cur, monitor.Status(monitor.NO_GAME), True)
        self.assertTrue(a.text.endswith(
            "Il salvataggio più recente di Frosinone (05/08/2026) non è nello slot 2: se lo hai "
            "in un altro slot del gioco, caricalo e salvalo nello slot 2. "
            "Non recuperare lo slot 2: tornerebbe al 02/08/2026."), a.text)
        a = ad.advise(CFG, s, cur, loaded("slave", D(2026, 8, 5)), True)
        self.assertTrue(a.text.endswith("Salva subito Frosinone nello slot 2: lo rimette a posto."), a.text)

    def test_step2_unknown_last_good_ends_plainly(self):
        s, cur = self._step2()
        s = dataclasses.replace(s, last_good=(("master", self.C),))
        a = ad.advise(CFG, s, cur, monitor.Status(monitor.NO_GAME), True)
        self.assertTrue(a.text.endswith("Non recuperare lo slot 2."), a.text)
        self.assertFalse(a.recover)

    def test_step1_unchanged_and_step3_is_normal(self):
        s = self._start()
        a = ad.advise(CFG, s, {"master": self.SA, "slave": self.MB}, None, True)
        self.assertEqual(a.kind, ad.WRONG_SLOT)
        s3 = ws.set_last_good(self._step2()[0], "slave", self.SA)
        cur = {"master": self.C, "slave": self.SA}
        for st in (monitor.Status(monitor.NO_GAME), loaded("master", D(2026, 8, 6)),
                   loaded("slave", D(2026, 8, 5))):
            self.assertIn(ad.advise(CFG, s3, cur, st, True).kind, (ad.PLAY, ad.LOAD))

    def test_plain_wrong_slot_with_newest_last_good_recovers(self):
        s = ws.remember(ws.State(), self.SA, "slave", D(2026, 8, 5))
        s = ws.remember(s, self.C, "master", D(2026, 8, 6))
        s = ws.remember(s, self.MB, "master", D(2026, 8, 6))
        s = ws.set_last_good(ws.set_last_good(s, "slave", self.SA), "master", self.C)
        a = ad.advise(CFG, s, {"master": self.C, "slave": self.MB}, monitor.Status(monitor.NO_GAME), True)
        self.assertEqual(a.kind, ad.WRONG_SLOT)
        self.assertTrue(a.recover)
        self.assertTrue(a.text.endswith(" Recupera lo slot 2."), a.text)


class AbandonedLineTest(unittest.TestCase):
    S5, S2, S3, M6, M6B = "1" * 64, "2" * 64, "3" * 64, "4" * 64, "5" * 64

    def _scenario(self):
        s = ws.remember(ws.State(), self.S5, "slave", D(2026, 8, 5))
        s = ws.set_last_good(s, "slave", self.S5)
        s = ws.remember(s, self.S2, "slave", D(2026, 8, 2))      # older own file restored
        s = ws.set_last_good(s, "slave", self.S2)
        s = ws.remember(s, self.S3, "slave", D(2026, 8, 3))      # own line continues
        s = ws.set_last_good(s, "slave", self.S3)
        s = ws.remember(s, self.M6, "master", D(2026, 8, 6))     # master saved into slot 2 by mistake
        return ws.remember(s, self.M6B, "master", D(2026, 8, 6))  # and then into slot 1

    def test_abandoned_save_does_not_block_recovery(self):
        s = self._scenario()
        cur = {"master": self.M6B, "slave": self.M6}
        for st in (monitor.Status(monitor.NO_GAME), None):
            a = ad.advise(CFG, s, cur, st, True)
            self.assertEqual(a.kind, ad.WRONG_SLOT)
            self.assertTrue(a.recover, a.text)
            self.assertIn("ecupera lo slot 2", a.text)
            self.assertNotIn("Non recuperare", a.text)

    def test_unknown_last_good_sha_counts_as_none(self):
        s = dataclasses.replace(self._scenario(), last_good=(("slave", "9" * 64),))
        a = ad.advise(CFG, s, {"master": self.M6B, "slave": self.M6}, monitor.Status(monitor.NO_GAME), True)
        self.assertFalse(a.recover)

    def test_stale_with_x_loaded_saves_first_then_refuses(self):
        s = ws.remember(ws.State(), B, "slave", D(2026, 8, 1))
        s = ws.set_last_good(s, "slave", B)
        s = ws.remember(s, "d" * 64, "slave", D(2026, 8, 5))     # newer, recorded after the last good
        s = ws.remember(s, A, "master", D(2026, 8, 3))
        s = ws.remember(s, X, "master", D(2026, 8, 6))
        a = ad.advise(CFG, s, {"master": A, "slave": X}, loaded("master", D(2026, 8, 7)), True)
        self.assertEqual(a.kind, ad.WRONG_SLOT)
        self.assertFalse(a.recover)
        self.assertIn("Salva subito AS Roma nello slot 1.", a.text)
        self.assertIn("Non recuperare", a.text)
        self.assertNotIn("poi chiudi il gioco e recupera", a.text)


from dualml import synctext   # noqa: E402  (Task 11 tests)


class SyncViewTest(unittest.TestCase):
    """A born pair: the turn and its reason come from the sync view (Task 11)."""
    REASON = "Tocca alla master: avanza con AS Roma."

    def test_no_view_is_the_old_behaviour(self):
        s = state(D(2026, 8, 4), D(2026, 8, 1))
        for st in (loaded("master", D(2026, 8, 4)), loaded("master", D(2026, 8, 6)),
                   loaded("slave", D(2026, 8, 1)), loaded("slave", D(2026, 8, 5)),
                   monitor.Status(monitor.NO_GAME), monitor.Status(monitor.NO_ML), None):
            for protected in (True, False):
                with self.subTest(st=st, protected=protected):
                    self.assertEqual(ad.advise(CFG, s, CUR, st, protected, sync=None),
                                     ad.advise(CFG, s, CUR, st, protected))

    def test_view_replaces_the_date_rule(self):
        s = state(D(2026, 8, 4), D(2026, 8, 1))              # by dates: the slave
        st = loaded("master", D(2026, 8, 4))
        self.assertEqual(ad.advise(CFG, s, CUR, st, True).role, "slave")
        a = ad.advise(CFG, s, CUR, st, True, sync=ad.SyncView(world="master", text=self.REASON))
        self.assertEqual(a, ad.Advice(ad.PLAY, self.REASON, "master"))

    def test_blocked_view(self):
        view = ad.SyncView(world="master", text=self.REASON, blocked="Fermo.")
        s = state(D(2026, 8, 4), D(2026, 8, 1))
        for st in (loaded("master", D(2026, 8, 4)), loaded("slave", D(2026, 8, 1)),
                   monitor.Status(monitor.NO_GAME), monitor.Status(monitor.NO_ML), None):
            with self.subTest(st=st):
                self.assertEqual(ad.advise(CFG, s, CUR, st, True, sync=view),
                                 ad.Advice(ad.BLOCKED, "Fermo."))
        self.assertEqual((ad.SYNC, ad.BLOCKED), ("sincronizza", "fermo"))

    def test_the_26_06_line_is_kept_when_a_step_is_due(self):
        """T12 re-check minor 2: a step due shows SYNC_NEEDED in place of the reason; the 26/06 advice
        line the view carries is not lost with it (and not told twice)."""
        s = state(D(2026, 8, 4), D(2026, 8, 1))
        line = synctext.SACKING_ADVICE_26_06
        for text, want in ((self.REASON + " " + line, synctext.SYNC_NEEDED + " " + line),
                           (self.REASON, synctext.SYNC_NEEDED)):
            with self.subTest(text=text[-20:]):
                view = ad.SyncView(world="master", text=text, step_needed=True)
                a = ad.advise(CFG, s, CUR, loaded("master", D(2026, 8, 4)), True, sync=view)
                self.assertEqual(a, ad.Advice(ad.SYNC, want, "master"))
        asked = ad.SyncView(world="master", text=self.REASON + " " + line, step_needed=True, press_asked=True)
        a = ad.advise(CFG, s, CUR, loaded("master", D(2026, 8, 4)), True, sync=asked)
        self.assertEqual(a.text.count(line), 1)

    def test_sync_kind_when_a_step_is_needed(self):
        s = state(D(2026, 8, 4), D(2026, 8, 1))
        view = ad.SyncView(world="master", text=self.REASON, step_needed=True)
        a = ad.advise(CFG, s, CUR, loaded("master", D(2026, 8, 4)), True, sync=view)
        self.assertEqual(a, ad.Advice(ad.SYNC, synctext.SYNC_NEEDED, "master"))
        # the step of a world being left does not turn the switch into a sync
        a = ad.advise(CFG, s, CUR, loaded("slave", D(2026, 8, 1)), True, sync=view)
        self.assertEqual(a.kind, ad.LOAD)

    def test_sync_kind_keeps_a_reason_that_asks_for_the_press(self):
        # stage 24 D-c: texts 161 and 169 say themselves to press «Esegui passaggio» and why;
        # the window shows them as `stato` does, not the generic SYNC_NEEDED
        s = state(D(2027, 2, 1), D(2027, 2, 1))
        for text in ("Scontro diretto oggi: prima premi «Esegui passaggio», che porta nella "
                     "master la rosa di Cagliari Calcio con le tue ultime modifiche. Non giocare "
                     "la partita prima del passaggio.",
                     "La IA della master ha spostato 3 giocatori di Cagliari Calcio e i due mondi "
                     "sono allo stesso giorno: premi «Esegui passaggio» (dalla slave il programma "
                     "passa prima alla master); il passaggio nella master annulla le mosse. Non "
                     "avanzare. Nota."):
            with self.subTest(text=text[:20]):
                view = ad.SyncView(world="master", text=text, step_needed=True, press_asked=True)
                a = ad.advise(CFG, s, CUR, loaded("master", D(2027, 2, 1)), True, sync=view)
                self.assertEqual(a, ad.Advice(ad.SYNC, text, "master"))
        # any other reason gives the generic sentence, even one whose words name the press for
        # later (the clash-day text 170: «giocalo nella master … lì premi «Esegui passaggio»»)
        clash_day = ("Scontro diretto oggi: giocalo nella master. Dopo la partita il gioco va "
                     "avanti da solo fino alla prossima fermata di AS Roma: lì premi «Esegui "
                     "passaggio», che porta Cagliari Calcio a quella data con il risultato.")
        for text in (self.REASON, clash_day):
            view = ad.SyncView(world="master", text=text, step_needed=True)
            a = ad.advise(CFG, s, CUR, loaded("master", D(2027, 2, 1)), True, sync=view)
            self.assertEqual(a.text, synctext.SYNC_NEEDED)

    def test_load_text_carries_the_reason(self):
        why = "Frosinone gioca il 22/08/2026: prima la slave."
        view = ad.SyncView(world="slave", text=why)
        s = state(D(2026, 8, 4), D(2026, 8, 10))             # by dates: the master
        saved, moved = loaded("master", D(2026, 8, 4)), loaded("master", D(2026, 8, 6))
        self.assertEqual(ad.advise(CFG, s, CUR, saved, True, sync=view),
                         ad.Advice(ad.LOAD, "Passaggio: torna al menu principale e carica lo "
                                            "slot 2 (Frosinone). " + why, "slave"))
        self.assertEqual(ad.advise(CFG, s, CUR, saved, False, sync=view),
                         ad.Advice(ad.WAIT_COPY, "Attendo la copia di sicurezza… " + why, "master"))
        self.assertEqual(ad.advise(CFG, s, CUR, moved, True, sync=view),
                         ad.Advice(ad.SAVE, "Passaggio a Frosinone: salva nello slot 1. " + why,
                                   "master"))
        for st in (monitor.Status(monitor.NO_GAME), monitor.Status(monitor.NO_ML)):
            self.assertEqual(ad.advise(CFG, s, CUR, st, True, sync=view),
                             ad.Advice(ad.LOAD, "Carica lo slot 2 (Frosinone). " + why, "slave"))
        # unreadable game: still no advice
        self.assertEqual(ad.advise(CFG, s, CUR, None, True, sync=view).kind, ad.BLIND)

    def test_wrong_slot_still_wins_over_the_view(self):
        view = ad.SyncView(world="slave", text="x", step_needed=True, blocked="Fermo.")
        s = ws.remember(state(D(2026, 8, 1), D(2026, 8, 1)), X, "master", D(2026, 8, 4))
        a = ad.advise(CFG, s, {"master": A, "slave": X}, loaded("master", D(2026, 8, 4)), True,
                      sync=view)
        self.assertEqual((a.kind, a.role), (ad.WRONG_SLOT, "slave"))
        # and the other answers that come before the view
        s = state(D(2026, 8, 4), D(2026, 8, 1))
        cfg = config.Config("s", "b", config.World(1, 0x1F4023, "AS Roma"), config.World(2))
        self.assertEqual(ad.advise(cfg, s, CUR, None, True, sync=view).kind, ad.UNREGISTERED)
        self.assertEqual(ad.advise(CFG, s, CUR, loaded("sconosciuto", D(2026, 8, 9)), True,
                                   sync=view).kind, ad.FOREIGN)
        self.assertEqual(ad.advise(CFG, s, CUR, loaded("master", None), True, sync=view).kind,
                         ad.WAIT)
        self.assertEqual(ad.advise(CFG, s, CUR, loaded("master", D(2026, 8, 2)), True,
                                   sync=view).kind, ad.OLD_SAVE)
