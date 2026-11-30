"""League members, membership / order lists and the ranges a league occupies.

Reference sec 1.4 (order lists), sec 1.5 (matchday array), sec 4.a step 4.
"""
import struct

from dualml import blockmap
from dualml.sync import SyncError, layout as L, matches


def _check_size(block: bytes) -> None:
    if len(block) != blockmap.SIZE:
        raise SyncError("block has %d bytes, expected %d" % (len(block), blockmap.SIZE))


def members(block: bytes, comp: int) -> set[int]:
    """Clubs in the league's matchday records (sides not decided are left out)."""
    found = set()
    for md in matches.league_matchdays(block, comp):
        for f in md.fixtures:
            found.update((f.home, f.away))
    found.discard(L.NO_TOKEN)
    return found


def list_off(block: bytes, comp: int) -> int:
    """Offset of the league's membership list (sec 1.4 "how to locate").

    The list is the run of `len(members)` consecutive u32 tokens in ORDER_SCAN,
    at 4-byte steps, whose set equals the league's members. Exactly one hit is
    required.
    """
    _check_size(block)
    want = members(block, comp)
    n = len(want)
    if n == 0:
        raise SyncError("competition 0x%X has no members in the matchday array" % comp)
    lo, hi = L.ORDER_SCAN
    fmt = "<%dI" % n
    hits = []
    for off in range(lo, hi - n * L.ORDER_TOKEN + 1, L.ORDER_TOKEN):
        if struct.unpack_from("<I", block, off)[0] in want \
                and set(struct.unpack_from(fmt, block, off)) == want:
            hits.append(off)
    if len(hits) != 1:
        raise SyncError("order list of competition 0x%X: %d candidates, expected 1" % (comp, len(hits)))
    return hits[0]


def league_ranges(block: bytes, comp: int) -> tuple[tuple[int, int], tuple[int, int]]:
    """(matchday array range, detail record range) of a league, sec 4.a step 4.

    Array: from the first matchday to the end of the last; the league's matchdays
    must be consecutive (sec 1.5). Details: `[D(min n), D(max n + 1))` over the
    match numbers of its records; each must have a valid detail record.
    """
    mds = matches.league_matchdays(block, comp)
    if not mds:
        raise SyncError("competition 0x%X has no matchday in the array" % comp)
    for prev, cur in zip(mds, mds[1:]):
        if cur.off != prev.off + L.MATCHDAY_STRIDE:
            raise SyncError("matchdays of competition 0x%X are not consecutive (0x%X, 0x%X)"
                            % (comp, prev.off, cur.off))
    numbers = sorted(f.number for md in mds for f in md.fixtures)
    if not numbers:
        raise SyncError("competition 0x%X has no match record" % comp)
    for n in numbers:
        if matches.detail(block, n) is None:
            raise SyncError("match %d of competition 0x%X has no detail record" % (n, comp))
    array = (mds[0].off, mds[-1].off + L.MATCHDAY_STRIDE)
    details = (L.detail_off(numbers[0]), L.detail_off(numbers[-1] + 1))
    return array, details
