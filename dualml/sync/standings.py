"""Table blocks of the outside region (docs/sync-reference.md sec 3).

The region holds the displayed league tables, scorers and assists as fixed-size
blocks after a directory. This module only reads headers and copies whole blocks.

Status: `copy_tables` is inferred, not run on the real game. Its first real-game
run belongs to the integration plan. Block validity (layout `TABLE_BLOCK_ONE`,
`TABLE_YEARS`) and the free header are read from one snapshot only.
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


def _header(region: bytes, index: int) -> tuple[int, int]:
    off = L.table_block_off(index)
    return (struct.unpack_from("<H", region, off + L.TABLE_HEADER_COMP)[0],
            struct.unpack_from("<H", region, off + L.TABLE_HEADER_YEAR)[0])


def _valid(region: bytes, index: int) -> bool:
    """A table block: plausible season year and the fixed u32 1 at +0x08."""
    lo, hi = L.TABLE_YEARS
    off = L.table_block_off(index)
    return (lo <= _header(region, index)[1] < hi
            and struct.unpack_from("<I", region, off + L.TABLE_BLOCK_ONE)[0] == L.TABLE_BLOCK_ONE_VALUE)


def _free(region: bytes, index: int) -> bool:
    return _header(region, index) == L.TABLE_HEADER_FREE


def table_blocks(region: bytes) -> list[TableBlock]:
    """Valid table blocks (see `_valid`), in index order; free positions and
    positions holding other data are left out."""
    _check(region, "region")
    out = []
    for k in range(L.TABLE_BLOCK_COUNT):
        if _valid(region, k):
            comp, year = _header(region, k)
            out.append(TableBlock(k, L.table_block_off(k), comp, year))
    return out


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


def copy_tables(master_region: bytes, slave_region: bytes
                ) -> tuple[bytearray, list[TableBlock], list[TableBlock]]:
    """Slave's region with the master's table blocks copied in: (region, skipped, filled_free).

    Only the master's valid blocks (`table_blocks`) are copied, whole, and only into
    a slave position that is a valid block with the same header, or a free block
    (header FFFF FFFF; those are also returned in `filled_free`). The directory at
    +0x10 is NOT updated for a filled free position (its format is seen once, sec
    3): the game may not list that block. Any other slave position (another
    header, or data that is no block) is left as it is and the master's block is
    returned in `skipped`. Positions that are no valid block in the master are
    never touched; everything else is the slave's.
    """
    _check(master_region, "master region")
    _check(slave_region, "slave region")
    out = bytearray(slave_region)
    skipped, filled = [], []
    for b in table_blocks(master_region):
        same = _valid(slave_region, b.index) and _header(slave_region, b.index) == (b.comp, b.year)
        free = _free(slave_region, b.index)
        if not (same or free):
            skipped.append(b)
            continue
        end = b.off + L.TABLE_BLOCK_STRIDE
        out[b.off:end] = master_region[b.off:end]
        if free:
            filled.append(b)
    return out, skipped, filled
