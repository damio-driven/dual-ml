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


class RestoreFailed(Exception):
    """Restore failed while replacing the save files; the message says whether
    the previous state was rolled back or the pair may be left mismatched."""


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
        return self._create(reason, rotate=True)

    def _create(self, reason: str, rotate: bool) -> Version | None:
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
        if rotate:
            self._rotate()
        return Version(number, created, reason, tuple(present), missing, final)

    def discard(self, number: int) -> None:
        """Remove one version folder (no error if it is already gone)."""
        if number in self._numbers():
            shutil.rmtree(self._folder(number), ignore_errors=True)

    def _rotate(self, protect: int | None = None) -> None:
        """Delete the oldest versions beyond KEEP, never the `protect` one."""
        numbers = self._numbers()
        for n in numbers[:-KEEP] if len(numbers) > KEEP else []:
            if n != protect:
                shutil.rmtree(self._folder(n), ignore_errors=True)

    # -- restoring -------------------------------------------------------
    def restore(self, number: int, game_running: bool) -> Version:
        """Restore a version into the save folder and return it.

        Raises RestoreRefused if the game runs, KeyError if the version does
        not exist, ValueError if the version's files fail their sha256 check
        (raised before anything is touched), RestoreFailed if replacing the
        save files fails midway (previous contents are rolled back when possible).
        The restored version is never rotated away by this call (the folder may
        briefly hold KEEP+1 versions until the next create).
        """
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
        # Safety version of the current state first (None means it is already
        # saved). No rotation yet: it could delete the version being restored.
        self._create("prima del ripristino", rotate=False)
        new = {n: os.path.join(self.save_dir, ".dualml-restore-" + n) for n in version.files}
        undo = {}
        try:
            # Stage everything first, so the replaces below run back to back.
            for n in version.files:
                if _copy_hashing(os.path.join(version.path, n), new[n]) != sha.get(n):
                    raise ValueError("backup version %d changed while staging (%s)"
                                     % (number, n))
                cur = os.path.join(self.save_dir, n)
                if os.path.isfile(cur):
                    undo[n] = os.path.join(self.save_dir, ".dualml-undo-" + n)
                    shutil.copyfile(cur, undo[n])
            done = []
            try:
                for n in version.files:
                    os.replace(new[n], os.path.join(self.save_dir, n))
                    done.append(n)
            except OSError as e:
                try:
                    for n in done:
                        dst = os.path.join(self.save_dir, n)
                        if n in undo:
                            os.replace(undo[n], dst)
                        else:
                            os.remove(dst)
                except OSError as e2:
                    raise RestoreFailed("partial restore: %s; rollback failed: %s; "
                                        "the safety version holds the previous state"
                                        % (e, e2)) from e
                raise RestoreFailed("restore failed (%s); previous state rolled back" % e) from e
        finally:
            for p in list(new.values()) + list(undo.values()):
                if os.path.exists(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
        self._rotate(protect=number)
        return version
