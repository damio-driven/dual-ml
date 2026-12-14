"""The season's end as the product sees it (Phase 4: Task 15 light and Task 17).

Task 15 light (T12, 14/12/2026): two read-only facts, the coach's `sacked` flag and how many league
matches a club has left (the generic objective reminder, Q5 = B). The owner decided (R143, choice 3)
that DualML does not watch places or zones: no standing, no table, no objective is read here.
Task 17 (T13, 14/12/2026): the comparison before the season-change transplant (`change_check`,
`same_promotions`, `league_comps`), club B's squad at the change (`squad_change`) and the proof that
the master holds the slave's league (`league_bytes_equal`). The transplants themselves are
`transplant.season_slave` and `transplant.season_master`.
Pure: whole blocks in, plain values out; inputs are never mutated.
"""
from collections.abc import Iterable

from dualml import blockmap
from dualml.sync import (SyncError, bmatches, check_size, clubs, gate, layout as L, matches,
                         order, standings)


def sacked(block: bytes) -> bool:
    """True when the user coach's spell holds the sacked bit (`layout.SPELL_SACKED_OFF`). One
    byte, read before anything else of a world (a sacked master has two regions, row 17 of the
    proposal's section B): the pair ends there. SyncError when the block is not a whole block."""
    check_size(block)
    return bool(block[L.SPELL_SACKED_OFF] & L.SPELL_SACKED_BIT)


def league_left(block: bytes, club: int) -> int | None:
    """The league matches `club` has still to play in `block` (its unplayed records of its own
    league competition, the cups and friendlies left out); None when it has no league."""
    league = matches.league_of(block, club)
    if league is None:
        return None
    return sum(1 for d in matches.club_details(block, club) if d.comp == league and not d.played)


def objective_reminder(master: bytes, slave: bytes, a: int, b: int) -> tuple[str, int] | None:
    """Q5 = B: (role, left) of the first club exactly `SACKING_WARN_LEFT` league matches from
    its league's end, each club in its own world, the slave's club first; None when neither
    is. Generic, whatever the place: the objective table is never read. A world whose league
    cannot be read gives no reminder (the turn rule's own rows raise for such a pair)."""
    for role, block, club in (("slave", slave, b), ("master", master, a)):
        try:
            left = league_left(block, club)
        except SyncError:
            continue
        if left == L.SACKING_WARN_LEFT:
            return role, left
    return None


def league_equal(master: bytes, slave: bytes, b: int) -> bool:
    """T12, Task 16 (row 3f): True when the master holds club B's league `L` (the slave's) as the
    slave does: the same matchday records, in the same places, with the same numbers and clubs
    (`bmatches.league_pairings`; dates and results are not compared: the master's own game
    plays its results, and the days are the master's). Read only. SyncError when B has no
    league in the slave. A different-league pair after the season change: False until the
    master leg has written the slave's calendar of `L` into the master (stage 20f)."""
    league = matches.league_of(slave, b)
    if league is None:
        raise SyncError("club 0x%X has no league in the slave" % b)
    return bmatches.league_pairings(master, league) == bmatches.league_pairings(slave, league)


def league_bytes_equal(master: bytes, slave: bytes, comp: int) -> bool:
    """Task 17 (T13): True when competition `comp` is byte for byte the same in the two blocks: its
    matchday array range, its detail records range and its order list (`transplant._league_copy`'s
    three ranges). The ranges must lie at the same offsets in both blocks, else False (a calendar
    written elsewhere is not equal); a competition without a league range raises SyncError.
    Read only. The stronger sibling of `league_equal` (which compares pairings by B's club): the
    master leg's own proof, plan Task 17's `league_equal(master, slave, L)`."""
    ranges = order.league_ranges(slave, comp)
    if order.league_ranges(master, comp) != ranges:
        return False
    off = order.list_off(slave, comp)
    if order.list_off(master, comp) != off:
        return False
    span = [*ranges, (off, off + len(order.members(slave, comp)) * L.ORDER_TOKEN)]
    return all(master[lo:hi] == slave[lo:hi] for lo, hi in span)


def league_comps(block: bytes) -> tuple[int, ...]:
    """Task 17 (T13): the leagues of `block`, in competition order: the competitions of its matchday
    array in which some club has at least `LEAGUE_MIN_RECORDS` records, the definition of
    `matches.league_of` (proven). The two-club qualifier ties, which the two worlds draw each for
    itself at the change (stage 20e: `0x0402` ... `0x2002`, eight, 2 clubs and 1 matchday), are no
    league and so are left out. Measured on `e_M_0701`: 99 competitions in the array, 21 leagues,
    none of the eight among them."""
    records: dict[int, dict[int, int]] = {}
    for md in matches.matchdays(block):
        per_club = records.setdefault(md.comp, {})
        for f in md.fixtures:
            for club in (f.home, f.away):
                per_club[club] = per_club.get(club, 0) + 1
    return tuple(sorted(comp for comp, per_club in records.items()
                        if max(per_club.values()) >= L.LEAGUE_MIN_RECORDS))


def same_promotions(master: bytes, slave: bytes, comps: Iterable[int]) -> list[int]:
    """Task 17: the competitions of `comps` whose member set (`order.members`) differs between the
    two blocks, in the order given. A competition one block does not hold has no members there:
    it differs unless both are empty."""
    return [c for c in comps if order.members(master, c) != order.members(slave, c)]


def change_check(master: bytes, slave: bytes, master_region: bytes | None, slave_region: bytes | None,
                 comps: Iterable[int]) -> list[gate.Finding]:
    """Task 17, step 4a: what must hold before the season transplant. Empty list = the comparison
    holds. In this order:
    1. the dates differ (a world moved between the advice and the write): stop `season_past_meeting`,
       data `(slave's date, master's date)`; nothing else is compared. The seasons of two blocks
       with the same date are the same (`standings.season_year`): no separate check;
    2. `same_promotions` not empty: stop `promotions_differ`, data = the competitions;
    3. a region None: stop `season_no_tables`;
    4. both regions there and `standings.plan_copy` holds a SKIP or a COPY_DIR: stop
       `season_tables_moved`, data `(their count,)`.
    Stops 2 to 4 are all reported when they all hold."""
    ds, dm = blockmap.current_date(slave), blockmap.current_date(master)
    if ds is None or dm is None:
        raise SyncError("a block has no valid current date (master %s, slave %s)" % (dm, ds))
    if ds != dm:
        return [gate.Finding("season_past_meeting", gate.STOP, (ds, dm))]
    found = []
    moved = same_promotions(master, slave, comps)
    if moved:
        found.append(gate.Finding("promotions_differ", gate.STOP, tuple(moved)))
    if master_region is None or slave_region is None:
        found.append(gate.Finding("season_no_tables", gate.STOP))
    else:
        bad = [v for v in standings.plan_copy(master_region, slave_region)
               if v.verdict in (standings.SKIP, standings.COPY_DIR)]
        if bad:
            found.append(gate.Finding("season_tables_moved", gate.STOP, (len(bad),)))
    return found


def _club_in(block: bytes, slot: int, player: int) -> int:
    """The club field of record `slot` of `block`; SyncError unless the slot holds `player`."""
    found = clubs.player_id(block, slot)
    if found != player:
        raise SyncError("slot %d holds player %d, expected %d" % (slot, found, player))
    return clubs.player_club(block, slot)


def squad_change(master: bytes, slave: bytes, base: bytes | None, b: int
                 ) -> tuple[tuple[int, ...], tuple[gate.Finding, ...]]:
    """Task 17: club B's squad at the season change, by player id (`clubs.squad`, slots masked), in
    the master, the slave and `base` (the block the slave received at 30/06):
    - in the master's and the base's B, not in the slave's: the slave's pending agreement was
      executed by its own change (stage 17: Kofler, Trepy, Sulev, Akarakiri; stage 20e: three
      players): the player is in the first tuple, in id order; the master is the world (design
      section 9, decision 1) and he comes back into B's squad with the transplant;
    - in the base's and the slave's B, not in the master's: stop `ai_move_at_change` (player,):
      the master's AI took him since 30/06;
    - in the master's B only: stop `ai_move_at_change` (player,): the master's AI brought him;
    - in the slave's B only: stop `slave_arrival` (player, his club in the master), as Task 6.
    `base` None with any difference: one stop `ai_move_no_base` (the number of players), and no
    first tuple. Stops in player-id order. A slot that holds another player than the squad says
    raises SyncError."""
    in_master = {pid: slot for slot, pid in clubs.squad(master, b)}
    in_slave = {pid: slot for slot, pid in clubs.squad(slave, b)}
    in_base = {pid for _, pid in clubs.squad(base, b)} if base is not None else set()
    agreed: list[int] = []
    stops: list[gate.Finding] = []
    unbased = 0
    for pid in sorted(set(in_master) | set(in_slave)):
        m, s = pid in in_master, pid in in_slave
        if m and s:
            continue
        if base is None:
            unbased += 1
        elif m and pid in in_base:
            agreed.append(pid)
        elif s and pid in in_base:
            stops.append(gate.Finding("ai_move_at_change", gate.STOP, (pid,)))
        elif m:
            stops.append(gate.Finding("ai_move_at_change", gate.STOP, (pid,)))
        else:
            stops.append(gate.Finding("slave_arrival", gate.STOP,
                                      (pid, _club_in(master, in_slave[pid], pid))))
    if unbased:
        return (), (gate.Finding("ai_move_no_base", gate.STOP, (unbased,)),)
    return tuple(agreed), tuple(stops)


def find_copy(store, name: str, sha256: str, after: int | None = None) -> int | None:
    """T12, Task 16 (RM1): the number of the newest complete copy of `store` (a
    `backups.BackupStore`) whose file `name` has `sha256`, looking only above copy `after`
    (None: every copy). It is the copy a restore text names: «Ripristina» restores both slots
    and the world of that copy holds the master as it was at 01/07 (the hash checked, never
    the newest copy taken blindly). None when there is none. `fileio.Unreadable` and OSError
    of the store propagate."""
    for version in sorted(store.list(), key=lambda v: v.number, reverse=True):
        if after is not None and version.number <= after:
            break
        if version.incomplete:
            continue
        held = store.hashes(version.number)
        if held is not None and held.get(name) == sha256:
            return version.number
    return None


def departures(master: bytes, slave: bytes, base: bytes | None, b: int) -> tuple[int, ...]:
    """T14 (R187 (c)): the players club B lost in the slave at its own change by an agreement the
    owner accepted there (`squad_change`'s first tuple), when nothing else differs in B's squads;
    () when there are none, no base, or `squad_change` stops (the season step reports those). Such
    players are carried into the master before the transplant (`steps.season_carry_step`), so that
    the transplant does not bring them back into B with a lone `STATUS_LEFT` row."""
    if base is None:
        return ()
    agreed, stops = squad_change(master, slave, base, b)
    return () if stops else agreed


def coach_stop(master: bytes, slave: bytes, a: int, b: int) -> list[gate.Finding]:
    """Task 18a: the user club of a world is not the club the pair is bound to (the coach took
    another job): stop `coach_changed_club` (role, club token now), the slave's first. Read only,
    before `overlay.check_pair`, which would raise a plain SyncError. A block that is not whole
    gives no finding (the caller's own check raises)."""
    found = []
    for role, block, club in (("slave", slave, b), ("master", master, a)):
        try:
            check_size(block)
            user = blockmap.user_club_token(block)
        except SyncError:
            continue
        if user != club:
            found.append(gate.Finding("coach_changed_club", gate.STOP, (role, user)))
    return found


def playoffs_stop(master: bytes, slave: bytes, a: int, b: int) -> list[gate.Finding]:
    """Task 18a (Q2 = A): a club that is a member of a promotion play-off competition
    (`layout.PLAYOFF_COMPS`) in its own world: stop `playoffs_not_covered` (role,), the slave's
    first. The pair ends there: each world plays its own play-offs and the 30/06 sync would carry
    the master's winner over a promotion won in the slave."""
    found = []
    for role, block, club in (("slave", slave, b), ("master", master, a)):
        if any(club in order.members(block, comp) for comp in L.PLAYOFF_COMPS):
            found.append(gate.Finding("playoffs_not_covered", gate.STOP, (role,)))
    return found


def case_stops(master: bytes, base: bytes | None, a: int, b: int) -> list[gate.Finding]:
    """Task 18a, read at the season change (the master's new world against `base`, the 30/06 block
    the slave received): a club of the pair in a lower league than at 30/06
    (`layout.LEAGUE_LEVEL`; a league not listed counts as unseen when it changed): stop
    `season_case_unseen` (role, club token), the slave's first, no write; the two clubs in one
    league after the change when they were not before, or the reverse: `league_case_changed`.
    Nothing without a base (the other stops say so)."""
    if base is None:
        return []
    found = []
    for role, club in (("slave", b), ("master", a)):
        before, after = matches.league_of(base, club), matches.league_of(master, club)
        if before is None or after is None or before == after:
            continue
        lv = L.LEAGUE_LEVEL
        if before not in lv or after not in lv or lv[after] > lv[before]:
            found.append(gate.Finding("season_case_unseen", gate.STOP, (role, club)))
    same_before = matches.league_of(base, a) == matches.league_of(base, b)
    same_after = matches.league_of(master, a) == matches.league_of(master, b)
    if same_before != same_after:
        found.append(gate.Finding("league_case_changed", gate.STOP, (same_after,)))
    return found
