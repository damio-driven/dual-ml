"""The master AI's moves on club B: their classification and their undo (sec 4.h).

In the master world club B is run by the game's AI, which buys, sells and loans
B's players in the transfer windows (stage 13 sec 5). Each difference between B's
squads in the master, in the slave and in the base (the world the slave last
received) is classified by player id: an AI move is undone at the slave's date
(`undo`, a port of tools/pqundo.py); anything else is a stop. Inputs are never
mutated; `undo` returns a new block.
"""
import datetime
import struct
from dataclasses import dataclass

from dualml import blockmap
from dualml.sync import SyncError, check_size, clubs, gate, layout as L, squads

ARRIVAL, DEPARTURE = "arrival", "departure"


@dataclass(frozen=True)
class AiMove:
    """One move of the master's AI on club B. `kind`: "arrival" (the AI brought the
    player to B: `club_now` is B, `club_back` his club in the base) or "departure"
    (the AI took him from B: `club_now` his club in the master, `club_back` B).
    `slot` is the player's record slot (the squad entry's low u16)."""
    slot: int
    player: int
    kind: str
    club_now: int
    club_back: int


def _members(block: bytes, b: int) -> dict[int, int]:
    """{player id: slot} of B's squad in `block` (slot masked, `clubs.squad`)."""
    return {pid: slot for slot, pid in clubs.squad(block, b)}


def _club_of(block: bytes, slot: int, player: int, what: str) -> int:
    """The club field of `slot` in `block`; SyncError unless the slot holds `player`."""
    found = clubs.player_id(block, slot)
    if found != player:
        raise SyncError("slot %d holds player %d in the %s, expected %d" % (slot, found, what, player))
    return clubs.player_club(block, slot)


def classify(master: bytes, slave: bytes, base: bytes | None, a: int, b: int,
             explained: frozenset[int] = frozenset()
             ) -> tuple[tuple[AiMove, ...], tuple[gate.Finding, ...]]:
    """(the AI's moves, the stops) of the differences between B's squads.

    Every player id in B's squad of the master or of the slave (master's order, then
    the slave's) is classified by the first row that applies ("club in X" = the club
    field of his record in X):
    1. in `explained` (a deal on record): nothing;
    2. in the master's B and at A in the slave, or not in the master's B and at A in
       the master: stop `user_clubs_deal` (player, club in master, club in slave), a
       deal between the two user clubs made in the game's menus;
    3. in the master's B, not in the slave's nor in the base's: an arrival, back to
       his club in the base;
    4. not in the master's B, in the slave's and in the base's: a departure from his
       club in the master, back to B;
    5. in the master's B, not in the slave's, in the base's: stop `slave_departure`
       (player, club in slave);
    6. not in the master's B, in the slave's, not in the base's: stop `slave_arrival`
       (player, club in master).
    A player in both B squads is no difference. Without a base (`base` None) rows 3-6
    cannot be told apart: any of them gives one stop `ai_move_no_base` (the number of
    players) and no move. The stops come in player order. Raises SyncError for a
    block that is not whole or a player whose slot holds another id in a block.
    """
    check_size(master, "master block")
    check_size(slave, "slave block")
    if base is not None:
        check_size(base, "base block")
    in_master, in_slave = _members(master, b), _members(slave, b)
    in_base = _members(base, b) if base is not None else {}
    moves: list[AiMove] = []
    stops: list[gate.Finding] = []
    unbased = 0
    order = list(in_master) + [pid for pid in in_slave if pid not in in_master]
    for pid in order:
        m, s = pid in in_master, pid in in_slave
        if pid in explained or (m and s):
            continue
        slot = in_master[pid] if m else in_slave[pid]
        club_m = _club_of(master, slot, pid, "master")
        club_s = _club_of(slave, slot, pid, "slave")
        if (m and club_s == a) or (not m and club_m == a):
            stops.append(gate.Finding("user_clubs_deal", gate.STOP, (pid, club_m, club_s)))
            continue
        if base is None:
            unbased += 1
            continue
        was = pid in in_base
        if m and not was:
            moves.append(AiMove(slot, pid, ARRIVAL, b, _club_of(base, slot, pid, "base")))
        elif not m and was:
            moves.append(AiMove(slot, pid, DEPARTURE, club_m, b))
        elif m:
            stops.append(gate.Finding("slave_departure", gate.STOP, (pid, club_s)))
        else:
            stops.append(gate.Finding("slave_arrival", gate.STOP, (pid, club_m)))
    if unbased:
        stops.append(gate.Finding("ai_move_no_base", gate.STOP, (unbased,)))
    return tuple(moves), tuple(stops)


TRANSIT = "transit"


@dataclass(frozen=True)
class MarketMove:
    """One deal of club B with a third club made in the slave world (ruling R167,
    b-market-design.md sec 3): the master is to hold the player as the slave does.
    `kind`: "departure" (B's player in the base, gone in the slave: rows 6 and 8),
    "arrival" (in the slave's B, never in the base's: row 7) or "transit" (bought and
    sold again by B between two syncs: row 9). `club_master` / `club_slave`: his club
    field in each world (`L.NO_TOKEN` for none). `slot` is his record slot."""
    slot: int
    player: int
    kind: str
    club_master: int
    club_slave: int


@dataclass(frozen=True)
class Differences:
    """`differences`' answer: the master AI's moves, the slave's market moves, the stops, and
    the notes (M6 re-check R1-R3: a slave's move left as the master has it, told)."""
    ai: tuple[AiMove, ...]
    market: tuple[MarketMove, ...]
    stops: tuple[gate.Finding, ...]
    notes: tuple[gate.Finding, ...] = ()


def _listed(block: bytes, club: int, player: int) -> bool:
    return player in [pid for _, pid in clubs.squad(block, club)]


def _list_agrees(block: bytes, player: int, club: int, b: int) -> bool:
    """The record's club field `club` and the squad lists agree on `player`: he is in B's
    list exactly when `club` is B, and in `club`'s list when `club` is another club. A free
    agent (`L.NO_TOKEN`) needs no list (national-team lists are never read)."""
    if _listed(block, b, player) != (club == b):
        return False
    return club in (b, L.NO_TOKEN) or _listed(block, club, player)


def joined(block: bytes, slot: int) -> datetime.date | None:
    """The date the player of `slot` joined his club (+0x138), None when not a date."""
    return blockmap.date_at(block, L.player_off(slot) + L.PLAYER_JOINED)


def _later(slave: bytes, master: bytes, slot: int) -> bool:
    """The slave's record of `slot` joined (+0x138) after the master's (a master record with
    no joined date counts as the earliest): only then is the slave's deal the later one."""
    js, jm = joined(slave, slot), joined(master, slot)
    return js is not None and (jm is None or js > jm)


def _base_club(base: bytes, slot: int, player: int) -> int | None:
    """His club field in the base, None when the base's slot holds another id."""
    return clubs.player_club(base, slot) if clubs.player_id(base, slot) == player else None


def _market(master: bytes, slave: bytes, a: int, b: int, slot: int, player: int, kind: str,
            club_m: int, club_s: int) -> MarketMove | gate.Finding:
    """The market move of one candidate, or its refusal (sec 3): at A in the slave, a
    deal between the two clubs (`user_clubs_deal`, as before R167); at A in the master,
    the owner as A took the same player (`market_clash_a`); a record whose club field
    and squad lists disagree in either world, a move the game has not finished writing
    (`market_half_written`, player, world: item 51, wait one day)."""
    if club_s == a:
        return gate.Finding("user_clubs_deal", gate.STOP, (player, club_m, club_s))
    if club_m == a:
        return gate.Finding("market_clash_a", gate.STOP, (player,))
    for world, block, club in (("master", master, club_m), ("slave", slave, club_s)):
        if not _list_agrees(block, player, club, b):
            return gate.Finding("market_half_written", gate.STOP, (player, world))
    return MarketMove(slot, player, kind, club_m, club_s)


def differences(master: bytes, slave: bytes, base: bytes | None, a: int, b: int,
                explained: frozenset[int] = frozenset()) -> Differences:
    """Ruling R167 (b-market-design.md sec 3): club B's differences between the three
    worlds, with the slave's deals with third clubs as market moves instead of stops.

    `classify` runs first (its rows 1-4 unchanged: deals explained, `user_clubs_deal`,
    the master AI's arrivals and departures, `ai_move_no_base` without a base). Then:
    - its stop `slave_departure` (in the master's and the base's B, not in the slave's:
      row 6) is a market move "departure"; its stop `slave_arrival` (in the slave's B
      only: row 7) a market move "arrival";
    - its stop `user_clubs_deal` of a player outside the master's B, at A in the master,
      whom the base holds at a third club or free, is `market_clash_a` (the owner as A
      signed the player B signed in the slave);
    - with a base, row 8: a player of the base's B in neither world's B, not explained,
      whose club differs between the worlds or whose slave record joined later
      (+0x138) than the master's: a market move "departure" (the master's AI sold him
      while the slave sold him elsewhere: the slave world owns B). M6 review D2 as corrected
      by R1: when the master's record is not older, the clubs differing, it is carried only
      when the master's +0x130 is B and the slave has him at a club (the master's AI sold
      B's player out of B); else a told note `market_master_moved` (player), no carry: the
      master's world moved him on after he left B (a carried player moved again before the
      slave's loop, or a released one signed by the master's AI);
    - with a base, row 9 (transit): a record of the slave whose previous club (+0x130)
      is B, joined after the base's date, at a club other than A and B, the player in no
      B list of the three worlds and not explained, his club or joined date differing
      from the master's: a market move "transit"; the master's record not older: nothing
      at the same club, else the note `market_master_moved` (M6 D2, R1); M6 D4: the master's record with +0x130 B too
      gives a told note `market_not_b_deal` (player, club in the slave), never a carry
      (re-check R2); a master slot holding another id: the note `market_slot_differs`
      (player), never a raise (re-check R3). M6
      review D5 (accepted for v1, noted for the guide): a transit whose buyer resold him in
      the slave before the sync is not found (the slave's +0x130 is then that buyer, not
      B); the master keeps him at his first club, a consistent state, and the owner's deal
      is not told.
    Each market candidate is judged by `_market` (refusals `user_clubs_deal`,
    `market_clash_a`, `market_half_written`). Without a base no market move is found
    (rows 6-9 cannot be told from the master AI's moves: `classify`'s `ai_move_no_base`).
    Moves and stops keep `classify`'s order, then rows 8 and 9. Inputs are never mutated."""
    moves, found = classify(master, slave, base, a, b, explained)
    in_master, in_slave = _members(master, b), _members(slave, b)
    in_base = _members(base, b) if base is not None else {}
    market: list[MarketMove] = []
    stops: list[gate.Finding] = []
    notes: list[gate.Finding] = []

    def judge(slot: int, pid: int, kind: str) -> None:
        got = _market(master, slave, a, b, slot, pid, kind,
                      _club_of(master, slot, pid, "master"), _club_of(slave, slot, pid, "slave"))
        (market if isinstance(got, MarketMove) else stops).append(got)

    for f in found:
        pid = f.data[0] if f.data else None
        if f.code == "slave_departure":
            judge(in_master[pid], pid, DEPARTURE)
        elif f.code == "slave_arrival":
            judge(in_slave[pid], pid, ARRIVAL)
        elif (f.code == "user_clubs_deal" and base is not None and pid not in in_master
              and f.data[1] == a and _base_club(base, in_slave[pid], pid) not in (None, a, b)):
            stops.append(gate.Finding("market_clash_a", gate.STOP, (pid,)))
        else:
            stops.append(f)
    if base is None:
        return Differences(moves, (), tuple(stops))
    for pid, slot in in_base.items():                                       # row 8
        if pid in in_master or pid in in_slave or pid in explained:
            continue
        club_m, club_s = _club_of(master, slot, pid, "master"), _club_of(slave, slot, pid, "slave")
        if a not in (club_m, club_s) and not _later(slave, master, slot):
            if club_m == club_s:
                continue
            p = L.player_off(slot)
            if (struct.unpack_from("<I", master, p + L.PLAYER_PREV_CLUB)[0] != b
                    or club_s == L.NO_TOKEN):
                # M6 D2 as corrected by R1: the master's world moved him on after he left B (a
                # carried player moved again before the slave's loop; a released one signed by
                # the master's AI keeps +0x130 B): no carry, told; the loop clears it
                notes.append(gate.Finding("market_master_moved", gate.NOTE, (pid,)))
                continue
            # R1: the master's AI sold B's player out of B: the slave's world owns B, carried
        judge(slot, pid, DEPARTURE)
    since = blockmap.current_date(base)
    listed = set(in_master) | set(in_slave) | set(in_base)
    for slot in range(L.PLAYER_COUNT):                                     # row 9
        p = L.player_off(slot)
        if struct.unpack_from("<I", slave, p + L.PLAYER_PREV_CLUB)[0] != b:
            continue
        pid, club_s = clubs.player_id(slave, slot), clubs.player_club(slave, slot)
        js = joined(slave, slot)
        if (club_s in (a, b) or pid in listed or pid in explained or js is None
                or since is None or js <= since):
            continue
        if clubs.player_id(master, slot) != pid:
            # M6 re-check R3: another player in the master's slot (a youth player or a regen
            # made in one world): told, nothing carried, never a raise in the turn rule
            notes.append(gate.Finding("market_slot_differs", gate.NOTE, (pid,)))
            continue
        club_m = clubs.player_club(master, slot)
        if club_m != a and not _later(slave, master, slot):
            if club_m != club_s:        # M6 D2 / R1: the master's world moved him on: told
                notes.append(gate.Finding("market_master_moved", gate.NOTE, (pid,)))
            continue
        if struct.unpack_from("<I", master, p + L.PLAYER_PREV_CLUB)[0] == b:
            # M6 review D4: an ex-B player in the master too; the slave's move may be its AI's
            # (a free-agent signing keeps +0x130): no carry, told (re-check R2: a stop never
            # cleared without a restore); the loop gives the slave the master's record
            notes.append(gate.Finding("market_not_b_deal", gate.NOTE, (pid, club_s)))
            continue
        judge(slot, pid, TRANSIT)
    return Differences(moves, tuple(market), tuple(stops), tuple(notes))


def loan_ends(master: bytes, slave: bytes, a: int, b: int
              ) -> tuple[frozenset[int], tuple[gate.Finding, ...], tuple[gate.Finding, ...]]:
    """(the ids to leave out of `classify`, the notes, the stops) of a loan that ends
    between the two worlds' dates (ruling R40, closing R14 for the slave-later case).

    Only the players `classify` examines are looked at: in B's squad of one world and
    not of the other. Such a player's record in the earlier world (by date) marked on loan
    (+0x11A bit 0, `L.loan_marked`, F-12) with a loan end d (+0x13C) with earlier date <= d
    < later date is on a loan that each game ends by itself (stage 8 sec 4, stage 18 sec
    3.2), a deal loan or an AI loan alike - only when the later world shows the loan ended
    (ruling R66 (5)): there the slot holds the player, at the earlier record's owner
    (+0x130), with +0x11A bit 0 clear (`L.loan_cleared`).
    Otherwise the player is not judged here and the step behaves as before R40.
    Slave later: the player is left out, note `loan_end_waits` (player, d).
    Master later: stop `loan_end_jump` (player, d). Same date: nothing. A slot that does
    not hold the player in the earlier world is not judged here (`classify` raises on
    it). Inputs are never mutated."""
    check_size(master, "master block")
    check_size(slave, "slave block")
    dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
    if dm is None or ds is None:
        raise SyncError("a block has no valid date (master %s, slave %s)" % (dm, ds))
    if dm == ds:
        return frozenset(), (), ()
    earlier, later, first, last = (master, slave, dm, ds) if dm < ds else (slave, master, ds, dm)
    in_master, in_slave = _members(master, b), _members(slave, b)
    left, notes, stops = set(), [], []
    for pid in list(in_master) + [pid for pid in in_slave if pid not in in_master]:
        if (pid in in_master) == (pid in in_slave):
            continue
        slot = in_master[pid] if pid in in_master else in_slave[pid]
        if clubs.player_id(earlier, slot) != pid:
            continue
        p = L.player_off(slot)
        end = blockmap.date_at(earlier, p + L.PLAYER_LOAN_END)
        if not L.loan_marked(earlier[p + L.PLAYER_LOAN_FLAG]) or end is None or not first <= end < last:
            continue
        owner = struct.unpack_from("<I", earlier, p + L.PLAYER_PREV_CLUB)[0]
        if (clubs.player_id(later, slot) != pid or clubs.player_club(later, slot) != owner
                or not L.loan_cleared(later[p + L.PLAYER_LOAN_FLAG])):
            continue                    # R66 (5): the later world does not show the end
        if ds > dm:
            left.add(pid)
            notes.append(gate.Finding("loan_end_waits", gate.NOTE, (pid, end)))
        else:
            stops.append(gate.Finding("loan_end_jump", gate.STOP, (pid, end)))
    return frozenset(left), tuple(notes), tuple(stops)


def loan_days(block: bytes, a: int, b: int) -> tuple[tuple[int, datetime.date], ...]:
    """F-3 (design sec 2.1, O1, P4): (player, loan end) of every running loan touching club
    B in `block`: a record marked on loan (+0x11A bit 0, `L.loan_marked`, F-12; never `== 1`)
    with a loan end set (+0x13C), at club B or owned by B (+0x130). In (end, player) order.
    `a` is not read (a loan between A and B is one of these). Read-only."""
    check_size(block)
    found = []
    flag, end_rel, owner_rel = L.PLAYER_LOAN_FLAG, L.PLAYER_LOAN_END, L.PLAYER_PREV_CLUB
    for slot in range(L.PLAYER_COUNT):
        p = L.player_off(slot)
        if not L.loan_marked(block[p + flag]):
            continue
        if (struct.unpack_from("<I", block, p + owner_rel)[0] != b
                and clubs.player_club(block, slot) != b):
            continue
        end = blockmap.date_at(block, p + end_rel)
        if end is not None:
            found.append((end, clubs.player_id(block, slot)))
    return tuple((pid, end) for end, pid in sorted(found))


def _restore(out: bytearray, source: bytes, slot: int) -> None:
    """The move fields (`L.MOVE_FIELDS`) of `slot`'s record from `source`."""
    p = L.player_off(slot)
    for lo, hi in L.MOVE_FIELDS:
        out[p + lo:p + hi] = source[p + lo:p + hi]


def base_word(base: bytes, club: int, slot: int, player: int) -> int:
    """The squad word an arrival gets back (high word included, stage 21 D13): his
    record's in `base` (`clubs.record_word`, the word the game writes at a move, F-9) when
    `base` holds him at `slot`; else the raw first u32 of his entry in `club`'s squad in
    `base` when its slot is `slot`; else the bare slot."""
    slot &= L.SQUAD_SLOT_MASK
    word = clubs.record_word(base, slot) if slot < L.PLAYER_COUNT else None
    if word is not None and clubs.player_id(base, slot) == player:
        return word
    for word, pid in clubs.squad_words(base, club):
        if pid == player and word & L.SQUAD_SLOT_MASK == slot:
            return word
    return slot


def undo(master: bytes, slave: bytes, base: bytes, a: int, b: int,
         moves: tuple[AiMove, ...]) -> tuple[bytearray, bool]:
    """(the master's block with `moves` undone, `b_sheet_partial`) (sec 4.h, tools/pqundo.py).

    The master and the slave must be at the same date, else SyncError. Arrivals:
    the move fields of the record from `base`; appended to `club_back`'s squad
    (`squads.club_add`, lowest free shirt) unless `club_back` is none, with his
    record's squad word in `base` (high word kept, F-8 / stage 21 D13, F-9), else the raw
    word of his entry in that squad in `base`, else the bare slot (`base_word`). Departures:
    removed from `club_now`'s squad (`squads.club_remove`) unless it is none; the
    move fields from the slave. Then B's squad parts from the slave, and the team
    sheet of every club whose squad changed (B included) remapped from its squad
    before to its squad after (`squads.remap`). B's player records are left to the
    product's return unit (`overlay.keep_club_players`, run by `returnb.return_b`).
    Club A is never touched: a move to or from A raises SyncError (A's user
    formation is not remapped here). Inputs are never mutated.
    A remap that returns False raises SyncError (ruling R6), except on club B's own
    sheet (ruling R8): B's squad parts come in the slave's order, so a returning
    player who is not last there gives "not a prefix". That sheet then keeps the False
    state (leavers removed, the returning player not placed, kept indices in the old
    order), as pqundo.py wrote it on the game (seen once, stage 13 sec 5, not checked
    on screen), and `b_sheet_partial` is True.
    """
    check_size(master, "master block")
    check_size(slave, "slave block")
    check_size(base, "base block")
    dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
    if dm is None or dm != ds:
        raise SyncError("the undo needs the master and the slave at the same date (master %s, "
                        "slave %s)" % (dm, ds))
    out = bytearray(master)
    touched = {b: clubs.squad(master, b)}
    undo_moves(out, master, slave, base, a, moves, touched)
    return out, squad_writes(out, slave, b, touched)


def undo_moves(out: bytearray, master: bytes, slave: bytes, base: bytes, a: int,
               moves: tuple[AiMove, ...], touched: dict[int, list[tuple[int, int]]]) -> None:
    """`undo`'s per-move writes on `out` (mutated): each move's record fields and its other
    club's squad entry; every club whose list it edits gets its squad in `master` (before
    any write) in `touched`, unless already there. SyncError for a move of club A or of an
    unknown kind."""
    for mv in moves:
        if a in (mv.club_now, mv.club_back):
            raise SyncError("player %d moved to or from club A 0x%X: not an AI move" % (mv.player, a))
        if mv.kind == ARRIVAL:
            _restore(out, base, mv.slot)
            if mv.club_back != L.NO_TOKEN:
                touched.setdefault(mv.club_back, clubs.squad(master, mv.club_back))
                squads.club_add(out, mv.club_back,
                                base_word(base, mv.club_back, mv.slot, mv.player), mv.player)
        elif mv.kind == DEPARTURE:
            if mv.club_now != L.NO_TOKEN:
                touched.setdefault(mv.club_now, clubs.squad(master, mv.club_now))
                squads.club_remove(out, mv.club_now, mv.player)
            _restore(out, slave, mv.slot)
        else:
            raise SyncError("unknown move kind %r" % (mv.kind,))


def squad_writes(out: bytearray, slave: bytes, b: int, touched: dict[int, list[tuple[int, int]]]) -> bool:
    """The end of `undo` (and of `market.carry`, one pass on one block): B's squad parts
    from the slave, then the team sheet of every club of `touched` (club: its squad before
    any write) whose squad changed remapped from that squad to its squad in `out`. Returns
    `b_sheet_partial`: B's own remap gave False (ruling R8); False on any other club raises
    SyncError (ruling R6). Mutates `out`."""
    club = L.club_off(b)
    for lo, hi in L.SQUAD_PARTS_REL:
        out[club + lo:club + hi] = slave[club + lo:club + hi]
    partial = False
    for token, old in touched.items():
        new = clubs.squad(out, token)
        if new == old or squads.remap(out, squads.sheet_list_off(out, token), old, new):
            continue
        if token != b:
            raise SyncError("team sheet of club 0x%X: the squad order changed, newcomers not "
                            "placed" % token)
        partial = True
    return partial
