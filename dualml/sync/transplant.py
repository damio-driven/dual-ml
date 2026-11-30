"""Transplant recipes: whole blocks in, the block to write out (reference sec 4).

Inputs are never mutated. A recipe that cannot run safely raises SyncError and
returns nothing. The live pointer of the receiving block is never changed.
"""
from dualml import blockmap
from dualml.sync import SyncError, layout as L, matches, order, overlay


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


def _prepare(master: bytes, slave: bytes, a: int, b: int) -> tuple[int, bool]:
    """(B's league `L`, True when A plays `L` too) after the pair and date checks."""
    overlay.check_pair(master, slave, a, b)
    _check_dates(master, slave)
    la, lb = _leagues(master, slave, a, b)
    if la == lb:
        _check_same_league(master, slave, a, b, lb)
    return lb, la == lb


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
