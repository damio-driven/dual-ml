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


def _league_of_b(master: bytes, slave: bytes, a: int, b: int) -> int:
    """B's league `L` in the slave; SyncError when A plays the same league (Task 6)."""
    la, lb = matches.league_of(master, a), matches.league_of(slave, b)
    if lb is None:
        raise SyncError("club 0x%X has no league in the slave" % b)
    if la is None:
        raise SyncError("club 0x%X has no league in the master" % a)
    if la == lb:
        raise SyncError("same league")
    return lb


def _league_copy(master: bytes, slave: bytes, comp: int) -> list[tuple[int, int]]:
    """Ranges of `comp` to take from the slave: array, details and membership list.

    Each must lie at the same offset in both blocks, so the copy replaces the
    league's own bytes and nothing else.
    """
    ranges = order.league_ranges(slave, comp)
    if order.league_ranges(master, comp) != ranges:
        raise SyncError("competition 0x%X lies at other offsets in the two blocks" % comp)
    off = order.list_off(slave, comp)
    if order.list_off(master, comp) != off:
        raise SyncError("order list of competition 0x%X lies at other offsets in the two blocks" % comp)
    size = len(order.members(slave, comp)) * L.ORDER_TOKEN
    return [*ranges, (off, off + size)]


def _prepare(master: bytes, slave: bytes, a: int, b: int) -> list[tuple[int, int]]:
    overlay.check_pair(master, slave, a, b)
    _check_dates(master, slave)
    return _league_copy(master, slave, _league_of_b(master, slave, a, b))


def birth_slave(master: bytes, slave: bytes, a: int, b: int) -> bytearray:
    """Sec 4.a: the slave's block at birth, different leagues.

    1-3. The master's block with the slave's user overlay (tail, formation,
         pointer, user markers of A and B).
    4-5. B's league `L` from the slave: matchday array, detail records and the
         membership list.
    6.   B's player records and squad parts from the slave.
    7.   B's per-day calendar rebuilt.
    """
    league = _prepare(master, slave, a, b)
    out = overlay.start_from_master(master, slave, a, b)
    for lo, hi in league:
        out[lo:hi] = slave[lo:hi]
    overlay.keep_club_players(out, slave, master, b)
    overlay.rebuild_daycal(out, b)
    return out


def birth_master(master: bytes, slave: bytes, a: int, b: int) -> bytearray:
    """Sec 4.b: the master's block at birth, different leagues.

    The master's block with, from the slave: `L`'s matchday array and detail
    records, `L`'s membership list (each at the same offsets in both blocks), B's
    player records and squad parts. The pointer stays the master's.
    """
    league = _prepare(master, slave, a, b)
    out = bytearray(master)
    for lo, hi in league:
        out[lo:hi] = slave[lo:hi]
    overlay.keep_club_players(out, slave, master, b)
    return out
