"""Readers of the matchday array and the detail records."""
import datetime
import struct
from collections.abc import Iterator
from dataclasses import dataclass

from dualml import blockmap
from dualml.sync import SyncError, check_size, layout as L


@dataclass(frozen=True)
class Fixture:
    comp: int
    matchday_off: int
    position: int       # index of the record inside its matchday
    number: int
    home: int
    away: int
    slot_position: int = 0   # position in its round (RECORD_SLOT >> RECORD_POSITION_SHIFT)


@dataclass(frozen=True)
class Matchday:
    off: int
    comp: int
    round: int
    fixtures: tuple[Fixture, ...]


@dataclass(frozen=True)
class Detail:
    number: int
    comp: int
    round: int
    date: datetime.date | None
    home: int
    away: int
    played: bool
    flags: int
    home_goals: int
    away_goals: int
    off: int


def _read_matchday(block: bytes, off: int, comp: int) -> Matchday:
    fixtures = []
    for pos in range(L.MATCHDAY_RECORD_COUNT):
        rec = L.record_off(off, pos)
        home, away = struct.unpack_from("<II", block, rec + L.RECORD_HOME)
        if home == L.NO_TOKEN and away == L.NO_TOKEN:
            continue
        number = struct.unpack_from("<H", block, rec + L.RECORD_NUMBER)[0]
        slot = struct.unpack_from("<H", block, rec + L.RECORD_SLOT)[0]
        fixtures.append(Fixture(comp, off, pos, number, home, away, slot >> L.RECORD_POSITION_SHIFT))
    trailer = struct.unpack_from("<I", block, off + L.MATCHDAY_TRAILER)[0]
    return Matchday(off, comp, (trailer >> L.TRAILER_ROUND_BYTE_SHIFT) >> L.TRAILER_ROUND_SHIFT, tuple(fixtures))


def matchdays(block: bytes) -> list[Matchday]:
    """Every used matchday slot up to MATCHDAY_END; free slots are skipped, not a stop."""
    check_size(block)
    found = []
    for off in range(L.MATCHDAY_OFF, L.MATCHDAY_END - L.MATCHDAY_STRIDE + 1, L.MATCHDAY_STRIDE):
        comp = struct.unpack_from("<I", block, off + L.MATCHDAY_COMP)[0]
        if comp in L.MATCHDAY_FREE_CODES:
            continue
        found.append(_read_matchday(block, off, comp))
    return found


def league_matchdays(block: bytes, comp: int) -> list[Matchday]:
    return [m for m in matchdays(block) if m.comp == comp]


def detail(block: bytes, number: int) -> Detail | None:
    """Detail record of match `number`, or None when the slot holds another number."""
    check_size(block)
    return _detail_at(block, number)


def _detail_at(block: bytes, number: int) -> Detail | None:
    if not 0 <= number < L.DETAIL_SCAN_COUNT:
        return None
    off = L.detail_off(number)
    if struct.unpack_from("<I", block, off + L.DETAIL_NUMBER)[0] != number:
        return None
    flags = block[off + L.DETAIL_FLAGS]
    return Detail(
        number=number,
        comp=struct.unpack_from("<H", block, off + L.DETAIL_COMP)[0],
        round=block[off + L.DETAIL_ROUND],
        date=blockmap.date_at(block, off + L.DETAIL_DATE),
        home=struct.unpack_from("<I", block, off + L.DETAIL_HOME)[0],
        away=struct.unpack_from("<I", block, off + L.DETAIL_AWAY)[0],
        played=bool(flags & L.FLAG_PLAYED),
        flags=flags,
        home_goals=block[off + L.DETAIL_HOME_GOALS],
        away_goals=block[off + L.DETAIL_AWAY_GOALS],
        off=off,
    )


def details(block: bytes) -> Iterator[Detail]:
    check_size(block)   # eager: raises at the call, not at the first next()
    return _scan_details(block)


def _scan_details(block: bytes) -> Iterator[Detail]:
    for number in range(L.DETAIL_SCAN_COUNT):
        d = _detail_at(block, number)
        if d is not None:
            yield d


def _sort_key(d: Detail) -> tuple:
    return (d.date is None, d.date or datetime.date.min, d.number)


def club_details(block: bytes, club: int) -> list[Detail]:
    """Details with `club` at either side, sorted by (date, number); no date last."""
    return sorted((d for d in details(block) if club in (d.home, d.away)), key=_sort_key)


def next_unplayed(block: bytes, club: int) -> Detail | None:
    """Earliest unplayed match of `club` in any competition (reference sec 5).

    Undrawn qualifier ties carry flags 0x00 (first leg) or 0x10 (second leg) at day
    zero: seen, undocumented in sec 2.3. They are real future matches and are not
    treated specially (bit 0x40 clear = unplayed).
    """
    for d in club_details(block, club):
        if not d.played:
            return d
    return None


def league_of(block: bytes, club: int) -> int | None:
    """Competition where `club` has at least LEAGUE_MIN_RECORDS matchday records.

    None when no competition reaches it. Two or more competitions reaching it raise
    SyncError: the league of the club is not one (sec 5 "League of a club").
    """
    counts: dict[int, int] = {}
    for m in matchdays(block):
        for f in m.fixtures:
            if club in (f.home, f.away):
                counts[m.comp] = counts.get(m.comp, 0) + 1
    best = sorted(c for c, n in counts.items() if n >= L.LEAGUE_MIN_RECORDS)
    if len(best) > 1:
        raise SyncError("club 0x%X has %d records or more in %s: its league is not one"
                        % (club, L.LEAGUE_MIN_RECORDS, ", ".join("0x%X" % c for c in best)))
    return best[0] if best else None
