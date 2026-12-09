"""Next stop of "Avanti" and the whose-turn rule (reference sec 5; design sec 5.3, 5.4)."""
import datetime
import struct
from dataclasses import dataclass

from dualml import blockmap
from dualml.sync import SyncError, bmatches, check_size, layout as L, matches, overlay


@dataclass(frozen=True)
class Turn:
    world: str                      # "master" or "slave"
    reason: str                     # "b_match_first", "master_catches_up" or "clash"
    b_match: datetime.date | None   # date of B's next unplayed match (read in the slave)
    master_stop: datetime.date      # next_stop of the master


def _state(block: bytes) -> tuple[datetime.date, int]:
    """(current date, user club token) of a loaded block; SyncError otherwise."""
    check_size(block)
    today = blockmap.current_date(block)
    if today is None:
        raise SyncError("block has no valid current date")
    user = blockmap.user_club_token(block)
    if user == L.NO_TOKEN:
        raise SyncError("block is the main-menu template (no user club)")
    return today, user


def _agenda_stops(block: bytes) -> list[datetime.date]:
    """Dates of the agenda entries of kind 0x0E with a year (sec 1.9.4)."""
    found = []
    for i in range(L.AGENDA_COUNT):
        off = L.AGENDA_OFF + i * L.AGENDA_ENTRY
        if struct.unpack_from("<I", block, off + L.AGENDA_KIND)[0] != L.AGENDA_KIND_STOP:
            continue
        if struct.unpack_from("<H", block, off + L.AGENDA_DATE)[0] == L.AGENDA_EMPTY_YEAR:
            continue
        date = blockmap.date_at(block, off + L.AGENDA_DATE)
        if date is not None:
            found.append(date)
    return found


def agenda_stops(block: bytes) -> list[datetime.date]:
    """The public twin of `_agenda_stops` (F-3, `giro.ahead`: is the agenda informed?)."""
    return _agenda_stops(block)


def _fixed_stops(today: datetime.date) -> list[datetime.date]:
    year = today.year
    return ([datetime.date(year, m, d) for m, d in L.STOP_DAYS_THIS_YEAR]
            + [datetime.date(year + 1, m, d) for m, d in L.STOP_DAYS_NEXT_YEAR])


def next_stop(block: bytes) -> datetime.date:
    """Predicted next stop of "Avanti" from this block (reference sec 5, measured).

    The earliest date after today among (m) the user club's unplayed matches in every
    detail record, (a) agenda entries of kind 0x0E with a year, (f) the fixed dates
    30/06, 01/07, 27/08, 31/08, 31/12 of the current calendar year and 01/01 of the
    next. The per-day calendar is never a source: its cup placeholders give stops
    the game does not make. The real stop is never later than the prediction in the
    measured runs (it can be earlier: summer and January transfer stops).
    """
    today, user = _state(block)
    found = [d.date for d in matches.details(block)
             if user in (d.home, d.away) and not d.played and d.date is not None]
    found += _agenda_stops(block)
    found += _fixed_stops(today)
    return min(d for d in found if d > today)


def first_stop_after(block: bytes, day: datetime.date) -> datetime.date:
    """F-3 (design sec 2.1, S1): the master's first stop after `day`, predicted from this
    block. The earliest date after `day` among the user club's dated matches (played or
    not: the leg after a clash is read once it is played), the agenda's 0x0E entries with
    a year, and the fixed days of `day`'s year and of the next (`STOP_DAYS_THIS_YEAR`,
    `STOP_DAYS_NEXT_YEAR`). With `day` the block's date and no match of that day played it
    equals `next_stop`. A prediction: the real first stop is never later. Pure."""
    _, user = _state(block)
    found = [d.date for d in matches.details(block)
             if user in (d.home, d.away) and d.date is not None]
    found += _agenda_stops(block)
    found += _fixed_stops(day)
    return min(d for d in found if d > day)


def _check_pair(master: bytes, slave: bytes, a: int, b: int) -> None:
    if a == b:
        raise SyncError("club A and club B are the same club")
    if _state(master)[1] != a:
        raise SyncError("the master block's user club is not club A")
    if _state(slave)[1] != b:
        raise SyncError("the slave block's user club is not club B")


def whose_turn(master: bytes, slave: bytes, a: int, b: int) -> Turn:
    """World to play next (design sec 5.3).

    B's next unplayed match is read in the slave. Against A: the master plays it
    ("clash"). On or before the master's next stop: the slave. Otherwise, or when B
    has no unplayed match left: the master.
    """
    _check_pair(master, slave, a, b)
    stop = next_stop(master)
    match = matches.next_unplayed(slave, b)
    b_match = match.date if match is not None else None
    if match is not None and a in (match.home, match.away):
        return Turn("master", "clash", b_match, stop)
    if b_match is not None and b_match <= stop:
        return Turn("slave", "b_match_first", b_match, stop)
    return Turn("master", "master_catches_up", b_match, stop)


def master_may_advance(master: bytes, slave: bytes, a: int, b: int) -> bool:
    """False when the master's next stop is later than B's next match still unplayed
    in the master's block (design sec 5.4, first bullet): one the slave played but
    did not return yet, or one neither world played. The predictor errs only toward
    a later date than the real stop, so a True is safe. The slave block is read only
    to check that the pair is A/B.

    B's match on the master's stop day itself gives True (the design's "supera":
    the stop does not pass it). That is safe only because `whose_turn` gives that
    day to the slave first (`b_match <= stop`): the orchestrator must always ask
    `whose_turn` before this function, and never let A play while B's match of
    that day is unreturned. Whether reaching the stop, or A's match of that day,
    makes the master's AI play B's match is not known yet (real-game probe).
    """
    _check_pair(master, slave, a, b)
    match = matches.next_unplayed(master, b)
    if match is None or match.date is None:
        return True
    return next_stop(master) <= match.date


def master_passed_b_match(master: bytes, slave: bytes, a: int, b: int) -> tuple[int, ...]:
    """B's matches the master's AI played that the slave did not (design sec 5.4).

    The detection `transplant.loop_slave` refuses by default
    (`bmatches.ai_played_b_matches` on the master's world in the slave's numbering):
    B's matches played in the master against an opponent other than A, whose record
    in the slave is not played with the same clubs. A non-empty tuple means the
    master went past a match of club B: warn before any transplant and propose the
    restore of the last pair copy. Raises SyncError for a pair that is not A/B or,
    same league, for calendars that differ.
    """
    overlay.check_pair(master, slave, a, b)
    world, _, _ = bmatches.master_world(master, slave, a, b)
    return bmatches.ai_played_b_matches(world, slave, a, b)
