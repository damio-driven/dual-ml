"""Classification of every report channel of the sync recipes: note, ask or stop.

A note is only told; an ask needs the user's yes before the write; a stop forbids
the write. Every channel of `transplant.LoopResult` and `returnb.ReturnResult` is
classified here (integration plan, Task 4 table); a channel with nothing to report
gives no finding. Inputs are never mutated.
"""
import datetime
import struct
from collections.abc import Iterable
from dataclasses import dataclass

from dualml import blockmap
from dualml.sync import SyncError, bmatches, clubs, layout as L, matches, overlay
from dualml.sync.returnb import ReturnResult
from dualml.sync.transplant import LoopResult

NOTE, ASK, STOP = "note", "ask", "stop"
GO = "go"


@dataclass(frozen=True)
class Finding:
    """One classified report: `code` names it, `data` carries its values."""
    code: str
    kind: str                         # NOTE, ASK or STOP
    data: tuple = ()

    def __post_init__(self):
        if self.kind not in (NOTE, ASK, STOP):
            raise ValueError("unknown finding kind %r" % (self.kind,))


@dataclass(frozen=True)
class Verdict:
    """STOP when any finding is a stop, else ASK when any is an ask, else GO."""
    kind: str
    findings: tuple[Finding, ...]


def verdict(findings: Iterable[Finding]) -> Verdict:
    findings = tuple(findings)
    kinds = {f.kind for f in findings}
    kind = STOP if STOP in kinds else ASK if ASK in kinds else GO
    return Verdict(kind, findings)


def sync_error(e: SyncError) -> Finding:
    """A recipe that raised: a stop with the English detail. T14: a refusal that carries its own
    named `code` and `data` (`transplant.SeasonRefused`) is that stop instead."""
    code = getattr(e, "code", None)
    if isinstance(code, str):
        return Finding(code, STOP, tuple(getattr(e, "data", ())))
    return Finding("sync_error", STOP, (str(e),))


# `check_loop`'s stop for a loop out of a transfer deadline day (`LoopResult.needs_timestate`)
TIMESTATE_ERROR = sync_error(SyncError("the jump leaves a transfer deadline day: it needs "
                                       "TIMESTATE, which is never written"))


def moved_players(master: bytes, slave: bytes, b: int) -> list[Finding]:
    """Pre-check before a return or a loop (F2): club B's slots whose club field differs.

    A slot whose club field is B in either world and another club in the other one
    is a deal of B with an AI club or an AI move on B, not handled (sec 4.f step 8,
    sec 4.h): one stop `moved_player` (slot, player id, club in the master, club in
    the slave) per slot, the id as the slave has it.
    No longer called by `steps`, which classify club B's squads with
    `aimoves.classify` (the master AI's moves are undone there); kept with its text.
    """
    found = []
    for slot in clubs.club_player_slots(slave, master, b):
        in_master, in_slave = clubs.player_club(master, slot), clubs.player_club(slave, slot)
        if in_master != in_slave:
            found.append(Finding("moved_player", STOP,
                                 (slot, clubs.player_id(slave, slot), in_master, in_slave)))
    return found


def lost_b_fixtures(slave: bytes, out: bytes, b: int) -> tuple[matches.Detail, ...]:
    """Club B's unplayed matches of the slave whose record of the same number in `out`
    is missing or holds other clubs (the slave's records, in (date, number) order)."""
    lost = []
    for x in matches.club_details(slave, b):
        if x.played:
            continue
        y = matches.detail(out, x.number)
        if y is None or (y.home, y.away) != (x.home, x.away):
            lost.append(x)
    return tuple(lost)


def _friendly(slave: bytes, number: int) -> matches.Detail | None:
    """The slave's record of `number` when it is a friendly, else None."""
    d = matches.detail(slave, number)
    return d if d is not None and d.comp == L.FRIENDLY else None


def _goals(block: bytes, d: matches.Detail) -> tuple[int, int]:
    """(home, away) goals of a played record: regular time plus extra time, the
    shoot-out not counted (sec 2.3)."""
    return (d.home_goals + block[d.off + L.DETAIL_HOME_EXTRA_GOALS],
            d.away_goals + block[d.off + L.DETAIL_AWAY_EXTRA_GOALS])


def check_return(master: bytes, slave: bytes, a: int, b: int, r: ReturnResult) -> list[Finding]:
    """Findings of a return (`returnb.return_b`) of the pair (master A, slave B).

    `r.matches` and `r.skipped` carry the master's numbers. A returned match is
    read in the slave's record it came from (`bmatches.slave_world`, as the
    return): note `match_returned` (number, date, home token, away token, home
    goals, away goals). A skipped match's competition is read in the slave (a
    same-league reorder keeps the record heads).
    May raise SyncError.
    """
    found = []
    source = bmatches.slave_world(master, slave, a, b)[0] if r.matches else b""
    for number in r.matches:
        d = matches.detail(source, number)
        if d is None or not d.played:
            raise SyncError("returned match %d is not a played record in the slave" % number)
        if a in (d.home, d.away):
            found.append(Finding("clash_in_slave", STOP, (number,)))    # played in the master only
        else:
            found.append(Finding("match_returned", NOTE,
                                 (number, d.date, d.home, d.away, *_goals(source, d))))
    if r.overwritten:
        found.append(Finding("master_played_b", STOP, tuple(o.number for o in r.overwritten)))
    if r.recomputed:
        found.append(Finding("table_recomputed", NOTE, r.recomputed))
    if r.players_copied:
        found.append(Finding("players_returned", NOTE))
    if r.cup_placements > 0:
        found.append(Finding("cup_placed", NOTE, (r.cup_placements,)))
    others = []
    for number in r.skipped:
        if _friendly(slave, number) is not None:
            found.append(Finding("friendly_stays", NOTE, (number,)))    # never sent to the master
        else:
            others.append(number)
    if others:
        found.append(Finding("match_not_returned", STOP, tuple(others)))
    if r.cup_not_placed:
        found.append(Finding("cup_not_placed", STOP, r.cup_not_placed))
    return found


def check_place(placed: tuple[int, ...], not_placed: tuple[int, ...]) -> list[Finding]:
    """Findings of `returnb.place_cup_winners` (placed: one entry per side written)."""
    found = []
    if placed:
        found.append(Finding("cup_placed", NOTE, (len(placed),)))
    if not_placed:
        found.append(Finding("cup_not_placed", STOP, tuple(not_placed)))
    return found


def lived_day_crossed(start: datetime.date, end: datetime.date) -> datetime.date | None:
    """The first day `start <= day < end` that is a period's last day or the season's last
    day (a day the slave must live, never jump), or None."""
    lived = set(L.PERIOD_LAST_DAYS) | {L.SEASON_LAST_DAY}
    day = start
    while day < end:
        if (day.month, day.day) in lived:
            return day
        day += datetime.timedelta(days=1)
    return None


def _check_jump(master: bytes, slave: bytes, days: int) -> list[Finding]:
    start, end = blockmap.current_date(slave), blockmap.current_date(master)
    if start is None or end is None:
        raise SyncError("a block has no valid date (master %s, slave %s)" % (end, start))
    crossed = lived_day_crossed(start, end)
    if crossed is None and start < end and (end.month, end.day) == (6, 28):
        # T12 review S6: 28/06 acts on ARRIVAL (the sacked bit shows when the world reaches it),
        # so a jump that ends there skips the slave's own arrival; the other period days act on
        # departure, where `lived_day_crossed` already counts them
        crossed = end
    if crossed is not None:
        return [Finding("jump_across", STOP, (crossed,))]
    return [Finding("jump", ASK, (days, start, end)), Finding("jump_losses", NOTE, (days,))]


# The bytes of SQUAD_PARTS_REL outside the per-entry arrays (the squad list, the shirt
# numbers) and the count byte: compared byte for byte by `_b_squad_by_ids`
_SQUAD_REST_REL = ((L.SQUAD_PARTS_REL[1][0], L.SHIRTS_REL),                    # +0x294-+0x29A
                   (L.SHIRTS_REL + 2 * L.SQUAD_MAX, L.SQUAD_PARTS_REL[1][1]))   # +0x2EA-+0x2EC


def _entries(block: bytes, b: int, explained: frozenset[int]) -> list[tuple[int, int, int]]:
    """(raw first u32, id, shirt) of B's counted squad entries, in list order, less the
    explained players'."""
    shirts = struct.unpack_from("<%dH" % L.SQUAD_MAX, block, L.club_off(b) + L.SHIRTS_REL)
    return [(word, pid, shirts[i]) for i, (word, pid) in enumerate(clubs.squad_words(block, b))
            if pid not in explained]


def _b_squad_by_ids(master: bytes, slave: bytes, b: int, explained: frozenset[int]) -> bool | None:
    """None when no explained player changes club B's squad (no leaver, no newcomer);
    else whether B's squad parts agree by player id (rulings R63 (1), R66 (1)): the
    master's B ids are the slave's less the explained leavers plus the explained
    newcomers; the count byte is the slave's less the leavers plus the newcomers; every
    player outside `explained` has the same entry word, the same shirt and the same
    order among them in both; the squad-part bytes outside the per-entry arrays are
    equal."""
    in_master = {pid for _, pid in clubs.squad(master, b)}
    in_slave = {pid for _, pid in clubs.squad(slave, b)}
    leavers = (in_slave - in_master) & explained
    newcomers = (in_master - in_slave) & explained
    if not leavers and not newcomers:
        return None
    if in_master != (in_slave - leavers) | newcomers:
        return False
    if clubs.squad_count(master, b) != clubs.squad_count(slave, b) - len(leavers) + len(newcomers):
        return False
    if _entries(master, b, explained) != _entries(slave, b, explained):
        return False
    base = L.club_off(b)
    return all(master[base + lo:base + hi] == slave[base + lo:base + hi] for lo, hi in _SQUAD_REST_REL)


def _loan_owner(block: bytes, slot: int, a: int, b: int, between: bool = False) -> int | None:
    """The owner club of the loan the record of `slot` holds, when it is one of the two
    loans the gate compares: a player club B has loaned out (owner +0x130 B, at another
    club; ruling R66 (2)) or a player of club B on loan from club A (owner A, at B;
    ruling R67 (1)); a loan = +0x11A bit 0 (`L.loan_marked`, F-12) or a loan end other than
    none. Else None.
    `between`: only the loans between the two clubs (owner B at A, owner A at B)."""
    p = L.player_off(slot)
    owner = struct.unpack_from("<I", block, p + L.PLAYER_PREV_CLUB)[0]
    if owner not in (a, b):
        return None
    club = clubs.player_club(block, slot)
    if (club == b) != (owner == a) or (between and club not in (a, b)):
        return None
    on_loan = (L.loan_marked(block[p + L.PLAYER_LOAN_FLAG])
               or block[p + L.PLAYER_LOAN_END:p + L.PLAYER_LOAN_END + 4] != L.LOAN_END_NONE)
    return owner if on_loan else None


_LOAN_FIELDS = ((L.PLAYER_PREV_CLUB, 4), (L.PLAYER_LOAN_END, 4), (L.PLAYER_LOAN_FLAG, 1))


def loans_differ(master: bytes, slave: bytes, a: int, b: int,
                 explained: frozenset[int] = frozenset()) -> list[Finding]:
    """Rulings R66 (2) and R67 (1), at the same date only (the callers' duty): every
    loan of `_loan_owner` in either world, its player not in `explained`, must have the
    same id, owner (+0x130), loan end (+0x13C) and loan byte (+0x11A) in the master as in
    the slave; else one stop `loan_differs` (player as the slave has him, the owner club
    of the slave's loan, else of the master's). This sees an option the step was not told
    of and an option exercised in the game's menus: an owner-B loan is at another club
    in both worlds, so no squad or club-B record shows it; an owner-A loan at B would be
    copied into the master by the return."""
    found = []
    for slot in range(L.PLAYER_COUNT):
        owner_m, owner_s = _loan_owner(master, slot, a, b), _loan_owner(slave, slot, a, b)
        if owner_m is None and owner_s is None:
            continue
        pid_m, pid_s = clubs.player_id(master, slot), clubs.player_id(slave, slot)
        if pid_m in explained or pid_s in explained:
            continue
        p = L.player_off(slot)
        if pid_m != pid_s or any(master[p + off:p + off + n] != slave[p + off:p + off + n]
                                 for off, n in _LOAN_FIELDS):
            found.append(Finding("loan_differs", STOP, (pid_s, owner_s if owner_s is not None else owner_m)))
    return found


def loans_moved(master: bytes, base: bytes | None, slave: bytes, a: int, b: int,
                explained: frozenset[int] = frozenset()) -> list[Finding]:
    """Ruling R76 (A-I-2), on a date jump only (the caller's duty; at one date
    `loans_differ` compares the master with the slave): every loan between the two clubs
    (`_loan_owner(..., between=True)`: owner B at A, owner A at B) in the master or in the
    base (the world the slave last received), its player not in `explained`, must have the
    same id, owner (+0x130), loan end (+0x13C) and loan byte (+0x11A) in the master as in the
    base; else one stop `loan_differs` (player as the base has him, the owner club of the
    base's loan, else of the master's) - an option exercised in the master's menus, or any
    deal between the clubs made there, which no squad shows. Without a base (None) the slave
    takes its place (ruling R78, correcting R76's stop, a dead end): an option exercised in
    the master's menus (the slave still on loan) or in the slave's (the master still on
    loan) differs, an untouched loan passes."""
    if base is None:
        base = slave
    found = []
    for slot in range(L.PLAYER_COUNT):
        owner_m, owner_b = _loan_owner(master, slot, a, b, True), _loan_owner(base, slot, a, b, True)
        if owner_m is None and owner_b is None:
            continue
        pid_m, pid_b = clubs.player_id(master, slot), clubs.player_id(base, slot)
        if pid_m in explained or pid_b in explained:
            continue
        p = L.player_off(slot)
        if pid_m != pid_b or any(master[p + off:p + off + n] != base[p + off:p + off + n]
                                 for off, n in _LOAN_FIELDS):
            found.append(Finding("loan_differs", STOP, (pid_b, owner_b if owner_b is not None else owner_m)))
    return found


def check_delivered(master: bytes, out: bytes, b: int) -> list[Finding]:
    """The post-check of a deal delivery (ruling R63 (1)): the plain same-date comparison,
    nothing explained, between the master and the slave's output block `out` - B's
    player records (`PLAYER_DAILY` ignored; the slots whose club field is B in either)
    and B's squad parts. A difference is a stop `b_not_returned` (the slots). Measured
    03/12: it passes on the four slave goldens, so the step runs it after `slave_side`.
    It catches `slave_side` writing into B's records or squad parts; it does NOT close the
    opening made by `explained` (ruling R66, correction to R63 (1)): with `loop_slave` the
    output's B is the master's by construction. A change the slave's user made to B after
    the master's deal write is caught by the digest (R66 (1): the master step gives none
    while the deal waits) and by `check_loop`'s per-id comparison of the players outside
    `explained`."""
    slots = clubs.club_player_slots(out, master, b)
    differ = overlay.club_record_differences(master, out, slots, L.PLAYER_DAILY)
    if differ or overlay.squad_parts_differ(master, out, b):
        return [Finding("b_not_returned", STOP, tuple(differ))]
    return []


def check_loop(master: bytes, slave: bytes, a: int, b: int, r: LoopResult, keep_b: bool,
               explained: frozenset[int] = frozenset()) -> list[Finding]:
    """Findings of a loop transplant (`transplant.loop_slave`) of the pair (master A, slave B).

    `explained` (ruling R63 (1)): the ids of the players of the deals delivered in this
    very step (never every pending deal). At the same date without `keep_b` their slots
    are left out of the comparison of B's records; B's squad parts are byte-compared
    unless an explained player leaves or joins B's squad, and then compared by player
    id (`_b_squad_by_ids`, rulings R63 (1), R66 (1)): the master's B = the slave's B
    less the explained leavers plus the explained newcomers, and every player outside
    `explained` with his entry, shirt and order, the count byte and the other squad-part
    bytes as the slave has them, else `b_not_returned`. Empty: the check as before, byte
    for byte. At the same date also `loans_differ` (rulings R66 (2), R67 (1)): the loan
    fields of every player B has loaned out and of every B player on loan from A, the
    explained ones left out.
    `keep_b` is the `keep_b_players` the loop ran with. `ai_played_b_matches` and
    `needs_timestate` are never set without the core's flags, which product code
    does not pass; they are classified all the same (fail closed). `recomputed`
    happens only with `kept_b_matches`, a stop; without them it is a stop
    `sync_error`. Lost fixtures when club B has no league in the slave are all
    `fixture_lost`. `daycal_changed` and `agenda_changed` are normal.
    May raise SyncError.
    """
    found = []
    if r.ai_played_b_matches:
        found.append(Finding("master_played_b", STOP, r.ai_played_b_matches))
    if r.needs_timestate:
        found.append(TIMESTATE_ERROR)
    if r.days_jumped > 0:
        found += _check_jump(master, slave, r.days_jumped)
    if r.kept_b_matches:
        # F-3 (R-m3): on a jump the master, ahead, lacks a result the slave holds
        found.append(Finding("result_not_in_master" if r.days_jumped > 0 else "result_not_returned",
                             STOP, r.kept_b_matches))
    elif r.recomputed:
        found.append(sync_error(SyncError(
            "the loop recomputed competitions %s without keeping a result of club B"
            % ", ".join("0x%X" % c for c in r.recomputed))))
    if r.replaced_master_results:
        found.append(Finding("master_played_b", STOP, tuple(o.number for o in r.replaced_master_results)))
    others = []
    for number in r.skipped_b_matches:
        d = _friendly(slave, number)
        if d is not None:
            found.append(Finding("friendly_lost", ASK, (number, d.date)))
        else:
            others.append(number)
    if others:
        found.append(Finding("match_not_returned", STOP, tuple(others)))
    fixtures = lost_b_fixtures(slave, bytes(r.block), b)
    found += [Finding("friendly_lost", ASK, (d.number, d.date)) for d in fixtures if d.comp == L.FRIENDLY]
    fixtures = [d for d in fixtures if d.comp != L.FRIENDLY]
    league = matches.league_of(slave, b) if fixtures else None
    # The master's draw wins outside B's league. Without a league for B no lost
    # fixture can be told from a replaced draw: all are lost (fail closed).
    lost = [d.number for d in fixtures if league is None or d.comp == league]
    replaced = [d.number for d in fixtures if league is not None and d.comp != league]
    if replaced:
        found.append(Finding("draw_replaced", NOTE, tuple(replaced)))
    if lost:
        found.append(Finding("fixture_lost", STOP, tuple(lost)))
    if r.lost_cup_placements:
        found.append(Finding("cup_placement_lost", STOP, r.lost_cup_placements))
    if keep_b:
        found.append(Finding("b_kept", NOTE))
    elif r.days_jumped == 0:
        # Not the core's counters, which also count the daily bytes. The master's B
        # records and squad parts are the master world's: the same-league reorder
        # touches neither.
        slots = clubs.club_player_slots(slave, master, b)
        if explained:
            slots = [s for s in slots if clubs.player_id(master, s) not in explained
                     and clubs.player_id(slave, s) not in explained]
        # R151 (owner, 10/12/2026): the contract end and wage of A's players on loan at B
        # are the master's own, never B's change left unreturned
        differ = overlay.club_record_differences(master, slave, slots, L.PLAYER_DAILY,
                                                 lent=overlay.lent_by(master, slave, a, b, a))
        by_ids = _b_squad_by_ids(master, slave, b, explained) if explained else None
        squad_differs = overlay.squad_parts_differ(master, slave, b) if by_ids is None else not by_ids
        if differ or squad_differs:
            found.append(Finding("b_not_returned", STOP, tuple(differ)))
        found += loans_differ(master, slave, a, b, explained)
    return found
