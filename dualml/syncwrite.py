"""The one gate through which a sync block is written into the running game.

`write_block` writes into the game only the ranges where a recipe's output
differs from the block the recipe ran on, and only after every check passed
(design sec 7, reference sec 4): the live block is still that block, the
Master League menu is ready, the whole block was saved to `predump\\` and the
pair of save files has a version. Afterwards the block is read back. There
is no second attempt and no write-back: when a write fails the caller tells
the user to leave without saving and offers the restore.

`write_region` does the same for the outside region (the displayed tables,
scorers and assists): whole table blocks the copy rule writes, after the same
checks, with the whole region saved to `sync\\tabelle_prima.bin.z` first.

The window and `syncstep` reach the game's memory only through `write_block`
and `write_region`. Their `game` argument hides the real game behind this
interface (`MonitorGame` is the real one, tests pass a fake):

    loaded()                          (base, bytes) of the one consistent
                                      block; None with zero or several
    menu()                            menustate.MenuState of the menu
    write_ranges(base, data, ranges)  write data[lo:hi] at base + lo for each
                                      range; True if every byte was written
    read_block(base)                  the block read back, None if unreadable
    region()                          (base, bytes) of the one outside region,
                                      searched afresh; None with zero or several
    write_region_ranges(base, data, ranges)
                                      `write_ranges` for the region (each range
                                      inside one table block k < 600)
    read_region(base)                 the region read back, None if unreadable
                                      or no longer at `base`
"""
from collections.abc import Callable
from dataclasses import dataclass, field

from . import blockmap, blockwrite, fileio, menustate
from .sync import layout as L, standings, verify

BACKUP_REASON = "prima della sincronizzazione"


@dataclass(frozen=True)
class Outcome:
    """What `write_block` did. `code`: "ok", "nothing", "bad_block",
    "no_world", "changed", "menu", "safety", "record" (the caller's record before the
    write failed) or "write_failed". `wrote`: the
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
    """The text of an exception; its type's name when the text is empty; a file held by
    another program said plainly (`fileio.plain`, F-5b: no raw WinError)."""
    return fileio.plain(e)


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
       at the next start); any exception: "record", nothing written;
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
        except Exception as e:              # F-5b: the record, not a safety copy
            return Outcome(False, False, "record", _detail(e), n, nbytes, dump, version)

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


def _whole_region(region) -> bool:
    """`region` is REGION_SIZE bytes with the region's magic."""
    return isinstance(region, (bytes, bytearray)) and standings.is_region(region)


def _played_seasons(region: bytes) -> bool:
    """The directory of `region` lists at least one plausible season year (ruling
    R18: size, magic and "exactly one" cannot tell the tables region from another
    lone allocation of that size; a zeroed directory parses as season 0)."""
    lo, hi = L.TABLE_YEARS
    return any(lo <= year < hi for year in standings.directory_seasons(region))


def region_ranges(expected: bytes, out: bytes) -> list[tuple[int, int]] | None:
    """The whole table blocks where `out` differs from `expected`, in order, as
    half-open ranges of the region; None when `out` differs anywhere else (the
    region header, the directory, a block k >= TABLE_BLOCKS_WRITABLE) or in a block
    that the copy rule (`standings.plan_copy`, with `out` standing for the
    master's region) does not let it write: a header of another competition or
    year, a season or a block the slave's directory does not list, a block free in
    both."""
    first = L.TABLE_BLOCK_OFF
    end = L.table_block_off(L.TABLE_BLOCKS_WRITABLE)
    if out[:first] != expected[:first] or out[end:] != expected[end:]:
        return None
    n = L.TABLE_BLOCK_STRIDE
    differ = [k for k in range(L.TABLE_BLOCKS_WRITABLE)
              if out[L.table_block_off(k):L.table_block_off(k) + n]
              != expected[L.table_block_off(k):L.table_block_off(k) + n]]
    if not differ:
        return []
    copy = {v.index for v in standings.plan_copy(out, expected) if v.verdict == standings.COPY}
    if any(k not in copy for k in differ):
        return None
    return [(L.table_block_off(k), L.table_block_off(k) + n) for k in differ]


def write_region(game, expected: bytes, out: bytes, *, role: str, copy_store, backups,
                 before_write=None, base: int | None = None,
                 still_there: Callable[[], bool] | None = None) -> Outcome:
    """Write into the game's outside region the whole table blocks where `out`
    (`standings.copy_tables`' region) differs from `expected`, the live region
    it was made from. `copy_store`: the store of the whole region before the
    write (`pair.tables_before_store`, `sync\\tabelle_prima.bin.z`); `backups`:
    backups.BackupStore; `before_write(version)`: the caller's intent record,
    None for none; `base`: the base of the reading `expected` was taken from
    (ruling R21), None for none; `still_there()`: True while the loaded world's block
    is still the transplant the tables complete (ruling R23: a reload of the slave's
    own save may give back the same region at the same base), None for no such check.
    The order of `write_block`; nothing is written unless every step before the write
    passed:

    1. `out` and `expected` are whole regions (REGION_SIZE, magic), `role` is
       "slave" (the tables go from the master into the slave only), and `out`
       differs from `expected` only in whole table blocks k < TABLE_BLOCKS_WRITABLE
       that the copy rule writes (`region_ranges`), else "bad_block";
    2. the game has one region, else "no_world"; its directory lists a season
       (ruling R18), else "no_world"; it is at `base` when one is given and is
       `expected` byte for byte, else "changed";
    3. the menu is ready, else "menu";
    4. no differing block: "nothing", with no copy made;
    5. safety copies: the whole region, then a version of the save files; any
       exception: "safety";
    6. the region and the menu read again: same base and bytes, else "changed";
       menu ready, else "menu"; then `still_there()`: False gives "changed";
    6b. `before_write(version)`; any exception: "record", nothing written;
    7. one write of the blocks, then one read-back of the region at that base:
       "ok" when it equals `out`; a false return, an exception or another
       read-back: "write_failed".

    Exceptions of `game.region()`, `game.menu()` and `still_there()` are not
    caught: they leave the game unwritten. `Outcome.dump` is always None (the
    region's copy has no number)."""
    if (not _whole_region(expected) or not _whole_region(out) or role != "slave"):
        return Outcome(False, False, "bad_block")
    expected, out = bytes(expected), bytes(out)
    ranges = region_ranges(expected, out)
    if ranges is None:
        return Outcome(False, False, "bad_block")

    found = game.region()
    if found is None:
        return Outcome(False, False, "no_world")
    if not _whole_region(found[1]) or not _played_seasons(found[1]):
        return Outcome(False, False, "no_world")
    # a reload moves the region: same bytes elsewhere are not the region read
    if (base is not None and found[0] != base) or found[1] != expected:
        return Outcome(False, False, "changed")
    base = found[0]
    if not _menu_ready(game.menu()):
        return Outcome(False, False, "menu")

    if not ranges:
        return Outcome(True, False, "nothing")
    n, nbytes = len(ranges), sum(b - a for a, b in ranges)

    version = None
    try:
        copy_store.save(expected)
        made = backups.create(BACKUP_REASON)
        version = made.number if made is not None else None
    except Exception as e:
        return Outcome(False, False, "safety", _detail(e), n, nbytes, None, version)

    # the copies took a while: checked against the region found now
    found = game.region()
    if found is None or found[0] != base or found[1] != expected:
        return Outcome(False, False, "changed", "", n, nbytes, None, version)
    if not _menu_ready(game.menu()):
        return Outcome(False, False, "menu", "", n, nbytes, None, version)
    # the region outlives a reload of the slave's own save: the block tells (ruling R23)
    if still_there is not None and still_there() is not True:
        return Outcome(False, False, "changed", "", n, nbytes, None, version)

    if before_write is not None:
        try:
            before_write(version)
        except Exception as e:              # F-5b: the record, not a safety copy
            return Outcome(False, False, "record", _detail(e), n, nbytes, None, version)

    try:
        if game.write_region_ranges(base, out, ranges) is not True:
            return Outcome(False, True, "write_failed", "write not completed", n, nbytes,
                           None, version)
        back = game.read_region(base)
    except Exception as e:
        return Outcome(False, True, "write_failed", _detail(e), n, nbytes, None, version)
    if back != out:
        return Outcome(False, True, "write_failed", "read-back differs", n, nbytes,
                       None, version, back if isinstance(back, bytes) else None)
    return Outcome(True, True, "ok", "", n, nbytes, None, version, back)


class MonitorGame:
    """The real game behind `write_block` and `write_region`, through the
    window's monitor.

    Block reads use the base and process the monitor's last poll found; nothing
    here searches for blocks. The outside region is searched afresh at every
    read (its base moves at every load)."""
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

    def region(self) -> tuple[int, bytes] | None:
        return self._mon.read_region()

    def write_region_ranges(self, base: int, data: bytes, ranges) -> bool:
        pid = self._mon.pid()
        if pid is None:
            return False
        with blockwrite.BlockWriter(pid) as writer:
            return writer.write_region_ranges(base, data, ranges)

    def read_region(self, base: int) -> bytes | None:
        """The region read back: found afresh, None unless it is still at `base`."""
        found = self._mon.read_region()
        if found is None or found[0] != base:
            return None
        return found[1]
