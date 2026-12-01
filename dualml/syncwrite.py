"""The one gate through which a sync block is written into the running game.

`write_block` writes into the game only the ranges where a recipe's output
differs from the block the recipe ran on, and only after every check passed
(design sec 7, reference sec 4): the live block is still that block, the
Master League menu is ready, the whole block was saved to `predump\\` and the
pair of save files has a version. Afterwards the block is read back. There
is no second attempt and no write-back: when a write fails the caller tells
the user to leave without saving and offers the restore.

The window and `syncstep` reach the game's memory only through `write_block`.
Its `game` argument hides the real game behind this interface (`MonitorGame`
is the real one, tests pass a fake):

    loaded()                          (base, bytes) of the one consistent
                                      block; None with zero or several
    menu()                            menustate.MenuState of the menu
    write_ranges(base, data, ranges)  write data[lo:hi] at base + lo for each
                                      range; True if every byte was written
    read_block(base)                  the block read back, None if unreadable
"""
from dataclasses import dataclass, field

from . import blockmap, blockwrite, menustate
from .sync import layout as L, verify

BACKUP_REASON = "prima della sincronizzazione"


@dataclass(frozen=True)
class Outcome:
    """What `write_block` did. `code`: "ok", "nothing", "bad_block",
    "no_world", "changed", "menu", "safety" or "write_failed". `wrote`: the
    game's memory may have been changed (True from the write call on, also
    when it failed). `ranges` / `nbytes`: the ranges to write and their bytes;
    `dump` / `version`: numbers of the safety copies made (version None when
    the save files already were the newest version)."""
    ok: bool
    wrote: bool
    code: str
    detail: str = ""
    ranges: int = 0
    nbytes: int = 0
    dump: int | None = None
    version: int | None = None
    readback: bytes | None = field(default=None, repr=False)   # a whole block: kept out of repr


def _whole(block) -> bool:
    """`block` is one consistent Master League block, exactly SIZE bytes long."""
    return (isinstance(block, (bytes, bytearray)) and len(block) == blockmap.SIZE
            and blockmap.is_consistent(block))


def _menu_ready(state) -> bool:
    """Ready, and neither level 2 nor level 3 seen false. Unknown refuses."""
    return (isinstance(state, menustate.MenuState) and state.ready is True
            and state.on_advance is not False and state.clear is not False)


def _detail(e: BaseException) -> str:
    """The text of an exception; its type's name when the text is empty."""
    return str(e) or type(e).__name__


def write_block(game, expected: bytes, out: bytes, *, role: str, club_name: str,
                predumps, backups, before_write=None) -> Outcome:
    """Write into the game the ranges where `out` differs from `expected`,
    the block the recipe ran on. `predumps`: predump.PreDumpStore;
    `backups`: backups.BackupStore; `before_write(dump, version)`: the
    caller's intent record (the block to write and its pending write put on
    disk), None for none. The order is fixed and nothing is written unless
    every step before the write passed:

    1. `out` and `expected` are whole consistent blocks of the same user club
       with the same live pointer, else "bad_block";
    2. the game has one loaded block, else "no_world", and it is `expected`
       byte for byte, else "changed";
    3. the menu is ready, else "menu";
    4. no differing range: "nothing", with no copy made;
    5. safety copies: the whole block, then a version of the save files; any
       exception: "safety";
    6. the live block and the menu read again: same base and bytes, else
       "changed"; menu ready, else "menu";
    6b. `before_write(dump, version)`, so that a write is on record before
       its first byte (a crash inside the write leaves something to check
       at the next start); any exception: "safety", nothing written;
    7. one write of the ranges, then one read-back: "ok" when it equals
       `out`; a false return, an exception or another read-back:
       "write_failed".

    Exceptions of `game.loaded()` and `game.menu()` are not caught: they
    leave the game unwritten."""
    lo, hi = L.POINTER
    if (not _whole(expected) or not _whole(out)
            or blockmap.user_club_token(out) != blockmap.user_club_token(expected)
            or out[lo:hi] != expected[lo:hi]):
        return Outcome(False, False, "bad_block")

    found = game.loaded()
    if found is None:
        return Outcome(False, False, "no_world")
    base, live = found
    # note 13: the recipe must have run on the block the game holds now
    if live != expected:
        return Outcome(False, False, "changed")
    if not _menu_ready(game.menu()):
        return Outcome(False, False, "menu")

    ranges = verify.diff_ranges(expected, out)
    if not ranges:
        return Outcome(True, False, "nothing")
    n, nbytes = len(ranges), sum(b - a for a, b in ranges)

    dump = version = None
    try:
        dump = predumps.save(role, blockmap.user_club_token(expected), club_name, expected,
                             blockmap.current_date(expected)).number
        made = backups.create(BACKUP_REASON)
        version = made.number if made is not None else None
    except Exception as e:
        return Outcome(False, False, "safety", _detail(e), n, nbytes, dump, version)

    # the copies took a while; note 12: checked against the block read now
    found = game.loaded()
    if found is None or found[0] != base or found[1] != expected:
        return Outcome(False, False, "changed", "", n, nbytes, dump, version)
    if not _menu_ready(game.menu()):
        return Outcome(False, False, "menu", "", n, nbytes, dump, version)

    if before_write is not None:
        try:
            before_write(dump, version)
        except Exception as e:
            return Outcome(False, False, "safety", _detail(e), n, nbytes, dump, version)

    try:
        if game.write_ranges(base, out, ranges) is not True:
            return Outcome(False, True, "write_failed", "write not completed", n, nbytes,
                           dump, version)
        back = game.read_block(base)
    except Exception as e:
        return Outcome(False, True, "write_failed", _detail(e), n, nbytes, dump, version)
    if back != out:
        return Outcome(False, True, "write_failed", "read-back differs", n, nbytes,
                       dump, version, back if isinstance(back, bytes) else None)
    return Outcome(True, True, "ok", "", n, nbytes, dump, version, back)


class MonitorGame:
    """The real game behind `write_block`, through the window's monitor.

    Reads use the base and process the monitor's last poll found; nothing
    here searches for blocks."""
    def __init__(self, mon):
        self._mon = mon     # monitor.Monitor

    def loaded(self) -> tuple[int, bytes] | None:
        base = self._mon.loaded_base()
        block = self._mon.read_loaded_block() if base is not None else None
        return None if block is None else (base, block)

    def menu(self) -> menustate.MenuState:
        return self._mon.read_menu()

    def write_ranges(self, base: int, data: bytes, ranges) -> bool:
        # the monitor's read handle keeps the pid from being reused
        pid = self._mon.pid()
        if pid is None:
            return False
        with blockwrite.BlockWriter(pid) as writer:
            return writer.write_ranges(base, data, ranges)

    def read_block(self, base: int) -> bytes | None:
        if self._mon.loaded_base() != base:
            return None
        return self._mon.read_loaded_block()
