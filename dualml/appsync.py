"""The window's sync controller (no tkinter): what a born pair says now, and
the stages of one click of «Esegui passaggio».

Read side: `view` reads the loaded block and the photographs of the other world
and tells the advisor whose turn it is, why, and whether the loaded world needs
a sync step. Write side: `preflight` plans the stages of a click, `do_write`
runs the step of the loaded world through `syncwrite.write_block` (the one gate
to the game's memory) and records the pending write, `do_verify` checks it
after the save and reload. The window drives the stages (`app.App`).
"""
import dataclasses
import hashlib
import json
from dataclasses import dataclass

from dualml import advisor, blockmap, config, monitor, pair, syncchain, synctext, syncwrite
from dualml.sync import gate, giro, layout as L, steps, verify

READ_FAILED = "blocco del mondo caricato non leggibile"
OK, NOTHING, FAILED = "ok", "nothing", "failed"
# the match detail records, as far as `matches` scans them: a match played changes them
_MATCHES = (L.DETAIL_OFF, L.DETAIL_OFF + L.DETAIL_SCAN_COUNT * L.DETAIL_STRIDE)


def _step_stop(step: steps.Step | None, names: synctext.Names) -> str:
    """The text of a step's stop (its first stop finding), "" when it does not stop."""
    if step is None or step.verdict.kind != gate.STOP:
        return ""
    first = next((f for f in step.verdict.findings if f.kind == gate.STOP), None)
    text = synctext.finding(first, names) if first is not None else ""
    return text or synctext.blocked("step_stop", names)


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


def _other(role: str) -> str:
    return "slave" if role == "master" else "master"


def _loaded_role(status) -> str | None:
    """The role of the world `status` shows loaded, None unless it is one of the pair."""
    if status is not None and status.state == monitor.LOADED and status.role in config.ROLES:
        return status.role
    return None


@dataclass(frozen=True)
class Preflight:
    """What one click of a born pair does: the `stages` (syncchain), or the
    `stop` text that forbids them (no stages then). `question`: the asks of the
    steps of both worlds in one sentence, to put to the user before anything
    starts; `accepted`: their codes, for `do_write`."""
    stages: tuple[syncchain.Stage, ...]
    stop: str = ""
    question: str = ""
    accepted: frozenset[str] = frozenset()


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
        if p.pending is not None:
            if p.pending.role == loaded:
                return advisor.SyncView(world=loaded, text=synctext.SYNC_NEEDED, step_needed=True)
            # Review Focus 2: the other world may already hold the unchecked block as its
            # photograph (a save made since): no turn is built on it before the check.
            # With no world loaded (the main menu, also inside the chain's own reload,
            # or the game closed) that is no stop: load the pending's world
            if loaded is None:
                return advisor.SyncView(world=p.pending.role,
                                        text=synctext.PENDING_LOAD % p.pending.role)
            return advisor.SyncView(blocked=self._pending_elsewhere(p.pending))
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
        stop = _step_stop(step, names)
        if stop:
            return advisor.SyncView(world=move.world, blocked=stop)
        return advisor.SyncView(world=move.world, text=synctext.reason(move, names),
                                step_needed=step is not None and step.block is not None)

    # -- write side --------------------------------------------------------------
    def _error(self, detail) -> str:
        """The "nessuna scrittura" sentence with a technical detail."""
        return synctext.finding(gate.Finding("sync_error", gate.STOP, (detail,)), self._names())

    def _no_snapshot(self, role: str) -> str:
        w = self._world(role)
        return synctext.blocked("no_snapshot", self._names(), (w.club_name or w.club_token, w.slot))

    def _pending_elsewhere(self, pend: pair.Pending) -> str:
        return synctext.PENDING_ELSEWHERE % (pend.role, self._world(pend.role).slot)

    def _blocked_text(self) -> str:
        data, version = decode_detail(self.pair.blocked_detail)
        return synctext.blocked(self.pair.blocked, self._names(), data, version)

    def _polled(self, role: str) -> bool:
        """Poll the monitor (`MonitorGame` sees the block of the last poll):
        True when it finds `role`'s world loaded."""
        st = self.mon.poll()
        return _loaded_role(st) == role

    def preflight(self, status, current: dict[str, str | None]) -> Preflight:
        """The stages of a click, on fresh reads (the live block, the photograph
        of the other world; nothing cached). The step here is the step of the
        loaded world when the move stays there, the master's step when the move
        leaves the master, none when it leaves the slave; the step there is
        predicted on the block the step here writes (or the live block) and the
        photograph. Any stop gives its text and no stages. A pending write of
        the loaded world is sent to its check first: save and reload when the
        live block is still the written one, then `do_verify`; a pending write
        of the other world stops the click."""
        p = self.pair
        if not p.born or p.a is None or p.b is None:
            return Preflight((), stop=self._error("pair not born"))
        if p.blocked:
            return Preflight((), stop=self._blocked_text())
        loaded = _loaded_role(status)
        if loaded is None:
            return Preflight((), stop=synctext.write_refusal("no_world"))
        try:
            live = self._read_live()
            if p.pending is not None:
                return self._pending_plan(p.pending, loaded, live)
            other = _other(loaded)
            photo = self._photograph(other, current.get(other))
            if photo is None:
                return Preflight((), stop=self._no_snapshot(other))
            master, slave = (live, photo) if loaded == "master" else (photo, live)
            names = self._names(master)
            move = giro.next_move(master, slave, p.a, p.b, p.b_digest)
            if move.blocked:
                return Preflight((), stop=synctext.blocked(move.blocked, names, move.data))
            target = move.world
            here = None
            if loaded == "master":
                here = steps.master_step(master, slave, p.a, p.b)
            elif target == "slave":
                here = steps.slave_step(master, slave, p.a, p.b, p.b_digest)
            stop = _step_stop(here, names)
            if stop:
                return Preflight((), stop=stop)
            there = None
            if target != loaded:
                after = here.block if here is not None and here.block is not None else live
                if target == "slave":       # the master's block as the step here leaves it
                    digest = (here.b_digest if here is not None and here.b_digest is not None
                              else p.b_digest)
                    there = steps.slave_step(after, slave, p.a, p.b, digest)
                else:                       # leaving the slave: it is saved as it is
                    there = steps.master_step(master, after, p.a, p.b)
                stop = _step_stop(there, names)
                if stop:
                    return Preflight((), stop=stop)
            # a step with a block to write, or one that only gives a new digest
            step_here = here is not None and (
                here.block is not None or (here.b_digest is not None and here.b_digest != p.b_digest))
            asks = [f for s in (here, there) if s is not None
                    for f in s.verdict.findings if f.kind == gate.ASK]
            return Preflight(syncchain.plan(loaded, target, step_here),
                             question=synctext.question(asks, names) if asks else "",
                             accepted=frozenset(f.code for f in asks))
        except _ReadFailed as e:
            return Preflight((), stop=synctext.blocked("unreadable", self._names(), (str(e),)))
        except Exception as e:
            return Preflight((), stop=synctext.blocked("unreadable", self._names(),
                                                       (str(e) or type(e).__name__,)))

    def _pending_plan(self, pend: pair.Pending, loaded: str, live: bytes) -> Preflight:
        if pend.role != loaded:
            return Preflight((), stop=self._pending_elsewhere(pend))
        written = self.written.load(pend.written_sha256)
        if written is not None and live == written:          # not saved and reloaded yet
            return Preflight((syncchain.Stage(syncchain.RELOAD, loaded),
                              syncchain.Stage(syncchain.VERIFY, loaded)))
        return Preflight((syncchain.Stage(syncchain.VERIFY, loaded),))

    def do_write(self, status, accepted: frozenset[str],
                 current: dict[str, str | None]) -> tuple[str, list[str]]:
        """The step of the loaded world, recomputed on fresh reads, written
        through `syncwrite.write_block`. Its verdict must be go, or ask with
        every ask code in `accepted`. "ok": the written block and the
        `Pending` are on disk before this returns; the lines are the safety
        copies and the notes. "nothing": no block to write (the step's digest is
        stored). "failed": nothing written, or (`write_failed`) a write that may
        have changed the game: then the pair is blocked and the line tells the
        user to leave without saving. `current`: the slot hashes of the
        window's tracker (the photograph of the other world must be the one of
        its save file now)."""
        p = self.pair
        role = _loaded_role(status)
        if role is None:
            return FAILED, [synctext.write_refusal("no_world")]
        if not p.born or p.a is None or p.b is None:
            return FAILED, [self._error("pair not born")]
        if p.blocked:
            return FAILED, [self._blocked_text()]
        if p.pending is not None:           # never a second write over an unverified one
            return FAILED, [synctext.PENDING_NOT_CHECKED % p.pending.role]
        slot = self._world(role).slot
        try:
            if not self._polled(role):
                return FAILED, [synctext.write_refusal("no_world")]
            found = self.game.loaded()
            if found is None:
                return FAILED, [synctext.write_refusal("no_world")]
            live = bytes(found[1])
            if config.role_of(self.cfg, blockmap.user_club_token(live)) != role:
                return FAILED, [synctext.write_refusal("no_world")]
            other = _other(role)
            photo = self._photograph(other, current.get(other))
            if photo is None:
                return FAILED, [self._no_snapshot(other)]
            master, slave = (live, photo) if role == "master" else (photo, live)
            names = self._names(master)
            if role == "master":
                step = steps.master_step(master, slave, p.a, p.b)
            else:
                step = steps.slave_step(master, slave, p.a, p.b, p.b_digest)
        except Exception as e:
            return FAILED, [self._error(str(e) or type(e).__name__)]
        stop = _step_stop(step, names)        # a stop's recipe is not reliable: the verdict decides
        if stop:
            return FAILED, [stop]
        new = [f for f in step.verdict.findings if f.kind == gate.ASK and f.code not in accepted]
        if new:
            return FAILED, [t for t in (synctext.finding(f, names) for f in new) if t] \
                or [synctext.question(new, names)]
        if step.block is None:
            return self._nothing(step)
        try:
            # right before the gate: the block of the last poll is the one written to
            if not self._polled(role):
                return FAILED, [synctext.write_refusal("no_world")]
            got = syncwrite.write_block(self.game, live, step.block, role=role,
                                        club_name=names.a if role == "master" else names.b,
                                        predumps=self.predumps, backups=self.backups)
        except Exception as e:              # loaded() / menu(): nothing was written
            return FAILED, [self._error(str(e) or type(e).__name__)]
        if got.code == "ok":
            return self._written(role, slot, step, got, names)
        if got.code == "nothing":
            return self._nothing(step)
        lines = [synctext.write_refusal(got.code, got.detail, slot)]
        if got.wrote:                       # write_failed: the game's memory may have changed
            lines += self._block_write_failed(slot)
        return FAILED, lines

    def _written(self, role: str, slot: int, step: steps.Step, got: syncwrite.Outcome,
                 names: synctext.Names) -> tuple[str, list[str]]:
        """A write that read back right: the block and the Pending on disk."""
        try:
            sha = self.written.save(step.block)
            self._set_pair(dataclasses.replace(self.pair, pending=pair.Pending(
                role, step.recipe, sha, got.dump, got.version, step.b_digest)))
        except Exception as e:
            # written, but nothing would find it after a restart: never saved
            return FAILED, ([synctext.write_refusal("write_failed", str(e), slot)]
                            + self._block_write_failed(slot))
        notes = (synctext.finding(f, names) for f in step.verdict.findings if f.kind == gate.NOTE)
        return OK, [synctext.safety_done(got.dump, got.version)] + [t for t in notes if t]

    def _block_write_failed(self, slot: int) -> list[str]:
        """Block the pair `write_failed`; [] or the line telling the pair file
        could not be written (the write_failed line still tells the user to
        leave without saving)."""
        try:
            self._set_pair(dataclasses.replace(self.pair, blocked="write_failed",
                                               blocked_detail=encode_detail((slot,))))
        except Exception as e:
            return [synctext.PAIR_SAVE_FAILED % (str(e) or type(e).__name__)]
        return []

    def _nothing(self, step: steps.Step) -> tuple[str, list[str]]:
        """No block to write; a master step at the same date still gives club B's digest."""
        if step.b_digest is not None and step.b_digest != self.pair.b_digest:
            try:
                self._set_pair(dataclasses.replace(self.pair, b_digest=step.b_digest))
            except Exception as e:
                return FAILED, [self._error(str(e) or type(e).__name__)]
        return NOTHING, []

    def do_verify(self, status, current: dict[str, str | None]) -> tuple[str, list[str]]:
        """The check of the pending write after the save and reload
        (`steps.pending_state` on the written block, its predump and the live
        block). "verified": the live block becomes the world's photograph (with
        the hash of its slot file in `current`), the step's digest is stored,
        the pending and the written block are cleared. "lost": the pending is
        cleared (the next click writes again). "differs": the pair is blocked
        with the count and the copy to restore. Any doubt: "failed" with the
        pending kept."""
        p = self.pair
        pend = p.pending
        role = _loaded_role(status)
        if pend is None:
            return FAILED, [self._error("no write to check")]
        if role is None or role != pend.role:
            return FAILED, [synctext.write_refusal("no_world")]
        try:
            if not self._polled(role):
                return FAILED, [synctext.write_refusal("no_world")]
            live = self._read_live()
            written = self.written.load(pend.written_sha256)
            if written is None:
                # nothing to check against, ever again: only a restore helps
                return FAILED, [self._block_reload_differs(0, pend)]
            found = self.predumps.load(pend.dump)
            # without the dump before the write "lost" cannot be told: with the
            # written block in its place a reload that is not the written one differs
            before = found[0] if found is not None else written
            state = steps.pending_state(written, before, live)
        except Exception as e:              # SyncError of a block that is not whole: fail closed
            return FAILED, [self._error(str(e) or type(e).__name__)]
        names = self._names(live)
        try:
            if state == "not_reloaded":
                return FAILED, [synctext.NOT_RELOADED]
            if state == "lost":
                self._set_pair(dataclasses.replace(p, pending=None))
                self.written.clear()
                return FAILED, [synctext.WRITE_LOST]
            if state == "verified":
                sha = current.get(role)
                if sha is None:
                    return FAILED, [self._error("save file of slot %d not read"
                                                % self._world(role).slot)]
                date = blockmap.current_date(live)
                self.snaps.save(role, live, date, sha)
                digest = pend.b_digest if pend.b_digest is not None else p.b_digest
                self._set_pair(dataclasses.replace(p, pending=None, b_digest=digest))
                self.written.clear()
                if pend.recipe == steps.LOOP_SLAVE:
                    return OK, [synctext.transplant_done(names, date)]
                return OK, [synctext.VERIFIED]
            return FAILED, [self._block_reload_differs(
                len(verify.unexpected_after_reload(written, live)), pend)]
        except Exception as e:
            return FAILED, [self._error(str(e) or type(e).__name__)]

    def _block_reload_differs(self, n: int, pend: pair.Pending) -> str:
        """Block the pair `reload_differs` (`n` unexpected differences, the
        copy of `pend` to restore); its sentence. May raise OSError."""
        self._set_pair(dataclasses.replace(self.pair, blocked="reload_differs",
                                           blocked_detail=encode_detail((n,), pend.version)))
        return synctext.blocked("reload_differs", self._names(), (n,), pend.version)
