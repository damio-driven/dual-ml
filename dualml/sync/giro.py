"""The product's turn rule: the world to be in now, whether it may advance, and when
the loop is stopped (design sec 5.3, 5.4; Plan decisions 4 and 5).

Built on the core's rule (`turns`): the same answer when nothing special applies,
plus the safety rows of the product. Whole blocks in, a `Move` out; inputs are
never mutated. A pair that is not one raises SyncError (`overlay.check_pair`),
which the caller shows as a stop.
"""
import datetime
from dataclasses import dataclass
from typing import NamedTuple, Sequence

from dualml import blockmap
from dualml.sync import (SyncError, aimoves, bmatches, cups, deals, gate, layout as L, matches, overlay,
                         proven, returnb, season, standings, turns)


@dataclass(frozen=True)
class Move:
    """What the user does now.

    `world`: the world to be in ("master" / "slave"). `may_advance`: in that world
    the user may press "Avanti" or play its match. `blocked` not empty: the loop is
    stopped (then `may_advance` is False). `b_match`: date of club B's effective
    next match (read in the slave, see `_effective_b_match`), None when it has
    none. `master_stop`: the master's predicted next stop. `warning`: a line told with
    whatever the move is (Task 14: "option_due"), "" for none; `warning_data` its data.
    `ahead` (F-3, design sec 2.8.3): the early warnings of `ahead`, a tuple of (code, data),
    set on every Move `next_move` returns (blocked ones included).
    """
    world: str
    reason: str
    may_advance: bool
    b_match: datetime.date | None
    master_stop: datetime.date | None
    blocked: str = ""
    data: tuple = ()
    warning: str = ""
    warning_data: tuple = ()
    ahead: tuple = ()


def _effective_b_match(world: bytes, slave: bytes, a: int, b: int) -> matches.Detail | None:
    """Club B's earliest dated match unplayed in the slave, leaving out a match
    against A that the master's world (slave's numbering) already holds played with
    the same clubs: the clash was played in the master and not looped yet. An
    undated record (no date to compare) is never the next match."""
    for d in matches.club_details(slave, b):
        if d.played or d.date is None:
            continue
        if a in (d.home, d.away):
            w = matches.detail(world, d.number)
            if w is not None and w.played and (w.home, w.away) == (d.home, d.away):
                continue
        return d
    return None


def _clashes_played_in_slave(world: bytes, slave: bytes, a: int, b: int) -> tuple[int, ...]:
    """Matches of B against A played in the slave whose record of the same number
    and clubs in the master's world is unplayed (design sec 5.1: the clash is
    played in the master only). In (date, number) order."""
    found = []
    for d in matches.club_details(slave, b):
        if not d.played or a not in (d.home, d.away):
            continue
        w = matches.detail(world, d.number)
        if w is not None and not w.played and (w.home, w.away) == (d.home, d.away):
            found.append(d.number)
    return tuple(found)


def _latest_played(slave: bytes, b: int) -> matches.Detail | None:
    """Club B's latest dated match played in the slave, by (date, number), friendlies
    left out (P11: a friendly is never returned and places no cup side)."""
    latest = None
    for d in matches.club_details(slave, b):
        if d.played and d.date is not None and d.comp != L.FRIENDLY:
            latest = d
    return latest


def _before_master_b_match(master: bytes, b: int, stop: datetime.date, a: int | None = None) -> bool:
    """True when B has no dated unplayed match in the master's block, or `stop` is
    strictly before the earliest one (note 4, F17: the stop day itself is refused).
    With `a`, B's matches against A are left out: they are A's own matches, so the
    stop never passes them (P12: the stop on the clash day is the clash itself)."""
    for d in matches.club_details(master, b):
        if d.played or (a is not None and a in (d.home, d.away)):
            continue
        return d.date is None or stop < d.date
    return True


def _deal_row(master: bytes, slave: bytes, b: int, b_digest: str | None, dm: datetime.date,
              ds: datetime.date, pending_deals: Sequence[deals.Deal]) -> tuple | None:
    """The deal rows (Task 14; after rows 1-3, before row 4), the first that applies, as
    (world, reason, blocked, data); None when none applies. See `next_move`. Order: D1, D6,
    D4, D5, D2, D3."""
    by_number = sorted(pending_deals, key=lambda d: d.number)
    for d in by_number:                                         # D1 (plan L603)
        if d.state == "done" and d.kind in deals.LOANS and deals.loan_state(master, slave, d) == "not_ended":
            return "master", "", "loan_not_ended", (d.number, d.player, d.loan_end)
    written = [d for d in by_number if d.state == "master_written"]
    if written and dm != ds:                                    # D6 (R76, A-I-4)
        return "master", "", "deal_needs_same_date", (written[0].number, written[0].master_version)
    if written:                                                 # R71 (3): delivered first
        if b_digest is None or b_digest != overlay.club_digest(slave, b):     # D4 (R66 (1), R68)
            return "master", "", "deal_slave_changed", (written[0].number, written[0].master_version)
        return "slave", "deal_to_slave", "", (written[0].number,)             # D5 (R45)
    new = [d for d in by_number if d.state == "new"]
    for d in new:                                               # D2 (R64 OPEN-7, R71 (2))
        if d.date != dm:
            return "master", "", "deal_date_passed", (d.number, d.date, "master")
        if ds != dm:
            return "master", "", "deal_date_passed", (d.number, d.date, "slave")
    if new:                                                     # D3 (R45)
        return "master", "deal_to_write", "", (new[0].number,)
    return None


def _window(day: datetime.date) -> bool:
    """[V2] A transfer window: 01/07-31/08 or 01/01-31/01 (design sec 2.1)."""
    return day.month in (1, 7, 8)


def move_counts(master: bytes, slave: bytes, a: int, b: int, base: bytes | None,
                pending_deals: Sequence[deals.Deal] = ()) -> tuple[int, int]:
    """(the AI moves, club B's market moves) `aimoves.differences` finds with the pair's base,
    the players of `aimoves.loan_ends` (its notes and stops) and of the deals
    (`deals.explained`) left out, as `steps.slave_step` does. The stops are not read; without
    a base there is neither. A raise propagates (SyncError)."""
    left, notes, stops = aimoves.loan_ends(master, slave, a, b)
    out = left | frozenset(f.data[0] for f in notes + stops)
    found = aimoves.differences(master, slave, base, a, b,
                                explained=deals.explained(pending_deals) | out)
    return len(found.ai), len(found.market)


def ai_moves_count(master: bytes, slave: bytes, a: int, b: int, base: bytes | None,
                   pending_deals: Sequence[deals.Deal] = ()) -> int:
    """F-3 `n` (design sec 2.1): the AI moves of `move_counts`. Club B's market moves
    (R167) never enter `n` (b-market-design.md sec 4.1)."""
    return move_counts(master, slave, a, b, base, pending_deals)[0]


def market_count(master: bytes, slave: bytes, a: int, b: int, base: bytes | None,
                 pending_deals: Sequence[deals.Deal] = ()) -> int:
    """M6 review D1 (R167): club B's market moves of `move_counts`, waiting for the master's
    carry at one date."""
    return move_counts(master, slave, a, b, base, pending_deals)[1]


def _loop_due(slave: bytes, a: int, b: int, base: bytes | None,
              pending_deals: Sequence[deals.Deal] = ()) -> int:
    """M6 review point 3 item 6: club B's market moves of the slave that the base (the world
    the slave last received) does not hold yet: `aimoves.differences` with the base in the
    master's place (its lists are B's as the slave last received them). 0 without a base or
    on a raise."""
    if base is None:
        return 0
    try:
        return len(aimoves.differences(base, slave, base, a, b,
                                       explained=deals.explained(pending_deals)).market)
    except SyncError:
        return 0


class Leg(NamedTuple):
    """`clash_leg`'s answer. `row1`: row 1's P3 variant answers (a blocked code); `code`: the
    blocked code, "" for row C6 (`clash_jump`); `data`: its data; `accepted`: [Q2-A] the
    passed numbers the accept path takes (empty with the switch off), `first` the earliest
    of their dates (None when empty)."""
    row1: bool
    code: str
    data: tuple
    accepted: tuple = ()
    first: datetime.date | None = None


def clash_leg(master: bytes, slave: bytes, a: int, b: int, base: bytes | None = None,
              pending_deals: Sequence[deals.Deal] = (), accept: bool | None = None, *,
              world: bytes | None = None, passed: tuple[int, ...] | None = None,
              n: int | None = None) -> Leg | None:
    """F-3 row 1's P3 variant and row C (design sec 2.2): the answer after a clash, by the
    advice, shared by `next_move` and `steps.slave_step` (one place for the conditions).

    None unless U (`bmatches.clash_in_master`, date u) exists with ds == u < dm. S1 =
    `turns.first_stop_after(master, u)`. `passed`: `turns.master_passed_b_match` (dates read
    in the master's world, slave's numbering). `accept`: [Q2-A] the accept path,
    `proven.CLASH_LEG_ACCEPT` when None (the acceptance flag passes True).
    Row 1: a passed match dated on or before u (or undated) -> `master_played_b` (the passed
    numbers) as today (a copy from before it helps). Else, the accept path off: those dated
    in (u, S1) give `clash_leg_b_match` (u, their numbers, the earliest date) [Q2-S], none of
    them `master_played_b` as today. With the accept path row 1 does not answer.
    Row C, the first that holds: C1 u a period's last day -> `clash_on_lived_day` (u,); C2
    F = `gate.lived_day_crossed(u, dm)` with u < F < S1 -> `clash_leg_lived_day` (u, F); C3
    (fail-safe) a day d of `aimoves.loan_ends`' stops with u <= d < S1 ->
    `clash_leg_loan_end` (u, d, player); C4 a lived day or a loan-stop day in [S1, dm), or
    (accept path) a passed match dated on or after S1 -> `clash_leg_passed` (u, S1); C5 `n`
    > 0 -> `clash_ai_moves` (n, u); C6 "" with (u, dm), plus (the passed numbers,) on the
    accept path when there are any. Read-only; a raise propagates."""
    if world is None:
        world = bmatches.master_world(master, slave, a, b)[0]
    clash = bmatches.clash_in_master(world, slave, a, b)
    if clash is None or clash.date is None:
        return None
    u = clash.date
    dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
    if not ds == u < dm:
        return None
    s1 = turns.first_stop_after(master, u)
    if accept is None:
        accept = proven.CLASH_LEG_ACCEPT
    if passed is None:
        passed = turns.master_passed_b_match(master, slave, a, b)
    dated = []
    for number in passed:
        d = matches.detail(world, number)
        dated.append((d.date if d is not None else None, number))
    taken: tuple[int, ...] = ()
    late_passed = False
    if passed:
        if any(d is None or d <= u for d, _ in dated):
            return Leg(True, "master_played_b", tuple(passed))      # passed before the clash
        if accept:
            taken = tuple(x for d, x in sorted(dated) if d < s1)
            late_passed = any(d >= s1 for d, _ in dated)
        else:
            inside = sorted((d, x) for d, x in dated if d < s1)
            if inside:
                return Leg(True, "clash_leg_b_match", (u, tuple(x for _, x in inside), inside[0][0]))
            return Leg(True, "master_played_b", tuple(passed))
    if (u.month, u.day) in L.PERIOD_LAST_DAYS:                                  # C1 (P1)
        return Leg(False, "clash_on_lived_day", (u,))
    f = gate.lived_day_crossed(u, dm)
    if f is not None and u < f < s1:                                            # C2 (P2)
        return Leg(False, "clash_leg_lived_day", (u, f))
    loans = sorted((x.data[1], x.data[0]) for x in aimoves.loan_ends(master, slave, a, b)[2])
    for d, player in loans:                                                     # C3 (P4)
        if u <= d < s1:
            return Leg(False, "clash_leg_loan_end", (u, d, player))
    if (gate.lived_day_crossed(s1, dm) is not None or any(s1 <= d < dm for d, _ in loans)
            or late_passed):                                                    # C4
        return Leg(False, "clash_leg_passed", (u, s1))
    if n is None:
        n = ai_moves_count(master, slave, a, b, base, pending_deals)
    if n > 0:                                                                   # C5
        return Leg(False, "clash_ai_moves", (n, u))
    first = min(d for d, x in dated if x in taken) if taken else None
    return Leg(False, "", (u, dm) + ((taken,) if taken else ()), taken, first)  # C6


def ahead(master: bytes, slave: bytes, a: int, b: int,
          pending_deals: Sequence[deals.Deal] = ()) -> tuple:
    """F-3 (design sec 2.8.3): the early warnings of the permanent stops after a clash. For
    each match of B against A unplayed in the slave and dated on or after the slave's date
    (dc), in date order, with S1 = `turns.first_stop_after(master, dc)`:
    - ("ahead_clash_on_lived_day", (dc,)) when dc is a period's last day (P1);
    - ("ahead_clash_leg_lived_day", (dc, F, S1)) when a lived day F lies in (dc, S1) and the
      master's agenda is informed (its latest 0x0E entry on or after dc) (P2);
    - ("ahead_clash_leg_b_match", (dc, date, S1)) for B's first match against a third club
      dated in (dc, S1), strictly, read in the master's world (`bmatches.master_world`, the
      slave's numbering: the master's game plays the master's draw) (P3);
    - ("ahead_clash_leg_loan_end", (dc, d, player, S1)) for each running B loan
      (`aimoves.loan_days` of the slave) ending in [dc, S1) (P4, fail-safe).
    `pending_deals` is not read (the signature of the turn rule). Pure, read-only; a raise
    propagates (SyncError)."""
    ds = blockmap.current_date(slave)
    world = bmatches.master_world(master, slave, a, b)[0]
    agenda = turns.agenda_stops(master)
    latest = max(agenda) if agenda else None
    clashes = sorted((d.date, d.number) for d in matches.club_details(slave, b)
                     if not d.played and d.date is not None and a in (d.home, d.away) and d.date >= ds)
    if not clashes:
        return ()
    thirds = sorted((d.date, d.number) for d in matches.club_details(world, b)
                    if d.date is not None and a not in (d.home, d.away))
    loans = aimoves.loan_days(slave, a, b)
    found = []
    for dc, _ in clashes:
        s1 = turns.first_stop_after(master, dc)
        if (dc.month, dc.day) in L.PERIOD_LAST_DAYS:
            found.append(("ahead_clash_on_lived_day", (dc,)))
        f = gate.lived_day_crossed(dc + datetime.timedelta(days=1), s1)
        if f is not None and latest is not None and latest >= dc:
            found.append(("ahead_clash_leg_lived_day", (dc, f, s1)))
        third = next((d for d, _ in thirds if dc < d < s1), None)
        if third is not None:
            found.append(("ahead_clash_leg_b_match", (dc, third, s1)))
        found += [("ahead_clash_leg_loan_end", (dc, end, player, s1))
                  for player, end in loans if dc <= end < s1]
    return tuple(found)


def _season_world_dates(master: bytes, slave: bytes) -> tuple[datetime.date, datetime.date]:
    dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
    if dm is None or ds is None:
        raise SyncError("the %s block has no valid date" % ("master" if dm is None else "slave"))
    return dm, ds


_NO_CHECK = object()                  # `season_move`'s `b_digest` when the caller has none to give


def season_move(master: bytes, slave: bytes, a: int, b: int, base: bytes | None = None,
                base_date: datetime.date | None = None, season_change: bool | None = None,
                warn: tuple = ("", ()), born_on: datetime.date | None = None,
                b_digest=_NO_CHECK) -> Move | None:
    """Phase 4, Task 16 (T12; amended 09/12, rows 3a-3c and 3f): the rows of the season change, which
    come before every row that compares the two worlds' records (the two games drew different
    calendars, stage 17 sec 2.3). None when none applies. `base_date`: the date of the base (the
    world the slave last received), read from `base` when not given; `season_change`:
    `proven.SEASON_CHANGE` when None; `born_on`: the pair's birth date (the last season known when
    no base date is); `b_digest`: club B's digest the last master step gave, checked in row 3a only
    when given (the steps' hold does not give it: it only asks whether a season row applies).
    `Sm`, `Ss`: `standings.season_year` of the master's and the
    slave's dates; the meeting is 01/07 of the slave's season's end (the day the game stops at by
    itself after a change, seen 6 of 6).

    3b. The slave in a later season than the master: blocked `season_order` (never walked).
    3a. The master in a later season (`Sm > Ss`): the slave before 30/06 -> blocked
        `season_skipped_change` (T3, data (dm, ds)); the master past 01/07 -> blocked
        `season_master_past_meeting`, data (dm,); the 30/06 sync not done (the base not dated 30/06,
        or `b_digest` given and not the slave's club B digest; T12 review S3) -> blocked
        `season_unsynced`; else the master on 01/07 -> slave, `season_slave_change`, data (01/07,),
        may advance (the owner presses «Stagione successiva» there), or, with the switch off,
        blocked `season_change_unproven`, data ("master",) (the master changed, T12 review M4).
    3c. Both in the same season with a base of an older season (the changes done, the season
        block not written): both on 01/07 -> slave (T14, M5: the write lands in the slave), `season_transplant`, no advance (switch off:
        blocked `season_change_unproven`); a world past 01/07 -> blocked `season_past_meeting`,
        data = the worlds' names ("master", "slave"). The base file gone with its date kept (T14 fix
        round, M1): blocked `season_base_unknown`, before the Task 18a cases are read.
    3f. A different-league pair with the base of the meeting (the verified season write) whose
        master league is not yet the slave's (`season.league_equal`): the master on 01/07 ->
        master, `season_master_league`, no advance; the master past 01/07 -> blocked
        `season_master_moved`, data (dm,): the master leg is never written over a later master. With
        the switch off (T14 fix round, m2): blocked `season_change_unproven`, as in 3c.
    No base date known (no `base_date`, no readable `base`; T12 review S1) and the worlds in a
    season later than the one the pair was born in (`born_on`; None: not known) with a world before
    01/08: blocked `season_base_unknown`, nothing offered: the rows above cannot be told from the
    normal ones. Later in the season nothing stops here (a base lost by a restore is made again by
    the next write).
    Same-league pairs never meet 3f. Whole blocks in, nothing mutated; a raise propagates."""
    dm, ds = _season_world_dates(master, slave)
    sm, ss = standings.season_year(dm), standings.season_year(ds)
    if season_change is None:
        season_change = proven.SEASON_CHANGE
    if base_date is None and base is not None:
        base_date = blockmap.current_date(base)
    stop = turns.next_stop(master)

    def move(world: str, reason: str, may: bool, blocked: str = "", data: tuple = ()) -> Move:
        return Move(world, reason, may, None, stop, blocked, data, *warn)

    if ss > sm:                                                              # 3b
        return move("master", "", False, "season_order")
    if sm > ss:                                                              # 3a
        end, meeting = datetime.date(ss + 1, *L.SEASON_LAST_DAY), datetime.date(ss + 1, *L.SEASON_FIRST_DAY)
        if ds < end:
            return move("master", "", False, "season_skipped_change", (dm, ds))
        if dm > meeting:
            return move("master", "", False, "season_master_past_meeting", (dm,))
        if base_date is None:                                # T12 re-check minor 4 (ii): cause not known
            return move("master", "", False, "season_base_unknown")
        if base_date < end or (
                b_digest is not _NO_CHECK and (b_digest is None or b_digest != overlay.club_digest(slave, b))):
            return move("master", "", False, "season_unsynced")
        if not season_change:
            return move("master", "", False, "season_change_unproven", ("master",))
        return move("slave", "season_slave_change", True, data=(meeting,))
    first = datetime.date(sm, *L.SEASON_FIRST_DAY)
    if dm < first or ds < first:
        return None                                  # in season (or before its own change)
    if base_date is None:
        if born_on is not None and standings.season_year(born_on) >= sm:
            return None                              # the season the pair was born in: no change yet
        if min(dm, ds) < datetime.date(sm, 8, 1):
            return move("master", "", False, "season_base_unknown")
        return None
    if standings.season_year(base_date) < sm:                                # 3c
        past = tuple(role for role, day in (("master", dm), ("slave", ds)) if day > first)
        if past:
            return move("master", "", False, "season_past_meeting", past)
        if not season_change:
            return move("master", "", False, "season_change_unproven")
        if base is None:                        # T14 fix round, M1: the base file is gone, its date kept
            return move("master", "", False, "season_base_unknown")
        unseen = season.case_stops(master, base, a, b)                       # Task 18a: before any write
        if unseen:
            return move("master", "", False, unseen[0].code, unseen[0].data)
        try:
            carry = bool(season.departures(master, slave, base, b))
        except SyncError:
            carry = False                       # the season step stops with the reason
        if carry:                               # R187 (c): the slave's agreements into the master first
            return move("master", "season_carry", False)
        return move("slave", "season_transplant", False)             # T14 M5: the write lands in the slave
    if base_date == first and matches.league_of(master, a) != matches.league_of(slave, b) \
            and not season.league_equal(master, slave, b):                   # 3f
        if not season_change:                   # T14 fix round, m2: only a season write puts the pair here
            return move("master", "", False, "season_change_unproven")
        if dm > first:
            return move("master", "", False, "season_master_moved", (dm,))
        return move("master", "season_master_league", False)
    return None


def season_align(master: bytes, slave: bytes) -> bool:
    """True while the master waits on 30/06 and the slave is still before it (`next_move`'s row
    `season_align`): the slave walks there itself, DualML writes nothing in between."""
    dm, ds = _season_world_dates(master, slave)
    end = datetime.date(standings.season_year(min(dm, ds)) + 1, *L.SEASON_LAST_DAY)
    return dm == end and ds < end


def next_move(master: bytes, slave: bytes, a: int, b: int, b_digest: str | None,
              pending_deals: Sequence[deals.Deal] = (), base: bytes | None = None,
              base_date: datetime.date | None = None, season_change: bool | None = None,
              born_on: datetime.date | None = None) -> Move:
    """The product's turn rule; the first row that applies decides.

    `b_digest`: club B's digest the last master step gave (`steps.Step.b_digest`).
    `eff` = `_effective_b_match`; `stop` = `turns.next_stop(master)`.
    `pending_deals`: every deal of the pair (Task 14); none gives the rule as before.

    1. The master's AI played a match of B the slave did not: blocked
       `master_played_b`, data = the numbers (design sec 5.4).
    2. A match of B against A played in the slave, unplayed in the master's world:
       blocked `clash_in_slave`, data = the numbers.
    2b. A cup record with one empty side the game would process before the world's
       next stop (`cups.holes(placed, stop, b)`: B's matches were written into the
       master from outside; `placed` is the master's block with the cup sides
       `returnb.place_cup_winners` fills, as the master's step would write them,
       the live master block when that raises SyncError; then
       `cups.holes(slave, turns.next_stop(slave))`; stage 12 sec 3.1: the game
       closes that day):
       blocked `cup_hole`, data = (the numbers, the earliest date, the world).
    3. Either date or `stop` on or after 30/06 of the season of the earlier date:
       blocked `season_end` (Plan decision 5).
    The deal rows (Task 14), in deal-number order within each row:
    D1. A `done` loan whose `deals.loan_state` is "not_ended": blocked `loan_not_ended`,
        data = (number, player, loan end) (plan L603).
    D6. At two dates, a `master_written` deal: blocked `deal_needs_same_date`, data = (the
        lowest number, its `master_version`) (R76, A-I-4: the deal is delivered only at one
        date, so no world may advance; the way out is the copy from before the master's
        write and the deal recorded again; the steps stop `deal_needs_same_date` too).
    D4. At the same date, a `master_written` deal and `b_digest` None or not
        `overlay.club_digest(slave, b)`: blocked `deal_slave_changed`, data = (the lowest
        number, its `master_version`) (R66 (1), R68: club B in the slave is no longer the
        one the master saw).
    D5. At the same date, a `master_written` deal: slave, `deal_to_slave`, no advance,
        data = (the lowest number,) (R45: the second press delivers it). D4 and D5 come
        before D2 and D3: a written deal is delivered before a new one is written (R71 (3)).
    D2. A `new` deal not dated the master's date, or with the two worlds at different
        dates (the master's step writes a deal only at one date): blocked
        `deal_date_passed`, data = (number, date, "master" / "slave": the world whose date
        moved, the master's told first) (R64 OPEN-7, R71 (2); the way out is to cancel it).
    D3. A `new` deal: master, `deal_to_write`, no advance, data = (the lowest number,)
        (R45: the first press writes it in the master).
    4. `eff` not against A, and the master's world has no record of its number with
       the same clubs: master, `b_fixture_unknown`; it may advance when `stop` is
       before `eff` and before B's next unplayed match in the master, else blocked
       `b_fixture_conflict`, data = (`eff`'s number,).
    5. `eff` against A (the clash, date `dc`). The master's world has no record
       of its number with the same clubs: blocked `b_fixture_conflict` (reason
       `b_fixture_unknown`), data = (the number,) (P9). Else: master before `dc` -> master,
       `clash`, or row 9's "may not advance" Move when the stop reaches B's next
       unplayed match in the master (P12); master at `dc` -> master, `clash` when the slave is at `dc` and
       club B was returned (`b_digest`); slave before `dc` -> slave,
       `align_before_clash`, no advance; slave at `dc` without the digest ->
       master, `return_before_clash`, no advance. Any other dates (a world past
       `dc` with the clash unplayed) raise SyncError: no row covers them.
    6. A period's last day `F` (`PERIOD_LAST_DAYS`, year of the slave's date) with
       slave date <= F < stop: slave, `boundary`, data (F,) (Plan decision 5).
    7. B's latest match played in the slave (friendlies left out, P11) is outside
       its league, dated on or after the slave's date: slave, `cup_day` (note 2).
    8. `eff` on or before `stop`: slave, `b_match_first` (design sec 5.3; note 4).
       Just before it, the F-3 row "B's match on the slave's day while moves wait" (AI
       moves or club B's market, master behind): slave, `b_match_meet`, no advance. R177: only
       for a master one stop from the slave's date (`stop == ds`, or no master stop strictly
       between `stop` and `ds`: `turns.first_stop_after(master, stop) >= ds`); a master further
       behind goes to row 9 (advance, G1 rank 1 meet when it applies), else the slave would
       be sent back at every master stop and playing the match would push it further ahead.
       Row 7 needs no limit: it only yields to row 9 for such a master.
    In rows 6-8, when the slave's own next stop (`turns.next_stop(slave)`) is on
    or after 30/06 (the `end` of row 3): blocked `season_end` instead (P10),
    unless B has an unplayed match dated today in the slave (P13).
    9. Otherwise master, `master_catches_up`; it may advance when B has no dated
       unplayed match in the master's block or `stop` is strictly before it (note
       4, F17), else data = (the date of that match,).

    R167 (M6 review D1): club B's market moves pending (`move_counts`, one classification
    per advice, never part of `n`) are read like the AI's moves: at one date, right after
    row M0's AI line, master `b_market_carry`, no advance, data (count,); then, club B
    returned (`b_digest`) while the base lacks the slave's market (`_loop_due`), slave
    `b_market_loop`, no advance, data (count,): the loop before any world advances; G1
    rank 1 with no AI move gives `b_market_meet` (count, ds); W1 with no AI move,
    `b_market_meet` (count, dm[, dc]); rows 7 and 8 wait as for the AI's moves (row 8's
    data gets the market count third when there is one).

    Rows 1-3 (2b included) give world "master" and an empty reason: no world is to be played.
    Plan decision 4's alternative row ("same date -> slave, `slave_leads`",
    between 8 and 9) is not implemented.

    Whatever the row, a `done` loan with an option ending within 30 days of the master's
    date (`deals.option_due`) gives `warning` "option_due", `warning_data` = (number,
    player, loan end) of the first (plan L603). Else (T12, Task 15 light, Q5 = B) a club
    `layout.SACKING_WARN_LEFT` league matches from its league's end gives `warning`
    "objective_reminder", `warning_data` = (role, left), the slave's club first (`season`).

    First of all (before every row, T12): the pair is checked, then the coach's sacked flag of
    each world (the slave's first): blocked `sacked`, data = (role,), the pair ends there.
    With `season_change` on (Task 18a): before all of it the coach's club (`season.coach_stop`:
    blocked `coach_changed_club`, data (role, token)). After the sacked check, whatever the switch
    says (R190: read only, it protects season 1 from the 30/06 sync), a club in the promotion
    play-offs (`season.playoffs_stop`: blocked `playoffs_not_covered`, data (role,)).
    Row 3c (T14): with the switch on, a club of the pair relegated or the league case changed
    (`season.case_stops`) is blocked by that stop's code; the slave's agreement players still in the
    master's B (`season.departures`, R187 (c)): master, `season_carry`, no advance, before
    `season_transplant`.
    Then the season-change rows 3a-3c and 3f (`season_move`, with `base_date` - read from `base`
    when not given - `born_on` (the pair's birth date, T12 review S1) and `season_change`,
    `proven.SEASON_CHANGE` when not given), which return
    before row 1. Row 3 (T12): the master on 30/06 with the slave before it: slave,
    `season_align`, may advance (a master stop after 30/06 cannot happen before the master is on
    30/06: the 30/06 stop is fixed, `turns.next_stop`; the old guard row was dead, T12 review M2;
    `season_end` is left to P10's slave rows). Row 3d, after
    the deal rows and the master's moves (M0): both on 30/06: master `season_sync` while club
    B's digest is not the slave's, slave `season_sync` while the base is older than 30/06, then
    master `season_master_change`, may advance.
    """
    if season_change is None:
        season_change = proven.SEASON_CHANGE
    if season_change:
        # Task 18a, behind the switch: the coach took another club (before the pair check, which
        # would raise a plain error)
        seen = season.coach_stop(master, slave, a, b)
        if seen:
            return Move("master", "", False, None, None, seen[0].code, seen[0].data)
    overlay.check_pair(master, slave, a, b)
    for role, world in (("slave", slave), ("master", master)):
        if season.sacked(world):
            return Move("master", "", False, None, turns.next_stop(master), "sacked", (role,))
    seen = season.playoffs_stop(master, slave, a, b)         # R190: read only, whatever the switch says
    if seen:
        return Move("master", "", False, None, turns.next_stop(master), seen[0].code, seen[0].data)
    due = deals.option_due(pending_deals, blockmap.current_date(master))
    remind = season.objective_reminder(master, slave, a, b)
    warn = (("option_due", due[0]) if due else ("objective_reminder", remind) if remind else ("", ()))
    changing = season_move(master, slave, a, b, base, base_date, season_change, warn, born_on, b_digest)
    if changing is not None:                       # rows 3a-3c, 3f: before every comparison
        return changing
    if base_date is None and base is not None:
        base_date = blockmap.current_date(base)
    passed = turns.master_passed_b_match(master, slave, a, b)     # checks the pair
    world, league, _ = bmatches.master_world(master, slave, a, b)
    dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
    stop = turns.next_stop(master)
    eff = _effective_b_match(world, slave, a, b)
    b_match = eff.date if eff is not None else None
    end = datetime.date(standings.season_year(min(dm, ds)) + 1, *L.SEASON_LAST_DAY)
    early = ahead(master, slave, a, b, pending_deals)
    loan_stops = aimoves.loan_ends(master, slave, a, b)[2]
    cache: dict = {}

    def counts() -> tuple[int, int]:
        """`n` and club B's market moves, one classification per advice, counted only when a
        row reads them (rows 1-3 and the deal rows keep their priority over a classification
        that raises)."""
        if "counts" not in cache:
            cache["counts"] = move_counts(master, slave, a, b, base, pending_deals)
            cache["n"] = cache["counts"][0]
        return cache["counts"]

    def moves() -> int:
        return counts()[0]

    def bought() -> int:
        """M6 review D1 (R167): club B's market moves, never part of `n`."""
        return counts()[1]

    def get_leg() -> Leg | None:
        if "leg" not in cache:
            cache["leg"] = clash_leg(master, slave, a, b, base, pending_deals, world=world,
                                     passed=passed, n=cache.get("n"))
        return cache["leg"]
    clash = bmatches.clash_in_master(world, slave, a, b)
    u = clash.date if clash is not None else None

    def move(where: str, reason: str, may: bool, blocked: str = "", data: tuple = ()) -> Move:
        return Move(where, reason, may, b_match, stop, blocked, data, *warn, early)

    def slave_move(reason: str, data: tuple = ()) -> Move:
        """Rows 6-8, W and G1: the slave may advance, unless its next stop reaches the season
        end (P10, Plan decision 5: the worlds never reach 30/06). A match of B dated
        today in the slave stays playable (P13: playing it does not move the date)."""
        today = any(not d.played and d.date == ds for d in matches.club_details(slave, b))
        if not today and turns.next_stop(slave) > end:
            return move("master", "", False, "season_end")
        return move("slave", reason, True, data=data)

    def catch_up() -> Move:
        """Row 9: the master, which may advance only while its stop is strictly
        before B's next unplayed match in its block (note 4, F17)."""
        if _before_master_b_match(master, b, stop):
            return move("master", "master_catches_up", True)
        return move("master", "master_catches_up", False,
                    data=(matches.next_unplayed(master, b).date,))

    def guard(x: datetime.date) -> bool:
        """The walk guard (R-m1): no slave answer passes a clash the master holds played."""
        return u is None or u > x

    against_a = eff is not None and a in (eff.home, eff.away)
    dc_part = (eff.date,) if against_a else (u,) if u is not None and ds < u else ()

    def barrier(m: Move) -> Move:
        """G1 on a master Move that may advance (rows 4, 5 with dm < dc, 9): the first term by
        rank lying before `stop` sends the slave first, when the guard holds."""
        if m.world != "master" or not m.may_advance or m.blocked:
            return m
        days = sorted((d, p) for p, d in aimoves.loan_days(slave, a, b) if max(dm, ds) <= d < stop)
        lived = gate.lived_day_crossed(ds, stop)
        if dm <= ds < stop and moves() > 0:                   # 1 (dm > ds: W1 decided)
            term = (ds, "ai_moves_meet", (moves(), ds))
        elif dm <= ds < stop and bought() > 0:                  # 1, R167 (M6 D1): B's market
            term = (ds, "b_market_meet", (bought(), ds))
        elif lived is not None:                                 # 2
            term = (lived, "boundary", (lived,))
        elif days:                                              # 3
            term = (days[0][0], "loan_end_first", days[0])
        elif dm <= ds < stop and (_window(dm) or _window(stop)):    # 4 [V2]
            term = (ds, "window_slave_first", (ds,))
        else:
            return m
        x, reason, data = term
        return slave_move(reason, data + dc_part) if guard(x) else m

    # 1 (F-3: the P3 variant after a clash, `clash_leg`)
    leg = get_leg() if passed else None
    if passed and (leg is None or leg.row1):
        if leg is not None:
            return move("master", "", False, leg.code, leg.data)
        return move("master", "", False, "master_played_b", passed)
    # 2
    clashes = _clashes_played_in_slave(world, slave, a, b)
    if clashes:
        return move("master", "", False, "clash_in_slave", clashes)
    # 2b: the master's check runs on the block its step would leave (I3)
    try:
        placed = bytes(returnb.place_cup_winners(master, slave, a, b)[0])
    except SyncError:
        placed = master                       # fail closed: the live master block
    for where, block, until, outside in (("master", placed, stop, b),
                                         ("slave", slave, turns.next_stop(slave), None)):
        found = cups.holes(block, until, outside)
        if found:
            return move("master", "", False, "cup_hole", cups.hole_data(found, where))
    # 3 (T12; 3d at both 30/06 comes after the deals and the master's moves)
    if dm == end and ds < end:                    # the master waits at 30/06: the slave walks there itself
        return move("slave", "season_align", True)
    # D1-D5: the deals (Task 14)
    row = _deal_row(master, slave, b, b_digest, dm, ds, pending_deals)
    if row is not None:
        where, reason, blocked, data = row
        return move(where, reason, False, blocked, data)
    # M0 (F-3): the moves are undone at one date, by the master's passage
    if dm == ds and moves() > 0:
        return move("master", "ai_moves_undo", False, data=(moves(),))
    # M0, R167 (M6 review D1): club B's market is carried at one date, by the master's passage
    if dm == ds and bought() > 0:
        return move("master", "b_market_carry", False, data=(bought(),))
    # M6 review point 3 item 6: club B returned with the market carried, the base without it:
    # the slave's loop before any world advances (else the master's AI may move a carried
    # player first: `market_master_moved`)
    if dm == ds and b_digest is not None and b_digest == overlay.club_digest(slave, b):
        due = _loop_due(slave, a, b, base, pending_deals)
        if due:
            return move("slave", "b_market_loop", False, data=(due,))
    # 3d (T12): both at 30/06 - the passage with tables as always, then the master changes
    if dm == end and ds == end:
        if b_digest is None or b_digest != overlay.club_digest(slave, b):
            return move("master", "season_sync", False)                   # the return first
        if base_date is None or base_date < end:
            return move("slave", "season_sync", False)                    # then the slave's sync
        return move("master", "season_master_change", True)
    # C (F-3): after a clash, by the advice
    leg = get_leg()
    if leg is not None:
        if leg.code:
            return move("master", "", False, leg.code, leg.data)
        return move("slave", "clash_jump", False, data=leg.data)
    # W (F-3): the master already past a barrier; the slave walks
    if dm > ds:
        if (u is None or u >= dm) and moves() > 0:                              # W1
            return slave_move("ai_moves_meet", (moves(), dm) + dc_part)
        if (u is None or u >= dm) and bought() > 0:                             # W1, R167
            return slave_move("b_market_meet", (bought(), dm) + dc_part)
        lived = gate.lived_day_crossed(ds, dm)
        days = sorted((f.data[1], f.data[0]) for f in loan_stops if ds <= f.data[1] < dm)
        if lived is not None and (not days or lived <= days[0][0]):            # W2, F wins a tie
            if guard(lived):
                return slave_move("boundary", (lived,) + dc_part)
        elif days and guard(days[0][0]):
            return slave_move("loan_end_first", days[0] + dc_part)
    # 4
    if eff is not None and not against_a:
        w = matches.detail(world, eff.number)
        if w is None or (w.home, w.away) != (eff.home, eff.away):
            if stop < eff.date and _before_master_b_match(master, b, stop):
                return barrier(move("master", "b_fixture_unknown", True))
            return move("master", "b_fixture_unknown", False, "b_fixture_conflict", (eff.number,))
    # 5
    if against_a:
        w = matches.detail(world, eff.number)
        if w is None or (w.home, w.away) != (eff.home, eff.away):     # P9: a draw only the slave has
            return move("master", "b_fixture_unknown", False, "b_fixture_conflict", (eff.number,))
        dc = eff.date
        if dm < dc:
            if not _before_master_b_match(master, b, stop, a):  # P12: an unreturned B match first
                return catch_up()
            return barrier(move("master", "clash", True))
        if dm == dc and ds == dc:
            if b_digest is not None and b_digest == overlay.club_digest(slave, b):
                return move("master", "clash", True)
            return move("master", "return_before_clash", False)
        if dm == dc and ds < dc:
            return move("slave", "align_before_clash", False)
        raise SyncError("clash #%d of %s still unplayed with the master at %s and the slave at %s"
                        % (eff.number, dc, dm, ds))
    # 6 (F-3: guarded, + dc)
    for f in sorted(datetime.date(ds.year, m, d) for m, d in L.PERIOD_LAST_DAYS):
        if ds <= f < stop:
            if guard(f):
                return slave_move("boundary", (f,) + dc_part)
            break
    # 7 (F-3: waits for the meeting while moves wait with the master behind)
    latest = _latest_played(slave, b)
    if (latest is not None and latest.comp != league and latest.date >= ds
            and not (dm < ds and (moves() > 0 or bought() > 0))):
        return slave_move("cup_day")
    # 8 (F-3: B's match on the slave's day while moves wait, the master not past it)
    if (dm < ds and eff is not None and eff.date == ds and stop <= ds
            and (stop == ds or turns.first_stop_after(master, stop) >= ds)       # R177: one stop only
            and (moves() > 0 or bought() > 0)):
        # R167 (M6 D1): club B's market waits the same way; its count third, only when there is one
        return move("slave", "b_match_meet", False,
                    data=(ds, moves()) + ((bought(),) if bought() else ()))
    if eff is not None and eff.date <= stop:
        return slave_move("b_match_first")
    # 9
    return barrier(catch_up())
