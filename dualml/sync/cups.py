"""Cup records with one empty side ("holes") that the game would process.

Stage 12 sec 3.1: a knock-out record whose winner was never placed (one side
0xFFFFFFFF in the array and the detail record) made the game close on the day of
that match, 4 times out of 4. A world holding such a record on a day it will
process must not advance, and no such block is written. Whole blocks in, nothing
mutated.
"""
import datetime
from dataclasses import dataclass

from dualml import blockmap
from dualml.sync import SyncError, check_size, layout as L, matches

Place = tuple[matches.Matchday, matches.Fixture]


@dataclass(frozen=True)
class Hole:
    """An unplayed record with one empty side the game would have filled."""
    number: int
    comp: int
    date: datetime.date
    side: str             # the empty side: "home" or "away"


def _empty_side(home: int, away: int) -> str | None:
    """"home" / "away" when exactly that side is NO_TOKEN, else None."""
    if (home == L.NO_TOKEN) == (away == L.NO_TOKEN):
        return None
    return "home" if home == L.NO_TOKEN else "away"


def _feeders(mds: list[matches.Matchday], place: Place) -> list[matches.Fixture] | None:
    """The fixtures that exist at slot positions BRACKET_FEED*k and BRACKET_FEED*k + 1
    (k = the record's `slot_position`) of the largest round below the record's round,
    in its competition (`mds`). One is enough (a seeded round: the seed is placed at the
    draw). None when there is no round below, neither position exists, or a position is
    held by more than one fixture (fail closed)."""
    md, f = place
    below = [m.round for m in mds if m.round < md.round]
    if not below:
        return None
    prev = max(below)
    first = L.BRACKET_FEED * f.slot_position
    found = []
    for position in (first, first + 1):
        held = [g for m in mds if m.round == prev for g in m.fixtures if g.slot_position == position]
        if len(held) > 1:
            return None
        found += held
    return found or None


def _decided(block: bytes, feeders: list[matches.Fixture] | None, today: datetime.date,
             outside_club: int | None) -> bool:
    """True when the record's sides should already be filled: every feeder is decided.
    A feeder is decided when it is played and dated strictly before `today` (the game
    placed its winner), or when it is played with `outside_club` on a side, whatever
    its date: written from outside, the game never places its winner (sec 1.6). No
    feeders, a feeder with no detail record or played with no date count as decided
    (fail closed)."""
    if feeders is None:
        return True
    details = [matches.detail(block, g.number) for g in feeders]
    if any(d is None or (d.played and d.date is None) for d in details):
        return True
    return all(d.played and (d.date < today or outside_club in (d.home, d.away)) for d in details)


def _first_leg(d: matches.Detail, side: str, at: dict[int, list[Place]]) -> Place | None:
    """The first leg of second leg `d` (a detail record with no array record): the one
    array record of the same competition (`Matchday.comp`) in the matchday round equal
    to `d`'s detail round (+0x06; seen in stage 12: #10385 / #10386 round 52, #6068 /
    #6069 round 47, the second leg with flags 0x10) whose array side opposite to `d`'s
    filled side holds that same club. None when there is not exactly one."""
    club = d.away if side == "home" else d.home
    found = [(md, f) for places in at.values() for md, f in places
             if md.comp == d.comp and md.round == d.round
             and (f.home if side == "home" else f.away) == club]
    return found[0] if len(found) == 1 else None


def holes(block: bytes, until: datetime.date, outside_club: int | None = None) -> list[Hole]:
    """Unplayed records with exactly one side NO_TOKEN, in the array record or in the
    detail record, dated on or before `until`, whose sides should already be filled
    (`_decided`): every feeder that exists is played and dated strictly before the
    block's date, or played with `outside_club` on a side (any date: a match of that
    club written into this block from the other world, whose winner the game never
    places, sec 1.6). The master's block passes club B; the slave's passes nothing.
    A league draw is complete, so only knock-out records qualify.

    The detail records are scanned; the array record of the same number gives the
    round and the slot position, hence the feeders (`_feeders`: the fixtures at
    positions 2k and 2k+1 of the round below, one is enough; neither = a hole). A
    record with no array record is a second leg: it takes the feeders of its first
    leg (`_first_leg`); none found, or more than one array record of its number = a
    hole (fail closed). An undated record is never one (no day the game processes).
    An array record with one empty side and no detail record raises SyncError. In
    (date, number) order.
    """
    check_size(block)
    today = blockmap.current_date(block)
    if today is None:
        raise SyncError("block has no valid current date")
    by_comp: dict[int, list[matches.Matchday]] = {}
    at: dict[int, list[Place]] = {}
    for md in matches.matchdays(block):
        by_comp.setdefault(md.comp, []).append(md)
        for f in md.fixtures:
            at.setdefault(f.number, []).append((md, f))
    found = []
    for number, places in at.items():
        if matches.detail(block, number) is None and any(_empty_side(f.home, f.away) for _, f in places):
            raise SyncError("match %d: a record with one empty side and no detail record" % number)
    for d in matches.details(block):
        if d.played or d.date is None or d.date > until:
            continue
        places = at.get(d.number, [])
        side = next((s for s in (_empty_side(f.home, f.away) for _, f in places) if s), None) \
            or _empty_side(d.home, d.away)
        if side is None:
            continue
        if len(places) > 1:
            place = None
        elif places:
            place = places[0]
        else:
            place = _first_leg(d, side, at)
        feeders = _feeders(by_comp[place[0].comp], place) if place is not None else None
        if _decided(block, feeders, today, outside_club):
            found.append(Hole(d.number, d.comp, d.date, side))
    return sorted(found, key=lambda h: (h.date, h.number))


def hole_data(found: list[Hole], world: str) -> tuple:
    """The data of a `cup_hole` stop: (the numbers, the earliest date, `world`)."""
    return tuple(h.number for h in found), min(h.date for h in found), world
