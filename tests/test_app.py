import datetime, tkinter, unittest
from unittest import mock
from dualml import app, backups, blockmap as bm, config, monitor

class StubMonitor:
    def __init__(self, status): self.status = status
    def poll(self): return self.status
    def game_running(self): return self.status.state != monitor.NO_GAME
    def close(self): pass

class StubWatcher:
    handled = 0
    def check(self): return None
    def mark_current_as_handled(self): self.handled += 1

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
        exc = backups.RestoreFailed.build(12, 13, True, "x")
        a, shown = self.restore_with(exc)
        self.assertEqual(shown, [str(exc)])
        self.assertIn("versione 13", shown[0])
        self.assertTrue(self.last_log(a).endswith(str(exc)))

    def test_restore_not_started_before_oserror(self):
        exc = backups.RestoreNotStarted(12, "disco pieno")
        a, shown = self.restore_with(exc)
        self.assertEqual(shown, [str(exc)])

    def test_restore_other_oserror(self):
        a, shown = self.restore_with(OSError("[Errno 13] negato"))
        self.assertEqual(len(shown), 1)
        self.assertTrue(shown[0].startswith("Ripristino non riuscito per un errore del sistema"))
        self.assertIn("negato", shown[0])

    def test_restore_refused_when_no_access(self):
        calls = []
        class Store(RaisingStore):
            def restore(self, number, game_running):
                calls.append(game_running)
                raise backups.RestoreRefused("x")
        class Mon(StubMonitor):
            def game_running(self): return False   # even if the monitor said no
        a = self.make(Store(None), monitor.Status(monitor.NO_ACCESS))
        a.mon = Mon(monitor.Status(monitor.NO_ACCESS))
        a.versions_list.selection_set(0)
        with mock.patch("tkinter.messagebox.askyesno", return_value=True), \
             mock.patch("tkinter.messagebox.showwarning"):
            a._restore()
        self.assertEqual(calls, [True])

    def test_restore_refused_list_unreadable_message(self):
        class Store(RaisingStore):
            def restore(self, number, game_running): raise backups.RestoreRefused("x")
        class Mon(StubMonitor):
            def process_list_unreadable(self): return True
        a = self.make(Store(None), monitor.Status(monitor.NO_LIST))
        a.mon = Mon(monitor.Status(monitor.NO_LIST))
        a.versions_list.selection_set(0)
        with mock.patch("tkinter.messagebox.askyesno", return_value=True), \
                mock.patch("tkinter.messagebox.showwarning") as w:
            a._restore()
        self.assertEqual(w.call_args[0][1],
                         "Elenco dei processi non leggibile: ripristino non consentito, riprova.")

    def test_restore_refused_stale_no_list_but_game_running(self):
        class Store(RaisingStore):
            def restore(self, number, game_running): raise backups.RestoreRefused("x")
        class Mon(StubMonitor):
            def process_list_unreadable(self): return False
        a = self.make(Store(None), monitor.Status(monitor.NO_LIST))
        a.mon = Mon(monitor.Status(monitor.NO_GAME))
        a.versions_list.selection_set(0)
        with mock.patch("tkinter.messagebox.askyesno", return_value=True), \
                mock.patch("tkinter.messagebox.showwarning") as w:
            a._restore()
        self.assertEqual(w.call_args[0][1], "Chiudi il gioco prima di ripristinare.")

    def test_restore_logs_rescue_dir_on_success_and_failure(self):
        for exc in (None, backups.RestoreNotStarted(12, "x")):
            class Store(RaisingStore):
                last_safety_version = None
                last_rescue_dir = r"C:\bk\recupero-1"
                def restore(self, number, game_running):
                    if exc: raise exc
            a = self.make(Store(None))
            a.versions_list.selection_set(0)
            with mock.patch("tkinter.messagebox.askyesno", return_value=True), \
                    mock.patch("tkinter.messagebox.showinfo"), \
                    mock.patch("tkinter.messagebox.showerror"):
                a._restore()
            logs = "\n".join(a.log_list.get(0, "end"))
            self.assertIn(r"C:\bk\recupero-1", logs)
            self.assertIn("recuper", logs)

    def test_restore_success_message_and_handled(self):
        class Store(RaisingStore):
            last_safety_version = 13
            def restore(self, number, game_running): return None
        a = self.make(Store(None))
        a.versions_list.selection_set(0)
        with mock.patch("tkinter.messagebox.askyesno", return_value=True), \
             mock.patch("tkinter.messagebox.showinfo") as info:
            a._restore()
        text = info.call_args.args[1]
        self.assertIn("copia n. 12", text)
        self.assertIn("copia n. 13 (prima del ripristino)", text)
        self.assertEqual(a.watcher.handled, 1)
        self.assertIn("copia n. 12", self.last_log(a))

    def test_restore_success_without_safety(self):
        class Store(RaisingStore):
            last_safety_version = None
            def restore(self, number, game_running): return None
        a = self.make(Store(None))
        a.versions_list.selection_set(0)
        with mock.patch("tkinter.messagebox.askyesno", return_value=True), \
             mock.patch("tkinter.messagebox.showinfo") as info:
            a._restore()
        self.assertNotIn("prima del ripristino", info.call_args.args[1])

    def test_register_unexpected_exception_logged(self):
        club = bm.Club(0x001F4023, 125, 35, "AS Roma")
        st = monitor.Status(monitor.LOADED, "sconosciuto", club, datetime.date(2026, 8, 1), ())
        a = self.make(StubStore(), st)
        with mock.patch("dualml.config.register", side_effect=RuntimeError("boom")):
            a._register_world("master")
        self.assertIn("Registrazione non riuscita", self.last_log(a))
        self.assertIn("boom", self.last_log(a))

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


class WindowStateTest(unittest.TestCase):
    CLUB = bm.Club(0x001F4023, 125, 35, "AS Roma")

    def make(self, status, mon=None):
        try:
            a = app.App(mon or StubMonitor(status), StubWatcher(), StubStore(),
                        config.default_config("."), "unused.json", poll_ms=10**9)
        except tkinter.TclError:
            self.skipTest("nessuno schermo disponibile")
        self.addCleanup(a.destroy)
        return a

    def loaded(self, role, roster=()):
        return monitor.Status(monitor.LOADED, role, self.CLUB, datetime.date(2026, 8, 1), roster)

    def btn(self, a):
        return str(a.master_btn.cget("state")), str(a.slave_btn.cget("state"))

    def test_first_refresh_at_startup(self):
        a = self.make(self.loaded("sconosciuto"))
        self.assertEqual(a.world_var.get(), "AS Roma (non registrato)")

    def test_no_access(self):
        a = self.make(monitor.Status(monitor.NO_ACCESS))
        self.assertEqual(a.status_var.get(), monitor.NO_ACCESS)
        self.assertEqual(a.world_var.get(), "—")
        self.assertEqual(self.btn(a), ("disabled", "disabled"))

    def test_buttons_by_role(self):
        for role, want in (("master", ("disabled", "normal")),
                           ("slave", ("normal", "disabled")),
                           ("sconosciuto", ("normal", "normal"))):
            a = self.make(self.loaded(role))
            self.assertEqual(self.btn(a), want, role)
        a = self.make(monitor.Status(monitor.NO_ML))
        self.assertEqual(self.btn(a), ("disabled", "disabled"))

    def test_poll_failure_clears_world_and_logs_once(self):
        class Flaky(StubMonitor):
            fail = False
            def poll(self):
                if self.fail: raise RuntimeError("lettura fallita")
                return self.status
        m = Flaky(self.loaded("master"))
        a = self.make(None, m)
        self.assertEqual(a.world_var.get(), "AS Roma (master)")
        m.fail = True
        a.refresh(); a.refresh()
        self.assertEqual(a.status_var.get(), "errore di lettura")
        self.assertEqual(a.world_var.get(), "—")
        self.assertEqual(a.date_var.get(), "—")
        self.assertEqual(self.btn(a), ("disabled", "disabled"))
        lines = [a.log_list.get(i) for i in range(a.log_list.size())]
        self.assertEqual(len(lines), 1)
        self.assertIn("lettura fallita", lines[0])
        m.fail = False
        a.refresh()
        self.assertEqual(a.world_var.get(), "AS Roma (master)")

    def test_register_uses_set_config(self):
        class Mon(StubMonitor):
            got = None
            def set_config(self, cfg): self.got = cfg
        m = Mon(self.loaded("sconosciuto"))
        a = self.make(None, m)
        with mock.patch("dualml.config.save"):
            a._register_world("master")
        self.assertIs(m.got, a.cfg)
        self.assertEqual(a.cfg.master.club_token, self.CLUB.token)

    def test_columns_align_and_truncate(self):
        long = "X" * 60
        pls = tuple(bm.Player(i, i, n, self.CLUB.token, datetime.date(2030, 8, 31), None)
                    for i, n in enumerate(("Al", "Paulo Dybala", long)))
        a = self.make(self.loaded("master", pls))
        rows = [a.roster_list.get(i) for i in range(3)]
        self.assertEqual({len(r) for r in rows}, {app.NAME_WIDTH + 11})
        self.assertTrue(rows[2].startswith("X" * (app.NAME_WIDTH - 1) + "…"))
        self.assertTrue(all(r.endswith("31/08/2030") for r in rows))

    def test_game_running_counts_no_access(self):
        # the game runs but cannot be opened: poll says NO_ACCESS, game_running True
        mon = monitor.Monitor(config.default_config("."), pid_finder=lambda: 4242)
        with mock.patch.object(monitor.process, "GameProcess",
                               side_effect=monitor.process.AccessDenied("denied")):
            self.assertEqual(mon.poll().state, monitor.NO_ACCESS)
        self.assertTrue(mon.game_running())

    def test_process_list_unreadable_fails_closed(self):
        def boom(): raise OSError("snapshot")
        mon = monitor.Monitor(config.default_config("."), pid_finder=boom)
        self.assertTrue(mon.game_running())
        self.assertEqual(mon.poll().state, monitor.NO_LIST)


class ResolveBackupDirTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.addCleanup(self.tmp.cleanup)

    def test_existing_configured_is_used(self):
        import os
        app_dir = os.path.join(self.d, "app")
        os.makedirs(os.path.join(app_dir, "backups"))
        existing = os.path.join(self.d, "elsewhere")
        os.makedirs(existing)
        self.assertEqual(app.resolve_backup_dir(existing, app_dir), app.BackupDirChoice(existing))

    def test_moved_app_falls_back_and_persists(self):
        import os
        app_dir = os.path.join(self.d, "app")
        os.makedirs(os.path.join(app_dir, "backups"))
        old = os.path.join(self.d, "gone", "backups")   # drive present, folder gone
        c = app.resolve_backup_dir(old, app_dir)
        self.assertEqual(c.path, os.path.join(app_dir, "backups"))
        self.assertTrue(c.persist)
        self.assertIsNone(c.error)
        self.assertIn("non esiste", c.note)

    def test_custom_named_folder_fallback_is_session_only(self):
        import os
        app_dir = os.path.join(self.d, "app")
        os.makedirs(os.path.join(app_dir, "backups"))
        old = os.path.join(self.d, "gone", "mie-copie")
        c = app.resolve_backup_dir(old, app_dir)
        self.assertEqual(c.path, os.path.join(app_dir, "backups"))
        self.assertFalse(c.persist)
        self.assertIn("solo per questa sessione", c.note)

    def test_new_install_keeps_configured(self):
        import os
        bare = os.path.join(self.d, "bare")
        os.makedirs(bare)
        old = os.path.join(self.d, "gone", "backups")
        self.assertEqual(app.resolve_backup_dir(old, bare), app.BackupDirChoice(old))

    def test_unreachable_drive_is_an_error_without_fallback(self):
        import os
        app_dir = os.path.join(self.d, "app")
        os.makedirs(os.path.join(app_dir, "backups"))
        gone = os.path.join(self.d, "gone", "backups")
        with mock.patch.object(app, "_drive_present", return_value=False):
            c = app.resolve_backup_dir(gone, app_dir)
        self.assertEqual(c.path, gone)
        self.assertFalse(c.persist)
        self.assertIn("non è raggiungibile", c.error)

    def test_drive_present_real(self):
        import os
        self.assertTrue(app._drive_present(self.d))
        used = os.path.splitdrive(os.path.abspath(self.d))[0].upper()
        free = [c for c in "ZYXWVUTSRQPONMLKJIHGFED"
                if c + ":" != used and not os.path.isdir(c + ":\\")]
        if free:
            self.assertFalse(app._drive_present(free[0] + ":\\backups"))

    def test_app_dir_from_package_file(self):
        import os
        self.assertTrue(os.path.isfile(os.path.join(app.APP_DIR, "DualML.pyw")))
