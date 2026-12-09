"""Club B's matches across the two worlds: steps shared by the loop transplant
(`transplant.loop_slave`, sec 4.d / 4.e) and the return (`returnb.return_b`, sec 4.f).

Sec 4.d step 6 and sec 4.f step 2 are the same copy of B's result parts; both
recipes first decide the league case of the pair and compare league pairings.
"""
import datetime
import struct
from dataclasses import dataclass

from dualml.sync import SyncError, layout as L, matches, order


def _leagues(master: bytes, slave: bytes, a: int, b: int) -> tuple[int, int]:
    """(A's league in the master, B's league `L` in the slave)."""
    la, lb = matches.league_of(master, a), matches.league_of(slave, b)
    if lb is None:
        raise SyncError("club 0x%X has no league in the slave" % b)
    if la is None:
        raise SyncError("club 0x%X has no league in the master" % a)
    return la, lb


def _check_same_league(master: bytes, slave: bytes, a: int, b: int, comp: int) -> None:
    """A and B must both play `comp` in both blocks (one common calendar)."""
    for what, block in (("master", master), ("slave", slave)):
        for club in (a, b):
            if matches.league_of(block, club) != comp:
                raise SyncError("club 0x%X does not play competition 0x%X in the %s" % (club, comp, what))


def league_case(master: bytes, slave: bytes, a: int, b: int) -> tuple[int, bool]:
    """(B's league `L`, True when A plays `L` too); the pair is already checked."""
    la, lb = _leagues(master, slave, a, b)
    if la == lb:
        _check_same_league(master, slave, a, b, lb)
    return lb, la == lb


def league_pairings(block: bytes, comp: int) -> list[tuple]:
    """Every (matchday offset, position, number, home, away) of `comp`."""
    return [(md.off, f.position, f.number, f.home, f.away)
            for md in matches.league_matchdays(block, comp) for f in md.fixtures]


@dataclass(frozen=True)
class Overwritten:
    """A B match the receiving block held played with another result part."""
    number: int
    master_score: tuple[int, int]     # (home, away) goals the receiving block had
    slave_score: tuple[int, int]      # (home, away) goals written from the slave


@dataclass(frozen=True)
class BResults:
    """What `keep_b_results` did."""
    kept: tuple[int, ...]             # numbers whose result part came from the slave
    comps: frozenset[int]             # their competitions
    skipped: tuple[int, ...]          # played in the slave, no usable record in `out`
    overwritten: tuple[Overwritten, ...]   # those of `kept` that `out` held played


def _score(d: matches.Detail) -> tuple[int, int]:
    return d.home_goals, d.away_goals


def result_part(block: bytes, d: matches.Detail) -> bytes:
    """The result bytes of detail record `d` (sec 2.3 copy unit, without the flags)."""
    lo, hi = L.DETAIL_RESULT_REL
    return bytes(block[d.off + lo:d.off + hi])


def master_world(master: bytes, slave: bytes, a: int, b: int) -> tuple[bytes, int, bool]:
    """(the master's world with numbers as in the slave, B's league `L`, same league).

    Different leagues: the master's block. Same league: `L` reordered B-first
    (`order.reorder`), whose pairings must then equal the slave's
    (`slsync.py:cmd_loop_slave`), else SyncError. The pair is already checked.
    """
    league, same = league_case(master, slave, a, b)
    if not same:
        return master, league, same
    world = bytes(order.reorder(master, league, b))
    if league_pairings(world, league) != league_pairings(slave, league):
        raise SyncError("calendar of competition 0x%X: the master's in B-first order differs "
                        "from the slave's" % league)
    return world, league, same


def slave_world(master: bytes, slave: bytes, a: int, b: int) -> tuple[bytes, int, bool]:
    """(the slave's world with numbers as in the master, B's league `L`, same league).

    Different leagues: the slave's block. Same league (sec 4.f step 1): the
    slave's `L` put back in the master's order (`order.reorder(slave, L, A)`),
    whose (matchday, position) pairings must then equal the master's, else
    SyncError. The pair is already checked.
    """
    league, same = league_case(master, slave, a, b)
    if not same:
        return slave, league, same
    world = bytes(order.reorder(slave, league, a))
    if league_pairings(world, league) != league_pairings(master, league):
        raise SyncError("calendar of competition 0x%X: the slave's in A-first order differs "
                        "from the master's" % league)
    return world, league, same


def keep_b_results(out: bytearray, slave: bytes, b: int) -> BResults:
    """Sec 4.d step 6 = sec 4.f step 2 (`lpsync.py:b_match_copy`): B's played results from the slave.

    For each match of B played in the slave, in (date, number) order: the record of
    the same number in `out` must hold the same clubs, else it is left alone (the
    tool's rule) and its number is reported as skipped (number missing in `out`, or
    other clubs there; same league: no record with the same (matchday, home, away)
    after the reorder). When `out` has it unplayed, or played with another result
    part, the flags become `out`'s with the slave's played bit and the result bytes
    come from the slave; when `out` held it played, it is also listed in
    `overwritten` with both scores.
    """
    lo, hi = L.DETAIL_RESULT_REL
    kept, comps, skipped, overwritten = [], set(), [], []
    for x in matches.club_details(slave, b):
        if not x.played:
            continue
        y = matches.detail(out, x.number)
        if y is None or (y.home, y.away) != (x.home, x.away):
            skipped.append(x.number)
            continue
        off = y.off
        if y.played and out[off + lo:off + hi] == slave[off + lo:off + hi]:
            continue
        if y.played:
            overwritten.append(Overwritten(x.number, _score(y), _score(x)))
        flags = off + L.DETAIL_FLAGS
        out[flags] = (out[flags] & ~L.FLAG_PLAYED) | (slave[flags] & L.FLAG_PLAYED)
        out[off + lo:off + hi] = slave[off + lo:off + hi]
        kept.append(x.number)
        comps.add(x.comp)
    return BResults(tuple(kept), frozenset(comps), tuple(skipped), tuple(overwritten))


def clash_in_master(world: bytes, slave: bytes, a: int, b: int) -> matches.Detail | None:
    """R90 (1), stage 21 D11; F-3's U: club B's first match against club A (the slave's order)
    that the slave holds unplayed while the master's world (`world`, numbered as the slave)
    holds the record of the same number and clubs played: the clash played in the master and
    not looped yet, the match `giro._effective_b_match` leaves out. None when there is none.
    Shared by `giro` and `steps`."""
    for d in matches.club_details(slave, b):
        if d.played or a not in (d.home, d.away):
            continue
        w = matches.detail(world, d.number)
        if w is not None and w.played and (w.home, w.away) == (d.home, d.away):
            return d
    return None


def ai_played_b_matches(world: bytes, slave: bytes, a: int, b: int) -> tuple[int, ...]:
    """Sec 4.e "a B match inside the jump (M's AI already played it)".

    Matches of B played in `world` (the master's world; same league: already in the
    B-first order, so numbers match the slave's) against an opponent other than A,
    whose record of the same number in the slave is not played with the same clubs
    (unplayed, absent or other clubs). The clash with A, played by the master's
    user, is the legitimate case and is not listed. In (date, number) order.
    """
    found = []
    for d in matches.club_details(world, b):
        if not d.played or a in (d.home, d.away):
            continue
        s = matches.detail(slave, d.number)
        if s is not None and s.played and (s.home, s.away) == (d.home, d.away):
            continue
        found.append(d.number)
    return tuple(found)


@dataclass(frozen=True)
class CupSide:
    """A record side of the round B's cup tie feeds that holds one of the clubs of B's
    cup match `match`."""
    match: int            # B's cup match, played in the slave
    # round gate: the latest date among the slave's records of that competition between
    # the same two clubs (a two-legged tie: the second leg); None when none is dated
    date: datetime.date | None
    comp: int             # its competition
    matchday_off: int     # matchday of the feeding round
    record: int           # offset of the feeding-round record in the matchday array
    number: int           # its match number
    array_side: int       # offset of the side in the matchday array (home or away token)
    detail_side: int      # offset of the side in the detail record of `number`
    club: int             # the club the slave holds there


def cup_sides(slave: bytes, b: int, league: int) -> list[CupSide]:
    """Sec 4.f step 6 scan (`slsync.py:cmd_cupfix`), read in the slave only.

    For each match of B played in the slave outside B's league `league`, in (date,
    number) order: in every matchday of that competition in the round the tie feeds,
    each record side holding one of the match's two clubs. The tie's legs are the
    slave's records of that competition between the same two clubs; the feeding
    round is the smallest `Matchday.round` greater than the largest round among the
    matchdays holding a leg (no matchday holding a leg, or no greater round: no
    side). Deeper rounds are never taken: the slave filled them from its own
    simulation of AI ties, which the master decides itself. The slave is the world
    that played the match, so its game placed the winner (sec 1.6) once it went past
    the round day. Each side carries the round gate of its match (`CupSide.date`): a
    tie is decided only after its last leg.
    """
    own = matches.club_details(slave, b)
    found = []
    for x in own:
        if not x.played or x.comp == league:
            continue
        pair = {x.home, x.away}
        legs = [d for d in own if d.comp == x.comp and {d.home, d.away} == pair]
        gate = max((d.date for d in legs if d.date is not None), default=None)
        numbers = {d.number for d in legs}
        mds = matches.league_matchdays(slave, x.comp)
        leg_rounds = [md.round for md in mds if any(f.number in numbers for f in md.fixtures)]
        if not leg_rounds:
            continue
        later = [md.round for md in mds if md.round > max(leg_rounds)]
        if not later:
            continue
        feeding = min(later)
        for md in mds:
            if md.round != feeding:
                continue
            for f in md.fixtures:
                rec = L.record_off(md.off, f.position)
                for rec_side, det_side, club in ((L.RECORD_HOME, L.DETAIL_HOME, f.home),
                                                 (L.RECORD_AWAY, L.DETAIL_AWAY, f.away)):
                    if club in pair:
                        found.append(CupSide(x.number, gate, x.comp, md.off, rec, f.number,
                                             rec + rec_side, L.detail_off(f.number) + det_side, club))
    return found


def side_in(block: bytes, side: CupSide) -> tuple[int, int] | None:
    """(array token, detail token) of `side` in `block`, or None when `block` has no
    record of the same competition and number at that array place, or no detail
    record of that number."""
    if struct.unpack_from("<I", block, side.matchday_off + L.MATCHDAY_COMP)[0] != side.comp:
        return None
    if struct.unpack_from("<H", block, side.record + L.RECORD_NUMBER)[0] != side.number:
        return None
    if matches.detail(block, side.number) is None:
        return None
    return (struct.unpack_from("<I", block, side.array_side)[0],
            struct.unpack_from("<I", block, side.detail_side)[0])


def lost_placements(slave: bytes, out: bytes, b: int, league: int) -> tuple[int, ...]:
    """B's cup matches whose next-round side the slave holds and `out` does not.

    A side counts as lost when `out` holds another value there (empty, another
    club, or no record of that number at that place) in the array or the detail
    record. Distinct match numbers, in scan order.
    """
    lost: list[int] = []
    for s in cup_sides(slave, b, league):
        if side_in(out, s) != (s.club, s.club) and s.match not in lost:
            lost.append(s.match)
    return tuple(lost)
