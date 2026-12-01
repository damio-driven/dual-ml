"""The window's sync controller (no tkinter): what a born pair says now.

Read side only: `view` reads the loaded block and the photographs of the other
world and tells the advisor whose turn it is, why, and whether the loaded world
needs a sync step. Nothing here writes into the game.
"""
import hashlib
import json

from dualml import advisor, blockmap, config, monitor, pair, synctext
from dualml.sync import gate, giro, layout as L, steps

READ_FAILED = "blocco del mondo caricato non leggibile"
# the match detail records, as far as `matches` scans them: a match played changes them
_MATCHES = (L.DETAIL_OFF, L.DETAIL_OFF + L.DETAIL_SCAN_COUNT * L.DETAIL_STRIDE)


class _ReadFailed(Exception):
    """The loaded block or a photograph could not be read now: a stop that is
    not cached."""


def matches_fingerprint(block: bytes) -> str:
    """sha256 of the match detail records of `block`: changes when a match is
    played, even when the date and the save files do not."""
    lo, hi = _MATCHES
    return hashlib.sha256(memoryview(block)[lo:hi]).hexdigest()


def encode_detail(data: tuple = (), version: int | None = None) -> str:
    """`pair.blocked_detail` for `synctext.blocked`'s `data` and `version`:
    JSON {"data": [...], "version": n or null}."""
    return json.dumps({"data": list(data), "version": version})


def decode_detail(detail: str) -> tuple[tuple, int | None]:
    """(data, version) of a `pair.blocked_detail`. A detail that is not
    `encode_detail`'s shape is the data itself (empty: no data)."""
    try:
        d = json.loads(detail)
        data, version = d["data"], d.get("version")
        if not isinstance(data, list):
            raise TypeError("data must be a list")
        if version is not None and (not isinstance(version, int) or isinstance(version, bool)):
            raise TypeError("version must be an int")
        return tuple(data), version
    except (ValueError, TypeError, KeyError, AttributeError):
        return ((detail,) if detail else ()), None


class SyncController:
    """The pair as the window sees it. `game` is `syncwrite`'s game interface
    (`syncwrite.MonitorGame` in production), kept for the write side."""

    def __init__(self, cfg: config.Config, *, pair_path: str, written: pair.WrittenStore,
                 snaps, predumps, backups, mon, game):
        self.cfg = cfg
        self.pair_path = pair_path
        self.written, self.snaps, self.predumps, self.backups = written, snaps, predumps, backups
        self.mon, self.game = mon, game
        self.pair: pair.Pair = pair.load(pair_path)
        self._key = None
        self._view: advisor.SyncView | None = None

    # -- changes of the pair ---------------------------------------------------
    def _set_pair(self, p: pair.Pair) -> None:
        """Every change is saved at once (the file may raise OSError)."""
        self.pair = p
        self._key = None
        pair.save(p, self.pair_path)

    def set_config(self, cfg: config.Config) -> None:
        self.cfg = cfg
        self._key = None

    def forget(self) -> None:
        """The registration changed: nothing about the old pair holds."""
        self._set_pair(pair.forget(self.pair))

    def restored(self) -> None:
        """A restore of the save files succeeded."""
        self._set_pair(pair.after_restore(self.pair))

    # -- read side -------------------------------------------------------------
    def _world(self, role: str) -> config.World:
        return self.cfg.master if role == "master" else self.cfg.slave

    def _names(self, block: bytes | None = None) -> synctext.Names:
        a, b = self.cfg.master, self.cfg.slave
        clubs = {t: c.name for t, c in blockmap.clubs(block).items()} if block is not None else {}
        return synctext.Names(a.club_name or "slot %d" % a.slot, b.club_name or "slot %d" % b.slot,
                              clubs)

    def _unreadable(self, detail: str) -> advisor.SyncView:
        return advisor.SyncView(blocked=synctext.blocked("unreadable", self._names(), (detail,)))

    def _read_live(self) -> bytes:
        try:
            live = self.mon.read_loaded_block()
        except Exception as e:
            raise _ReadFailed(str(e) or type(e).__name__) from e
        if live is None:
            raise _ReadFailed(READ_FAILED)
        return live

    def view(self, status, current: dict[str, str | None]) -> advisor.SyncView | None:
        """What the pair says now; None when the pair is not born.

        A stop of the pair and a pending write of the loaded world are answered
        without reading anything. Otherwise the loaded block is read once and the
        result is cached on (loaded role, date, the two slot hashes, the pair,
        `matches_fingerprint` of the loaded block): with an unchanged key no
        photograph is unpacked and neither giro nor a step runs. A block or a
        photograph that cannot be read now gives a stop that is not cached."""
        p = self.pair
        if not p.born:
            return None
        if p.blocked:                     # any value is a stop
            data, version = decode_detail(p.blocked_detail)
            return advisor.SyncView(blocked=synctext.blocked(p.blocked, self._names(), data,
                                                             version))
        loaded = (status.role if status is not None and status.state == monitor.LOADED
                  and status.role in config.ROLES else None)
        if p.pending is not None and p.pending.role == loaded:
            return advisor.SyncView(world=loaded, text=synctext.SYNC_NEEDED, step_needed=True)
        try:
            live = self._read_live() if loaded is not None else None
            key = (getattr(status, "role", None), getattr(status, "date", None),
                   current.get("master"), current.get("slave"), p,
                   matches_fingerprint(live) if live is not None else None)
        except _ReadFailed as e:
            return self._unreadable(str(e))
        except Exception as e:
            return self._unreadable(str(e) or type(e).__name__)
        if key == self._key:
            return self._view
        try:
            out = self._compute(loaded, live, current)
        except _ReadFailed as e:
            return self._unreadable(str(e))
        except Exception as e:
            out = self._unreadable(str(e) or type(e).__name__)
        self._key, self._view = key, out
        return out

    def _photograph(self, role: str, sha: str | None) -> bytes | None:
        """The photograph of `role`'s world, only when it belongs to the save
        file in its slot now (Review Focus 3). A store error is not cached."""
        try:
            info = self.snaps.info(role)
            if info is None or sha is None or info.save_sha256 != sha:
                return None
            found = self.snaps.load(role)
        except OSError as e:
            raise _ReadFailed(str(e) or type(e).__name__) from e
        if found is None or found[1].save_sha256 != sha:
            return None
        return found[0]

    def _compute(self, loaded: str | None, live: bytes | None,
                 current: dict[str, str | None]) -> advisor.SyncView:
        p = self.pair
        blocks: dict[str, bytes] = {}
        for role in config.ROLES:         # every world not loaded: its photograph, current
            if role == loaded:
                continue
            photo = self._photograph(role, current.get(role))
            if photo is None:
                w = self._world(role)
                club = w.club_name or w.club_token
                return advisor.SyncView(blocked=synctext.blocked("no_snapshot", self._names(),
                                                                 (club, w.slot)))
            blocks[role] = photo
        if loaded is not None:
            blocks[loaded] = live
        master, slave = blocks["master"], blocks["slave"]
        if p.a is None or p.b is None:
            raise ValueError("born pair without its clubs")
        names = self._names(master)
        move = giro.next_move(master, slave, p.a, p.b, p.b_digest)
        if move.blocked:
            return advisor.SyncView(world=move.world,
                                    blocked=synctext.blocked(move.blocked, names, move.data))
        # the step of the loaded world: the master's always (it runs on arrival and
        # before leaving), the slave's only while the slave is the world to be in
        step = None
        if loaded == "master":
            step = steps.master_step(master, slave, p.a, p.b)
        elif loaded == "slave" and move.world == "slave":
            step = steps.slave_step(master, slave, p.a, p.b, p.b_digest)
        if step is not None and step.verdict.kind == gate.STOP:
            first = next((f for f in step.verdict.findings if f.kind == gate.STOP), None)
            text = synctext.finding(first, names) if first is not None else ""
            return advisor.SyncView(world=move.world,
                                    blocked=text or synctext.blocked("step_stop", names))
        return advisor.SyncView(world=move.world, text=synctext.reason(move, names),
                                step_needed=step is not None and step.block is not None)
