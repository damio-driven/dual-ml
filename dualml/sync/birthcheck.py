"""Refusals of a birth, and the check that a born pair differs only in the user part.

The birth (`transplant.birth_slave` / `transplant.birth_master`) makes two day-zero
careers one world. Everything here only reads: it names the reasons a birth cannot
be done safely, and checks the pair after it (design sec 5.2, reference sec 5 / 6).
"""
from dataclasses import dataclass

from dualml import blockmap
from dualml.sync import SyncError, bmatches, clubs, layout as L, matches, order, overlay, verify


@dataclass(frozen=True)
class Refusal:
    """A reason the birth must not run: a stable `code` and the facts that explain it."""
    code: str
    data: tuple = ()


def _not_day_zero(block: bytes) -> bool:
    """A played detail record, or a date that is not before the earliest dated record.

    Reference sec 5 has no rule for "day zero" (sec 7 item 17): this is the plan's
    decision, taken from what a fresh career looks like.
    """
    first = None
    for d in matches.details(block):
        if d.played:
            return True
        if d.date is not None and (first is None or d.date < first):
            first = d.date
    date = blockmap.current_date(block)
    return date is not None and first is not None and date >= first


def _different_setup(master: bytes, slave: bytes, a: int, b: int) -> bool:
    """Other clubs, another player id in any slot, or another squad for either user club
    (design sec 5.2 same settings). The user clubs' squads catch a career started with the
    Master League default squads (13/12 first run: same player ids, other players at the
    user's club). Not the AI clubs' squads: two real careers differ there by the game's own
    day-zero transfers (16 players in the golden pairs)."""
    if set(blockmap.clubs(master)) != set(blockmap.clubs(slave)):
        return True
    if any(clubs.player_id(master, slot) != clubs.player_id(slave, slot)
           for slot in range(L.PLAYER_COUNT)):
        return True
    return any(sorted(clubs.squad(master, t)) != sorted(clubs.squad(slave, t)) for t in (a, b))


def _league(block: bytes, club: int, out: list[Refusal]) -> int | None:
    """`club`'s league, or None after adding the refusal that explains it."""
    try:
        league = matches.league_of(block, club)
    except SyncError as e:
        out.append(Refusal("structure", (str(e),)))
        return None
    if league is None:
        out.append(Refusal("no_league", (club,)))
    return league


def refusals(master: bytes, slave: bytes, a: int, b: int) -> list[Refusal]:
    """Every reason found against a birth of `master` (user A) and `slave` (user B).

    Empty: the birth may run. A pair that is not a pair stops at `structure`.
    """
    try:
        overlay.check_pair(master, slave, a, b)
    except SyncError as e:
        return [Refusal("structure", (str(e),))]
    out: list[Refusal] = []
    dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
    if dm != ds:
        out.append(Refusal("dates_differ", (dm, ds)))
    for block, club in ((master, a), (slave, b)):
        if _not_day_zero(block):
            out.append(Refusal("not_day_zero", (club,)))
    if _different_setup(master, slave, a, b):
        out.append(Refusal("different_setup"))
    la = _league(master, a, out)
    lb = _league(slave, b, out)
    for club, league in ((a, la), (b, lb)):
        if league is not None and order.members(master, league) != order.members(slave, league):
            out.append(Refusal("members_differ", (club,)))
    if lb is not None:
        for block in (master, slave):
            try:
                order.list_off(block, lb)
                order.league_ranges(block, lb)
            except SyncError as e:
                out.append(Refusal("structure", (str(e),)))
    return out


def settled(before: bytes, after_reload: bytes) -> bool:
    """True when a reload changed only what reference sec 6 expects.

    The first load of a fresh career changes 165,107 bytes; later loads only the
    expected bytes, so a settled world is one that a reload leaves as it was.
    """
    return verify.unexpected_after_reload(before, after_reload) == []


def born_check(master_written: bytes, slave_reloaded: bytes, a: int, b: int) -> list[verify.Range]:
    """Ranges where the born pair differs beyond the user part (design sec 5.2 point 5).

    Empty: the two blocks differ only in the user part. Raises SyncError when the
    pair cannot be read (a club without a league, a league that is not one).
    """
    league, same = bmatches.league_case(master_written, slave_reloaded, a, b)
    found = verify.outside_overlay(master_written, slave_reloaded, a, b, league if same else None)
    return verify.drop_reload_noise(found, max_sheet_lists=1)
