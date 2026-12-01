"""Same league: calendar reorder (sec 4.c) and same-league births (sec 4.c, 4.f step 1)."""
import datetime
import struct
import unittest

from dualml.sync import SyncError, layout, matches, order, transplant
from tests import golden, syncfake
from tests.test_sync_birth import describe

D = datetime.date
A, B = 0x001F4023, 0x00500016          # club indexes 35 and 22
C1, C2, C3, C4, C5, C6 = (0x00100000 | i for i in range(1, 7))
LG = 0x12
FIRST = 380
LIST = layout.ORDER_SCAN[0] + 0x2804


def md_off(index):
    return layout.MATCHDAY_OFF + index * layout.MATCHDAY_STRIDE


def put_round(block, index, pairs, first_number):
    """Matchday slot `index` of LG with `pairs`; numbers by position; one date per match."""
    fixtures = [(first_number + pos, home, away) for pos, (home, away) in enumerate(pairs)]
    syncfake.put_matchday(block, md_off(index), LG, index, fixtures)
    for pos, (number, home, away) in enumerate(fixtures):
        date = D(2026, 8, 22) + datetime.timedelta(days=7 * index + pos)
        syncfake.put_detail(block, number, LG, index, date, home, away)
        struct.pack_into("<I", block, layout.detail_off(number) + 0x10, 100 * index + pos)


# Three matchdays of four fixtures, A always first (the master's draw). B sits at
# position 2, then 3; the last matchday is the A-B clash, already first.
ROUNDS3 = [
    [(A, C1), (C2, C3), (B, C4), (C5, C6)],
    [(C2, A), (C1, C3), (C4, C5), (C6, B)],
    [(A, B), (C1, C2), (C3, C4), (C5, C6)],
]


def three_rounds():
    block = syncfake.blank_block()
    for token, name in ((A, "A"), (B, "B"), (C1, "C1"), (C2, "C2"), (C3, "C3"),
                        (C4, "C4"), (C5, "C5"), (C6, "C6")):
        syncfake.put_club(block, token, name)
    for i, pairs in enumerate(ROUNDS3):
        put_round(block, i, pairs, FIRST + 4 * i)
    return bytes(block)


def detail_bytes(block, number):
    off = layout.detail_off(number)
    return bytes(block[off:off + layout.DETAIL_STRIDE])


class ReorderTest(unittest.TestCase):
    def test_reorder_puts_club_first_in_every_matchday(self):
        out = order.reorder(three_rounds(), LG, B)
        self.assertIsInstance(out, bytearray)
        for md in matches.league_matchdays(bytes(out), LG):
            first = md.fixtures[0]
            self.assertEqual(first.position, 0)
            self.assertIn(B, (first.home, first.away))
            d = matches.detail(bytes(out), first.number)
            self.assertEqual((d.home, d.away), (first.home, first.away))

    def test_reorder_twice_is_identity(self):
        block = three_rounds()
        once = order.reorder(block, LG, B)
        self.assertNotEqual(bytes(once), block)
        self.assertEqual(bytes(order.reorder(bytes(once), LG, A)), block)
        self.assertEqual(order.reorder(bytes(once), LG, B), once)   # already B-first

    def test_reorder_keeps_numbers_at_positions(self):
        block = three_rounds()
        before = matches.league_matchdays(block, LG)
        out = bytes(order.reorder(block, LG, B))
        after = matches.league_matchdays(out, LG)
        for md0, md1 in zip(before, after):
            self.assertEqual([f.number for f in md1.fixtures], [f.number for f in md0.fixtures])
            mine = next(f for f in md0.fixtures if B in (f.home, f.away))
            old = matches.detail(block, mine.number)
            new = matches.detail(out, md1.fixtures[0].number)
            self.assertEqual(new.number, md0.fixtures[0].number)
            self.assertEqual((new.home, new.away), (mine.home, mine.away))
            self.assertEqual(new.date, old.date)
            self.assertEqual((new.comp, new.round), (old.comp, old.round))
            # the whole body from the flags on moves with the pairing
            self.assertEqual(detail_bytes(out, new.number)[layout.DETAIL_FLAGS:],
                             detail_bytes(block, mine.number)[layout.DETAIL_FLAGS:])
            # the record's own fields after the pairing stay at their position
            for f0 in md0.fixtures:
                rec = md0.off + layout.MATCHDAY_RECORDS + f0.position * layout.MATCHDAY_RECORD_STRIDE
                self.assertEqual(out[rec + layout.RECORD_NUMBER:rec + layout.MATCHDAY_RECORD_STRIDE],
                                 block[rec + layout.RECORD_NUMBER:rec + layout.MATCHDAY_RECORD_STRIDE])

    def test_reorder_leaves_clash_day_alone(self):
        block = three_rounds()
        out = order.reorder(block, LG, B)
        lo, hi = md_off(2), md_off(3)
        self.assertEqual(out[lo:hi], block[lo:hi])
        for number in range(FIRST + 8, FIRST + 12):
            self.assertEqual(detail_bytes(out, number), detail_bytes(block, number))

    def test_reorder_changes_only_the_league(self):
        block = three_rounds()
        out = bytes(order.reorder(block, LG, B))
        (alo, ahi), (dlo, dhi) = order.league_ranges(block, LG)
        for lo, hi in syncfake.diff_ranges(out, block):
            self.assertTrue(alo <= lo and hi <= ahi or dlo <= lo and hi <= dhi, hex(lo))

    def test_reorder_does_not_mutate_its_input(self):
        block = bytearray(three_rounds())
        copy = bytes(block)
        order.reorder(block, LG, B)
        self.assertEqual(bytes(block), copy)

    def test_reorder_rejects_unknown_league(self):
        with self.assertRaises(SyncError):
            order.reorder(three_rounds(), 0x99, B)

    def test_reorder_rejects_club_outside_the_league(self):
        with self.assertRaisesRegex(SyncError, "no matchday"):
            order.reorder(three_rounds(), LG, 0x00700007)

    def test_reorder_rejects_missing_detail(self):
        block = bytearray(three_rounds())
        struct.pack_into("<I", block, layout.detail_off(FIRST + 2), 0)
        with self.assertRaises(SyncError):
            order.reorder(bytes(block), LG, B)

    def test_reorder_rejects_short_block(self):
        with self.assertRaises(SyncError):
            order.reorder(three_rounds()[:-1], LG, B)


# ---------------------------------------------------------------- synthetic births

ROUNDS = layout.LEAGUE_MIN_RECORDS


def same_league_pair():
    """(master, slave) in one league LG: A first in the master's draw.

    The slave's own draw (B first, other kick-off hours) and its list order (B
    first) differ from the master's; the list lies at the same offset.
    """
    blocks = []
    for user, hour, tokens in ((A, 17, [A, C1, B, C2]), (B, 20, [B, C2, A, C1])):
        block = syncfake.blank_block()
        for token, name in ((A, "A"), (B, "B"), (C1, "C1"), (C2, "C2")):
            syncfake.put_club(block, token, name)
        syncfake.set_user(block, user)
        for r in range(ROUNDS):
            pairs = [(A, C1), (C2, B)] if user == A else [(C2, B), (A, C1)]
            put_round(block, r, pairs, FIRST + 2 * r)
            for pos in range(2):
                struct.pack_into("<I", block, layout.detail_off(FIRST + 2 * r + pos) + 0x10, hour)
        struct.pack_into("<4I", block, LIST, *tokens)
        blocks.append(block)
    master, slave = blocks
    syncfake.put_player(master, 5, 77, B)
    syncfake.put_player(slave, 5, 77, B)
    slave[layout.player_off(5) + 0x30] = 9                  # the slave's version of B's player
    master[layout.POINTER[0]:layout.POINTER[1]] = bytes.fromhex("1111111111110000")
    slave[layout.POINTER[0]:layout.POINTER[1]] = bytes.fromhex("2222222222220000")
    return bytes(master), bytes(slave)


class SameLeagueBirthTest(unittest.TestCase):
    def test_birth_slave_takes_the_masters_draw_b_first(self):
        master, slave = same_league_pair()
        out = transplant.birth_slave(master, slave, A, B)
        self.assertIsInstance(out, bytearray)
        want = order.reorder(master, LG, B)
        for lo, hi in order.league_ranges(master, LG):
            self.assertEqual(out[lo:hi], want[lo:hi])
        self.assertEqual(bytes(out[LIST:LIST + 16]), slave[LIST:LIST + 16])
        lo, hi = layout.player_own_range(5)                    # stage 11: the bytes player 5 owns
        self.assertEqual(bytes(out[lo:hi]), slave[lo:hi])
        for lo, hi in (layout.POINTER, layout.FORMATION):
            self.assertEqual(bytes(out[lo:hi]), slave[lo:hi])

    def test_birth_master_takes_b_players_only(self):
        master, slave = same_league_pair()
        out = transplant.birth_master(master, slave, A, B)
        self.assertIsInstance(out, bytearray)
        expected = bytearray(master)
        lo, hi = layout.player_own_range(5)                    # stage 11: the bytes player 5 owns
        expected[lo:hi] = slave[lo:hi]
        self.assertEqual(out, expected)

    def test_birth_master_rejects_a_slave_with_another_calendar(self):
        master, slave = same_league_pair()
        slave = bytearray(slave)                              # the slave was not born yet
        put_round(slave, 0, [(C1, B), (A, C2)], FIRST)
        m0, s0 = master, bytes(slave)
        with self.assertRaisesRegex(SyncError, "calendar"):
            transplant.birth_master(m0, s0, A, B)
        self.assertEqual(bytes(slave), s0)

    def test_birth_slave_rejects_moved_list(self):
        master, slave = same_league_pair()
        slave = bytearray(slave)
        struct.pack_into("<4I", slave, LIST, 0, 0, 0, 0)
        struct.pack_into("<4I", slave, LIST + 0x100, B, C2, A, C1)
        with self.assertRaisesRegex(SyncError, "order list"):
            transplant.birth_slave(master, bytes(slave), A, B)

    def test_birth_slave_rejects_b_missing_from_the_masters_league(self):
        master, slave = same_league_pair()
        master = bytearray(master)
        for r in range(ROUNDS):                               # B leaves the master's draw
            put_round(master, r, [(A, C1)], FIRST + 2 * r)
        with self.assertRaisesRegex(SyncError, "does not play"):
            transplant.birth_slave(bytes(master), slave, A, B)

    def test_same_league_births_do_not_mutate_inputs(self):
        master, slave = same_league_pair()
        m, s = bytearray(master), bytearray(slave)
        transplant.birth_slave(m, s, A, B)
        transplant.birth_master(m, s, A, B)
        self.assertEqual((bytes(m), bytes(s)), (master, slave))


# ---------------------------------------------------------------- golden

class GoldenSameMixin:
    """Runs the case's recipe once per class; blocks are never printed."""
    case_id = ""

    @classmethod
    def setUpClass(cls):
        c = golden.case(cls.case_id)
        cls.a, cls.b = c["a"], c["b"]
        if c["target"] == "slave":
            out = transplant.birth_slave(golden.load(c["master"]), golden.load(c["live_before"]), cls.a, cls.b)
        else:
            out = transplant.birth_master(golden.load(c["live_before"]), golden.load(c["slave"]), cls.a, cls.b)
        cls.out = bytes(out)
        cls.written = golden.load(c["written"])

    @classmethod
    def tearDownClass(cls):
        cls.out = cls.written = None

    def check_written(self):
        ranges = syncfake.diff_ranges(self.out, self.written)
        self.assertEqual(ranges, [], "\n" + describe(ranges, self.a, self.b))


@golden.needs("birth_slave_same")
class GoldenBirthSlaveSameTest(GoldenSameMixin, unittest.TestCase):
    case_id = "birth_slave_same"

    def test_birth_slave_same(self):
        self.check_written()


@golden.needs("birth_master_same")
class GoldenBirthMasterSameTest(GoldenSameMixin, unittest.TestCase):
    case_id = "birth_master_same"

    def test_birth_master_same(self):
        self.check_written()


@golden.needs("birth_slave_same")
class GoldenReorderTest(unittest.TestCase):
    """Sec 4.f step 1: the slave's order put back A-first is the master's order."""

    @classmethod
    def setUpClass(cls):
        c = golden.case("birth_slave_same")
        cls.a, cls.b = c["a"], c["b"]
        cls.master = golden.load(c["master"])

    @classmethod
    def tearDownClass(cls):
        cls.master = None

    def test_reorder_round_trip_restores_the_masters_order(self):
        league = matches.league_of(self.master, self.a)
        self.assertEqual(league, matches.league_of(self.master, self.b))
        slave_order = order.reorder(self.master, league, self.b)
        back = bytes(order.reorder(bytes(slave_order), league, self.a))
        for lo, hi in order.league_ranges(self.master, league):
            ranges = [(x + lo, y + lo) for x, y in syncfake.diff_ranges(back[lo:hi], self.master[lo:hi])]
            self.assertEqual(ranges, [], "\n" + describe(ranges, self.a, self.b))
        self.assertNotEqual(bytes(slave_order), self.master)


if __name__ == "__main__":
    unittest.main()
