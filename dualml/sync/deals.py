"""Deals between the two user clubs: the model, the function of a deal, its dates,
the competition entries of a receiving club, and the reasons a deal is refused.

Pure: nothing here opens a file, a process or a window, and no function mutates
its inputs except the documented `out` of `move_entries`. What cannot be decided safely raises `SyncError`; a refusal is a stable
English code (its Italian text is Task 14's). The writes of a deal are Tasks 12-13:
`master_side` (the master's write) and `move_entries` here.

Money is in yen. A deal maps to one function (`FUNCTIONS`), the unit of the
switches in `proven`; the offer fields besides fee, wage and years are `TERMS`.
"""
import collections
import dataclasses
import datetime
import struct
from typing import Collection, Sequence

from dualml import blockmap
from dualml.sync import SyncError, check_size, clubs, layout as L, overlay, squads, usertables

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
    verification by Task 14, None until then)."""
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
    full = kept = False
    for block, club, newcomer, leaver in arrivals:
        if leaver is not None:
            block = bytearray(block)
            usertables.remove(block, *leaver)
        full = full or bool(usertables.missing_tables(block, club))
        kept = kept or bool(usertables.rows_of(block, *newcomer))
    return ["table_full"] * full + ["newcomer_has_rows"] * kept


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
    """`wage // MONEY_UNIT`, as `dlwrite` writes +0x12C; SyncError outside a u32."""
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


def _on_loan(block: bytes, slot: int) -> bool:
    """The record shows a running loan: +0x13C not `LOAN_END_NONE` (the recipe's
    `has_loan`) or +0x11A = 1."""
    p = L.player_off(slot)
    return (bytes(block[p + L.PLAYER_LOAN_END:p + L.PLAYER_LOAN_END + L.DATE4_SIZE]) != L.LOAN_END_NONE
            or block[p + L.PLAYER_LOAN_FLAG] == 1)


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
      player leaves the old club's squad list for the new one's (lowest free shirt);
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
    player is not on that loan, `club_entries` cannot tell a receiving club's entries,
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
    if template is None and any(m.rows is not None for m in moves):
        template = usertables.template_of(master, a, moving)
    sheets = {a: (squads.sheet_list_off(master, a), squads.sheet_list_off(master, None)),
              b: (squads.sheet_list_off(master, b),)}
    old = {club: clubs.squad(master, club) for club in (a, b)}
    out = bytearray(master)
    for m, codes in zip(moves, entries):
        _write_move(out, m, deal.date, b)
        move_entries(out, m.slot, codes)
        squads.club_remove(out, m.leaves, m.player)
        squads.club_add(out, m.joins, m.slot, m.player)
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
