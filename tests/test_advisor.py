import datetime, unittest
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
