"""DualML's own files on Windows (fix F-5, ruling R72): every replace, temp
clean-up and read of a settings, state, pair or store file goes through here.

On Windows a rename onto a file, or the opening of one, fails with
PermissionError (WinError 5 or 32) while another program holds the file open
without sharing it: an antivirus or indexer looking at a file just written, a
backup or sync program, a `syncstep stato` reading coppia.json. That lasts a
moment, so each operation is retried with growing waits (50 ms, 100 ms, ...,
about 2.25 s in all over ATTEMPTS tries); after the last try the error is
raised as `Busy` (a write) or `Unreadable` (a read), which name the file."""
import os
import tempfile
import time

ATTEMPTS = 10
STEP = 0.05          # seconds; the wait after try n is STEP * n


class Busy(PermissionError):
    """A file of DualML could not be replaced or removed, even after the retries:
    another program holds it. `path`: the file that was to be written."""

    def __init__(self, path: str, cause: BaseException | None = None):
        super().__init__(getattr(cause, "errno", None) or 13,
                         "il file %s è aperto in un altro programma" % os.path.basename(path))
        self.path = path
        self.cause = cause

    def __str__(self) -> str:          # the plain phrase, never "[Errno 13] ..." or a WinError
        return self.strerror


class Unreadable(OSError):
    """A file of DualML that exists could not be opened or read now, even after
    the retries. Not touched. `path`: the file."""

    def __init__(self, path: str, cause: BaseException | None = None):
        super().__init__(getattr(cause, "errno", None) or 13,
                         "il file %s non si legge in questo momento" % os.path.basename(path))
        self.path = path
        self.cause = cause

    def __str__(self) -> str:
        return self.strerror


def plain(e: BaseException) -> str:
    """The text of an error for a line the user reads: a PermissionError (a file held
    by another program, even after the retries) as `Busy` says it, naming the file;
    any other error its own text (its type's name when it has none)."""
    if isinstance(e, PermissionError) and not isinstance(e, Busy):
        name = getattr(e, "filename", None)
        if not name:
            return "un file è aperto in un altro programma"
        return str(Busy(str(name), e))
    return str(e) or type(e).__name__


def retry(op, *args, sleep=None, attempts: int = ATTEMPTS):
    """op(*args), retried on PermissionError with growing waits; after the last
    attempt the PermissionError itself is raised. The result of op."""
    if sleep is None:
        sleep = time.sleep
    for attempt in range(1, attempts + 1):
        try:
            return op(*args)
        except PermissionError:
            if attempt == attempts:
                raise
            sleep(STEP * attempt)


def replace(src: str, dst: str, *, sleep=None, attempts: int = ATTEMPTS) -> None:
    """os.replace(src, dst), retried; `Busy` (naming `dst`) when it still fails."""
    try:
        retry(os.replace, src, dst, sleep=sleep, attempts=attempts)
    except PermissionError as e:
        raise Busy(dst, e) from e


def discard(path: str, *, sleep=None, attempts: int = ATTEMPTS) -> bool:
    """Remove a temp file, retried; never raises. True when it is gone."""
    try:
        retry(os.remove, path, sleep=sleep, attempts=attempts)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


def read_bytes(path: str, *, sleep=None, attempts: int = ATTEMPTS) -> bytes:
    """The bytes of `path`, the open and the read retried on PermissionError.
    FileNotFoundError when there is no such file; `Unreadable` when it exists and
    cannot be read now (after the retries, or any other OSError)."""
    def read() -> bytes:
        with open(path, "rb") as f:
            return f.read()
    try:
        return retry(read, sleep=sleep, attempts=attempts)
    except FileNotFoundError:
        raise
    except OSError as e:
        raise Unreadable(path, e) from e


def write_atomic(path: str, data, *, prefix: str, suffix: str = ".tmp", sleep=None) -> None:
    """Write `data` to `path` through a temp file `<prefix>*<suffix>` in the same
    folder, flushed to disk, then `replace`d onto `path`. `data`: bytes, or a str
    written as UTF-8 text (the platform's line ends). On any failure the temp file
    is removed (`discard`); one that cannot be removed has a name no loader reads.
    Raises `Busy` when the replace still fails after the retries."""
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=prefix, suffix=suffix)
    try:
        if isinstance(data, str):
            f = os.fdopen(fd, "w", encoding="utf-8")
        else:
            f = os.fdopen(fd, "wb")
        with f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        replace(tmp, path, sleep=sleep)
    except BaseException:
        discard(tmp, sleep=sleep)
        raise
