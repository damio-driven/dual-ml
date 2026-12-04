"""What each save file contains: the content hashes seen so far, and the last
file that was right in each world's own slot. Stored as a JSON file."""
import dataclasses
import datetime
import json
import os

from dualml import config, fileio

KNOWN_MAX = 60


@dataclasses.dataclass(frozen=True)
class Content:
    role: str                 # "master" | "slave"
    date: datetime.date


@dataclasses.dataclass(frozen=True)
class State:
    known: tuple[tuple[str, Content], ...] = ()   # (sha256, content), dal più vecchio al più nuovo
    last_good: tuple[tuple[str, str], ...] = ()   # (role, sha256) dell'ultimo file giusto nel proprio slot


def content_of(state: State, sha256: str | None) -> Content | None:
    if sha256 is None:
        return None
    for sha, content in state.known:
        if sha == sha256:
            return content
    return None


def last_good_of(state: State, role: str) -> str | None:
    for r, sha in state.last_good:
        if r == role:
            return sha
    return None


def remember(state: State, sha256: str, role: str, date: datetime.date) -> State:
    known = [(sha, c) for sha, c in state.known if sha != sha256]
    known.append((sha256, Content(role, date)))
    protected = {sha for _, sha in state.last_good}
    i = 0
    while len(known) > KNOWN_MAX and i < len(known):
        if known[i][0] in protected:
            i += 1
        else:
            del known[i]
    return dataclasses.replace(state, known=tuple(known))


def set_last_good(state: State, role: str, sha256: str) -> State:
    pairs = [(r, s) for r, s in state.last_good if r != role]
    pairs.append((role, sha256))
    return dataclasses.replace(state, last_good=tuple(pairs))


def forget_role(state: State, role: str) -> State:
    """Drop everything known about one role (its club was replaced)."""
    return State(known=tuple((sha, c) for sha, c in state.known if c.role != role),
                 last_good=tuple((r, sha) for r, sha in state.last_good if r != role))


def _state_from_dict(d: dict) -> State:
    if not isinstance(d, dict):
        raise TypeError("state must be an object")
    known = []
    for item in d["known"]:
        sha, role, date = item["sha256"], item["role"], item["date"]
        if not isinstance(sha, str):
            raise TypeError("sha256 must be a string")
        if role not in config.ROLES:
            raise ValueError("unknown role: %r" % (role,))
        if not isinstance(date, str):
            raise TypeError("date must be a string")
        known.append((sha, Content(role, datetime.date.fromisoformat(date))))
    last = d["last_good"]
    if not isinstance(last, dict):
        raise TypeError("last_good must be an object")
    pairs = []
    for role, sha in last.items():
        if role not in config.ROLES:
            raise ValueError("unknown role: %r" % (role,))
        if not isinstance(sha, str):
            raise TypeError("sha256 must be a string")
        pairs.append((role, sha))
    return State(known=tuple(known), last_good=tuple(pairs))


def load(path: str) -> State:
    """Read the state file. A missing file gives an empty State. A file whose
    content is not a valid state is renamed to <path>.rotto and gives an empty
    State. A file that exists but cannot be read now (another program holds it;
    F-5, ruling R72) raises `fileio.Unreadable` after the retries and is not
    touched."""
    try:
        data = fileio.read_bytes(path)
    except FileNotFoundError:
        return State()
    try:                                   # content: not text, not JSON, not a state
        return _state_from_dict(json.loads(data.decode("utf-8-sig")))
    except (ValueError, KeyError, TypeError, AttributeError):
        try:
            fileio.replace(path, path + ".rotto")
        except OSError:
            pass
        return State()


def save(state: State, path: str) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    data = {
        "known": [{"sha256": sha, "role": c.role, "date": c.date.isoformat()}
                  for sha, c in state.known],
        "last_good": dict(state.last_good),
    }
    # F-5: the replace retried; `fileio.Busy` when another program still holds the file
    fileio.write_atomic(path, json.dumps(data, ensure_ascii=False, indent=2), prefix=".dualml-")
