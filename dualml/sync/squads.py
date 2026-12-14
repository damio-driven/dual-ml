"""Squad-list and team-sheet edits of the deal recipes (sec 1.3, 1.7, 4.h, 4.i).

Ports of tools/dealwrite.py (club_remove, club_add, formation_remove, formation_add)
and tools/dlwrite.py (remap, sheet_list). Writers mutate `out` and say so.
"""
import struct

from dualml import blockmap
from dualml.sync import SyncError, check_size, clubs, layout as L


def _words(out, club: int) -> list[tuple[int, int]]:
    base = clubs.squad_list_off(club)
    return [struct.unpack_from("<II", out, base + i * L.SQUAD_ENTRY) for i in range(L.SQUAD_MAX)]


def _shirts(out, club: int) -> list[int]:
    return list(struct.unpack_from("<40H", out, L.club_off(club) + L.SHIRTS_REL))


def club_remove(out: bytearray, club: int, player: int) -> int:
    """Drop `player` (by id) from the squad list of `club`; mutates `out`.

    The list closes up on the entries' raw words (high words kept), SQUAD_FREE is
    appended, the shirt goes the same way (0 appended), the count falls by 1.
    Returns the old index; SyncError when the player is not among the counted entries.
    """
    check_size(out)
    count = clubs.squad_count(out, club)
    words = _words(out, club)
    ids = [pid for _, pid in words[:count]]
    if player not in ids:
        raise SyncError("player %d is not in the squad of club 0x%X" % (player, club))
    k = ids.index(player)
    keep = words[:k] + words[k + 1:] + [L.SQUAD_FREE]
    shirts = _shirts(out, club)
    shirts = shirts[:k] + shirts[k + 1:] + [0]
    base = clubs.squad_list_off(club)
    for i, (word, pid) in enumerate(keep):
        struct.pack_into("<II", out, base + i * L.SQUAD_ENTRY, word, pid)
    struct.pack_into("<40H", out, L.club_off(club) + L.SHIRTS_REL, *shirts)
    out[L.club_off(club) + L.SQUAD_COUNT_REL] = count - 1
    return k


def club_add(out: bytearray, club: int, slot: int, player: int, shirt: int | None = None) -> int:
    """Append `(slot, player)` to the squad list of `club`; mutates `out`.

    The entry at index `count` must be SQUAD_FREE, else SyncError; `player` already
    among the counted entries raises SyncError (never a duplicate entry). Its shirt is
    the lowest (when `shirt` is None or 0) of 1..SHIRT_MAX not used by entries
    0..count-1; a `shirt` of 1..SHIRT_MAX is written as given, anything else raises
    SyncError before any write; the count rises by 1. Returns the shirt.
    """
    check_size(out)
    count = clubs.squad_count(out, club)
    if count >= L.SQUAD_MAX:
        raise SyncError("club 0x%X squad is full" % club)
    words = _words(out, club)
    if player in [p for _, p in words[:count]]:
        raise SyncError("player %d is already in the squad of club 0x%X" % (player, club))
    word, pid = words[count]
    if (word & L.SQUAD_SLOT_MASK, pid) != L.SQUAD_FREE:
        raise SyncError("club 0x%X: squad entry %d is not free" % (club, count))
    shirts = _shirts(out, club)
    if shirt is not None and not 0 <= shirt <= L.SHIRT_MAX:
        raise SyncError("shirt number %d is outside 1..%d" % (shirt, L.SHIRT_MAX))
    if not shirt:
        used = set(shirts[:count])
        shirt = next((n for n in range(1, L.SHIRT_MAX + 1) if n not in used), None)
        if shirt is None:
            raise SyncError("club 0x%X has no free shirt number" % club)
    struct.pack_into("<II", out, clubs.squad_list_off(club) + count * L.SQUAD_ENTRY, slot, player)
    struct.pack_into("<H", out, L.club_off(club) + L.SHIRTS_REL + 2 * count, shirt)
    out[L.club_off(club) + L.SQUAD_COUNT_REL] = count + 1
    return shirt


def sheet_list_off(block: bytes, token: int | None) -> int:
    """Offset of the 40-byte squad-index list of the team sheet of `token` (None: the
    user formation, entry 731); SyncError when the entry's index field is not its index."""
    check_size(block)
    index = L.USER_SHEET if token is None else token & L.CLUB_INDEX_MASK
    entry = L.SHEET_OFF + index * L.SHEET_STRIDE
    found = struct.unpack_from("<I", block, entry + L.SHEET_INDEX)[0]
    if found != index:
        raise SyncError("team sheet %d: index field holds %d" % (index, found))
    return entry + L.SHEET_LIST_REL


def copy_user_lineup(out: bytearray, slave: bytes, b: int) -> None:
    """The line-up of club `b` (`L.SHEET_LINEUP_REL`: tactics, squad-index list, role bytes)
    from the slave's user formation (entry 731) into `b`'s own team sheet in `out`; the
    sheet's head (index, manager) stays `out`'s. Mutates `out`.

    The slave's user club is B, so B's line-up there is entry 731: the game leaves the
    user club's own entry as it was (stage 27: the slave's T(B) still held the birth list
    after six arrivals and three departures). Call it once `out` holds B's squad parts from
    the slave, whose order the list indexes. SyncError when the slave's user club is not
    `b` or an entry's index field is not its index."""
    check_size(out)
    check_size(slave, "slave block")
    user = blockmap.user_club_token(slave)
    if user != b:
        raise SyncError("the slave's user club is 0x%X, not club B 0x%X: no line-up of B to copy" % (user, b))
    src = sheet_list_off(slave, None) - L.SHEET_LIST_REL
    dst = sheet_list_off(out, b) - L.SHEET_LIST_REL
    lo, hi = L.SHEET_LINEUP_REL
    out[dst + lo:dst + hi] = slave[src + lo:src + hi]


def _roles(list_off: int) -> list[int]:
    entry = list_off - L.SHEET_LIST_REL
    return [entry + r for lo, hi in L.SHEET_ROLES_REL for r in range(lo, hi)]


def _formation_remove(out: bytearray, list_off: int, k: int) -> None:
    """Squad index k left (formation_remove): k out of the list, higher indices - 1,
    0xFF appended; a leaver of the XI is replaced by entry 11 when that is not 0xFF
    (entry 11 then leaves the bench). Role bytes above k drop by 1, a role held by k
    goes to list[0] (a guess of the recipe, inferred)."""
    lst = list(out[list_off:list_off + L.SQUAD_MAX])
    if k in lst[:L.XI] and lst[L.XI] != L.LIST_EMPTY:
        lst[lst.index(k)] = lst[L.XI]
        del lst[L.XI]
        lst.append(L.LIST_EMPTY)
    else:
        lst = [x for x in lst if x != k] + [L.LIST_EMPTY]
    lst = [x - 1 if x != L.LIST_EMPTY and x > k else x for x in lst]
    out[list_off:list_off + L.SQUAD_MAX] = bytes(lst[:L.SQUAD_MAX])
    for r in _roles(list_off):
        v = out[r]
        if v == k:
            out[r] = lst[0]
        elif v != L.LIST_EMPTY and v > k:
            out[r] = v - 1


def _formation_add(out: bytearray, list_off: int, k: int) -> None:
    """Newcomer at squad index k (formation_add): put in the first 0xFF place unless
    the list holds k already."""
    lst = list(out[list_off:list_off + L.SQUAD_MAX])
    if k not in lst and L.LIST_EMPTY in lst:
        out[list_off + lst.index(L.LIST_EMPTY)] = k


def remap(out: bytearray, list_off: int, old: list[tuple[int, int]],
          new: list[tuple[int, int]]) -> bool:
    """Bring the squad-index list at `list_off` from squad `old` to squad `new`; mutates `out`.

    Leavers (ids of `old` missing from `new`) are removed, highest index first. Then, when
    the kept entries are a prefix of `new`, every newcomer index absent from the list goes
    in the first 0xFF place; otherwise False is returned, newcomers not placed (the
    leavers stay removed). Entries compare by player id.

    False: the list in `out` no longer matches `new` (leavers removed, kept indices in the
    old order, newcomers not placed). A caller must not write that block: it raises
    SyncError (or stops) on False.
    """
    check_size(out)
    if not 0 <= list_off <= len(out) - L.SQUAD_MAX:
        raise SyncError("list offset 0x%X is outside the block" % list_off)
    new_ids = [pid for _, pid in new]
    old_ids = [pid for _, pid in old]
    for k in sorted((k for k, pid in enumerate(old_ids) if pid not in new_ids), reverse=True):
        _formation_remove(out, list_off, k)
    kept = [pid for pid in old_ids if pid in new_ids]
    if new_ids[:len(kept)] != kept:
        return False
    for k in range(len(kept), len(new_ids)):
        _formation_add(out, list_off, k)
    return True
