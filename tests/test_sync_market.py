"""Club B's market with third clubs (ruling R167, b-market-design.md): the deals the slave's
user made with third clubs, found by the base comparison (`aimoves.differences`) and carried
into the master (`market.carry`), and the steps that run them.

The real-data cases read the owner's own pair (AS Roma / Wrexham): DualML's base and two
snapshots, copied read-only into `tests/golden_data` (git-ignored; case
`market_r167_windass`), skipped where absent."""
import datetime
import struct
import unittest

from dualml import blockmap
from dualml.sync import SyncError, aimoves, gate, layout
from tests import golden, syncfake
from tests import test_sync_aimoves as ai
from tests import test_sync_steps as stp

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


@golden.needs(CASE)
class RealDifferencesTest(unittest.TestCase):
    """M1 on the real pair: exactly Windass sold to Southampton and the four free agents
    signed from none; no AI move, no stop (rows 8 and 9 give nothing)."""

    def test_the_five_market_moves(self):
        base, master, slave, a, b = real()
        got = aimoves.differences(master, slave, base, a, b)
        self.assertEqual((got.ai, got.stops), ((), ()))
        self.assertEqual([(m.player, m.kind, m.club_master, m.club_slave) for m in got.market],
                         [(WINDASS, "departure", b, SOUTHAMPTON)]
                         + [(pid, "arrival", NONE, b) for pid in FREE_AGENTS])
        self.assertEqual([m.slot for m in got.market], [8523, 19494, 19874, 20326, 22487])


# -- synthetic worlds -------------------------------------------------------------------------
A, B, C, E = stp.A, stp.B, stp.C, stp.E
NONE = layout.NO_TOKEN
SAME = ai.SAME
BASE_DAY = D(2026, 8, 10)                 # the base: the world the slave last received


def codes(found):
    return [(f.code, f.kind, f.data) for f in found]


def put_joined(block, slot, day):
    struct.pack_into("<HBB", block, layout.player_off(slot) + layout.PLAYER_JOINED,
                     day.year, day.month, day.day)


def put_prev(block, slot, club):
    struct.pack_into("<I", block, layout.player_off(slot) + layout.PLAYER_PREV_CLUB, club)


def market_world(master_date=SAME, slave_date=SAME):
    """(master, slave, base) with no move at all: B holds 77 (slot 5) and 78 (slot 6), C
    holds 88 (slot 8), E holds nobody, 90 (slot 9) is a free agent, in all three worlds;
    the base is dated `BASE_DAY`."""
    master, slave = stp.dated(master_date, slave_date)
    for block in (master, slave):
        syncfake.put_player(block, 5, 77, B)
        syncfake.put_player(block, 6, 78, B)
        syncfake.put_player(block, 8, 88, C)
        syncfake.put_player(block, 9, 90, NONE)
        syncfake.put_squad(block, B, [(5, 77), (6, 78)])
        syncfake.put_squad(block, C, [(8, 88)])
        syncfake.put_squad(block, E, [])
        ai.sheet(block, B, [0, 1])
        ai.sheet(block, C, [0])
        ai.sheet(block, E, [])
        for slot in (5, 6, 8, 9):
            put_joined(block, slot, D(2025, 7, 1))
    base = bytearray(slave)
    syncfake.set_date(base, BASE_DAY)
    return master, slave, base


def sold(block, slot, pid, club, b_list, club_list, day=D(2026, 8, 12)):
    """`block` with player `pid` (slot) moved to `club` on `day` (previous club B): B's list
    and `club`'s list as given."""
    syncfake.put_player(block, slot, pid, club)
    put_prev(block, slot, B)
    put_joined(block, slot, day)
    syncfake.put_squad(block, B, b_list)
    if club != NONE:
        syncfake.put_squad(block, club, club_list)


def diff(master, slave, base, **kw):
    return aimoves.differences(bytes(master), bytes(slave), None if base is None else bytes(base),
                               A, B, **kw)


class DifferencesTest(unittest.TestCase):
    """M1: rows 6-9 of the design's table (sec 3) and the refusals."""

    def test_no_difference_gives_nothing(self):
        master, slave, base = market_world()
        self.assertEqual(diff(master, slave, base), aimoves.Differences((), (), ()))

    def test_row6_sale_to_a_third_club(self):
        master, slave, base = market_world()
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)])
        m0, s0 = bytes(master), bytes(slave)
        self.assertEqual(diff(master, slave, base),
                         aimoves.Differences((), (aimoves.MarketMove(6, 78, "departure", B, C),), ()))
        self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def test_row6_release(self):
        master, slave, base = market_world()
        sold(slave, 6, 78, NONE, [(5, 77)], None)
        self.assertEqual(diff(master, slave, base).market,
                         (aimoves.MarketMove(6, 78, "departure", B, NONE),))

    def test_row7_purchase_and_free_agent(self):
        master, slave, base = market_world()
        syncfake.put_player(slave, 8, 88, B)
        syncfake.put_player(slave, 9, 90, B)
        syncfake.put_squad(slave, B, [(5, 77), (6, 78), (8, 88), (9, 90)])
        syncfake.put_squad(slave, C, [])
        self.assertEqual(diff(master, slave, base),
                         aimoves.Differences((), (aimoves.MarketMove(8, 88, "arrival", C, B),
                                                  aimoves.MarketMove(9, 90, "arrival", NONE, B)), ()))

    def test_row8_the_slaves_deal_wins_over_the_masters_ai(self):
        master, slave, base = market_world()
        sold(master, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)], D(2026, 8, 11))   # the master's AI
        sold(slave, 6, 78, E, [(5, 77)], [(6, 78)])                             # the slave's user
        self.assertEqual(diff(master, slave, base).market,
                         (aimoves.MarketMove(6, 78, "departure", C, E),))
        # the same club, the slave's deal later: still the slave's record
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)], D(2026, 8, 12))
        syncfake.put_squad(slave, E, [])
        self.assertEqual(diff(master, slave, base).market,
                         (aimoves.MarketMove(6, 78, "departure", C, C),))
        # the same club on the same day: nothing to carry
        put_joined(slave, 6, D(2026, 8, 11))
        self.assertEqual(diff(master, slave, base), aimoves.Differences((), (), ()))

    def test_row9_transit_bought_and_sold_again(self):
        master, slave, base = market_world()
        syncfake.put_squad(master, C, [(8, 88)])
        sold(slave, 8, 88, E, [(5, 77), (6, 78)], [(8, 88)])      # from C to B, then to E
        syncfake.put_squad(slave, C, [])
        self.assertEqual(diff(master, slave, base),
                         aimoves.Differences((), (aimoves.MarketMove(8, 88, "transit", C, E),), ()))
        # joined on or before the base's date: a move the base already holds, no transit
        put_joined(slave, 8, BASE_DAY)
        self.assertEqual(diff(master, slave, base).market, ())

    def test_explained_player_is_no_market_move(self):
        master, slave, base = market_world()
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)])
        self.assertEqual(diff(master, slave, base, explained=frozenset({78})),
                         aimoves.Differences((), (), ()))
        sold(slave, 8, 88, E, [(5, 77)], [(8, 88)])               # and a transit, explained
        syncfake.put_squad(slave, C, [(6, 78)])
        self.assertEqual(diff(master, slave, base, explained=frozenset({88})).market,
                         (aimoves.MarketMove(6, 78, "departure", B, C),))
        self.assertEqual(diff(master, slave, base).market,
                         (aimoves.MarketMove(6, 78, "departure", B, C),
                          aimoves.MarketMove(8, 88, "transit", C, E)))

    def test_without_a_base_the_stop_as_before(self):
        master, slave, base = market_world()
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)])
        self.assertEqual(codes(diff(master, slave, None).stops), [("ai_move_no_base", gate.STOP, (1,))])
        self.assertEqual(diff(master, slave, None).market, ())

    def test_ai_moves_and_market_moves_together(self):
        master, slave, base = ai.ai_world()
        base = bytearray(base)
        syncfake.set_date(base, BASE_DAY)
        # the slave also signed the free agent 90 (slot 9)
        for block in (master, slave, base):
            syncfake.put_player(block, 9, 90, NONE)
        syncfake.put_player(slave, 9, 90, B)
        syncfake.put_squad(slave, B, [(5, 77), (6, 78), (9, 90)])
        got = diff(master, slave, base)
        self.assertEqual(got, aimoves.Differences((ai.ARRIVAL_88, ai.DEPARTURE_78),
                                                  (aimoves.MarketMove(9, 90, "arrival", NONE, B),), ()))
        # the view before R167 still gives the stop
        self.assertEqual(aimoves.classify(bytes(master), bytes(slave), bytes(base), A, B),
                         ((ai.ARRIVAL_88, ai.DEPARTURE_78), (gate.Finding("slave_arrival", gate.STOP, (90, NONE)),)))

    # -- refusals ---------------------------------------------------------------------------
    def test_the_owner_as_a_took_the_same_player(self):
        master, slave, base = market_world()
        syncfake.put_player(master, 9, 90, A)                     # Roma signed the free agent
        syncfake.put_player(slave, 9, 90, B)                      # and so did Wrexham
        syncfake.put_squad(slave, B, [(5, 77), (6, 78), (9, 90)])
        self.assertEqual(codes(diff(master, slave, base).stops), [("market_clash_a", gate.STOP, (90,))])
        # a base slot holding another id: no third club known, the stop as before
        syncfake.put_player(base, 9, 99, NONE)
        self.assertEqual(codes(diff(master, slave, base).stops),
                         [("user_clubs_deal", gate.STOP, (90, A, B))])

    def test_a_clash_with_a_on_rows_8_and_9(self):
        master, slave, base = market_world()
        sold(master, 6, 78, A, [(5, 77)], [])                     # row 8: Roma bought him
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)])
        self.assertEqual(codes(diff(master, slave, base).stops), [("market_clash_a", gate.STOP, (78,))])
        master, slave, base = market_world()
        syncfake.put_player(master, 8, 88, A)                     # row 9: Roma bought him from C
        syncfake.put_squad(master, C, [])
        sold(slave, 8, 88, E, [(5, 77), (6, 78)], [(8, 88)])
        syncfake.put_squad(slave, C, [])
        self.assertEqual(codes(diff(master, slave, base).stops), [("market_clash_a", gate.STOP, (88,))])
        # row 8 sold to A in the slave: a deal between the two clubs, as before
        master, slave, base = market_world()
        sold(master, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)])
        sold(slave, 6, 78, A, [(5, 77)], [])
        self.assertEqual(codes(diff(master, slave, base).stops),
                         [("user_clubs_deal", gate.STOP, (78, C, A))])

    def test_half_written_moves_wait(self):
        master, slave, base = market_world()
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88)])               # C's list not yet written
        self.assertEqual(codes(diff(master, slave, base).stops),
                         [("market_half_written", gate.STOP, (78, "slave"))])
        master, slave, base = market_world()
        syncfake.put_player(slave, 8, 88, B)                      # bought from C in the slave
        syncfake.put_squad(slave, B, [(5, 77), (6, 78), (8, 88)])
        syncfake.put_squad(slave, C, [])
        syncfake.put_squad(master, C, [])                         # the master's C dropped him
        self.assertEqual(codes(diff(master, slave, base).stops),
                         [("market_half_written", gate.STOP, (88, "master"))])

    def test_a_slot_holding_another_player_raises(self):
        master, slave, base = market_world()
        sold(master, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)])
        sold(slave, 6, 78, E, [(5, 77)], [(6, 78)])
        syncfake.put_player(master, 6, 99, C)
        with self.assertRaisesRegex(SyncError, "slot 6 holds player 99 in the master"):
            diff(master, slave, base)


if __name__ == "__main__":
    unittest.main()
