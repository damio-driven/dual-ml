"""Program settings and the master/slave world pair, stored as a JSON file."""
import dataclasses
import json
import os
import re

from dualml import fileio

ROLES = ("master", "slave")


@dataclasses.dataclass
class World:
    slot: int
    club_token: int | None = None
    club_name: str = ""


@dataclasses.dataclass
class Config:
    save_dir: str
    backup_dir: str
    master: World
    slave: World
    always_save: bool = False   # a run from the "carica" advice saves before leaving


class Missing(Exception):
    """F-6 (ruling R82 (2)): the settings file is missing or not valid while the program's
    folder holds a pair file, its stores or backup copies (`pair_data_present`): the
    defaults (slots 1 and 2, the real save folder) may not be the pair's, so the start stops
    instead. `path`: the settings file; `invalid`: its content was read now and is not valid
    settings; `set_aside`: the file was set aside as <path>.rotto now, or it is missing and a
    <path>.rotto of an earlier start is on disk (R84 (m-3): never an older <path>.rotto while
    the file not valid could not be set aside now)."""

    def __init__(self, path: str, invalid: bool, set_aside: bool):
        super().__init__("settings %s %s next to a pair" % (path, "not valid" if invalid else "missing"))
        self.path, self.invalid, self.set_aside = path, invalid, set_aside


_COPY_RE = re.compile(r"^\d{6}$")          # a backup copy's folder (`backups._NUM_RE`)


def _has_entry(folder: str, match=None) -> bool:
    """Whether `folder` holds an entry (`match`ing). R84 (m-5): a folder that is not there
    holds nothing; one that cannot be listed may hold pair data (True: the stop)."""
    try:
        with os.scandir(folder) as it:
            return any(match is None or match(e) for e in it)
    except FileNotFoundError:
        return False
    except OSError:
        return True


def pair_data_present(app_dir: str) -> bool:
    """Whether the program's folder holds anything of a pair (R82 (2)): coppia.json or a
    coppia.json.rotto*, a file in its stores (sync: the written blocks and the bases;
    predump; snapshots: the photographs) or a backup copy in the folder backups there (the default
    backup folder: with the settings missing no other is known). Empty folders do not count;
    a folder that cannot be listed counts (R84 (m-5): pair data may be there)."""
    try:
        names = os.listdir(app_dir)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if any(n == "coppia.json" or n.startswith("coppia.json.rotto") for n in names):
        return True
    if any(_has_entry(os.path.join(app_dir, sub)) for sub in ("sync", "predump", "snapshots")):
        return True
    return _has_entry(os.path.join(app_dir, "backups"),
                      lambda e: _COPY_RE.match(e.name) is not None and e.is_dir())


def default_config(app_dir: str) -> Config:
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    return Config(
        save_dir=os.path.join(home, "Documents", "SPGAME", "Football Life", "2027", "save"),
        backup_dir=os.path.join(app_dir, "backups"),
        master=World(slot=1),
        slave=World(slot=2),
    )


def _world_from_dict(d: dict) -> World:
    slot, token, name = d["slot"], d["club_token"], d["club_name"]
    if not isinstance(slot, int) or isinstance(slot, bool):
        raise TypeError("slot must be an int")
    if slot < 1:
        raise ValueError("slot must be >= 1")
    if token is not None and (not isinstance(token, int) or isinstance(token, bool)):
        raise TypeError("club_token must be an int or null")
    if not isinstance(name, str):
        raise TypeError("club_name must be a string")
    return World(slot=slot, club_token=token, club_name=name)


def _config_from_dict(d: dict) -> Config:
    save_dir, backup_dir = d["save_dir"], d["backup_dir"]
    if not isinstance(save_dir, str) or not isinstance(backup_dir, str):
        raise TypeError("save_dir and backup_dir must be strings")
    always_save = d.get("always_save", False)   # absent in files of older versions
    if not isinstance(always_save, bool):
        raise TypeError("always_save must be a boolean")
    return Config(
        save_dir=save_dir,
        backup_dir=backup_dir,
        master=_world_from_dict(d["master"]),
        slave=_world_from_dict(d["slave"]),
        always_save=always_save,
    )


def load(path: str, app_dir: str) -> Config:
    """Read the settings file. A missing file gives defaults. A file whose content
    is not valid settings is renamed to <path>.rotto and gives defaults. A file
    that exists but cannot be read now (another program holds it; F-5, ruling
    R72) raises `fileio.Unreadable` after the retries and is not touched: never
    the defaults then (their slots 1 and 2 may be the owner's protected slots).
    F-6 (ruling R82 (2)): never the defaults either while `app_dir` holds a pair file,
    its stores or backup copies (`pair_data_present`): `Missing` instead (a file not
    valid is still set aside as <path>.rotto first, never deleted)."""
    try:
        data = fileio.read_bytes(path)
    except FileNotFoundError:
        if pair_data_present(app_dir):
            raise Missing(path, False, os.path.exists(path + ".rotto")) from None
        return default_config(app_dir)
    try:                                   # content: not text, not JSON, not settings
        return _config_from_dict(json.loads(data.decode("utf-8-sig")))
    except (ValueError, KeyError, TypeError, AttributeError):
        try:
            fileio.replace(path, path + ".rotto")
            set_aside = True
        except OSError:
            set_aside = False              # still there: an older .rotto is not this file
        if pair_data_present(app_dir):
            raise Missing(path, True, set_aside) from None
        return default_config(app_dir)


def load_at_start(path: str, app_dir: str) -> "tuple[Config, OSError | None]":
    """The window's start (ruling R83): `load`, and when it gave the defaults with no settings
    file left on disk (a first start, or a file not valid set aside with no pair data next to
    it) the defaults written to `path` now, before any automatic copy is made: from then on a
    settings file missing next to a pair's files or copies is one that went missing. Never
    written next to a pair (`load` raises `Missing`) nor over a file still on disk (a valid
    one, or one not valid that could not be set aside). (the settings, the error of a write
    that failed or None): the caller says it in the Registro."""
    cfg = load(path, app_dir)
    if os.path.lexists(path):
        return cfg, None
    try:
        save(cfg, path)
    except OSError as e:
        return cfg, e
    return cfg, None


def save(cfg: Config, path: str) -> None:
    """The settings file, written whole (`fileio.write_atomic`; `fileio.Busy` when
    another program still holds it)."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fileio.write_atomic(path, json.dumps(dataclasses.asdict(cfg), ensure_ascii=False, indent=2),
                        prefix=".dualml-")


def role_of(cfg: Config, club_token: int | None) -> str:
    if club_token is None:
        return "sconosciuto"  # an unset slot (None) must never match an unset club
    if cfg.master.club_token == club_token:
        return "master"
    if cfg.slave.club_token == club_token:
        return "slave"
    return "sconosciuto"


def register(cfg: Config, role: str, club_token: int, club_name: str) -> Config:
    """Return a new Config with the club assigned to role. The input is not changed."""
    if role not in ROLES:
        raise ValueError("unknown role: %r" % role)
    other = cfg.slave if role == "master" else cfg.master
    if other.club_token == club_token:
        raise ValueError("club already registered as the other world")
    world = World(slot=(cfg.master if role == "master" else cfg.slave).slot,
                  club_token=club_token, club_name=club_name)
    if role == "master":
        return dataclasses.replace(cfg, master=world)
    return dataclasses.replace(cfg, slave=world)
