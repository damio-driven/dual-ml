import datetime, tkinter, unittest
from unittest import mock
from dualml import app, backups, blockmap as bm, config, monitor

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


class FakeVersion:
    number = 12
    created = datetime.datetime(2026, 11, 26, 1, 13)
    reason = "manuale"


class RaisingStore:
    def __init__(self, exc): self.exc = exc
    def list(self): return [FakeVersion()]
    def restore(self, number, game_running): raise self.exc


class ErrorTextTest(unittest.TestCase):
    def make(self, store, status=None):
        status = status or monitor.Status(monitor.NO_GAME)
        try:
            a = app.App(StubMonitor(status), StubWatcher(), store,
                        config.default_config("."), "unused.json", poll_ms=10**9)
        except tkinter.TclError:
            self.skipTest("nessuno schermo disponibile")
        self.addCleanup(a.destroy)
        a.refresh()
        return a

    def restore_with(self, exc):
        a = self.make(RaisingStore(exc))
        a.versions_list.selection_set(0)
        with mock.patch("tkinter.messagebox.askyesno", return_value=True), \
             mock.patch("tkinter.messagebox.showwarning") as warn, \
             mock.patch("tkinter.messagebox.showerror") as err:
            a._restore()
        shown = [c.args[1] for c in warn.call_args_list + err.call_args_list]
        return a, shown

    def last_log(self, a):
        return a.log_list.get("end")

    def test_restore_refused(self):
        a, shown = self.restore_with(backups.RestoreRefused("the game is running"))
        self.assertEqual(shown, ["Chiudi il gioco prima di ripristinare."])
        self.assertTrue(self.last_log(a).endswith("Chiudi il gioco prima di ripristinare."))

    def test_restore_corrupted(self):
        a, shown = self.restore_with(ValueError("backup version 12 is corrupted (ML00000000)"))
        want = "La copia n. 12 è rovinata: ripristino annullato, salvataggi non toccati."
        self.assertEqual(shown, [want])
        self.assertTrue(self.last_log(a).endswith(want))

    def test_restore_missing_version(self):
        a, shown = self.restore_with(KeyError(12))
        self.assertEqual(shown, ["La copia n. 12 non esiste più."])
        self.assertTrue(self.last_log(a).endswith("La copia n. 12 non esiste più."))

    def test_restore_failed(self):
        a, shown = self.restore_with(backups.RestoreFailed("restore failed (x); previous state rolled back"))
        self.assertEqual(len(shown), 1)
        self.assertTrue(shown[0].startswith("Ripristino non riuscito."))
        self.assertIn("prima del ripristino", shown[0])
        self.assertIn("restore failed (x)", shown[0])
        self.assertIn("Ripristino non riuscito.", self.last_log(a))

    def test_register_duplicate_club(self):
        club = bm.Club(0x001F4023, 125, 35, "AS Roma")
        st = monitor.Status(monitor.LOADED, "sconosciuto", club, datetime.date(2026, 8, 1), ())
        a = self.make(StubStore(), st)
        a.cfg = config.register(a.cfg, "slave", club.token, club.name)
        a._register_world("master")
        self.assertTrue(self.last_log(a).endswith("Questo club è già registrato come l'altro mondo."))


class ErroringWatcher:
    def __init__(self): self.last_error = None
    def check(self): return None


class WatcherErrorLogTest(unittest.TestCase):
    def test_copy_error_logged_once_per_distinct_error(self):
        w = ErroringWatcher()
        try:
            a = app.App(StubMonitor(monitor.Status(monitor.NO_GAME)), w, StubStore(),
                        config.default_config("."), "unused.json", poll_ms=10**9)
        except tkinter.TclError:
            self.skipTest("nessuno schermo disponibile")
        self.addCleanup(a.destroy)
        def lines():
            return [a.log_list.get(i) for i in range(a.log_list.size())]
        a.refresh()
        self.assertEqual(lines(), [])
        w.last_error = "[Errno 13] locked"
        a.refresh(); a.refresh()
        self.assertEqual(len(lines()), 1)
        self.assertIn("Copia automatica non riuscita", lines()[0])
        self.assertIn("locked", lines()[0])
        w.last_error = "[Errno 28] disk full"
        a.refresh()
        self.assertEqual(len(lines()), 2)
        self.assertIn("disk full", lines()[1])
