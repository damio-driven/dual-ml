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
        self.busy = ()
    def check(self, status):
        out, self.queue = self.queue, []
        return out
    def changing(self): return self.busy
    bad = ()
    gone = ()
    def unreadable(self): return self.bad
    def missing(self): return self.gone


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
        # lo slot 2 contiene il mondo master (copia ridondante: lo slot 1 è aggiornato)
        st = known((SHA_X, "master", D(2026, 8, 4)), (SHA_S, "slave", D(2026, 8, 3)),
                   (SHA_M, "master", D(2026, 8, 4)))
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

    # -- final fix wave -----------------------------------------------------
    def stray_newest_app(self, **kw):
        # lo slot 2 contiene il mondo master e quella copia è la più recente
        st = known((SHA_X, "master", D(2026, 8, 6)), (SHA_S, "slave", D(2026, 8, 3)),
                   (SHA_M, "master", D(2026, 8, 4)))
        st = worldstate.set_last_good(st, "slave", SHA_S)
        return self.make(monitor.Status(monitor.NO_GAME), st,
                         FakeTracker({"master": SHA_M, "slave": SHA_X}), **kw)

    def test_restore_button_hidden_and_recover_refused_when_not_safe(self):
        store = PanelStore(7)
        a = self.stray_newest_app(store=store)
        a.refresh()
        self.assertEqual(a._advice.kind, advisor.WRONG_SLOT)
        self.assertFalse(a._advice.recover)
        self.assertEqual(a.recover_btn.winfo_manager(), "")
        ask, shown = self.recover(a)
        ask.assert_not_called()
        self.assertEqual(store.restored, [])
        self.assertEqual(shown, ["Recupero non sicuro adesso: segui il consiglio."])
        self.assertIn("Recupero non sicuro adesso", self.logs(a))

    def test_store_keep_is_set_from_state(self):
        store = PanelStore()
        st = worldstate.set_last_good(known((SHA_M, "master", D(2026, 8, 4))), "master", SHA_M)
        a = self.make(monitor.Status(monitor.NO_GAME), st, store=store)
        a.refresh()
        self.assertEqual(store.keep, {"ML00000000": SHA_M})
        a.state = worldstate.set_last_good(a.state, "slave", SHA_S)
        a.refresh()
        self.assertEqual(store.keep, {"ML00000000": SHA_M, "ML00000001": SHA_S})

    INTER = bm.Club(0x99, 1, 1, "Inter")

    def register_app(self):
        st = known((SHA_M, "master", D(2026, 8, 4)), (SHA_S, "slave", D(2026, 8, 3)))
        st = worldstate.set_last_good(worldstate.set_last_good(st, "master", SHA_M), "slave", SHA_S)
        return self.make(monitor.Status(monitor.LOADED, "sconosciuto", self.INTER, D(2026, 8, 4), ()), st)

    def test_register_replacing_club_declined(self):
        a = self.register_app()
        before = a.cfg
        with mock.patch("tkinter.messagebox.askyesno", return_value=False) as ask, \
                mock.patch("dualml.config.save") as save:
            a._register_world("master")
        self.assertEqual(ask.call_args.args[1], "Master è già AS Roma (slot 1). Sostituire con Inter? "
                                                "Il programma dimenticherà i salvataggi noti di questo mondo.")
        save.assert_not_called()
        self.assertIs(a.cfg, before)
        self.assertEqual(a.cfg.master.club_token, 1)
        self.assertEqual(len(a.state.known), 2)

    def test_register_replacing_club_accepted_forgets_role(self):
        a = self.register_app()
        a.refresh()
        with mock.patch("tkinter.messagebox.askyesno", return_value=True), \
                mock.patch("dualml.config.save"):
            a._register_world("master")
        self.assertEqual(a.cfg.master.club_token, 0x99)
        self.assertEqual(a.state.known, ((SHA_S, worldstate.Content("slave", D(2026, 8, 3))),))
        self.assertEqual(a.state.last_good, (("slave", SHA_S),))
        self.assertEqual(worldstate.load(self.state_path), a.state)

    def test_register_same_club_again_asks_nothing(self):
        a = self.make(monitor.Status(monitor.LOADED, "master", bm.Club(1, 1, 1, "AS Roma"),
                                     D(2026, 8, 4), ()))
        with mock.patch("tkinter.messagebox.askyesno") as ask, mock.patch("dualml.config.save"):
            a._register_world("master")
        ask.assert_not_called()

    def test_register_unregistered_role_asks_nothing(self):
        a = self.register_app()
        a.cfg = config.default_config(".")
        with mock.patch("tkinter.messagebox.askyesno") as ask, mock.patch("dualml.config.save"):
            a._register_world("master")
        ask.assert_not_called()
        self.assertEqual(a.cfg.master.club_token, 0x99)

    def test_saving_in_progress_shows_text_without_advice_or_sound(self):
        notified = []
        t = FakeTracker({"master": SHA_M, "slave": None})
        a = self.make(loaded("master", D(2026, 8, 5)), known((SHA_M, "master", D(2026, 8, 4))), t,
                      notify=notified.append)
        a.refresh()
        self.assertIn("Salva nello slot 1", a.advice_var.get())
        kind = a._advice_kind
        n_logs = a.log_list.size()
        t.busy = ("master",)
        a.mon.status = loaded("master", D(2026, 8, 6))
        a.refresh(); a.refresh()
        self.assertEqual(a.advice_var.get(), "Salvataggio in corso…")
        self.assertIsNone(a._advice)
        self.assertEqual(a.log_list.size(), n_logs)
        self.assertEqual(a._advice_kind, kind)
        self.assertEqual(notified, [advisor.SAVE])
        t.busy = ()
        a.refresh()
        self.assertIn("Salva nello slot 1", a.advice_var.get())
        self.assertEqual(notified, [advisor.SAVE])

    def test_failed_update_leaves_no_stale_advice(self):
        a = self.wrong_slot_app()
        a.refresh()
        self.assertIsNotNone(a._advice)
        a.tracker.check = mock.Mock(side_effect=RuntimeError("guasto"))
        a.refresh()
        self.assertIsNone(a._advice)

    def test_unattributed_event_in_own_slot_sets_last_good(self):
        t = FakeTracker()
        a = self.make(loaded("master", D(2026, 8, 4)),
                      known((SHA_S, "slave", D(2026, 8, 3))), tracker=t)
        t.queue = [slots.SlotEvent("slave", "ML00000001", SHA_S, None, None)]
        a.refresh()
        self.assertEqual(worldstate.last_good_of(a.state, "slave"), SHA_S)
        self.assertEqual(worldstate.last_good_of(worldstate.load(self.state_path), "slave"), SHA_S)

    def test_unattributed_event_with_foreign_content_sets_nothing(self):
        t = FakeTracker()
        a = self.make(loaded("master", D(2026, 8, 4)),
                      known((SHA_X, "master", D(2026, 8, 3))), tracker=t)
        t.queue = [slots.SlotEvent("slave", "ML00000001", SHA_X, None, None)]
        a.refresh()
        self.assertIsNone(worldstate.last_good_of(a.state, "slave"))

    def test_startup_sets_last_good_for_own_slots(self):
        a = self.make(monitor.Status(monitor.NO_GAME),
                      known((SHA_M, "master", D(2026, 8, 4)), (SHA_X, "master", D(2026, 8, 5))),
                      FakeTracker({"master": SHA_M, "slave": SHA_X}))
        self.assertEqual(worldstate.last_good_of(a.state, "master"), SHA_M)
        self.assertIsNone(worldstate.last_good_of(a.state, "slave"))     # stray: not its own world
        self.assertEqual(worldstate.last_good_of(worldstate.load(self.state_path), "master"), SHA_M)

    def test_wait_copy_mentions_copy_failure(self):
        w = PanelWatcher(); w.protected = False
        a = self.make(loaded("master", D(2026, 8, 1)), known((SHA_M, "master", D(2026, 8, 1))),
                      FakeTracker({"master": SHA_M, "slave": None}), watcher=w)
        a.refresh()
        self.assertEqual(a._advice.kind, advisor.WAIT_COPY)
        self.assertNotIn("Copia non riuscita", a.advice_var.get())
        w.last_error = "disco pieno"
        a.refresh()
        self.assertTrue(a.advice_var.get().endswith("Attendo la copia di sicurezza… "
                                                    "Copia non riuscita: vedi il Registro."))
        self.assertNotIn("Copia non riuscita: vedi", a._advice.text)

    def test_unregistered_text_in_window(self):
        a = self.make(monitor.Status(monitor.NO_GAME))
        a.cfg = config.register(config.default_config("."), "master", 1, "AS Roma")
        a.refresh()
        self.assertEqual(a.advice_var.get(),
                         "Registra la slave: carica lo slot 2 e premi «Registra come slave».")

    def test_one_failing_event_does_not_drop_the_others(self):
        t = FakeTracker()
        a = self.make(loaded("master", D(2026, 8, 4)), tracker=t)
        t.queue = [slots.SlotEvent("master", "ML00000000", SHA_M, "master", D(2026, 8, 4)),
                   slots.SlotEvent("slave", "ML00000001", SHA_S, "slave", D(2026, 8, 3))]
        real = a._handle_event
        def flaky(event):
            if event.role == "master":
                raise RuntimeError("guasto evento")
            real(event)
        a._handle_event = flaky
        a.refresh()
        self.assertEqual(worldstate.content_of(a.state, SHA_S), worldstate.Content("slave", D(2026, 8, 3)))
        self.assertEqual(self.logs(a).count("guasto evento"), 1)
        t.queue = [slots.SlotEvent("master", "ML00000000", SHA_M, "master", D(2026, 8, 4)),
                   slots.SlotEvent("slave", "ML00000001", SHA_X, "master", D(2026, 8, 4))]
        def always(event):
            raise RuntimeError("stesso errore")
        a._handle_event = always
        a.refresh()
        self.assertEqual(self.logs(a).count("stesso errore"), 1)

    # -- second re-review round ---------------------------------------------
    def test_pins_set_before_first_watcher_check(self):
        seen = []
        store = PanelStore()
        class W(PanelWatcher):
            def check(self):
                seen.append(dict(getattr(store, "keep", {})))
        st = worldstate.set_last_good(known((SHA_M, "master", D(2026, 8, 4))), "master", SHA_M)
        self.make(monitor.Status(monitor.NO_GAME), st, store=store, watcher=W())
        self.assertEqual(seen[0], {"ML00000000": SHA_M})

    def test_unreadable_slot_shows_normal_advice_and_world_line(self):
        t = FakeTracker({"master": SHA_M, "slave": None})
        a = self.make(loaded("master", D(2026, 8, 5)), known((SHA_M, "master", D(2026, 8, 4))), t)
        t.busy, t.bad = (), ("slave",)
        a.refresh()
        self.assertNotEqual(a.advice_var.get(), "Salvataggio in corso…")
        self.assertIsNotNone(a._advice)
        self.assertTrue(a.world_vars["slave"].get().endswith("file assente o illeggibile"))
        self.assertIn("salvata al", a.world_vars["master"].get())

    def test_missing_slot_file_world_line(self):
        t = FakeTracker({"master": SHA_M, "slave": None})
        a = self.make(monitor.Status(monitor.NO_GAME), known((SHA_M, "master", D(2026, 8, 4))), t)
        t.gone = ("slave",)
        a.refresh()
        self.assertTrue(a.world_vars["slave"].get().endswith("— file assente"), a.world_vars["slave"].get())
        self.assertNotIn("non rilevata", a.world_vars["slave"].get())

    def test_recover_while_saving_says_retry(self):
        a = self.wrong_slot_app()
        a.refresh()
        a.tracker.busy = ("slave",)
        with mock.patch("tkinter.messagebox.askyesno") as ask, \
             mock.patch("tkinter.messagebox.showinfo") as info:
            a._recover_slot()
        ask.assert_not_called()
        self.assertEqual(info.call_args.args[1], "Salvataggio in corso: riprova tra poco.")
        self.assertIn("Salvataggio in corso: riprova tra poco.", self.logs(a))
        self.assertNotIn("Non c'è più nessuno slot", self.logs(a))

    def test_wrong_slot_wait_copy_mentions_copy_failure(self):
        w = PanelWatcher(); w.protected = False
        st = known((SHA_X, "master", D(2026, 8, 4)), (SHA_S, "slave", D(2026, 8, 3)),
                   (SHA_M, "master", D(2026, 8, 4)))
        a = self.make(loaded("master", D(2026, 8, 4)), st,
                      FakeTracker({"master": SHA_M, "slave": SHA_X}), watcher=w)
        a.refresh()
        self.assertEqual(a._advice.kind, advisor.WRONG_SLOT)
        self.assertTrue(a._advice.text.endswith("attendi la copia di sicurezza."))
        self.assertNotIn("Copia non riuscita", a.advice_var.get())
        w.last_error = "disco pieno"
        a.refresh()
        self.assertTrue(a.advice_var.get().endswith("attendi la copia di sicurezza. "
                                                    "Copia non riuscita: vedi il Registro."))

    def test_state_save_retried_until_it_succeeds(self):
        t = FakeTracker()
        a = self.make(loaded("master", D(2026, 8, 4)), tracker=t)
        t.queue = [slots.SlotEvent("master", "ML00000000", SHA_M, "master", D(2026, 8, 4))]
        with mock.patch("dualml.worldstate.save", side_effect=OSError(28, "disco pieno")) as sv:
            a.refresh()
            self.assertEqual(sv.call_count, 1)
            for _ in range(10):
                a.refresh()
            self.assertEqual(sv.call_count, 1)            # not every tick
            n = 0
            while sv.call_count < 2 and n < 60:
                a.refresh(); n += 1
            self.assertEqual(sv.call_count, 2)
            self.assertLessEqual(n + 11, app.STATE_RETRY_TICKS + 1)
        self.assertEqual(self.logs(a).count("Impossibile salvare lo stato dei mondi"), 1)
        self.assertFalse(os.path.exists(self.state_path))
        with mock.patch("dualml.worldstate.save", side_effect=PermissionError(13, "negato")):
            a.flush_on_close()
        self.assertEqual(self.logs(a).count("Impossibile salvare lo stato dei mondi"), 2)
        for _ in range(app.STATE_RETRY_TICKS + 1):        # disk is fine again
            a.refresh()
        self.assertEqual(worldstate.load(self.state_path), a.state)
        with mock.patch("dualml.worldstate.save") as sv:
            a.refresh()
        sv.assert_not_called()                            # nothing left to save

    def test_state_error_dedupe_ignores_message_text(self):
        t = FakeTracker()
        a = self.make(loaded("master", D(2026, 8, 4)), tracker=t)
        t.queue = [slots.SlotEvent("master", "ML00000000", SHA_M, "master", D(2026, 8, 4))]
        with mock.patch("dualml.worldstate.save", side_effect=OSError(28, "tmp .dualml-aaa.tmp")):
            a.refresh()
        with mock.patch("dualml.worldstate.save", side_effect=OSError(28, "tmp .dualml-bbb.tmp")):
            a.flush_on_close()
        self.assertEqual(self.logs(a).count("Impossibile salvare lo stato dei mondi"), 1)

    def test_flush_on_close_writes_pending_state(self):
        t = FakeTracker()
        a = self.make(loaded("master", D(2026, 8, 4)), tracker=t)
        t.queue = [slots.SlotEvent("master", "ML00000000", SHA_M, "master", D(2026, 8, 4))]
        with mock.patch("dualml.worldstate.save", side_effect=OSError(28, "x")):
            a.refresh()
        self.assertFalse(os.path.exists(self.state_path))
        a.flush_on_close()
        self.assertEqual(worldstate.load(self.state_path), a.state)

    def test_missing_slot_file_replaces_learn_advice(self):
        t = FakeTracker({"master": SHA_M, "slave": None})
        a = self.make(monitor.Status(monitor.NO_GAME), known((SHA_M, "master", D(2026, 8, 4))), t)
        t.gone = ("slave",)
        a.refresh()
        self.assertEqual(a._advice.kind, advisor.LEARN)
        want = ("Il file dello slot 2 non c'è: crea o salva nel gioco la Master League di "
                "Frosinone nello slot 2.")
        self.assertEqual(a.advice_var.get(), want)
        self.assertNotIn("salvalo subito", a.advice_var.get())

    def test_unreadable_slot_file_replaces_learn_advice(self):
        t = FakeTracker({"master": SHA_M, "slave": None})
        a = self.make(loaded("master", D(2026, 8, 4)), known((SHA_M, "master", D(2026, 8, 4))), t)
        t.bad = ("slave",)
        a.refresh()
        self.assertEqual(a._advice.kind, advisor.LEARN)
        self.assertEqual(a.advice_var.get(), "Il file dello slot 2 non è leggibile.")

    def test_readable_unknown_slot_keeps_learn_advice(self):
        t = FakeTracker({"master": SHA_M, "slave": SHA_X})
        a = self.make(monitor.Status(monitor.NO_GAME), known((SHA_M, "master", D(2026, 8, 4))), t)
        self.assertIn("caricalo e salvalo subito", a.advice_var.get())

    def test_unattributed_restore_of_older_own_file_moves_it_last(self):
        t = FakeTracker()
        st = known((SHA_S, "slave", D(2026, 8, 2)), (SHA_X, "slave", D(2026, 8, 5)),
                   (SHA_M, "master", D(2026, 8, 4)))
        st = worldstate.set_last_good(st, "slave", SHA_X)
        a = self.make(loaded("master", D(2026, 8, 4)), st, tracker=t)
        t.queue = [slots.SlotEvent("slave", "ML00000001", SHA_S, None, None)]
        a.refresh()
        self.assertEqual(a.state.known[-1][0], SHA_S)
        self.assertEqual(worldstate.last_good_of(a.state, "slave"), SHA_S)
        self.assertEqual(worldstate.load(self.state_path).known[-1][0], SHA_S)

    def test_startup_moves_last_good_to_end_of_known(self):
        st = known((SHA_S, "slave", D(2026, 8, 2)), (SHA_X, "slave", D(2026, 8, 5)))
        st = worldstate.set_last_good(st, "slave", SHA_X)
        a = self.make(monitor.Status(monitor.NO_GAME), st,
                      FakeTracker({"master": None, "slave": SHA_S}))
        self.assertEqual(a.state.known[-1][0], SHA_S)
        self.assertEqual(worldstate.last_good_of(a.state, "slave"), SHA_S)
