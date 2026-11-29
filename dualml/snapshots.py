"""Compressed snapshots of the Master League block, one per world role."""
import dataclasses
import datetime
import hashlib
import json
import os
import tempfile
import zlib

from . import blockmap, config

_TMP_PREFIX = ".snap-"
_TMP_SUFFIX = ".tmp"


@dataclasses.dataclass(frozen=True)
class SnapshotInfo:
    role: str
    date: datetime.date
    save_sha256: str          # sha256 of the save file this block belongs to
    taken: datetime.datetime


def atomic_write(path: str, data: bytes) -> None:
    """Write `data` to `path` through a temp file in the same folder; no
    temp file stays behind on failure."""
    folder = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=_TMP_PREFIX, suffix=_TMP_SUFFIX)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def remove_leftover_temps(root: str) -> None:
    """Delete the temp files an interrupted atomic_write left in `root`."""
    try:
        names = os.listdir(root)
    except OSError:
        return
    for name in names:
        if name.startswith(_TMP_PREFIX) and name.endswith(_TMP_SUFFIX):
            try:
                os.remove(os.path.join(root, name))
            except OSError:
                pass


def pack(block: bytes) -> tuple[bytes, str]:
    """(compressed block, sha256 of the block)."""
    return zlib.compress(block, 1), hashlib.sha256(block).hexdigest()


def unpack(packed: bytes, packed_size: int, block_sha256: str) -> bytes | None:
    """The block, or None if the data is not exactly one intact block."""
    if len(packed) != packed_size:
        return None
    decomp = zlib.decompressobj()
    try:
        block = decomp.decompress(packed, blockmap.SIZE + 1)
    except zlib.error:
        return None
    if len(block) != blockmap.SIZE:
        return None
    if decomp.unconsumed_tail or decomp.unused_data or not decomp.eof:
        return None
    if hashlib.sha256(block).hexdigest() != block_sha256:
        return None
    return block


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_meta(role: str, meta) -> tuple[SnapshotInfo, dict] | None:
    """Validate every key of a snapshot JSON; None if any is missing or mistyped."""
    if not isinstance(meta, dict):
        return None
    try:
        if meta["role"] != role:
            return None
        if not isinstance(meta["save_sha256"], str):
            return None
        if not isinstance(meta["block_sha256"], str):
            return None
        if not _is_int(meta["size"]) or meta["size"] != blockmap.SIZE:
            return None
        if not _is_int(meta["packed_size"]):
            return None
        info = SnapshotInfo(role,
                            datetime.date.fromisoformat(meta["date"]),
                            meta["save_sha256"],
                            datetime.datetime.fromisoformat(meta["taken"]))
    except (KeyError, TypeError, ValueError):
        return None
    return info, meta


class SnapshotStore:
    def __init__(self, root: str):
        self.root = root

    def _paths(self, role: str) -> tuple[str, str]:
        return (os.path.join(self.root, role + ".bin.z"),
                os.path.join(self.root, role + ".json"))

    def _remove_leftover_temps(self) -> None:
        remove_leftover_temps(self.root)

    def save(self, role: str, block: bytes, date: datetime.date,
             save_sha256: str) -> SnapshotInfo:
        if role not in config.ROLES:
            raise ValueError("unknown role: %r" % role)
        if len(block) != blockmap.SIZE:
            raise ValueError("block must be %d bytes" % blockmap.SIZE)
        os.makedirs(self.root, exist_ok=True)
        self._remove_leftover_temps()
        info = SnapshotInfo(role, date, save_sha256,
                            datetime.datetime.now())
        packed, block_sha = pack(block)
        meta = {
            "role": role,
            "date": date.isoformat(),
            "save_sha256": save_sha256,
            "taken": info.taken.isoformat(),
            "size": len(block),
            "block_sha256": block_sha,
            "packed_size": len(packed),
        }
        bin_path, json_path = self._paths(role)
        atomic_write(bin_path, packed)
        atomic_write(json_path, json.dumps(meta, indent=2).encode("utf-8"))
        return info

    def _read_meta(self, role: str) -> tuple[SnapshotInfo, dict] | None:
        if role not in config.ROLES:
            return None
        bin_path, json_path = self._paths(role)
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                found = _parse_meta(role, json.load(f))
            if found is None:
                return None
            # cheap check that the .bin.z belongs to this JSON; no decompression
            if not os.path.isfile(bin_path):
                return None
            if os.path.getsize(bin_path) != found[1]["packed_size"]:
                return None
            return found
        except (OSError, ValueError, RecursionError):
            return None

    def info(self, role: str) -> SnapshotInfo | None:
        found = self._read_meta(role)
        return found[0] if found else None

    def load(self, role: str) -> tuple[bytes, SnapshotInfo] | None:
        found = self._read_meta(role)
        if found is None:
            return None
        info, meta = found
        try:
            with open(self._paths(role)[0], "rb") as f:
                packed = f.read()
        except OSError:
            return None
        block = unpack(packed, meta["packed_size"], meta["block_sha256"])
        if block is None:
            return None
        return block, info
