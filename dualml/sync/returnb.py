"""Return of club B into the master (reference sec 4.f): blocks in, block out.

Inputs are never mutated. A return that cannot run safely raises SyncError and
returns nothing. The output starts from the master's block, so its live pointer
is the master's.
"""
import struct
from dataclasses import dataclass

from dualml import blockmap
from dualml.sync import SyncError, bmatches, clubs, layout as L, matches, overlay


# Defined next to the shared result copy; kept here under its old name.
Overwritten = bmatches.Overwritten


@dataclass(frozen=True)
class ReturnResult:
    """Output of `return_b`: the block to write into the master and what it did."""
    block: bytearray
    matches: tuple[int, ...]          # B's matches whose result part came from the slave
    overwritten: tuple[Overwritten, ...]   # those the master held played with another result part
    recomputed: tuple[int, ...]       # competitions whose stat slots were recomputed
    players_copied: bool              # B's player records and squad parts copied (same date only)
    cup_placements: int               # cup sides filled by step 6
    skipped: tuple[int, ...]          # B's matches played in the slave with no usable master record
    # B's cup matches with a next-round side the slave holds that step 6 could not
    # place (see `place_cup_winners`); a non-empty tuple is a stop for a person
    cup_not_placed: tuple[int, ...]


def _place_cup_winners(out: bytearray, slave: bytes, b: int, league: int) -> tuple[list[int], list[int]]:
    """Step 6 on `out` (the master's world); returns (placed, not placed), see `place_cup_winners`."""
    today = blockmap.current_date(out)
    placed: list[int] = []
    not_placed: list[int] = []
    for s in bmatches.cup_sides(slave, b, league):
        if s.date is None or s.date >= today:
            continue                     # the master has not passed the round gate yet
        x, y = matches.detail(slave, s.match), matches.detail(out, s.match)
        same = (y is not None and y.played and (y.home, y.away) == (x.home, x.away)
                and bmatches.result_part(out, y) == bmatches.result_part(slave, x))
        got = bmatches.side_in(out, s) if same else None
        if got == (s.club, s.club):
            continue                     # already placed
        if s.comp in L.NATIONAL_CUPS and got == (L.NO_TOKEN, L.NO_TOKEN):
            struct.pack_into("<I", out, s.array_side, s.club)
            struct.pack_into("<I", out, s.detail_side, s.club)
            placed.append(s.match)
        elif s.match not in not_placed:
            not_placed.append(s.match)
    return placed, not_placed


def place_cup_winners(master: bytes, slave: bytes, a: int, b: int
                      ) -> tuple[bytearray, tuple[int, ...], tuple[int, ...]]:
    """Sec 4.f step 6 (`slsync.py:cmd_cupfix`): cup winners the master's game did not place.

    The game does not place the winner of a match written from outside (sec 1.6):
    only the slave, which played it, holds the placement. Returns (the master's
    block with the placements, placed, not placed). Unlike `return_b` this has no
    "master later than the slave" refusal: it copies no result and no player, it
    only fills an empty side.

    Scan (`bmatches.cup_sides`): for each match of B played in the slave outside
    B's league, each record side of the round its tie feeds holding one of its two
    clubs in the slave (deeper rounds never: the slave's own simulation). A side is
    considered only when the master's date is after the round gate (`CupSide.date`:
    the latest date of the slave's records of that competition between the same two
    clubs, so a two-legged tie waits for its second leg). Then:
    - placed (one entry per side written, the number of B's match): the
      competition is a national cup (`L.NATIONAL_CUPS`, the only placement proven
      on the game), the master holds B's match played with the same clubs and the
      same result part as the slave, the master's record at the same array
      position has the same competition and match number, and both its array side
      (home / away) and its detail side (+0x14 / +0x18) are 0xFFFFFFFF; the
      slave's club is written to both;
    - nothing to do: both sides already hold that club;
    - not placed (distinct numbers of B's matches): anything else (any other
      competition, supercups and European ties included; B's match missing,
      unplayed or with another result in the master; no record of that number at
      that place; a side holding another value).
    """
    overlay.check_pair(master, slave, a, b)
    league, _ = bmatches.league_case(master, slave, a, b)
    out = bytearray(master)
    placed, not_placed = _place_cup_winners(out, slave, b, league)
    return out, tuple(placed), tuple(not_placed)


def return_b(master: bytes, slave: bytes, a: int, b: int) -> ReturnResult:
    """Sec 4.f steps 1-4 and 6: club B's season from the slave into the master.

    A master dated later than the slave raises SyncError before any write: its
    AI may have played B's matches between the two dates (sec 4 rule 5, sec 4.e
    "avoid" case); the slave is first transplanted forward (`loop_slave`). That
    refusal protects results and players only: the cup winners the slave placed
    are lost by the forward transplant (`LoopResult.lost_cup_placements`), so in
    that case call `place_cup_winners` (step 6 alone, no date refusal) before
    `loop_slave`.
    1. Same league: the slave's `L` put back in the master's order
       (`bmatches.slave_world`); any (matchday, position) pairing then
       differing from the master's raises SyncError.
    2. Every match of B played in the slave (any date, any competition), at the
       same number in the master with the same clubs, gets the slave's result
       part (flags = the master's with the slave's played bit; bytes from +0x1C
       to the end), unless the master holds it played with an identical result
       part. Those the master held played with another result part (its AI's
       own result) are listed in `overwritten`; those with no usable master
       record (number missing, or other clubs there) are left out of the block
       and listed in `skipped`.
    3. When step 2 touched B's league `L`: every club's stat slot of `L`
       recomputed from the detail records. No other competition (cup or
       continental slots) is recomputed.
    4. Only when the two blocks are at the same date: B's player records (the bytes each
       player owns, record boundary) and squad parts from the slave (`players_copied`);
       then ruling R151: the contract end and wage of a loan between A and B that lasts
       in both worlds are the lending world's (`overlay.keep_loan_owners`).
    6. Cup winners the master did not place (`place_cup_winners`); sides it
       could not place are listed in `cup_not_placed`.
    Step 5 (outside region) is not done here.
    Step order: a next-round cup match that the slave already played while the
    master's record of it still has the empty side is listed in `skipped` by
    step 2 (other clubs there), and step 6 of the same call then fills that side.
    The match is returned by the next call: call `return_b` again when
    `cup_placements > 0` and `skipped` is not empty.
    """
    overlay.check_pair(master, slave, a, b)
    dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
    if dm > ds:
        raise SyncError("the master's date %s is later than the slave's %s: its AI may have played "
                        "club B's matches in between; transplant the slave forward first" % (dm, ds))
    source, league, _ = bmatches.slave_world(master, slave, a, b)
    out = bytearray(master)
    done = bmatches.keep_b_results(out, source, b)
    recomputed: tuple[int, ...] = ()
    if league in done.comps:
        clubs.apply_table(out, league)
        recomputed = (league,)
    players = dm == ds
    if players:
        overlay.keep_club_players(out, slave, master, b)
        # R151 (owner, 10/12/2026): a lasting loan's contract end and wage are its lending
        # world's: the master's for A's players at B, the slave's for B's players at A
        overlay.keep_loan_owners(out, master, slave, a, b)
    placed, not_placed = _place_cup_winners(out, slave, b, league)
    return ReturnResult(out, done.kept, done.overwritten, recomputed, players, len(placed),
                        done.skipped, tuple(not_placed))
