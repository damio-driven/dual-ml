"""Shared steps of the transplant recipes (reference sec 4.a, 4.c, 4.e).

Each step works on whole blocks: the user overlay of a birth or loop transplant,
the copy of one club's players, the date copy, the per-day calendar rebuild and
the agenda fix. Functions taking `out` mutate only `out`. When one of them
raises, `out` is as it was: checks run before any write, and
`keep_club_players`, whose squad check can only run on the copied bytes, puts
the old bytes back before raising.
"""
import calendar
import datetime
import hashlib
import struct
from collections.abc import Collection

from dualml import blockmap
from dualml.sync import SyncError, check_size, clubs, layout as L, matches, standings


def _check_user_club(block: bytes, club: int) -> None:
    """Raise unless `block` is a whole block whose user club is `club`."""
    check_size(block, "block")
    user = blockmap.user_club_token(block)
    if user != club:
        raise SyncError("club 0x%X is not the block's user club (0x%X)" % (club, user))
    if club not in blockmap.clubs(block):
        raise SyncError("user club 0x%X is not in the club records" % club)


def _user_marker_ranges(club: int) -> list[tuple[int, int]]:
    base = L.club_off(club)
    return [(base + lo, base + hi) for lo, hi in L.USER_MARKERS_REL]


def check_pair(master: bytes, slave: bytes, a: int, b: int) -> None:
    """Raise SyncError unless `master` (user A) and `slave` (user B) form a pair."""
    for what, block in (("master block", master), ("slave block", slave)):
        check_size(block, what)
        if not blockmap.is_consistent(block):
            raise SyncError("%s is not a loaded career (main-menu template or damaged)" % what)
    if a == b:
        raise SyncError("clubs A and B are the same club 0x%X" % a)
    for what, block, club in (("master", master, a), ("slave", slave, b)):
        user = blockmap.user_club_token(block)
        if user != club:
            raise SyncError("the %s's user club is 0x%X, expected 0x%X" % (what, user, club))
    for what, block in (("master", master), ("slave", slave)):
        known = blockmap.clubs(block)
        for club in (a, b):
            if club not in known:
                raise SyncError("club 0x%X is not in the %s's club records" % (club, what))


def start_from_master(master: bytes, slave: bytes, a: int, b: int) -> bytearray:
    """Sec 4.a steps 1-3: the master's block with the slave's user overlay.

    From the slave: the tail, the user formation, the live pointer and the user
    markers of A and B. The first bytes of the date unit, before the tail, stay the
    master's (sec 1.9.1).
    """
    check_pair(master, slave, a, b)
    out = bytearray(master)
    for lo, hi in (L.TAIL, L.FORMATION, L.POINTER, *_user_marker_ranges(a), *_user_marker_ranges(b)):
        out[lo:hi] = slave[lo:hi]
    return out


def copy_date(out: bytearray, master: bytes) -> None:
    """The date unit (sec 1.9.1) from the master."""
    check_size(out, "output block")
    check_size(master, "master block")
    lo, hi = L.DATE_UNIT
    out[lo:hi] = master[lo:hi]


def keep_club_players(out: bytearray, source: bytes, other: bytes, club: int,
                      allow_moves: bool = False) -> list[int]:
    """Sec 4.a step 6: `club`'s player records and squad parts from `source`.

    A player record is the bytes the player owns (`clubs.player_ranges`, record
    boundary of stage 11): P(s-1)+0x14F..+0x17B and P(s)..P(s)+0x14E; P(s)+0x14F..
    +0x17B stays `out`'s unless s+1 is copied too. The slots are those whose club field is `club` in `source` or in `other`. Each
    slot must hold the same player id in `out` and `source`. Unless `allow_moves`,
    each slot must also hold the same club field in `out` (before the copy) and in
    `source`: a player that one world has at `club` and the other at another club
    (a transfer made in one world only) would end in two squads or in none, and the
    repair of the other club is not proven (sec 4.h, sec 7 item 32), so the copy
    raises naming the slot, the player and the two clubs. `allow_moves=True` copies
    such slots anyway (the caller has repaired the other club, or accepts it).
    `out` is left as it was when any check fails, including the squad check after
    the copy.
    """
    check_size(out, "output block")
    clubs.squad(source, club)            # source size, club token and squad count
    slots = clubs.club_player_slots(source, other, club)
    for slot in slots:
        have, want = clubs.player_id(out, slot), clubs.player_id(source, slot)
        if have != want:
            raise SyncError("slot %d holds player %d in the output block and %d in the source"
                            % (slot, have, want))
        if allow_moves:
            continue
        theirs, ours = clubs.player_club(source, slot), clubs.player_club(out, slot)
        if theirs != ours:
            raise SyncError("slot %d (player %d) is at club 0x%X in the source and 0x%X in the "
                            "output block: a move between clubs is not copied" % (slot, want, theirs, ours))
    ranges = clubs.player_ranges(club, slots)
    saved = [(lo, bytes(out[lo:hi])) for lo, hi in ranges]
    for lo, hi in ranges:
        out[lo:hi] = source[lo:hi]
    try:
        clubs.check_squad(out, club)
    except SyncError:
        for lo, old in saved:
            out[lo:lo + len(old)] = old
        raise
    return slots


def lasting_loans(master: bytes, slave: bytes, a: int, b: int) -> list[tuple[int, int]]:
    """Ruling R151 (owner, 10/12/2026): (slot, lending club) of each loan between the two
    user clubs that lasts in both worlds: the same player id in both, his club field the
    borrower (A or B) and his previous club / owner (+0x130) the other user club in both,
    the loan byte marked (`L.loan_marked`) in both. A loan ended, cut or moved in either
    world is not listed: its player follows the normal rule."""
    found = []
    for lender, borrower in ((a, b), (b, a)):
        for slot in clubs.club_player_slots(master, slave, borrower):
            p = L.player_off(slot)
            if clubs.player_id(master, slot) != clubs.player_id(slave, slot):
                continue
            if all(clubs.player_club(block, slot) == borrower
                   and struct.unpack_from("<I", block, p + L.PLAYER_PREV_CLUB)[0] == lender
                   and L.loan_marked(block[p + L.PLAYER_LOAN_FLAG]) for block in (master, slave)):
                found.append((slot, lender))
    return sorted(found)


def lent_by(master: bytes, slave: bytes, a: int, b: int, lender: int) -> list[int]:
    """Slots of `lasting_loans` lent by `lender`."""
    return [slot for slot, who in lasting_loans(master, slave, a, b) if who == lender]


def loan_owned_ranges(master: bytes, slave: bytes, a: int, b: int, lender: int) -> list[tuple[int, int]]:
    """Block ranges of the `L.LOAN_OWNED` fields of the lasting loans lent by `lender` (R151)."""
    return [(L.player_off(slot) + lo, L.player_off(slot) + hi)
            for slot in lent_by(master, slave, a, b, lender) for lo, hi in L.LOAN_OWNED]


def keep_loan_owners(out: bytearray, master: bytes, slave: bytes, a: int, b: int) -> list[int]:
    """Ruling R151 (owner, 10/12/2026; stage 24 D-a): while a loan between the two user
    clubs lasts (`lasting_loans`), the lending club's world owns the player's contract end
    and wage (`L.LOAN_OWNED`): `out` takes them from `master` for A's loans to B and from
    `slave` for B's loans to A. Everything else of the record is left as `out` has it.
    Returns the slots of the lasting loans."""
    check_size(out, "output block")
    slots = []
    for slot, lender in lasting_loans(master, slave, a, b):
        source = master if lender == a else slave
        p = L.player_off(slot)
        for lo, hi in L.LOAN_OWNED:
            out[p + lo:p + hi] = source[p + lo:p + hi]
        slots.append(slot)
    return slots


def club_record_differences(x: bytes, y: bytes, slots: list[int], ignore: tuple[tuple[int, int], ...],
                            masks: tuple[tuple[int, int], ...] = (),
                            lent: Collection[int] = ()) -> list[int]:
    """Slots of `slots` whose player record differs between `x` and `y`, in the given order.

    The record of a slot is the bytes its player owns (`clubs.own_record`, stage 11).
    `ignore`: half-open ranges of record offsets whose bytes are not compared (e.g.
    `L.PLAYER_DAILY`, `L.PLAYER_TIME`; offsets from +0x14F on lie in the stride
    before); `masks`: (record offset, bits) whose bits are not compared (e.g.
    `L.PLAYER_TIME_MASKS`); `lent`: slots whose `L.LOAN_OWNED` fields are not compared
    either (ruling R151: `x` is their lending world, see `lent_by`).
    """
    check_size(x, "first block")
    check_size(y, "second block")
    keep = bytearray(b"\xff" * L.PLAYER_STRIDE)
    for lo, hi in ignore:
        keep[lo:hi] = bytes(hi - lo)
    for off, bits in masks:
        keep[off] &= ~bits & 0xFF
    compared = int.from_bytes(keep, "little")
    lent_keep = bytearray(keep)
    for lo, hi in L.LOAN_OWNED:
        lent_keep[lo:hi] = bytes(hi - lo)
    lent_compared = int.from_bytes(lent_keep, "little")
    found = []
    for slot in slots:
        a, b = clubs.own_record(x, slot), clubs.own_record(y, slot)
        mask_bytes, mask = (lent_keep, lent_compared) if slot in lent else (keep, compared)
        if len(a) != L.PLAYER_STRIDE:
            mask = int.from_bytes(mask_bytes[:len(a)], "little")      # slot 0
        if a != b and (int.from_bytes(a, "little") ^ int.from_bytes(b, "little")) & mask:
            found.append(slot)
    return found


def squad_parts_differ(x: bytes, y: bytes, club: int) -> bool:
    """True when any range of SQUAD_PARTS_REL of `club`'s record differs between `x` and `y`."""
    check_size(x, "first block")
    check_size(y, "second block")
    base = L.club_off(club)
    return any(x[base + lo:base + hi] != y[base + lo:base + hi] for lo, hi in L.SQUAD_PARTS_REL)


def club_digest(block: bytes, club: int) -> str:
    """sha256 hex of `club` as this world has it: its squad parts (SQUAD_PARTS_REL, in
    order), then the records of the slots whose club field is `club`, ascending: the
    bytes each player owns (`clubs.own_record`, stage 11), each with the volatile byte
    +0x113 (sec 6) zeroed."""
    check_size(block)
    h = hashlib.sha256()
    base = L.club_off(club)
    for lo, hi in L.SQUAD_PARTS_REL:
        h.update(block[base + lo:base + hi])
    for slot in clubs.club_player_slots(block, block, club):
        record = bytearray(clubs.own_record(block, slot))
        record[L.PLAYER_FLAGS_REL] = 0
        h.update(record)
    return h.hexdigest()


def club_player_differences(out: bytes, source: bytes, other: bytes, club: int) -> tuple[int, bool]:
    """(records that differ, squad parts differ) between `out` and `source` for `club`.

    The slots are those `keep_club_players` would copy (club field `club` in
    `source` or in `other`); a record counts when any byte other than the volatile
    +0x113 (sec 6) differs. Squad parts: the ranges of SQUAD_PARTS_REL.
    """
    check_size(out, "output block")
    slots = clubs.club_player_slots(source, other, club)
    volatile = ((L.PLAYER_FLAGS_REL, L.PLAYER_FLAGS_REL + 1),)
    records = len(club_record_differences(out, source, slots, volatile))
    return records, squad_parts_differ(out, source, club)


def daycal_index(date: datetime.date) -> int | None:
    """Index of `date` in the per-day calendar: its day of year in a non-leap year
    (0-based), so from March on a leap year's dates sit one below their real day of
    year; None for 29 February, which has no index of its own.

    Seen: the game's own 2027-28 calendars (stage 17, master and slave, 01/07 to
    27/08/2027) store 28/02/2028 at 58 and 07/03/2028 at 65; the 2026-27 calendars
    (non-leap years) cannot tell this layout from the real day of year. Not seen:
    a match dated 29/02 (none of any club in 2027-28) and a season whose July to
    December lies in a leap year (2028-29)."""
    if (date.month, date.day) == (2, 29):
        return None
    index = date.timetuple().tm_yday - 1
    return index - 1 if calendar.isleap(date.year) and date.month > 2 else index


def rebuild_daycal(out: bytearray, club: int) -> int:
    """Sec 4.e rebuild of the user club's per-day calendar; returns entries changed.

    The season rule of sec 1.9.2 "Index rule across 01/01":
    1. Season year `Y` = `standings.season_year` of the block's current date
       (DATE_OFF); the block must be dated.
    2. Every detail record of `club`, played or not, dated 01/07/Y .. 30/06/Y+1
       gives the entry at `daycal_index` of its own date (the non-leap day of year,
       as the game stores 2027-28); in (date, number) order, so a later one
       overwrites an earlier one at the same index. The entry's +0x08 is the leg
       from the detail's flags (DAYCAL_LEG_SHIFT / DAYCAL_LEG_MASK: 0 first leg,
       1 second leg, 2 single match).
    3. Every other index keeps a non-empty placeholder (number 0xFFFF) and gets the
       empty entry otherwise.
    An index past the table is not written, as in `tmtransplant.py:rebuild_daycal`
    (the non-leap layout gives none).

    Not seen on the game, so inferred:
    - a match dated 29 February: it has no index, so nothing is written for it
      (skipped, no error);
    - a season that starts in a leap year (2028-29: July to December of a leap
      year): the non-leap day of year is inferred from 2027-28, where only
      January to June lay in the leap year.
    """
    _check_user_club(out, club)
    today = blockmap.current_date(out)
    if today is None:
        raise SyncError("the block has no valid current date")
    year = standings.season_year(today)
    first, end = datetime.date(year, L.SEASON_FIRST_MONTH, 1), datetime.date(year + 1, L.SEASON_FIRST_MONTH, 1)
    built: dict[int, bytes] = {}
    for d in sorted((d for d in matches.club_details(out, club) if d.date is not None),
                    key=lambda d: (d.date, d.number)):
        index = daycal_index(d.date)
        if not first <= d.date < end or index is None or index >= L.DAYCAL_COUNT:
            continue
        built[index] = struct.pack(L.DAYCAL_ENTRY_FORMAT, d.number, d.comp, d.round,
                                   (d.flags >> L.DAYCAL_LEG_SHIFT) & L.DAYCAL_LEG_MASK, club)
    changed = 0
    for index in range(L.DAYCAL_COUNT):
        off = L.DAYCAL_OFF + index * L.DAYCAL_ENTRY
        current = bytes(out[off:off + L.DAYCAL_ENTRY])
        entry = built.get(index)
        if entry is None:
            number = struct.unpack_from(L.DAYCAL_NUMBER_FORMAT, current)[0]
            placeholder = current != L.DAYCAL_EMPTY and number == L.DAYCAL_PLACEHOLDER
            entry = current if placeholder else L.DAYCAL_EMPTY
        if entry != current:
            out[off:off + L.DAYCAL_ENTRY] = entry
            changed += 1
    return changed


def _detail_date(block: bytes, d: matches.Detail) -> bytes:
    """Raw date4 of a detail record (compared as bytes, like the tools' date strings)."""
    return bytes(block[d.off + L.DETAIL_DATE:d.off + L.DETAIL_DATE + L.DATE4_SIZE])


def fix_agenda(out: bytearray, club: int) -> int:
    """Sec 4.c step 6 (`slsync.py:fix_agenda`); returns entries changed.

    For each agenda entry naming a match (kind not 0 or 0xFFFFFFFF, competition not
    0xFFFF, number below the detail scan bound, as the tool): kept when its detail
    record involves `club` on the entry date; else `club`'s single match on that
    date (same competition, else any competition) gives the number and the
    opponent; left as it is with 0 or 2+ such matches.
    """
    _check_user_club(out, club)
    own = matches.club_details(out, club)
    changed = 0
    for index in range(L.AGENDA_COUNT):
        off = L.AGENDA_OFF + index * L.AGENDA_ENTRY
        kind = struct.unpack_from("<I", out, off + L.AGENDA_KIND)[0]
        number = struct.unpack_from("<I", out, off + L.AGENDA_NUMBER)[0]
        comp = struct.unpack_from("<I", out, off + L.AGENDA_COMP)[0]
        if kind in L.AGENDA_NO_MATCH_KINDS or number >= L.DETAIL_SCAN_COUNT or comp == L.AGENDA_NO_COMP:
            continue
        date = bytes(out[off + L.AGENDA_DATE:off + L.AGENDA_DATE + L.DATE4_SIZE])
        current = matches.detail(out, number)
        if current is not None and club in (current.home, current.away) \
                and _detail_date(out, current) == date:
            continue
        same_day = [d for d in own if _detail_date(out, d) == date]
        hits = [d for d in same_day if d.comp == comp & L.AGENDA_COMP_MASK] or same_day
        if len(hits) != 1:
            continue
        hit = hits[0]
        opponent = hit.away if hit.home == club else hit.home
        before = bytes(out[off:off + L.AGENDA_ENTRY])
        struct.pack_into("<I", out, off + L.AGENDA_NUMBER, hit.number)
        struct.pack_into("<I", out, off + L.AGENDA_OPPONENT, opponent)
        if bytes(out[off:off + L.AGENDA_ENTRY]) != before:
            changed += 1
    return changed
