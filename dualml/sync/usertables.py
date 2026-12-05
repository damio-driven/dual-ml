"""The user club tables of a player who moves between the two user clubs.

`layout.USER_TABLES`: the tables only the user club has, one row per player keyed by
(u32, id), the u32 his record word as the game writes it (slot in the low u16, his
career's high word above: `_named`, F-10). A moved player's own rows (`OwnRows`:
development, history, training points) travel with him; his other rows are made as the spike's recipe made them
(`tools\\dealwrite.py` `tables_add` / `tables_remove`, `tools\\dlwrite.py`
`tables_loan_out`, `status_move_end`, `status_set`, `budget_add`, `tools\\pggrow.py rows`),
with the 82-row bound and the short table at `0x1674DA8` (O-5).

Pure: no file, process or window; nothing mutates its inputs except the documented `out`,
and a function that raises `SyncError` leaves `out` unchanged. `deals` imports this
module, never the reverse.
"""
import dataclasses
import datetime
import struct
from typing import Collection

from dualml.sync import SyncError, check_size, clubs, layout as L

_KEY = struct.Struct("<II")
_TABLES = {t[0]: t for t in L.USER_TABLES}
_STATUS = next(t for t in L.USER_TABLES if t[3] == "status")
_I32 = (-2 ** 31, 2 ** 31 - 1)


@dataclasses.dataclass(frozen=True)
class OwnRows:
    """The bodies of a player's own rows in the world he leaves, which travel with him
    (stage 11 sec 10): `dev` = `0x16BF720` row +0x08..+0x16F (development), `hist` =
    `0x16E8E58` row +0x08..+0xBF, `points` = `0x16EE864` row +0x08..+0x33
    (`layout.OWN_ROWS`). Their lengths are checked by `fill_rows` and `add`."""
    dev: bytes
    hist: bytes
    points: bytes


# -- rows ------------------------------------------------------------------------------

def _offs(table: tuple) -> range:
    start, stride, n, _ = table
    return range(start, start + stride * n, stride)


def _key(block, off: int) -> tuple[int, int]:
    return _KEY.unpack_from(block, off)


def _free(block, off: int) -> bool:
    return _key(block, off) in L.ROW_FREE_KEYS


def _named(block, key: tuple[int, int]) -> tuple[int, int]:
    """The (slot, id) a row key names: the one key rule of every reader. The game keys a
    player's rows with his record word (`clubs.record_word`: his slot in the low u16, his
    career's high word above, 0 for many players), as it writes his squad entries: every
    non-free key of the stored dumps with a high word is the record word of its slot,
    with that slot's id (F-9, F-10). So the slot is the key's low u16 when the key's u32
    is the bare slot (the product's own rows before F-10 too) or the record word of that
    slot. Any other key (a high word that is not that record's, a low u16 past the last
    slot) is given back as read: it names no player and matches no (slot, id), as before
    F-10 (never seen in a dump: open for a game probe)."""
    word, pid = key
    slot = word & L.SQUAD_SLOT_MASK
    if word == slot or (slot < L.PLAYER_COUNT and clubs.record_word(block, slot) == word):
        return slot, pid
    return key


def _keyed(block, table: tuple, slot: int, player: int) -> list[int]:
    """Offsets of the rows of `table` keyed (slot, player) by `_named`."""
    return [off for off in _offs(table) if _named(block, _key(block, off)) == (slot, player)]


def _new_key(block, slot: int, player: int) -> bytes:
    """The key `add` writes for (slot, player) in `block`: his record word there, high
    word kept, as the game keys a row (F-10); the bare slot when the record word does not
    name his slot (a block taken mid-load holds 0 there: as before F-10)."""
    word = clubs.record_word(block, slot)
    return _KEY.pack(slot if word is None else word, player)


def _one_row(block, start: int, slot: int, player: int) -> int:
    """Offset of the one row of table `start` keyed (slot, player); SyncError naming the
    table when there is none or more than one."""
    found = _keyed(block, _TABLES[start], slot, player)
    if len(found) != 1:
        raise SyncError("player %d (slot %d) has %s row in table 0x%X"
                        % (player, slot, "no" if not found else "more than one", start))
    return found[0]


def _first_free(block, table: tuple) -> int | None:
    return next((off for off in _offs(table) if _free(block, off)), None)


def rows_of(block: bytes, slot: int, player: int) -> list[int]:
    """The start of each table of `layout.USER_TABLES` that holds a row keyed (slot,
    player) (`_named`: with the bare slot or his record word), in table order (ruling
    R52; read only)."""
    return [t[0] for t in L.USER_TABLES if _keyed(block, t, slot, player)]


def status_of(block: bytes, slot: int, player: int) -> list[int]:
    """The status byte (`STATUS_REL`) of each status row keyed (slot, player) by
    `_named`, in row order (read only)."""
    return [block[off + L.STATUS_REL] for off in _keyed(block, _STATUS, slot, player)]


def own_rows(block: bytes, slot: int, player: int) -> OwnRows:
    """The three bodies of the player's own rows (`layout.OWN_ROWS`). SyncError when a
    row is missing or two rows hold his key."""
    bodies = []
    for start, lo, hi in L.OWN_ROWS:
        off = _one_row(block, start, slot, player)
        bodies.append(bytes(block[off + lo:off + hi]))
    return OwnRows(*bodies)


def _check_rows(rows: OwnRows) -> None:
    for (start, lo, hi), body in zip(L.OWN_ROWS, (rows.dev, rows.hist, rows.points)):
        if not isinstance(body, (bytes, bytearray)) or len(body) != hi - lo:
            raise SyncError("own row of table 0x%X has %s bytes, expected %d"
                            % (start, len(body) if isinstance(body, (bytes, bytearray)) else "no",
                               hi - lo))


def _newcomer_bodies(block, slot: int, player: int, rows: OwnRows) -> list[tuple[int, bytes]]:
    """(offset, bytes) of the newcomer bodies in the player's existing rows; SyncError
    naming the table when a row is missing or doubled."""
    writes = []
    for (start, lo, hi), body in zip(L.OWN_ROWS, (rows.dev, rows.hist, rows.points)):
        writes.append((_one_row(block, start, slot, player) + lo, bytes(body)))
    stats = _TABLES[L.STATS_TABLE]
    writes.append((_one_row(block, L.STATS_TABLE, slot, player) + _KEY.size, bytes(stats[1] - _KEY.size)))
    short = _TABLES[L.SHORT_TABLE]
    writes.append((_one_row(block, L.SHORT_TABLE, slot, player) + _KEY.size,
                   bytes([L.NEWCOMER_SHORT]) + bytes(short[1] - _KEY.size - 1)))
    return writes


def fill_rows(out: bytearray, slot: int, player: int, rows: OwnRows) -> None:
    """Write the newcomer bodies into the player's existing rows (`tools\\pggrow.py rows`):
    the three `OWN_ROWS` bodies from `rows`, his statistics body zeros, his short-table
    row `NEWCOMER_SHORT` then zeros. SyncError, `out` unchanged, when a body of `rows` has
    the wrong length or a row is missing (the error names the table) or doubled."""
    _check_rows(rows)
    for off, data in _newcomer_bodies(out, slot, player, rows):
        out[off:off + len(data)] = data


# -- the short table (ruling R48) -------------------------------------------------------

def _status_keys(block) -> set[tuple[int, int]]:
    return {_named(block, _key(block, off)) for off in _offs(_STATUS) if not _free(block, off)}


def short_kinds(block: bytes, club: int) -> list[str]:
    """The kind of each of the 40 short rows for the user club `club` (R48; read only):
    "free" (key in `ROW_FREE_KEYS`); "own" (the key names a player record - `_named`: the
    bare slot or his record word, and the id at that slot is the key's id - whose club is
    `club`, or who has a status row and whose record shows the loan out: +0x11A bit 0 (F-12), owner
    +0x130 `club`); "market" (the key names a player record of another club or none, with
    no status row: the game's 01/01 and 02/07 fills, offline-5 sec 2, 7, keyed with the
    record word: a clubless player's high word kept, F-10); "unknown" (anything else: a
    key that is no player, a former player with a status row, a key whose id is not the
    record's). An unknown row is never overwritten."""
    check_size(block)
    status = _status_keys(block)
    kinds = []
    for off in _offs(_TABLES[L.SHORT_TABLE]):
        key = _key(block, off)
        if key in L.ROW_FREE_KEYS:
            kinds.append("free")
            continue
        slot, pid = _named(block, key)
        if not (slot < L.PLAYER_COUNT and pid != 0 and clubs.player_id(block, slot) == pid):
            kinds.append("unknown")
            continue
        p = L.player_off(slot)
        record_club = clubs.player_club(block, slot)
        if record_club == club:
            kinds.append("own")
        elif (slot, pid) in status:
            loaned_out = (L.loan_marked(block[p + L.PLAYER_LOAN_FLAG])
                          and struct.unpack_from("<I", block, p + L.PLAYER_PREV_CLUB)[0] == club)
            kinds.append("own" if loaned_out else "unknown")
        else:
            kinds.append("market")
    return kinds


def short_place(block: bytes, club: int) -> tuple[str, int | None]:
    """Where a newcomer of `club` goes in the short table (R48; read only):
    ("free", the highest free row) - where the game put its own newcomers (dump, three
    cases); else ("market", the lowest market row) - as the game did for De Schutter (dump,
    once; "lowest" inferred from that case; overwriting from outside never written, probe
    Q-B); else ("full", None) when all 40 rows are own; else ("unknown", None)."""
    kinds = short_kinds(block, club)
    if "free" in kinds:
        return "free", max(k for k, v in enumerate(kinds) if v == "free")
    if "market" in kinds:
        return "market", kinds.index("market")
    if all(v == "own" for v in kinds):
        return "full", None
    return "unknown", None


def overwritten_market_rows(before: bytes, after: bytes, club: int
                            ) -> list[tuple[int, tuple[int, int], tuple[int, int]]]:
    """(index, old key, new key) of each short-table row that `short_kinds(before, club)`
    calls "market" and whose key differs in `after`, in row order, the keys as read (u32,
    id) (read only; rulings
    R61 (4), R63 (6)): the kinds are read in the block before the write, the keys in the
    block about to be written, both before any byte reaches the game."""
    check_size(after, "after")
    kinds = short_kinds(before, club)
    out = []
    for k, off in enumerate(_offs(_TABLES[L.SHORT_TABLE])):
        old, new = _key(before, off), _key(after, off)
        if kinds[k] == "market" and old != new:
            out.append((k, old, new))
    return out


def missing_tables(block: bytes, club: int) -> list[int]:
    """The starts of the tables where a newcomer of `club` would find no place, in table
    order (read only): a fill, status or compact table with no free row; the short table
    when `short_place` is "full" or "unknown". The predicate of `add`'s refusal and of the
    `table_full` refusal at recording (R49)."""
    check_size(block)
    out = []
    for table in L.USER_TABLES:
        if table[3] == "short":
            if short_place(block, club)[0] in ("full", "unknown"):
                out.append(table[0])
        elif _first_free(block, table) is None:
            out.append(table[0])
    return out


# -- template (ruling R37) --------------------------------------------------------------

def _has_fill_rows(block, slot: int, player: int) -> bool:
    return all(len(_keyed(block, t, slot, player)) == 1 for t in L.USER_TABLES if t[3] == "fill")


def template_of(block: bytes, club: int, leave_out: Collection[int] = ()) -> tuple[int, int]:
    """(slot, id) of the first player of `club`'s squad list (`clubs.squad`), less the ids
    in `leave_out`, who holds one row in every table of rule "fill": the player whose
    bodies `add` copies (R37, `dlwrite.py slave`'s default). SyncError when there is none."""
    check_size(block)
    for slot, pid in clubs.squad(block, club):
        if pid not in leave_out and _has_fill_rows(block, slot, pid):
            return slot, pid
    raise SyncError("club 0x%X has no player with a row in every user table" % club)


# -- add, remove, loan out, status ------------------------------------------------------

def _date4(date: datetime.date) -> bytes:
    return struct.pack("<HBB", date.year, date.month, date.day)


def add(out: bytearray, slot: int, player: int, rows: OwnRows, status: int, date: datetime.date,
        club: int, template: tuple[int, int]) -> tuple[int, int, int] | None:
    """Give the newcomer (slot, player) a row in every user table of `club`'s world `out`,
    as `dealwrite.tables_add` did with `template` (R37), then `fill_rows`. Every key is
    his record word in `out` and his id (`_new_key`: high word kept, as the game keys a
    row; the tools and the product before F-10 wrote the bare slot):
    - a fill table except contracts: the first free row, key + the template's body;
    - contracts `CONTRACTS_TABLE`: the first free row, key, 8 x 0, date4 of `date`, 4 x 0;
    - status: the first free row, its other bytes kept, key + `status` at `STATUS_REL`;
    - a compact table: the first free row (appended: kept closed up), key + the
      template's body, zeros when the template has no row there;
    - the short table: the row `short_place` gives (R48), key + zeros;
    - then `fill_rows`: the three `OWN_ROWS` from `rows`, the statistics body zeros, the
      short body `NEWCOMER_SHORT` then zeros.
    Returns (index, key u32, id) of the market row overwritten in the short table, its key
    as read (the u32 holds the high word of a record word), else None.

    Atomic: SyncError and `out` unchanged when `status` is not `STATUS_BOUGHT` /
    `STATUS_LOAN_IN`, a body of `rows` has the wrong length, the newcomer already holds a
    row in a table ("newcomer_has_rows" and the tables, R52: a second row with his key was
    never written on the game), the template has not one row in every fill table, or a
    table has no place ("table_full" and the table: the short table when `short_place` is
    "full" or "unknown")."""
    check_size(out, "out")
    if status not in (L.STATUS_BOUGHT, L.STATUS_LOAN_IN):
        raise SyncError("status 0x%X is not a newcomer's" % status)
    _check_rows(rows)
    kept = rows_of(out, slot, player)
    if kept:
        raise SyncError("newcomer_has_rows " + " ".join("0x%X" % t for t in kept))
    if not _has_fill_rows(out, *template):
        raise SyncError("template %d (slot %d) has not one row in every fill table"
                        % (template[1], template[0]))
    key = _new_key(out, slot, player)
    writes, overwritten = [], None
    for table in L.USER_TABLES:
        start, stride, n, rule = table
        body_size = stride - _KEY.size
        if rule == "short":
            place, index = short_place(out, club)
            if place not in ("free", "market"):
                raise SyncError("table_full 0x%X" % start)
            off = start + stride * index
            if place == "market":
                overwritten = (index, *_key(out, off))
            writes.append((off, key + bytes(body_size)))
            continue
        off = _first_free(out, table)
        if off is None:
            raise SyncError("table_full 0x%X" % start)
        if start == L.CONTRACTS_TABLE:
            writes.append((off, key + bytes(8) + _date4(date) + bytes(body_size - 8 - L.DATE4_SIZE)))
        elif rule == "status":
            row = bytearray(out[off:off + stride])
            row[:_KEY.size] = key
            row[L.STATUS_REL] = status
            writes.append((off, bytes(row)))
        else:
            tpl = _keyed(out, table, *template)
            body = bytes(out[tpl[0] + _KEY.size:tpl[0] + stride]) if tpl else bytes(body_size)
            writes.append((off, key + body))
    for off, data in writes:
        out[off:off + len(data)] = data
    fill_rows(out, slot, player, rows)
    return overwritten


def _empty_row(block, table: tuple) -> bytes:
    """The table's empty row: its last row when that row's key is the game's free key
    (0xFFFF, 0) (0x1719B94 holds 0xFFFF markers), else (0xFFFF, 0) + zeros, exactly as
    `tables_remove` (it compares with `FREE_KEY` only: a last row keyed (0, 0), as the
    contracts table's, gives (0xFFFF, 0) + zeros; golden `deal_s8_d1`)."""
    start, stride, n, _ = table
    last = start + stride * (n - 1)
    if _key(block, last) == L.ROW_FREE_KEYS[0]:
        return bytes(block[last:last + stride])
    return _KEY.pack(*L.ROW_FREE_KEYS[0]) + bytes(stride - _KEY.size)


def _close_up(block, table: tuple, off: int) -> list[tuple[int, bytes]]:
    """The write that closes up a compact table over the row at `off`: the rows after it
    move up one, the last row becomes free key + zeros."""
    start, stride, n, _ = table
    end = start + stride * n
    data = bytes(block[off + stride:end]) + _KEY.pack(*L.ROW_FREE_KEYS[0]) + bytes(stride - _KEY.size)
    return [(off, data)]


def _one_or_none(block, table: tuple, slot: int, player: int) -> int | None:
    found = _keyed(block, table, slot, player)
    if len(found) > 1:
        raise SyncError("player %d (slot %d) has more than one row in table 0x%X"
                        % (player, slot, table[0]))
    return found[0] if found else None


def remove(out: bytearray, slot: int, player: int) -> None:
    """A permanent leaver (`dealwrite.tables_remove`): each fill row reset with the
    table's empty row; the short row reset to free key + zero body, as the game's free
    row; each compact table closed up; the status row kept, `STATUS_LEFT`. A table
    without his row is left alone. SyncError, `out` unchanged, when a table holds two."""
    check_size(out, "out")
    writes = []
    for table in L.USER_TABLES:
        start, stride, _, rule = table
        off = _one_or_none(out, table, slot, player)
        if off is None:
            continue
        if rule == "status":
            writes.append((off + L.STATUS_REL, bytes([L.STATUS_LEFT])))
        elif rule == "compact":
            writes += _close_up(out, table, off)
        elif rule == "short":
            writes.append((off, _KEY.pack(*L.ROW_FREE_KEYS[0]) + bytes(stride - _KEY.size)))
        else:
            writes.append((off, _empty_row(out, table)))
    for off, data in writes:
        out[off:off + len(data)] = data


def loan_out(out: bytearray, slot: int, player: int) -> None:
    """A player loaned out (`dlwrite.tables_loan_out`): fill and short rows kept; each
    compact table closed up; the status row moved after the last used row (status !=
    `STATUS_EMPTY`), the rows between closing up, status `STATUS_LOAN_IN` (C2), as
    `status_move_end` and the game's loan out (stage 5). A table without his row is left
    alone. SyncError, `out` unchanged, when a table holds two, or when no status row is
    other than `STATUS_EMPTY` (his own row C7 too: no last used row)."""
    check_size(out, "out")
    writes = []
    for table in L.USER_TABLES:
        start, stride, n, rule = table
        off = _one_or_none(out, table, slot, player)
        if off is None:
            continue
        if rule == "compact":
            writes += _close_up(out, table, off)
        elif rule == "status":
            rows = [bytes(out[o:o + stride]) for o in _offs(table)]
            k = (off - start) // stride
            used = max((i for i, r in enumerate(rows) if r[L.STATUS_REL] != L.STATUS_EMPTY),
                       default=None)
            if used is None:
                raise SyncError("status table 0x%X has no row other than 0x%X: no place for "
                                "the row of player %d (slot %d) after a loan out"
                                % (start, L.STATUS_EMPTY, player, slot))
            row = bytearray(rows.pop(k))
            row[L.STATUS_REL] = L.STATUS_LOAN_IN
            rows.insert(used, bytes(row))
            writes.append((start, b"".join(rows)))
    for off, data in writes:
        out[off:off + len(data)] = data


def set_status(out: bytearray, slot: int, player: int, status: int) -> None:
    """Set the status byte of the player's status row in place (`dlwrite.status_set`).
    SyncError, `out` unchanged, when he has no status row (or two) or `status` is not a
    byte."""
    check_size(out, "out")
    if not 0 <= status <= 0xFF:
        raise SyncError("status %r is not a byte" % (status,))
    off = _one_row(out, _STATUS[0], slot, player)
    out[off + L.STATUS_REL] = status


def budget_add(out: bytearray, yen: int) -> None:
    """Add `yen` to the user club's budget (`BUDGET_OFF`, i32 in `MONEY_UNIT`):
    `yen / MONEY_UNIT` units. SyncError, `out` unchanged, when `yen` is not a whole number
    of units (ruling R76, M-8: the recording paths refuse such an amount first, R75; this is
    the backstop, no longer R46's floor) or the result does not fit an i32."""
    check_size(out, "out")
    if yen % L.MONEY_UNIT:
        raise SyncError("%d yen is not a multiple of %d yen" % (yen, L.MONEY_UNIT))
    units = yen // L.MONEY_UNIT
    value = struct.unpack_from("<i", out, L.BUDGET_OFF)[0] + units
    if not _I32[0] <= value <= _I32[1]:
        raise SyncError("budget %d units does not fit an i32" % value)
    struct.pack_into("<i", out, L.BUDGET_OFF, value)
