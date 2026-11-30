"""Club B's matches across the two worlds: steps shared by the loop transplant
(`transplant.loop_slave`, sec 4.d / 4.e) and the return (`returnb.return_b`, sec 4.f).

Sec 4.d step 6 and sec 4.f step 2 are the same copy of B's result parts; both
recipes first decide the league case of the pair and compare league pairings.
"""
from dualml.sync import SyncError, layout as L, matches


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


def keep_b_results(out: bytearray, slave: bytes, b: int) -> tuple[list[int], set[int], list[int]]:
    """Sec 4.d step 6 = sec 4.f step 2 (`lpsync.py:b_match_copy`): B's played results from the slave.

    For each match of B played in the slave, in (date, number) order: the record of
    the same number in `out` must hold the same clubs, else it is left alone (the
    tool's rule) and its number is reported as skipped (number missing in `out`, or
    other clubs there; same league: no record with the same (matchday, home, away)
    after the reorder). When `out` has it unplayed, or played with another result
    part, the flags become `out`'s with the slave's played bit and the result bytes
    come from the slave. Returns (numbers copied, their competitions, numbers skipped).
    """
    lo, hi = L.DETAIL_RESULT_REL
    kept, comps, skipped = [], set(), []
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
        flags = off + L.DETAIL_FLAGS
        out[flags] = (out[flags] & ~L.FLAG_PLAYED) | (slave[flags] & L.FLAG_PLAYED)
        out[off + lo:off + hi] = slave[off + lo:off + hi]
        kept.append(x.number)
        comps.add(x.comp)
    return kept, comps, skipped
