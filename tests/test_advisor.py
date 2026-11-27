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
        for st in (None, monitor.Status(monitor.NO_GAME), monitor.Status(monitor.NO_ML)):
            a = ad.advise(CFG, s, CUR, st, True)
            self.assertEqual((a.kind, a.role), (ad.LOAD, "slave"))

    def test_unknown_other_slot_asks_to_learn(self):
        s = ws.remember(ws.State(), A, "master", D(2026, 8, 1))
        st = loaded("master", D(2026, 8, 1))
        a = ad.advise(CFG, s, {"master": A, "slave": X}, st, True)
        self.assertEqual((a.kind, a.role), (ad.LEARN, "slave"))
        a = ad.advise(CFG, s, {"master": A, "slave": None}, None, True)
        self.assertEqual((a.kind, a.role), (ad.LEARN, "slave"))
        a = ad.advise(CFG, ws.State(), {"master": X, "slave": X}, None, True)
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
    def test_unreadable_states_give_no_load_advice(self):
        s = state(D(2026, 8, 4), D(2026, 8, 1))
        for stt in (monitor.NO_ACCESS, monitor.NO_LIST, monitor.BAD_LAYOUT):
            a = ad.advise(CFG, s, CUR, monitor.Status(stt), True)
            self.assertEqual((a.kind, a.role), (ad.BLIND, ""))
            self.assertEqual(a.text, "Stato del gioco non leggibile: nessun consiglio finché "
                                     "non torna leggibile.")
        for st in (monitor.Status(monitor.NO_GAME), monitor.Status(monitor.NO_ML), None):
            self.assertEqual(ad.advise(CFG, s, CUR, st, True).kind, ad.LOAD)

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
        self.assertIn("Salva subito AS Roma nello slot 1, poi chiudi il gioco e recupera lo slot 2.", a.text)

    def test_wrong_slot_text_when_overwritten_world_loaded(self):
        a = self._wrong(loaded("slave", D(2026, 8, 1)))
        self.assertEqual(a.kind, ad.WRONG_SLOT)
        self.assertIn("lo rimette a posto", a.text)
        self.assertIn("Salva subito Frosinone nello slot 2", a.text)
        self.assertNotIn("chiudi il gioco", a.text.lower())

    def test_wrong_slot_text_when_nothing_loaded(self):
        for st in (None, monitor.Status(monitor.NO_ACCESS), loaded("sconosciuto", D(2026, 8, 1))):
            a = self._wrong(st)
            self.assertEqual(a.kind, ad.WRONG_SLOT)
            self.assertIn("Chiudi il gioco e recupera lo slot 2", a.text)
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
                 ad.advise(cfg, s, CUR, None, True),
                 ad.advise(cfg, s, CUR, loaded("master", D(2026, 8, 4)), True)]
        self.assertEqual([t.kind for t in texts], [ad.PLAY, ad.LOAD, ad.LOAD])
        extra = [ad.advise(cfg, s, {"master": A, "slave": X},
                           loaded("master", D(2026, 8, 4)), True)]
        s2 = ws.remember(state(D(2026, 8, 1), D(2026, 8, 1)), X, "master", D(2026, 8, 4))
        wrong = ad.advise(cfg, s2, {"master": A, "slave": X}, None, True)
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


class WrongSlotTailTest(unittest.TestCase):
    TAIL2 = "Chiudi il gioco e recupera lo slot 2."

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
        s = ws.remember(state(D(2026, 8, 6), D(2026, 8, 1)), X, "master", D(2026, 8, 4))
        a = ad.advise(CFG, s, {"master": A, "slave": X}, loaded("master", D(2026, 8, 4)), True)
        self.assertEqual(a.kind, ad.WRONG_SLOT)
        self.assertTrue(a.text.endswith(self.TAIL2), a.text)
        self.assertNotIn("Salva subito", a.text)

    def test_wrong_slot_X_saved_waits_for_copy(self):
        s = ws.remember(state(D(2026, 8, 4), D(2026, 8, 1)), X, "master", D(2026, 8, 4))
        cur = {"master": A, "slave": X}
        st = loaded("master", D(2026, 8, 4))
        a = ad.advise(CFG, s, cur, st, False)
        self.assertEqual(a.kind, ad.WRONG_SLOT)
        self.assertIn("Attendi la copia di sicurezza", a.text)
        a = ad.advise(CFG, s, cur, st, True)
        self.assertTrue(a.text.endswith(self.TAIL2), a.text)

    def test_wrong_slot_game_not_running(self):
        s = ws.remember(state(D(2026, 8, 1), D(2026, 8, 1)), X, "master", D(2026, 8, 4))
        a = ad.advise(CFG, s, {"master": A, "slave": X}, monitor.Status(monitor.NO_GAME), True)
        self.assertTrue(a.text.endswith(" Recupera lo slot 2."), a.text)
        self.assertNotIn("Chiudi il gioco", a.text)
