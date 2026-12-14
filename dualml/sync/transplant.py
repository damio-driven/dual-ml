"""Transplant recipes: whole blocks in, the block to write out (reference sec 4).

Inputs are never mutated. A recipe that cannot run safely raises SyncError and
returns nothing. The live pointer of the receiving block is never changed.
"""
import datetime
import struct
from dataclasses import dataclass

from dualml import blockmap
from dualml.sync import SyncError, bmatches, clubs, layout as L, matches, order, overlay


@dataclass(frozen=True)
class LoopResult:
    """Output of `loop_slave`: the block to write and what the loop did."""
    block: bytearray
    days_jumped: int                  # master date - slave date, in days (0 = same date)
    # B's matches whose result part came from the slave: the master had them
    # unplayed, or played with another result part
    kept_b_matches: tuple[int, ...]
    daycal_changed: int               # per-day calendar entries changed by the rebuild
    agenda_changed: int               # agenda entries changed by the fix (same league only)
    recomputed: tuple[int, ...]       # competitions whose stat slots were recomputed
    skipped_b_matches: tuple[int, ...]  # B's matches played in the slave with no usable master record
    # B's matches the master's AI played (opponent not A) that the slave has not
    # played: non-empty only with `accept_ai_played` (the master went past a match of B)
    ai_played_b_matches: tuple[int, ...]
    # B's cup matches whose next-round side the slave holds and the block does not
    lost_cup_placements: tuple[int, ...]
    b_records_differ: int             # B's player records differing slave / master world (+0x113 ignored)
    b_squad_differs: bool             # B's squad parts differ slave / master world
    # kept_b_matches the master's world held played with another result part
    replaced_master_results: tuple[bmatches.Overwritten, ...]
    needs_timestate: bool             # jump out of deadline day: step 5 must be added


def _check_dates(master: bytes, slave: bytes) -> None:
    dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
    if dm is None or dm != ds:
        raise SyncError("the blocks are at different dates (master %s, slave %s)" % (dm, ds))


def _list_range(master: bytes, slave: bytes, comp: int) -> tuple[int, int]:
    """`comp`'s membership list in the slave; it must lie at the same offset in the master."""
    off = order.list_off(slave, comp)
    if order.list_off(master, comp) != off:
        raise SyncError("order list of competition 0x%X lies at other offsets in the two blocks" % comp)
    return off, off + len(order.members(slave, comp)) * L.ORDER_TOKEN


def _league_copy(master: bytes, slave: bytes, comp: int) -> list[tuple[int, int]]:
    """Ranges of `comp` to take from the slave: array, details and membership list.

    Each must lie at the same offset in both blocks, so the copy replaces the
    league's own bytes and nothing else.
    """
    ranges = order.league_ranges(slave, comp)
    if order.league_ranges(master, comp) != ranges:
        raise SyncError("competition 0x%X lies at other offsets in the two blocks" % comp)
    return [*ranges, _list_range(master, slave, comp)]


def _prepare(master: bytes, slave: bytes, a: int, b: int) -> tuple[int, bool]:
    """(B's league `L`, True when A plays `L` too) after the pair and date checks."""
    overlay.check_pair(master, slave, a, b)
    _check_dates(master, slave)
    return bmatches.league_case(master, slave, a, b)


def birth_slave(master: bytes, slave: bytes, a: int, b: int) -> bytearray:
    """Sec 4.a / 4.c: the slave's block at birth.

    Different leagues (sec 4.a):
    1-3. The master's block with the slave's user overlay (tail, formation,
         pointer, user markers of A and B).
    4-5. B's league `L` from the slave: matchday array, detail records and the
         membership list.
    6.   B's player records and squad parts from the slave.
    7.   B's per-day calendar rebuilt.

    Same league (sec 4.c, slave steps):
    1. The master's block with `L` reordered B-first (`order.reorder`).
    2. The slave's user overlay (as 4.a).
    3. `L`'s membership list from the slave (B first; same offset in both blocks).
    4. B's player records and squad parts from the slave.
    5. B's per-day calendar rebuilt.
    6. The agenda fix for B.
    """
    league, same = _prepare(master, slave, a, b)
    if same:
        lo, hi = _list_range(master, slave, league)
        out = overlay.start_from_master(order.reorder(master, league, b), slave, a, b)
        out[lo:hi] = slave[lo:hi]
        overlay.keep_club_players(out, slave, master, b)
        overlay.rebuild_daycal(out, b)
        overlay.fix_agenda(out, b)
        return out
    copy = _league_copy(master, slave, league)
    out = overlay.start_from_master(master, slave, a, b)
    for lo, hi in copy:
        out[lo:hi] = slave[lo:hi]
    overlay.keep_club_players(out, slave, master, b)
    overlay.rebuild_daycal(out, b)
    return out


def birth_master(master: bytes, slave: bytes, a: int, b: int) -> bytearray:
    """Sec 4.b / 4.c: the master's block at birth.

    Different leagues (sec 4.b): the master's block with, from the slave: `L`'s
    matchday array and detail records, `L`'s membership list (each at the same
    offsets in both blocks), B's player records and squad parts.
    Same league (sec 4.c): B's player records and squad parts only (`L` is the
    master's own); the slave must already hold the master's calendar in B-first
    order (born by `birth_slave` first): its `L` put back A-first must give the
    master's pairings (`bmatches.slave_world`), else SyncError. The pointer stays
    the master's.
    """
    league, same = _prepare(master, slave, a, b)
    if same:
        bmatches.slave_world(master, slave, a, b)
    copy = [] if same else _league_copy(master, slave, league)
    out = bytearray(master)
    for lo, hi in copy:
        out[lo:hi] = slave[lo:hi]
    overlay.keep_club_players(out, slave, master, b)
    return out


def _days_jumped(master: bytes, slave: bytes) -> int:
    """Days from the slave's date forward to the master's; a backward jump raises.

    Both dates are valid: `overlay.check_pair` refuses a block without one.
    """
    dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
    if dm < ds:
        raise SyncError("the master's date %s is earlier than the slave's %s: backward jump refused"
                        % (dm, ds))
    return (dm - ds).days


def _deadline_day(day: datetime.date) -> bool:
    return (day.month, day.day) in L.DEADLINE_DAYS


def deadline_jump(master: bytes, slave: bytes) -> bool:
    """A jump out of a transfer deadline day: the slave on 31/08 or 31/01 and the master
    later. `loop_slave` refuses it unless `allow_deadline_jump` (it needs `TIMESTATE`);
    `steps.slave_step` passes that flag only to its dry probe, when the turn rule sends the
    slave to live that day alone (`gate.lived_day_crossed`, F-2, R69, R70). A backward jump
    raises SyncError."""
    return _days_jumped(master, slave) > 0 and _deadline_day(blockmap.current_date(slave))


def loop_slave(master: bytes, slave: bytes, a: int, b: int, keep_b_players: bool = False, *,
               accept_ai_played: bool = False, allow_deadline_jump: bool = False) -> LoopResult:
    """Sec 4.d / 4.e: the slave's block after a loop transplant from the master.

    The master's date must be the slave's (sec 4.d) or later (sec 4.e date jump);
    an earlier master date raises SyncError (backward jump refused). A jump
    (master later) out of a transfer deadline day (slave on 31/08 or 31/01) needs
    `TIMESTATE` (sec 1.9.5, sec 4.e: hang without it), which this function does not
    write: it raises SyncError unless `allow_deadline_jump`, and then sets
    `needs_timestate` (the caller must add step 5).
    1. The master's block; same league: `L` reordered B-first (`order.reorder`),
       whose pairings must then equal the slave's (`slsync.py:cmd_loop_slave`).
    2. The slave's user overlay: tail, formation, pointer, user markers of A and B.
    3. Same league only: `L`'s membership list from the slave.
    4. The date unit from the master.
    Before step 6, B's matches that the master's AI played and the slave did not
       (`bmatches.ai_played_b_matches`, the same detection as
       `turns.master_passed_b_match`; the clash with A is not one) make the
       function raise SyncError listing them (sec 4.e "avoid" case, design sec
       5.4: the master went past a match of club B; restore the last pair copy).
       With `accept_ai_played` the block is built and they are listed in
       `ai_played_b_matches`; their bytes are the master's.
       B's records are compared too (before step 6 and before the optional copy):
       `b_records_differ` counts B's player slots (club field B in the slave or in
       the master) whose record differs between the slave and the output, byte
       +0x113 ignored; `b_squad_differs` says whether B's squad parts differ.
       Sec 4.d assumes the master already holds B's records as the slave has them
       (0 and False at the same date); otherwise, without `keep_b_players`, the
       slave's changes to B since the last same-date return are replaced by the
       master's version and the caller must stop or ask.
    6. B's matches played in the slave that `out` lacks (unplayed or another
       result part) keep the slave's result part (`bmatches.keep_b_results`):
       `kept_b_matches`. Under the correct order (return after every slave turn)
       the master already holds them and the tuple is empty: a non-empty tuple is
       always an anomaly (a skipped return when the master had them unplayed; a
       result counted twice in the master's world when it had another result,
       those also listed in `replaced_master_results`). Those with no usable
       record in the master (number missing, or other clubs there) are left out
       of the block and listed in `skipped_b_matches` (e.g. B's friendlies that
       only the slave holds).
    7. When step 6 touched B's league `L`: every club's stat slot of `L`
       recomputed from the detail records. No other competition is recomputed.
    `keep_b_players` (sec 4.e `--keep-b`): then B's player records and squad
       parts from the slave (`overlay.keep_club_players`, which refuses a player
       whose club differs between the worlds).
    Ruling R151: the contract end and wage of a loan between A and B that lasts in both
       worlds are the lending world's (`overlay.keep_loan_owners`), with or without
       `keep_b_players`.
    8. B's per-day calendar rebuilt; same league: the agenda fix for B.
    Last, cup placements (sec 1.6, sec 4.f step 6): the slave's game placed the
    winners of B's cup matches it played; the output takes the master's array
    and details, so B's cup matches with a next-round side the slave holds and
    the output does not are listed in `lost_cup_placements` (place them in the
    master first: `returnb.place_cup_winners`).
    Step 5 (`TIMESTATE`) and step 9 (outside region) are not done here.
    """
    overlay.check_pair(master, slave, a, b)
    days = _days_jumped(master, slave)
    needs_timestate = deadline_jump(master, slave)
    if needs_timestate and not allow_deadline_jump:
        raise SyncError("the slave is on deadline day %s and the master is %d days later: a jump "
                        "out of deadline day needs TIMESTATE, not written here"
                        % (blockmap.current_date(slave), days))
    world, league, same = bmatches.master_world(master, slave, a, b)
    ai_played = bmatches.ai_played_b_matches(world, slave, a, b)
    if ai_played and not accept_ai_played:
        raise SyncError("the master's AI played club B's matches %s that the slave did not play"
                        % ", ".join(str(n) for n in ai_played))
    out = overlay.start_from_master(world, slave, a, b)
    if same:
        lo, hi = _list_range(master, slave, league)
        out[lo:hi] = slave[lo:hi]
    overlay.copy_date(out, master)
    records_differ, squad_differs = overlay.club_player_differences(out, slave, master, b)
    done = bmatches.keep_b_results(out, slave, b)
    recomputed: tuple[int, ...] = ()
    if league in done.comps:
        clubs.apply_table(out, league)
        recomputed = (league,)
    if keep_b_players:
        overlay.keep_club_players(out, slave, master, b)
    # R151 (owner, 10/12/2026): a lasting loan's contract end and wage are its lending
    # world's, whatever `keep_b_players`: the master's for A's players at B, the slave's
    # for B's players at A
    overlay.keep_loan_owners(out, master, slave, a, b)
    daycal = overlay.rebuild_daycal(out, b)
    agenda = overlay.fix_agenda(out, b) if same else 0
    lost = bmatches.lost_placements(slave, bytes(out), b, league)
    return LoopResult(out, days, done.kept, daycal, agenda, recomputed, done.skipped, ai_played,
                      lost, records_differ, squad_differs, done.overwritten, needs_timestate)


@dataclass(frozen=True)
class SeasonResult:
    """Output of `season_slave`: the block to write and what the recipe did."""
    block: bytearray
    league: int                       # B's league `L` in the master (the new season's draw)
    same_league: bool                 # A plays `L` too
    reordered: int                    # matchdays of `L` whose first record changed (B first)
    list_swapped: bool                # `L`'s order list was changed (a swap was made)
    daycal_changed: int               # per-day calendar entries changed by the rebuild


class SeasonRefused(SyncError):
    """T14: a refusal of the season transplant that the owner is told in plain words
    (`gate.sync_error` turns it into the stop `code`, data `data`) instead of the generic
    technical sentence: T13 review S1 (`season_not_masters_draw`) and S3 (`season_list_shape`)."""

    def __init__(self, code: str, data: tuple, message: str):
        super().__init__(message)
        self.code, self.data = code, data


def _swap_in_list(out: bytearray, comp: int, first: int, second: int) -> bool:
    """Swap the entries holding the tokens `first` and `second` in `comp`'s order list of `out`;
    True when the list changed. A token that is not in the list raises SyncError."""
    lo = order.list_off(bytes(out), comp)
    count = len(order.members(bytes(out), comp))
    tokens = list(struct.unpack_from("<%dI" % count, out, lo))
    for token in (first, second):
        if token not in tokens:
            raise SyncError("club 0x%X is not in the order list of competition 0x%X" % (token, comp))
    i, j = tokens.index(first), tokens.index(second)
    if i == j:
        return False
    tokens[i], tokens[j] = tokens[j], tokens[i]
    struct.pack_into("<%dI" % count, out, lo, *tokens)
    return True


def _b_to_entry_0(out: bytearray, league: int, b: int) -> bool:
    """T13 review n1: the one recipe of "the master's draw, B first, B at entry 0 of the order
    list" for the different-league pair (W-A: Wrexham was entry 18; T3: already 0): swap B with
    the club at entry 0 of `league`'s list in `out`. True when the list changed. `season_slave`
    (the slave's block) and `season_master` (the guard on its source) both use it, so that the
    two cannot drift apart."""
    entry0 = struct.unpack_from("<I", out, order.list_off(bytes(out), league))[0]
    return _swap_in_list(out, league, entry0, b)


def season_slave(master: bytes, slave: bytes, a: int, b: int, keep_b_players: bool = False, *,
                 allow_skipped_change: bool = False) -> SeasonResult:
    """Task 17 (Phase 4), step 4b: the slave's block at the season change (sec 4 of the
    reference "season-change transplant"; run on the game as `ssntransplant.py --write`, stage 17
    section 2.4, same league, and as stage 20f-1's `ssnw`, different leagues, R = 36).

    `master` = the master's photograph at 01/07 after its own change; `slave` = the live slave at
    the same date after its own change. Both at the same date, else SyncError, unless
    `allow_skipped_change` (the T3 case: the slave jumped across the change from inside the
    season; never passed by product code, the stage-13 golden only), which needs the master not
    earlier than the slave. Steps:
    1. `L` = B's league in the master, the new season's draw.
    2. World = the master with `L` reordered B-first (`order.reorder`): R matchdays change, 36 of
       38 for Roma + Wrexham and for Roma + Cagliari, 0 when B is already first (T3). Same league
       or not, the same reorder.
    3. `overlay.start_from_master(world, slave, a, b)`: the master's whole block; the slave's
       tail (the objective table included, R142), user formation and both user clubs' markers;
       the live pointer never written.
    4. `L`'s order list, in the master's: same league, A and B swapped (T1: "live user at 5 ->
       0"); different leagues, B swapped with entry 0 (W-A: Wrexham was entry 18; T3: already 0).
       `list_swapped` = a swap changed the list.
    5. `overlay.copy_date`; TIMESTATE never.
    6. `keep_b_players` True: B's player records and squad parts from the slave
       (`overlay.keep_club_players`, which refuses a player whose club differs between the
       worlds); the product passes False: B's records are the master's, as T1 ran.
    7. `overlay.rebuild_daycal(out, b)` (the season rule, Task 3b).
    Inputs are never mutated. Not done here: the table copy (a region), the master's league leg
    (`season_master`), any write into a game."""
    overlay.check_pair(master, slave, a, b)
    dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
    if dm is None or ds is None:
        raise SyncError("a block has no valid current date (master %s, slave %s)" % (dm, ds))
    if allow_skipped_change:
        if dm < ds:
            raise SyncError("the master's date %s is earlier than the slave's %s" % (dm, ds))
    elif dm != ds:
        raise SyncError("the worlds are at different dates (master %s, slave %s): both must stand "
                        "at the date of the season change" % (dm, ds))
    league = matches.league_of(master, b)
    if league is None:
        raise SyncError("club 0x%X has no league in the master" % b)
    same = matches.league_of(master, a) == league
    reordered = sum(1 for md in matches.league_matchdays(master, league)
                    if any(b in (f.home, f.away) for f in md.fixtures)
                    and not any(f.position == 0 and b in (f.home, f.away) for f in md.fixtures))
    world = order.reorder(master, league, b)
    out = overlay.start_from_master(world, slave, a, b)
    if same:
        lo = order.list_off(bytes(out), league)
        if struct.unpack_from("<I", out, lo)[0] != a:
            # T13 review S3: only "A at entry 0" has been seen (stage 17, stage 20e); where B should
            # go otherwise is unknown, so stop instead of guessing.
            raise SeasonRefused("season_list_shape", (a, league),
                                "unseen list shape: club 0x%X is not entry 0 of the order list of "
                                "competition 0x%X in the master" % (a, league))
        swapped = _swap_in_list(out, league, a, b)
    else:
        swapped = _b_to_entry_0(out, league, b)
    overlay.copy_date(out, master)
    if keep_b_players:
        overlay.keep_club_players(out, slave, master, b)
    daycal = overlay.rebuild_daycal(out, b)
    return SeasonResult(out, league, same, reordered, swapped, daycal)


def season_master(master: bytes, season_block: bytes, a: int, b: int) -> bytearray:
    """Task 17 (Phase 4), row 3f: the master's block with B's league `L` written from the written
    season block (the slave's, B first): `L`'s matchday array, detail records and order list
    (`_league_copy`), nothing else. No player record, no squad part (stage 20f-1b: the S1m
    first attempt wrote 29 stale `+0x113` bytes when it copied B's records). Different leagues
    only (a same-league master holds `L` as it is): SyncError otherwise. The master must stand
    at the season block's date (the 01/07 photograph): a later master would lose its own played
    records of `L`, an earlier one is not at the change; either raises SyncError. With R = 0
    (B already first in the master's draw) the result equals the input. Inputs never mutated."""
    for what, block in (("master", master), ("season block", season_block)):
        if not blockmap.is_consistent(block):
            raise SyncError("the %s is not a loaded career" % what)
    dm, ds = blockmap.current_date(master), blockmap.current_date(season_block)
    if dm is None or dm != ds:
        raise SyncError("the master is at %s, the season block at %s: the master leg is written "
                        "only into the master of the same date" % (dm, ds))
    league = matches.league_of(season_block, b)
    if league is None:
        raise SyncError("club 0x%X has no league in the season block" % b)
    if matches.league_of(master, a) == league:
        raise SyncError("clubs 0x%X and 0x%X play the same league: the master leg is for different "
                        "leagues only" % (a, b))
    # T13 review S1: the source must be the league the master itself gives (owner's Q1 = A: the
    # master's calendar, B first, B at entry 0 of the list), not any season block, the slave's own
    # draw included.
    from dualml.sync import season          # late: season imports gate, which imports this module
    expected = bytearray(order.reorder(master, league, b))
    _b_to_entry_0(expected, league, b)
    # (the members need no check of their own: they are read from the array, which the byte
    # comparison covers, and `list_off` needs the list to match them)
    if not season.league_bytes_equal(bytes(expected), season_block, league):
        raise SeasonRefused("season_not_masters_draw", (b, league),
                            "the season block's league 0x%X is not the master's own draw with club 0x%X "
                            "first: the master's calendar is the one that counts" % (league, b))
    out = bytearray(master)
    for lo, hi in _league_copy(master, season_block, league):
        out[lo:hi] = season_block[lo:hi]
    return out
