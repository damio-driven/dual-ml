"""Return of club B into the master (reference sec 4.f): blocks in, block out.

Inputs are never mutated. A return that cannot run safely raises SyncError and
returns nothing. The output starts from the master's block, so its live pointer
is the master's.
"""
import struct
from dataclasses import dataclass

from dualml import blockmap
from dualml.sync import SyncError, clubs, layout as L, matches, order, overlay
# Shared with the loop transplant (same package): the league case of the pair,
# the pairings of a league and the copy of B's result parts (sec 4.d step 6 =
# sec 4.f step 2).
from dualml.sync.transplant import _keep_b_results, _league_case, _pairings


@dataclass(frozen=True)
class Overwritten:
    """A B match the master's AI had played with another result part."""
    number: int
    master_score: tuple[int, int]     # (home, away) goals the master had
    slave_score: tuple[int, int]      # (home, away) goals written from the slave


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


def _score(d: matches.Detail) -> tuple[int, int]:
    return d.home_goals, d.away_goals


def _record_off(matchday_off: int, position: int) -> int:
    return matchday_off + L.MATCHDAY_RECORDS + position * L.MATCHDAY_RECORD_STRIDE


def _place_cup_winners(out: bytearray, master: bytes, slave: bytes, b: int, league: int,
                       skipped: set[int]) -> int:
    """Sec 4.f step 6 (`slsync.py:cmd_cupfix`); returns the sides written.

    For each match of B played in the slave, outside B's league, not in `skipped`
    (step 2 found no usable master record for it), whose date the master has
    passed (the round day is behind it): in every matchday of that
    competition after the one holding the match (slave's array order), each
    record side holding one of the match's two clubs is written into the master's
    record at the same array position, when that record has the same match number
    and both its array side (home / away) and its detail side (+0x14 / +0x18) are
    0xFFFFFFFF in the master. Anything else is left as it is.
    """
    today = blockmap.current_date(master)
    written = 0
    for x in matches.club_details(slave, b):
        if not x.played or x.comp == league or x.number in skipped or x.date is None or x.date >= today:
            continue
        pair = {x.home, x.away}
        mds = matches.league_matchdays(slave, x.comp)
        holding = [i for i, md in enumerate(mds) if any(f.number == x.number for f in md.fixtures)]
        if not holding:
            continue
        for md in mds[holding[0] + 1:]:
            if struct.unpack_from("<I", master, md.off + L.MATCHDAY_COMP)[0] != md.comp:
                continue
            for f in md.fixtures:
                rec = _record_off(md.off, f.position)
                if struct.unpack_from("<H", master, rec + L.RECORD_NUMBER)[0] != f.number:
                    continue
                target = matches.detail(master, f.number)
                if target is None:
                    continue
                for rec_side, det_side, club in ((L.RECORD_HOME, L.DETAIL_HOME, f.home),
                                                 (L.RECORD_AWAY, L.DETAIL_AWAY, f.away)):
                    if club not in pair:
                        continue
                    arr, det = rec + rec_side, target.off + det_side
                    if struct.unpack_from("<I", out, arr)[0] != L.NO_TOKEN \
                            or struct.unpack_from("<I", out, det)[0] != L.NO_TOKEN:
                        continue
                    struct.pack_into("<I", out, arr, club)
                    struct.pack_into("<I", out, det, club)
                    written += 1
    return written


def return_b(master: bytes, slave: bytes, a: int, b: int) -> ReturnResult:
    """Sec 4.f steps 1-4 and 6: club B's season from the slave into the master.

    A master dated later than the slave raises SyncError before any write: its
    AI may have played B's matches between the two dates (sec 4 rule 5, sec 4.e
    "avoid" case); the slave is first transplanted forward (`loop_slave`).
    1. Same league: the slave's `L` put back in the master's order
       (`order.reorder(slave, L, A)`); any (matchday, position) pairing then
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
    4. Only when the two blocks are at the same date: B's whole player records
       and squad parts from the slave (`players_copied`).
    6. Cup winners the master did not place (`_place_cup_winners`).
    Step 5 (outside region) is not done here.
    """
    overlay.check_pair(master, slave, a, b)
    dm, ds = blockmap.current_date(master), blockmap.current_date(slave)
    if dm > ds:
        raise SyncError("the master's date %s is later than the slave's %s: its AI may have played "
                        "club B's matches in between; transplant the slave forward first" % (dm, ds))
    league, same = _league_case(master, slave, a, b)
    source = slave
    if same:
        source = bytes(order.reorder(slave, league, a))
        if _pairings(source, league) != _pairings(master, league):
            raise SyncError("calendar of competition 0x%X: the slave's in A-first order differs "
                            "from the master's" % league)
    out = bytearray(master)
    kept, comps, skipped = _keep_b_results(out, source, b)
    overwritten = []
    for number in kept:
        before = matches.detail(master, number)
        if before.played:
            overwritten.append(Overwritten(number, _score(before), _score(matches.detail(source, number))))
    recomputed: tuple[int, ...] = ()
    if league in comps:
        clubs.apply_table(out, league)
        recomputed = (league,)
    players = dm == ds
    if players:
        overlay.keep_club_players(out, slave, master, b)
    placed = _place_cup_winners(out, master, slave, b, league, set(skipped))
    return ReturnResult(out, tuple(kept), tuple(overwritten), recomputed, players, placed, tuple(skipped))
