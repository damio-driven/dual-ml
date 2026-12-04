"""Compressed snapshots of the Master League block, one per world role, and of
the outside region (displayed tables, scorers, assists; sec R 3) next to it."""
import dataclasses
import datetime
import hashlib
import json
import os
import zlib

from . import blockmap, config, fileio
from .sync import layout as L

_TMP_PREFIX = ".snap-"
_TMP_SUFFIX = ".tmp"
_REGION_NAME = "_tabelle"     # <role>_tabelle.bin.z / .json: the region's photograph


@dataclasses.dataclass(frozen=True)
class SnapshotInfo:
    role: str
    date: datetime.date
    save_sha256: str          # sha256 of the save file this block belongs to
    taken: datetime.datetime


def atomic_write(path: str, data: bytes) -> None:
    """Write `data` to `path` through a temp file in the same folder
    (`fileio.write_atomic`: the replace retried, `fileio.Busy` when another
    program still holds the file); no temp file stays behind on failure unless
    it cannot be removed either (`remove_leftover_temps` takes it later)."""
    fileio.write_atomic(path, bytes(data), prefix=_TMP_PREFIX, suffix=_TMP_SUFFIX)


def remove_leftover_temps(root: str) -> None:
    """Delete the temp files an interrupted atomic_write left in `root`."""
    try:
        names = os.listdir(root)
    except OSError:
        return
    for name in names:
        if name.startswith(_TMP_PREFIX) and name.endswith(_TMP_SUFFIX):
            fileio.discard(os.path.join(root, name))       # retried; never raises


def pack(block: bytes) -> tuple[bytes, str]:
    """(compressed block, sha256 of the block)."""
    return zlib.compress(block, 1), hashlib.sha256(block).hexdigest()


def unpack(packed: bytes, packed_size: int, block_sha256: str,
           size: int = blockmap.SIZE) -> bytes | None:
    """The block (or region: `size` bytes), or None if the data is not exactly
    one intact block (region)."""
    if len(packed) != packed_size:
        return None
    decomp = zlib.decompressobj()
    try:
        block = decomp.decompress(packed, size + 1)
    except zlib.error:
        return None
    if len(block) != size:
        return None
    if decomp.unconsumed_tail or decomp.unused_data or not decomp.eof:
        return None
    if hashlib.sha256(block).hexdigest() != block_sha256:
        return None
    return block


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_meta(role: str, meta, size: int = blockmap.SIZE) -> tuple[SnapshotInfo, dict] | None:
    """Validate every key of a snapshot JSON (of `size` bytes); None if any is
    missing or mistyped."""
    if not isinstance(meta, dict):
        return None
    try:
        if meta["role"] != role:
            return None
        if not isinstance(meta["save_sha256"], str):
            return None
        if not isinstance(meta["block_sha256"], str):
            return None
        if not _is_int(meta["size"]) or meta["size"] != size:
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

    def _paths(self, role: str, name: str = "") -> tuple[str, str]:
        return (os.path.join(self.root, role + name + ".bin.z"),
                os.path.join(self.root, role + name + ".json"))

    def _remove_leftover_temps(self) -> None:
        remove_leftover_temps(self.root)

    def save(self, role: str, block: bytes, date: datetime.date,
             save_sha256: str) -> SnapshotInfo:
        return self._save(role, "", block, blockmap.SIZE, "block", date, save_sha256)

    def save_region(self, role: str, region: bytes, date: datetime.date,
                    save_sha256: str) -> SnapshotInfo:
        """The outside region's photograph of `role`'s world, with the date and
        save hash of the block photograph taken with it. ValueError for an
        unknown role or a region that is not REGION_SIZE bytes."""
        return self._save(role, _REGION_NAME, region, L.REGION_SIZE, "region", date, save_sha256)

    def _save(self, role: str, name: str, block: bytes, size: int, what: str,
              date: datetime.date, save_sha256: str) -> SnapshotInfo:
        if role not in config.ROLES:
            raise ValueError("unknown role: %r" % role)
        if len(block) != size:
            raise ValueError("%s must be %d bytes" % (what, size))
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
        bin_path, json_path = self._paths(role, name)
        atomic_write(bin_path, packed)
        atomic_write(json_path, json.dumps(meta, indent=2).encode("utf-8"))
        return info

    def _read_meta(self, role: str, name: str = "",
                   size: int = blockmap.SIZE) -> tuple[SnapshotInfo, dict] | None:
        """(info, meta) of `role`'s photograph, None when there is none or it is not whole.
        F-5 (R76, m-2): the JSON is read through `fileio` (retried); one that exists but
        cannot be read now raises `fileio.Unreadable` - never None, which would say "no
        photograph" for a file another program holds a moment."""
        if role not in config.ROLES:
            return None
        bin_path, json_path = self._paths(role, name)
        try:
            raw = fileio.read_bytes(json_path)
        except FileNotFoundError:
            return None
        try:
            found = _parse_meta(role, json.loads(raw.decode("utf-8")), size)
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
        return self._load(role, "", blockmap.SIZE)

    def region_info(self, role: str) -> SnapshotInfo | None:
        found = self._read_meta(role, _REGION_NAME, L.REGION_SIZE)
        return found[0] if found else None

    def load_region(self, role: str) -> tuple[bytes, SnapshotInfo] | None:
        return self._load(role, _REGION_NAME, L.REGION_SIZE)

    def _load(self, role: str, name: str, size: int) -> tuple[bytes, SnapshotInfo] | None:
        """The photograph, None when there is none or it is not whole; `fileio.Unreadable`
        when a file of it exists but cannot be read now (F-5, m-2)."""
        found = self._read_meta(role, name, size)
        if found is None:
            return None
        info, meta = found
        try:
            packed = fileio.read_bytes(self._paths(role, name)[0])
        except FileNotFoundError:
            return None
        block = unpack(packed, meta["packed_size"], meta["block_sha256"], size)
        if block is None:
            return None
        return block, info
