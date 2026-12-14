import dataclasses, datetime, json, os, shutil, tempfile, time, tkinter, unittest
from tkinter import font as tkfont, ttk
from unittest import mock
from tests import screenguard     # before dualml.app: no test shows a window (R75 (3))
from dualml import (advisor, app, appsync, autoswitch, backups, blockmap as bm, config, fileio,
                    menustate, monitor, pair, slots, syncchain, synctext, worldstate)
from dualml.sync import deals as deals_mod, gate, giro, proven
from tests import test_fileio as fio

class StubMonitor:
    fresh = None   # read_menu: None gives the menu of `status`; an exception is raised
    def __init__(self, status):
        self.status, self.fresh_reads = status, 0
    def poll(self): return self.status
    def read_menu(self):
        self.fresh_reads += 1
        if isinstance(self.fresh, BaseException):
            raise self.fresh
        return self.fresh if self.fresh is not None else self.status.menu
    def game_running(self): return self.status.state != monitor.NO_GAME
    region = None  # read_region: (base, region) or None (no region found)
    def read_region(self): return self.region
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
        # R76: one name for one thing, the list's «Copie di sicurezza»
        self.assertIn("conservati nella copia di sicurezza n. 13 (prima del ripristino)", text)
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
SHA_T = "d" * 64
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
    def __init__(self, exc=None): self.saved, self.regions, self.exc = [], [], exc
    def save(self, role, block, date, sha):
        if self.exc: raise self.exc
        self.saved.append((role, date, sha))
    def save_region(self, role, region, date, sha):
        self.regions.append((role, region, date, sha))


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
             watcher=None, mon=None, with_tracker=True, cfg=None, **extra):
        kw = {}
        if with_tracker:
            kw = dict(tracker=tracker or FakeTracker(), state=state or worldstate.State(),
                      state_path=self.state_path, snaps=snaps or FakeSnaps(),
                      notify=notify or (lambda kind: None))
        kw.update(extra)
        try:
            a = app.App(mon or PanelMonitor(status), watcher or PanelWatcher(),
                        store or PanelStore(), cfg or both_cfg(), "unused.json", poll_ms=10**9, **kw)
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

    def test_save_event_takes_both_photographs(self):
        snaps = FakeSnaps()
        a, t, p = self.snap_app(snaps, D(2026, 8, 4))
        a.mon.region = (0x7FF4E5240000, b"classifiche")
        t.queue = [slots.SlotEvent("master", "ML00000000", SHA_M, "master", D(2026, 8, 4))]
        with p: a.refresh()
        self.assertEqual(snaps.saved, [("master", D(2026, 8, 4), SHA_M)])
        self.assertEqual(snaps.regions, [("master", b"classifiche", D(2026, 8, 4), SHA_M)])
        self.assertNotIn(synctext.REGION_MISSING, self.logs(a))

    def test_missing_region_keeps_the_block_photograph(self):
        snaps = FakeSnaps()
        a, t, p = self.snap_app(snaps, D(2026, 8, 4))
        t.queue = [slots.SlotEvent("master", "ML00000000", SHA_M, "master", D(2026, 8, 4))]
        with p: a.refresh()
        self.assertEqual(snaps.saved, [("master", D(2026, 8, 4), SHA_M)])
        self.assertEqual(snaps.regions, [])
        self.assertEqual(self.logs(a).count(synctext.REGION_MISSING), 1)
        self.assertNotIn("Copia del mondo non riuscita", self.logs(a))

    def test_no_photograph_over_a_pair_made_for_other_settings(self):
        # F-6 (R82 (1)): the hold changes nothing, the pair's photographs included
        snaps = FakeSnaps()
        a, t, p = self.snap_app(snaps, D(2026, 8, 4))
        a.sync = FakeSync()
        a.sync.foreign = "fatta per altri slot"
        t.queue = [slots.SlotEvent("master", "ML00000000", SHA_M, "master", D(2026, 8, 4))]
        with p: a.refresh()
        self.assertEqual((snaps.saved, snaps.regions), ([], []))
        self.assertIn("Salvataggio rilevato", self.logs(a))
        a.sync.foreign = ""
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

    # -- I-1: what a check costs the window's own thread ----------------------------------
    def timed_app(self, snaps):
        """`snap_app` with a real controller (its pair not born: `view` reads nothing)
        whose clock gives 0.5 s more at every call."""
        mon = PanelMonitor(loaded("master", D(2026, 8, 4)))
        mon.block = b"blocco"
        sync = appsync.SyncController(
            both_cfg(), pair_path=os.path.join(self.tmp.name, "coppia.json"),
            written=pair.WrittenStore(os.path.join(self.tmp.name, "w")), snaps=snaps,
            predumps=object(), backups=object(), mon=mon, game=object())
        t = FakeTracker()
        a = self.make(None, tracker=t, snaps=snaps, mon=mon, sync=sync)
        ticks = iter(i * 0.5 for i in range(1, 1000))
        sync.clock = lambda: next(ticks)
        for kept in sync.timings.values():
            kept.clear()
        return a, sync, t

    def test_refresh_records_the_poll_and_the_whole_check(self):
        a, sync, _t = self.timed_app(FakeSnaps())
        a.refresh()
        # clock: refresh 0.5, poll 1.0 -> 1.5, refresh ends 2.0
        self.assertEqual((sync.timings["poll"], sync.timings["refresh"], sync.timings["photo"]),
                         ([0.5], [1.5], []))
        a.refresh()
        self.assertEqual((sync.timings["poll"], sync.timings["refresh"]), ([0.5, 0.5], [1.5, 1.5]))

    def test_save_event_records_its_photograph(self):
        snaps = FakeSnaps()
        a, sync, t = self.timed_app(snaps)
        a.mon.region = (0x7FF4E5240000, b"classifiche")
        t.queue = [slots.SlotEvent("master", "ML00000000", SHA_M, "master", D(2026, 8, 4))]
        with mock.patch("dualml.blockmap.current_date", return_value=D(2026, 8, 4)):
            a.refresh()
        self.assertEqual(snaps.regions, [("master", b"classifiche", D(2026, 8, 4), SHA_M)])
        # clock: refresh 0.5, poll 1.0 -> 1.5, photograph 2.0 -> 2.5, refresh ends 3.0
        self.assertEqual((sync.timings["poll"], sync.timings["photo"], sync.timings["refresh"]),
                         ([0.5], [0.5], [2.5]))

    def test_a_failed_poll_is_timed_too(self):
        a, sync, _t = self.timed_app(FakeSnaps())
        a.mon.poll = mock.Mock(side_effect=OSError("lettura"))
        a.refresh()
        self.assertEqual((sync.timings["poll"], sync.timings["refresh"]), ([0.5], [1.5]))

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

    def test_recover_tells_the_pair_it_was_one_slot(self):
        # R16: the one-slot restore never lets the pair guess the base
        sync = FakeSync()
        a = self.wrong_slot_app(store=PanelStore(7), sync=sync)
        self.recover(a)
        self.assertIn(("restored", 7, True), sync.calls)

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


class FakeSender:
    """Stands in for keys.KeySender: records calls, sends nothing."""
    def __init__(self, front=True, focus=True, ok=True):
        self.front, self.focus, self.ok = front, focus, ok
        self.focused, self.pressed = 0, []
    def game_in_front(self): return self.front
    def focus_game(self):
        self.focused += 1
        return self.focus
    def press(self, name):
        self.pressed.append(name)
        return self.ok


class FakeSwitcher:
    """Scripted engine: each tick pops (phase, keys, message)."""
    def __init__(self, ticks):
        self.phase, self.ticks, self.calls, self.stopped = autoswitch.IDLE, list(ticks), [], []
    def running(self): return self.phase not in (autoswitch.IDLE, autoswitch.DONE, autoswitch.FAILED)
    def can_start(self, status, advice): return not self.running()
    trust = require = None
    def start(self, now, status, advice, trust_ready=True, force_save=False,
              require_ready=False):
        self.trust, self.require = trust_ready, require_ready
        self.phase = autoswitch.FOCUS
    def stop(self, reason="Fermato."):
        self.stopped.append(reason)
        if self.running():
            self.phase = autoswitch.FAILED
    def tick(self, now, status, advice, in_front, key_ok=True, saved=False):
        self.calls.append((now, status, advice, in_front, key_ok))
        self.phase, keys, msg = self.ticks.pop(0)
        return autoswitch.Tick(keys, msg)


QUIET = 45.0   # app.QUIET_TIME, pinned in test_quiet_time_texts_and_constant
AUTO_WAIT = "Attendo che il gioco sia fermo…"


class AutoSwitchTest(unittest.TestCase):
    setUp = SwitchPanelTest.setUp
    make_panel = SwitchPanelTest.make
    logs = SwitchPanelTest.logs

    def auto_app(self, status=None, state=None, tracker=None, switcher=None, sender=None,
                 quiet=True, **kw):
        """Window with the SAVE advice for the loaded master, fake clock and
        fake `after`: auto ticks run only through step(). Save folder: a temp
        folder holding the two registered slot files and the file of slot 3.
        With `quiet` the fake clock is moved past the quiet time (the clock
        reads 100.0 when the test starts) and the window refreshed again."""
        self.now = 100.0 - QUIET if quiet else 100.0
        self.jobs, self.sounds = [], []
        self.sender = sender or FakeSender()
        self.save_dir = os.path.join(self.tmp.name, "save")
        os.makedirs(self.save_dir, exist_ok=True)
        for name in ("ML00000000", "ML00000001", "ML00000002", "SYSTEM00000000"):
            self.write_save(name, b"x" * 10)
        cfg = dataclasses.replace(both_cfg(), save_dir=self.save_dir)
        if status is None:
            status = loaded("master", D(2026, 8, 5))
            state = state or known((SHA_M, "master", D(2026, 8, 4)))
            tracker = tracker or FakeTracker({"master": SHA_M, "slave": None})
        a = self.make_panel(status, state, tracker, notify=self.sounds.append, cfg=cfg,
                            switcher=switcher or autoswitch.Switcher(cfg),
                            sender=self.sender, clock=lambda: self.now, **kw)
        a.after = self.fake_after
        a.after_cancel = self.fake_cancel
        a.refresh()
        if quiet:
            self.now += QUIET
            a.refresh()
        return a

    def write_save(self, name, data, mtime_s=None):
        path = os.path.join(self.save_dir, name)
        with open(path, "wb") as f:
            f.write(data)
        if mtime_s is not None:
            os.utime(path, ns=(mtime_s * 10**9, mtime_s * 10**9))
        return path

    def fake_after(self, ms, fn):
        job = "job%d" % (len(self.jobs) + 1000)
        self.jobs.append((ms, fn, job))
        return job

    def fake_cancel(self, job):
        self.jobs = [j for j in self.jobs if j[2] != job]

    def step(self, a, dt=0.1):
        self.assertEqual(len(self.jobs), 1, "exactly one auto tick pending")
        ms, fn, _ = self.jobs.pop()
        self.assertEqual(ms, 100)
        self.now += dt
        fn()

    def st(self, btn):
        return str(btn.cget("state"))

    def play_app(self, quiet=True):
        return self.auto_app(loaded("master", D(2026, 8, 3)),
                             known((SHA_M, "master", D(2026, 8, 3)), (SHA_S, "slave", D(2026, 8, 5))),
                             FakeTracker({"master": SHA_M, "slave": SHA_S}), quiet=quiet)

    def load_app(self, **kw):
        """Master saved at its date, slave behind: the LOAD advice for slot 2."""
        return self.auto_app(loaded("master", D(2026, 8, 5)),
                             known((SHA_M, "master", D(2026, 8, 5)), (SHA_S, "slave", D(2026, 8, 3))),
                             FakeTracker({"master": SHA_M, "slave": SHA_S}), **kw)

    def lines(self, a):
        """Log lines without the time."""
        return [line.split("  ", 1)[1] for line in a.log_list.get(0, "end")]

    def test_button_enabled_on_save_with_registered_world(self):
        a = self.auto_app()
        self.assertEqual(a._advice.kind, advisor.SAVE)
        self.assertEqual(self.st(a.auto_btn), "normal")
        self.assertEqual(self.st(a.stop_btn), "disabled")

    def test_button_disabled_on_play_and_game_closed(self):
        a = self.play_app()
        self.assertEqual(a._advice.kind, advisor.PLAY)
        self.assertEqual(self.st(a.auto_btn), "disabled")
        a = self.auto_app(monitor.Status(monitor.NO_GAME), known((SHA_M, "master", D(2026, 8, 4))),
                          FakeTracker({"master": SHA_M, "slave": None}))
        self.assertEqual(self.st(a.auto_btn), "disabled")
        a._start_auto()
        self.assertEqual(self.sender.focused, 0)
        self.assertFalse(a.switcher.running())

    def test_button_disabled_and_start_refused_during_restore(self):
        seen = []
        test = self
        class Store(PanelStore):
            def restore(self, number, game_running, only=None):
                a.refresh()
                seen.append(test.st(a.auto_btn))
                a._start_auto()
                seen.append(a.switcher.running())
        a = self.auto_app(store=Store(7))
        self.assertEqual(self.st(a.auto_btn), "normal")
        with mock.patch("tkinter.messagebox.showinfo"):
            a._run_restore(7)
        self.assertEqual(seen, ["disabled", False])
        self.assertEqual(self.sender.focused, 0)
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.st(a.auto_btn), "normal")

    def test_double_click_starts_one_run(self):
        a = self.auto_app()
        a._start_auto()
        a._start_auto()
        self.assertTrue(a.switcher.running())
        self.assertEqual(self.sender.focused, 1)
        self.assertEqual(len(self.jobs), 1)
        self.assertEqual(self.st(a.auto_btn), "disabled")
        self.assertEqual(self.st(a.stop_btn), "normal")

    def test_tick_with_key_presses_it_once(self):
        a = self.auto_app()
        a._start_auto()
        self.assertEqual(self.sender.pressed, [])
        self.step(a, 2.5)                         # FOCUS_WAIT over: first save key
        self.assertEqual(self.sender.pressed, ["right"])
        self.step(a, 0.1)                         # KEY_PAUSE not over: nothing
        self.assertEqual(self.sender.pressed, ["right"])
        self.step(a, 0.8)
        self.assertEqual(self.sender.pressed, ["right", "right"])

    def test_press_failure_stops_on_next_tick(self):
        a = self.auto_app(sender=FakeSender(ok=False))
        a._start_auto()
        self.step(a, 2.5)
        self.assertEqual(self.sender.pressed, ["right"])
        self.step(a, 0.9)
        self.assertEqual(a.switcher.phase, autoswitch.FAILED)
        self.assertEqual(self.sender.pressed, ["right"])
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.logs(a).count(autoswitch.MSG_FOREGROUND), 1)
        self.assertEqual(self.sounds[-1], autoswitch.FAILED)

    def test_foreground_lost_mid_sequence_sends_nothing_more(self):
        a = self.auto_app()
        a._start_auto()
        self.step(a, 2.5)
        self.sender.front = False                 # the user clicked another window
        self.step(a, 0.9)
        self.assertEqual(self.sender.pressed, ["right"])
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.jobs, [])
        self.assertIn(autoswitch.MSG_FOREGROUND, self.logs(a))

    def test_stop_button(self):
        a = self.auto_app()
        a._start_auto()
        self.step(a, 2.5)
        a._stop_auto()
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.logs(a).count(app.AUTO_STOPPED), 1)
        self.assertEqual(self.st(a.stop_btn), "disabled")
        a.refresh()
        self.assertEqual(self.sender.pressed, ["right"])
        self.assertEqual(self.logs(a).count(app.AUTO_STOPPED), 1)

    def test_other_buttons_disabled_while_running(self):
        a = self.auto_app()
        self.assertEqual(self.st(a.restore_btn), "normal")
        self.assertEqual(self.st(a.slave_btn), "normal")
        a._start_auto()
        a.refresh()
        for btn in (a.restore_btn, a.master_btn, a.slave_btn, a.recover_btn, a.auto_btn):
            self.assertEqual(self.st(btn), "disabled")
        self.assertEqual(self.st(a.stop_btn), "normal")
        a._stop_auto()
        self.assertEqual(self.st(a.restore_btn), "normal")
        self.assertEqual(self.st(a.recover_btn), "normal")
        self.assertEqual(self.st(a.slave_btn), "normal")
        self.assertEqual(self.st(a.master_btn), "disabled")   # master already loaded

    def test_close_while_running_stops(self):
        a = self.auto_app()
        a._start_auto()
        sounds = list(self.sounds)
        with mock.patch.object(a.switcher, "stop", wraps=a.switcher.stop) as stop:
            a.flush_on_close()
        stop.assert_called_once()
        self.assertEqual(self.logs(a).count(app.AUTO_CLOSED), 1)
        self.assertEqual(self.sounds, sounds)       # no sound on close
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.sender.pressed, [])

    def test_exception_in_tick_stops_without_keys(self):
        a = self.auto_app()
        a._start_auto()
        with mock.patch.object(a.switcher, "tick", side_effect=RuntimeError("guasto")):
            self.step(a, 2.5)
        self.assertFalse(a.switcher.running())
        self.assertIn("guasto", self.logs(a))
        self.assertEqual(self.sender.pressed, [])
        self.assertEqual(self.jobs, [])

    def test_exception_in_press_stops(self):
        a = self.auto_app()
        a._start_auto()
        self.sender.press = mock.Mock(side_effect=OSError("SendInput"))
        self.step(a, 2.5)
        self.assertFalse(a.switcher.running())
        self.assertIn("SendInput", self.logs(a))
        self.assertEqual(self.jobs, [])

    def test_no_buttons_without_switcher(self):
        a = self.make_panel(loaded("master", D(2026, 8, 5)))
        self.assertFalse(hasattr(a, "auto_btn"))
        self.assertFalse(hasattr(a, "stop_btn"))
        a.refresh()

    def test_focus_refused_logs_hint_and_waits(self):
        a = self.auto_app(sender=FakeSender(focus=False, front=False))
        a._start_auto()
        self.assertIn("Porta il gioco in primo piano: il passaggio parte da solo.", self.logs(a))
        self.assertEqual(a.switcher.phase, autoswitch.FOCUS)
        self.step(a, 1.0)
        self.assertTrue(a.switcher.running())
        self.assertEqual(self.sender.pressed, [])

    def test_hint_text_shown(self):
        a = self.auto_app()
        want = app.auto_hint(menustate.FOUND)
        if all(menustate.FOUND.values()):
            self.assertEqual(want, "Non toccare tastiera e controller finché non finisce.")
        def texts(w):
            out = []
            for c in w.winfo_children():
                try:
                    out.append(str(c.cget("text")))
                except tkinter.TclError:
                    pass
                out += texts(c)
            return out
        self.assertIn(want, texts(a))
        self.assertIn("Esegui passaggio", texts(a))
        self.assertIn("Ferma", texts(a))

    def test_done_message_logged_and_action_sound(self):
        sw = FakeSwitcher([(autoswitch.FOCUS, (), ""), (autoswitch.DONE, (), autoswitch.MSG_DONE)])
        a = self.auto_app(switcher=sw)
        a._start_auto()
        self.step(a)
        self.assertEqual(self.logs(a).count(autoswitch.MSG_DONE), 1)
        self.assertEqual(self.sounds[-1], autoswitch.DONE)
        self.assertEqual(self.jobs, [])
        self.assertEqual(sw.ticks, [])

    def test_key_result_passed_to_next_tick_with_same_poll(self):
        sw = FakeSwitcher([(autoswitch.SAVING, ("right",), ""), (autoswitch.SAVING, (), ""),
                           (autoswitch.SAVING, (), "")])
        a = self.auto_app(switcher=sw, sender=FakeSender(ok=False))
        a._start_auto()
        self.step(a)
        self.step(a)
        self.assertEqual([c[4] for c in sw.calls], [True, False, True])
        self.assertEqual([round(c[0], 6) for c in sw.calls], [100.0, 100.1, 100.2])
        self.assertIs(sw.calls[-1][1], a._status)
        self.assertIs(sw.calls[-1][2], a._advice)
        self.assertEqual(self.sender.pressed, ["right"])

    def test_registration_replaces_switcher(self):
        a = self.auto_app()
        old = a.switcher
        a._start_auto()
        with mock.patch("tkinter.messagebox.askyesno", return_value=True), \
                mock.patch("dualml.config.save"):
            a._register_world("slave")
        self.assertFalse(old.running())
        self.assertIsNot(a.switcher, old)
        self.assertIsInstance(a.switcher, autoswitch.Switcher)
        self.assertIs(a.switcher._cfg, a.cfg)
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.sender.pressed, [])

    def test_read_error_during_run_stops(self):
        a = self.auto_app()
        a._start_auto()
        a.mon.poll = mock.Mock(side_effect=RuntimeError("lettura"))
        a.refresh()                                 # the periodic refresh
        self.step(a, 2.5)
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.sender.pressed, [])
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.logs(a).count(app.AUTO_READ_ERROR), 1)

    def test_no_advice_without_slot_change_stops(self):
        a = self.auto_app()
        a._start_auto()
        a.tracker.check = mock.Mock(side_effect=RuntimeError("guasto"))
        a.refresh()                                 # the periodic refresh: no advice
        self.assertIsNone(a._advice)
        self.step(a, 2.5)
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.sender.pressed, [])
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.logs(a).count(app.AUTO_NO_ADVICE), 1)

    def test_stop_button_text_is_exact(self):
        self.assertEqual(app.AUTO_STOPPED,
                         "Passaggio automatico fermato: premuto «Ferma». Controlla il gioco e continua a mano.")

    def test_window_stop_texts_end_like_the_engine(self):
        tail = " Controlla il gioco e continua a mano."
        self.assertTrue(autoswitch.MSG_SAVE_TIMEOUT.endswith(tail))
        for text in (app.AUTO_STOPPED, app.AUTO_READ_ERROR, app.AUTO_NO_ADVICE, app.AUTO_ERROR % "x"):
            self.assertTrue(text.endswith(tail), text)

    def test_button_refresh_failure_stops_the_run(self):
        a = self.auto_app()
        a._start_auto()
        a._update_auto_buttons = mock.Mock(side_effect=RuntimeError("bottoni"))
        self.step(a, 0.1)
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.logs(a).count(app.AUTO_ERROR % "bottoni"), 1)
        self.assertEqual(self.sender.pressed, [])

    def test_can_start_error_logged_once(self):
        sw = FakeSwitcher([])
        sw.can_start = mock.Mock(side_effect=RuntimeError("motore"))
        a = self.auto_app(switcher=sw)
        a.refresh(); a.refresh()
        self.assertEqual(self.st(a.auto_btn), "disabled")
        self.assertEqual(self.logs(a).count("Errore nel passaggio automatico: motore"), 1)

    def test_copy_now_disabled_while_running(self):
        a = self.auto_app()
        self.assertEqual(self.st(a.copy_btn), "normal")
        a._start_auto()
        a.refresh()
        self.assertEqual(self.st(a.copy_btn), "disabled")
        a._stop_auto()
        self.assertEqual(self.st(a.copy_btn), "normal")

    def test_auto_ticks_do_not_touch_files_or_poll(self):
        a = self.auto_app()
        a.tracker.check = mock.Mock(wraps=a.tracker.check)
        a.watcher.check = mock.Mock(wraps=a.watcher.check)
        a.watcher.is_current_protected = mock.Mock(wraps=a.watcher.is_current_protected)
        a.mon.poll = mock.Mock(wraps=a.mon.poll)
        a._start_auto()
        for _ in range(9):                          # 9 auto ticks within one refresh interval
            self.step(a, 0.1)
        self.assertTrue(a.switcher.running())
        self.assertEqual(a.tracker.check.call_count, 0)
        self.assertEqual(a.watcher.check.call_count, 0)
        self.assertEqual(a.watcher.is_current_protected.call_count, 0)
        self.assertEqual(a.mon.poll.call_count, 0)
        a.refresh()                                 # the periodic refresh: once each
        self.assertEqual(a.tracker.check.call_count, 1)
        self.assertEqual(a.watcher.check.call_count, 1)
        self.assertEqual(a.mon.poll.call_count, 1)

    def test_failed_press_survives_a_skipped_tick(self):
        a = self.auto_app(sender=FakeSender(ok=False))
        a._start_auto()
        self.step(a, 2.5)
        self.assertEqual(self.sender.pressed, ["right"])
        a.tracker.busy = ("master",)                # periodic refresh: a slot is changing
        a.refresh()
        with mock.patch.object(a.switcher, "tick", wraps=a.switcher.tick) as tick:
            self.step(a, 0.1)                       # skipped: no advice
            tick.assert_not_called()
        self.assertTrue(a.switcher.running())
        a.tracker.busy = ()
        a.refresh()
        self.step(a, 0.1)                           # next real tick
        self.assertEqual(a.switcher.phase, autoswitch.FAILED)
        self.assertEqual(self.logs(a).count(autoswitch.MSG_FOREGROUND), 1)
        self.assertEqual(self.sender.pressed, ["right"])
        self.assertEqual(self.jobs, [])

    def test_saving_in_progress_waits(self):
        a = self.auto_app()
        a._start_auto()
        a.tracker.busy = ("master",)               # no advice while a slot changes
        a.refresh()                                 # the periodic refresh
        self.step(a, 2.5)
        self.assertTrue(a.switcher.running())
        self.assertEqual(self.sender.pressed, [])
        a.tracker.busy = ()
        a.refresh()
        self.step(a, 0.1)
        self.assertEqual(self.sender.pressed, ["right"])

    # -- B1: quiet time ----------------------------------------------------
    def test_quiet_time_texts_and_constant(self):
        self.assertEqual(app.QUIET_TIME, QUIET)
        self.assertEqual(QUIET, 45.0)
        self.assertEqual(app.AUTO_WAIT, AUTO_WAIT)

    def assert_waits_then_ready(self, a, since):
        """Button disabled with the waiting text until QUIET seconds after
        `since`; then on with the unreadable-menu warning (the menu of
        `loaded` is unknown)."""
        self.now = since + QUIET - 0.1
        a.refresh()
        self.assertEqual(self.st(a.auto_btn), "disabled")
        self.assertEqual(a.auto_wait_var.get(), AUTO_WAIT)
        self.now = since + QUIET
        a.refresh()
        self.assertEqual(self.st(a.auto_btn), "normal")
        self.assertEqual(a.auto_wait_var.get(), UNREADABLE)

    def test_button_waits_after_window_creation(self):
        a = self.auto_app(quiet=False)
        self.assertEqual(a._advice.kind, advisor.SAVE)
        self.assertEqual(self.st(a.auto_btn), "disabled")
        self.assertEqual(a.auto_wait_var.get(), AUTO_WAIT)
        self.assert_waits_then_ready(a, 100.0)

    def test_button_waits_after_a_date_change(self):
        a = self.auto_app()
        self.assertEqual(self.st(a.auto_btn), "normal")
        self.assertEqual(a.auto_wait_var.get(), UNREADABLE)
        self.now += 3.0
        a.mon.status = loaded("master", D(2026, 8, 6))   # an "avanti": still the SAVE advice
        a.refresh()
        self.assertEqual(a._advice.kind, advisor.SAVE)
        self.assertEqual(self.st(a.auto_btn), "disabled")
        self.assertEqual(a.auto_wait_var.get(), AUTO_WAIT)
        self.assert_waits_then_ready(a, 103.0)

    def test_each_change_restarts_the_wait(self):
        a = self.auto_app()
        self.now += 1.0
        a.mon.status = loaded("master", D(2026, 8, 6))
        a.refresh()
        self.now += 10.0
        a.tracker.busy = ("master",)                 # no advice while a slot changes
        a.refresh()
        self.now += 1.0
        a.tracker.busy = ()
        a.refresh()                                  # advice back: another change
        self.assertEqual(self.st(a.auto_btn), "disabled")
        self.assert_waits_then_ready(a, 112.0)

    def test_start_inside_quiet_time_starts_nothing(self):
        a = self.auto_app(quiet=False)
        self.now += QUIET - 0.1
        a._start_auto()
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.sender.focused, 0)
        self.assertEqual(self.sender.pressed, [])
        self.assertEqual(self.jobs, [])
        self.assertNotIn(app.AUTO_STARTED, self.lines(a))
        self.assertIn(app.AUTO_REFUSED, self.lines(a))

    def test_quiet_time_after_done(self):
        sw = FakeSwitcher([(autoswitch.FOCUS, (), ""), (autoswitch.DONE, (), autoswitch.MSG_DONE)])
        a = self.auto_app(switcher=sw)
        a._start_auto()
        self.step(a, 2.0)
        self.assertEqual(sw.phase, autoswitch.DONE)
        self.assertEqual(self.st(a.auto_btn), "disabled")
        self.assert_waits_then_ready(a, 102.0)

    def test_quiet_time_after_failed(self):
        a = self.auto_app()
        a._start_auto()
        self.step(a, 2.5)
        self.sender.front = False
        self.step(a, 0.9)
        self.assertEqual(a.switcher.phase, autoswitch.FAILED)
        self.sender.front = True
        self.assert_waits_then_ready(a, 103.4)

    def test_quiet_time_after_stop_button(self):
        a = self.auto_app()
        a._start_auto()
        self.step(a, 2.5)
        a._stop_auto()
        self.assertEqual(self.st(a.auto_btn), "disabled")
        self.assertEqual(a.auto_wait_var.get(), AUTO_WAIT)
        self.assert_waits_then_ready(a, 102.5)

    def test_quiet_time_after_exception(self):
        a = self.auto_app()
        a._start_auto()
        with mock.patch.object(a.switcher, "tick", side_effect=RuntimeError("guasto")):
            self.step(a, 2.5)
        self.assertFalse(a.switcher.running())
        self.assert_waits_then_ready(a, 102.5)

    def test_quiet_time_after_registration(self):
        a = self.auto_app()
        a._start_auto()
        self.now += 4.0
        with mock.patch("tkinter.messagebox.askyesno", return_value=True), \
                mock.patch("dualml.config.save"):
            a._register_world("slave")
        self.assertFalse(a.switcher.running())
        self.assert_waits_then_ready(a, 104.0)

    def test_wait_text_only_when_quiet_time_is_the_reason(self):
        a = self.play_app(quiet=False)                # PLAY: disabled for another reason
        self.assertEqual(self.st(a.auto_btn), "disabled")
        self.assertEqual(a.auto_wait_var.get(), "")
        a = self.auto_app()
        a._start_auto()
        a.refresh()
        self.assertEqual(a.auto_wait_var.get(), "")   # running
        a._stop_auto()
        self.now += QUIET
        a.refresh()
        self.assertEqual(self.st(a.auto_btn), "normal")
        seen = []
        class Store(PanelStore):
            def restore(self, number, game_running, only=None):
                seen.append(a.auto_wait_var.get())
        a.store = Store(7)
        a.mon.status = loaded("master", D(2026, 8, 6))
        a.refresh()                                   # quiet time running again
        self.assertEqual(a.auto_wait_var.get(), AUTO_WAIT)
        with mock.patch("tkinter.messagebox.showinfo"):
            a._run_restore(7)
        self.assertEqual(seen, [""])                  # restoring: disabled for another reason

    # -- B2: stray saves ---------------------------------------------------
    def stray_text(self, n):
        return ("Passaggio automatico fermato: il gioco ha scritto nello slot %d, che non "
                "appartiene alla coppia. Controlla il gioco e continua a mano." % n)

    def stray_note(self, n):
        return ("ATTENZIONE: durante il passaggio il gioco ha scritto nello slot %d, che non "
                "appartiene alla coppia." % n)

    def running_app(self):
        a = self.auto_app()
        a._start_auto()
        self.step(a, 2.5)
        self.assertEqual(self.sender.pressed, ["right"])
        return a

    def assert_halted_by_stray(self, a, n):
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.sender.pressed, ["right"])
        self.assertEqual(self.lines(a).count(self.stray_text(n)), 1)
        self.assertNotIn(self.stray_note(n), self.lines(a))
        self.assertEqual(self.sounds[-1], autoswitch.FAILED)
        a.refresh()
        self.assertEqual(self.lines(a).count(self.stray_text(n)), 1)

    def test_new_foreign_file_during_run_halts(self):
        a = self.running_app()
        self.write_save("ML00000004", b"y" * 20)       # slot 5
        a.refresh()
        self.assert_halted_by_stray(a, 5)

    def test_changed_foreign_file_during_run_halts(self):
        a = self.running_app()
        self.write_save("ML00000002", b"z" * 10, mtime_s=2_000_000_000)   # slot 3, same size
        a.refresh()
        self.assert_halted_by_stray(a, 3)

    def test_several_foreign_files_name_the_lowest_slot(self):
        a = self.running_app()
        self.write_save("ML00000009", b"y")
        self.write_save("ML00000005", b"y")
        a.refresh()
        self.assert_halted_by_stray(a, 6)

    def test_foreign_file_in_hex_slot_halts(self):
        a = self.running_app()
        self.write_save("ML0000000A", b"y")            # slot 11
        a.refresh()
        self.assert_halted_by_stray(a, 11)

    def test_foreign_file_in_last_hex_letter_slot_halts(self):
        a = self.running_app()
        self.write_save("ML0000000F", b"y")            # slot 16
        self.write_save("ML00000010", b"y")            # slot 17
        a.refresh()
        self.assert_halted_by_stray(a, 16)

    def test_slot_file_pattern_follows_the_game_names(self):
        for name in ("ML00000000", "ML00000009", "ML0000000A", "ML0000000F", "ML00000010",
                     "ML00000013"):
            self.assertTrue(app._SLOT_FILE.fullmatch(name))
        for name in ("ML0000000a", "ML0000000G", "ML0000004", "ML00000001.tmp"):
            self.assertIsNone(app._SLOT_FILE.fullmatch(name))

    def test_registered_slots_and_other_files_raise_no_alarm(self):
        a = self.running_app()
        self.write_save("ML00000000", b"m" * 30)
        self.write_save("ML00000001", b"s" * 30)
        self.write_save("ML00000001.tmp", b"t")
        self.write_save("GRAPHICS000000", b"g")
        self.write_save("SYSTEM00000000", b"q" * 3)
        self.write_save("ML0000004", b"short name")
        a.refresh()
        self.assertTrue(a.switcher.running())
        a._stop_auto()
        self.assertFalse(any("non appartiene alla coppia" in l for l in self.lines(a)))

    def test_listing_error_raises_no_alarm(self):
        a = self.running_app()
        with mock.patch("os.scandir", side_effect=PermissionError("negato")):
            a.refresh()
        self.assertTrue(a.switcher.running())
        shutil.rmtree(self.save_dir)                   # folder gone
        a.refresh()
        self.assertTrue(a.switcher.running())
        self.step(a, 0.9)
        self.assertEqual(self.sender.pressed, ["right", "right"])
        a._stop_auto()
        self.assertFalse(any("non appartiene alla coppia" in l for l in self.lines(a)))

    def test_listing_error_at_start_does_not_stop_the_run(self):
        a = self.auto_app()
        with mock.patch("os.scandir", side_effect=PermissionError("negato")):
            a._start_auto()
        self.assertTrue(a.switcher.running())
        self.write_save("ML00000004", b"y")
        a.refresh()                                    # first good listing: the reference
        self.assertTrue(a.switcher.running())
        self.write_save("ML00000006", b"y")
        a.refresh()
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.lines(a).count(self.stray_text(7)), 1)

    def test_stray_seen_when_the_run_ends_is_logged_once(self):
        a = self.running_app()
        self.write_save("ML00000004", b"y")
        self.sender.front = False                      # the run ends on a tick, before a refresh
        self.step(a, 0.9)
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.lines(a).count(self.stray_note(5)), 1)
        self.assertNotIn(self.stray_text(5), self.lines(a))
        a.refresh()
        self.assertEqual(self.lines(a).count(self.stray_note(5)), 1)

    def test_stray_seen_on_stop_button_is_logged(self):
        a = self.running_app()
        self.write_save("ML00000004", b"y")
        a._stop_auto()
        self.assertEqual(self.lines(a).count(app.AUTO_STOPPED), 1)
        self.assertEqual(self.lines(a).count(self.stray_note(5)), 1)

    def test_auto_ticks_do_not_list_the_save_folder(self):
        a = self.running_app()
        with mock.patch("os.scandir", wraps=os.scandir) as scandir, \
                mock.patch("os.stat", wraps=os.stat) as stat, \
                mock.patch("os.listdir", wraps=os.listdir) as listdir:
            for _ in range(9):
                self.step(a, 0.1)
            self.assertTrue(a.switcher.running())
            self.assertEqual((scandir.call_count, stat.call_count, listdir.call_count), (0, 0, 0))
            a.refresh()                                # the periodic refresh: one listing
            self.assertEqual(scandir.call_count, 1)

    def test_no_listing_without_a_run(self):
        a = self.auto_app()
        with mock.patch("os.scandir", wraps=os.scandir) as scandir:
            a.refresh()
            a.refresh()
        self.assertEqual(scandir.call_count, 0)

    def test_foreign_files_are_not_read(self):
        a = self.running_app()
        self.write_save("ML00000004", b"y")
        with mock.patch("builtins.open", side_effect=AssertionError("read")) as op:
            a.refresh()
        op.assert_not_called()
        self.assertFalse(a.switcher.running())

    # -- B3: start line --------------------------------------------------
    def test_start_line_for_a_save_start(self):
        a = self.auto_app()
        a._start_auto()
        self.assertEqual(self.lines(a).count("Passaggio automatico avviato."), 1)
        self.assertNotIn(app.AUTO_STARTED_LOAD, self.lines(a))

    def test_start_line_for_a_load_start(self):
        a = self.load_app()
        self.assertEqual(a._advice.kind, advisor.LOAD)
        a._start_auto()
        self.assertTrue(a.switcher.running())
        self.assertEqual(app.AUTO_STARTED_LOAD,
                         "Passaggio automatico avviato: esco senza salvare e carico l'altro mondo.")
        self.assertEqual(self.lines(a).count(app.AUTO_STARTED_LOAD), 1)
        self.assertNotIn("Passaggio automatico avviato.", self.lines(a))

    # -- B4: skipped tick samples the foreground ----------------------------
    def test_skipped_tick_without_foreground_halts(self):
        a = self.running_app()
        a.tracker.busy = ("master",)
        a.refresh()                                    # a slot is changing: ticks are skipped
        self.sender.front = False
        with mock.patch.object(a.switcher, "tick", wraps=a.switcher.tick) as tick:
            self.step(a, 0.9)
            tick.assert_not_called()
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.lines(a).count(autoswitch.MSG_FOREGROUND), 1)
        self.assertEqual(self.sender.pressed, ["right"])
        self.assertEqual(self.jobs, [])

    def test_skipped_tick_with_foreground_keeps_waiting(self):
        a = self.running_app()
        a.tracker.busy = ("master",)
        a.refresh()
        self.step(a, 0.9)
        self.assertTrue(a.switcher.running())

    # -- B5: actions refused during a run ----------------------------------
    def test_copy_restore_recover_do_nothing_during_a_run(self):
        a = self.running_app()
        before = self.lines(a)
        a.store.create = mock.Mock(return_value=None)
        a.versions_list.insert("end", "riga")
        a.versions_list.selection_set(0)
        a._versions = [FakeVersion()]
        with mock.patch("tkinter.messagebox.askyesno", return_value=True) as ask, \
                mock.patch("tkinter.messagebox.showinfo") as info, \
                mock.patch.object(a, "refresh") as refresh:
            a._copy_now()
            a._restore()
            a._recover_slot()
        a.store.create.assert_not_called()
        ask.assert_not_called()
        info.assert_not_called()
        refresh.assert_not_called()
        self.assertEqual(a.store.restored, [])
        self.assertEqual(self.lines(a), before)
        self.assertTrue(a.switcher.running())


READY = dict(ready=True, on_advance=True, clear=True)
MENU_WAIT = "Attendo il menu della Master League…"
UNRECOGNISED = ("Menu non riconosciuto: premi solo dal menu della Master League, con il cursore "
                "su «Avanzamento» e senza sottomenu aperti.")
UNREADABLE = ("Menu non leggibile: premi solo dal menu della Master League, con il cursore "
              "su «Avanzamento» e senza sottomenu aperti.")
CLEAR = "Chiudi il sottomenu."
QUIET_READY = 3.0   # app.QUIET_READY, pinned in test_constants_and_texts


class MenuGateTest(unittest.TestCase):
    """2c: «Esegui passaggio» and its waiting line follow the menu signal."""
    setUp = SwitchPanelTest.setUp
    make_panel = SwitchPanelTest.make
    logs = SwitchPanelTest.logs
    auto_app = AutoSwitchTest.auto_app
    write_save = AutoSwitchTest.write_save
    fake_after = AutoSwitchTest.fake_after
    fake_cancel = AutoSwitchTest.fake_cancel
    step = AutoSwitchTest.step
    st = AutoSwitchTest.st
    lines = AutoSwitchTest.lines

    def status(self, date=D(2026, 8, 5), role="master", **menu):
        return dataclasses.replace(loaded(role, date), menu=menustate.MenuState(**menu))

    def menu_app(self, quiet=False, switcher=None, app_kw=None, **menu):
        """SAVE advice for the loaded master with the given menu signal; the
        clock reads 100.0 at the last refresh. `app_kw` goes to auto_app."""
        return self.auto_app(self.status(**menu), known((SHA_M, "master", D(2026, 8, 4))),
                             FakeTracker({"master": SHA_M, "slave": None}), quiet=quiet,
                             switcher=switcher, **(app_kw or {}))

    def set_menu(self, a, at, date=D(2026, 8, 5), role="master", **menu):
        """One periodic refresh at time `at` reading the given menu signal
        (the loaded world: `role` at `date`)."""
        self.now = at
        a.mon.status = self.status(date, role, **menu)
        a.refresh()

    def assert_off(self, a, line):
        self.assertEqual(self.st(a.auto_btn), "disabled")
        self.assertEqual(a.auto_wait_var.get(), line)

    def assert_on(self, a, line=""):
        self.assertEqual(self.st(a.auto_btn), "normal")
        self.assertEqual(a.auto_wait_var.get(), line)

    def test_constants_and_texts(self):
        self.assertEqual(app.QUIET_TIME, 45.0)
        self.assertEqual(app.QUIET_READY, QUIET_READY)
        self.assertEqual(QUIET_READY, 3.0)
        self.assertEqual(app.AUTO_UNRECOGNISED, UNRECOGNISED)
        self.assertEqual(app.AUTO_UNREADABLE, UNREADABLE)
        self.assertEqual(app.AUTO_CLEAR, CLEAR)

    def test_the_waiting_lines_in_order(self):
        cases = (   # menu signal, quiet time over, line; the button is off in each
            (dict(ready=False), False, MENU_WAIT),           # clear None
            # the reader gives clear=False only with ready=False: the submenu line
            (dict(ready=False, on_advance=None, clear=False), False, CLEAR),
            (dict(ready=False, on_advance=None, clear=False), True, CLEAR),
            (dict(ready=False, on_advance=False, clear=False), True, CLEAR),
            (dict(ready=True, on_advance=False, clear=True), True,
             "Porta il cursore su «Avanzamento»."),
            (dict(clear=False), True, CLEAR),
            (dict(on_advance=False, clear=False), True, "Porta il cursore su «Avanzamento»."),
            (READY, False, AUTO_WAIT),
            ({}, False, AUTO_WAIT),
        )
        for menu, quiet, line in cases:
            with self.subTest(menu=menu, quiet=quiet):
                a = self.menu_app(quiet=quiet, **menu)
                self.assert_off(a, line)
                if quiet:
                    self.now += 600.0                 # however long it lasts
                    a.refresh()
                    self.assert_off(a, line)

    def test_lines_only_when_everything_else_is_true(self):
        a = self.auto_app(loaded("master", D(2026, 8, 3)),
                          known((SHA_M, "master", D(2026, 8, 3)), (SHA_S, "slave", D(2026, 8, 5))),
                          FakeTracker({"master": SHA_M, "slave": SHA_S}))
        self.assertEqual(a._advice.kind, advisor.PLAY)
        for menu in (dict(ready=False), dict(ready=True, on_advance=False, clear=True),
                     dict(clear=False), READY):
            with self.subTest(menu=menu):
                a.mon.status = dataclasses.replace(loaded("master", D(2026, 8, 3)),
                                                   menu=menustate.MenuState(**menu))
                a.refresh()
                self.assert_off(a, "")

    def test_ready_enables_after_quiet_ready_and_not_before(self):
        a = self.menu_app(**READY)                  # first reading at 100.0
        self.assert_off(a, AUTO_WAIT)
        for t in (101.0, 102.0, 102.9):
            self.set_menu(a, t, **READY)
            self.assert_off(a, AUTO_WAIT)
        a._start_auto()                             # refused inside the 3 s
        self.assertFalse(a.switcher.running())
        self.assertIn(app.AUTO_REFUSED, self.lines(a))
        self.set_menu(a, 103.0, **READY)
        self.assert_on(a)

    def test_one_reading_not_ready_restarts_the_3_seconds(self):
        a = self.menu_app(**READY)
        self.set_menu(a, 101.0, **READY)
        self.set_menu(a, 102.0, ready=False)
        self.assert_off(a, MENU_WAIT)
        self.set_menu(a, 103.0, **READY)
        self.assert_off(a, AUTO_WAIT)
        self.set_menu(a, 105.9, **READY)
        self.assert_off(a, AUTO_WAIT)
        self.set_menu(a, 106.0, **READY)
        self.assert_on(a)

    def test_unknown_reading_or_read_error_restarts_the_3_seconds(self):
        a = self.menu_app(**READY)
        self.set_menu(a, 101.0)                     # ready None for one reading
        self.set_menu(a, 102.0, **READY)
        self.set_menu(a, 104.9, **READY)
        self.assert_off(a, AUTO_WAIT)
        self.set_menu(a, 105.0, **READY)
        self.assert_on(a)
        self.now = 106.0
        with mock.patch.object(a.mon, "poll", side_effect=RuntimeError("lettura")):
            a.refresh()
        self.set_menu(a, 107.0, **READY)
        self.assert_off(a, AUTO_WAIT)
        self.set_menu(a, 110.0, **READY)
        self.assert_on(a)

    def test_ready_none_needs_the_quiet_time(self):
        a = self.menu_app()
        self.set_menu(a, 100.0 + QUIET - 0.1)
        self.assert_off(a, AUTO_WAIT)
        self.set_menu(a, 100.0 + QUIET)
        self.assert_on(a, UNREADABLE)

    # -- an unknown reading between known ones (Task 10) ---------------------
    def ready_for_a_minute(self, app_kw=None):
        """Ready in every refresh from 100.0 to 160.0, nothing else changed:
        the button is on and the quiet time is long over."""
        a = self.menu_app(app_kw=app_kw, **READY)
        for t in range(101, 161):
            self.set_menu(a, float(t), **READY)
        self.assert_on(a)
        return a

    def test_one_unknown_reading_after_a_long_ready_turns_the_button_off(self):
        a = self.ready_for_a_minute()
        self.set_menu(a, 160.5)                     # the reader lost its selectors
        self.assertTrue(a._quiet())                 # 60 s since the last change
        self.assert_off(a, AUTO_WAIT)
        self.set_menu(a, 161.0, **READY)
        self.assert_off(a, AUTO_WAIT)               # QUIET_READY again from 161.0
        self.set_menu(a, 163.9, **READY)
        self.assert_off(a, AUTO_WAIT)
        self.set_menu(a, 164.0, **READY)
        self.assert_on(a)

    def test_unknown_in_every_reading_enables_after_the_quiet_time(self):
        a = self.menu_app()                         # unknown from 100.0
        for t in range(101, 145):
            self.set_menu(a, float(t))
            self.assert_off(a, AUTO_WAIT)
        self.set_menu(a, 144.9)
        self.assert_off(a, AUTO_WAIT)
        self.set_menu(a, 145.0)
        self.assertTrue(a._quiet())
        self.assert_on(a, UNREADABLE)               # on, with the warning line

    def test_a_known_reading_restarts_the_unknown_wait(self):
        a = self.menu_app()                         # unknown from 100.0
        for t in range(101, 141):
            self.set_menu(a, float(t))
        self.set_menu(a, 140.5, ready=False)
        self.assert_off(a, MENU_WAIT)
        self.set_menu(a, 141.0)                     # unknown again from 141.0
        self.assert_off(a, AUTO_WAIT)
        for t in (145.0, 150.0, 185.9):
            self.set_menu(a, t)
            self.assert_off(a, AUTO_WAIT)
        self.set_menu(a, 186.0)
        self.assert_on(a, UNREADABLE)

    def test_a_read_error_or_no_world_restarts_the_unknown_wait(self):
        a = self.menu_app()                         # unknown from 100.0
        self.now = 140.0
        with mock.patch.object(a.mon, "poll", side_effect=RuntimeError("lettura")):
            a.refresh()
        self.set_menu(a, 141.0)
        self.set_menu(a, 145.0)
        self.assert_off(a, AUTO_WAIT)
        self.set_menu(a, 186.0)
        self.assert_on(a, UNREADABLE)

    def test_click_in_the_unknown_window_starts_nothing_and_saves_no_dump(self):
        events = []
        dumps = FakePreDumps(events)
        mon = DumpMonitor(self.status(**READY))
        mon.block = world_block()
        a = self.ready_for_a_minute(app_kw=dict(mon=mon, predumps=dumps))
        self.set_menu(a, 160.5)
        a._start_auto()
        self.assertFalse(a.switcher.running())
        self.assertEqual(a.switcher.phase, autoswitch.IDLE)
        self.assertEqual(self.sender.focused, 0)
        self.assertEqual(events, [])
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.lines(a)[-1], app.AUTO_REFUSED)

    def test_require_ready_follows_the_path_of_the_start(self):
        sw = FakeSwitcher([])
        a = self.menu_app(switcher=sw, **READY)
        self.set_menu(a, 103.0, **READY)
        a._start_auto()
        self.assertEqual((sw.trust, sw.require), (True, True))
        sw = FakeSwitcher([])
        a = self.menu_app(switcher=sw)
        self.set_menu(a, 100.0 + QUIET)             # the 45-s unknown path
        a._start_auto()
        self.assertEqual((sw.trust, sw.require), (True, False))
        sw = FakeSwitcher([])
        a = self.menu_app(switcher=sw, ready=False)
        self.set_menu(a, 100.0 + QUIET, ready=False)   # the fallback
        a._start_auto()
        self.assertEqual((sw.trust, sw.require), (False, False))

    def test_ready_start_holds_the_keys_on_an_unknown_reading(self):
        a = self.menu_app(**READY)
        self.set_menu(a, 103.0, **READY)
        a._start_auto()
        self.assertTrue(a.switcher.running())
        a.mon.status = self.status()                # unknown meanwhile
        a.refresh()
        for _ in range(50):
            self.step(a, 0.1)
        self.assertEqual(self.sender.pressed, [])
        self.assertTrue(a.switcher.running())

    def test_3_seconds_after_the_end_of_a_run(self):
        sw = FakeSwitcher([(autoswitch.FOCUS, (), ""), (autoswitch.DONE, (), autoswitch.MSG_DONE)])
        a = self.menu_app(switcher=sw, **READY)
        self.set_menu(a, 103.0, **READY)
        self.assert_on(a)
        a._start_auto()
        self.assertIs(sw.trust, True)
        self.step(a, 1.0)                           # the run ends at 104.0
        self.assertEqual(sw.phase, autoswitch.DONE)
        self.assert_off(a, AUTO_WAIT)
        self.set_menu(a, 106.9, **READY)
        self.assert_off(a, AUTO_WAIT)
        self.set_menu(a, 107.0, **READY)
        self.assert_on(a)

    def test_ready_start_trusts_the_signal(self):
        a = self.menu_app(**READY)
        self.set_menu(a, 103.0, **READY)
        with mock.patch.object(a.switcher, "start", wraps=a.switcher.start) as start:
            a._start_auto()
        start.assert_called_once_with(mock.ANY, a._status, a._advice, trust_ready=True,
                                      force_save=False, require_ready=True)
        self.assertNotIn(UNRECOGNISED, self.lines(a))
        self.assertNotIn(UNREADABLE, self.lines(a))

    def test_unreadable_start_logs_the_warning(self):
        a = self.menu_app()                         # unknown from 100.0
        self.set_menu(a, 100.0 + QUIET)
        self.assert_on(a, UNREADABLE)
        with mock.patch.object(a.switcher, "start", wraps=a.switcher.start) as start:
            a._start_auto()
        start.assert_called_once_with(mock.ANY, a._status, a._advice, trust_ready=True,
                                      force_save=False, require_ready=False)
        lines = self.lines(a)
        self.assertEqual(lines.count(UNREADABLE), 1)
        self.assertEqual(lines.count(app.AUTO_STARTED), 1)
        self.assertGreater(lines.index(UNREADABLE), lines.index(app.AUTO_STARTED))
        self.assertNotIn(UNRECOGNISED, lines)

    def test_auto_hint(self):
        tail = "Non toccare tastiera e controller finché non finisce."
        self.assertEqual(app.auto_hint(dict(ready=True, on_advance=True, clear=True)), tail)
        self.assertEqual(app.auto_hint(dict(ready=False, on_advance=False, clear=False)),
                         "Premi «Esegui passaggio» solo dal menu della Master League, con il "
                         "cursore su «Avanzamento» e senza sottomenu aperti. " + tail)
        self.assertEqual(app.auto_hint(dict(ready=True, on_advance=True, clear=False)),
                         "Premi «Esegui passaggio» solo senza sottomenu aperti. " + tail)
        self.assertEqual(app.auto_hint(dict(ready=False, on_advance=True, clear=False)),
                         "Premi «Esegui passaggio» solo dal menu della Master League e senza "
                         "sottomenu aperti. " + tail)

    def test_menu_change_alone_is_not_a_change(self):
        a = self.menu_app(ready=False)
        self.set_menu(a, 120.0)                     # unknown for a while
        self.set_menu(a, 130.0, ready=False, clear=False)
        self.set_menu(a, 140.0, ready=False)
        # the fallback uses the quiet time alone (an unknown reading would also
        # need 45 s of unknown readings, Task 10)
        self.set_menu(a, 100.0 + QUIET, ready=False)
        self.assert_on(a, UNRECOGNISED)             # 45 s from 100.0: the menu changes did not count

    # -- the "menu non riconosciuto" fallback --------------------------------
    def test_unrecognised_menu_enables_after_the_quiet_time(self):
        a = self.menu_app(ready=False)
        self.set_menu(a, 100.0 + QUIET - 0.1, ready=False)
        self.assert_off(a, MENU_WAIT)
        self.set_menu(a, 100.0 + QUIET, ready=False)
        self.assert_on(a, UNRECOGNISED)

    def test_unrecognised_menu_with_a_submenu_stays_off(self):
        a = self.menu_app(ready=False, clear=False)
        self.set_menu(a, 100.0 + QUIET, ready=False, clear=False)
        self.assert_off(a, CLEAR)
        self.set_menu(a, 1000.0, ready=False, clear=False)
        self.assert_off(a, CLEAR)
        a._start_auto()
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.sender.focused, 0)

    def test_unrecognised_menu_wait_restarts_on_a_state_change(self):
        a = self.menu_app(ready=False)
        self.now = 120.0
        a.mon.status = self.status(D(2026, 8, 6), ready=False)   # an "avanti"
        a.refresh()
        self.now = 100.0 + QUIET
        a.refresh()
        self.assert_off(a, MENU_WAIT)
        self.now = 120.0 + QUIET
        a.refresh()
        self.assert_on(a, UNRECOGNISED)

    def test_unrecognised_start_does_not_trust_ready_and_logs_it(self):
        a = self.menu_app(ready=False)
        self.set_menu(a, 100.0 + QUIET, ready=False)
        with mock.patch.object(a.switcher, "start", wraps=a.switcher.start) as start:
            a._start_auto()
        start.assert_called_once_with(mock.ANY, a._status, a._advice, trust_ready=False,
                                      force_save=False, require_ready=False)
        self.assertEqual(self.lines(a).count(UNRECOGNISED), 1)
        self.assertEqual(self.lines(a).count(app.AUTO_STARTED), 1)
        self.assertNotIn(UNREADABLE, self.lines(a))
        self.step(a, 2.5)                           # ready=False does not hold the keys
        self.assertEqual(self.sender.pressed, ["right"])

    def test_unrecognised_start_still_held_by_a_submenu(self):
        a = self.menu_app(ready=False)
        self.set_menu(a, 100.0 + QUIET, ready=False)
        a._start_auto()
        self.assertTrue(a.switcher.running())
        a.mon.status = self.status(ready=False, clear=False)   # a submenu opens meanwhile
        a.refresh()
        for _ in range(50):
            self.step(a, 0.1)
        self.assertEqual(self.sender.pressed, [])
        self.assertTrue(a.switcher.running())

    # -- no fallback once the menu was recognised (review fix) ---------------
    def recognised_then_off(self):
        """Ready from 100.0 to 145.0 (button on), then ready=False, clear None
        from 146.0 with nothing else changed."""
        a = self.menu_app(**READY)
        self.set_menu(a, 100.0 + QUIET, **READY)
        self.assert_on(a)
        self.set_menu(a, 146.0, ready=False)
        return a

    def test_no_fallback_after_the_menu_was_recognised(self):
        a = self.recognised_then_off()
        self.assert_off(a, MENU_WAIT)
        for t in (146.0 + QUIET, 400.0):
            self.set_menu(a, t, ready=False)
            self.assert_off(a, MENU_WAIT)
        a._start_auto()
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.sender.focused, 0)
        self.assertIn(app.AUTO_REFUSED, self.lines(a))
        self.assertNotIn(UNRECOGNISED, self.lines(a))

    # -- recognised once in this game run: never the fallback (Task 12) -------
    def recognised_on_load(self):
        """LOAD advice (master saved at its date, slave behind), the menu
        ready from 100.0 to 145.0: the button is on."""
        a = self.auto_app(self.status(**READY),
                          known((SHA_M, "master", D(2026, 8, 5)), (SHA_S, "slave", D(2026, 8, 3))),
                          FakeTracker({"master": SHA_M, "slave": SHA_S}), quiet=False)
        self.set_menu(a, 100.0 + QUIET, **READY)
        self.assertEqual(a._advice.kind, advisor.LOAD)
        self.assert_on(a)
        return a

    def assert_off_for_a_minute(self, a, start, **world):
        """ready=False, on_advance and clear unknown in every refresh from
        `start` for 60 s (a scene after an "avanti"): the button stays off."""
        for t in range(int(start), int(start) + 61):
            self.set_menu(a, float(t), ready=False, **world)
            self.assert_off(a, MENU_WAIT)
        a._start_auto()
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.sender.focused, 0)
        self.assertEqual(self.lines(a)[-1], app.AUTO_REFUSED)
        self.assertNotIn(UNRECOGNISED, self.lines(a))

    def test_a_date_change_keeps_the_menu_recognised(self):
        a = self.recognised_on_load()
        self.set_menu(a, 146.0, D(2026, 8, 6), ready=False)   # an "avanti"
        self.assertEqual(a._advice.kind, advisor.SAVE)          # the advice changed too
        self.assert_off_for_a_minute(a, 146.0, date=D(2026, 8, 6))

    def test_another_world_loaded_keeps_the_menu_recognised(self):
        for via_main_menu in (False, True):
            with self.subTest(via_main_menu=via_main_menu):
                a = self.recognised_on_load()
                if via_main_menu:
                    self.now = 146.0
                    a.mon.status = monitor.Status(monitor.NO_ML)
                    a.refresh()
                self.set_menu(a, 147.0, D(2026, 8, 6), "slave", ready=False)
                self.assertEqual((a._advice.kind, a._advice.role), (advisor.SAVE, "slave"))
                self.assert_off_for_a_minute(a, 147.0, date=D(2026, 8, 6), role="slave")

    def test_back_to_the_main_menu_keeps_the_menu_recognised(self):
        a = self.recognised_then_off()
        self.now = 200.0
        a.mon.status = monitor.Status(monitor.NO_ML)      # back to the main menu
        a.refresh()
        self.assert_off_for_a_minute(a, 210.0)            # the same world loaded again

    def test_a_read_error_keeps_the_menu_recognised(self):
        a = self.recognised_on_load()
        self.now = 146.0
        with mock.patch.object(a.mon, "poll", side_effect=RuntimeError("lettura")):
            a.refresh()
        self.assertIsNone(a._status)
        self.assert_off_for_a_minute(a, 147.0)

    def test_the_game_closed_allows_the_fallback_again(self):
        a = self.recognised_on_load()
        self.now = 150.0
        a.mon.status = monitor.Status(monitor.NO_GAME)
        a.refresh()
        self.now = 190.0
        a.mon.status = monitor.Status(monitor.NO_ML)      # started again: main menu
        a.refresh()
        self.set_menu(a, 200.0, ready=False)              # loaded again, menu not recognised
        self.set_menu(a, 200.0 + QUIET - 0.1, ready=False)
        self.assert_off(a, MENU_WAIT)
        self.set_menu(a, 200.0 + QUIET, ready=False)
        self.assert_on(a, UNRECOGNISED)

    def test_fallback_when_ready_never_read_since_the_game_was_seen(self):
        a = self.menu_app(ready=False)
        self.set_menu(a, 120.0)                           # unknown readings do not count
        self.set_menu(a, 130.0, ready=False)
        self.set_menu(a, 100.0 + QUIET, ready=False)
        self.assert_on(a, UNRECOGNISED)

    def test_an_advice_change_alone_keeps_the_menu_recognised(self):
        a = self.recognised_then_off()
        self.now = 150.0
        a.tracker.busy = ("master",)                      # no advice while a slot changes
        a.refresh()
        self.assertIsNone(a._advice)
        self.now = 151.0
        a.tracker.busy = ()
        a.refresh()                                       # the advice is back: a change
        self.assertEqual(a._advice.kind, advisor.SAVE)
        for t in (151.0 + QUIET, 400.0):
            self.set_menu(a, t, ready=False)
            self.assert_off(a, MENU_WAIT)

    def test_fallback_with_the_cursor_on_another_tab_stays_off(self):
        a = self.menu_app(ready=False, on_advance=False)
        for t in (100.0 + QUIET, 400.0):
            self.set_menu(a, t, ready=False, on_advance=False)
            self.assert_off(a, MENU_WAIT)
        a._start_auto()
        self.assertFalse(a.switcher.running())

    # -- a fresh menu reading at the click (Task 12) --------------------------
    def gate_open(self, path, **menu):
        """The button on through `path` ("ready", "unknown" or "fallback")
        with the given polled menu; dumps recorded in self.events, a
        scripted switcher in self.sw."""
        self.events, self.sw = [], FakeSwitcher([(autoswitch.FOCUS, (), "")])
        mon = DumpMonitor(self.status(**menu))
        mon.block = world_block()
        a = self.menu_app(switcher=self.sw, app_kw=dict(mon=mon, predumps=FakePreDumps(self.events)),
                          **menu)
        self.set_menu(a, 103.0 if path == "ready" else 100.0 + QUIET, **menu)
        self.assert_on(a, {"ready": "", "unknown": UNREADABLE, "fallback": UNRECOGNISED}[path])
        return a

    def click(self, a, fresh):
        """A click with `fresh` as the fresh reading (an exception: the
        reader raises); the stored status stays the polled one."""
        a.mon.fresh = fresh
        polled, reads = a._status, a.mon.fresh_reads
        a._start_auto()
        self.assertEqual(a.mon.fresh_reads, reads + 1)
        self.assertIs(a._status, polled)

    def assert_refused_at_click(self, a):
        self.assertEqual(self.lines(a)[-1], app.AUTO_REFUSED)
        self.assertEqual(self.events, [])                 # no dump
        self.assertFalse(self.sw.running())
        self.assertIsNone(self.sw.trust)                  # never started
        self.assertEqual(self.sender.focused, 0)
        self.assertEqual(self.jobs, [])
        # F-3 (R90 (a); before: "normal", the poll still allowing it): the refusal line stands and
        # the button stays off until the view's key changes
        self.assertEqual(a.refusal_var.get(), app.AUTO_REFUSED)
        self.assertEqual(self.st(a.auto_btn), "disabled")

    def assert_started(self, a, trust, require):
        self.assertEqual(self.events, ["dump"])
        self.assertTrue(self.sw.running())
        self.assertEqual((self.sw.trust, self.sw.require), (trust, require))
        self.assertNotIn(app.AUTO_REFUSED, self.lines(a))

    def test_fresh_reading_with_a_submenu_refuses(self):
        a = self.gate_open("ready", **READY)
        self.click(a, menustate.MenuState(True, True, False))
        self.assert_refused_at_click(a)

    def test_fresh_reading_not_ready_after_a_ready_poll_refuses(self):
        for fresh in (menustate.MenuState(None, True, True), menustate.UNKNOWN,
                      RuntimeError("lettura")):
            with self.subTest(fresh=fresh):
                a = self.gate_open("ready", **READY)
                self.click(a, fresh)
                self.assert_refused_at_click(a)

    def test_fresh_reading_equal_to_the_poll_starts(self):
        a = self.gate_open("ready", **READY)
        self.click(a, menustate.MenuState(**READY))
        self.assert_started(a, True, True)

    def test_fresh_reading_on_the_unknown_path(self):
        a = self.gate_open("unknown")
        self.click(a, menustate.UNKNOWN)
        self.assert_started(a, True, False)
        a = self.gate_open("unknown")
        self.click(a, RuntimeError("lettura"))            # all unknown: same rules
        self.assert_started(a, True, False)
        a = self.gate_open("unknown")
        self.click(a, menustate.MenuState(None, False, None))
        self.assert_refused_at_click(a)
        a = self.gate_open("unknown")
        self.click(a, menustate.MenuState(ready=False))   # not ready at the click
        self.assert_refused_at_click(a)

    def test_fresh_reading_on_the_fallback(self):
        a = self.gate_open("fallback", ready=False)
        self.click(a, menustate.MenuState(ready=False))
        self.assert_started(a, False, False)
        a = self.gate_open("fallback", ready=False)
        self.click(a, menustate.MenuState(ready=False, clear=False))
        self.assert_refused_at_click(a)
        a = self.gate_open("fallback", ready=False)
        self.click(a, menustate.MenuState(ready=False, on_advance=False))
        self.assert_refused_at_click(a)


def world_block(token=ROMA.token, date=D(2026, 8, 5)):
    """A block of the real size holding only the club token and the date."""
    import struct
    buf = bytearray(bm.SIZE)
    struct.pack_into("<HBB", buf, bm._DATE_OFF, date.year, date.month, date.day)
    struct.pack_into("<I", buf, bm._USER_CLUB_OFF, token)
    return bytes(buf)


class DumpMonitor(PanelMonitor):
    exc = None
    def read_loaded_block(self):
        if self.exc:
            raise self.exc
        return self.block


class FakePreDumps:
    """Stands in for predump.PreDumpStore: records the calls, writes nothing."""
    def __init__(self, events, exc=None, number=3):
        self.events, self.exc, self.number, self.calls = events, exc, number, []
    def save(self, role, club_token, club_name, block, date):
        self.events.append("dump")
        if self.exc:
            raise self.exc
        self.calls.append((role, club_token, club_name, len(block), date))
        return mock.Mock(number=self.number)


class PreDumpStartTest(unittest.TestCase):
    setUp = SwitchPanelTest.setUp
    make_panel = SwitchPanelTest.make
    logs = SwitchPanelTest.logs
    auto_app = AutoSwitchTest.auto_app
    write_save = AutoSwitchTest.write_save
    fake_after = AutoSwitchTest.fake_after
    fake_cancel = AutoSwitchTest.fake_cancel
    step = AutoSwitchTest.step
    st = AutoSwitchTest.st
    lines = AutoSwitchTest.lines

    DUMP_FAILED = "Passaggio automatico non avviato: dump non riuscito (%s)."

    def dump_app(self, block="world", exc=None, store_exc=None, with_dumps=True):
        self.events = []
        mon = DumpMonitor(loaded("master", D(2026, 8, 5)))
        mon.block = world_block() if block == "world" else block
        mon.exc = exc
        self.dumps = FakePreDumps(self.events, store_exc) if with_dumps else None
        a = self.auto_app(mon=mon, predumps=self.dumps,
                          sender=self.recording_sender())
        self.mon = mon
        return a

    def recording_sender(self):
        test = self
        class Sender(FakeSender):
            def focus_game(self):
                test.events.append("focus")
                return super().focus_game()
            def press(self, name):
                test.events.append("key")
                return super().press(name)
        return Sender()

    def assert_refused(self, a, reason):
        self.assertEqual(self.lines(a)[-1], self.DUMP_FAILED % reason)
        self.assertEqual(a.switcher.phase, autoswitch.IDLE)
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.sender.focused, 0)
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.st(a.auto_btn), "normal")
        # the "Salvo il dump…" line is gone: back to the line of the menu gate
        # (the menu of `loaded` is unknown)
        self.assertEqual(a.auto_wait_var.get(), UNREADABLE)
        self.assertNotIn("Passaggio automatico avviato.", self.lines(a))

    def test_dump_is_saved_before_focus_and_before_every_key(self):
        a = self.dump_app()
        a._start_auto()
        self.assertEqual(self.events, ["dump", "focus"])
        self.step(a, 2.5)
        self.assertEqual(self.events[:3], ["dump", "focus", "key"])
        self.assertEqual(self.events.count("dump"), 1)

    def test_dump_receives_role_club_name_block_and_date(self):
        a = self.dump_app()
        a._start_auto()
        self.assertEqual(self.dumps.calls,
                         [("master", ROMA.token, "AS Roma", bm.SIZE, D(2026, 8, 5))])

    def test_success_logs_dump_line_then_the_start(self):
        a = self.dump_app()
        a._start_auto()
        lines = self.lines(a)
        i = lines.index("Dump n. 3 salvato: AS Roma al 05/08/2026.")
        self.assertEqual(lines[i + 1], "Passaggio automatico avviato.")
        self.assertTrue(a.switcher.running())
        self.assertEqual(a.auto_wait_var.get(), "")

    def test_wait_line_shown_while_saving(self):
        a = self.dump_app()
        seen = []
        real = self.dumps.save
        def save(*args):
            seen.append(a.auto_wait_var.get())
            return real(*args)
        self.dumps.save = save
        a._start_auto()
        self.assertEqual(seen, ["Salvo il dump…"])
        self.assertNotEqual(a.auto_wait_var.get(), "Salvo il dump…")

    def test_unreadable_block_refuses(self):
        a = self.dump_app(block=None)
        a._start_auto()
        self.assert_refused(a, "blocco non leggibile")
        self.assertEqual(self.events, [])

    def test_exception_reading_the_block_refuses_with_its_text(self):
        a = self.dump_app(exc=OSError("lettura fallita"))
        a._start_auto()
        self.assert_refused(a, "lettura fallita")
        self.assertEqual(self.events, [])

    def test_changed_club_refuses(self):
        a = self.dump_app(block=world_block(token=0x00200001))
        a._start_auto()
        self.assert_refused(a, "il mondo in gioco è cambiato")
        self.assertEqual(self.events, [])

    def test_changed_date_refuses(self):
        a = self.dump_app(block=world_block(date=D(2026, 8, 6)))
        a._start_auto()
        self.assert_refused(a, "il mondo in gioco è cambiato")
        self.assertEqual(self.events, [])

    def test_failed_save_refuses_with_the_error_text(self):
        a = self.dump_app(store_exc=OSError("disco pieno"))
        a._start_auto()
        self.assert_refused(a, "disco pieno")
        self.assertEqual(self.events, ["dump"])

    def test_value_error_from_save_refuses_too(self):
        a = self.dump_app(store_exc=ValueError("block must be 25690112 bytes"))
        a._start_auto()
        self.assert_refused(a, "block must be 25690112 bytes")

    def test_refusal_then_new_click_tries_again(self):
        a = self.dump_app(store_exc=OSError("disco pieno"))
        a._start_auto()
        self.dumps.exc = None
        a._start_auto()
        self.assertTrue(a.switcher.running())
        self.assertEqual(self.events, ["dump", "dump", "focus"])

    def test_no_dump_when_the_start_is_refused_before(self):
        a = self.dump_app()
        a.switcher.start(0.0, a._status, a._advice)   # a run is on: a click does nothing
        a._start_auto()
        self.assertEqual(self.events, [])

    def test_without_predumps_everything_is_as_before(self):
        a = self.dump_app(with_dumps=False)
        a._start_auto()
        self.assertEqual(self.events, ["focus"])
        self.assertTrue(a.switcher.running())
        self.assertFalse([l for l in self.lines(a) if "ump" in l])

    def test_real_store_writes_a_dump_before_the_start(self):
        from dualml import predump
        self.events = []
        mon = DumpMonitor(loaded("master", D(2026, 8, 5)))
        mon.block = world_block()
        store = predump.PreDumpStore(os.path.join(self.tmp.name, "predump"))
        a = self.auto_app(mon=mon, predumps=store, sender=self.recording_sender())
        a._start_auto()
        self.assertTrue(a.switcher.running())
        self.assertIn("Dump n. 1 salvato: AS Roma al 05/08/2026.", self.lines(a))
        data, info = store.load(1)
        self.assertEqual(data, mon.block)
        self.assertEqual((info.role, info.club_token, info.date),
                         ("master", ROMA.token, D(2026, 8, 5)))


class AlwaysSaveTest(unittest.TestCase):
    """2c Task 6: the «Salva sempre prima di uscire» option."""
    setUp = SwitchPanelTest.setUp
    make_panel = SwitchPanelTest.make
    logs = SwitchPanelTest.logs
    auto_app = AutoSwitchTest.auto_app
    load_app = AutoSwitchTest.load_app
    write_save = AutoSwitchTest.write_save
    fake_after = AutoSwitchTest.fake_after
    fake_cancel = AutoSwitchTest.fake_cancel
    step = AutoSwitchTest.step
    st = AutoSwitchTest.st
    lines = AutoSwitchTest.lines

    LABEL = "Salva sempre prima di uscire"
    STARTED_LOAD_SAVE = "Passaggio automatico avviato: salvo, poi carico l'altro mondo."
    SAVE_FAILED = "Impossibile salvare le impostazioni: %s"
    MASTER_SAVED = slots.SlotEvent("master", "ML00000000", SHA_M, "master", D(2026, 8, 5))

    def cfg_file(self, a):
        a.cfg_path = os.path.join(self.tmp.name, "dualml.json")
        return a.cfg_path

    def turn_on(self, a):
        self.cfg_file(a)
        a.always_chk.invoke()
        self.assertIs(a.cfg.always_save, True)

    def forced_app(self):
        """LOAD advice for slot 2, option on."""
        a = self.load_app()
        self.turn_on(a)
        self.assertEqual(a._advice.kind, advisor.LOAD)
        return a

    def until_phase(self, a, phase, limit=600):
        for _ in range(limit):
            if a.switcher.phase == phase:
                return
            self.step(a, 0.1)
        self.fail("never reached %s (at %s)" % (phase, a.switcher.phase))

    def saved_wait(self):
        a = self.forced_app()
        a._start_auto()
        self.until_phase(a, autoswitch.WAIT_SAVED)
        self.assertEqual(self.sender.pressed, autoswitch.save_keys(1))
        return a

    def event(self, a, *events):
        a.tracker.queue = list(events)
        a.refresh()

    # -- rule 4: the checkbox --------------------------------------------
    def test_checkbox_only_with_the_automatic_switch(self):
        a = self.make_panel(monitor.Status(monitor.NO_GAME))          # tracker, no switcher
        self.assertFalse(hasattr(a, "always_chk"))
        self.assertFalse(hasattr(a, "always_var"))
        a = self.make_panel(monitor.Status(monitor.NO_GAME), with_tracker=False,
                            switcher=autoswitch.Switcher(both_cfg()), sender=FakeSender())
        self.assertFalse(hasattr(a, "always_chk"))
        a = self.auto_app()
        self.assertEqual(a.always_chk.cget("text"), self.LABEL)
        self.assertIs(a.always_var.get(), False)
        self.assertEqual(self.st(a.always_chk), "normal")

    def test_checkbox_starts_from_the_config(self):
        cfg = dataclasses.replace(both_cfg(), always_save=True)
        a = self.make_panel(monitor.Status(monitor.NO_GAME), cfg=cfg,
                            switcher=autoswitch.Switcher(cfg), sender=FakeSender())
        self.assertIs(a.always_var.get(), True)

    def test_checkbox_is_below_the_buttons_in_the_switch_panel(self):
        a = self.auto_app()
        self.assertEqual(a.always_chk.master, a.auto_btn.master.master)
        packed = a.always_chk.master.pack_slaves()
        self.assertLess(packed.index(a.auto_btn.master), packed.index(a.always_chk))

    def test_click_saves_the_config_at_once(self):
        a = self.auto_app()
        path = self.cfg_file(a)
        switcher, mon, before = a.switcher, a.mon, self.lines(a)
        a.mon.set_config = mock.Mock()
        a.always_chk.invoke()
        self.assertIs(a.always_var.get(), True)
        self.assertIs(a.cfg.always_save, True)
        self.assertIs(config.load(path, self.tmp.name).always_save, True)
        self.assertEqual(config.load(path, self.tmp.name).master, a.cfg.master)
        self.assertIs(a.switcher, switcher)
        self.assertIs(a.mon, mon)
        a.mon.set_config.assert_not_called()
        self.assertEqual(self.lines(a), before)
        a.always_chk.invoke()
        self.assertIs(a.cfg.always_save, False)
        self.assertIs(config.load(path, self.tmp.name).always_save, False)

    def test_failed_save_logs_and_puts_the_checkbox_back(self):
        for exc in (OSError("disco pieno"), RuntimeError("imprevisto")):
            with self.subTest(exc=exc):
                a = self.auto_app()
                path = self.cfg_file(a)
                old = a.cfg
                with mock.patch.object(config, "save", side_effect=exc):
                    a.always_chk.invoke()
                self.assertIs(a.always_var.get(), False)
                self.assertIs(a.cfg, old)
                self.assertFalse(os.path.exists(path))
                self.assertEqual(self.lines(a)[-1], self.SAVE_FAILED % exc)

    def test_failed_save_when_turning_off_keeps_it_on(self):
        a = self.auto_app()
        self.turn_on(a)
        with mock.patch.object(config, "save", side_effect=OSError("sola lettura")):
            a.always_chk.invoke()
        self.assertIs(a.always_var.get(), True)
        self.assertIs(a.cfg.always_save, True)
        self.assertEqual(self.lines(a)[-1], self.SAVE_FAILED % "sola lettura")

    def test_checkbox_disabled_during_a_run(self):
        a = self.auto_app()
        path = self.cfg_file(a)
        a._start_auto()
        self.assertEqual(self.st(a.always_chk), "disabled")
        a.always_chk.invoke()                            # disabled: no command
        self.assertIs(a.always_var.get(), False)
        self.assertFalse(os.path.exists(path))
        a.refresh()
        self.assertEqual(self.st(a.always_chk), "disabled")
        a._stop_auto()
        self.assertEqual(self.st(a.always_chk), "normal")

    def test_register_keeps_the_option(self):
        a = self.auto_app()
        path = self.cfg_file(a)
        self.turn_on(a)
        with mock.patch("tkinter.messagebox.askyesno", return_value=True):
            a._register_world("slave")
        self.assertEqual(a.cfg.slave.club_token, ROMA.token)
        self.assertIs(a.cfg.always_save, True)
        self.assertIs(config.load(path, self.tmp.name).always_save, True)
        self.assertIs(a.always_var.get(), True)

    # -- rule 5 and the click: the start ------------------------------------
    def test_start_passes_the_option_read_at_click_time(self):
        a = self.load_app()
        self.cfg_file(a)
        with mock.patch.object(a.switcher, "start", wraps=a.switcher.start) as start:
            a.always_chk.invoke()
            a._start_auto()
        start.assert_called_once_with(mock.ANY, a._status, a._advice, trust_ready=True,
                                      force_save=True, require_ready=False)

    def test_start_line_for_a_load_start_with_the_option(self):
        a = self.forced_app()
        a._start_auto()
        self.assertTrue(a.switcher.running())
        self.assertEqual(app.AUTO_STARTED_LOAD_SAVE, self.STARTED_LOAD_SAVE)
        self.assertEqual(self.lines(a).count(self.STARTED_LOAD_SAVE), 1)
        self.assertNotIn(app.AUTO_STARTED_LOAD, self.lines(a))
        self.assertNotIn(app.AUTO_STARTED, self.lines(a))

    def test_start_line_for_a_save_start_with_the_option(self):
        a = self.auto_app()
        self.turn_on(a)
        a._start_auto()
        self.assertEqual(self.lines(a).count(app.AUTO_STARTED), 1)
        self.assertNotIn(self.STARTED_LOAD_SAVE, self.lines(a))
        self.step(a, 2.5)
        self.assertEqual(self.sender.pressed, ["right"])

    def test_start_line_for_a_load_start_without_the_option(self):
        a = self.load_app()
        a._start_auto()
        self.assertEqual(self.lines(a).count(app.AUTO_STARTED_LOAD), 1)
        self.assertNotIn(self.STARTED_LOAD_SAVE, self.lines(a))
        self.step(a, 2.5)
        self.assertEqual(self.sender.pressed, ["esc"])

    # -- rule 3: the slot event proves the save -----------------------------
    def test_load_start_with_the_option_saves_then_exits_after_the_slot_event(self):
        a = self.saved_wait()
        self.step(a, 8.0)                                # past POST_SAVE_WAIT, advice LOAD
        self.assertNotIn("esc", self.sender.pressed)
        self.assertEqual(a.switcher.phase, autoswitch.WAIT_SAVED)
        self.event(a, self.MASTER_SAVED)
        self.assertIn("Salvataggio rilevato: AS Roma al 05/08/2026 nello slot 1.", self.lines(a))
        self.assertEqual(a._advice.kind, advisor.LOAD)
        with mock.patch.object(a.switcher, "tick", wraps=a.switcher.tick) as tick:
            self.step(a, 0.1)
        self.assertIs(tick.call_args.kwargs["saved"], True)
        self.assertEqual(self.sender.pressed[-1], "esc")
        self.assertEqual(a.switcher.phase, autoswitch.EXITING)

    def test_saved_stays_true_until_the_run_ends(self):
        a = self.saved_wait()
        self.event(a, self.MASTER_SAVED)
        self.event(a)                                    # later refreshes: no event
        self.event(a)
        self.step(a, 8.0)
        self.assertEqual(self.sender.pressed[-1], "esc")

    def test_without_the_slot_event_the_run_stops_without_exiting(self):
        a = self.saved_wait()
        for _ in range(400):
            if not a.switcher.running():
                break
            self.step(a, 0.1)
        self.assertEqual(a.switcher.phase, autoswitch.FAILED)
        self.assertEqual(self.lines(a).count(autoswitch.MSG_SAVE_TIMEOUT), 1)
        self.assertEqual(autoswitch.MSG_SAVE_TIMEOUT,
                         "Passaggio automatico fermato: il salvataggio non è arrivato."
                         " Controlla il gioco e continua a mano.")
        self.assertNotIn("esc", self.sender.pressed)

    def test_other_slot_events_are_not_the_save(self):
        cases = {
            "other world": slots.SlotEvent("slave", "ML00000001", SHA_X, "slave", D(2026, 8, 5)),
            "other date": slots.SlotEvent("master", "ML00000000", SHA_X, "master", D(2026, 8, 4)),
            "no date": slots.SlotEvent("master", "ML00000000", SHA_X, "master", None),
            "not attributed": slots.SlotEvent("master", "ML00000000", SHA_X, None, None),
            "loaded elsewhere": slots.SlotEvent("master", "ML00000000", SHA_X, "slave",
                                                D(2026, 8, 5)),
        }
        for name, ev in cases.items():
            with self.subTest(name):
                a = self.saved_wait()
                self.event(a, ev)
                self.assertIs(a._run_saved, False)
                for _ in range(80):
                    if not a.switcher.running():
                        break
                    self.step(a, 0.1)
                self.assertNotIn("esc", self.sender.pressed)

    def test_event_before_the_last_save_key_does_not_count(self):
        a = self.forced_app()
        a._start_auto()
        self.assertEqual(a.switcher.phase, autoswitch.FOCUS)
        self.event(a, self.MASTER_SAVED)                 # FOCUS
        self.assertIs(a._run_saved, False)
        self.step(a, 2.5)
        self.step(a, 0.9)
        self.assertEqual(a.switcher.phase, autoswitch.SAVING)
        self.event(a, self.MASTER_SAVED)                 # SAVING
        self.assertIs(a._run_saved, False)
        with mock.patch.object(a.switcher, "tick", wraps=a.switcher.tick) as tick:
            self.until_phase(a, autoswitch.WAIT_SAVED)
            self.step(a, 8.0)
        self.assertTrue(all(c.kwargs["saved"] is False for c in tick.call_args_list))
        self.assertNotIn("esc", self.sender.pressed)
        self.event(a, self.MASTER_SAVED)                 # WAIT_SAVED: this one counts
        self.assertIs(a._run_saved, True)
        with mock.patch.object(a.switcher, "tick", wraps=a.switcher.tick) as tick:
            self.step(a, 0.1)
        self.assertIs(tick.call_args.kwargs["saved"], True)
        self.assertEqual(self.sender.pressed[-1], "esc")

    def test_event_before_the_run_does_not_count(self):
        a = self.forced_app()
        self.event(a, self.MASTER_SAVED)
        self.now += 45.0                                 # the event may reset the quiet time
        a.refresh()
        a._start_auto()
        self.assertTrue(a.switcher.running())
        self.assertIs(a._run_saved, False)
        self.until_phase(a, autoswitch.WAIT_SAVED)
        self.step(a, 8.0)
        self.assertNotIn("esc", self.sender.pressed)

    def test_run_records_are_cleared_when_the_run_ends(self):
        a = self.saved_wait()
        self.assertEqual((a._run_source, a._run_date), ("master", D(2026, 8, 5)))
        self.event(a, self.MASTER_SAVED)
        self.assertIs(a._run_saved, True)
        a._stop_auto()
        self.assertEqual((a._run_source, a._run_date, a._run_saved), (None, None, False))
        self.event(a, self.MASTER_SAVED)                 # no run: nothing is recorded
        self.assertIs(a._run_saved, False)

    def test_every_tick_gets_the_flag(self):
        a = self.forced_app()
        with mock.patch.object(a.switcher, "tick", wraps=a.switcher.tick) as tick:
            a._start_auto()
            for _ in range(30):
                self.step(a, 0.1)
        self.assertEqual(tick.call_count, 31)
        self.assertTrue(all(c.kwargs["saved"] is False for c in tick.call_args_list))


class AutoLockTest(unittest.TestCase):
    """2c Task 7: the auto.lock placeholder restoredump looks at."""
    setUp = SwitchPanelTest.setUp
    make_panel = SwitchPanelTest.make
    logs = SwitchPanelTest.logs
    auto_app = AutoSwitchTest.auto_app
    play_app = AutoSwitchTest.play_app
    write_save = AutoSwitchTest.write_save
    fake_after = AutoSwitchTest.fake_after
    fake_cancel = AutoSwitchTest.fake_cancel
    step = AutoSwitchTest.step
    lines = AutoSwitchTest.lines

    def lock_app(self, **kw):
        self.lock = os.path.join(self.tmp.name, "auto.lock")
        return self.auto_app(lock_path=self.lock, **kw)

    def lock_time(self):
        with open(self.lock, encoding="utf-8") as f:
            return float(f.read())

    def test_written_when_the_run_starts(self):
        a = self.lock_app()
        self.assertFalse(os.path.exists(self.lock))
        before = time.time()
        a._start_auto()
        after = time.time()
        self.assertTrue(a.switcher.running())
        self.assertTrue(before <= self.lock_time() <= after)

    def dump_lock_app(self, exc=None):
        """lock_app with a preventive dump; self.seen records whether the
        lock exists when the dump is saved and when the engine starts."""
        self.seen = []
        test = self
        class Dumps(FakePreDumps):
            def save(self, *args):
                test.seen.append(("dump", os.path.exists(test.lock)))
                return super().save(*args)
        a = self.lock_app(predumps=Dumps([], exc=exc),
                          mon=DumpMonitor(loaded("master", D(2026, 8, 5))))
        a.mon.block = world_block()
        real = a.switcher.start
        def start(*args, **kw):
            self.seen.append(("start", os.path.exists(self.lock)))
            return real(*args, **kw)
        a.switcher.start = start
        return a

    def test_written_before_the_dump_is_saved(self):
        a = self.dump_lock_app()
        a._start_auto()
        self.assertTrue(a.switcher.running())
        self.assertEqual(self.seen, [("dump", True), ("start", True)])
        self.assertTrue(os.path.exists(self.lock))

    def test_removed_when_stopped(self):
        a = self.lock_app()
        a._start_auto()
        a._stop_auto()
        self.assertFalse(os.path.exists(self.lock))

    def test_removed_when_the_run_ends(self):
        a = self.lock_app(switcher=FakeSwitcher([(autoswitch.FOCUS, (), None),
                                                 (autoswitch.DONE, (), None)]))
        a._start_auto()
        self.assertTrue(os.path.exists(self.lock))
        self.step(a)
        self.assertFalse(a.switcher.running())
        self.assertFalse(os.path.exists(self.lock))

    def test_removed_when_the_window_closes(self):
        a = self.lock_app()
        a._start_auto()
        a.flush_on_close()
        self.assertFalse(os.path.exists(self.lock))

    def test_removed_when_the_dump_is_refused(self):
        a = self.dump_lock_app(exc=OSError("disco pieno"))
        a._start_auto()
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.seen, [("dump", True)])     # written, then taken back
        self.assertFalse(os.path.exists(self.lock))
        a.mon.block = None                                # refused before the store
        a._start_auto()
        self.assertFalse(a.switcher.running())
        self.assertFalse(os.path.exists(self.lock))

    def test_removed_when_the_engine_start_fails(self):
        a = self.dump_lock_app()
        a.switcher.start = mock.Mock(side_effect=RuntimeError("motore"))
        a._start_auto()
        self.assertEqual(self.seen, [("dump", True)])
        self.assertFalse(os.path.exists(self.lock))

    def test_not_written_when_the_fresh_reading_refuses(self):
        a = self.dump_lock_app()
        a.mon.fresh = menustate.MenuState(None, None, False)   # a submenu at the click
        a._start_auto()
        self.assertFalse(a.switcher.running())
        self.assertEqual(self.seen, [])
        self.assertFalse(os.path.exists(self.lock))

    def test_a_lock_not_written_by_the_click_is_left_alone(self):
        a = self.dump_lock_app()
        with open(self.lock, "w", encoding="utf-8") as f:
            f.write("1.0")
        with mock.patch.object(a, "_auto_can_start", side_effect=RuntimeError("x")):
            a._start_auto()                       # fails before the lock is written
        self.assertTrue(os.path.exists(self.lock))

    def test_errors_are_ignored(self):
        a = self.auto_app(lock_path=os.path.join(self.tmp.name, "manca", "auto.lock"))
        a._start_auto()
        self.assertTrue(a.switcher.running())
        self.assertFalse([l for l in self.lines(a) if "lock" in l or "rrore" in l])
        a._stop_auto()
        self.assertFalse(a.switcher.running())

    def test_already_removed_lock_is_ignored(self):
        a = self.lock_app()
        a._start_auto()
        os.remove(self.lock)
        a._stop_auto()
        self.assertFalse(a.switcher.running())

    def test_no_lock_without_a_path(self):
        a = self.auto_app()
        a._start_auto()
        a._stop_auto()
        self.assertNotIn("auto.lock", os.listdir(self.tmp.name))
        self.assertNotIn("auto.lock", os.listdir(self.save_dir))

    def test_run_passes_the_lock_in_the_program_folder(self):
        import inspect
        self.assertIn('lock_path=os.path.join(app_dir, "auto.lock")', inspect.getsource(app._run))


class FakeSync:
    """The sync controller as the window sees it (Task 11, read side)."""
    def __init__(self, view=None):
        self.result, self.calls = view, []
    def view(self, status, current):
        self.calls.append(("view", status, dict(current)))
        return self.result
    def set_config(self, cfg): self.calls.append(("set_config", cfg))
    def forget(self): self.calls.append(("forget",))
    def restored(self, version=None, partial=False, role=None):
        self.calls.append(("restored", version, partial))
    def names(self): return [c[0] for c in self.calls if c[0] != "view"]


class UnsavedSync(FakeSync):
    """A controller whose pair file could not be written (F-5): `retry_save` fails
    `fails` times, then writes it."""
    TEXT = "coppia.json non scritto (prova)"

    def __init__(self, fails=1):
        super().__init__(advisor.SyncView(blocked=self.TEXT))
        self.unsaved, self.fails, self.retries = self.TEXT, fails, 0

    def retry_save(self):
        if not self.unsaved:
            return ""
        self.retries += 1
        if self.retries <= self.fails:
            return self.unsaved
        self.unsaved = ""
        return ""


class PairNotWrittenWindowTest(unittest.TestCase):
    """F-5b (ruling R73): the window while coppia.json cannot be written."""
    setUp = SwitchPanelTest.setUp
    make = SwitchPanelTest.make
    logs = SwitchPanelTest.logs
    register_app = SwitchPanelTest.register_app
    INTER = SwitchPanelTest.INTER

    def controller(self, store):
        return appsync.SyncController(
            both_cfg(), pair_path=os.path.join(self.tmp.name, "coppia.json"),
            written=pair.WrittenStore(os.path.join(self.tmp.name, "sync")), snaps=object(),
            predumps=object(), backups=store, mon=object(), game=object())

    def unsaved(self, sync):
        """A stop decided while coppia.json is held (call inside `fio.held`)."""
        with self.assertRaises(fileio.Busy):
            sync._set_pair(pair.Pair(a=1, b=2, born=True, born_on=D(2026, 8, 1),
                                     blocked="reload_differs"))

    def test_no_restore_while_the_pair_file_is_not_written(self):
        store = PanelStore(7)
        sync = self.controller(store)
        a = self.make(monitor.Status(monitor.NO_GAME), store=store, sync=sync)
        with fio.held("coppia.json"):
            self.unsaved(sync)
            with mock.patch("tkinter.messagebox.showwarning") as warn, \
                    mock.patch("tkinter.messagebox.showinfo") as info:
                a._run_restore(7)
        self.assertEqual(store.restored, [])                    # no save file moved
        warn.assert_called_once_with("Ripristina", synctext.PAIR_NOT_SAVED)
        info.assert_not_called()
        self.assertEqual(sync.pair.blocked, "reload_differs")   # the decided stop kept
        # the other program let go: the pair is written first, then the restore runs
        with mock.patch("tkinter.messagebox.showinfo"):
            a._run_restore(7)
        self.assertEqual([r[0] for r in store.restored], [7])
        self.assertEqual(sync.unsaved, "")
        self.assertEqual(self.logs(a).count(synctext.PAIR_SAVED_AGAIN), 1)

    def test_no_registration_while_the_pair_file_is_not_written(self):
        a = self.register_app()
        sync = self.controller(PanelStore(7))
        a.sync = sync
        before = a.cfg
        with fio.held("coppia.json"):
            self.unsaved(sync)
            with mock.patch("tkinter.messagebox.askyesno", return_value=True) as ask, \
                    mock.patch("dualml.config.save") as save, \
                    mock.patch("tkinter.messagebox.showwarning") as warn:
                a._register_world("master")
        save.assert_not_called()
        ask.assert_not_called()
        warn.assert_called_once_with("Registra", synctext.PAIR_NOT_SAVED)
        self.assertIs(a.cfg, before)
        self.assertEqual(sync.pair.blocked, "reload_differs")

    def test_closing_with_the_pair_file_not_written_asks_first(self):
        import inspect
        sync = self.controller(PanelStore(7))
        a = self.make(monitor.Status(monitor.NO_GAME), sync=sync)
        with fio.held("coppia.json"):
            self.unsaved(sync)
            with mock.patch("tkinter.messagebox.askyesno", return_value=False) as ask:
                self.assertFalse(a.confirm_close())
            ask.assert_called_once_with(app.CLOSE_TITLE, synctext.CLOSE_UNSAVED,
                                        icon="warning", default="no")
            with mock.patch("tkinter.messagebox.askyesno", return_value=True):
                self.assertTrue(a.confirm_close())
        with mock.patch("tkinter.messagebox.askyesno") as ask:
            self.assertTrue(a.confirm_close())          # written by the last try: nothing asked
        ask.assert_not_called()
        self.assertEqual(sync.unsaved, "")
        self.assertIn("if not win.confirm_close():", inspect.getsource(app._run))

    def test_the_pair_file_is_tried_again_every_30_ticks_and_at_close(self):
        sync = UnsavedSync(fails=2)
        a = self.make(monitor.Status(monitor.NO_GAME), sync=sync)
        a.refresh()
        a.refresh()
        self.assertEqual(sync.retries, 1)                       # the window's first check
        for _ in range(app.STATE_RETRY_TICKS - 2):
            a.refresh()
        self.assertEqual(sync.retries, 1)
        a.refresh()
        self.assertEqual(sync.retries, 2)                       # still held
        self.assertNotIn(synctext.PAIR_SAVED_AGAIN, self.logs(a))
        a.flush_on_close()                                      # at close: once more, at once
        self.assertEqual((sync.retries, sync.unsaved), (3, ""))
        self.assertEqual(self.logs(a).count(synctext.PAIR_SAVED_AGAIN), 1)
        a.refresh()
        self.assertEqual(sync.retries, 3)
        self.assertEqual(self.logs(a).count(synctext.PAIR_SAVED_AGAIN), 1)

    def test_a_press_that_writes_the_pair_file_is_told_too(self):
        sync = UnsavedSync(fails=99)
        a = self.make(monitor.Status(monitor.NO_GAME), sync=sync)
        a.refresh()
        sync.unsaved = ""                       # an action's own retry wrote it
        a.refresh()
        a.refresh()
        self.assertEqual(self.logs(a).count(synctext.PAIR_SAVED_AGAIN), 1)

    def test_the_plain_run_is_held_while_the_pair_file_is_not_written(self):
        sync = UnsavedSync()
        a = self.make(monitor.Status(monitor.NO_GAME), sync=sync)
        self.assertEqual(a._birth_hold(), UnsavedSync.TEXT)
        sync.unsaved = ""
        self.assertEqual(a._birth_hold(), "")


class SyncWindowTest(unittest.TestCase):
    """A born pair: the window shows whose turn it is and why."""
    setUp = SwitchPanelTest.setUp
    make = SwitchPanelTest.make
    logs = SwitchPanelTest.logs
    register_app = SwitchPanelTest.register_app
    INTER = SwitchPanelTest.INTER
    REASON = "Tocca alla master: avanza con AS Roma. Frosinone gioca il 22/08/2026."

    def reason_app(self, sync, **kw):
        # by dates the slave would be next (behind); the view says the master
        st = known((SHA_M, "master", D(2026, 8, 5)), (SHA_S, "slave", D(2026, 8, 1)))
        return self.make(loaded("master", D(2026, 8, 5)), st,
                         FakeTracker({"master": SHA_M, "slave": SHA_S}), sync=sync, **kw)

    def test_window_shows_the_reason_and_logs_it_once(self):
        notified = []
        sync = FakeSync(advisor.SyncView(world="master", text=self.REASON))
        a = self.reason_app(sync, notify=notified.append)
        a.refresh(); a.refresh()
        self.assertEqual(a.advice_var.get(), self.REASON)
        self.assertEqual((a._advice.kind, a._advice.role), (advisor.PLAY, "master"))
        self.assertEqual(self.logs(a).count("Consiglio:"), 1)
        self.assertIn("Consiglio: " + self.REASON, self.logs(a))
        self.assertEqual(sync.calls[-1], ("view", a._status, {"master": SHA_M, "slave": SHA_S}))
        self.assertEqual(notified, [])
        # a stop: its text, the loud kind, once
        sync.result = advisor.SyncView(blocked="ATTENZIONE: fermo.")
        a.refresh(); a.refresh()
        self.assertEqual(a.advice_var.get(), "ATTENZIONE: fermo.")
        self.assertEqual(notified, [advisor.BLOCKED])
        sync.result = advisor.SyncView(world="master", text=self.REASON, step_needed=True)
        a.refresh()
        self.assertEqual(notified, [advisor.BLOCKED, advisor.SYNC])
        self.assertEqual(self.logs(a).count("Consiglio:"), 3)

    def test_registering_another_club_forgets_the_pair(self):
        sync = FakeSync()
        a = self.register_app()
        a.sync = sync
        with mock.patch("tkinter.messagebox.askyesno", return_value=False), \
                mock.patch("dualml.config.save"):
            a._register_world("master")
        self.assertEqual(sync.names(), [])
        with mock.patch("tkinter.messagebox.askyesno", return_value=True), \
                mock.patch("dualml.config.save"):
            a._register_world("master")
        self.assertEqual(sync.names(), ["forget", "set_config"])
        self.assertEqual([c for c in sync.calls if c[0] == "set_config"], [("set_config", a.cfg)])
        # registering a world that had no club keeps the pair
        sync.calls.clear()
        a.cfg = config.default_config(".")
        with mock.patch("dualml.config.save"):
            a._register_world("slave")
        self.assertEqual(sync.names(), ["set_config"])

    def test_without_controller_nothing_changes(self):
        plain = self.reason_app(None)
        plain.refresh()
        none_view = self.reason_app(FakeSync(None))
        none_view.refresh()
        self.assertEqual((plain._advice.kind, plain._advice.role), (advisor.LOAD, "slave"))
        self.assertEqual(none_view._advice, plain._advice)
        self.assertEqual(none_view.advice_var.get(), plain.advice_var.get())
        self.assertIsNone(plain.sync)

    def test_restore_tells_the_pair(self):
        sync = FakeSync()
        a = self.make(monitor.Status(monitor.NO_GAME), store=PanelStore(7), sync=sync)
        with mock.patch("tkinter.messagebox.showinfo"):
            a._run_restore(7)
        self.assertEqual(sync.names(), ["restored"])
        self.assertIn(("restored", 7, False), sync.calls)        # the copy restored (ruling F4)
        sync.calls.clear()
        a = self.make(monitor.Status(monitor.NO_GAME), store=PanelStore(7, KeyError(7)), sync=sync)
        with mock.patch("tkinter.messagebox.showerror"):
            a._run_restore(7)
        self.assertEqual(sync.names(), [])

    def test_no_restore_while_the_pair_file_cannot_be_read(self):
        # R30: the pair held for this run because coppia.json does not read now: a restore
        # would write a pair made from that failed read; refused, the saves not touched
        text = synctext.PAIR_UNREADABLE.format(detail="file in uso")
        sync = FakeSync()
        sync.broken, sync.unreadable, sync.hold = True, True, text
        store = PanelStore(7)
        a = self.make(monitor.Status(monitor.NO_GAME), store=store, sync=sync)
        with mock.patch("tkinter.messagebox.showwarning") as warn, \
                mock.patch("tkinter.messagebox.showinfo") as info:
            a._run_restore(7)
        self.assertEqual((store.restored, sync.names()), ([], []))
        warn.assert_called_once_with("Ripristina", text)
        info.assert_not_called()
        self.assertIn(text, self.logs(a))
        # a pair file set aside as .rotto: the restore stays a way out
        sync.unreadable, sync.hold = False, synctext.PAIR_BROKEN
        with mock.patch("tkinter.messagebox.showinfo"):
            a._run_restore(7)
        self.assertEqual(sync.names(), ["restored"])

    def test_controller_errors_are_logged(self):
        class Broken(FakeSync):
            def forget(self): raise OSError("disco")
            def restored(self, version=None, partial=False, role=None): raise OSError("disco")
        a = self.register_app()
        a.sync = Broken()
        with mock.patch("tkinter.messagebox.askyesno", return_value=True), \
                mock.patch("dualml.config.save"):
            a._register_world("master")
        self.assertEqual(a.cfg.master.club_token, 0x99)
        a.store = PanelStore(7)
        with mock.patch("tkinter.messagebox.showinfo"):
            a._run_restore(7)
        self.assertEqual(self.logs(a).count("Impossibile aggiornare lo stato della coppia: disco"), 2)

    def test_sync_kinds_notify_and_blocked_is_loud(self):
        self.assertIn(advisor.SYNC, app.NOTIFY_KINDS)
        self.assertIn(advisor.BLOCKED, app.NOTIFY_KINDS)
        sound = mock.Mock(MB_ICONHAND="hand", MB_ICONASTERISK="asterisk")
        with mock.patch.object(app, "winsound", sound):
            app.default_notify(advisor.BLOCKED)
            app.default_notify(advisor.SYNC)
        self.assertEqual([c.args for c in sound.MessageBeep.call_args_list], [("hand",), ("asterisk",)])

    def test_sync_backup_reason_has_a_text(self):
        from dualml import syncwrite
        self.assertEqual(app.REASON_TEXT[syncwrite.BACKUP_REASON], "prima della sincronizzazione")

    def test_run_builds_the_controller(self):
        import inspect
        src = inspect.getsource(app._run)
        for part in ('pair_path=os.path.join(app_dir, "coppia.json")',
                     'pair.WrittenStore(os.path.join(app_dir, "sync"))',
                     "game=syncwrite.MonitorGame(mon)", "sync=sync"):
            self.assertIn(part, src)


# -- Task 12: a click of a born pair runs the chain of sync stages ---------------------

MENU_READY = menustate.MenuState(True, True, True)
RUN = [(autoswitch.FOCUS, (), ""), (autoswitch.DONE, (), autoswitch.MSG_DONE)]
FAIL_TEXT = "Scrittura NON riuscita. Niente è stato salvato: esci dal gioco senza salvare."


def ready(role, date=D(2026, 8, 5)):
    return dataclasses.replace(loaded(role, date), menu=MENU_READY)


class ChainSync(FakeSync):
    """A born pair's controller with a scripted write side: every call is
    appended to the shared `log`; `do_write` / `do_verify` pop their answers.
    Like the real view, a pending write of the loaded world (from a "ok"
    write until a "ok" check) answers SYNC_NEEDED, whatever the turn is."""
    def __init__(self, log, pre, writes=(), verifies=(), born=True, views=None):
        super().__init__()
        self.pair = pair.Pair(a=1, b=2, born=born)
        self.log, self.pre = log, pre
        self.writes, self.verifies = list(writes), list(verifies)
        self.tables = []                     # the answers of do_tables
        # the view of each loaded world: by default the slave is the world to be in
        self.views = views if views is not None else {
            "master": advisor.SyncView(world="slave", text="Tocca alla slave."),
            "slave": advisor.SyncView(world="slave", text="Tocca alla slave.", step_needed=True)}
        self.seen = []                       # what the window held at each call
        self.pending = None                  # the role of a write not checked yet
        self.on_write = None                 # called by do_write (the write changes the game)

    def view(self, status, current):
        self.calls.append(("view", status, dict(current)))
        if not self.pair.born:
            return None
        role = getattr(status, "role", None)
        if self.pending is not None and self.pending == role:
            return advisor.SyncView(world=role, text=synctext.SYNC_NEEDED, step_needed=True)
        return self.views.get(role)

    def preflight(self, status, current):
        self.log.append("preflight")
        return self.pre

    def do_write(self, status, accepted, current, announce=None):
        # F-8 (D12): like the real gate, `announce` only where a write starts: an "ok"
        # answer, or a scripted third item True (a write that failed inside the game)
        self.log.append("do_write")
        self.seen.append(("do_write", status.role, accepted))
        if self.on_write is not None:
            self.on_write()
        got = self.writes.pop(0)
        if announce is not None and (got[0] == "ok" or got[2:] == (True,)):
            announce()
        if got[0] == "ok":
            self.pending = status.role
        return got[:2]

    def do_verify(self, status, current):
        self.log.append("do_verify")
        self.seen.append(("do_verify", status.role, dict(current)))
        got = self.verifies.pop(0)
        if got[0] == "ok":
            self.pending = None
        return got

    def do_tables(self, status, current):
        self.log.append("do_tables")
        self.seen.append(("do_tables", status.role, dict(current)))
        return self.tables.pop(0)


class ChainSwitcher(FakeSwitcher):
    """FakeSwitcher with the reload run; starts are appended to the shared `log`."""
    def __init__(self, log, ticks):
        super().__init__(ticks)
        self.log, self.starts = log, []

    def can_start(self, status, advice):            # autoswitch.Switcher.can_start's rule
        return (not self.running() and status.state == monitor.LOADED
                and status.role in config.ROLES
                and (advice.kind == advisor.SAVE
                     or (advice.kind == advisor.LOAD and advice.role in config.ROLES
                         and advice.role != status.role)))

    def can_start_reload(self, status):
        return (not self.running() and status.state == monitor.LOADED
                and status.role in config.ROLES)

    def start(self, now, status, advice, trust_ready=True, force_save=False, require_ready=False):
        self.log.append("start")
        self.starts.append(("start", status.role, advice.kind, force_save, trust_ready, require_ready))
        super().start(now, status, advice, trust_ready, force_save, require_ready)

    def start_reload(self, now, status, require_ready=True):
        self.log.append("start_reload")
        self.starts.append(("start_reload", status.role, require_ready))
        self.phase = autoswitch.FOCUS


class SyncChainTest(unittest.TestCase):
    """Task 12: «Esegui passaggio» with a born pair runs write, reload, verify, switch."""
    setUp = SwitchPanelTest.setUp
    make_panel = SwitchPanelTest.make
    logs = SwitchPanelTest.logs
    auto_app = AutoSwitchTest.auto_app
    write_save = AutoSwitchTest.write_save
    fake_after = AutoSwitchTest.fake_after
    fake_cancel = AutoSwitchTest.fake_cancel
    step = AutoSwitchTest.step
    lines = AutoSwitchTest.lines
    st = AutoSwitchTest.st

    def chain_app(self, stages=None, writes=(), verifies=(), runs=3, pre=None, saved=True,
                  status=None, sync=None, ticks=None, **kw):
        """The master loaded with a ready menu (saved at its date: the LOAD
        advice towards the slave), a scripted controller and engine sharing
        `self.calls`, auto.lock in the temp folder."""
        self.calls = []
        if pre is None:
            pre = appsync.Preflight(stages if stages is not None
                                    else syncchain.plan("master", "slave", True))
        self.sync = sync or ChainSync(self.calls, pre, writes, verifies)
        self.sw = ChainSwitcher(self.calls, ticks if ticks is not None else RUN * runs)
        self.lock = os.path.join(self.tmp.name, "auto.lock")
        date = D(2026, 8, 5) if saved else D(2026, 8, 4)
        return self.auto_app(status or ready("master"), known((SHA_M, "master", date)),
                             FakeTracker({"master": SHA_M, "slave": SHA_S}), switcher=self.sw,
                             sync=self.sync, lock_path=self.lock, **kw)

    def cstep(self, a, dt=0.1):
        """The clock moves, the periodic refresh runs, then the pending job."""
        self.now += dt
        a.refresh()
        self.step(a, 0.0)

    def reloaded(self, a):
        """Click with a WRITE "ok" first: after a fresh reading the reload run
        starts, the next step it ends DONE."""
        a._start_auto()
        self.cstep(a)
        self.assertEqual(self.calls[-1], "start_reload")
        self.cstep(a)

    def to_slave(self, a):
        """The engine loaded the slave: the periodic refresh sees it."""
        a.mon.status = ready("slave")
        a.refresh()

    def chain_lines(self, a):
        return [l for l in self.lines(a) if not l.startswith("Consiglio:")]

    def assert_ended(self, a, sound=autoswitch.FAILED):
        self.assertFalse(a._auto_running())
        self.assertIsNone(a._chain)
        self.assertEqual(self.jobs, [])
        self.assertFalse(os.path.exists(self.lock))
        ends = self.sounds.count(autoswitch.DONE) + self.sounds.count(autoswitch.FAILED)
        if sound is None:
            self.assertEqual(ends, 0)                 # the window closed: no sound
        else:
            self.assertEqual((ends, self.sounds[-1]), (1, sound))

    # -- at the click ------------------------------------------------------------------
    def test_stop_at_the_click_sends_no_key_and_writes_no_lock(self):
        # F-3 (D4/D10; before: a warning box and the button on): the refusal line, no box, the
        # button off while the view's key is the refusal's
        a = self.chain_app(pre=appsync.Preflight((), stop="ATTENZIONE: fermo."))
        with mock.patch("tkinter.messagebox.showwarning") as box:
            a._start_auto()
        box.assert_not_called()
        self.assertEqual(a.refusal_var.get(), "Passaggio rifiutato: ATTENZIONE: fermo.")
        self.assertEqual(self.calls, ["preflight"])
        self.assertIn("ATTENZIONE: fermo.", self.lines(a))
        self.assertEqual((self.sender.focused, self.sender.pressed), (0, []))
        self.assertFalse(os.path.exists(self.lock))
        self.assertFalse(a._auto_running())
        self.assertEqual(self.jobs, [])
        self.assertEqual(self.st(a.auto_btn), "disabled")

    def test_question_no_starts_nothing(self):
        question = "Frosinone salterà 3 giorni. Passo lo stesso?"
        pre = appsync.Preflight(syncchain.plan("master", "master", True), question=question,
                                accepted=frozenset({"jump"}))
        a = self.chain_app(pre=pre, writes=[("nothing", [])])
        with mock.patch("tkinter.messagebox.askyesno", return_value=False) as ask:
            a._start_auto()
        ask.assert_called_once_with("Passaggio", question)
        self.assertEqual(self.calls, ["preflight"])
        self.assertFalse(os.path.exists(self.lock))
        self.assertFalse(a._auto_running())
        self.assertEqual((self.sender.focused, self.sender.pressed, self.jobs), (0, [], []))
        with mock.patch("tkinter.messagebox.askyesno", return_value=True):
            a._start_auto()
        self.assertEqual(self.calls, ["preflight", "preflight", "do_write"])
        self.assertEqual(self.sync.seen, [("do_write", "master", frozenset({"jump"}))])

    def test_the_clash_question_no_starts_nothing(self):
        # R90 (1), stage 21 D11: the ask before a jump that keeps B's players as the slave has
        # them, in the click's question with the jump's; no: nothing; yes: both accepted
        names = synctext.Names("AS Roma", "Frosinone")
        asks = [gate.Finding("jump", gate.ASK, (3, datetime.date(2027, 2, 1), datetime.date(2027, 2, 4))),
                gate.Finding("clash_kept_b", gate.ASK, (datetime.date(2027, 2, 1), 620))]
        question = synctext.question(asks, names)
        self.assertTrue(question.endswith("Lo scontro diretto del 01/02/2027 è nella master: con la "
                                          "versione della slave dei giocatori di Frosinone, le loro "
                                          "presenze di quella partita non arrivano nella slave. "
                                          + synctext.CLASH_KEPT_B_NO + " Passo lo stesso?"))
        pre = appsync.Preflight(syncchain.plan("master", "master", True), question=question,
                                accepted=frozenset({"jump", "clash_kept_b"}))
        a = self.chain_app(pre=pre, writes=[("nothing", [])])
        with mock.patch("tkinter.messagebox.askyesno", return_value=False) as ask:
            a._start_auto()
        ask.assert_called_once_with("Passaggio", question)
        self.assertEqual(self.calls, ["preflight"])
        self.assertFalse(os.path.exists(self.lock))
        self.assertFalse(a._auto_running())
        with mock.patch("tkinter.messagebox.askyesno", return_value=True):
            a._start_auto()
        self.assertEqual(self.sync.seen, [("do_write", "master", frozenset({"jump", "clash_kept_b"}))])

    def test_not_born_pair_uses_the_old_run(self):
        sync = ChainSync([], None, born=False)
        a = self.chain_app(sync=sync, saved=False)
        self.assertEqual(a._advice.kind, advisor.SAVE)
        a._start_auto()
        self.assertEqual(self.calls, ["start"])
        self.assertEqual(self.sw.starts, [("start", "master", advisor.SAVE, False, True, True)])
        self.assertIsNone(a._chain)
        self.assertIn(app.AUTO_STARTED, self.lines(a))

    def test_button_follows_the_sync_and_blocked_advice(self):
        a = self.chain_app()
        a.sync.views["master"] = advisor.SyncView(world="master", text="x", step_needed=True)
        a.refresh()
        self.assertEqual(a._advice.kind, advisor.SYNC)
        self.assertEqual(self.st(a.auto_btn), "normal")
        a.sync.views["master"] = advisor.SyncView(blocked="ATTENZIONE: fermo.")
        a.refresh()
        self.assertEqual(a._advice.kind, advisor.BLOCKED)
        self.assertEqual(self.st(a.auto_btn), "disabled")
        a._start_auto()
        self.assertEqual(self.calls, [])
        # SYNC with a pair that is not born never starts a reload
        a.sync.views["master"] = advisor.SyncView(world="master", text="x", step_needed=True)
        a.sync.pair = dataclasses.replace(a.sync.pair, born=False)
        self.assertFalse(a._can_start_sync(a._status, advisor.Advice(advisor.SYNC, "x", "master")))

    # -- the stages --------------------------------------------------------------------
    def test_full_chain_order(self):
        a = self.chain_app(writes=[("ok", ["dump 1"]), ("ok", ["dump 2"])],
                           verifies=[("ok", ["controllata 1"]), ("ok", ["controllata 2"])])
        a._start_auto()
        self.assertEqual(self.calls, ["preflight", "do_write"])   # the reload waits for a reading
        self.assertTrue(a._auto_running())
        self.assertEqual(self.st(a.auto_btn), "disabled")
        self.assertEqual(self.st(a.stop_btn), "normal")
        self.assertEqual(self.st(a.restore_btn), "disabled")
        self.cstep(a)                              # a fresh reading: the reload run starts
        self.assertEqual(self.calls[-1], "start_reload")
        self.cstep(a)                              # the reload run is DONE: the check waits
        self.assertEqual(self.calls[-1], "start_reload")
        self.assertTrue(a._auto_running())
        self.cstep(a, 3.0)                         # QUIET_READY after the run: the check
        self.assertEqual(self.calls[-1], "do_verify")
        self.cstep(a)                              # a fresh reading: the switch
        self.assertEqual(self.calls[-1], "start")
        self.to_slave(a)
        self.cstep(a)                              # the switch is DONE in the slave
        self.cstep(a, 3.0)                         # the slave's write
        self.cstep(a)                              # its reload starts
        self.cstep(a)                              # and is DONE
        self.cstep(a, 3.0)                         # the check
        self.assertEqual(self.calls, ["preflight", "do_write", "start_reload", "do_verify", "start",
                                      "do_write", "start_reload", "do_verify"])
        self.assertEqual([s[:2] for s in self.sw.starts],
                         [("start_reload", "master"), ("start", "master"), ("start_reload", "slave")])
        self.assertEqual([s[:2] for s in self.sync.seen],
                         [("do_write", "master"), ("do_verify", "master"), ("do_write", "slave"),
                          ("do_verify", "slave")])
        self.assertEqual(self.sync.seen[1][2], {"master": SHA_M, "slave": SHA_S})
        self.assert_ended(a, autoswitch.DONE)
        self.assertEqual(self.sender.focused, 3)
        # nothing more than the lines of the stages; F-11 (stage 23, D16): «Passaggio automatico
        # completato.» once, as the passage's last line after the check, no longer after each
        # run of the engine inside the chain (it came three times here, mid-passage)
        self.assertEqual(self.chain_lines(a), [
            synctext.WRITING, "dump 1", synctext.RELOADING,
            synctext.VERIFYING, "controllata 1", app.AUTO_STARTED_LOAD,
            synctext.WRITING, "dump 2", synctext.RELOADING,
            synctext.VERIFYING, "controllata 2", autoswitch.MSG_DONE])
        self.assertEqual(self.st(a.restore_btn), "normal")

    def test_chain_with_tables_runs_do_tables_before_the_reload(self):
        pre = appsync.Preflight(syncchain.plan("master", "slave", False, tables_there=True))
        a = self.chain_app(pre=pre, writes=[("ok", ["dump 2"])], verifies=[("ok", ["controllata 2"])])
        self.sync.tables = [("ok", ["classifiche copiate"])]
        a._start_auto()
        self.assertEqual(self.calls, ["preflight", "start"])
        self.to_slave(a)
        for _ in range(10):
            if a._chain is None:
                break
            self.cstep(a, 3.0)
        self.assertEqual(self.calls, ["preflight", "start", "do_write", "do_tables", "start_reload",
                                      "do_verify"])
        self.assertEqual([s[:2] for s in self.sync.seen],
                         [("do_write", "slave"), ("do_tables", "slave"), ("do_verify", "slave")])
        self.assertEqual(self.sync.seen[1][2], {"master": SHA_M, "slave": SHA_S})
        self.assert_ended(a, autoswitch.DONE)
        # F-11 (D16): the end line once, last, after the check (it came after the switch run
        # and after the reload run)
        self.assertEqual(self.chain_lines(a), [
            app.AUTO_STARTED_LOAD_SAVE, synctext.WRITING, "dump 2",
            synctext.WRITING_TABLES, "classifiche copiate", synctext.RELOADING,
            synctext.VERIFYING, "controllata 2", autoswitch.MSG_DONE])
        # nothing to copy: the reload and the check still run
        a = self.chain_app(pre=pre, writes=[("ok", [])], verifies=[("ok", [])])
        self.sync.tables = [("nothing", [])]
        a._start_auto()
        self.to_slave(a)
        for _ in range(10):
            if a._chain is None:
                break
            self.cstep(a, 3.0)
        self.assertEqual(self.calls[-4:], ["do_write", "do_tables", "start_reload", "do_verify"])
        self.assert_ended(a, autoswitch.DONE)
        # a copy refused: no reload, no check, the chain ends
        a = self.chain_app(pre=pre, writes=[("ok", [])], verifies=[("ok", [])])
        self.sync.tables = [("failed", ["Il gioco è cambiato mentre preparavo la scrittura: non scrivo nulla."])]
        a._start_auto()
        self.to_slave(a)
        for _ in range(10):
            if a._chain is None:
                break
            self.cstep(a, 3.0)
        self.assertEqual(self.calls[-2:], ["do_write", "do_tables"])
        self.assert_ended(a, autoswitch.FAILED)

    def test_the_notes_of_the_click_are_logged(self):
        note = "Manca la fotografia delle classifiche della master."
        pre = appsync.Preflight(syncchain.plan("master", "slave", False), notes=(note,))
        a = self.chain_app(pre=pre, writes=[("nothing", [])])
        a._start_auto()
        self.assertEqual(self.chain_lines(a)[0], note)
        self.assertTrue(a._auto_running())

    def test_switch_after_the_check_reads_the_new_advice(self):
        # Critical 1a: while the master's write is pending its view says SYNC; the
        # switch after the check waits for a refresh that reads the turn again
        a = self.chain_app(writes=[("ok", [])], verifies=[("ok", [])])
        a._start_auto()
        self.cstep(a)                             # the reload run starts
        self.cstep(a)                             # and is DONE
        self.assertEqual(a._advice.kind, advisor.SYNC)
        self.cstep(a, 3.0)                        # the check: the pending is gone
        self.assertEqual(self.calls[-1], "do_verify")
        self.assertEqual(a._advice.kind, advisor.SYNC)      # not read again yet
        self.assertTrue(a._auto_running())
        self.assertEqual(len(self.jobs), 1)
        self.cstep(a)                             # a fresh reading: LOAD towards the slave
        self.assertEqual(a._advice.kind, advisor.LOAD)
        self.assertEqual(self.calls[-1], "start")
        self.assertEqual(self.sw.starts[-1][:3], ("start", "master", advisor.LOAD))

    def test_reload_after_a_write_that_moves_the_date_uses_the_new_date(self):
        # Critical 1b: the real engine; the loop moves the slave from 05/08 to 08/08
        a = self.chain_app(stages=syncchain.plan("master", "master", True),
                           writes=[("ok", [])], verifies=[("ok", [])])
        a.switcher = autoswitch.Switcher(a.cfg)
        moved = ready("master", D(2026, 8, 8))
        a.sync.on_write = lambda: setattr(a.mon, "status", moved)
        a._start_auto()
        self.assertEqual(self.calls, ["preflight", "do_write"])   # waits for a fresh reading
        self.cstep(a)
        self.assertEqual(a.switcher.phase, autoswitch.FOCUS)
        self.assertEqual((a.switcher._date, a._run_date), (D(2026, 8, 8), D(2026, 8, 8)))
        self.cstep(a, autoswitch.FOCUS_WAIT)
        self.assertEqual(self.sender.pressed, ["right"])           # the save keys start
        for _ in range(60):
            if a.switcher.phase != autoswitch.SAVING:
                break
            self.cstep(a, autoswitch.KEY_PAUSE)
        self.assertEqual(a.switcher.phase, autoswitch.WAIT_SAVED)
        self.assertEqual(self.sender.pressed, autoswitch.save_keys(a.cfg.master.slot))
        # the slot event of the save at the new date proves it
        a.tracker.queue = [slots.SlotEvent("master", "ML00000000", "f" * 64, "master",
                                           D(2026, 8, 8))]
        a.refresh()
        self.assertTrue(a._run_saved)
        self.cstep(a)
        self.assertEqual(a.switcher.phase, autoswitch.EXITING)

    def test_the_reload_through_the_main_menu_is_no_stop(self):
        # the real view: while the master's write is pending the reload run passes
        # through "no world loaded"; that is a LOAD advice, never BLOCKED
        real = appsync.SyncController(
            a_cfg := both_cfg(), pair_path=os.path.join(self.tmp.name, "coppia.json"),
            written=pair.WrittenStore(os.path.join(self.tmp.name, "sync")), snaps=None,
            predumps=None, backups=None, mon=None, game=None)
        real._set_pair(pair.Pair(a=a_cfg.master.club_token, b=a_cfg.slave.club_token, born=True))
        ticks = [(autoswitch.FOCUS, (), ""), (autoswitch.WAIT_LOADED, (), ""),
                 (autoswitch.DONE, (), autoswitch.MSG_DONE)]
        a = self.chain_app(stages=syncchain.plan("master", "master", True), ticks=ticks,
                           writes=[("ok", [])], verifies=[("ok", ["controllata"])])
        fake_view = a.sync.view
        def view(status, current):
            if a.sync.pending is None:
                return fake_view(status, current)
            return real.view(status, current)
        a.sync.view = view
        def write():
            real._set_pair(dataclasses.replace(real.pair, pending=pair.Pending(
                "master", "return_b", "f" * 64, 1, 12, None)))
        a.sync.on_write = write
        a._start_auto()
        self.cstep(a)                             # the reload run starts
        self.assertEqual(a._advice.kind, advisor.SYNC)
        a.mon.status = monitor.Status(monitor.NO_ML)
        self.cstep(a)                             # in the main menu
        self.assertEqual((a._advice.kind, a._advice.role), (advisor.LOAD, "master"))
        a.mon.status = ready("master")
        self.cstep(a)                             # reloaded: DONE
        self.assertEqual(a._advice.kind, advisor.SYNC)
        self.cstep(a, 3.0)                        # the check
        self.assertEqual(self.calls[-1], "do_verify")
        self.assertNotIn(advisor.BLOCKED, self.sounds)
        self.assertFalse([l for l in self.lines(a)
                          if "fermato" in l or "ancora da controllare: carica lo slot" in l])
        self.assert_ended(a, autoswitch.DONE)

    def test_the_fresh_reading_wait_times_out(self):
        a = self.chain_app(writes=[("ok", [])])
        a._start_auto()
        self.assertEqual(self.calls, ["preflight", "do_write"])
        for _ in range(5):                        # no refresh at all after the write
            self.step(a, 10.0)
        self.assertTrue(a._auto_running())
        self.step(a, 10.0)
        self.assertEqual(self.calls, ["preflight", "do_write"])
        self.assertEqual(self.chain_lines(a)[-1], synctext.write_refusal("menu"))
        self.assertEqual(self.sender.pressed, [])
        self.assert_ended(a)

    def test_tables_never_started_say_what_to_do(self):
        # ruling R24 (a): the copy of the tables not made while waiting for the game is a
        # refusal too: the transplant written waits for its save and reload
        pre = appsync.Preflight(syncchain.plan("slave", "slave", True, tables_here=True))
        a = self.chain_app(pre=pre, status=ready("slave"), writes=[("ok", [])])
        a._start_auto()
        self.assertEqual(self.calls, ["preflight", "do_write"])
        for _ in range(6):                        # no refresh at all after the write
            self.step(a, 10.0)
        self.assertEqual(self.calls, ["preflight", "do_write"])
        self.assertEqual(self.chain_lines(a)[-2:], [synctext.write_refusal("menu"),
                                                    synctext.TABLES_SKIPPED])
        self.assert_ended(a)
        # a stage other than the tables: no such line
        a = self.chain_app(writes=[("ok", [])])
        a._start_auto()
        for _ in range(6):
            self.step(a, 10.0)
        self.assertNotIn(synctext.TABLES_SKIPPED, self.lines(a))

    def test_tables_never_started_after_the_slave_left_say_nothing_false(self):
        # R76 (Phase 2 parked, before TABLE_COPY is ever on): the chain ends at the tables
        # while the slave is no longer loaded (the main menu, the master): «Il trapianto è già
        # scritto: salva nel gioco…» would be false there, so it is not said
        for status in (monitor.Status(monitor.NO_ML), ready("master")):
            with self.subTest(state=status.state, role=status.role):
                pre = appsync.Preflight(syncchain.plan("slave", "slave", True, tables_here=True))
                a = self.chain_app(pre=pre, status=ready("slave"), writes=[("ok", [])])
                a._start_auto()
                self.assertEqual(a._chain.current().kind, syncchain.TABLES)
                a.mon.status = status                     # the state changes: the chain ends
                for _ in range(6):
                    if not self.jobs:
                        break
                    self.cstep(a, 10.0)
                self.assertEqual(self.calls, ["preflight", "do_write"])
                self.assertNotIn(synctext.TABLES_SKIPPED, self.lines(a))    # 6366d0d: said
                self.assert_ended(a)

    def test_nothing_to_write_skips_the_reload(self):
        a = self.chain_app(stages=syncchain.plan("master", "master", True), writes=[("nothing", [])])
        a._start_auto()
        self.assertEqual(self.calls, ["preflight", "do_write"])
        self.assertEqual(self.sw.starts, [])
        self.assert_ended(a, autoswitch.DONE)
        # F-8 (stage 21, D12): nothing written, so no «Scrivo nel gioco…» (it was said here)
        self.assertEqual(self.chain_lines(a), [])
        self.assertNotIn(synctext.WRITING, self.lines(a))
        # a switch follows, after a fresh reading, when the step had nothing to write
        a = self.chain_app(writes=[("nothing", [])])
        a._start_auto()
        self.assertEqual(self.calls, ["preflight", "do_write"])
        self.cstep(a)
        self.assertEqual(self.calls, ["preflight", "do_write", "start"])
        self.assertTrue(self.sw.starts[0][3])     # nothing reloaded here: it saves (decision 3)
        self.assertNotIn(synctext.WRITING, self.lines(a))

    def test_the_writing_line_comes_from_the_write_itself(self):
        # F-8 (D12): the window logs «Scrivo nel gioco…» through do_write's `announce`, right
        # before the first byte, not before the stage: a refusal says only itself
        a = self.chain_app(writes=[("failed", ["rifiutato"])])
        a._start_auto()
        self.assertEqual(self.chain_lines(a), ["rifiutato"])
        a = self.chain_app(writes=[("ok", ["dump 1"])])
        a._start_auto()
        self.assertEqual(self.chain_lines(a), [synctext.WRITING, "dump 1"])

    # -- Review Focus 5 ----------------------------------------------------------------
    def test_failed_write_never_starts_a_reload(self):
        a = self.chain_app(writes=[("failed", [FAIL_TEXT], True)])     # the write started
        a._start_auto()
        self.assertEqual(self.calls, ["preflight", "do_write"])
        self.assertNotIn("start_reload", self.calls)
        self.assertEqual(self.sender.pressed, [])
        self.assertEqual(self.sender.focused, 0)
        self.assertEqual(self.chain_lines(a), [synctext.WRITING, FAIL_TEXT])
        self.assert_ended(a)
        for _ in range(5):                        # later refreshes start nothing either
            self.now += 10
            a.refresh()
        self.assertEqual(self.calls, ["preflight", "do_write"])
        self.assertEqual(self.jobs, [])

    def test_failed_check_ends_the_chain(self):
        a = self.chain_app(writes=[("ok", [])], verifies=[("failed", ["differenze"])])
        self.reloaded(a)
        self.cstep(a, 3.0)
        self.assertEqual(self.calls[-1], "do_verify")
        self.assertNotIn("start", self.calls)
        self.assertIn("differenze", self.lines(a))
        self.assert_ended(a)

    def test_engine_failure_ends_the_chain(self):
        a = self.chain_app(ticks=[(autoswitch.FOCUS, (), ""),
                                  (autoswitch.FAILED, (), autoswitch.MSG_SAVE_TIMEOUT)],
                           writes=[("ok", [])])
        self.reloaded(a)
        self.assertEqual(self.calls, ["preflight", "do_write", "start_reload"])
        self.assertIn(autoswitch.MSG_SAVE_TIMEOUT, self.lines(a))
        self.assert_ended(a)
        self.now += 10
        a.refresh()
        self.assertEqual(self.calls, ["preflight", "do_write", "start_reload"])

    def test_ferma_ends_the_chain(self):
        # during the reload run
        a = self.chain_app(writes=[("ok", [])])
        a._start_auto()
        self.cstep(a)
        self.assertTrue(a.switcher.running())
        a._stop_auto()
        self.assertEqual(self.sw.stopped, [app.AUTO_STOPPED])
        self.assertEqual(self.lines(a).count(app.AUTO_STOPPED), 1)
        self.assert_ended(a)
        # between two stages: the check waits after the reload
        a = self.chain_app(writes=[("ok", [])])
        self.reloaded(a)
        self.assertEqual(len(self.jobs), 1)
        a._stop_auto()
        self.assertEqual(self.lines(a).count(app.AUTO_STOPPED), 1)
        self.assert_ended(a)
        self.assertNotIn("do_verify", self.calls)

    def test_window_close_and_stray_save_end_the_chain(self):
        a = self.chain_app(writes=[("ok", [])])
        self.reloaded(a)                           # waiting for the check
        a.flush_on_close()
        self.assertIn(app.AUTO_CLOSED, self.lines(a))
        self.assert_ended(a, sound=None)
        self.assertNotIn("do_verify", self.calls)
        a = self.chain_app(writes=[("ok", [])])
        self.reloaded(a)
        self.write_save("ML00000002", b"y" * 12)  # slot 3, outside the pair
        a.refresh()
        self.assertIn(app.AUTO_STRAY % 3, self.lines(a))
        self.assert_ended(a)
        self.assertNotIn("do_verify", self.calls)

    def test_write_waits_for_the_ready_menu_then_times_out(self):
        stages = syncchain.plan("master", "master", True)
        # the click passes on an unreadable menu (fallback): the write waits for a ready one
        a = self.chain_app(stages=stages, status=loaded("master", D(2026, 8, 5)),
                           writes=[("ok", [])], verifies=[("ok", [])])
        a._start_auto()
        self.assertEqual(self.calls, ["preflight"])
        self.assertTrue(a._auto_running())
        for _ in range(3):
            self.cstep(a, 10.0)
        self.assertEqual(self.calls, ["preflight"])
        a.mon.status = ready("master")
        a.refresh()
        self.cstep(a, 1.0)
        self.assertEqual(self.calls, ["preflight"])
        self.cstep(a, 2.0)                         # read ready for QUIET_READY seconds
        self.assertEqual(self.calls, ["preflight", "do_write"])
        self.cstep(a)
        self.assertEqual(self.calls, ["preflight", "do_write", "start_reload"])
        # never ready: WRITE_READY_TIMEOUT, then the menu refusal and nothing else
        self.assertEqual(app.WRITE_READY_TIMEOUT, 60.0)
        a = self.chain_app(stages=stages, status=loaded("master", D(2026, 8, 5)), writes=[("ok", [])])
        a._start_auto()
        for _ in range(5):
            self.cstep(a, 10.0)
            a.refresh()
        self.assertTrue(a._auto_running())
        self.cstep(a, 10.0)
        self.assertEqual(self.calls, ["preflight"])
        self.assertEqual(self.chain_lines(a)[-1], synctext.write_refusal("menu"))
        self.assertEqual(self.sender.pressed, [])
        self.assert_ended(a)

    def test_lock_is_rewritten_per_stage_and_removed_at_the_end(self):
        a = self.chain_app(writes=[("ok", []), ("ok", [])], verifies=[("ok", []), ("ok", [])])
        seen = []
        real = a._write_lock
        def write_lock():
            real()
            seen.append(os.path.exists(self.lock))
        a._write_lock = write_lock
        class Spy(list):
            def append(spy, item):
                super().append((item, os.path.exists(self.lock)))
        a.sync.log = self.sw.log = spy = Spy()
        a._start_auto()
        for dt in (0.1, 0.1, 3.0, 0.1):           # reload starts, ends; check; switch
            self.cstep(a, dt)
        self.to_slave(a)
        for dt in (0.1, 3.0, 0.1, 0.1, 3.0):      # switch ends; write; reload; check
            self.cstep(a, dt)
        self.assertEqual(seen, [True] * 7)        # one write of the lock per stage
        self.assertEqual([s for s in spy if s[0] != "preflight"],
                         [(n, True) for n in ("do_write", "start_reload", "do_verify", "start",
                                              "do_write", "start_reload", "do_verify")])
        self.assertFalse(os.path.exists(self.lock))

    def test_switch_after_a_reload_does_not_force_a_second_save(self):
        a = self.chain_app(writes=[("ok", [])], verifies=[("ok", [])])
        self.reloaded(a)
        self.cstep(a, 3.0)
        self.cstep(a)
        self.assertEqual(self.sw.starts[-1], ("start", "master", advisor.LOAD, False, True, True))
        self.assertIn(app.AUTO_STARTED_LOAD, self.lines(a))
        # no reload of the master in this chain: the switch saves first (Plan decision 3)
        a = self.chain_app(stages=syncchain.plan("master", "slave", False))
        a._start_auto()
        self.assertEqual(self.sw.starts, [("start", "master", advisor.LOAD, True, True, True)])
        self.assertIn(app.AUTO_STARTED_LOAD_SAVE, self.lines(a))
        # whatever the option says
        self.assertFalse(a.cfg.always_save)

    def test_switch_waits_for_the_copy_and_stops_on_another_advice(self):
        a = self.chain_app(writes=[("ok", [])], verifies=[("ok", [])])
        self.reloaded(a)
        a.watcher.protected = False               # the new save is not copied yet
        self.cstep(a, 3.0)
        self.assertEqual(self.calls[-1], "do_verify")
        self.cstep(a)
        self.assertEqual(a._advice.kind, advisor.WAIT_COPY)
        self.cstep(a)
        self.assertNotIn("start", self.calls)
        self.assertTrue(a._auto_running())
        a.watcher.protected = True
        a.refresh()
        self.cstep(a)
        self.assertEqual(self.calls[-1], "start")
        # the advice no longer leads to the slave: stop, no key
        a = self.chain_app(writes=[("ok", [])], verifies=[("ok", [])])
        self.reloaded(a)
        a.sync.views["master"] = advisor.SyncView(world="master", text="Gioca la master.")
        self.cstep(a, 3.0)
        self.cstep(a)
        self.assertNotIn("start", self.calls)
        self.assertIn(app.AUTO_ADVICE_CHANGED % "Gioca la master.", self.lines(a))
        self.assert_ended(a)

    def test_a_stage_in_the_wrong_world_ends_the_chain(self):
        a = self.chain_app(writes=[("ok", [])])
        self.reloaded(a)
        self.to_slave(a)                          # the reloaded world is not the one written
        self.cstep(a, 3.0)
        self.assertNotIn("do_verify", self.calls)
        self.assertIn(autoswitch.MSG_STATE_CHANGED, self.lines(a))
        self.assert_ended(a)

    def test_exception_in_a_stage_ends_the_chain(self):
        a = self.chain_app(writes=[RuntimeError("guasto")])
        a.sync.do_write = mock.Mock(side_effect=RuntimeError("guasto"))
        a._start_auto()
        self.assertIn(app.AUTO_ERROR % "guasto", self.lines(a))
        self.assertEqual(self.sw.starts, [])
        self.assert_ended(a)


# -- Task 14: «Fai nascere la coppia» -------------------------------------------------

class BirthSync(ChainSync):
    """A pair not born (the view is None: the advice of the dates) whose birth
    side is scripted too: `settles` / `borns` pop the answers of `do_settle` /
    `do_born` ("ok" when empty)."""
    def __init__(self, log, pre, settles=(), borns=(), begin_ok=True, **kw):
        super().__init__(log, None, born=False, **kw)
        self.birth_pre, self.settles, self.borns = pre, list(settles), list(borns)
        self.begin_ok = begin_ok

    def birth_preflight(self, status, current):
        self.log.append("birth_preflight")
        self.seen.append(("birth_preflight", status.role, dict(current)))
        return self.birth_pre

    def begin_settle(self, status):
        self.log.append("begin_settle")
        self.seen.append(("begin_settle", status.role))
        return self.begin_ok

    def do_settle(self, status, current):
        self.log.append("do_settle")
        self.seen.append(("do_settle", status.role))
        return self.settles.pop(0) if self.settles else ("ok", [])

    def do_born(self, current):
        self.log.append("do_born")
        return self.borns.pop(0) if self.borns else ("ok", [synctext.BIRTH_DONE])


D0 = D(2026, 8, 5)
BIRTH_CALLS = ["birth_preflight", "begin_settle", "start_reload", "do_settle", "start",
               "begin_settle", "start_reload", "do_settle", "do_write", "start_reload", "do_verify",
               "start", "do_write", "start_reload", "do_verify", "do_born"]


class BirthChainTest(unittest.TestCase):
    """Task 14: the birth button and the chain of the birth."""
    setUp = SwitchPanelTest.setUp
    make_panel = SwitchPanelTest.make
    logs = SwitchPanelTest.logs
    auto_app = AutoSwitchTest.auto_app
    write_save = AutoSwitchTest.write_save
    fake_after = AutoSwitchTest.fake_after
    fake_cancel = AutoSwitchTest.fake_cancel
    step = AutoSwitchTest.step
    lines = AutoSwitchTest.lines
    st = AutoSwitchTest.st
    cstep = SyncChainTest.cstep
    chain_lines = SyncChainTest.chain_lines
    assert_ended = SyncChainTest.assert_ended

    def birth_app(self, pre=None, settles=(), borns=(), runs=7, sync=None, status=None,
                  writes=(("ok", ["dump s"]), ("ok", ["dump m"])),
                  verifies=(("ok", ["controllata s"]), ("ok", ["controllata m"])), **kw):
        """Both worlds saved at the same date (the old advice: play the master),
        the master loaded with a ready menu, a scripted birth side and engine
        sharing `self.calls`, auto.lock in the temp folder."""
        self.calls = []
        pre = pre if pre is not None else appsync.Preflight(syncchain.birth_plan(""))
        self.sync = sync or BirthSync(self.calls, pre, settles, borns, writes=writes,
                                      verifies=verifies)
        self.sw = ChainSwitcher(self.calls, RUN * runs)
        self.lock = os.path.join(self.tmp.name, "auto.lock")
        return self.auto_app(status or ready("master", D0),
                             known((SHA_M, "master", D0), (SHA_S, "slave", D0)),
                             FakeTracker({"master": SHA_M, "slave": SHA_S}), switcher=self.sw,
                             sync=self.sync, lock_path=self.lock, **kw)

    def drive(self, a, limit=200):
        """Steps of 3 s until the chain ends; the world a switch goes to is
        loaded while its run goes on."""
        for _ in range(limit):
            if not a._auto_running():
                return
            stage = a._chain.current()
            if (stage is not None and stage.kind == syncchain.SWITCH and a.switcher.running()
                    and a.mon.status.role != stage.role):
                a.mon.status = ready(stage.role, D0)
            self.cstep(a, 3.0)
        self.fail("the chain did not end")

    # -- the button --------------------------------------------------------------------
    def test_birth_button_hidden_when_born_or_unregistered(self):
        a = self.birth_app()
        self.assertEqual(a._advice.kind, advisor.PLAY)            # the old advice, unchanged
        self.assertEqual(str(a.birth_btn.cget("text")), synctext.BIRTH_BUTTON)
        self.assertTrue(a.birth_btn.winfo_manager())
        self.assertEqual(self.st(a.birth_btn), "normal")
        self.assertEqual(self.st(a.auto_btn), "disabled")         # nothing to switch by the dates
        a._restoring = True                                       # same conditions as the switch
        a.refresh()
        self.assertEqual(self.st(a.birth_btn), "disabled")
        a._restoring = False
        a.mon.status = loaded("master", D0)                       # the menu not read ready
        a.refresh()
        self.assertEqual(self.st(a.birth_btn), "disabled")
        a.mon.status = ready("master", D0)
        a.refresh()
        self.assertEqual(self.st(a.birth_btn), "disabled")       # ready for QUIET_READY first
        self.now += 3.0
        a.refresh()
        self.assertEqual(self.st(a.birth_btn), "normal")
        # a born pair: hidden (Task 12's chain is the button «Esegui passaggio»)
        a.sync.pair = dataclasses.replace(a.sync.pair, born=True)
        a.refresh()
        self.assertFalse(a.birth_btn.winfo_manager())
        # not born, a world not registered: hidden
        a.sync.pair = dataclasses.replace(a.sync.pair, born=False)
        a.refresh()
        self.assertTrue(a.birth_btn.winfo_manager())
        a.cfg = dataclasses.replace(a.cfg, slave=config.World(a.cfg.slave.slot))
        a.refresh()
        self.assertFalse(a.birth_btn.winfo_manager())
        # no controller: no button, nothing else changes
        plain = self.auto_app(ready("master", D0), known((SHA_M, "master", D0), (SHA_S, "slave", D0)),
                              FakeTracker({"master": SHA_M, "slave": SHA_S}))
        self.assertIsNone(plain.birth_btn)
        plain._start_birth()
        self.assertFalse(plain._auto_running())

    def test_birth_refusals_shown_and_nothing_started(self):
        stop = "Il campionato di Frosinone ha squadre diverse nei due mondi.\nUn'altra riga."
        a = self.birth_app(pre=appsync.Preflight((), stop=stop))
        with mock.patch("tkinter.messagebox.showwarning") as box:
            a._start_birth()
        box.assert_not_called()                       # F-3 (D4/D10): the line, no box
        self.assertEqual(a.refusal_var.get(), "Passaggio rifiutato: " + stop)
        self.assertEqual(self.calls, ["birth_preflight"])
        self.assertEqual(self.sync.seen, [("birth_preflight", "master",
                                           {"master": SHA_M, "slave": SHA_S})])
        self.assertIn(stop, self.lines(a))
        self.assertEqual((self.sender.focused, self.sender.pressed, self.jobs), (0, [], []))
        self.assertFalse(os.path.exists(self.lock))
        self.assertFalse(a._auto_running())
        self.assertEqual(self.st(a.birth_btn), "disabled")    # F-3: off until the view changes
        # the menu not ready at the click: not even the preflight
        a.mon.status = loaded("master", D0)
        a.refresh()
        a._start_birth()
        self.assertEqual(self.calls, ["birth_preflight"])
        self.assertIn(app.AUTO_REFUSED, self.lines(a))

    def test_birth_start_is_logged(self):
        # 13/12 first run: the log had no line for the birth's start
        a = self.birth_app()
        a._start_birth()
        self.assertIn("Nascita della coppia: inizio (master slot 1, slave slot 2).", self.lines(a))

    def test_birth_chain_stage_order(self):
        a = self.birth_app()
        a._start_birth()
        self.assertTrue(a._auto_running())
        self.assertEqual(self.st(a.birth_btn), "disabled")
        self.assertEqual(self.st(a.restore_btn), "disabled")
        self.drive(a)
        self.assertEqual(self.calls, BIRTH_CALLS)
        self.assertEqual(self.sync.seen[1:], [
            ("begin_settle", "master"), ("do_settle", "master"),
            ("begin_settle", "slave"), ("do_settle", "slave"),
            ("do_write", "slave", frozenset()), ("do_verify", "slave", {"master": SHA_M, "slave": SHA_S}),
            ("do_write", "master", frozenset()), ("do_verify", "master", {"master": SHA_M, "slave": SHA_S})])
        # the switches go where the stages say, from settled worlds: no second save
        self.assertEqual(self.sw.starts, [
            ("start_reload", "master", True), ("start", "master", advisor.LOAD, False, True, True),
            ("start_reload", "slave", True), ("start_reload", "slave", True),
            ("start", "slave", advisor.LOAD, False, True, True), ("start_reload", "master", True)])
        self.assert_ended(a, autoswitch.DONE)
        # F-11 (stage 23, D16): «Passaggio automatico completato.» once, after the birth's own
        # last line (it came after each of the six runs, the last before the master's check)
        self.assertEqual(self.chain_lines(a)[-2:], [synctext.BIRTH_DONE, autoswitch.MSG_DONE])
        self.assertEqual(self.chain_lines(a).count(autoswitch.MSG_DONE), 1)
        self.assertEqual(self.chain_lines(a).count(synctext.RELOADING), 4)
        self.assertEqual(self.st(a.restore_btn), "normal")
        # the first settle answers "again": one more settle of the master
        a = self.birth_app(settles=[("again", [])], runs=8)
        a._start_birth()
        self.drive(a)
        self.assertEqual(self.calls, BIRTH_CALLS[:4] + ["begin_settle", "start_reload", "do_settle"]
                         + BIRTH_CALLS[4:])
        self.assert_ended(a, autoswitch.DONE)
        # a second "again" of the same world: the not_settled stop, no further key
        a = self.birth_app(settles=[("again", []), ("again", [])])
        a._start_birth()
        self.drive(a)
        self.assertEqual(self.calls, BIRTH_CALLS[:4] + ["begin_settle", "start_reload", "do_settle"])
        self.assertEqual(self.chain_lines(a)[-1],
                         synctext.blocked("not_settled", synctext.Names("", ""), ("AS Roma",)))
        self.assert_ended(a)

    def test_birth_failures_end_the_chain(self):
        # the block cannot be read at a settle: no reload run
        sync = BirthSync([], appsync.Preflight(syncchain.birth_plan("")), begin_ok=False)
        a = self.birth_app(sync=sync)
        sync.log = self.calls
        a._start_birth()
        self.assertEqual(self.calls, ["birth_preflight", "begin_settle"])
        self.assertIn(app.AUTO_READ_ERROR, self.lines(a))
        self.assertEqual(self.sw.starts, [])
        self.assert_ended(a)
        # the reload run of a settle fails: no check, no switch
        a = self.birth_app()
        self.sw.ticks = [(autoswitch.FOCUS, (), ""), (autoswitch.FAILED, (), autoswitch.MSG_SAVE_TIMEOUT)]
        a._start_birth()
        self.drive(a)
        self.assertEqual(self.calls, ["birth_preflight", "begin_settle", "start_reload"])
        self.assert_ended(a)
        # the born check finds differences: the chain ends on its line
        a = self.birth_app(borns=[("failed", ["ATTENZIONE: differiscono."])])
        a._start_birth()
        self.drive(a)
        self.assertEqual(self.calls, BIRTH_CALLS)
        self.assertEqual(self.chain_lines(a)[-1], "ATTENZIONE: differiscono.")
        self.assert_ended(a)
        # a failed write of the slave: nothing after it
        a = self.birth_app(writes=[("failed", [FAIL_TEXT])])
        a._start_birth()
        self.drive(a)
        self.assertEqual(self.calls, BIRTH_CALLS[:9])
        self.assert_ended(a)
        self.assertEqual(self.sender.pressed, [])
        # «Ferma» during a settle
        a = self.birth_app()
        a._start_birth()
        a._stop_auto()
        self.assertEqual(self.calls, ["birth_preflight", "begin_settle", "start_reload"])
        self.assert_ended(a)

    def test_birth_switch_follows_the_stage_not_the_dates(self):
        # the real engine: by the dates the master is the world to play, the stage
        # says the slave; the engine works with a LOAD towards the slave
        pre = appsync.Preflight((syncchain.Stage(syncchain.SWITCH, "slave"),))
        a = self.birth_app(pre=pre)
        a.switcher = autoswitch.Switcher(a.cfg)
        self.assertEqual(a._advice.kind, advisor.PLAY)
        a._start_birth()
        self.assertEqual(a.switcher.phase, autoswitch.FOCUS)
        self.cstep(a, autoswitch.FOCUS_WAIT)
        # not saved by this chain: it saves before leaving
        self.assertEqual(self.sender.pressed, ["right"])
        self.assertEqual(a.switcher.phase, autoswitch.SAVING)
        self.assertEqual(a._advice.kind, advisor.PLAY)
        self.assertIn(app.AUTO_STARTED_LOAD_SAVE, self.lines(a))
        a._stop_auto()
        self.assert_ended(a)

    def test_birth_switch_keeps_the_stops_of_the_engine(self):
        # M5: during a birth SWITCH only an advice the engine runs anyway becomes a LOAD
        pre = appsync.Preflight((syncchain.Stage(syncchain.SWITCH, "slave"),))
        a = self.birth_app(pre=pre)
        a._chain = syncchain.Chain(pre.stages)
        a._chain_birth = True
        for kind in (advisor.WAIT, advisor.LEARN):
            self.assertIn(kind, app._BIRTH_SWITCH_STOPS)
        for kind in (advisor.WAIT, advisor.LEARN, advisor.WAIT_COPY, advisor.BLOCKED,
                     advisor.WRONG_SLOT):
            with self.subTest(kind=kind):
                advice = advisor.Advice(kind, "testo", "master")
                self.assertEqual(a._engine_advice(advice), advice)
        for kind in (advisor.PLAY, advisor.SAVE, advisor.LOAD):
            with self.subTest(kind=kind):
                self.assertEqual(a._engine_advice(advisor.Advice(kind, "testo", "master")),
                                 advisor.Advice(advisor.LOAD, "testo", "slave"))
        # the stage cannot start on a WAIT or a LEARN advice
        for kind in (advisor.WAIT, advisor.LEARN):
            with self.subTest(blocker=kind):
                fail, _ = a._birth_switch_blocker(pre.stages[0], a._status,
                                                  advisor.Advice(kind, "testo", "slave"))
                self.assertTrue(fail)
        a._chain = None

    def test_birth_button_off_while_the_pair_file_is_broken(self):
        # stage 26 F-11: during the PAIR_BROKEN hold (coppia.json set aside or not readable)
        # «Fai nascere la coppia» was on; the pair it described is not known: off, as
        # «Esegui passaggio», until a restore or a new registration
        a = self.birth_app()
        self.assertEqual(self.st(a.birth_btn), "normal")
        a.sync.broken = True
        a.refresh()
        self.assertEqual(a.advice_var.get(), synctext.PAIR_BROKEN)
        self.assertEqual(self.st(a.birth_btn), "disabled")
        self.assertEqual(self.st(a.auto_btn), "disabled")
        a._start_birth()
        self.assertEqual(self.calls, [])                          # not even the preflight
        a.sync.broken = False
        a._refusal = None
        a.refresh()
        self.assertEqual(self.st(a.birth_btn), "normal")

    def test_birth_chain_shows_the_running_text(self):
        # stage 25 F-2: the birth chain showed the dates' advice («Carica lo slot 8 …» while it
        # loaded slot 9): while it runs the area says CHAIN_RUNNING, and logs no advice
        a = self.birth_app()
        a._start_birth()
        a.refresh()
        self.assertTrue(a._auto_running())
        self.assertEqual(a.advice_var.get(), synctext.CHAIN_RUNNING)
        logged = len(self.lines(a))
        for _ in range(3):
            self.cstep(a, 3.0)
            if a._auto_running():
                self.assertEqual(a.advice_var.get(), synctext.CHAIN_RUNNING)
        self.assertFalse([l for l in self.lines(a)[logged:] if l.startswith("Consiglio:")])
        self.drive(a)
        self.assert_ended(a, autoswitch.DONE)
        a.refresh()
        self.assertNotEqual(a.advice_var.get(), synctext.CHAIN_RUNNING)

    def test_birth_switch_loads_a_slot_not_yet_seen_saved(self):
        # stage 25 F-1: the slave's slot saved with the window closed is «non rilevata» (LEARN);
        # the birth's preflight checked its photograph, so the SWITCH towards it goes on while
        # that photograph still belongs to the file in the slot; any other LEARN still stops
        pre = appsync.Preflight((syncchain.Stage(syncchain.SWITCH, "slave"),))
        a = self.birth_app(pre=pre)
        a._chain = syncchain.Chain(pre.stages)
        a._chain_birth = True
        seen = []
        a.sync.photo_current = lambda role, sha: seen.append((role, sha)) or sha == SHA_S
        learn = advisor.Advice(advisor.LEARN, "Slot 9 non ancora rilevato: …", "slave")
        self.assertIsNone(a._birth_switch_blocker(pre.stages[0], a._status, learn))
        self.assertEqual(a._engine_advice(learn), advisor.Advice(advisor.LOAD, learn.text, "slave"))
        self.assertIn(("slave", SHA_S), seen)
        a.tracker.current["slave"] = "f" * 64                     # the file changed since
        fail, text = a._birth_switch_blocker(pre.stages[0], a._status, learn)
        self.assertTrue(fail)
        self.assertEqual(text, app.AUTO_ADVICE_CHANGED % learn.text)
        self.assertEqual(a._engine_advice(learn), learn)
        a.tracker.current["slave"] = SHA_S
        other = advisor.Advice(advisor.LEARN, "Slot 8 non ancora rilevato: …", "master")
        self.assertTrue(a._birth_switch_blocker(pre.stages[0], a._status, other)[0])
        self.assertEqual(a._engine_advice(other), other)
        a._chain_birth = False                                    # a plain chain: unchanged
        self.assertEqual(a._engine_advice(learn), learn)
        a._chain = None

    def test_a_write_with_nothing_to_write_keeps_the_world_settled(self):
        # M5: as Chain.saved_here, only a write that answered "ok" undoes the settle
        a = self.birth_app(writes=[("nothing", []), ("ok", ["dump m"])], runs=6)
        a._start_birth()
        self.drive(a)
        slave_switch = [s for s in self.sw.starts if s[0] == "start" and s[1] == "slave"]
        self.assertEqual(slave_switch, [("start", "slave", advisor.LOAD, False, True, True)])
        self.assert_ended(a, autoswitch.DONE)

    # -- ruling P17: no plain switch while the birth left something open ---------------
    def old_app(self, p):
        """By the dates the slave is behind: the old LOAD advice towards it, the
        old run startable; the controller's pair is `p` (not born)."""
        self.calls = []
        self.sync = BirthSync(self.calls, appsync.Preflight(()))
        self.sync.pair = p
        self.sw = ChainSwitcher(self.calls, RUN)
        self.lock = os.path.join(self.tmp.name, "auto.lock")
        return self.auto_app(ready("master", D0),
                             known((SHA_M, "master", D0), (SHA_S, "slave", D(2026, 8, 1))),
                             FakeTracker({"master": SHA_M, "slave": SHA_S}), switcher=self.sw,
                             sync=self.sync, lock_path=self.lock)

    def assert_held(self, a, text, birth="normal"):
        self.assertEqual((a._advice.kind, a._advice.role), (advisor.LOAD, "slave"))  # the dates
        self.assertEqual(a.advice_var.get(), text)
        self.assertIn("Consiglio: " + text, self.lines(a))
        self.assertEqual(self.st(a.auto_btn), "disabled")
        a._start_auto()
        self.assertEqual(self.calls, [])
        self.assertIn(app.AUTO_REFUSED, self.lines(a))
        self.assertEqual((self.sender.focused, self.sender.pressed, self.jobs), (0, [], []))
        self.assertFalse(os.path.exists(self.lock))
        self.assertFalse(a._auto_running())
        # the way to go on; stage 26 F-11: not for a broken pair file (its pair is not known)
        self.assertEqual(self.st(a.birth_btn), birth)

    def test_pending_birth_write_holds_the_plain_switch(self):
        pend = pair.Pending("slave", "birth_slave", "f" * 64, 1, 12, None)
        a = self.old_app(pair.Pair(pending=pend))
        self.assert_held(a, synctext.BIRTH_PENDING % ("slave", a.cfg.slave.slot))
        pend = pair.Pending("master", "birth_master", "f" * 64, 2, 12, None)
        a = self.old_app(pair.Pair(a=1, b=2, birth_stage="slave_done", pending=pend))
        self.assert_held(a, synctext.BIRTH_PENDING_HERE % "master")
        self.assertIn("«Fai nascere la coppia»", synctext.BIRTH_PENDING_HERE)

    def test_blocked_pair_not_born_holds_the_plain_switch(self):
        a = self.old_app(pair.Pair(blocked="write_failed",
                                   blocked_detail=appsync.encode_detail((2,))))
        self.assert_held(a, synctext.blocked("write_failed", synctext.Names("AS Roma", "Frosinone"),
                                             (2,)))
        a = self.old_app(pair.Pair(a=1, b=2, birth_stage="slave_done", blocked="birth_differs",
                                   blocked_detail=appsync.encode_detail((3,), 12)))
        self.assert_held(a, synctext.blocked("birth_differs", synctext.Names("AS Roma", "Frosinone"),
                                             (3,), 12))

    def test_slave_born_holds_the_plain_switch(self):
        a = self.old_app(pair.Pair(a=1, b=2, birth_stage="slave_done"))
        self.assert_held(a, synctext.BIRTH_FINISH % a.cfg.master.slot)
        # the state changes between the enable and the click: still no run
        a = self.old_app(pair.Pair())
        self.assertEqual(self.st(a.auto_btn), "normal")
        a.sync.pair = pair.Pair(a=1, b=2, birth_stage="slave_done")
        a._start_auto()
        self.assertEqual(self.calls, [])
        self.assertFalse(os.path.exists(self.lock))

    def test_broken_pair_file_holds_the_plain_switch(self):
        # M6: the controller found coppia.json broken: no plain run by the dates
        self.sync = None
        a = self.old_app(pair.Pair())
        a.sync.broken = True
        a.refresh()
        self.assert_held(a, synctext.PAIR_BROKEN, birth="disabled")

    def test_unreadable_pair_file_holds_with_its_own_text(self):
        # R30: coppia.json not readable now: the same hold, the text of the controller
        text = synctext.PAIR_UNREADABLE.format(detail="file in uso")
        self.sync = None
        a = self.old_app(pair.Pair())
        a.sync.broken, a.sync.unreadable, a.sync.hold = True, True, text
        a.refresh()
        self.assert_held(a, text, birth="disabled")

    def test_the_controller_notice_is_logged_once_at_start(self):
        class Noticed(BirthSync):
            notice = synctext.PAIR_BROKEN
            broken = True
        self.calls = []
        sync = Noticed(self.calls, appsync.Preflight(()))
        a = self.auto_app(ready("master", D0), known((SHA_M, "master", D0), (SHA_S, "slave", D0)),
                          FakeTracker({"master": SHA_M, "slave": SHA_S}), sync=sync)
        a.refresh()
        self.assertEqual([l for l in self.lines(a) if l == synctext.PAIR_BROKEN], [synctext.PAIR_BROKEN])

    def test_the_window_logs_the_digest_reset_once(self):
        # a real controller on a pair file written before `digest_unit`: the squad digest
        # is dropped and the window logs the reset line once, not again on later refreshes
        pair_path = os.path.join(self.tmp.name, "coppia.json")
        pair.save(pair.Pair(a=1, b=2, b_digest="ab" * 32), pair_path)
        with open(pair_path, encoding="utf-8") as f:
            raw = json.load(f)
        del raw["digest_unit"]
        with open(pair_path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        self.calls = []
        sync = appsync.SyncController(
            both_cfg(), pair_path=pair_path, written=pair.WrittenStore(os.path.join(self.tmp.name, "w")),
            snaps=object(), predumps=object(), backups=object(), mon=object(), game=object())
        self.assertIsNone(sync.pair.b_digest)
        a = self.auto_app(ready("master", D0), known((SHA_M, "master", D0), (SHA_S, "slave", D0)),
                          FakeTracker({"master": SHA_M, "slave": SHA_S}), sync=sync)
        expected = synctext.DIGEST_RESET.format(b=sync._names().b)
        self.assertEqual([l for l in self.lines(a) if l == expected], [expected])
        a.refresh()
        a.refresh()
        self.assertEqual([l for l in self.lines(a) if l == expected], [expected])

    def test_pair_never_touched_by_a_birth_keeps_the_old_run(self):
        a = self.old_app(pair.Pair())
        self.assertEqual(a.advice_var.get(), a._advice.text)
        self.assertEqual(self.st(a.auto_btn), "normal")
        a._start_auto()
        self.assertEqual(self.calls, ["start"])
        self.assertEqual(self.sw.starts, [("start", "master", advisor.LOAD, False, True, True)])
        self.assertIsNone(a._chain)

    def test_birth_resume_runs_the_pending_check_first(self):
        S = syncchain.Stage
        pre = appsync.Preflight((S(syncchain.VERIFY, "master"), S(syncchain.BORN, "master")))
        a = self.birth_app(pre=pre, verifies=[("ok", ["controllata m"])])
        a._start_birth()
        self.drive(a)
        self.assertEqual(self.calls, ["birth_preflight", "do_verify", "do_born"])
        self.assert_ended(a, autoswitch.DONE)


# -- Task 14-3: deals between the two clubs from the window -----------------------------------

WD = D(2026, 8, 1)                     # a day of the summer window
WINTER = D(2027, 1, 15)                # a day of the January window
AP_W, AP_W2, BP_W = 501, 502, 601      # two players of club A, one of club B
NAMES_W = synctext.Names("AS Roma", "Frosinone")      # both_cfg's registered clubs


def w_deal(number, kind, state="new", **kw):
    """A deal as the window's list shows it."""
    player = BP_W if kind in (deals_mod.SALE_BA, deals_mod.LOAN_BA) else AP_W
    fields = dict(number=number, kind=kind, date=WD, player=player, fee=1_000_000, state=state)
    if kind in deals_mod.LOANS:
        fields.update(months=6, loan_end=D(2026, 12, 31))
    fields.update(kw)
    return deals_mod.Deal(**fields)


def option_loan(number=1, kind=deals_mod.LOAN_AB, state="done"):
    """A loan with a buy option."""
    return w_deal(number, kind, state, option_fee=5_000_000, option_wage=1_000_000,
                  option_end=D(2028, 8, 31))


def off_line(function):
    return appsync.refusal_text(("kind_not_proven", (function,)), NAMES_W, 1, 2)


def no_real_box(test):
    """Any message box the test did not replace itself fails it: never a real window."""
    for name in ("showinfo", "showwarning", "showerror", "askyesno"):
        patcher = mock.patch("tkinter.messagebox." + name,
                             side_effect=AssertionError("a real message box: " + name))
        patcher.start()
        test.addCleanup(patcher.stop)


class DealSwitcher(FakeSwitcher):
    """FakeSwitcher with the engine's start rules: no run on a stop."""
    can_start = ChainSwitcher.can_start
    can_start_reload = ChainSwitcher.can_start_reload


class DealSync(FakeSync):
    """The deal side of the controller as the window sees it (the API of Task 14-2 and the
    two read-only checks of 14-3); every call is recorded, the answers set by the test."""
    CHOICES = {"a": [(AP_W, "Mario Rossi"), (AP_W2, "Luca Bianchi")], "b": [(BP_W, "John Smith")]}

    def __init__(self, deals_=(), pending=None, view=None):
        super().__init__(view)
        self.pair = pair.Pair(a=1, b=2, born=True, born_on=WD, deals=tuple(deals_),
                              next_deal=len(deals_) + 1, pending=pending)
        self.unsaved = ""
        self.form_lines, self.check_lines, self.option_lines = [], [], {}
        self.preview = None
        self.answers = {}            # record_deal / record_option / cancel_deal: (result, lines) or raise
        self.refused = ""            # restore_check's line
        self.restored_lines = []

    def _act(self, name, *args):
        self.calls.append((name,) + args)
        got = self.answers.get(name, ("ok", ["%s fatto" % name]))
        if isinstance(got, BaseException):
            raise got
        return got

    def retry_save(self):
        self.calls.append(("retry_save",))
        return self.unsaved

    def _failed(self, e):
        return "Non riuscito: %s" % e

    def deal_choices(self, status):
        self.calls.append(("deal_choices",))
        return {k: list(v) for k, v in self.CHOICES.items()}

    def deal_form_refusals(self, status, current):
        self.calls.append(("deal_form_refusals",))
        return list(self.form_lines)

    def deal_check(self, form, status, current):
        self.calls.append(("deal_check", form))
        return list(self.check_lines)

    def option_end_preview(self, form, status):
        self.calls.append(("option_end_preview", form))
        return self.preview

    def option_check(self, number, status, current):
        self.calls.append(("option_check", number))
        return list(self.option_lines.get(number, []))

    def record_deal(self, form, status, current):
        return self._act("record_deal", form)

    def record_option(self, number, status, current):
        return self._act("record_option", number)

    def cancel_deal(self, number):
        return self._act("cancel_deal", number)

    def restore_check(self, version, role=None):
        self.calls.append(("restore_check", version, role))
        return self.refused

    def restored(self, version=None, partial=False, role=None):
        self.calls.append(("restored", version, partial, role))
        return list(self.restored_lines)


class DealWindowTest(unittest.TestCase):
    """Task 14-3: «Affare tra i due club» and its window (R64 OPEN-11, R42, R43, R51, R54)."""
    def setUp(self):
        SwitchPanelTest.setUp(self)
        no_real_box(self)

    make = SwitchPanelTest.make
    logs = SwitchPanelTest.logs
    wrong_slot_app = SwitchPanelTest.wrong_slot_app
    recover = SwitchPanelTest.recover
    # (date, kind, player, months) -> the function of the game's offer it is
    CHOICES = {
        (WD, "sale", AP_W, None): "sale_ab", (WD, "sale", BP_W, None): "sale_ba",
        (WD, "swap", AP_W, None): "swap",
        (WD, "loan", AP_W, 6): "loan_ab_1231", (WD, "loan", AP_W, 12): "loan_ab_0630",
        (WD, "loan", BP_W, 6): "loan_ba_1231", (WD, "loan", BP_W, 12): "loan_ba_0630",
        (WINTER, "loan", AP_W, 6): "loan_ab_0630", (WINTER, "loan", AP_W, 12): "loan_ab_jan_1y",
        (WINTER, "loan", BP_W, 12): "loan_ba_jan_1y",
    }

    def deal_app(self, sync=None, status=None, date=WD):
        self.sync = sync if sync is not None else DealSync()
        st = known((SHA_M, "master", date), (SHA_S, "slave", date))
        a = self.make(status or loaded("master", date), st, FakeTracker({"master": SHA_M, "slave": SHA_S}),
                      sync=self.sync, switcher=DealSwitcher([]), sender=FakeSender())
        a.refresh()
        return a

    def opened(self, sync=None, **kw):
        a = self.deal_app(sync, **kw)
        a._open_deals()
        self.assertIsNotNone(a.deal_win)
        return a, a.deal_win

    def lines(self, a):
        return [line.split("  ", 1)[1] for line in a.log_list.get(0, "end")]

    def called(self, *names):
        return [c for c in self.sync.calls if c[0] in names]

    @staticmethod
    def off(widget):
        return widget.instate(["disabled"])

    @staticmethod
    def fill(w, kind, player, months=None, other=BP_W, option=False):
        """A whole form of `kind`, every field valid, the terms at «No»; then its check."""
        w.kind_var.set(kind)
        w.player_var.set(w.player_text(player))
        w.fee_var.set("-5.000.000" if kind == "swap" else "10.000.000")
        if kind in ("sale", "swap"):
            w.wage_var.set("1000000")
            w.years_var.set("3")
        if kind == "swap":
            w.other_var.set(w.player_text(other))
            w.other_wage_var.set("2000000")
            w.other_years_var.set("2")
        if kind == "loan":
            w.months_var.set(str(months))
            w.option_var.set(option)
            if option:
                w.option_fee_var.set("5000000")
                w.option_wage_var.set("1000000")
                w.option_years_var.set("1")
        w.check_now()

    # -- the button and the window (R64 OPEN-11) -----------------------------------------
    def test_button_follows_common_refusals(self):
        a = self.deal_app()
        self.assertEqual(a.deal_btn.cget("text"), "Affare tra i due club")
        self.assertFalse(self.off(a.deal_btn))
        a._open_deals()
        w = a.deal_win
        self.assertEqual(w.top.title(), "Affari tra i due club")
        self.assertNotEqual(w.list_frame.winfo_manager(), "")
        self.assertNotEqual(w.form_frame.winfo_manager(), "")
        self.assertEqual(w.refusal_label.winfo_manager(), "")
        # the reasons against any deal take the form's place; the list stays
        lines = [synctext.deal_refusal("dates_differ", NAMES_W), synctext.deal_refusal("window_closed", NAMES_W)]
        self.sync.form_lines = lines
        w.refresh(force=True)
        self.assertEqual(w.form_frame.winfo_manager(), "")
        self.assertNotEqual(w.refusal_label.winfo_manager(), "")
        self.assertEqual(w.refusal_var.get(), "\n".join(lines))
        self.assertNotEqual(w.list_frame.winfo_manager(), "")
        self.sync.form_lines = []
        w.refresh(force=True)
        self.assertNotEqual(w.form_frame.winfo_manager(), "")
        self.assertEqual(w.refusal_label.winfo_manager(), "")
        # a second press brings the same window forward
        a._open_deals()
        self.assertIs(a.deal_win, w)
        # the button: a born pair, the master loaded, no run or chain, no restore
        for name, kw in {"slave loaded": dict(status=loaded("slave", WD)),
                         "nothing loaded": dict(status=monitor.Status(monitor.NO_GAME))}.items():
            with self.subTest(name):
                b = self.deal_app(**kw)
                self.assertTrue(self.off(b.deal_btn))
                b._open_deals()
                self.assertIsNone(b.deal_win)
        not_born = DealSync()
        not_born.pair = dataclasses.replace(not_born.pair, born=False)
        b = self.deal_app(not_born)
        self.assertTrue(self.off(b.deal_btn))
        b._open_deals()
        self.assertIsNone(b.deal_win)
        b = self.deal_app()
        b._restoring = True
        b._update_auto_buttons()
        self.assertTrue(self.off(b.deal_btn))
        b._restoring = False
        b._chain = object()
        b._update_auto_buttons()
        self.assertTrue(self.off(b.deal_btn))
        b._open_deals()
        self.assertIsNone(b.deal_win)
        b._chain = None
        b._update_auto_buttons()
        self.assertFalse(self.off(b.deal_btn))

    def test_the_window_follows_the_pair(self):
        """The list is the pair's at every refresh; the form area is computed again when the
        pair, the loaded world or the slot files change."""
        a, w = self.opened()
        self.assertEqual(w.deal_list.size(), 0)
        n = len(self.called("deal_form_refusals"))
        a.refresh()
        self.assertEqual(len(self.called("deal_form_refusals")), n)        # nothing changed
        self.sync.pair = dataclasses.replace(self.sync.pair, deals=(w_deal(1, deals_mod.SALE_AB),))
        self.sync.form_lines = [synctext.deal_refusal("pair_busy", NAMES_W)]
        a.refresh()
        self.assertEqual(w.deal_list.get(0, "end"),
                         ("n. 1 Cessione da AS Roma a Frosinone, Mario Rossi: registrato",))
        self.assertEqual(w.form_frame.winfo_manager(), "")
        a.mon.status = loaded("slave", WD)
        a.refresh()
        self.assertEqual(len(self.called("deal_form_refusals")), n + 2)
        # a change waits for its check; the window destroyed (with DualML's) takes it along
        w.fee_var.set("1")
        self.assertIsNotNone(w._job)
        w.top.destroy()
        self.assertIsNone(w._job)
        # closed: the window is gone, the next press opens a new one
        w.close()
        self.assertIsNone(a.deal_win)
        a.refresh()

    # -- everything off (R42) ------------------------------------------------------------
    def test_dialog_offers_every_function_greyed_when_off(self):
        self.assertEqual((proven.DEAL_KINDS, proven.DEAL_TERMS), (frozenset(), frozenset()))
        a, w = self.opened()
        self.assertEqual(set(w.function_labels), set(deals_mod.FUNCTIONS))
        for f in deals_mod.FUNCTIONS:
            with self.subTest(function=f):
                self.assertTrue(self.off(w.function_labels[f]))
                self.assertEqual(w.function_labels[f].cget("text"), off_line(f))
        for kind, label in (("sale", "Cessione"), ("swap", "Scambio"), ("loan", "Prestito")):
            self.assertEqual(w.kind_btns[kind].cget("text"), label)
            self.assertTrue(self.off(w.kind_btns[kind]))
        for t in deals_mod.TERMS:
            with self.subTest(term=t):
                self.assertEqual(w.term_vars[t].get(), "No")
                self.assertTrue(self.off(w.term_boxes[t]))
                self.assertTrue(self.off(w.term_entries[t]))
                self.assertEqual(w.term_labels[t].cget("text"),
                                 appsync.refusal_text(("term_not_proven", (t,)), NAMES_W, 1, 2))
        self.assertTrue(self.off(w.confirm_btn))
        self.assertEqual(w.confirm_btn.cget("text"), "Conferma")
        # a function and a term switched on are offered; the others stay greyed
        with mock.patch.object(proven, "DEAL_KINDS", frozenset({"sale_ab"})), \
                mock.patch.object(proven, "DEAL_TERMS", frozenset({"bonus_win"})):
            w.refresh(force=True)
            self.assertFalse(self.off(w.function_labels["sale_ab"]))
            self.assertEqual(w.function_labels["sale_ab"].cget("text"), "Cessione da AS Roma a Frosinone")
            self.assertTrue(self.off(w.function_labels["sale_ba"]))
            self.assertEqual([k for k in ("sale", "swap", "loan") if not self.off(w.kind_btns[k])], ["sale"])
            self.assertFalse(self.off(w.term_boxes["bonus_win"]))
            self.assertEqual(w.term_labels["bonus_win"].cget("text"), "")
            self.assertTrue(self.off(w.term_entries["bonus_win"]))          # at «No»
            w.term_vars["bonus_win"].set("Sì")
            self.assertFalse(self.off(w.term_entries["bonus_win"]))
            self.assertTrue(self.off(w.term_boxes["solidarity"]))
        w.refresh(force=True)
        self.assertTrue(self.off(w.function_labels["sale_ab"]))

    def test_everything_off_window_offers_no_deal(self):
        """Point 1: every choice greyed, «Conferma» off, nothing recorded from the window, also
        when the controller would let it be recorded: only `proven.DEAL_KINDS` turns a
        function on (a test that fails if anything else ever does)."""
        seen = set()
        for (date, kind, player, months), function in self.CHOICES.items():
            with self.subTest(function=function, date=date):
                a, w = self.opened(date=date)
                self.sync.check_lines = []                      # the controller says "go"
                self.fill(w, kind, player, months)
                self.assertTrue(self.off(w.confirm_btn))
                self.assertEqual(w.check_var.get(), off_line(function))
                w._confirm()                                   # pressed although greyed
                self.assertEqual(self.called("record_deal", "deal_check"), [])
                self.assertEqual(w.form_msg_var.get(), off_line(function))
                self.assertEqual(self.lines(a).count(off_line(function)), 1)
                seen.add(function)
                # the same choice with its function on: «Conferma» on, the press records
                with mock.patch.object(proven, "DEAL_KINDS", frozenset({function})):
                    w.check_now()
                    self.assertFalse(self.off(w.confirm_btn))
                    w._confirm()
                self.assertEqual(len(self.called("record_deal")), 1)
        self.assertEqual(seen, set(deals_mod.FUNCTIONS) - {"option_owner_a", "option_owner_b"})

    def test_one_function_on_alone_enables_only_that_one(self):
        """R75 (2): the on-game checks turn on one function at a time. With F alone on, every
        other choice stays greyed with its line, «Conferma» off, and its press records nothing,
        whatever the controller says."""
        form_functions = sorted(set(self.CHOICES.values()))
        for date in (WD, WINTER):
            choices = [(key, g) for key, g in self.CHOICES.items() if key[0] == date]
            a, w = self.opened(date=date)
            for f in form_functions:
                with mock.patch.object(proven, "DEAL_KINDS", frozenset({f})):
                    w.refresh(force=True)
                    for (_d, kind, player, months), g in choices:
                        with self.subTest(on=f, choice=g, date=date):
                            before = len(self.called("record_deal"))
                            self.fill(w, kind, player, months)
                            self.assertEqual(self.off(w.confirm_btn), g != f)
                            if g != f:
                                self.assertEqual(w.check_var.get(), off_line(g))
                            w._confirm()
                            self.assertEqual(len(self.called("record_deal")), before + (g == f))
                            w._clear_form()
            recorded = [c[1] for c in self.called("record_deal")]
            self.assertEqual(len(recorded), len(choices))          # each choice once, by its own function

    def test_no_deal_during_a_run(self):
        """m-1: «Conferma» pressed while a chain goes on records nothing."""
        a, w = self.opened()
        with mock.patch.object(proven, "DEAL_KINDS", frozenset({"sale_ab"})):
            self.fill(w, "sale", AP_W)
            self.assertFalse(self.off(w.confirm_btn))
            a._chain = object()
            w._confirm()
            a._restoring, a._chain = True, None
            w._confirm()
            a._restoring = False
        self.assertEqual(self.called("record_deal"), [])

    def test_money_fields_name_the_yen_and_echo_the_amount(self):
        """R75 (1): yen as the game shows them, named in the label; the amount read is echoed
        next to its field as the game writes it."""
        a, w = self.opened()
        for field in ("fee", "wage", "other_wage", "option_fee", "option_wage"):
            self.assertEqual(w.field_labels[field].cget("text"),
                             synctext.money_label(synctext.DEAL_FIELD_LABELS[field]))
        for t in ("release_fee", "bonus_appearance", "bonus_win", "bonus_clean_sheet"):
            self.assertEqual(w.term_name_labels[t].cget("text"), synctext.money_label(synctext.term_name(t)))
        self.assertEqual(w.term_name_labels["solidarity"].cget("text"), "Solidarietà")   # a percent
        self.assertNotIn("solidarity", w.echo_vars)
        self.fill(w, "swap", AP_W)
        self.assertEqual((w.echo_vars["fee"].get(), w.echo_vars["wage"].get(), w.echo_vars["other_wage"].get()),
                         ("= -¥5.000.000", "= ¥1.000.000", "= ¥2.000.000"))
        for typed, echo in (("46", "= ¥46"), ("46.012.500", "= ¥46.012.500"), ("46 012 500", "= ¥46.012.500"),
                            ("dieci", ""), ("", "")):
            with self.subTest(typed=typed):
                w.wage_var.set(typed)
                self.assertEqual(w.echo_vars["wage"].get(), echo)
        w.term_value_vars["bonus_win"].set("50000")
        self.assertEqual(w.echo_vars["bonus_win"].get(), "= ¥50.000")

    def test_everything_off_a_term_off_keeps_conferma_off(self):
        a, w = self.opened()
        with mock.patch.object(proven, "DEAL_KINDS", frozenset({"sale_ab"})):
            self.fill(w, "sale", AP_W)
            self.assertFalse(self.off(w.confirm_btn))
            for t in deals_mod.TERMS:
                with self.subTest(term=t):
                    w.term_vars[t].set("Sì")
                    w.term_value_vars[t].set("5")
                    w.check_now()
                    line = appsync.refusal_text(("term_not_proven", (t,)), NAMES_W, 1, 2)
                    self.assertTrue(self.off(w.confirm_btn))
                    self.assertEqual(w.check_var.get(), line)
                    w._confirm()
                    self.assertEqual(self.called("record_deal"), [])
                    w.term_vars[t].set("No")
            w.check_now()
            self.assertFalse(self.off(w.confirm_btn))

    def test_everything_off_prova_affari_has_no_way_in_from_the_window(self):
        import inspect
        src = inspect.getsource(app)
        for token in ("prova_affari", "prova-affari", "PROBED_DEALS", "PROVA_AFFARI", "syncstep"):
            self.assertNotIn(token, src)
        # the window's calls take no switch: the controller reads `proven.DEAL_KINDS` itself
        params = inspect.signature(appsync.SyncController.record_deal).parameters
        self.assertEqual(list(params), ["self", "form", "status", "current"])

    def test_everything_off_a_new_deal_stops_the_press(self):
        """Point 5: the controller's stop of a `new` deal whose function is off is the
        advice's stop; «Esegui passaggio» starts nothing."""
        n = synctext.Names("AS Roma", "Frosinone")
        stop = synctext.deal_not_proven_step(1, "sale_ab", n)
        sync = DealSync((w_deal(1, deals_mod.SALE_AB),), view=advisor.SyncView(blocked=stop))
        a = self.deal_app(sync)
        self.assertEqual((a._advice.kind, a.advice_var.get()), (advisor.BLOCKED, stop))
        self.assertTrue(self.off(a.auto_btn))
        a._start_auto()
        self.assertEqual(self.lines(a)[-1], app.AUTO_REFUSED)
        self.assertIsNone(a._chain)

    def test_everything_off_a_written_deal_is_delivered(self):
        """Point 6: the window adds no switch to the press that delivers a written deal."""
        sync = DealSync((w_deal(1, deals_mod.SALE_AB, "master_written"),),
                        view=advisor.SyncView(world="slave", text="x", step_needed=True))
        a = self.deal_app(sync, status=loaded("slave", WD))
        self.assertEqual(a._advice.kind, advisor.SYNC)
        self.assertTrue(a._can_start_sync(a._status, a._advice))

    def test_everything_off_cancel_works(self):
        """Point 7."""
        a, w = self.opened(DealSync((w_deal(1, deals_mod.SALE_AB),)))
        w.select(0)
        self.assertFalse(self.off(w.cancel_btn))
        w._cancel()
        self.assertEqual(self.called("cancel_deal"), [("cancel_deal", 1)])

    # -- the list -------------------------------------------------------------------------
    def test_cancel_button_only_for_a_new_deal_without_pending(self):
        deals_ = (w_deal(1, deals_mod.SALE_AB), w_deal(2, deals_mod.SALE_BA, "master_written"),
                  option_loan(3), w_deal(4, deals_mod.SWAP, "done", other_player=BP_W))
        a, w = self.opened(DealSync(deals_))
        self.assertEqual(w.deal_list.get(0, "end"), (
            "n. 1 Cessione da AS Roma a Frosinone, Mario Rossi: registrato",
            "n. 2 Cessione da Frosinone a AS Roma, John Smith: scritto nella master",
            "n. 3 Prestito da AS Roma a Frosinone fino al 31/12, Mario Rossi: fatto",
            "n. 4 Scambio con conguaglio, Mario Rossi: fatto"))
        self.assertTrue(self.off(w.cancel_btn))                          # nothing selected
        for i, can in enumerate((True, False, False, False)):
            with self.subTest(deal=i + 1):
                w.select(i)
                self.assertEqual(self.off(w.cancel_btn), not can)
        pend = pair.Pending("master", "deal", "x" * 64, 1, 12, None)
        self.sync.pair = dataclasses.replace(self.sync.pair, pending=pend)   # a write to check
        a.refresh()
        w.select(0)
        self.assertTrue(self.off(w.cancel_btn))
        self.sync.pair = dataclasses.replace(self.sync.pair, pending=None)
        a.refresh()
        a._chain = object()                                               # a chain goes on
        w.refresh(force=True)
        w.select(0)
        self.assertTrue(self.off(w.cancel_btn))
        w._cancel()
        self.assertEqual(self.called("cancel_deal"), [])
        a._chain = None
        w.refresh(force=True)
        w.select(0)
        self.assertFalse(self.off(w.cancel_btn))
        # the press: the controller's line in the window and once in the Registro
        cancelled = synctext.deal_event("deal_cancelled", 1, None, NAMES_W)
        self.sync.answers["cancel_deal"] = ("ok", [cancelled])
        w._cancel()
        self.assertEqual(self.called("cancel_deal"), [("cancel_deal", 1)])
        self.assertEqual(w.list_msg_var.get(), cancelled)
        self.assertEqual(self.lines(a).count(cancelled), 1)
        # a refusal of the controller is told the same way
        refused = synctext.cancel_refusal("cancel_not_new", 2)
        self.sync.answers["cancel_deal"] = ("failed", [refused])
        w.select(1)
        w._cancel()
        self.assertEqual((w.list_msg_var.get(), self.lines(a).count(refused)), (refused, 1))

    def test_exercise_button_follows_r51(self):
        deals_ = (option_loan(1), w_deal(2, deals_mod.LOAN_BA, "done"), w_deal(3, deals_mod.SALE_AB),
                  option_loan(4, deals_mod.LOAN_BA, "exercised"), option_loan(5, deals_mod.LOAN_BA),
                  w_deal(6, deals_mod.OPTION, of_deal=5, player=BP_W), option_loan(7, deals_mod.LOAN_BA))
        a, w = self.opened(DealSync(deals_))
        no_option = appsync.refusal_text(("no_option", ()), NAMES_W, 1, 2)
        self.sync.option_lines = {1: [], 7: []}               # the controller would say "go"
        w.select(0)
        self.assertTrue(self.off(w.exercise_btn))             # everything off
        self.assertEqual(w.list_var.get(), off_line("option_owner_a"))
        w.select(6)
        self.assertEqual(w.list_var.get(), off_line("option_owner_b"))
        self.assertEqual(self.called("option_check"), [])
        with mock.patch.object(proven, "DEAL_KINDS", frozenset({"option_owner_a", "option_owner_b"})):
            w.select(0)
            self.assertFalse(self.off(w.exercise_btn))
            self.assertEqual(w.list_var.get(), "")
            self.assertEqual(self.called("option_check"), [("option_check", 1)])
            busy = synctext.deal_refusal("pair_busy", NAMES_W)
            self.sync.option_lines[1] = [busy]
            w.select(0)
            self.assertTrue(self.off(w.exercise_btn))
            self.assertEqual(w.list_var.get(), busy)
            for i, line in ((1, no_option), (2, ""), (3, no_option), (4, no_option), (5, "")):
                with self.subTest(deal=i + 1):
                    w.select(i)
                    self.assertTrue(self.off(w.exercise_btn))
                    self.assertEqual(w.list_var.get(), line)
            self.assertEqual([c[1] for c in self.called("option_check")], [1, 1])
            w.select(6)
            self.assertFalse(self.off(w.exercise_btn))
            a._chain = object()                                  # no exercise while a chain goes on
            w.refresh(force=True)
            w.select(6)
            self.assertTrue(self.off(w.exercise_btn))
            a._chain = None
            w.refresh(force=True)
            w.select(6)
            recorded = [synctext.DEAL_RECORDED, "Affare n. 8: Riscatto di un giocatore prestato da Frosinone, John Smith."]
            self.sync.answers["record_option"] = ("ok", recorded)
            w._exercise()
        self.assertEqual(self.called("record_option"), [("record_option", 7)])
        self.assertEqual(w.list_msg_var.get(), "\n".join(recorded))
        for line in recorded:
            self.assertEqual(self.lines(a).count(line), 1)

    def test_everything_off_exercise_refuses_kind_not_proven(self):
        """Point 3: pressed although greyed, «Esercita il riscatto» refuses `kind_not_proven`
        and records nothing, whatever the controller would say."""
        a, w = self.opened(DealSync((option_loan(1), option_loan(2, deals_mod.LOAN_BA))))
        self.sync.option_lines = {1: [], 2: []}
        for i, function in ((0, "option_owner_a"), (1, "option_owner_b")):
            with self.subTest(function=function):
                w.select(i)
                w._exercise()
                self.assertEqual(w.list_msg_var.get(), off_line(function))
                self.assertEqual(self.lines(a).count(off_line(function)), 1)
        self.assertEqual(self.called("record_option", "option_check"), [])

    # -- the form ------------------------------------------------------------------------
    def test_conferma_follows_deal_check(self):
        a, w = self.opened()
        with mock.patch.object(proven, "DEAL_KINDS", frozenset({"sale_ab", "swap"})):
            self.fill(w, "sale", AP_W)
            self.assertFalse(self.off(w.confirm_btn))
            self.assertEqual(self.called("deal_check")[-1][1],
                             appsync.DealForm("sale", AP_W, fee=10_000_000, wage=1_000_000, contract_years=3))
            busy = synctext.deal_refusal("pair_busy", NAMES_W)
            self.sync.check_lines = [busy]
            w.check_now()
            self.assertTrue(self.off(w.confirm_btn))
            self.assertEqual(w.check_var.get(), busy)
            # a field left empty or unreadable: «Conferma» off whatever the controller says
            self.sync.check_lines = []
            for value in ("", "1.5", "dieci", "-3"):
                with self.subTest(fee=value):
                    w.fee_var.set(value)
                    w.check_now()
                    self.assertTrue(self.off(w.confirm_btn))
                    self.assertIsNone(self.called("deal_check")[-1][1].fee)
            w.fee_var.set("10 000 000")
            w.check_now()
            self.assertFalse(self.off(w.confirm_btn))
            # a swap: the other player and the cash paid by club B (negative)
            self.fill(w, "swap", AP_W)
            self.assertEqual(self.called("deal_check")[-1][1],
                             appsync.DealForm("swap", AP_W, other_player=BP_W, fee=-5_000_000, wage=1_000_000,
                                              contract_years=3, other_wage=2_000_000, other_contract_years=2))
            self.assertFalse(self.off(w.confirm_btn))
            recorded = [synctext.DEAL_RECORDED, "Affare n. 1: Scambio con conguaglio, Mario Rossi."]
            self.sync.answers["record_deal"] = ("ok", recorded)
            self.sync.form_lines = [busy]                     # the deal recorded: the pair is busy
            w._confirm()
        self.assertEqual(self.called("record_deal")[0][1].kind, "swap")
        self.assertEqual(w.form_msg_var.get(), "\n".join(recorded))
        for line in recorded:
            self.assertEqual(self.lines(a).count(line), 1)
        self.assertEqual(w.kind_var.get(), "")                # the form is closed and emptied
        self.assertEqual(w.form_frame.winfo_manager(), "")
        self.assertEqual(w.refusal_var.get(), busy)
        # a refusal of the controller at the press: told, the form kept
        self.sync.form_lines = []
        w.refresh(force=True)
        with mock.patch.object(proven, "DEAL_KINDS", frozenset({"sale_ab"})):
            self.fill(w, "sale", AP_W)
            self.sync.answers["record_deal"] = ("failed", [busy])
            w._confirm()
        self.assertEqual((w.form_msg_var.get(), w.kind_var.get()), (busy, "sale"))

    def test_a_term_at_si_without_a_value_is_never_no(self):
        """A term switched on and set to «Sì» with an empty or unreadable value is sent as
        its text (the controller refuses it), never as «No»; «Conferma» stays off."""
        a, w = self.opened()
        with mock.patch.object(proven, "DEAL_KINDS", frozenset({"sale_ab"})), \
                mock.patch.object(proven, "DEAL_TERMS", frozenset({"bonus_win"})):
            w.refresh(force=True)
            self.fill(w, "sale", AP_W)
            w.term_vars["bonus_win"].set("Sì")
            for text in ("", "tanti", "1.5"):
                with self.subTest(value=text):
                    w.term_value_vars["bonus_win"].set(text)
                    w.check_now()
                    self.assertEqual(self.called("deal_check")[-1][1].bonus_win, text)
                    self.assertTrue(self.off(w.confirm_btn))
            w.term_value_vars["bonus_win"].set("50.000")
            w.check_now()
            self.assertEqual(self.called("deal_check")[-1][1].bonus_win, 50_000)
            self.assertFalse(self.off(w.confirm_btn))

    def test_conferma_needs_the_function(self):
        """A choice whose function cannot be told (a loan with no length) is never recorded,
        every function on and the controller saying "go"."""
        a, w = self.opened()
        with mock.patch.object(proven, "DEAL_KINDS", frozenset(deals_mod.FUNCTIONS)):
            self.fill(w, "loan", AP_W, 6)
            self.assertFalse(self.off(w.confirm_btn))
            w.months_var.set("")
            w.check_now()
            self.assertTrue(self.off(w.confirm_btn))
            w._confirm()
        self.assertEqual(self.called("record_deal"), [])

    def test_option_end_preview_under_the_field(self):
        a, w = self.opened()
        self.assertEqual(w.option_years_box.cget("values"), ("1", "2", "3", "4", "5"))
        self.sync.preview = D(2028, 8, 31)
        self.fill(w, "loan", AP_W, 12, option=True)
        self.assertEqual(w.preview_var.get(), synctext.option_end_shown(D(2028, 8, 31)))
        form = self.called("option_end_preview")[-1][1]
        self.assertEqual((form.kind, form.months, form.option_fee, form.option_wage, form.option_contract_years),
                         ("loan", 12, 5_000_000, 1_000_000, 1))
        self.sync.preview = None
        w.option_years_var.set("")
        w.check_now()
        self.assertEqual(w.preview_var.get(), "")
        before = len(self.called("option_end_preview"))
        w.option_var.set(False)                              # no option: no line, nothing asked
        w.check_now()
        self.assertEqual(w.preview_var.get(), "")
        self.assertEqual(len(self.called("option_end_preview")), before)

    # -- F-5 and the controller's errors ----------------------------------------------------
    def test_deal_actions_refuse_while_the_pair_file_is_not_written(self):
        sync = DealSync((w_deal(1, deals_mod.SALE_AB), option_loan(2)))
        sync.option_lines = {2: []}
        a, w = self.opened(sync)
        with mock.patch.object(proven, "DEAL_KINDS", frozenset(deals_mod.FUNCTIONS)):
            self.fill(w, "sale", AP_W)
            sync.unsaved = "coppia.json non scritto (prova)"
            w._confirm()
            w.select(0)
            w._cancel()
            w.select(1)
            w._exercise()
        self.assertEqual(self.called("record_deal", "cancel_deal", "record_option"), [])
        self.assertEqual((w.form_msg_var.get(), w.list_msg_var.get()), (sync.unsaved, sync.unsaved))
        self.assertGreaterEqual(self.lines(a).count(sync.unsaved), 3)

    def test_controller_errors_are_told_through_failed(self):
        sync = DealSync((w_deal(1, deals_mod.SALE_AB), option_loan(2)))
        sync.option_lines = {2: []}
        for name in ("record_deal", "cancel_deal", "record_option"):
            sync.answers[name] = OSError("disco")
        a, w = self.opened(sync)
        with mock.patch.object(proven, "DEAL_KINDS", frozenset(deals_mod.FUNCTIONS)):
            self.fill(w, "sale", AP_W)
            w._confirm()
            w.select(0)
            w._cancel()
            w.select(1)
            w._exercise()
        self.assertEqual(self.lines(a).count("Non riuscito: disco"), 3)
        self.assertEqual(w.form_msg_var.get(), "Non riuscito: disco")

    # -- the restores (R54, F-5, R71 (4)) ---------------------------------------------------
    def test_recover_slot_refused_across_a_deal_touches_nothing(self):
        sync = DealSync()
        refused = synctext.recover_deal_refused(7, (3,))
        sync.refused = refused
        store = PanelStore(7)
        a = self.wrong_slot_app(store=store, sync=sync)
        ask, shown = self.recover(a)
        ask.assert_not_called()                            # refused before the question
        self.assertEqual(store.restored, [])
        self.assertEqual(shown, [refused])
        self.assertIn(refused, self.logs(a))
        self.assertEqual([c for c in sync.calls if c[0] in ("restore_check", "restored")],
                         [("restore_check", 7, "slave")])
        self.assertFalse(a.watcher.marked)
        # nothing refuses: the slot is restored and the pair told which world it was
        sync.refused = ""
        sync.calls.clear()
        self.recover(a)
        self.assertEqual(store.restored, [(7, False, ("ML00000001",))])
        self.assertEqual([c for c in sync.calls if c[0] in ("restore_check", "restored")],
                         [("restore_check", 7, "slave"), ("restore_check", 7, "slave"),
                          ("restored", 7, True, "slave")])
        # m-5: the pair file held for this run (R30) refuses first, before the question too
        sync.calls.clear()
        sync.broken, sync.unreadable, sync.hold = True, True, "coppia.json non leggibile (prova)"
        ask, shown = self.recover(a)
        ask.assert_not_called()
        self.assertEqual(shown, [sync.hold])
        self.assertEqual([c for c in sync.calls if c[0] in ("restore_check", "restored")], [])
        self.assertEqual(len(store.restored), 1)

    def test_recover_slot_refused_by_the_real_controller(self):
        # review B m-7: the window reaches the REAL controller's `restore_check` (not a fake
        # behind its `getattr`): «Recupera slot» of the slave from copy 7, the safety copy of a
        # restore that dropped a loan (R76, B-I-1), refused before the question, nothing touched
        path = os.path.join(self.tmp.name, "coppia.json")
        loan = option_loan(1, state="done")
        pair.save(pair.Pair(a=1, b=2, born=True, next_deal=2,
                            restores=(pair.RestoreMark(7, (loan,), None, False),)), path)
        sync = appsync.SyncController(
            both_cfg(), pair_path=path, written=pair.WrittenStore(os.path.join(self.tmp.name, "w")),
            snaps=object(), predumps=object(), backups=object(), mon=object(), game=object())
        store = PanelStore(7)
        a = self.wrong_slot_app(store=store, sync=sync)
        ask, shown = self.recover(a)
        ask.assert_not_called()
        refused = synctext.recover_timeline_refused(7, (1,))
        self.assertEqual(shown, [refused])
        self.assertIn(refused, self.logs(a))
        self.assertEqual(store.restored, [])
        self.assertEqual(pair.load(path).restores[0].deals, (loan,))

    def test_ripristina_checks_before_its_question(self):
        """R75 (4): «Ripristina» runs its checks before asking, as «Recupera slot»: nobody is
        asked to confirm what will be refused."""
        class Listed(PanelStore):
            def list(self):
                return [FakeVersion()]
        sync = DealSync()
        sync.refused = synctext.recover_deal_refused(12, (3,))
        store = Listed(12)
        a = self.make(monitor.Status(monitor.NO_GAME), store=store, sync=sync)
        a.refresh()
        a.versions_list.selection_set(0)
        with mock.patch("tkinter.messagebox.askyesno", return_value=True) as ask, \
                mock.patch("tkinter.messagebox.showwarning") as warn:
            a._restore()
        ask.assert_not_called()
        warn.assert_called_once_with("Ripristina", sync.refused)
        self.assertEqual(store.restored, [])
        self.assertEqual([c for c in sync.calls if c[0] == "restore_check"], [("restore_check", 12, None)])
        # the pair file held for this run (R30): refused before the question too
        sync.refused = ""
        sync.broken, sync.unreadable, sync.hold = True, True, "coppia.json non leggibile (prova)"
        with mock.patch("tkinter.messagebox.askyesno", return_value=True) as ask, \
                mock.patch("tkinter.messagebox.showwarning") as warn:
            a._restore()
        ask.assert_not_called()
        warn.assert_called_once_with("Ripristina", sync.hold)
        self.assertEqual(store.restored, [])

    def test_restore_logs_the_deal_lines(self):
        sync = DealSync()
        lines = [synctext.restore_line("deal_dropped_restore", 4, 7, NAMES_W),
                 synctext.restore_line("deal_rolled_back", 2, 7, NAMES_W)]
        sync.restored_lines = lines

        class Store(PanelStore):
            def restore(s, number, game_running, only=None):
                sync.calls.append(("store.restore", number, only))
                super().restore(number, game_running, only)
        store = Store(7)
        a = self.make(monitor.Status(monitor.NO_GAME), store=store, sync=sync)
        sync.calls.clear()

        def restore():
            """`_run_restore(7)` with every box replaced: (the warnings shown, the infos shown)."""
            with mock.patch("tkinter.messagebox.showinfo") as info, \
                    mock.patch("tkinter.messagebox.showwarning") as warn, \
                    mock.patch("tkinter.messagebox.showerror") as err, \
                    mock.patch("tkinter.messagebox.askyesno", return_value=True):
                a._run_restore(7)
            return ([c.args for c in warn.call_args_list + err.call_args_list],
                    [c.args for c in info.call_args_list])
        warned, informed = restore()
        self.assertEqual((warned, len(informed)), ([], 1))
        self.assertEqual([c for c in sync.calls if c[0] != "view"],
                         [("retry_save",), ("restore_check", 7, None), ("store.restore", 7, None),
                          ("restored", 7, False, None)])
        for line in lines:
            self.assertEqual(self.logs(a).count(line), 1)
        # F-5 first: a pair file not written refuses before the deal check; nothing moves
        sync.calls.clear()
        sync.unsaved = "coppia.json non scritto (prova)"
        self.assertEqual(restore(), ([("Ripristina", sync.unsaved)], []))
        self.assertEqual([c for c in sync.calls if c[0] != "view"], [("retry_save",)])
        # the restore rule of the deals refuses: nothing moves, its line told
        sync.calls.clear()
        sync.unsaved, sync.refused = "", "Sincronizzazione non possibile: nessuna scrittura. Dettaglio tecnico: x"
        self.assertEqual(restore(), ([("Ripristina", sync.refused)], []))
        self.assertEqual([c[0] for c in sync.calls if c[0] != "view"], ["retry_save", "restore_check"])
        self.assertEqual(len(store.restored), 1)
        # the check raising: refused too, through the controller's error line
        sync.refused = ""
        sync.restore_check = mock.Mock(side_effect=OSError("disco"))
        self.assertEqual(restore(), ([("Ripristina", "Non riuscito: disco")], []))
        self.assertEqual(len(store.restored), 1)

    # -- the advice -----------------------------------------------------------------------
    def test_option_due_warning_in_the_advice(self):
        n = synctext.Names("AS Roma", "Frosinone", {}, {AP_W: "Mario Rossi"})
        warn = synctext.warning(giro.Move("master", "master_catches_up", True, None, None, warning="option_due",
                                          warning_data=(1, AP_W, D(2026, 8, 20))), n)
        reason = "Tocca alla master: avanza con AS Roma."
        sync = DealSync(view=advisor.SyncView(world="master", text=reason, warning=warn))
        a = self.deal_app(sync)
        a.refresh()
        self.assertEqual((a.advice_var.get(), a.warning_var.get()), (reason, warn))
        self.assertEqual(self.lines(a).count(warn), 1)
        # R75 (4): keyed on the MASTER's date: the main menu, then the slave at another date
        # (the master's file still at its day), then the master again: not again
        for status in (monitor.Status(monitor.NO_GAME), loaded("slave", D(2026, 7, 30)), loaded("master", WD)):
            a.mon.status = status
            a.refresh()
        self.assertEqual(self.lines(a).count(warn), 1)
        a.mon.status = loaded("master", D(2026, 8, 2))         # the next day: once more
        a.refresh()
        a.refresh()
        self.assertEqual(self.lines(a).count(warn), 2)
        sync.result = advisor.SyncView(blocked="ATTENZIONE: fermo.", warning=warn)   # under a stop too
        a.refresh()
        self.assertEqual((a.advice_var.get(), a.warning_var.get()), ("ATTENZIONE: fermo.", warn))
        self.assertEqual(self.lines(a).count(warn), 2)
        sync.result = advisor.SyncView(world="master", text=reason)
        a.refresh()
        self.assertEqual(a.warning_var.get(), "")

    def test_slave_changed_stop_in_the_advice(self):
        """The turn rows of a deal reach the window as every advice does, with no box."""
        n = synctext.Names("AS Roma", "Frosinone", {}, {AP_W: "Mario Rossi"})
        stops = {
            "deal_slave_changed": synctext.blocked("deal_slave_changed", n, (3, 12)),
            "deal_date_passed": synctext.blocked("deal_date_passed", n, (3, WD, "master")),
            "loan_not_ended": synctext.blocked("loan_not_ended", n, (3, AP_W, D(2026, 12, 31))),
            "deals_unknown": synctext.blocked("deals_unknown", n, (3, 4), 12),
        }
        sync = DealSync()
        a = self.deal_app(sync)
        with mock.patch("tkinter.messagebox.showwarning") as box, \
                mock.patch("tkinter.messagebox.showinfo") as info:
            for code, text in stops.items():
                with self.subTest(code):
                    sync.result = advisor.SyncView(blocked=text)
                    a.refresh()
                    a.refresh()
                    self.assertEqual((a._advice.kind, a.advice_var.get()), (advisor.BLOCKED, text))
                    self.assertEqual(self.lines(a).count("Consiglio: " + text), 1)
                    a._start_auto()
                    self.assertEqual(self.lines(a)[-1], app.AUTO_REFUSED)
        box.assert_not_called()
        info.assert_not_called()
        for reason in ("deal_to_write", "deal_to_slave"):
            with self.subTest(reason):
                text = synctext.reason(giro.Move("master", reason, False, None, None, data=(3,)), n)
                sync.result = advisor.SyncView(world="master", text=text)
                a.refresh()
                self.assertEqual((a._advice.kind, a.advice_var.get()), (advisor.PLAY, text))


class DealChainRegistroTest(unittest.TestCase):
    """Task 14-3: the Registro lines of a deal's press come once each, as the controller
    returns them (written in the master, market row, delivered, done)."""
    def setUp(self):
        SwitchPanelTest.setUp(self)
        no_real_box(self)

    make_panel = SwitchPanelTest.make
    logs = SwitchPanelTest.logs
    auto_app = AutoSwitchTest.auto_app
    write_save = AutoSwitchTest.write_save
    fake_after = AutoSwitchTest.fake_after
    fake_cancel = AutoSwitchTest.fake_cancel
    step = AutoSwitchTest.step
    lines = AutoSwitchTest.lines
    st = AutoSwitchTest.st
    chain_app = SyncChainTest.chain_app
    cstep = SyncChainTest.cstep
    chain_lines = SyncChainTest.chain_lines
    to_slave = SyncChainTest.to_slave
    assert_ended = SyncChainTest.assert_ended

    def test_the_lines_of_the_two_presses_are_logged_once(self):
        from dualml.sync import gate
        n = synctext.Names("AS Roma", "Frosinone", {}, {AP_W: "Mario Rossi", 9: "Ugo Neri"})
        market_b = synctext.market_row_overwritten("Frosinone", 9, AP_W, n)
        received = synctext.finding(gate.Finding("deal_received", gate.NOTE, (1, "sale_ab", AP_W)), n)
        written = synctext.deal_event("deal_master_written", 1, AP_W, n)
        done = synctext.deal_event("deal_done", 1, AP_W, n)
        S = syncchain.Stage
        # the first press: the master only
        pre = appsync.Preflight((S(syncchain.WRITE, "master"), S(syncchain.RELOAD, "master"),
                                 S(syncchain.VERIFY, "master")))
        a = self.chain_app(pre=pre, writes=[("ok", ["dump 1"])], verifies=[("ok", [written, synctext.VERIFIED])])
        a._start_auto()
        for _ in range(10):
            if a._chain is None:
                break
            self.cstep(a, 3.0)
        self.assert_ended(a, autoswitch.DONE)
        # F-11 (D16): «Passaggio automatico completato.» last, after the check's lines (it came
        # after the reload run, before «Controllo il mondo ricaricato…»)
        self.assertEqual(self.chain_lines(a), [synctext.WRITING, "dump 1", synctext.RELOADING,
                                               synctext.VERIFYING, written, synctext.VERIFIED,
                                               autoswitch.MSG_DONE])
        # the second press: the switch, then the slave
        pre = appsync.Preflight((S(syncchain.SWITCH, "slave"), S(syncchain.WRITE, "slave"),
                                 S(syncchain.RELOAD, "slave"), S(syncchain.VERIFY, "slave")))
        a = self.chain_app(pre=pre, writes=[("ok", ["dump 2", market_b, received])],
                           verifies=[("ok", [done, synctext.VERIFIED])])
        a._start_auto()
        self.to_slave(a)
        for _ in range(10):
            if a._chain is None:
                break
            self.cstep(a, 3.0)
        self.assert_ended(a, autoswitch.DONE)
        # F-11 (D16): once, last (it came twice: after the switch run and after the reload run)
        self.assertEqual(self.chain_lines(a), [app.AUTO_STARTED_LOAD_SAVE, synctext.WRITING,
                                               "dump 2", market_b, received, synctext.RELOADING,
                                               synctext.VERIFYING, done, synctext.VERIFIED,
                                               autoswitch.MSG_DONE])


class PassageDoneLineTest(unittest.TestCase):
    """F-11 (stage 23, D16): «Passaggio automatico completato.» is said once per passage, as
    its last line, after the check of the reloaded world; never on a passage that failed, was
    stopped half-way or refused. A run outside a chain (a pair not born) still says it."""
    def setUp(self):
        SwitchPanelTest.setUp(self)
        no_real_box(self)

    make_panel = SwitchPanelTest.make
    logs = SwitchPanelTest.logs
    auto_app = AutoSwitchTest.auto_app
    write_save = AutoSwitchTest.write_save
    fake_after = AutoSwitchTest.fake_after
    fake_cancel = AutoSwitchTest.fake_cancel
    step = AutoSwitchTest.step
    lines = AutoSwitchTest.lines
    st = AutoSwitchTest.st
    chain_app = SyncChainTest.chain_app
    cstep = SyncChainTest.cstep
    chain_lines = SyncChainTest.chain_lines
    to_slave = SyncChainTest.to_slave
    assert_ended = SyncChainTest.assert_ended
    S = syncchain.Stage
    WRITE_PASSAGE = (S(syncchain.SWITCH, "slave"), S(syncchain.WRITE, "slave"),
                     S(syncchain.RELOAD, "slave"), S(syncchain.VERIFY, "slave"))

    def run_out(self, a, slave=True):
        a._start_auto()
        if slave:
            self.to_slave(a)
        for _ in range(12):
            if a._chain is None:
                break
            self.cstep(a, 3.0)

    def test_a_write_passage_says_it_once_last_after_the_check(self):
        a = self.chain_app(pre=appsync.Preflight(self.WRITE_PASSAGE), writes=[("ok", ["dump 2"])],
                           verifies=[("ok", [synctext.VERIFIED])])
        self.run_out(a)
        self.assert_ended(a, autoswitch.DONE)
        got = self.chain_lines(a)
        self.assertEqual(got.count(autoswitch.MSG_DONE), 1)
        self.assertEqual(got[-1], autoswitch.MSG_DONE)
        self.assertEqual(got[-2], synctext.VERIFIED)
        self.assertLess(got.index(synctext.VERIFYING), got.index(autoswitch.MSG_DONE))
        # «Scrivo nel gioco…» keeps its place: after the switch, right before the write's lines
        self.assertEqual(got[:3], [app.AUTO_STARTED_LOAD_SAVE, synctext.WRITING, "dump 2"])
        # the whole Registro, the advice lines included, says it once
        self.assertEqual(self.lines(a).count(autoswitch.MSG_DONE), 1)

    def test_a_switch_only_passage_says_it_once_last(self):
        # a switch alone, and a switch whose write finds nothing to write (the reload and the
        # check are skipped): the passage is complete, the line comes once at its end
        for stages, writes in (((self.S(syncchain.SWITCH, "slave"),), []),
                               (self.WRITE_PASSAGE, [("nothing", ["niente da scrivere"])])):
            with self.subTest(len(stages)):
                a = self.chain_app(pre=appsync.Preflight(stages), writes=writes)
                self.run_out(a)
                self.assert_ended(a, autoswitch.DONE)
                got = self.chain_lines(a)
                self.assertEqual(got.count(autoswitch.MSG_DONE), 1)
                self.assertEqual(got[-1], autoswitch.MSG_DONE)
                self.assertNotIn(synctext.WRITING, got)

    def test_a_run_outside_a_chain_still_says_it(self):
        sync = ChainSync([], None, born=False)
        a = self.chain_app(sync=sync, saved=False)
        a._start_auto()
        self.assertIsNone(a._chain)
        while self.jobs:
            self.step(a)
        self.assertFalse(a._auto_running())
        self.assertEqual(self.sounds[-1], autoswitch.DONE)
        self.assertEqual(self.lines(a).count(autoswitch.MSG_DONE), 1)

    def test_a_failed_passage_never_says_it(self):
        fail_reload = [(autoswitch.FOCUS, (), ""), (autoswitch.FAILED, (), autoswitch.MSG_LOAD_TIMEOUT)]
        cases = {
            # the check of the reloaded world failed: its own lines stay, no end line
            "check": dict(writes=[("ok", ["dump 2"])], verifies=[("failed", [FAIL_TEXT])]),
            # the reload run failed after a switch run that went well
            "reload": dict(writes=[("ok", ["dump 2"])], verifies=[], ticks=RUN + fail_reload),
            # the write refused
            "write": dict(writes=[("failed", ["Il gioco è cambiato: non scrivo nulla."])]),
        }
        for name, kw in cases.items():
            with self.subTest(name):
                a = self.chain_app(pre=appsync.Preflight(self.WRITE_PASSAGE), **kw)
                self.run_out(a)
                self.assert_ended(a, autoswitch.FAILED)
                self.assertNotIn(autoswitch.MSG_DONE, self.lines(a))
        # the failure lines of today stay: the engine's own stop line, the check's lines
        a = self.chain_app(pre=appsync.Preflight(self.WRITE_PASSAGE), **cases["reload"])
        self.run_out(a)
        self.assertEqual(self.chain_lines(a), [app.AUTO_STARTED_LOAD_SAVE, synctext.WRITING, "dump 2",
                                               synctext.RELOADING, autoswitch.MSG_LOAD_TIMEOUT])

    def test_a_passage_stopped_half_way_never_says_it(self):
        # «Ferma» after the switch run ended, before the write: the stop line only
        a = self.chain_app(pre=appsync.Preflight(self.WRITE_PASSAGE), writes=[("ok", [])])
        a._start_auto()
        self.to_slave(a)
        self.cstep(a)                                 # the switch run is DONE in the slave
        self.assertTrue(a._auto_running())
        self.assertEqual(self.calls, ["preflight", "start"])
        a._stop_auto()
        self.assert_ended(a, autoswitch.FAILED)
        self.assertEqual(self.chain_lines(a), [app.AUTO_STARTED_LOAD_SAVE, app.AUTO_STOPPED])

    def test_a_second_passage_with_no_run_after_one_with_a_run_says_nothing(self):
        # F-11 review m-1: the note of a run is the chain's own (reset at each chain's start
        # and end): a passage with a run, then on the same window a write that finds nothing
        a = self.chain_app(pre=appsync.Preflight(self.WRITE_PASSAGE),
                           writes=[("ok", []), ("nothing", [])], verifies=[("ok", [synctext.VERIFIED])])
        self.run_out(a)
        self.assert_ended(a, autoswitch.DONE)
        self.assertEqual(self.lines(a).count(autoswitch.MSG_DONE), 1)
        a.sync.pre = appsync.Preflight(syncchain.plan("slave", "slave", True))
        self.assertEqual(self.jobs, [])
        for _ in range(3):                            # past the quiet time after the run
            self.now += 3.0
            a.refresh()
        a._start_auto()
        self.assertEqual(self.calls[-2:], ["preflight", "do_write"])
        self.assertIsNone(a._chain)
        self.assertEqual(self.sounds[-1], autoswitch.DONE)
        self.assertEqual(self.lines(a).count(autoswitch.MSG_DONE), 1)

    def test_the_end_line_comes_before_a_stray_save_note(self):
        # F-11 review m-1: a save of the game in a slot outside the pair, made after the last
        # reading: the passage did complete, then the warning follows
        a = self.chain_app(pre=appsync.Preflight(self.WRITE_PASSAGE), writes=[("ok", [])],
                           verifies=[("ok", [synctext.VERIFIED])])
        verify = a.sync.do_verify

        def do_verify(status, current):
            self.write_save("ML00000002", b"y" * 12)  # slot 3, outside the pair
            return verify(status, current)
        a.sync.do_verify = do_verify
        self.run_out(a)
        self.assert_ended(a, autoswitch.DONE)
        self.assertEqual(self.chain_lines(a)[-3:], [synctext.VERIFIED, autoswitch.MSG_DONE,
                                                    app.AUTO_STRAY_NOTE % 3])

    # -- F-3 (D4/D10, R90 (a)): the refusal line and the button ------------------------------
    def keyed(self, a, key):
        """The scripted controller answers `view_key()` with `key[0]` (a list, changed by the test)."""
        a.sync.view_key = lambda: key[0]

    def test_a9_the_button_stays_off_while_the_view_key_is_the_same(self):
        key = ["k1"]
        a = self.chain_app(pre=appsync.Preflight((), stop="ATTENZIONE: fermo."))
        self.keyed(a, key)
        with mock.patch("tkinter.messagebox.showwarning") as box,                 mock.patch.object(a, "lift") as lift, mock.patch.object(a, "focus_force") as focus,                 mock.patch.object(a, "deiconify") as deiconify:
            a._start_auto()
            a.refresh()
        for called in (box, lift, focus, deiconify):
            called.assert_not_called()
        self.assertEqual((a.refusal_var.get(), self.st(a.auto_btn)),
                         ("Passaggio rifiutato: ATTENZIONE: fermo.", "disabled"))
        key[0] = "k2"                                 # a save, a load, an advance, a restore
        a.refresh()
        self.assertEqual((a.refusal_var.get(), self.st(a.auto_btn)), ("", "normal"))
        # a key of None clears on the next refresh
        key[0] = None
        a._start_auto()
        self.assertEqual(self.st(a.auto_btn), "disabled")
        a.refresh()
        self.assertEqual((a.refusal_var.get(), self.st(a.auto_btn)), ("", "normal"))

    def test_a13_the_auto_refused_line_says_passaggio_once(self):
        a = self.chain_app(pre=appsync.Preflight(()))          # no stages: AUTO_REFUSED
        self.keyed(a, ["k1"])
        a._start_auto()
        self.assertEqual(a.refusal_var.get(), app.AUTO_REFUSED)
        self.assertEqual(a.refusal_var.get().count("Passaggio"), 1)
        self.assertEqual(self.st(a.auto_btn), "disabled")

    def test_a_lost_write_is_redone_in_the_same_press(self):
        # stage 26 F-10: after WRITE_LOST («… la rifaccio.») the press stopped and a second press
        # was needed. Now the same press plans again (a fresh preflight, its question) and goes
        # on with the new write; a second loss in the same press stops as before
        verify = appsync.Preflight((syncchain.Stage(syncchain.VERIFY, "master"),))
        redo = appsync.Preflight((syncchain.Stage(syncchain.WRITE, "master"),
                                  syncchain.Stage(syncchain.RELOAD, "master"),
                                  syncchain.Stage(syncchain.VERIFY, "master")),
                                 question="Salto della master: continuo?")
        a = self.chain_app(pre=verify, verifies=[("failed", [synctext.WRITE_LOST])],
                           writes=[("ok", ["dump m"])])
        plans = [verify, redo]
        a.sync.preflight = lambda status, current: (self.calls.append("preflight"), plans.pop(0))[1]
        with mock.patch("tkinter.messagebox.askyesno", return_value=True) as ask:
            a._start_auto()
            for _ in range(10):
                if "do_write" in self.calls or a._chain is None:
                    break
                self.cstep(a, 1.0)
        ask.assert_called_once_with("Passaggio", redo.question)
        self.assertEqual(self.calls[:4], ["preflight", "do_verify", "preflight", "do_write"])
        self.assertIn(synctext.WRITE_LOST, self.lines(a))
        self.assertIsNotNone(a._chain)                       # the redo goes on
        self.assertEqual(a.refusal_var.get(), "")
        a._stop_auto()

    def test_a_second_lost_write_in_the_same_press_stops(self):
        verify = appsync.Preflight((syncchain.Stage(syncchain.VERIFY, "master"),))
        a = self.chain_app(pre=verify, verifies=[("failed", [synctext.WRITE_LOST]),
                                                 ("failed", [synctext.WRITE_LOST])])
        a._start_auto()
        for _ in range(10):
            if a._chain is None:
                break
            self.cstep(a, 1.0)
        self.assertEqual(self.calls, ["preflight", "do_verify", "preflight", "do_verify"])
        self.assertIsNone(a._chain)
        self.assertEqual(self.lines(a).count(synctext.WRITE_LOST), 2)

    def test_a_refused_passage_never_says_it(self):
        for pre in (appsync.Preflight((), stop="ATTENZIONE: fermo."), appsync.Preflight(())):
            with self.subTest(bool(pre.stop)):
                a = self.chain_app(pre=pre)
                with mock.patch("tkinter.messagebox.showwarning"):
                    a._start_auto()
                self.assertIsNone(a._chain)
                self.assertNotIn(autoswitch.MSG_DONE, self.lines(a))


class ChainAdviceTest(unittest.TestCase):
    """F-11 (stage 23, D23): while a chain runs «Esegui passaggio» is off, so an advice that
    says to press it (the pending write's SYNC_NEEDED, the main menu's PENDING_LOAD, a deal's
    «premi «Esegui passaggio»») is shown as CHAIN_RUNNING and not logged; the advice the engine
    and the stages read (`_advice`) is the same. Outside a chain nothing changes."""
    setUp = PassageDoneLineTest.setUp
    make_panel = SwitchPanelTest.make
    logs = SwitchPanelTest.logs
    auto_app = AutoSwitchTest.auto_app
    write_save = AutoSwitchTest.write_save
    fake_after = AutoSwitchTest.fake_after
    fake_cancel = AutoSwitchTest.fake_cancel
    step = AutoSwitchTest.step
    lines = AutoSwitchTest.lines
    st = AutoSwitchTest.st
    chain_app = SyncChainTest.chain_app
    cstep = SyncChainTest.cstep
    to_slave = SyncChainTest.to_slave
    assert_ended = SyncChainTest.assert_ended

    def assert_running_text(self, a):
        self.assertIsNotNone(a._chain)
        self.assertEqual(self.st(a.auto_btn), "disabled")
        self.assertEqual(a.advice_var.get(), synctext.CHAIN_RUNNING)
        self.assertNotIn("«Esegui passaggio»", a.advice_var.get())

    def test_the_write_and_reload_stages_show_the_running_text(self):
        a = self.chain_app(stages=syncchain.plan("master", "master", True),
                           writes=[("ok", [])], verifies=[("ok", [synctext.VERIFIED])])
        a._start_auto()                               # the write: the master's write pending
        a.refresh()
        self.assertEqual((a._advice.kind, a._advice.text), (advisor.SYNC, synctext.SYNC_NEEDED))
        self.assert_running_text(a)
        self.cstep(a)                                 # the reload run starts
        self.assertEqual(self.calls[-1], "start_reload")
        self.assertEqual(a._advice.kind, advisor.SYNC)
        self.assert_running_text(a)
        self.assertNotIn("Consiglio: " + synctext.SYNC_NEEDED, self.lines(a))
        self.assertNotIn("Consiglio: " + synctext.CHAIN_RUNNING, self.lines(a))
        self.cstep(a)                                 # the run is DONE
        self.cstep(a, 3.0)                            # the check: the chain ends
        self.assert_ended(a, autoswitch.DONE)
        a.refresh()                                   # after the chain: the advice as it is
        self.assertEqual(a.advice_var.get(), a._advice.text)
        # logged once, as before: it is the advice logged before the press
        self.assertEqual(self.lines(a).count("Consiglio: " + a._advice.text), 1)

    def test_the_main_menu_of_the_reload_shows_the_running_text(self):
        # the real view: in the main menu, the master's write pending, the advice is LOAD with
        # PENDING_LOAD («caricala e premi «Esegui passaggio»»)
        real = appsync.SyncController(
            a_cfg := both_cfg(), pair_path=os.path.join(self.tmp.name, "coppia.json"),
            written=pair.WrittenStore(os.path.join(self.tmp.name, "sync")), snaps=None,
            predumps=None, backups=None, mon=None, game=None)
        real._set_pair(pair.Pair(a=a_cfg.master.club_token, b=a_cfg.slave.club_token, born=True))
        ticks = [(autoswitch.FOCUS, (), ""), (autoswitch.WAIT_LOADED, (), ""),
                 (autoswitch.DONE, (), autoswitch.MSG_DONE)]
        a = self.chain_app(stages=syncchain.plan("master", "master", True), ticks=ticks,
                           writes=[("ok", [])], verifies=[("ok", [])])
        fake_view = a.sync.view

        def view(status, current):
            if a.sync.pending is None:
                return fake_view(status, current)
            return real.view(status, current)
        a.sync.view = view

        def write():
            real._set_pair(dataclasses.replace(real.pair, pending=pair.Pending(
                "master", "return_b", "f" * 64, 1, 12, None)))
        a.sync.on_write = write
        a._start_auto()
        self.cstep(a)                                 # the reload run starts
        a.mon.status = monitor.Status(monitor.NO_ML)
        self.cstep(a)                                 # in the main menu
        self.assertEqual(a._advice.kind, advisor.LOAD)
        self.assertIn(synctext.PENDING_LOAD % "master", a._advice.text)
        self.assert_running_text(a)
        self.assertFalse(any(synctext.PENDING_LOAD % "master" in l for l in self.lines(a)))

    def test_a_deal_text_during_the_switch_shows_the_running_text(self):
        n = synctext.Names("AS Roma", "Frosinone")
        deal = synctext.reason(giro.Move("slave", "deal_to_slave", False, None, None, data=(3,)), n)
        self.assertIn("«Esegui passaggio»", deal)
        S = syncchain.Stage
        pre = appsync.Preflight((S(syncchain.SWITCH, "slave"), S(syncchain.WRITE, "slave"),
                                 S(syncchain.RELOAD, "slave"), S(syncchain.VERIFY, "slave")))
        a = self.chain_app(pre=pre, writes=[("ok", [])], verifies=[("ok", [])])
        a.sync.views["master"] = advisor.SyncView(world="slave", text=deal)
        a.refresh()
        # outside a chain: the advice as today, logged
        self.assertEqual(a._advice.kind, advisor.LOAD)
        self.assertTrue(a.advice_var.get().endswith(deal))
        self.assertEqual(self.lines(a)[-1], "Consiglio: " + a._advice.text)
        a._start_auto()                               # the switch run starts
        a.refresh()
        self.assertEqual(a._advice.kind, advisor.LOAD)
        self.assertTrue(a._advice.text.endswith(deal))   # the engine's advice is the same
        self.assert_running_text(a)

    def test_an_advice_without_the_button_is_shown_as_today_mid_chain(self):
        # mid-chain an advice that does not ask for the button is shown and logged as before
        S = syncchain.Stage
        pre = appsync.Preflight((S(syncchain.SWITCH, "slave"),))
        a = self.chain_app(pre=pre, saved=False)
        self.assertEqual(a._advice.kind, advisor.SAVE)
        a._start_auto()
        a.refresh()
        self.assertIsNotNone(a._chain)
        self.assertEqual(a.advice_var.get(), a._advice.text)
        self.assertNotIn("«Esegui passaggio»", a._advice.text)

    def test_outside_a_chain_sync_needed_is_shown_and_logged(self):
        a = self.chain_app()
        a.sync.views["master"] = advisor.SyncView(world="master", text="x", step_needed=True)
        a.refresh()
        self.assertIsNone(a._chain)
        self.assertEqual(a.advice_var.get(), synctext.SYNC_NEEDED)
        self.assertEqual(self.lines(a)[-1], "Consiglio: " + synctext.SYNC_NEEDED)


from tests import test_appsync as tas          # noqa: E402


class DealWindowRealControllerTest(tas.RecordingBase):
    """Everything off, end to end: the window on the real controller of Task 14-2 and the
    deal worlds (01/08/2026, the window open, nothing against a deal)."""

    def setUp(self):
        super().setUp()
        no_real_box(self)

    def app_on(self, c):
        status = tas.loaded("master", tas.DEAL_DAY)
        state = known((tas.SHA_M, "master", tas.DEAL_DAY), (tas.SHA_S, "slave", tas.DEAL_DAY))
        try:
            a = app.App(PanelMonitor(status), PanelWatcher(), PanelStore(), tas.cfg(), "unused.json",
                        poll_ms=10**9, tracker=FakeTracker(dict(tas.CURRENT)), state=state,
                        state_path=os.path.join(self.dir, "stato.json"), snaps=FakeSnaps(),
                        notify=lambda kind: None, switcher=DealSwitcher([]), sender=FakeSender(), sync=c)
        except tkinter.TclError:
            self.skipTest("nessuno schermo disponibile")
        self.addCleanup(a.destroy)
        a.refresh()
        return a

    def test_everything_off_nothing_is_recorded_from_the_window(self):
        self.assertEqual((proven.DEAL_KINDS, proven.DEAL_TERMS), (frozenset(), frozenset()))
        c = self.rec()
        a = self.app_on(c)
        self.assertFalse(a.deal_btn.instate(["disabled"]))
        a._open_deals()
        w = a.deal_win
        self.assertNotEqual(w.form_frame.winfo_manager(), "")         # nothing against a deal now
        names = c._names(self.master)
        for kind, player, months in (("sale", tas.AP, None), ("sale", tas.BP, None), ("swap", tas.AP, None),
                                     ("loan", tas.AP, 6), ("loan", tas.AP, 12), ("loan", tas.BP, 6),
                                     ("loan", tas.BP, 12)):
            with self.subTest(kind=kind, player=player, months=months):
                DealWindowTest.fill(w, kind, player, months, other=tas.BP)
                self.assertTrue(w.confirm_btn.instate(["disabled"]))
                self.assertTrue(w.check_var.get().endswith("non ancora provato sul gioco. Resta spento finché "
                                                            "l'accettazione non lo riprova."))
                w._confirm()
                self.assertEqual(self.pair_now().deals, ())
        # the positive control: the same window records once the function is on
        with mock.patch.object(proven, "DEAL_KINDS", frozenset({"sale_ab"})):
            DealWindowTest.fill(w, "sale", tas.AP)
            self.assertEqual(w.check_var.get(), "")
            self.assertFalse(w.confirm_btn.instate(["disabled"]))
            w._confirm()
        self.assertEqual([(d.number, d.kind, d.state) for d in self.pair_now().deals], [(1, "sale_ab", "new")])
        self.assertEqual(self.pair_now().deals[0].wage // 12_500, 80)        # ¥1.000.000 = 80 units
        # the deal recorded makes the pair busy: the reason takes the form's place
        self.assertEqual(w.form_frame.winfo_manager(), "")
        self.assertEqual(w.refusal_var.get(), appsync.refusal_text(("pair_busy", ()), names, tas.A, tas.B))
        self.assertEqual(w.deal_list.size(), 1)
        self.assertTrue(w.deal_list.get(0).endswith(": registrato"))


    def test_one_function_on_alone_the_other_side_is_refused(self):
        """R75 (2), on the real controller: `sale_ab` alone on; B's player is a `sale_ba`:
        greyed with its line, nothing recorded."""
        c = self.rec()
        a = self.app_on(c)
        a._open_deals()
        w = a.deal_win
        names = c._names(self.master)
        with mock.patch.object(proven, "DEAL_KINDS", frozenset({"sale_ab"})):
            w.refresh(force=True)
            DealWindowTest.fill(w, "sale", tas.BP)
            self.assertTrue(w.confirm_btn.instate(["disabled"]))
            self.assertEqual(w.check_var.get(),
                             appsync.refusal_text(("kind_not_proven", ("sale_ba",)), names, tas.A, tas.B))
            w._confirm()
            self.assertEqual(self.pair_now().deals, ())
            DealWindowTest.fill(w, "sale", tas.AP)                    # its own side: on
            self.assertFalse(w.confirm_btn.instate(["disabled"]))



# -- F-6 (ruling R82): the window and the pair's binding --------------------------------------
class NoSnaps:
    """The controller's photograph store with no photograph."""
    def info(self, role): return None
    def region_info(self, role): return None
    def load(self, role): return None


class ForeignStore(PanelStore):
    """A backup store whose copy `version` was made for other slots (`foreign`), with the
    safety copy of the last restore holding `safety_files`."""
    def __init__(self, version=7, slots=(8, 9), safety=None, safety_files=None, exc=None):
        super().__init__(version, exc)
        self.slots, self.last_safety_version, self.safety_files = slots, None, safety_files
        self.safety = safety
    def foreign(self, number):
        return self.slots if number == self.version else None
    def hashes(self, number):
        if number == self.safety and self.safety_files is not None:
            return {n: "0" * 64 for n in self.safety_files}
        return None
    def restore(self, number, game_running, only=None):
        super().restore(number, game_running, only)
        self.last_safety_version = self.safety


class BindingWindowTest(unittest.TestCase):
    setUp_panel = SwitchPanelTest.setUp
    make = SwitchPanelTest.make
    logs = SwitchPanelTest.logs
    register_app = SwitchPanelTest.register_app
    INTER = SwitchPanelTest.INTER

    def setUp(self):
        self.setUp_panel()
        no_real_box(self)
        self.pair_path = os.path.join(self.tmp.name, "coppia.json")

    def controller(self, cfg):
        return appsync.SyncController(cfg, pair_path=self.pair_path,
                                      written=pair.WrittenStore(os.path.join(self.tmp.name, "sync")),
                                      snaps=NoSnaps(), predumps=object(), backups=PanelStore(),
                                      mon=PanelMonitor(monitor.Status(monitor.NO_GAME)), game=object())

    def born_bound(self):
        """A born pair of AS Roma (club 1, slot 1) and Frosinone (club 2, slot 2), bound to them."""
        p = pair.Pair(a=1, b=2, born=True, born_on=D(2026, 8, 1), binding=pair.binding_of(both_cfg()))
        pair.save(p, self.pair_path)
        with open(self.pair_path, "rb") as f:
            return f.read()

    def pair_bytes(self):
        with open(self.pair_path, "rb") as f:
            return f.read()

    def test_registering_another_club_over_a_pair_is_refused_before_the_settings_change(self):
        before = self.born_bound()
        # the master's club no longer in the settings (a hand edit): the pair is held, and
        # registering Inter there would end it - today it is saved and the pair lives on
        cfg = dataclasses.replace(both_cfg(), master=config.World(1))
        a = self.register_app()
        a.cfg, a.sync = cfg, self.controller(cfg)
        ask = synctext.register_ends_pair("AS Roma", 1, "Frosinone", 2, "Inter", "master")
        with mock.patch("tkinter.messagebox.askyesno", return_value=False) as box, \
                mock.patch("dualml.config.save") as save:
            a._register_world("master")
        self.assertEqual([c.args[1] for c in box.call_args_list], [ask])
        save.assert_not_called()
        self.assertIs(a.cfg, cfg)
        self.assertEqual(self.pair_bytes(), before)
        self.assertIn(synctext.register_kept("AS Roma", "Frosinone"), self.logs(a))
        with mock.patch("tkinter.messagebox.askyesno", return_value=True) as box, \
                mock.patch("dualml.config.save") as save:
            a._register_world("master")
        save.assert_called_once()
        self.assertEqual(a.cfg.master.club_token, self.INTER.token)
        self.assertEqual(pair.load(self.pair_path), pair.Pair())      # the pair ended on purpose

    def test_the_pairs_own_club_is_registered_again_without_a_question(self):
        self.born_bound()
        cfg = dataclasses.replace(both_cfg(), master=config.World(1))
        a = self.make(monitor.Status(monitor.LOADED, "sconosciuto", bm.Club(1, 1, 1, "AS Roma"),
                                     D(2026, 8, 4), ()), cfg=cfg)
        a.sync = self.controller(cfg)
        with mock.patch("dualml.config.save"):
            a._register_world("master")
        self.assertEqual(a.cfg.master.club_token, 1)
        self.assertTrue(pair.load(self.pair_path).born)               # the pair kept, now matching
        self.assertEqual(a.sync.notice, "")

    def test_giving_the_pair_back_its_own_club_keeps_the_pair(self):
        self.born_bound()
        # Inter put in the master's place by hand: registering AS Roma back replaces Inter (the
        # question of before) and the pair, made for AS Roma, lives on
        cfg = config.register(both_cfg(), "master", self.INTER.token, "Inter")
        a = self.make(monitor.Status(monitor.LOADED, "sconosciuto", bm.Club(1, 1, 1, "AS Roma"),
                                     D(2026, 8, 4), ()), cfg=cfg)
        a.sync = self.controller(cfg)
        self.assertTrue(a.sync.notice)                                # held: other clubs
        with mock.patch("tkinter.messagebox.askyesno", return_value=True),                 mock.patch("dualml.config.save"):
            a._register_world("master")
        self.assertTrue(pair.load(self.pair_path).born)
        self.assertEqual((a.cfg.master.club_token, a.sync.notice), (1, ""))

    def test_a_pair_held_on_other_slots_can_be_ended_by_registering_again(self):
        self.born_bound()
        cfg = dataclasses.replace(both_cfg(), slave=dataclasses.replace(both_cfg().slave, slot=9))
        a = self.make(monitor.Status(monitor.LOADED, "master", bm.Club(1, 1, 1, "AS Roma"),
                                     D(2026, 8, 4), ()), cfg=cfg)
        a.sync = self.controller(cfg)
        ask = synctext.register_ends_pair("AS Roma", 1, "Frosinone", 2, "AS Roma", "master")
        with mock.patch("tkinter.messagebox.askyesno", return_value=True) as box, \
                mock.patch("dualml.config.save") as save:
            a._register_world("master")
        self.assertEqual([c.args[1] for c in box.call_args_list], [ask])
        save.assert_called_once()
        self.assertEqual(pair.load(self.pair_path), pair.Pair())

    def test_the_start_logs_the_adoption_of_an_old_pair_file(self):
        pair.save(pair.Pair(a=1, b=2, born=True, born_on=D(2026, 8, 1)), self.pair_path)
        a = self.make(monitor.Status(monitor.NO_GAME), sync=self.controller(both_cfg()))
        self.assertIn(synctext.binding_adopted(pair.binding_of(both_cfg())), self.logs(a))

    def test_a_copy_of_other_slots_is_refused_before_the_question(self):
        store = ForeignStore(7, (8, 9))
        a = self.make(monitor.Status(monitor.NO_GAME), store=store)
        a._versions = [FakeVersion()]
        a._versions[0].number = 7
        a.versions_list.insert("end", "copia 7")
        a.versions_list.selection_set(0)
        want = synctext.restore_foreign(7, (8, 9), 1, 2)
        with mock.patch("tkinter.messagebox.showwarning") as warn, \
                mock.patch("tkinter.messagebox.askyesno", return_value=True) as box:
            a._restore()
        box.assert_not_called()
        self.assertEqual(store.restored, [])
        self.assertEqual(warn.call_args.args[1], want)
        self.assertIn(want, self.logs(a))

    def test_the_store_refusing_a_foreign_copy_is_told_plainly(self):
        store = PanelStore(7, backups.ForeignVersion(7, (8, 9), ("ML00000007", "ML00000008")))
        a = self.make(monitor.Status(monitor.NO_GAME), store=store)
        with mock.patch("tkinter.messagebox.showerror") as err:
            a._run_restore(7)
        self.assertEqual(err.call_args.args[1], synctext.restore_foreign(7, (8, 9), 1, 2))

    def test_the_message_names_only_the_slots_the_safety_copy_holds(self):
        store = ForeignStore(7, None, safety=13, safety_files=("ML00000000",))
        a = self.make(monitor.Status(monitor.NO_GAME), store=store)
        with mock.patch("tkinter.messagebox.showinfo") as info:
            a._run_restore(7)
        text = info.call_args.args[1]
        self.assertIn(synctext.safety_kept(13, (1,)), text)
        self.assertNotIn("I salvataggi precedenti sono stati conservati", text)

    def test_the_window_does_not_start_on_missing_settings_next_to_a_pair(self):
        import contextlib
        for name, setup in (("missing", lambda: None), ("malformed", lambda: self.write_cfg("{x"))):
            with self.subTest(name):
                for entry in os.listdir(self.tmp.name):
                    if entry.startswith("dualml.json"):
                        os.remove(os.path.join(self.tmp.name, entry))
                pair.save(pair.Pair(a=1, b=2, born=True), self.pair_path)
                setup()
                with contextlib.ExitStack() as stack:
                    stack.enter_context(mock.patch.object(app, "APP_DIR", self.tmp.name))
                    stack.enter_context(mock.patch.object(app.tk, "Tk"))
                    err = stack.enter_context(mock.patch.object(app.messagebox, "showerror"))
                    mon = stack.enter_context(mock.patch.object(app, "monitor"))
                    win = stack.enter_context(mock.patch.object(app, "App"))
                    for mod, attr in ((app.backups, "BackupStore"), (app.appsync, "SyncController"),
                                      (app.snapshots, "SnapshotStore"), (app.predump, "PreDumpStore"),
                                      (app.slots, "SlotTracker"), (app.autoswitch, "Switcher"),
                                      (app.keys, "KeySender"), (app.pair, "WrittenStore"),
                                      (app.syncwrite, "MonitorGame")):
                        stack.enter_context(mock.patch.object(mod, attr))
                    app._run()
                win.assert_not_called()
                mon.Monitor.assert_not_called()
                text = synctext.CONFIG_MISSING if name == "missing" else synctext.CONFIG_SET_ASIDE
                err.assert_called_once_with("Dual Master League", text.format(again=synctext.AGAIN_START))
                self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "dualml.json")))

    # -- R84 (S-1): no automatic copy, no rotation while the pair is held ------------------
    def test_no_automatic_copy_and_no_rotation_while_the_pair_is_held(self):
        save_dir, root = os.path.join(self.tmp.name, "save"), os.path.join(self.tmp.name, "backups")
        os.makedirs(save_dir)

        def put(slot, data):
            with open(os.path.join(save_dir, backups.slot_filename(slot)), "wb") as f:
                f.write(data)
        # the pair, born on slots 8 and 9: its three copies in the backup folder
        pair_store = backups.BackupStore(root, save_dir, (8, 9))
        for i in range(3):
            put(8, b"coppia master %d" % i)
            put(9, b"coppia slave %d" % i)
            self.assertIsNotNone(pair_store.create("automatico"))
        pair_copies = [v.number for v in pair_store.list()]
        self.assertEqual(len(pair_copies), 3)
        # the settings now name slots 1 and 2 (the same clubs): the pair is held, and the owner
        # plays his own career in slot 1 with DualML open
        store = backups.BackupStore(root, save_dir, (1, 2))
        paths = tuple(os.path.join(save_dir, backups.slot_filename(s)) for s in (1, 2))
        put(1, b"carriera 0")
        put(2, b"altro 0")
        a = self.make(monitor.Status(monitor.NO_GAME), store=store,
                      watcher=monitor.SaveWatcher(store, paths))
        a.sync = FakeSync()
        a.sync.foreign = "fatta per gli slot 8 e 9"
        a.refresh()
        for i in range(1, 2 * backups.KEEP + 1):           # many save events during the hold
            put(1, b"carriera %d " % i + b"x" * i)
            a.refresh()
            a.refresh()                                      # stable: a copy would be made now
        self.assertEqual([v.number for v in store.list()], pair_copies)    # no copy, none rotated
        self.assertNotIn("Copia automatica", self.logs(a))
        # R86 (2): «Copia ora» is refused with its line and its box: no copy, nothing rotated
        for i in range(backups.KEEP + 2):
            put(1, b"copia manuale %d " % i + b"y" * i)
            with mock.patch("tkinter.messagebox.showwarning") as warn:
                a._copy_now()
            warn.assert_called_once_with("Copia ora", synctext.COPY_HELD)
        self.assertEqual([v.number for v in store.list()], pair_copies)
        self.assertEqual(self.logs(a).count(synctext.COPY_HELD), backups.KEEP + 2)
        self.assertNotIn("Copia manuale", self.logs(a))
        for n in pair_copies:                                # each still whole on disk
            self.assertEqual(store.foreign(n), (8, 9))
        # the hold over: the automatic copies and «Copia ora» come back
        a.sync.foreign = ""
        put(1, b"carriera dopo")
        a.refresh()
        a.refresh()
        self.assertIn("Copia automatica n. %d" % (max(pair_copies) + 1), self.logs(a))
        put(1, b"carriera dopo, a mano")
        a._copy_now()
        self.assertIn("Copia manuale n. %d" % (max(pair_copies) + 2), self.logs(a))

    # -- R86 (r-1): stato.json is not updated by the saves of a hold ------------------------
    def held_app(self, *older):
        """The window over a pair held for other settings: AS Roma's last good file (SHA_M, slot 1)
        and Frosinone's (SHA_S, slot 2) known (after the `older` known files), in `stato.json` too."""
        state = known(*older, (SHA_M, "master", D(2026, 8, 4)), (SHA_S, "slave", D(2026, 8, 4)))
        state = worldstate.set_last_good(worldstate.set_last_good(state, "master", SHA_M), "slave", SHA_S)
        worldstate.save(state, self.state_path)
        t = FakeTracker({"master": SHA_M, "slave": SHA_S})
        store = PanelStore()
        a = self.make(monitor.Status(monitor.NO_GAME), state=state, tracker=t, store=store)
        a.sync = FakeSync()
        a.sync.foreign = "fatta per altri slot"
        a.refresh()
        return a, t, store, state

    def stato_bytes(self):
        with open(self.state_path, "rb") as f:
            return f.read()

    def wrong_slot_after_the_hold(self, a, t):
        """The hold over; slot 1 then holds an older save of Frosinone (SHA_T): a wrong slot."""
        a.sync.foreign = ""
        a.state = worldstate.remember(a.state, SHA_T, "slave", D(2026, 8, 3))
        t.current = {"master": SHA_T, "slave": SHA_S}
        a.refresh()

    def test_a_save_in_the_held_settings_slot_keeps_the_pairs_last_good_copy(self):
        a, t, store, state = self.held_app()
        before = self.stato_bytes()
        # the owner's other career with the same club saved into slot 1 during the hold
        t.queue = [slots.SlotEvent("master", "ML00000000", SHA_X, "master", D(2027, 3, 1))]
        t.current = {"master": SHA_X, "slave": SHA_S}
        a.refresh()
        self.assertIn("Salvataggio rilevato", self.logs(a))
        self.assertEqual(a.state, state)
        self.assertEqual(self.stato_bytes(), before)
        self.assertEqual(store.keep, {backups.slot_filename(1): SHA_M, backups.slot_filename(2): SHA_S})
        self.wrong_slot_after_the_hold(a, t)
        self.assertEqual(store.keep, {backups.slot_filename(1): SHA_M, backups.slot_filename(2): SHA_S})
        self.assertEqual(a.advice_var.get(),
                         "ATTENZIONE: lo slot 1 contiene Frosinone, non AS Roma. Recupera lo slot 1.")
        # «Recupera slot» looks for the pair's own last good file of slot 1
        with mock.patch("tkinter.messagebox.askyesno", return_value=False):
            a._recover_slot()
        self.assertEqual(store.asked, [(backups.slot_filename(1), SHA_M)])

    def test_a_save_of_the_held_club_in_the_other_slot_leaves_the_advice_on_the_pairs_slot(self):
        a, t, store, state = self.held_app()
        # the other career's AS Roma saved into slot 2 during the hold: no newer AS Roma date
        # recorded, so the advice after the hold is the pair's own, never «Il salvataggio più
        # recente di AS Roma (01/03/2027) non è nello slot 1: … caricalo e salvalo nello slot 1»
        t.queue = [slots.SlotEvent("slave", "ML00000001", SHA_X, "master", D(2027, 3, 1))]
        a.refresh()
        self.assertEqual(a.state, state)
        t.current = {"master": SHA_M, "slave": SHA_S}
        self.wrong_slot_after_the_hold(a, t)
        self.assertEqual(a.advice_var.get(),
                         "ATTENZIONE: lo slot 1 contiene Frosinone, non AS Roma. Recupera lo slot 1.")
        self.assertNotIn("01/03/2027", a.advice_var.get())

    def test_an_unattributed_change_during_the_hold_is_said_and_not_recorded(self):
        # slot 1 now holds a file equal to an older AS Roma save (SHA_U): outside a hold it would
        # become the last good file; during the hold the slot is not the pair's
        sha_u = "e" * 64
        a, t, store, state = self.held_app((sha_u, "master", D(2026, 8, 1)))
        before = self.stato_bytes()
        t.queue = [slots.SlotEvent("master", "ML00000000", sha_u, None, None)]
        a.refresh()
        self.assertIn("Lo slot 1 ora contiene AS Roma al 01/08/2026.", self.logs(a))
        self.assertEqual((a.state, self.stato_bytes()), (state, before))

    # -- R83: the first start writes dualml.json -------------------------------------------
    def start_window(self, patches=()):
        """`app._run` in the test folder, nothing on screen, the game and the stores replaced:
        (the App class, the error box, the monitor module), all mocks."""
        import contextlib
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(app, "APP_DIR", self.tmp.name))
            stack.enter_context(mock.patch.dict(os.environ, {"USERPROFILE": self.tmp.name}))
            stack.enter_context(mock.patch.object(app.tk, "Tk"))
            err = stack.enter_context(mock.patch.object(app.messagebox, "showerror"))
            mon = stack.enter_context(mock.patch.object(app, "monitor"))
            win = stack.enter_context(mock.patch.object(app, "App"))
            for mod, attr in ((app.backups, "BackupStore"), (app.appsync, "SyncController"),
                              (app.snapshots, "SnapshotStore"), (app.predump, "PreDumpStore"),
                              (app.slots, "SlotTracker"), (app.autoswitch, "Switcher"),
                              (app.keys, "KeySender"), (app.pair, "WrittenStore"),
                              (app.syncwrite, "MonitorGame")):
                stack.enter_context(mock.patch.object(mod, attr))
            for mod, attr, value in patches:
                stack.enter_context(mock.patch.object(mod, attr, value))
            app._run()
        return win, err, mon

    def test_the_first_start_writes_the_settings_and_the_next_start_goes_on(self):
        cfg_path = os.path.join(self.tmp.name, "dualml.json")
        # first start, nothing registered
        win, err, _ = self.start_window()
        err.assert_not_called()
        win.assert_called_once()
        with mock.patch.dict(os.environ, {"USERPROFILE": self.tmp.name}):
            defaults = config.default_config(self.tmp.name)
        self.assertEqual(config.load(cfg_path, self.tmp.name), defaults)
        self.assertEqual((defaults.master.club_token, defaults.slave.club_token), (None, None))
        # automatic copies made in that session
        save_dir = os.path.join(self.tmp.name, "save")
        os.makedirs(save_dir)
        with open(os.path.join(save_dir, backups.slot_filename(1)), "wb") as f:
            f.write(b"carriera")
        made = backups.BackupStore(os.path.join(self.tmp.name, "backups"), save_dir, (1, 2))
        self.assertIsNotNone(made.create("automatico"))
        self.assertTrue(config.pair_data_present(self.tmp.name))
        # the second start: no stop
        win, err, _ = self.start_window()
        err.assert_not_called()
        win.assert_called_once()
        # the file deleted after that: the stop, and nothing written in its place
        os.remove(cfg_path)
        win, err, mon = self.start_window()
        win.assert_not_called()
        mon.Monitor.assert_not_called()
        err.assert_called_once_with("Dual Master League",
                                    synctext.CONFIG_MISSING.format(again=synctext.AGAIN_START))
        self.assertFalse(os.path.exists(cfg_path))

    def test_a_first_start_that_cannot_write_the_settings_says_so(self):
        boom = OSError(28, "Spazio esaurito")
        win, err, _ = self.start_window([(app.config, "save", mock.Mock(side_effect=boom))])
        err.assert_not_called()
        win.return_value.log.assert_called_once_with(synctext.config_not_written(boom))

    def write_cfg(self, text):
        with open(os.path.join(self.tmp.name, "dualml.json"), "w") as f:
            f.write(text)


class StartMessageTest(unittest.TestCase):
    def test_window_start_message_names_syncstep(self):
        self.assertEqual(synctext.ALREADY_RUNNING,
                         "DualML è già aperto (la finestra o un comando syncstep): chiudilo prima.")
        with mock.patch.object(app.instance, "acquire", return_value=None),                 mock.patch("tkinter.messagebox.showinfo") as info,                 mock.patch("tkinter.Tk"), mock.patch("dualml.config.load") as load:
            app.main()
        info.assert_called_once_with("Dual Master League", synctext.ALREADY_RUNNING)
        load.assert_not_called()


class ForgetSync(FakeSync):
    """«Dimentica gli affari» as the window sees the controller (Part 14-4): answers set by the test."""
    def __init__(self, offered=True):
        super().__init__(advisor.SyncView(blocked="ATTENZIONE: fermo per un ripristino."))
        self.offered, self.unsaved = offered, ""
        self.question = (True, "Dimenticare gli affari n. 1, 2? (prova)")
        self.result = advisor.SyncView(blocked="ATTENZIONE: fermo per un ripristino.")
        self.answer = ("ok", ["Affare n. 1 dimenticato (prova).", "Affare n. 2 dimenticato (prova)."])

    def retry_save(self):
        return self.unsaved

    def forget_offered(self):
        return self.offered

    def forget_question(self):
        self.calls.append(("forget_question",))
        return self.question

    def forget_deals(self):
        self.calls.append(("forget_deals",))
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


class ForgetButtonTest(unittest.TestCase):
    """Part 14-4 (OPEN-2, the owner's decision of 05/12, option 1): the button «Dimentica gli
    affari» in the switch panel, shown only while the pair is held by an unknown restore
    (`deals_unknown`), with a question; its lines in the Registro."""

    @property
    def TITLE(self):
        return synctext.FORGET_DEALS_TITLE

    def setUp(self):
        SwitchPanelTest.setUp(self)
        no_real_box(self)

    make = SwitchPanelTest.make
    logs = SwitchPanelTest.logs

    def pair_path(self):
        return os.path.join(self.tmp.name, "coppia.json")

    def controller(self, binding_cfg=None, **fields):
        """A real controller on a pair of clubs 1 and 2 held `deals_unknown` (a done loan and a
        sale written in the master), unless `fields` say otherwise."""
        fields.setdefault("blocked", pair.DEALS_UNKNOWN)
        fields.setdefault("blocked_detail", appsync.encode_detail((1, 2), None))
        deals_ = (deals_mod.Deal(1, "loan_ab", D(2026, 8, 10), 88, 1_000_000, months=6, state="done",
                                 master_version=12, slave_version=13),
                  deals_mod.Deal(2, "sale_ab", D(2026, 8, 10), 89, 1_000_000, state="master_written",
                                 master_version=31))
        pair.save(pair.Pair(a=1, b=2, born=True, born_on=D(2026, 8, 1), deals=deals_, next_deal=3,
                            binding=pair.binding_of(binding_cfg or both_cfg()), **fields), self.pair_path())
        return appsync.SyncController(
            both_cfg(), pair_path=self.pair_path(), written=pair.WrittenStore(os.path.join(self.tmp.name, "sync")),
            snaps=object(), predumps=object(), backups=PanelStore(), mon=object(), game=object())

    def app_with(self, sync):
        return self.make(monitor.Status(monitor.NO_GAME), sync=sync)

    def shown(self, a):
        return a.forget_btn.winfo_manager() != ""

    def read(self):
        with open(self.pair_path(), "rb") as f:
            return f.read()

    def test_forget_button_only_during_the_hold(self):
        a = self.app_with(self.controller())
        a.refresh()
        self.assertTrue(self.shown(a))
        self.assertEqual(a.forget_btn.cget("text"), "Dimentica gli affari")
        cases = {
            "no stop": (self.controller(blocked="", blocked_detail=""), None),
            "another stop": (self.controller(blocked="write_failed",
                                             blocked_detail=appsync.encode_detail((3,))), None),
            "made for other settings (F-6)": (self.controller(binding_cfg=dataclasses.replace(
                both_cfg(), slave=dataclasses.replace(both_cfg().slave, slot=9))), None),
            "the pair file not written (F-5)": (self.controller(), "coppia.json non scritto (prova)"),
        }
        for name, (sync, unsaved) in cases.items():
            with self.subTest(name):
                if unsaved:
                    sync.unsaved = unsaved
                a.sync = sync
                # the window's own retry of the file (F-5) still fails while the check runs
                with mock.patch.object(pair, "save", side_effect=fileio.Busy("coppia.json")):
                    a.refresh()
                self.assertFalse(self.shown(a))
        # without a controller, or one of before 14-4 (no `forget_offered`): never
        a.sync = FakeSync()
        a.refresh()
        self.assertFalse(self.shown(a))

    def test_the_press_asks_first_and_logs_one_line_per_deal(self):
        sync = self.controller()
        a = self.app_with(sync)
        a.refresh()
        before = self.read()
        ok, question = sync.forget_question()
        self.assertTrue(ok)
        with mock.patch("tkinter.messagebox.askyesno", return_value=False) as ask:
            a._forget_deals()
        ask.assert_called_once_with(self.TITLE, question, icon="warning", default="no")
        self.assertEqual(self.read(), before)              # «No»: nothing changed
        self.assertEqual(sync.pair.blocked, pair.DEALS_UNKNOWN)
        self.assertNotIn("dimenticato", self.logs(a))
        with mock.patch("tkinter.messagebox.askyesno", return_value=True):
            a._forget_deals()
        logs = self.logs(a)
        self.assertEqual((logs.count("Affare n. 1 dimenticato"), logs.count("Affare n. 2 dimenticato")), (1, 1))
        p = pair.load(self.pair_path())
        self.assertEqual((p.deals, p.blocked), ((), ""))
        a.refresh()
        self.assertFalse(self.shown(a))
        self.assertNotIn("ATTENZIONE: la copia ripristinata", a.advice_var.get())

    def test_refused_at_the_press(self):
        sync = ForgetSync()
        sync.question = (False, synctext.FORGET_NOT_HELD)
        a = self.app_with(sync)
        with mock.patch("tkinter.messagebox.showwarning") as warn:
            a._forget_deals()
        warn.assert_called_once_with(self.TITLE, synctext.FORGET_NOT_HELD)
        self.assertIn(synctext.FORGET_NOT_HELD, self.logs(a))
        self.assertNotIn(("forget_deals",), sync.calls)
        # the pair file not written (F-5): refused before the question
        sync = ForgetSync()
        sync.unsaved = "coppia.json non scritto (prova)"
        a = self.app_with(sync)
        with mock.patch("tkinter.messagebox.showwarning") as warn:
            a._forget_deals()
        warn.assert_called_once_with(self.TITLE, sync.unsaved)
        self.assertEqual([c for c in sync.calls if c[0].startswith("forget")], [])

    def test_a_failure_is_shown(self):
        sync = ForgetSync()
        sync.answer = ("failed", ["Affari non dimenticati (prova)."])
        a = self.app_with(sync)
        with mock.patch("tkinter.messagebox.askyesno", return_value=True), \
                mock.patch("tkinter.messagebox.showwarning") as warn:
            a._forget_deals()
        warn.assert_called_once_with(self.TITLE, "Affari non dimenticati (prova).")
        self.assertIn("Affari non dimenticati (prova).", self.logs(a))
        sync.answer = OSError("disco")
        with mock.patch("tkinter.messagebox.askyesno", return_value=True), \
                mock.patch("tkinter.messagebox.showwarning") as warn:
            a._forget_deals()                               # a controller that raises: told, not lost
        warn.assert_called_once()

    def test_nothing_during_a_run_or_a_restore(self):
        sync = ForgetSync()
        a = self.app_with(sync)
        a.refresh()
        self.assertTrue(self.shown(a))
        for name in ("_chain", "_restoring"):
            with self.subTest(name):
                setattr(a, name, object() if name == "_chain" else True)
                a._update_auto_buttons()
                self.assertEqual(str(a.forget_btn.cget("state")), "disabled")
                a._forget_deals()                           # askyesno would fail the test
                self.assertEqual([c for c in sync.calls if c[0].startswith("forget")], [])
                setattr(a, name, None if name == "_chain" else False)
                a._update_auto_buttons()
                self.assertEqual(str(a.forget_btn.cget("state")), "normal")

    def test_a_crash_before_the_registro_leaves_a_consistent_pair(self):
        # DualML killed between the write of coppia.json and the first Registro line
        sync = self.controller()
        a = self.app_with(sync)

        class Killed(BaseException):
            pass
        with mock.patch("tkinter.messagebox.askyesno", return_value=True), \
                mock.patch.object(a, "log", side_effect=Killed()):
            with self.assertRaises(Killed):
                a._forget_deals()
        p = pair.load(self.pair_path())
        self.assertEqual((p.deals, p.blocked, p.next_deal), ((), "", 3))
        again = appsync.SyncController(
            both_cfg(), pair_path=self.pair_path(), written=pair.WrittenStore(os.path.join(self.tmp.name, "sync")),
            snaps=object(), predumps=object(), backups=PanelStore(), mon=object(), game=object())
        self.assertEqual((again.broken, again.pair.blocked, again.forget_offered()), (False, "", False))
        self.assertEqual(again.forget_deals(), ("failed", [synctext.FORGET_NOT_HELD]))


class ProvaSync(FakeSync):
    """A controller whose pair is (or is not) a test pair: `prova_banner` as set by the test."""
    def __init__(self, kind="", text="", hold=""):
        super().__init__()
        self.kind, self.text = kind, text
        self.hold = self.notice = self.foreign = hold

    def prova_banner(self):
        return self.kind, self.text


class ProvaDealSync(DealSync):
    def __init__(self, kind):
        super().__init__()
        self.kind = kind

    def prova_banner(self):
        return self.kind, "COPPIA DI PROVA — prova"


class ProvaBannerTest(unittest.TestCase):
    """D1-D8 of the marker design: the window shows a test pair (title, banner, Registro)."""
    setUp = SwitchPanelTest.setUp
    make = SwitchPanelTest.make
    logs = SwitchPanelTest.logs
    deal_app = DealWindowTest.deal_app
    opened = DealWindowTest.opened
    TEXT = ("COPPIA DI PROVA — non è la carriera vera. Nata da riga di comando il 05/12/2026 nella "
            "cartella di DualML D:\\x, per gli slot 3 (AS Roma) e 8 (Frosinone).")
    HOLD = "ATTENZIONE: questo coppia.json è il file di una COPPIA DI PROVA fatta altrove (prova)."

    def app_with(self, sync, **kw):
        a = self.make(monitor.Status(monitor.NO_GAME), sync=sync, **kw)
        a.refresh()
        return a

    def shown(self, a):
        return bool(a.prova_label.grid_info())

    def test_d1_a_valid_test_pair_title_red_banner_and_registro(self):
        a = self.app_with(ProvaSync("valid", self.TEXT))
        self.assertEqual(a.title(), synctext.TEST_PAIR_TITLE)
        self.assertTrue(self.shown(a))
        self.assertEqual((a.prova_label.cget("text"), str(a.prova_label.cget("bg")).upper(),
                          str(a.prova_label.cget("fg"))), (self.TEXT, "#8B0000", "white"))
        a.refresh()
        self.assertEqual(self.logs(a).count(self.TEXT), 1)          # logged once, at the start
        # F-11 (stage 23, D19): the top panel has a fifth column (4, weighted) that takes the extra
        # width; the banner spans all five, at its natural width (TopLabelsTest)
        self.assertEqual(int(a.prova_label.grid_info()["columnspan"]), 5)

    def test_d2_a_held_test_pair_orange_banner_plain_title(self):
        for banner in (synctext.TEST_PAIR_HELD_ELSEWHERE_BANNER, synctext.TEST_PAIR_HELD_SETTINGS_BANNER):
            with self.subTest(banner=banner):
                a = self.app_with(ProvaSync("held", banner, hold=self.HOLD))
                a.refresh()
                self.assertEqual(a.title(), "Dual Master League")
                self.assertTrue(self.shown(a))
                self.assertEqual((a.prova_label.cget("text"), str(a.prova_label.cget("bg")).upper(),
                                  str(a.prova_label.cget("fg"))), (banner, "#FFA500", "black"))
                self.assertEqual(self.logs(a).count(self.HOLD), 1)  # the start's notice, never twice

    def test_d2_a_hold_begun_after_the_start_is_logged_once(self):
        sync = ProvaSync("valid", self.TEXT)
        a = self.app_with(sync)
        self.assertNotIn(self.HOLD, self.logs(a))
        sync.kind, sync.text, sync.hold = "held", synctext.TEST_PAIR_HELD_SETTINGS_BANNER, self.HOLD
        a.refresh()
        a.refresh()
        self.assertEqual(self.logs(a).count(self.HOLD), 1)
        self.assertEqual((a.title(), a.prova_label.cget("text")),
                         ("Dual Master League", synctext.TEST_PAIR_HELD_SETTINGS_BANNER))

    def test_d3_no_banner_for_an_unmarked_pair(self):
        for sync in (ProvaSync(), FakeSync()):
            with self.subTest(sync=type(sync).__name__):
                a = self.app_with(sync)
                self.assertFalse(self.shown(a))
                self.assertEqual(a.title(), "Dual Master League")
                self.assertNotIn("COPPIA DI PROVA", self.logs(a))

    def test_d4_the_banner_goes_and_the_title_comes_back(self):
        sync = ProvaSync("valid", self.TEXT)
        a = self.app_with(sync)
        sync.kind, sync.text = "", ""
        a.refresh()
        self.assertFalse(self.shown(a))
        self.assertEqual(a.title(), "Dual Master League")
        sync.kind, sync.text = "valid", self.TEXT
        a.refresh()
        self.assertTrue(self.shown(a))
        self.assertEqual(a.title(), synctext.TEST_PAIR_TITLE)

    def test_d5_the_deal_window_title(self):
        no_real_box(self)
        for kind, title in (("valid", synctext.DEAL_WINDOW_TITLE + synctext.TEST_PAIR_SUFFIX),
                            ("held", synctext.DEAL_WINDOW_TITLE), ("", synctext.DEAL_WINDOW_TITLE)):
            with self.subTest(kind=kind):
                _a, w = self.opened(ProvaDealSync(kind))
                self.assertEqual(w.top.title(), title)
        _a, w = self.opened(DealSync())
        self.assertEqual(w.top.title(), synctext.DEAL_WINDOW_TITLE)

    def test_d7_a_banner_that_raises_or_no_controller_never_stops_the_refresh(self):
        class Raising(FakeSync):
            def prova_banner(self):
                raise RuntimeError("rotto")
        for sync in (Raising(), None):
            with self.subTest(sync=sync):
                a = self.app_with(sync)
                polls = a._polls
                a.refresh()
                self.assertEqual(a._polls, polls + 1)              # the rest of the refresh ran
                self.assertFalse(self.shown(a))
                self.assertEqual(a.title(), "Dual Master League")

    def test_d7_a_banner_that_raises_leaves_one_registro_line(self):
        # F-8 (marker review m-5): hidden, and said once in the Registro (not at every refresh);
        # said again only after the banner worked in between
        class Raising(FakeSync):
            broken = True

            def prova_banner(self):
                if self.broken:
                    raise RuntimeError("rotto")
                return "valid", ProvaBannerTest.TEXT
        sync = Raising()
        a = self.app_with(sync)
        for _ in range(3):
            a.refresh()
        line = synctext.TEST_PAIR_BANNER_FAILED % "rotto"
        self.assertEqual(self.logs(a).count(line), 1)
        self.assertFalse(self.shown(a))
        sync.broken = False
        a.refresh()
        self.assertTrue(self.shown(a))
        sync.broken = True
        a.refresh()
        a.refresh()
        self.assertEqual(self.logs(a).count(line), 2)
        self.assertFalse(self.shown(a))

    def test_d8_the_banner_without_a_tracker_has_its_own_bold_font(self):
        from tkinter import font as tkfont
        a = self.app_with(ProvaSync("valid", self.TEXT), with_tracker=False)
        self.assertFalse(hasattr(a, "_bold_font"))
        self.assertTrue(self.shown(a))
        self.assertEqual(tkfont.Font(root=a, font=a.prova_label.cget("font")).actual("weight"), "bold")


class RegistroTest(unittest.TestCase):
    """F-8 (stage 21, D14): the Registro wraps long lines and keeps them whole (it was a
    Listbox: lines wider than the window were cut). Its Listbox-like reading (`size`, `get`)
    is kept for the tests; the line's text is as before («HH:MM  testo»)."""
    LONG = ("Il 31/01/2027 la slave deve passarlo da sola: per ora non porto nulla dalla master. "
            * 4).strip()

    def make(self):
        a = app.App(StubMonitor(monitor.Status(monitor.NO_GAME)), StubWatcher(), StubStore(),
                    config.default_config("."), "unused.json", poll_ms=10**9)
        self.addCleanup(a.destroy)
        return a

    def shown(self, a):
        """The lines of the Registro's text widget, as shown (one per entry)."""
        return a.log_list.text.get("1.0", "end-1c").split("\n")

    def test_a_long_line_is_kept_whole_and_wrapped(self):
        a = self.make()
        self.assertGreater(len(self.LONG), 300)
        a.log("corta")
        a.log(self.LONG)
        a.log("ultima")
        lines = a.log_list.get(0, "end")
        self.assertEqual([l.split("  ", 1)[1] for l in lines][-3:], ["corta", self.LONG, "ultima"])
        self.assertRegex(lines[-2], r"^\d\d:\d\d  Il 31/01/2027")
        self.assertEqual(self.shown(a)[-3:], list(lines[-3:]))     # the whole line, in the widget
        self.assertEqual(a.log_list.get("end"), lines[-1])
        self.assertEqual(a.log_list.text.cget("wrap"), "word")

    def test_read_only_with_a_scrollbar_and_selectable(self):
        a = self.make()
        a.log(self.LONG)
        t = a.log_list.text
        self.assertEqual(t.cget("state"), "disabled")           # the owner cannot type in it
        t.insert("end", "x")                                     # ignored while disabled
        self.assertEqual(self.shown(a)[-1], a.log_list.get("end"))
        self.assertTrue(t.cget("yscrollcommand"))                # a vertical scrollbar follows it
        self.assertEqual(str(a.log_list.bar.cget("orient")), "vertical")
        self.assertTrue(str(a.log_list.bar.cget("command")))
        # a line can be selected with the mouse (and so copied), as in the Listbox
        n = a.log_list.size()
        t.tag_add("sel", "%d.0" % n, "%d.end" % n)
        self.assertEqual(t.get("sel.first", "sel.last"), a.log_list.get("end"))

    def test_order_trim_and_auto_scroll(self):
        a = self.make()
        with mock.patch.object(a.log_list.text, "see") as see:
            for i in range(app.LOG_MAX + 5):
                a.log("riga %d" % i)
        see.assert_called_with("end")
        self.assertEqual(see.call_count, app.LOG_MAX + 5)
        self.assertEqual(a.log_list.size(), app.LOG_MAX)
        lines = [l.split("  ", 1)[1] for l in a.log_list.get(0, "end")]
        self.assertEqual(lines[0], "riga 5")
        self.assertEqual(lines[-1], "riga %d" % (app.LOG_MAX + 4))
        self.assertEqual(self.shown(a), list(a.log_list.get(0, "end")))
        self.assertEqual(a.log_list.get(0), a.log_list.get(0, "end")[0])

    def test_an_entry_with_a_line_break_is_trimmed_whole(self):
        # F-9 (review of F-8, m-1): a birth refused for two reasons logs one entry on two
        # rows (`appsync` joins them with "\n"); the trim at LOG_MAX drops that whole entry,
        # so the widget keeps exactly the stored lines, in order
        a = self.make()
        a.log("prima ragione\nseconda ragione")
        a.log("dopo")
        self.assertEqual(self.shown(a)[-3:], a.log_list.get(0, "end")[0].split("\n") + [a.log_list.get("end")])
        for i in range(app.LOG_MAX + 2):
            a.log("riga %d" % i)
        self.assertEqual(a.log_list.size(), app.LOG_MAX)
        lines = [l.split("  ", 1)[1] for l in a.log_list.get(0, "end")]
        self.assertEqual((lines[0], lines[-1]), ("riga 2", "riga %d" % (app.LOG_MAX + 1)))
        self.assertEqual(self.shown(a), list(a.log_list.get(0, "end")))
        # an entry with breaks inside the kept window, then trimmed when it is the oldest
        a.log("uno\ndue\ntre")
        self.assertEqual(a.log_list.text.get("1.0", "end-1c"), "\n".join(a.log_list.get(0, "end")))
        for i in range(app.LOG_MAX - 1):
            a.log("ancora %d" % i)
        self.assertEqual(a.log_list.get(0).split("  ", 1)[1], "uno\ndue\ntre")
        a.log("l'ultima")
        self.assertEqual(a.log_list.get(0).split("  ", 1)[1], "ancora 0")
        self.assertEqual(a.log_list.text.get("1.0", "end-1c"), "\n".join(a.log_list.get(0, "end")))

    def test_empty(self):
        a = self.make()
        self.assertEqual(a.log_list.size(), len(a.log_list.get(0, "end")))
        a.log_list.delete(0, "end")
        self.assertEqual((a.log_list.size(), a.log_list.get(0, "end"), a.log_list.get("end")),
                         (0, (), ""))
        self.assertEqual(self.shown(a), [""])


class AdviceAreaTest(unittest.TestCase):
    """F-11 (stage 23, D17): the advice area keeps one height, so the window's requested height
    and the buttons under it do not move when the advice wraps or changes (stage 23: 573 / 588
    px offline, 748 / 763 on the game). It holds the longest advice of the turn rule
    (ADVICE_LINES), the warning line and one spare line (F-3's refusal line); a longer text (a
    stop, a hold: up to 12 lines) grows it, never cut (ruling R116: deliberate)."""
    setUp = PassageDoneLineTest.setUp
    make_panel = SwitchPanelTest.make
    auto_app = AutoSwitchTest.auto_app
    write_save = AutoSwitchTest.write_save
    fake_after = AutoSwitchTest.fake_after
    fake_cancel = AutoSwitchTest.fake_cancel
    chain_app = SyncChainTest.chain_app
    SAVE_DIR = r"C:\Users\Damio\Documents\SPGAME\Football Life\2027\save"
    # F-3 text 158 (before: «… Cagliari Calcio gioca il 17/01/2027 e quella partita non è ancora
    # nella master.»)
    TWO_LINES = ("Passaggio ad AS Roma: salva nello slot 9. Non avanzare con AS Roma: la partita di "
                 "Cagliari Calcio del 17/01/2027 non è ancora nella master.")

    def longest_turn(self):
        """The longest advice of the turn rule with the real pair's names (F-3 re-measure; F-11's
        was the LOAD advice + a B match told with the slave's jump + the slave_day_first note, 3
        lines): the LOAD advice + `ai_moves_meet` with the master behind and the clash clause
        alone (the view leaves `ai_moves_waiting` out under it: m1), or another slave-first
        reason with the clash clause + the `ai_moves_waiting` note under it (text 160); the
        longer of the two."""
        n = synctext.Names("AS Roma", "Wrexham AFC")
        day = D(2027, 12, 31)
        dc = D(2027, 12, 30)
        load = "Passaggio: torna al menu principale e carica lo slot 19 (Wrexham AFC). "
        note = synctext.finding(gate.Finding("ai_moves_waiting", gate.NOTE, (2, day)), n)
        meet = synctext.reason(giro.Move("slave", "ai_moves_meet", True, day, None,
                                         data=(2, day, dc)), n)
        first = synctext.reason(giro.Move("slave", "window_slave_first", True, day, None,
                                          data=(day, dc)), n)
        return max((load + meet, load + first + " " + note), key=len)

    def longest_hold(self):
        """The longest advice of today with the real pair's names and save folder (F-11 report):
        the hold of a test pair made in another DualML folder, every difference (12 lines)."""
        cfg = config.register(config.register(config.default_config("."), "master", 20, "AS Roma"),
                              "slave", 19, "Wrexham AFC")
        cfg = dataclasses.replace(cfg, save_dir=self.SAVE_DIR)
        here = r"D:\Games\SP Football Life 2027\DualML"
        mark = pair.ProvaMark("seed", D(2027, 12, 31), "seed_stage23_pair_roma_wrexham.py",
                              here + r"\altrove", self.SAVE_DIR, 20, 19, 1, 2)
        binding = pair.Binding(self.SAVE_DIR, 20, 19, "f", "g", 1, 2, "AS Roma", "Wrexham AFC")
        return synctext.prova_hold(("dualml_folder", "save_folder", "slots", "clubs"), mark,
                                   binding, cfg, here)

    def where(self, a, w):
        """(x, y) of `w` in the window, summed over its masters (the window is withdrawn)."""
        x = y = 0
        while w is not a:
            x, y = x + w.winfo_x(), y + w.winfo_y()
            w = w.nametowidget(w.winfo_parent())
        return x, y

    def layout(self, a, advice, warning=""):
        a.advice_var.set(advice)
        a.warning_var.set(warning)
        a.update_idletasks()
        return (a.winfo_reqheight(), self.where(a, a.auto_btn), self.where(a, a.always_chk),
                self.where(a, a.roster_frame))

    def lines(self, a, label):
        one = ttk.Label(a, text="x", font=label.cget("font"))
        self.addCleanup(one.destroy)
        linespace = tkfont.Font(root=a, font=label.cget("font")).metrics("linespace")
        return 1 + (label.winfo_reqheight() - one.winfo_reqheight()) // linespace

    def warm(self, a):
        """The withdrawn window places its widgets only at a layout that changes a size (they
        are all at (0, 0) before): one such change first, a text taller than the area."""
        self.layout(a, "\n".join("x" * 40))

    def test_the_window_and_the_buttons_keep_their_place(self):
        a = self.chain_app()
        self.warm(a)
        longest = self.longest_turn()
        a.advice_var.set(longest)
        self.assertEqual(self.lines(a, a.advice_label), app.ADVICE_LINES)   # 5 lines (F-3, m1)
        base = self.layout(a, app.SAVING_TEXT)                 # the shortest advice, 1 line
        for advice, warning in (("Gioca con AS Roma.", ""), (self.TWO_LINES, ""),
                                (synctext.CHAIN_RUNNING, ""), (longest, ""),
                                (self.TWO_LINES, "Il prestito di Mario Rossi con diritto di riscatto "
                                                 "finisce il 31/12/2026: se vuoi esercitarlo, fallo prima."),
                                # the longest with the spare line taken (F-3's refusal line)
                                (longest + "\nx", "Il prestito di Mario Rossi finisce il 31/12/2026."),
                                ("\n".join("x" * (app.ADVICE_LINES + app.ADVICE_SPARE_LINES)), "")):
            with self.subTest(advice[:30], warning=warning[:20]):
                self.assertEqual(self.layout(a, advice, warning), base)

    def test_the_menu_line_is_under_the_buttons_and_never_widens_the_window(self):
        # stage 25 F-3: «Chiudi il sottomenu.» (and the other lines of the menu gate) sat right
        # of the buttons, at x 463 or more, and with the window at the screen's right edge it
        # fell off the screen; the long ones widened the window. It is now a line of its own
        # under the buttons, wrapped as the advice
        a = self.chain_app()
        self.warm(a)
        a.auto_wait_var.set("")
        a.update_idletasks()
        width = a.winfo_reqwidth()
        bar = a.nametowidget(a.auto_btn.winfo_parent())
        slaves = a._auto_frame.pack_slaves()
        # a line of its own in the panel, packed right under the bar of the buttons
        self.assertEqual(a.auto_wait_label.winfo_parent(), str(a._auto_frame))
        self.assertEqual(slaves.index(a.auto_wait_label), slaves.index(bar) + 1)
        self.assertEqual((a.auto_wait_label.pack_info()["side"],
                          a.auto_wait_label.pack_info()["anchor"]), ("top", "w"))
        self.assertNotIn(a.auto_wait_label, bar.pack_slaves())
        for text in (app.AUTO_CLEAR, app.AUTO_UNRECOGNISED, app.AUTO_UNREADABLE):
            with self.subTest(text=text[:20]):
                a.auto_wait_var.set(text)
                a.update_idletasks()
                self.assertEqual(a.winfo_reqwidth(), width)
                self.assertLessEqual(a.auto_wait_label.winfo_reqwidth(), 560)

    def test_a_longer_text_grows_the_area_and_is_never_cut(self):
        a = self.chain_app()
        self.warm(a)
        base = self.layout(a, app.SAVING_TEXT)
        extra = 3
        text = "\n".join("riga %d" % i for i in range(app.ADVICE_LINES + app.ADVICE_SPARE_LINES + extra))
        got = self.layout(a, text)
        self.assertEqual(self.lines(a, a.advice_label), app.ADVICE_LINES + app.ADVICE_SPARE_LINES + extra)
        self.assertEqual(a.advice_var.get(), text)            # the whole text, every line asked for
        # the window grows by what the texts ask beyond the area (about the extra lines: the
        # spare line is a label's line, 2 px more than a line of text), the buttons move down
        linespace = tkfont.Font(root=a, font=a.advice_label.cget("font")).metrics("linespace")
        asked = a.advice_label.winfo_reqheight() + 2 + a.warning_label.winfo_reqheight() + 2
        grown = asked - int(a.advice_area.grid_rowconfigure(0)["minsize"])
        self.assertGreater(grown, (extra - 1) * linespace)
        self.assertEqual(got[0], base[0] + grown)
        self.assertEqual(got[1][1], base[1][1] + grown)
        self.assertEqual(self.layout(a, "Gioca con AS Roma."), base)  # and come back

    def test_a_hold_grows_the_area_and_is_whole(self):
        # R116: a hold (12 lines today) is longer than the area on purpose: it grows the area,
        # the buttons move down, every line is asked for; the turn's advice puts them back
        a = self.chain_app()
        self.warm(a)
        base = self.layout(a, self.longest_turn())
        hold = self.longest_hold()
        got = self.layout(a, hold)
        self.assertEqual(self.lines(a, a.advice_label), 12)
        self.assertEqual(a.advice_var.get(), hold)
        asked = a.advice_label.winfo_reqheight() + 2 + a.warning_label.winfo_reqheight() + 2
        grown = asked - int(a.advice_area.grid_rowconfigure(0)["minsize"])
        self.assertGreater(grown, 0)
        self.assertEqual((got[0], got[1][1], got[2][1]), (base[0] + grown, base[1][1] + grown,
                                                          base[2][1] + grown))
        self.assertEqual(self.layout(a, self.longest_turn()), base)


class TopLabelsTest(unittest.TestCase):
    """F-11 (stage 23, D19): the «Stato», «Mondo» and «Data» values never shrink and «Data:»
    never moves when the game loads or leaves a world (stage 23 offline: «Stato» 171 / 125 px,
    «Data:» at x 126 / 177 / 195): a widget that shrinks or moves uncovers a strip of the frame
    that kept the old pixels on the screen until repainted. The pixels themselves need a live
    window; here the widths and places that cause them."""
    setUp = PassageDoneLineTest.setUp
    make_panel = SwitchPanelTest.make
    auto_app = AutoSwitchTest.auto_app
    write_save = AutoSwitchTest.write_save
    fake_after = AutoSwitchTest.fake_after
    fake_cancel = AutoSwitchTest.fake_cancel
    chain_app = SyncChainTest.chain_app
    where = AdviceAreaTest.where
    STATES = (monitor.NO_GAME, monitor.NO_ACCESS, monitor.NO_LIST, monitor.NO_ML,
              monitor.BAD_LAYOUT, monitor.LOADED, app.READ_ERROR)

    def top(self, a, state, world, date):
        a.status_var.set(state)
        a.world_var.set(world)
        a.date_var.set(date)
        a.update_idletasks()
        return (a.status_label.winfo_width(), a.world_label.winfo_width(),
                a.date_label.winfo_width(), self.where(a, a.date_caption))

    def test_the_values_keep_their_width_and_data_its_place(self):
        a = self.chain_app()
        names = (a.cfg.master.club_name, a.cfg.slave.club_name)
        self.assertEqual(names, ("AS Roma", "Frosinone"))
        for banner in (False, True):              # the test pair's banner, as at stage 23
            if banner:
                a.prova_label.configure(text=synctext.TEST_PAIR_HELD_SETTINGS_BANNER * 2)
                a.prova_label.grid()
            self.top(a, "x" * 200, "y" * 200, "z" * 50)       # one layout that changes a size
            base = self.top(a, monitor.NO_ML, app.DASH, app.DASH)
            for state in self.STATES:
                for world in (app.DASH, "AS Roma (master)", "Frosinone (slave)"):
                    for date in (app.DASH, "17/01/2027"):
                        with self.subTest(state, world=world, date=date, banner=banner):
                            self.assertEqual(self.top(a, state, world, date), base)
        # the banner neither widens the «Mondo» column nor moves «Data:»
        a.prova_label.grid_remove()
        self.top(a, "x" * 200, "y" * 200, "z" * 50)
        self.assertEqual(self.top(a, monitor.NO_ML, app.DASH, app.DASH)[1:], base[1:])

    def test_the_world_column_follows_the_registered_names(self):
        a = self.chain_app()
        a.cfg = config.register(a.cfg, "slave", 2, "Borussia Mönchengladbach")
        a.refresh()
        self.top(a, "x" * 200, "y" * 200, "z" * 50)
        base = self.top(a, monitor.LOADED, "Borussia Mönchengladbach (slave)", "17/01/2027")
        self.assertEqual(self.top(a, monitor.NO_ML, app.DASH, app.DASH), base)
        self.assertEqual(self.top(a, monitor.LOADED, "AS Roma (master)", "17/01/2027"), base)

    def test_a_longer_world_text_grows_and_is_never_cut(self):
        # a world not registered may have a longer name: its line grows («Data:» moves right)
        a = self.chain_app()
        self.top(a, "x" * 200, "y" * 200, "z" * 50)
        base = self.top(a, monitor.LOADED, "AS Roma (master)", "17/01/2027")
        long = "Società Sportiva Dilettantistica Esempio Lungo (non registrato)"
        got = self.top(a, monitor.LOADED, long, "17/01/2027")
        self.assertGreater(got[3][0], base[3][0])
        self.assertGreaterEqual(a.world_label.winfo_width(), a.world_label.winfo_reqwidth())


class ScreenGuardTest(unittest.TestCase):
    """R75 (3): the window tests never show a window or a real dialog (`tests.screenguard`)."""

    def test_windows_are_withdrawn_and_never_mapped(self):
        a = app.App(StubMonitor(monitor.Status(monitor.NO_GAME)), StubWatcher(), StubStore(),
                    config.default_config("."), "unused.json", poll_ms=10**9)
        self.addCleanup(a.destroy)
        top = tkinter.Toplevel(a)
        for w in (a, top):
            w.deiconify()
            tkinter.Wm.wm_state(w, "normal")    # (App.state is the worlds' state)
            w.focus_force()
            w.update_idletasks()
            self.assertEqual((w.winfo_ismapped(), w.wm_state()), (0, "withdrawn"))
        from tkinter import filedialog, messagebox
        for ask in (messagebox.showinfo, messagebox.showwarning, messagebox.showerror,
                    messagebox.askyesno, filedialog.askopenfilename):
            with self.assertRaises(screenguard.Blocked):
                ask("Dual Master League", "prova")
        for loop in (a.mainloop, lambda: a.wait_window(top)):
            with self.assertRaises(screenguard.Blocked):
                loop()

    def test_a_window_shown_would_fail_the_module(self):
        a = app.App(StubMonitor(monitor.Status(monitor.NO_GAME)), StubWatcher(), StubStore(),
                    config.default_config("."), "unused.json", poll_ms=10**9)
        self.addCleanup(a.destroy)
        with mock.patch.object(tkinter.Wm, "wm_state", return_value="normal"):
            with self.assertRaises(AssertionError):
                screenguard.assert_nothing_mapped()
        screenguard.assert_nothing_mapped()


def tearDownModule():
    screenguard.assert_nothing_mapped()      # R75 (3): no window was shown by these tests
