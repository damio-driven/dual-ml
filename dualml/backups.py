"""Versioned backups of the two Master League save files, with rotation and restore."""
import dataclasses
import datetime
import hashlib
import json
import os
import re
import shutil
import time

from dualml import fileio

KEEP = 10
_CHUNK = 1024 * 1024
_NUM_RE = re.compile(r"^\d{6}$")


RENAME_ATTEMPTS = fileio.ATTEMPTS


def _retry_rename(src: str, dst: str, rename=os.rename, sleep=None,
                  attempts: int = RENAME_ATTEMPTS) -> None:
    """rename(src, dst), retried on PermissionError: antivirus or indexer often
    hold a just-written file open for a moment on Windows. The sleeps grow
    (50 ms, 100 ms, ...); after the last attempt `fileio.Busy` (a PermissionError
    naming `dst`, with a plain text: F-5b) is raised. The retry of every DualML
    file (`fileio.retry`, F-5)."""
    try:
        fileio.retry(rename, src, dst, sleep=sleep, attempts=attempts)
    except PermissionError as e:
        raise fileio.Busy(dst, e) from e


class RestoreRefused(Exception):
    pass


def _safety_text(safety_version: int | None) -> str:
    if safety_version is None:
        return ("Nessuna copia \"prima del ripristino\" creata: "
                "lo stato precedente era gi\u00e0 in una versione esistente.")
    return "Lo stato precedente \u00e8 nella versione %d (\"prima del ripristino\")." % safety_version


class RestoreFailed(Exception):
    """Restore failed while replacing the save files.

    Attributes: version (the version being restored), safety_version (number of
    the "prima del ripristino" copy, None if none was created because the
    content was identical to an existing version), rolled_back (True if the
    original files were put back, False if the pair may be left mismatched).
    The message is in Italian and states these facts."""

    def __init__(self, message: str, version: int | None = None,
                 safety_version: int | None = None, rolled_back: bool = False):
        super().__init__(message)
        self.version = version
        self.safety_version = safety_version
        self.rolled_back = rolled_back

    @classmethod
    def build(cls, version: int, safety_version: int | None, rolled_back: bool,
              cause: object, rescue_dir: str | None = None,
              left: list[str] | None = None) -> "RestoreFailed":
        """Make the exception with its Italian message."""
        if rolled_back:
            text = ("Ripristino della versione %d non riuscito (%s): "
                    "i salvataggi originali sono stati rimessi a posto. %s"
                    % (version, cause, _safety_text(safety_version)))
        else:
            text = ("Ripristino della versione %d non riuscito (%s) e il ritorno allo "
                    "stato precedente \u00e8 fallito: i due salvataggi potrebbero essere "
                    "incoerenti. %s" % (version, cause, _safety_text(safety_version)))
            if rescue_dir:
                text += (" I salvataggi originali sono stati messi in %s: "
                         "copiali a mano nella cartella dei salvataggi." % rescue_dir)
            if left:
                text += (" Alcuni file originali non si sono potuti spostare e sono "
                         "rimasti nella cartella dei salvataggi: %s." % ", ".join(left))
        return cls(text, version, safety_version, rolled_back)


class IncompleteVersion(ValueError):
    """The version was flagged "incompleta" (it may mix old and new bytes):
    it is not restorable. Raised before anything is touched."""


class ForeignVersion(Exception):
    """F-6 (ruling R82 (4)): the copy was made for other slots than this store's (its
    files and its missing files, as its meta.json lists them, are not the store's names):
    never restored here. Raised before anything is touched. `number`: the copy; `slots`:
    the slots it covers; `names`: their file names. The caller says it (`synctext`)."""

    def __init__(self, number: int, slots: tuple[int, ...], names: tuple[str, ...]):
        super().__init__("backup version %d covers slots %s" % (number, list(slots)))
        self.number, self.slots, self.names = number, slots, names


class RestoreNotStarted(OSError):
    """An I/O error happened while preparing a restore, before any save file
    was replaced: the real saves were not touched."""

    def __init__(self, version: int, cause: object):
        self.version = version
        super().__init__("Ripristino della versione %d non avviato (%s): "
                         "i salvataggi non sono stati toccati." % (version, cause))


def slot_filename(slot: int) -> str:
    """The game's save file of a slot: slot - 1 in hexadecimal, upper case
    (slot 11 is ML0000000A, slot 17 is ML00000010)."""
    if slot < 1:
        raise ValueError("slot must be >= 1")
    return "ML%08X" % (slot - 1)


def slot_of_filename(name: str) -> int:
    """The slot of a save file name built like slot_filename."""
    return int(name[2:], 16) + 1


@dataclasses.dataclass(frozen=True)
class Version:
    number: int
    created: datetime.datetime
    reason: str
    files: tuple[str, ...]
    missing: tuple[str, ...]
    path: str
    incomplete: bool = False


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
        # Safety version made by the last restore() (None: none was needed).
        self.last_safety_version: int | None = None
        # folder where stale undo files were rescued by the last restore (or None)
        self.last_rescue_dir: str | None = None
        # file name -> sha256 whose newest version is never rotated away
        self.keep: dict[str, str] = {}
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

    def _valid_numbers(self) -> list[int]:
        """Version folder numbers whose meta.json is readable."""
        return [n for n in self._numbers() if self._read_meta(n) is not None]

    def _folder(self, number: int) -> str:
        return os.path.join(self.root, "%06d" % number)

    def _read_meta(self, number: int, strict: bool = False):
        """Return (Version, sha256 dict) or None if meta is missing/unreadable. F-5 (R76,
        m-12): read through `fileio` (retried); with `strict`, a meta.json that exists but
        cannot be read now raises `fileio.Unreadable` instead of None (a listing must not
        drop a copy held for a moment: the newest copy would read one too low)."""
        path = self._folder(number)
        try:
            raw = fileio.read_bytes(os.path.join(path, "meta.json"))
        except fileio.Unreadable:
            if strict:
                raise
            return None
        except OSError:
            return None
        try:
            m = json.loads(raw.decode("utf-8"))
            version = Version(
                number=int(m["number"]),
                created=datetime.datetime.fromisoformat(m["created"]),
                reason=str(m["reason"]),
                files=tuple(m["files"]),
                missing=tuple(m["missing"]),
                path=path,
                incomplete=m.get("incompleta") is True,
            )
            sha = {str(k): str(v) for k, v in m["sha256"].items()}
            return version, sha
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def list(self) -> list[Version]:
        """The versions, newest first; one whose meta is missing or damaged is left out.
        `fileio.Unreadable` when a meta.json exists but cannot be read now (F-5, R76 m-12):
        never a listing one copy short."""
        out = []
        for n in reversed(self._numbers()):
            r = self._read_meta(n, strict=True)
            if r is not None:
                out.append(r[0])
        return out

    def hashes(self, number: int) -> "dict[str, str] | None":
        """File name -> sha256 of version `number`; None if it does not exist
        or its meta is unreadable."""
        r = self._read_meta(number) if number in self._numbers() else None
        if r is None:
            return None
        return {n: r[1][n] for n in r[0].files if n in r[1]}

    @staticmethod
    def _covers(version: Version) -> tuple[str, ...]:
        """The file names copy `version` was made for: its files and the ones missing then
        (meta.json's "files" and "missing": the store's names when it was made)."""
        return tuple(sorted(set(version.files) | set(version.missing)))

    def foreign(self, number: int) -> "tuple[int, ...] | None":
        """F-6 (R82 (4)): the slots copy `number` covers when they are not this store's,
        None when they are (or the copy does not exist or its meta does not read: the
        restore says that itself)."""
        r = self._read_meta(number) if number in self._numbers() else None
        if r is None:
            return None
        names = self._covers(r[0])
        if set(names) == set(self.names):
            return None
        return tuple(sorted(slot_of_filename(n) for n in names))

    def find_version(self, name: str, sha256: str) -> "int | None":
        """Newest non-incomplete version holding file `name` with this sha256."""
        for n in reversed(self._numbers()):
            r = self._read_meta(n)
            if r is not None and not r[0].incomplete and name in r[0].files                     and r[1].get(name) == sha256:
                return n
        return None

    def mark_incomplete(self, number: int) -> bool:
        """Best effort: flag version `number` as "incompleta" in its meta.json
        (it may mix old and new bytes) so it is shown as such and never
        restored. Return True if the flag was written, False otherwise
        (no exception)."""
        meta = os.path.join(self._folder(number), "meta.json")
        try:
            m = json.loads(fileio.read_bytes(meta).decode("utf-8"))
            m["incompleta"] = True
            # F-5b: the meta write through fileio (temp file, replace retried, temp removed)
            fileio.write_atomic(meta, json.dumps(m, indent=2), prefix=".meta-")
            return True
        except (OSError, ValueError, TypeError):
            return False

    # -- creating --------------------------------------------------------
    def create(self, reason: str, rotate: bool = True) -> Version | None:
        """A new copy of the slots (None: nothing new to copy). `rotate`: the oldest copies
        beyond KEEP are deleted after it (False: none, R84 (S-1): while the pair is held)."""
        return self._create(reason, rotate=rotate)

    def _create(self, reason: str, rotate: bool, force: bool = False) -> Version | None:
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
                    # an incomplete latest version is no proof the saves are backed up
                    if (not force and not last[0].incomplete
                            and last[1] == sha and set(last[0].files) == set(present)
                            and self._sizes_match(last[0], tmp)):
                        shutil.rmtree(tmp, ignore_errors=True)
                        return None
                    break
            created = datetime.datetime.now()
            meta = {"number": number, "created": created.isoformat(), "reason": reason,
                    "files": list(present), "missing": list(missing), "sha256": sha}
            fileio.write_atomic(os.path.join(tmp, "meta.json"), json.dumps(meta, indent=2),
                                prefix=".meta-")         # F-5b: through fileio
            final = self._folder(number)
            _retry_rename(tmp, final)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        if rotate:
            self._rotate()
        return Version(number, created, reason, tuple(present), missing, final)

    @staticmethod
    def _sizes_match(version: Version, fresh_dir: str) -> bool:
        """The stored copy on disk has the same file sizes as the fresh copy
        (the stored hashes alone would trust a truncated backup)."""
        try:
            return all(os.path.getsize(os.path.join(version.path, n))
                       == os.path.getsize(os.path.join(fresh_dir, n))
                       for n in version.files)
        except OSError:
            return False

    def _latest_intact(self) -> bool:
        """The newest readable version has all its files on disk matching its hashes."""
        for n in reversed(self._numbers()):
            r = self._read_meta(n)
            if r is not None:
                v, sha = r
                if v.incomplete:
                    return False
                for f in v.files:
                    p = os.path.join(v.path, f)
                    if not os.path.isfile(p) or _sha256(p) != sha.get(f):
                        return False
                return True
        return False

    def discard(self, number: int) -> bool:
        """Remove one version folder. Return True if it is gone afterwards
        (also when it did not exist), False if the removal failed (no exception)."""
        if number not in self._numbers():
            return True
        try:
            shutil.rmtree(self._folder(number))
        except OSError:
            return not os.path.exists(self._folder(number))
        return True

    def _pinned(self, numbers) -> "set[int]":
        """Numbers of the newest valid non-incomplete version holding each file
        of `keep` with the pinned hash."""
        pinned = set()
        for name, sha in self.keep.items():
            for n in reversed(numbers):
                r = self._read_meta(n)
                if (r is not None and not r[0].incomplete and name in r[0].files
                        and r[1].get(name) == sha):
                    pinned.add(n)
                    break
        return pinned

    def _rotate(self, protect: int | None = None) -> None:
        """Delete the oldest versions beyond KEEP, never the `protect` one nor
        the versions pinned by `keep`. Folders with broken meta are neither
        counted nor deleted."""
        numbers = self._valid_numbers()
        if len(numbers) <= KEEP:
            return
        pinned = self._pinned(numbers)
        for n in numbers[:-KEEP]:
            if n != protect and n not in pinned:
                shutil.rmtree(self._folder(n), ignore_errors=True)

    # -- restoring -------------------------------------------------------
    def _rescue_folder(self) -> str:
        """Create (or reuse) <root>/recupero-<timestamp> and return it."""
        folder = os.path.join(self.root, "recupero-" + datetime.datetime.now()
                              .strftime("%Y%m%d-%H%M%S"))
        os.makedirs(folder, exist_ok=True)
        return folder

    @staticmethod
    def _move_verified(src: str, folder: str, name: str) -> None:
        """Move src into folder as `name` without ever leaving a partial file:
        copy to <name>.part, compare sha256 with the source, rename to the
        final name, only then delete the source. On any error the .part is
        removed, the source stays in place and the error is raised."""
        dst = os.path.join(folder, name)
        k = 1
        while os.path.exists(dst):   # never overwrite an earlier rescue
            k += 1
            dst = os.path.join(folder, "%s.%d" % (name, k))
        part = dst + ".part"
        try:
            src_hash = _copy_hashing(src, part)
            # compare what is really on disk, not the bytes seen in memory
            if _sha256(part) != src_hash:
                raise OSError("copia di recupero non identica all'originale")
            _retry_rename(part, dst, rename=os.replace)
            os.remove(src)
        except BaseException:
            try:
                os.remove(part)
            except OSError:
                pass
            raise

    def _clean_stale_temp(self, number: int = 0) -> None:
        """Remove .dualml-restore-* files left in the save folder by a crashed
        restore. .dualml-undo-* files may be the only copy of the player's
        saves: they are never deleted but moved into a recupero-<timestamp>
        folder (RestoreNotStarted if that fails). Nothing else is touched."""
        try:
            entries = os.listdir(self.save_dir)
        except OSError:
            return
        undo = []
        for entry in entries:
            path = os.path.join(self.save_dir, entry)
            if entry.startswith(".dualml-restore-"):
                if os.path.isfile(path):
                    try:
                        os.remove(path)
                    except OSError:
                        pass
            elif entry.startswith(".dualml-undo-") and os.path.isfile(path):
                undo.append(entry)
        if not undo:
            return
        left = []
        try:
            folder = self._rescue_folder()
        except OSError:
            left = list(undo)
        else:
            for entry in undo:
                try:
                    self._move_verified(os.path.join(self.save_dir, entry), folder,
                                        entry[len(".dualml-undo-"):])
                except OSError:
                    left.append(entry)
            if len(left) < len(undo):
                self.last_rescue_dir = folder
        if left:
            raise RestoreNotStarted(number, (
                "file di recupero ancora nella cartella dei salvataggi: %s"
                % ", ".join(os.path.join(self.save_dir, n) for n in left)))

    def _rescue_undo(self, undo: dict) -> "tuple[str | None, list[str]]":
        """Rollback failed: move the original saves kept as undo files to
        <root>/recupero-<timestamp>/<save name> and return (that folder or
        None if nothing moved, paths left in the save folder). Files that
        cannot be moved stay where they are and are removed from `undo`, so
        they are not deleted either."""
        try:
            folder = self._rescue_folder()
        except OSError:
            folder = None
        moved = False
        left = []
        for n in list(undo):
            p = undo[n]
            if os.path.isfile(p):
                if folder is not None:
                    try:
                        self._move_verified(p, folder, n)
                        moved = True
                    except OSError:
                        pass
                    else:
                        del undo[n]
                        continue
                left.append(p)
                del undo[n]   # keep the file where it is
        return (folder if moved else None), left

    def restore(self, number: int, game_running: bool,
                only: "tuple[str, ...] | None" = None) -> Version:
        """Restore a version into the save folder and return it.

        With `only`, just the named files are verified, staged and replaced
        (the safety copy still covers both); a name not in the version's files
        raises ValueError before anything is written.

        The "prima del ripristino" safety version made on the way (None when
        the current state was already saved) is left in self.last_safety_version.

        Raises ForeignVersion, before anything else is done, if the version was made for
        other slots (F-6, R82 (4)); RestoreRefused if the game runs, KeyError if the version does
        not exist, ValueError if the version's files fail their sha256 check
        (raised before anything is touched), RestoreNotStarted (an OSError) if
        preparing the copies fails before any save is replaced, RestoreFailed if
        replacing the save files fails midway (previous contents are rolled back
        when possible). The restored version is never rotated away by this call
        (the folder may briefly hold KEEP+1 versions until the next create).
        """
        self.last_safety_version = None
        self.last_rescue_dir = None
        foreign = self.foreign(number)
        if foreign is not None:              # R82 (4): before any file moves, the stale ones too
            r = self._read_meta(number)
            raise ForeignVersion(number, foreign, self._covers(r[0]) if r is not None else ())
        if game_running:
            raise RestoreRefused("the game is running")
        self._clean_stale_temp(number)
        r = self._read_meta(number) if number in self._numbers() else None
        if r is None:
            raise KeyError(number)
        version, sha = r
        if version.incomplete:
            raise IncompleteVersion(
                "La copia n. %d è segnata come incompleta (potrebbe mescolare "
                "salvataggi vecchi e nuovi): non si può ripristinare." % number)
        names = tuple(only) if only else version.files
        for n in names:
            if n not in version.files:
                raise ValueError("backup version %d has no file %s" % (number, n))
        # Verify the backup is intact before touching anything.
        for n in names:
            p = os.path.join(version.path, n)
            if not os.path.isfile(p) or _sha256(p) != sha.get(n):
                raise ValueError("backup version %d is corrupted (%s)" % (number, n))
        # Safety version of the current state first (None means it is already
        # saved). No rotation yet: it could delete the version being restored.
        try:
            safety = self._create("prima del ripristino", rotate=False)
        except OSError as e:
            raise RestoreNotStarted(number, e) from e
        if safety is None:
            # "Identical to the latest version" was decided from stored hashes:
            # make sure that version's files on disk really hold those bytes.
            try:
                if not self._latest_intact():
                    safety = self._create("prima del ripristino", rotate=False, force=True)
            except OSError as e:
                raise RestoreNotStarted(number, e) from e
        safety_no = safety.number if safety is not None else None
        self.last_safety_version = safety_no
        new = {n: os.path.join(self.save_dir, ".dualml-restore-" + n) for n in names}
        undo = {}
        ok = False
        try:
            # Stage everything first, so the replaces below run back to back.
            try:
                for n in names:
                    if _copy_hashing(os.path.join(version.path, n), new[n]) != sha.get(n):
                        raise ValueError("backup version %d changed while staging (%s)"
                                         % (number, n))
                    cur = os.path.join(self.save_dir, n)
                    if os.path.isfile(cur):
                        undo[n] = os.path.join(self.save_dir, ".dualml-undo-" + n)
                        shutil.copyfile(cur, undo[n])
            except OSError as e:
                raise RestoreNotStarted(number, e) from e
            done = []
            try:
                for n in names:
                    _retry_rename(new[n], os.path.join(self.save_dir, n), rename=os.replace)
                    done.append(n)
            except OSError as e:
                try:
                    for n in done:
                        dst = os.path.join(self.save_dir, n)
                        if n in undo:
                            _retry_rename(undo[n], dst, rename=os.replace)
                        else:
                            os.remove(dst)
                except OSError as e2:
                    rescue, left = self._rescue_undo(undo)
                    raise RestoreFailed.build(number, safety_no, False,
                                        "%s; rollback: %s" % (e, e2), rescue, left) from e
                raise RestoreFailed.build(number, safety_no, True, e) from e
            ok = True
        finally:
            for p in list(new.values()) + list(undo.values()):
                if os.path.exists(p):
                    try:
                        if ok:
                            # after a good restore, ride out a transient lock
                            _retry_rename(p, p, rename=lambda a, b: os.remove(a))
                        else:
                            os.remove(p)
                    except OSError:
                        pass
        self._rotate(protect=number)
        return version
