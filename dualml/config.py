"""Program settings and the master/slave world pair, stored as a JSON file."""
import dataclasses
import json
import os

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
    the defaults then (their slots 1 and 2 may be the owner's protected slots)."""
    try:
        data = fileio.read_bytes(path)
    except FileNotFoundError:
        return default_config(app_dir)
    try:                                   # content: not text, not JSON, not settings
        return _config_from_dict(json.loads(data.decode("utf-8-sig")))
    except (ValueError, KeyError, TypeError, AttributeError):
        try:
            fileio.replace(path, path + ".rotto")
        except OSError:
            pass
        return default_config(app_dir)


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
