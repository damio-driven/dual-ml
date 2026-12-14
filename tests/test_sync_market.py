"""Club B's market with third clubs (ruling R167, b-market-design.md): the deals the slave's
user made with third clubs, found by the base comparison (`aimoves.differences`) and carried
into the master (`market.carry`), and the steps that run them.

The real-data cases read the owner's own pair (AS Roma / Wrexham): DualML's base and two
snapshots, copied read-only into `tests/golden_data` (git-ignored; case
`market_r167_windass`), skipped where absent."""
import datetime
import struct
import unittest
import unittest.mock

from dualml import blockmap
from dualml.sync import (SyncError, aimoves, clubs, deals, gate, giro, layout, market, overlay, returnb,
                         squads, steps, transplant)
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


def master_at_slaves_date(master, slave):
    """The real master with the slave's date unit (20/08/2026): the carry runs only at one
    date, and Roma has not reached Wrexham's date yet."""
    out = bytearray(master)
    overlay.copy_date(out, slave)
    return bytes(out)


def clubs_listing(block, player):
    """The club records (national teams included) whose counted list holds `player`."""
    return {club for club in blockmap.clubs(block) if player in [p for _, p in clubs.squad(block, club)]}


@golden.needs(CASE)
class RealCarryTest(unittest.TestCase):
    """M2 on the real pair, the master's date unit faked to the slave's 20/08."""

    @classmethod
    def setUpClass(cls):
        base, master, slave, cls.a, cls.b = real()
        cls.base, cls.slave = base, slave
        cls.master = master_at_slaves_date(master, slave)
        cls.moves = aimoves.differences(cls.master, slave, base, cls.a, cls.b).market
        cls.out, cls.partial = market.carry(cls.master, slave, base, cls.a, cls.b, (), cls.moves)

    @classmethod
    def tearDownClass(cls):
        cls.base = cls.master = cls.slave = cls.out = None

    def test_windass_is_southamptons_in_the_master(self):
        out, slave = self.out, self.slave
        words = dict((pid, w) for w, pid in clubs.squad_words(out, SOUTHAMPTON))
        self.assertEqual(words[WINDASS], clubs.record_word(slave, 8523))
        self.assertEqual(words[WINDASS] & 0xFFFF, 0x214B)
        self.assertEqual(clubs.squad_count(out, SOUTHAMPTON), clubs.squad_count(self.master, SOUTHAMPTON) + 1)
        self.assertEqual(clubs.squad(out, SOUTHAMPTON)[:-1], clubs.squad(self.master, SOUTHAMPTON))
        i = [pid for _, pid in clubs.squad(out, SOUTHAMPTON)].index(WINDASS)
        self.assertEqual(shirts(out, SOUTHAMPTON)[i], 20)              # the game's shirt, free
        self.assertEqual(clubs.player_club(out, 8523), SOUTHAMPTON)

    def test_records_and_bs_parts_are_the_slaves(self):
        for mv in self.moves:
            self.assertEqual(own(self.out, mv.slot), own(self.slave, mv.slot), mv.player)
        self.assertFalse(overlay.squad_parts_differ(self.out, self.slave, self.b))
        self.assertFalse(self.partial)                                 # T(B) remapped in full

    def test_every_list_holds_each_player_once(self):
        for mv in self.moves:
            with self.subTest(player=mv.player):
                before = clubs_listing(self.master, mv.player)
                want = (before - {mv.club_master}) | ({mv.club_slave} - {NONE})
                self.assertEqual(clubs_listing(self.out, mv.player), want)
        for club in (self.b, SOUTHAMPTON):
            clubs.check_squad(self.out, club)
        self.assertEqual(market.check_carried(self.out, self.slave, self.a, self.b, self.moves), [])

    def test_only_the_carry_changed(self):
        # outside the five records, B's squad parts, Southampton's list and the two team
        # sheets (their index lists and role bytes: Windass's index leaves B's), the block is
        # the master's
        allowed = [layout.player_own_range(mv.slot) for mv in self.moves]
        for club in (self.b, SOUTHAMPTON):
            base = layout.club_off(club)
            allowed += [(base + lo, base + hi) for lo, hi in layout.SQUAD_PARTS_REL]
            allowed.append((layout.sheet_off(club), layout.sheet_off(club) + layout.SHEET_STRIDE))
        for lo, hi in syncfake.diff_ranges(self.master, bytes(self.out)):
            self.assertTrue(any(a <= lo and hi <= b for a, b in allowed), hex(lo))


@golden.needs(CASE)
class RealStepsTest(unittest.TestCase):
    """M3 on the real pair: Roma behind waits with a note; at Wrexham's date (faked) the
    master's step carries the five moves before the return of B, the master's step after
    that write has nothing left to write, and the slave's loop checks clean."""

    @classmethod
    def setUpClass(cls):
        cls.base, cls.real_master, cls.slave, cls.a, cls.b = real()
        cls.master = master_at_slaves_date(cls.real_master, cls.slave)
        cls.step = steps.master_step(cls.master, cls.slave, cls.a, cls.b, cls.base, accept_b_market=True)

    @classmethod
    def tearDownClass(cls):
        cls.base = cls.real_master = cls.slave = cls.master = cls.step = None

    def test_roma_behind_gets_the_note_and_the_return_as_before(self):
        step = steps.master_step(self.real_master, self.slave, self.a, self.b, self.base, accept_b_market=True)
        self.assertEqual(step.verdict.kind, gate.GO)
        self.assertEqual(codes(step.verdict.findings)[0], ("b_market_waiting", gate.NOTE, (5, D(2026, 8, 20))))
        r = bytes(returnb.return_b(self.real_master, self.slave, self.a, self.b).block)
        self.assertEqual(step.block, None if r == self.real_master else r)
        self.assertEqual(steps.slave_step(self.real_master, self.slave, self.a, self.b, None, self.base),
                         steps.Step("none", None, gate.verdict([])))

    def test_same_date_carries_the_five_then_returns_b(self):
        step = self.step
        self.assertEqual((step.recipe, step.verdict.kind), ("return_b", gate.GO))
        found = codes(step.verdict.findings)
        self.assertEqual([f for f in found if f[0] == "market_carried"],
                         [("market_carried", gate.NOTE, (WINDASS, "departure", self.b, SOUTHAMPTON))]
                         + [("market_carried", gate.NOTE, (pid, "arrival", NONE, self.b)) for pid in FREE_AGENTS])
        self.assertNotIn(gate.STOP, [f[1] for f in found])
        self.assertEqual(step.b_digest, overlay.club_digest(self.slave, self.b))
        self.assertEqual(overlay.club_digest(step.block, self.b), step.b_digest)
        carried, _ = market.carry(self.master, self.slave, self.base, self.a, self.b, (),
                                  aimoves.differences(self.master, self.slave, self.base, self.a, self.b).market)
        self.assertEqual(step.block, bytes(returnb.return_b(bytes(carried), self.slave, self.a, self.b).block))

    def test_the_masters_next_step_is_clean(self):
        written = self.step.block
        self.assertEqual(aimoves.differences(written, self.slave, self.base, self.a, self.b),
                         aimoves.Differences((), (), ()))
        again = steps.master_step(written, self.slave, self.a, self.b, self.base, accept_b_market=True)
        self.assertEqual((again.recipe, again.block, again.verdict.kind), ("return_b", None, gate.GO))
        self.assertEqual(again.b_digest, self.step.b_digest)

    def test_the_slaves_loop_checks_clean(self):
        written = self.step.block
        step = steps.slave_step(written, self.slave, self.a, self.b, self.step.b_digest, self.base)
        self.assertEqual((step.recipe, step.verdict), ("loop_slave", gate.verdict([])))
        self.assertIsNotNone(step.block)
        # in the slave's new world Southampton's list is the master's (Windass appended)
        self.assertEqual(clubs.squad(step.block, SOUTHAMPTON), clubs.squad(written, SOUTHAMPTON))
        # and the pair's next cycle finds nothing: the slave's world after the loop, the
        # master's written block, the loop's block as the new base
        later = aimoves.differences(written, step.block, step.block, self.a, self.b)
        self.assertEqual(later, aimoves.Differences((), (), ()))


CASE_Q7R2 = "market_q7r2_carry"
WARD, VYNER = 45458, 111079                       # Danny Ward (a goalkeeper), Zak Vyner (a DC)
NEWCOMERS = (46637, 59835, 101120, 138014, 114937, 160569)   # + Lloyd Kelly, Lucas Hogsberg


def sheet_entry(block, index):
    off = layout.SHEET_OFF + index * layout.SHEET_STRIDE
    return bytes(block[off:off + layout.SHEET_STRIDE])


def xi_ids(block, club, index):
    """The player ids of the first eleven of team sheet `index`, read against `club`'s squad."""
    ids = [pid for _, pid in clubs.squad(block, club)]
    lst = sheet_entry(block, index)[layout.SHEET_LIST_REL:layout.SHEET_LIST_REL + layout.XI]
    return [ids[k] for k in lst]


@golden.needs(CASE_Q7R2)
class RealSessionCarryTest(unittest.TestCase):
    """Session M7 run 2 (stage 27): the carry of Wrexham's nine deals at 22/09/2026. On the
    game the master's Wrexham line-up after it held no newcomer and Danny Ward (a goalkeeper)
    at DC: `carry` had remapped the master's own stale T(B) as an AI club's. The slave's
    line-up of B is its user formation (entry 731; the slave's own T(B) is still the birth
    list), so the master's T(B) takes that line-up whole."""

    @classmethod
    def setUpClass(cls):
        c = golden.case(CASE_Q7R2)
        cls.base, cls.master, cls.slave, cls.written = (golden.load(c[k]) for k in
                                                        ("base", "master", "slave", "written"))
        cls.a, cls.b = c["a"], c["b"]
        cls.step = steps.master_step(cls.master, cls.slave, cls.a, cls.b, cls.base, accept_b_market=True)
        cls.moves = aimoves.differences(cls.master, cls.slave, cls.base, cls.a, cls.b).market

    @classmethod
    def tearDownClass(cls):
        cls.base = cls.master = cls.slave = cls.written = cls.step = None

    def test_the_slaves_line_up_is_its_user_formation(self):
        # the data behind the defect: the slave's T(B) is the base's list, its 731 is not
        bi = self.b & layout.CLUB_INDEX_MASK
        self.assertEqual(sheet_entry(self.slave, bi), sheet_entry(self.base, bi))
        self.assertEqual(sheet_entry(self.master, bi), sheet_entry(self.base, bi))
        xi = xi_ids(self.slave, self.b, layout.USER_SHEET)
        self.assertLessEqual({160569, 114937, 59835, 138014, 101120, 46637}, set(xi))
        self.assertNotIn(WARD, xi)

    def test_the_masters_wrexham_line_up_is_the_slaves(self):
        step = self.step
        self.assertEqual((step.recipe, step.verdict.kind), ("return_b", gate.GO))
        self.assertEqual(len([f for f in step.verdict.findings if f.code == "market_carried"]), 9)
        bi = self.b & layout.CLUB_INDEX_MASK
        lo, hi = layout.SHEET_LINEUP_REL
        got = sheet_entry(step.block, bi)
        self.assertEqual(got[lo:hi], sheet_entry(self.slave, layout.USER_SHEET)[lo:hi])
        self.assertEqual(got[:lo], sheet_entry(self.master, bi)[:lo])      # index, manager kept
        self.assertEqual(clubs.squad(step.block, self.b), clubs.squad(self.slave, self.b))
        xi = xi_ids(step.block, self.b, bi)
        self.assertEqual(xi, xi_ids(self.slave, self.b, layout.USER_SHEET))
        self.assertNotIn(WARD, xi)
        self.assertNotIn(VYNER, [pid for _, pid in clubs.squad(step.block, self.b)])

    def test_only_wrexhams_line_up_differs_from_the_sessions_write(self):
        start = layout.sheet_off(self.b) + layout.SHEET_LINEUP_REL[0]
        end = layout.sheet_off(self.b) + layout.SHEET_LINEUP_REL[1]
        found = syncfake.diff_ranges(self.written, bytes(self.step.block))
        self.assertTrue(found)
        for lo, hi in found:
            self.assertTrue(start <= lo and hi <= end, hex(lo))

    def test_the_other_clubs_sheets_stay_whole(self):
        # a removed player is out of the list, every counted index is listed once, the
        # eleven are counted players, and the session's write had them so already
        others = {c for mv in self.moves for c in (mv.club_master, mv.club_slave)} - {self.b, NONE}
        self.assertEqual(len(others), 5)
        for club in others:
            with self.subTest(club=hex(club)):
                count = clubs.squad_count(self.step.block, club)
                lst = ai.sheet_list(self.step.block, club)
                self.assertEqual(sorted(k for k in lst if k < count), list(range(count)))
                self.assertTrue(all(k < count for k in lst[:layout.XI]))
                self.assertEqual(lst, ai.sheet_list(self.written, club))
        self.assertEqual(market.check_carried(self.step.block, self.slave, self.a, self.b, self.moves), [])

    def test_the_slaves_loop_after_it_checks_clean(self):
        step = steps.slave_step(self.step.block, self.slave, self.a, self.b, self.step.b_digest, self.base)
        self.assertEqual((step.recipe, step.verdict), ("loop_slave", gate.verdict([])))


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
    the base is dated `BASE_DAY`. The slave's user formation (entry 731, B's line-up
    there) lists B's two."""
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
        ai.sheet(block, layout.USER_SHEET, [0, 1])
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

    def test_explained_player_is_no_row8_move(self):
        master, slave, base = market_world()
        sold(master, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)], D(2026, 8, 11))
        sold(slave, 6, 78, E, [(5, 77)], [(6, 78)])
        self.assertEqual(diff(master, slave, base, explained=frozenset({78})), aimoves.Differences((), (), ()))

    def test_row9_back_to_the_same_club_with_a_new_contract(self):
        # bought from C and sold back to C: the club is the same, the slave's joined date not
        master, slave, base = market_world()
        sold(slave, 8, 88, C, [(5, 77), (6, 78)], [(8, 88)])
        self.assertEqual(diff(master, slave, base).market, (aimoves.MarketMove(8, 88, "transit", C, C),))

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

    def test_r1_the_masters_ai_selling_bs_player_later_is_undone_by_the_carry(self):
        # M6 re-check R1: the master's AI (which runs B there) sold 78 out of B on 13/08, the
        # owner sold him in the slave on 12/08: the slave's world owns B, so the carry,
        # whatever the dates (before: the stop `market_master_moved`, never clearing)
        master, slave, base = market_world()
        sold(master, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)], D(2026, 8, 13))   # +0x130 B
        sold(slave, 6, 78, E, [(5, 77)], [(6, 78)], D(2026, 8, 12))
        self.assertEqual(diff(master, slave, base),
                         aimoves.Differences((), (aimoves.MarketMove(6, 78, "departure", C, E),), ()))
        put_joined(master, 6, D(2026, 8, 12))                                   # the same day too
        self.assertEqual(diff(master, slave, base).market, (aimoves.MarketMove(6, 78, "departure", C, E),))

    def test_d2_a_move_after_he_left_b_is_told_not_carried(self):
        # M6 D2 as corrected by R1: the master's record no longer names B as his previous club
        # (the master's world moved him on after he left B) and is not older: no carry, a
        # told note, no stop
        master, slave, base = market_world()
        sold(master, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)], D(2026, 8, 13))
        put_prev(master, 6, E)
        sold(slave, 6, 78, E, [(5, 77)], [(6, 78)], D(2026, 8, 12))
        note = gate.Finding("market_master_moved", gate.NOTE, (78,))
        self.assertEqual(diff(master, slave, base), aimoves.Differences((), (), (), (note,)))
        # row 9: the master's AI moved him to E after the slave's resale to C
        master, slave, base = market_world()
        syncfake.put_player(master, 8, 88, E)
        put_joined(master, 8, D(2026, 8, 14))
        syncfake.put_squad(master, C, [])
        syncfake.put_squad(master, E, [(8, 88)])
        sold(slave, 8, 88, C, [(5, 77), (6, 78)], [(8, 88)], D(2026, 8, 12))    # bought, sold back to C
        self.assertEqual(diff(master, slave, base),
                         aimoves.Differences((), (), (), (gate.Finding("market_master_moved", gate.NOTE, (88,)),)))
        # the same club, the master's contract later: nothing to carry, nothing told
        syncfake.put_player(master, 8, 88, C)
        syncfake.put_squad(master, C, [(8, 88)])
        syncfake.put_squad(master, E, [])
        self.assertEqual(diff(master, slave, base), aimoves.Differences((), (), ()))

    def test_d4_an_ex_b_free_agent_signed_by_the_slaves_ai_is_no_transit(self):
        # M6 review D4: 90 left B in an earlier cycle (+0x130 B in every world); the slave's AI
        # E signs him after the base, keeping +0x130: not told from B's deal: no carry, a told
        # note (M6 re-check R2; before: a stop that only a restore cleared)
        master, slave, base = market_world()
        for block in (master, slave, base):
            put_prev(block, 9, B)
        syncfake.put_player(slave, 9, 90, E)
        put_prev(slave, 9, B)
        put_joined(slave, 9, D(2026, 8, 15))
        syncfake.put_squad(slave, E, [(9, 90)])
        self.assertEqual(diff(master, slave, base),
                         aimoves.Differences((), (), (), (gate.Finding("market_not_b_deal", gate.NOTE, (90, E)),)))

    def test_r3_a_transit_whose_master_slot_holds_another_player_is_told(self):
        # M6 re-check R3: row 9 reads the master's slot; another id there (a youth player or a
        # regen made in one world) is a told note, not a raise (the turn rule counts too)
        master, slave, base = market_world()
        syncfake.put_player(master, 9, 99, NONE)
        syncfake.put_player(slave, 9, 90, E)
        put_prev(slave, 9, B)
        put_joined(slave, 9, D(2026, 8, 15))
        syncfake.put_squad(slave, E, [(9, 90)])
        note = gate.Finding("market_slot_differs", gate.NOTE, (90,))
        self.assertEqual(diff(master, slave, base), aimoves.Differences((), (), (), (note,)))
        self.assertEqual(giro.move_counts(bytes(master), bytes(slave), A, B, bytes(base)), (0, 0))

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
        # the master's AI bought him too: his record moved to B, B's list not yet written
        syncfake.put_player(master, 8, 88, B)
        self.assertEqual(codes(diff(master, slave, base).stops),
                         [("market_half_written", gate.STOP, (88, "master"))])

    def test_a_slot_holding_another_player_raises(self):
        master, slave, base = market_world()
        sold(master, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)])
        sold(slave, 6, 78, E, [(5, 77)], [(6, 78)])
        syncfake.put_player(master, 6, 99, C)
        with self.assertRaisesRegex(SyncError, "slot 6 holds player 99 in the master"):
            diff(master, slave, base)


def shirts(block, club):
    return list(struct.unpack_from("<40H", block, layout.club_off(club) + layout.SHIRTS_REL))


def own(block, slot):
    lo, hi = layout.player_own_range(slot)
    return bytes(block[lo:hi])


def mark(block, slot, value):
    """A byte of the player's own record (his wage, a move field) set to `value`."""
    block[layout.player_off(slot) + layout.PLAYER_WAGE] = value


class CarryTest(unittest.TestCase):
    """M2: `market.carry` and `market.check_carried` on synthetic worlds."""

    def carry(self, master, slave, base, ai_moves=(), moves=None):
        if moves is None:
            moves = diff(master, slave, base).market
        out, partial = market.carry(bytes(master), bytes(slave), bytes(base), A, B, ai_moves, moves)
        return out, partial, moves

    def test_sale_appends_to_the_buyer_with_his_record_word_and_shirt(self):
        master, slave, base = market_world()
        word = 0xE5DC0006                                         # his record word, high word kept
        for block in (master, slave, base):
            struct.pack_into("<I", block, layout.player_off(6) + layout.PLAYER_SQUAD_WORD_REL, word)
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88), (word, 78)])
        ai.sheet(slave, layout.USER_SHEET, [0])                   # the slave's line-up of B
        struct.pack_into("<2H", slave, layout.club_off(C) + layout.SHIRTS_REL, 9, 20)
        struct.pack_into("<H", master, layout.club_off(C) + layout.SHIRTS_REL, 9)
        mark(slave, 6, 0x55)
        m0, s0 = bytes(master), bytes(slave)
        out, partial, moves = self.carry(master, slave, base)
        self.assertFalse(partial)
        self.assertEqual(clubs.squad_words(out, C), [(8, 88), (word, 78)])
        self.assertEqual(shirts(out, C)[:2], [9, 20])            # the slave's shirt, free in the master
        self.assertEqual(clubs.squad(out, B), [(5, 77)])          # B's parts from the slave
        self.assertEqual(own(out, 6), own(s0, 6))                 # his whole own record from the slave
        self.assertEqual(clubs.player_club(out, 6), C)
        self.assertEqual((ai.sheet_list(out, B)[:2], ai.sheet_list(out, C)[:3]), ([0, 0xFF], [0, 1, 0xFF]))
        self.assertEqual(market.check_carried(out, s0, A, B, moves), [])
        self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def test_bs_line_up_comes_whole_from_the_slaves_user_formation(self):
        # stage 27: T(B) is not remapped as an AI club's; from +0x40 to its end (tactics,
        # list, role bytes) it is the slave's entry 731, its head (index, manager) the master's
        master, slave, base = market_world()
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)])
        tb, user = layout.sheet_off(B), layout.sheet_off(layout.USER_SHEET)
        lo, hi = layout.SHEET_LINEUP_REL
        self.assertEqual((lo, hi), (0x40, layout.SHEET_STRIDE))
        master[tb + 0x10], master[tb + 0x50], master[tb + 0x248] = 0xAA, 0x11, 1
        slave[user + 0x10], slave[user + 0x50], slave[user + 0x248] = 0xBB, 0x22, 0
        ai.sheet(slave, layout.USER_SHEET, [0])
        out, partial, _ = self.carry(master, slave, base)
        self.assertFalse(partial)
        self.assertEqual(out[tb + lo:tb + hi], slave[user + lo:user + hi])
        self.assertEqual(out[tb:tb + lo], master[tb:tb + lo])
        self.assertEqual((out[tb + 0x10], out[tb + 0x50], out[tb + 0x248]), (0xAA, 0x22, 0))
        self.assertEqual(ai.sheet_list(out, B)[:2], [0, 0xFF])

    def test_the_ais_moves_alone_are_the_undo(self):
        # no market move: B's sheet is remapped as `aimoves.undo` does (R8), no line-up copy
        master, slave, base = ai.ai_world()
        moves, stops = aimoves.classify(master, slave, base, A, B)
        self.assertEqual((len(moves), stops), (2, ()))
        self.assertEqual(market.carry(bytes(master), bytes(slave), bytes(base), A, B, moves, ()),
                         aimoves.undo(bytes(master), bytes(slave), bytes(base), A, B, moves))

    def test_a_slave_whose_user_is_not_b_raises(self):
        master, slave, base = market_world()
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)])
        moves = diff(master, slave, base).market
        syncfake.set_user(slave, C)
        with self.assertRaisesRegex(SyncError, "user club"):
            market.carry(bytes(master), bytes(slave), bytes(base), A, B, (), moves)

    def test_a_taken_shirt_gives_the_lowest_free(self):
        master, slave, base = market_world()
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)])
        struct.pack_into("<2H", slave, layout.club_off(C) + layout.SHIRTS_REL, 9, 1)
        struct.pack_into("<H", master, layout.club_off(C) + layout.SHIRTS_REL, 1)
        out, _, _ = self.carry(master, slave, base)
        self.assertEqual(shirts(out, C)[:2], [1, 2])

    def test_purchase_removes_him_from_the_seller(self):
        master, slave, base = market_world()
        syncfake.put_player(master, 7, 87, C)
        syncfake.put_squad(master, C, [(8, 88), (7, 87)])
        ai.sheet(master, C, [1, 0])
        syncfake.put_player(slave, 8, 88, B)
        syncfake.put_squad(slave, B, [(5, 77), (6, 78), (8, 88)])
        syncfake.put_squad(slave, C, [])
        ai.sheet(slave, layout.USER_SHEET, [2, 0, 1])             # the slave's user put 88 first
        out, partial, moves = self.carry(master, slave, base)
        self.assertEqual(moves, (aimoves.MarketMove(8, 88, "arrival", C, B),))
        self.assertEqual(clubs.squad(out, C), [(7, 87)])           # the master's own C kept
        self.assertEqual(ai.sheet_list(out, C)[:2], [0, 0xFF])     # 87 now index 0
        self.assertEqual(clubs.squad(out, B), [(5, 77), (6, 78), (8, 88)])
        self.assertEqual(ai.sheet_list(out, B)[:4], [2, 0, 1, 0xFF])   # the slave's line-up
        self.assertFalse(partial)
        self.assertEqual(market.check_carried(out, bytes(slave), A, B, moves), [])

    def test_free_agent_and_release_touch_no_other_list(self):
        master, slave, base = market_world()
        syncfake.put_player(slave, 9, 90, B)
        sold(slave, 6, 78, NONE, [(5, 77), (9, 90)], None)
        mark(slave, 9, 0x44)
        out, partial, moves = self.carry(master, slave, base)
        self.assertEqual(moves, (aimoves.MarketMove(6, 78, "departure", B, NONE),
                                 aimoves.MarketMove(9, 90, "arrival", NONE, B)))
        self.assertEqual(clubs.squad(out, B), [(5, 77), (9, 90)])
        self.assertEqual(clubs.squad(out, C), [(8, 88)])
        self.assertEqual((own(out, 6), own(out, 9)), (own(slave, 6), own(slave, 9)))
        self.assertEqual(market.check_carried(out, bytes(slave), A, B, moves), [])

    def test_row8_moves_him_from_the_masters_holder(self):
        master, slave, base = market_world()
        sold(master, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)], D(2026, 8, 11))
        ai.sheet(master, C, [1, 0])
        ai.sheet(master, B, [0])
        sold(slave, 6, 78, E, [(5, 77)], [(6, 78)])
        out, _, moves = self.carry(master, slave, base)
        self.assertEqual(clubs.squad(out, C), [(8, 88)])
        self.assertEqual(clubs.squad(out, E), [(6, 78)])
        self.assertEqual((ai.sheet_list(out, C)[:2], ai.sheet_list(out, E)[:2]), ([0, 0xFF], [0, 0xFF]))
        self.assertEqual(market.check_carried(out, bytes(slave), A, B, moves), [])
        # the same club on both sides: the list stays, the record is the slave's
        master, slave, base = market_world()
        sold(master, 6, 78, C, [(5, 77)], [(6, 78), (8, 88)], D(2026, 8, 11))   # him first
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)])
        mark(slave, 6, 0x33)
        before = clubs.squad_words(bytes(master), C)
        out, _, moves = self.carry(master, slave, base)
        self.assertEqual(clubs.squad_words(out, C), before)
        self.assertEqual(own(out, 6), own(slave, 6))

    def test_transit_moves_him_from_the_first_seller_to_the_last_buyer(self):
        master, slave, base = market_world()
        sold(slave, 8, 88, E, [(5, 77), (6, 78)], [(8, 88)])
        syncfake.put_squad(slave, C, [])
        out, _, moves = self.carry(master, slave, base)
        self.assertEqual(moves, (aimoves.MarketMove(8, 88, "transit", C, E),))
        self.assertEqual((clubs.squad(out, C), clubs.squad(out, E)), ([], [(8, 88)]))
        self.assertEqual(market.check_carried(out, bytes(slave), A, B, moves), [])

    def test_ai_undo_and_carry_on_one_club_in_one_pass(self):
        # the master's AI sold B's 78 to C (undone: out of C) and the slave bought C's 88
        # (carried: out of C): C's sheet is remapped once, from the master's own old list
        master, slave, base = ai.ai_world()
        base = bytearray(base)
        syncfake.set_date(base, BASE_DAY)
        ai.without_ai(master)
        sold(master, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)], D(2026, 8, 11))
        ai.sheet(master, C, [1, 0])
        ai.sheet(master, B, [0])
        syncfake.put_player(slave, 8, 88, B)
        syncfake.put_squad(slave, B, [(5, 77), (6, 78), (8, 88)])
        syncfake.put_squad(slave, C, [])
        ai.sheet(slave, layout.USER_SHEET, [0, 1, 2])
        got = diff(master, slave, base)
        self.assertEqual(got.ai, (aimoves.AiMove(6, 78, "departure", C, B),))
        self.assertEqual(got.market, (aimoves.MarketMove(8, 88, "arrival", C, B),))
        calls = []
        real_remap = squads.remap

        def remap(out, list_off, old, new):
            calls.append(list_off)
            return real_remap(out, list_off, old, new)
        with unittest.mock.patch.object(squads, "remap", side_effect=remap):
            out, partial = market.carry(bytes(master), bytes(slave), bytes(base), A, B, got.ai, got.market)
        self.assertEqual(calls.count(squads.sheet_list_off(out, C)), 1)
        self.assertEqual(clubs.squad(out, C), [])
        self.assertEqual(clubs.squad(out, B), [(5, 77), (6, 78), (8, 88)])
        self.assertFalse(partial)
        self.assertEqual(market.check_carried(out, bytes(slave), A, B, got.market), [])

    # -- refusals and guards ----------------------------------------------------------------
    def test_a_full_buyer_refuses_before_any_write(self):
        master, slave, base = market_world()
        full = [(100 + i, 1000 + i) for i in range(layout.SQUAD_MAX)]
        for slot, pid in full:
            syncfake.put_player(master, slot, pid, E)
        syncfake.put_squad(master, E, full)
        sold(slave, 6, 78, E, [(5, 77)], [(6, 78)])
        moves = diff(master, slave, base).market
        self.assertEqual(codes(market.refusals(bytes(master), bytes(slave), A, B, moves)),
                         [("market_full", gate.STOP, (78, E))])
        with self.assertRaisesRegex(SyncError, "market_full"):
            market.carry(bytes(master), bytes(slave), bytes(base), A, B, (), moves)
        # one leaving the same club before makes room; after, not (the carry writes in order)
        leaving = (aimoves.MarketMove(100, 1000, "arrival", E, B),)
        self.assertEqual(market.refusals(bytes(master), bytes(slave), A, B, leaving + moves), [])
        self.assertEqual(codes(market.refusals(bytes(master), bytes(slave), A, B, moves + leaving)),
                         [("market_full", gate.STOP, (78, E))])

    def test_d6_the_ais_undo_counts_in_the_full_check(self):
        # M6 review D6: the master's AI bought 88 from C (undone: back to C) and the slave sold
        # 78 to C: C's 39 in the master + 1 + 1 > 40, refused by name, not by `club_add`
        master, slave, base = market_world()
        filler = [(100 + i, 1000 + i) for i in range(38)]
        for block in (master, slave, base):
            for slot, pid in filler:
                syncfake.put_player(block, slot, pid, C)
        syncfake.put_squad(base, C, [(8, 88)] + filler)
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88)] + filler + [(6, 78)])
        syncfake.put_player(master, 8, 88, B)                             # the master's AI
        syncfake.put_squad(master, B, [(5, 77), (6, 78), (8, 88)])
        syncfake.put_player(master, 140, 1140, C)
        syncfake.put_squad(master, C, filler + [(140, 1140)])
        got = diff(master, slave, base)
        self.assertEqual((got.ai, got.market), ((aimoves.AiMove(8, 88, "arrival", B, C),),
                                                (aimoves.MarketMove(6, 78, "departure", B, C),)))
        self.assertEqual(codes(market.refusals(bytes(master), bytes(slave), A, B, got.market, got.ai)),
                         [("market_full", gate.STOP, (78, C))])
        self.assertEqual(market.refusals(bytes(master), bytes(slave), A, B, got.market), [])
        with self.assertRaisesRegex(SyncError, "market_full"):            # the carry's own guard
            market.carry(bytes(master), bytes(slave), bytes(base), A, B, got.ai, got.market)
        step = steps.master_step(bytes(master), bytes(slave), A, B, bytes(base), accept_b_market=True)
        self.assertEqual(step, steps.Step("none", None, gate.verdict(
            [gate.Finding("market_full", gate.STOP, (78, C))])))

    def test_a_deal_after_the_masters_date_is_refused(self):
        master, slave, base = market_world()
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)], SAME + datetime.timedelta(days=1))
        moves = diff(master, slave, base).market
        self.assertEqual(codes(market.refusals(bytes(master), bytes(slave), A, B, moves)),
                         [("market_future", gate.STOP, (78, SAME + datetime.timedelta(days=1)))])

    def test_the_carry_needs_the_same_date_and_never_touches_a(self):
        master, slave, base = market_world(D(2026, 8, 20), SAME)
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)])
        with self.assertRaisesRegex(SyncError, "same date"):
            market.carry(bytes(master), bytes(slave), bytes(base), A, B, (), diff(master, slave, base).market)
        master, slave, base = market_world()
        with self.assertRaisesRegex(SyncError, "club A"):
            market.carry(bytes(master), bytes(slave), bytes(base), A, B, (),
                         (aimoves.MarketMove(6, 78, "departure", B, A),))

    def test_a_remap_false_on_an_ai_club_raises(self):
        master, slave, base = market_world()
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)])
        real_remap = squads.remap
        c_sheet = squads.sheet_list_off(bytes(master), C)

        def remap(out, list_off, old, new):
            done = real_remap(out, list_off, old, new)
            return False if list_off == c_sheet else done
        with unittest.mock.patch.object(squads, "remap", side_effect=remap):
            with self.assertRaisesRegex(SyncError, "team sheet of club 0x%X" % C):
                self.carry(master, slave, base)

    def test_check_carried_sees_every_missing_write(self):
        master, slave, base = market_world()
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)])
        out, _, moves = self.carry(master, slave, base)
        self.assertEqual(market.check_carried(out, bytes(slave), A, B, moves), [])
        stop = [("market_not_carried", gate.STOP, (78,))]
        for name, edit in (
                ("not at the slave's club", lambda o: struct.pack_into(
                    "<I", o, layout.player_off(6) + layout.PLAYER_CLUB_FIELD, B)),
                ("another record", lambda o: mark(o, 6, 0x77)),
                ("not listed by the buyer", lambda o: squads.club_remove(o, C, 78)),
                ("still listed by B", lambda o: syncfake.put_squad(o, B, [(5, 77), (6, 78)])),
                ("a broken list", lambda o: syncfake.put_squad(o, C, [(8, 88), (6, 78), (0xFFFF, 0)]))):
            with self.subTest(name):
                broken = bytearray(out)
                edit(broken)
                self.assertEqual(codes(market.check_carried(broken, bytes(slave), A, B, moves)), stop)


class StepsTest(unittest.TestCase):
    """M3: the steps with the slave's market moves (design sec 4.1)."""

    def sold_world(self, master_date=SAME, slave_date=SAME):
        master, slave, base = market_world(master_date, slave_date)
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88), (6, 78)], D(2026, 8, 12))
        return bytes(master), bytes(slave), bytes(base)

    def test_master_behind_notes_the_moves_and_returns_as_before(self):
        master, slave, base = self.sold_world(D(2026, 8, 20), SAME)
        step = steps.master_step(master, slave, A, B, base, accept_b_market=True)
        self.assertEqual(step.recipe, "return_b")
        self.assertEqual(codes(step.verdict.findings)[0], ("b_market_waiting", gate.NOTE, (1, SAME)))
        self.assertIsNone(step.b_digest)
        r = returnb.return_b(master, slave, A, B)
        self.assertEqual(step.block, None if bytes(r.block) == master else bytes(r.block))

    def test_same_date_carry_before_the_return(self):
        master, slave, base = self.sold_world()
        step = steps.master_step(master, slave, A, B, base, accept_b_market=True)
        moves = aimoves.differences(master, slave, base, A, B).market
        carried, _ = market.carry(master, slave, base, A, B, (), moves)
        self.assertEqual((step.recipe, step.verdict.kind), ("return_b", gate.GO))
        self.assertEqual(step.block, bytes(returnb.return_b(bytes(carried), slave, A, B).block))
        self.assertEqual(codes(step.verdict.findings),
                         [("market_carried", gate.NOTE, (78, "departure", B, C)),
                          ("players_returned", gate.NOTE, ())])
        self.assertEqual(step.b_digest, overlay.club_digest(slave, B))
        # the next steps: nothing left in the master, the slave's loop checks clean
        again = steps.master_step(step.block, slave, A, B, base, accept_b_market=True)
        self.assertEqual((again.block, again.verdict.kind), (None, gate.GO))
        loop_step = steps.slave_step(step.block, slave, A, B, step.b_digest, base)
        self.assertEqual(loop_step.recipe, "loop_slave")
        self.assertNotEqual(loop_step.verdict.kind, gate.STOP, codes(loop_step.verdict.findings))
        r = transplant.loop_slave(step.block, slave, A, B, keep_b_players=False)
        self.assertEqual(gate.check_loop(step.block, slave, A, B, r, False), [])

    def test_ai_undo_and_carry_together(self):
        master, slave, base = ai.ai_world()
        base = bytearray(base)
        syncfake.set_date(base, BASE_DAY)
        for block in (master, slave, base):
            syncfake.put_player(block, 9, 90, NONE)
        syncfake.put_player(slave, 9, 90, B)
        syncfake.put_squad(slave, B, [(5, 77), (6, 78), (9, 90)])
        ai.sheet(slave, layout.USER_SHEET, [0, 1, 2])
        step = steps.master_step(bytes(master), bytes(slave), A, B, bytes(base), accept_b_market=True)
        self.assertEqual(step.verdict.kind, gate.GO)
        self.assertEqual(codes(step.verdict.findings)[:3],
                         [("ai_undone", gate.NOTE, (88, "arrival", B, C)),
                          ("ai_undone", gate.NOTE, (78, "departure", C, B)),
                          ("market_carried", gate.NOTE, (90, "arrival", NONE, B))])
        self.assertEqual(clubs.squad(step.block, B), [(5, 77), (6, 78), (9, 90)])
        self.assertEqual(clubs.squad(step.block, C), [(8, 88)])

    def test_master_later_the_slave_walks(self):
        # M6 review D1: the turn rule's W1 sends the slave to walk to the master's date: both
        # steps give the note `b_market_meet` (count, dm), nothing written
        master, slave, base = self.sold_world(D(2026, 8, 27), SAME)
        self.assertEqual(giro.next_move(master, slave, A, B, None, (), base).reason, "b_market_meet")
        note = steps.Step("none", None, gate.verdict([gate.Finding("b_market_meet", gate.NOTE, (1, D(2026, 8, 27)))]))
        self.assertEqual(steps.master_step(master, slave, A, B, base, accept_b_market=True), note)
        self.assertEqual(steps.slave_step(master, slave, A, B, None, base), note)
        # a turn rule that says otherwise: the stop as before
        stop = steps.Step("none", None, gate.verdict([gate.Finding("b_market_jump", gate.STOP, (1, D(2026, 8, 27)))]))
        with unittest.mock.patch.object(steps, "_walk", return_value=(None, None)):
            self.assertEqual(steps.master_step(master, slave, A, B, base, accept_b_market=True), stop)
            step = steps.slave_step(master, slave, A, B, None, base)
        self.assertEqual((step.block, codes(step.verdict.findings)),
                         (None, [("b_market_jump", gate.STOP, (1, D(2026, 8, 27)))]))

    def test_slave_at_the_same_date_waits_for_the_masters_carry(self):
        master, slave, base = self.sold_world()
        step = steps.slave_step(master, slave, A, B, overlay.club_digest(slave, B), base)
        self.assertEqual((step.recipe, step.block, codes(step.verdict.findings)),
                         ("loop_slave", None, [("b_market_to_carry", gate.STOP, (1,))]))

    def test_a_refusal_stops_with_nothing_written(self):
        master, slave, base = market_world()
        full = [(100 + i, 1000 + i) for i in range(layout.SQUAD_MAX)]
        for block in (master, slave, base):
            for slot, pid in full:
                syncfake.put_player(block, slot, pid, E)
            syncfake.put_squad(block, E, full)
        sold(slave, 6, 78, E, [(5, 77)], full[1:] + [(6, 78)])
        syncfake.put_player(slave, 100, 1000, NONE)               # E released one in the slave
        with unittest.mock.patch.object(returnb, "return_b") as recipe:
            step = steps.master_step(bytes(master), bytes(slave), A, B, bytes(base), accept_b_market=True)
        recipe.assert_not_called()
        self.assertEqual(step, steps.Step("none", None, gate.verdict(
            [gate.Finding("market_full", gate.STOP, (78, E))])))

    def test_the_step_checks_the_carry_on_the_returns_block(self):
        master, slave, base = self.sold_world()
        with unittest.mock.patch.object(squads, "club_add", return_value=1):   # the append lost
            step = steps.master_step(master, slave, A, B, base, accept_b_market=True)
        self.assertEqual((step.block, step.verdict.kind, step.b_digest), (None, gate.STOP, None))
        self.assertIn(("market_not_carried", gate.STOP, (78,)), codes(step.verdict.findings))

    def test_a_stop_of_the_classification_comes_first(self):
        master, slave, base = market_world()
        sold(slave, 6, 78, C, [(5, 77)], [(8, 88)])               # half written in the slave
        for step in (steps.master_step(bytes(master), bytes(slave), A, B, bytes(base), accept_b_market=True),
                     steps.slave_step(bytes(master), bytes(slave), A, B, None, bytes(base))):
            self.assertEqual((step.block, codes(step.verdict.findings)),
                             (None, [("market_half_written", gate.STOP, (78, "slave"))]))

    def test_d2_the_masters_ai_signs_a_carried_free_agent_before_the_loop(self):
        # M6 review probe: B releases 78 in the slave, the carry writes him free in the
        # master; with no loop yet (the base stale) the master's AI signs him for E (+0x130
        # stays B: a free signing): the next master step leaves him at E, told, no stop (R1)
        master, slave, base = market_world()
        sold(slave, 6, 78, NONE, [(5, 77)], None)
        first = steps.master_step(bytes(master), bytes(slave), A, B, bytes(base), accept_b_market=True)
        self.assertEqual(codes(first.verdict.findings)[0], ("market_carried", gate.NOTE, (78, "departure", B, NONE)))
        written = bytearray(first.block)
        syncfake.put_player(written, 6, 78, E)
        put_joined(written, 6, D(2026, 8, 24))
        syncfake.put_squad(written, E, [(6, 78)])
        with unittest.mock.patch.object(market, "carry", side_effect=AssertionError("carried")):
            step = steps.master_step(bytes(written), bytes(slave), A, B, bytes(base), accept_b_market=True)
        self.assertNotEqual(step.verdict.kind, gate.STOP)
        self.assertIn(("market_master_moved", gate.NOTE, (78,)), codes(step.verdict.findings))
        self.assertEqual(clubs.squad(step.block if step.block is not None else bytes(written), E), [(6, 78)])

    def test_a_written_deal_waits_without_a_carry(self):
        master, slave, base = self.sold_world()
        deal = unittest.mock.Mock(state="master_written", number=3, date=SAME, kind="sale_ab", player=1)
        with unittest.mock.patch.object(deals, "explained", return_value=frozenset()), \
                unittest.mock.patch.object(market, "carry", side_effect=AssertionError("carried")):
            step = steps.master_step(master, slave, A, B, base, [deal], accept_b_market=True)
        self.assertEqual(step, steps.Step("none", None, gate.verdict(
            [gate.Finding("deal_waits_b_market", gate.STOP, (3, 1))])))

    def test_d3_the_switch_off_stops_at_the_same_date_and_writes_nothing(self):
        from dualml.sync import proven
        self.assertTrue(proven.B_MARKET)
        master, slave, base = self.sold_world()
        with unittest.mock.patch.object(proven, "B_MARKET", False), \
                unittest.mock.patch.object(market, "carry", side_effect=AssertionError("carried")), \
                unittest.mock.patch.object(returnb, "return_b", side_effect=AssertionError("returned")):
            step = steps.master_step(master, slave, A, B, base)
        self.assertEqual(step, steps.Step("none", None, gate.verdict(
            [gate.Finding("b_market_not_proven", gate.STOP, (1,))])))
        # behind: the waiting note and the return as before
        m1, s1, b1 = self.sold_world(D(2026, 8, 20), SAME)
        with unittest.mock.patch.object(proven, "B_MARKET", False):
            off = steps.master_step(m1, s1, A, B, b1)
        self.assertEqual(off, steps.master_step(m1, s1, A, B, b1, accept_b_market=True))
        self.assertEqual(codes(off.verdict.findings)[0], ("b_market_waiting", gate.NOTE, (1, SAME)))
        # the switch on: the carry without the flag
        with unittest.mock.patch.object(proven, "B_MARKET", True):
            on = steps.master_step(master, slave, A, B, base)
        self.assertEqual(on, steps.master_step(master, slave, A, B, base, accept_b_market=True))
        self.assertEqual(codes(on.verdict.findings)[0], ("market_carried", gate.NOTE, (78, "departure", B, C)))

    def test_the_turn_rule_counts_only_the_ais_moves(self):
        # design sec 4.1: market moves never enter giro's `n`
        master, slave, base = self.sold_world(D(2026, 8, 20), SAME)
        self.assertEqual(giro.ai_moves_count(master, slave, A, B, base), 0)


if __name__ == "__main__":
    unittest.main()
