"""Watches the two save slot files: notices a change, waits until the file is
stable, hashes it and says which loaded world (and date) the save belongs to."""
import dataclasses
import datetime
import hashlib
import os

from . import config, monitor, worldstate

PENDING_LIMIT = 30   # checks a change may stay unresolved (missing/unhashable) before it counts as unreadable


@dataclasses.dataclass(frozen=True)
class SlotEvent:
    role: str                         # ruolo proprietario dello slot il cui file è cambiato
    name: str                         # nome del file, es. "ML00000001"
    sha256: str
    loaded_role: str | None           # mondo caricato durante il salvataggio; None se non attribuibile
    date: datetime.date | None        # data di quel mondo; None se non attribuibile


def _sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(1 << 20)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def _signature(path: str) -> tuple | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns)


def _world(status: monitor.Status | None) -> tuple | None:
    if (status is not None and status.state == monitor.LOADED
            and status.role in config.ROLES and status.date is not None):
        return (status.role, status.date)
    return None


class SlotTracker:
    def __init__(self, paths: dict[str, str], hasher=None):
        self._paths = dict(paths)
        self._hasher = hasher or _sha256_of
        self._started = False
        self._sig: dict[str, tuple | None] = {}
        self._pending: dict[str, bool] = {r: False for r in paths}   # cambio in attesa di stabilizzarsi
        self._world: dict[str, tuple | None] = {r: None for r in paths}  # mondo al primo cambio
        self._stuck: dict[str, int] = {r: 0 for r in paths}   # controlli consecutivi con il cambio irrisolto
        self.current: dict[str, str | None] = {r: None for r in paths}

    def _hash(self, role: str) -> str | None:
        try:
            return self._hasher(self._paths[role])
        except OSError:
            return None

    def changing(self) -> tuple[str, ...]:
        """Roles whose file is changing right now (a change waiting to settle)."""
        return tuple(r for r in self._paths
                     if self._pending[r] and self._stuck[r] <= PENDING_LIMIT)

    def unreadable(self) -> tuple[str, ...]:
        """Roles whose pending change stays missing or unhashable for too long."""
        return tuple(r for r in self._paths
                     if self._pending[r] and self._stuck[r] > PENDING_LIMIT)

    def missing(self) -> tuple[str, ...]:
        """Roles whose file does not exist."""
        return tuple(r for r in self._paths if self._started and self._sig.get(r) is None)

    def check(self, status: monitor.Status | None) -> list[SlotEvent]:
        events: list[SlotEvent] = []
        if not self._started:
            self._started = True
            for role, path in self._paths.items():
                self._sig[role] = _signature(path)
                if self._sig[role] is not None:
                    self.current[role] = self._hash(role)
            return events
        now = _world(status)
        for role, path in self._paths.items():
            sig = _signature(path)
            previous = self._sig.get(role)
            self._sig[role] = sig
            if sig is None:
                self.current[role] = None
                # a pending change stays pending: the game may save by delete+create
                if self._pending[role]:
                    self._stuck[role] += 1
                continue
            if sig != previous:
                self.current[role] = None
                self._stuck[role] = 0
                if not self._pending[role]:
                    self._pending[role] = True
                    self._world[role] = now
                continue
            if not self._pending[role] and self.current[role] is not None:
                continue
            sha = self._hash(role)
            if sha is None:
                if self._pending[role]:
                    self._stuck[role] += 1
                continue  # retry on a later check
            if _signature(path) != sig:
                continue  # the file changed while it was hashed: discard the hash
            self.current[role] = sha
            if self._pending[role]:
                self._pending[role] = False
                self._stuck[role] = 0
                same = now is not None and now == self._world[role]
                events.append(SlotEvent(role, os.path.basename(path), sha,
                                        now[0] if same else None,
                                        now[1] if same else None))
        return events


def apply(state: worldstate.State, event: SlotEvent) -> worldstate.State:
    if event.loaded_role is None:
        return state
    state = worldstate.remember(state, event.sha256, event.loaded_role, event.date)
    if event.loaded_role == event.role:
        state = worldstate.set_last_good(state, event.role, event.sha256)
    return state
