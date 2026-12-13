"""Club B's market with third clubs (ruling R167, b-market-design.md): the deals the slave's
user made with third clubs, found by the base comparison (`aimoves.differences`) and carried
into the master (`market.carry`), and the steps that run them.

The real-data cases read the owner's own pair (AS Roma / Wrexham): DualML's base and two
snapshots, copied read-only into `tests/golden_data` (git-ignored; case
`market_r167_windass`), skipped where absent."""
import datetime
import unittest

from dualml import blockmap
from dualml.sync import aimoves, gate
from tests import golden

D = datetime.date
CASE = "market_r167_windass"
WINDASS, SOUTHAMPTON = 121432, 0x33C108
FREE_AGENTS = (46637, 59835, 101120, 138014)       # Icardi, Guerreiro, Malcom, Rodri Sanchez


def real():
    """(base, master, slave, a, b) of the real case."""
    c = golden.case(CASE)
    return (*(golden.load(c[k]) for k in ("base", "master", "slave")), c["a"], c["b"])


@golden.needs(CASE)
class RealBeforeTest(unittest.TestCase):
    """M0: the real pair as the code before R167 judged it (the view `aimoves.classify`
    keeps): five stops, one per market player, and no AI move."""

    def test_dates_and_clubs(self):
        base, master, slave, a, b = real()
        self.assertEqual([blockmap.current_date(x) for x in (base, master, slave)],
                         [D(2026, 8, 1), D(2026, 8, 1), D(2026, 8, 20)])
        self.assertEqual([blockmap.user_club_token(x) for x in (base, master, slave)], [b, a, b])

    def test_classify_gives_the_five_stops(self):
        base, master, slave, a, b = real()
        moves, stops = aimoves.classify(master, slave, base, a, b)
        self.assertEqual(moves, ())
        self.assertEqual([(f.code, f.kind, f.data) for f in stops],
                         [("slave_departure", gate.STOP, (WINDASS, SOUTHAMPTON))]
                         + [("slave_arrival", gate.STOP, (pid, 0xFFFFFFFF)) for pid in FREE_AGENTS])


if __name__ == "__main__":
    unittest.main()
