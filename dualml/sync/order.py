"""League members, membership / order lists, the ranges a league occupies and the
same-league reorder.

Reference sec 1.4 (order lists), sec 1.5 (matchday array), sec 4.a step 4, sec 4.c.
"""
import struct

from dualml.sync import SyncError, check_size, layout as L, matches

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
    check_size(block)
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
    match numbers of its records; each must have a valid detail record, and the
    numbers must be one run without gaps or repeats (max - min + 1 = records), so
    the range holds the league's records and nothing else.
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
    if len(set(numbers)) != len(numbers):
        raise SyncError("match numbers of competition 0x%X repeat (%d records, %d distinct)"
                        % (comp, len(numbers), len(set(numbers))))
    if numbers[-1] - numbers[0] + 1 != len(numbers):
        raise SyncError("match numbers of competition 0x%X are not one run (%d records, %d to %d): "
                        "the detail range would hold other records" % (comp, len(numbers), numbers[0],
                                                                        numbers[-1]))
    for n in numbers:
        if matches.detail(block, n) is None:
            raise SyncError("match %d of competition 0x%X has no detail record" % (n, comp))
    array = (mds[0].off, mds[-1].off + L.MATCHDAY_STRIDE)
    details = (L.detail_off(numbers[0]), L.detail_off(numbers[-1] + 1))
    return array, details


def reorder(block: bytes, comp: int, club: int) -> bytearray:
    """Sec 4.c (`slsync.py:reorder`): `club`'s match first in every matchday of `comp`.

    In each matchday where `club`'s record is at position `k != 0`:
    - array: the pairings (home, away) of records 0 and `k` swap; the match
      number, 0xFFFF, competition and (position << 6 | round) stay in place;
    - details: the bodies (flags to the end) of `D(n0)` and `D(nk)` swap; the
      heads (number, competition, round) stay.
    So the match number goes with the position. A matchday without `club`, or
    with `club` already first (the clash of the two users), is left alone. For a
    block whose order puts club X first, `reorder(reorder(block, comp, T), comp, X)`
    gives the block back. A `club` in no matchday of `comp` raises SyncError.
    """
    check_size(block)
    mds = matches.league_matchdays(block, comp)
    if not mds:
        raise SyncError("competition 0x%X has no matchday in the array" % comp)
    if not any(club in (f.home, f.away) for md in mds for f in md.fixtures):
        raise SyncError("club 0x%X is in no matchday of competition 0x%X" % (club, comp))
    out = bytearray(block)
    plo, phi = L.RECORD_PAIRING_REL
    blo, bhi = L.DETAIL_BODY_REL
    for md in mds:
        mine = [f for f in md.fixtures if club in (f.home, f.away)]
        if not mine or mine[0].position == 0:
            continue
        first, other = md.fixtures[0], mine[0]
        if first.position != 0:
            raise SyncError("matchday at 0x%X of competition 0x%X has no record at position 0"
                            % (md.off, comp))
        for f in (first, other):
            if matches.detail(block, f.number) is None:
                raise SyncError("match %d of competition 0x%X has no detail record" % (f.number, comp))
        r0, rk = L.record_off(md.off, 0), L.record_off(md.off, other.position)
        out[r0 + plo:r0 + phi], out[rk + plo:rk + phi] = block[rk + plo:rk + phi], block[r0 + plo:r0 + phi]
        d0, dk = L.detail_off(first.number), L.detail_off(other.number)
        out[d0 + blo:d0 + bhi], out[dk + blo:dk + bhi] = block[dk + blo:dk + bhi], block[d0 + blo:d0 + bhi]
    return out
