"""Verification of a written and reloaded world, and of the user overlay.

Reference sec 6 (expected differences after a write + save + reload, and the
expected master/slave diff after a transplant).
"""
from collections.abc import Iterable

from dualml import blockmap
from dualml.sync import SyncError, check_size, clubs, layout as L, order

Range = tuple[int, int]


def diff_ranges(x: bytes, y: bytes, chunk: int = 4096) -> list[Range]:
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


def _merge(ranges: Iterable[Range]) -> list[Range]:
    """Sorted union of half-open ranges; empty ranges dropped, touching ones joined."""
    merged: list[Range] = []
    for lo, hi in sorted(r for r in ranges if r[0] < r[1]):
        if merged and lo <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        else:
            merged.append((lo, hi))
    return merged


def _subtract(ranges: list[Range], allowed: Iterable[Range]) -> list[Range]:
    """`ranges` (sorted, not overlapping) minus the union of `allowed` (half-open ranges).

    One walk over both sorted lists: the allowed list is merged first, and its
    index only moves forward.
    """
    merged = _merge(allowed)
    out: list[Range] = []
    i = 0
    for lo, hi in ranges:
        while i < len(merged) and merged[i][1] <= lo:
            i += 1
        cur = lo
        j = i
        while j < len(merged) and merged[j][0] < hi:
            alo, ahi = merged[j]
            if alo > cur:
                out.append((cur, alo))
            cur = max(cur, ahi)
            if cur >= hi:
                break
            j += 1
        if cur < hi:
            out.append((cur, hi))
    return out


def _intersect(ranges: list[Range], lo: int, hi: int) -> list[Range]:
    return [(max(a, lo), min(b, hi)) for a, b in ranges if a < hi and b > lo]


def split_by_owner(ranges: list[Range], cuts: Iterable[int] = ()) -> list[Range]:
    """`ranges` cut wherever the owner of the bytes changes, so that each piece has one owner.

    A player record is the bytes its player owns (`L.player_owner`, stage 11), so inside
    the player area a cut falls at the area's two ends and at P(s)+0x14F of every slot.
    `cuts`: further offsets to cut at (the caller's region borders). Pieces keep order;
    an empty piece is never made.
    """
    points = set(cuts)
    end = L.player_off(L.PLAYER_COUNT)
    points.update((L.PLAYERS_OFF, end))
    out: list[Range] = []
    for lo, hi in ranges:
        mine = sorted(p for p in points if lo < p < hi)
        first = max(-(-(lo - L.PLAYERS_OFF - L.PLAYER_NEXT_REL) // L.PLAYER_STRIDE), 0)
        off = L.PLAYERS_OFF + first * L.PLAYER_STRIDE + L.PLAYER_NEXT_REL
        while off < min(hi, end):
            if off > lo:
                mine.append(off)
            off += L.PLAYER_STRIDE
        cur = lo
        for p in sorted(set(mine)):
            out.append((cur, p))
            cur = p
        out.append((cur, hi))
    return out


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
    One walk over `ranges`: each range visits only the sheet entries it touches.
    """
    found: dict[int, list[Range]] = {}
    for lo, hi in ranges:
        first = max((lo - L.SHEET_OFF) // L.SHEET_STRIDE, 0)
        last = min((hi - 1 - L.SHEET_OFF) // L.SHEET_STRIDE, L.CLUB_COUNT - 1)
        for index in range(first, last + 1):
            start = L.SHEET_OFF + index * L.SHEET_STRIDE
            plo, phi = max(lo, start + L.SHEET_LIST_REL), min(hi, start + L.SHEET_STRIDE)
            if plo < phi:
                found.setdefault(index, []).append((plo, phi))
    return found


def drop_reload_noise(ranges: list[Range], max_sheet_lists: int = 1) -> list[Range]:
    """`ranges` without the differences sec 6 expects after a reload.

    Left out: the live pointer; byte `+0x113` of any player record; the squad-index
    list area of the team-sheet entries (`sheet_off + 0x220` to the entry end, which
    also covers the role bytes) when at most `max_sheet_lists` entries differ there.
    When more entries differ, none of their lists is left out.
    """
    rest = _subtract(_merge(ranges), [L.POINTER])
    rest = _subtract(rest, _flag_bytes(rest))
    lists = _sheet_lists(rest)
    if len(lists) <= max_sheet_lists:
        return _subtract(rest, [r for part in lists.values() for r in part])
    return rest


def club_player_ranges(block_a: bytes, block_b: bytes, club: int) -> list[Range]:
    """`club`'s player records (club field `club` in either block) and its squad parts.

    A record is the bytes its player owns (`clubs.player_ranges`, stage 11): a
    difference in P(s)+0x14F..+0x17B (player s+1's) is not excused by s being `club`'s.

    The ranges a club-B player copy may change (`overlay.keep_club_players`): pass
    them as `also_allowed` after a loop with `keep_b_players=True`.
    """
    return clubs.player_ranges(club, clubs.club_player_slots(block_a, block_b, club))


# Ruling R65 (F-1, stage-19 analysis D3): the value the game's load gives byte
# L.TIME_STATE_STOP_BYTE_OFF of a block whose time-state date is not its date (4 of 4 loads)
TIME_STATE_RESET_VALUE = 0x1D
# the note of that accepted change (`reload_notes`)
TIME_STATE_RESET = "time_state_reset"


def _time_state_reset(written: bytes, reloaded: bytes) -> bool:
    """Ruling R65: byte `L.TIME_STATE_STOP_BYTE_OFF` changed by the reload to
    `TIME_STATE_RESET_VALUE` while the written block's time-state date
    (`L.TIME_STATE_DATE_OFF`) differs from its own date (`L.DATE_OFF`): the state a
    jump transplant leaves (it keeps the slave's time state)."""
    off = L.TIME_STATE_STOP_BYTE_OFF
    t, d = L.TIME_STATE_DATE_OFF, L.DATE_OFF
    return (written[t:t + L.DATE4_SIZE] != written[d:d + L.DATE4_SIZE]
            and reloaded[off] == TIME_STATE_RESET_VALUE and written[off] != reloaded[off])


def reload_notes(written: bytes, reloaded: bytes) -> tuple[str, ...]:
    """The known changes of the game's load that `unexpected_after_reload` accepts and
    the caller should report (never a stop): `TIME_STATE_RESET` (ruling R65). Raises
    SyncError for a block that is not whole."""
    check_size(written, "written block")
    check_size(reloaded, "reloaded block")
    return (TIME_STATE_RESET,) if _time_state_reset(written, reloaded) else ()


def _qualifier_header_bytes(written: bytes, reloaded: bytes, ranges: list[Range]) -> list[Range]:
    """T11 h6: the u16 at `+0x12` of the detail records that the game's load rewrites (see
    `L.DETAIL_QUALIFIER_HEADER`), as narrow as the evidence: only a record of a competition whose
    low byte is 0x29, unplayed in the written block and in the reload, whose u16 was written
    `L.DETAIL_QUALIFIER_WRITTEN` and reloaded as one of `L.DETAIL_QUALIFIER_RELOADED`. Any other
    change there is judged as any byte."""
    out: list[Range] = []
    end = L.DETAIL_OFF + L.DETAIL_SCAN_COUNT * L.DETAIL_STRIDE
    for lo, hi in _intersect(ranges, L.DETAIL_OFF, end):
        for i in range((lo - L.DETAIL_OFF) // L.DETAIL_STRIDE, (hi - 1 - L.DETAIL_OFF) // L.DETAIL_STRIDE + 1):
            rec = L.DETAIL_OFF + i * L.DETAIL_STRIDE
            comp = int.from_bytes(written[rec + L.DETAIL_COMP:rec + L.DETAIL_COMP + 2], "little")
            if comp & 0xFF != L.DETAIL_QUALIFIER_COMP_LOW:
                continue
            if (written[rec + L.DETAIL_FLAGS] | reloaded[rec + L.DETAIL_FLAGS]) & L.FLAG_PLAYED:
                continue
            off = rec + L.DETAIL_QUALIFIER_HEADER
            was = int.from_bytes(written[off:off + 2], "little")
            now = int.from_bytes(reloaded[off:off + 2], "little")
            if was == L.DETAIL_QUALIFIER_WRITTEN and now in L.DETAIL_QUALIFIER_RELOADED:
                out.append((off, off + 2))
    return out


def unexpected_after_reload(written: bytes, reloaded: bytes,
                            also_allowed: Iterable[Range] = ()) -> list[Range]:
    """Differing ranges between a written block and its reload that sec 6 does not expect.

    Expected: the live pointer; byte `+0x113` of any player record; the squad-index
    list area of at most one club's team-sheet entry (`sheet_off + 0x220` to the entry end,
    which also covers the role bytes).
    When the lists of more than one entry differ, none of them is expected.
    Ruling R65: byte `L.TIME_STATE_STOP_BYTE_OFF`, only when the written block's
    time-state date differs from its date and the reload holds `TIME_STATE_RESET_VALUE`
    there (`reload_notes` names it for the caller); in every other case it is judged
    as any byte.
    Ruling R182: byte `L.TIME_STATE_LIVE_FLAG_OFF`, only written 1 -> reloaded 0 (the game
    clears it on load); any other change there is judged as any byte.
    T11 h6: the qualifier header of unplayed `0x__29` match records (`_qualifier_header_bytes`).
    `also_allowed`: half-open ranges the caller expects to differ as well (meant
    differences of its recipe); they are excused before the team-sheet rule.
    """
    check_size(written, "written block")
    check_size(reloaded, "reloaded block")
    allowed = list(also_allowed)
    if _time_state_reset(written, reloaded):
        allowed.append((L.TIME_STATE_STOP_BYTE_OFF, L.TIME_STATE_STOP_BYTE_OFF + 1))
    live = L.TIME_STATE_LIVE_FLAG_OFF
    if written[live] == 1 and reloaded[live] == 0:     # ruling R182: cleared by the load
        allowed.append((live, live + 1))
    ranges = diff_ranges(written, reloaded)
    allowed += _qualifier_header_bytes(written, reloaded, ranges)
    return drop_reload_noise(_subtract(ranges, allowed))


def outside_overlay(master: bytes, slave: bytes, a: int, b: int,
                    same_league_comp: int | None = None,
                    also_allowed: Iterable[Range] = ()) -> list[Range]:
    """Differing ranges between the two worlds that are not user overlay.

    Overlay: the tail, the user formation, the user markers of club A and club B
    and the pointer. With `same_league_comp` the slave is first put in the
    master's calendar order (`order.reorder(slave, comp, a)`) and that league's
    membership list may differ as well. `also_allowed`: half-open ranges the
    caller expects to differ as well (e.g. `club_player_ranges` after a loop with
    `keep_b_players=True`); never widen the check otherwise.
    """
    check_size(master, "master block")
    check_size(slave, "slave block")
    if a == b:
        raise SyncError("clubs A and B are the same club 0x%X" % a)
    for what, block in (("master", master), ("slave", slave)):
        known = blockmap.clubs(block)
        for club in (a, b):
            if club not in known:
                raise SyncError("club 0x%X is not in the %s's club records" % (club, what))
    allowed = [L.TAIL, L.FORMATION, L.POINTER, *also_allowed]
    for club in (a, b):
        base = L.club_off(club)
        allowed.extend((base + lo, base + hi) for lo, hi in L.USER_MARKERS_REL)
    other = slave
    if same_league_comp is not None:
        other = bytes(order.reorder(slave, same_league_comp, a))
        lo = order.list_off(master, same_league_comp)
        allowed.append((lo, lo + len(order.members(master, same_league_comp)) * L.ORDER_TOKEN))
    return _subtract(diff_ranges(master, other), allowed)
