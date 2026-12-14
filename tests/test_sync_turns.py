import datetime
import os
import pathlib
import re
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


class FirstStopAfterTest(unittest.TestCase):
    """F-3 (design sec 2.1, S1): `turns.first_stop_after`."""

    def block(self):
        today = D(2026, 9, 10)
        block = block_at(today, A)
        syncfake.put_detail(block, 383, 0x12, 2, D(2026, 9, 20), A, B)
        return block

    def test_a_match_after_the_day(self):
        self.assertEqual(turns.first_stop_after(bytes(self.block()), D(2026, 9, 12)), D(2026, 9, 20))

    def test_an_agenda_stop_before_it(self):
        block = self.block()
        syncfake.put_agenda(block, 0, 0x0E, D(2026, 9, 17), 0x16)
        syncfake.put_agenda(block, 1, 0x01, D(2026, 9, 14))                   # not 0x0E
        self.assertEqual(turns.first_stop_after(bytes(block), D(2026, 9, 12)), D(2026, 9, 17))

    def test_a_fixed_day_before_both(self):
        block = block_at(D(2026, 12, 20), A)
        syncfake.put_detail(block, 383, 0x12, 2, D(2027, 1, 5), A, B)
        self.assertEqual(turns.first_stop_after(bytes(block), D(2026, 12, 28)), D(2026, 12, 31))
        self.assertEqual(turns.first_stop_after(bytes(block), D(2026, 12, 31)), D(2027, 1, 1))

    def test_a_played_match_after_the_day_counts(self):
        block = self.block()
        syncfake.put_detail(block, 381, 0x12, 1, D(2026, 9, 14), C, A, played=True)
        self.assertEqual(turns.first_stop_after(bytes(block), D(2026, 9, 12)), D(2026, 9, 14))
        # the block's own date with nothing played that day: next_stop
        self.assertEqual(turns.first_stop_after(bytes(self.block()), D(2026, 9, 10)),
                         turns.next_stop(bytes(self.block())))


class CalendarDaysTest(unittest.TestCase):
    def test_period_and_season_days(self):
        # T12: 28/06 (the day the game evaluates the coach's season) is the one that is no month's last day
        self.assertIn((6, 28), layout.PERIOD_LAST_DAYS)
        for month, day in tuple(d for d in layout.PERIOD_LAST_DAYS if d != (6, 28)) + (layout.SEASON_LAST_DAY,):
            following = D(2027, month, day) + datetime.timedelta(days=1)
            self.assertEqual(following.day, 1)               # each is the last day of its month
        self.assertLessEqual(set(layout.DEADLINE_DAYS), set(layout.PERIOD_LAST_DAYS))
        self.assertIn((12, 31), layout.PERIOD_LAST_DAYS)
        self.assertIn(layout.SEASON_LAST_DAY, layout.STOP_DAYS_THIS_YEAR)   # a fixed stop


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
    @golden.slow
    def test_golden_stops_6a_never_late(self):
        self.check("stops_6a")

    @golden.needs("stops_6b")
    @golden.slow
    def test_golden_stops_6b_never_late(self):
        self.check("stops_6b")


# --- Re-score against the real stops (sync-nucleo task-9 report, sec "Golden scores
# measured"; same method as `tools\ofstop.py predict`, nothing imported from `tools`)

SPIKE_ENV = "DUALML_SPIKE"                   # path of the exploration's spike folder
SPIKE_REL = pathlib.Path(".superpowers", "spike", "2026-11-29-esplorazione-sync")
REPO = pathlib.Path(__file__).resolve().parent.parent

# Lines of a driver log that name a stop date (`ofstop.py:PATTERNS`); indented lines
# (screenshots, keys) are not read
STOP_DATE = r"(20\d\d-\d\d-\d\d)"
STOP_PATTERNS = [re.compile(p) for p in (r"drive start .*date=" + STOP_DATE, r"from " + STOP_DATE,
                                         r"match day " + STOP_DATE, r"done, date " + STOP_DATE,
                                         r"submenu at " + STOP_DATE)]

# (driver log, dump folder, last stop read, expected score): offline-1 item 5 and
# sec 5 "Predictor score"; stage 6b is read up to 23/05/2027, as in the task-9 re-score
REAL_STOPS = {
    "6a": ("stage6", "dumps6", None, {"transitions": 87, "exact": 74, "early": 13, "late": 0, "no_dump": 0}),
    "6b": ("stage6b", "dumps6b", D(2027, 5, 23),
           {"transitions": 44, "exact": 43, "early": 1, "late": 0, "no_dump": 0}),
}


def real_spike_dir() -> pathlib.Path | None:
    """The spike folder: `DUALML_SPIKE` first, then its place under the repo root,
    then under an ancestor (a worktree inside the main checkout)."""
    env = os.environ.get(SPIKE_ENV)
    for p in ((pathlib.Path(env),) if env else ()) + (REPO / SPIKE_REL,):
        if p.is_dir():
            return p
    return golden.spike_dir()


def log_stops(log: pathlib.Path) -> list[D]:
    found = set()
    with open(log, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith(" "):
                continue
            for p in STOP_PATTERNS:
                m = p.search(line)
                if m:
                    found.add(D.fromisoformat(m.group(1)))
    return sorted(found)


def last_dumps(folder: pathlib.Path) -> dict[D, pathlib.Path]:
    """Last dump of each date in the logger's `index.txt` (seq, wall time, date, kind, ...)."""
    last = {}
    with open(folder / "index.txt", encoding="utf-8") as f:
        for line in f:
            w = line.split()
            if len(w) >= 6:
                last[D.fromisoformat(w[2])] = folder / ("%s_%s_%s.bin.z" % (w[0], w[2].replace("-", ""), w[3]))
    return last


def real_score(spike: pathlib.Path, stage: str, dumps: str, upto: D | None) -> dict:
    """Prediction at each logged stop against the next one: exact; early (the real stop
    comes first: safe); late (the real stop comes after the prediction: unsafe)."""
    stops = [s for s in log_stops(spike / stage / "drive_log.txt") if upto is None or s <= upto]
    last = last_dumps(spike / dumps)
    counts = {"transitions": len(stops) - 1, "exact": 0, "early": 0, "late": 0, "no_dump": 0}
    for s0, s1 in zip(stops, stops[1:]):
        if s0 not in last:
            counts["no_dump"] += 1
            continue
        block = zlib.decompress(last[s0].read_bytes())
        if blockmap.current_date(block) != s0:
            raise AssertionError("%s: block date is not %s" % (last[s0].name, s0))
        stop = turns.next_stop(block)
        del block
        counts["exact" if stop == s1 else "early" if s1 < stop else "late"] += 1
    return counts


class RealStopsTest(unittest.TestCase):
    def test_next_stop_against_real_stops(self):
        spike = real_spike_dir()
        if spike is None:
            self.skipTest("spike folder not found (set %s)" % SPIKE_ENV)
        for run, (stage, dumps, upto, expected) in REAL_STOPS.items():
            with self.subTest(run=run):
                self.assertEqual(real_score(spike, stage, dumps, upto), expected)


if __name__ == "__main__":
    unittest.main()
