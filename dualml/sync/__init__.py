"""Pure functions over Master League block dumps (world synchronisation core)."""
from dualml import blockmap


class SyncError(Exception):
    """An operation that cannot be done safely on the given blocks."""


def check_size(block: bytes, what: str = "block") -> None:
    """Raise SyncError unless `block` is exactly one whole block (`blockmap.SIZE` bytes)."""
    if len(block) != blockmap.SIZE:
        raise SyncError("%s has %d bytes, expected %d" % (what, len(block), blockmap.SIZE))
