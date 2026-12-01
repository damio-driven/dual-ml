import datetime
import functools
import struct
import unittest

from dualml.sync import SyncError, layout, order, transplant
from tests import golden, syncfake

D = datetime.date
A, B = 0x001F4023, 0x0422013B          # club indexes 35 and 315
C, E = 0x00100005, 0x00200006          # league mates of A and of B
LA, LB = 0x12, 0x52                    # leagues of A and of B
ROUNDS = layout.LEAGUE_MIN_RECORDS     # matchdays per synthetic league
LIST_A = layout.ORDER_SCAN[0] + 0x2820
LIST_B = layout.ORDER_SCAN[0] + 0xA968


def md_off(index):
    return layout.MATCHDAY_OFF + index * layout.MATCHDAY_STRIDE


def put_league(block, comp, first_md, first_number, home, away, hour=0):
    """ROUNDS matchdays of one fixture each, from matchday slot `first_md`."""
    for r in range(ROUNDS):
        number = first_number + r
        syncfake.put_matchday(block, md_off(first_md + r), comp, r, [(number, home, away)])
        syncfake.put_detail(block, number, comp, r, D(2026, 8, 22) + datetime.timedelta(days=7 * r),
                            home, away)
        struct.pack_into("<I", block, layout.detail_off(number) + 0x10, hour)


def put_list(block, off, tokens):
    struct.pack_into("<%dI" % len(tokens), block, off, *tokens)


def pair(slave_md=ROUNDS, slave_list=LIST_B):
    """(master, slave): user A in the master, B in the slave; A plays LA, B plays LB.

    The slave's LB draw differs from the master's (kick-off hours, list order), so
    the copied ranges can be told apart.
    """
    blocks = []
    for user in (A, B):
        block = syncfake.blank_block()
        for token, name in ((A, "A"), (B, "B"), (C, "C"), (E, "E")):
            syncfake.put_club(block, token, name)
        syncfake.set_user(block, user)
        put_league(block, LA, 0, 380, A, C)
        put_list(block, LIST_A, [A, C])
        blocks.append(block)
    master, slave = blocks
    put_league(master, LB, ROUNDS, 3684, E, B, hour=17)
    put_list(master, LIST_B, [E, B])
    put_league(slave, LB, slave_md, 3684, B, E, hour=20)
    put_list(slave, slave_list, [B, E])
    master[layout.POINTER[0]:layout.POINTER[1]] = bytes.fromhex("1111111111110000")
    slave[layout.POINTER[0]:layout.POINTER[1]] = bytes.fromhex("2222222222220000")
    return master, slave


def league_bytes(block, comp):
    return [bytes(block[lo:hi]) for lo, hi in order.league_ranges(block, comp)]


class OrderTest(unittest.TestCase):
    def test_members_are_the_clubs_of_the_league_records(self):
        master, _ = pair()
        self.assertEqual(order.members(bytes(master), LB), {B, E})
        self.assertEqual(order.members(bytes(master), 0x99), set())

    def test_league_ranges(self):
        master, _ = pair()
        array, details = order.league_ranges(bytes(master), LB)
        self.assertEqual(array, (md_off(ROUNDS), md_off(2 * ROUNDS)))
        self.assertEqual(details, (layout.detail_off(3684), layout.detail_off(3684 + ROUNDS)))

    def test_league_ranges_rejects_unknown_league(self):
        master, _ = pair()
        with self.assertRaises(SyncError):
            order.league_ranges(bytes(master), 0x99)

    def test_league_ranges_rejects_split_matchdays(self):
        master, _ = pair()
        syncfake.put_matchday(master, md_off(3 * ROUNDS + 1), LB, 0, [(3684, E, B)])
        with self.assertRaises(SyncError):
            order.league_ranges(bytes(master), LB)

    def test_league_ranges_rejects_a_foreign_number_inside_the_detail_range(self):
        master, slave = pair()
        last = 3684 + ROUNDS - 1                      # LB's last match moves one number up
        syncfake.put_matchday(master, md_off(2 * ROUNDS - 1), LB, ROUNDS - 1, [(last + 1, E, B)])
        syncfake.put_detail(master, last + 1, LB, ROUNDS - 1, D(2027, 3, 1), E, B)
        with self.assertRaisesRegex(SyncError, "not one run"):
            order.league_ranges(bytes(master), LB)
        for lo, hi in order.league_ranges(bytes(slave), LB):   # the slave still has one run
            self.assertLess(lo, hi)
        with self.assertRaises(SyncError):
            transplant.birth_master(bytes(master), bytes(slave), A, B)

    def test_league_ranges_rejects_repeated_number(self):
        block = syncfake.blank_block()
        for r, number in enumerate([1, 1, 3]):          # max - min + 1 == 3 records, yet #2 is missing
            syncfake.put_matchday(block, md_off(r), LB, r, [(number, E, B)])
        for number in (1, 3):
            syncfake.put_detail(block, number, LB, 0, D(2026, 8, 22), E, B)
        with self.assertRaisesRegex(SyncError, "repeat"):
            order.league_ranges(bytes(block), LB)

    def test_list_off_finds_the_one_list(self):
        master, slave = pair()
        self.assertEqual(order.list_off(bytes(master), LB), LIST_B)
        self.assertEqual(order.list_off(bytes(slave), LA), LIST_A)

    def test_list_off_requires_exactly_one_hit(self):
        master, _ = pair()
        put_list(master, LIST_B, [0, 0])
        with self.assertRaises(SyncError):
            order.list_off(bytes(master), LB)
        put_list(master, LIST_B, [E, B])
        put_list(master, LIST_B + 0x100, [B, E])
        with self.assertRaises(SyncError):
            order.list_off(bytes(master), LB)

    def test_list_off_rejects_league_without_members(self):
        master, _ = pair()
        with self.assertRaises(SyncError):
            order.list_off(bytes(master), 0x99)


class BirthTest(unittest.TestCase):
    def test_birth_requires_same_date(self):
        master, slave = pair()
        syncfake.set_date(slave, D(2026, 8, 2))
        with self.assertRaises(SyncError):
            transplant.birth_slave(bytes(master), bytes(slave), A, B)
        with self.assertRaises(SyncError):
            transplant.birth_master(bytes(master), bytes(slave), A, B)

    def test_birth_master_rejects_moved_league_ranges(self):
        master, slave = pair(slave_md=ROUNDS + 1)
        with self.assertRaises(SyncError):
            transplant.birth_master(bytes(master), bytes(slave), A, B)

    def test_birth_master_rejects_moved_list(self):
        master, slave = pair(slave_list=LIST_B + 0x100)
        with self.assertRaises(SyncError):
            transplant.birth_master(bytes(master), bytes(slave), A, B)

    def test_birth_slave_rejects_moved_league_ranges(self):
        master, slave = pair(slave_md=ROUNDS + 1)
        with self.assertRaises(SyncError):
            transplant.birth_slave(bytes(master), bytes(slave), A, B)

    def test_birth_slave_takes_the_slaves_league_and_list(self):
        master, slave = pair()
        m0, s0 = bytes(master), bytes(slave)
        out = transplant.birth_slave(m0, s0, A, B)
        self.assertIsInstance(out, bytearray)
        self.assertEqual(league_bytes(out, LB), league_bytes(s0, LB))
        self.assertEqual(league_bytes(out, LA), league_bytes(m0, LA))
        self.assertEqual(bytes(out[LIST_B:LIST_B + 8]), s0[LIST_B:LIST_B + 8])
        self.assertEqual(bytes(out[layout.POINTER[0]:layout.POINTER[1]]),
                         s0[layout.POINTER[0]:layout.POINTER[1]])
        self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def test_birth_master_takes_the_slaves_league_and_list_only(self):
        master, slave = pair()
        m0, s0 = bytes(master), bytes(slave)
        out = transplant.birth_master(m0, s0, A, B)
        self.assertIsInstance(out, bytearray)
        expected = bytearray(m0)
        for lo, hi in order.league_ranges(s0, LB):
            expected[lo:hi] = s0[lo:hi]
        expected[LIST_B:LIST_B + 8] = s0[LIST_B:LIST_B + 8]
        self.assertEqual(out, expected)
        self.assertEqual(bytes(out[layout.POINTER[0]:layout.POINTER[1]]),
                         m0[layout.POINTER[0]:layout.POINTER[1]])
        self.assertEqual((bytes(master), bytes(slave)), (m0, s0))


# ---------------------------------------------------------------- golden

def region(off, a, b):
    """Region name of a block offset, for failure messages."""
    for name, (lo, hi) in (("pointer", layout.POINTER), ("tail", layout.TAIL),
                           ("formation", layout.FORMATION), ("date unit", layout.DATE_UNIT),
                           ("order lists", layout.ORDER_SCAN)):
        if lo <= off < hi:
            return name
    for token, who in ((a, "A"), (b, "B")):
        for lo, hi in layout.USER_MARKERS_REL:
            if layout.club_off(token) + lo <= off < layout.club_off(token) + hi:
                return "user markers of " + who
    players_end = layout.player_off(layout.PLAYER_COUNT)
    if layout.PLAYERS_OFF <= off < players_end:
        rel = (off - layout.PLAYERS_OFF) % layout.PLAYER_STRIDE
        return "player slot %d +0x%X" % ((off - layout.PLAYERS_OFF) // layout.PLAYER_STRIDE, rel)
    if layout.CLUBS_OFF <= off < layout.CLUBS_OFF + layout.CLUB_COUNT * layout.CLUB_STRIDE:
        rel = (off - layout.CLUBS_OFF) % layout.CLUB_STRIDE
        return "club %d +0x%X" % ((off - layout.CLUBS_OFF) // layout.CLUB_STRIDE, rel)
    if layout.SHEET_OFF <= off < layout.FORMATION[0]:
        return "team sheets"
    if layout.MATCHDAY_OFF <= off < layout.MATCHDAY_END:
        return "matchday slot %d" % ((off - layout.MATCHDAY_OFF) // layout.MATCHDAY_STRIDE)
    details_end = layout.detail_off(layout.DETAIL_SCAN_COUNT)
    if layout.DETAIL_OFF <= off < details_end:
        rel = (off - layout.DETAIL_OFF) % layout.DETAIL_STRIDE
        return "detail #%d +0x%X" % ((off - layout.DETAIL_OFF) // layout.DETAIL_STRIDE, rel)
    return "other"


def describe(ranges, a, b, limit=30):
    """Compact list of differing ranges with region names."""
    total = sum(hi - lo for lo, hi in ranges)
    lines = ["%d ranges, %d bytes" % (len(ranges), total)]
    lines += ["0x%07X-0x%07X %s" % (lo, hi, region(lo, a, b)) for lo, hi in ranges[:limit]]
    if len(ranges) > limit:
        lines.append("...")
    return "\n".join(lines)


@functools.lru_cache(maxsize=4)
def born(case_id):
    """Output of the case's recipe and the expected written block."""
    c = golden.case(case_id)
    if c["target"] == "slave":
        out = transplant.birth_slave(golden.load(c["master"]), golden.load(c["live_before"]), c["a"], c["b"])
    else:
        out = transplant.birth_master(golden.load(c["live_before"]), golden.load(c["slave"]), c["a"], c["b"])
    return bytes(out), golden.load(c["written"])


class GoldenMixin:
    case_id = ""

    def check_written(self):
        c = golden.case(self.case_id)
        out, written = born(self.case_id)
        ranges = syncfake.diff_ranges(out, written)
        self.assertEqual(ranges, [], "\n" + describe(ranges, c["a"], c["b"]))


@golden.needs("birth_slave_diff")
class GoldenBirthSlaveDiffTest(GoldenMixin, unittest.TestCase):
    case_id = "birth_slave_diff"

    def test_birth_slave_diff(self):
        self.check_written()


@golden.needs("birth_slave_brentford")
class GoldenBirthSlaveBrentfordTest(GoldenMixin, unittest.TestCase):
    case_id = "birth_slave_brentford"

    def test_birth_slave_brentford(self):
        self.check_written()


@golden.needs("birth_master_diff")
class GoldenBirthMasterDiffTest(GoldenMixin, unittest.TestCase):
    case_id = "birth_master_diff"

    def test_birth_master_diff(self):
        self.check_written()


@unittest.skipUnless(golden.available("birth_slave_diff") and golden.available("birth_master_diff"),
                     "golden cases birth_slave_diff / birth_master_diff not available")
class GoldenBornWorldsTest(unittest.TestCase):
    def test_born_worlds_differ_only_in_the_user_overlay(self):
        c = golden.case("birth_slave_diff")
        a, b = c["a"], c["b"]
        slave_out, _ = born("birth_slave_diff")
        master_out, _ = born("birth_master_diff")
        allowed = [layout.TAIL, layout.FORMATION]
        for token in (a, b):
            allowed += [(layout.club_off(token) + lo, layout.club_off(token) + hi)
                        for lo, hi in layout.USER_MARKERS_REL]
        ranges = syncfake.diff_ranges(slave_out, master_out)
        outside = [(lo, hi) for lo, hi in ranges
                   if not any(alo <= lo and hi <= ahi for alo, ahi in allowed)]
        self.assertEqual(outside, [], "\n" + describe(outside, a, b))
        self.assertTrue(ranges)


class DiffRangesTest(unittest.TestCase):
    def test_diff_ranges(self):
        x = bytes(10000)
        y = bytearray(x)
        y[3] = 1
        y[4] = 1
        y[4095:4098] = b"\1\1\1"
        y[9999] = 7
        self.assertEqual(syncfake.diff_ranges(x, bytes(y)), [(3, 5), (4095, 4098), (9999, 10000)])
        self.assertEqual(syncfake.diff_ranges(x, x), [])
        with self.assertRaises(ValueError):
            syncfake.diff_ranges(x, x[:-1])
