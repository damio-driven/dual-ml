import datetime
import unittest
import zlib

from dualml import blockmap, sync
from dualml.sync import SyncError, layout, turns
from tests import golden, syncfake

D = datetime.date
A, B, C = 0x001F4023, 0x00500016, 0x00510017     # club A (master user), club B (slave user), other


def block_at(today: D, user: int) -> bytearray:
    block = syncfake.blank_block()
    syncfake.set_user(block, user)
    syncfake.put_club(block, A, "A")
    syncfake.put_club(block, B, "B")
    syncfake.put_club(block, C, "C")
    syncfake.set_date(block, today)
    return block


class NextStopTest(unittest.TestCase):
    def test_next_stop_earliest_of_match_agenda_fixed_dates(self):
        today = D(2026, 9, 10)
        block = block_at(today, A)
        syncfake.put_detail(block, 380, 0x12, 0, today, A, C)                  # today: not > today
        syncfake.put_detail(block, 381, 0x12, 1, D(2026, 9, 12), C, A, played=True)
        syncfake.put_detail(block, 382, 0x12, 1, D(2026, 9, 11), B, C)         # not the user club
        syncfake.put_detail(block, 383, 0x12, 2, D(2026, 9, 20), A, B)
        syncfake.put_agenda(block, 0, 0x0E, D(2026, 8, 27), 0x1C)            # past
        syncfake.put_agenda(block, 1, 0x01, D(2026, 9, 13))                   # a match kind, not 0x0E
        syncfake.put_agenda(block, 2, 0x0E, None, 0x16)                        # empty year
        self.assertEqual(turns.next_stop(bytes(block)), D(2026, 9, 20))

        syncfake.put_agenda(block, 3, 0x0E, D(2026, 9, 18), 0x16)
        self.assertEqual(turns.next_stop(bytes(block)), D(2026, 9, 18))

        # a match above the league numbers (e.g. a friendly) counts like any other
        syncfake.put_detail(block, 10277, 0x99, 0, D(2026, 9, 15), C, A)
        self.assertEqual(turns.next_stop(bytes(block)), D(2026, 9, 15))

        # an undrawn qualifier leg (flags 0x10) is unplayed and counts
        syncfake.put_detail(block, 5430, 0x2002, 0, D(2026, 9, 14), A, C)
        syncfake.set_detail_flags(block, 5430, 0x10)
        self.assertEqual(turns.next_stop(bytes(block)), D(2026, 9, 14))

        for day, expected in ((D(2026, 12, 20), D(2026, 12, 31)),
                              (D(2026, 12, 31), D(2027, 1, 1)),
                              (D(2027, 6, 29), D(2027, 6, 30)),
                              (D(2027, 6, 30), D(2027, 7, 1)),
                              (D(2027, 7, 1), D(2027, 8, 27)),
                              (D(2027, 8, 27), D(2027, 8, 31)),
                              (D(2027, 9, 1), D(2027, 12, 31))):
            with self.subTest(day=day):
                self.assertEqual(turns.next_stop(bytes(block_at(day, A))), expected)

    def test_next_stop_ignores_day_calendar_placeholders(self):
        today = D(2026, 9, 10)
        block = block_at(today, A)
        syncfake.put_detail(block, 383, 0x12, 2, D(2026, 9, 20), A, B)
        day = (D(2026, 9, 13) - D(2026, 1, 1)).days
        syncfake.put_daycal(block, day, 0xFFFF, 0x59, 46, A)                    # cup placeholder
        syncfake.put_daycal(block, day + 1, 384, 0x12, 3, A)                    # even a real entry
        self.assertEqual(turns.next_stop(bytes(block)), D(2026, 9, 20))

    def test_next_stop_refuses_a_block_without_user_or_date(self):
        block = block_at(D(2026, 9, 10), A)
        menu = bytearray(block)
        menu[layout.USER_CLUB_OFF:layout.USER_CLUB_OFF + 4] = b"\xff\xff\xff\xff"
        with self.assertRaises(SyncError):
            turns.next_stop(bytes(menu))
        undated = bytearray(block)
        undated[layout.DATE_OFF:layout.DATE_OFF + 4] = b"\xff\xff\x00\x00"
        with self.assertRaises(SyncError):
            turns.next_stop(bytes(undated))
        with self.assertRaises(SyncError):
            turns.next_stop(bytes(block[:1000]))

    def test_next_stop_refuses_a_too_long_block(self):
        block = block_at(D(2026, 9, 10), A)
        with self.assertRaisesRegex(SyncError, "bytes, expected"):
            turns.next_stop(bytes(block) + b"\0")


class CheckSizeTest(unittest.TestCase):
    def test_check_size_is_exact(self):
        block = bytes(blockmap.SIZE)
        sync.check_size(block)
        for bad in (block[:-1], block + b"\0"):
            with self.assertRaisesRegex(SyncError, "^slave block has %d bytes, expected %d$"
                                        % (len(bad), blockmap.SIZE)):
                sync.check_size(bad, "slave block")
        with self.assertRaisesRegex(SyncError, "^block has"):
            sync.check_size(block[:-1])

    def test_next_stop_does_not_mutate(self):
        block = block_at(D(2026, 9, 10), A)
        syncfake.put_detail(block, 383, 0x12, 2, D(2026, 9, 20), A, B)
        before = bytes(block)
        turns.next_stop(block)
        self.assertEqual(bytes(block), before)


def pair(b_match: D, b_opponent: int = C) -> tuple[bytes, bytes]:
    """Master (user A, A plays 20/09) and slave (user B, B plays `b_match`), both at 10/09/2026."""
    today = D(2026, 9, 10)
    master = block_at(today, A)
    syncfake.put_detail(master, 383, 0x12, 2, D(2026, 9, 20), A, C)
    slave = block_at(today, B)
    syncfake.put_detail(slave, 383, 0x12, 2, D(2026, 9, 20), A, C)
    syncfake.put_detail(slave, 384, 0x12, 1, b_match, B, b_opponent)
    syncfake.put_detail(master, 384, 0x12, 1, b_match, B, b_opponent)
    return bytes(master), bytes(slave)


class TurnTest(unittest.TestCase):
    def test_turn_slave_when_b_plays_first(self):
        master, slave = pair(D(2026, 9, 19))
        self.assertEqual(turns.whose_turn(master, slave, A, B),
                         turns.Turn("slave", "b_match_first", D(2026, 9, 19), D(2026, 9, 20)))

    def test_turn_slave_on_same_day(self):
        master, slave = pair(D(2026, 9, 20))
        self.assertEqual(turns.whose_turn(master, slave, A, B),
                         turns.Turn("slave", "b_match_first", D(2026, 9, 20), D(2026, 9, 20)))

    def test_turn_master_otherwise(self):
        master, slave = pair(D(2026, 9, 21))
        self.assertEqual(turns.whose_turn(master, slave, A, B),
                         turns.Turn("master", "master_catches_up", D(2026, 9, 21), D(2026, 9, 20)))
        # B with no unplayed match left: the master goes on
        bare = bytearray(slave)
        syncfake.set_detail_flags(bare, 384, layout.FLAGS_PLAYED)
        self.assertEqual(turns.whose_turn(master, bytes(bare), A, B),
                         turns.Turn("master", "master_catches_up", None, D(2026, 9, 20)))

    def test_turn_clash_goes_to_master(self):
        master, slave = pair(D(2026, 9, 15), b_opponent=A)
        self.assertEqual(turns.whose_turn(master, slave, A, B),
                         turns.Turn("master", "clash", D(2026, 9, 15), D(2026, 9, 15)))

    def test_turn_refuses_mismatched_users(self):
        master, slave = pair(D(2026, 9, 19))
        with self.assertRaises(SyncError):
            turns.whose_turn(slave, master, A, B)
        with self.assertRaises(SyncError):
            turns.whose_turn(master, slave, A, A)
        with self.assertRaises(SyncError):
            turns.master_may_advance(slave, master, A, B)

    def test_master_may_not_pass_unreturned_b_match(self):
        master, slave = pair(D(2026, 9, 16))
        # the slave played B's match of 16/09; the master has not received it yet
        played = bytearray(slave)
        syncfake.set_detail_flags(played, 384, layout.FLAGS_PLAYED)
        self.assertFalse(turns.master_may_advance(master, bytes(played), A, B))
        # once returned (played in the master too) the master may go to its 20/09 stop
        returned = bytearray(master)
        syncfake.set_detail_flags(returned, 384, layout.FLAGS_PLAYED)
        self.assertTrue(turns.master_may_advance(bytes(returned), bytes(played), A, B))
        # B's next match on the master's stop day itself does not stop the advance
        master, slave = pair(D(2026, 9, 20))
        self.assertTrue(turns.master_may_advance(master, slave, A, B))
        master, slave = pair(D(2026, 9, 19))
        self.assertFalse(turns.master_may_advance(master, slave, A, B))


# Exact predictions measured on the golden dump lists (all consecutive pairs, 276 and
# 443 of them): floors, so a predictor that gets worse fails.
EXACT_FLOOR = {"stops_6a": 75, "stops_6b": 61}

# Dumps whose date was written by a transplant tool, not reached by an advance of the
# game (stage-6b report sec 2-4: T2, T2n and T3 load the slave at 30/06 or 23/05 and
# write the master's 05/07 world). The pair ending at one of them is not a stop.
TOOL_WRITES = {"stops_6a": set(),
               "stops_6b": {"0346_20270705_t.bin.z", "0414_20270705_t.bin.z",
                            "0472_20270705_t.bin.z"}}


def score(case_id: str) -> dict:
    """Prediction of every consecutive pair of dumps whose later date is after the earlier
    one (a backward pair is a reload, a pair ending at a tool write is a transplant:
    both skipped). late = the later date is after the prediction (unsafe); early =
    before it (safe)."""
    files = golden.stop_files(case_id)
    counts = {"pairs": 0, "exact": 0, "early": 0, "late": []}
    for (p0, iso0), (p1, iso1) in zip(files, files[1:]):
        d0, d1 = D.fromisoformat(iso0), D.fromisoformat(iso1)
        if d1 <= d0 or p1.name in TOOL_WRITES[case_id]:
            continue
        with open(p0, "rb") as f:
            block = zlib.decompress(f.read())
        if blockmap.current_date(block) != d0:
            raise AssertionError("%s: block date is not %s" % (p0.name, d0))
        stop = turns.next_stop(block)
        del block
        counts["pairs"] += 1
        if stop == d1:
            counts["exact"] += 1
        elif d1 < stop:
            counts["early"] += 1
        else:
            counts["late"].append((p0.name, d1, stop))
    return counts


class GoldenStopsTest(unittest.TestCase):
    def check(self, case_id: str) -> None:
        names = {p.name for p, _ in golden.stop_files(case_id)}
        self.assertLessEqual(TOOL_WRITES[case_id], names)
        counts = score(case_id)
        self.assertGreater(counts["pairs"], 0)
        self.assertEqual(counts["late"], [])
        self.assertGreaterEqual(counts["exact"], EXACT_FLOOR[case_id])

    @golden.needs("stops_6a")
    def test_golden_stops_6a_never_late(self):
        self.check("stops_6a")

    @golden.needs("stops_6b")
    def test_golden_stops_6b_never_late(self):
        self.check("stops_6b")


if __name__ == "__main__":
    unittest.main()
