"""The sync step a loaded world needs: which recipe, the block to write, its verdict.

Whole blocks in, a `Step` out. Inputs are never mutated. Every SyncError of a
recipe or of a check becomes a stop `sync_error` with no block. A pending write
found after a restart is classified by `pending_state`.
"""
import dataclasses
from dataclasses import dataclass

from dualml import blockmap
from dualml.sync import (SyncError, aimoves, bmatches, clubs, cups, gate, layout as L, overlay,
                         returnb, transplant, turns, verify)

NONE, RETURN_B, PLACE_CUP, LOOP_SLAVE = "none", "return_b", "place_cup", "loop_slave"


@dataclass(frozen=True)
class Step:
    """What a loaded world needs now.

    `recipe` is one of "none", "return_b", "place_cup", "loop_slave". `block` is
    the block to write: None when the recipe is "none", the verdict is a stop, or
    the block equals the live one. `b_digest` (master step only): club B as the
    master now holds it, given at the same date when the verdict is not a stop.
    `keep_b`: the `keep_b_players` the loop ran with.
    """
    recipe: str
    block: bytes | None
    verdict: gate.Verdict
    b_digest: str | None = None
    keep_b: bool = False


def _stop(recipe: str, findings: list[gate.Finding]) -> Step:
    return Step(recipe, None, gate.verdict(findings))


def _step(recipe: str, block: bytes, live: bytes, findings: list[gate.Finding], **fields) -> Step:
    """The recipe's block with its verdict; no block on a stop or when it equals `live`."""
    verdict = gate.verdict(findings)
    out = None if verdict.kind == gate.STOP or block == live else bytes(block)
    return Step(recipe, out, verdict, **fields)


def _cup_hole(block: bytes, world: str, outside_club: int | None = None) -> list[gate.Finding]:
    """The hole check on the block about to be returned (stage 12 sec 3.1): a cup record
    with one empty side the game would process before the block's next stop is a stop
    `cup_hole`, data = (the numbers, the earliest date, `world`). `outside_club`: the
    club whose matches were written into `block` from the other world (`cups.holes`):
    club B for the master's block, None for the slave's."""
    found = cups.holes(block, turns.next_stop(block), outside_club)
    return [gate.Finding("cup_hole", gate.STOP, cups.hole_data(found, world))] if found else []


def _merged(first: returnb.ReturnResult, second: returnb.ReturnResult) -> returnb.ReturnResult:
    """F14: `second` ran on `first`'s block. Matches, placements and the master's own
    results replaced are added, recomputed competitions joined; the rest (skipped,
    cup sides not placed) is the second's, the state of the final block."""
    return dataclasses.replace(
        second,
        matches=first.matches + second.matches,
        overwritten=first.overwritten + second.overwritten,
        recomputed=tuple(dict.fromkeys(first.recomputed + second.recomputed)),
        cup_placements=first.cup_placements + second.cup_placements)


def _ai_undone(moves: tuple[aimoves.AiMove, ...]) -> list[gate.Finding]:
    """One note `ai_undone` (player, kind, club now, club back) per move undone."""
    return [gate.Finding("ai_undone", gate.NOTE, (m.player, m.kind, m.club_now, m.club_back))
            for m in moves]


def master_step(master: bytes, slave: bytes, a: int, b: int, base: bytes | None = None) -> Step:
    """The step of the master (`master` = the live block, `slave` = the other world).

    `base`: the world the slave last received (`pair.Pair.base_sha256`), None when
    not known. Before any recipe, club B's squads of the three worlds are classified
    (`aimoves.classify`): a stop finding stops with no recipe. The master's AI moves
    on club B: at the same date they are undone (`aimoves.undo`) and `return_b` runs
    on that block, one note `ai_undone` per move (and `ai_sheet_partial`, club B,
    when B's own team sheet kept remap's False state, ruling R8); master behind the
    slave: a note `ai_moves_waiting` (count, the slave's date) and `return_b` as
    without moves (it copies no player before the same date); master later than the
    slave: a stop `ai_move_jump` (count).
    Master later than the slave: only the cup winners (`place_cup_winners`; R19,
    `return_b` refuses there). Otherwise `return_b`, run once more on its own block
    when it placed a cup side and skipped a match (F14); at the same date the step
    gives club B's digest unless it stops. The recipe's block holding a cup hole
    (`_cup_hole`) is a stop.
    """
    recipe = NONE
    try:
        overlay.check_pair(master, slave, a, b)
        moves, stops = aimoves.classify(master, slave, base, a, b)
        if stops:
            return _stop(NONE, list(stops))
        dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
        notes = []
        start = master
        if moves:
            if dm > ds:
                return _stop(NONE, [gate.Finding("ai_move_jump", gate.STOP, (len(moves),))])
            if dm < ds:
                notes.append(gate.Finding("ai_moves_waiting", gate.NOTE, (len(moves), ds)))
            else:
                undone, partial = aimoves.undo(master, slave, base, a, b, moves)
                start = bytes(undone)
                notes += _ai_undone(moves)
                if partial:
                    notes.append(gate.Finding("ai_sheet_partial", gate.NOTE, (b,)))
        if dm > ds:
            recipe = PLACE_CUP
            block, placed, not_placed = returnb.place_cup_winners(master, slave, a, b)
            return _step(recipe, block, master,
                         gate.check_place(placed, not_placed) + _cup_hole(block, "master", b))
        recipe = RETURN_B
        r = returnb.return_b(start, slave, a, b)
        if r.cup_placements > 0 and r.skipped:
            r = _merged(r, returnb.return_b(bytes(r.block), slave, a, b))
        findings = notes + gate.check_return(start, slave, a, b, r) + _cup_hole(r.block, "master", b)
        stop = gate.verdict(findings).kind == gate.STOP
        digest = overlay.club_digest(slave, b) if dm == ds and not stop else None
        return _step(recipe, r.block, master, findings, b_digest=digest)
    except SyncError as e:
        return _stop(recipe, [gate.sync_error(e)])


def slave_step(master: bytes, slave: bytes, a: int, b: int, b_digest: str | None,
               base: bytes | None = None) -> Step:
    """The step of the slave (`slave` = the live block, `master` = the other world).

    `b_digest`: club B's digest the last master step gave; `base`: as `master_step`.
    The slave ahead of the master receives nothing. Before the loop: B's matches the
    master's AI played (design sec 5.4) stop; so do club B's squad differences
    (`aimoves.classify`): each stop finding with its own code, and the master's AI
    moves `ai_move_jump` (count) when the master is later than the slave, else
    `ai_moves_to_undo` (count; ruling R11: at the same date the master's step undoes
    them first, a stop of its own, never read as a stale digest).
    At the same date the master must hold club B as the slave has it (the digest), else stop. On a jump
    club B's records come from the slave (`keep_b`) when the master never got them,
    or when the master's AI changed more than the time bytes (design sec 5.1).
    After the loop the two worlds may differ only in the user overlay, plus club
    B's records with `keep_b` (note 9). The loop's block holding a cup hole
    (`_cup_hole`) is a stop.
    """
    recipe = NONE
    try:
        overlay.check_pair(master, slave, a, b)
        dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
        if dm < ds:
            return Step(NONE, None, gate.verdict([]))
        recipe = LOOP_SLAVE
        passed = turns.master_passed_b_match(master, slave, a, b)
        if passed:
            return _stop(recipe, [gate.Finding("master_played_b", gate.STOP, passed)])
        moves, stops = aimoves.classify(master, slave, base, a, b)
        if moves or stops:
            moved = []
            if moves:
                moved = [gate.Finding("ai_move_jump", gate.STOP, (len(moves),)) if dm > ds
                         else gate.Finding("ai_moves_to_undo", gate.STOP, (len(moves),))]
            return _stop(recipe, list(stops) + moved)
        returned = b_digest is not None and b_digest == overlay.club_digest(slave, b)
        notes = []
        if dm == ds:
            keep_b = False
            if not returned:
                return _stop(recipe, [gate.Finding("b_not_returned", gate.STOP)])
        else:
            keep_b = not returned
            if returned:
                world = bmatches.master_world(master, slave, a, b)[0]
                slots = clubs.club_player_slots(slave, master, b)
                differ = overlay.club_record_differences(world, slave, slots, L.PLAYER_TIME,
                                                         L.PLAYER_TIME_MASKS)
                if differ or overlay.squad_parts_differ(world, slave, b):
                    keep_b = True
                    notes.append(gate.Finding("ai_touched_b", gate.NOTE, (len(differ),)))
        r = transplant.loop_slave(master, slave, a, b, keep_b_players=keep_b)
        findings = notes + gate.check_loop(master, slave, a, b, r, keep_b)
        league, same = bmatches.league_case(master, slave, a, b)
        allowed = verify.club_player_ranges(master, slave, b) if keep_b else ()
        outside = verify.outside_overlay(master, bytes(r.block), a, b, league if same else None,
                                         also_allowed=allowed)
        if outside:
            findings.append(gate.Finding("outside_overlay", gate.STOP, (len(outside),)))
        findings += _cup_hole(r.block, "slave")
        return _step(recipe, r.block, slave, findings, keep_b=keep_b)
    except SyncError as e:
        return _stop(recipe, [gate.sync_error(e)])


def pending_state(written: bytes, before: bytes, live: bytes, saved: bool | None = None) -> str:
    """A write whose reload check has not run yet, against the loaded block `live`.

    "not_reloaded": `live` is the written block byte for byte (not saved and
    reloaded yet); "verified": the reload differs from the written block only as
    sec 6 expects; "lost": it differs from the block before the write only as sec 6
    expects (the write was never saved); "differs": anything else.

    `saved` (M1): whether the world's save slot file changed since the write was
    recorded. False: the save holds no write, so never "verified" ("lost" or
    "differs" after "not_reloaded"); True: the save holds it, so never "lost"
    ("verified" or "differs"). None (not known): the checks in the order above.
    A write whose ranges lie only in sec 6 bytes reloads as "verified" from either
    side: only `saved` tells it apart. Raises SyncError for a block that is not
    whole.
    """
    if live == written:
        return "not_reloaded"
    if saved is not False and not verify.unexpected_after_reload(written, live):
        return "verified"
    if saved is not True and not verify.unexpected_after_reload(before, live):
        return "lost"
    return "differs"
