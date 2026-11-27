"""Compressed snapshots of the Master League block, one per world role."""
import dataclasses
import datetime
import hashlib
import json
import os
import tempfile
import zlib

from . import blockmap, config


@dataclasses.dataclass(frozen=True)
class SnapshotInfo:
    role: str
    date: datetime.date
    save_sha256: str          # sha256 of the save file this block belongs to
    taken: datetime.datetime


def _atomic_write(path: str, data: bytes) -> None:
    folder = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".snap-", suffix=".tmp")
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


class SnapshotStore:
    def __init__(self, root: str):
        self.root = root

    def _paths(self, role: str) -> tuple[str, str]:
        return (os.path.join(self.root, role + ".bin.z"),
                os.path.join(self.root, role + ".json"))

    def save(self, role: str, block: bytes, date: datetime.date,
             save_sha256: str) -> SnapshotInfo:
        if role not in config.ROLES:
            raise ValueError("unknown role: %r" % role)
        if len(block) != blockmap.SIZE:
            raise ValueError("block must be %d bytes" % blockmap.SIZE)
        os.makedirs(self.root, exist_ok=True)
        info = SnapshotInfo(role, date, save_sha256,
                            datetime.datetime.now())
        meta = {
            "role": role,
            "date": date.isoformat(),
            "save_sha256": save_sha256,
            "taken": info.taken.isoformat(),
            "size": len(block),
            "block_sha256": hashlib.sha256(block).hexdigest(),
        }
        bin_path, json_path = self._paths(role)
        _atomic_write(bin_path, zlib.compress(block, 1))
        _atomic_write(json_path, json.dumps(meta, indent=2).encode("utf-8"))
        return info

    def _read_meta(self, role: str) -> tuple[SnapshotInfo, dict] | None:
        if role not in config.ROLES:
            return None
        bin_path, json_path = self._paths(role)
        if not os.path.isfile(bin_path):
            return None
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            if meta["role"] != role or meta["size"] != blockmap.SIZE:
                return None
            info = SnapshotInfo(role, datetime.date.fromisoformat(meta["date"]),
                                meta["save_sha256"],
                                datetime.datetime.fromisoformat(meta["taken"]))
            if not isinstance(info.save_sha256, str):
                return None
            return info, meta
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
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
                block = zlib.decompress(f.read())
        except (OSError, zlib.error):
            return None
        if len(block) != meta["size"]:
            return None
        if hashlib.sha256(block).hexdigest() != meta["block_sha256"]:
            return None
        return block, info
