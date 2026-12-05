"""Readers of club squads and stat slots, and the league table recomputation."""
import struct
from dataclasses import dataclass

from dualml.sync import SyncError, check_size, layout as L, matches


@dataclass(frozen=True)
class Stat:
    comp: int
    points: int
    played: int
    won: int
    drawn: int
    lost: int
    away_wins: int
    goals_for: int
    goals_against: int
    away_goals_for: int


def player_id(block: bytes, slot: int) -> int:
    """Id of the player record in `slot` (sec 1.1)."""
    return struct.unpack_from("<I", block, L.player_off(slot) + L.PLAYER_ID)[0]


def player_club(block: bytes, slot: int) -> int:
    """Club token in the club field of the player record in `slot` (sec 1.1)."""
    return struct.unpack_from("<I", block, L.player_off(slot) + L.PLAYER_CLUB_FIELD)[0]


def _check_club(club: int) -> None:
    if (club & L.CLUB_INDEX_MASK) >= L.CLUB_COUNT:
        raise SyncError("club token 0x%X is outside the club records" % club)


def _count(block: bytes, club: int) -> int:
    count = block[L.club_off(club) + L.SQUAD_COUNT_REL]
    if count > L.SQUAD_MAX:
        raise SyncError("club 0x%X squad count %d is above %d" % (club, count, L.SQUAD_MAX))
    return count


def squad_count(block: bytes, club: int) -> int:
    """The squad count byte of `club` (SyncError above SQUAD_MAX), for writers."""
    _check_club(club)
    return _count(block, club)


def squad_list_off(club: int) -> int:
    """Absolute offset of the 40-entry squad list of `club`, for writers of entries."""
    _check_club(club)
    return L.club_off(club) + L.SQUAD_LIST_REL


def squad_words(block: bytes, club: int) -> list[tuple[int, int]]:
    """(raw first u32, id) of the first `count` squad entries of `club`: the game's
    word, high word included, for writers that copy entries."""
    check_size(block)
    _check_club(club)
    base = L.club_off(club) + L.SQUAD_LIST_REL
    return [struct.unpack_from("<II", block, base + i * L.SQUAD_ENTRY)
            for i in range(_count(block, club))]


def record_word(block: bytes, slot: int) -> int | None:
    """The squad word of player `slot`'s record (`L.PLAYER_SQUAD_WORD_REL`): the raw u32,
    high word included, that the game writes in a squad list for him; None when its low
    u16 is not `slot`. Slot 0's lies just before `L.PLAYERS_OFF` (read, never copied:
    `L.player_own_range`). SyncError for a slot outside the records or a short block."""
    check_size(block)
    if not 0 <= slot < L.PLAYER_COUNT:
        raise SyncError("slot %d is outside the player records" % slot)
    word = struct.unpack_from("<I", block, L.player_off(slot) + L.PLAYER_SQUAD_WORD_REL)[0]
    return word if word & L.SQUAD_SLOT_MASK == slot else None


def squad(block: bytes, club: int) -> list[tuple[int, int]]:
    """(slot, id) of the first `count` squad entries of `club`; the slot is the low
    u16 of the entry's first u32 (`L.SQUAD_SLOT_MASK`)."""
    return [(word & L.SQUAD_SLOT_MASK, pid) for word, pid in squad_words(block, club)]


def check_squad(block: bytes, club: int) -> None:
    """Raise SyncError unless every counted entry is a real player of that slot."""
    for slot, pid in squad(block, club):
        if (slot, pid) == L.SQUAD_FREE:
            raise SyncError("club 0x%X squad has a free entry within its count" % club)
        if slot >= L.PLAYER_COUNT:
            raise SyncError("club 0x%X squad slot %d is past the last player slot" % (club, slot))
        found = player_id(block, slot)
        if found != pid:
            raise SyncError("club 0x%X squad slot %d holds id %d, expected %d"
                            % (club, slot, found, pid))


def club_player_slots(block_a: bytes, block_b: bytes, club: int) -> list[int]:
    """Sorted slots whose club field is `club` in either block."""
    check_size(block_a)
    check_size(block_b)
    slots = set()
    for block in (block_a, block_b):
        for slot in range(L.PLAYER_COUNT):
            if player_club(block, slot) == club:
                slots.add(slot)
    return sorted(slots)


def own_record(block: bytes, slot: int) -> bytes:
    """The bytes player `slot` owns, in record order: P(slot)+0x000..+0x14E, then
    P(slot-1)+0x14F..+0x17B (record boundary, stage 11), so that a record offset
    (PLAYER_DAILY, PLAYER_TIME, PLAYER_FLAGS_REL) indexes it. Slot 0: the first
    0x14F bytes only (`L.player_own_range`)."""
    lo, hi = L.player_own_range(slot)
    p = L.player_off(slot)
    return bytes(block[p:hi]) + bytes(block[lo:p])


def player_ranges(club: int, slots: list[int]) -> list[tuple[int, int]]:
    """Copy unit of `club`'s players (sec 4.a step 6): the bytes each player of `slots`
    owns (`L.player_own_range`, stage 11: not the stride P(s)..P(s)+0x17B, whose last
    0x2D bytes are player s+1's), then the club's squad parts, as half-open ranges.
    Sorted `slots` give sorted ranges; adjacent slots give touching ranges, never
    overlapping ones."""
    base = L.club_off(club)
    return ([L.player_own_range(s) for s in slots]
            + [(base + lo, base + hi) for lo, hi in L.SQUAD_PARTS_REL])


def stat_slot_off(block: bytes, club: int, comp: int) -> int | None:
    """Absolute offset of the stat slot of `club` holding `comp`, or None."""
    check_size(block)
    _check_club(club)
    if comp == L.STAT_NONE:
        return None
    for rel in L.STAT_SLOTS_REL:
        off = L.club_off(club) + rel
        if struct.unpack_from("<H", block, off)[0] == comp:
            return off
    return None


def read_stat(block: bytes, club: int, comp: int) -> Stat | None:
    off = stat_slot_off(block, club, comp)
    if off is None:
        return None
    head = struct.unpack_from(L.STAT_HEAD_FORMAT, block, off)
    goals = struct.unpack_from(L.STAT_GOALS_FORMAT, block, off + L.STAT_GOALS_REL)
    return Stat(*head, *goals)


def computed_table(block: bytes, comp: int) -> dict[int, Stat]:
    """Table of `comp` from its played detail records; every club of its fixtures is a member.

    Each fixture's detail record must hold the fixture's clubs on the same sides and
    the same competition, else SyncError (the record is found by number only).
    """
    check_size(block)
    rows: dict[int, list[int]] = {}   # points, played, won, drawn, lost, away wins, gf, ga, agf
    for md in matches.league_matchdays(block, comp):
        for fx in md.fixtures:
            home = rows.setdefault(fx.home, [0] * 9)
            away = rows.setdefault(fx.away, [0] * 9)
            d = matches.detail(block, fx.number)
            if d is None:
                raise SyncError("match %d of competition 0x%X has no detail record" % (fx.number, comp))
            if (d.home, d.away, d.comp) != (fx.home, fx.away, comp):
                raise SyncError("match %d of competition 0x%X: the detail record holds 0x%X - 0x%X in "
                                "competition 0x%X, the matchday record 0x%X - 0x%X"
                                % (fx.number, comp, d.home, d.away, d.comp, fx.home, fx.away))
            if not d.played:
                continue
            hg, ag = d.home_goals, d.away_goals
            home[1] += 1
            away[1] += 1
            home[6] += hg
            home[7] += ag
            away[6] += ag
            away[7] += hg
            away[8] += ag
            if hg > ag:
                home[0] += L.POINTS_WIN
                home[2] += 1
                away[4] += 1
            elif hg < ag:
                away[0] += L.POINTS_WIN
                away[2] += 1
                away[5] += 1
                home[4] += 1
            else:
                home[0] += L.POINTS_DRAW
                away[0] += L.POINTS_DRAW
                home[3] += 1
                away[3] += 1
    return {club: Stat(comp, *r) for club, r in rows.items()}


def apply_table(block: bytearray, comp: int) -> None:
    """Write the computed table into every member's slot for `comp` (mutates `block`)."""
    table = computed_table(bytes(block), comp)
    writes = []
    for club, s in table.items():
        off = stat_slot_off(block, club, comp)
        if off is None:
            raise SyncError("club 0x%X has no stat slot for competition 0x%X" % (club, comp))
        if max(s.points, s.played, s.won, s.drawn, s.lost, s.away_wins) > L.STAT_COUNT_MAX:
            raise SyncError("club 0x%X stat does not fit a byte" % club)
        writes.append((off, s))
    for off, s in writes:
        struct.pack_into(L.STAT_COUNTS_FORMAT, block, off + L.STAT_POINTS_REL,
                         s.points, s.played, s.won, s.drawn, s.lost, s.away_wins)
        struct.pack_into(L.STAT_GOALS_FORMAT, block, off + L.STAT_GOALS_REL,
                         s.goals_for, s.goals_against, s.away_goals_for)
