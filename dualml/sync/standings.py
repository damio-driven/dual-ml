"""Table blocks of the outside region (docs/sync-reference.md sec 3).

The region holds the displayed league tables, scorers and assists as fixed-size
blocks after a directory. This module only reads headers and copies whole blocks.

Status: `copy_tables` follows the rule of `tools/pqtab.py predict`, written on the
real game twice (competition and year of the header, the slave's directory). The
earlier ruling that forbade calling it (R30) is lifted by this rule.
"""
import dataclasses
import datetime
import struct

from . import SyncError
from . import layout as L


@dataclasses.dataclass(frozen=True)
class TableBlock:
    index: int
    off: int      # offset of the block in the region
    comp: int     # match competition code
    year: int     # season year


def is_region(region: bytes) -> bool:
    """True when size and magic are those of the outside region."""
    return (len(region) == L.REGION_SIZE
            and struct.unpack_from("<I", region, L.REGION_MAGIC_OFF)[0] == L.REGION_MAGIC)


def _check(region: bytes, name: str) -> None:
    if not is_region(region):
        raise SyncError("%s is not an outside region" % name)


def header(region: bytes, k: int) -> tuple[int, int]:
    """(competition, year) of table block `k`."""
    off = L.table_block_off(k)
    return (struct.unpack_from("<H", region, off + L.TABLE_HEADER_COMP)[0],
            struct.unpack_from("<H", region, off + L.TABLE_HEADER_YEAR)[0])


def in_use(h: tuple[int, int]) -> bool:
    """A header of a block in use: competition not 0 / 0xFFFF, year a plausible season."""
    comp, year = h
    lo, hi = L.TABLE_YEARS
    return comp not in (0, 0xFFFF) and lo <= year < hi


def table_blocks(region: bytes) -> list[TableBlock]:
    """Blocks in use (`in_use`) among k < `TABLE_BLOCKS_WRITABLE`, in index order;
    free positions and positions holding other data are left out."""
    _check(region, "region")
    out = []
    for k in range(L.TABLE_BLOCKS_WRITABLE):
        h = header(region, k)
        if in_use(h):
            out.append(TableBlock(k, L.table_block_off(k), h[0], h[1]))
    return out


def directory_seasons(region: bytes) -> dict[int, frozenset[int]]:
    """Season year -> block indices the directory lists for it (every entry's season
    slots; a free slot or year is left out; a list ends at 0xFFFFFFFF)."""
    _check(region, "region")
    out: dict[int, set[int]] = {}
    for i in range(L.REGION_DIR_COUNT):
        entry = L.REGION_DIR_OFF + i * L.REGION_DIR_ENTRY
        for s in range(L.REGION_DIR_SEASONS):
            o = entry + 4 + s * L.REGION_DIR_SEASON
            sid = struct.unpack_from("<I", region, o)[0]
            year = struct.unpack_from("<I", region, o + L.REGION_DIR_SEASON_YEAR)[0]
            if sid == L.REGION_DIR_FREE_ID or year in (0xFFFF, 0xFFFFFFFF):
                continue
            ks = out.setdefault(year, set())
            for j in range(L.REGION_DIR_SEASON_BLOCK_COUNT):
                v = struct.unpack_from("<I", region, o + L.REGION_DIR_SEASON_BLOCKS + 4 * j)[0]
                if v == 0xFFFFFFFF:
                    break
                ks.add(v)
    return {y: frozenset(ks) for y, ks in out.items()}


def season_year(date: datetime.date) -> int:
    return date.year if date.month >= L.SEASON_FIRST_MONTH else date.year - 1


def block_for(region: bytes, comp: int, date: datetime.date) -> TableBlock | None:
    """Block of `comp` for the season of `date`; the higher index when two match."""
    year = season_year(date)
    found = None
    for b in table_blocks(region):
        if b.comp == comp and b.year == year:
            found = b
    return found


COPY, SAME, COPY_DIR, SKIP = "copy", "same", "copy_dir", "skip"


@dataclasses.dataclass(frozen=True)
class BlockVerdict:
    index: int
    master: tuple[int, int]   # (competition, year) of the master's header
    slave: tuple[int, int]
    verdict: str              # COPY, SAME, COPY_DIR or SKIP


def plan_copy(master_region: bytes, slave_region: bytes) -> list[BlockVerdict]:
    """Verdict for every block k < `TABLE_BLOCKS_WRITABLE` where either header is in use
    (the rule of `tools/pqtab.py predict`, written on the real game twice).

    Master not in use: SKIP. Slave in use with another (competition, year): SKIP. Year
    not a season of the slave's directory: SKIP. Identical block: SAME. `k` not listed
    in the slave's directory slot of that year: COPY_DIR (the directory would need
    writing too; never done). Else COPY. The kind field of the block is never read.
    """
    _check(master_region, "master region")
    _check(slave_region, "slave region")
    seasons = directory_seasons(slave_region)
    out = []
    for k in range(L.TABLE_BLOCKS_WRITABLE):
        hm, hs = header(master_region, k), header(slave_region, k)
        if not in_use(hm) and not in_use(hs):
            continue
        o = L.table_block_off(k)
        n = L.TABLE_BLOCK_STRIDE
        if not in_use(hm):
            v = SKIP
        elif in_use(hs) and hs != hm:
            v = SKIP
        elif hm[1] not in seasons:
            v = SKIP
        elif master_region[o:o + n] == slave_region[o:o + n]:
            v = SAME
        elif k not in seasons[hm[1]]:
            v = COPY_DIR
        else:
            v = COPY
        out.append(BlockVerdict(k, hm, hs, v))
    return out


def copy_tables(master_region: bytes, slave_region: bytes
                ) -> tuple[bytearray, tuple[BlockVerdict, ...]]:
    """Slave's region with every COPY block (`plan_copy`) replaced by the master's
    whole block; returns it with every verdict that is not SAME.

    Nothing else changes: not the header, not the directory, not the other blocks
    (COPY_DIR and SKIP ones included), not k >= `TABLE_BLOCKS_WRITABLE`. Inputs are
    never modified.
    """
    plan = plan_copy(master_region, slave_region)
    out = bytearray(slave_region)
    for v in plan:
        if v.verdict == COPY:
            o = L.table_block_off(v.index)
            out[o:o + L.TABLE_BLOCK_STRIDE] = master_region[o:o + L.TABLE_BLOCK_STRIDE]
    return out, tuple(v for v in plan if v.verdict != SAME)
