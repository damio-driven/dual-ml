import datetime, os, tempfile, tkinter, unittest
from unittest import mock
from dualml import advisor, app, backups, blockmap as bm, config, monitor, slots, worldstate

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


D = datetime.date
SHA_M, SHA_S, SHA_X = "a" * 64, "b" * 64, "c" * 64
ROMA = bm.Club(0x001F4023, 125, 35, "AS Roma")


class PanelWatcher(StubWatcher):
    marked = False
    protected = True
    def is_current_protected(self): return self.protected
    def mark_current_as_handled(self): self.marked = True


class PanelMonitor(StubMonitor):
    block = None
    def read_loaded_block(self): return self.block


class PanelStore:
    def __init__(self, version=7, exc=None):
        self.version, self.exc, self.restored, self.asked = version, exc, [], []
    def list(self): return []
    def find_version(self, name, sha):
        self.asked.append((name, sha))
        return self.version
    def restore(self, number, game_running, only=None):
        if self.exc: raise self.exc
        self.restored.append((number, game_running, only))


class FakeTracker:
    def __init__(self, current=None):
        self.current = current or {"master": None, "slave": None}
        self.queue = []
    def check(self, status):
        out, self.queue = self.queue, []
        return out


class FakeSnaps:
    def __init__(self, exc=None): self.saved, self.exc = [], exc
    def save(self, role, block, date, sha):
        if self.exc: raise self.exc
        self.saved.append((role, date, sha))


def both_cfg():
    cfg = config.default_config(".")
    cfg = config.register(cfg, "master", 1, "AS Roma")
    return config.register(cfg, "slave", 2, "Frosinone")


def loaded(role, date):
    return monitor.Status(monitor.LOADED, role, ROMA, date, ())


def known(*items):
    return worldstate.State(known=tuple((sha, worldstate.Content(r, d)) for sha, r, d in items))


class SwitchPanelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state_path = os.path.join(self.tmp.name, "stato.json")

    def make(self, status, state=None, tracker=None, store=None, snaps=None, notify=None,
             watcher=None, mon=None, with_tracker=True):
        kw = {}
        if with_tracker:
            kw = dict(tracker=tracker or FakeTracker(), state=state or worldstate.State(),
                      state_path=self.state_path, snaps=snaps or FakeSnaps(),
                      notify=notify or (lambda kind: None))
        try:
            a = app.App(mon or PanelMonitor(status), watcher or PanelWatcher(),
                        store or PanelStore(), both_cfg(), "unused.json", poll_ms=10**9, **kw)
        except tkinter.TclError:
            self.skipTest("nessuno schermo disponibile")
        self.addCleanup(a.destroy)
        return a

    def logs(self, a):
        return "\n".join(a.log_list.get(0, "end"))

    def test_panel_absent_without_tracker(self):
        a = self.make(monitor.Status(monitor.NO_GAME), with_tracker=False)
        self.assertFalse(hasattr(a, "advice_var"))
        a.refresh()

    def test_advice_shown(self):
        a = self.make(loaded("master", D(2026, 8, 5)),
                      known((SHA_M, "master", D(2026, 8, 4))), FakeTracker({"master": SHA_M, "slave": None}))
        a.refresh()
        self.assertIn("salva nello slot 1", a.advice_var.get().lower())

    def test_world_lines(self):
        a = self.make(monitor.Status(monitor.NO_GAME),
                      known((SHA_M, "master", D(2026, 8, 4))), FakeTracker({"master": SHA_M, "slave": None}))
        a.refresh()
        self.assertIn("04/08/2026", a.world_vars["master"].get())
        self.assertIn("AS Roma", a.world_vars["master"].get())
        self.assertIn("non rilevata", a.world_vars["slave"].get())

    def test_world_line_foreign_and_unregistered(self):
        a = self.make(monitor.Status(monitor.NO_GAME),
                      known((SHA_X, "master", D(2026, 8, 4))), FakeTracker({"master": None, "slave": SHA_X}))
        a.refresh()
        self.assertIn("contiene AS Roma", a.world_vars["slave"].get())
        a.cfg = config.default_config(".")
        a.refresh()
        self.assertEqual(a.world_vars["master"].get(), "Master: non registrato")

    def test_event_updates_state_and_file(self):
        t = FakeTracker()
        a = self.make(loaded("master", D(2026, 8, 4)), tracker=t)
        t.queue = [slots.SlotEvent("master", "ML00000000", SHA_M, "master", D(2026, 8, 4))]
        a.refresh()
        self.assertEqual(worldstate.content_of(worldstate.load(self.state_path), SHA_M),
                         worldstate.Content("master", D(2026, 8, 4)))
        self.assertIn("Salvataggio rilevato", self.logs(a))

    def test_unattributed_event_logged_without_file(self):
        t = FakeTracker()
        a = self.make(loaded("master", D(2026, 8, 4)), tracker=t)
        t.queue = [slots.SlotEvent("slave", "ML00000001", SHA_S, None, None)]
        a.refresh()
        self.assertIn("Lo slot 2 è cambiato: contenuto non rilevato.", self.logs(a))
        self.assertFalse(os.path.exists(self.state_path))

    def test_recovered_slot_logged_as_known(self):
        t = FakeTracker()
        a = self.make(loaded("master", D(2026, 8, 4)),
                      known((SHA_S, "slave", D(2026, 8, 3))), tracker=t)
        t.queue = [slots.SlotEvent("slave", "ML00000001", SHA_S, None, None)]
        a.refresh()
        self.assertIn("Lo slot 2 ora contiene Frosinone al 03/08/2026.", self.logs(a))
        self.assertNotIn("contenuto non rilevato", self.logs(a))

    def test_state_save_error_keeps_memory(self):
        t = FakeTracker()
        a = self.make(loaded("master", D(2026, 8, 4)), tracker=t)
        t.queue = [slots.SlotEvent("master", "ML00000000", SHA_M, "master", D(2026, 8, 4))]
        with mock.patch("dualml.worldstate.save", side_effect=OSError("disco pieno")):
            a.refresh()
        self.assertIn("Impossibile salvare lo stato dei mondi: disco pieno", self.logs(a))
        self.assertIn("Salvataggio rilevato", self.logs(a))
        self.assertNotIn("Errore nel passaggio tra mondi", self.logs(a))
        self.assertEqual(worldstate.content_of(a.state, SHA_M),
                         worldstate.Content("master", D(2026, 8, 4)))

    def snap_app(self, snaps, block_date):
        mon = PanelMonitor(loaded("master", D(2026, 8, 4)))
        mon.block = b"blocco"
        t = FakeTracker()
        a = self.make(None, tracker=t, snaps=snaps, mon=mon)
        return a, t, mock.patch("dualml.blockmap.current_date", return_value=block_date)

    def test_snapshot_taken_on_right_slot_save(self):
        snaps = FakeSnaps()
        a, t, p = self.snap_app(snaps, D(2026, 8, 4))
        t.queue = [slots.SlotEvent("master", "ML00000000", SHA_M, "master", D(2026, 8, 4))]
        with p: a.refresh()
        self.assertEqual(snaps.saved, [("master", D(2026, 8, 4), SHA_M)])

    def test_no_snapshot_on_wrong_slot_or_date_mismatch(self):
        snaps = FakeSnaps()
        a, t, p = self.snap_app(snaps, D(2026, 8, 4))
        t.queue = [slots.SlotEvent("slave", "ML00000001", SHA_M, "master", D(2026, 8, 4))]
        with p: a.refresh()
        a2, t2, p2 = self.snap_app(snaps, D(2026, 8, 9))
        t2.queue = [slots.SlotEvent("master", "ML00000000", SHA_M, "master", D(2026, 8, 4))]
        with p2: a2.refresh()
        self.assertEqual(snaps.saved, [])

    def test_snapshot_error_does_not_break_refresh(self):
        snaps = FakeSnaps(OSError("snapshot negato"))
        a, t, p = self.snap_app(snaps, D(2026, 8, 4))
        t.queue = [slots.SlotEvent("master", "ML00000000", SHA_M, "master", D(2026, 8, 4))]
        with p: a.refresh()
        self.assertIn("Copia del mondo non riuscita: snapshot negato", self.logs(a))
        self.assertNotIn("Errore nel passaggio tra mondi", self.logs(a))
        self.assertIn("Salva nello slot 1", a.advice_var.get())

    def test_notify_once_per_change(self):
        notified = []
        mon = PanelMonitor(loaded("master", D(2026, 8, 5)))
        st = known((SHA_M, "master", D(2026, 8, 4)), (SHA_S, "slave", D(2026, 8, 3)))
        a = self.make(None, st, FakeTracker({"master": SHA_M, "slave": SHA_S}),
                      notify=notified.append, mon=mon)
        a.refresh(); a.refresh()
        mon.status = loaded("master", D(2026, 8, 4))
        a.refresh(); a.refresh()
        self.assertEqual(notified, [advisor.SAVE, advisor.LOAD])

    def wrong_slot_app(self, **kw):
        # lo slot 2 contiene il mondo master
        st = known((SHA_X, "master", D(2026, 8, 4)), (SHA_S, "slave", D(2026, 8, 3)))
        st = worldstate.set_last_good(st, "slave", SHA_S)
        return self.make(monitor.Status(monitor.NO_GAME), st,
                         FakeTracker({"master": SHA_M, "slave": SHA_X}), **kw)

    def test_wrong_slot_shows_restore_button(self):
        a = self.wrong_slot_app()
        a.refresh()
        self.assertEqual(a._advice.kind, advisor.WRONG_SLOT)
        self.assertNotEqual(a.recover_btn.winfo_manager(), "")
        a.mon.status = loaded("master", D(2026, 8, 4))
        a.tracker.current = {"master": SHA_M, "slave": None}
        a.state = known((SHA_M, "master", D(2026, 8, 4)))
        a.refresh()
        self.assertEqual(a.recover_btn.winfo_manager(), "")
        self.assertEqual(a._advice.kind, advisor.LEARN)
        a.mon.status = loaded("master", D(2026, 8, 3))
        a.tracker.current = {"master": SHA_M, "slave": SHA_S}
        a.state = known((SHA_M, "master", D(2026, 8, 3)), (SHA_S, "slave", D(2026, 8, 5)))
        a.refresh()
        self.assertEqual(a._advice.kind, advisor.PLAY)
        self.assertEqual(a.recover_btn.winfo_manager(), "")

    def test_wrong_slot_text_change_logged_and_notified(self):
        notified = []
        a = self.wrong_slot_app(notify=notified.append)
        a.refresh(); a.refresh()
        first = a.advice_var.get()
        a.mon.status = monitor.Status(monitor.NO_ACCESS)
        a.refresh()
        self.assertNotEqual(a.advice_var.get(), first)
        self.assertEqual(notified, [advisor.WRONG_SLOT])
        self.assertEqual(self.logs(a).count(first), 1)
        self.assertIn(a.advice_var.get(), self.logs(a))

    def recover(self, a):
        with mock.patch("tkinter.messagebox.askyesno", return_value=True) as ask, \
             mock.patch("tkinter.messagebox.showinfo") as info, \
             mock.patch("tkinter.messagebox.showwarning") as warn, \
             mock.patch("tkinter.messagebox.showerror") as err:
            a.refresh()
            a._recover_slot()
        return ask, [c.args[1] for c in info.call_args_list + warn.call_args_list + err.call_args_list]

    def test_recover_calls_single_slot_restore(self):
        store = PanelStore(7)
        a = self.wrong_slot_app(store=store)
        ask, _ = self.recover(a)
        self.assertEqual(store.restored, [(7, False, ("ML00000001",))])
        self.assertEqual(store.asked, [("ML00000001", SHA_S)])
        self.assertTrue(a.watcher.marked)
        self.assertIn("copia n. 7? L'altro slot non viene toccato.", ask.call_args.args[1])

    def test_recover_without_version(self):
        store = PanelStore(None)
        a = self.wrong_slot_app(store=store)
        _, shown = self.recover(a)
        self.assertEqual(store.restored, [])
        self.assertTrue(any("Nessuna copia contiene" in m for m in shown))

    def test_recover_refused_while_game_runs(self):
        store = PanelStore(7, backups.RestoreRefused("x"))
        a = self.wrong_slot_app(store=store)
        _, shown = self.recover(a)
        self.assertEqual(shown, ["Chiudi il gioco prima di ripristinare."])
        self.assertFalse(a.watcher.marked)

    def test_recover_refused_passes_game_running_true(self):
        class Store(PanelStore):
            def restore(self, number, game_running, only=None):
                self.flag = game_running
                if game_running:
                    raise backups.RestoreRefused("x")
                self.restored.append(number)
        store = Store(7)
        a = self.wrong_slot_app(store=store)
        a.mon.game_running = lambda: True
        _, shown = self.recover(a)
        self.assertTrue(store.flag)
        self.assertEqual(store.restored, [])
        self.assertEqual(shown, ["Chiudi il gioco prima di ripristinare."])

    def test_recover_stale_advice(self):
        store = PanelStore(7)
        a = self.wrong_slot_app(store=store)
        a.refresh()
        a.tracker.current = {"master": SHA_M, "slave": SHA_S}   # nel frattempo risolto
        a.state = known((SHA_M, "master", D(2026, 8, 4)), (SHA_S, "slave", D(2026, 8, 3)))
        with mock.patch("tkinter.messagebox.askyesno") as ask, \
             mock.patch("tkinter.messagebox.showinfo") as info:
            a._recover_slot()
        ask.assert_not_called()
        self.assertEqual(store.restored, [])
        self.assertIn("Non c'è più nessuno slot da recuperare.", self.logs(a))
        self.assertEqual(info.call_args.args[1], "Non c'è più nessuno slot da recuperare.")

    def test_recover_find_version_oserror(self):
        class Store(PanelStore):
            def find_version(self, name, sha): raise OSError("disco")
        a = self.wrong_slot_app(store=Store())
        _, shown = self.recover(a)
        self.assertEqual(shown, ["Impossibile leggere le copie di sicurezza: disco"])
        self.assertIn("Impossibile leggere le copie di sicurezza: disco", self.logs(a))

    def test_exception_in_panel_does_not_break_refresh(self):
        a = self.make(monitor.Status(monitor.NO_GAME))
        a.tracker.check = mock.Mock(side_effect=RuntimeError("guasto"))
        a.refresh(); a.refresh()
        self.assertEqual(self.logs(a).count("guasto"), 1)

    def test_state_survives_restart(self):
        t = FakeTracker({"master": SHA_M, "slave": None})
        a = self.make(loaded("master", D(2026, 8, 5)), tracker=t)
        t.queue = [slots.SlotEvent("master", "ML00000000", SHA_M, "master", D(2026, 8, 4))]
        a.refresh()
        first = a.advice_var.get()
        a2 = self.make(loaded("master", D(2026, 8, 5)), worldstate.load(self.state_path),
                       FakeTracker({"master": SHA_M, "slave": None}))
        a2.refresh()
        self.assertEqual(a2.advice_var.get(), first)
        self.assertIn("salva nello slot 1", first.lower())
