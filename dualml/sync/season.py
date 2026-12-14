"""The season's end as the product sees it (Phase 4, Task 15 light; T12, 14/12/2026).

Two read-only facts and nothing else: the coach's `sacked` flag, and how many league matches
a club has left (the generic objective reminder, Q5 = B). The owner decided (R143, choice 3)
that DualML does not watch places or zones: no standing, no table, no objective is read here.
Pure: whole blocks in, plain values out; inputs are never mutated.
"""
from dualml.sync import SyncError, check_size, layout as L, matches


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
