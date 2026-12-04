"""Command line: write a block dump from predump\\ back into the running game.

    python -m dualml.restoredump                 list the dumps
    python -m dualml.restoredump <n> [--si]      restore dump number n
    python -m dualml.restoredump <path> [--si]   restore NNNNNN.bin.z (its .json beside it)

One of the two writers of the game's memory through `blockwrite` (the
other is `syncwrite`, the window's only way in). Nothing is
written unless every check passed and the user typed `ripristina` (or
passed `--si`); then the loaded block is saved as a new dump first, the
dump is written once over the whole block (keeping the game's live pointer,
blockmap.LIVE_POINTER_OFF, as the game has it now), read back and compared
with what was written. There is no second attempt. The window (`dualml.app`) never imports this module.

`run` is the testable core. Its `game` argument hides the real game behind
this interface (`RealGame` is the real one, tests pass a fake):

    open()                  find and open the game for reading; raises
                            GameNotRunning or process.ProcessGone when it does
                            not run, process.AccessDenied when it may not be
                            opened (the game runs elevated, this tool does not)
    blocks()                [(base, bytes or None)] for every region that
                            looks like a Master League block
    menu()                  menustate.MenuState of the menu, or None
    role_of(token)          role the settings give that club ("master",
                            "slave" or anything else when none)
    write(base, data)       write the whole block at base; True if every
                            chunk was written. The only write.
    read_block(base)        the block read back, None if unreadable
    close()                 release everything; safe to call more than once
"""
import datetime
import os
import re
import sys
import time

from . import blockmap, blockwrite, config, fileio, menustate, predump, process

# Program folder and the lock the window writes during an automatic run:
# the same two path lines as app._run(), without importing the window.
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCK_PATH = os.path.join(APP_DIR, "auto.lock")

LOCK_MAX_AGE = 300.0     # seconds: an older auto.lock is a leftover

NOT_RUNNING = "Il gioco non è avviato."
ADMIN = "Avvia questo comando come amministratore."
NO_ML = ("Nessuna Master League caricata, oppure più di una: carica il mondo giusto e "
         "fermati sul menu.")
BAD_DUMP = "Dump n. %d non leggibile o alterato."
OTHER_WORLD = "Il dump è di %s, nel gioco c'è %s: carica il mondo giusto."
MENU_NOT_READY = "Il menu della Master League non è pronto."
AUTO_RUNNING = "DualML sta eseguendo un passaggio automatico: aspetta che finisca."
IN_GAME = "Nel gioco: %s al %s"
IN_DUMP = "Nel dump:  %s al %s"
# the league table lives outside the block: a dump of another date leaves it behind
DATES_DIFFER = ("ATTENZIONE: le date sono diverse. Dopo il ripristino la classifica resterà "
                "quella della data caricata nel gioco fino al prossimo «avanti».")
CONFIRM_WORD = "ripristina"
PROMPT = "Scrivi ripristina per scrivere il dump nel gioco: "
CANCELLED = "Annullato."
CHANGED = "Il gioco è cambiato mentre aspettavo la conferma: non scrivo nulla."
SAVED = "Blocco attuale salvato come dump n. %d."
SAVE_FAILED = "Blocco attuale non salvato (%s): non scrivo nulla."
DONE = ("Ripristino completato. Controlla il menu del gioco, poi salva dal gioco nello "
        "slot giusto.")
# a restore across dates leaves the league table behind: saving keeps a mixed world
DONE_OTHER_DATE = ("Ripristino completato. Le date erano diverse: la classifica è rimasta "
                   "quella di prima. Non salvare se tieni a questa carriera.")
FAILED = ("Ripristino NON riuscito: la memoria non corrisponde al dump. Per tornare "
          "indietro: ripristina il dump n. %d, oppure esci senza salvare e ricarica.")
USAGE = ("Uso: python -m dualml.restoredump [numero del dump | percorso di un file .bin.z] "
         "[--si]")
NO_DUMPS = "Nessun dump disponibile."
LIST_LINE = "%d  %s  %s  %s"     # number, world, date of the world, time taken

YES_FLAG = "--si"
_NUMBER_RE = re.compile(r"[0-9]+")
_DUMP_FILE_RE = re.compile(r"([0-9]{6})\.bin\.z")


class GameNotRunning(Exception):
    """FL_2027.exe is not in the process list (or the list cannot be read)."""


class Unread:
    """Stands in for the DumpInfo of a dump that could not be loaded."""
    def __init__(self, number: int):
        self.number = number


def _date(d: datetime.date | None) -> str:
    return d.strftime("%d/%m/%Y") if d else "—"


def _club_name(block: bytes) -> str:
    club = blockmap.clubs(block).get(blockmap.user_club_token(block))
    return club.name if club else "?"


def _dump_ok(dump: bytes | None, info) -> bool:
    """The dump is a whole, consistent block of the club its info names."""
    return (isinstance(dump, bytes) and len(dump) == blockmap.SIZE
            and isinstance(info, predump.DumpInfo)
            and blockmap.is_consistent(dump)
            and blockmap.user_club_token(dump) == info.club_token)


def refusal(loaded: bytes | None, dump: bytes | None, info, menu,
            lock_age: float | None, need_ready: bool = False) -> str | None:
    """Why the dump must not be written, None if it may. `loaded`: the one
    consistent block in the game (None: zero or several); `dump`: the loaded
    dump, None if it could not be loaded, and then `info` only has `.number`;
    `menu`: MenuState or None; `lock_age`: seconds since the window wrote
    auto.lock, None without a readable lock. `menu.ready is False` refuses;
    unknown refuses only with `need_ready` (the first reading of the run was
    ready). The order of the checks is fixed."""
    if loaded is None or len(loaded) != blockmap.SIZE or not blockmap.is_consistent(loaded):
        return NO_ML
    if not _dump_ok(dump, info):
        return BAD_DUMP % info.number
    if blockmap.user_club_token(loaded) != info.club_token:
        return OTHER_WORLD % (info.club_name, _club_name(loaded))
    if _menu_refuses(menu, need_ready):
        return MENU_NOT_READY
    if _young(lock_age):
        return AUTO_RUNNING
    return None


def _ready(menu) -> bool:
    return menu is not None and menu.ready is True


def _menu_refuses(menu, need_ready: bool) -> bool:
    """Not ready refuses; unknown (or no reading) refuses only when the
    menu was ready at the first reading and must stay so."""
    if menu is not None and menu.ready is False:
        return True
    return need_ready and not _ready(menu)


def _young(age: float | None) -> bool:
    """An auto.lock this old means a run is going on. A negative age (the
    clock was set back after the window wrote it) counts as young."""
    return age is not None and age < LOCK_MAX_AGE


def lock_age(path: str, clock) -> float | None:
    """Seconds since the window wrote `path`; None if it is missing,
    unreadable or does not hold a time."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            written = float(f.read().strip())
    except (OSError, ValueError, UnicodeError):
        return None
    return clock() - written


def _keep_live_pointer(dump: bytes, live: bytes) -> bytes:
    """The dump with the game's live pointer taken from `live`: every load
    rewrites it, so the dump's old value would point into reused memory.
    A new bytes object; `dump` is not changed."""
    a, b = blockmap.LIVE_POINTER_OFF, blockmap.LIVE_POINTER_OFF + blockmap.LIVE_POINTER_LEN
    return dump[:a] + live[a:b] + dump[b:]


def _loaded(game) -> tuple[int | None, bytes | None]:
    """(base, block) of the only consistent block, (None, None) otherwise."""
    found = [(base, data) for base, data in game.blocks()
             if isinstance(data, bytes) and len(data) == blockmap.SIZE
             and blockmap.is_consistent(data)]
    return found[0] if len(found) == 1 else (None, None)


def _parse(argv) -> tuple[str | None, bool] | None:
    """(dump argument or None to list, skip confirmation); None for a
    wrong usage."""
    args = list(argv)
    yes = YES_FLAG in args
    rest = [a for a in args if a != YES_FLAG]
    if len(rest) > 1 or (yes and not rest) or args.count(YES_FLAG) > 1:
        return None
    if not rest:
        return None, False
    arg = rest[0]
    if _NUMBER_RE.fullmatch(arg) or _DUMP_FILE_RE.fullmatch(os.path.basename(arg)):
        return arg, yes
    return None


def _same_folder(a: str, b) -> bool:
    if not isinstance(b, str):
        return False
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _load_dump(arg: str, store):
    """(block or None, DumpInfo or Unread, number to protect or None) for a
    number or a dump path. The number is protected from the rotation of the
    preventive dump when the dump lives in `store`'s own folder."""
    if _NUMBER_RE.fullmatch(arg):
        number, source, own = int(arg), store, True
    else:
        path = os.path.abspath(arg)
        number = int(_DUMP_FILE_RE.fullmatch(os.path.basename(path)).group(1))
        source = predump.PreDumpStore(os.path.dirname(path))
        own = _same_folder(source.root, getattr(store, "root", None))
    try:
        found = source.load(number)
    except fileio.Unreadable:           # F-5b: held by another program now: not loaded, refused
        found = None
    protect = number if own else None
    if found is None:
        return None, Unread(number), protect
    return found[0], found[1], protect


def _say(out, line: str) -> None:
    if callable(out):
        out(line)
    else:
        out.write(line + "\n")


def run(argv, *, store, game, out, ask, clock) -> int:
    """0 restored, 1 refused or failed, 2 wrong usage. See the module doc."""
    parsed = _parse(argv)
    if parsed is None:
        _say(out, USAGE)
        return 2
    arg, yes = parsed
    if arg is None:
        dumps = store.list()
        for i in dumps:
            _say(out, LIST_LINE % (i.number, i.club_name, _date(i.date),
                                   i.taken.strftime("%H:%M")))
        if not dumps:
            _say(out, NO_DUMPS)
        return 0
    try:
        return _restore(arg, yes, store, game, out, ask, clock)
    finally:
        game.close()


def _restore(arg, yes, store, game, out, ask, clock) -> int:
    try:
        game.open()
    except (GameNotRunning, process.ProcessGone):
        _say(out, NOT_RUNNING)
        return 1
    except process.AccessDenied:
        _say(out, ADMIN)
        return 1
    base, loaded = _loaded(game)
    dump, info, protect = _load_dump(arg, store)
    menu = game.menu()
    why = refusal(loaded, dump, info, menu, lock_age(LOCK_PATH, clock))
    # a menu seen ready must stay ready right up to the write; a menu
    # unknown at the start is not checked (only "not ready" refuses)
    need_ready = _ready(menu)
    if why:
        _say(out, why)
        return 1
    shown = blockmap.current_date(loaded)
    _say(out, IN_GAME % (_club_name(loaded), _date(shown)))
    _say(out, IN_DUMP % (info.club_name, _date(info.date)))
    other_date = shown != info.date
    if other_date:
        _say(out, DATES_DIFFER)
    if not yes:
        try:
            answer = ask(PROMPT)
        except (EOFError, KeyboardInterrupt):
            answer = None
        if not isinstance(answer, str) or answer.strip() != CONFIRM_WORD:
            _say(out, CANCELLED)
            return 1
    # the user may have waited: every check again on fresh reads
    base2, loaded = _loaded(game)
    why = refusal(loaded, dump, info, game.menu(), lock_age(LOCK_PATH, clock), need_ready)
    if why:
        _say(out, why)
        return 1
    if base2 != base or blockmap.current_date(loaded) != shown:
        _say(out, CHANGED)
        return 1
    token = blockmap.user_club_token(loaded)
    role = game.role_of(token)
    if role not in config.ROLES:
        role = info.role
    try:
        before = store.save(role, token, _club_name(loaded), loaded, shown, protect=protect)
    except Exception as e:
        _say(out, SAVE_FAILED % e)
        return 1
    _say(out, SAVED % before.number)
    # the preventive dump took a while: same block, same world, same date,
    # no run, and the menu read once more right before the write
    base3, now = _loaded(game)
    if (base3 != base or now is None or blockmap.user_club_token(now) != token
            or blockmap.current_date(now) != shown):
        _say(out, CHANGED)
        return 1
    if _young(lock_age(LOCK_PATH, clock)):
        _say(out, AUTO_RUNNING)
        return 1
    if _menu_refuses(game.menu(), need_ready):
        _say(out, MENU_NOT_READY)
        return 1
    data = _keep_live_pointer(dump, now)
    try:
        ok = bool(game.write(base, data))
    except Exception:
        ok = False
    back = None
    if ok:
        try:
            back = game.read_block(base)
        except Exception:
            back = None
    if ok and back == data:
        _say(out, DONE_OTHER_DATE if other_date else DONE)
        return 0
    _say(out, FAILED % before.number)
    return 1


class RealGame:
    """The real game behind the `game` interface of `run`."""
    def __init__(self, cfg_path: str, app_dir: str):
        self._cfg_path, self._app_dir = cfg_path, app_dir
        self._proc = None
        self._menu = None

    def open(self) -> None:
        try:
            pid = process.find_pid()
        except OSError as e:
            raise GameNotRunning(str(e))
        if pid is None:
            raise GameNotRunning()
        self._proc = process.GameProcess(pid)   # read only
        self._menu = menustate.MenuReader(self._proc)

    def blocks(self) -> list[tuple[int, bytes | None]]:
        return [(base, self._proc.read_block(base)) for base in self._proc.find_blocks()]

    def menu(self) -> menustate.MenuState:
        return self._menu.read()

    def role_of(self, token: int) -> str:
        # loaded when needed, the same way the window loads it; settings that cannot be
        # read now (F-5), or missing next to a pair (F-6), give no role: the dump's own then
        try:
            cfg = config.load(self._cfg_path, self._app_dir)
        except (fileio.Unreadable, config.Missing):   # F-6: never the defaults next to a pair
            return "sconosciuto"
        return config.role_of(cfg, token)

    def write(self, base: int, data: bytes) -> bool:
        # the read handle keeps the pid from being reused: alive means same game
        if self._proc is None or not self._proc.alive():
            return False
        with blockwrite.BlockWriter(self._proc.pid) as writer:
            return writer.write(base, data)

    def read_block(self, base: int) -> bytes | None:
        return self._proc.read_block(base)

    def close(self) -> None:
        if self._proc is not None:
            proc, self._proc = self._proc, None
            proc.close()


def main(argv=None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    return run(argv,
               store=predump.PreDumpStore(os.path.join(APP_DIR, "predump")),
               game=RealGame(os.path.join(APP_DIR, "dualml.json"), APP_DIR),
               out=print, ask=input, clock=time.time)


if __name__ == "__main__":
    sys.exit(main())
