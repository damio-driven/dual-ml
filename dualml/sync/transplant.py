"""Transplant recipes: whole blocks in, the block to write out (reference sec 4).

Inputs are never mutated. A recipe that cannot run safely raises SyncError and
returns nothing. The live pointer of the receiving block is never changed.
"""
from dataclasses import dataclass

from dualml import blockmap
from dualml.sync import SyncError, clubs, layout as L, matches, order, overlay


@dataclass(frozen=True)
class LoopResult:
    """Output of `loop_slave`: the block to write and what the loop did."""
    block: bytearray
    days_jumped: int                  # master date - slave date, in days (0 = same date)
    # B's matches whose result part came from the slave: the master had them
    # unplayed, or played with another result part
    kept_b_matches: tuple[int, ...]
    daycal_changed: int               # per-day calendar entries changed by the rebuild
    agenda_changed: int               # agenda entries changed by the fix (same league only)
    recomputed: tuple[int, ...]       # competitions whose stat slots were recomputed
    skipped_b_matches: tuple[int, ...]  # B's matches played in the slave with no usable master record
    # B's matches the master's AI played (opponent not A) that the slave has not
    # played: a non-empty tuple means the master went past a match of club B
    ai_played_b_matches: tuple[int, ...]


def _check_dates(master: bytes, slave: bytes) -> None:
    dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
    if dm is None or dm != ds:
        raise SyncError("the blocks are at different dates (master %s, slave %s)" % (dm, ds))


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


def _list_range(master: bytes, slave: bytes, comp: int) -> tuple[int, int]:
    """`comp`'s membership list in the slave; it must lie at the same offset in the master."""
    off = order.list_off(slave, comp)
    if order.list_off(master, comp) != off:
        raise SyncError("order list of competition 0x%X lies at other offsets in the two blocks" % comp)
    return off, off + len(order.members(slave, comp)) * L.ORDER_TOKEN


def _league_copy(master: bytes, slave: bytes, comp: int) -> list[tuple[int, int]]:
    """Ranges of `comp` to take from the slave: array, details and membership list.

    Each must lie at the same offset in both blocks, so the copy replaces the
    league's own bytes and nothing else.
    """
    ranges = order.league_ranges(slave, comp)
    if order.league_ranges(master, comp) != ranges:
        raise SyncError("competition 0x%X lies at other offsets in the two blocks" % comp)
    return [*ranges, _list_range(master, slave, comp)]


def _league_case(master: bytes, slave: bytes, a: int, b: int) -> tuple[int, bool]:
    """(B's league `L`, True when A plays `L` too); the pair is already checked."""
    la, lb = _leagues(master, slave, a, b)
    if la == lb:
        _check_same_league(master, slave, a, b, lb)
    return lb, la == lb


def _prepare(master: bytes, slave: bytes, a: int, b: int) -> tuple[int, bool]:
    """(B's league `L`, True when A plays `L` too) after the pair and date checks."""
    overlay.check_pair(master, slave, a, b)
    _check_dates(master, slave)
    return _league_case(master, slave, a, b)


def birth_slave(master: bytes, slave: bytes, a: int, b: int) -> bytearray:
    """Sec 4.a / 4.c: the slave's block at birth.

    Different leagues (sec 4.a):
    1-3. The master's block with the slave's user overlay (tail, formation,
         pointer, user markers of A and B).
    4-5. B's league `L` from the slave: matchday array, detail records and the
         membership list.
    6.   B's player records and squad parts from the slave.
    7.   B's per-day calendar rebuilt.

    Same league (sec 4.c, slave steps):
    1. The master's block with `L` reordered B-first (`order.reorder`).
    2. The slave's user overlay (as 4.a).
    3. `L`'s membership list from the slave (B first; same offset in both blocks).
    4. B's player records and squad parts from the slave.
    5. B's per-day calendar rebuilt.
    6. The agenda fix for B.
    """
    league, same = _prepare(master, slave, a, b)
    if same:
        lo, hi = _list_range(master, slave, league)
        out = overlay.start_from_master(order.reorder(master, league, b), slave, a, b)
        out[lo:hi] = slave[lo:hi]
        overlay.keep_club_players(out, slave, master, b)
        overlay.rebuild_daycal(out, b)
        overlay.fix_agenda(out, b)
        return out
    copy = _league_copy(master, slave, league)
    out = overlay.start_from_master(master, slave, a, b)
    for lo, hi in copy:
        out[lo:hi] = slave[lo:hi]
    overlay.keep_club_players(out, slave, master, b)
    overlay.rebuild_daycal(out, b)
    return out


def birth_master(master: bytes, slave: bytes, a: int, b: int) -> bytearray:
    """Sec 4.b / 4.c: the master's block at birth.

    Different leagues (sec 4.b): the master's block with, from the slave: `L`'s
    matchday array and detail records, `L`'s membership list (each at the same
    offsets in both blocks), B's player records and squad parts.
    Same league (sec 4.c): B's player records and squad parts only (`L` is the
    master's own). The pointer stays the master's.
    """
    league, same = _prepare(master, slave, a, b)
    copy = [] if same else _league_copy(master, slave, league)
    out = bytearray(master)
    for lo, hi in copy:
        out[lo:hi] = slave[lo:hi]
    overlay.keep_club_players(out, slave, master, b)
    return out


def _days_jumped(master: bytes, slave: bytes) -> int:
    """Days from the slave's date forward to the master's; a backward jump raises.

    Both dates are valid: `overlay.check_pair` refuses a block without one.
    """
    dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
    if dm < ds:
        raise SyncError("the master's date %s is earlier than the slave's %s: backward jump refused"
                        % (dm, ds))
    return (dm - ds).days


def _pairings(block: bytes, comp: int) -> list[tuple]:
    """Every (matchday offset, position, number, home, away) of `comp`."""
    return [(md.off, f.position, f.number, f.home, f.away)
            for md in matches.league_matchdays(block, comp) for f in md.fixtures]


def _ai_played_b_matches(out: bytes, slave: bytes, a: int, b: int) -> list[int]:
    """Sec 4.e "a B match inside the jump (M's AI already played it)": reported only.

    Matches of B played in `out` (the master's world; same league: already in the
    B-first order, so numbers match the slave's as in step 6) against an opponent
    other than A, whose record of the same number in the slave is not played with
    the same clubs (unplayed, absent or other clubs). The clash with A, played by
    the master's user, is the legitimate case and is not listed. In (date, number)
    order.
    """
    found = []
    for d in matches.club_details(out, b):
        if not d.played or a in (d.home, d.away):
            continue
        s = matches.detail(slave, d.number)
        if s is not None and s.played and (s.home, s.away) == (d.home, d.away):
            continue
        found.append(d.number)
    return found


def _keep_b_results(out: bytearray, slave: bytes, b: int) -> tuple[list[int], set[int], list[int]]:
    """Sec 4.d step 6 (`lpsync.py:b_match_copy`): B's played results from the slave.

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


def loop_slave(master: bytes, slave: bytes, a: int, b: int, keep_b_players: bool = False) -> LoopResult:
    """Sec 4.d / 4.e: the slave's block after a loop transplant from the master.

    The master's date must be the slave's (sec 4.d) or later (sec 4.e date jump);
    an earlier master date raises SyncError (backward jump refused).
    1. The master's block; same league: `L` reordered B-first (`order.reorder`),
       whose pairings must then equal the slave's (`slsync.py:cmd_loop_slave`).
    2. The slave's user overlay: tail, formation, pointer, user markers of A and B.
    3. Same league only: `L`'s membership list from the slave.
    4. The date unit from the master.
    6. B's matches played in the slave that `out` lacks (unplayed or another
       result part) keep the slave's result part (`_keep_b_results`). Those with
       no usable record in the master (number missing, or other clubs there) are
       left out of the block and listed in `skipped_b_matches` (e.g. B's
       friendlies that only the slave holds). Before step 6, B's matches that
       the master's AI played and the slave did not are listed in
       `ai_played_b_matches` (sec 4.e "avoid" case; the clash with A is not
       listed); the caller must treat a non-empty tuple as "the master went past
       a match of club B". Bytes are not changed for them.
    7. When step 6 touched B's league `L`: every club's stat slot of `L`
       recomputed from the detail records. No other competition is recomputed.
    `keep_b_players` (sec 4.e `--keep-b`): then B's player records and squad
       parts from the slave.
    8. B's per-day calendar rebuilt; same league: the agenda fix for B.
    Step 5 (`TIMESTATE`) and step 9 (outside region) are not done here.
    """
    overlay.check_pair(master, slave, a, b)
    days = _days_jumped(master, slave)
    league, same = _league_case(master, slave, a, b)
    if same:
        lo, hi = _list_range(master, slave, league)
        world = order.reorder(master, league, b)
        if _pairings(bytes(world), league) != _pairings(slave, league):
            raise SyncError("calendar of competition 0x%X: the master's in B-first order differs "
                            "from the slave's" % league)
        out = overlay.start_from_master(world, slave, a, b)
        out[lo:hi] = slave[lo:hi]
    else:
        out = overlay.start_from_master(master, slave, a, b)
    overlay.copy_date(out, master)
    ai_played = _ai_played_b_matches(bytes(out), slave, a, b)
    kept, comps, skipped = _keep_b_results(out, slave, b)
    recomputed: tuple[int, ...] = ()
    if league in comps:
        clubs.apply_table(out, league)
        recomputed = (league,)
    if keep_b_players:
        overlay.keep_club_players(out, slave, master, b)
    daycal = overlay.rebuild_daycal(out, b)
    agenda = overlay.fix_agenda(out, b) if same else 0
    return LoopResult(out, days, tuple(kept), daycal, agenda, recomputed, tuple(skipped),
                      tuple(ai_played))
