"""Versioned backups of the two Master League save files, with rotation and restore."""
import dataclasses
import datetime
import hashlib
import json
import os
import re
import shutil

KEEP = 10
_CHUNK = 1024 * 1024
_NUM_RE = re.compile(r"^\d{6}$")


class RestoreRefused(Exception):
    pass


def slot_filename(slot: int) -> str:
    if slot < 1:
        raise ValueError("slot must be >= 1")
    return "ML%08d" % (slot - 1)


@dataclasses.dataclass(frozen=True)
class Version:
    number: int
    created: datetime.datetime
    reason: str
    files: tuple[str, ...]
    missing: tuple[str, ...]
    path: str


def _copy_hashing(src: str, dst: str) -> str:
    """Copy src to dst in chunks and return the sha256 of the bytes written."""
    h = hashlib.sha256()
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        while chunk := fi.read(_CHUNK):
            h.update(chunk)
            fo.write(chunk)
        fo.flush()
        os.fsync(fo.fileno())
    return h.hexdigest()


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(_CHUNK):
            h.update(chunk)
    return h.hexdigest()


class BackupStore:
    def __init__(self, root: str, save_dir: str, slots: tuple[int, int]):
        self.root = root
        self.save_dir = save_dir
        self.names = tuple(slot_filename(s) for s in slots)
        if os.path.isdir(root):
            for entry in os.listdir(root):
                if entry.startswith(".tmp-"):
                    shutil.rmtree(os.path.join(root, entry), ignore_errors=True)

    # -- reading ---------------------------------------------------------
    def _numbers(self) -> list[int]:
        """All version folder numbers on disk, even those with broken meta."""
        if not os.path.isdir(self.root):
            return []
        return sorted(int(e) for e in os.listdir(self.root)
                      if _NUM_RE.match(e) and os.path.isdir(os.path.join(self.root, e)))

    def _folder(self, number: int) -> str:
        return os.path.join(self.root, "%06d" % number)

    def _read_meta(self, number: int):
        """Return (Version, sha256 dict) or None if meta is missing/unreadable."""
        path = self._folder(number)
        try:
            with open(os.path.join(path, "meta.json"), "r", encoding="utf-8") as f:
                m = json.load(f)
            version = Version(
                number=int(m["number"]),
                created=datetime.datetime.fromisoformat(m["created"]),
                reason=str(m["reason"]),
                files=tuple(m["files"]),
                missing=tuple(m["missing"]),
                path=path,
            )
            sha = {str(k): str(v) for k, v in m["sha256"].items()}
            return version, sha
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def list(self) -> list[Version]:
        out = []
        for n in reversed(self._numbers()):
            r = self._read_meta(n)
            if r is not None:
                out.append(r[0])
        return out

    # -- creating --------------------------------------------------------
    def create(self, reason: str) -> Version | None:
        present = [n for n in self.names if os.path.isfile(os.path.join(self.save_dir, n))]
        if not present:
            return None
        missing = tuple(n for n in self.names if n not in present)
        numbers = self._numbers()
        number = (numbers[-1] + 1) if numbers else 1
        os.makedirs(self.root, exist_ok=True)
        tmp = os.path.join(self.root, ".tmp-%06d" % number)
        shutil.rmtree(tmp, ignore_errors=True)
        os.mkdir(tmp)
        try:
            sha = {}
            for n in present:
                sha[n] = _copy_hashing(os.path.join(self.save_dir, n), os.path.join(tmp, n))
            for n in reversed(numbers):
                last = self._read_meta(n)
                if last is not None:
                    if last[1] == sha and set(last[0].files) == set(present):
                        shutil.rmtree(tmp, ignore_errors=True)
                        return None
                    break
            created = datetime.datetime.now()
            meta = {"number": number, "created": created.isoformat(), "reason": reason,
                    "files": list(present), "missing": list(missing), "sha256": sha}
            with open(os.path.join(tmp, "meta.json"), "w", encoding="utf-8") as f:
                json.dump(meta, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            final = self._folder(number)
            os.rename(tmp, final)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        self._rotate()
        return Version(number, created, reason, tuple(present), missing, final)

    def _rotate(self) -> None:
        numbers = self._numbers()
        for n in numbers[:-KEEP] if len(numbers) > KEEP else []:
            shutil.rmtree(self._folder(n), ignore_errors=True)

    # -- restoring -------------------------------------------------------
    def restore(self, number: int, game_running: bool) -> Version:
        if game_running:
            raise RestoreRefused("the game is running")
        r = self._read_meta(number) if number in self._numbers() else None
        if r is None:
            raise KeyError(number)
        version, sha = r
        # Verify the backup is intact before touching anything.
        for n in version.files:
            p = os.path.join(version.path, n)
            if not os.path.isfile(p) or _sha256(p) != sha.get(n):
                raise ValueError("backup version %d is corrupted (%s)" % (number, n))
        # Safety version of the current state first (None means it is already saved).
        self.create("prima del ripristino")
        for n in version.files:
            dst = os.path.join(self.save_dir, n)
            tmp = os.path.join(self.save_dir, ".dualml-restore-" + n)
            try:
                _copy_hashing(os.path.join(version.path, n), tmp)
                os.replace(tmp, dst)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)
        return version
