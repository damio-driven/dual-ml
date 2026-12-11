"""Overall status of the game's Master League and automatic save backup."""
import datetime
import os
import struct
from dataclasses import dataclass
from typing import Callable

from . import backups, blockmap, config, menustate, process
from .sync import layout as L

NO_GAME = "gioco non avviato"
NO_ACCESS = "gioco avviato come amministratore: avvia DualML come amministratore"
NO_LIST = "elenco dei processi non leggibile"
NO_ML = "nessuna Master League caricata"
BAD_LAYOUT = "struttura non riconosciuta"
LOADED = "Master League caricata"


@dataclass(frozen=True)
class Status:
    state: str
    role: str = ""
    club: blockmap.Club | None = None
    date: datetime.date | None = None
    roster: tuple[blockmap.Player, ...] = ()
    menu: menustate.MenuState = menustate.UNKNOWN  # read only when state is LOADED


class Monitor:
    def __init__(self, cfg: config.Config,
                 pid_finder: Callable[[], int | None] = process.find_pid,
                 reader_factory: Callable[[process.GameProcess], menustate.MenuReader]
                 = menustate.MenuReader):
        self._cfg = cfg
        self._find_pid = pid_finder
        self._make_reader = reader_factory
        self._pid: int | None = None
        self._proc: process.GameProcess | None = None
        self._reader: menustate.MenuReader | None = None
        self._base: int | None = None
        self._list_unreadable = False

    def process_list_unreadable(self) -> bool:
        """True if the latest process-list query (poll or game_running) failed."""
        return self._list_unreadable

    def set_config(self, cfg: config.Config) -> None:
        """Use a new configuration from the next poll on."""
        self._cfg = cfg

    def _drop(self) -> None:
        if self._proc is not None:
            self._proc.close()
        self._proc = None
        self._reader = None
        self._pid = None
        self._base = None

    def _read_menu(self) -> menustate.MenuState:
        if self._reader is None:
            return menustate.UNKNOWN
        try:
            st = self._reader.read()
        except Exception:
            return menustate.UNKNOWN
        return st if isinstance(st, menustate.MenuState) else menustate.UNKNOWN

    def poll(self) -> Status:
        try:
            pid = self._find_pid()
            self._list_unreadable = False
        except OSError:
            self._list_unreadable = True
            self._drop()
            return Status(NO_LIST)  # cannot tell whether the game runs
        if pid is None:
            self._drop()
            return Status(NO_GAME)
        if pid != self._pid or self._proc is None:
            self._drop()
            try:
                self._proc = process.GameProcess(pid)
            except process.AccessDenied:
                return Status(NO_ACCESS)  # nothing cached: opening is retried next poll
            except process.ProcessGone:
                return Status(NO_GAME)
            self._pid = pid
            try:
                self._reader = self._make_reader(self._proc)
            except Exception:
                self._reader = None     # menu stays unknown for this process
        if not self._proc.alive():
            self._drop()
            return Status(NO_GAME)

        block = None
        if self._base is not None and not self._proc.is_block_region(self._base):
            # stage 24 D-d: after a reload the old block stayed readable and consistent at the
            # cached base for about a minute, though no longer a region a search lists: the
            # window showed its old date and advice while the game was days ahead
            self._base = None
        if self._base is not None:
            block = self._proc.read_block(self._base)
            if block is not None and not blockmap.is_consistent(block):
                block = None  # cached base no longer holds the loaded world
            if block is None:
                self._base = None  # no longer valid: search again
        if block is None:
            loaded_count, first, unloaded, other = 0, None, 0, 0
            for base in self._proc.find_blocks():
                candidate = self._proc.read_block(base)
                if candidate is None:
                    continue
                if blockmap.is_consistent(candidate):
                    loaded_count += 1
                    if first is None:
                        first = (base, candidate)  # keep one block only: they are 25.7 MB each
                elif blockmap.is_unloaded(candidate):
                    unloaded += 1  # main-menu template: never cached
                else:
                    other += 1
            if loaded_count > 1:
                return Status(BAD_LAYOUT)  # several loaded worlds: do not guess
            if loaded_count == 0:
                if unloaded or not other:
                    return Status(NO_ML)
                return Status(BAD_LAYOUT)  # fresh search found it: really unrecognised
            self._base, block = first

        token = blockmap.user_club_token(block)
        return Status(
            LOADED,
            role=config.role_of(self._cfg, token),
            club=blockmap.clubs(block)[token],
            date=blockmap.current_date(block),
            roster=tuple(blockmap.roster(block, token)),
            menu=self._read_menu(),
        )

    def read_menu(self) -> menustate.MenuState:
        """One fresh menu reading from the process seen by the last poll;
        UNKNOWN without one. Reads nothing else: no process search, no
        block read, the cached process and block left as they are (the menu
        reader keeps its own selectors). Never raises."""
        return self._read_menu()

    def read_loaded_block(self) -> bytes | None:
        """The loaded block at the cached base, or None. Does not search
        and does not change the cache."""
        if self._proc is None or self._base is None:
            return None
        block = self._proc.read_block(self._base)
        if block is None or not blockmap.is_consistent(block):
            return None
        return block

    def read_region(self) -> tuple[int, bytes] | None:
        """(base, bytes) of the outside region (sec R 3) in the process the
        last poll opened, from a fresh search at every call: its base moves at
        every load, so it is never cached. None without a process, with zero or
        several regions, or when the read fails, is short or no longer has the
        magic. Never raises; the block cache is left as it is."""
        if self._proc is None:
            return None
        try:
            base = self._proc.find_region()
            if base is None:
                return None
            data = self._proc.read_region(base)
            if data is None or len(data) != L.REGION_SIZE:
                return None
            if struct.unpack_from("<I", data, L.REGION_MAGIC_OFF)[0] != L.REGION_MAGIC:
                return None
            return base, bytes(data)
        except Exception:
            return None

    def loaded_base(self) -> int | None:
        """Base of the loaded block as the last poll found it, or None. Reads
        nothing."""
        return self._base

    def pid(self) -> int | None:
        """Pid of the game process the last poll opened, or None. Reads
        nothing."""
        return self._pid

    def game_running(self) -> bool:
        """True if the game runs. Also True when the process list cannot be
        read: unknown counts as running (fail closed, no restore)."""
        try:
            running = self._find_pid() is not None
            self._list_unreadable = False
            return running
        except OSError:
            self._list_unreadable = True
            return True

    def close(self) -> None:
        self._drop()


def _signature(paths: tuple[str, str]) -> tuple:
    sig = []
    for path in paths:
        try:
            st = os.stat(path)
            sig.append((st.st_size, st.st_mtime_ns))
        except OSError:
            sig.append(None)
    return tuple(sig)


class SaveWatcher:
    def __init__(self, store: backups.BackupStore, paths: tuple[str, str]):
        self._store = store
        self._paths = paths
        self._started = False
        self._previous: tuple | None = None
        self._handled: tuple | None = None  # signature of the last version attempt
        self.last_error: str | None = None  # last failed automatic copy, None if fine

    def mark_current_as_handled(self) -> None:
        """Record the files as they are now as already handled (call after a
        successful restore, so the restored files do not get an automatic copy)."""
        sig = _signature(self._paths)
        self._started = True
        self._previous = sig
        self._handled = sig

    def is_current_protected(self) -> bool:
        """True if the files as they are now already have a copy and the last copy did not fail."""
        return _signature(self._paths) == self._handled and self.last_error is None

    def check(self) -> backups.Version | None:
        sig = _signature(self._paths)
        if not self._started:
            self._started = True
            self._previous = sig
            return None
        stable = sig == self._previous
        self._previous = sig
        if not stable or sig == self._handled:
            return None
        try:
            version = self._store.create("automatico")
        except OSError as e:
            self.last_error = "%s" % e
            return None  # retry on a later check
        self.last_error = None
        if version is not None and _signature(self._paths) != sig:
            # A save started while copying: the version may mix old and new.
            if not self._store.discard(version.number):
                try:   # best effort: keep it, but flagged so it is never restored
                    self._store.mark_incomplete(version.number)
                except Exception:
                    pass
                self.last_error = ("La copia n. %d potrebbe essere incompleta e non è "
                                   "stato possibile rimuoverla." % version.number)
            self._previous = _signature(self._paths)
            return None  # signature stays unhandled: a stable check copies again
        self._handled = sig  # also when create returned None (same content)
        return version
