"""Verification of a written and reloaded world, and of the user overlay.

Reference sec 6 (expected differences after a write + save + reload, and the
expected master/slave diff after a transplant).
"""
from dualml import blockmap
from dualml.sync import SyncError, layout as L, order

Range = tuple[int, int]


def _check_size(block: bytes, what: str) -> None:
    if len(block) != blockmap.SIZE:
        raise SyncError("%s has %d bytes, expected %d" % (what, len(block), blockmap.SIZE))


def _diff(x: bytes, y: bytes, chunk: int = 4096) -> list[Range]:
    """Half-open ranges where `x` and `y` differ, in order; equal chunks are skipped whole."""
    mx, my = memoryview(x), memoryview(y)
    out: list[Range] = []
    for base in range(0, len(x), chunk):
        end = min(base + chunk, len(x))
        if mx[base:end] == my[base:end]:
            continue
        for off in range(base, end):
            if x[off] == y[off]:
                continue
            if out and out[-1][1] == off:
                out[-1] = (out[-1][0], off + 1)
            else:
                out.append((off, off + 1))
    return out


def _subtract(ranges: list[Range], allowed: list[Range]) -> list[Range]:
    """`ranges` minus the union of `allowed` (half-open ranges)."""
    allowed = sorted(allowed)
    out: list[Range] = []
    for lo, hi in ranges:
        cur = lo
        for alo, ahi in allowed:
            if ahi <= cur:
                continue
            if alo >= hi:
                break
            if alo > cur:
                out.append((cur, alo))
            cur = max(cur, ahi)
            if cur >= hi:
                break
        if cur < hi:
            out.append((cur, hi))
    return out


def _intersect(ranges: list[Range], lo: int, hi: int) -> list[Range]:
    return [(max(a, lo), min(b, hi)) for a, b in ranges if a < hi and b > lo]


def _flag_bytes(ranges: list[Range]) -> list[Range]:
    """The `+0x113` byte of every player record inside `ranges`.

    Sec 6 says bits 6-7; a date-jump reload was seen changing bits 3-5 (175 players,
    stage 9), and sec 1 calls the byte volatile at load, so the whole byte is excused.
    """
    out: list[Range] = []
    for lo, hi in _intersect(ranges, L.PLAYERS_OFF, L.player_off(L.PLAYER_COUNT)):
        first = L.PLAYERS_OFF + L.PLAYER_FLAGS_REL
        k = max(-(-(lo - first) // L.PLAYER_STRIDE), 0)
        off = first + k * L.PLAYER_STRIDE
        while off < hi:
            out.append((off, off + 1))
            off += L.PLAYER_STRIDE
    return out


def _sheet_lists(ranges: list[Range]) -> dict[int, list[Range]]:
    """Parts of `ranges` inside a club's team-sheet list area, by sheet entry index.

    Only the entries of the CLUB_COUNT clubs count; entry 731 (user formation) does not.
    """
    found: dict[int, list[Range]] = {}
    for index in range(L.CLUB_COUNT):
        start = L.SHEET_OFF + index * L.SHEET_STRIDE
        part = _intersect(ranges, start + L.SHEET_LIST_REL, start + L.SHEET_STRIDE)
        if part:
            found[index] = part
    return found


def unexpected_after_reload(written: bytes, reloaded: bytes) -> list[Range]:
    """Differing ranges between a written block and its reload that sec 6 does not expect.

    Expected: the live pointer; byte `+0x113` of any player record; the squad-index
    list area of at most one club's team-sheet entry (`sheet_off + 0x220` to the entry end,
    which also covers the role bytes).
    When the lists of more than one entry differ, none of them is expected.
    """
    _check_size(written, "written block")
    _check_size(reloaded, "reloaded block")
    rest = _subtract(_diff(written, reloaded), [L.POINTER])
    rest = _subtract(rest, _flag_bytes(rest))
    lists = _sheet_lists(rest)
    if len(lists) <= 1:
        return _subtract(rest, [r for part in lists.values() for r in part])
    return rest


def outside_overlay(master: bytes, slave: bytes, a: int, b: int,
                    same_league_comp: int | None = None) -> list[Range]:
    """Differing ranges between the two worlds that are not user overlay.

    Overlay: the tail, the user formation, the user markers of club A and club B
    and the pointer. With `same_league_comp` the slave is first put in the
    master's calendar order (`order.reorder(slave, comp, a)`) and that league's
    membership list may differ as well.
    """
    _check_size(master, "master block")
    _check_size(slave, "slave block")
    if a == b:
        raise SyncError("clubs A and B are the same club 0x%X" % a)
    for what, block in (("master", master), ("slave", slave)):
        known = blockmap.clubs(block)
        for club in (a, b):
            if club not in known:
                raise SyncError("club 0x%X is not in the %s's club records" % (club, what))
    allowed = [L.TAIL, L.FORMATION, L.POINTER]
    for club in (a, b):
        base = L.club_off(club)
        allowed.extend((base + lo, base + hi) for lo, hi in L.USER_MARKERS_REL)
    other = slave
    if same_league_comp is not None:
        other = bytes(order.reorder(slave, same_league_comp, a))
        lo = order.list_off(master, same_league_comp)
        allowed.append((lo, lo + len(order.members(master, same_league_comp)) * L.ORDER_TOKEN))
    return _subtract(_diff(master, other), allowed)
