"""Club B's market with third clubs carried into the master (ruling R167, b-market-design.md).

The slave world owns club B and B's deals; the master's world owns every AI club. A market
move (`aimoves.MarketMove`, found by `aimoves.differences`) is carried by reconciling the
final state, never by replaying the deal: the master gets the player's whole own record
from the slave, B's squad parts from the slave, and only the player's own entry in the
AI clubs' lists (removed from the club the master has him at, appended to the club the
slave has him at), then one remap of every touched AI club's team sheet, and B's line-up
from the slave's user formation (entry 731). No money is written (no AI
club money in the block; B is an AI club in the master). Inputs are never mutated.
"""
import struct

from dualml import blockmap
from dualml.sync import SyncError, aimoves, check_size, clubs, gate, layout as L, squads


def _is_club(token: int, a: int, b: int) -> bool:
    """An AI club whose list the carry edits: not none, not A, not B (B's list comes whole
    from the slave)."""
    return token not in (L.NO_TOKEN, a, b)


def _shirts(block: bytes, club: int) -> list[int]:
    return list(struct.unpack_from("<%dH" % L.SQUAD_MAX, block, L.club_off(club) + L.SHIRTS_REL))


def refusals(master: bytes, slave: bytes, a: int, b: int, moves: tuple[aimoves.MarketMove, ...],
             ai_moves: tuple[aimoves.AiMove, ...] = ()) -> list[gate.Finding]:
    """The stops that forbid the carry, checked before any write (sec 3): `market_future`
    (player, his joined date) when the slave's record joined (+0x138) after the master's
    date (a guard: at the same date it cannot happen); `market_full` (player, club) when
    an AI club's list in the master would pass `L.SQUAD_MAX` at one of the carry's appends,
    counted in the carry's own order (M6 review D6): the AI's undo first (an arrival back
    to its club +1, a departure out of its club -1), then each market move (out of the
    master's club -1, into the slave's club +1)."""
    check_size(master, "master block")
    check_size(slave, "slave block")
    found = []
    today = blockmap.current_date(master)
    for mv in moves:
        joined = aimoves.joined(slave, mv.slot)
        if joined is not None and today is not None and joined > today:
            found.append(gate.Finding("market_future", gate.STOP, (mv.player, joined)))
    counts: dict[int, int] = {}

    def step(club: int, delta: int, player: int) -> None:
        counts[club] = counts.get(club, clubs.squad_count(master, club)) + delta
        if delta > 0 and counts[club] > L.SQUAD_MAX:
            found.append(gate.Finding("market_full", gate.STOP, (player, club)))
    for mv in ai_moves:
        if mv.kind == aimoves.ARRIVAL and _is_club(mv.club_back, a, b):
            step(mv.club_back, +1, mv.player)
        elif mv.kind == aimoves.DEPARTURE and _is_club(mv.club_now, a, b):
            step(mv.club_now, -1, mv.player)
    for mv in moves:
        if mv.club_master == mv.club_slave:
            continue
        if _is_club(mv.club_master, a, b):
            step(mv.club_master, -1, mv.player)
        if _is_club(mv.club_slave, a, b):
            step(mv.club_slave, +1, mv.player)
    return found


def _shirt(out: bytes, slave: bytes, club: int, player: int) -> int | None:
    """The slave's shirt of `player` in `club`'s list when no counted entry of that list
    in `out` wears it, else None (the lowest free, `squads.club_add`). Cosmetic: the
    game does not pick the lowest free shirt (sec 0.1, Windass got 20)."""
    ids = [pid for _, pid in clubs.squad(slave, club)]
    if player not in ids:
        return None
    shirt = _shirts(slave, club)[ids.index(player)]
    used = set(_shirts(out, club)[:clubs.squad_count(out, club)])
    return shirt if 1 <= shirt <= L.SHIRT_MAX and shirt not in used else None


def _carry_one(out: bytearray, master: bytes, slave: bytes, a: int, b: int,
               mv: aimoves.MarketMove, touched: dict[int, list[tuple[int, int]]]) -> None:
    """One market move on `out` (sec 3 steps 1-3): out of the master's club's list, into
    the slave's club's list (his record word, `aimoves.base_word` read in the slave; the
    slave's shirt when free), his own record (`L.player_own_range`) from the slave. A club
    on both sides keeps its list (the record alone changes)."""
    if a in (mv.club_master, mv.club_slave):
        raise SyncError("player %d: a market move to or from club A 0x%X is never carried" % (mv.player, a))
    for what, block in (("master", out), ("slave", slave)):
        if clubs.player_id(block, mv.slot) != mv.player:
            raise SyncError("slot %d holds player %d in the %s, expected %d"
                            % (mv.slot, clubs.player_id(block, mv.slot), what, mv.player))
    if mv.club_master != mv.club_slave:
        if _is_club(mv.club_master, a, b):
            touched.setdefault(mv.club_master, clubs.squad(master, mv.club_master))
            squads.club_remove(out, mv.club_master, mv.player)
        if _is_club(mv.club_slave, a, b):
            touched.setdefault(mv.club_slave, clubs.squad(master, mv.club_slave))
            squads.club_add(out, mv.club_slave, aimoves.base_word(slave, mv.club_slave, mv.slot, mv.player),
                            mv.player, _shirt(out, slave, mv.club_slave, mv.player))
    lo, hi = L.player_own_range(mv.slot)
    out[lo:hi] = slave[lo:hi]


def carry(master: bytes, slave: bytes, base: bytes | None, a: int, b: int,
          ai_moves: tuple[aimoves.AiMove, ...], moves: tuple[aimoves.MarketMove, ...]
          ) -> tuple[bytearray, bool]:
    """(the master's block with the master AI's moves undone and the slave's market moves
    carried, `b_sheet_partial`), in one pass on one block (sec 2, 4.1).

    The master and the slave must be at the same date, and `refusals` must find nothing,
    else SyncError before any write. First the AI's moves (`aimoves.undo_moves`, `base`
    needed when there are any), then each market move (`_carry_one`), then
    `aimoves.squad_writes`: B's squad parts from the slave and one remap of every touched
    AI club's team sheet from its squad in `master` (a club touched by both gets one remap
    from its true old list; a False raises, R6). With market moves B's own sheet is not
    remapped: its line-up comes whole from the slave's user formation
    (`squads.copy_user_lineup`; stage 27: the remap of the master's stale T(B) left a
    goalkeeper at DC and no newcomer in the eleven), and `b_sheet_partial` is False. With
    the AI's moves alone (`moves` empty: `aimoves.undo`'s writes) B's sheet is remapped as
    the undo does, and may stay partial (ruling R8). B's records are then the return's
    (`returnb.return_b`, whose `keep_club_players` finds the moved records already at the
    slave's club)."""
    check_size(master, "master block")
    check_size(slave, "slave block")
    dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
    if dm is None or dm != ds:
        raise SyncError("the market carry needs the master and the slave at the same date "
                        "(master %s, slave %s)" % (dm, ds))
    if ai_moves and base is None:
        raise SyncError("the master AI's moves are undone only with the base")
    refused = refusals(master, slave, a, b, moves, ai_moves)
    if refused:
        raise SyncError("market move refused: %s" % ", ".join("%s %s" % (f.code, f.data) for f in refused))
    out = bytearray(master)
    touched = {} if moves else {b: clubs.squad(master, b)}
    if ai_moves:
        aimoves.undo_moves(out, master, slave, base, a, ai_moves, touched)
    for mv in moves:
        _carry_one(out, master, slave, a, b, mv, touched)
    if moves:
        touched.pop(b, None)                # B's sheet: the slave's line-up, not a remap
    partial = aimoves.squad_writes(out, slave, b, touched)
    if moves:
        squads.copy_user_lineup(out, slave, b)
    return out, partial


def check_carried(block: bytes, slave: bytes, a: int, b: int,
                  moves: tuple[aimoves.MarketMove, ...]) -> list[gate.Finding]:
    """The check after the carry (and the return) on the block to write: each market
    player sits at the slave's club with the slave's own record; he is listed once by the
    slave's club when that is a club or B, never by the master's club (when it was
    another) nor by B (when he left it); every touched list passes `clubs.check_squad`.
    One stop `market_not_carried` (player) per failure. National-team lists are not read."""
    found = []
    for mv in moves:
        ok = (clubs.player_club(block, mv.slot) == mv.club_slave
              and clubs.own_record(block, mv.slot) == clubs.own_record(slave, mv.slot))
        lists = {b} | {c for c in (mv.club_master, mv.club_slave) if _is_club(c, a, b)}
        try:
            for club in lists:
                clubs.check_squad(block, club)
                ids = [pid for _, pid in clubs.squad(block, club)]
                ok = ok and ids.count(mv.player) == (1 if club == mv.club_slave else 0)
        except SyncError:
            ok = False
        if not ok:
            found.append(gate.Finding("market_not_carried", gate.STOP, (mv.player,)))
    return found
