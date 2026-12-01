"""Synthetic Master League blocks for the sync tests (no game data needed)."""
import datetime
import struct

from dualml import blockmap
from dualml.sync import layout as L

_PLACEHOLDER_TEAM = 0x4000      # team id 1 << 14 for filler clubs


def blank_block() -> bytearray:
    """Zeroed block with a valid head, one club (index 0), date 01/08/2026, user = that club."""
    block = bytearray(blockmap.SIZE)
    put_player(block, 0, 1, _PLACEHOLDER_TEAM)
    put_player(block, 1, 2, _PLACEHOLDER_TEAM)
    put_club(block, _PLACEHOLDER_TEAM, "Club 0")
    set_date(block, datetime.date(2026, 8, 1))
    set_user(block, _PLACEHOLDER_TEAM)
    return block


def put_club(block: bytearray, token: int, name: str) -> None:
    """Write a club record; missing lower indexes get filler clubs so `clubs()` sees it."""
    index = token & L.CLUB_INDEX_MASK
    for i in range(index):
        off = L.CLUBS_OFF + i * L.CLUB_STRIDE
        if struct.unpack_from("<I", block, off)[0] == 0:
            struct.pack_into("<I", block, off, _PLACEHOLDER_TEAM | i)
    off = L.club_off(token)
    struct.pack_into("<I", block, off, token)
    raw = name.encode("utf-8")[:45]
    block[off + L.CLUB_NAME_FIELD:off + L.CLUB_NAME_FIELD + 46] = raw.ljust(46, b"\0")


def put_player(block: bytearray, slot: int, player_id: int, club: int) -> None:
    off = L.player_off(slot)
    struct.pack_into("<II", block, off, player_id, player_id)
    name = ("P%d" % player_id).encode("ascii")
    block[off + 8:off + 48] = name.ljust(40, b"\0")
    struct.pack_into("<I", block, off + L.PLAYER_CLUB_FIELD, club)


def put_squad(block: bytearray, token: int, entries: list[tuple[int, int]]) -> None:
    """Write the squad list and count of a club; unused entries become free."""
    if len(entries) > L.SQUAD_MAX:
        raise ValueError("too many squad entries")
    base = L.club_off(token) + L.SQUAD_LIST_REL
    for i in range(L.SQUAD_MAX):
        slot, pid = entries[i] if i < len(entries) else L.SQUAD_FREE
        struct.pack_into("<II", block, base + i * L.SQUAD_ENTRY, slot, pid)
    block[L.club_off(token) + L.SQUAD_COUNT_REL] = len(entries)


def put_matchday(block: bytearray, off: int, comp: int, round: int,
                 pairs: list[tuple[int, int, int]]) -> None:
    """Write a matchday at `off`; `pairs` are (number, home, away), at most 16."""
    if len(pairs) > L.MATCHDAY_RECORD_COUNT:
        raise ValueError("too many fixtures")
    block[off:off + L.MATCHDAY_STRIDE] = bytes(L.MATCHDAY_STRIDE)
    struct.pack_into("<I", block, off + L.MATCHDAY_COMP, comp)
    for pos in range(L.MATCHDAY_RECORD_COUNT):
        rec = off + L.MATCHDAY_RECORDS + pos * L.MATCHDAY_RECORD_STRIDE
        if pos < len(pairs):
            number, home, away = pairs[pos]
            struct.pack_into("<IIHHHH", block, rec, home, away, number, 0xFFFF, comp,
                             (pos << 6) | round)
        else:
            struct.pack_into("<II", block, rec, L.NO_TOKEN, L.NO_TOKEN)
    struct.pack_into("<I", block, off + L.MATCHDAY_TRAILER,
                     len(pairs) | ((round << 2) << 24))


def put_detail(block: bytearray, number: int, comp: int, round: int, date: datetime.date | None,
               home: int, away: int, played: bool = False, goals: tuple[int, int] = (0, 0)) -> None:
    """Write detail record `number`; `date` None writes the "no date" bytes FF FF 00 00."""
    off = L.detail_off(number)
    block[off:off + L.DETAIL_STRIDE] = bytes(L.DETAIL_STRIDE)
    struct.pack_into("<I", block, off + L.DETAIL_NUMBER, number)
    struct.pack_into("<H", block, off + L.DETAIL_COMP, comp)
    block[off + L.DETAIL_ROUND] = round
    block[off + L.DETAIL_FLAGS] = L.FLAGS_PLAYED if played else L.FLAGS_UNPLAYED
    if date is None:
        struct.pack_into("<HBB", block, off + L.DETAIL_DATE, 0xFFFF, 0, 0)
    else:
        struct.pack_into("<HBB", block, off + L.DETAIL_DATE, date.year, date.month, date.day)
    struct.pack_into("<I", block, off + L.DETAIL_HOME, home)
    struct.pack_into("<I", block, off + L.DETAIL_AWAY, away)
    block[off + L.DETAIL_HOME_GOALS] = goals[0]
    block[off + L.DETAIL_AWAY_GOALS] = goals[1]


def set_user(block: bytearray, token: int) -> None:
    """Set the user club; the club record is created when missing."""
    if struct.unpack_from("<I", block, L.club_off(token))[0] != token:
        put_club(block, token, "Club %d" % (token & L.CLUB_INDEX_MASK))
    struct.pack_into("<I", block, L.USER_CLUB_OFF, token)


def set_date(block: bytearray, date: datetime.date) -> None:
    struct.pack_into("<HBB", block, L.DATE_OFF, date.year, date.month, date.day)


def diff_ranges(x: bytes, y: bytes, chunk: int = 4096) -> list[tuple[int, int]]:
    """Half-open ranges where `x` and `y` differ (blocks of equal length), in order."""
    if len(x) != len(y):
        raise ValueError("lengths differ: %d and %d" % (len(x), len(y)))
    mx, my = memoryview(x), memoryview(y)
    out: list[tuple[int, int]] = []
    for base in range(0, len(x), chunk):
        if mx[base:base + chunk] == my[base:base + chunk]:
            continue
        for off in range(base, min(base + chunk, len(x))):
            if x[off] == y[off]:
                continue
            if out and out[-1][1] == off:
                out[-1] = (out[-1][0], off + 1)
            else:
                out.append((off, off + 1))
    return out


# --- Task 9: turns ---

def put_agenda(block: bytearray, index: int, kind: int, date: datetime.date | None,
               extra: int = 0) -> None:
    """Write agenda entry `index` (0-based over the 12 month blocks); `date` None = empty year."""
    off = L.AGENDA_OFF + index * L.AGENDA_ENTRY
    block[off:off + L.AGENDA_ENTRY] = bytes(L.AGENDA_ENTRY)
    struct.pack_into("<I", block, off + L.AGENDA_KIND, kind)
    if date is None:
        struct.pack_into("<HBB", block, off + L.AGENDA_DATE, L.AGENDA_EMPTY_YEAR, 0, 0)
    else:
        struct.pack_into("<HBB", block, off + L.AGENDA_DATE, date.year, date.month, date.day)
    struct.pack_into("<I", block, off + L.AGENDA_EXTRA, extra)


def put_daycal(block: bytearray, day: int, number: int, comp: int, round: int,
               token: int) -> None:
    """Write per-day calendar entry `day` (day of year, 0-based); number 0xFFFF = placeholder."""
    off = L.DAYCAL_OFF + day * L.DAYCAL_ENTRY
    struct.pack_into("<HHIII", block, off, number, comp, round, 2, token)


def set_detail_flags(block: bytearray, number: int, flags: int) -> None:
    block[L.detail_off(number) + L.DETAIL_FLAGS] = flags
