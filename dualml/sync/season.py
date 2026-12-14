"""The season's end as the product sees it (Phase 4, Task 15 light; T12, 14/12/2026).

Two read-only facts and nothing else: the coach's `sacked` flag, and how many league matches
a club has left (the generic objective reminder, Q5 = B). The owner decided (R143, choice 3)
that DualML does not watch places or zones: no standing, no table, no objective is read here.
Pure: whole blocks in, plain values out; inputs are never mutated.
"""
from dualml.sync import SyncError, bmatches, check_size, layout as L, matches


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
