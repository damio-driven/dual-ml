"""Window of Dual Master League: shows the monitor state and wires the buttons."""
import dataclasses
import datetime
import os
import re
import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, ttk

try:
    import winsound
except ImportError:   # not Windows
    winsound = None

from . import (advisor, appsync, autoswitch, backups, blockmap, config, fileio, instance, keys,
               menustate, monitor, pair, predump, slots, snapshots, syncchain, synctext, syncwrite,
               worldstate)

LOG_MAX = 200
AUTO_MS = 100   # ms between two ticks of the automatic switch
AUTO_HANDS_OFF = "Non toccare tastiera e controller finché non finisce."
# what the user must still check, for each level of the menu signal not found
_HINT_PARTS = (("ready", "dal menu della Master League"),
               ("on_advance", "con il cursore su «Avanzamento»"),
               ("clear", "senza sottomenu aperti"))
AUTO_FOCUS = "Porta il gioco in primo piano: il passaggio parte da solo."
AUTO_STARTED = "Passaggio automatico avviato."
# a run started from the "carica" advice confirms "I dati non salvati andranno persi"
AUTO_STARTED_LOAD = "Passaggio automatico avviato: esco senza salvare e carico l'altro mondo."
# the same start with «Salva sempre prima di uscire» on
AUTO_STARTED_LOAD_SAVE = "Passaggio automatico avviato: salvo, poi carico l'altro mondo."
ALWAYS_SAVE_TEXT = "Salva sempre prima di uscire"
SETTINGS_SAVE_FAILED = "Impossibile salvare le impostazioni: %s"
AUTO_DUMPING = "Salvo il dump…"
DUMP_REFUSED = "Passaggio automatico non avviato: dump non riuscito (%s)."
DUMP_UNREADABLE = "blocco non leggibile"
DUMP_CHANGED = "il mondo in gioco è cambiato"
DUMP_SAVED = "Dump n. %d salvato: %s al %s."
AUTO_REFUSED = "Passaggio automatico non possibile adesso: segui il consiglio."
AUTO_WAIT = "Attendo che il gioco sia fermo…"
# the line next to the buttons when the menu signal says no (in this order)
AUTO_MENU_WAIT = "Attendo il menu della Master League…"
AUTO_ON_ADVANCE = "Porta il cursore su «Avanzamento»."
AUTO_CLEAR = "Chiudi il sottomenu."
# the button is on although the menu was not recognised (fallback); also logged at the start
AUTO_UNRECOGNISED = ("Menu non riconosciuto: premi solo dal menu della Master League, con il "
                     "cursore su «Avanzamento» e senza sottomenu aperti.")
# the button is on although the menu could not be read at all (45 s of unknown
# readings); also logged at the start
AUTO_UNREADABLE = ("Menu non leggibile: premi solo dal menu della Master League, con il "
                   "cursore su «Avanzamento» e senza sottomenu aperti.")
# seconds with nothing changed in the game (and since the last run) before «Esegui
# passaggio» works when the menu signal does not say the menu is ready: a debounce
# for the scenes after "avanti" and the menu after a load, not a check that the
# game is on the tab row
QUIET_TIME = 45.0
# seconds the menu signal must have read "ready" in every refresh (and since the
# last run) before «Esegui passaggio» works on it
QUIET_READY = 3.0
AUTO_STOPPED = "Passaggio automatico fermato: premuto «Ferma»." + autoswitch.TAIL
AUTO_READ_ERROR = "Passaggio automatico fermato: errore di lettura del gioco." + autoswitch.TAIL
AUTO_NO_ADVICE = "Passaggio automatico fermato: nessun consiglio disponibile." + autoswitch.TAIL
AUTO_ERROR = "Passaggio automatico fermato per un errore imprevisto: %s." + autoswitch.TAIL
AUTO_CLOSED = "Passaggio automatico fermato: finestra chiusa."
AUTO_CONFIG = "Passaggio automatico fermato: registrazione cambiata."
AUTO_STRAY = ("Passaggio automatico fermato: il gioco ha scritto nello slot %d, che non "
              "appartiene alla coppia." + autoswitch.TAIL)
AUTO_STRAY_NOTE = ("ATTENZIONE: durante il passaggio il gioco ha scritto nello slot %d, che non "
                   "appartiene alla coppia.")
# a sync chain stops before a switch: the advice no longer leads to the world to load
AUTO_ADVICE_CHANGED = "Passaggio automatico fermato: %s"
# seconds a stage of a sync chain waits for the game to be ready for it (a WRITE:
# _ready_quiet()) before the chain fails; a WRITE fails with the "menu" refusal
WRITE_READY_TIMEOUT = 60.0
# advice that stops a switch of the birth chain (whose target comes from its stage):
# every advice the plain engine does not run on (WAIT: a datum not readable yet;
# LEARN: a slot of unknown content)
_BIRTH_SWITCH_STOPS = (advisor.WRONG_SLOT, advisor.FOREIGN, advisor.BLIND, advisor.OLD_SAVE,
                       advisor.UNREGISTERED, advisor.BLOCKED, advisor.WAIT, advisor.LEARN)
_SLOT_FILE = re.compile(r"ML[0-9A-F]{8}", re.ASCII)   # a slot file of the game (fullmatch; hexadecimal)
STATE_RETRY_TICKS = 30   # ticks between two attempts to write the state file after a failure
DASH = "—"
SAVING_TEXT = "Salvataggio in corso…"
COPY_FAILED_TEXT = " Copia non riuscita: vedi il Registro."
READ_ERROR = "errore di lettura"
NAME_WIDTH = 40   # fixed width of the name column (names up to 40 characters exist)
REASON_TEXT = {"manuale": "manuale", "automatico": "automatica",
               "prima del ripristino": "prima del ripristino",
               syncwrite.BACKUP_REASON: "prima della sincronizzazione"}
PAIR_SAVE_FAILED = synctext.PAIR_SAVE_FAILED
CLOSE_TITLE = "Dual Master League"   # F-5b: the question at close while coppia.json is not written
# folder of the program: parent of the package folder, wherever the program is started from
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@dataclasses.dataclass(frozen=True)
class BackupDirChoice:
    """Outcome of resolve_backup_dir: path to use; note (Italian log line or
    None); persist (True: save the new path in the settings once); error
    (Italian text: the folder cannot be used, do not start copies)."""
    path: str
    note: str | None = None
    persist: bool = False
    error: str | None = None


def _drive_present(path: str) -> bool:
    drive = os.path.splitdrive(os.path.abspath(path))[0]
    return os.path.isdir(drive + os.sep) if drive else True


def resolve_backup_dir(configured: str, app_dir: str) -> BackupDirChoice:
    """Decide the backup folder.
    - configured folder exists: use it.
    - missing and its drive is unreachable: error, no fallback (a drive not
      mounted now must not split the copies in two folders).
    - missing, drive present and <app_dir>\backups exists: use the latter for
      this session; persist it only if the configured folder is named
      "backups" (default layout: the program folder was moved).
    - otherwise (new install): the configured folder, created as before."""
    if os.path.isdir(configured):
        return BackupDirChoice(configured)
    if not _drive_present(configured):
        return BackupDirChoice(configured, error=(
            "La cartella delle copie %s non è raggiungibile (unità non collegata?). "
            "Collega l'unità e riavvia: nessuna copia o ripristino senza di essa." % configured))
    local = os.path.join(app_dir, "backups")
    if os.path.isdir(local):
        if os.path.basename(os.path.normpath(configured)).lower() == "backups":
            return BackupDirChoice(local, "La cartella delle copie %s non esiste: uso %s "
                                   "e lo salvo nelle impostazioni." % (configured, local), True)
        return BackupDirChoice(local, "La cartella delle copie %s non esiste: uso %s "
                               "solo per questa sessione (impostazioni non modificate)."
                               % (configured, local))
    return BackupDirChoice(configured)


def _fit(text: str, width: int) -> str:
    """Pad to a fixed width, or cut with an ellipsis."""
    if len(text) > width:
        return text[:width - 1] + "…"
    return text.ljust(width)


def _mono_font(root) -> tkfont.Font:
    try:
        if "Consolas" in tkfont.families(root):
            return tkfont.Font(root=root, family="Consolas", size=10)
    except tk.TclError:
        pass
    return tkfont.nametofont("TkFixedFont", root=root)


def _other_role(role: str) -> str:
    return "slave" if role == "master" else "master"


def _fmt_date(d: datetime.date | None) -> str:
    return d.strftime("%d/%m/%Y") if d else DASH


def auto_hint(found: dict) -> str:
    """Fixed text under the automatic-switch buttons: what the user must
    still check, i.e. the levels of the menu signal that were not found."""
    parts = [text for key, text in _HINT_PARTS if not found.get(key)]
    if not parts:
        return AUTO_HANDS_OFF
    where = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " e " + parts[-1]
    return "Premi «Esegui passaggio» solo %s. %s" % (where, AUTO_HANDS_OFF)


NOTIFY_KINDS = (advisor.SAVE, advisor.LOAD, advisor.WRONG_SLOT, advisor.OLD_SAVE, advisor.SYNC,
                advisor.BLOCKED)


def default_notify(kind: str) -> None:
    """System sound for an advice that needs attention. Never raises."""
    try:
        if winsound is None:
            return
        loud = kind in (advisor.WRONG_SLOT, advisor.OLD_SAVE, advisor.BLOCKED, autoswitch.FAILED)
        winsound.MessageBeep(winsound.MB_ICONHAND if loud else winsound.MB_ICONASTERISK)
    except Exception:
        pass


class App(tk.Tk):
    def __init__(self, mon, watcher, store, cfg, cfg_path, poll_ms: int = 1000, *,
                 tracker=None, state=None, state_path: str | None = None,
                 snaps=None, notify=None, switcher=None, sender=None, clock=time.monotonic,
                 predumps=None, lock_path=None, sync=None):
        super().__init__()
        self.mon, self.watcher, self.store = mon, watcher, store
        self.cfg, self.cfg_path = cfg, cfg_path
        self.poll_ms = poll_ms
        self._status: monitor.Status | None = None
        self._roster_shown: tuple | None = None
        self._versions_shown: tuple | None = None
        self._versions: list = []
        self._copy_error_shown: str | None = None
        self._poll_error_shown: str | None = None
        # switch panel: exists only with a tracker
        self.tracker = tracker
        self.state = state if state is not None else worldstate.State()
        self.state_path = state_path
        self.snaps = snaps
        self.notify = notify or default_notify
        self._advice: advisor.Advice | None = None
        self._advice_kind: str | None = None
        self._advice_text_logged: str | None = None
        self._switch_error_shown: str | None = None
        self._startup_synced = False
        self._state_dirty = False
        self._state_error_shown: tuple | None = None
        self._state_wait = 0
        self._pair_wait = 0        # F-5: ticks before the pair file not written is tried again
        self._pair_unsaved_seen = False   # F-5b: a pair not written was seen (PAIR_SAVED_AGAIN)
        # automatic switch: buttons exist only with a switcher (and the panel)
        self.switcher, self.sender, self.clock = switcher, sender, clock
        self.predumps = predumps   # dump store; None: no dump before a run
        self.lock_path = lock_path   # auto.lock while a run goes on; None: no lock
        self.sync = sync           # appsync.SyncController; None: the advice of the dates only
        # the stages of a click of a born pair (syncchain.Chain) while they run;
        # with it the automatic switch counts as running, also between two runs
        self._chain = None
        self._chain_accepted: frozenset[str] = frozenset()   # the asks the user said yes to
        self._chain_birth = False       # the chain is the birth of the pair (Task 14)
        self._settle_reloaded = False   # the current SETTLE's reload run is done: its check is due
        self._chain_settled: set[str] = set()   # worlds settled by this chain, not written since
        self.birth_btn = None           # «Fai nascere la coppia»: only with a sync controller
        self._stage_since = 0.0     # when the current stage became due (its wait)
        self._polls = 0             # refreshes done (status and advice read again)
        # the refresh count when the current stage became due; it starts only
        # after a newer refresh (None: the click's own reading is fresh)
        self._stage_poll: int | None = None
        self._auto_job = None      # the one pending auto tick, if any
        self._key_ok = True        # outcome of the key sent on the previous auto tick
        self._restoring = False
        self._auto_error_shown: str | None = None
        self._poll_key: tuple | None = None   # what the previous poll showed (quiet time)
        self._last_change = clock()          # last change in the game, or end of a run
        self._ready_since: float | None = None   # every refresh since then read menu.ready True
        self._unknown_since: float | None = None  # every refresh since then read menu.ready None
        self._run_ended: float | None = None     # end of the last run
        # some refresh read menu.ready True since the game was last seen not
        # running: the menu is recognised in this game run, so no "menu non
        # riconosciuto" fallback
        self._ready_seen = False
        self._stray_watch = False            # a run is watched for saves outside the pair
        self._stray_base: dict | None = None   # foreign slot files when the run started
        self._stray_seen = False             # this run's stray save is already logged
        # this run's source world and its date at the start, and whether a slot
        # event has shown that world saved at that date since (forced save)
        self._run_source: str | None = None
        self._run_date: datetime.date | None = None
        self._run_saved = False

        self.title("Dual Master League")
        self.status_var = tk.StringVar(value=DASH)
        self.world_var = tk.StringVar(value=DASH)
        self.date_var = tk.StringVar(value=DASH)
        self.mono = _mono_font(self)
        self._build()
        notice = getattr(self.sync, "notice", "") if self.sync is not None else ""
        if isinstance(notice, str) and notice:
            self.log(notice)             # e.g. coppia.json found broken (M6)
        if self.tracker is not None:
            self._pin_backups()
        self._tick()   # first refresh now, then every poll_ms

    # -- layout ----------------------------------------------------------
    def _build(self) -> None:
        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")
        ttk.Label(top, text="Stato:").grid(row=0, column=0, sticky="w")
        ttk.Label(top, textvariable=self.status_var).grid(row=0, column=1, columnspan=3, sticky="w")
        ttk.Label(top, text="Mondo:").grid(row=1, column=0, sticky="w")
        ttk.Label(top, textvariable=self.world_var).grid(row=1, column=1, sticky="w", padx=(0, 24))
        ttk.Label(top, text="Data:").grid(row=1, column=2, sticky="w")
        ttk.Label(top, textvariable=self.date_var).grid(row=1, column=3, sticky="w")
        bar = ttk.Frame(top)
        bar.grid(row=2, column=0, columnspan=4, sticky="w", pady=(6, 0))
        self.master_btn = ttk.Button(bar, text="Registra come master",
                                     command=lambda: self._register_world("master"))
        self.slave_btn = ttk.Button(bar, text="Registra come slave",
                                    command=lambda: self._register_world("slave"))
        self.master_btn.pack(side="left", padx=(0, 6))
        self.slave_btn.pack(side="left")

        if self.tracker is not None:
            self._build_switch_panel()

        mid = ttk.Frame(self, padding=(8, 0))
        mid.pack(fill="both", expand=True)
        mid.columnconfigure(0, weight=1)
        mid.columnconfigure(1, weight=1)
        mid.rowconfigure(0, weight=1)
        self.roster_frame = ttk.LabelFrame(mid, text="Rosa")
        self.roster_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 4))
        self.roster_list = tk.Listbox(self.roster_frame, width=52, height=14,
                                      exportselection=False, font=self.mono)
        self.roster_list.pack(fill="both", expand=True, padx=4, pady=4)
        vf = ttk.LabelFrame(mid, text="Copie di sicurezza")
        vf.grid(row=0, column=1, sticky="nsew", padx=(4, 0))
        self.versions_list = tk.Listbox(vf, width=40, height=12,
                                        exportselection=False, font=self.mono)
        self.versions_list.pack(fill="both", expand=True, padx=4, pady=4)
        vbar = ttk.Frame(vf)
        vbar.pack(anchor="w", padx=4, pady=(0, 4))
        self.copy_btn = ttk.Button(vbar, text="Copia ora", command=self._copy_now)
        self.copy_btn.pack(side="left", padx=(0, 6))
        self.restore_btn = ttk.Button(vbar, text="Ripristina", command=self._restore)
        self.restore_btn.pack(side="left")

        lf = ttk.LabelFrame(self, text="Registro")
        lf.pack(fill="x", padx=8, pady=8)
        self.log_list = tk.Listbox(lf, height=5, exportselection=False)
        self.log_list.pack(fill="x", padx=4, pady=4)
        self._set_buttons(False)

    def _build_switch_panel(self) -> None:
        frame = ttk.LabelFrame(self, text="Passaggio tra mondi")
        frame.pack(fill="x", padx=8, pady=(0, 8))
        self.world_vars: dict[str, tk.StringVar] = {}
        for role in config.ROLES:
            self.world_vars[role] = tk.StringVar(value=DASH)
            ttk.Label(frame, textvariable=self.world_vars[role]).pack(anchor="w", padx=4)
        self.advice_var = tk.StringVar(value=DASH)
        bold = tkfont.nametofont("TkDefaultFont", root=self).copy()
        bold.configure(weight="bold")
        self._bold_font = bold   # keep a reference
        ttk.Label(frame, textvariable=self.advice_var, font=bold, wraplength=560,
                  justify="left").pack(anchor="w", padx=4, pady=(4, 2))
        self.recover_btn = ttk.Button(frame, text="Recupera slot", command=self._recover_slot)
        # shown only while the advice is WRONG_SLOT and recovering loses nothing
        self._auto_frame = None
        if self.switcher is not None:
            self._auto_frame = ttk.Frame(frame)
            self._auto_frame.pack(anchor="w", fill="x", padx=4, pady=(0, 4))
            bar = ttk.Frame(self._auto_frame)
            bar.pack(anchor="w")
            self.auto_btn = ttk.Button(bar, text="Esegui passaggio", command=self._start_auto)
            self.stop_btn = ttk.Button(bar, text="Ferma", command=self._stop_auto)
            self.auto_btn.pack(side="left", padx=(0, 6))
            self.stop_btn.pack(side="left")
            if self.sync is not None:
                # shown only while both worlds are registered and the pair is not born
                self.birth_btn = ttk.Button(bar, text=synctext.BIRTH_BUTTON,
                                            command=self._start_birth)
            # the line next to the buttons: the menu line of _menu_gate (a wait,
            # or the warning of a start without a ready menu) when the menu
            # condition is the one thing left, AUTO_DUMPING while the dump is saved
            self.auto_wait_var = tk.StringVar(value="")
            ttk.Label(bar, textvariable=self.auto_wait_var).pack(side="left", padx=(12, 0))
            self.always_var = tk.BooleanVar(self, value=bool(self.cfg.always_save))
            self.always_chk = ttk.Checkbutton(self._auto_frame, text=ALWAYS_SAVE_TEXT,
                                              variable=self.always_var,
                                              command=self._toggle_always_save)
            self.always_chk.pack(anchor="w", pady=(2, 0))
            ttk.Label(self._auto_frame, text=auto_hint(menustate.FOUND), wraplength=560,
                      justify="left").pack(anchor="w", pady=(2, 0))

    # -- helpers ---------------------------------------------------------
    def log(self, text: str) -> None:
        self.log_list.insert("end", "%s  %s" % (datetime.datetime.now().strftime("%H:%M"), text))
        while self.log_list.size() > LOG_MAX:
            self.log_list.delete(0)
        self.log_list.see("end")

    def _set_buttons(self, loaded: bool, role: str = "") -> None:
        """Enable a register button only when a world is loaded and is not
        already registered under that role, and never while the automatic
        switch runs."""
        if self._auto_running():
            loaded = False
        self.master_btn.configure(state="normal" if loaded and role != "master" else "disabled")
        self.slave_btn.configure(state="normal" if loaded and role != "slave" else "disabled")

    def _clear_world(self) -> None:
        self.world_var.set(DASH)
        self.date_var.set(DASH)
        self._show_roster(())
        self._set_buttons(False)

    def _show_roster(self, roster) -> None:
        rows = tuple("%s %s" % (_fit(p.name, NAME_WIDTH), _fmt_date(p.contract_end))
                     for p in roster)
        if rows == self._roster_shown:
            return
        self._roster_shown = rows
        self.roster_list.delete(0, "end")
        for r in rows:
            self.roster_list.insert("end", r)
        self.roster_frame.configure(text="Rosa (%d)" % len(rows) if rows else "Rosa")

    def _show_versions(self) -> None:
        versions = list(self.store.list())
        rows = tuple("%4d  %s  %s%s" % (v.number, v.created.strftime("%d/%m %H:%M"),
                                        REASON_TEXT.get(v.reason, v.reason),
                                        " (incompleta)" if getattr(v, "incomplete", False) else "")
                     for v in versions)
        self._versions = versions
        if rows == self._versions_shown:
            return
        self._versions_shown = rows
        self.versions_list.delete(0, "end")
        for r in rows:
            self.versions_list.insert("end", r)

    # -- timer / refresh -------------------------------------------------
    def _tick(self) -> None:
        try:
            self.refresh()
        finally:
            self.after(self.poll_ms, self._tick)

    def _now(self) -> float | None:
        """The sync controller's clock (`SyncController.clock`, the one of its
        timings); None without a controller or a clock that does not answer."""
        clock = getattr(self.sync, "clock", None) if self.sync is not None else None
        if not callable(clock):
            return None
        try:
            return float(clock())
        except Exception:
            return None

    def _spent(self, what: str, t0: float | None) -> None:
        """Record the seconds since `t0` (`_now`) as `what` in the controller's
        timings (`SyncController.record_time`); never raises."""
        if t0 is None:
            return
        t1 = self._now()
        record = getattr(self.sync, "record_time", None)
        if t1 is None or not callable(record):
            return
        try:
            record(what, t1 - t0)
        except Exception:
            pass

    def refresh(self) -> None:
        """One check of the game, run on the window's own (Tk) thread once a
        second: what it costs is time the window does not respond, so it is
        timed whole (`refresh`), and its poll (`poll`)."""
        t0 = self._now()
        try:
            self._refresh()
        finally:
            self._spent("refresh", t0)

    def _refresh(self) -> None:
        try:
            t0 = self._now()
            try:
                status = self.mon.poll()
            finally:
                self._spent("poll", t0)
            self._status = status
            self.status_var.set(status.state)
            if status.state == monitor.LOADED:
                if status.role in config.ROLES:
                    self.world_var.set("%s (%s)" % (status.club.name, status.role))
                else:
                    self.world_var.set("%s (non registrato)" % status.club.name)
                self.date_var.set(_fmt_date(status.date))
                self._show_roster(status.roster)
                self._set_buttons(True, status.role)
            else:
                self._clear_world()
            self._poll_error_shown = None
        except Exception as e:
            self._status = None
            self.status_var.set(READ_ERROR)
            self._clear_world()
            if str(e) != self._poll_error_shown:
                self._poll_error_shown = str(e)
                self.log("Errore di lettura del gioco: %s" % e)
        try:
            version = self.watcher.check()
            if version is not None:
                self.log("Copia automatica n. %d" % version.number)
            err = getattr(self.watcher, "last_error", None)
            if err is None:
                self._copy_error_shown = None
            elif err != self._copy_error_shown:
                self._copy_error_shown = err
                self.log("Copia automatica non riuscita: i salvataggi non sono "
                         "protetti. Dettaglio: %s" % err)
        except Exception as e:
            self.log("Errore nella copia automatica: %s" % e)
        if self.tracker is not None:
            try:
                self._update_switch()
                self._switch_error_shown = None
            except Exception as e:
                if str(e) != self._switch_error_shown:
                    self._switch_error_shown = str(e)
                    self.log("Errore nel passaggio tra mondi: %s" % e)
        self._polls += 1   # status and advice of this refresh are in place
        try:
            self._show_versions()
        except Exception as e:
            self.log("Errore nell'elenco copie: %s" % e)
        self._note_change()
        self._note_ready()
        if self._auto_running():
            self._check_stray()
        self._update_auto_buttons()

    def _note_change(self) -> None:
        """Remember when the game last changed, for the quiet time."""
        st, adv = self._status, self._advice
        key = (((st.state, st.role, st.date) if st is not None else (None, None, None))
               + ((adv.kind, adv.role) if adv is not None else (None, None)))
        if key != self._poll_key:
            self._poll_key = key
            self._last_change = self.clock()

    def _note_ready(self) -> None:
        """Remember since when every refresh read the menu as ready, and
        since when every refresh read it as unknown (a world loaded, ready
        None); a read error, no world loaded or any other reading starts each
        over. Also whether any refresh read it as ready in this game run:
        only a refresh that sees the game not running starts that over (the
        status carries no process id, so a new process is seen only through
        it); a read error, no world loaded, another world or date do not."""
        st = self._status
        if st is not None and st.state == monitor.NO_GAME:
            self._ready_seen = False
        loaded = st is not None and st.state == monitor.LOADED
        m_ready = getattr(st, "menu", menustate.UNKNOWN).ready if loaded else None
        ready = m_ready is True
        unknown = loaded and m_ready is None
        if ready:
            self._ready_seen = True
        if not ready:
            self._ready_since = None
        elif self._ready_since is None:
            self._ready_since = self.clock()
        if not unknown:
            self._unknown_since = None
        elif self._unknown_since is None:
            self._unknown_since = self.clock()

    # -- switch panel ----------------------------------------------------
    def _world_of(self, role: str) -> config.World:
        return self.cfg.master if role == "master" else self.cfg.slave

    def _pin_backups(self) -> None:
        """Tell the backup store which files must never be rotated away: the
        newest copy of each world's last good file."""
        keep = {}
        for role in config.ROLES:
            good = worldstate.last_good_of(self.state, role)
            if good is not None:
                keep[backups.slot_filename(self._world_of(role).slot)] = good
        self.store.keep = keep

    def _save_state(self, old: worldstate.State) -> None:
        if self.state != old and self.state_path:
            self._state_dirty = True
        self._flush_state(force=True)

    def _flush_state(self, force: bool = False) -> None:
        """Write the state file if it is out of date; after a failure it is
        retried every STATE_RETRY_TICKS ticks and logged once per distinct error
        kind (the text holds a random temp name, so it is not compared)."""
        if not self._state_dirty or not self.state_path:
            return
        if not force and self._state_wait > 0:
            self._state_wait -= 1
            return
        try:
            worldstate.save(self.state, self.state_path)
        except OSError as e:
            self._state_wait = STATE_RETRY_TICKS
            key = (type(e), getattr(e, "winerror", None), e.errno)
            if key != self._state_error_shown:
                self._state_error_shown = key
                self.log("Impossibile salvare lo stato dei mondi: %s" % e)
            return
        self._state_dirty = False
        self._state_error_shown = None
        self._state_wait = 0

    def _set_last_good(self, role: str, sha: str, content: worldstate.Content) -> None:
        """Last good set from something other than a fresh attributed save: the
        file becomes the newest known save of its world (a restored older file is
        the world's own line again)."""
        if worldstate.last_good_of(self.state, role) != sha:
            self.state = worldstate.remember(self.state, sha, content.role, content.date)
        self.state = worldstate.set_last_good(self.state, role, sha)

    def flush_on_close(self) -> None:
        """When the window closes: stop a running automatic switch first (no
        key after this), then one last attempt to write the state file."""
        try:
            self._halt(AUTO_CLOSED, sound=False)
        except Exception:
            pass
        try:
            self._flush_state(force=True)
        except Exception:
            pass
        try:
            self._flush_pair(force=True)
        except Exception:
            pass

    def _unsaved_pair(self) -> str:
        """F-5: the controller's line of a pair decided in memory whose file could not
        be written, "" when there is none."""
        text = getattr(self.sync, "unsaved", "") if self.sync is not None else ""
        return text if isinstance(text, str) else ""

    def _pair_saved_check(self) -> None:
        """F-5b: PAIR_SAVED_AGAIN logged once whenever a pair not written is on disk
        again, whoever wrote it (this window's timer, an action's own retry, a
        restore)."""
        if self._unsaved_pair():
            self._pair_unsaved_seen = True
        elif self._pair_unsaved_seen:
            self._pair_unsaved_seen = False
            self.log(synctext.PAIR_SAVED_AGAIN)

    def _flush_pair(self, force: bool = False) -> None:
        """F-5 (ruling R72): a pair the controller could not write to coppia.json is
        written again every STATE_RETRY_TICKS ticks (and once more, `force`, when the
        window closes); the line is logged once it is on disk. Every action of the
        controller tries first as well."""
        self._pair_saved_check()
        if not self._unsaved_pair():
            self._pair_wait = 0
            return
        if not force and self._pair_wait > 0:
            self._pair_wait -= 1
            return
        if self.sync.retry_save():
            self._pair_wait = STATE_RETRY_TICKS
            return
        self._pair_wait = 0
        self._pair_saved_check()

    def _pair_not_written(self) -> str:
        """F-5b (ruling R73): before a restore or a registration, the pair the
        controller could not write is written first (`retry_save`); "" when memory
        and disk agree, else the line that refuses the action (nothing moved)."""
        retry = getattr(self.sync, "retry_save", None) if self.sync is not None else None
        if not callable(retry):
            return ""
        self._pair_saved_check()
        line = retry()
        self._pair_saved_check()
        return line if isinstance(line, str) else ""

    def confirm_close(self) -> bool:
        """F-5b (ruling R73): whether the window may close. A pair the controller
        could not write is tried once more; while it still cannot be written the user
        is asked (CLOSE_UNSAVED: the pair decided is lost), "no" by default."""
        try:
            self._flush_pair(force=True)
        except Exception:
            pass
        if not self._unsaved_pair():
            return True
        return bool(messagebox.askyesno(CLOSE_TITLE, synctext.CLOSE_UNSAVED,
                                        icon=messagebox.WARNING, default=messagebox.NO))

    def _sync_startup(self) -> None:
        """Once, at startup: a slot already holding its own world's save is
        that world's last good file."""
        old = self.state
        for role in config.ROLES:
            sha = self.tracker.current.get(role)
            content = worldstate.content_of(self.state, sha)
            if content is not None and content.role == role:
                self._set_last_good(role, sha, content)
        self._save_state(old)

    def _update_switch(self) -> None:
        self._advice = None   # a failed update must not leave stale advice behind
        errors: set[str] = set()
        for event in self.tracker.check(self._status):
            try:
                self._handle_event(event)
            except Exception as e:
                if str(e) not in errors:
                    errors.add(str(e))
                    self.log("Errore nel passaggio tra mondi: %s" % e)
        if not self._startup_synced:
            self._startup_synced = True
            self._sync_startup()
        self._flush_state()
        self._flush_pair()
        self._pin_backups()
        for role in config.ROLES:
            self.world_vars[role].set(self._world_line(role))
        if self.tracker.changing():
            # a save is being written: no advice now, the previous kind is kept
            self.advice_var.set(SAVING_TEXT)
            if self.recover_btn.winfo_manager():
                self.recover_btn.pack_forget()
            return
        advice = advisor.advise(self.cfg, self.state, self.tracker.current, self._status,
                                self.watcher.is_current_protected(),
                                sync=self.sync.view(self._status, self.tracker.current)
                                if self.sync else None)
        advice = self._slot_file_hint(advice)
        self._advice = advice
        if advice.kind != self._advice_kind:
            self._advice_kind = advice.kind
            if advice.kind in NOTIFY_KINDS:
                self.notify(advice.kind)
        # a birth left open: the line says how to go on (the advice stays the dates')
        text = (self._birth_hold() if not self._auto_running() else "") or advice.text
        if text != self._advice_text_logged:
            self._advice_text_logged = text
            self.log("Consiglio: %s" % text)
        shown = text
        if ((advice.kind == advisor.WAIT_COPY or advisor.WAIT_COPY_PHRASE in advice.text)
                and getattr(self.watcher, "last_error", None)):
            shown += COPY_FAILED_TEXT
        self.advice_var.set(shown)
        if advice.kind == advisor.WRONG_SLOT and advice.recover:
            if not self.recover_btn.winfo_manager():
                where = {"before": self._auto_frame} if self._auto_frame is not None else {}
                self.recover_btn.pack(anchor="w", padx=4, pady=(0, 4), **where)
        elif self.recover_btn.winfo_manager():
            self.recover_btn.pack_forget()

    def _slot_file_hint(self, advice: advisor.Advice) -> advisor.Advice:
        """A slot whose file is missing or unreadable cannot be loaded and saved
        to be learned: say what is wrong instead."""
        if advice.kind != advisor.LEARN or advice.role not in config.ROLES:
            return advice
        w = self._world_of(advice.role)
        if advice.role in self.tracker.unreadable():
            text = "Il file dello slot %d non è leggibile." % w.slot
        elif advice.role in self.tracker.missing():
            text = ("Il file dello slot %d non c'è: crea o salva nel gioco la Master League di %s "
                    "nello slot %d." % (w.slot, w.club_name or "slot %d" % w.slot, w.slot))
        else:
            return advice
        return dataclasses.replace(advice, text=text)

    def _world_line(self, role: str) -> str:
        w = self._world_of(role)
        label = role.capitalize()
        if w.club_token is None:
            return "%s: non registrato" % label
        content = worldstate.content_of(self.state, self.tracker.current.get(role))
        if role in self.tracker.unreadable():
            what = "file assente o illeggibile"
        elif role in self.tracker.missing():
            what = "file assente"
        elif content is None:
            what = "non rilevata"
        elif content.role != role:
            what = "contiene %s" % (self._world_of(content.role).club_name or content.role)
        else:
            what = "salvata al %s" % _fmt_date(content.date)
        return "%s: %s — slot %d — %s" % (label, w.club_name, w.slot, what)

    def _handle_event(self, event: slots.SlotEvent) -> None:
        if (self._auto_running() and self.switcher.phase == autoswitch.WAIT_SAVED
                and self._run_source is not None
                and event.role == event.loaded_role == self._run_source
                and event.date is not None and event.date == self._run_date):
            # the run's world saved in its own slot at the start date, after the
            # run's last save key: an earlier event proves nothing about this save
            self._run_saved = True
        slot = self._world_of(event.role).slot
        old = self.state
        self.state = slots.apply(self.state, event)
        if event.loaded_role is None:
            known = worldstate.content_of(self.state, event.sha256)
            if known is not None and known.role == event.role:
                # the slot is back to its own world's save: it is the last good one
                self._set_last_good(event.role, event.sha256, known)
                self._save_state(old)
            if known is not None:
                self.log("Lo slot %d ora contiene %s al %s."
                         % (slot, self._world_of(known.role).club_name or known.role,
                            _fmt_date(known.date)))
            else:
                self.log("Lo slot %d è cambiato: contenuto non rilevato." % slot)
            return
        self._save_state(old)
        self.log("Salvataggio rilevato: %s al %s nello slot %d."
                 % (self._world_of(event.loaded_role).club_name, _fmt_date(event.date), slot))
        if event.loaded_role == event.role and self.snaps is not None:
            # on the window's thread too: timed (`photo`), read, compressed and written
            t0 = self._now()
            try:
                block = self.mon.read_loaded_block()
                if block is not None and blockmap.current_date(block) == event.date:
                    # the outside region with the block: found afresh, its base moves at every load
                    for line in appsync.save_photographs(self.snaps, event.role, block, event.date,
                                                         event.sha256, self.mon.read_region()):
                        self.log(line)
            except Exception as e:
                self.log("Copia del mondo non riuscita: %s" % e)
            finally:
                self._spent("photo", t0)

    def _recover_slot(self) -> None:
        if self._auto_running():
            return   # the button is disabled too; never touch a slot while a run goes on
        self.refresh()   # the advice may be stale
        advice = self._advice
        if self.tracker is not None and self.tracker.changing():
            msg = "Salvataggio in corso: riprova tra poco."
            self.log(msg)
            messagebox.showinfo("Recupera slot", msg)
            return
        if advice is None or advice.kind != advisor.WRONG_SLOT:
            msg = "Non c'è più nessuno slot da recuperare."
            self.log(msg)
            messagebox.showinfo("Recupera slot", msg)
            return
        if not advice.recover:
            msg = "Recupero non sicuro adesso: segui il consiglio."
            self.log(msg)
            messagebox.showinfo("Recupera slot", msg)
            return
        w = self._world_of(advice.role)
        name = backups.slot_filename(w.slot)
        good = worldstate.last_good_of(self.state, advice.role)
        try:
            number = self.store.find_version(name, good) if good is not None else None
        except OSError as e:
            msg = "Impossibile leggere le copie di sicurezza: %s" % e
            self.log(msg)
            messagebox.showerror("Recupera slot", msg)
            return
        if number is None:
            msg = "Nessuna copia contiene lo slot %d com'era prima." % w.slot
            self.log(msg)
            messagebox.showinfo("Recupera slot", msg)
            return
        if not messagebox.askyesno("Recupera slot",
                                   "Recuperare lo slot %d (%s) dalla copia n. %d? "
                                   "L'altro slot non viene toccato."
                                   % (w.slot, w.club_name or DASH, number)):
            return
        self._run_restore(number, only=(name,), title="Recupera slot",
                          done="Recuperato lo slot %d dalla copia n. %d." % (w.slot, number))

    # -- automatic switch ------------------------------------------------
    def _auto_running(self) -> bool:
        """A run of the engine goes on, or a sync chain (also between two runs)."""
        return self._chain is not None or (self.switcher is not None and self.switcher.running())

    def _update_auto_buttons(self) -> None:
        """While a run goes on only «Ferma» works. «Esegui passaggio» only when
        the engine can start from the last poll, no restore is running and the
        menu signal allows it (see _auto_can_start and _menu_gate)."""
        running = self._auto_running()
        st = self._status
        loaded = st is not None and st.state == monitor.LOADED
        self._set_buttons(loaded, st.role if loaded else "")
        state = "disabled" if running else "normal"
        self.restore_btn.configure(state=state)
        self.copy_btn.configure(state=state)   # no slot copy while the run makes the game save
        if self.tracker is None or self.switcher is None:
            return
        self.recover_btn.configure(state=state)
        self.always_chk.configure(state=state)
        try:
            ready = self._auto_can_start(need_quiet=False)
            can, line, _ = self._menu_gate() if ready else (False, "", False)
            self._auto_error_shown = None
        except Exception as e:
            ready = can = False
            line = ""
            if str(e) != self._auto_error_shown:
                self._auto_error_shown = str(e)
                self.log("Errore nel passaggio automatico: %s" % e)
        self.auto_btn.configure(state="normal" if can else "disabled")
        self.stop_btn.configure(state="normal" if running else "disabled")
        # a line only when the menu condition is the one thing left
        self.auto_wait_var.set(line if ready else "")
        if self.birth_btn is not None:
            self._update_birth_button()

    def _update_birth_button(self) -> None:
        """«Fai nascere la coppia» is shown while both worlds are registered and
        the pair is not born; it works under the conditions of «Esegui
        passaggio» without the advice (see _birth_can_start)."""
        shown = self._birth_shown()
        if shown and not self.birth_btn.winfo_manager():
            self.birth_btn.pack(side="left", padx=(6, 0), after=self.stop_btn)
        elif not shown and self.birth_btn.winfo_manager():
            self.birth_btn.pack_forget()
        try:
            can = shown and self._birth_can_start()
        except Exception:
            can = False
        self.birth_btn.configure(state="normal" if can else "disabled")

    def _birth_shown(self) -> bool:
        p = getattr(self.sync, "pair", None) if self.sync is not None else None
        return (isinstance(p, pair.Pair) and not p.born
                and self.cfg.master.club_token is not None and self.cfg.slave.club_token is not None)

    def _birth_can_start(self) -> bool:
        """The birth may start now, from the last poll: what «Esegui passaggio»
        needs except the advice (the pair is not born: the advice is the one of
        the dates): a registered world loaded, the engine idle, no run, no
        restore, and the menu gate."""
        st = self._status
        return (self._birth_shown() and self.switcher is not None and self.sender is not None
                and self.tracker is not None and not self._restoring
                and not self._auto_running() and st is not None
                and self.switcher.can_start_reload(st) and self._menu_gate()[0])

    def _quiet(self) -> bool:
        return self.clock() - self._last_change >= QUIET_TIME - 1e-9

    def _ready_quiet(self) -> bool:
        """The menu read ready in every refresh of the last QUIET_READY
        seconds, and the last run ended at least QUIET_READY seconds ago."""
        now = self.clock()
        return (self._ready_since is not None
                and now - self._ready_since >= QUIET_READY - 1e-9
                and (self._run_ended is None or now - self._run_ended >= QUIET_READY - 1e-9))

    def _menu_gate(self) -> tuple[bool, str, bool]:
        """The menu part of «Esegui passaggio», from the last poll: (whether
        it allows a start, the line next to the buttons, whether it allows it
        only through the "menu non riconosciuto" fallback). Unknown (None)
        never counts as yes: it allows a start, with the AUTO_UNREADABLE
        warning, only once both the quiet time is over and every refresh of
        the last QUIET_TIME seconds read it as unknown (a game where the
        signal is not available at all), never in a short gap between two
        known readings."""
        st = self._status
        m = getattr(st, "menu", menustate.UNKNOWN) if st is not None else menustate.UNKNOWN
        if m.ready is False:
            if m.clear is False:
                # the reader gives clear=False only with ready=False: a
                # submenu or dialog is open (it also blocks the fallback)
                return False, AUTO_CLEAR, False
            # the counters of level 1 may read otherwise on another game: after
            # the quiet time the button works anyway, with a warning, unless
            # the cursor is seen off «Avanzamento» or a refresh read the menu
            # ready since DualML started or last saw the game closed (then
            # ready=False means "off the menu", e.g. a scene after an "avanti")
            if not self._ready_seen and m.on_advance is not False and self._quiet():
                return True, AUTO_UNRECOGNISED, True
            return False, AUTO_MENU_WAIT, False
        if m.on_advance is False:
            return False, AUTO_ON_ADVANCE, False
        if m.clear is False:
            return False, AUTO_CLEAR, False
        if m.ready is True:
            ok = self._ready_quiet()
            return ok, "" if ok else AUTO_WAIT, False
        ok = (self._quiet() and self._unknown_since is not None
              and self.clock() - self._unknown_since >= QUIET_TIME - 1e-9)
        return ok, AUTO_UNREADABLE if ok else AUTO_WAIT, False

    def _auto_can_start(self, need_quiet: bool = True) -> bool:
        """Whether «Esegui passaggio» may start a run now, from the status and
        advice of the last periodic poll. With need_quiet=False the menu
        condition (_menu_gate: menu signal and quiet times) is left out, to
        tell whether it is the only thing missing. May raise what
        switcher.can_start raises."""
        st, adv = self._status, self._advice
        return (self.switcher is not None and self.sender is not None
                and self.tracker is not None and not self._restoring
                and not self._auto_running() and st is not None and adv is not None
                and (self.switcher.can_start(st, adv) or self._can_start_sync(st, adv))
                and not self._birth_hold()
                and (not need_quiet or self._menu_gate()[0]))

    def _birth_hold(self) -> str:
        """Why the plain switch by dates must not run now, "" when it may.

        A pair not born whose birth left something open: a birth write not
        checked yet, a stop of the pair, or the slave born and the master not.
        The game's memory (or a save file) may then hold a written block, and a
        plain run sends save keys (always, with «Salva sempre prima di uscire»):
        it would save that block unverified, or leave the birth half done
        (Global Constraints: "no save key is ever sent after it"; Review Focus
        5). The birth button is the way to go on. A pair file found broken at
        the start (M6) holds too, until a restore or a new registration: the
        pair it described is not known. With no controller, a born
        pair or a pair no birth touched: "". A pair the controller could not write
        (F-5) holds too, born or not, until its file is written."""
        unsaved = self._unsaved_pair()
        if unsaved:
            return unsaved
        if self.sync is not None and getattr(self.sync, "broken", False) is True:
            # coppia.json set aside, or not readable now (R30): the pair is not known
            hold = getattr(self.sync, "hold", "")
            return hold if isinstance(hold, str) and hold else synctext.PAIR_BROKEN
        p = getattr(self.sync, "pair", None) if self.sync is not None else None
        if not isinstance(p, pair.Pair) or p.born:
            return ""
        names = synctext.Names(self.cfg.master.club_name or "slot %d" % self.cfg.master.slot,
                               self.cfg.slave.club_name or "slot %d" % self.cfg.slave.slot)
        if p.blocked:
            data, version = appsync.decode_detail(p.blocked_detail)
            return synctext.blocked(p.blocked, names, data, version)
        if p.pending is not None:
            st = self._status
            if (st is not None and st.state == monitor.LOADED and st.role == p.pending.role):
                return synctext.BIRTH_PENDING_HERE % p.pending.role
            return synctext.BIRTH_PENDING % (p.pending.role, self._world_of(p.pending.role).slot)
        if p.birth_stage == "slave_done":
            return synctext.BIRTH_FINISH % self.cfg.master.slot
        return ""

    def _born(self) -> bool:
        """A sync controller with a born pair: a click runs the chain of stages."""
        p = getattr(self.sync, "pair", None) if self.sync is not None else None
        return getattr(p, "born", False) is True

    def _can_start_sync(self, st, adv) -> bool:
        """The SYNC advice of a born pair: the step of the loaded world runs on it
        (write, then save and reload the same world)."""
        return adv.kind == advisor.SYNC and self._born() and self.switcher.can_start_reload(st)

    def _fresh_menu_agrees(self, status, unrecognised: bool) -> bool:
        """One fresh menu reading at the click (the poll may be up to a
        refresh old: a submenu may have opened since). It says no when any
        field reads False (through the "menu non riconosciuto" fallback
        ready=False is expected: only on_advance or clear False), or when
        the poll read ready and the fresh reading does not. A reading that
        cannot be taken counts as all unknown. Used for this check only: the
        stored status is not replaced."""
        try:
            fresh = self.mon.read_menu()
            if not isinstance(fresh, menustate.MenuState):
                fresh = menustate.UNKNOWN
        except Exception:
            fresh = menustate.UNKNOWN
        if getattr(status, "menu", menustate.UNKNOWN).ready is True and fresh.ready is not True:
            return False
        fields = (fresh.on_advance, fresh.clear) + (() if unrecognised else (fresh.ready,))
        return all(f is not False for f in fields)

    def _start_auto(self) -> None:
        """«Esegui passaggio»: the only way a run starts. One click, one run."""
        if (self.switcher is None or self.sender is None or self.tracker is None
                or self._restoring or self._auto_running()):
            return
        # status and advice of the last periodic poll: no extra poll here, the
        # save files keep the refresh cadence (only the menu is read again,
        # see _fresh_menu_agrees)
        status, advice = self._status, self._advice
        locked = False
        try:
            if not self._auto_can_start():
                self.log(AUTO_REFUSED)
                self._update_auto_buttons()
                return
            from_load = advice.kind == advisor.LOAD
            # the same poll as the check above
            _, gate_line, unrecognised = self._menu_gate()
            unreadable = gate_line == AUTO_UNREADABLE
            if not self._fresh_menu_agrees(status, unrecognised):
                self.log(AUTO_REFUSED)
                self._update_auto_buttons()
                return
            if self._born():
                self._start_chain(status)
                return
            # a start from a ready reading: the engine holds the keys while the
            # menu does not read ready, an unknown reading included
            require_ready = getattr(status, "menu", menustate.UNKNOWN).ready is True
            # the lock before the dump: restoredump must not write while the
            # dump is saved; taken back on every path that starts no run
            self._write_lock()
            locked = True
            if self.predumps is not None and not self._dump_before_start(status):
                self._remove_lock()
                self._update_auto_buttons()
                return
            force_save = bool(self.cfg.always_save)   # the option as it is at the click
            if not self.sender.focus_game():
                self.log(AUTO_FOCUS)   # the engine waits in FOCUS
            self.switcher.start(self.clock(), status, advice, trust_ready=not unrecognised,
                                force_save=force_save, require_ready=require_ready)
            self._run_source, self._run_date = status.role, status.date
            self._run_saved = False
        except Exception as e:
            if self._auto_running():
                self._halt(AUTO_ERROR % e)   # logs it, removes the lock
            else:
                if locked:
                    self._remove_lock()
                self.log(AUTO_ERROR % e)
                self._update_auto_buttons()
            return
        self._key_ok = True
        self._stray_base = self._foreign_saves()
        self._stray_seen = False
        self._stray_watch = True
        if from_load:
            self.log(AUTO_STARTED_LOAD_SAVE if force_save else AUTO_STARTED_LOAD)
        else:
            self.log(AUTO_STARTED)
        if unrecognised:
            self.log(AUTO_UNRECOGNISED)
        if unreadable:
            self.log(AUTO_UNREADABLE)
        if self.predumps is not None:
            self._update_auto_buttons()   # drops the "Salvo il dump…" line
        self._auto_tick()

    def _start_birth(self) -> None:
        """«Fai nascere la coppia»: the birth's preflight, then its chain of
        stages, driven as the chain of «Esegui passaggio» (Task 12)."""
        if (self.sync is None or self.switcher is None or self.sender is None
                or self.tracker is None or self._restoring or self._auto_running()):
            return
        status = self._status
        try:
            if not self._birth_can_start():
                self.log(AUTO_REFUSED)
                self._update_auto_buttons()
                return
            _, _, unrecognised = self._menu_gate()
            if not self._fresh_menu_agrees(status, unrecognised):
                self.log(AUTO_REFUSED)
                self._update_auto_buttons()
                return
            self._start_chain(status, birth=True)
        except Exception as e:
            if self._auto_running():
                self._halt(AUTO_ERROR % e)
            else:
                self.log(AUTO_ERROR % e)
                self._update_auto_buttons()

    def _toggle_always_save(self) -> None:
        """«Salva sempre prima di uscire»: the settings file is written at once;
        if it cannot be, the checkbox goes back. Only the settings change: the
        engine and the monitor are not touched (the next click reads the option)."""
        if self._auto_running():
            self.always_var.set(bool(self.cfg.always_save))   # disabled too
            return
        new_cfg = dataclasses.replace(self.cfg, always_save=bool(self.always_var.get()))
        try:
            config.save(new_cfg, self.cfg_path)
        except Exception as e:
            self.log(SETTINGS_SAVE_FAILED % e)
            self.always_var.set(bool(self.cfg.always_save))
            return
        self.cfg = new_cfg

    def _dump_before_start(self, status: monitor.Status) -> bool:
        """Save a dump of the loaded block before the first key. False, with
        the reason logged, when the run must not start: the block cannot be
        read, it is not the world `status` shows, or the dump cannot be
        written. Runs in the window thread: the click waits for the write."""
        reason = None
        try:
            self.auto_wait_var.set(AUTO_DUMPING)
            self.update_idletasks()
            block = self.mon.read_loaded_block()
            if block is None:
                reason = DUMP_UNREADABLE
            elif (blockmap.user_club_token(block) != status.club.token
                    or blockmap.current_date(block) != status.date):
                reason = DUMP_CHANGED
            else:
                info = self.predumps.save(status.role, status.club.token, status.club.name,
                                          block, status.date)
                self.log(DUMP_SAVED % (info.number, status.club.name, _fmt_date(status.date)))
                return True
        except Exception as e:
            reason = str(e)
        self.log(DUMP_REFUSED % reason)
        return False

    # -- saves outside the pair during a run -------------------------------
    def _foreign_saves(self) -> dict[str, tuple] | None:
        """(size, mtime_ns) of each slot file in the save folder outside the
        registered pair; None if the folder cannot be listed. Only scandir and
        stat: nothing is opened, read or copied."""
        try:
            own = {backups.slot_filename(self.cfg.master.slot),
                   backups.slot_filename(self.cfg.slave.slot)}
            found = {}
            with os.scandir(self.cfg.save_dir) as entries:
                for entry in entries:
                    if entry.name in own or not _SLOT_FILE.fullmatch(entry.name):
                        continue
                    try:
                        if not entry.is_file():
                            continue
                        st = entry.stat()
                    except OSError:
                        continue
                    found[entry.name] = (st.st_size, st.st_mtime_ns)
            return found
        except Exception:
            return None   # missing folder, no permission: nothing detected

    def _stray_slot(self) -> int | None:
        """Lowest slot outside the pair written since the run started, or None."""
        now = self._foreign_saves()
        if now is None:
            return None
        if self._stray_base is None:
            self._stray_base = now   # the start listing failed: this one is the reference
            return None
        written = [name for name, sig in now.items() if self._stray_base.get(name) != sig]
        if not written:
            return None
        return min(backups.slot_of_filename(name) for name in written)

    def _check_stray(self) -> None:
        """From refresh only, while a run goes on: a stray save stops the run."""
        if not self._stray_watch or self._stray_seen:
            return
        n = self._stray_slot()
        if n is not None:
            self._stray_seen = True
            self._halt(AUTO_STRAY % n)

    def _end_stray_watch(self) -> None:
        """Once when a run ends: a stray save not yet reported is logged."""
        if not self._stray_watch:
            return
        self._stray_watch = False
        if not self._stray_seen:
            n = self._stray_slot()
            if n is not None:
                self._stray_seen = True
                self.log(AUTO_STRAY_NOTE % n)
        self._stray_base = None

    def _stop_auto(self) -> None:
        """«Ferma»."""
        self._halt(AUTO_STOPPED)

    def _halt(self, reason: str, sound: bool = True) -> None:
        """Stop a run from outside the engine: the loop is cancelled first, no
        key after this. The reason is logged here, once: no later tick runs to
        deliver it again (a new start clears it in the engine). A sync chain
        ends with it, also between two of its runs."""
        if not self._auto_running():
            return
        self._cancel_auto_job()
        self.switcher.stop(reason)
        self.log(reason)
        self._end_auto(sound, halted=True)

    def _cancel_auto_job(self) -> None:
        if self._auto_job is not None:
            job, self._auto_job = self._auto_job, None
            try:
                self.after_cancel(job)
            except Exception:
                pass

    def _end_auto(self, sound: bool = True, halted: bool = False) -> None:
        """The run is over: no pending tick, the stray-save check, the final
        sound, buttons back after the quiet time. In a sync chain: a run of a
        RELOAD or SWITCH stage that ended DONE moves the chain to its next
        stage, the reload run of a SETTLE to the settle's check; anything else
        (a FAILED run, `halted` by «Ferma», the window closing, a stray
        save...) ends the chain with no further stage."""
        self._cancel_auto_job()
        if self._chain is not None:
            self._run_source = self._run_date = None
            self._run_saved = False
            self._last_change = self._run_ended = self.clock()
            stage = self._chain.current()
            if stage is not None:
                ok = (not halted
                      and stage.kind in (syncchain.RELOAD, syncchain.SWITCH, syncchain.SETTLE)
                      and not self.switcher.running() and self.switcher.phase == autoswitch.DONE)
                if ok and stage.kind == syncchain.SETTLE:
                    self._settle_reloaded = True      # the settle's check is due, after a reading
                else:
                    self._chain.done("ok" if ok else "failed")
            if self._chain.failed() or self._chain.finished():
                self._finish_chain(sound)
            else:
                self._update_auto_buttons()
                self._stage_begin()
            return
        self._remove_lock()
        self._run_source = self._run_date = None
        self._run_saved = False
        self._last_change = self._run_ended = self.clock()
        self._end_stray_watch()
        if sound:
            self.notify(autoswitch.DONE if self.switcher.phase == autoswitch.DONE
                        else autoswitch.FAILED)
        self._update_auto_buttons()

    # -- the chain of sync stages (a born pair) ---------------------------------
    def _start_chain(self, status: monitor.Status, birth: bool = False) -> None:
        """«Esegui passaggio» with a born pair (or, with `birth`, «Fai nascere
        la coppia»), after the checks of the click: the preflight (a stop:
        told, nothing started, no lock), the question of its asks (no: nothing
        started), then the first stage. A stage starts only here, right after a
        synchronous stage (WRITE, TABLES, VERIFY, the check of a SETTLE, BORN) that went
        well, or from `_end_auto` of a run that ended DONE."""
        current = dict(self.tracker.current)
        pre = (self.sync.birth_preflight(status, current) if birth
               else self.sync.preflight(status, current))
        title = synctext.BIRTH_BUTTON if birth else "Passaggio"
        for note in pre.notes:                        # e.g. the master's tables not copied
            self.log(note)
        if pre.stop:
            self.log(pre.stop)
            self._update_auto_buttons()
            messagebox.showwarning(title, pre.stop)
            return
        if not pre.stages:
            self.log(AUTO_REFUSED)
            self._update_auto_buttons()
            return
        if pre.question and not messagebox.askyesno(title, pre.question):
            self._update_auto_buttons()
            return
        if self._restoring or self._auto_running():   # the dialog let other events in
            return
        self._chain = syncchain.Chain(pre.stages)
        self._chain_birth = birth
        self._settle_reloaded = False
        self._chain_settled = set()
        self._chain_accepted = frozenset(pre.accepted)
        self._key_ok = True
        self._stray_base = self._foreign_saves()
        self._stray_seen = False
        self._stray_watch = True                      # for the whole chain
        self._update_auto_buttons()
        self._stage_begin(fresh=False)

    def _stage_begin(self, fresh: bool = True) -> None:
        """The chain's current stage is due: auto.lock again, then the stage
        runs when the game is ready for it, else it waits. With `fresh` it
        waits at least for the next refresh: the stage before it changed the
        game (a write, a check, a run), so the status and the advice of the
        last poll describe the game as it was (`fresh` is False only for the
        first stage, right after the click's own reading)."""
        if self._chain is None:
            return
        if self._chain.current() is None:
            self._finish_chain()
            return
        self._write_lock()
        self._stage_since = self.clock()
        self._stage_poll = self._polls if fresh else None
        self._stage_try()

    def _stage_try(self) -> None:
        """Run the current stage if the game is ready for it; else look again
        after AUTO_MS, up to WRITE_READY_TIMEOUT. Any error ends the chain."""
        self._auto_job = None
        if self._chain is None or self._chain.current() is None:
            return
        try:
            stage = self._chain.current()
            wait = self._stage_blocker(stage)
            if wait is not None:
                fail_now, message = wait
                if fail_now or self.clock() - self._stage_since >= WRITE_READY_TIMEOUT - 1e-9:
                    self._chain_failed(message)
                else:
                    self._update_auto_buttons()
                    self._auto_job = self.after(AUTO_MS, self._stage_try)
                return
            self._run_stage(stage)
        except Exception as e:
            try:
                self.switcher.stop(AUTO_ERROR % e)    # a run it may have started: no key after this
            except Exception:
                pass
            self._chain_failed(AUTO_ERROR % e)

    def _stage_blocker(self, stage: syncchain.Stage) -> tuple[bool, str] | None:
        """None when `stage` may start now, from the last poll; else (whether
        the chain fails at once, the line it fails with). Every stage but the
        first needs a refresh newer than the stage before it (that stage
        changed the game: the older status and advice no longer hold; a wait
        bounded like the others, failing with the "menu" refusal); every stage
        needs the world it acts on loaded (a SWITCH: the other one) and the menu read
        ready for QUIET_READY seconds after the last run; a SWITCH also needs
        the advice to save or to load the world it goes to (in the birth chain
        the world comes from the stage: see _birth_switch_blocker)."""
        if self._stage_poll is not None and self._polls <= self._stage_poll:
            return False, synctext.write_refusal("menu")   # no reading since the last stage
        st, adv = self._status, self._advice
        late = (synctext.write_refusal("menu") if stage.kind in (syncchain.WRITE, syncchain.TABLES)
                else autoswitch.MSG_MENU)
        if st is None:
            return True, AUTO_READ_ERROR
        if adv is None:
            if self.tracker.changing():
                return False, late                    # a slot file is being written
            return True, AUTO_NO_ADVICE
        here = stage.kind != syncchain.SWITCH
        if st.state != monitor.LOADED or (st.role == stage.role) != here:
            return True, autoswitch.MSG_STATE_CHANGED
        if not self._ready_quiet():
            return False, late
        if stage.kind == syncchain.SWITCH and self._chain_birth:
            return self._birth_switch_blocker(stage, st, adv)
        if stage.kind == syncchain.SWITCH:
            if adv.kind == advisor.WAIT_COPY:         # the copy of the new save comes
                return False, AUTO_ADVICE_CHANGED % adv.text
            target = (_other_role(st.role) if adv.kind == advisor.SAVE
                      else adv.role if adv.kind == advisor.LOAD else None)
            if target != stage.role or not self.switcher.can_start(st, adv):
                return True, AUTO_ADVICE_CHANGED % adv.text
        elif ((stage.kind == syncchain.RELOAD
               or (stage.kind == syncchain.SETTLE and not self._settle_reloaded))
              and not self.switcher.can_start_reload(st)):
            return True, autoswitch.MSG_STATE_CHANGED
        return None

    def _birth_switch_blocker(self, stage: syncchain.Stage, st, adv) -> tuple[bool, str] | None:
        """A SWITCH of the birth chain: the pair is not born, so the advice is
        the one of the dates and its turn says nothing about the birth; the
        world to load is the stage's. An advice that stops any run (another
        slot's content, a foreign or unreadable world...) still stops it; the
        copy of a new save is waited for."""
        if adv.kind in _BIRTH_SWITCH_STOPS:
            return True, AUTO_ADVICE_CHANGED % adv.text
        if adv.kind == advisor.WAIT_COPY:
            return False, AUTO_ADVICE_CHANGED % adv.text
        if not self.switcher.can_start(st, self._engine_advice(adv)):
            return True, AUTO_ADVICE_CHANGED % adv.text
        return None

    def _engine_advice(self, advice: advisor.Advice | None) -> advisor.Advice | None:
        """The advice the engine runs on. During a SWITCH of the birth chain:
        a LOAD towards the stage's world (with the advice's text), unless the
        advice is one that stops any run, or the wait for the copy of a new
        save (the engine sees it as in a plain run); otherwise the advice
        itself."""
        if advice is None or not self._chain_birth or self._chain is None:
            return advice
        stage = self._chain.current()
        if (stage is None or stage.kind != syncchain.SWITCH or advice.kind in _BIRTH_SWITCH_STOPS
                or advice.kind == advisor.WAIT_COPY):
            return advice
        return advisor.Advice(advisor.LOAD, advice.text, stage.role)

    def _run_stage(self, stage: syncchain.Stage) -> None:
        """WRITE, TABLES, VERIFY and BORN run here and the chain goes on at once;
        RELOAD and SWITCH start a run of the engine, whose end (`_end_auto`)
        goes on. A SETTLE is `begin_settle` and a reload run, then (due again
        after a fresh reading) `do_settle`."""
        status = self._status
        kind = stage.kind
        if kind == syncchain.SETTLE and self._settle_reloaded:
            self._settle_reloaded = False
            self.log(synctext.VERIFYING)
            self._stage_done(*self.sync.do_settle(status, dict(self.tracker.current)))
        elif kind == syncchain.SETTLE:
            self.log(synctext.RELOADING)
            if not self.sync.begin_settle(status):
                self._chain_failed(AUTO_READ_ERROR)
                return
            if not self.sender.focus_game():
                self.log(AUTO_FOCUS)   # the engine waits in FOCUS
            self.switcher.start_reload(self.clock(), status, require_ready=True)
            self._run_started(status)
        elif kind == syncchain.BORN:
            self._stage_done(*self.sync.do_born(dict(self.tracker.current)))
        elif kind == syncchain.WRITE:
            self.log(synctext.WRITING)
            self._stage_done(*self.sync.do_write(status, self._chain_accepted,
                                                 dict(self.tracker.current)))
        elif kind == syncchain.TABLES:
            self.log(synctext.WRITING_TABLES)
            self._stage_done(*self.sync.do_tables(status, dict(self.tracker.current)))
        elif kind == syncchain.VERIFY:
            self.log(synctext.VERIFYING)
            self._stage_done(*self.sync.do_verify(status, dict(self.tracker.current)))
        elif kind == syncchain.RELOAD:
            self.log(synctext.RELOADING)
            if not self.sender.focus_game():
                self.log(AUTO_FOCUS)   # the engine waits in FOCUS
            self.switcher.start_reload(self.clock(), status, require_ready=True)
            self._run_started(status)
        elif kind == syncchain.SWITCH:
            if self.predumps is not None and not self._dump_before_start(status):
                self._chain_failed(None)              # the reason is logged
                return
            advice = self._engine_advice(self._advice)
            # Plan decision 3: a born pair always saves before it leaves, unless
            # this chain has just saved and reloaded the world it leaves (a
            # RELOAD, or the reload of a SETTLE of the birth)
            force_save = not (self._chain.saved_here(status.role)
                              or status.role in self._chain_settled)
            if not self.sender.focus_game():
                self.log(AUTO_FOCUS)
            self.switcher.start(self.clock(), status, advice, trust_ready=True,
                                force_save=force_save, require_ready=True)
            if advice.kind == advisor.LOAD:
                self.log(AUTO_STARTED_LOAD_SAVE if force_save else AUTO_STARTED_LOAD)
            else:
                self.log(AUTO_STARTED)
            self._run_started(status)
        else:
            raise ValueError("stage %r is not run by the window" % (kind,))

    def _run_started(self, status: monitor.Status) -> None:
        self._run_source, self._run_date = status.role, status.date
        self._run_saved = False
        self._key_ok = True
        self._update_auto_buttons()   # drops the "Salvo il dump…" line
        self._auto_tick()

    def _stage_done(self, result: str, lines) -> None:
        """A synchronous stage gave `result` ("ok", "nothing", "failed"; a
        SETTLE's check "again": the settle once more, a second time a failure
        told with the `not_settled` text)."""
        for line in lines:
            self.log(line)
        stage = self._chain.current()
        self._chain.done(result)
        if self._chain.failed():
            if result == "again":
                w = self._world_of(stage.role)
                self.log(synctext.blocked("not_settled", synctext.Names("", ""),
                                          (w.club_name or "slot %d" % w.slot,)))
            self._finish_chain()
            return
        if stage.kind == syncchain.SETTLE and result == "ok":
            self._chain_settled.add(stage.role)
        elif stage.kind in (syncchain.WRITE, syncchain.TABLES) and result == "ok":
            # as Chain.saved_here: a write that found nothing to write leaves the world as settled
            self._chain_settled.discard(stage.role)
        self._stage_begin()

    def _chain_failed(self, message: str | None) -> None:
        """The chain ends here: no further stage, no key. At the copy of the tables,
        which never ran (`do_tables` says its own outcome), the transplant written
        waits for its save and reload: `TABLES_SKIPPED` follows (ruling R24)."""
        if self._chain is None:
            return
        self._cancel_auto_job()
        if message:
            self.log(message)
        stage = self._chain.current()
        if stage is not None and stage.kind == syncchain.TABLES:
            self.log(synctext.TABLES_SKIPPED)
        if stage is not None:
            self._chain.done("failed")
        self._finish_chain()

    def _finish_chain(self, sound: bool = True) -> None:
        """The chain is over: auto.lock removed, the stray-save check, one
        sound (done only when every stage went well)."""
        chain, self._chain = self._chain, None
        if chain is None:
            return
        self._chain_accepted = frozenset()
        self._chain_birth = self._settle_reloaded = False
        self._chain_settled = set()
        self._cancel_auto_job()
        self._remove_lock()
        self._run_source = self._run_date = None
        self._run_saved = False
        self._last_change = self._run_ended = self.clock()
        self._end_stray_watch()
        if sound:
            self.notify(autoswitch.DONE if chain.finished() and not chain.failed()
                        else autoswitch.FAILED)
        self._update_auto_buttons()

    def _write_lock(self) -> None:
        """auto.lock with the wall-clock time: restoredump refuses to write
        while it is young. Any error is ignored: the lock is only a hint."""
        if self.lock_path is None:
            return
        try:
            snapshots.atomic_write(self.lock_path, repr(time.time()).encode("ascii"))
        except Exception:
            pass

    def _remove_lock(self) -> None:
        if self.lock_path is None:
            return
        try:
            os.remove(self.lock_path)
        except Exception:
            pass

    def _auto_tick(self) -> None:
        """One turn of a run, every AUTO_MS while it runs: one engine tick, at
        most one key, only through sender.press. It does not poll: status and
        advice are those of the last periodic refresh (both from that one
        poll), so the slot tracker and the backup watcher keep the refresh
        cadence and their "two consecutive checks" meaning; the save folder is
        listed only from refresh. A tick skipped while a slot file is written
        keeps _key_ok for the next real tick, but still checks the foreground."""
        self._auto_job = None
        if not self._auto_running():
            return
        try:
            status, advice = self._status, self._engine_advice(self._advice)
            if status is None:
                self._halt(AUTO_READ_ERROR)
                return
            if advice is None:
                if not self.tracker.changing():
                    self._halt(AUTO_NO_ADVICE)
                    return
                # a slot file is being written: no advice and no tick now
                if not self.sender.game_in_front():
                    self._halt(autoswitch.MSG_FOREGROUND)
                    return
            else:
                t = self.switcher.tick(self.clock(), status, advice,
                                       self.sender.game_in_front(), self._key_ok,
                                       saved=self._run_saved)
                self._key_ok = True
                for key in t.keys:
                    self._key_ok = bool(self.sender.press(key))
                    if not self._key_ok:
                        break
                if t.message:
                    self.log(t.message)
            if self.switcher.running():
                self._update_auto_buttons()
                self._auto_job = self.after(AUTO_MS, self._auto_tick)
            else:
                self._end_auto()
        except Exception as e:
            # any failure in the tick, the buttons or the reschedule: stop, log
            self._cancel_auto_job()
            try:
                self.switcher.stop(AUTO_ERROR % e)
            except Exception:
                pass
            self.log(AUTO_ERROR % e)
            try:
                self._end_auto()
            except Exception:
                pass

    # -- buttons ---------------------------------------------------------
    def _register_world(self, role: str) -> None:
        st = self._status
        if st is None or st.state != monitor.LOADED or st.club is None:
            self.log("Nessuna Master League caricata: impossibile registrare.")
            return
        if st.role == role:
            self.log("Questo club è già registrato come %s." % role)
            return
        try:
            new_cfg = config.register(self.cfg, role, st.club.token, st.club.name)
        except ValueError:
            self.log("Questo club è già registrato come l'altro mondo.")
            return
        except Exception as e:
            self.log("Registrazione non riuscita per un errore imprevisto: %s" % e)
            return
        unsaved = self._pair_not_written()
        if unsaved:
            # F-5b (R73): the pair decided is not on disk yet: no new registration over it
            self.log(unsaved)
            messagebox.showwarning("Registra", unsaved)
            return
        current = self._world_of(role)
        replacing = current.club_token is not None and current.club_token != st.club.token
        if replacing and not messagebox.askyesno(
                "Registra", "%s è già %s (slot %d). Sostituire con %s?"
                % (role.capitalize(), current.club_name or DASH, current.slot, st.club.name)
                + " Il programma dimenticherà i salvataggi noti di questo mondo."):
            return
        try:
            config.save(new_cfg, self.cfg_path)
        except OSError as e:
            self.log("Registrazione non riuscita: %s" % e)
            return
        except Exception as e:
            self.log("Registrazione non riuscita per un errore imprevisto: %s" % e)
            return
        self.cfg = new_cfg
        if self.switcher is not None:
            # the engine knows the slots of the old configuration
            self._halt(AUTO_CONFIG)
            self.switcher = autoswitch.Switcher(new_cfg)
        if replacing:
            # nothing known about the old club's world applies to the new one
            old = self.state
            self.state = worldstate.forget_role(self.state, role)
            self._save_state(old)
            if self.sync is not None:
                try:
                    self.sync.forget()
                except Exception as e:
                    self.log(synctext.pair_not_saved(e))       # F-5: plain when held by another program
        try:
            self.mon.set_config(new_cfg)
        except Exception as e:
            self.log("Errore nell'aggiornare il monitor: %s" % e)
        if self.sync is not None:
            self.sync.set_config(new_cfg)
        self.log("%s registrato come %s" % (st.club.name, role))
        self.refresh()

    def _copy_now(self) -> None:
        if self._auto_running():
            return   # the button is disabled too: no slot copy while the run makes the game save
        try:
            v = self.store.create("manuale")
        except Exception as e:
            self.log("Copia non riuscita: %s" % e)
            return
        if v is None:
            self.log("Niente di nuovo da copiare.")
        else:
            self.log("Copia manuale n. %d" % v.number)
        self.refresh()

    def _restore(self) -> None:
        if self._auto_running():
            return   # the button is disabled too; never replace the saves during a run
        sel = self.versions_list.curselection()
        if not sel or sel[0] >= len(self._versions):
            self.log("Seleziona prima una copia da ripristinare.")
            return
        number = self._versions[sel[0]].number
        if not messagebox.askyesno("Ripristina",
                                   "Ripristinare la copia n. %d? I salvataggi attuali "
                                   "verranno sostituiti." % number):
            return
        self._run_restore(number)

    def _run_restore(self, number: int, only=None, title: str = "Ripristina",
                     done: str | None = None) -> None:
        """While a restore runs the automatic switch cannot start."""
        self._restoring = True
        try:
            self._update_auto_buttons()
            self._do_restore(number, only, title, done)
        finally:
            self._restoring = False
            self._update_auto_buttons()

    def _do_restore(self, number: int, only, title: str, done: str | None) -> None:
        """Shared by Ripristina and Recupera slot: refuse while the game runs,
        run the restore, report the outcome in the log and a message box."""
        if self.sync is not None and getattr(self.sync, "unreadable", False) is True:
            # R30: coppia.json does not read now; the pair after a restore would be made
            # from that failed read and written over the file: refused, saves untouched
            hold = getattr(self.sync, "hold", "")
            msg = hold if isinstance(hold, str) and hold else synctext.PAIR_BROKEN
            self.log(msg)
            messagebox.showwarning(title, msg)
            return
        unsaved = self._pair_not_written()
        if unsaved:
            # F-5b (R73): the pair decided is not on disk yet; a restore now could be lost
            # with it at a close: refused before any file moves
            self.log(unsaved)
            messagebox.showwarning(title, unsaved)
            return
        # NO_ACCESS means the game is running but cannot be inspected
        running = self.mon.game_running() or (
            self._status is not None and self._status.state == monitor.NO_ACCESS)
        try:
            if only is None:
                self.store.restore(number, game_running=running)
            else:
                self.store.restore(number, game_running=running, only=only)
        except backups.RestoreRefused:
            unreadable = getattr(self.mon, "process_list_unreadable", None)
            if callable(unreadable):
                no_list = bool(unreadable())
            else:   # test doubles without the method
                no_list = self._status is not None and self._status.state == monitor.NO_LIST
            if no_list:
                msg = "Elenco dei processi non leggibile: ripristino non consentito, riprova."
            else:
                msg = "Chiudi il gioco prima di ripristinare."
            self.log(msg)
            messagebox.showwarning(title, msg)
        except (backups.RestoreFailed, backups.RestoreNotStarted) as e:
            msg = str(e)   # Italian message built by the backend
            self.log(msg)
            messagebox.showerror(title, msg)
        except backups.IncompleteVersion as e:
            msg = str(e)   # Italian message built by the backend
            self.log(msg)
            messagebox.showerror(title, msg)
        except ValueError:
            msg = ("La copia n. %d è rovinata: ripristino annullato, "
                   "salvataggi non toccati." % number)
            self.log(msg)
            messagebox.showerror(title, msg)
        except KeyError:
            msg = "La copia n. %d non esiste più." % number
            self.log(msg)
            messagebox.showerror(title, msg)
        except OSError as e:
            msg = "Ripristino non riuscito per un errore del sistema: %s" % e
            self.log(msg)
            messagebox.showerror(title, msg)
        except Exception as e:
            msg = "Ripristino non riuscito: %s" % (e,)
            self.log(msg)
            messagebox.showerror(title, msg)
        else:
            msg = done or "Ripristinata la copia n. %d." % number
            safety = getattr(self.store, "last_safety_version", None)
            if safety is not None:
                msg += (" I salvataggi precedenti sono stati conservati come "
                        "copia n. %d (prima del ripristino)." % safety)
            try:
                self.watcher.mark_current_as_handled()   # no extra "automatica" copy
            except Exception as e:
                self.log("Errore nel segnare i salvataggi come gestiti: %s" % e)
            if self.sync is not None:
                try:
                    # ruling F4: the copy restored; R16: one slot only never keeps a guessed base
                    self.sync.restored(number, partial=only is not None)
                except Exception as e:
                    self.log(synctext.pair_not_saved(e))       # F-5: plain when held by another program
            self.log(msg)
            messagebox.showinfo(title, msg)
        rescue = getattr(self.store, "last_rescue_dir", None)
        if rescue:
            self.log("File di recupero di un ripristino interrotto spostati in: %s" % rescue)
        self.refresh()


def main() -> None:
    try:
        guard = instance.acquire()
    except OSError:
        guard = None  # the guard must never stop the only instance from starting
    else:
        if guard is None:
            root = tk.Tk()
            root.withdraw()
            messagebox.showinfo("Dual Master League", synctext.ALREADY_RUNNING)
            root.destroy()
            return
    try:
        _run()
    finally:
        instance.release(guard)


def _run() -> None:
    app_dir = APP_DIR
    cfg_path = os.path.join(app_dir, "dualml.json")
    state_path = os.path.join(app_dir, "stato.json")
    try:
        # F-5: a file that exists and cannot be read now stops the start, left alone
        # (never the default slots 1 and 2, never an empty state written over it)
        cfg = config.load(cfg_path, app_dir)
        state = worldstate.load(state_path)
    except fileio.Unreadable as e:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Dual Master League", synctext.file_busy(e, synctext.AGAIN_START))
        root.destroy()
        return
    choice = resolve_backup_dir(cfg.backup_dir, app_dir)
    if choice.error:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Dual Master League", choice.error)
        root.destroy()
        return
    note = choice.note
    if choice.persist:
        cfg = dataclasses.replace(cfg, backup_dir=choice.path)
        try:
            config.save(cfg, cfg_path)
        except OSError as e:
            note += " Impossibile salvare le impostazioni: %s" % e
    try:
        store = backups.BackupStore(cfg.backup_dir, cfg.save_dir,
                                    (cfg.master.slot, cfg.slave.slot))
        paths = tuple(os.path.join(cfg.save_dir, backups.slot_filename(s))
                      for s in (cfg.master.slot, cfg.slave.slot))
    except (OSError, ValueError) as e:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Dual Master League", "Impossibile avviare: %s" % e)
        root.destroy()
        return
    mon = monitor.Monitor(cfg)
    tracker = slots.SlotTracker({"master": paths[0], "slave": paths[1]})
    snaps = snapshots.SnapshotStore(os.path.join(app_dir, "snapshots"))
    predumps = predump.PreDumpStore(os.path.join(app_dir, "predump"))
    sync = appsync.SyncController(cfg, pair_path=os.path.join(app_dir, "coppia.json"),
                                  written=pair.WrittenStore(os.path.join(app_dir, "sync")),
                                  snaps=snaps, predumps=predumps, backups=store, mon=mon,
                                  game=syncwrite.MonitorGame(mon))
    win = App(mon, monitor.SaveWatcher(store, paths), store, cfg, cfg_path,
              tracker=tracker, state=state, state_path=state_path,
              snaps=snaps, switcher=autoswitch.Switcher(cfg), sender=keys.KeySender(),
              predumps=predumps, lock_path=os.path.join(app_dir, "auto.lock"), sync=sync)
    if note:
        win.log(note)

    def on_close():
        if not win.confirm_close():     # F-5b: coppia.json not written yet: asked, "no" kept
            return
        try:
            win.flush_on_close()
            mon.close()
        finally:
            win.destroy()
    win.protocol("WM_DELETE_WINDOW", on_close)
    win.mainloop()
