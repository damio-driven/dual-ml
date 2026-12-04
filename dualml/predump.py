"""Numbered compressed dumps of the Master League block, taken before every
automatic switch. Same file format and atomic write as snapshots."""
import dataclasses
import datetime
import json
import os
import re

from . import blockmap, config, fileio, snapshots

KEEP = 10

_NAME_RE = re.compile(r"(\d{6})(?:\.json|\.bin\.z)")


@dataclasses.dataclass(frozen=True)
class DumpInfo:
    number: int
    role: str
    club_token: int
    club_name: str
    date: datetime.date       # date of the world inside the block
    taken: datetime.datetime


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_meta(number: int, meta) -> tuple[DumpInfo, dict] | None:
    """Validate every key of a dump JSON; None if any is missing or mistyped."""
    if not isinstance(meta, dict):
        return None
    try:
        if meta["number"] != number or not _is_int(meta["number"]):
            return None
        if meta["role"] not in config.ROLES:
            return None
        if not _is_int(meta["club_token"]) or not isinstance(meta["club_name"], str):
            return None
        if not isinstance(meta["block_sha256"], str):
            return None
        if not _is_int(meta["size"]) or meta["size"] != blockmap.SIZE:
            return None
        if not _is_int(meta["packed_size"]):
            return None
        info = DumpInfo(number, meta["role"], meta["club_token"], meta["club_name"],
                        datetime.date.fromisoformat(meta["date"]),
                        datetime.datetime.fromisoformat(meta["taken"]))
    except (KeyError, TypeError, ValueError):
        return None
    return info, meta


class PreDumpStore:
    def __init__(self, root: str, keep: int = KEEP):
        self.root = root
        self.keep = keep

    def _paths(self, number: int) -> tuple[str, str]:
        base = os.path.join(self.root, "%06d" % number)
        return base + ".bin.z", base + ".json"

    def _next_number(self) -> int:
        """One more than the highest number on disk, even from broken entries."""
        try:
            names = os.listdir(self.root)
        except OSError:
            return 1
        found = [int(m.group(1)) for m in map(_NAME_RE.fullmatch, names) if m]
        return max(found, default=0) + 1

    def save(self, role: str, club_token: int, club_name: str, block: bytes,
             date: datetime.date, *, protect: int | None = None) -> DumpInfo:
        """Write the dump, then rotate. OSError / ValueError if it could not be
        written; nothing partial stays on disk. The dump numbered `protect`
        is never deleted by this rotation (the store may then hold keep + 1
        dumps until the next plain save)."""
        if role not in config.ROLES:
            raise ValueError("unknown role: %r" % role)
        if len(block) != blockmap.SIZE:
            raise ValueError("block must be %d bytes" % blockmap.SIZE)
        os.makedirs(self.root, exist_ok=True)
        snapshots.remove_leftover_temps(self.root)
        number = self._next_number()
        info = DumpInfo(number, role, club_token, club_name, date, datetime.datetime.now())
        packed, block_sha = snapshots.pack(block)
        meta = {
            "number": number,
            "role": role,
            "club_token": club_token,
            "club_name": club_name,
            "date": date.isoformat(),
            "taken": info.taken.isoformat(),
            "size": len(block),
            "block_sha256": block_sha,
            "packed_size": len(packed),
        }
        bin_path, json_path = self._paths(number)
        try:
            snapshots.atomic_write(bin_path, packed)
            snapshots.atomic_write(json_path, json.dumps(meta, indent=2).encode("utf-8"))
        except BaseException:
            for path in (json_path, bin_path):
                try:
                    os.remove(path)
                except OSError:
                    pass
            raise
        self._rotate(protect)
        return info

    def _rotate(self, protect: int | None = None) -> None:
        """Delete the oldest dumps beyond `keep`, never the newest one nor
        `protect`. An error here is ignored: the new dump is already safe."""
        try:
            numbers = [i.number for i in self.list()]
            for n in numbers[:max(len(numbers) - max(self.keep, 1), 0)]:
                if n == protect:
                    continue
                for path in reversed(self._paths(n)):   # the JSON first
                    try:
                        os.remove(path)
                    except OSError:
                        pass
        except Exception:
            pass

    def _read_meta(self, number: int) -> tuple[DumpInfo, dict] | None:
        bin_path, json_path = self._paths(number)
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                found = _parse_meta(number, json.load(f))
            if found is None or not os.path.isfile(bin_path):
                return None
            if os.path.getsize(bin_path) != found[1]["packed_size"]:
                return None
            return found
        except (OSError, ValueError, RecursionError):
            return None

    def list(self) -> list[DumpInfo]:
        """Intact-looking dumps, ascending by number. Never raises."""
        try:
            names = os.listdir(self.root)
        except OSError:
            return []
        numbers = sorted({int(m.group(1)) for m in map(_NAME_RE.fullmatch, names) if m})
        out = []
        for n in numbers:
            found = self._read_meta(n)
            if found is not None:
                out.append(found[0])
        return out

    def load(self, number: int) -> tuple[bytes, DumpInfo] | None:
        """The block and its info; None if missing, broken or not matching its
        fingerprint. A file of the dump that exists but cannot be read now (another
        program holds it, after the retries): `fileio.Unreadable` (F-5b, ruling R73),
        never None, which would turn a "lost" check into "differs"."""
        bin_path, json_path = self._paths(number)
        try:
            raw_meta = fileio.read_bytes(json_path)
            packed = fileio.read_bytes(bin_path)
        except FileNotFoundError:
            return None
        try:
            found = _parse_meta(number, json.loads(raw_meta.decode("utf-8")))
            if found is None:
                return None
            info, meta = found
            block = snapshots.unpack(packed, meta["packed_size"], meta["block_sha256"])
        except Exception:
            return None
        return None if block is None else (block, info)
