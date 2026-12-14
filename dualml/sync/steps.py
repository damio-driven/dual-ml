"""The sync step a loaded world needs: which recipe, the block to write, its verdict.

Whole blocks in, a `Step` out. Inputs are never mutated. Every SyncError of a
recipe or of a check becomes a stop `sync_error` with no block. A pending write
found after a restart is classified by `pending_state`.
"""
import dataclasses
import datetime
from dataclasses import dataclass
from typing import Sequence

from dualml import blockmap
from dualml.sync import (SyncError, aimoves, bmatches, clubs, cups, deals, gate, giro, layout as L,
                         market, matches, order, overlay, proven, returnb, season, transplant, turns,
                         verify)

NONE, RETURN_B, PLACE_CUP, LOOP_SLAVE = "none", "return_b", "place_cup", "loop_slave"
DEAL = "deal"            # the master's write of a deal between the two user clubs (Task 13)
# T14 (Phase 4, Task 18): the recipes of the season change. The carry (R187 (c)) is the master's
# write before the transplant; the transplant is the slave's; the master leg comes after it
SEASON_CARRY, SEASON_SLAVE, SEASON_MASTER = "season_carry", "season_slave", "season_master"


@dataclass(frozen=True)
class Step:
    """What a loaded world needs now.

    `recipe` is one of "none", "return_b", "place_cup", "loop_slave", "deal". `block` is
    the block to write: None when the recipe is "none", the verdict is a stop, or
    the block equals the live one. `b_digest` (master step only): club B as the
    master now holds it, given at the same date when the verdict is not a stop (never
    while a `master_written` deal waits for the slave: ruling R66 (1)).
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


def _market_carried(moves: tuple[aimoves.MarketMove, ...]) -> list[gate.Finding]:
    """R167: one note `market_carried` (player, kind, club in the master, club in the slave)
    per market move carried."""
    return [gate.Finding("market_carried", gate.NOTE, (m.player, m.kind, m.club_master, m.club_slave))
            for m in moves]


def _sacked_stop(master: bytes, slave: bytes) -> list[gate.Finding]:
    """T12, Task 15 light: a world whose coach was sacked (the slave's first) is the stop
    `sacked` (role,), the first thing either step looks at: the pair ends there and nothing is
    written, nothing read from the regions."""
    for role, world in (("slave", slave), ("master", master)):
        if season.sacked(world):
            return [gate.Finding("sacked", gate.STOP, (role,))]
    return []


def _season_hold(master: bytes, slave: bytes, a: int, b: int, base: bytes | None,
                 for_slave: bool, base_date: datetime.date | None = None,
                 born_on: datetime.date | None = None) -> bool:
    """T12, Task 16: while the turn rule is in a season-change state (`giro.season_move`: rows
    3a-3c, 3f), and for the slave while the master waits on 30/06 (`giro.season_align`), the
    steps write nothing: the owner presses «Stagione successiva» (the transplant and the
    master leg are the season step's, not these steps')."""
    return (giro.season_move(master, slave, a, b, base, base_date, born_on=born_on) is not None
            or (for_slave and giro.season_align(master, slave)))


def _master_written(pending_deals: Sequence[deals.Deal]) -> list[deals.Deal]:
    """The deals in state `master_written`, in deal-number order."""
    return sorted((d for d in pending_deals if d.state == "master_written"), key=lambda d: d.number)


def _needs_same_date(number: int) -> Step:
    return _stop(NONE, [gate.Finding("deal_needs_same_date", gate.STOP, (number,))])


def _walk(master: bytes, slave: bytes, a: int, b: int, b_digest: str | None, base: bytes | None = None,
          pending_deals: Sequence[deals.Deal] = (), loan_days: frozenset = frozenset(),
          base_date: datetime.date | None = None, born_on: datetime.date | None = None
          ) -> tuple[datetime.date | None, giro.Move | None]:
    """F-2 (stage 19, D4; rulings R65, R69 (1)), F-3 (Part 3.1): (the walk day X the slave lives
    alone before the master's date, or None; the turn rule's Move, None when it raises).
    `giro.next_move` runs with the base and the deals. X is named only where the Move is
    unblocked, for the slave, and either `boundary` whose `data[0]` is the jump's first
    lived day (`gate.lived_day_crossed(ds, dm)`: a period's last day or the season's; the
    slave on 31/08 or 31/01 is the jump `transplant.loop_slave` refuses, a later one the
    gate's `jump_across`), or `loan_end_first` whose `data[0]` is the day of one of the
    step's loan stops (`loan_days`). Row C makes a blocked Move after a clash, so no walk
    day is accepted there. A turn rule that says anything else, or raises, gives None."""
    lived = gate.lived_day_crossed(blockmap.current_date(slave), blockmap.current_date(master))
    try:
        move = giro.next_move(master, slave, a, b, b_digest, pending_deals, base=base,
                              base_date=base_date, born_on=born_on)
    except SyncError:
        return None, None
    if move.blocked or move.world != "slave" or not move.data:
        return None, move
    if move.reason == "boundary" and lived is not None and move.data[0] == lived:
        return lived, move
    if move.reason == "loan_end_first" and move.data[0] in loan_days:
        return move.data[0], move
    return None, move


def _lives_day_alone(master: bytes, slave: bytes, a: int, b: int, b_digest: str | None,
                     base: bytes | None = None, pending_deals: Sequence[deals.Deal] = (),
                     loan_days: frozenset = frozenset()) -> datetime.date | None:
    """The walk day X of `_walk` (F-2; F-3 Part 3.1: base and deals passed), or None."""
    return _walk(master, slave, a, b, b_digest, base, pending_deals, loan_days)[0]


def _jump_only(findings: Sequence[gate.Finding], ds: datetime.date, dm: datetime.date) -> bool:
    """R70, F-3 (Part 3.2): every stop of the loop's check (`gate.check_loop` on the dry probe)
    is the jump's own: `jump_across` of the jump's first lived day `gate.lived_day_crossed(ds,
    dm)` itself (ruling R76, M-4; never forgiven when that is None), or the `sync_error` that is
    `gate.TIMESTATE_ERROR`. Any other stop (another `sync_error`, a `jump_across` of another
    day included) judges the two input worlds and stays."""
    lived = gate.lived_day_crossed(ds, dm)
    own = gate.Finding("jump_across", gate.STOP, (lived,)) if lived is not None else None
    return all(f == own or f == gate.TIMESTATE_ERROR for f in findings if f.kind == gate.STOP)


def _noise_only(block: bytes, live: bytes) -> bool:
    """F-7 (stage 21, D7; ruling R90 (1)): `block` differs from `live` only by what the
    reload check excuses (`verify.drop_reload_noise`: the pointer, byte `+0x113` of any player
    record, the squad-index list of at most one team sheet). The game's load rebuilds such
    bytes (the team sheet of club B's opponent of the day, stages 13, 19, 21), so a write of
    them is due again after every verified reload and its check could never tell it from no
    write at all. `block == live` is noise only too (nothing to write either way)."""
    return not verify.drop_reload_noise(verify.diff_ranges(block, live))


def _clash_in_master(world: bytes, slave: bytes, a: int, b: int):
    """R90 (1), stage 21 D11: `bmatches.clash_in_master` (shared with `giro`, F-3)."""
    return bmatches.clash_in_master(world, slave, a, b)


def _not_in_master(e: deals.NotInMaster, pending_deals: Sequence[deals.Deal]) -> gate.Finding:
    """Ruling R76 (A-I-1): the named stop `deal_not_in_master` (number, its `master_version`,
    None when not known) of a delivery whose master's world does not hold the deal's write."""
    version = next((d.master_version for d in pending_deals if d.number == e.number), None)
    return gate.Finding("deal_not_in_master", gate.STOP, (e.number, version))


def _slave_day_first(master: bytes, slave: bytes, a: int, b: int, base: bytes | None,
                     pending_deals: Sequence[deals.Deal], base_date: datetime.date | None = None,
                     born_on: datetime.date | None = None) -> gate.Finding | None:
    """Ruling R77, F-3 (Part 3.6 (b)): the mirror of the slave's own step on this pair, run with
    the same base and deals and no digest (on that path the digest only chooses `keep_b`, which
    the held probe sets False, and the turn rule reads it only at one date): when that step is
    exactly the note `slave_lives_day` (X), the note `slave_day_first` (X); when it is exactly
    the note `ai_moves_meet` (n, dm), that note. Else None."""
    there = slave_step(master, slave, a, b, None, base, pending_deals, base_date=base_date, born_on=born_on)
    found = there.verdict.findings
    if (there.recipe, there.block) != (NONE, None) or len(found) != 1 or found[0].kind != gate.NOTE:
        return None
    if there.verdict != gate.verdict(found):
        return None
    if found[0].code == "slave_lives_day":
        return gate.Finding("slave_day_first", gate.NOTE, found[0].data)
    if found[0].code == "ai_moves_meet":
        return found[0]
    return None


def master_step(master: bytes, slave: bytes, a: int, b: int, base: bytes | None = None,
                pending_deals: Sequence[deals.Deal] = (), *, accept_b_market: bool = False,
                base_date: datetime.date | None = None, born_on: datetime.date | None = None,
                after_change: bool = False, accept_season: bool = False) -> Step:
    """The step of the master (`master` = the live block, `slave` = the other world).

    T14, Task 18 (undo after the change, S-5): `after_change` is `Pair.base_after_change` - the
    base is the season block of a verified `season_slave` write. At one date the master AI's moves
    are then undone with that base as with any base, but never before the switch says so: with
    `proven.SEASON_CHANGE` off (and no `accept_season`, the acceptance-only `syncstep ...
    --prova-stagione`) they are the stop `ai_move_after_change` (count), no undo, no block; stops
    of the classification keep their own codes and come first, and a master behind or ahead of the
    slave keeps `ai_moves_waiting` / `ai_move_jump`.

    `pending_deals`: every deal of the pair (Task 13); none gives the step as before.
    A deal in `master_written` (written in the master, waiting for the slave): at
    another date a stop `deal_needs_same_date` (the lowest such number; rulings R38,
    R63 (2)); at the same date recipe "none", no block and no digest (R38 as amended by
    R66 (1): the pair keeps the digest of the verified deal step). With the master's AI
    moves on B at the same date (R66 (3)): `deal_needs_same_date` when a written deal is
    dated another day than the master's (the lowest such number), else a stop
    `deal_waits_ai_moves` (the lowest written number, the number of moves).
    At the same date with no deal in `master_written`, the step is computed as before;
    when it is no stop and has no block (club B returned) and a deal is `new`, the
    lowest-numbered one is written: recipe "deal", `deals.master_side` (the option's
    loan from `deals.loan_of`), with `_cup_hole` and the digest of the slave.
    Ruling R40 (`aimoves.loan_ends`): before the classification, a loan ending between
    the two dates (and shown ended in the later world, R66 (5)) leaves its player out
    with a note when the slave is later, and stops
    `loan_end_jump` when the master is later - unless every such loan ends on the lived day
    F and the slave's own step gives the note `slave_lives_day` (F) (ruling R77,
    `_slave_day_first`): then recipe "none", no block, a note `slave_day_first` (F).
    Ruling R67 (1): at the same date, before `return_b`, `gate.loans_differ` (B's loans out and B's players on loan from A, both
    worlds' loan fields equal) - a difference stops with nothing written and no digest.
    R40 acts only across two dates and this check only at one date: they never meet.

    `base`: the world the slave last received (`pair.Pair.base_sha256`), None when
    not known. Before any recipe, club B's squads of the three worlds are classified
    (`aimoves.classify`, the players of `master_written` deals explained): a stop
    finding stops with no recipe. The master's AI moves
    on club B: at the same date they are undone (`aimoves.undo`) and `return_b` runs
    on that block, one note `ai_undone` per move (and `ai_sheet_partial`, club B,
    when B's own team sheet kept remap's False state, ruling R8); master behind the
    slave: a note `ai_moves_waiting` (count, the slave's date) and `return_b` as
    without moves (it copies no player before the same date); master later than the
    slave: a stop `ai_move_jump` (count).
    Ruling R167 (b-market-design.md sec 4.1): the classification is `aimoves.differences`,
    whose market moves are club B's deals with third clubs made in the slave: master behind
    the slave, a note `b_market_waiting` (count, the slave's date) and `return_b` as without
    them; at the same date `market.refusals` (a stop, nothing written), then the AI's undo
    and the carry in one pass (`market.carry`), one note `market_carried` per move, and
    `market.check_carried` on the return's block; master later than the slave, a stop
    `b_market_jump` (count, the master's date); with a deal in `master_written`, a stop
    `deal_waits_b_market` (the lowest written number, the count) unless the AI moves' stop
    comes first. The carry runs only with `proven.B_MARKET` on or `accept_b_market` (the
    acceptance-only `syncstep esegui --prova-mercato`); else at the same date a stop
    `b_market_not_proven` (count), nothing written.
    Master later than the slave: only the cup winners (`place_cup_winners`; R19,
    `return_b` refuses there). Otherwise `return_b`, run once more on its own block
    when it placed a cup side and skipped a match (F14); at the same date the step
    gives club B's digest unless it stops. The recipe's block holding a cup hole
    (`_cup_hole`) is a stop.
    """
    recipe = NONE
    try:
        overlay.check_pair(master, slave, a, b)
        sacked = _sacked_stop(master, slave)
        if sacked:
            return _stop(NONE, sacked)
        if _season_hold(master, slave, a, b, base, False, base_date, born_on):
            return Step(NONE, None, gate.verdict([]))
        dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
        written = _master_written(pending_deals)
        if written and dm != ds:
            return _needs_same_date(written[0].number)
        if dm > ds:
            # F-3 correction (ii): a result of B the slave holds that the master, ahead, lacks
            # (or holds with another score) can no longer be returned: no write, no digest
            out = bytearray(bmatches.master_world(master, slave, a, b)[0])
            res = bmatches.keep_b_results(out, slave, b)
            over = tuple(o.number for o in res.overwritten)
            kept = tuple(x for x in res.kept if x not in over)
            found = ([gate.Finding("result_not_in_master", gate.STOP, kept)] if kept else []) + (
                [gate.Finding("master_played_b", gate.STOP, over)] if over else [])
            if found:
                return _stop(NONE, found)
        left, loan_notes, loan_stops = aimoves.loan_ends(master, slave, a, b)
        if loan_stops:
            # R77, F-3: the mirror of the slave's own step for this pair: its note
            # `slave_lives_day` (X) gives `slave_day_first` (X), its note `ai_moves_meet` that
            # note - nothing written here
            first = _slave_day_first(master, slave, a, b, base, pending_deals, base_date, born_on)
            if first is not None:
                return Step(NONE, None, gate.verdict([first]))
            return _stop(NONE, list(loan_stops))
        found = aimoves.differences(master, slave, base, a, b,
                                    explained=deals.explained(pending_deals) | left)
        moves, bought, stops = found.ai, found.market, found.stops
        if stops:
            return _stop(NONE, list(stops))
        if written:
            if moves or bought:
                # R66 (3): the master's AI moved B's players while a deal waits for the
                # slave: no undo over the deal (fail closed); R167: nor a carry of B's market
                other = [d for d in written if d.date != dm]
                if other:
                    return _needs_same_date(other[0].number)
                if not moves:
                    return _stop(NONE, [gate.Finding("deal_waits_b_market", gate.STOP,
                                                     (written[0].number, len(bought)))])
                return _stop(NONE, [gate.Finding("deal_waits_ai_moves", gate.STOP,
                                                 (written[0].number, len(moves)))])
            # R66 (1), amending R38: no digest, so the pair keeps the verified deal step's
            # and a change made to club B in the slave after the master's write stops the
            # delivery (`b_not_returned`) instead of being blessed here
            return Step(NONE, None, gate.verdict([]))
        if bought and dm > ds and not moves:
            # R167 (design sec 4.1): carried only at one date; a jump would put the moved
            # records into a world whose clubs' lists lack them (v1: no carry later). M6 D1:
            # the mirror of the slave's walk note (the turn rule's W1), else the stop. With
            # the AI's moves too their branch below answers (a note or a stop, never a write)
            there = slave_step(master, slave, a, b, None, base, pending_deals, base_date=base_date, born_on=born_on)
            meet = gate.verdict([gate.Finding("b_market_meet", gate.NOTE, (len(bought), dm))])
            if (there.recipe, there.block, there.verdict) == (NONE, None, meet):
                return Step(NONE, None, meet)
            return _stop(NONE, [gate.Finding("b_market_jump", gate.STOP, (len(bought), dm))])
        if after_change and dm == ds and moves and not (proven.SEASON_CHANGE or accept_season):
            # T14 (S-5): an undo after a season change has never run on the game
            return _stop(NONE, [gate.Finding("ai_move_after_change", gate.STOP, (len(moves),))])
        notes = list(loan_notes) + list(found.notes)        # M6 re-check: told, nothing carried
        start = master
        if moves:
            if dm > ds:
                # F-3 (Part 3.6 (c)): the mirror of the slave's walk note; after a clash on the
                # slave's day the named stop; else the jump the moves block
                there = slave_step(master, slave, a, b, None, base, pending_deals, base_date=base_date, born_on=born_on)
                meet = gate.verdict([gate.Finding("ai_moves_meet", gate.NOTE, (len(moves), dm))])
                if (there.recipe, there.block, there.verdict) == (NONE, None, meet):
                    return Step(NONE, None, meet)
                clash = bmatches.clash_in_master(bmatches.master_world(master, slave, a, b)[0], slave, a, b)
                if clash is not None and clash.date == ds:
                    return _stop(NONE, [gate.Finding("clash_ai_moves", gate.STOP, (len(moves), ds))])
                return _stop(NONE, [gate.Finding("ai_move_jump", gate.STOP, (len(moves),))])
            if dm < ds:
                notes.append(gate.Finding("ai_moves_waiting", gate.NOTE, (len(moves), ds)))
        if bought and dm < ds:
            notes.append(gate.Finding("b_market_waiting", gate.NOTE, (len(bought), ds)))
        if dm == ds and bought and not (proven.B_MARKET or accept_b_market):
            # M6 review D3: the carry is not proven on the game: nothing written
            return _stop(NONE, [gate.Finding("b_market_not_proven", gate.STOP, (len(bought),))])
        if dm == ds and (moves or bought):
            # R167: the AI's undo and the market carry in one pass on one block, before the return
            refused = market.refusals(master, slave, a, b, bought, moves)
            if refused:
                return _stop(NONE, refused)
            carried, partial = market.carry(master, slave, base, a, b, moves, bought)
            start = bytes(carried)
            notes += _ai_undone(moves) + _market_carried(bought)
            if partial:
                notes.append(gate.Finding("ai_sheet_partial", gate.NOTE, (b,)))
        if dm == ds:
            # R67 (1): before the return copies B's records, the loans between the clubs
            # (R66 (2)'s and their mirror) must agree; else a stop, nothing written
            differ = gate.loans_differ(start, slave, a, b, deals.explained(pending_deals))
            if differ:
                return _stop(NONE, differ)
        if dm > ds:
            recipe = PLACE_CUP
            block, placed, not_placed = returnb.place_cup_winners(master, slave, a, b)
            return _step(recipe, block, master,
                         gate.check_place(placed, not_placed) + _cup_hole(block, "master", b))
        recipe = RETURN_B
        r = returnb.return_b(start, slave, a, b)
        if r.cup_placements > 0 and r.skipped:
            r = _merged(r, returnb.return_b(bytes(r.block), slave, a, b))
        findings = notes + gate.check_return(start, slave, a, b, r)
        if dm == ds and bought:
            findings += market.check_carried(r.block, slave, a, b, bought)
        findings += _cup_hole(r.block, "master", b)
        stop = gate.verdict(findings).kind == gate.STOP
        digest = overlay.club_digest(slave, b) if dm == ds and not stop else None
        step = _step(recipe, r.block, master, findings, b_digest=digest)
        new = sorted((d for d in pending_deals if d.state == "new"), key=lambda d: d.number)
        if not new or dm != ds or stop or step.block is not None:
            # the return still has something to write (or stops): it goes first, the deal waits
            return step
        recipe = DEAL
        deal = new[0]
        loan = deals.loan_of(deal, pending_deals) if deal.kind == deals.OPTION else None
        block = deals.master_side(master, slave, a, b, deal, loan)
        findings = _cup_hole(block, "master", b)
        stop = gate.verdict(findings).kind == gate.STOP
        return _step(DEAL, block, master, findings,
                     b_digest=None if stop else overlay.club_digest(slave, b))
    except SyncError as e:
        return _stop(recipe, [gate.sync_error(e)])


def slave_step(master: bytes, slave: bytes, a: int, b: int, b_digest: str | None,
               base: bytes | None = None, pending_deals: Sequence[deals.Deal] = (), *,
               accept_clash_leg: bool = False, base_date: datetime.date | None = None,
               born_on: datetime.date | None = None) -> Step:
    """The step of the slave (`slave` = the live block, `master` = the other world).

    `pending_deals`: every deal of the pair (Task 13); none gives the step as before.
    The deals in `master_written` are delivered with the loop, recipe still
    "loop_slave": only at the same date and only when each is dated the slave's date,
    else a stop `deal_needs_same_date` (the lowest such number; rulings R45, R63 (5))
    before the loop - checked first, the slave ahead of the master included (ruling R76,
    A-I-4; recipe "none" then). On the loop's block `deals.slave_side` writes B's user side of
    them (its notes `deal_received` join the findings), then `gate.check_loop` runs with
    exactly their players explained (ruling R63 (1); at the same date it also compares
    the loan fields of B's loaned-out players and of B's players on loan from A, R66 (2),
    R67 (1)). The master's world not holding a delivered deal's write (`deals.NotInMaster`:
    a player not at his new club, an option's record without the exercise) is the stop
    `deal_not_in_master` (number, its `master_version`; R76, A-I-1). A `master_written` deal whose
    `slave_version` is set is delivered the same way (ruling R54). Ruling R40: a loan
    ending between the two dates with the master later stops `loan_end_jump` - unless
    every such loan ends on the lived day F that `_lives_day_alone` names (R76, A-I-3):
    then the stop is held, its players left out of the classification and of the jump's
    loan check, and it is returned with any stop that follows, while the note
    `slave_lives_day` replaces it when the dry probe confirms F (below).
    Ruling R76 (A-I-2), on a jump after the classification: `gate.loans_moved` compares
    the loans between the two clubs of the master with the base's (the explained and the
    held players left out), with the slave's when there is no base (ruling R78): a
    difference stops `loan_differs`.

    `b_digest`: club B's digest the last master step gave; `base`: as `master_step`.
    The slave ahead of the master receives nothing. Before the loop: B's matches the
    master's AI played (design sec 5.4) stop; so do club B's squad differences
    (`aimoves.classify`): each stop finding with its own code, and the master's AI
    moves `ai_move_jump` (count) when the master is later than the slave, else
    `ai_moves_to_undo` (count; ruling R11: at the same date the master's step undoes
    them first, a stop of its own, never read as a stale digest). Ruling R167: club B's
    market moves (`aimoves.differences`) stop `b_market_jump` (count, the master's date)
    when the master is later, else `b_market_to_carry` (count): the master's step carries
    them first, at one date. M6 review D1: with the master later and the turn rule's walk
    to meet (`ai_moves_meet` or `b_market_meet`), the market moves alone give the note
    `b_market_meet` (count, dm), nothing written; the master's step mirrors that note.
    After those stops (ruling R66: they keep their priority), F-2 (R69 (1)): a jump
    across a lived day F (`ds <= F < dm`) that the turn rule sends the slave to live
    alone (`_lives_day_alone`) gives recipe "none", no block, and a note
    `slave_lives_day` (F) in place of the transplant's refusal (the slave on 31/08 or
    31/01) or the gate's `jump_across`; where the turn rule says otherwise those stops
    stay (no `TIMESTATE` here). Ruling R70: the note only after the loop's dry probe
    (`allow_deadline_jump`, block discarded) and `gate.check_loop` stop for the jump's
    own reasons alone (`_jump_only`: `jump_across` of F itself, R76 M-4, or the
    time-state stop); any other stop of that check
    (it judges the two input worlds: `result_not_returned`, `master_played_b`, ...) is
    returned with the step's other findings, no note, no block.
    At the same date the master must hold club B as the slave has it (the digest), else stop. On a jump
    club B's records come from the slave (`keep_b`) when the master never got them,
    or when the master's AI changed more than the time bytes (design sec 5.1).
    After the loop the two worlds may differ only in the user overlay, plus club
    B's records with `keep_b` (note 9). The loop's block holding a cup hole
    (`_cup_hole`) is a stop. Ruling R90 (1): with `keep_b`, the master's world holding the
    clash played that the slave holds unplayed (`_clash_in_master`) is an ask `clash_kept_b`
    (its date, its number): the clash's appearances of B's players do not reach the slave.
    F-7 (R90 (1)): at the same date with no deal delivered, a block that differs from the live
    slave only by reload noise (`_noise_only`) is not returned (no block, verdict unchanged).
    """
    recipe = NONE
    held: list[gate.Finding] = []      # R76 (A-I-3): R40's stops held for the lived day
    try:
        overlay.check_pair(master, slave, a, b)
        sacked = _sacked_stop(master, slave)
        if sacked:
            return _stop(NONE, sacked)
        if _season_hold(master, slave, a, b, base, True, base_date, born_on):
            return Step(NONE, None, gate.verdict([]))
        dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
        written = _master_written(pending_deals)
        # R76 (A-I-4): a written deal is checked before `dm < ds` (the slave ahead too)
        late = written if dm != ds else [d for d in written if d.date != ds]
        if late:
            return _stop(NONE if dm < ds else LOOP_SLAVE,
                         [gate.Finding("deal_needs_same_date", gate.STOP, (late[0].number,))])
        if dm < ds:
            return Step(NONE, None, gate.verdict([]))
        recipe = LOOP_SLAVE
        # F-3 (Part 3.3): after a clash, by the advice (ds == u < dm), the named stops of the
        # turn rule's row 1 variant and row C (`giro.clash_leg`, one place), before every check
        accept = proven.CLASH_LEG_ACCEPT or accept_clash_leg
        leg = giro.clash_leg(master, slave, a, b, base, pending_deals, accept)
        if leg is not None and leg.code:
            return _stop(recipe, [gate.Finding(leg.code, gate.STOP, leg.data)])
        accepted = leg.accepted if leg is not None and accept else ()
        passed = turns.master_passed_b_match(master, slave, a, b)
        if passed and set(passed) != set(accepted):
            return _stop(recipe, [gate.Finding("master_played_b", gate.STOP, passed)])
        loan_stops = aimoves.loan_ends(master, slave, a, b)[2]
        days = frozenset(f.data[1] for f in loan_stops)
        lived, walk = _walk(master, slave, a, b, b_digest, base, pending_deals, days, base_date, born_on) if dm > ds else (None, None)
        meet = walk is not None and not walk.blocked and walk.reason == "ai_moves_meet"
        if loan_stops:
            # R76 (A-I-3), F-3 (Part 3.4): a loan ending on or after the walk day X the turn rule
            # names (and before the master's date) is no stop yet: the slave lives X alone and its
            # game ends the loan by itself; so while the turn rule sends the slave to meet the
            # moves. The stop is held and comes back with any other stop, the note only if the
            # dry probe confirms
            if not meet and (lived is None or any(not lived <= f.data[1] < dm for f in loan_stops)):
                return _stop(recipe, list(loan_stops))
        held = list(loan_stops)
        ended = frozenset(f.data[0] for f in held)       # their players
        found = aimoves.differences(master, slave, base, a, b,
                                    explained=deals.explained(pending_deals) | ended)
        moves, bought, stops = found.ai, found.market, found.stops
        # M6 review D1: the turn rule sends the slave to walk to the master's date (W1)
        walk_meets = (dm > ds and walk is not None and not walk.blocked
                      and walk.reason in ("ai_moves_meet", "b_market_meet"))
        if stops or (bought and not walk_meets) or (moves and not (dm > ds and meet)):
            moved = []
            if moves:
                moved = [gate.Finding("ai_move_jump", gate.STOP, (len(moves),)) if dm > ds
                         else gate.Finding("ai_moves_to_undo", gate.STOP, (len(moves),))]
            if bought and not walk_meets:
                # R167 (design sec 4.1): the master carries B's market first, at one date
                moved.append(gate.Finding("b_market_jump", gate.STOP, (len(bought), dm)) if dm > ds
                             else gate.Finding("b_market_to_carry", gate.STOP, (len(bought),)))
            return _stop(recipe, held + list(stops) + moved)
        if dm > ds:
            # R76 (A-I-2): on a jump the loans between the two clubs as the base has them (an
            # option exercised in the master's menus); after R40, whose loans it leaves out
            differ = gate.loans_moved(master, base, slave, a, b, deals.explained(pending_deals) | ended)
            if differ:
                return _stop(recipe, held + differ)
        if bought and not moves:
            # M6 review D1: club B's market waits for the walk to the master's date: a note,
            # nothing written (the slave plays on alone; no loop)
            return Step(NONE, None, gate.verdict([gate.Finding("b_market_meet", gate.NOTE,
                                                               (len(bought), dm))]))
        if moves:
            # F-3 (Part 3.5): the turn rule sends the slave to meet the moves (W1): the walk's dry
            # probe, its block discarded; the note when it stops only for the jump itself
            r = transplant.loop_slave(master, slave, a, b, keep_b_players=False, allow_deadline_jump=True)
            checked = gate.check_loop(master, slave, a, b, r, False)
            if _jump_only(checked, ds, dm):
                return Step(NONE, None, gate.verdict([gate.Finding("ai_moves_meet", gate.NOTE, (len(moves), dm))]))
            return _stop(recipe, held + [f for f in checked if f.kind == gate.STOP])
        returned = b_digest is not None and b_digest == overlay.club_digest(slave, b)
        notes = list(held) + list(found.notes)              # M6 re-check: told, nothing carried
        if dm == ds:
            keep_b = False
            if not returned:
                return _stop(recipe, [gate.Finding("b_not_returned", gate.STOP)])
        else:
            keep_b = not returned
            if returned:
                world = bmatches.master_world(master, slave, a, b)[0]
                slots = clubs.club_player_slots(slave, master, b)
                # R151 (owner, 10/12/2026): A's players on loan at B: their contract end and
                # wage are the master's own, not the AI's touch
                differ = overlay.club_record_differences(world, slave, slots, L.PLAYER_TIME,
                                                         L.PLAYER_TIME_MASKS,
                                                         lent=overlay.lent_by(master, slave, a, b, a))
                if differ or overlay.squad_parts_differ(world, slave, b):
                    keep_b = True
                    notes.append(gate.Finding("ai_touched_b", gate.NOTE, (len(differ),)))
        # with a day to live (F-2, R69 (1)) the loop is only a dry probe (R70): its block is
        # never written, so a jump out of a deadline day may be built for its check; any
        # other loop runs as before, with no core flag
        probe = {"allow_deadline_jump": True} if lived is not None else {}
        if lived is None and transplant.deadline_jump(master, slave):
            # F-3 (R90 (b)): a jump out of a deadline day no advice names: a named stop in place
            # of the transplant's English refusal
            return _stop(recipe, held + [gate.Finding("deadline_jump", gate.STOP, (ds, dm))])
        if accepted:
            # F-3 [Q2-A] (R96): the one product use of the core's `accept_ai_played`, only on this
            # path (the switch, or the acceptance-only flag), never with a dry probe
            probe = {"accept_ai_played": True}
        if held:
            # R76 (A-I-3): with a held loan end the loop is only the dry probe; B's records are
            # not kept from the slave there (`keep_club_players` refuses the held players' club
            # change, which the slave's game makes on F), and `keep_b` copies nothing else the
            # probe's check judges
            keep_b = False
        r = transplant.loop_slave(master, slave, a, b, keep_b_players=keep_b, **probe)
        if written:                     # only at the same date: a later master stopped above
            notes += deals.slave_side(r.block, slave, a, b, written, pending_deals)
        checked = gate.check_loop(master, slave, a, b, r, keep_b, explained=deals.explained(written))
        if accepted:
            # [Q2-A]: the loop must have taken exactly the accepted matches; then `check_loop`'s
            # `master_played_b` of exactly them becomes the ask
            if tuple(sorted(r.ai_played_b_matches)) != tuple(sorted(accepted)):
                return _stop(recipe, held + [gate.Finding("master_played_b", gate.STOP,
                                                          r.ai_played_b_matches or tuple(accepted))])
            mine = gate.Finding("master_played_b", gate.STOP, r.ai_played_b_matches)
            ask = gate.Finding("clash_leg_b_match", gate.ASK, (leg.data[0], tuple(accepted), leg.first))
            checked = [ask if f == mine else f for f in checked]
        if lived is not None and _jump_only(checked, ds, dm):
            # F-2, R69 (1), R70: the loop's check stops only for the jump itself: the slave
            # lives that day on its own, the jump comes after it (R76 (A-I-3): a loan ending
            # that day included, its held stop dropped)
            return Step(NONE, None, gate.verdict([gate.Finding("slave_lives_day", gate.NOTE, (lived,))]))
        findings = notes + checked
        if written:
            # R63 (1), corrected by R66: the post-check catches `slave_side` writing into B's
            # records or squad parts; it does not close the opening made by `explained` (the
            # output's B is the master's by construction). That opening is guarded by the
            # digest (R66 (1)) and by `check_loop`'s per-id comparison of the other players
            findings += [f for f in gate.check_delivered(master, r.block, b) if f not in findings]
        league, same = bmatches.league_case(master, slave, a, b)
        allowed = verify.club_player_ranges(master, slave, b) if keep_b else []
        # R151 (owner, 10/12/2026): the loop takes the contract end and wage of B's players
        # on loan at A from the slave
        allowed = [*allowed, *overlay.loan_owned_ranges(master, slave, a, b, b)]
        outside = verify.outside_overlay(master, bytes(r.block), a, b, league if same else None,
                                         also_allowed=allowed)
        if outside:
            findings.append(gate.Finding("outside_overlay", gate.STOP, (len(outside),)))
        findings += _cup_hole(r.block, "slave")
        if keep_b:
            # R90 (1), stage 21 D11: B's records kept from the slave while the master's world
            # holds the clash played: its appearances of B's players stay in the master only
            clash = _clash_in_master(bmatches.master_world(master, slave, a, b)[0], slave, a, b)
            if clash is not None:
                findings.append(gate.Finding("clash_kept_b", gate.ASK, (clash.date, clash.number)))
        if dm == ds and not written and _noise_only(r.block, slave):
            # F-7, R90 (1): only reload noise left to write (the same rule as the reload check,
            # so nothing is skipped that the check could verify): no block, verdict unchanged.
            # A delivery of deals is always written; a jump's date is never noise
            return Step(recipe, None, gate.verdict(findings), keep_b=keep_b)
        return _step(recipe, r.block, slave, findings, keep_b=keep_b)
    except deals.NotInMaster as e:
        return _stop(recipe, held + [_not_in_master(e, pending_deals)])
    except SyncError as e:
        return _stop(recipe, held + [gate.sync_error(e)])


def _season_common(master: bytes, slave: bytes, a: int, b: int, base: bytes | None,
                   include_playoffs: bool = False) -> list[gate.Finding]:
    """The stops every season step looks at first, in this order (T14): the coach's club
    (Task 18a, before `overlay.check_pair`, which would raise a plain error), the pair, the sacked
    flag (T12), the play-offs when asked, then what changed at the season change (Task 18a: `season.case_stops`). A finding list means: stop, nothing written. SyncError propagates."""
    found = season.coach_stop(master, slave, a, b)
    if found:
        return found
    overlay.check_pair(master, slave, a, b)
    found = _sacked_stop(master, slave)
    if found:
        return found
    if include_playoffs:
        found = season.playoffs_stop(master, slave, a, b)
        if found:
            return found
    return season.case_stops(master, base, a, b)


def _no_base_stop(base: bytes | None) -> list[gate.Finding]:
    """T14 fix round, M1: the carry and the season transplant need the 30/06 block (it tells the
    agreement players from the AI's moves and `season.case_stops` reads the relegation and the league
    case against it): without it, stop `season_base_unknown`, nothing written."""
    return [] if base is not None else [gate.Finding("season_base_unknown", gate.STOP)]


def _june_loans(master: bytes, slave: bytes, pending_deals: Sequence[deals.Deal]
                ) -> tuple[frozenset[int], list[gate.Finding]]:
    """P-4 (plan Task 18 step 4): the `done` loans between the clubs that ended on 30/06 of the old
    season: (the players of those that `deals.loan_state` finds "ended" - both games end them by
    themselves, so they are no moves to carry -, []); the first that is not ended gives
    (empty, [stop `loan_not_ended` (number, player, loan end)])."""
    ds = blockmap.current_date(slave)
    if ds is None:
        raise SyncError("the slave block has no valid current date")
    old_end = datetime.date(ds.year, *L.SEASON_LAST_DAY)
    ended: set[int] = set()
    for d in sorted(pending_deals, key=lambda d: d.number):
        if d.state == "done" and d.kind in deals.LOANS and d.loan_end == old_end:
            if deals.loan_state(master, slave, d) != "ended":
                return frozenset(), [gate.Finding("loan_not_ended", gate.STOP, (d.number, d.player, d.loan_end))]
            ended.add(d.player)
    return frozenset(ended), []


def season_carry_step(master: bytes, slave: bytes, a: int, b: int, base: bytes | None,
                      pending_deals: Sequence[deals.Deal] = (), *, accept_b_market: bool = False) -> Step:
    """T14, R187 (c) (ledger R187, T13 review M1): the master's write at the 01/07 meeting that
    carries the players club B lost in the slave at its own change (an agreement the owner
    accepted there, `season.departures`) into the master, BEFORE the season transplant, so that
    the transplant does not bring them back into B's squad with a lone `STATUS_LEFT` row.

    The master (the loaded world, at 01/07) and the slave (its photograph, at 01/07, after its
    own change) must be at one date. In this order, the first stop ends it with no block: the
    coach's club, the pair, the sacked flag, `season.case_stops` (a relegation, a changed league
    case), `season.squad_change`'s stops, `aimoves.differences`' stops. No departure to carry:
    recipe "none", no block. The carry is `market.carry` with the slave's departures as market
    moves (the same code as club B's market, R167; with `proven.B_MARKET` off, stop
    `b_market_not_proven` unless `accept_b_market`), `market.refusals` first, then the notes
    `market_carried`; `market.check_carried` and the cup-hole check on its block. Anything else
    that differs in B's squads (the master AI's moves, another market move) is a SyncError, not
    a carry: this step carries the agreement players and nothing more."""
    recipe = NONE
    try:
        found = _season_common(master, slave, a, b, base) or _no_base_stop(base)
        if found:
            return _stop(NONE, found)
        agreed, stops = season.squad_change(master, slave, base, b)
        if stops:
            return _stop(NONE, list(stops))
        if not agreed:
            return Step(NONE, None, gate.verdict([]))
        dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
        if dm is None or dm != ds:
            raise SyncError("the carry needs the two worlds at one date (master %s, slave %s)" % (dm, ds))
        june, found = _june_loans(master, slave, pending_deals)
        if found:
            return _stop(NONE, found)
        diff = aimoves.differences(master, slave, base, a, b,
                                   explained=deals.explained(pending_deals) | june)
        if diff.stops:
            return _stop(NONE, list(diff.stops))
        if diff.ai or {m.player for m in diff.market} != set(agreed) or any(
                m.kind != aimoves.DEPARTURE or m.club_master != b for m in diff.market):
            raise SyncError("the season carry takes only the agreement players %s: the squads differ "
                            "in more (AI moves %d, market moves %d)"
                            % (agreed, len(diff.ai), len(diff.market)))
        if not (proven.B_MARKET or accept_b_market):
            return _stop(NONE, [gate.Finding("b_market_not_proven", gate.STOP, (len(diff.market),))])
        recipe = SEASON_CARRY
        refused = market.refusals(master, slave, a, b, diff.market)
        if refused:
            return _stop(recipe, refused)
        carried, _partial = market.carry(master, slave, base, a, b, (), diff.market)
        findings = (_market_carried(diff.market) + list(diff.notes)
                    + market.check_carried(carried, slave, a, b, diff.market) + _cup_hole(carried, "master", b))
        return _step(recipe, carried, master, findings)
    except SyncError as e:
        return _stop(recipe, [gate.sync_error(e)])


def season_step(master: bytes, slave: bytes, a: int, b: int, base: bytes | None,
                master_region: bytes | None, slave_region: bytes | None,
                pending_deals: Sequence[deals.Deal] = ()) -> Step:
    """T14, Task 18 (steps 4a-4b; amended 09/12): the slave's block at the season change. `slave` =
    the live slave at 01/07 (after its own change), `master` = the master's photograph at its first
    stop (after the carry, `season_carry_step`), `master_region` its region photograph of the same
    save, `slave_region` the live region, `base` the block the slave received at 30/06. In this
    order, the first stop ends it with no block:
    1. the coach's club, the pair, the sacked flag, the play-offs, `season.case_stops`
       (`_season_common`), then no base: stop `season_base_unknown` (M1);
    2. `season.change_check` (T13 review m6: after the sacked check, before the transplant);
    3. `season.squad_change`: its stops; the slave's agreement players still in the master's B
       (R187 (c): the carry did not run) are the stop `season_carry_missing` (they would come back
       with a lone `STATUS_LEFT` row; the plan's note `season_agreement_undone` is not used);
    4. every `done` loan of `pending_deals` that ended on 30/06 of the old season: `loan_state`
       must be "ended", else stop `loan_not_ended` (P-4: both games end them by themselves);
    5. `transplant.season_slave(master, slave, a, b, keep_b_players=False)`;
    6. a note `season_received` (date, league); `verify.outside_overlay` of the result against the
       master (the league ranges and the order list are expected to differ for a different-league
       pair, the same-league one is put in the master's order) not empty: stop `outside_overlay`;
       the cup-hole check.
    Recipe "season_slave"; a SyncError is the stop `sync_error` (or its own code,
    `transplant.SeasonRefused`)."""
    recipe = NONE
    try:
        found = _season_common(master, slave, a, b, base, include_playoffs=True) or _no_base_stop(base)
        if found:
            return _stop(NONE, found)
        found = season.change_check(master, slave, master_region, slave_region, season.league_comps(master))
        if found:
            return _stop(NONE, found)
        agreed, stops = season.squad_change(master, slave, base, b)
        if stops:
            return _stop(NONE, list(stops))
        if agreed:
            return _stop(NONE, [gate.Finding("season_carry_missing", gate.STOP, agreed)])
        _, found = _june_loans(master, slave, pending_deals)
        if found:
            return _stop(NONE, found)
        ds = blockmap.current_date(slave)
        recipe = SEASON_SLAVE
        r = transplant.season_slave(master, slave, a, b, keep_b_players=False)
        findings = [gate.Finding("season_received", gate.NOTE, (ds, r.league))]
        allowed = []
        if not r.same_league:
            lo = order.list_off(bytes(r.block), r.league)
            allowed = [*order.league_ranges(bytes(r.block), r.league),
                       (lo, lo + len(order.members(bytes(r.block), r.league)) * L.ORDER_TOKEN)]
        outside = verify.outside_overlay(master, bytes(r.block), a, b, r.league if r.same_league else None,
                                         also_allowed=allowed)
        if outside:
            findings.append(gate.Finding("outside_overlay", gate.STOP, (len(outside),)))
        findings += _cup_hole(r.block, "slave")
        return _step(recipe, r.block, slave, findings)
    except SyncError as e:
        return _stop(recipe, [gate.sync_error(e)])


def season_master_step(master: bytes, slave: bytes, a: int, b: int) -> Step:
    """T14, Task 18 row 3f (amended 09/12): the master leg of a different-league pair. `master` = the
    live master at 01/07, `slave` = the slave's photograph after its season write was saved and
    reloaded (the season block: B first, the master's own draw). The coach's club, the pair, the
    sacked flag, `transplant.season_master` (its refusals: the master is not at the block's date,
    the source is not the master's own draw, `SeasonRefused`); the cup-hole check on the result.
    Recipe "season_master". The proof that the master then holds the slave's league is
    `league_check` after the master's own reload."""
    recipe = NONE
    try:
        found = _season_common(master, slave, a, b, None)
        if found:
            return _stop(NONE, found)
        recipe = SEASON_MASTER
        block = transplant.season_master(master, slave, a, b)
        return _step(recipe, block, master, _cup_hole(block, "master", b))
    except SyncError as e:
        return _stop(recipe, [gate.sync_error(e)])


def league_check(master_reloaded: bytes, slave: bytes, b: int) -> list[gate.Finding]:
    """T14, row 3f, after the master leg's reload: the stop `league_not_equal` (b's league comp)
    unless the master holds the slave's league `L` byte for byte (`season.league_bytes_equal`,
    plan Task 17: the master leg's own proof) and B's pairings agree (`season.league_equal`)."""
    league = matches.league_of(slave, b)
    if league is None:
        raise SyncError("club 0x%X has no league in the slave" % b)
    if season.league_equal(master_reloaded, slave, b) and season.league_bytes_equal(master_reloaded, slave, league):
        return []
    return [gate.Finding("league_not_equal", gate.STOP, (league,))]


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
