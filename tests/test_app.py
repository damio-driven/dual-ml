import datetime, tkinter, unittest
from dualml import app, blockmap as bm, config, monitor

class StubMonitor:
    def __init__(self, status): self.status = status
    def poll(self): return self.status
    def game_running(self): return self.status.state != monitor.NO_GAME
    def close(self): pass

class StubWatcher:
    def check(self): return None

class StubStore:
    def list(self): return []

class AppTest(unittest.TestCase):
    def make(self, status):
        try:
            a = app.App(StubMonitor(status), StubWatcher(), StubStore(),
                        config.default_config("."), "unused.json", poll_ms=10**9)
        except tkinter.TclError:
            self.skipTest("nessuno schermo disponibile")
        self.addCleanup(a.destroy)
        a.refresh()
        return a

    def test_no_game(self):
        a = self.make(monitor.Status(monitor.NO_GAME))
        self.assertEqual(a.status_var.get(), "gioco non avviato")
        self.assertEqual(a.world_var.get(), "—")
        self.assertEqual(a.roster_list.size(), 0)

    def test_loaded_unregistered(self):
        club = bm.Club(0x001F4023, 125, 35, "AS Roma")
        pl = bm.Player(1195, 47179, "Paulo Dybala", club.token, datetime.date(2030, 8, 31), None)
        a = self.make(monitor.Status(monitor.LOADED, "sconosciuto", club, datetime.date(2026, 8, 1), (pl,)))
        self.assertEqual(a.world_var.get(), "AS Roma (non registrato)")
        self.assertEqual(a.date_var.get(), "01/08/2026")
        self.assertEqual(a.roster_list.size(), 1)
        self.assertIn("31/08/2030", a.roster_list.get(0))

    def test_refresh_survives_monitor_error(self):
        class Boom(StubMonitor):
            def poll(self): raise RuntimeError("x")
        try:
            a = app.App(Boom(monitor.Status(monitor.NO_GAME)), StubWatcher(), StubStore(),
                        config.default_config("."), "unused.json", poll_ms=10**9)
        except tkinter.TclError:
            self.skipTest("nessuno schermo disponibile")
        self.addCleanup(a.destroy)
        a.refresh()   # non deve sollevare
