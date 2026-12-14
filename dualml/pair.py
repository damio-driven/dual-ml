"""The small on-disk state of the pair of Master League saves (coppia.json) and
the store of the last written block awaiting verification."""
import dataclasses
import datetime
import glob
import hashlib
import json
import os
import re

from dualml import backups, blockmap, fileio, snapshots
from dualml.sync import layout as L
# by name: a class-body annotation `deals.Deal` would read the field `deals` (Python 3.13)
from dualml.sync import SyncError
from dualml.sync.deals import KINDS as DEAL_KINDS, OPTION as DEAL_OPTION, STATES as DEAL_STATES, Deal, loan_of
from dualml.sync.usertables import OwnRows

BIRTH_STAGES = ("", "slave_done")
WRITTEN_NAME = "scritto.bin.z"
TABLES_NAME = "tabelle.bin.z"            # the outside region written, until verified
TABLES_BEFORE_NAME = "tabelle_prima.bin.z"   # the whole region before the last write
BASE_NAME = "base.bin.z"         # the one base of a pair file of before R10 (`BaseStore`)
_BASE_PREFIX, _BASE_SUFFIX = "base-", ".bin.z"   # a base: the world the slave last received
_SHA_RE = re.compile(r"[0-9a-f]{64}")
DIGEST_UNIT = 2                  # the digest of `overlay.club_digest` as of 2851dc3


@dataclasses.dataclass(frozen=True)
class Pending:
    """A block written into `role`'s world, saved or not, not yet verified after
    a reload. `dump` is the predump taken before the write. `b_digest`: club
    B's digest the check stores once the write is verified, None to keep the
    pair's (decided at write time: `appsync.pending_digest`). `region_sha256`:
    the outside region written after the block in the same transplant (the
    master's tables, kept in `tables_store`), None for none; `region_blocks`:
    the table blocks it copied, the ones its check compares. `slot_sha256`: the
    sha256 of `role`'s save slot file when the write was recorded (None: not
    known, e.g. a pending of before this field); the check tells from it whether
    the world was saved since (`appsync.saved_since`)."""
    role: str
    recipe: str
    written_sha256: str
    dump: int
    version: int | None
    b_digest: str | None
    region_sha256: str | None = None
    region_blocks: tuple[int, ...] = ()
    slot_sha256: str | None = None


@dataclasses.dataclass(frozen=True)
class RestoreMark:
    """Ruling R76 (B-I-1): a restore that changed the deals of the pair, remembered by its
    "prima del ripristino" safety copy. `copy`: that copy's number (the newest copy right
    after the restore: the worlds as they were just before it); `deals` and `b_digest`: the
    pair's deals and digest as they were just before it, the state of the timeline that
    copy (and every copy after the previous mark's) belongs to; `held`: the pair then had a
    write pending its check or a stop (its deals were not sure: restoring that copy holds
    `deals_unknown`).

    `forgot` (ruling R87): the deals «Dimentica gli affari» (Part 14-4) took from the pair when
    this mark's copy was the newest (or no newer copy had been made since): every copy up to
    `copy` was made before that forget, and DualML no longer knows in which worlds those deals
    are, so a «Recupera slot» of such a copy is refused (`forget_refusal`). Read only for that
    refusal and for the texts (`forgotten_players`): never offered, counted or acted on as deals.
    () for a mark of a restore, and in a pair file of before R87."""
    copy: int
    deals: tuple[Deal, ...] = ()
    b_digest: str | None = None
    held: bool = False
    forgot: tuple[Deal, ...] = ()


@dataclasses.dataclass(frozen=True)
class Binding:
    """F-6 (ruling R82): the settings a pair was made for - the save folder (absolute), the
    two slot numbers, their save file names (`backups.slot_filename`) and the two clubs
    (tokens, and their names as the settings gave them, for the texts). Every load of the
    pair compares it with the settings (`binding_differences`): a difference holds the pair.
    A pair file of before F-6 has none and takes the settings of its first load once (its
    caller's rule, `appsync.bind_check`)."""
    save_dir: str
    master_slot: int
    slave_slot: int
    master_file: str
    slave_file: str
    master_club: int | None
    slave_club: int | None
    master_name: str = ""
    slave_name: str = ""


def binding_of(cfg) -> Binding:
    """The binding of the settings `cfg` (a `config.Config`) now."""
    return Binding(os.path.abspath(cfg.save_dir), cfg.master.slot, cfg.slave.slot,
                   backups.slot_filename(cfg.master.slot), backups.slot_filename(cfg.slave.slot),
                   cfg.master.club_token, cfg.slave.club_token, cfg.master.club_name, cfg.slave.club_name)


def _same_dir(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


PROVA_ORIGINS = ("birth", "seed")


@dataclasses.dataclass(frozen=True)
class ProvaMark:
    """The "coppia di prova" mark (the owner's decision of 05/12; ruling R91): this pair is a test
    pair, never the owner's career. `origin`: "birth" (`syncstep nascita --coppia-di-prova`,
    `mark_prova`) or "seed" (a test session's seed script, `seeded_prova_pair`); `marked_on`: the
    PC's date then; `seed`: the seed script's file name ("" for a birth); `pair_dir`: DualML's own
    folder, the folder of coppia.json when marked (absolute); the save folder, the two slots and
    the two clubs as the pair's binding held them when marked. A mark that does not fit the place
    where it is read holds the pair (`prova_differences`, `appsync.bind_check`)."""
    origin: str
    marked_on: datetime.date
    seed: str
    pair_dir: str
    save_dir: str
    master_slot: int
    slave_slot: int
    master_club: int
    slave_club: int


@dataclasses.dataclass(frozen=True)
class Pair:
    a: int | None = None
    b: int | None = None
    born: bool = False
    born_on: datetime.date | None = None
    birth_stage: str = ""            # "" | "slave_done"
    b_digest: str | None = None      # overlay.club_digest of the slave block whose club-B bytes the master holds
    pending: Pending | None = None
    blocked: str = ""                # a stop that survives a restart
    blocked_detail: str = ""
    # the backup version made right before the slave's birth write: save files of
    # that version or older predate the birth (None: not known)
    born_version: int | None = None
    # the unit of `b_digest`: files written before 2851dc3 hold no `digest_unit` and
    # their digests are stale by construction (ruling F5); `_pair_from_dict` drops them
    digest_unit: int = DIGEST_UNIT
    # sha256 of the base: the block of the last verified slave write of recipe
    # "loop_slave" or "birth_slave", kept in `base_store` (None: no base, e.g. a pair
    # born before it existed); the master's AI moves on club B are told against it
    base_sha256: str | None = None
    # ruling R10: the bases a restore may need, (version, sha256) by rising version:
    # `version` is the newest backup made before the write that produced the base,
    # so the files of a backup V belong to the base with the greatest version < V.
    # A sha256 of None marks versions whose base was dropped (`after_restore`): a
    # restore landing there finds no base. Files of before R10: () (their base,
    # with no version, holds until a restore).
    bases: tuple[tuple[int, str | None], ...] = ()
    # T12 review S1: the date of the block `base_sha256` names, kept with it so the season rows still
    # know it when the base file is gone (None: not known; files of before the field, and after
    # a restore: the base's own block says it while it can be read)
    base_date: datetime.date | None = None
    # T14, Task 18: True when the base came from a verified `season_slave` write (the season block);
    # False again when a later `loop_slave` or `birth_slave` write is verified, and after a restore
    # that lands on any other base (a restore onto the season block itself keeps it, T14 fix round m1)
    base_after_change: bool = False
    # the deals between the two clubs the user recorded (Task 10), and the number of
    # the next one; files of before the deals: () and 1
    deals: tuple[Deal, ...] = ()
    next_deal: int = 1
    # ruling R76 (B-I-1): the restores that changed the deals, by rising safety copy
    # (`RestoreMark`); a copy restored is judged with the deals of the timeline it belongs
    # to (`after_restore`). Kept while their copy may still exist: a mark whose copy is
    # older than every listed copy goes (`prune_marks`); a new registration and a restore
    # to before the birth drop them all. Files of before the marks: ().
    restores: tuple[RestoreMark, ...] = ()
    # F-6 (ruling R82): the settings the pair was made for (`Binding`); None: an empty pair, or
    # a file of before F-6 not adopted yet. Not compared: two pairs that say the same about
    # the worlds are equal; the binding is checked against the settings on its own
    binding: Binding | None = dataclasses.field(default=None, compare=False)
    # the "coppia di prova" mark (`ProvaMark`; None: not a test pair, every file of before the
    # marker). Set once: at the first save of a birth from `nascita --coppia-di-prova`
    # (`mark_prova`), or by a test session's seed script (`seeded_prova_pair`). Tied to the place
    # it was made for (`prova_differences`), kept by every product path, and gone only with the
    # pair (`forget`, a restore to before the birth). Compared: a marked pair is never empty
    prova_mark: ProvaMark | None = None


def prova_differences(p: Pair, cfg, pair_dir: str | None) -> tuple[str, ...]:
    """What differs between the mark of `p` and the place it is read in (ruling R91): DualML's
    folder `pair_dir` (the folder of the coppia.json just read; None: not known) and the settings
    `cfg`, in this order: "no_binding" (the pair has no binding), "dualml_folder", "save_folder"
    (both folders compared as Windows does), "slots", "clubs" (the settings' tokens). () for a pair
    with no mark, whatever else is true: an unmarked pair never meets the mark's hold."""
    m = p.prova_mark
    if m is None:
        return ()
    out = []
    if p.binding is None:
        out.append("no_binding")
    if pair_dir is None or not _same_dir(m.pair_dir, pair_dir):
        out.append("dualml_folder")
    if not _same_dir(m.save_dir, cfg.save_dir):
        out.append("save_folder")
    if (m.master_slot, m.slave_slot) != (cfg.master.slot, cfg.slave.slot):
        out.append("slots")
    if (m.master_club, m.slave_club) != (cfg.master.club_token, cfg.slave.club_token):
        out.append("clubs")
    return tuple(out)


def is_prova_pair(p: Pair, cfg, pair_dir: str | None) -> bool:
    """A test pair whose mark fits the place it is read in: the only test that grants anything
    (`syncstep`'s gate of `--prova-affari`)."""
    return p.prova_mark is not None and not prova_differences(p, cfg, pair_dir)


def _check_prova_args(origin: str, on, pair_dir: str, seed: str) -> None:
    """ValueError unless `origin` is one of PROVA_ORIGINS, `seed` a plain file name exactly for
    "seed" ("" for "birth"), `on` a date and `pair_dir` an absolute folder."""
    if origin not in PROVA_ORIGINS:
        raise ValueError("prova_origin: %r" % (origin,))
    if not isinstance(seed, str) or bool(seed) != (origin == "seed"):
        raise ValueError("prova_seed: %r for %s" % (seed, origin))
    if any(sep and sep in seed for sep in (os.sep, os.altsep, "/", "\\")):
        raise ValueError("prova_seed: %r is not a file name" % (seed,))
    if type(on) is not datetime.date:
        raise ValueError("prova_date: %r" % (on,))
    if not isinstance(pair_dir, str) or not os.path.isabs(pair_dir):
        raise ValueError("prova_folder: %r is not absolute" % (pair_dir,))


def _prova_mark_of(origin: str, on: datetime.date, seed: str, pair_dir: str, b: Binding) -> ProvaMark:
    return ProvaMark(origin, on, seed, os.path.abspath(pair_dir), b.save_dir, b.master_slot,
                     b.slave_slot, b.master_club, b.slave_club)


def mark_prova(p: Pair, origin: str, on: datetime.date, pair_dir: str, seed: str = "") -> Pair:
    """`p` with the mark of a test pair (pure): only an empty pair (ValueError("prova_not_empty")),
    bound to two clubs (ValueError("prova_no_binding")); the mark takes DualML's folder `pair_dir`
    and the binding's save folder, slots and clubs. Its one product caller is `syncstep`'s
    `nascita --coppia-di-prova`, at the first step of a birth."""
    if p != Pair():
        raise ValueError("prova_not_empty")
    b = p.binding
    if b is None or b.master_club is None or b.slave_club is None:
        raise ValueError("prova_no_binding")
    _check_prova_args(origin, on, pair_dir, seed)
    return dataclasses.replace(p, prova_mark=_prova_mark_of(origin, on, seed, pair_dir, b))


def seeded_prova_pair(cfg, pair_dir: str, seed: str, on: datetime.date, **fields) -> Pair:
    """For a test session's seed script only (no product module calls it): the pair of `fields`,
    bound to the settings `cfg` and marked as written by the seed script `seed` (a file name) on
    `on` for DualML's folder `pair_dir` (absolute; take it from the imported package's
    `restoredump.APP_DIR`). Pure. ValueError when `fields` names `binding`, `prova_mark` or no
    field of `Pair`, a club of `cfg` is not registered, `fields`' "a" or "b" is not the club
    registered in its role, `seed` is empty or holds a folder, or `pair_dir` is not absolute."""
    names = {f.name for f in dataclasses.fields(Pair)}
    wrong = sorted(k for k in fields if k in ("binding", "prova_mark") or k not in names)
    if wrong:
        raise ValueError("seeded_fields: %s" % ", ".join(wrong))
    a, b = cfg.master.club_token, cfg.slave.club_token
    if a is None or b is None:
        raise ValueError("seeded_unregistered")
    if ("a" in fields and fields["a"] != a) or ("b" in fields and fields["b"] != b):
        raise ValueError("seeded_clubs")
    if not seed:
        raise ValueError("prova_seed: empty")
    _check_prova_args("seed", on, pair_dir, seed)
    binding = binding_of(cfg)
    return Pair(**fields, binding=binding, prova_mark=_prova_mark_of("seed", on, seed, pair_dir, binding))


def save_seeded(p: Pair, path: str) -> None:
    """For a test session's seed script only (no product module calls it): `p` (made by
    `seeded_prova_pair`) written to `path`, which must be coppia.json in the mark's own DualML
    folder. ValueError unless `p` carries a seed's mark and a binding and `path`'s folder is the
    mark's; FileExistsError when `path` or any `path`.rotto* is there (a pair, or a hold, already
    in that folder). Nothing is written then."""
    m = p.prova_mark
    if m is None or m.origin != "seed" or p.binding is None:
        raise ValueError("save_seeded: not a seed's test pair")
    if not _same_dir(os.path.dirname(os.path.abspath(path)), m.pair_dir):
        raise ValueError("save_seeded: %s is not in DualML's folder %s" % (path, m.pair_dir))
    if os.path.exists(path) or glob.glob(glob.escape(path + ".rotto") + "*"):
        raise FileExistsError(path)
    save(p, path)


def binding_differences(p: Pair, cfg) -> tuple[str, ...]:
    """What differs between the binding of `p` and the settings `cfg` (R82 (1)), in this
    order: "folder" (the save folder, compared as Windows does), "slots" (a slot number or
    its file name), "clubs" (a club of the binding, or of a born pair, not the one
    registered in its role). () with no binding."""
    b = p.binding
    if b is None:
        return ()
    out = []
    if not _same_dir(b.save_dir, cfg.save_dir):
        out.append("folder")
    if ((b.master_slot, b.slave_slot) != (cfg.master.slot, cfg.slave.slot)
            or (b.master_file, b.slave_file) != (backups.slot_filename(cfg.master.slot),
                                                 backups.slot_filename(cfg.slave.slot))):
        out.append("slots")
    tokens = (cfg.master.club_token, cfg.slave.club_token)
    if ((b.master_club, b.slave_club) != tokens
            or (p.a is not None and p.a != tokens[0]) or (p.b is not None and p.b != tokens[1])):
        out.append("clubs")
    return tuple(out)


def forget(p: Pair) -> Pair:
    """The registration changed: nothing about the old pair holds."""
    return Pair()


def _base_below(bases, version: int) -> str | None:
    """The sha256 of the entry with the greatest version < `version` (None: none, or a
    dropped one)."""
    below = [sha for v, sha in bases if v < version]
    return below[-1] if below else None


def with_base(p: Pair, sha: str, version: int | None, listed=None,
              date: datetime.date | None = None, after_change: bool = False) -> Pair:
    """`p` with the base `sha`, produced by a write made after backup `version` (the
    newest one then), as its current base. Entries of `version` or later are replaced.
    `version` None (no backup at all): the base is current but no restore can tell
    which base its files hold, so every entry goes (fail closed). `listed`: the
    numbers of the backups that still exist (None or empty: not known, nothing
    pruned); `date`: the date of the base block (T12 review S1; None: not known);
    `after_change`: the base is the season block of a verified `season_slave` write (T14). Only a
    prefix is pruned (ruling R16): the entries below the one the
    oldest listed backup needs (the one with the greatest version below it); from
    that entry up everything is kept, markers included, so a copy missing from the
    listing for a moment (its meta.json locked) never loses its base."""
    marks = prune_marks(p.restores, listed)
    if version is None:
        return dataclasses.replace(p, base_sha256=sha, bases=(), restores=marks, base_date=date,
                                   base_after_change=after_change)
    bases = tuple(e for e in p.bases if e[0] < version) + ((version, sha),)
    if listed:
        below = [i for i, e in enumerate(bases) if e[0] < min(listed)]
        if below:
            bases = bases[below[-1]:]
    return dataclasses.replace(p, base_sha256=sha, bases=bases, restores=marks, base_date=date,
                               base_after_change=after_change)


def prune_marks(marks: tuple[RestoreMark, ...], listed) -> tuple[RestoreMark, ...]:
    """The restore marks (R76, B-I-1) whose safety copy may still be restored: a mark whose
    copy is older than every copy in `listed` (the backup numbers listed now) goes - that
    copy was rotated away; `listed` None or empty (not known): all kept. Only a prefix goes,
    so a copy missing from a listing for a moment never loses its mark."""
    if not listed:
        return marks
    return tuple(m for m in marks if m.copy >= min(listed))


ROLES = ("master", "slave")                  # the world a one-slot restore («Recupera slot») restored
_PAST_NEW = ("master_written", "done", "ended", "exercised")
_DELIVERED = ("done", "ended", "exercised")
_NO_HOLD_KINDS = ("sale_ab", "sale_ba", "swap")   # R64 OPEN-3: a done one never holds
DEALS_UNKNOWN = "deals_unknown"              # the hold of ruling R53 (`Pair.blocked`)


def _detail(data, version: int | None) -> str:
    """`blocked_detail` in the shape of `appsync.encode_detail` (which this module cannot
    import): JSON {"data": [...], "version": n or null}."""
    return json.dumps({"data": list(data), "version": version})


def _hold_detail(numbers, version: int | None, older: int | None, back: int | None) -> str:
    """The detail of the `DEALS_UNKNOWN` hold: the deals' numbers, and (m-4, R76) the copy a
    restore of which is judged again by the versions (`older`) and the safety copy that puts
    the deals back as they were (`back`): data [[numbers...], older, back]; with neither
    known, the flat numbers of before (`synctext.blocked` reads both shapes)."""
    numbers = list(numbers)
    if older is None and back is None:
        return _detail(numbers, version)
    return _detail([numbers, older, back], version)


def _older_copy(p: "Pair", version: int | None) -> int | None:
    """The newest copy below `version` that a restore of judges by the versions again (m-4):
    the base entry below it not a marker, no deal past `new` without its versions, after the
    birth. None when there is none or it cannot be told (`version` None)."""
    if version is None or any((d.state in _PAST_NEW and d.master_version is None)
                              or (d.state in _DELIVERED and d.slave_version is None) for d in p.deals):
        return None
    c = version - 1
    while c >= 1:
        below = [(v, sha) for v, sha in p.bases if v < c]
        if not below or below[-1][1] is not None:
            break
        c = below[-1][0]                       # every copy down to the marker has it below
    if c < 1 or (p.born_version is not None and c <= p.born_version):
        return None
    return c


def _check_options(found) -> None:
    """ValueError naming an option whose loan is absent, not unique or not a loan (an
    orphan option, ruling R55)."""
    for d in found:
        if d.kind == DEAL_OPTION:
            try:
                loan_of(d, found)
            except SyncError as e:
                raise ValueError("orphan option %d: %s" % (d.number, e)) from None


def restore_refusal(p: Pair, version: int | None, role: str | None) -> tuple[int, ...]:
    """Step 0 of the restore rule (ruling R54; pure): the numbers of the deals that forbid
    a restore of the master's slot alone of copy `version` - a deal past `new` whose
    `master_version` is known and `version` <= it (the copy is from before the deal's
    master write: the master would lose the deal, the slave keep it). Empty for another
    `role`, or `version` None (an unknown copy: the hold of step 2 judges it)."""
    if role != "master" or version is None:
        return ()
    return tuple(sorted(d.number for d in p.deals if d.state in _PAST_NEW
                        and d.master_version is not None and version <= d.master_version))


def _unknown_copy(p: Pair, version: int | None, partial: bool, role: str | None) -> bool:
    """Step 2's triggers (ruling R53, R64 OPEN-4): the copy restored cannot say which
    deals its worlds hold."""
    if version is None or (partial and role is None):
        return True
    below = [sha for v, sha in p.bases if v < version]
    if below and below[-1] is None:
        return True
    return any((d.state in _PAST_NEW and d.master_version is None)
               or (d.state in _DELIVERED and d.slave_version is None) for d in p.deals)


def _restored_deals(p: Pair, version: int | None, partial: bool, role: str | None
                    ) -> tuple[tuple[Deal, ...], str | None, bool]:
    """(the deals kept, the digest to put back, held) after a restore that keeps the
    pair: steps 2-8 of the restore rule, in order."""
    unknown = _unknown_copy(p, version, partial, role)
    kept = []
    for d in p.deals:
        if d.state == "new":                           # dropped by every restore (2, 3, 4)
            continue
        if not unknown:
            if not partial and d.master_version >= version:          # 3: written after the copy
                continue
            if (not partial or role == "slave") and d.state in _DELIVERED and d.slave_version >= version:
                # 3, 4 (R54): delivered after the copy: back to written, delivered again
                d = dataclasses.replace(d, state="master_written", slave_version=None)
        kept.append(d)
    # 5 (R55): an option whose loan was dropped goes; an exercise holds only with its
    # option kept and done
    present = {d.number for d in kept}
    kept = [d for d in kept if not (d.kind == DEAL_OPTION and d.of_deal not in present)]
    done_options = {d.of_deal for d in kept if d.kind == DEAL_OPTION and d.state == "done"}
    out = []
    for d in kept:
        if d.state == "exercised" and d.number not in done_options:
            d = dataclasses.replace(d, state="done")
        if d.state == "ended":                         # 6 (R56): R39 sets it again
            d = dataclasses.replace(d, state="done")
        out.append(d)
    # 8 (R68, R71 (1)): after a known restore, the digest of the lowest deal left in
    # `master_written`, rolled back or kept (one master leg wrote them); an unknown copy
    # gives none
    written = [d for d in out if d.state == "master_written"]
    digest = min(written, key=lambda d: d.number).master_digest if written and not unknown else None
    held = unknown and any(not (d.state == "done" and d.kind in _NO_HOLD_KINDS) for d in out)
    return tuple(out), digest, held


def restore_report(old: Pair, new: Pair, version: int | None) -> list[tuple[str, int]]:
    """The Registro lines of a restore (ruling R57; pure), one per deal in number order:
    ("deal_dropped_restore", n) for a deal of `old` gone from `new`; ("deal_rolled_back",
    n) for one back in `master_written` from a later state; ("deal_loan_back", n) for a
    loan `exercised` in `old`, `done` in `new`; ("deal_back_restore", n) for a deal of
    `new` that `old` did not hold, or held at an earlier state (R76, B-I-1: the copy belongs
    to the timeline before a restore that had dropped or rolled it back); ("deal_new_back", n)
    for such a deal that comes back only registered (R79 (6)). `version`: the
    copy restored, which the caller's texts name (the codes do not depend on it)."""
    was = {d.number: d for d in old.deals}
    now = {d.number: d for d in new.deals}
    out = []
    for number in sorted(set(was) | set(now)):
        d, n = was.get(number), now.get(number)
        if n is None:
            out.append(("deal_dropped_restore", number))
        elif d is None and n.state == "new":                 # R79 (6): registered again
            out.append(("deal_new_back", number))
        elif d is None or _LATER.get(n.state, 0) > _LATER.get(d.state, 0):
            out.append(("deal_back_restore", number))
        elif n.state == "master_written" and d.state != "master_written":
            out.append(("deal_rolled_back", number))
        elif d.state == "exercised" and n.state == "done":
            out.append(("deal_loan_back", number))
    return out


# the order of a deal's states, for `restore_report` (ended and exercised both follow done)
_LATER = {"new": 0, "master_written": 1, "done": 2, "ended": 3, "exercised": 3}


def _mark_of(p: Pair, version: int | None) -> "RestoreMark | None":
    """The mark of the timeline copy `version` belongs to (R76, B-I-1): copies are made in
    number order on the timeline of their moment, and each mark's copy closes one timeline,
    so it is the mark with the smallest copy at or above `version`. None: the copy came after
    every mark (the pair's own timeline), or `version` is not known."""
    if version is None:
        return None
    return next((m for m in p.restores if m.copy >= version), None)


def _on_mark(p: Pair, mark: RestoreMark, version: int) -> tuple[tuple[Deal, ...], str | None, bool]:
    """(deals, digest, held) of a full restore of copy `version` on `mark`'s timeline: its
    own copy, the deals and digest as they were (held when they were not sure then, unless
    only done sales and swaps); an older copy of it, the restore rule on those deals as the
    restore would have judged it then (with the pair's bases, which may make it unknown)."""
    if mark.copy == version:
        held = mark.held and any(not (d.state == "done" and d.kind in _NO_HOLD_KINDS)
                                 for d in mark.deals)
        return mark.deals, (None if mark.held else mark.b_digest), held
    return _restored_deals(dataclasses.replace(p, deals=mark.deals), version, False, None)


def _settled(found) -> dict[int, str]:
    """{number: state} of the deals past `new`, `ended` as `done` (R56): what two judgments
    of one copy are compared on."""
    return {d.number: ("done" if d.state == "ended" else d.state) for d in found if d.state != "new"}


def timeline_refusal(p: Pair, version: int | None, role: str | None) -> tuple[int, ...]:
    """Step 0 of the restore rule for the marks (R76, B-I-1; pure): the numbers of the deals
    that forbid a «Recupera slot» (`role` "master" / "slave") of copy `version` because that
    copy belongs to the timeline of a restore mark and holds them otherwise than the pair's
    own timeline does at that copy: the world restored and the other would disagree on them,
    and no write of the product repairs it (as R54). Empty for a full restore, `version` None,
    or a copy after every mark."""
    if role not in ROLES or version is None:
        return ()
    mark = _mark_of(p, version)
    if mark is None:
        return ()
    there = _settled(_on_mark(p, mark, version)[0])
    here = _settled(_restored_deals(p, version, False, None)[0])
    return tuple(sorted(n for n in set(there) | set(here) if there.get(n) != here.get(n)))


def forget_refusal(p: Pair, version: int | None, role: str | None) -> tuple[int, ...]:
    """Step 0 of the restore rule for a forget (ruling R87, MUST-1; pure): the numbers of the
    deals forgotten (`RestoreMark.forgot`) by every mark whose copy is at or above `version` -
    a «Recupera slot» (`role` "master" / "slave") of a copy made up to a «Dimentica gli affari» is
    refused. After the forget DualML no longer knows whether such a deal is in both worlds or in
    neither, so one world of that copy with the other of now could split it while the pair says
    "no deal" (for the master's slot before the deal's write, the case R54 refuses). `version`
    None (a copy not known): every deal forgotten by a mark kept. Empty for a full restore (it is
    judged on the mark's timeline, R76) and for a copy made after every forget."""
    if role not in ROLES:
        return ()
    return tuple(d.number for d in _forgot_from(p, version))


def last_forget_copy(p: Pair) -> int | None:
    """The copy of the newest mark that remembers a forget (R87): copies after it may be
    recovered one slot at a time; None without one."""
    return max((m.copy for m in p.restores if m.forgot), default=None)


def forgotten_players(p: Pair) -> dict[int, tuple[int, int | None]]:
    """{player id: (deal number, a copy or None)} of the deals forgotten (`RestoreMark.forgot`)
    and not in the pair now (a full restore may have brought one back), a swap's two players
    both - only for the texts of a stop on such a player (R87). The copy is that of the oldest
    mark naming the deal, and only when that mark holds the deal among its own `deals` (the
    forget's mark, R88 m-a): the copies made before it are judged on the deal as before any forget.
    A mark that only carries the forget on (its own deals without it: the forget's mark has rotated
    away) gives None - the copies before it were made after the forget and do not judge the deal."""
    now = {d.number for d in p.deals}
    out = {}
    for m in p.restores:
        own = {x.number for x in m.deals}
        for d in m.forgot:
            if d.number not in now:
                for player in (d.player, d.other_player):
                    if player is not None:
                        out.setdefault(player, (d.number, m.copy if d.number in own else None))
    return out


def cancel_deal(p: Pair, number: int) -> Pair:
    """`p` without its `new` deal `number` (ruling R43 part 2; pure): the number is
    retired, `next_deal` unchanged. ValueError("cancel_unknown") for no such deal,
    ValueError("cancel_not_new") for a deal in another state, ValueError("cancel_has_option")
    when an option names it (the file would hold an orphan option). Whether a write is
    pending is the caller's check."""
    found = [d for d in p.deals if d.number == number]
    if not found:
        raise ValueError("cancel_unknown")
    if found[0].state != "new":
        raise ValueError("cancel_not_new")
    if any(d.kind == DEAL_OPTION and d.of_deal == number for d in p.deals):
        raise ValueError("cancel_has_option")
    return dataclasses.replace(p, deals=tuple(d for d in p.deals if d.number != number))


def forget_deals(p: Pair, newest: int | None = None, listed=None) -> Pair:
    """«Dimentica gli affari» (Part 14-4; OPEN-2, the owner's decision of 05/12, option 1): the
    second way out of the `DEALS_UNKNOWN` hold (ruling R53; pure). Only while `p` is held so, else
    ValueError("forget_not_held") (no stop, another stop, already forgotten). Every deal goes from
    the pair, the hold ends, `next_deal` is kept (R57: a number is never used again); nothing else
    changes (clubs, birth, bases, digest, a pending write, the binding). The saves are never
    touched: what a deal wrote into a world stays there.

    The forgotten deals are remembered as a restore mark (R76) at `newest`, the newest copy listed
    now, held as R76 marks a restore made on a stopped pair: a later «Ripristina» of an older copy
    is judged on those deals by the versions, as it would have been without the forget (which can
    bring them back, said in the Registro by `restore_report`); `newest` itself (the worlds whose
    deals were not known) holds `DEALS_UNKNOWN` again; a copy made after the forget holds none; a
    «Recupera slot» of a copy made up to it is refused (`forget_refusal`, R87). As R79 (2) no mark
    is replaced: none when `newest` is None (no copy) or not above the last mark's copy (every
    copy already belongs to a mark's timeline), or when no deal is left to remember. Marks whose
    copy is older than every copy in `listed` go (`prune_marks`).

    Ruling R87 (MUST-1): the mark also says which deals were forgotten (`RestoreMark.forgot`), and
    a «Recupera slot» of every copy up to it is refused (`forget_refusal`). When no mark is made
    because `newest` is not above the last mark's copy, that mark is not replaced (its deals,
    digest and held stay, R79 (2)): it only learns the deals forgotten, as every copy listed is at
    or below it."""
    if p.blocked != DEALS_UNKNOWN:
        raise ValueError("forget_not_held")
    marks = prune_marks(p.restores, listed)
    last = max((m.copy for m in p.restores), default=None)
    if newest is not None and p.deals and (last is None or newest > last):
        marks = marks + (RestoreMark(newest, p.deals, None, True, p.deals),)
    elif newest is not None and p.deals and marks and marks[-1].copy == last:
        marks = marks[:-1] + (_with_forgot(marks[-1], p.deals),)
    return dataclasses.replace(p, deals=(), blocked="", blocked_detail="", restores=marks)


def _with_forgot(mark: RestoreMark, found) -> RestoreMark:
    """`mark` that also remembers the deals `found` as forgotten (R87), by number (a deal
    forgotten again: as it is now); its copy, deals, digest and held unchanged (R79 (2))."""
    renewed = {d.number: d for d in mark.forgot + tuple(found)}
    return dataclasses.replace(mark, forgot=tuple(renewed[n] for n in sorted(renewed)))


def _unsure_deals(p: Pair, version: int | None, kept, held: bool) -> tuple[tuple[Deal, ...], bool]:
    """Ruling R88 (SHOULD-2; R79 (5) changed): (deals, held) after a full restore of copy `version`
    whose newest copy is not known (`sure` False). No mark is used or made then, so the copy cannot
    be judged on the timeline it belongs to: when that copy is on a mark's timeline (`_mark_of`)
    or below a forget (`_forgot_from`; `version` None: every deal forgotten), the deals `kept`, the
    mark's deals past `new` and the forgotten ones, by number (`kept` first), hold `DEALS_UNKNOWN`.
    An option whose loan is not among them goes (R55: never an orphan option in the file).
    Otherwise `kept` and `held` as given."""
    timeline = _mark_of(p, version)
    found = {d.number: d for d in (timeline.deals if timeline is not None else ()) if d.state != "new"}
    for d in _forgot_from(p, version):
        found.setdefault(d.number, d)
    found.update({d.number: d for d in kept})
    deals = [found[n] for n in sorted(found)]
    present = {d.number for d in deals}
    deals = [d for d in deals if not (d.kind == DEAL_OPTION and d.of_deal not in present)]
    if not {d.number for d in deals} - {d.number for d in kept}:
        return tuple(kept), held                     # nothing more than the deals left
    return tuple(deals), True


def _forgot_from(p: Pair, version: int | None) -> tuple[Deal, ...]:
    """The deals forgotten (R87) by the marks whose copy is at or above `version` (every mark
    kept for `version` None), by number - what `forget_refusal` names for that copy."""
    found = {d.number: d for m in p.restores if version is None or m.copy >= version for d in m.forgot}
    return tuple(found[n] for n in sorted(found))


def after_restore(p: Pair, version: int | None = None, newest: int | None = None,
                  partial: bool = False, role: str | None = None, listed=None,
                  sure: bool = True) -> Pair:
    """Backup `version` was restored (None: not known). When the files restored
    predate the birth (`version` <= `born_version`, both known): nothing about
    the pair holds, its deals and their numbers included (R64 OPEN-14). Otherwise
    keep the clubs, the birth and `born_version`,
    drop what described the state of the worlds; a pair not born also starts
    its birth again (the restored files may not hold the slave's birth).

    The base (ruling R10): the entry with the greatest version < `version`;
    `version` None or no such entry: no base. Entries of `version` or later are
    dropped, and one entry of None at the first of their versions marks the
    backups of the world left behind (`version` < V <= `newest`, `newest` the
    newest backup after the restore, its "prima del ripristino" copy included):
    a later restore of one of them finds no base. The current base then holds
    for the backups made after `newest` (an entry at `newest`).

    `partial` (one slot restored, «Recupera slot»; ruling R16): the other world was
    not restored, so when an entry of `version` or later is dropped the restored
    worlds may belong to two bases: no base (the current one and the entry at
    `newest` None, markers kept). When none is dropped the base stays.

    The deals (ruling R41 = R53-R57 with R64 and R68; R50 is replaced), in this order.
    `role` ("master" / "slave", `ROLES`) is the world a one-slot restore restored, only
    with `partial`; None for a full restore. Step 0 is the caller's, before any file
    moves (`restore_refusal`); here a master-only restore across a deal raises ValueError.
    2. An unknown copy (`version` None; the base entry below `version` a marker; a deal
       past `new` without `master_version`, or delivered without `slave_version`;
       `partial` without `role`): the `new` deals go, nothing goes or rolls back by
       version; unless every deal left is a `done` sale or swap (R64 OPEN-3) the pair
       is blocked `DEALS_UNKNOWN`, detail the deals left and `version`.
    3. A known full restore of copy V: the `new` deals go, a deal with `master_version` >=
       V goes, a delivered deal with `slave_version` >= V goes back to `master_written`
       (`slave_version` None).
    4. A known one-slot restore: the `new` deals go; the slave's (R54): a delivered deal
       with `slave_version` >= V back to `master_written`; the master's: nothing else.
    5. An option whose loan went goes; an `exercised` loan without its option kept and
       `done` is `done` again (R55). An orphan option already in `p` raises ValueError.
    6. Every `ended` loan is `done` again (R56).
    7. `next_deal` is kept: a number is never reused (R57); `restore_report` gives the lines.
    8. After a known restore, the lowest deal left in `master_written` - rolled back or
       kept - puts its `master_digest` back as the pair's `b_digest` (R68, R71 (1)); with
       none, or an unknown copy, no digest, as before.
    A blocked pair (the hold included) is cleared as before, and judged again.

    The marks (ruling R76, B-I-1; `Pair.restores`). A restore whose deals come out other
    than they went in is remembered by its safety copy `newest` (the "prima del ripristino"
    copy, or the newest copy when the files were already saved): `RestoreMark(newest, the
    deals and digest before, held)` - `held` when a write was pending its check or the pair
    was stopped. A later full restore of a copy that belongs to a mark's timeline (`_mark_of`:
    the mark with the smallest copy at or above it) is judged on that timeline's deals:
    exactly the mark's copy puts the deals and the digest back as they were (a `held` mark
    holds `DEALS_UNKNOWN` instead, digest none); an older copy of that timeline gets the
    rule above applied to the mark's deals. A copy after every mark is judged on the pair's
    own deals, as before. A one-slot restore of a copy whose timeline holds the deals
    otherwise than the pair's raises ValueError (`timeline_refusal`, step 0, the caller's
    before any file moves); otherwise it follows steps 2-8 on the pair's deals. Marks whose
    copy is older than every copy in `listed` go (`prune_marks`); a restore to before the
    birth drops them all. The hold's detail names, besides the deals, the newest older copy
    judged by the versions again (`_older_copy`) and, for a copy of a mark's timeline, the
    mark's copy that puts the deals back (`_hold_detail`) - only a mark not itself held.

    Ruling R79: (2) a mark is never replaced: a restore whose newest copy is not above the
    last mark's copy (no copy was made on the timeline it closes) records nothing. (3) a
    one-slot restore of a pair held `DEALS_UNKNOWN` keeps the hold. (5) `sure` False (the
    caller could not tell the newest copy: the listing raised and no safety copy was made):
    the deals are judged as for an unknown copy and no mark is used or made.

    Ruling R88 (changes R79 (5)): such a full restore of a copy on a mark's timeline, or after a
    forget, cannot tell which deals its worlds hold either: it holds `DEALS_UNKNOWN` on the deals
    left, that mark's deals past `new` and the deals forgotten at or above the copy (every one for
    `version` None), by number (`_unsure_deals`); never "no deal".

    Ruling R87: a one-slot restore of a copy made up to a «Dimentica gli affari» raises ValueError
    (`forget_refusal`, step 0, the caller's before any file moves). A full restore of such a copy
    carries the forget on to its own mark (made even when the deals come out as they went in), so
    the copies made between the forget and that restore stay refused one slot at a time."""
    if role is not None and (role not in ROLES or not partial):
        raise ValueError("role %r of a restore with partial=%r" % (role, partial))
    if version is not None and p.born_version is not None and version <= p.born_version:
        return Pair()
    _check_options(p.deals)
    if partial and forget_refusal(p, version, role):          # R87: a copy made before a forget
        raise ValueError("restore_refused: a one-slot restore of copy %s made before forgetting "
                         "deals %s" % (version, forget_refusal(p, version, role)))
    if restore_refusal(p, version, role):
        raise ValueError("restore_refused: a master-only restore of copy %s across deals %s"
                         % (version, restore_refusal(p, version, role)))
    if timeline_refusal(p, version, role):
        raise ValueError("restore_refused: a one-slot restore of copy %s of another timeline, "
                         "deals %s" % (version, timeline_refusal(p, version, role)))
    mark = None if partial or not sure else _mark_of(p, version)
    if mark is not None:
        kept, digest, held = _on_mark(p, mark, version)
        _check_options(kept)
    else:
        kept, digest, held = _restored_deals(p, None if not sure else version, partial, role)
    if not partial and not sure:                             # R88: R79 (5) changed
        kept, held = _unsure_deals(p, version, kept, held)
    marks = prune_marks(p.restores, listed)
    last = max((m.copy for m in p.restores), default=None)
    # R87: a full restore of a copy made up to a forget takes the worlds back to before it; the
    # copies made since the forget (up to `newest`) still hold its deals in a state not known, so
    # the restore's own mark carries the forget on (their «Recupera slot» stays refused), even
    # when the deals come out as they went in
    carried = _forgot_from(p, version) if not partial and sure else ()
    if (sure and newest is not None and (tuple(kept) != p.deals or carried)
            and (last is None or newest > last)):           # R79 (2): never replaced
        marks = marks + (
            RestoreMark(newest, p.deals, p.b_digest, p.pending is not None or bool(p.blocked), carried),)
    elif carried and newest is not None and marks and marks[-1].copy == last:
        marks = marks[:-1] + (_with_forgot(marks[-1], carried),)   # R79 (2): it only learns them
    if partial and p.blocked == DEALS_UNKNOWN:               # R79 (3): the hold stays
        held, digest = True, None
    base, bases = None, ()
    if version is not None:
        base = _base_below(p.bases, version)
        later = [v for v, _sha in p.bases if v >= version]
        if partial and later:
            base = None
        bases = tuple(e for e in p.bases if e[0] < version) + (((later[0], None),) if later else ())
        if newest is not None and newest >= version:
            bases = tuple(e for e in bases if e[0] < newest) + ((newest, base),)
    out = Pair(a=p.a, b=p.b, born=p.born, born_on=p.born_on,
               birth_stage=p.birth_stage if p.born else "", born_version=p.born_version,
               base_sha256=base, bases=bases, deals=tuple(kept), next_deal=p.next_deal, b_digest=digest,
               restores=marks, binding=p.binding, prova_mark=p.prova_mark,
               # T14 fix round, m1: the season block stays the season block (fail closed); any other
               # base the restore lands on, or none, is not
               base_after_change=p.base_after_change and base is not None and base == p.base_sha256)
    if not held:
        return out
    if partial and p.blocked == DEALS_UNKNOWN:               # R79 (3): the same hold
        return dataclasses.replace(out, blocked=p.blocked, blocked_detail=p.blocked_detail)
    # R79 (4): a held mark does not put the deals back as they were: never named so
    back = mark.copy if mark is not None and mark.copy != version and not mark.held else None
    return dataclasses.replace(out, blocked=DEALS_UNKNOWN, blocked_detail=_hold_detail(
        (d.number for d in kept), version, _older_copy(out, version) if sure else None, back))


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _opt(d: dict, key: str, check):
    v = d.get(key)
    if v is not None and not check(v):
        raise TypeError("bad type for %s" % key)
    return v


def _str(v) -> bool:
    return isinstance(v, str)


def _blocks_from(raw) -> tuple[int, ...]:
    """The `region_blocks` of a pending: a list of ints (absent: none)."""
    if raw is None:
        return ()
    if not (isinstance(raw, list) and all(_is_int(k) for k in raw)):
        raise TypeError("region_blocks must be a list of ints")
    return tuple(raw)


def _pending_from_dict(d) -> Pending:
    if not isinstance(d, dict):
        raise TypeError("pending must be an object")
    role, recipe, sha, dump = d["role"], d["recipe"], d["written_sha256"], d["dump"]
    if not (_str(role) and _str(recipe) and _str(sha) and _is_int(dump)):
        raise TypeError("bad pending field")
    return Pending(role, recipe, sha, dump,
                   _opt(d, "version", _is_int), _opt(d, "b_digest", _str),
                   _opt(d, "region_sha256", _str), _blocks_from(d.get("region_blocks")),
                   _opt(d, "slot_sha256", _str))


def _bases_from(raw) -> tuple[tuple[int, str | None], ...]:
    """The `bases` entries of a pair file: [[version, sha256 or null], ...] by strictly
    rising version; anything else raises TypeError (the file becomes .rotto)."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise TypeError("bases must be a list")
    out = []
    for e in raw:
        if not (isinstance(e, list) and len(e) == 2 and _is_int(e[0])
                and (e[1] is None or _str(e[1]))):
            raise TypeError("bad base entry")
        if out and e[0] <= out[-1][0]:
            raise TypeError("base versions must rise")
        out.append((e[0], e[1]))
    return tuple(out)


_ISO_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_HEX_RE = re.compile(r"(?:[0-9a-fA-F]{2})*")
_DEAL_INTS = ("wage", "months", "other_player", "other_wage", "option_fee", "option_wage",
              "of_deal", "release_fee", "bonus_appearance", "bonus_win", "bonus_clean_sheet",
              "solidarity", "master_version", "slave_version")
_DEAL_DATES = ("contract_end", "loan_end", "other_contract_end", "option_end")
_ROW_KEYS = ("dev", "hist", "points")


def _iso_date(v) -> datetime.date:
    """A date written as YYYY-MM-DD; anything else raises TypeError or ValueError."""
    if not (_str(v) and _ISO_RE.fullmatch(v)):
        raise TypeError("a date must be YYYY-MM-DD")
    return datetime.date.fromisoformat(v)


def _rows_from(raw) -> OwnRows | None:
    """`OwnRows` from {"dev": hex, "hist": hex, "points": hex}, or None. The lengths
    are not checked here (Task 11's `layout.OWN_ROWS`)."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise TypeError("rows must be an object")
    parts = []
    for key in _ROW_KEYS:
        v = raw[key]
        if not (_str(v) and _HEX_RE.fullmatch(v)):
            raise TypeError("bad hex in rows")
        parts.append(bytes.fromhex(v))
    return OwnRows(*parts)


def _rows_to_dict(rows: OwnRows | None) -> dict | None:
    return None if rows is None else {key: getattr(rows, key).hex() for key in _ROW_KEYS}


def _deal_from_dict(d) -> Deal:
    if not isinstance(d, dict):
        raise TypeError("a deal must be an object")
    number, kind, player, fee, state = d["number"], d["kind"], d["player"], d["fee"], d["state"]
    if not (_is_int(number) and _is_int(player) and _is_int(fee)):
        raise TypeError("bad deal number, player or fee")
    if not (_str(kind) and kind in DEAL_KINDS and _str(state) and state in DEAL_STATES):
        raise TypeError("bad deal kind or state")
    fields = {key: _opt(d, key, _is_int) for key in _DEAL_INTS}
    for key in _DEAL_DATES:
        v = d.get(key)
        fields[key] = None if v is None else _iso_date(v)
    return Deal(number=number, kind=kind, date=_iso_date(d["date"]), player=player, fee=fee,
                rows=_rows_from(d.get("rows")), other_rows=_rows_from(d.get("other_rows")),
                state=state, master_digest=_opt(d, "master_digest", _str), **fields)


def _deal_list(raw, next_deal: int) -> tuple[Deal, ...]:
    """The deals of a list in a pair file: numbers distinct positive ints below `next_deal`,
    every option with its loan (ruling R55: an orphan option is not a pair); else raises."""
    if not isinstance(raw, list):
        raise TypeError("deals must be a list")
    found = tuple(_deal_from_dict(e) for e in raw)
    numbers = [x.number for x in found]
    if len(set(numbers)) != len(numbers) or not all(0 < n < next_deal for n in numbers):
        raise TypeError("deal numbers must be distinct, positive and below next_deal")
    _check_options(found)
    return found


def _deals_from(d: dict) -> tuple[tuple[Deal, ...], int]:
    """(deals, next_deal) of a pair file; a file without the keys: ((), 1). A deal or a
    counter that is not well formed raises (the file becomes .rotto): numbers must be
    distinct positive ints below `next_deal`, `next_deal` an int of at least 1, and every
    option must have its loan (ruling R55: an orphan option is not a pair)."""
    next_deal = d["next_deal"] if "next_deal" in d else 1
    raw = d["deals"] if "deals" in d else []
    if not (_is_int(next_deal) and next_deal >= 1):
        raise TypeError("next_deal must be an int of at least 1")
    return _deal_list(raw, next_deal), next_deal


def _marks_from(raw, next_deal: int, digests: bool) -> tuple[RestoreMark, ...]:
    """The restore marks of a pair file (R76, B-I-1): [{"copy": n, "deals": [...], "b_digest":
    str or null, "held": bool}, ...] by strictly rising copy; absent (a file of before the
    marks): (). Anything else raises (the file becomes .rotto). `digests` False (a file with
    no `digest_unit`): the marks' digests are stale too and dropped."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise TypeError("restores must be a list")
    out = []
    for e in raw:
        if not isinstance(e, dict):
            raise TypeError("a restore mark must be an object")
        copy, held = e["copy"], e.get("held", False)
        if not (_is_int(copy) and copy >= 1 and isinstance(held, bool)):
            raise TypeError("bad restore mark")
        if out and copy <= out[-1].copy:
            raise TypeError("restore marks must rise")
        digest = _opt(e, "b_digest", _str)
        # R87: `forgot` as a deal list; absent (a file of before R87): ()
        out.append(RestoreMark(copy, _deal_list(e.get("deals", []), next_deal),
                               digest if digests else None, held,
                               _deal_list(e.get("forgot", []), next_deal)))
    return tuple(out)


def _mark_to_dict(m: RestoreMark) -> dict:
    # R87: `forgot` is one more key; a reader of before R87 reads the others by name and
    # ignores it (the mark is then a plain held mark to it, as 14-4 wrote it)
    return {"copy": m.copy, "deals": [_deal_to_dict(x) for x in m.deals], "b_digest": m.b_digest,
            "held": m.held, "forgot": [_deal_to_dict(x) for x in m.forgot]}


def _deal_to_dict(x: Deal) -> dict:
    """Every field of `x`: dates in ISO, `OwnRows` as three hex strings, None as null."""
    out = {}
    for f in dataclasses.fields(Deal):
        v = getattr(x, f.name)
        if isinstance(v, datetime.date):
            v = v.isoformat()
        elif f.name in ("rows", "other_rows"):
            v = _rows_to_dict(v)
        out[f.name] = v
    return out


_BINDING_INTS = ("master_slot", "slave_slot")
_BINDING_STRS = ("save_dir", "master_file", "slave_file", "master_name", "slave_name")


def _binding_from(raw) -> Binding | None:
    """The `binding` of a pair file (R82): absent or null (a file of before F-6, or an
    empty pair) None; else an object with every field of `Binding`, slots ints of at least
    1, clubs ints or null; anything else raises (the file becomes .rotto)."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise TypeError("binding must be an object")
    for key in _BINDING_INTS:
        if not (_is_int(raw[key]) and raw[key] >= 1):
            raise TypeError("bad binding slot")
    for key in _BINDING_STRS:
        if not _str(raw[key]):
            raise TypeError("bad binding text")
    for key in ("master_club", "slave_club"):
        if raw[key] is not None and not _is_int(raw[key]):
            raise TypeError("bad binding club")
    return Binding(**{f.name: raw[f.name] for f in dataclasses.fields(Binding)})


def _pair_from_dict(d) -> Pair:
    if not isinstance(d, dict):
        raise TypeError("pair must be an object")
    born = d.get("born", False)
    stage = d.get("birth_stage", "")
    blocked = d.get("blocked", "")
    detail = d.get("blocked_detail", "")
    if not isinstance(born, bool) or stage not in BIRTH_STAGES:
        raise TypeError("bad born or birth_stage")
    if not (_str(blocked) and _str(detail)):
        raise TypeError("bad blocked")
    born_on = _opt(d, "born_on", _str)
    pending = d.get("pending")
    digest = _opt(d, "b_digest", _str)
    pend = None if pending is None else _pending_from_dict(pending)
    if d.get("digest_unit") != DIGEST_UNIT:      # written before 2851dc3: stale digests
        digest = None
        if pend is not None:
            pend = dataclasses.replace(pend, b_digest=None)
    deals, next_deal = _deals_from(d)
    return Pair(a=_opt(d, "a", _is_int), b=_opt(d, "b", _is_int), born=born,
                born_on=None if born_on is None else datetime.date.fromisoformat(born_on),
                birth_stage=stage, b_digest=digest,
                pending=pend,
                blocked=blocked, blocked_detail=detail,
                born_version=_opt(d, "born_version", _is_int),
                base_sha256=_opt(d, "base_sha256", _str),
                base_date=_date_from(_opt(d, "base_date", _str)),
                base_after_change=_after_change_from(d.get("base_after_change", False)),
                bases=_bases_from(d.get("bases")), deals=deals, next_deal=next_deal,
                restores=_marks_from(d.get("restores"), next_deal,
                                     d.get("digest_unit") == DIGEST_UNIT),
                binding=_binding_from(d.get("binding")),
                prova_mark=_prova_mark_from(d.get("test_pair")))


def _after_change_from(raw) -> bool:
    if not isinstance(raw, bool):
        raise TypeError("base_after_change must be a boolean")
    return raw


def _date_from(raw: str | None) -> datetime.date | None:
    return None if raw is None else datetime.date.fromisoformat(raw)


def _prova_mark_from(raw) -> ProvaMark | None:
    """The "coppia di prova" mark of a pair file (key "test_pair"): absent or null (an unmarked
    pair, every file of before the marker) None; else an object with every field of `ProvaMark`:
    `origin` in PROVA_ORIGINS, `marked_on` YYYY-MM-DD, `seed` a string not empty exactly for
    "seed", the two folders absolute strings (as `bind` and `mark_prova` write them: F-8, F-9),
    slots ints of at least 1, clubs ints; anything else raises
    (the file becomes .rotto). A mark with no binding loads: it is held (`prova_differences`)."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise TypeError("test_pair must be an object")
    origin, seed = raw["origin"], raw["seed"]
    if not (_str(origin) and origin in PROVA_ORIGINS):
        raise TypeError("bad test_pair origin")
    if not (_str(seed) and bool(seed) == (origin == "seed")):
        raise TypeError("bad test_pair seed")
    for key in ("pair_dir", "save_dir"):
        if not _str(raw[key]):
            raise TypeError("bad test_pair folder")
        # F-8 (m-4), F-9 (m-6, the save folder too): never resolved against the reader's folder
        if not os.path.isabs(raw[key]):
            raise TypeError("test_pair folder not absolute")
    for key in ("master_slot", "slave_slot"):
        if not (_is_int(raw[key]) and raw[key] >= 1):
            raise TypeError("bad test_pair slot")
    for key in ("master_club", "slave_club"):
        if not _is_int(raw[key]):
            raise TypeError("bad test_pair club")
    return ProvaMark(origin, _iso_date(raw["marked_on"]), seed, raw["pair_dir"], raw["save_dir"],
                     raw["master_slot"], raw["slave_slot"], raw["master_club"], raw["slave_club"])


def _prova_mark_to_dict(m: ProvaMark | None) -> dict | None:
    if m is None:
        return None
    return dict(dataclasses.asdict(m), marked_on=m.marked_on.isoformat())


# The states of a pair file (`peek`, `load_state`).
OK = "ok"                  # read, a valid pair
MISSING = "missing"        # no file: no pair yet
HELD = "held"              # a <path>.rotto is on disk: whatever <path> holds does not count
UNREADABLE = "unreadable"  # opening or reading it failed now (OSError): not known, not touched
INVALID = "invalid"        # read, and not a valid pair (malformed JSON, a wrong type, an entry)


def _read(path: str) -> tuple[Pair | None, str, str, bool]:
    """(pair, state, detail, reset) of the pair file; never renames or writes
    anything. `pair` only with OK; `detail` the error of UNREADABLE or INVALID;
    `reset`: a stored `b_digest` was dropped because the file has no `digest_unit`."""
    if os.path.exists(path + ".rotto"):          # the hold outlives the run that set it
        return None, HELD, "", False
    try:
        # F-5: a sharing violation is retried for a moment (fileio)
        text = fileio.read_bytes(path).decode("utf-8-sig")
    except FileNotFoundError:
        return None, MISSING, "", False
    except UnicodeDecodeError as e:              # read, and not text: content, not access
        return None, INVALID, str(e), False
    except fileio.Unreadable as e:               # a sharing or permission error: not now
        # m-1 (R76): the plain phrase of `fileio.Unreadable`, never «[Errno 13] … 'C:\\…'»
        return None, UNREADABLE, str(e), False
    try:
        raw = json.loads(text)
        p = _pair_from_dict(raw)
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return None, INVALID, str(e) or type(e).__name__, False
    reset = (isinstance(raw, dict) and raw.get("digest_unit") != DIGEST_UNIT
             and raw.get("b_digest") is not None)
    return p, OK, "", reset


def peek(path: str) -> tuple[Pair | None, str]:
    """The pair file as it is, for a reader that holds no right to change it (a
    command that runs with the window open): (the pair, OK) when it reads, else
    (None, MISSING / HELD / UNREADABLE / INVALID). Never renames, never writes:
    an INVALID file is left where it is."""
    p, state, _detail, _reset = _read(path)
    return p, state


def peek_detail(path: str) -> tuple[Pair | None, str, str]:
    """`peek`, and the error of an UNREADABLE or INVALID file ("" otherwise), for
    the text that tells it."""
    p, state, detail, _reset = _read(path)
    return p, state, detail


def load_state(path: str) -> tuple[Pair, str, str, bool]:
    """The pair file for its one writer (the window, or a command that holds the
    mutex): (pair, state, detail, reset), the pair empty unless OK. Only content
    that was read and is not a valid pair is set aside as <path>.rotto (state
    HELD from then on); a file that cannot be opened or read now (UNREADABLE) is
    not touched: the caller holds the pair for its run only, and the next start
    reads the file again. `reset`: as `load_full`."""
    p, state, detail, reset = _read(path)
    if state == INVALID:
        try:
            fileio.replace(path, path + ".rotto")
        except OSError:
            pass
        return Pair(), HELD, detail, False
    return (p if p is not None else Pair()), state, detail, reset


def load(path: str) -> Pair:
    """Read the pair file. A missing file gives an empty Pair. A malformed file
    is renamed to <path>.rotto and gives an empty Pair; one that cannot be read
    now gives an empty Pair and stays where it is (`load_state`)."""
    return load_checked(path)[0]


def load_checked(path: str) -> tuple[Pair, bool]:
    """`load`, and whether the pair is held: the file was malformed (set aside as
    <path>.rotto), or such a <path>.rotto is still there from an earlier run,
    whatever <path> holds now, or the file cannot be read now (not touched). The
    caller then knows the empty Pair stands for a state that is not known."""
    p, broken, _reset = load_full(path)
    return p, broken


def clear_broken(path: str) -> None:
    """End the hold of a broken pair file (a restore or a forget): <path>.rotto is
    renamed to <path>.rotto.<n>, n the first free number from 1. Never deleted, so
    the user can still look at it. Nothing to do when there is no such file."""
    rotto = path + ".rotto"
    if not os.path.exists(rotto):
        return
    n = 1
    while os.path.exists("%s.%d" % (rotto, n)):
        n += 1
    fileio.replace(rotto, "%s.%d" % (rotto, n))      # retried; `fileio.Busy` when it still fails


def load_full(path: str) -> tuple[Pair, bool, bool]:
    """`load_checked`, and whether a stored `b_digest` was dropped because the file
    has no `digest_unit` (the caller tells the user the squad check is redone)."""
    p, state, _detail, reset = load_state(path)
    return p, state in (HELD, UNREADABLE), reset


def save(p: Pair, path: str) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    data = {
        "a": p.a, "b": p.b, "born": p.born,
        "born_on": None if p.born_on is None else p.born_on.isoformat(),
        "birth_stage": p.birth_stage, "b_digest": p.b_digest,
        "pending": None if p.pending is None else dataclasses.asdict(p.pending),
        "blocked": p.blocked, "blocked_detail": p.blocked_detail,
        "born_version": p.born_version, "digest_unit": p.digest_unit,
        "base_sha256": p.base_sha256,
        "base_date": None if p.base_date is None else p.base_date.isoformat(),
        "base_after_change": p.base_after_change,
        "bases": [[v, sha] for v, sha in p.bases],
        "deals": [_deal_to_dict(x) for x in p.deals], "next_deal": p.next_deal,
        "restores": [_mark_to_dict(m) for m in p.restores],
        # F-6 (R82): an object the loaders of before F-6 ignore (they read keys by name)
        "binding": None if p.binding is None else dataclasses.asdict(p.binding),
        # the "coppia di prova" mark: null, or an object (`marked_on` in ISO). A loader of before
        # the marker ignores the key, and its next save drops it (procedure rule R-1)
        "test_pair": _prova_mark_to_dict(p.prova_mark),
    }
    # F-5: the replace retried; `fileio.Busy` when another program still holds the file
    fileio.write_atomic(path, json.dumps(data, ensure_ascii=False, indent=2), prefix=".dualml-")


class WrittenStore:
    """The last block written into a world, kept (one at a time) until it is
    verified after a reload; one base of `BaseStore` with its own `name`; with
    `size` REGION_SIZE, an outside region (`tables_store`, `tables_before_store`)."""

    def __init__(self, root: str, name: str = WRITTEN_NAME, size: int = blockmap.SIZE):
        self.root = root
        self.name = name
        self.size = size

    def _path(self) -> str:
        return os.path.join(self.root, self.name)

    def save(self, block: bytes) -> str:
        packed, sha = snapshots.pack(block)
        os.makedirs(self.root, exist_ok=True)
        snapshots.atomic_write(self._path(), packed)
        return sha

    def load(self, sha256: str) -> bytes | None:
        """The stored block, or None when there is none or it is not intact with this
        hash. A file that exists but cannot be read now (another program holds it,
        after the retries): `fileio.Unreadable` (F-5b, ruling R73), never None, which
        would make a check of the pending write say "differs"."""
        try:
            packed = fileio.read_bytes(self._path())
        except FileNotFoundError:
            return None
        return snapshots.unpack(packed, len(packed), sha256, self.size)

    def clear(self) -> bool:
        """Remove the stored block, retried (F-5b): True once it is gone; False when
        another program still holds it, which is harmless (the next save replaces
        it, every load checks the hash). Never raises."""
        return fileio.discard(self._path())


class BaseStore:
    """The bases (ruling R10): one `WrittenStore` per base, `base-<sha256>.bin.z`; the
    pair file holds the hashes (`Pair.bases`) and every load checks one. The one base
    of a pair file of before R10 is read from BASE_NAME."""

    def __init__(self, root: str):
        self.root = root

    @staticmethod
    def _name(sha256: str) -> str:
        return "%s%s%s" % (_BASE_PREFIX, sha256, _BASE_SUFFIX)

    def save(self, block: bytes) -> str:
        sha = hashlib.sha256(block).hexdigest()
        return WrittenStore(self.root, self._name(sha)).save(block)

    def load(self, sha256: str) -> bytes | None:
        """The base of this hash, None unless a file holds it intact."""
        if not isinstance(sha256, str) or not _SHA_RE.fullmatch(sha256):
            return None
        found = WrittenStore(self.root, self._name(sha256)).load(sha256)
        if found is None:
            found = WrittenStore(self.root, BASE_NAME).load(sha256)
        return found

    def prune(self, keep) -> None:
        """Best effort: remove the base files whose hash is not in `keep`, and the
        BASE_NAME file once every kept base has its own file."""
        try:
            entries = os.listdir(self.root)
        except OSError:
            return
        own = {e[len(_BASE_PREFIX):-len(_BASE_SUFFIX)] for e in entries
               if e.startswith(_BASE_PREFIX) and e.endswith(_BASE_SUFFIX)}
        doomed = [self._name(sha) for sha in own if sha not in keep]
        if BASE_NAME in entries and all(sha in own for sha in keep):
            doomed.append(BASE_NAME)
        for name in doomed:
            try:
                os.remove(os.path.join(self.root, name))
            except OSError:
                pass


def tables_store(written) -> WrittenStore | None:
    """The store of the outside region written with a transplant (TABLES_NAME), in
    the folder of the store `written`; None when `written` has no folder."""
    root = getattr(written, "root", None)
    return WrittenStore(root, TABLES_NAME, L.REGION_SIZE) if isinstance(root, str) else None


def tables_before_store(written) -> WrittenStore | None:
    """The store of the whole outside region before its write (TABLES_BEFORE_NAME,
    design sec 7's copy), in the folder of the store `written`; None when `written`
    has no folder."""
    root = getattr(written, "root", None)
    return WrittenStore(root, TABLES_BEFORE_NAME, L.REGION_SIZE) if isinstance(root, str) else None


def base_store(written) -> BaseStore | None:
    """The store of the bases, in the folder of the store `written`; None when
    `written` has no folder (a store in memory): then no base is kept."""
    root = getattr(written, "root", None)
    return BaseStore(root) if isinstance(root, str) else None
