"""The window's sync controller (no tkinter): what a born pair says now, and
the stages of one click of «Esegui passaggio» or «Fai nascere la coppia».

Read side: `view` reads the loaded block and the photographs of the other world
and tells the advisor whose turn it is, why, and whether the loaded world needs
a sync step. Write side: `preflight` plans the stages of a click, `do_write`
runs the step of the loaded world through `syncwrite.write_block` (the one gate
to the game's memory) and records the pending write, `do_tables` copies the
master's tables into the slave after its transplant (`syncwrite.write_region`,
only while `proven.TABLE_COPY` is on), `do_verify` checks both after the save
and reload. Birth: `birth_preflight` plans the stages of the
birth, `begin_settle` / `do_settle` check that a world no longer changes at a
reload, `do_write` / `do_verify` of a pair not born run the two birth recipes,
`do_born` checks the born pair. The window drives the stages (`app.App`).
"""
import dataclasses
import hashlib
import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass

from dualml import (advisor, blockmap, config, fileio, monitor, pair, syncchain, synctext,
                    syncwrite, worldstate)
from dualml.sync import (SyncError, birthcheck, gate, giro, layout as L, overlay, proven, standings,
                         steps, transplant, verify)

READ_FAILED = "blocco del mondo caricato non leggibile"
OK, NOTHING, AGAIN, FAILED = "ok", "nothing", "again", "failed"
# the recipes of the birth, as `pair.Pending.recipe`
BIRTH_SLAVE, BIRTH_MASTER = "birth_slave", "birth_master"
# the match detail records, as far as `matches` scans them: a match played changes them
_MATCHES = (L.DETAIL_OFF, L.DETAIL_OFF + L.DETAIL_SCAN_COUNT * L.DETAIL_STRIDE)


def _step_stop(step: steps.Step | None, names: synctext.Names) -> str:
    """The text of a step's stop (its first stop finding), "" when it does not stop."""
    if step is None or step.verdict.kind != gate.STOP:
        return ""
    first = next((f for f in step.verdict.findings if f.kind == gate.STOP), None)
    text = synctext.finding(first, names) if first is not None else ""
    return text or synctext.blocked("step_stop", names)


def _stale_digest_only(step: steps.Step | None) -> bool:
    """A slave step whose only stop is `b_not_returned` (ruling F1). At an equal
    date the stored digest is stale by construction after every transplant
    the slave lived on from: in the view, and in a click that stays in the
    slave, it means "no transplant now", not a stop. A write still refuses
    it (`do_write`), and so does the step predicted in the slave when a click
    leaves the master."""
    if step is None or step.verdict.kind != gate.STOP:
        return False
    stops = [f.code for f in step.verdict.findings if f.kind == gate.STOP]
    return bool(stops) and all(code == "b_not_returned" for code in stops)


def pending_digest(step: steps.Step, b: int | None) -> str | None:
    """Club B's digest the check of `step`'s write will store, decided at
    write time (`pair.Pending.b_digest`; None keeps the pair's). A loop that
    gave the slave club B from the master (`keep_b` False): club B of the
    block written, which is club B of the live slave after a verified reload
    (the digest skips the reload's player byte) and the club B the master
    holds (ruling F1). A loop that kept the slave's club B: None. Any other
    step: its own digest (the master's step at an equal date)."""
    if step.recipe == steps.LOOP_SLAVE:
        if step.keep_b or step.block is None or b is None:
            return None
        return overlay.club_digest(step.block, b)
    return step.b_digest


def backup_numbers(store) -> list[int] | None:
    """The numbers of the backup versions `store` lists (`backups.BackupStore.list`,
    newest first); None when they cannot be read."""
    try:
        return [v.number for v in store.list()]
    except Exception:
        return None


def newest_backup(store) -> int | None:
    """The newest backup version `store` lists, None when none or not readable.
    Taken right before a write (`syncwrite.write_block`'s `before_write`), it is
    the copy the files held before it, also when the write made no new copy
    (the files were already saved): ruling R10's version of a base."""
    numbers = backup_numbers(store)
    return max(numbers) if numbers else None


def with_new_base(p: pair.Pair, store, block: bytes, version: int | None, backups) -> pair.Pair:
    """`p` with `block` as its base (ruling R10), saved in the base store `store`
    (which may raise; None: no base is kept, the pair then has none), recorded with
    backup `version`; the entries no listed backup needs are dropped."""
    if store is None:
        return dataclasses.replace(p, base_sha256=None, bases=())
    return pair.with_base(p, store.save(block), version, backup_numbers(backups))


def prune_bases(p: pair.Pair, store) -> None:
    """Best effort, once `p` is on disk: the base files `p` no longer names go."""
    if store is None:
        return
    keep = {sha for _v, sha in p.bases if sha is not None}
    if p.base_sha256 is not None:
        keep.add(p.base_sha256)
    try:
        store.prune(keep)
    except Exception:
        pass


def save_photographs(snaps, role: str, block: bytes, date, sha: str,
                     region: tuple[int, bytes] | None) -> list[str]:
    """The photograph of `role`'s world: its block, then its outside region
    (`region`, as `monitor.Monitor.read_region` gives it) with the same date
    and save hash. Without a region the block photograph is saved alone and
    the one line [REGION_MISSING] is returned; else []. Raises what the store
    raises (nothing of the region is saved when the block's fails)."""
    snaps.save(role, block, date, sha)
    if region is None:
        return [synctext.REGION_MISSING]
    snaps.save_region(role, region[1], date, sha)
    return []


def pending_pair(p: pair.Pair, role: str, step: steps.Step, sha: str, dump: int,
                 version: int | None, slot_sha256: str | None = None) -> pair.Pair:
    """`p` with the `Pending` of `step`'s write into `role`'s world (the
    written block's `sha`, the predump `dump`, the backup `version` made before
    it, the sha256 of `role`'s slot file now: `slot_sha256`, None when not
    read). The slave's birth write, which starts a birth, also stores `version`
    as `born_version` (ruling F4: a restore of that copy or an older one
    forgets the pair)."""
    new = dataclasses.replace(p, pending=pair.Pending(role, step.recipe, sha, dump, version,
                                                      pending_digest(step, p.b),
                                                      slot_sha256=slot_sha256))
    if step.recipe == BIRTH_SLAVE:
        new = dataclasses.replace(new, born_version=version)
    return new


TIMINGS_KEPT = 200          # `SyncController.timings`: the last this many of each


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


def refusal_lines(found, names: synctext.Names) -> list[str]:
    """The sentences of a birth's refusals (`birthcheck.Refusal`), each line
    once (`members_differ` comes twice when both clubs play one league)."""
    return list(dict.fromkeys(synctext.refusal(r, names) for r in found))


def born_pair(p: pair.Pair, written: bytes, slave: bytes, a: int, b: int, version: int | None,
              names: synctext.Names) -> tuple[pair.Pair, list[str]]:
    """The pair after `birthcheck.born_check` of the master's written block and
    the slave's photograph, and the lines to tell. Nothing found: born, on the
    block's date, with club B's digest of the slave and no birth stage left
    (`BIRTH_DONE`). Differences: blocked `birth_differs` with their number and
    `version`, the copy to restore. A pair that cannot be read (SyncError): the
    same stop with no number, its technical detail first. Never born unless the
    check is empty."""
    try:
        found = birthcheck.born_check(written, slave, a, b)
    except SyncError as e:
        stop = dataclasses.replace(p, blocked="birth_differs",
                                   blocked_detail=encode_detail((), version))
        return stop, [synctext.finding(gate.Finding("sync_error", gate.STOP, (str(e),)), names),
                      synctext.blocked("birth_differs", names, (), version)]
    if found:
        stop = dataclasses.replace(p, blocked="birth_differs",
                                   blocked_detail=encode_detail((len(found),), version))
        return stop, [synctext.blocked("birth_differs", names, (len(found),), version)]
    born = dataclasses.replace(p, a=a, b=b, born=True, born_on=blockmap.current_date(written),
                               b_digest=overlay.club_digest(slave, b), birth_stage="",
                               pending=None, blocked="", blocked_detail="")
    return born, [synctext.birth_done(names)]


# the blocked codes of a pending write that differs after the reload (ruling R31)
RELOAD_DIFFERS, RELOAD_NOT_SAVED, RELOAD_REVERTED = "reload_differs", "reload_not_saved", "reload_reverted"


@dataclass(frozen=True)
class PendingCheck:
    """What a pending write is against the live block of its world.
    `state`: `steps.pending_state`'s ("not_reloaded", "verified", "lost",
    "differs"); "differs" also when the written block is gone (nothing to
    check against, ever again: only a restore helps). `written`: the written
    block, None when gone. `unexpected`: with "differs", the ranges the reload
    changed that sec 6 does not expect (none when the written block is gone).
    `code`: with "differs", the code the pair is blocked with (ruling R31):
    "reload_not_saved" (the slot file did not change since the write, and the
    block looks reloaded as written: not proven saved), "reload_reverted" (the slot
    file changed and the block is the one from before the write: reloaded without
    it, then saved), "reload_differs" for every other difference; "" otherwise.
    `notes`: with "verified" or "differs", the known changes of the game's load the
    check accepted (`verify.reload_notes`, ruling R65), for the caller to report;
    they never change the state or the code."""
    state: str
    written: bytes | None
    unexpected: tuple = ()
    code: str = ""
    notes: tuple = ()


def saved_since(pend: pair.Pending, slot_sha: str | None) -> bool | None:
    """Whether `pend`'s world was saved since its write was recorded (M1): its slot
    file's sha256 now, `slot_sha` (None: not read), differs from the one recorded
    with the write. None when either is not known (never a guess)."""
    if pend.slot_sha256 is None or slot_sha is None:
        return None
    return slot_sha != pend.slot_sha256


def check_pending(pend: pair.Pending, written_store, predumps, live: bytes,
                  saved: bool | None = None) -> PendingCheck:
    """The one check of a pending write after the save and reload, for the
    window (`SyncController.do_verify`) and the command line (`syncstep
    verifica`). `written_store`: pair.WrittenStore; `predumps`:
    predump.PreDumpStore; `saved`: `saved_since` (`steps.pending_state`'s). Without
    the predump of the block before the write "lost" cannot be told: the written
    block stands in its place, so a reload that is not the written one differs,
    also when the world was not saved. A "differs" gets its blocked code
    (`PendingCheck.code`): the block from before the write is told only from the
    predump itself. Raises SyncError for a block that is not whole, and what the
    stores raise."""
    written = written_store.load(pend.written_sha256)
    if written is None:
        return PendingCheck("differs", None, code=RELOAD_DIFFERS)
    found = predumps.load(pend.dump)
    before = found[0] if found is not None else written
    state = steps.pending_state(written, before, live, saved)
    if state == "lost" and found is None:            # M3: never "lost" without the predump
        state = "differs"
    if state == "verified":
        return PendingCheck(state, written, notes=verify.reload_notes(written, live))
    if state != "differs":
        return PendingCheck(state, written)
    unexpected = tuple(verify.unexpected_after_reload(written, live))
    code = RELOAD_DIFFERS
    if saved is False and not unexpected:            # (A) reloaded as written, not saved since
        code = RELOAD_NOT_SAVED
    elif (saved is True and found is not None        # (B) the block from before, saved since
          and not verify.unexpected_after_reload(before, live)):
        code = RELOAD_REVERTED
    return PendingCheck(state, written, unexpected, code, verify.reload_notes(written, live))


def reload_stop(check: PendingCheck) -> tuple[str, tuple]:
    """(blocked code, `synctext.blocked` data) of a check that differs, for the window
    and `syncstep verifica`: `reload_differs` carries the number of unexpected
    differences; `reload_not_saved` and `reload_reverted` carry none (their count
    would mislead: none, or the write's own ranges)."""
    code = check.code or RELOAD_DIFFERS
    return code, ((len(check.unexpected),) if code == RELOAD_DIFFERS else ())


NOT_FOUND = "not_found"
# the blocked code of each failed `tables_check` (ruling R25)
TABLES_BLOCKED = {"differs": "tables_differ", NOT_FOUND: "tables_unchecked"}


def cleared(store) -> list[str]:
    """`store.clear()` (a written block after its check, retried: F-5b); [] once it is
    gone, else the plain line of the file left behind (harmless, the next save
    replaces it). A store without a folder (None): []."""
    if store is None or store.clear() is not False:
        return []
    path = store._path() if callable(getattr(store, "_path", None)) else ""
    return [synctext.FILE_NOT_REMOVED.format(name=os.path.basename(path) or "?")]


def tables_check(pend: pair.Pending, store, region: tuple[int, bytes] | None) -> str:
    """The check of the tables written with `pend` (`pend.region_sha256` set) after
    the save and reload, for the window and the command line: "ok" when the live
    `region` (as `monitor.Monitor.read_region` gives it, found afresh) equals the
    written region on every block of `pend.region_blocks`; "not_found" when no region
    was found (zero or several: ruling R19, the copy cannot be shown to be in the
    save; ruling R25, told apart from a difference); "differs" when it does not
    equal, when the written region is gone from `store` (`pair.tables_store`), or when
    the pending names no block or a block that is not a table block. Both block the
    pair. The bytes outside those blocks are the game's and are not compared."""
    if region is None:
        return NOT_FOUND
    written = store.load(pend.region_sha256) if store is not None else None
    blocks = pend.region_blocks
    if (written is None or not blocks or len(region[1]) != len(written)
            or any(not 0 <= k < L.TABLE_BLOCKS_WRITABLE for k in blocks)):
        return "differs"
    live, n = region[1], L.TABLE_BLOCK_STRIDE
    for k in blocks:
        off = L.table_block_off(k)
        if live[off:off + n] != written[off:off + n]:
            return "differs"
    return "ok"


def table_notes(verdicts, names: synctext.Names) -> tuple[tuple[int, ...], int, list[str]]:
    """The blocks a copy writes (`standings.copy_tables`' verdicts: COPY), the
    number of the master's tables in use that have no place in the slave (COPY_DIR,
    SKIP; a SKIP of a block the master does not use is no table of the master), and
    the notes: `tables_copied` with the number copied, then `tables_not_copied`,
    each when its number is not zero."""
    copied = tuple(v.index for v in verdicts if v.verdict == standings.COPY)
    missing = sum(1 for v in verdicts if v.verdict in (standings.COPY_DIR, standings.SKIP)
                  and standings.in_use(v.master))
    notes = []
    if copied:
        notes.append(synctext.finding(gate.Finding("tables_copied", gate.NOTE, (len(copied),)), names))
    if missing:
        notes.append(synctext.finding(gate.Finding("tables_not_copied", gate.NOTE, (missing,)), names))
    return copied, missing, notes


# The copy of the master's tables, shared by the window's stage TABLES
# (`SyncController.do_tables`) and `syncstep tabelle` (one set of checks for both).
DUE, COPIED = "due", "copied"


def tables_due(pend: pair.Pending | None) -> str:
    """Whether the pending write waits for the master's tables: DUE when it is the
    slave's transplant ("loop_slave") with no tables yet, COPIED when its tables are
    already written, "" when there is no transplant to complete."""
    if pend is None or pend.role != "slave" or pend.recipe != steps.LOOP_SLAVE:
        return ""
    return DUE if pend.region_sha256 is None else COPIED


def master_region(snaps, sha: str | None) -> bytes | None:
    """The master's region photograph, only when it belongs to the master's save file
    `sha` (the save file of the master photograph the transplant used)."""
    info = snaps.region_info("master")
    if info is None or sha is None or info.save_sha256 != sha:
        return None
    found = snaps.load_region("master")
    if found is None or found[1].save_sha256 != sha:
        return None
    return found[0]


@dataclass(frozen=True)
class TableCopy:
    """What `prepare_tables` found. `code`: "" (ready), "changed" (the live block is
    not the transplant written), "no_photo" (no region photograph of the master's
    save file), "no_region" (the slave's region not found). Ready: `found` the live
    region (base, bytes) the copy was made from, `out` the region to write,
    `verdicts` the copy rule's, `still_there` the check `syncwrite.write_region`
    makes right before the write (ruling R23)."""
    code: str
    found: tuple[int, bytes] | None = None
    out: bytes | None = None
    verdicts: tuple = ()
    still_there: Callable[[], bool] | None = None


def prepare_tables(written: bytes | None, live: bytes, snaps, master_sha: str | None, game,
                   reread: Callable[[], bytes | None]) -> TableCopy:
    """The checks before a copy of the master's tables, once the slave is loaded with
    a transplant waiting for them (`tables_due`): `live`, the slave's block read now,
    is `written`, the transplant written (else "changed": saved and reloaded, or
    changed, since); the master's region photograph belongs to its save file
    `master_sha` (`master_region`, else "no_photo"); `game.region()` finds the
    slave's region (else "no_region"). Then the copy rule (`standings.copy_tables`).
    `still_there()`: `reread()`, the slave's block after a fresh poll (None when the
    slave is no longer loaded), is still `written`. Raises what the reads raise."""
    if written is None or live != written:
        return TableCopy("changed")
    master = master_region(snaps, master_sha)
    if master is None:
        return TableCopy("no_photo")
    found = game.region()
    if found is None:
        return TableCopy("no_region")
    out, verdicts = standings.copy_tables(master, found[1])

    def still_there() -> bool:
        return reread() == written
    return TableCopy("", found, out, tuple(verdicts), still_there)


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
    starts; `accepted`: their codes, for `do_write`; `notes`: lines the window
    logs at the click (the master's tables that will not be copied)."""
    stages: tuple[syncchain.Stage, ...]
    stop: str = ""
    question: str = ""
    accepted: frozenset[str] = frozenset()
    notes: tuple[str, ...] = ()


class SyncController:
    """The pair as the window sees it. `game` is `syncwrite`'s game interface
    (`syncwrite.MonitorGame` in production), kept for the write side. The base
    (the world the slave last received, `pair.Pair.base_sha256`) is kept next to
    the written block (`pair.base_store`)."""

    def __init__(self, cfg: config.Config, *, pair_path: str, written: pair.WrittenStore,
                 snaps, predumps, backups, mon, game):
        self.cfg = cfg
        self.pair_path = pair_path
        self.written, self.snaps, self.predumps, self.backups = written, snaps, predumps, backups
        self.mon, self.game = mon, game
        self.base = pair.base_store(written)
        # M6: a broken coppia.json is no silent "not born": `notice` is the line the
        # window logs once, and `broken` holds every switch until a restore or a
        # new registration (the pair it described is not known). R30: a file that
        # cannot be read now (`unreadable`) is not set aside: the hold lives in memory
        # for this run only (the same refusals; no restore either, which would write a
        # pair made from the failed read), and the next start reads the file again.
        # `hold`: the text of the hold, "" when there is none
        self.pair, state, detail, reset = pair.load_state(pair_path)
        self.broken = state in (pair.HELD, pair.UNREADABLE)
        self.unreadable = state == pair.UNREADABLE
        self.hold = (synctext.PAIR_UNREADABLE.format(detail=detail) if self.unreadable
                     else synctext.PAIR_BROKEN if self.broken else "")
        self.notice = self.hold
        # F-5 (ruling R72): the line of a pair decided in memory whose file could not be
        # written ("" when memory and disk agree): a stop for every action until
        # `retry_save` writes it
        self.unsaved = ""
        if reset:                  # an old pair file: its squad digest was dropped
            self.notice = synctext.DIGEST_RESET.format(b=self._names().b)
        self._key = None
        self._view: advisor.SyncView | None = None
        # cost of a check (Task 22, I-1): the window checks on its own (Tk) thread once a
        # second, so every second spent here is time the window does not respond.
        # Seconds of `read` (the live block), `key` (its fingerprint) and `compute`
        # (giro + steps), recorded by `view`; `poll` (the monitor's poll of each check),
        # `refresh` (the whole check) and `photo` (each save event's photograph: block +
        # region, read, compressed and written), recorded by the window
        # (`record_time`). The last TIMINGS_KEPT of each; `clock` is replaceable so
        # tests need no real time
        self.clock: Callable[[], float] = time.perf_counter
        self.timings: dict[str, list[float]] = {
            "read": [], "key": [], "compute": [], "poll": [], "refresh": [], "photo": []}
        # birth: (role, block) read at the start of a settle; (the master's
        # written block, the copy made before it) kept from its check to do_born
        self._settle: tuple[str, bytes] | None = None
        self._birth_written: tuple[bytes, int | None] | None = None

    # -- changes of the pair ---------------------------------------------------
    def _set_pair(self, p: pair.Pair) -> None:
        """Every change is saved at once. F-5 (ruling R72): the pair in memory is the
        one decided even when its file cannot be written (OSError; `fileio.Busy` once
        the retries are spent), so a stop decided is never lost: `unsaved` then holds
        the line that says so, `view` shows it as the stop, every action refuses with
        it and first tries to write the file again (`retry_save`). The error is raised
        again for the caller's line."""
        self.pair = p
        self._key = None
        try:
            pair.save(p, self.pair_path)
        except Exception as e:
            self.unsaved = synctext.pair_not_saved(e)
            raise
        self.unsaved = ""

    def retry_save(self) -> str:
        """F-5: the pair in memory written to its file when an earlier save failed
        (`unsaved`): "" once memory and disk agree (also when nothing was waiting),
        else the stop line. The window calls it every STATE_RETRY_TICKS checks and at
        its close; every action calls it first."""
        if not self.unsaved:
            return ""
        try:
            pair.save(self.pair, self.pair_path)
        except Exception as e:
            self.unsaved = synctext.pair_not_saved(e)
            return self.unsaved
        self.unsaved = ""
        self._key = None
        return ""

    def _failed(self, e: BaseException) -> str:
        """The line of an action that raised: the pair file not written (`unsaved`); a
        file another program still held after the retries (`fileio.Busy`), plainly;
        else the "nessuna scrittura" sentence with the technical detail."""
        if self.unsaved:
            return self.unsaved
        if isinstance(e, (fileio.Busy, fileio.Unreadable)):
            return synctext.file_busy(e, synctext.AGAIN_WINDOW)
        return self._error(str(e) or type(e).__name__)

    def set_config(self, cfg: config.Config) -> None:
        self.cfg = cfg
        self._key = None

    def forget(self) -> None:
        """The registration changed: nothing about the old pair holds."""
        self._settle = self._birth_written = None
        self._set_pair(pair.forget(self.pair))
        pair.clear_broken(self.pair_path)      # after the save: a crash between keeps the hold
        self._end_hold()

    def restored(self, version: int | None = None, partial: bool = False) -> None:
        """A restore of backup `version` (None: not known) succeeded; `partial`: only
        one slot was restored («Recupera slot»). The base follows it
        (`pair.after_restore`, with the newest backup listed now). A pair file that
        could not be read at the start (`unreadable`): OSError, nothing written (the
        pair in memory is not the one on disk; the window refuses the restore before)."""
        if self.unreadable:
            raise OSError(self.hold)
        self._settle = self._birth_written = None
        self._set_pair(pair.after_restore(self.pair, version, newest_backup(self.backups),
                                          partial=partial))
        pair.clear_broken(self.pair_path)      # after the save: a crash between keeps the hold
        self._end_hold()

    def _end_hold(self) -> None:
        self.broken = self.unreadable = False
        self.hold = self.notice = ""

    # -- read side -------------------------------------------------------------
    def _world(self, role: str) -> config.World:
        return self.cfg.master if role == "master" else self.cfg.slave

    def _names(self, block: bytes | None = None) -> synctext.Names:
        a, b = self.cfg.master, self.cfg.slave
        clubs = {t: c.name for t, c in blockmap.clubs(block).items()} if block is not None else {}
        players = synctext.player_names(block) if block is not None else {}
        return synctext.Names(a.club_name or "slot %d" % a.slot, b.club_name or "slot %d" % b.slot,
                              clubs, players)

    def _base(self) -> bytes | None:
        """The base of the pair, None when the pair has none or its file is gone or
        damaged (the master AI's moves then stop `ai_move_no_base`)."""
        sha = self.pair.base_sha256
        if sha is None or self.base is None:
            return None
        return self.base.load(sha)

    def _new_base(self, p: pair.Pair, pend: pair.Pending, written: bytes) -> pair.Pair:
        """`p` once `pend` is verified: a slave write of recipe "loop_slave" or
        "birth_slave" makes its written block the base, recorded with the pending's
        backup version (saved in the base store, which may raise); any other write
        keeps the pair's."""
        if pend.recipe not in (steps.LOOP_SLAVE, BIRTH_SLAVE):
            return p
        return with_new_base(p, self.base, written, pend.version, self.backups)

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

    def record_time(self, what: str, seconds: float) -> None:
        """One more measure of `what` (a key of `timings`); the oldest beyond
        TIMINGS_KEPT goes."""
        kept = self.timings[what]
        kept.append(seconds)
        del kept[:-TIMINGS_KEPT]

    def view(self, status, current: dict[str, str | None]) -> advisor.SyncView | None:
        """What the pair says now; None when the pair is not born.

        A stop of the pair and a pending write of the loaded world are answered
        without reading anything. Otherwise the loaded block is read once and the
        result is cached on (loaded role, date, the two slot hashes, the pair,
        `matches_fingerprint` of the loaded block): with an unchanged key no
        photograph is unpacked and neither giro nor a step runs. A block or a
        photograph that cannot be read now gives a stop that is not cached. A pair
        whose file could not be written (`unsaved`, F-5) is that stop, born or not."""
        if self.unsaved:
            return advisor.SyncView(blocked=self.unsaved)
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
            t0 = self.clock()
            live = self._read_live() if loaded is not None else None
            t1 = self.clock()
            key = (getattr(status, "role", None), getattr(status, "date", None),
                   current.get("master"), current.get("slave"), p,
                   matches_fingerprint(live) if live is not None else None)
            t2 = self.clock()
            if live is not None:          # a check that read the block: what it cost
                self.record_time("read", t1 - t0)
                self.record_time("key", t2 - t1)
        except _ReadFailed as e:
            return self._unreadable(str(e))
        except Exception as e:
            return self._unreadable(str(e) or type(e).__name__)
        if key == self._key:
            return self._view
        t0 = self.clock()
        try:
            out = self._compute(loaded, live, current)
        except _ReadFailed as e:
            self.record_time("compute", self.clock() - t0)
            return self._unreadable(str(e))
        except Exception as e:
            out = self._unreadable(str(e) or type(e).__name__)
        self.record_time("compute", self.clock() - t0)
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
        base = self._base()
        if loaded == "master":
            step = steps.master_step(master, slave, p.a, p.b, base)
        elif loaded == "slave" and move.world == "slave":
            step = steps.slave_step(master, slave, p.a, p.b, p.b_digest, base)
            if _stale_digest_only(step):
                step = None
        stop = _step_stop(step, names)
        if stop:
            return advisor.SyncView(world=move.world, blocked=stop)
        # F-4 (D6): a jump the loaded slave's step writes comes before B's match
        jump = (synctext.jump_dates(step.verdict.findings)
                if loaded == "slave" and step is not None and step.block is not None else None)
        return advisor.SyncView(world=move.world, text=synctext.reason(move, names, jump),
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
        of the other world stops the click. First a pair whose file could not be
        written is written again (F-5); while it still cannot be, that is the stop."""
        unsaved = self.retry_save()
        if unsaved:
            return Preflight((), stop=unsaved)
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
            base = self._base()
            if loaded == "master":
                here = steps.master_step(master, slave, p.a, p.b, base)
            elif target == "slave":
                here = steps.slave_step(master, slave, p.a, p.b, p.b_digest, base)
                if _stale_digest_only(here):          # staying: no transplant now
                    here = None
            stop = _step_stop(here, names)
            if stop:
                return Preflight((), stop=stop)
            there = None
            if target != loaded:
                after = here.block if here is not None and here.block is not None else live
                if target == "slave":       # the master's block as the step here leaves it
                    digest = (here.b_digest if here is not None and here.b_digest is not None
                              else p.b_digest)
                    there = steps.slave_step(after, slave, p.a, p.b, digest, base)
                else:                       # leaving the slave: it is saved as it is
                    there = steps.master_step(master, after, p.a, p.b, base)
                stop = _step_stop(there, names)
                if stop:
                    return Preflight((), stop=stop)
            # a step with a block to write, or one that only gives a new digest
            step_here = here is not None and (
                here.block is not None or (here.b_digest is not None and here.b_digest != p.b_digest))
            asks = [f for s in (here, there) if s is not None
                    for f in s.verdict.findings if f.kind == gate.ASK]
            # the master's tables follow a transplant of the slave, there or here (ruling
            # R24), only while switched on
            tables, notes = False, ()
            loop_there = (target == "slave" and there is not None
                          and there.recipe == steps.LOOP_SLAVE and there.block is not None)
            loop_here = (loaded == "slave" and step_here
                         and here.recipe == steps.LOOP_SLAVE and here.block is not None)
            if proven.TABLE_COPY and (loop_there or loop_here):
                tables = self._master_tables_photographed()
                if not tables:
                    notes = (synctext.finding(gate.Finding("tables_no_photo", gate.NOTE), names),)
            return Preflight(syncchain.plan(loaded, target, step_here, tables and loop_there,
                                            tables and loop_here),
                             question=synctext.question(asks, names) if asks else "",
                             accepted=frozenset(f.code for f in asks), notes=notes)
        except _ReadFailed as e:
            return Preflight((), stop=synctext.blocked("unreadable", self._names(), (str(e),)))
        except Exception as e:
            return Preflight((), stop=synctext.blocked("unreadable", self._names(),
                                                       (str(e) or type(e).__name__,)))

    def _master_tables_photographed(self) -> bool:
        """The master's region photograph belongs to the same save file as its
        block photograph (both are taken together; an older one, or none, means
        the region was not found at the last photograph)."""
        block, region = self.snaps.info("master"), self.snaps.region_info("master")
        return block is not None and region is not None and region.save_sha256 == block.save_sha256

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
        every ask code in `accepted`. The written block and the `Pending` are
        on disk before the first byte (`_write_step`). "ok": the lines are the
        safety copies and the notes. "nothing": no block to write (the step's
        digest is stored). "failed": nothing written, or (`write_failed`) a
        write that may have changed the game: then the pending stays, the pair
        is blocked and the line tells the user to leave without saving.
        `current`: the slot hashes of the
        window's tracker (the photograph of the other world must be the one of
        its save file now). A pair not born: the birth write of the loaded
        world (`_birth_write`)."""
        if self.retry_save():               # F-5: memory and disk agree first
            return FAILED, [self.unsaved]
        p = self.pair
        role = _loaded_role(status)
        if role is None:
            return FAILED, [synctext.write_refusal("no_world")]
        if p.blocked:
            return FAILED, [self._blocked_text()]
        if p.pending is not None:           # never a second write over an unverified one
            return FAILED, [synctext.PENDING_NOT_CHECKED % p.pending.role]
        if self.broken:
            return FAILED, [self.hold]
        if not p.born:
            return self._birth_write(role, current)
        if p.a is None or p.b is None:
            return FAILED, [self._error("pair not born")]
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
            base = self._base()
            if role == "master":
                step = steps.master_step(master, slave, p.a, p.b, base)
            else:
                step = steps.slave_step(master, slave, p.a, p.b, p.b_digest, base)
        except Exception as e:
            return FAILED, [self._failed(e)]
        stop = _step_stop(step, names)        # a stop's recipe is not reliable: the verdict decides
        if stop:
            return FAILED, [stop]
        new = [f for f in step.verdict.findings if f.kind == gate.ASK and f.code not in accepted]
        if new:
            return FAILED, [t for t in (synctext.finding(f, names) for f in new) if t] \
                or [synctext.question(new, names)]
        if step.block is None:
            return self._nothing(step)
        return self._write_step(role, slot, live, step, names, lambda: self._nothing(step),
                                current.get(role))

    def _write_step(self, role: str, slot: int, live: bytes, step: steps.Step,
                    names: synctext.Names, nothing,
                    slot_sha: str | None) -> tuple[str, list[str]]:
        """`step.block` through the write gate, over `live` (the block it was
        made from); `nothing()` answers when the gate finds nothing to write.
        The written block and its `Pending` reach the disk inside the gate,
        after its last check and before the first byte (`_record`), with
        `slot_sha`, the hash of `role`'s slot file in the window's tracker (None:
        not read): a write that fails, or DualML dying inside it, leaves the
        pending for its check (`steps.pending_state`); a write that failed also
        blocks the pair `write_failed`."""
        def record(dump: int, version: int | None) -> None:
            self._record(role, step, dump, version, slot_sha)
        try:
            # right before the gate: the block of the last poll is the one written to
            if not self._polled(role):
                return FAILED, [synctext.write_refusal("no_world")]
            got = syncwrite.write_block(self.game, live, step.block, role=role,
                                        club_name=names.a if role == "master" else names.b,
                                        predumps=self.predumps, backups=self.backups,
                                        before_write=record)
        except Exception as e:              # loaded() / menu(): nothing was written
            return FAILED, [self._failed(e)]
        if got.code == "ok":
            notes = (synctext.finding(f, names) for f in step.verdict.findings if f.kind == gate.NOTE)
            return OK, [synctext.safety_done(got.dump, got.version)] + [t for t in notes if t]
        if got.code == "nothing":
            return nothing()
        lines = [synctext.write_refusal(got.code, got.detail, slot)]
        if got.wrote:                       # write_failed: the game's memory may have changed
            lines += self._block_write_failed(slot)
        return FAILED, lines

    def _record(self, role: str, step: steps.Step, dump: int, version: int | None,
                slot_sha: str | None) -> None:
        """The intent record of a write: the block to write, then the pair with
        its `Pending` (and `slot_sha`, the hash of the world's slot file: M1),
        on disk. The pair in memory changes only once its file
        is written (a failure here refuses the write: nothing may say a write
        is pending that never started). A write that made no new copy (the files
        were already saved) records the newest copy (`newest_backup`). Raises what
        the stores raise."""
        sha = self.written.save(step.block)
        if version is None:
            version = newest_backup(self.backups)
        new = pending_pair(self.pair, role, step, sha, dump, version, slot_sha)
        pair.save(new, self.pair_path)
        self.pair, self._key = new, None

    def do_tables(self, status, current: dict[str, str | None]) -> tuple[str, list[str]]:
        """The master's tables copied into the slave right after its transplant
        (stage TABLES, between the slave's WRITE and its RELOAD): the copy rule
        (`standings.copy_tables`) on the master's region photograph, which must
        belong to the master's save file in `current`, and the live region of the
        slave, through `syncwrite.write_region`. Only while `proven.TABLE_COPY` is
        on; only over the transplant just written (the pending "loop_slave" of the
        slave, its block still live, no tables yet: `prepare_tables`, whose
        `still_there` the gate runs again right before the write). The written
        region and the pending's `region_sha256` / `region_blocks` reach the disk
        inside the gate, before the first byte. "ok": the notes `tables_copied` and,
        when some tables have no place in the slave, `tables_not_copied`. "nothing":
        no table to copy, or no region photograph of the master (`tables_no_photo`):
        the chain goes on to the reload. "failed": nothing written, the pair as it
        was; or (`write_failed`) a write that may have changed the game: the pair
        is blocked. A refusal over the transplant waiting for its tables (with the
        slave loaded) ends with `TABLES_SKIPPED` (ruling R24), except the region
        not found (`TABLES_NO_REGION` says it) and `write_failed` (blocked)."""
        if not proven.TABLE_COPY:
            return FAILED, [self._error("the table copy is switched off")]
        if self.retry_save():               # F-5: memory and disk agree first
            return FAILED, [self.unsaved]
        p, pend = self.pair, self.pair.pending
        role = _loaded_role(status)
        if role != "slave":
            return FAILED, [synctext.write_refusal("no_world")]
        if p.blocked:
            return FAILED, [self._blocked_text()]
        if self.broken:
            return FAILED, [self.hold]
        if not p.born or tables_due(pend) != DUE:
            return FAILED, [self._error("no transplant to complete with the tables")]

        def skipped(line: str) -> tuple[str, list[str]]:
            # the transplant is written and waits for its save and reload (ruling R24)
            return FAILED, [line, synctext.TABLES_SKIPPED]
        tables, before = pair.tables_store(self.written), pair.tables_before_store(self.written)
        if tables is None or before is None:
            return skipped(self._error("no folder for the tables"))
        slot, names = self._world("slave").slot, self._names()

        def reread() -> bytes | None:
            return self.mon.read_loaded_block() if self._polled("slave") else None
        try:
            if not self._polled("slave"):
                return FAILED, [synctext.write_refusal("no_world")]
            # not the transplant just written: "changed"
            copy = prepare_tables(self.written.load(pend.written_sha256), self._read_live(),
                                  self.snaps, current.get("master"), self.game, reread)
        except Exception as e:
            return skipped(self._failed(e))
        if copy.code == "changed":
            return skipped(synctext.write_refusal("changed"))
        if copy.code == "no_photo":
            return NOTHING, [synctext.finding(gate.Finding("tables_no_photo", gate.NOTE), names)]
        if copy.code == "no_region":
            return FAILED, [synctext.TABLES_NO_REGION]
        found, out = copy.found, copy.out
        copied, _missing, notes = table_notes(copy.verdicts, names)

        def record(version: int | None) -> None:
            sha = tables.save(out)
            new = dataclasses.replace(self.pair, pending=dataclasses.replace(
                pend, region_sha256=sha, region_blocks=copied))
            pair.save(new, self.pair_path)
            self.pair, self._key = new, None
        try:
            got = syncwrite.write_region(self.game, found[1], out, role="slave", copy_store=before,
                                         backups=self.backups, before_write=record, base=found[0],
                                         still_there=copy.still_there)
        except Exception as e:              # region() / menu() / still_there(): nothing was written
            return skipped(self._failed(e))
        if got.code == "ok":
            return OK, notes
        if got.code == "nothing":           # no COPY block: only the tables without a place
            return NOTHING, notes
        if got.code == "no_world":          # ruling R22: the region's own line
            return FAILED, [synctext.TABLES_NO_REGION]
        line = synctext.write_refusal(got.code, got.detail, slot)
        if got.wrote:                       # write_failed: the game's memory may have changed
            return FAILED, [line] + self._block_write_failed(slot)
        return skipped(line)

    # -- birth ---------------------------------------------------------------------
    def _tokens(self) -> tuple[int | None, int | None]:
        return self.cfg.master.club_token, self.cfg.slave.club_token

    def _birth_write(self, role: str, current: dict[str, str | None]) -> tuple[str, list[str]]:
        """The birth write of the loaded world, recomputed on fresh reads. The
        slave (birth stage ""): the refusals again, on the master's photograph
        and the live slave, then `transplant.birth_slave`. The master (birth
        stage "slave_done"): the live master must be the photograph taken at its
        settle except reload noise, then `transplant.birth_master` with the born
        slave's photograph. Then exactly as a loop write: the write gate, the
        safety copies, the pending."""
        a, b = self._tokens()
        if a is None or b is None:
            return FAILED, [self._error("a world of the pair is not registered")]
        if self.pair.birth_stage != ("" if role == "slave" else "slave_done"):
            return FAILED, [self._error("birth stage %r: no birth write in the %s"
                                        % (self.pair.birth_stage, role))]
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
            names = self._names(live if role == "master" else photo)
            if role == "slave":
                found = birthcheck.refusals(photo, live, a, b)
                if found:
                    return FAILED, refusal_lines(found, names)
                block = bytes(transplant.birth_slave(photo, live, a, b))
                recipe = BIRTH_SLAVE
            else:
                own = self._photograph("master", current.get("master"))
                if own is None:
                    return FAILED, [self._no_snapshot("master")]
                if not birthcheck.settled(own, live):        # changed since its settle
                    return FAILED, [synctext.write_refusal("changed")]
                block = bytes(transplant.birth_master(live, photo, a, b))
                recipe = BIRTH_MASTER
        except Exception as e:              # SyncError of a recipe: the sync_error text
            return FAILED, [self._failed(e)]
        if block == live:
            return self._birth_nothing(role, live)
        step = steps.Step(recipe, block, gate.verdict([]))
        return self._write_step(role, slot, live, step, names,
                                lambda: self._birth_nothing(role, live), current.get(role))

    def _birth_nothing(self, role: str, live: bytes) -> tuple[str, list[str]]:
        """The world already holds its birth block: the master's is kept for
        `do_born` (no copy was made before it); the slave is born as its check
        would have left it, its live block (the birth block) the base, with the
        newest backup now as its version (I1)."""
        if role == "master":
            self._birth_written = (live, None)
            return NOTHING, []
        a, b = self._tokens()
        try:
            self._set_pair(with_new_base(
                dataclasses.replace(self.pair, a=a, b=b, birth_stage="slave_done"),
                self.base, live, newest_backup(self.backups), self.backups))
        except Exception as e:
            return FAILED, [self._failed(e)]
        prune_bases(self.pair, self.base)
        return NOTHING, []

    def birth_preflight(self, status, current: dict[str, str | None]) -> Preflight:
        """The stages of «Fai nascere la coppia», or the stop that forbids them,
        the first that applies: a world not registered (the advice's own text);
        a born pair; a stop of the pair; a pending write of the birth (its world
        loaded: its check, as `preflight` plans it, then the rest of the birth;
        else load that world); the master not loaded (`BIRTH_HINT`); a
        photograph that does not belong to its save file now (`no_snapshot`);
        the refusals of the live master and the slave's photograph, one line
        each. Then `syncchain.birth_plan(pair.birth_stage)`. Fresh reads,
        nothing cached. First, as `preflight`, a pair file not written (F-5)."""
        unsaved = self.retry_save()
        if unsaved:
            return Preflight((), stop=unsaved)
        a, b = self._tokens()
        if a is None or b is None:
            return Preflight((), stop=advisor.advise(self.cfg, worldstate.State(), dict(current),
                                                     None, False).text)
        p = self.pair
        if self.broken:                     # what the broken file described is not known
            return Preflight((), stop=self.hold)
        if p.born:
            return Preflight((), stop=synctext.BIRTH_ALREADY)
        if p.blocked:
            return Preflight((), stop=self._blocked_text())
        loaded = _loaded_role(status)
        try:
            if p.pending is not None:
                pend = p.pending
                if pend.role != loaded:
                    return Preflight((), stop=synctext.BIRTH_PENDING
                                     % (pend.role, self._world(pend.role).slot))
                check = self._pending_plan(pend, loaded, self._read_live()).stages
                rest = ((syncchain.Stage(syncchain.SWITCH, "master"),) + syncchain.birth_plan("slave_done")
                        if pend.role == "slave" else (syncchain.Stage(syncchain.BORN, "master"),))
                return Preflight(check + rest)
            if loaded != "master":
                return Preflight((), stop=synctext.birth_hint(self.cfg.master.slot))
            photos = {}
            for role in config.ROLES:
                photos[role] = self._photograph(role, current.get(role))
                if photos[role] is None:
                    return Preflight((), stop=self._no_snapshot(role))
            live = self._read_live()
            found = birthcheck.refusals(live, photos["slave"], a, b)
            if found:
                return Preflight((), stop="\n".join(refusal_lines(found, self._names(live))))
            return Preflight(syncchain.birth_plan(p.birth_stage))
        except Exception as e:
            return Preflight((), stop=synctext.blocked("unreadable", self._names(),
                                                       (str(e) or type(e).__name__,)))

    def begin_settle(self, status) -> bool:
        """The start of a settle: the live block of the loaded world is read and
        kept. False when it cannot be read (or is not that world's): the stage
        fails."""
        self._settle = None
        role = _loaded_role(status)
        if role is None:
            return False
        try:
            live = self._read_live()
        except Exception:
            return False
        if config.role_of(self.cfg, blockmap.user_club_token(live)) != role:
            return False
        self._settle = (role, live)
        return True

    def do_settle(self, status, current: dict[str, str | None]) -> tuple[str, list[str]]:
        """After the reload of a settle: "ok" when the reload changed only its
        noise (`birthcheck.settled`), the live block then saved as the world's
        photograph with the hash of its save file in `current`, the outside
        region with it (`save_photographs`: without one, the line saying so); "again" when it
        changed more (the window allows one more settle); "failed" with no
        settle begun in this world or a block that cannot be read."""
        kept, self._settle = self._settle, None
        role = _loaded_role(status)
        if kept is None:
            return FAILED, [self._error("no settle begun")]
        if role != kept[0]:
            return FAILED, [synctext.write_refusal("no_world")]
        try:
            live = self._read_live()
            if config.role_of(self.cfg, blockmap.user_club_token(live)) != role:
                return FAILED, [synctext.write_refusal("no_world")]
            if not birthcheck.settled(kept[1], live):
                return AGAIN, []
            sha = current.get(role)
            if sha is None:
                return FAILED, [self._error("save file of slot %d not read" % self._world(role).slot)]
            lines = save_photographs(self.snaps, role, live, blockmap.current_date(live), sha,
                                     self.mon.read_region())
        except Exception as e:
            return FAILED, [self._failed(e)]
        return OK, lines

    def do_born(self, current: dict[str, str | None]) -> tuple[str, list[str]]:
        """The check of the born pair: the master's written block (kept by its
        check, or its live block when there was nothing to write) against the
        slave's photograph (`born_pair`), which must belong to the slave's save
        file in `current` (the slot hashes of the window's tracker); a stale or
        missing one stops with the `no_snapshot` text, the pair not born. The
        kept block and the written store are cleared, whatever the outcome."""
        kept, self._birth_written = self._birth_written, None
        if self.retry_save():               # F-5: memory and disk agree first
            return FAILED, [self.unsaved]
        p = self.pair
        try:
            if p.born:
                return FAILED, [synctext.BIRTH_ALREADY]
            if kept is None or p.a is None or p.b is None:
                return FAILED, [self._error("no written master block to check")]
            written, version = kept
            slave = self._photograph("slave", current.get("slave"))
            if slave is None:
                return FAILED, [self._no_snapshot("slave")]
            new, lines = born_pair(p, written, slave, p.a, p.b, version, self._names(written))
            self._set_pair(new)
            return (OK if new.born else FAILED), lines
        except Exception as e:
            return FAILED, [self._failed(e)]
        finally:
            try:
                if self.pair.pending is None:     # never the block of a write not checked
                    self.written.clear()
            except Exception:
                pass

    def _block_write_failed(self, slot: int) -> list[str]:
        """Block the pair `write_failed`; [] or the line telling the pair file
        could not be written (the write_failed line still tells the user to
        leave without saving)."""
        try:
            self._set_pair(dataclasses.replace(self.pair, blocked="write_failed",
                                               blocked_detail=encode_detail((slot,))))
        except Exception as e:          # F-5: the stop holds in memory, saved again later
            return [self.unsaved or synctext.pair_not_saved(e)]
        return []

    def _nothing(self, step: steps.Step) -> tuple[str, list[str]]:
        """No block to write; a master step at the same date still gives club B's digest."""
        if step.b_digest is not None and step.b_digest != self.pair.b_digest:
            try:
                self._set_pair(dataclasses.replace(self.pair, b_digest=step.b_digest))
            except Exception as e:
                return FAILED, [self._failed(e)]
        return NOTHING, []

    def do_verify(self, status, current: dict[str, str | None]) -> tuple[str, list[str]]:
        """The check of the pending write after the save and reload
        (`steps.pending_state` on the written block, its predump and the live
        block, `check_pending`; whether the world was saved since the write,
        `saved_since`, from the hash of its slot file in `current`: M1, never
        "verified" unless saved, never "lost" once saved). "verified": the live
        block becomes the world's photograph (with the hash of its slot file in
        `current`; the outside region with it, `save_photographs`), the step's
        digest is stored, a
        slave write of "loop_slave" or "birth_slave" becomes the base (`_new_base`),
        the pending and the written block are cleared. "lost": the pending is
        cleared (the next click writes again). "differs": the pair is blocked
        with the code of the check (`reload_stop`: `reload_differs` with the count,
        `reload_not_saved`, `reload_reverted`) and the copy to restore. Any doubt:
        "failed" with the pending kept. On "verified" and "differs" the known changes
        of the load the check accepted (`PendingCheck.notes`, ruling R65) are told
        before the last line (`synctext.reload_notes`; F-4). F-5: a pair file not
        written first (`retry_save`); a pair decided here whose file cannot be written
        stays decided in memory (`_set_pair`), the written block is kept, the line
        says so."""
        if self.retry_save():
            return FAILED, [self.unsaved]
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
            check = check_pending(pend, self.written, self.predumps, live,
                                  saved_since(pend, current.get(role)))
            state, written = check.state, check.written
        except Exception as e:              # SyncError of a block that is not whole: fail closed
            return FAILED, [self._failed(e)]
        names = self._names(live)
        try:
            if state == "not_reloaded":
                return FAILED, [synctext.NOT_RELOADED]
            if state == "lost":
                self._set_pair(dataclasses.replace(p, pending=None))
                left = cleared(self.written) + self._clear_tables()
                return FAILED, left + [synctext.WRITE_LOST]
            if state == "verified":
                sha = current.get(role)
                if sha is None:
                    return FAILED, [self._error("save file of slot %d not read"
                                                % self._world(role).slot)]
                date = blockmap.current_date(live)
                if not p.born:
                    return self._birth_verified(role, live, date, sha, written, pend)
                region = self.mon.read_region()     # found afresh: its base moves at every load
                if pend.region_sha256 is not None:
                    found = tables_check(pend, pair.tables_store(self.written), region)
                    if found != "ok":
                        return FAILED, [self._block_tables(
                            TABLES_BLOCKED.get(found, "tables_differ"), pend)]
                lines = save_photographs(self.snaps, role, live, date, sha, region)
                digest = pend.b_digest if pend.b_digest is not None else p.b_digest
                self._set_pair(self._new_base(dataclasses.replace(p, pending=None, b_digest=digest),
                                              pend, written))
                lines += cleared(self.written) + self._clear_tables()     # F-5b: left behind, told
                prune_bases(self.pair, self.base)
                # F-4: the known change of the load the check accepted (R65), in the Registro
                lines += synctext.reload_notes(check.notes)
                if pend.recipe == steps.LOOP_SLAVE:
                    return OK, lines + [synctext.transplant_done(names, date,
                                                                 tables=pend.region_sha256 is not None)]
                return OK, lines + [synctext.VERIFIED]
            return FAILED, synctext.reload_notes(check.notes) + [self._block_reload(check, pend)]
        except Exception as e:
            return FAILED, [self._failed(e)]

    def _birth_verified(self, role: str, live: bytes, date, sha: str, written: bytes,
                        pend: pair.Pending) -> tuple[str, list[str]]:
        """A birth write checked good: the live block is the world's photograph
        (the outside region with it, `save_photographs`).
        The slave: the pair is bound to the two clubs, birth stage "slave_done".
        The master: its written block (and the copy made before it) kept for
        `do_born`, which clears the written store."""
        a, b = self._tokens()
        if a is None or b is None:
            return FAILED, [self._error("a world of the pair is not registered")]
        lines = save_photographs(self.snaps, role, live, date, sha, self.mon.read_region())
        if role == "slave":
            self._set_pair(self._new_base(dataclasses.replace(self.pair, pending=None, a=a, b=b,
                                                              birth_stage="slave_done"),
                                          pend, written))
            lines += cleared(self.written)
            prune_bases(self.pair, self.base)
        else:
            self._set_pair(dataclasses.replace(self.pair, pending=None))
            self._birth_written = (written, pend.version)
        return OK, lines + [synctext.VERIFIED]

    def _clear_tables(self) -> list[str]:
        """The written region goes with its pending (the copy made before it stays);
        the line of a file left behind (`cleared`)."""
        return cleared(pair.tables_store(self.written))

    def _block_tables(self, code: str, pend: pair.Pending) -> str:
        """Block the pair `code` (`tables_differ` or `tables_unchecked`, the copy of
        `pend` to restore); its sentence. May raise OSError."""
        self._set_pair(dataclasses.replace(self.pair, blocked=code,
                                           blocked_detail=encode_detail((), pend.version)))
        return synctext.blocked(code, self._names(), (), pend.version)

    def _block_reload(self, check: PendingCheck, pend: pair.Pending) -> str:
        """Block the pair with the code of a check that differs (`reload_stop`: its
        data, the copy of `pend` to restore); its sentence. May raise OSError."""
        code, data = reload_stop(check)
        self._set_pair(dataclasses.replace(self.pair, blocked=code,
                                           blocked_detail=encode_detail(data, pend.version)))
        return synctext.blocked(code, self._names(), data, pend.version)
