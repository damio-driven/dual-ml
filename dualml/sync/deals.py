"""Deals between the two user clubs: the model, the function of a deal, its dates,
the competition entries of a receiving club, and the reasons a deal is refused.

Pure: nothing here opens a file, a process or a window, and no function mutates
its inputs except the documented `out` of `move_entries` and of `slave_side`. What
cannot be decided safely raises `SyncError`; a refusal is a stable English code (its
Italian text is Task 14's). The writes of a deal are Tasks 12-13: `master_side` (the
master's write), `move_entries` and `slave_side` (club B's user side in the slave).

Money is in yen. A deal maps to one function (`FUNCTIONS`), the unit of the
switches in `proven`; the offer fields besides fee, wage and years are `TERMS`.
"""
import collections
import dataclasses
import datetime
import struct
from typing import Collection, Sequence

from dualml import blockmap
from dualml.sync import SyncError, check_size, clubs, gate, layout as L, overlay, squads, usertables

SALE_AB, SALE_BA, SWAP, LOAN_AB, LOAN_BA, OPTION = (
    "sale_ab", "sale_ba", "swap", "loan_ab", "loan_ba", "option")
KINDS = (SALE_AB, SALE_BA, SWAP, LOAN_AB, LOAN_BA, OPTION)
LOANS = (LOAN_AB, LOAN_BA)
FUNCTIONS = ("sale_ab", "sale_ba", "swap", "loan_ab_1231", "loan_ab_0630", "loan_ba_1231",
             "loan_ba_0630", "loan_ab_jan_1y", "loan_ba_jan_1y", "option_owner_a", "option_owner_b")
# the game's `Costo di rescissione`, `Bonus presenze`, `Bonus vittoria`, `Zero gol subiti`,
# `Solidarietà`
TERMS = ("release_fee", "bonus_appearance", "bonus_win", "bonus_clean_sheet", "solidarity")
STATES = ("new", "master_written", "done", "ended", "exercised")
WINDOW_NAMES = ("summer", "winter")     # the names of `layout.WINDOWS`, in its order
OPTION_YEARS = (1, 5)                   # contract years the user may enter after an option
# The fewest players of the receiving club (besides the deal's) that `club_entries` reads
# its entries from. A rule, not an offset: offline-6-mark.py measured the majority rule
# only on clubs with at least 5 players, and fewer give no majority to trust
MIN_CLUB_PLAYERS = 5


@dataclasses.dataclass(frozen=True)
class Deal:
    """A deal between the two user clubs, recorded by the user (Task 14).

    Money in yen. `fee` of a `swap` is the cash paid by A (negative: paid by B). A loan:
    `months` 6 or 12, `loan_end` from `loan_end_for`; `option_fee` and `option_wage` set =
    a buy option, `option_end` the contract end after it, from the years the user entered
    (`option_end_for`). An `option` (the exercise): `of_deal` = the number of its loan;
    `fee`, `wage`, `contract_end` copied from the loan's `option_fee`, `option_wage`,
    `option_end`. The five terms as the offer screen shows them, the release fee and the
    bonuses in yen, `solidarity` in percent; None or 0 = "No". `rows`: the rows of
    `player` in the world he leaves; `other_rows`: those of `other_player` (a `swap`: B's
    player, read in the slave). `state` in `STATES`. `master_version` / `slave_version`:
    the backup versions made before the deal's two writes (ruling R41; set at
    verification by Task 14, None until then). `master_digest`: club B's digest of the
    deal's master step (ruling R68), put back as the pair's digest when a restore rolls the
    deal back to `master_written`; None for none."""
    number: int
    kind: str
    date: datetime.date
    player: int
    fee: int
    wage: int | None = None
    contract_end: datetime.date | None = None
    months: int | None = None
    loan_end: datetime.date | None = None
    other_player: int | None = None
    other_wage: int | None = None
    other_contract_end: datetime.date | None = None
    option_fee: int | None = None
    option_wage: int | None = None
    option_end: datetime.date | None = None
    of_deal: int | None = None
    release_fee: int | None = None
    bonus_appearance: int | None = None
    bonus_win: int | None = None
    bonus_clean_sheet: int | None = None
    solidarity: int | None = None
    rows: usertables.OwnRows | None = None
    other_rows: usertables.OwnRows | None = None
    state: str = "new"
    master_version: int | None = None
    slave_version: int | None = None
    master_digest: str | None = None


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


# -- dates -----------------------------------------------------------------------------

def window_of(date: datetime.date) -> str | None:
    """The transfer window `date` lies in: "summer", "winter", or None (closed)."""
    md = (date.month, date.day)
    for name, (first, last) in zip(WINDOW_NAMES, L.WINDOWS):
        if first <= md <= last:
            return name
    return None


def window_open(date: datetime.date) -> bool:
    return window_of(date) is not None


def loan_end_for(date: datetime.date, months: int) -> datetime.date:
    """The end of a loan of `months` made on `date` (`layout.LOAN_ENDS`). SyncError when
    the window is closed or `months` is not 6 or 12; callers check `window_open` and the
    form first."""
    window = window_of(date)
    if window is None:
        raise SyncError("no loan outside a transfer window (%s)" % date.isoformat())
    if not _is_int(months) or (window, months) not in L.LOAN_ENDS:
        raise SyncError("a loan lasts 6 or 12 months, not %r" % (months,))
    (month, day), years = L.LOAN_ENDS[(window, months)]
    return datetime.date(date.year + years, month, day)


def contract_end_for(date: datetime.date, years: int) -> datetime.date:
    """The contract end of a transfer made on `date`: 31/08 of `date.year + years`, in
    both windows (`layout.CONTRACT_END`; P-1, stage 18 sec 1)."""
    month, day = L.CONTRACT_END
    return datetime.date(date.year + years, month, day)


def option_end_for(loan_end: datetime.date, years: int) -> datetime.date:
    """31/08 of `loan_end.year + years`; SyncError when `years` is not 1-5. Never derived
    from the player's +0x108 (O-3)."""
    # the contract end after a buy option, from the years the user entered. The game's
    # rule is unknown (O-3, stage 18 sec 3: not the player's contract end; the game's node
    # held 31/08/2028 for Zé Pedro, loan ending 30/06/2027, stage 5 sec 2.1, one case —
    # this rule gives the same date for 1 year, which does not prove it). Probe P-6.
    lo, hi = OPTION_YEARS
    if not (_is_int(years) and lo <= years <= hi):
        raise SyncError("contract years after an option are %d to %d, not %r" % (lo, hi, years))
    month, day = L.CONTRACT_END
    return datetime.date(loan_end.year + years, month, day)


# -- the deal's function ---------------------------------------------------------------

def loan_of(deal: Deal, all_deals: Sequence[Deal]) -> Deal:
    """The loan of an `option` (`of_deal`). SyncError when `deal` is not an option, or
    its loan is absent, not unique, or not a `loan_ab` / `loan_ba`."""
    if deal.kind != OPTION:
        raise SyncError("deal %r is a %s, not an option" % (deal.number, deal.kind))
    found = [d for d in all_deals if d.number == deal.of_deal]
    if len(found) != 1:
        raise SyncError("the loan of option %r (deal %r) is %s"
                        % (deal.number, deal.of_deal, "absent" if not found else "not unique"))
    if found[0].kind not in LOANS:
        raise SyncError("deal %r of option %r is a %s, not a loan"
                        % (deal.of_deal, deal.number, found[0].kind))
    return found[0]


def function_of(deal: Deal, loan: Deal | None = None) -> str:
    """The function of `deal` (`FUNCTIONS`): `sale_ab`, `sale_ba`, `swap` by kind; a loan
    of 12 months dated in the winter window `loan_*_jan_1y` (its end must be 31/12 of the
    deal's year); any other loan by its kind and the month of `loan_end` (12 `_1231`, 6
    `_0630`); an `option` by its `loan`'s kind. SyncError, never a guess: another kind, a
    loan ending in another month or with no end, an option whose `loan` is None, not a
    loan or not its `of_deal`."""
    if deal.kind in (SALE_AB, SALE_BA, SWAP):
        return deal.kind
    if deal.kind in LOANS:
        if deal.months == 12 and window_of(deal.date) == "winter":
            if deal.loan_end != datetime.date(deal.date.year, 12, 31):
                raise SyncError("1-year January loan %r ends %s, not 31/12 of its year"
                                % (deal.number, deal.loan_end))
            return deal.kind + "_jan_1y"
        month = None if deal.loan_end is None else deal.loan_end.month
        if month == 12:
            return deal.kind + "_1231"
        if month == 6:
            return deal.kind + "_0630"
        raise SyncError("loan %r ends %s: no function" % (deal.number, deal.loan_end))
    if deal.kind == OPTION:
        if loan is None or loan.kind not in LOANS or loan.number != deal.of_deal:
            raise SyncError("option %r without its loan" % (deal.number,))
        return "option_owner_a" if loan.kind == LOAN_AB else "option_owner_b"
    raise SyncError("unknown deal kind %r" % (deal.kind,))


def terms_of(deal: Deal) -> frozenset[str]:
    """The names in `TERMS` whose field is > 0."""
    return frozenset(t for t in TERMS if (getattr(deal, t) or 0) > 0)


def explained(pending_deals: Sequence[Deal]) -> frozenset[int]:
    """The ids of the players moved by the deals in state `master_written`: `player`, and
    `other_player` of a `swap` (both players move). Task 13 passes them to
    `aimoves.classify`."""
    found = set()
    for d in pending_deals:
        if d.state != "master_written":
            continue
        found.add(d.player)
        if d.kind == SWAP and d.other_player is not None:
            found.add(d.other_player)
    return frozenset(found)


# -- competition entries (ruling R47) --------------------------------------------------

def _entries(block: bytes, slot: int) -> list[tuple[int, int]]:
    """The 15 (code, value) competition entries of the player in `slot`."""
    lo, hi = L.COMP_ENTRIES
    off = L.player_off(slot) + lo
    return [struct.unpack_from("<HH", block, off + i) for i in range(0, hi - lo, 4)]


def _club_part(entries: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The non-empty entries 3-14: the competitions of the player's club."""
    return [(code, value) for code, value in entries[L.COMP_OWN:] if code != L.COMP_EMPTY[0]]


def _club_mate(block: bytes, club: int, leave_out: Collection[int]) -> tuple[int, int]:
    """(slot of the club-mate, number of the club's players) of `club_entries`; SyncError
    ("club_entries") as there."""
    parts = []
    for slot in range(L.PLAYER_COUNT):
        if clubs.player_club(block, slot) != club or clubs.player_id(block, slot) in leave_out:
            continue
        parts.append((slot, {code for code, _ in _club_part(_entries(block, slot))}))
    if len(parts) < MIN_CLUB_PLAYERS:
        raise SyncError("club_entries")
    held = collections.Counter(code for _, codes in parts for code in codes)
    if any(2 * n == len(parts) for n in held.values()):
        # exactly half hold a code: whether it is the club's cannot be told, so no pick
        # (none in 586 clubs of 5+ players in four real dumps, measured 03/12)
        raise SyncError("club_entries")
    majority = {code for code, n in held.items() if 2 * n > len(parts)}
    if not majority:
        raise SyncError("club_entries")
    for slot, codes in parts:
        if codes == majority:
            return slot, len(parts)
    raise SyncError("club_entries")


def club_entries(block: bytes, club: int, leave_out: Collection[int] = ()) -> tuple[tuple[int, int], ...]:
    """The competition entries of `club` in `block`, read from one club-mate.

    The club's players are the records whose +0xFC is `club`, less the player ids in
    `leave_out` (the players of the deal). A player's club part is the set of codes of
    his non-empty entries 3-14 (+0xCC..+0xFB). The majority codes are those held by more
    than half of the club's players. The club-mate is the player with the lowest slot
    whose club part equals the majority codes. The result is his non-empty entries
    3-14, in his order, each value with the card bits cleared (`& ~COMP_CARD_MASK`).
    Fail closed: SyncError("club_entries"), never a guess, when the club has fewer than
    `MIN_CLUB_PLAYERS` such players, when a code is held by exactly half of them (a tie:
    whether it is the club's cannot be told), when the majority codes are empty, or when
    no player holds exactly them."""
    # the game writes the new club's entries at every move (offline-6, dump); DualML's
    # write of them never written from outside on the game (P-10)
    slot, _count = _club_mate(block, club, frozenset(leave_out))
    return tuple((code, value & ~L.COMP_CARD_MASK)
                 for code, value in _club_part(_entries(block, slot)))


def move_entries(out: bytearray, slot: int, entries: Sequence[tuple[int, int]]) -> None:
    """Move the competition entries of the player in `slot` to his new club's `entries`
    (`club_entries` of the receiving club; ruling R47); mutates `out`.

    Entries 0-2 (`COMP_OWN`, the player's own) are untouched. In entries 3-14 an entry
    whose code is in `entries` stays as it is, value and card bits; every other non-empty
    entry (code != 0xFFFF) becomes `COMP_EMPTY`, leaving a hole, as the game leaves them.
    Then each code of `entries` not held in entries 3-14 goes into the first empty entry
    from entry 3, with the value `entries` gives. SyncError, `out` unchanged, when there are
    not enough empty entries or an entry of `entries` is not a (code, value) pair of u16
    with a code other than 0xFFFF."""
    # the rule follows the game's own moves (offline-6-report.md sec 1, dump). Never
    # written from outside on the game; the old recipe (Roma's `03:02C0` appended, nothing
    # cleared) held on screen in 5 + 5 runs
    check_size(out, "out")
    empty = L.COMP_EMPTY[0]
    for e in entries:
        if not (len(e) == 2 and all(_is_int(v) and 0 <= v <= 0xFFFF for v in e) and e[0] != empty):
            raise SyncError("competition entry %r is not a (code, value) pair" % (e,))
    keep = {code for code, _ in entries}
    new = _entries(out, slot)
    for i in range(L.COMP_OWN, len(new)):
        if new[i][0] != empty and new[i][0] not in keep:
            new[i] = L.COMP_EMPTY
    held = {code for code, _ in new[L.COMP_OWN:] if code != empty}
    for code, value in entries:
        if code in held:
            continue
        free = next((i for i in range(L.COMP_OWN, len(new)) if new[i][0] == empty), None)
        if free is None:
            raise SyncError("player slot %d has no empty competition entry for code 0x%X"
                            % (slot, code))
        new[free] = (code, value)
        held.add(code)
    off = L.player_off(slot) + L.COMP_ENTRIES[0]
    for i, (code, value) in enumerate(new):
        struct.pack_into("<HH", out, off + 4 * i, code, value)


def _moving(deal: Deal) -> frozenset[int]:
    return frozenset(p for p in (deal.player, deal.other_player) if p is not None)


def _receiving(deal: Deal, a: int, b: int) -> tuple[int, ...]:
    """The clubs a player of `deal` arrives at; an `option` moves no player."""
    return {SALE_AB: (b,), LOAN_AB: (b,), SALE_BA: (a,), LOAN_BA: (a,), SWAP: (a, b)}.get(deal.kind, ())


# -- refusals --------------------------------------------------------------------------

def common_refusals(master: bytes, slave: bytes, a: int, b: int, b_digest: str | None,
                    pair_busy: bool) -> list[str]:
    """The reasons against any deal now, in this order: `pair_busy` (a pending write, a
    blocked pair, or a deal not yet `done`: the caller says), `dates_differ`,
    `b_not_returned` (`b_digest` is not `overlay.club_digest(slave, b)`; None refuses),
    `window_closed` (the master's date). The window's button uses only these.
    A block without a valid date raises SyncError: it is not a loaded world."""
    check_size(master, "master block")
    check_size(slave, "slave block")
    dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
    if dm is None or ds is None:
        raise SyncError("the %s block has no valid date" % ("master" if dm is None else "slave"))
    out = []
    if pair_busy:
        out.append("pair_busy")
    if dm != ds:
        out.append("dates_differ")
    if b_digest is None or b_digest != overlay.club_digest(slave, b):
        out.append("b_not_returned")
    if not window_open(dm):
        out.append("window_closed")
    return out


def _squad_slot(block: bytes, club: int, player: int) -> int:
    """The slot of `player` from his entry in `club`'s squad list; SyncError when he is
    not in it (never guessed)."""
    for slot, pid in clubs.squad(block, club):
        if pid == player:
            return slot
    raise SyncError("player %d is not in the squad of club 0x%X" % (player, club))


def newcomer_refusals(master: bytes, slave: bytes, a: int, b: int, deal: Deal,
                      loan: Deal | None = None) -> list[str]:
    """The refusals about the world that receives a newcomer, in this order, each listed
    once: `table_full` (rulings R43 part 1, R49: `usertables.missing_tables` of the
    receiving block and club is not empty; the short table by R48) and
    `newcomer_has_rows` (ruling R52: `usertables.rows_of` finds the newcomer's (slot, id)
    already keyed in a user table of the receiving world).

    The receiving worlds: the slave, club `b`, for `sale_ab` and `loan_ab`; the master,
    club `a`, for `sale_ba` and `loan_ba`; both for a `swap` (A's player arrives in the
    slave, B's player in the master); none for an `option`. A swap's world is judged on a
    copy after `usertables.remove` of the player who leaves it (B's player in the slave,
    A's in the master), the order of the master side and of `dlwrite slave`: leavers
    first, so the newcomer takes the freed rows. A player's slot is read from his club's
    squad list: A's player in the master, B's player in the slave; SyncError when he is
    not there. The blocks are never changed."""
    full = kept = False
    for block, club, newcomer in _arrivals(master, slave, a, b, deal):
        full = full or bool(usertables.missing_tables(block, club))
        kept = kept or bool(usertables.rows_of(block, *newcomer))
    return ["table_full"] * full + ["newcomer_has_rows"] * kept


def _arrivals(master: bytes, slave: bytes, a: int, b: int, deal: Deal) -> list[tuple[bytes, int, tuple[int, int]]]:
    """(receiving block, club, newcomer (slot, id)) of each arrival of `deal`, as
    `newcomer_refusals` judges them: A's player into the slave, then B's player into the
    master; a swap's block a copy after `usertables.remove` of the player who leaves it.
    None for an `option`."""
    if deal.kind == OPTION:
        return []
    a_player = deal.player if deal.kind in (SALE_AB, LOAN_AB, SWAP) else None
    b_player = deal.other_player if deal.kind == SWAP else (
        deal.player if deal.kind in (SALE_BA, LOAN_BA) else None)
    a_slot = None if a_player is None else _squad_slot(master, a, a_player)
    b_slot = None if b_player is None else _squad_slot(slave, b, b_player)
    arrivals = []          # (receiving block, club, newcomer (slot, id), leaver (slot, id))
    if a_player is not None:
        arrivals.append((slave, b, (a_slot, a_player), None if b_player is None else (b_slot, b_player)))
    if b_player is not None:
        arrivals.append((master, a, (b_slot, b_player), None if a_player is None else (a_slot, a_player)))
    out = []
    for block, club, newcomer, leaver in arrivals:
        if leaver is not None:
            block = bytearray(block)
            usertables.remove(block, *leaver)
        out.append((block, club, newcomer))
    return out


def newcomer_details(master: bytes, slave: bytes, a: int, b: int, deal: Deal,
                     loan: Deal | None = None) -> list[tuple[str, int, tuple]]:
    """`newcomer_refusals` with the data its texts need, one entry per receiving club
    (read only; the same worlds, leavers-first copies and order): first every
    ("table_full", club, (case, table start)), then every ("newcomer_has_rows", club,
    (player,)). The case: "full" or "unknown" (`usertables.short_place`) when the short
    table is among `usertables.missing_tables`, with the short table's start; else
    "table" with the first table of `missing_tables`. Its codes, each kept once in
    order, are `newcomer_refusals`'. `loan` is not read (the call shape of
    `newcomer_refusals`); an `option` gives []."""
    full, kept = [], []
    for block, club, newcomer in _arrivals(master, slave, a, b, deal):
        missing = usertables.missing_tables(block, club)
        if L.SHORT_TABLE in missing:
            full.append(("table_full", club, (usertables.short_place(block, club)[0], L.SHORT_TABLE)))
        elif missing:
            full.append(("table_full", club, ("table", missing[0])))
        if usertables.rows_of(block, *newcomer):
            kept.append(("newcomer_has_rows", club, (newcomer[1],)))
    return full + kept


def refusals(master: bytes, slave: bytes, a: int, b: int, b_digest: str | None, pair_busy: bool,
             deal: Deal, enabled: frozenset[str], enabled_terms: frozenset[str],
             loan: Deal | None = None) -> list[str]:
    """Every reason against recording `deal`, in this order: `kind_not_proven`
    (`function_of(deal, loan)` not in `enabled`), `term_not_proven` (a term set and not
    in `enabled_terms`), the four of `common_refusals` (for an `option` without
    `window_closed`: ruling R51, an option is exercised at any date), `club_entries_unknown`
    (`club_entries` raises for a club that receives a player of the deal, the deal's
    players left out; never for an `option`), `no_option` (an `option` whose loan has no
    `option_fee`, is not `done`, or whose `loan_end` is not after the deal's date), then,
    only when none of these refuses (ruling R60), whatever `newcomer_refusals` returns, in
    its order: with a stale slave (B's player gone from B's squad list) the list holds
    `b_not_returned` and the tables are not read, so `newcomer_refusals`' SyncError for
    a player absent from his squad list is not reached.

    `loan`: the loan of an `option` (`loan_of`). An option whose `loan` is None or not
    its loan raises SyncError (`function_of`): its function is never guessed."""
    out = []
    if function_of(deal, loan) not in enabled:
        out.append("kind_not_proven")
    if terms_of(deal) - enabled_terms:
        out.append("term_not_proven")
    common = common_refusals(master, slave, a, b, b_digest, pair_busy)
    if deal.kind == OPTION:
        # ruling R51: the game stores no window or deadline for an option (stage 5 sec
        # 2.1); both exercises from outside ran on 18/11 and held (stage 8 sec 4, stage 18
        # sec 3.1-3.2)
        common = [c for c in common if c != "window_closed"]
    out += common
    for club in _receiving(deal, a, b):
        try:
            club_entries(master, club, _moving(deal))
        except SyncError:
            out.append("club_entries_unknown")
            break
    if deal.kind == OPTION and (loan.option_fee is None or loan.state != "done"
                                or loan.loan_end is None or loan.loan_end <= deal.date):
        out.append("no_option")
    if not out:
        # ruling R60: the tables are worth reading only for a deal that can otherwise be made
        out += newcomer_refusals(master, slave, a, b, deal, loan)
    return out


# -- the master side of a deal (Task 12) ------------------------------------------------

@dataclasses.dataclass(frozen=True)
class _Move:
    """A player of the deal who changes club in the master, from `leaves` to `joins`: a
    sale (`wage_units`, `contract_end`) or a loan (`loan_end`); `rows` for a newcomer
    into A."""
    slot: int
    player: int
    leaves: int
    joins: int
    wage_units: int | None
    contract_end: datetime.date | None
    loan_end: datetime.date | None
    rows: usertables.OwnRows | None


def _date4(date: datetime.date) -> bytes:
    return struct.pack("<HBB", date.year, date.month, date.day)


def _need(deal: Deal, value, what: str):
    """`value` of the field `what`; SyncError when it is None or not of its type (never
    written from None)."""
    kind = {"rows": usertables.OwnRows, "other_rows": usertables.OwnRows}.get(what)
    if kind is None:
        kind = int if what in ("wage", "other_wage", "other_player") else datetime.date
    if value is None or not isinstance(value, kind) or isinstance(value, bool):
        raise SyncError("deal %r (%s): %s is %r" % (deal.number, deal.kind, what, value))
    return value


def _wage_units(deal: Deal, wage: int, what: str) -> int:
    """`wage / MONEY_UNIT`, as `dlwrite` writes +0x12C; SyncError outside a u32 or for a wage
    that is not a whole number of units (ruling R76, M-8: the recording paths refuse it first,
    R75; this is the backstop, never a floor)."""
    if wage % L.MONEY_UNIT:
        raise SyncError("deal %r (%s): %s %d is not a multiple of %d yen"
                        % (deal.number, deal.kind, what, wage, L.MONEY_UNIT))
    units = wage // L.MONEY_UNIT
    if not 0 <= units <= 0xFFFFFFFF:
        raise SyncError("deal %r (%s): %s %d is not a u32 in units" % (deal.number, deal.kind, what, wage))
    return units


def _slot_at(block: bytes, club: int, player: int) -> int:
    """The slot of `player` from his entry in `club`'s squad list; SyncError when he is
    not in it, when the slot holds another id, or when his record is not at `club`."""
    slot = _squad_slot(block, club, player)
    if slot >= L.PLAYER_COUNT or clubs.player_id(block, slot) != player:
        raise SyncError("the squad entry of player %d in club 0x%X names slot %d, which "
                        "holds another player" % (player, club, slot))
    if clubs.player_club(block, slot) != club:
        raise SyncError("player %d is in the squad of club 0x%X, his record at club 0x%X"
                        % (player, club, clubs.player_club(block, slot)))
    return slot


def _arrival_word(block: bytes, m: _Move) -> int:
    """The squad word the moved player gets in the receiving club's list: his record's
    (`clubs.record_word`, high word kept), as the game's own moves write it (F-9); when
    that does not name his slot, the raw word of his entry in the club he leaves."""
    word = clubs.record_word(block, m.slot)
    if word is not None:
        return word
    return next(w for w, pid in clubs.squad_words(block, m.leaves)
                if pid == m.player and w & L.SQUAD_SLOT_MASK == m.slot)


def _on_loan(block: bytes, slot: int) -> bool:
    """The record shows a running loan: +0x13C not `LOAN_END_NONE` (the recipe's
    `has_loan`) or +0x11A marks a loan (bit 0, `L.loan_marked`, F-12)."""
    p = L.player_off(slot)
    return (bytes(block[p + L.PLAYER_LOAN_END:p + L.PLAYER_LOAN_END + L.DATE4_SIZE]) != L.LOAN_END_NONE
            or L.loan_marked(block[p + L.PLAYER_LOAN_FLAG]))


def _moves(master: bytes, a: int, b: int, deal: Deal) -> list[_Move]:
    """The players a sale, loan or swap moves, in the order they are written (a swap:
    A's player, then B's); every field the branch writes checked, every slot read from
    the squad list of the club he leaves. SyncError when a field is None, a player is
    not where the kind says, or his record already shows a running loan (ruling R61 (5))."""
    k = deal.kind
    specs = []      # (player, leaves, joins, wage field, contract field, loan field, rows field)
    if k in (SALE_AB, SWAP):
        specs.append((deal.player, a, b, "wage", "contract_end", None, None))
    if k == LOAN_AB:
        specs.append((deal.player, a, b, None, None, "loan_end", None))
    if k == SALE_BA:
        specs.append((deal.player, b, a, "wage", "contract_end", None, "rows"))
    if k == LOAN_BA:
        specs.append((deal.player, b, a, None, None, "loan_end", "rows"))
    if k == SWAP:
        specs.append((_need(deal, deal.other_player, "other_player"), b, a, "other_wage",
                      "other_contract_end", None, "other_rows"))
    if len({s[0] for s in specs}) != len(specs):
        raise SyncError("deal %r: a swap of player %d with himself" % (deal.number, deal.player))
    moves = []
    for player, leaves, joins, wage, end, loan_end, rows in specs:
        units = None if wage is None else _wage_units(deal, _need(deal, getattr(deal, wage), wage), wage)
        slot = _slot_at(master, leaves, player)
        if _on_loan(master, slot):
            raise SyncError("player %d is on a running loan: no deal moves him" % player)
        moves.append(_Move(
            slot, player, leaves, joins, units,
            None if end is None else _need(deal, getattr(deal, end), end),
            None if loan_end is None else _need(deal, getattr(deal, loan_end), loan_end),
            None if rows is None else _need(deal, getattr(deal, rows), rows)))
    return moves


def _write_move(out: bytearray, m: _Move, date: datetime.date, b: int) -> None:
    """The record writes of one move (`tools\\dlwrite.py do_sell`, `dealwrite.do_buy`)."""
    p = L.player_off(m.slot)
    struct.pack_into("<I", out, p + L.PLAYER_CLUB_FIELD, m.joins)
    struct.pack_into("<I", out, p + L.PLAYER_PREV_CLUB, m.leaves)
    out[p + L.PLAYER_FLAGS] |= L.PLAYER_FLAGS_DEAL
    if m.loan_end is None:
        out[p + L.PLAYER_JOINED:p + L.PLAYER_JOINED + L.DATE4_SIZE] = _date4(date)
        out[p + L.PLAYER_CONTRACT_END:p + L.PLAYER_CONTRACT_END + L.DATE4_SIZE] = _date4(m.contract_end)
        struct.pack_into("<I", out, p + L.PLAYER_WAGE, m.wage_units)
        if m.joins == b:
            out[p + L.PLAYER_DEAL_BYTE] |= L.DEAL_BYTE_SALE
    else:
        out[p + L.PLAYER_LOAN_END:p + L.PLAYER_LOAN_END + L.DATE4_SIZE] = _date4(m.loan_end)
        out[p + L.PLAYER_LOAN_FLAG] = 1
        if m.joins == b:
            out[p + L.PLAYER_DEAL_BYTE] |= L.DEAL_BYTE_LOAN


def _option_side(master: bytes, a: int, b: int, deal: Deal, loan: Deal | None) -> bytearray:
    """The exercise of a buy option in the master (`tools\\dlwrite.py exercise`)."""
    if loan is None or loan.kind not in LOANS or loan.number != deal.of_deal:
        raise SyncError("option %r without its loan" % (deal.number,))
    if loan.player != deal.player:
        raise SyncError("option %r is on player %r, its loan %r on player %r"
                        % (deal.number, deal.player, loan.number, loan.player))
    units = _wage_units(deal, _need(deal, deal.wage, "wage"), "wage")
    end = _need(deal, deal.contract_end, "contract_end")
    owner, borrower = (a, b) if loan.kind == LOAN_AB else (b, a)
    slot = _slot_at(master, borrower, deal.player)
    p = L.player_off(slot)
    if struct.unpack_from("<I", master, p + L.PLAYER_PREV_CLUB)[0] != owner:
        raise SyncError("player %d is not on loan from club 0x%X" % (deal.player, owner))
    if blockmap.date_at(master, p + L.PLAYER_LOAN_END) is None:
        # the recipe's own refusal, "not on loan" (`cmd_exercise`)
        raise SyncError("player %d is not on loan: +0x13C holds no loan end" % deal.player)
    # ruling R76 (M-1): what `_slave_write` checks on its mirror - owner A keeps the loan's
    # rows (`remove` would skip a table without his row), and his status row in A's tables
    # is C2 (`set_status` would overwrite another state)
    _loan_rows_check(master, slot, deal.player, owner == a, "master")
    out = bytearray(master)
    out[p + L.PLAYER_LOAN_END:p + L.PLAYER_LOAN_END + L.DATE4_SIZE] = L.LOAN_END_NONE
    # +0x11A = 1 marks "on loan": the game's own loan return clears it, and the user's
    # contracts screen leaves out a player who still has it (stage 8 sec 4: Morucci)
    out[p + L.PLAYER_LOAN_FLAG] = 0
    out[p + L.PLAYER_JOINED:p + L.PLAYER_JOINED + L.DATE4_SIZE] = _date4(deal.date)
    out[p + L.PLAYER_CONTRACT_END:p + L.PLAYER_CONTRACT_END + L.DATE4_SIZE] = _date4(end)
    struct.pack_into("<I", out, p + L.PLAYER_WAGE, units)
    if owner == a:
        usertables.remove(out, slot, deal.player)                     # A's kept rows, C3
        usertables.budget_add(out, deal.fee)
    else:
        usertables.set_status(out, slot, deal.player, L.STATUS_BOUGHT)   # C2 -> C1, rows stay
        usertables.budget_add(out, -deal.fee)
    return out


def master_side(master: bytes, slave: bytes | None, a: int, b: int, deal: Deal,
                loan: Deal | None = None, *, template: tuple[int, int] | None = None) -> bytearray:
    """The master's write of `deal` between the user club `a` and club `b`: a new block,
    a copy of `master` with the deal written, as `tools\\dlwrite.py` `sell` / `buy` /
    `swap` / `exercise` ran it on the game (sec 4.i, column "Master (A user, B AI)"),
    except the newcomer's own rows (from `deal.rows` / `deal.other_rows`, never a
    template) and the competition entries (`move_entries`, ruling R47).

    - `sale_ab` / `loan_ab`: A's player to B; `sale_ba` / `loan_ba`: B's player to A;
      `swap`: the whole `sale_ab` part of `player`, then the `sale_ba` part of
      `other_player` (ruling R49: the newcomer takes the rows the leaver freed).
      Record: +0xFC the new club, +0x130 the old one, +0x10C |= `PLAYER_FLAGS_DEAL`;
      a sale +0x138 `deal.date`, +0x108 its contract end, +0x12C its wage // unit, into B
      +0x117 |= `DEAL_BYTE_SALE`; a loan +0x13C `deal.loan_end`, +0x11A = 1, into B
      +0x117 |= `DEAL_BYTE_LOAN`. His entries moved to the new club's (`club_entries`
      of the receiving club, the deal's players left out, read before any write). The
      player leaves the old club's squad list for the new one's (lowest free shirt), with
      his record's squad word, high word kept (`_arrival_word`, F-9);
      the team sheets of the clubs whose list changed, and A's user formation, are
      remapped. A's user tables: `usertables.remove` (sale into B), `loan_out` (loan
      into B), `add` with `STATUS_BOUGHT` / `STATUS_LOAN_IN` (into A; `template`, or
      when None `usertables.template_of(master, a, the deal's players)`: ruling R58).
      Budget: + `deal.fee` for A -> B, - `deal.fee` for B -> A and a swap.
    - `option` (`loan` = its loan, `loan_of`): +0x13C `LOAN_END_NONE`, +0x11A = 0,
      +0x138 date, +0x108 `deal.contract_end`, +0x12C wage; club, +0x130, entries and
      lists unchanged. Owner A: `usertables.remove`, budget + fee; owner B:
      `usertables.set_status` C1, A's rows kept, budget - fee.

    `slave` is never read: it keeps the plan's call shape (ruling R61 (2)). Returns the
    block only; the market row `usertables.add` may overwrite (R48) is not returned
    (R61 (4)). No window is checked (R51; the deal carries its own `loan_end`).

    Fail closed, `master` never changed and nothing returned: SyncError when a term is
    set ("terms": no term has a write recipe), `deal.date` is not the master's date
    (R61 (3)), the master's user club is not `a`, a field the branch writes is None, a
    player is not where the kind says (record club and squad list), a moving player's
    record already shows a running loan (R61 (5)), an option has not its loan or its
    player is not on that loan, an option's loan has not its rows in A's tables (owner A:
    the kept rows; both owners: the status row C2; ruling R76, M-1), a wage or the fee is
    not a whole number of `MONEY_UNIT` (R76, M-8), `club_entries` cannot tell a receiving club's entries,
    and whatever `squads` and `usertables` raise (a full or duplicate squad, a missing
    or doubled row, `table_full …`, `newcomer_has_rows …`), their messages unchanged; a
    team-sheet remap that cannot place the newcomers (ruling R6)."""
    check_size(master, "master block")
    if deal.kind not in KINDS:
        raise SyncError("unknown deal kind %r" % (deal.kind,))
    if terms_of(deal):
        raise SyncError("terms")
    if a == b:
        raise SyncError("club A and club B are the same club 0x%X" % a)
    if blockmap.user_club_token(master) != a:
        raise SyncError("the master's user club is 0x%X, not club A 0x%X"
                        % (blockmap.user_club_token(master), a))
    today = blockmap.current_date(master)
    if today is None or deal.date != today:
        raise SyncError("deal %r is dated %s, the master is at %s" % (deal.number, deal.date, today))
    if not _is_int(deal.fee):
        raise SyncError("deal %r: fee %r is not a whole amount" % (deal.number, deal.fee))
    if deal.kind == OPTION:
        return _option_side(master, a, b, deal, loan)
    # every read that can refuse comes before the first byte is written
    moves = _moves(master, a, b, deal)
    moving = _moving(deal)
    entries = [club_entries(master, m.joins, moving) for m in moves]
    words = [_arrival_word(master, m) for m in moves]
    if template is None and any(m.rows is not None for m in moves):
        template = usertables.template_of(master, a, moving)
    sheets = {a: (squads.sheet_list_off(master, a), squads.sheet_list_off(master, None)),
              b: (squads.sheet_list_off(master, b),)}
    old = {club: clubs.squad(master, club) for club in (a, b)}
    out = bytearray(master)
    for m, codes, word in zip(moves, entries, words):
        _write_move(out, m, deal.date, b)
        move_entries(out, m.slot, codes)
        squads.club_remove(out, m.leaves, m.player)
        squads.club_add(out, m.joins, word, m.player)
        if m.joins == b:
            (usertables.remove if m.loan_end is None else usertables.loan_out)(out, m.slot, m.player)
        else:
            status = L.STATUS_BOUGHT if m.loan_end is None else L.STATUS_LOAN_IN
            usertables.add(out, m.slot, m.player, m.rows, status, deal.date, a, template)
    usertables.budget_add(out, deal.fee if deal.kind in (SALE_AB, LOAN_AB) else -deal.fee)
    for club in (a, b):
        new = clubs.squad(out, club)
        if new == old[club]:
            continue
        for off in sheets[club]:
            if not squads.remap(out, off, old[club], new):
                raise SyncError("team sheet list 0x%X of club 0x%X: the newcomers cannot be "
                                "placed (the kept players are not a prefix of the new list)"
                                % (off, club))
    return out


# -- the slave side of a deal (Task 13) -------------------------------------------------

@dataclasses.dataclass(frozen=True)
class _SlaveWrite:
    """The user-table writes of one deal in the slave (club B's user side): `leaver`
    leaves B (`remove`, or `loan_out` when `loaned`); `newcomer` arrives at B (`add` with
    `status` and `rows`); `option` the status change (owner A) or the kept rows reset
    (owner B) of an exercised option; `budget` the yen added to B's budget."""
    deal: Deal
    leaver: tuple[int, int] | None = None
    loaned: bool = False
    newcomer: tuple[int, int] | None = None
    status: int | None = None
    rows: usertables.OwnRows | None = None
    option: tuple[str, tuple[int, int]] | None = None
    budget: int = 0


def _user_side_ranges(block: bytes) -> list[tuple[int, int]]:
    """The slave's user side that `slave_side` reads and writes: the `USER_TABLES` ranges,
    the budget, the user formation's squad-index list and role bytes (to the entry end)."""
    lst = squads.sheet_list_off(block, None)
    entry = lst - L.SHEET_LIST_REL
    return ([(s, s + stride * n) for s, stride, n, _ in L.USER_TABLES]
            + [(L.BUDGET_OFF, L.BUDGET_OFF + 4), (lst, entry + L.SHEET_STRIDE)])


def _status_rows(block: bytes, slot: int, player: int) -> list[int]:
    """The status bytes of the status rows keyed (slot, player): `usertables.status_of`,
    its one key rule (the bare slot or his record word, F-10)."""
    return usertables.status_of(block, slot, player)


class NotInMaster(SyncError):
    """Ruling R76 (A-I-1): the master's world (the delivered block) does not hold the write of
    deal `number` - the player is not at his new club, or an option's record does not show
    the exercise as `master_side` writes it. The step's named stop `deal_not_in_master`."""

    def __init__(self, number: int, detail: str):
        super().__init__(detail)
        self.number = number


def _delivered_at(out: bytes, slot: int, player: int, club: int, deal: Deal) -> None:
    """`NotInMaster` unless the record of `slot` in the delivered block holds `player` at
    `club`."""
    found, at = clubs.player_id(out, slot), clubs.player_club(out, slot)
    if (found, at) != (player, club):
        raise NotInMaster(deal.number, "slot %d of the delivered block holds player %d at club 0x%X, "
                                       "expected %d at club 0x%X" % (slot, found, at, player, club))


def _exercised_in(out: bytes, slot: int, deal: Deal, units: int, end: datetime.date) -> None:
    """`NotInMaster` unless the record of `slot` in the delivered block shows the exercise of
    the option `deal` as `_option_side` writes it: +0x11A 0, +0x13C `LOAN_END_NONE`, +0x108
    `end`, +0x12C `units`, +0x138 `deal.date` (ruling R76, A-I-1)."""
    p = L.player_off(slot)
    for name, off, want in (("+0x11A", L.PLAYER_LOAN_FLAG, b"\x00"),
                            ("+0x13C", L.PLAYER_LOAN_END, L.LOAN_END_NONE),
                            ("+0x108", L.PLAYER_CONTRACT_END, _date4(end)),
                            ("+0x12C", L.PLAYER_WAGE, struct.pack("<I", units)),
                            ("+0x138", L.PLAYER_JOINED, _date4(deal.date))):
        if bytes(out[p + off:p + off + len(want)]) != want:
            raise NotInMaster(deal.number, "option %r: the delivered block's %s of player %d is %s, "
                                           "the exercise writes %s" % (deal.number, name, deal.player,
                                                                       bytes(out[p + off:p + off + len(want)]).hex(),
                                                                       want.hex()))


def _loan_rows_check(block: bytes, slot: int, player: int, kept: bool, world: str) -> None:
    """SyncError unless the user tables of `block` (the `world`'s) hold the loan of `player`
    as the exercise of its option expects: with `kept` (the user club is the loan's owner,
    `loan_out`) one row in every fill table, in the short table and in the status table;
    and his status row C2."""
    if kept:
        held = usertables.rows_of(block, slot, player)
        for start, _, _, rule in L.USER_TABLES:
            if rule in ("fill", "short", "status") and start not in held:
                raise SyncError("player %d (slot %d) has no kept row in table 0x%X of the %s"
                                % (player, slot, start, world))
    status = _status_rows(block, slot, player)
    if status != [L.STATUS_LOAN_IN]:
        raise SyncError("player %d (slot %d): status %s in the %s, not 0x%X"
                        % (player, slot, " ".join("0x%X" % s for s in status) or "none", world,
                           L.STATUS_LOAN_IN))


def _not_on_loan(slave_before: bytes, slot: int, player: int) -> None:
    if _on_loan(slave_before, slot):
        raise SyncError("player %d is on a running loan in the slave: no deal moves him" % player)


def _slave_write(out: bytes, slave_before: bytes, a: int, b: int, deal: Deal,
                 all_deals: Sequence[Deal]) -> _SlaveWrite:
    """The checked writes of one deal in the slave; every read that can refuse is here.
    A player's slot from the squad list of the club he leaves in `slave_before`. The
    delivered block not holding the deal's write raises `NotInMaster`."""
    k = deal.kind
    if k == OPTION:
        loan = loan_of(deal, all_deals)
        if loan.player != deal.player:
            raise SyncError("option %r is on player %r, its loan %r on player %r"
                            % (deal.number, deal.player, loan.number, loan.player))
        units = _wage_units(deal, _need(deal, deal.wage, "wage"), "wage")
        end = _need(deal, deal.contract_end, "contract_end")
        owner, borrower = (a, b) if loan.kind == LOAN_AB else (b, a)
        slot = _slot_at(slave_before, borrower, deal.player)
        p = L.player_off(slot)
        if struct.unpack_from("<I", slave_before, p + L.PLAYER_PREV_CLUB)[0] != owner:
            raise SyncError("player %d is not on loan from club 0x%X" % (deal.player, owner))
        if blockmap.date_at(slave_before, p + L.PLAYER_LOAN_END) is None:
            raise SyncError("player %d is not on loan: +0x13C holds no loan end" % deal.player)
        _delivered_at(out, slot, deal.player, borrower, deal)
        _exercised_in(out, slot, deal, units, end)
        # owner B: the rows B kept for the loan (`loan_out`); both owners: the status row C2
        _loan_rows_check(slave_before, slot, deal.player, owner == b, "slave")
        if owner == a:
            return _SlaveWrite(deal, option=("set_status", (slot, deal.player)), budget=-deal.fee)
        return _SlaveWrite(deal, option=("remove", (slot, deal.player)), budget=deal.fee)
    newcomer = deal.player if k in (SALE_AB, LOAN_AB, SWAP) else None
    leaver = (_need(deal, deal.other_player, "other_player") if k == SWAP
              else deal.player if k in (SALE_BA, LOAN_BA) else None)
    if newcomer is not None and newcomer == leaver:
        raise SyncError("deal %r: a swap of player %d with himself" % (deal.number, deal.player))
    rows = None if newcomer is None else _need(deal, deal.rows, "rows")
    write = {"deal": deal, "budget": -deal.fee if k in (SALE_AB, LOAN_AB) else deal.fee}
    if leaver is not None:
        slot = _slot_at(slave_before, b, leaver)
        _not_on_loan(slave_before, slot, leaver)
        _delivered_at(out, slot, leaver, a, deal)
        write.update(leaver=(slot, leaver), loaned=k == LOAN_BA)
    if newcomer is not None:
        slot = _slot_at(slave_before, a, newcomer)
        _not_on_loan(slave_before, slot, newcomer)
        _delivered_at(out, slot, newcomer, b, deal)
        write.update(newcomer=(slot, newcomer), rows=rows,
                     status=L.STATUS_LOAN_IN if k == LOAN_AB else L.STATUS_BOUGHT)
    return _SlaveWrite(**write)


def slave_side(out: bytearray, slave_before: bytes, a: int, b: int, pending: Sequence[Deal],
               all_deals: Sequence[Deal] = (), *, template: tuple[int, int] | None = None
               ) -> list[gate.Finding]:
    """Club B's user side of the deals `pending` in the slave's block `out`; mutates `out`.

    `out` is the slave's block after the loop transplant (`transplant.loop_slave`): the
    master's world, which already holds the deals (B's squad and records), with the
    slave's user side. `slave_before` is the slave's own block before the step: B's
    squad, rows, statuses and budget are read there, never guessed from the lists
    (`tools\\dlwrite.py slave` guessed) and never from the moved player's record in
    `out` (stage 18 sec 3.1 step 8, sec 3.3: after the record copy an exercised loan
    shows no loan). `pending`: the deals the step delivers (state `master_written`, not
    judged here), written in deal-number order; `all_deals`: where an option's loan is
    found (`loan_of`). Returns one note `deal_received` (number, kind, player) per deal,
    in number order; the market row `usertables.add` may overwrite is not returned
    (ruling R63 (6)).

    Writes, B's user side only (no player record, no competition entry - R47 -, no squad
    list): every leaver first (deal-number order; `usertables.remove` for a sale and the
    B side of a swap, `loan_out` for `loan_ba`), with each option's write (owner A:
    `set_status` C1; owner B: `remove` of the rows B kept for the loan), then every
    newcomer (`usertables.add`, C1, C2 for `loan_ab`, his `deal.rows`, `deal.date`, the
    `template` or when None `usertables.template_of(slave_before, b, every moving
    player)`: rulings R49, R58, R37); one `budget_add` per deal (`sale_ab` / `loan_ab` and
    an owner-A option - fee, the others + fee, a swap's fee signed); then one remap of
    the user formation from B's squad in `slave_before` to B's squad in `out`.

    Fail closed, `out` unchanged (the writes go to a copy, put back at the end): SyncError
    when a deal has an unknown kind or a term ("terms"), `a == b`, the user club of
    `slave_before` or of `out` is not `b`, a deal is not dated the slave's date (R63 (5)),
    a fee is not a whole amount, a field the branch reads is None or of the wrong type
    (`rows` of a newcomer into B, `other_player` of a swap), a swap moves a player with
    himself, an option's loan is absent or on another player, a player is in two deals,
    `out`'s user side (user tables, budget, user formation) is not the slave's, a
    player is not in the squad list of the club he leaves in `slave_before` (or his
    record there is not at that club), his record in `out` is not his at the receiving
    club (the borrower for an option) or an option's record in `out` does not show the
    exercise as `master_side` writes it (+0x11A 0, +0x13C none, +0x108, +0x12C, +0x138) -
    these two as `NotInMaster`, the master's world does not hold the deal's write (ruling
    R76, A-I-1) -, a moving player's record in `slave_before` shows a
    running loan (R61 (5)), an option's record in `slave_before` is not on a loan from
    its owner, the option's status row in `slave_before` is not C2, an owner-B option has
    not B's kept rows, B's squad in `out` is not `slave_before`'s less the leavers plus
    the newcomers, the user formation remap returns False (R6); and whatever `usertables`
    and `squads` raise (`table_full …`, `newcomer_has_rows …`, a missing or doubled row),
    their messages unchanged."""
    check_size(out, "out")
    check_size(slave_before, "slave block")
    todo = sorted(pending, key=lambda d: d.number)
    for d in todo:
        if d.kind not in KINDS:
            raise SyncError("unknown deal kind %r" % (d.kind,))
        if terms_of(d):
            raise SyncError("terms")
    if a == b:
        raise SyncError("club A and club B are the same club 0x%X" % a)
    for what, block in (("the slave's", slave_before), ("the delivered block's", out)):
        if blockmap.user_club_token(block) != b:
            raise SyncError("%s user club is 0x%X, not club B 0x%X" % (what, blockmap.user_club_token(block), b))
    today = blockmap.current_date(slave_before)
    for d in todo:
        if today is None or d.date != today:
            raise SyncError("deal %r is dated %s, the slave is at %s" % (d.number, d.date, today))
        if not _is_int(d.fee):
            raise SyncError("deal %r: fee %r is not a whole amount" % (d.number, d.fee))
    if len({d.number for d in todo}) != len(todo):
        raise SyncError("deal numbers %s are not unique" % [d.number for d in todo])
    for lo, hi in _user_side_ranges(slave_before):
        if out[lo:hi] != slave_before[lo:hi]:
            raise SyncError("the delivered block's user side differs from the slave's at 0x%X" % lo)
    # every read that can refuse comes before the first byte is written
    writes = [_slave_write(out, slave_before, a, b, d, all_deals) for d in todo]
    seen = set()
    for w in writes:
        for player in {p for _, p in filter(None, (w.leaver, w.newcomer, w.option and w.option[1]))}:
            if player in seen:
                raise SyncError("deal %r: player %d is in another deal too" % (w.deal.number, player))
            seen.add(player)
    old, new = clubs.squad(slave_before, b), clubs.squad(out, b)
    leavers = {w.leaver[1] for w in writes if w.leaver}
    newcomers = {w.newcomer[1] for w in writes if w.newcomer}
    if {p for _, p in new} != ({p for _, p in old} - leavers) | newcomers:
        raise SyncError("club B's squad in the delivered block is not the slave's less %s plus %s"
                        % (sorted(leavers), sorted(newcomers)))
    if template is None and newcomers:
        template = usertables.template_of(slave_before, b, frozenset().union(*(_moving(d) for d in todo)))
    lst = squads.sheet_list_off(out, None)
    work = bytearray(out)
    for w in writes:                    # the leavers and the options first (ruling R49)
        if w.leaver:
            (usertables.loan_out if w.loaned else usertables.remove)(work, *w.leaver)
        if w.option:
            op, (slot, player) = w.option
            if op == "set_status":
                usertables.set_status(work, slot, player, L.STATUS_BOUGHT)
            else:
                usertables.remove(work, slot, player)
    for w in writes:                    # then the newcomers, into the freed rows
        if w.newcomer:
            usertables.add(work, *w.newcomer, w.rows, w.status, w.deal.date, b, template)
    for w in writes:
        usertables.budget_add(work, w.budget)
    if new != old and not squads.remap(work, lst, old, new):
        raise SyncError("the user formation 0x%X: the newcomers cannot be placed (the kept "
                        "players are not a prefix of B's new list)" % lst)
    out[:] = work
    return [gate.Finding("deal_received", gate.NOTE, (w.deal.number, w.deal.kind, w.deal.player))
            for w in writes]


# -- the deal states (Task 14) -----------------------------------------------------------
# Pure, read only: no helper mutates its inputs; a new `Deal` comes from
# `dataclasses.replace`, the tuple keeps the deals' order.

BUSY_STATES = ("new", "master_written")       # ruling R51: the states that make the pair busy


def busy(all_deals: Sequence[Deal]) -> bool:
    """A deal in `new` or `master_written` (ruling R51; `done`, `ended`, `exercised`
    never count). The deal part of `pair_busy`; the pending write and the blocked pair
    are the caller's."""
    return any(d.state in BUSY_STATES for d in all_deals)


def _by_number(all_deals: Sequence[Deal], state: str) -> list[Deal]:
    return sorted((d for d in all_deals if d.state == state), key=lambda d: d.number)


def with_master_written(all_deals: Sequence[Deal], master_version: int | None,
                        master_digest: str | None = None) -> tuple[Deal, ...]:
    """The deals with the lowest-numbered `new` one in `master_written`, its
    `master_version` and (ruling R68) `master_digest` set: the deal the master's step
    writes (`steps.master_step`). Ruling R39 at a verified write (the pending's version and
    digest); the hand-over to a chained slave step passes None. SyncError when no deal is
    `new`."""
    new = _by_number(all_deals, "new")
    if not new:
        raise SyncError("no new deal to mark written in the master")
    first = new[0]
    return tuple(dataclasses.replace(d, state="master_written", master_version=master_version,
                                     master_digest=master_digest) if d is first else d
                 for d in all_deals)


def with_delivered(all_deals: Sequence[Deal], slave_version: int | None) -> tuple[Deal, ...]:
    """The deals with every `master_written` one `done` with `slave_version` (ruling R39:
    the slave's step delivers them all), and the loan of each `option` among them
    `exercised`. SyncError, never a guess, when such an option's loan is absent, not
    unique, not a loan (`loan_of`) or not `done`."""
    written = {d.number for d in all_deals if d.state == "master_written"}
    exercised = set()
    for d in all_deals:
        if d.number in written and d.kind == OPTION:
            loan = loan_of(d, all_deals)
            if loan.state != "done":
                raise SyncError("the loan %r of option %r is %s, not done" % (loan.number, d.number, loan.state))
            exercised.add(loan.number)
    out = []
    for d in all_deals:
        if d.number in written:
            d = dataclasses.replace(d, state="done", slave_version=slave_version)
        elif d.number in exercised:
            d = dataclasses.replace(d, state="exercised")
        out.append(d)
    return tuple(out)


def with_ended(all_deals: Sequence[Deal], master: bytes, slave: bytes) -> tuple[Deal, ...]:
    """The deals with every `done` loan whose `loan_state` is "ended" in `ended` (ruling
    R39, at a verified check); a loan whose `loan_state` raises stays as it is."""
    out = []
    for d in all_deals:
        if d.state == "done" and d.kind in LOANS:
            try:
                if loan_state(master, slave, d) == "ended":
                    d = dataclasses.replace(d, state="ended")
            except SyncError:
                pass
        out.append(d)
    return tuple(out)


OPTION_DUE_DAYS = 30            # plan L603: the warning shows 30 days before the loan's end


def option_due(all_deals: Sequence[Deal], today: datetime.date) -> list[tuple[int, int, datetime.date]]:
    """(number, player, loan end) of every `done` loan with `option_fee` set whose end is
    0 to `OPTION_DUE_DAYS` days after `today`, in number order; a loan whose option deal
    is already recorded (any state) is left out (R71 (3))."""
    recorded = {d.of_deal for d in all_deals if d.kind == OPTION}
    out = []
    for d in sorted(all_deals, key=lambda d: d.number):
        if (d.state == "done" and d.kind in LOANS and d.option_fee is not None and d.number not in recorded
                and d.loan_end is not None and 0 <= (d.loan_end - today).days <= OPTION_DUE_DAYS):
            out.append((d.number, d.player, d.loan_end))
    return out


def on_loan(block: bytes, club: int, player: int) -> bool:
    """`player`'s record shows a running loan (`_on_loan`, the rule `master_side` refuses
    by: +0x13C not `LOAN_END_NONE` or +0x11A bit 0), his slot from `club`'s squad list. Read
    only; SyncError, never a guess, when he is not in that list or the slot's record is
    not his at `club` (`_slot_at`)."""
    check_size(block)
    return _on_loan(block, _slot_at(block, club, player))


def _back_home(block: bytes, owner: int, borrower: int, player: int) -> bool:
    """The record of `player` (his slot from `owner`'s squad list, else `borrower`'s)
    is at `owner` with +0x13C `LOAN_END_NONE` and +0x11A bit 0 clear (`L.loan_cleared`,
    F-12). False when he is in neither list or the slot holds another player."""
    for club in (owner, borrower):
        slot = next((s for s, pid in clubs.squad(block, club) if pid == player), None)
        if slot is None:
            continue
        if slot >= L.PLAYER_COUNT or clubs.player_id(block, slot) != player:
            return False
        p = L.player_off(slot)
        return (clubs.player_club(block, slot) == owner
                and bytes(block[p + L.PLAYER_LOAN_END:p + L.PLAYER_LOAN_END + L.DATE4_SIZE]) == L.LOAN_END_NONE
                and L.loan_cleared(block[p + L.PLAYER_LOAN_FLAG]))
    return False


def loan_state(master: bytes, slave: bytes, deal: Deal) -> str:
    """The state of the loan `deal` (`loan_ab` / `loan_ba`) in the two worlds (plan L602;
    read only): "running" while either world's date is on or before `loan_end`; with both
    dates later, "ended" when the player's record in both blocks is at the owner (A for
    `loan_ab`, B for `loan_ba`), +0x13C `LOAN_END_NONE` and +0x11A bit 0 clear, else "not_ended". His
    slot from the owner's squad list, else the borrower's, in each block; in neither, or
    a slot holding another player: "not_ended". A is the master's user club, B the
    slave's. SyncError when `deal` is not a loan, has no `loan_end`, or a block has no
    valid date."""
    if deal.kind not in LOANS:
        raise SyncError("deal %r is a %s, not a loan" % (deal.number, deal.kind))
    if not isinstance(deal.loan_end, datetime.date):
        raise SyncError("loan %r has no end" % (deal.number,))
    check_size(master, "master block")
    check_size(slave, "slave block")
    dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
    if dm is None or ds is None:
        raise SyncError("the %s block has no valid date" % ("master" if dm is None else "slave"))
    if dm <= deal.loan_end or ds <= deal.loan_end:
        return "running"
    a, b = blockmap.user_club_token(master), blockmap.user_club_token(slave)
    owner, borrower = (a, b) if deal.kind == LOAN_AB else (b, a)
    if all(_back_home(block, owner, borrower, deal.player) for block in (master, slave)):
        return "ended"
    return "not_ended"
