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
from .sync import SyncError, deals, proven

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
# F-3 (D4/D10, design sec 2.7): a refused press is a line under the advice, no box. On the
# AUTO_REFUSED paths the line is AUTO_REFUSED itself, without the prefix (m8: «Passaggio» once)
REFUSAL_LINE = "Passaggio rifiutato: %s"
REFUSAL_COLOUR = "#9c2a00"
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
# F-11 (D23): an advice that names this button tells to press it (off while a chain runs)
CHAIN_BUTTON = "«Esegui passaggio»"
# F-11 (stage 23, D17; ruling R116): the advice area holds the longest advice of the turn rule,
# 3 lines of the bold font at wraplength 560 (measured offline over every advice text with the
# real pair's names: «Passaggio: torna al menu principale e carica lo slot …» + a B match with a
# jump + the slave_day_first note), plus the warning line and one spare line for F-3's refusal
# line. Deliberate: a longer text - a stop or a hold (up to 12 lines today: a test pair's hold
# made in another DualML folder) - grows the area and moves the buttons down, never cut. Holds
# are rare states and «Esegui passaggio» is off in them; the turn's advice is the everyday one,
# and an area of 12 lines would make the window too tall for the owner's screen.
# F-3 (Part 4, re-measured with F-3's texts; again after review m1, which stopped the view
# saying the `ai_moves_meet` sentence twice): the longest is now 5 lines - the master loaded,
# behind, with the AI's moves waiting: «Passaggio: …» + a slave-first reason with the clash
# clause (`window_slave_first`, `loan_end_first`) + the `ai_moves_waiting` note (text 160);
# `ai_moves_meet` alone is 4; before F-3: 3
ADVICE_LINES = 5
ADVICE_SPARE_LINES = 1        # F-3's refusal line (`refusal_var`), built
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


class Registro:
    """The Registro (F-8, stage 21 D14): a read-only `tk.Text` that wraps long lines at
    word boundaries, with a vertical scrollbar (it was a Listbox, which cut every line
    wider than the window). One entry per line (an entry's own line breaks kept, and
    trimmed with it), kept in `lines` too; the Listbox calls
    the window and its tests use are kept: `insert("end", line)`, `delete(first, last)`,
    `size()`, `get(index)` / `get(first, last)`, `see("end")`. The text stays selectable
    (and so copyable) while disabled."""

    def __init__(self, parent, height: int):
        self.frame = ttk.Frame(parent)
        # the Listbox's font and requested width (Text's defaults are TkFixedFont, 80 columns)
        self.text = tk.Text(self.frame, height=height, width=20, wrap="word", font="TkDefaultFont",
                            exportselection=False, state="disabled", takefocus=False)
        self.bar = ttk.Scrollbar(self.frame, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=self.bar.set)
        self.bar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        self.lines: list[str] = []

    def pack(self, **kw) -> None:
        self.frame.pack(**kw)

    def _index(self, index) -> int:
        return len(self.lines) - 1 if index == "end" else int(index)

    def _redraw(self) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", "\n".join(self.lines))
        self.text.configure(state="disabled")

    def insert(self, index, line: str) -> None:
        if index != "end":
            raise ValueError("the Registro only appends")
        self.text.configure(state="normal")
        self.text.insert("end", ("\n" if self.lines else "") + line)
        self.text.configure(state="disabled")
        self.lines.append(line)

    def delete(self, first, last=None) -> None:
        lo = self._index(first)
        hi = lo if last is None else self._index(last)
        if lo == hi == 0 and len(self.lines) > 1:   # the oldest line (LOG_MAX): no redraw
            rows = self.lines[0].count("\n") + 1     # an entry may hold line breaks (F-9)
            del self.lines[0]
            self.text.configure(state="normal")
            self.text.delete("1.0", "%d.0" % (rows + 1))
            self.text.configure(state="disabled")
            return
        del self.lines[lo:hi + 1]
        self._redraw()

    def size(self) -> int:
        return len(self.lines)

    def get(self, first, last=None):
        if last is None:
            i = self._index(first)
            return self.lines[i] if 0 <= i < len(self.lines) else ""
        return tuple(self.lines[self._index(first):self._index(last) + 1])

    def see(self, index) -> None:
        self.text.see(index)


class App(tk.Tk):
    _refusal = None                       # F-3: (view key, birth) of the standing refusal line
    _lost_redo = False                    # stage 26 F-10: this press already redid a lost write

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
        self._chain_ran = False         # F-11 (D16): a run of the engine ended DONE in this chain
        self.birth_btn = None          # «Fai nascere la coppia»: only with a sync controller
        # Task 14-3: «Affare tra i due club» (only with a sync controller) and its window
        self.deal_btn = None
        self.deal_win = None             # the DealWindow while it is open
        # Part 14-4: «Dimentica gli affari», in the switch panel (only with a tracker)
        self.forget_btn = None
        self._deal_error_shown: str | None = None
        # the turn rule's warning (a buy option due): what was logged, and the game day of it
        self._warning_logged: tuple | None = None
        self._warning_day: datetime.date | None = None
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
        adopted = getattr(self.sync, "adopted", "") if self.sync is not None else ""
        if isinstance(adopted, str) and adopted:
            self.log(adopted)            # F-6: an old pair file took the settings (R82 (5))
        # the "coppia di prova" marker (ruling R91): the title, the banner, and the test pair's
        # line logged once now (a held one: its hold is the notice above)
        self._prova_kind = ""
        self._prova_error_shown: str | None = None    # F-8 (m-5): a banner error said once
        try:
            self._show_prova(at_start=True)
        except Exception as e:
            self._prova_failed(e)
        if self.tracker is not None:
            self._pin_backups()
        self._tick()   # first refresh now, then every poll_ms

    # -- layout ----------------------------------------------------------
    def _build(self) -> None:
        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")
        # F-11 (stage 23, D19): the three values never shrink and «Data:» never moves at a load
        # (a widget that shrinks or moves left old pixels on the screen): «Stato» and «Data» fill
        # to the right edge (column 4 takes the frame's extra width, and the status line's), the
        # «Mondo» column is as wide as its widest line of the pair (`_fit_world_column`)
        top.columnconfigure(4, weight=1)
        ttk.Label(top, text="Stato:").grid(row=0, column=0, sticky="w")
        self.status_label = ttk.Label(top, textvariable=self.status_var, anchor="w")
        self.status_label.grid(row=0, column=1, columnspan=4, sticky="we")
        ttk.Label(top, text="Mondo:").grid(row=1, column=0, sticky="w")
        self.world_label = ttk.Label(top, textvariable=self.world_var, anchor="w")
        self.world_label.grid(row=1, column=1, sticky="we", padx=(0, 24))
        self.date_caption = ttk.Label(top, text="Data:")
        self.date_caption.grid(row=1, column=2, sticky="w")
        self.date_label = ttk.Label(top, textvariable=self.date_var, anchor="w")
        self.date_label.grid(row=1, column=3, columnspan=2, sticky="we")
        self._top = top
        self._world_names: tuple | None = None
        self._fit_world_column()
        bar = ttk.Frame(top)
        bar.grid(row=2, column=0, columnspan=5, sticky="w", pady=(6, 0))     # F-11 (D19): to column 4
        self.master_btn = ttk.Button(bar, text="Registra come master",
                                     command=lambda: self._register_world("master"))
        self.slave_btn = ttk.Button(bar, text="Registra come slave",
                                    command=lambda: self._register_world("slave"))
        self.master_btn.pack(side="left", padx=(0, 6))
        self.slave_btn.pack(side="left")
        # the "coppia di prova" banner (ruling R91), shown only for a test pair: its own bold
        # font (`_bold_font` exists only with the switch panel)
        self._prova_font = tkfont.nametofont("TkDefaultFont", root=self).copy()
        self._prova_font.configure(weight="bold")
        self.prova_label = tk.Label(top, text="", font=self._prova_font, wraplength=560,
                                    justify="left", anchor="w", padx=6, pady=4)
        # F-11 (D19): spans to column 4 and keeps its natural width (as with "we" over 0-3, which
        # it alone widened), so it never widens the «Mondo» column and «Data:» stays put
        self.prova_label.grid(row=3, column=0, columnspan=5, sticky="w", pady=(6, 0))
        self.prova_label.grid_remove()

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
        self.log_list = Registro(lf, height=5)        # F-8 (D14): long lines wrap, kept whole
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
        # F-11 (stage 23, D17): the advice and the warning sit in an area of one height (row 0
        # of `area`, minsize), so the window and the buttons under it do not move when the text
        # wraps or changes; a text longer than the area grows it (never cut)
        area = ttk.Frame(frame)
        area.pack(anchor="w", fill="x", padx=4, pady=(4, 0))
        area.columnconfigure(0, weight=1)
        inner = ttk.Frame(area)
        inner.grid(row=0, column=0, sticky="nw")
        self.advice_label = ttk.Label(inner, textvariable=self.advice_var, font=bold,
                                      wraplength=560, justify="left")
        self.advice_label.pack(anchor="w", pady=(0, 2))
        # Task 14-3: the turn rule's warning (a buy option due) on its own line, under any advice
        self.warning_var = tk.StringVar(value="")
        self.warning_label = ttk.Label(inner, textvariable=self.warning_var, wraplength=560,
                                       justify="left")
        self.warning_label.pack(anchor="w", pady=(0, 2))
        # F-3 (D4/D10): the line of a refused press, in a style other than the advice's; it
        # stands (and «Esegui passaggio» stays off) while the view's key is the refusal's
        self.refusal_var = tk.StringVar(value="")
        self.refusal_label = ttk.Label(inner, textvariable=self.refusal_var, wraplength=560,
                                       justify="left", foreground=REFUSAL_COLOUR)
        # packed only while a refusal stands: it takes the area's spare line (ADVICE_SPARE_LINES)
        self._refusal = None              # (the view's key at the refusal, a birth refusal)
        area.rowconfigure(0, minsize=self._advice_area_height())
        self.advice_area = area
        self.recover_btn = ttk.Button(frame, text="Recupera slot", command=self._recover_slot)
        # shown only while the advice is WRONG_SLOT and recovering loses nothing
        # Part 14-4 (OPEN-2): shown only while the pair is held by an unknown restore (R53)
        self.forget_btn = ttk.Button(frame, text=synctext.FORGET_DEALS_BUTTON, command=self._forget_deals)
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
                # Task 14-3 (R64 OPEN-11): works with a born pair and the master loaded
                self.deal_btn = ttk.Button(bar, text=synctext.DEAL_BUTTON, command=self._open_deals)
                self.deal_btn.pack(side="left", padx=(6, 0))
            # the line under the buttons: the menu line of _menu_gate (a wait,
            # or the warning of a start without a ready menu) when the menu
            # condition is the one thing left, AUTO_DUMPING while the dump is saved.
            # Stage 25 F-3: a line of its own, wrapped as the advice (right of the
            # buttons it could fall off the screen, and a long one widened the window)
            self.auto_wait_var = tk.StringVar(value="")
            self.auto_wait_label = ttk.Label(self._auto_frame, textvariable=self.auto_wait_var,
                                             wraplength=560, justify="left")
            self.auto_wait_label.pack(anchor="w", pady=(2, 0))
            self.always_var = tk.BooleanVar(self, value=bool(self.cfg.always_save))
            self.always_chk = ttk.Checkbutton(self._auto_frame, text=ALWAYS_SAVE_TEXT,
                                              variable=self.always_var,
                                              command=self._toggle_always_save)
            self.always_chk.pack(anchor="w", pady=(2, 0))
            ttk.Label(self._auto_frame, text=auto_hint(menustate.FOUND), wraplength=560,
                      justify="left").pack(anchor="w", pady=(2, 0))

    def _advice_area_height(self) -> int:
        """F-11 (D17): the height of the advice area, in pixels of this window's fonts: the
        advice label holding ADVICE_LINES lines, the warning label one line, and
        ADVICE_SPARE_LINES more lines (F-3's refusal line, `refusal_label`), each label with
        its 2 px under it, as packed in `_build_switch_panel`."""
        def label_height(font, lines: int) -> int:
            probe = ttk.Label(self, text="\n".join("x" * lines), font=font)
            try:
                return probe.winfo_reqheight()
            finally:
                probe.destroy()
        normal = tkfont.nametofont("TkDefaultFont", root=self)
        return (label_height(self._bold_font, ADVICE_LINES) + 2 + label_height(normal, 1) + 2
                + ADVICE_SPARE_LINES * (label_height(normal, 1) + 2))

    # -- the "coppia di prova" marker (ruling R91) ---------------------------------------
    def _prova_banner(self) -> tuple[str, str]:
        """The controller's `prova_banner`: ("valid" | "held", its text), ("", "") without a
        controller, without that answer or with an answer of another shape. May raise."""
        ask = getattr(self.sync, "prova_banner", None) if self.sync is not None else None
        if not callable(ask):
            return "", ""
        kind, text = ask()
        if kind not in ("valid", "held") or not isinstance(text, str) or not text:
            return "", ""
        return kind, text

    def _show_prova(self, at_start: bool = False) -> None:
        """The title (TEST_PAIR_TITLE for a valid test pair) and the banner: white on dark red
        for a valid test pair, black on orange for a held one, none otherwise. Registro: a valid
        test pair's line at the start; the controller's hold when the banner turns "held" after
        the start (a hold begun by a registration), once. May raise (the caller hides it)."""
        kind, text = self._prova_banner()
        self._prova_error_shown = None               # F-8 (m-5): the banner answered
        if at_start and kind == "valid":
            self.log(text)
        elif not at_start and kind == "held" and self._prova_kind != "held":
            hold = getattr(self.sync, "hold", "")
            if isinstance(hold, str) and hold:
                self.log(hold)
        self._prova_kind = kind
        self._set_title(synctext.TEST_PAIR_TITLE if kind == "valid" else "Dual Master League")
        if not kind:
            self.prova_label.grid_remove()
            return
        bg, fg = ("#8B0000", "white") if kind == "valid" else ("#FFA500", "black")
        if (self.prova_label.cget("text"), str(self.prova_label.cget("bg")), str(self.prova_label.cget("fg"))) \
                != (text, bg, fg):
            self.prova_label.configure(text=text, bg=bg, fg=fg)
        self.prova_label.grid()

    def _prova_failed(self, e: Exception) -> None:
        """F-8 (marker review m-5): the banner raised: hidden, and said in the Registro once
        while the same error repeats (as `_poll_error_shown`); said again after a banner that
        worked. Never raises."""
        try:
            self._hide_prova()
            if str(e) != self._prova_error_shown:
                self._prova_error_shown = str(e)
                self.log(synctext.TEST_PAIR_BANNER_FAILED % e)
        except Exception:
            pass

    def _hide_prova(self) -> None:
        self._prova_kind = ""
        self._set_title("Dual Master League")
        self.prova_label.grid_remove()

    def _set_title(self, title: str) -> None:
        if self.title() != title:
            self.title(title)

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

    def _fit_world_column(self) -> None:
        """F-11 (stage 23, D19): the «Mondo» column (1) as wide as the widest of «—» and the
        lines of the two registered worlds, so its value never shrinks and «Data:» never moves
        between them; set again when a registration changes a name. A longer line (a world not
        registered) widens it, never cut."""
        names = (self.cfg.master.club_name, self.cfg.slave.club_name)
        if names == self._world_names:
            return
        self._world_names = names
        texts = [DASH] + ["%s (%s)" % (name, role)
                          for name, role in zip(names, config.ROLES) if name]
        widths = []
        for text in texts:
            probe = ttk.Label(self._top, text=text)
            try:
                widths.append(probe.winfo_reqwidth())
            finally:
                probe.destroy()
        self._top.columnconfigure(1, minsize=max(widths) + 24)     # the value's padx (0, 24)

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
        try:
            versions = list(self.store.list())
        except fileio.Unreadable:
            return       # F-5 (R76 m-12): a meta.json held a moment: the list shown stays, read again next tick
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
        self._fit_world_column()             # F-11 (D19): after a registration changed a name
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
            self._show_prova()           # R91: a test pair's title and banner
        except Exception as e:
            self._prova_failed(e)
        try:
            # R84 (S-1): while the pair is held for other settings no automatic copy is made,
            # so no rotation takes the pair's own copies away (the hold text says so)
            version = None if self._pair_foreign() else self.watcher.check()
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

    def _pair_foreign(self) -> bool:
        """F-6 (R82 (1)): the pair is held for other settings (the controller's `foreign`)."""
        foreign = getattr(self.sync, "foreign", "") if self.sync is not None else ""
        return isinstance(foreign, str) and bool(foreign)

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
        self._show_forget()                  # follows the pair, whatever the advice
        if self.tracker.changing():
            # a save is being written: no advice now, the previous kind is kept
            self.advice_var.set(SAVING_TEXT)
            if self.recover_btn.winfo_manager():
                self.recover_btn.pack_forget()
            return
        view = self.sync.view(self._status, self.tracker.current) if self.sync else None
        self._check_refusal()
        advice = advisor.advise(self.cfg, self.state, self.tracker.current, self._status,
                                self.watcher.is_current_protected(), sync=view)
        self._show_warning(view)
        advice = self._slot_file_hint(advice)
        self._advice = advice
        if advice.kind != self._advice_kind:
            self._advice_kind = advice.kind
            if advice.kind in NOTIFY_KINDS:
                self.notify(advice.kind)
        # a birth left open: the line says how to go on (the advice stays the dates')
        text = (self._birth_hold() if not self._auto_running() else "") or advice.text
        if self._chain is not None and (CHAIN_BUTTON in text or self._chain_birth):
            # F-11 (stage 23, D23): «Esegui passaggio» is off while the chain runs; an advice
            # that says to press it is shown as the running text, not logged (`_advice`, which
            # the engine and the stages read, is unchanged). Stage 25 F-2: so is every advice
            # during the birth chain - the dates' advice of a pair not born, which says
            # nothing of the birth (e.g. «Carica lo slot 8» while the chain loads slot 9)
            shown = synctext.CHAIN_RUNNING
        else:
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

    def _show_warning(self, view) -> None:
        """Task 14-3: the turn rule's warning of the pair's view (`SyncView.warning`: a
        loan's buy option ending within 30 days, plan L603) on its own line under the
        advice, whatever the advice is; logged once per warning and MASTER's date (R75 (4):
        the live date with the master loaded, else the date of the master's save file now in
        its slot; a switch of world or the main menu tells nothing again)."""
        text = getattr(view, "warning", "") if view is not None else ""
        text = text if isinstance(text, str) else ""
        self.warning_var.set(text)
        st = self._status
        if self._master_loaded() and st.date is not None:
            self._warning_day = st.date
        elif self.tracker is not None:
            content = worldstate.content_of(self.state, self.tracker.current.get("master"))
            if content is not None and content.role == "master" and content.date is not None:
                self._warning_day = content.date
        if text and (text, self._warning_day) != self._warning_logged:
            self._warning_logged = (text, self._warning_day)
            self.log(text)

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
        if self._pair_foreign():
            # R86 (r-1): a pair held for other settings: the roles of these saves are the held
            # settings', not the pair's, so nothing is recorded (stato.json, the last good files
            # and their pins, the dates the advice reads stay the pair's); said in the Registro
            self._log_held_event(event, slot)
            return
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

    def _log_held_event(self, event: slots.SlotEvent, slot: int) -> None:
        """The Registro line of a save event while the pair is held (R86 (r-1)), as outside a
        hold, read from what is known without recording anything."""
        if event.loaded_role is not None:
            self.log("Salvataggio rilevato: %s al %s nello slot %d."
                     % (self._world_of(event.loaded_role).club_name, _fmt_date(event.date), slot))
            return
        known = worldstate.content_of(self.state, event.sha256)
        if known is not None:
            self.log("Lo slot %d ora contiene %s al %s."
                     % (slot, self._world_of(known.role).club_name or known.role, _fmt_date(known.date)))
        else:
            self.log("Lo slot %d è cambiato: contenuto non rilevato." % slot)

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
        # ruling R54: a recovery the deals forbid is refused before the question
        if self._restore_refused(number, advice.role, "Recupera slot"):
            return
        if not messagebox.askyesno("Recupera slot",
                                   "Recuperare lo slot %d (%s) dalla copia n. %d? "
                                   "L'altro slot non viene toccato."
                                   % (w.slot, w.club_name or DASH, number)):
            return
        self._run_restore(number, only=(name,), title="Recupera slot",
                          done="Recuperato lo slot %d dalla copia n. %d." % (w.slot, number),
                          role=advice.role)

    # -- «Dimentica gli affari» (Part 14-4; OPEN-2, the owner's decision of 05/12, option 1) --------
    def _forget_offered(self) -> bool:
        """The controller offers «Dimentica gli affari» (`forget_offered`: the pair held by an
        unknown restore, known, of these settings, written); never without it or when it raises."""
        offered = getattr(self.sync, "forget_offered", None) if self.sync is not None else None
        if not callable(offered):
            return False
        try:
            return offered() is True
        except Exception:
            return False

    def _show_forget(self) -> None:
        """The button is in the panel only while the controller offers it (like «Recupera slot»
        on WRONG_SLOT)."""
        if self.forget_btn is None:
            return
        if self._forget_offered():
            if not self.forget_btn.winfo_manager():
                where = {"before": self._auto_frame} if self._auto_frame is not None else {}
                self.forget_btn.pack(anchor="w", padx=4, pady=(0, 4), **where)
        elif self.forget_btn.winfo_manager():
            self.forget_btn.pack_forget()

    def _forget_deals(self) -> None:
        """«Dimentica gli affari»: never during a run, chain or restore (the button is disabled
        too); the pair file not written first (F-5b); then the controller's question (a refusal:
        the line logged and shown in a warning box, the user is in this window answering it); the
        question with «No» by default - «No» changes nothing; yes: the controller's lines (one per
        deal forgotten) logged, a failure also shown in the box."""
        if self.sync is None or self._deal_actions_stopped():
            return
        title = synctext.FORGET_DEALS_TITLE
        line = self._pair_not_written()
        if line:
            self.log(line)
            messagebox.showwarning(title, line)
            return
        try:
            ok, text = self.sync.forget_question()
        except Exception as e:
            ok, text = False, self._sync_failed(e)
        if not ok:
            self.log(text)
            messagebox.showwarning(title, text)
            return
        if not messagebox.askyesno(title, text, icon=messagebox.WARNING, default=messagebox.NO):
            return
        try:
            result, lines = self.sync.forget_deals()
        except Exception as e:
            result, lines = appsync.FAILED, [self._sync_failed(e)]
        for line in lines:
            self.log(line)
        if result != appsync.OK:
            messagebox.showwarning(title, "\n".join(lines))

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
        self._update_deals()
        if self.forget_btn is not None:        # Part 14-4: nothing during a run, chain or restore
            self.forget_btn.configure(state="disabled" if self._deal_actions_stopped() else "normal")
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
        if self._refusal is not None:      # F-3 (R90 (a)): off while the refusal line stands
            can = False
        self.auto_btn.configure(state="normal" if can else "disabled")
        self.stop_btn.configure(state="normal" if running else "disabled")
        # a line only when the menu condition is the one thing left
        self.auto_wait_var.set(line if ready else "")
        if self.birth_btn is not None:
            self._update_birth_button()

    # -- the deals between the two clubs (Task 14-3) -------------------------------------
    def _master_loaded(self) -> bool:
        st = self._status
        return st is not None and st.state == monitor.LOADED and st.role == "master"

    def _deal_actions_stopped(self) -> bool:
        """No deal action while a run or a chain goes on, or a restore runs."""
        return self._auto_running() or self._restoring

    def _deal_can_open(self) -> bool:
        """«Affare tra i due club» (R64 OPEN-11): a born pair, the master loaded, no run,
        chain or restore going on."""
        return (self.sync is not None and self._born() and self._master_loaded()
                and not self._deal_actions_stopped())

    def _club_names(self) -> tuple[str, str]:
        """The registered names of club A and club B (the slot when a club has none)."""
        return (self.cfg.master.club_name or "slot %d" % self.cfg.master.slot,
                self.cfg.slave.club_name or "slot %d" % self.cfg.slave.slot)

    def _sync_failed(self, e: BaseException) -> str:
        """F-5: the line of a controller call that raised, through the controller's own
        `_failed` (the pair file not written, a file held by another program, the
        technical detail)."""
        failed = getattr(self.sync, "_failed", None) if self.sync is not None else None
        if callable(failed):
            try:
                line = failed(e)
                if isinstance(line, str) and line:
                    return line
            except Exception:
                pass
        return synctext.pair_not_saved(e)

    def _update_deals(self) -> None:
        """The deal button and the deal window follow the last poll."""
        if self.deal_btn is not None:
            self.deal_btn.configure(state="normal" if self._deal_can_open() else "disabled")
        if self.deal_win is None:
            return
        try:
            self.deal_win.refresh()
            self._deal_error_shown = None
        except Exception as e:
            if str(e) != self._deal_error_shown:
                self._deal_error_shown = str(e)
                self.log(synctext.DEAL_WINDOW_ERROR % (e,))

    def _open_deals(self) -> None:
        """«Affare tra i due club»: the deal window (never modal); a second press brings
        the same window forward."""
        if not self._deal_can_open():
            return
        if self.deal_win is not None and self.deal_win.alive():
            self.deal_win.top.deiconify()
            self.deal_win.top.lift()
            self.deal_win.refresh(force=True)
            return
        self.deal_win = DealWindow(self)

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
        if self._refusal is not None and self._refusal[1]:    # F-3: after a birth refusal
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
        restore, and the menu gate. Stage 26 F-11: never while the pair file is broken (the
        PAIR_BROKEN hold: the pair it described is not known)."""
        st = self._status
        broken = self.sync is not None and getattr(self.sync, "broken", False) is True
        return (self._birth_shown() and not broken
                and self.switcher is not None and self.sender is not None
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

    def _refuse(self, text: str, birth: bool = False) -> None:
        """F-3 (D4/D10, R90 (a)): a refused press (already logged by the caller) is the refusal
        line, «Passaggio rifiutato: {text}» (AUTO_REFUSED as it is, m8), with no box and no
        raise of the window; the view's key now is kept, and «Esegui passaggio» (with `birth`
        also «Fai nascere la coppia») stays off until the key changes (`_check_refusal`)."""
        self.refusal_var.set(text if text == AUTO_REFUSED else REFUSAL_LINE % text)
        if not self.refusal_label.winfo_manager():
            self.refusal_label.pack(anchor="w", pady=(0, 2))
        self._refusal = (self._view_key(), birth)

    def _view_key(self):
        """`SyncController.view_key()`, None without a controller (or one without the method)."""
        get = getattr(self.sync, "view_key", None) if self.sync is not None else None
        return get() if callable(get) else None

    def _check_refusal(self) -> None:
        """F-3 (R90 (a)): at each refresh, a view key other than the refusal's (a save, a load,
        an advance, a restore), or none, clears the refusal line and lets the buttons back."""
        if self._refusal is None:
            return
        key = self._view_key()
        if key is None or key != self._refusal[0]:
            self._refusal = None
            self.refusal_var.set("")
            self.refusal_label.pack_forget()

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
                self._refuse(AUTO_REFUSED)
                self._update_auto_buttons()
                return
            from_load = advice.kind == advisor.LOAD
            # the same poll as the check above
            _, gate_line, unrecognised = self._menu_gate()
            unreadable = gate_line == AUTO_UNREADABLE
            if not self._fresh_menu_agrees(status, unrecognised):
                self.log(AUTO_REFUSED)
                self._refuse(AUTO_REFUSED)
                self._update_auto_buttons()
                return
            if self._born():
                self._lost_redo = False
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
                self._refuse(AUTO_REFUSED, birth=True)
                self._update_auto_buttons()
                return
            _, _, unrecognised = self._menu_gate()
            if not self._fresh_menu_agrees(status, unrecognised):
                self.log(AUTO_REFUSED)
                self._refuse(AUTO_REFUSED, birth=True)
                self._update_auto_buttons()
                return
            self._lost_redo = False
            self.log("Nascita della coppia: inizio (master slot %d, slave slot %d)."
                     % (self.cfg.master.slot, self.cfg.slave.slot))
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
            # F-3 (D4/D10): the refusal line, no box (the focus stays on the game)
            self.log(pre.stop)
            self._refuse(pre.stop, birth)
            self._update_auto_buttons()
            return
        if not pre.stages:
            self.log(AUTO_REFUSED)
            self._refuse(AUTO_REFUSED, birth)
            self._update_auto_buttons()
            return
        if pre.question and not messagebox.askyesno(title, pre.question):
            self._update_auto_buttons()
            return
        if self._restoring or self._auto_running():   # the dialog let other events in
            return
        self._chain = syncchain.Chain(pre.stages)
        self._chain_birth = birth
        self._chain_ran = False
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
        if adv.kind in _BIRTH_SWITCH_STOPS and not self._birth_learn_ok(stage, adv):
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
        if (stage is None or stage.kind != syncchain.SWITCH
                or (advice.kind in _BIRTH_SWITCH_STOPS and not self._birth_learn_ok(stage, advice))
                or advice.kind == advisor.WAIT_COPY):
            return advice
        return advisor.Advice(advisor.LOAD, advice.text, stage.role)

    def _birth_learn_ok(self, stage: syncchain.Stage, advice: advisor.Advice) -> bool:
        """Stage 25 F-1: a SWITCH of the birth chain goes to a slot the window never saw saved
        (LEARN of the stage's world: saved with the window closed) when that world's
        photograph belongs to the file in its slot now - the birth's preflight checked it;
        the slave's settle saves it, and the window learns it there. Any other LEARN stops."""
        if advice.kind != advisor.LEARN or advice.role != stage.role:
            return False
        ask = getattr(self.sync, "photo_current", None) if self.sync is not None else None
        try:
            return bool(callable(ask) and ask(stage.role, self.tracker.current.get(stage.role)))
        except Exception:
            return False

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
            # F-8 (stage 21, D12): «Scrivo nel gioco…» only when a write starts (do_write
            # calls it right before the first byte), never on a stage that writes nothing
            self._stage_done(*self.sync.do_write(status, self._chain_accepted,
                                                 dict(self.tracker.current),
                                                 announce=lambda: self.log(synctext.WRITING)))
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
            # stage 26 F-10: a check that found the write lost («… la rifaccio.»: the pending
            # is cleared) plans the passage again in the same press, once - as a new press would
            redo = (stage.kind == syncchain.VERIFY and synctext.WRITE_LOST in lines
                    and not self._lost_redo)
            birth = self._chain_birth
            self._finish_chain(sound=not redo)
            if redo:
                self._lost_redo = True
                try:
                    self._start_chain(self._status, birth=birth)
                except Exception as e:
                    if self._auto_running():
                        self._halt(AUTO_ERROR % e)
                    else:
                        self.log(AUTO_ERROR % e)
                        self._update_auto_buttons()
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
        waits for its save and reload: `TABLES_SKIPPED` follows (ruling R24) - only
        while the slave is still the world loaded (R76, Phase 2 parked: after a state
        change, the main menu or another world, «salva nel gioco» would be false)."""
        if self._chain is None:
            return
        self._cancel_auto_job()
        if message:
            self.log(message)
        stage = self._chain.current()
        st = self._status
        slave_here = (st is not None and st.state == monitor.LOADED
                      and getattr(st, "role", None) == "slave")
        if stage is not None and stage.kind == syncchain.TABLES and slave_here:
            self.log(synctext.TABLES_SKIPPED)
        if stage is not None:
            self._chain.done("failed")
        self._finish_chain()

    def _finish_chain(self, sound: bool = True) -> None:
        """The chain is over: auto.lock removed, the stray-save check, one
        sound (done only when every stage went well). F-11 (D16): a passage in which the
        engine ran and whose every stage went well ends with «Passaggio automatico
        completato.», once, after the lines of its last stage (the check of the reloaded
        world); a failed, stopped or refused one never says it, nor one in which the
        engine never ran (a write that found nothing to write: no line, as before)."""
        chain, self._chain = self._chain, None
        if chain is None:
            return
        ran, self._chain_ran = self._chain_ran, False
        if ran and chain.finished() and not chain.failed():
            self.log(autoswitch.MSG_DONE)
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
                # F-11 (stage 23, D16): inside a chain the end of one run is not the end of
                # the passage: its «completato» is said once by _finish_chain, last
                if self._chain is not None and t.message == autoswitch.MSG_DONE:
                    self._chain_ran = True
                elif t.message:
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
    def _pair_question(self, role: str, club) -> str:
        """F-6 (ruling R82 (3)): the question that ends the pair before registering `club`
        as `role` ("" when the pair stays as it is, or no controller says)."""
        ask = getattr(self.sync, "registration_question", None) if self.sync is not None else None
        if not callable(ask):
            return ""
        try:
            got = ask(role, club.token, club.name)
        except Exception:                   # fail closed: asked, "no" keeps everything
            return synctext.register_ends_pair(DASH, self.cfg.master.slot, DASH, self.cfg.slave.slot,
                                               club.name, role)
        return got if isinstance(got, str) else ""

    def _register_world(self, role: str) -> None:
        st = self._status
        if st is None or st.state != monitor.LOADED or st.club is None:
            self.log("Nessuna Master League caricata: impossibile registrare.")
            return
        # F-6 (R82 (3)): over a pair, a registration that would change what the pair was made
        # for is asked first (and over a pair held on other slots, any registration ends it)
        ends_pair = self._pair_question(role, st.club)
        if st.role == role and not ends_pair:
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
        if ends_pair:
            # the refusal comes before the settings change: "no" keeps the pair and the settings
            if not messagebox.askyesno("Registra", ends_pair):
                names = getattr(self.sync, "pair_club_names", None)
                kept = names() if callable(names) else (DASH, DASH)
                self.log(synctext.register_kept(*kept))
                return
        elif replacing and not messagebox.askyesno(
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
        keeps = getattr(self.sync, "keeps_pair", None) if self.sync is not None else None
        try:
            kept_pair = bool(keeps(role, st.club.token)) if callable(keeps) and not ends_pair else False
        except Exception:
            kept_pair = False
        if ends_pair or (replacing and not kept_pair):
            # the pair ends: the owner answered yes (F-6), or a registered club was replaced by
            # a club that is not the pair's own
            if self.sync is not None:
                try:
                    lines = self.sync.forget()
                    for line in lines if isinstance(lines, list) else ():   # R76 m-8: a .rotto held
                        if isinstance(line, str) and line:
                            self.log(line)
                except Exception as e:
                    self.log(synctext.pair_not_saved(e))       # F-5: plain when held by another program
        try:
            self.mon.set_config(new_cfg)
        except Exception as e:
            self.log("Errore nell'aggiornare il monitor: %s" % e)
        if self.sync is not None:
            lines = self.sync.set_config(new_cfg)
            for line in lines if isinstance(lines, list) else ():     # F-6: an old pair adopted now
                if isinstance(line, str) and line:
                    self.log(line)
        self.log("%s registrato come %s" % (st.club.name, role))
        self.refresh()

    def _copy_now(self) -> None:
        if self._auto_running():
            return   # the button is disabled too: no slot copy while the run makes the game save
        if self._pair_foreign():
            # R86 (2): no copy of the held settings' slots (they are not the pair's, and their
            # copies would rotate the pair's own away): refused, said in the Registro and shown
            self.log(synctext.COPY_HELD)
            messagebox.showwarning("Copia ora", synctext.COPY_HELD)
            return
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
        # R75 (4): the checks before the question, as «Recupera slot»
        if self._restore_refused(number, None, "Ripristina"):
            return
        if not messagebox.askyesno("Ripristina",
                                   "Ripristinare la copia n. %d? I salvataggi attuali "
                                   "verranno sostituiti." % number):
            return
        self._run_restore(number)

    def _run_restore(self, number: int, only=None, title: str = "Ripristina",
                     done: str | None = None, role: str | None = None) -> None:
        """While a restore runs the automatic switch cannot start. `role`: the world a
        «Recupera slot» restores (None: both slots, «Ripristina»)."""
        self._restoring = True
        try:
            self._update_auto_buttons()
            self._do_restore(number, only, title, done, role)
        finally:
            self._restoring = False
            self._update_auto_buttons()

    def _restore_refused(self, number: int, role: str | None, title: str) -> bool:
        """Before any file of a restore moves: F-5b (R73) first, the pair the controller
        could not write is written (`_pair_not_written`); then the deals' restore rule
        (rulings R54, R71 (4): `restore_check`, a master-only «Recupera slot» across a deal,
        a dry run of `pair.after_restore`). True, the line logged and shown in the restore's
        own warning box (the user is in this window, answering its restore), when the
        restore must not run. A check that raises refuses too. R30 first: a pair file that
        does not read now (the pair after a restore would be made from that failed read)."""
        line = ""
        if self.sync is not None and getattr(self.sync, "unreadable", False) is True:
            hold = getattr(self.sync, "hold", "")
            line = hold if isinstance(hold, str) and hold else synctext.PAIR_BROKEN
        line = line or self._pair_not_written()
        if not line:
            check = getattr(self.sync, "restore_check", None) if self.sync is not None else None
            if callable(check):
                try:
                    got = check(number, role)
                except Exception as e:
                    got = self._sync_failed(e)
                line = got if isinstance(got, str) else ""
        line = line or self._foreign_copy(number)
        if not line:
            return False
        self.log(line)
        messagebox.showwarning(title, line)
        return True

    def _foreign_copy(self, number: int) -> str:
        """F-6 (ruling R82 (4)): the line refusing copy `number` when it was made for other
        slots than the settings' (`BackupStore.foreign`), "" otherwise. A store that cannot
        tell says nothing here: its restore refuses such a copy itself, before any file moves."""
        foreign = getattr(self.store, "foreign", None)
        if not callable(foreign):
            return ""
        try:
            slots = foreign(number)
        except Exception:
            return ""
        if not slots:
            return ""
        return synctext.restore_foreign(number, tuple(slots), self.cfg.master.slot, self.cfg.slave.slot)

    def _safety_line(self, safety: int) -> str:
        """What the "prima del ripristino" copy `safety` holds, and only that (F-6, R82 (4)):
        the slots of its files when the store lists them, else the sentence of before."""
        hashes = getattr(self.store, "hashes", None)
        try:
            files = hashes(safety) if callable(hashes) else None
        except Exception:
            files = None
        if isinstance(files, dict) and files:
            try:
                slots = tuple(sorted(backups.slot_of_filename(n) for n in files))
            except (ValueError, TypeError):
                slots = ()
            if slots:
                return synctext.safety_kept(safety, slots)
        return ("I salvataggi precedenti sono stati conservati nella "
                "copia di sicurezza n. %d (prima del ripristino)." % safety)

    def _do_restore(self, number: int, only, title: str, done: str | None,
                    role: str | None = None) -> None:
        """Shared by Ripristina and Recupera slot: refuse while the game runs,
        run the restore, report the outcome in the log and a message box."""
        # R30: coppia.json does not read now (the pair after a restore would be made from that
        # failed read and written over the file); F-5b (R73): the pair decided is not on disk
        # yet (a restore now could be lost with it at a close); then the deals' restore rule:
        # all refused before any file moves, again after the question (it let events in)
        if self._restore_refused(number, role, title):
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
        except backups.ForeignVersion as e:     # F-6: refused by the store before anything moved
            msg = synctext.restore_foreign(e.number, tuple(e.slots), self.cfg.master.slot,
                                           self.cfg.slave.slot)
            self.log(msg)
            messagebox.showerror(title, msg)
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
                msg += " " + self._safety_line(safety)
            try:
                self.watcher.mark_current_as_handled()   # no extra "automatica" copy
            except Exception as e:
                self.log("Errore nel segnare i salvataggi come gestiti: %s" % e)
            if self.sync is not None:
                try:
                    # ruling F4: the copy restored; R16: one slot only never keeps a guessed base;
                    # R41/R54: the deals follow it, `role` the world of a one-slot restore; the
                    # lines of the deals dropped or rolled back (or of the hold) are logged
                    lines = self.sync.restored(number, partial=only is not None, role=role)
                    for line in lines if isinstance(lines, list) else ():
                        if isinstance(line, str) and line:
                            self.log(line)
                except Exception as e:
                    self.log(synctext.pair_not_saved(e))       # F-5: plain when held by another program
            self.log(msg)
            messagebox.showinfo(title, msg)
        rescue = getattr(self.store, "last_rescue_dir", None)
        if rescue:
            self.log("File di recupero di un ripristino interrotto spostati in: %s" % rescue)
        self.refresh()


# -- the deal window (Task 14-3) ---------------------------------------------------------------
DEAL_CHECK_MS = 400        # ms of quiet in the deal form before its check (the check reads the game)
# an amount typed in the form: digits, or digits grouped by dots ("10.000.000"); never "1.5"
_AMOUNT = re.compile(r"-?(?:\d{1,3}(?:\.\d{3})+|\d+)", re.ASCII)
_YEARS = tuple(str(y) for y in range(appsync.CONTRACT_YEARS[0], appsync.CONTRACT_YEARS[1] + 1))
_OPTION_YEARS = tuple(str(y) for y in range(deals.OPTION_YEARS[0], deals.OPTION_YEARS[1] + 1))
# the functions each kind of the form can be (`deals.FUNCTIONS`); the options are exercised
# from the list
# the terms in yen (R75 (1)); solidarity is a percent
YEN_TERMS = ("release_fee", "bonus_appearance", "bonus_win", "bonus_clean_sheet")
KIND_FUNCTIONS = {"sale": ("sale_ab", "sale_ba"), "swap": ("swap",),
                  "loan": tuple(f for f in deals.FUNCTIONS if f.startswith("loan_"))}


def _amount(text: str, signed: bool = False) -> int | None:
    """An amount typed in the deal form (yen, as `appsync.DealForm` takes it): digits, spaces
    and dots between groups of three allowed; a leading minus only when `signed` (the cash
    of a swap paid by club B). None for an empty or unreadable field, never a guess."""
    t = text.strip().replace(" ", "")
    if not t or not _AMOUNT.fullmatch(t) or (t.startswith("-") and not signed):
        return None
    return int(t.replace(".", ""))


def _years(text: str, allowed=_YEARS) -> int | None:
    t = text.strip()
    return int(t) if t in allowed else None


def _enable(widget, on: bool) -> None:
    widget.state(["!disabled"] if on else ["disabled"])


def deal_form_function(form: appsync.DealForm, date: datetime.date | None, a_ids) -> str | None:
    """The function (`deals.FUNCTIONS`) the form's choice is, as the controller judges it:
    the kind, the club of the player (A's: `_ab`), the months and the master's `date`. None
    while it cannot be told (no player, no months, no date, a closed window)."""
    if form.kind == "swap":
        return deals.SWAP
    if form.player is None or date is None:
        return None
    a_side = form.player in a_ids
    if form.kind == "sale":
        return deals.SALE_AB if a_side else deals.SALE_BA
    if form.kind != "loan":
        return None
    try:
        probe = deals.Deal(number=0, kind=deals.LOAN_AB if a_side else deals.LOAN_BA, date=date,
                           player=form.player, fee=0, months=form.months,
                           loan_end=deals.loan_end_for(date, form.months))
        return deals.function_of(probe)
    except SyncError:
        return None


class DealWindow:
    """«Affari tra i due club» (Task 14-3; ruling R64 OPEN-11): the pair's deals with
    «Annulla l'affare» and «Esercita il riscatto», always; under them the new-deal form, or
    in its place the lines that refuse any deal now (`deal_form_refusals`). Never modal:
    every refusal and outcome is a line here and in the Registro.

    Ruling R42, the window's switch: a function not in `proven.DEAL_KINDS`, or a term not
    in `proven.DEAL_TERMS`, is greyed with its line (`kind_not_proven`, `term_not_proven`),
    and neither «Conferma» nor «Esercita il riscatto» works for it - whatever the
    controller says: the window never calls `record_deal` / `record_option` then. Every
    press refuses while the pair file is not written (F-5) or a run, a chain or a restore
    goes on. The window reads the game only through the controller (`deal_choices`,
    `deal_form_refusals`, `deal_check`, `option_end_preview`, `option_check`) and never
    writes it."""

    def __init__(self, app: "App"):
        self.app = app
        self.top = tk.Toplevel(app)
        title = synctext.DEAL_WINDOW_TITLE
        try:
            if app._prova_banner()[0] == "valid":     # R91: a test pair's deals
                title += synctext.TEST_PAIR_SUFFIX
        except Exception:
            pass
        self.top.title(title)
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self._key = None                  # what the form area was computed on
        self._job = None                  # the pending check of the form
        # destroyed with the main window too: no pending check may outlive it
        self.top.bind("<Destroy>", self._destroyed, add="+")
        self._rows: tuple = ()
        self._numbers: list[int] = []
        self._players: list[tuple[int, str, str]] = []     # (id, text offered, "a" / "b")
        self._known: dict[int, str] = {}                     # player names seen in the squads
        self._form_shown = False
        self._names = synctext.Names(*app._club_names())
        self._build()
        self.refresh(force=True)

    # -- layout ----------------------------------------------------------------------------
    def _build(self) -> None:
        top = self.top
        self.list_frame = ttk.LabelFrame(top, text=synctext.DEALS_FRAME)
        self.list_frame.pack(fill="x", padx=8, pady=(8, 4))
        self.deal_list = tk.Listbox(self.list_frame, width=96, height=6, exportselection=False)
        self.deal_list.pack(fill="x", padx=4, pady=4)
        self.deal_list.bind("<<ListboxSelect>>", lambda _e: self._update_list_buttons())
        bar = ttk.Frame(self.list_frame)
        bar.pack(anchor="w", padx=4)
        self.cancel_btn = ttk.Button(bar, text=synctext.CANCEL_DEAL_BUTTON, command=self._cancel)
        self.exercise_btn = ttk.Button(bar, text=synctext.EXERCISE_BUTTON, command=self._exercise)
        self.cancel_btn.pack(side="left", padx=(0, 6))
        self.exercise_btn.pack(side="left")
        self.list_var = tk.StringVar(top, "")         # why the selected deal cannot be acted on
        self.list_msg_var = tk.StringVar(top, "")     # what the last press of the list did
        for var in (self.list_var, self.list_msg_var):
            ttk.Label(self.list_frame, textvariable=var, wraplength=680,
                      justify="left").pack(anchor="w", padx=4, pady=(2, 0))
        new = ttk.LabelFrame(top, text=synctext.NEW_DEAL_FRAME)
        new.pack(fill="both", expand=True, padx=8, pady=(4, 8))
        self.form_msg_var = tk.StringVar(top, "")     # what the last «Conferma» did
        ttk.Label(new, textvariable=self.form_msg_var, wraplength=680,
                  justify="left").pack(side="bottom", anchor="w", padx=4, pady=(2, 4))
        self.refusal_var = tk.StringVar(top, "")      # the lines in the form's place
        self.refusal_label = ttk.Label(new, textvariable=self.refusal_var, wraplength=680,
                                       justify="left")
        self.form_frame = ttk.Frame(new)
        self._build_form(self.form_frame)

    def _build_form(self, f) -> None:
        names = synctext.DEAL_FIELD_LABELS
        top = self.top
        watched = []

        def var(value=""):
            v = tk.StringVar(top, value)
            watched.append(v)
            return v

        def label(text, row, column=0, field=None):
            lbl = ttk.Label(f, text=synctext.money_label(text) if field else text)
            lbl.grid(row=row, column=column, sticky="w", padx=(0, 6), pady=1)
            if field:
                self.field_labels[field] = lbl

        def entry(v, row, column=1, field=None, parent=f):
            """An amount's field, and next to it the amount read (R75 (1): «= ¥46.012.500»)."""
            cell = ttk.Frame(parent)
            cell.grid(row=row, column=column, sticky="w", pady=1)
            e = ttk.Entry(cell, textvariable=v, width=16)
            e.pack(side="left")
            if field:
                self.echo_vars[field] = tk.StringVar(top, "")
                self._amount_vars[field] = v
                ttk.Label(cell, textvariable=self.echo_vars[field]).pack(side="left", padx=(4, 0))
            return e

        self.field_labels, self.echo_vars, self._amount_vars = {}, {}, {}

        def years(v, row, column, values):
            box = ttk.Combobox(f, textvariable=v, values=values, state="readonly", width=4)
            box.grid(row=row, column=column, sticky="w", pady=1)
            return box

        self.kind_var = var()
        kinds = ttk.Frame(f)
        kinds.grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 4))
        self.kind_btns = {}
        for kind, text in synctext.DEAL_KIND_LABELS.items():
            b = ttk.Radiobutton(kinds, text=text, value=kind, variable=self.kind_var)
            b.pack(side="left", padx=(0, 12))
            self.kind_btns[kind] = b
        self.player_var, self.other_var = var(), var()
        label(names["player"], 1)
        self.player_box = ttk.Combobox(f, textvariable=self.player_var, state="readonly", width=44)
        self.player_box.grid(row=1, column=1, columnspan=3, sticky="w", pady=1)
        label(names["other_player"], 2)
        self.other_box = ttk.Combobox(f, textvariable=self.other_var, state="readonly", width=44)
        self.other_box.grid(row=2, column=1, columnspan=3, sticky="w", pady=1)
        self.fee_var = var()
        label(names["fee"], 3, field="fee")
        self.fee_entry = entry(self.fee_var, 3, field="fee")
        self.wage_var, self.years_var = var(), var()
        label(names["wage"], 4, field="wage")
        self.wage_entry = entry(self.wage_var, 4, field="wage")
        label(names["contract_years"], 4, 2)
        self.years_box = years(self.years_var, 4, 3, _YEARS)
        self.other_wage_var, self.other_years_var = var(), var()
        label(names["other_wage"], 5, field="other_wage")
        self.other_wage_entry = entry(self.other_wage_var, 5, field="other_wage")
        label(names["other_contract_years"], 5, 2)
        self.other_years_box = years(self.other_years_var, 5, 3, _YEARS)
        self.months_var = var()
        months = ttk.Frame(f)
        months.grid(row=6, column=0, columnspan=4, sticky="w", pady=(4, 0))
        self.month_btns = {}
        for value, text in synctext.LOAN_MONTH_LABELS.items():
            b = ttk.Radiobutton(months, text=text, value=str(value), variable=self.months_var)
            b.pack(side="left", padx=(0, 12))
            self.month_btns[value] = b
        self.option_var = tk.BooleanVar(top, False)
        watched.append(self.option_var)
        self.option_chk = ttk.Checkbutton(f, text=names["option"], variable=self.option_var)
        self.option_chk.grid(row=7, column=0, columnspan=4, sticky="w", pady=(4, 0))
        self.option_fee_var, self.option_wage_var, self.option_years_var = var(), var(), var()
        label(names["option_fee"], 8, field="option_fee")
        self.option_fee_entry = entry(self.option_fee_var, 8, field="option_fee")
        label(names["option_wage"], 9, field="option_wage")
        self.option_wage_entry = entry(self.option_wage_var, 9, field="option_wage")
        label(names["option_contract_years"], 10)
        self.option_years_box = years(self.option_years_var, 10, 1, _OPTION_YEARS)
        self.preview_var = tk.StringVar(top, "")      # OPTION_END_SHOWN under the field
        ttk.Label(f, textvariable=self.preview_var, wraplength=600,
                  justify="left").grid(row=11, column=0, columnspan=4, sticky="w")
        terms = ttk.LabelFrame(f, text=synctext.DEAL_TERMS_FRAME)
        terms.grid(row=12, column=0, columnspan=4, sticky="we", pady=(6, 0))
        self.term_vars, self.term_value_vars = {}, {}
        self.term_boxes, self.term_entries, self.term_labels = {}, {}, {}
        self.term_name_labels = {}
        for i, t in enumerate(deals.TERMS):
            yen = t in YEN_TERMS                      # solidarity is a percent
            name = synctext.term_name(t)
            self.term_name_labels[t] = ttk.Label(terms, text=synctext.money_label(name) if yen else name)
            self.term_name_labels[t].grid(row=i, column=0, sticky="w", padx=4)
            self.term_vars[t] = var(synctext.TERM_NO)
            self.term_boxes[t] = ttk.Combobox(terms, textvariable=self.term_vars[t], state="readonly",
                                              values=(synctext.TERM_NO, synctext.TERM_YES), width=4)
            self.term_boxes[t].grid(row=i, column=1, sticky="w")
            self.term_value_vars[t] = var()
            self.term_entries[t] = entry(self.term_value_vars[t], i, 2, field=t if yen else None, parent=terms)
            self.term_labels[t] = ttk.Label(terms, text="", wraplength=380, justify="left")
            self.term_labels[t].grid(row=i, column=3, sticky="w", padx=4)
        functions = ttk.LabelFrame(f, text=synctext.DEAL_FUNCTIONS_FRAME)
        functions.grid(row=13, column=0, columnspan=4, sticky="we", pady=(6, 0))
        self.function_labels = {}
        for function in deals.FUNCTIONS:
            lbl = ttk.Label(functions, text="", wraplength=640, justify="left")
            lbl.pack(anchor="w", padx=4)
            self.function_labels[function] = lbl
        self.check_var = tk.StringVar(top, "")        # the lines against the form as it is
        ttk.Label(f, textvariable=self.check_var, wraplength=640,
                  justify="left").grid(row=14, column=0, columnspan=4, sticky="w", pady=(6, 0))
        self.confirm_btn = ttk.Button(f, text=synctext.CONFIRM_BUTTON, command=self._confirm)
        self.confirm_btn.grid(row=15, column=0, sticky="w", pady=(4, 0))
        for v in watched:
            v.trace_add("write", self._changed)

    # -- reading the window ----------------------------------------------------------------
    def alive(self) -> bool:
        try:
            return bool(self.top.winfo_exists())
        except tk.TclError:
            return False

    def _pair(self) -> pair.Pair:
        p = getattr(self.app.sync, "pair", None)
        return p if isinstance(p, pair.Pair) else pair.Pair()

    def _current(self) -> dict[str, str | None]:
        tracker = self.app.tracker
        return dict(tracker.current) if tracker is not None else {"master": None, "slave": None}

    def _date(self) -> datetime.date | None:
        """The master's date (the form is shown only with the master loaded)."""
        return self.app._status.date if self.app._master_loaded() else None

    def player_text(self, player: int) -> str:
        """The text offered for `player`, "" when he is in neither squad."""
        return next((text for pid, text, _side in self._players if pid == player), "")

    def _player_id(self, text: str, side: str | None = None) -> int | None:
        return next((pid for pid, t, s in self._players if t == text and side in (None, s)), None)

    def form(self) -> appsync.DealForm | None:
        """The form as filled in now (None: no kind chosen). An empty or unreadable field
        is None (the controller's form lines say what is missing); a term set to «Sì» with
        no readable value keeps its text, so it is refused, never taken as «No»."""
        kind = self.kind_var.get()
        if kind not in appsync.FORM_KINDS:
            return None
        fields = dict(fee=_amount(self.fee_var.get(), signed=kind == "swap"))
        if kind in ("sale", "swap"):
            fields.update(wage=_amount(self.wage_var.get()), contract_years=_years(self.years_var.get()))
        if kind == "swap":
            fields.update(other_player=self._player_id(self.other_var.get(), "b"),
                          other_wage=_amount(self.other_wage_var.get()),
                          other_contract_years=_years(self.other_years_var.get()))
        if kind == "loan":
            fields["months"] = {"6": 6, "12": 12}.get(self.months_var.get())
            if self.option_var.get():
                fields.update(option_fee=_amount(self.option_fee_var.get()),
                              option_wage=_amount(self.option_wage_var.get()),
                              option_contract_years=_years(self.option_years_var.get(), _OPTION_YEARS))
        for t in deals.TERMS:
            if self.term_vars[t].get() == synctext.TERM_YES:
                text = self.term_value_vars[t].get()
                value = _amount(text)
                fields[t] = value if value is not None else text.strip()
        return appsync.DealForm(kind, self._player_id(self.player_var.get()), **fields)

    def _missing(self, form: appsync.DealForm) -> bool:
        need = [form.player, form.fee]
        if form.kind in ("sale", "swap"):
            need += [form.wage, form.contract_years]
        if form.kind == "swap":
            need += [form.other_player, form.other_wage, form.other_contract_years]
        if form.kind == "loan":
            need.append(form.months)
            if self.option_var.get():
                need += [form.option_fee, form.option_wage, form.option_contract_years]
        return any(x is None for x in need) or any(isinstance(getattr(form, t), str) for t in deals.TERMS)

    def _function(self, form: appsync.DealForm) -> str | None:
        return deal_form_function(form, self._date(), {pid for pid, _t, s in self._players if s == "a"})

    def _off_line(self, code: str, what: str) -> str:
        p = self._pair()
        return appsync.refusal_text((code, (what,)), self._names, p.a, p.b)

    def _greyed(self, function: str | None) -> list[str]:
        """Ruling R42: the lines of the greyed choices in the form - its function not in
        `proven.DEAL_KINDS`, each term at «Sì» not in `proven.DEAL_TERMS`."""
        out = []
        if function is not None and function not in proven.DEAL_KINDS:
            out.append(self._off_line("kind_not_proven", function))
        out += [self._off_line("term_not_proven", t) for t in deals.TERMS
                if self.term_vars[t].get() == synctext.TERM_YES and t not in proven.DEAL_TERMS]
        return out

    def _option_gate(self, d: deals.Deal) -> list[str]:
        """The window's own refusals of «Esercita il riscatto» on `d`: not a `done` loan with
        an option not exercised yet (`no_option`); its function not in
        `proven.DEAL_KINDS` (`kind_not_proven`). [] when the controller is asked."""
        p = self._pair()
        recorded = any(x.kind == deals.OPTION and x.of_deal == d.number for x in p.deals)
        if d.kind not in deals.LOANS or d.state != "done" or d.option_fee is None or recorded:
            return [appsync.refusal_text(("no_option", ()), self._names, p.a, p.b)]
        function = "option_owner_a" if d.kind == deals.LOAN_AB else "option_owner_b"
        if function not in proven.DEAL_KINDS:
            return [self._off_line("kind_not_proven", function)]
        return []

    def _selected(self) -> deals.Deal | None:
        sel = self.deal_list.curselection()
        if not sel or sel[0] >= len(self._numbers):
            return None
        number = self._numbers[sel[0]]
        return next((d for d in self._pair().deals if d.number == number), None)

    def _lines(self, got) -> list[str]:
        """A controller's answer as lines; anything else is no line."""
        return [x for x in got if isinstance(x, str) and x] if isinstance(got, (list, tuple)) else []

    # -- showing ---------------------------------------------------------------------------
    def refresh(self, force: bool = False) -> None:
        """The list from the pair at every call; the form area again (the controller's
        reads) only when the pair, the loaded world, the slot files, the pair file's state
        or a run changed, or `force`."""
        if not self.alive():
            return
        p = self._pair()
        st = self.app._status
        stopped = self.app._deal_actions_stopped()
        current = self._current()
        key = (p, getattr(st, "state", None), getattr(st, "role", None), getattr(st, "date", None),
               tuple(sorted(current.items())), self.app._unsaved_pair(), stopped)
        changed = force or key != self._key
        if changed:
            self._key = key
            if not stopped:              # nothing read from the game while a run goes on
                self._load_choices()
                try:
                    lines = self._lines(self.app.sync.deal_form_refusals(st, current))
                except Exception as e:
                    lines = [self.app._sync_failed(e)]
                self._show_form(lines)
        self._show_list(p)
        if changed:
            self._update_fields()
            self.check_now()
            self._update_list_buttons()

    def _load_choices(self) -> None:
        try:
            got = self.app.sync.deal_choices(self.app._status)
        except Exception:
            got = {}
        got = got if isinstance(got, dict) else {}
        players = []
        for side, club in (("a", self._names.a), ("b", self._names.b)):
            for pid, name in got.get(side) or []:
                players.append((pid, synctext.player_choice(name, club), side))
                self._known[pid] = name
        self._players = players
        self._names = synctext.Names(self._names.a, self._names.b, {}, dict(self._known))
        self.player_box.configure(values=[t for _pid, t, _s in players])
        self.other_box.configure(values=[t for _pid, t, s in players if s == "b"])

    def _show_form(self, lines: list[str]) -> None:
        """R64 OPEN-11: the form when nothing refuses a deal now, else its lines."""
        self._form_shown = not lines
        self.refusal_var.set("\n".join(lines))
        if lines:
            if self.form_frame.winfo_manager():
                self.form_frame.pack_forget()
            if not self.refusal_label.winfo_manager():
                self.refusal_label.pack(anchor="w", padx=4, pady=4)
        else:
            if self.refusal_label.winfo_manager():
                self.refusal_label.pack_forget()
            if not self.form_frame.winfo_manager():
                self.form_frame.pack(fill="both", expand=True, padx=4, pady=4)

    def _show_list(self, p: pair.Pair) -> None:
        ordered = sorted(p.deals, key=lambda d: d.number)
        rows = tuple(synctext.deal_row(d.number, appsync.deal_function(d, p.deals), d.player, d.state,
                                       self._names) for d in ordered)
        if rows == self._rows:
            return
        chosen = self._selected()
        self._rows, self._numbers = rows, [d.number for d in ordered]
        self.deal_list.delete(0, "end")
        for row in rows:
            self.deal_list.insert("end", row)
        if chosen is not None and chosen.number in self._numbers:
            self.deal_list.selection_set(self._numbers.index(chosen.number))
        self._update_list_buttons()

    def _update_fields(self) -> None:
        """Every control of the form by the kind chosen, the switches and a run going on."""
        live = not self.app._deal_actions_stopped()
        kind = self.kind_var.get()
        for k, b in self.kind_btns.items():
            _enable(b, live and any(f in proven.DEAL_KINDS for f in KIND_FUNCTIONS[k]))
        chosen = live and kind in appsync.FORM_KINDS
        _enable(self.player_box, chosen)
        _enable(self.fee_entry, chosen)
        for w in (self.wage_entry, self.years_box):
            _enable(w, chosen and kind in ("sale", "swap"))
        for w in (self.other_box, self.other_wage_entry, self.other_years_box):
            _enable(w, chosen and kind == "swap")
        for w in list(self.month_btns.values()) + [self.option_chk]:
            _enable(w, chosen and kind == "loan")
        for w in (self.option_fee_entry, self.option_wage_entry, self.option_years_box):
            _enable(w, chosen and kind == "loan" and bool(self.option_var.get()))
        for function, lbl in self.function_labels.items():
            on = function in proven.DEAL_KINDS
            lbl.configure(text=synctext.function_name(function, self._names) if on
                          else self._off_line("kind_not_proven", function))
            _enable(lbl, on)
        for t in deals.TERMS:
            on = t in proven.DEAL_TERMS
            self.term_labels[t].configure(text="" if on else self._off_line("term_not_proven", t))
            _enable(self.term_labels[t], on)
            _enable(self.term_boxes[t], live and on)
            _enable(self.term_entries[t], live and on and self.term_vars[t].get() == synctext.TERM_YES)

    def _judge(self) -> tuple[list[str], bool]:
        """(the lines against the form as it is, whether «Conferma» works). A greyed choice
        (R42) is told by the window and the controller is not asked; otherwise
        `deal_check`'s lines. «Conferma» works only with the function known and in
        `proven.DEAL_KINDS`, no greyed choice, every field filled and no line."""
        if self.app._deal_actions_stopped() or not self._form_shown:
            return [], False
        form = self.form()
        if form is None:
            return [], False
        function = self._function(form)
        greyed = self._greyed(function)
        if greyed:
            return greyed, False
        try:
            lines = self._lines(self.app.sync.deal_check(form, self.app._status, self._current()))
        except Exception as e:
            return [self.app._sync_failed(e)], False
        ok = (function is not None and function in proven.DEAL_KINDS and not lines
              and not self._missing(form))
        return lines, ok

    def check_now(self) -> None:
        """The check of the form now (a change waits DEAL_CHECK_MS for it)."""
        self._cancel_job()
        if not self.alive():
            return
        lines, ok = self._judge()
        self.check_var.set("\n".join(lines))
        _enable(self.confirm_btn, ok)
        self._show_preview()

    def _show_preview(self) -> None:
        """OPTION_END_SHOWN under «Anni di contratto se riscattato»: the date an exercise of
        the option would write (plan L607)."""
        form = self.form()
        text = ""
        if (form is not None and form.kind == "loan" and self.option_var.get()
                and self._form_shown and not self.app._deal_actions_stopped()):
            try:
                date = self.app.sync.option_end_preview(form, self.app._status)
            except Exception:
                date = None
            if isinstance(date, datetime.date):
                text = synctext.option_end_shown(date)
        self.preview_var.set(text)

    def _update_list_buttons(self) -> None:
        """«Annulla l'affare»: a `new` deal selected, no write waiting for its check.
        «Esercita il riscatto» (R51): a `done` loan with an option, its function on, and
        the controller's `option_check` empty; the reason under the list otherwise."""
        d = self._selected()
        p = self._pair()
        live = not self.app._deal_actions_stopped()
        _enable(self.cancel_btn, live and d is not None and d.state == "new" and p.pending is None)
        reason, can = [], False
        if d is not None and d.kind in deals.LOANS:
            reason = self._option_gate(d)
            if not reason and live:
                try:
                    got = self.app.sync.option_check(d.number, self.app._status, self._current())
                    reason, can = self._lines(got), isinstance(got, (list, tuple)) and not self._lines(got)
                except Exception as e:
                    reason = [self.app._sync_failed(e)]
        _enable(self.exercise_btn, live and can)
        self.list_var.set("\n".join(reason))

    def select(self, index: int) -> None:
        """Select the `index`-th deal of the list (as a click does)."""
        self.deal_list.selection_clear(0, "end")
        self.deal_list.selection_set(index)
        self._update_list_buttons()

    # -- changes -----------------------------------------------------------------------------
    def _changed(self, *_args) -> None:
        self._update_fields()
        self._show_amounts()
        self._cancel_job()
        self._job = self.top.after(DEAL_CHECK_MS, self.check_now)

    def _show_amounts(self) -> None:
        """R75 (1): each amount as it was read, next to its field (a swap's cash may be
        negative); nothing for an empty or unreadable one."""
        swap = self.kind_var.get() == "swap"
        for field, v in self._amount_vars.items():
            self.echo_vars[field].set(synctext.amount_echo(_amount(v.get(), signed=swap and field == "fee")))

    def _cancel_job(self) -> None:
        if self._job is not None:
            job, self._job = self._job, None
            try:
                self.top.after_cancel(job)
            except Exception:
                pass

    def _told(self, var, lines) -> None:
        """An outcome: its lines in the window and in the Registro, once each."""
        lines = self._lines(lines)
        var.set("\n".join(lines))
        for line in lines:
            self.app.log(line)

    def _after_change(self) -> None:
        self.app.refresh()
        self.refresh(force=True)

    def _clear_form(self) -> None:
        for v in (self.kind_var, self.player_var, self.other_var, self.fee_var, self.wage_var,
                  self.years_var, self.other_wage_var, self.other_years_var, self.months_var,
                  self.option_fee_var, self.option_wage_var, self.option_years_var):
            v.set("")
        self.option_var.set(False)
        for t in deals.TERMS:
            self.term_vars[t].set(synctext.TERM_NO)
            self.term_value_vars[t].set("")

    def _confirm(self) -> None:
        """«Conferma»: the deal recorded by the controller (`record_deal`, which checks it
        again), never for a greyed choice (R42)."""
        if self.app._deal_actions_stopped():
            return
        unsaved = self.app._pair_not_written()
        if unsaved:
            self._told(self.form_msg_var, [unsaved])
            return
        form = self.form()
        if form is None:
            return
        function = self._function(form)
        greyed = self._greyed(function)
        if greyed or function is None:
            self._told(self.form_msg_var, greyed)
            return
        try:
            result, lines = self.app.sync.record_deal(form, self.app._status, self._current())
        except Exception as e:
            result, lines = appsync.FAILED, [self.app._sync_failed(e)]
        self._told(self.form_msg_var, lines)
        if result == appsync.OK:
            self._clear_form()
            self._after_change()

    def _cancel(self) -> None:
        """«Annulla l'affare» (R43 part 2): the controller removes a `new` deal and says
        why not otherwise; works with every switch off."""
        d = self._selected()
        if d is None or self.app._deal_actions_stopped():
            return
        unsaved = self.app._pair_not_written()
        if unsaved:
            self._told(self.list_msg_var, [unsaved])
            return
        try:
            result, lines = self.app.sync.cancel_deal(d.number)
        except Exception as e:
            result, lines = appsync.FAILED, [self.app._sync_failed(e)]
        self._told(self.list_msg_var, lines)
        if result == appsync.OK:
            self._after_change()

    def _exercise(self) -> None:
        """«Esercita il riscatto» (plan L609, R51): the option recorded by the controller
        (`record_option`), never while its function is off (R42)."""
        d = self._selected()
        if d is None or self.app._deal_actions_stopped():
            return
        unsaved = self.app._pair_not_written()
        if unsaved:
            self._told(self.list_msg_var, [unsaved])
            return
        refused = self._option_gate(d)
        if refused:
            self._told(self.list_msg_var, refused)
            return
        try:
            result, lines = self.app.sync.record_option(d.number, self.app._status, self._current())
        except Exception as e:
            result, lines = appsync.FAILED, [self.app._sync_failed(e)]
        self._told(self.list_msg_var, lines)
        if result == appsync.OK:
            self._after_change()

    def _destroyed(self, event) -> None:
        if event.widget is self.top:
            self._cancel_job()

    def close(self) -> None:
        self._cancel_job()
        try:
            self.top.destroy()
        except tk.TclError:
            pass
        if self.app.deal_win is self:
            self.app.deal_win = None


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
        # R83: a first start writes the settings (the defaults) before any copy is made
        cfg, not_written = config.load_at_start(cfg_path, app_dir)
        state = worldstate.load(state_path)
    except fileio.Unreadable as e:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Dual Master League", synctext.file_busy(e, synctext.AGAIN_START))
        root.destroy()
        return
    except config.Missing as e:
        # F-6 (R82 (2)): settings missing or not valid next to a pair: never the defaults
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Dual Master League", synctext.config_stop(e, synctext.AGAIN_START))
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
    if not_written is not None:
        note = (note + " " if note else "") + synctext.config_not_written(not_written)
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
