import datetime
import unittest

from dualml import blockmap
from dualml.sync import SyncError, layout, matches
from tests import golden, syncfake

D = datetime.date
X, Y = 0x001F4023, 0x00500016


def md_off(index):
    return layout.MATCHDAY_OFF + index * layout.MATCHDAY_STRIDE


class SyncfakeTest(unittest.TestCase):
    def test_blank_block_is_consistent(self):
        block = syncfake.blank_block()
        self.assertEqual(len(block), blockmap.SIZE)
        self.assertTrue(blockmap.is_consistent(block))
        self.assertEqual(blockmap.current_date(block), D(2026, 8, 1))

    def test_set_user_is_read_back(self):
        block = syncfake.blank_block()
        syncfake.set_user(block, X)
        self.assertEqual(blockmap.user_club_token(block), X)
        self.assertTrue(blockmap.is_consistent(block))

    def test_set_date(self):
        block = syncfake.blank_block()
        syncfake.set_date(block, D(2027, 1, 31))
        self.assertEqual(blockmap.current_date(block), D(2027, 1, 31))


class LayoutTest(unittest.TestCase):
    def test_formulas(self):
        self.assertEqual(layout.player_off(2), 0x40 + 2 * 0x17C)
        self.assertEqual(layout.club_off(0x001F4023), 0xADF4CC + 35 * 0x690)
        self.assertEqual(layout.detail_off(385), 0xE9FF18 + 385 * 0x254)
        self.assertEqual(layout.sheet_off(0x001F4023), 0x0C4CA1C + 35 * 0x258)


class MatchesTest(unittest.TestCase):
    def test_matchdays_skip_free_slots(self):
        block = syncfake.blank_block()
        syncfake.put_matchday(block, md_off(0), 0x12, 0, [(380, X, Y)])
        block[md_off(1):md_off(1) + 2] = b"\xff\xff"
        syncfake.put_matchday(block, md_off(2), 0x12, 1, [(390, Y, X)])
        found = matches.matchdays(block)
        self.assertEqual([m.off for m in found], [md_off(0), md_off(2)])
        self.assertEqual([m.round for m in found], [0, 1])
        fx = found[1].fixtures
        self.assertEqual(len(fx), 1)
        self.assertEqual((fx[0].comp, fx[0].number, fx[0].home, fx[0].away, fx[0].position),
                         (0x12, 390, Y, X, 0))
        self.assertEqual(fx[0].matchday_off, md_off(2))
        self.assertEqual(len(matches.league_matchdays(block, 0x12)), 2)
        self.assertEqual(matches.league_matchdays(block, 0x52), [])

    def test_detail_requires_own_number(self):
        block = syncfake.blank_block()
        syncfake.put_detail(block, 385, 0x12, 4, D(2026, 8, 29), X, Y)
        self.assertEqual(matches.detail(block, 385).home, X)
        block[layout.detail_off(385):layout.detail_off(385) + 4] = (386).to_bytes(4, "little")
        self.assertIsNone(matches.detail(block, 385))
        self.assertIsNone(matches.detail(block, layout.DETAIL_SCAN_COUNT))

    def test_detail_fields(self):
        block = syncfake.blank_block()
        syncfake.put_detail(block, 7, 0x12, 3, D(2026, 8, 22), X, Y, played=True, goals=(2, 1))
        d = matches.detail(block, 7)
        self.assertEqual((d.number, d.comp, d.round, d.date, d.home, d.away),
                         (7, 0x12, 3, D(2026, 8, 22), X, Y))
        self.assertTrue(d.played)
        self.assertEqual((d.home_goals, d.away_goals), (2, 1))
        self.assertEqual(d.off, layout.detail_off(7))
        self.assertIn(7, [x.number for x in matches.details(block)])

    def test_next_unplayed_takes_earliest_by_date_then_number(self):
        block = syncfake.blank_block()
        syncfake.put_detail(block, 380, 0x12, 0, D(2026, 8, 22), X, Y, played=True, goals=(1, 0))
        syncfake.put_detail(block, 391, 0x12, 1, D(2026, 8, 29), Y, X)
        syncfake.put_detail(block, 385, 0x12, 1, D(2026, 8, 29), X, 0x123)
        self.assertEqual(matches.next_unplayed(block, X).number, 385)
        self.assertEqual([d.number for d in matches.club_details(block, X)], [380, 385, 391])
        self.assertIsNone(matches.next_unplayed(block, 0x999))

    def test_next_unplayed_looks_at_every_competition(self):
        block = syncfake.blank_block()
        syncfake.put_detail(block, 390, 0x12, 5, D(2026, 9, 19), X, Y)
        syncfake.put_detail(block, 5473, 0x59, 47, D(2026, 9, 12), Y, X)
        self.assertEqual(matches.next_unplayed(block, X).number, 5473)

    def test_league_of_needs_30_records(self):
        block = syncfake.blank_block()
        for i in range(38):
            syncfake.put_matchday(block, md_off(i), 0x12, i, [(380 + i, X, Y)])
        for i in range(2):
            syncfake.put_matchday(block, md_off(40 + i), 0x59, 46 + i, [(5428 + i, X, Y)])
        for i in range(5):
            syncfake.put_matchday(block, md_off(50 + i), 0x13, i, [(900 + i, 0x777, Y)])
        self.assertEqual(matches.league_of(block, X), 0x12)
        self.assertIsNone(matches.league_of(block, 0x777))

    def test_league_of_two_leagues_raises(self):
        block = syncfake.blank_block()
        for i in range(38):
            syncfake.put_matchday(block, md_off(i), 0x12, i, [(380 + i, X, Y)])
        for i in range(layout.LEAGUE_MIN_RECORDS):
            syncfake.put_matchday(block, md_off(40 + i), 0x13, i, [(900 + i, X, 0x777)])
        with self.assertRaisesRegex(SyncError, "0x12.*0x13"):
            matches.league_of(block, X)
        self.assertEqual(matches.league_of(block, 0x777), 0x13)      # one league: no error

    def test_club_details_puts_undated_last(self):
        block = syncfake.blank_block()
        syncfake.put_detail(block, 5, 0x59, 0, None, X, Y)                 # undrawn round
        syncfake.put_detail(block, 390, 0x12, 1, D(2026, 9, 5), Y, X)
        syncfake.put_detail(block, 380, 0x12, 0, D(2026, 8, 22), X, Y)
        raw = layout.detail_off(5) + layout.DETAIL_DATE
        self.assertEqual(bytes(block[raw:raw + layout.DATE4_SIZE]), bytes.fromhex("FFFF0000"))
        found = matches.club_details(block, X)
        self.assertEqual([d.number for d in found], [380, 390, 5])
        self.assertIsNone(found[-1].date)

    def test_next_unplayed_returns_undated_only_when_nothing_dated_is_left(self):
        block = syncfake.blank_block()
        syncfake.put_detail(block, 5, 0x59, 0, None, X, Y)
        syncfake.put_detail(block, 390, 0x12, 1, D(2026, 9, 5), Y, X)
        syncfake.put_detail(block, 380, 0x12, 0, D(2026, 8, 22), X, Y, played=True)
        self.assertEqual(matches.next_unplayed(block, X).number, 390)
        syncfake.set_detail_flags(block, 390, layout.FLAGS_PLAYED)
        nxt = matches.next_unplayed(block, X)
        self.assertEqual((nxt.number, nxt.date), (5, None))

    def test_inputs_not_mutated(self):
        block = syncfake.blank_block()
        syncfake.put_matchday(block, md_off(0), 0x12, 0, [(380, X, Y)])
        syncfake.put_detail(block, 380, 0x12, 0, D(2026, 8, 22), X, Y)
        before = bytes(block)
        matches.matchdays(block)
        matches.league_matchdays(block, 0x12)
        matches.detail(block, 380)
        list(matches.details(block))
        matches.club_details(block, X)
        matches.next_unplayed(block, X)
        matches.league_of(block, X)
        self.assertEqual(bytes(block), before)

    def test_short_block_is_rejected(self):
        short = bytes(blockmap.SIZE - 1)
        calls = [
            lambda: matches.matchdays(short),
            lambda: matches.league_matchdays(short, 0x12),
            lambda: matches.detail(short, 380),
            lambda: matches.details(short),
            lambda: matches.club_details(short, X),
            lambda: matches.next_unplayed(short, X),
            lambda: matches.league_of(short, X),
        ]
        for i, call in enumerate(calls):
            with self.subTest(i), self.assertRaises(SyncError):
                call()


class GoldenTest(unittest.TestCase):
    @classmethod
    @golden.needs("birth_slave_diff")
    def setUpClass(cls):
        cls.block = golden.load(golden.case("birth_slave_diff")["master"])
        cls.case = golden.case("birth_slave_diff")

    def test_leagues_and_next_match(self):
        a, b = self.case["a"], self.case["b"]
        self.assertEqual(matches.league_of(self.block, a), 0x12)
        self.assertEqual(matches.league_of(self.block, b), 0x52)
        for comp in (0x12, 0x52):
            days = matches.league_matchdays(self.block, comp)
            self.assertEqual(len(days), 38)
            self.assertTrue(all(len(m.fixtures) == 10 for m in days))
        # the CL qualifier #5740 (comp 0x1402) comes before the first league match
        nxt = matches.next_unplayed(self.block, a)
        self.assertEqual((nxt.date, nxt.number), (D(2026, 8, 19), 5740))
        league = [d for d in matches.club_details(self.block, a)
                  if d.comp == 0x12 and not d.played]
        self.assertEqual((league[0].date, league[0].number), (D(2026, 8, 22), 380))


if __name__ == "__main__":
    unittest.main()
