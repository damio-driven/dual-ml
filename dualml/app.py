"""Window of Dual Master League: shows the monitor state and wires the buttons."""
import dataclasses
import datetime
import os
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox, ttk

from . import backups, config, monitor

LOG_MAX = 200
DASH = "—"
READ_ERROR = "errore di lettura"
NAME_WIDTH = 40   # fixed width of the name column (names up to 40 characters exist)
REASON_TEXT = {"manuale": "manuale", "automatico": "automatica",
               "prima del ripristino": "prima del ripristino"}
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


def _fmt_date(d: datetime.date | None) -> str:
    return d.strftime("%d/%m/%Y") if d else DASH


class App(tk.Tk):
    def __init__(self, mon, watcher, store, cfg, cfg_path, poll_ms: int = 1000):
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

        self.title("Dual Master League")
        self.status_var = tk.StringVar(value=DASH)
        self.world_var = tk.StringVar(value=DASH)
        self.date_var = tk.StringVar(value=DASH)
        self.mono = _mono_font(self)
        self._build()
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
        ttk.Button(vbar, text="Copia ora", command=self._copy_now).pack(side="left", padx=(0, 6))
        ttk.Button(vbar, text="Ripristina", command=self._restore).pack(side="left")

        lf = ttk.LabelFrame(self, text="Registro")
        lf.pack(fill="x", padx=8, pady=8)
        self.log_list = tk.Listbox(lf, height=5, exportselection=False)
        self.log_list.pack(fill="x", padx=4, pady=4)
        self._set_buttons(False)

    # -- helpers ---------------------------------------------------------
    def log(self, text: str) -> None:
        self.log_list.insert("end", "%s  %s" % (datetime.datetime.now().strftime("%H:%M"), text))
        while self.log_list.size() > LOG_MAX:
            self.log_list.delete(0)
        self.log_list.see("end")

    def _set_buttons(self, loaded: bool, role: str = "") -> None:
        """Enable a register button only when a world is loaded and is not
        already registered under that role."""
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

    def refresh(self) -> None:
        try:
            status = self.mon.poll()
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
        try:
            self._show_versions()
        except Exception as e:
            self.log("Errore nell'elenco copie: %s" % e)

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
            config.save(new_cfg, self.cfg_path)
        except ValueError:
            self.log("Questo club è già registrato come l'altro mondo.")
            return
        except OSError as e:
            self.log("Registrazione non riuscita: %s" % e)
            return
        except Exception as e:
            self.log("Registrazione non riuscita per un errore imprevisto: %s" % e)
            return
        self.cfg = new_cfg
        try:
            self.mon.set_config(new_cfg)
        except Exception as e:
            self.log("Errore nell'aggiornare il monitor: %s" % e)
        self.log("%s registrato come %s" % (st.club.name, role))
        self.refresh()

    def _copy_now(self) -> None:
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
        sel = self.versions_list.curselection()
        if not sel or sel[0] >= len(self._versions):
            self.log("Seleziona prima una copia da ripristinare.")
            return
        number = self._versions[sel[0]].number
        if not messagebox.askyesno("Ripristina",
                                   "Ripristinare la copia n. %d? I salvataggi attuali "
                                   "verranno sostituiti." % number):
            return
        # NO_ACCESS means the game is running but cannot be inspected
        running = self.mon.game_running() or (
            self._status is not None and self._status.state == monitor.NO_ACCESS)
        try:
            self.store.restore(number, game_running=running)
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
            messagebox.showwarning("Ripristina", msg)
        except (backups.RestoreFailed, backups.RestoreNotStarted) as e:
            msg = str(e)   # Italian message built by the backend
            self.log(msg)
            messagebox.showerror("Ripristina", msg)
        except backups.IncompleteVersion as e:
            msg = str(e)   # Italian message built by the backend
            self.log(msg)
            messagebox.showerror("Ripristina", msg)
        except ValueError:
            msg = ("La copia n. %d è rovinata: ripristino annullato, "
                   "salvataggi non toccati." % number)
            self.log(msg)
            messagebox.showerror("Ripristina", msg)
        except KeyError:
            msg = "La copia n. %d non esiste più." % number
            self.log(msg)
            messagebox.showerror("Ripristina", msg)
        except OSError as e:
            msg = "Ripristino non riuscito per un errore del sistema: %s" % e
            self.log(msg)
            messagebox.showerror("Ripristina", msg)
        except Exception as e:
            msg = "Ripristino non riuscito: %s" % (e,)
            self.log(msg)
            messagebox.showerror("Ripristina", msg)
        else:
            msg = "Ripristinata la copia n. %d." % number
            safety = getattr(self.store, "last_safety_version", None)
            if safety is not None:
                msg += (" I salvataggi precedenti sono stati conservati come "
                        "copia n. %d (prima del ripristino)." % safety)
            try:
                self.watcher.mark_current_as_handled()   # no extra "automatica" copy
            except Exception as e:
                self.log("Errore nel segnare i salvataggi come gestiti: %s" % e)
            self.log(msg)
            messagebox.showinfo("Ripristina", msg)
        rescue = getattr(self.store, "last_rescue_dir", None)
        if rescue:
            self.log("File di recupero di un ripristino interrotto spostati in: %s" % rescue)
        self.refresh()


def main() -> None:
    app_dir = APP_DIR
    cfg_path = os.path.join(app_dir, "dualml.json")
    cfg = config.load(cfg_path, app_dir)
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
    win = App(mon, monitor.SaveWatcher(store, paths), store, cfg, cfg_path)
    if note:
        win.log(note)

    def on_close():
        try:
            mon.close()
        finally:
            win.destroy()
    win.protocol("WM_DELETE_WINDOW", on_close)
    win.mainloop()
