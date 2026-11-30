"""Pure functions over Master League block dumps (world synchronisation core)."""


class SyncError(Exception):
    """An operation that cannot be done safely on the given blocks."""
