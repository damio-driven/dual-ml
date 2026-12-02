"""The small on-disk state of the pair of Master League saves (coppia.json) and
the store of the last written block awaiting verification."""
import dataclasses
import datetime
import json
import os
import tempfile

from dualml import snapshots

BIRTH_STAGES = ("", "slave_done")
WRITTEN_NAME = "scritto.bin.z"
BASE_NAME = "base.bin.z"         # the base: the world the slave last received (`base_store`)
DIGEST_UNIT = 2                  # the digest of `overlay.club_digest` as of 2851dc3


@dataclasses.dataclass(frozen=True)
class Pending:
    """A block written into `role`'s world, saved or not, not yet verified after
    a reload. `dump` is the predump taken before the write. `b_digest`: club
    B's digest the check stores once the write is verified, None to keep the
    pair's (decided at write time: `appsync.pending_digest`)."""
    role: str
    recipe: str
    written_sha256: str
    dump: int
    version: int | None
    b_digest: str | None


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


def forget(p: Pair) -> Pair:
    """The registration changed: nothing about the old pair holds."""
    return Pair()


def after_restore(p: Pair, version: int | None = None) -> Pair:
    """Backup `version` was restored (None: not known). When the files restored
    predate the birth (`version` <= `born_version`, both known): nothing about
    the pair holds. Otherwise keep the clubs, the birth and `born_version`,
    drop what described the state of the worlds; a pair not born also starts
    its birth again (the restored files may not hold the slave's birth)."""
    if version is not None and p.born_version is not None and version <= p.born_version:
        return Pair()
    return Pair(a=p.a, b=p.b, born=p.born, born_on=p.born_on,
                birth_stage=p.birth_stage if p.born else "", born_version=p.born_version)


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _opt(d: dict, key: str, check):
    v = d.get(key)
    if v is not None and not check(v):
        raise TypeError("bad type for %s" % key)
    return v


def _str(v) -> bool:
    return isinstance(v, str)


def _pending_from_dict(d) -> Pending:
    if not isinstance(d, dict):
        raise TypeError("pending must be an object")
    role, recipe, sha, dump = d["role"], d["recipe"], d["written_sha256"], d["dump"]
    if not (_str(role) and _str(recipe) and _str(sha) and _is_int(dump)):
        raise TypeError("bad pending field")
    return Pending(role, recipe, sha, dump,
                   _opt(d, "version", _is_int), _opt(d, "b_digest", _str))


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
    return Pair(a=_opt(d, "a", _is_int), b=_opt(d, "b", _is_int), born=born,
                born_on=None if born_on is None else datetime.date.fromisoformat(born_on),
                birth_stage=stage, b_digest=digest,
                pending=pend,
                blocked=blocked, blocked_detail=detail,
                born_version=_opt(d, "born_version", _is_int),
                base_sha256=_opt(d, "base_sha256", _str))


def load(path: str) -> Pair:
    """Read the pair file. A missing file gives an empty Pair. An unreadable or
    malformed file is renamed to <path>.rotto and gives an empty Pair."""
    return load_checked(path)[0]


def load_checked(path: str) -> tuple[Pair, bool]:
    """`load`, and whether the file was there but unreadable or malformed (set
    aside as <path>.rotto): the caller then knows the empty Pair stands for a
    state that is not known."""
    p, broken, _reset = load_full(path)
    return p, broken


def load_full(path: str) -> tuple[Pair, bool, bool]:
    """`load_checked`, and whether a stored `b_digest` was dropped because the file
    has no `digest_unit` (the caller tells the user the squad check is redone)."""
    if not os.path.exists(path):
        return Pair(), False, False
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            raw = json.load(f)
        p = _pair_from_dict(raw)
        reset = (isinstance(raw, dict) and raw.get("digest_unit") != DIGEST_UNIT
                 and raw.get("b_digest") is not None)
        return p, False, reset
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        try:
            os.replace(path, path + ".rotto")
        except OSError:
            pass
        return Pair(), True, False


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
    }
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".dualml-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


class WrittenStore:
    """The last block written into a world, kept (one at a time) until it is
    verified after a reload; with `name` = BASE_NAME, the base (`base_store`)."""

    def __init__(self, root: str, name: str = WRITTEN_NAME):
        self.root = root
        self.name = name

    def _path(self) -> str:
        return os.path.join(self.root, self.name)

    def save(self, block: bytes) -> str:
        packed, sha = snapshots.pack(block)
        os.makedirs(self.root, exist_ok=True)
        snapshots.atomic_write(self._path(), packed)
        return sha

    def load(self, sha256: str) -> bytes | None:
        """The stored block, or None unless it is intact and has this hash."""
        try:
            with open(self._path(), "rb") as f:
                packed = f.read()
        except OSError:
            return None
        return snapshots.unpack(packed, len(packed), sha256)

    def clear(self) -> None:
        try:
            os.remove(self._path())
        except FileNotFoundError:
            pass


def base_store(written) -> WrittenStore | None:
    """The store of the base, in the folder of the store `written` (BASE_NAME); None
    when `written` has no folder (a store in memory): then no base is kept."""
    root = getattr(written, "root", None)
    return WrittenStore(root, BASE_NAME) if isinstance(root, str) else None
