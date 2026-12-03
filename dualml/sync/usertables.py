"""The user club tables of a player who moves between the two user clubs.

Task 10 creates the module with `OwnRows` only; the table functions come with
Task 11. `deals` imports this module, never the reverse.
"""
import dataclasses


@dataclasses.dataclass(frozen=True)
class OwnRows:
    """The bodies of a player's own rows in the world he leaves, which travel with him
    (stage 11 sec 10): `dev` = `0x16BF720` row +0x08..+0x16F (development), `hist` =
    `0x16E8E58` row +0x08..+0xBF, `points` = `0x16EE864` row +0x08..+0x33. Their lengths
    are not checked here (Task 11's `layout.OWN_ROWS`)."""
    dev: bytes
    hist: bytes
    points: bytes
