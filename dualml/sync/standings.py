"""Table blocks of the outside region (docs/sync-reference.md sec 3).

The region holds the displayed league tables, scorers and assists as fixed-size
blocks after a directory. This module only reads headers and copies whole blocks.

Status: `copy_tables` is inferred, not run on the real game. Its first real-game
run belongs to the integration plan.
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


def table_blocks(region: bytes) -> list[TableBlock]:
    """Blocks with a non-empty header, in index order."""
    _check(region, "region")
    out = []
    for k in range(L.TABLE_BLOCK_COUNT):
        comp, year = _header(region, k)
        if comp or year:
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


def copy_tables(master_region: bytes, slave_region: bytes) -> tuple[bytearray, list[TableBlock]]:
    """Slave's region with the master's table blocks copied in.

    A master block is copied when the slave's block at the same index has the same
    header or is empty. Blocks whose headers differ are left as in the slave and
    returned (master side) as skipped. Everything else is the slave's.
    """
    _check(master_region, "master region")
    _check(slave_region, "slave region")
    out = bytearray(slave_region)
    skipped = []
    for b in table_blocks(master_region):
        s_comp, s_year = _header(slave_region, b.index)
        if (s_comp, s_year) == (b.comp, b.year) or not (s_comp or s_year):
            end = b.off + L.TABLE_BLOCK_STRIDE
            out[b.off:end] = master_region[b.off:end]
        else:
            skipped.append(b)
    return out, skipped
