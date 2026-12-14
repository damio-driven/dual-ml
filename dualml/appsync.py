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
import datetime
import hashlib
import json
import os
import time
from collections.abc import Callable
from dataclasses import dataclass

from dualml import (advisor, blockmap, config, fileio, monitor, pair, syncchain, synctext,
                    syncwrite, worldstate)
from dualml.sync import (SyncError, birthcheck, clubs, deals, gate, giro, layout as L, matches, overlay, proven,
                         standings, steps, transplant, usertables, verify)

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


# the notes of a step with nothing to write that say what comes next (R76: the sync layer's
# `slave_day_first`, R77, and `slave_lives_day`, F-2 / A-I-3; F-3: `ai_moves_meet`, the walk to
# meet the master AI's moves): told at the press (Registro); in the view only `slave_day_first`
# (R79 (6): the turn's sentence already says the slave's) and (F-3, text 160) `ai_moves_waiting`,
# the master behind with moves waiting, which the view shows also when the master's step has a
# block (`SyncController._compute`; `told_notes`' rule unchanged)
# R167: `b_market_waiting` (club B's deals with third clubs waiting for the same date) as text 160;
# M6 review D1: `b_market_meet`, the walk to meet club B's market, told as `ai_moves_meet`
TOLD_NOTES = ("slave_day_first", "slave_lives_day", "ai_moves_meet", "b_market_meet")
VIEW_NOTES = ("slave_day_first", "ai_moves_waiting", "b_market_waiting")
ALWAYS_VIEW_NOTES = ("ai_moves_waiting", "b_market_waiting")


def told_notes(step: steps.Step | None, names: synctext.Names, codes=TOLD_NOTES) -> list[str]:
    """The lines of `step`'s notes in `codes` when it writes nothing and does not stop; []
    else."""
    if step is None or step.block is not None or step.verdict.kind == gate.STOP:
        return []
    return [synctext.finding(f, names) for f in step.verdict.findings
            if f.kind == gate.NOTE and f.code in codes]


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
    if step.recipe in (steps.LOOP_SLAVE, steps.SEASON_SLAVE):      # T14: B is the master's after the change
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


SYNC_COPY_STOPS = ("season_master_past_meeting", "season_past_meeting")


def season_sync_copy(p: pair.Pair, base_date: datetime.date | None, backups,
                     days=((6, 30),)) -> int | None:
    """T12 review S4: the copy recorded with the 30/06 base of the pair, the last one made before
    the write of the passage (`Pair.bases`' version of the current base), when the base is dated
    30/06 and the copy is still listed; None otherwise. The two season stops that ask for a restore
    name it. T14: with `days` ((7, 1),) the copy of the season block's base (dated 01/07): the last
    one made before the slave's season write, the one `league_not_equal` asks to restore."""
    if base_date is None or (base_date.month, base_date.day) not in days or p.base_sha256 is None:
        return None
    versions = [v for v, sha in p.bases if sha == p.base_sha256]
    listed = backup_numbers(backups)
    return max(versions) if versions and listed and max(versions) in listed else None


def newest_backup(store) -> int | None:
    """The newest backup version `store` lists, None when none or not readable.
    Taken right before a write (`syncwrite.write_block`'s `before_write`), it is
    the copy the files held before it, also when the write made no new copy
    (the files were already saved): ruling R10's version of a base."""
    numbers = backup_numbers(store)
    return max(numbers) if numbers else None


def with_new_base(p: pair.Pair, store, block: bytes, version: int | None, backups,
                  after_change: bool = False) -> pair.Pair:
    """`p` with `block` as its base (ruling R10), saved in the base store `store`
    (which may raise; None: no base is kept, the pair then has none), recorded with
    backup `version`; the entries no listed backup needs are dropped. `after_change` (T14): the
    block is the season block of a verified `season_slave` write (`Pair.base_after_change`)."""
    if store is None:
        return dataclasses.replace(p, base_sha256=None, bases=(), base_date=None, base_after_change=False)
    return pair.with_base(p, store.save(block), version, backup_numbers(backups),
                          date=blockmap.current_date(block), after_change=after_change)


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


def _registered(cfg: config.Config) -> bool:
    return cfg.master.club_token is not None and cfg.slave.club_token is not None


def bind_check(p: pair.Pair, cfg: config.Config, pair_dir: str | None = None) -> tuple[pair.Pair, str, str]:
    """F-6 (ruling R82 (1), (5)): (the pair, the line of its adoption, the text of its hold)
    for the pair `p` loaded under the settings `cfg`, for the window and `syncstep` alike.
    First (ruling R91): a test pair whose mark does not fit the place it is read in - DualML's
    folder `pair_dir` (the folder of the coppia.json read; None: not known, a marked pair then
    holds), the save folder, the slots, the clubs, or a mark with no binding - is held
    (`synctext.prova_hold`), nothing adopted; a pair with no mark never meets this step.
    An empty pair: bound in memory to the settings when both clubs are registered (the first
    save of a new pair carries them), no line, no hold. A pair with its binding: the hold of
    any difference (`pair.binding_differences`), else nothing. A pair file of before F-6 (no
    binding): with a club not registered nothing (the "Registra…" state holds every write,
    nothing is adopted); a pair of other clubs than the registered ones, the hold, nothing
    adopted; else the pair takes the settings once: the binding and its line (the caller
    saves it). Never an adoption under settings that differ from the pair's clubs."""
    diffs = pair.prova_differences(p, cfg, pair_dir)
    if diffs:
        return p, "", synctext.prova_hold(diffs, p.prova_mark, p.binding, cfg, pair_dir)
    if p == pair.Pair():
        return dataclasses.replace(p, binding=pair.binding_of(cfg) if _registered(cfg) else None), "", ""
    if p.binding is not None:
        diffs = pair.binding_differences(p, cfg)
        return p, "", (synctext.binding_hold(diffs, p.binding, cfg) if diffs else "")
    if not _registered(cfg):
        return p, "", ""
    if ((p.a is not None and p.a != cfg.master.club_token)
            or (p.b is not None and p.b != cfg.slave.club_token)):
        return p, "", synctext.binding_hold(("clubs",), None, cfg)
    b = pair.binding_of(cfg)
    return dataclasses.replace(p, binding=b), synctext.binding_adopted(b), ""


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
    slave's transplant ("loop_slave", T14: or the season change's "season_slave") with no tables
    yet, COPIED when its tables are already written, "" when there is no transplant to complete."""
    if pend is None or pend.role != "slave" or pend.recipe not in (steps.LOOP_SLAVE, steps.SEASON_SLAVE):
        return ""
    return DUE if pend.region_sha256 is None else COPIED


def master_region(snaps, sha: str | None, role: str = "master") -> bytes | None:
    """The master's region photograph, only when it belongs to the master's save file
    `sha` (the save file of the master photograph the transplant used). T14: `role` "slave" the
    slave's, for a season step predicted while the master is loaded."""
    info = snaps.region_info(role)
    if info is None or sha is None or info.save_sha256 != sha:
        return None
    found = snaps.load_region(role)
    if found is None or found[1].save_sha256 != sha:
        return None
    return found[0]


# T14, Task 18: the turn-rule moves whose step is a season step, and the world each is written in
# (giro.season_move rows 3c and 3f; the transplant lands in the slave, T12 review M5)
SEASON_STEP_ROLE = {"season_carry": "master", "season_transplant": "slave",
                    "season_master_league": "master"}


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


# -- the deals between the two clubs (Task 14-2), shared by the window and `syncstep` --------

FORM_KINDS = ("sale", "swap", "loan")         # `DealForm.kind`
CONTRACT_YEARS = (1, 5)                       # the contract years the form takes (N9)
_FORM_OPTION = ("option_fee", "option_wage", "option_contract_years")


@dataclass(frozen=True)
class DealForm:
    """A deal as the user fills it in (plan L604): `kind` one of `FORM_KINDS`; the
    direction comes from the club of `player` in the live master (A's player: `sale_ab` /
    `loan_ab`; B's: `sale_ba` / `loan_ba`); a `swap` takes A's player as `player`, B's as
    `other_player` and a signed `fee` (cash paid by A; negative: by B). Money in yen;
    `option_contract_years`: the contract years if the option is exercised (O-3). The five
    terms as in `deals.TERMS`."""
    kind: str
    player: int | None
    other_player: int | None = None
    fee: int | None = None
    wage: int | None = None
    contract_years: int | None = None
    other_wage: int | None = None
    other_contract_years: int | None = None
    months: int | None = None
    option_fee: int | None = None
    option_wage: int | None = None
    option_contract_years: int | None = None
    release_fee: int | None = None
    bonus_appearance: int | None = None
    bonus_win: int | None = None
    bonus_clean_sheet: int | None = None
    solidarity: int | None = None


def _whole(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _squad_ids(block: bytes, club: int) -> list[int]:
    return [pid for _slot, pid in clubs.squad(block, club)]


def _squad_slot(block: bytes, club: int, player: int) -> int:
    for slot, pid in clubs.squad(block, club):
        if pid == player:
            return slot
    raise SyncError("player %d is not in the squad of club 0x%X" % (player, club))


def deal_choices(master: bytes, a: int, b: int) -> dict[str, list[tuple[int, str]]]:
    """(player id, name) of A's and B's squads in the live master (plan L605)."""
    known = synctext.player_names(master)
    return {key: [(pid, known.get(pid) or synctext.UNKNOWN_PLAYER % pid) for pid in _squad_ids(master, club)]
            for key, club in (("a", a), ("b", b))}


def form_errors(form: DealForm, master: bytes, a: int, b: int) -> list[tuple[str, tuple]]:
    """The errors of `form` against the live master (plan L606, N4-N13), as (code,
    `synctext.deal_refusal` data), in the order the form shows its fields."""
    out = []
    kind = form.kind
    if kind not in FORM_KINDS:
        return [("sync_error", ("deal form of kind %r" % (kind,),))]
    a_ids, b_ids = _squad_ids(master, a), _squad_ids(master, b)
    if form.player is None:
        out.append(("form_player_missing", ()))
    elif kind == "swap":
        if form.player not in a_ids or form.other_player not in b_ids:
            out.append(("form_swap_sides", ()))
    elif form.player not in a_ids and form.player not in b_ids:
        out.append(("form_player_unknown", (form.player,)))
    if form.fee is None or not _whole(form.fee):
        out.append(("form_fee_missing", ()))
    elif form.fee < 0 and kind != "swap":
        out.append(("form_fee_negative", ()))
    if kind in ("sale", "swap"):
        sides = [(form.player, form.wage, form.contract_years)]
        if kind == "swap":
            sides.append((form.other_player, form.other_wage, form.other_contract_years))
        for who, wage, years in sides:
            if not _whole(wage) or wage < 0:
                out.append(("form_wage_missing", (who,)))
            if not (_whole(years) and CONTRACT_YEARS[0] <= years <= CONTRACT_YEARS[1]):
                out.append(("form_years", (who,)))
    if kind == "loan" and form.months not in (6, 12):
        out.append(("form_months", ()))
    option = [getattr(form, f) for f in _FORM_OPTION]
    if kind != "loan":
        if any(v is not None for v in option):
            out.append(("form_option_not_loan", ()))
    elif any(v is not None for v in option):
        fee, wage, years = option
        if fee is None or wage is None:
            out.append(("form_option_half", ()))
        else:
            if not _whole(fee) or fee < 0:
                out.append(("form_option_fee_negative", ()))
            if not _whole(wage) or wage < 0:
                out.append(("form_wage_missing", (form.player,)))
            if not (_whole(years) and deals.OPTION_YEARS[0] <= years <= deals.OPTION_YEARS[1]):
                out.append(("option_years_missing", ()))
    for term in deals.TERMS:
        v = getattr(form, term)
        if v is not None and (not _whole(v) or v < 0):
            out.append(("form_term_negative", (term,)))
    return out


# ruling R75 (1): the amounts a deal writes, in yen as the game shows them (the block holds
# yen / `layout.MONEY_UNIT`); a wage is never 0 (a fee of 0 is a real choice: a free transfer)
_MONEY_FIELDS = ("fee", "wage", "other_wage", "option_fee", "option_wage")
_NEVER_ZERO = ("wage", "other_wage", "option_wage")
_YEN_TERMS = ("release_fee", "bonus_appearance", "bonus_win", "bonus_clean_sheet")    # solidarity: a percent


def _amount_items(values, enabled_terms=frozenset()) -> list[tuple[str, tuple]]:
    """(field, yen) pairs judged: `amount_zero` for a wage of 0, `amount_not_unit` for an
    amount that is not a multiple of `layout.MONEY_UNIT` (the writers would floor it: never
    written). A term only when switched on (an off term is refused `term_not_proven`)."""
    out = []
    for field, value in values:
        if value is None or (field in _YEN_TERMS and field not in enabled_terms):
            continue
        if field in _NEVER_ZERO and value == 0:
            out.append(("amount_zero", (field,)))
        elif value % L.MONEY_UNIT:
            out.append(("amount_not_unit", (field, value)))
    return out


def amount_errors(form: DealForm, enabled_terms: frozenset[str] = frozenset()) -> list[tuple[str, tuple]]:
    """Ruling R75 (1): the amounts of a whole form that the game could not hold as typed."""
    return _amount_items([(f, getattr(form, f)) for f in _MONEY_FIELDS + _YEN_TERMS], enabled_terms)


def _form_players(form: DealForm, master: bytes, a: int, b: int) -> list[tuple[int, int]]:
    """(player, club he leaves) of every player the form moves, A's first."""
    if form.kind == "swap":
        return [(form.player, a), (form.other_player, b)]
    return [(form.player, a if form.player in _squad_ids(master, a) else b)]


def on_loan_errors(form: DealForm, master: bytes, slave: bytes, a: int, b: int) -> list[tuple[str, tuple]]:
    """`player_on_loan` (R64 OPEN-9) for each player the form moves whose record shows a
    running loan: A's player in the live master, B's in the slave's photograph
    (`deals.on_loan`). Raises SyncError when a player is not in his club's list."""
    out = []
    for player, club in _form_players(form, master, a, b):
        try:
            loaned = deals.on_loan(master if club == a else slave, club, player)
        except SyncError:
            # not in his list of that world (a stale slave): `deals.refusals` says
            # `b_not_returned`, or its SyncError stops (R60); never a pass
            continue
        if loaned:
            out.append(("player_on_loan", (player,)))
    return out


def deal_of(form: DealForm, master: bytes, slave: bytes, a: int, b: int, number: int,
            rows: bool = True) -> deals.Deal:
    """The `Deal` of a whole form (plan L608): number `number`, dated the live master's
    date; the ends from `deals.contract_end_for` / `loan_end_for` / `option_end_for` (the
    user's option years, never the player's +0x108); the terms as given. `rows`: the own
    rows of each moving player from the world he leaves (A's player from the live master,
    B's from the slave's photograph), as `usertables.own_rows` reads them. Raises
    SyncError (a closed window for a loan, a player not in his list, rows not readable)."""
    date = blockmap.current_date(master)
    if date is None:
        raise SyncError("the master block has no valid date")
    a_player = form.player in _squad_ids(master, a)
    fields = dict(number=number, date=date, player=form.player, fee=form.fee,
                  **{t: getattr(form, t) for t in deals.TERMS})
    if form.kind == "sale":
        fields.update(kind=deals.SALE_AB if a_player else deals.SALE_BA, wage=form.wage,
                      contract_end=deals.contract_end_for(date, form.contract_years))
    elif form.kind == "swap":
        fields.update(kind=deals.SWAP, wage=form.wage,
                      contract_end=deals.contract_end_for(date, form.contract_years),
                      other_player=form.other_player, other_wage=form.other_wage,
                      other_contract_end=deals.contract_end_for(date, form.other_contract_years))
    elif form.kind == "loan":
        loan_end = deals.loan_end_for(date, form.months)
        fields.update(kind=deals.LOAN_AB if a_player else deals.LOAN_BA, months=form.months,
                      loan_end=loan_end)
        if form.option_fee is not None:
            fields.update(option_fee=form.option_fee, option_wage=form.option_wage,
                          option_end=deals.option_end_for(loan_end, form.option_contract_years))
    else:
        raise SyncError("deal form of kind %r" % (form.kind,))
    if rows:
        if fields["kind"] == deals.SWAP:
            fields["rows"] = usertables.own_rows(master, _squad_slot(master, a, form.player), form.player)
            fields["other_rows"] = usertables.own_rows(
                slave, _squad_slot(slave, b, form.other_player), form.other_player)
        elif a_player:
            fields["rows"] = usertables.own_rows(master, _squad_slot(master, a, form.player), form.player)
        else:
            fields["rows"] = usertables.own_rows(slave, _squad_slot(slave, b, form.player), form.player)
    return deals.Deal(**fields)


def option_end_preview(form: DealForm, master: bytes) -> datetime.date | None:
    """The contract end an exercise of the form's option would write (plan L607): for a
    loan form with an option, valid months and valid years at an open window, else None."""
    date = blockmap.current_date(master)
    if (form.kind != "loan" or form.option_fee is None or date is None or form.months not in (6, 12)
            or not _whole(form.option_contract_years)):
        return None
    try:
        return deals.option_end_for(deals.loan_end_for(date, form.months), form.option_contract_years)
    except SyncError:
        return None


def option_deal(loan: deals.Deal, number: int, date: datetime.date) -> deals.Deal:
    """The exercise of `loan`'s buy option (plan L609): `of_deal` the loan, fee, wage and
    contract end copied from its option."""
    return deals.Deal(number=number, kind=deals.OPTION, date=date, player=loan.player,
                      fee=loan.option_fee, wage=loan.option_wage, contract_end=loan.option_end,
                      of_deal=loan.number)


def pair_busy(p: pair.Pair) -> bool:
    """Ruling R51: a pending write, a blocked pair, or a deal in `new` / `master_written`."""
    return p.pending is not None or bool(p.blocked) or deals.busy(p.deals)


def _receiving(deal: deals.Deal, a: int, b: int) -> tuple[int, ...]:
    return {deals.SALE_AB: (b,), deals.LOAN_AB: (b,), deals.SALE_BA: (a,), deals.LOAN_BA: (a,),
            deals.SWAP: (a, b)}.get(deal.kind, ())


def _refusal_items(codes, deal: deals.Deal, loan, master: bytes, slave: bytes, a: int,
                   b: int) -> list[tuple[str, tuple]]:
    """`deals.refusals`' codes with the data of their texts: the function, each term set,
    the club whose entries cannot be read, the details of `deals.newcomer_details`."""
    out, details = [], False
    for code in codes:
        if code == "kind_not_proven":
            out.append((code, (deals.function_of(deal, loan),)))
        elif code == "term_not_proven":
            out += [(code, (t,)) for t in deals.TERMS if t in deals.terms_of(deal)]
        elif code == "club_entries_unknown":
            moving = frozenset(x for x in (deal.player, deal.other_player) if x is not None)
            club = None
            for c in _receiving(deal, a, b):
                try:
                    deals.club_entries(master, c, moving)
                except SyncError:
                    club = c
                    break
            out.append((code, (club,)))
        elif code in ("table_full", "newcomer_has_rows"):
            # one line per receiving club, with its club and case or player (R64 OPEN-10)
            if not details:
                details = True
                out += [(c, (club, data[0]))
                        for c, club, data in deals.newcomer_details(master, slave, a, b, deal, loan)]
        else:
            out.append((code, ()))
    return out


def deal_refusals(form: DealForm, master: bytes, slave: bytes, p: pair.Pair, a: int, b: int,
                  enabled: frozenset[str], enabled_terms: frozenset[str]) -> list[tuple[str, tuple]]:
    """Every reason against recording `form` now (`deal_check`, `syncstep affare`), as
    (code, `synctext.deal_refusal` data): the form errors first, then `player_on_loan`,
    then, when the form is whole, `deals.refusals` (`enabled` / `enabled_terms`: the
    switches the caller applies, ruling R42) with `pair_busy` per R51. A loan at a closed
    window has no end and no function: the common refusals (its `window_closed`). A
    SyncError (R60: also out of `newcomer_refusals`) is one `sync_error` stop."""
    try:
        out = form_errors(form, master, a, b)
        whole = not out
        players_known = not any(c in ("form_player_missing", "form_player_unknown", "form_swap_sides")
                                for c, _ in out)
        if form.kind in FORM_KINDS and players_known:
            out += on_loan_errors(form, master, slave, a, b)
        if not whole:
            return out
        money = amount_errors(form, enabled_terms)          # R75 (1): never floored at the write
        if money:
            return out + money
        busy = pair_busy(p)
        date = blockmap.current_date(master)
        if form.kind == "loan" and (date is None or not deals.window_open(date)):
            return out + [(c, ()) for c in deals.common_refusals(master, slave, a, b, p.b_digest, busy)]
        deal = deal_of(form, master, slave, a, b, p.next_deal, rows=False)
        codes = deals.refusals(master, slave, a, b, p.b_digest, busy, deal, enabled, enabled_terms)
        return out + _refusal_items(codes, deal, None, master, slave, a, b)
    except SyncError as e:
        return [("sync_error", (str(e),))]


def option_refusals(number, master: bytes, slave: bytes, p: pair.Pair, a: int, b: int,
                    enabled: frozenset[str], enabled_terms: frozenset[str]
                    ) -> tuple[deals.Deal | None, list[tuple[str, tuple]]]:
    """(the option deal, its refusals) of «Esercita il riscatto» on the loan `number`
    (plan L609, R51): only a `done` loan with `option_fee`, no option recorded yet and
    `deals.loan_state` "running" (else `no_option`); then `deals.refusals` (an option is
    not refused `window_closed`). A SyncError is one `sync_error` stop."""
    try:
        found = [d for d in p.deals if d.number == number]
        loan = found[0] if len(found) == 1 else None
        if (loan is None or loan.kind not in deals.LOANS or loan.state != "done"
                or loan.option_fee is None or loan.option_wage is None or loan.option_end is None
                or any(d.kind == deals.OPTION and d.of_deal == loan.number for d in p.deals)
                or deals.loan_state(master, slave, loan) != "running"):
            return None, [("no_option", ())]
        money = _amount_items([(f, getattr(loan, f)) for f in ("option_fee", "option_wage")])  # R75 (1)
        if money:
            return None, money
        date = blockmap.current_date(master)
        deal = option_deal(loan, p.next_deal, date)
        codes = deals.refusals(master, slave, a, b, p.b_digest, pair_busy(p), deal, enabled,
                               enabled_terms, loan)
        return deal, _refusal_items(codes, deal, loan, master, slave, a, b)
    except SyncError as e:
        return None, [("sync_error", (str(e),))]


_CLUB_CODES = ("club_entries_unknown", "table_full", "newcomer_has_rows")   # data[0]: a club token


def refusal_text(item: tuple[str, tuple], names: synctext.Names, a: int | None = None,
                 b: int | None = None) -> str:
    """The line of one (code, data) of `deal_refusals` / `option_refusals`; club A and club
    B (`a`, `b`) named by their registered names (R74 (6)), any other club by the block's."""
    code, data = item
    if code == "sync_error":
        return synctext.finding(gate.Finding("sync_error", gate.STOP, data), names)
    if code in _CLUB_CODES and data:
        club = {a: names.a, b: names.b}.get(data[0], data[0]) if data[0] is not None else None
        data = (club,) + tuple(data[1:])
    return synctext.deal_refusal(code, names, data)


def _arrivals_in_b(master: bytes, slave: bytes, b: int, written) -> list[tuple[str, deals.Deal, tuple]]:
    """R74 (1), the slave's delivery: for each `master_written` deal whose player arrives at
    club B (`sale_ab`, `loan_ab`, a swap's A player; his slot from B's list in the master,
    which holds the write), the reasons B's tables in the slave have no place for him
    (`usertables.missing_tables`, `rows_of`), judged as `deals.newcomer_details` judges a
    recording (a swap's B player removed first, on a copy). Read only."""
    out = []
    for d in sorted(written, key=lambda d: d.number):
        if d.kind not in (deals.SALE_AB, deals.LOAN_AB, deals.SWAP):
            continue
        slot = next((s for s, pid in clubs.squad(master, b) if pid == d.player), None)
        if slot is None:
            continue                       # the step's own stops tell it
        block = slave
        if d.kind == deals.SWAP and d.other_player is not None:
            leaver = next((s for s, pid in clubs.squad(slave, b) if pid == d.other_player), None)
            if leaver is not None:
                block = bytearray(slave)
                usertables.remove(block, leaver, d.other_player)
        missing = usertables.missing_tables(block, b)
        if L.SHORT_TABLE in missing:
            out.append(("table_full", d, (usertables.short_place(block, b)[0],)))
        elif missing:
            out.append(("table_full", d, ("table",)))
        if usertables.rows_of(block, slot, d.player):
            out.append(("newcomer_has_rows", d, (d.player,)))
    return out


def deal_table_stop(step: steps.Step | None, role: str, master: bytes, slave: bytes, all_deals,
                    a: int, b: int, names: synctext.Names) -> str:
    """R74 (1): right before a deal's write, the receiving club's tables in the world about
    to be written read again - club A's for the master's `steps.DEAL` step (the lowest
    `new` deal, `deals.newcomer_details` kept to club A), club B's for the slave's delivery
    (`_arrivals_in_b`). The first reason found is a plain stop (`deal_write_refusal`, the
    registered name, the way out); "" when none, or when the worlds cannot be read for it
    (the step's own `sync_error` is then the backstop)."""
    try:
        if step is not None and role == "master" and step.recipe == steps.DEAL:
            new = sorted((d for d in all_deals if d.state == "new"), key=lambda d: d.number)
            if not new:
                return ""
            deal = new[0]
            loan = deals.loan_of(deal, all_deals) if deal.kind == deals.OPTION else None
            found = [(c, deal, data) for c, club, data in deals.newcomer_details(master, slave, a, b, deal, loan)
                     if club == a]
            club = names.a
        elif step is not None and role == "slave" and step.recipe == steps.LOOP_SLAVE:
            written = [d for d in all_deals if d.state == "master_written"]
            if not written:
                return ""
            found = _arrivals_in_b(master, slave, b, written)
            club = names.b
        else:
            return ""
    except SyncError:
        return ""
    if not found:
        return ""
    code, deal, data = found[0]
    return synctext.deal_write_refusal(code, names, deal.number, club, (data[0],), role,
                                       deal.master_version)


def with_deal(p: pair.Pair, deal: deals.Deal) -> pair.Pair:
    """`p` with `deal` recorded (`new`) and the next number one higher."""
    return dataclasses.replace(p, deals=p.deals + (deal,), next_deal=max(p.next_deal, deal.number) + 1)


def deal_function(deal: deals.Deal, all_deals) -> str:
    """`deals.function_of` of `deal` (an option's loan from `all_deals`); its kind when it
    cannot be told."""
    try:
        loan = deals.loan_of(deal, all_deals) if deal.kind == deals.OPTION else None
        return deals.function_of(deal, loan)
    except SyncError:
        return deal.kind


def deal_line(deal: deals.Deal, all_deals, names: synctext.Names) -> str:
    return synctext.deal_line(deal.number, deal_function(deal, all_deals), deal.player, names)


def forget_items(p: pair.Pair) -> list[tuple]:
    """Part 14-4: (number, function, player, state) of every deal of `p`, by number - what
    «Dimentica gli affari» names (`synctext.forget_question`, `synctext.deal_forgotten`)."""
    return [(d.number, deal_function(d, p.deals), d.player, d.state)
            for d in sorted(p.deals, key=lambda d: d.number)]


def forgotten_lines(p: pair.Pair, names: synctext.Names) -> list[str]:
    """Part 14-4: one Registro line per deal of `p` forgotten (N32), by number."""
    return [synctext.deal_forgotten(*item, names) for item in forget_items(p)]


def deal_switch_stop(step: steps.Step | None, all_deals, names: synctext.Names,
                     enabled: frozenset[str], enabled_terms: frozenset[str]) -> str:
    """Ruling R42, the caller's switch: "" unless `step` is a master step of recipe
    `steps.DEAL` (the lowest-numbered `new` deal, `steps.master_step`) whose function is
    not in `enabled` (`deal_not_proven_step`) or which sets a term not in `enabled_terms`
    (`term_not_proven`). A deal step with no `new` deal, or whose function cannot be told,
    stops too (the technical line). The slave's step is never checked."""
    if step is None or step.recipe != steps.DEAL:
        return ""
    new = sorted((d for d in all_deals if d.state == "new"), key=lambda d: d.number)
    if not new:
        return synctext.finding(gate.Finding("sync_error", gate.STOP, ("deal step without a new deal",)),
                                names)
    deal = new[0]
    try:
        loan = deals.loan_of(deal, all_deals) if deal.kind == deals.OPTION else None
        function = deals.function_of(deal, loan)
    except SyncError as e:
        return synctext.finding(gate.Finding("sync_error", gate.STOP, (str(e),)), names)
    if function not in enabled:
        return synctext.deal_not_proven_step(deal.number, function, names)
    off = [t for t in deals.TERMS if t in deals.terms_of(deal) and t not in enabled_terms]
    if off:
        return synctext.deal_refusal("term_not_proven", names, (off[0],))
    return ""


def market_rows(step: steps.Step, live: bytes, role: str, all_deals, a: int, b: int
                ) -> list[tuple[int, tuple[int, int], tuple[int, int]]]:
    """Rulings R61 (4), R63 (6): the market rows of the user club's short table that the
    write of `step` over `live` overwrites (`usertables.overwritten_market_rows`, kinds read
    before the write): club A at the master's deal write, club B at the slave's delivery
    (a loop with `master_written` deals). [] for any other step."""
    if step.block is None:
        return []
    if role == "master" and step.recipe == steps.DEAL:
        return usertables.overwritten_market_rows(live, step.block, a)
    if (role == "slave" and step.recipe == steps.LOOP_SLAVE
            and any(d.state == "master_written" for d in all_deals)):
        return usertables.overwritten_market_rows(live, step.block, b)
    return []


def market_lines(rows, role: str, names: synctext.Names) -> list[str]:
    club = names.a if role == "master" else names.b
    return [synctext.market_row_overwritten(club, old[1], new[1], names) for _i, old, new in rows]


def verified_deals(p: pair.Pair, pend: pair.Pending, master: bytes | None, slave: bytes | None
                   ) -> tuple[tuple[deals.Deal, ...], list[tuple[str, deals.Deal]]]:
    """Ruling R39: the pair's deals once `pend` is verified, and the events to tell, as
    (code, deal). Recipe `steps.DEAL`: the lowest-numbered `new` deal `master_written`
    with the pending's version and digest (R68); recipe `steps.LOOP_SLAVE` with
    `master_written` deals: every one `done` with the pending's version, and the loan of
    each option among them `exercised`; then, on every verified check with both worlds
    known (`master`, `slave`: the live block and the other world's photograph of its
    current save file; None: not known, no change), every `done` loan whose
    `deals.loan_state` is "ended" `ended`. Raises SyncError (no `new` deal for a deal
    write; an option's loan not `done`)."""
    old = p.deals
    now = old
    if pend.recipe == steps.DEAL:
        now = deals.with_master_written(now, pend.version, pend.b_digest)
    elif pend.recipe == steps.LOOP_SLAVE and any(d.state == "master_written" for d in now):
        now = deals.with_delivered(now, pend.version)
    if master is not None and slave is not None:
        now = deals.with_ended(now, master, slave)
    before = {d.number: d for d in old}
    events = []
    for d in now:
        was = before.get(d.number)
        if was is None or was.state == d.state:
            continue
        code = {"master_written": "deal_master_written", "done": "deal_done",
                "exercised": "deal_exercised", "ended": "deal_ended"}.get(d.state)
        if code is not None:
            events.append((code, d))
    return now, events


def event_lines(events, names: synctext.Names, a: int, b: int) -> list[str]:
    """The Registro lines of `verified_deals`' events: an exercised loan names the club
    the player stays at (the borrower), an ended one the club he is back at (the owner)."""
    out = []
    for code, d in events:
        club = None
        if d.kind in deals.LOANS:
            owner, borrower = (a, b) if d.kind == deals.LOAN_AB else (b, a)
            club = borrower if code == "deal_exercised" else owner
        out.append(synctext.deal_event(code, d.number, d.player,
                                       names, names.a if club == a else names.b if club == b else None))
    return out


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
        # R76 (m-8): a coppia.json.rotto a restore or a registration could not rename yet
        self.rotto_left = False
        if reset:                  # an old pair file: its squad digest was dropped
            self.notice = synctext.DIGEST_RESET.format(b=self._names().b)
        # F-6 (ruling R82): `foreign`, the hold of a pair made for other settings ("" when it
        # is not): it holds as `broken` does (every switch, every write, every deal) and also
        # the view, the click, the check of a pending write, the birth and the restores, until
        # the settings match again or the pair is ended on purpose (`forget`). `adopted`: the
        # Registro line of a pair file of before F-6 that took the settings at this start
        self.foreign = ""
        lines = self._bind()                # a save that failed is the F-5 stop (`unsaved`)
        self.adopted = lines[0] if lines else ""
        self._fill_base_date()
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

    # -- the settings the pair was made for (F-6, ruling R82) -----------------------
    def _bind(self) -> list[str]:
        """The pair against the settings now (`bind_check`): a difference holds it
        (`foreign`, `broken`, `hold`, the start's `notice`), a hold no longer found ends;
        a pair file of before F-6 takes the settings once, saved now (`_set_pair`; a file
        that cannot be written is the F-5 stop). The lines to log: the adoption's, and the
        stop of a save that failed. Nothing while the pair file is set aside or not
        readable (the pair is not known)."""
        if self.unreadable or (self.broken and not self.foreign):
            return []
        p, adopted, hold = bind_check(self.pair, self.cfg, self._pair_dir())
        held, self.foreign = self.foreign, hold
        if hold:
            self.broken, self.hold, self.notice = True, hold, hold
            return []
        if held:                                   # the settings match again
            self.broken, self.hold, self.notice = False, "", ""
        if not adopted:
            self.pair = p
            return []
        try:
            self._set_pair(p)
        except Exception as e:
            return [adopted, self.unsaved or synctext.pair_not_saved(e)]
        return [adopted]

    def _pair_dir(self) -> str:
        """DualML's own folder as the pair file's mark records it (ruling R91): the folder of
        coppia.json."""
        return os.path.dirname(os.path.abspath(self.pair_path))

    def prova_banner(self) -> tuple[str, str]:
        """The "coppia di prova" marker as the window shows it (memory only, nothing read):
        ("valid", `synctext.prova_pair_text`) for a test pair whose mark fits; ("held", the banner)
        for a marked pair held for other settings (`foreign`, an F-6-only hold included):
        TEST_PAIR_HELD_ELSEWHERE_BANNER when its mark was made for another DualML folder, else
        TEST_PAIR_HELD_SETTINGS_BANNER (the full text is the hold's, in the Registro); ("", "")
        for a pair not marked or not known (set aside, not readable)."""
        if self.unreadable or (self.broken and not self.foreign):
            return "", ""
        mark = self.pair.prova_mark
        if mark is None:
            return "", ""
        if self.foreign:
            elsewhere = "dualml_folder" in pair.prova_differences(self.pair, self.cfg, self._pair_dir())
            return "held", (synctext.TEST_PAIR_HELD_ELSEWHERE_BANNER if elsewhere
                            else synctext.TEST_PAIR_HELD_SETTINGS_BANNER)
        return "valid", synctext.prova_pair_text(mark, self.pair.binding)

    def _bound(self, p: pair.Pair) -> pair.Pair:
        """`p` with the settings' binding when it has none and holds something (a pair
        that starts now: its first save carries them)."""
        if p.binding is None and p != pair.Pair() and _registered(self.cfg):
            return dataclasses.replace(p, binding=pair.binding_of(self.cfg))
        return p

    def _pair_club_name(self, role: str) -> str:
        p, b, w = self.pair, self.pair.binding, self._world(role)
        name = (b.master_name if role == "master" else b.slave_name) if b is not None else ""
        token = p.a if role == "master" else p.b
        if not name and w.club_name and (token is None or token == w.club_token):
            name = w.club_name
        return name or synctext.UNKNOWN_CLUB

    def pair_club_names(self) -> tuple[str, str]:
        """The names of the pair's two clubs (master, slave), for the window's texts."""
        return self._pair_club_name("master"), self._pair_club_name("slave")

    def keeps_pair(self, role: str, token: int) -> bool:
        """F-6 (R82 (3)): registering club `token` as `role` gives the pair back its own club
        (a known pair, not empty, whose club for that role is `token`): the pair is not
        forgotten, even when another club registered there is replaced."""
        if self.unreadable or (self.broken and not self.foreign) or self.pair == pair.Pair():
            return False
        p, b = self.pair, self.pair.binding
        own = p.a if role == "master" else p.b
        if own is None and b is not None:
            own = b.master_club if role == "master" else b.slave_club
        return own is not None and own == token

    def registration_question(self, role: str, token: int, name: str) -> str:
        """F-6 (ruling R82 (3)): "" when registering club `token` (`name`) as `role` leaves
        the pair as it is - no pair, a pair not known (set aside or not readable: those
        holds have their own way out), or the pair's own club for that role while the pair
        differs from the settings in nothing else than the clubs; else the question that
        ends the pair (`synctext.register_ends_pair`), which the window asks before the
        settings change and answers by `forget`."""
        if self.unreadable or (self.broken and not self.foreign):
            return ""
        p, b = self.pair, self.pair.binding
        if p == pair.Pair():
            return ""
        own = p.a if role == "master" else p.b
        if own is None and b is not None:
            own = b.master_club if role == "master" else b.slave_club
        if own is None and b is None:
            own = self._world(role).club_token      # a birth of before F-6: the settings' clubs
            if own is None:
                return ""
        if token == own and not set(pair.binding_differences(p, self.cfg)) - {"clubs"}:
            return ""
        m, s = (b.master_slot, b.slave_slot) if b is not None else (self.cfg.master.slot,
                                                                     self.cfg.slave.slot)
        a_name, b_name = self.pair_club_names()
        return synctext.register_ends_pair(a_name, m, b_name, s, name, role)

    # -- changes of the pair ---------------------------------------------------
    def _set_pair(self, p: pair.Pair) -> None:
        """Every change is saved at once. F-5 (ruling R72): the pair in memory is the
        one decided even when its file cannot be written (OSError; `fileio.Busy` once
        the retries are spent), so a stop decided is never lost: `unsaved` then holds
        the line that says so, `view` shows it as the stop, every action refuses with
        it and first tries to write the file again (`retry_save`). The error is raised
        again for the caller's line."""
        p = self._bound(p)                     # F-6: a pair that starts now carries its settings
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
        its close; every action calls it first. A coppia.json.rotto left by a restore or
        a registration (R76 m-8) is renamed again first, quietly."""
        if self.rotto_left and not self.unsaved:
            self._clear_broken()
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
        if isinstance(e, _ReadFailed) and isinstance(e.__cause__, fileio.Unreadable):
            e = e.__cause__                  # a photograph held (F-5, R76 m-2)
        if isinstance(e, (fileio.Busy, fileio.Unreadable)):
            return synctext.file_busy(e, synctext.AGAIN_WINDOW)
        return self._error(str(e) or type(e).__name__)

    def set_config(self, cfg: config.Config) -> list[str]:
        """New settings (a registration): the pair checked against them again (`_bind`,
        F-6); the lines to log (a pair file of before F-6 adopted now)."""
        self.cfg = cfg
        self._key = None
        return self._bind()

    def forget(self) -> list[str]:
        """The registration changed: nothing about the old pair holds. The lines to log
        (a coppia.json.rotto that could not be renamed: `_clear_broken`)."""
        self._settle = self._birth_written = None
        self._set_pair(pair.forget(self.pair))
        lines = self._clear_broken()           # after the save: a crash between keeps the hold
        self._end_hold()
        return lines

    def _clear_broken(self) -> list[str]:
        """`pair.clear_broken` once the pair file is written. R76 (m-8): a coppia.json.rotto
        another program still holds is not a pair file not written: the line names it
        (ROTTO_NOT_RENAMED) and the rename is tried again at every action (`retry_save`)."""
        try:
            pair.clear_broken(self.pair_path)
        except OSError:
            self.rotto_left = True
            return [synctext.ROTTO_NOT_RENAMED]
        self.rotto_left = False
        return []

    def restore_check(self, version: int | None, role: str | None = None) -> str:
        """Step 0 of the restore rule (rulings R41, R54, R71 (4)), before any file is
        touched: "" when the restore of copy `version` may go on, else the line that
        refuses it. `role`: the world a «Recupera slot» restores ("master" / "slave"),
        None for «Ripristina» (both slots). In order: a pair file not written (F-5); a pair
        made for other settings (F-6, `foreign`); a born pair of before F-6 with a club not
        registered (R84 (m-4), RESTORE_NOT_BOUND); a «Recupera slot» of a copy made up to a
        «Dimentica gli affari» (R87, `pair.forget_refusal`); a restore of the master's slot alone
        across a deal's master write (`pair.restore_refusal`, `RECOVER_DEAL_REFUSED`); a dry run of
        `pair.after_restore` on the pair in memory that raises (an orphan option, a bad
        role): the technical line. Changes nothing."""
        unsaved = self.retry_save()
        if unsaved:
            return unsaved
        if self.foreign:                    # F-6: made for other settings, no restore over it
            return self.foreign
        if self.pair.born and self.pair.binding is None and not _registered(self.cfg):
            # R84 (m-4): a pair file of before F-6 does not say its slots until it takes the
            # registered settings: no restore that would move its bases and marks before that
            return synctext.RESTORE_NOT_BOUND
        refused = pair.forget_refusal(self.pair, version, role)
        if refused:                         # R87: one slot of a copy made before a forget
            try:                            # SHOULD-1: never the way back into the hold
                whole = pair.after_restore(self.pair, version, newest_backup(self.backups)
                                           ).blocked != pair.DEALS_UNKNOWN
            except Exception:
                whole = False
            return synctext.recover_forgotten_refused(version, refused, pair.last_forget_copy(self.pair),
                                                      whole)
        refused = pair.restore_refusal(self.pair, version, role)
        if refused:
            return synctext.recover_deal_refused(version, refused)
        refused = pair.timeline_refusal(self.pair, version, role)
        if refused:                         # R76 (B-I-1): one slot of another timeline
            return synctext.recover_timeline_refused(version, refused)
        try:
            pair.after_restore(self.pair, version, newest_backup(self.backups),
                               partial=role is not None, role=role)
        except Exception as e:
            return self._error(str(e) or type(e).__name__)
        return ""

    def restored(self, version: int | None = None, partial: bool = False,
                 role: str | None = None) -> list[str]:
        """A restore of backup `version` (None: not known) succeeded; `partial`: only
        one slot was restored («Recupera slot»), `role` the world it restored (None: not
        known, which `pair.after_restore` judges an unknown copy for the deals). The base
        and the deals follow it (`pair.after_restore`, with the newest backup listed now);
        the Registro lines of the deals (`pair.restore_report`) are returned. The files
        have moved: when `after_restore` still raises (`restore_check` ran before), the
        pair is held `deals_unknown` with no base and no digest, never left describing
        the worlds before the restore (R71 (4)); its line is returned. A pair file that
        could not be read at the start (`unreadable`): OSError, nothing written (the pair
        in memory is not the one on disk; the window refuses the restore before)."""
        if self.unreadable or self.foreign:
            raise OSError(self.hold)
        self._settle = self._birth_written = None
        old = self.pair
        names = self._names()
        listed = backup_numbers(self.backups)
        # R76 (B-I-1): the restore's "prima del ripristino" copy, as the store made it (no
        # listing needed), else the newest listed (the files were already saved)
        safety = getattr(self.backups, "last_safety_version", None)
        newest = max((n for n in (max(listed) if listed else None, safety)
                      if isinstance(n, int) and not isinstance(n, bool)), default=None)
        try:
            # R79 (5): the listing raised and no safety copy: the newest copy is not known,
            # the restore is judged unknown (a hold when deals remain)
            new = pair.after_restore(old, version, newest, partial=partial, role=role,
                                     listed=listed, sure=not (listed is None and safety is None))
            lines = [synctext.restore_line(code, number, version, names)
                     for code, number in pair.restore_report(old, new, version)]
        except Exception:
            if not old.deals:              # R74 (4): no deal to hold for (a caller's bug)
                raise
            numbers = tuple(d.number for d in old.deals)
            new = pair.Pair(a=old.a, b=old.b, born=old.born, born_on=old.born_on,
                            birth_stage=old.birth_stage if old.born else "",
                            born_version=old.born_version, deals=old.deals, next_deal=old.next_deal,
                            restores=old.restores, blocked=pair.DEALS_UNKNOWN,
                            blocked_detail=encode_detail(numbers, version), binding=old.binding,
                            prova_mark=old.prova_mark)
            lines = [synctext.blocked(pair.DEALS_UNKNOWN, names, numbers, version)]
        self._set_pair(new)
        lines += self._clear_broken()          # after the save: a crash between keeps the hold
        self._end_hold()
        return lines

    def _end_hold(self) -> None:
        self.broken = self.unreadable = False
        self.hold = self.notice = self.foreign = ""

    # -- the deals between the two clubs (Task 14-2) -------------------------------------
    def _deal_worlds(self, status, current: dict[str, str | None]
                     ) -> tuple[bytes, bytes, synctext.Names] | str:
        """(the live master, the slave's photograph of its save file in `current`, the
        names) for a deal action, or the line that refuses it, the first that applies: the
        pair file not written (F-5, `retry_save`); a pair file held or not readable; a pair
        not born; a stopped pair - the hold of an unknown restore (`deals_unknown`, R53) or
        any other stop - by the stop's own text (m-5: not «prima «Esegui passaggio»», which
        only shows the stop again); the master not loaded; the slave's photograph not of its
        save file now. Fresh reads."""
        unsaved = self.retry_save()
        if unsaved:
            return unsaved
        if self.broken:
            return self.hold
        p = self.pair
        if not p.born or p.a is None or p.b is None:
            return self._error("pair not born")
        if p.blocked:
            return self._blocked_text()
        needs_master = synctext.DEAL_NEEDS_MASTER.format(slot=self.cfg.master.slot)
        if _loaded_role(status) != "master":
            return needs_master
        try:
            live = self._read_live()
            if config.role_of(self.cfg, blockmap.user_club_token(live)) != "master":
                return needs_master
            photo = self._photograph("slave", current.get("slave"))
        except Exception as e:
            return self._failed(e)
        if photo is None:
            return self._no_snapshot("slave")
        return live, photo, self._names(live)

    def deal_choices(self, status) -> dict[str, list[tuple[int, str]]]:
        """(player id, name) of A's and B's squads in the live master (plan L605); empty
        lists when the master is not loaded or cannot be read."""
        p = self.pair
        try:
            if _loaded_role(status) != "master" or p.a is None or p.b is None:
                raise ValueError("no master")
            return deal_choices(self._read_live(), p.a, p.b)
        except Exception:
            return {"a": [], "b": []}

    def option_end_preview(self, form: DealForm, status) -> datetime.date | None:
        """The contract end the form's option would write (plan L607; `OPTION_END_SHOWN`),
        from the live master's date; None when not known."""
        try:
            if _loaded_role(status) != "master":
                return None
            return option_end_preview(form, self._read_live())
        except Exception:
            return None

    def deal_check(self, form: DealForm, status, current: dict[str, str | None]) -> list[str]:
        """The lines against recording `form` now (plan L606, R42, R51, R60, R64 OPEN-9):
        [] when it may be recorded. The window's switches (`proven.DEAL_KINDS`,
        `proven.DEAL_TERMS`). Writes nothing."""
        found = self._deal_worlds(status, current)
        if isinstance(found, str):
            return [found]
        master, slave, names = found
        p = self.pair
        return [refusal_text(item, names, p.a, p.b) for item in deal_refusals(
            form, master, slave, p, p.a, p.b, proven.DEAL_KINDS, proven.DEAL_TERMS)]

    def record_deal(self, form: DealForm, status, current: dict[str, str | None]) -> tuple[str, list[str]]:
        """Plan L608: `form` checked again (`deal_check`'s refusals), the `Deal` built
        (`deal_of`: rows from the world each player leaves) and recorded `new` with the
        next number (`_set_pair`). ("ok", [DEAL_RECORDED, the deal's line]) or ("failed",
        the lines); nothing recorded on a refusal."""
        found = self._deal_worlds(status, current)
        if isinstance(found, str):
            return FAILED, [found]
        master, slave, names = found
        p = self.pair
        refused = deal_refusals(form, master, slave, p, p.a, p.b, proven.DEAL_KINDS, proven.DEAL_TERMS)
        if refused:
            return FAILED, [refusal_text(item, names, p.a, p.b) for item in refused]
        try:
            deal = deal_of(form, master, slave, p.a, p.b, p.next_deal)
        except SyncError as e:
            return FAILED, [refusal_text(("sync_error", (str(e),)), names)]
        try:
            self._set_pair(with_deal(p, deal))
        except Exception as e:
            return FAILED, [self._failed(e)]
        return OK, [synctext.DEAL_RECORDED, deal_line(deal, self.pair.deals, names)]

    def record_option(self, number: int, status, current: dict[str, str | None]) -> tuple[str, list[str]]:
        """Plan L609, R51: the exercise of the buy option of the `done` loan `number`
        (`option_refusals`, the window's switches), recorded `new`. As `record_deal`."""
        found = self._deal_worlds(status, current)
        if isinstance(found, str):
            return FAILED, [found]
        master, slave, names = found
        p = self.pair
        deal, refused = option_refusals(number, master, slave, p, p.a, p.b, proven.DEAL_KINDS,
                                        proven.DEAL_TERMS)
        if refused or deal is None:
            return FAILED, [refusal_text(item, names, p.a, p.b) for item in refused]
        try:
            self._set_pair(with_deal(p, deal))
        except Exception as e:
            return FAILED, [self._failed(e)]
        return OK, [synctext.DEAL_RECORDED, deal_line(deal, self.pair.deals, names)]

    def cancel_deal(self, number: int) -> tuple[str, list[str]]:
        """«Annulla l'affare» (R43 part 2): a `new` deal, with no pending write
        (`cancel_pending`), removed and its number retired (`pair.cancel_deal`;
        `cancel_not_new`, `cancel_unknown`). Works with every switch off."""
        unsaved = self.retry_save()
        if unsaved:
            return FAILED, [unsaved]
        if self.broken:
            return FAILED, [self.hold]
        p = self.pair
        if p.blocked == pair.DEALS_UNKNOWN:
            return FAILED, [self._blocked_text()]
        if p.pending is not None:
            return FAILED, [synctext.cancel_refusal("cancel_pending", number)]
        try:
            new = pair.cancel_deal(p, number)
        except ValueError as e:
            code = str(e)
            if code in ("cancel_not_new", "cancel_unknown"):
                return FAILED, [synctext.cancel_refusal(code, number)]
            return FAILED, [self._error(code)]
        try:
            self._set_pair(new)
        except Exception as e:
            return FAILED, [self._failed(e)]
        return OK, [synctext.deal_event("deal_cancelled", number, None, self._names())]

    # -- «Dimentica gli affari» (Part 14-4; OPEN-2, the owner's decision of 05/12, option 1) ----
    def forget_offered(self) -> bool:
        """Whether the window shows «Dimentica gli affari»: the pair is held by an unknown restore
        (`deals_unknown`, R53), known (not set aside, not unreadable), made for these settings
        (F-6: not `foreign`) and written (F-5: no `unsaved`). Memory only: writes nothing."""
        return (not self.unsaved and not self.foreign and not self.broken and not self.unreadable
                and self.pair.blocked == pair.DEALS_UNKNOWN)

    def _forget_refusal(self) -> str:
        """The line that refuses «Dimentica gli affari» now, "" when it may run, the first that
        applies: the pair file not written (F-5, `retry_save`); a pair made for other settings
        (F-6, `foreign`: nothing may change, R86); a pair file set aside or not readable (its
        hold); a pair not held `deals_unknown` - no stop, another stop, already forgotten
        (FORGET_NOT_HELD)."""
        unsaved = self.retry_save()
        if unsaved:
            return unsaved
        if self.foreign:
            return self.foreign
        if self.broken or self.unreadable:
            return self.hold or synctext.PAIR_BROKEN
        if self.pair.blocked != pair.DEALS_UNKNOWN:
            return synctext.FORGET_NOT_HELD
        return ""

    def _forget_names(self) -> synctext.Names:
        """The names of the forget's texts: the players' from a photograph of either world (the
        game is not read: it may be closed during the hold), else the registered clubs and the
        players' numbers."""
        for role in config.ROLES:
            try:
                found = self.snaps.load(role)
                if found is not None:
                    return self._names(found[0])
            except Exception:
                continue
        return self._names()

    def forget_question(self) -> tuple[bool, str]:
        """(True, the question naming every deal, `synctext.forget_question`) when «Dimentica gli
        affari» may run now; (False, the line that refuses it) otherwise. Changes nothing (but the
        F-5 retry of a pair file not written)."""
        line = self._forget_refusal()
        if line:
            return False, line
        names = self._forget_names()
        return True, synctext.forget_question(forget_items(self.pair), names)

    def forget_deals(self) -> tuple[str, list[str]]:
        """«Dimentica gli affari», after the user's yes: the deals go from the pair file only
        (`pair.forget_deals`, remembered by the newest copy listed), the hold ends; the saves, the
        stores, the photographs and the copies are not touched. ("ok", one `deal_forgotten` line
        per deal) - the lines are made before the write, so nothing but returning follows it; or
        ("failed", the line): `_forget_refusal`'s; the copies not listed now (FORGET_NO_LIST); the
        pair file not written (FORGET_NOT_WRITTEN: the hold stays, in memory as in the file - it
        ends only once coppia.json says so, so no F-5 stop is left)."""
        line = self._forget_refusal()
        if line:
            return FAILED, [line]
        listed = backup_numbers(self.backups)
        if listed is None:
            return FAILED, [synctext.FORGET_NO_LIST.format(again=synctext.AGAIN_WINDOW)]
        old = self.pair
        lines = forgotten_lines(old, self._forget_names())
        new = pair.forget_deals(old, max(listed, default=None), listed)
        try:
            self._set_pair(new)
        except Exception as e:
            self.pair, self.unsaved, self._key = old, "", None
            return FAILED, [synctext.forget_not_written(e, synctext.AGAIN_WINDOW)]
        return OK, lines

    def deal_form_refusals(self, status, current: dict[str, str | None]) -> list[str]:
        """Task 14-3 (R64 OPEN-11): the lines that take the place of the window's new-deal
        form, [] when the form is shown: the line that refuses any deal action now
        (`_deal_worlds`), else the reasons against any deal (`deals.common_refusals`, with
        R51's `pair_busy`), through `refusal_text`. A SyncError is one `sync_error` line
        (R60). Reads the game; writes nothing."""
        found = self._deal_worlds(status, current)
        if isinstance(found, str):
            return [found]
        master, slave, names = found
        p = self.pair
        try:
            items = [(code, ()) for code in deals.common_refusals(master, slave, p.a, p.b, p.b_digest,
                                                                  pair_busy(p))]
        except SyncError as e:
            items = [("sync_error", (str(e),))]
        return [refusal_text(item, names, p.a, p.b) for item in items]

    def option_check(self, number: int, status, current: dict[str, str | None]) -> list[str]:
        """Task 14-3 (R51): the lines against «Esercita il riscatto» on the loan `number`
        now, [] when `record_option` would record it: `_deal_worlds`' line, else
        `option_refusals` with the window's switches. Reads the game; writes nothing."""
        found = self._deal_worlds(status, current)
        if isinstance(found, str):
            return [found]
        master, slave, names = found
        p = self.pair
        deal, refused = option_refusals(number, master, slave, p, p.a, p.b, proven.DEAL_KINDS,
                                        proven.DEAL_TERMS)
        if deal is None and not refused:   # fail closed: no option deal is never a "go"
            refused = [("no_option", ())]
        return [refusal_text(item, names, p.a, p.b) for item in refused]

    # -- read side -------------------------------------------------------------
    def _world(self, role: str) -> config.World:
        return self.cfg.master if role == "master" else self.cfg.slave

    def _names(self, block: bytes | None = None) -> synctext.Names:
        a, b = self.cfg.master, self.cfg.slave
        clubs = {t: c.name for t, c in blockmap.clubs(block).items()} if block is not None else {}
        players = synctext.player_names(block) if block is not None else {}
        # R87: the players of the deals forgotten, for the text of a stop on one of them
        return synctext.Names(a.club_name or "slot %d" % a.slot, b.club_name or "slot %d" % b.slot,
                              clubs, players, pair.forgotten_players(self.pair))

    def _base(self) -> bytes | None:
        """The base of the pair, None when the pair has none or its file is gone or
        damaged (the master AI's moves then stop `ai_move_no_base`)."""
        sha = self.pair.base_sha256
        if sha is None or self.base is None:
            return None
        return self.base.load(sha)

    def _fill_base_date(self) -> None:
        """T12 review S1: a pair file with a base and no `base_date` (written before the field) takes
        the date of its base block, when the base can be read now; saved at once. Quiet on failure
        (the base block's own date is read at every use while it exists)."""
        p = self.pair
        if self.broken or self.unreadable or self.foreign or not p.born or p.base_date is not None:
            return
        kept = self.unsaved
        try:
            block = self._base()
            date = blockmap.current_date(block) if block is not None else None
            if date is not None:
                self._set_pair(dataclasses.replace(p, base_date=date))
        except Exception:
            # T12 re-check minor 1: quiet on failure: the date stays in memory (`_set_pair` decided it)
            # and a file that could not be written for this alone is no «non salvata» stop
            self.unsaved = kept

    def _known(self, base: bytes | None) -> dict:
        """T12 review S1: what the pair knows about the season, for the turn rule and the steps:
        the date of the base (its block's, else the one kept in the pair file) and the birth date."""
        return {"base_date": blockmap.current_date(base) if base is not None else self.pair.base_date,
                "born_on": self.pair.born_on}

    def _master_kw(self, base: bytes | None) -> dict:
        """`_known` and, for the master's step, T14's `after_change` (`Pair.base_after_change`)."""
        return {**self._known(base), "after_change": self.pair.base_after_change}

    def _season_reason(self, master: bytes, slave: bytes, base: bytes | None) -> str:
        """T14: the reason of the season-change move the two worlds are in now (`giro.season_move`
        rows 3c and 3f with `proven.SEASON_CHANGE`), "" for none, a blocked one, or any other row.
        The write recomputes it from fresh blocks, as it recomputes the step."""
        p = self.pair
        m = giro.season_move(master, slave, p.a, p.b, base, season_change=proven.SEASON_CHANGE,
                             b_digest=p.b_digest, **self._known(base))
        return m.reason if m is not None and not m.blocked else ""

    def _season_step(self, reason: str, loaded: str, master: bytes, slave: bytes,
                     current: dict[str, str | None], base: bytes | None) -> steps.Step:
        """T14: the step of a season move (`SEASON_STEP_ROLE`), on the two worlds as given: the
        master's carry, the slave's season step (the master's region photograph of its save file
        in `current`; the slave's region: the live one when the slave is loaded, else its
        photograph), the master leg. A region that cannot be found gives None to the step, which
        stops `season_no_tables`."""
        p = self.pair
        if reason == "season_carry":
            return steps.season_carry_step(master, slave, p.a, p.b, base, p.deals)
        if reason == "season_master_league":
            return steps.season_master_step(master, slave, p.a, p.b)
        found = self.mon.read_region() if loaded == "slave" else None
        sreg = found[1] if found is not None else (
            None if loaded == "slave" else master_region(self.snaps, current.get("slave"), "slave"))
        return steps.season_step(master, slave, p.a, p.b, base, master_region(self.snaps, current.get("master")),
                                 sreg, p.deals)

    def _season_preflight(self, move: giro.Move, loaded: str, master: bytes, slave: bytes,
                          names: synctext.Names, base: bytes | None,
                          current: dict[str, str | None]) -> Preflight:
        """T14: the stages of a season move. The world of its step loaded: WRITE, then (the
        transplant, with `proven.TABLE_COPY` and the master's tables photographed) TABLES, RELOAD,
        VERIFY; the other world loaded: SWITCH first, the step predicted on the photographs."""
        role = SEASON_STEP_ROLE[move.reason]
        step = self._season_step(move.reason, loaded, master, slave, current, base)
        stop = _step_stop(step, names)
        if stop:
            return Preflight((), stop=stop)
        if step.block is None:
            if loaded == role:
                return Preflight(())
            return Preflight((), stop=self._error("il passaggio «%s» non ha niente da scrivere" % move.reason))
        tables, notes = False, ()
        if move.reason == "season_transplant" and proven.TABLE_COPY:
            tables = self._master_tables_photographed()
            if not tables:
                notes = (synctext.finding(gate.Finding("tables_no_photo", gate.NOTE), names),)
        asks = [f for f in step.verdict.findings if f.kind == gate.ASK]
        plan = (syncchain.plan(loaded, loaded, True, False, tables) if loaded == role
                else syncchain.plan(loaded, role, False, tables, False))
        return Preflight(plan, question=synctext.question(asks, names) if asks else "",
                         accepted=frozenset(f.code for f in asks), notes=notes)

    def _sync_copy(self, move: giro.Move, base: bytes | None) -> int | None:
        """T12 review S4: the copy number the restore stops of the season name (`season_sync_copy`)."""
        if move.blocked not in SYNC_COPY_STOPS:
            return None
        return season_sync_copy(self.pair, self._known(base)["base_date"], self.backups)

    def _new_base(self, p: pair.Pair, pend: pair.Pending, written: bytes) -> pair.Pair:
        """`p` once `pend` is verified: a slave write of recipe "loop_slave",
        "birth_slave" or (T14) "season_slave" makes its written block the base, recorded with the
        pending's backup version (saved in the base store, which may raise); the season write's
        base is marked `base_after_change`; any other write keeps the pair's."""
        if pend.recipe not in (steps.LOOP_SLAVE, BIRTH_SLAVE, steps.SEASON_SLAVE):
            return p
        # Task 18: `base_after_change` is True when both legs are verified: a same-league pair has
        # one leg (the season write); a different-league pair's master leg sets it (`do_verify`)
        after = (pend.recipe == steps.SEASON_SLAVE and p.a is not None and p.b is not None
                 and matches.league_of(written, p.a) == matches.league_of(written, p.b))
        return with_new_base(p, self.base, written, pend.version, self.backups, after_change=after)

    def _unreadable(self, detail: str) -> advisor.SyncView:
        return advisor.SyncView(blocked=synctext.blocked("unreadable", self._names(), (detail,)))

    def _not_read(self, e: BaseException) -> str:
        """The stop of a read that failed now (never cached): a file of DualML another
        program holds (`fileio.Unreadable`, also as the cause of `_ReadFailed`: a photograph,
        a base, a written block) is the plain FILE_UNREADABLE (F-5, R76 m-2/m-3); else the
        `unreadable` sentence with the detail."""
        cause = e if isinstance(e, fileio.Unreadable) else e.__cause__
        if isinstance(cause, fileio.Unreadable):
            return synctext.file_busy(cause, synctext.AGAIN_WINDOW)
        return synctext.blocked("unreadable", self._names(), (str(e) or type(e).__name__,))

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

    def view_key(self):
        """F-3 (R90 (a)): the key `view()` cached its last view on, None when there is none
        (the window keeps a refused press's button off while this key is unchanged)."""
        return self._key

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
        if self.foreign:                  # F-6: made for other settings, born or not
            return advisor.SyncView(blocked=self.foreign)
        p = self.pair
        if not p.born:
            # stage 25 F-3 (R90 (a)): a key for the pair not born too (nothing read), so that a
            # refused birth keeps its button off until a save, a load, an advance or a restore
            self._key = ("not_born", getattr(status, "state", None), getattr(status, "role", None),
                         getattr(status, "date", None), current.get("master"),
                         current.get("slave"), p)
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
        except (_ReadFailed, fileio.Unreadable) as e:
            # F-5 (R76 m-3): a file held for a moment (a photograph, the base) is a stop of
            # now, not cached: the next check reads it again
            self.record_time("compute", self.clock() - t0)
            return advisor.SyncView(blocked=self._not_read(e))
        except Exception as e:
            out = self._unreadable(str(e) or type(e).__name__)
        self.record_time("compute", self.clock() - t0)
        self._key, self._view = key, out
        return out

    def photo_current(self, role: str, sha: str | None) -> bool:
        """Stage 25 F-1: whether `role`'s photograph belongs to the save file `sha` (the
        file in its slot now). Its record only: no block is unpacked. False on any error."""
        try:
            info = self.snaps.info(role)
        except Exception:
            return False
        return info is not None and sha is not None and info.save_sha256 == sha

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
        base = self._base()                # F-3: the turn rule counts the AI moves with it
        move = giro.next_move(master, slave, p.a, p.b, p.b_digest, pending_deals=p.deals, base=base,
                              **self._known(base))
        # Task 14-3: the turn rule's warning (a buy option due) goes with whatever the view is;
        # F-3: the early warnings of the permanent stops after a clash (`giro.ahead`) with it
        warning = "\n".join(t for t in [synctext.warning(move, names)] + synctext.ahead(move, names) if t)
        if move.blocked:
            return advisor.SyncView(world=move.world,
                                    blocked=synctext.blocked(move.blocked, names, move.data, None,
                                                             self._sync_copy(move, base)),
                                    warning=warning)
        # the step of the loaded world: the master's always (it runs on arrival and
        # before leaving), the slave's only while the slave is the world to be in
        step = None
        season_role = SEASON_STEP_ROLE.get(move.reason)
        if season_role is not None:                  # T14: the season step, in its own world only
            if loaded == season_role:
                step = self._season_step(move.reason, loaded, master, slave, current, base)
        elif loaded == "master":
            step = steps.master_step(master, slave, p.a, p.b, base, pending_deals=p.deals, **self._master_kw(base))
        elif loaded == "slave" and move.world == "slave":
            step = steps.slave_step(master, slave, p.a, p.b, p.b_digest, base, pending_deals=p.deals,
                                       **self._known(base))
            if _stale_digest_only(step):
                step = None
        # ruling R42: a deal the window may not write is a stop before any other; R74 (1)
        stop = (self._deal_stop(step, loaded, master, slave, names) if loaded is not None else "") \
            or _step_stop(step, names)
        if stop:
            return advisor.SyncView(world=move.world, blocked=stop, warning=warning)
        # F-4 (D6): a jump the loaded slave's step writes comes before B's match
        jump = (synctext.jump_dates(step.verdict.findings)
                if loaded == "slave" and step is not None and step.block is not None else None)
        # R76: a step that writes nothing says why (the slave lives the day F alone first)
        # m1: the `ai_moves_meet` sentence already says the moves waiting and the date the master
        # must not pass, which is all text 160 says: not told twice
        said = ("ai_moves_waiting",) if move.reason == "ai_moves_meet" else ()
        if move.reason in ("b_market_meet", "b_market_carry"):
            said += ("b_market_waiting",)    # M6 D1: the reason says it already
        notes = told_notes(step, names, tuple(c for c in VIEW_NOTES if c not in said))
        if step is not None and step.block is not None and step.verdict.kind != gate.STOP:
            # F-3 text 160 (controller's ruling of 09/12): the master behind with moves waiting
            # is said whatever the master's step writes (the view only)
            notes += [synctext.finding(f, names) for f in step.verdict.findings
                      if f.kind == gate.NOTE and f.code in ALWAYS_VIEW_NOTES and f.code not in said]
        text = " ".join([synctext.reason(move, names, jump, blockmap.current_date(master))] + notes)
        text = synctext.with_sacking_advice(text, blockmap.current_date(master), blockmap.current_date(slave))
        return advisor.SyncView(world=move.world, text=text,
                                step_needed=step is not None and step.block is not None,
                                warning=warning, press_asked=move.reason in synctext.PRESS_REASONS)

    # -- write side --------------------------------------------------------------
    def _error(self, detail) -> str:
        """The "nessuna scrittura" sentence with a technical detail."""
        return synctext.finding(gate.Finding("sync_error", gate.STOP, (detail,)), self._names())

    def _deal_switch(self, step: steps.Step | None, names: synctext.Names) -> str:
        """Ruling R42 for the window: `deal_switch_stop` with `proven.DEAL_KINDS` and
        `proven.DEAL_TERMS` (read now)."""
        return deal_switch_stop(step, self.pair.deals, names, proven.DEAL_KINDS, proven.DEAL_TERMS)

    def _deal_stop(self, step: steps.Step | None, role: str, master: bytes, slave: bytes,
                   names: synctext.Names, all_deals=None) -> str:
        """The deal stops before a step's own (R42, then R74 (1)'s tables), "" for none.
        `all_deals`: the deals the step was given (the hand-over's), else the pair's."""
        all_deals = self.pair.deals if all_deals is None else all_deals
        p = self.pair
        return (self._deal_switch(step, names)
                or deal_table_stop(step, role, master, slave, all_deals, p.a, p.b, names))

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
        if self.foreign:                    # F-6: no stage over a pair made for other settings
            return Preflight((), stop=self.foreign)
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
            base = self._base()            # F-3: read before the turn rule, which counts moves
            move = giro.next_move(master, slave, p.a, p.b, p.b_digest, pending_deals=p.deals, base=base,
                              **self._known(base))
            if move.blocked:
                return Preflight((), stop=synctext.blocked(move.blocked, names, move.data, None,
                                                           self._sync_copy(move, base)))
            if move.reason in SEASON_STEP_ROLE:      # T14, Task 18: the season chain
                return self._season_preflight(move, loaded, master, slave, names, base, current)
            target = move.world
            here = None
            if loaded == "master":
                here = steps.master_step(master, slave, p.a, p.b, base, pending_deals=p.deals, **self._master_kw(base))
            elif target == "slave":
                here = steps.slave_step(master, slave, p.a, p.b, p.b_digest, base,
                                        pending_deals=p.deals, **self._known(base))
                if _stale_digest_only(here):          # staying: no transplant now
                    here = None
            # R42 first, then R74 (1)'s tables
            stop = self._deal_stop(here, loaded, master, slave, names) or _step_stop(here, names)
            if stop:
                return Preflight((), stop=stop)
            there = None
            if target != loaded:
                after = here.block if here is not None and here.block is not None else live
                if target == "slave":       # the master's block as the step here leaves it
                    digest = (here.b_digest if here is not None and here.b_digest is not None
                              else p.b_digest)
                    # the hand-over (R45, R66 (6)): the deal the step here writes reaches the
                    # slave's step as `master_written`; two presses never come here (giro keeps
                    # a `new` deal in the master), one press may later
                    handed = (deals.with_master_written(p.deals, None)
                              if here is not None and here.recipe == steps.DEAL else p.deals)
                    there = steps.slave_step(after, slave, p.a, p.b, digest, base, pending_deals=handed,
                                             **self._known(base))
                    stop = self._deal_stop(there, "slave", after, slave, names, handed)
                else:                       # leaving the slave: it is saved as it is
                    there = steps.master_step(master, after, p.a, p.b, base, pending_deals=p.deals,
                                              **self._master_kw(base))
                    stop = self._deal_stop(there, "master", master, after, names)
                stop = stop or _step_stop(there, names)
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
        except (_ReadFailed, fileio.Unreadable) as e:
            return Preflight((), stop=self._not_read(e))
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
                 current: dict[str, str | None], announce=None) -> tuple[str, list[str]]:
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
        world (`_birth_write`). `announce()` (F-8, stage 21 D12; None: none):
        called once right before the first byte, after the intent record, so
        that the window says «Scrivo nel gioco…» only of a write that starts."""
        if self.retry_save():               # F-5: memory and disk agree first
            return FAILED, [self.unsaved]
        if self.foreign:                    # F-6
            return FAILED, [self.foreign]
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
            return self._birth_write(role, current, announce)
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
            reason = self._season_reason(master, slave, base)
            if SEASON_STEP_ROLE.get(reason) == role:     # T14: the season step of this world
                step = self._season_step(reason, role, master, slave, current, base)
            elif role == "master":
                step = steps.master_step(master, slave, p.a, p.b, base, pending_deals=p.deals, **self._master_kw(base))
            else:
                step = steps.slave_step(master, slave, p.a, p.b, p.b_digest, base, pending_deals=p.deals,
                                       **self._known(base))
        except Exception as e:
            return FAILED, [self._failed(e)]
        # ruling R42 and R74 (1) first; then a stop's recipe is not reliable: the verdict decides
        stop = self._deal_stop(step, role, master, slave, names) or _step_stop(step, names)
        if stop:
            return FAILED, [stop]
        new = [f for f in step.verdict.findings if f.kind == gate.ASK and f.code not in accepted]
        if new:
            return FAILED, [t for t in (synctext.finding(f, names) for f in new) if t] \
                or [synctext.question(new, names)]
        if step.block is None:
            got, lines = self._nothing(step)
            return got, lines + (told_notes(step, names) if got == NOTHING else [])
        try:
            # R61 (4), R63 (6): the market rows the write overwrites, read before it
            told = market_lines(market_rows(step, live, role, p.deals, p.a, p.b), role, names)
        except Exception as e:
            return FAILED, [self._failed(e)]
        return self._write_step(role, slot, live, step, names, lambda: self._nothing(step),
                                current.get(role), told, announce)

    def _write_step(self, role: str, slot: int, live: bytes, step: steps.Step,
                    names: synctext.Names, nothing,
                    slot_sha: str | None, told: list[str] = (),
                    announce=None) -> tuple[str, list[str]]:
        """`step.block` through the write gate, over `live` (the block it was
        made from); `nothing()` answers when the gate finds nothing to write.
        The written block and its `Pending` reach the disk inside the gate,
        after its last check and before the first byte (`_record`), with
        `slot_sha`, the hash of `role`'s slot file in the window's tracker (None:
        not read): a write that fails, or DualML dying inside it, leaves the
        pending for its check (`steps.pending_state`); a write that failed also
        blocks the pair `write_failed`. `announce()`: after the record, right
        before the first byte (see `do_write`)."""
        def record(dump: int, version: int | None) -> None:
            self._record(role, step, dump, version, slot_sha)
            if announce is not None:
                try:                        # a progress line: it never refuses a recorded write
                    announce()
                except Exception:
                    pass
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
            return OK, [synctext.safety_done(got.dump, got.version)] + [t for t in notes if t] + list(told)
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
        new = self._bound(pending_pair(self.pair, role, step, sha, dump, version, slot_sha))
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
        if self.foreign:                    # F-6
            return FAILED, [self.foreign]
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

    def _birth_write(self, role: str, current: dict[str, str | None],
                     announce=None) -> tuple[str, list[str]]:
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
                                lambda: self._birth_nothing(role, live), current.get(role),
                                announce=announce)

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
        if self.foreign:                    # F-6
            return Preflight((), stop=self.foreign)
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
        if role is None or self.foreign:    # F-6: no photograph for a pair of other settings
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
        if self.foreign:                    # F-6
            return FAILED, [self.foreign]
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
        if self.foreign:                    # F-6
            return FAILED, [self.foreign]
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
        if self.foreign:                    # F-6 (W2): no check, no pair change
            return FAILED, [self.foreign]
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
                # ruling R39: the deal states move with this check, in the same pair save;
                # decided before any file changes (a SyncError keeps the pending)
                pm = ps = None              # both worlds, only when a loan's end may be read
                if p.deals:
                    other = _other(role)
                    try:
                        photo = self._photograph(other, current.get(other))
                    except _ReadFailed:     # R74 (2): held by another program: no change (R39)
                        photo = None
                    if photo is not None:
                        pm, ps = (live, photo) if role == "master" else (photo, live)
                kept, events = verified_deals(p, pend, pm, ps)
                league = []
                if pend.recipe == steps.SEASON_MASTER:      # T14 fix round, m3: decided before any file changes
                    other = self._photograph("slave", current.get("slave"))
                    if other is None:                       # the pending stays: the check can run again
                        return FAILED, [self._no_snapshot("slave")]
                    league = steps.league_check(live, other, p.b)
                lines = save_photographs(self.snaps, role, live, date, sha, region)
                digest = pend.b_digest if pend.b_digest is not None else p.b_digest
                self._set_pair(self._new_base(dataclasses.replace(p, pending=None, b_digest=digest,
                                                                  deals=kept),
                                              pend, written))
                lines += cleared(self.written) + self._clear_tables()     # F-5b: left behind, told
                prune_bases(self.pair, self.base)
                # F-4: the known change of the load the check accepted (R65), in the Registro
                lines += synctext.reload_notes(check.notes)
                lines += event_lines(events, names, p.a, p.b)
                if pend.recipe == steps.SEASON_MASTER:
                    return self._master_leg_verified(lines, league)
                if pend.recipe == steps.LOOP_SLAVE:
                    return OK, lines + [synctext.transplant_done(names, date,
                                                                 tables=pend.region_sha256 is not None)]
                return OK, lines + [synctext.VERIFIED]
            return FAILED, synctext.reload_notes(check.notes) + [self._block_reload(check, pend)]
        except Exception as e:
            return FAILED, [self._failed(e)]

    def _master_leg_verified(self, lines: list[str], found: list) -> tuple[str, list[str]]:
        """T14, Task 18 row 3f: the master leg's reload checked good; `found` = the proof that the
        master holds the slave's league (`steps.league_check`, byte for byte, after the reload),
        read before the pending was cleared (T14 fix round, m3). Equal (none): `base_after_change`
        (both legs verified). Not equal: the pair is blocked `league_not_equal` with the copy of
        the season write to restore (no world may advance)."""
        p = self.pair
        if found:
            version = season_sync_copy(p, p.base_date, self.backups, days=((7, 1),))
            self._set_pair(dataclasses.replace(p, blocked="league_not_equal",
                                               blocked_detail=encode_detail(found[0].data, version)))
            return FAILED, lines + [synctext.blocked("league_not_equal", self._names(), found[0].data, version)]
        self._set_pair(dataclasses.replace(p, base_after_change=True))
        return OK, lines + [synctext.VERIFIED]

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
