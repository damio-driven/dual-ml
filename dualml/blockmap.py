"""Pure readers for the Master League memory block (bytes in, values out)."""
import datetime
import struct
from dataclasses import dataclass

SIZE = 0x1880000
HEAD_LEN = 0x400

_PLAYERS_OFF = 0x40
_PLAYER_STRIDE = 0x17C
_PLAYER_NAME_OFF = 0x08
_PLAYER_NAME_MAX = 40
_PLAYER_CLUB_OFF = 0xFC
_PLAYER_CONTRACT_OFF = 0x108
_PLAYER_JOINED_OFF = 0x138

_DATE_OFF = 0x1642A34
_USER_CLUB_OFF = 0x1642A3C

# a pointer to an object on the game's heap; every world load rewrites it
LIVE_POINTER_OFF = 0x1877070
LIVE_POINTER_LEN = 8

_CLUBS_OFF = 0xADF4CC
_CLUB_STRIDE = 0x690
_CLUB_NAME_OFF = 4
_CLUB_NAME_MAX = 46


@dataclass(frozen=True)
class Club:
    token: int
    team_id: int
    index: int
    name: str


@dataclass(frozen=True)
class Player:
    slot: int
    player_id: int
    name: str
    club_token: int
    contract_end: datetime.date | None
    joined: datetime.date | None


def _cstr(buf: bytes, off: int, max_len: int) -> str:
    raw = buf[off:off + max_len]
    end = raw.find(b"\0")
    if end >= 0:
        raw = raw[:end]
    return raw.decode("utf-8", errors="replace")


def date_at(buf: bytes, off: int) -> datetime.date | None:
    """The date4 at `off` (u16 year, u8 month, u8 day); None out of the buffer, outside
    the years 2000-2100, or not a valid date."""
    if off < 0 or off + 4 > len(buf):
        return None
    year, month, day = struct.unpack_from("<HBB", buf, off)
    if not 2000 <= year <= 2100:
        return None
    try:
        return datetime.date(year, month, day)
    except ValueError:
        return None


_date_at = date_at                    # old private name, kept as an alias


def _printable_start(b: int) -> bool:
    # ASCII printable, or a valid UTF-8 lead byte.
    return 0x21 <= b <= 0x7E or 0xC2 <= b <= 0xF4


def _record_ok(head: bytes, off: int) -> bool:
    if off + 9 > len(head):
        return False
    a, b = struct.unpack_from("<II", head, off)
    return a == b and a != 0 and _printable_start(head[off + _PLAYER_NAME_OFF])


def looks_like_block_head(head: bytes) -> bool:
    return (_record_ok(head, _PLAYERS_OFF)
            and _record_ok(head, _PLAYERS_OFF + _PLAYER_STRIDE))


def is_unloaded(block: bytes) -> bool:
    """Template block of the main menu: valid head, no user club yet."""
    if len(block) < SIZE or not looks_like_block_head(block[:HEAD_LEN]):
        return False
    return user_club_token(block) == 0xFFFFFFFF


def current_date(block: bytes) -> datetime.date | None:
    return date_at(block, _DATE_OFF)


def user_club_token(block: bytes) -> int:
    return struct.unpack_from("<I", block, _USER_CLUB_OFF)[0]


def clubs(block: bytes) -> dict[int, Club]:
    result: dict[int, Club] = {}
    i = 0
    while True:
        off = _CLUBS_OFF + i * _CLUB_STRIDE
        if off + _CLUB_NAME_OFF + _CLUB_NAME_MAX > len(block):
            break
        token = struct.unpack_from("<I", block, off)[0]
        if token == 0 or token & 0x3FFF != i:
            break
        name = _cstr(block, off + _CLUB_NAME_OFF, _CLUB_NAME_MAX)
        result[token] = Club(token, token >> 14, token & 0x3FFF, name)
        i += 1
    return result


def players(block: bytes) -> list[Player]:
    result: list[Player] = []
    slot = 0
    while True:
        off = _PLAYERS_OFF + slot * _PLAYER_STRIDE
        if off + _PLAYER_STRIDE > len(block):
            break
        a, b = struct.unpack_from("<II", block, off)
        if a != b or a == 0:
            break
        result.append(Player(
            slot=slot,
            player_id=a,
            name=_cstr(block, off + _PLAYER_NAME_OFF, _PLAYER_NAME_MAX),
            club_token=struct.unpack_from("<I", block, off + _PLAYER_CLUB_OFF)[0],
            contract_end=date_at(block, off + _PLAYER_CONTRACT_OFF),
            joined=date_at(block, off + _PLAYER_JOINED_OFF),
        ))
        slot += 1
    return result


def roster(block: bytes, club_token: int) -> list[Player]:
    return [p for p in players(block) if p.club_token == club_token]


def is_consistent(block: bytes) -> bool:
    if len(block) < SIZE:
        return False
    token = user_club_token(block)
    return (looks_like_block_head(block[:HEAD_LEN])
            and current_date(block) is not None
            and token != 0
            and token in clubs(block))
