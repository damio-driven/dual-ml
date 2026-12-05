import datetime
import pathlib
import struct
import unittest
import zlib

from dualml import blockmap
from dualml.sync import SyncError, clubs, layout
from tests import golden, syncfake
from tests.test_sync_turns import real_spike_dir

D = datetime.date
X, Y = 0x001F4023, 0x00500016


def md_off(index):
    return layout.MATCHDAY_OFF + index * layout.MATCHDAY_STRIDE


def set_slot_comp(block, token, slot_rel, comp):
    struct.pack_into("<H", block, layout.club_off(token) + slot_rel, comp)


def table_block():
    """X home 2-1 Y, X home 0-0 Y, Y home 0-3 X, all in comp 0x12."""
    block = syncfake.blank_block()
    syncfake.put_club(block, X, "X")
    syncfake.put_club(block, Y, "Y")
    for i, (home, away, goals) in enumerate([(X, Y, (2, 1)), (X, Y, (0, 0)), (Y, X, (0, 3))]):
        syncfake.put_matchday(block, md_off(i), 0x12, i, [(i + 1, home, away)])
        syncfake.put_detail(block, i + 1, 0x12, i, D(2026, 9, 1 + i), home, away,
                            played=True, goals=goals)
    return block


class SquadTest(unittest.TestCase):
    def test_squad_reads_only_count_entries(self):
        block = syncfake.blank_block()
        syncfake.put_club(block, X, "X")
        syncfake.put_player(block, 5, 77, X)
        syncfake.put_player(block, 6, 78, X)
        syncfake.put_squad(block, X, [(5, 77), (6, 78)])
        # a stale entry past the count must stay invisible
        struct.pack_into("<II", block, layout.club_off(X) + layout.SQUAD_LIST_REL + 2 * 8, 9, 99)
        self.assertEqual(clubs.squad(bytes(block), X), [(5, 77), (6, 78)])

    def test_check_squad_accepts_good_squad(self):
        block = syncfake.blank_block()
        syncfake.put_club(block, X, "X")
        syncfake.put_player(block, 5, 77, X)
        syncfake.put_squad(block, X, [(5, 77)])
        clubs.check_squad(bytes(block), X)

    def test_check_squad_rejects_count_41(self):
        block = syncfake.blank_block()
        syncfake.put_club(block, X, "X")
        syncfake.put_squad(block, X, [])
        block[layout.club_off(X) + layout.SQUAD_COUNT_REL] = 41
        with self.assertRaises(SyncError):
            clubs.check_squad(bytes(block), X)
        with self.assertRaises(SyncError):
            clubs.squad(bytes(block), X)

    def test_check_squad_rejects_slot_past_last_player(self):
        block = syncfake.blank_block()
        syncfake.put_club(block, X, "X")
        syncfake.put_squad(block, X, [(layout.PLAYER_COUNT, 77)])
        with self.assertRaises(SyncError):
            clubs.check_squad(bytes(block), X)

    def test_check_squad_rejects_wrong_id(self):
        block = syncfake.blank_block()
        syncfake.put_club(block, X, "X")
        syncfake.put_player(block, 5, 77, X)
        syncfake.put_squad(block, X, [(5, 78)])
        with self.assertRaises(SyncError):
            clubs.check_squad(bytes(block), X)

    def test_check_squad_rejects_free_entry_within_count(self):
        block = syncfake.blank_block()
        syncfake.put_club(block, X, "X")
        syncfake.put_squad(block, X, [layout.SQUAD_FREE])
        with self.assertRaises(SyncError):
            clubs.check_squad(bytes(block), X)

    def test_short_block_rejected(self):
        with self.assertRaises(SyncError):
            clubs.squad(b"\0" * 100, X)
        with self.assertRaises(SyncError):
            clubs.computed_table(b"\0" * 100, 0x12)

    def test_squad_masks_the_high_word(self):
        # sec 1.3, stage 13 sec 5: the slot is the low u16 of the entry's first u32
        block = syncfake.blank_block()
        syncfake.put_club(block, X, "X")
        syncfake.put_player(block, 22191, 133191, X)
        syncfake.put_squad(block, X, [(0xE6FC56AF, 133191)])
        self.assertEqual(clubs.squad(block, X), [(22191, 133191)])
        clubs.check_squad(block, X)
        self.assertEqual(clubs.squad_words(block, X), [(0xE6FC56AF, 133191)])

    def test_club_player_slots_union_of_both_blocks(self):
        a, b = syncfake.blank_block(), syncfake.blank_block()
        syncfake.put_player(a, 5, 77, X)
        syncfake.put_player(a, 6, 78, Y)
        syncfake.put_player(b, 5, 77, Y)
        syncfake.put_player(b, 9, 79, X)
        self.assertEqual(clubs.club_player_slots(bytes(a), bytes(b), X), [5, 9])


class SquadSourceTest(unittest.TestCase):
    def test_only_clubs_reads_squad_lists(self):
        root = pathlib.Path(__file__).resolve().parent.parent / "dualml"
        found = sorted(p.relative_to(root).as_posix() for p in root.rglob("*.py")
                       if "SQUAD_LIST_REL" in p.read_text(encoding="utf-8"))
        self.assertEqual(found, ["sync/clubs.py", "sync/layout.py"])


class RealSquadTest(unittest.TestCase):
    def test_masked_squad_of_a_real_club(self):
        spike = real_spike_dir()
        if spike is None:
            self.skipTest("spike folder not found")
        block = zlib.decompress((spike / "dumps13" / "U1_undo_pre.bin.z").read_bytes())
        found = clubs.squad(block, Y)
        self.assertEqual(len(found), 32)
        self.assertIn((22191, 133191), found)
        clubs.check_squad(block, Y)
        high = 0
        for token in blockmap.clubs(block):
            base = layout.club_off(token)
            if block[base + layout.SQUAD_COUNT_REL] > layout.SQUAD_MAX:
                continue
            high += sum(1 for word, _ in clubs.squad_words(block, token) if word >> 16)
        self.assertEqual(high, 638)


class RecordWordTest(unittest.TestCase):
    """F-9 (review of F-8, SHOULD-1): the u32 just before a player's record holds his squad
    word, (slot | high word << 16); every squad entry the game writes is that word. The
    high word is one value per career: 0xE6FC (Ciocci's, below) in the Roma career of
    stages 1-19, 21, 22, 0xE656 in stage 20's; no code assumes a value."""

    def test_the_word_before_the_record(self):
        block = syncfake.blank_block()
        struct.pack_into("<I", block, layout.player_off(22191) + layout.PLAYER_SQUAD_WORD_REL, 0xE6FC56AF)
        struct.pack_into("<I", block, layout.player_off(7) + layout.PLAYER_SQUAD_WORD_REL, 7)
        self.assertEqual(layout.PLAYER_SQUAD_WORD_REL, -4)
        self.assertEqual(clubs.record_word(block, 22191), 0xE6FC56AF)
        self.assertEqual(clubs.record_word(block, 7), 7)

    def test_none_when_the_word_does_not_name_its_slot(self):
        block = syncfake.blank_block()
        struct.pack_into("<I", block, layout.player_off(22191) + layout.PLAYER_SQUAD_WORD_REL, 0xE6FC56AE)
        self.assertIsNone(clubs.record_word(block, 22191))
        self.assertIsNone(clubs.record_word(block, 8))            # zero: not slot 8
        struct.pack_into("<I", block, layout.PLAYERS_OFF - 4, 0xE6FC0000)
        self.assertEqual(clubs.record_word(block, 0), 0xE6FC0000)  # slot 0: before PLAYERS_OFF
        struct.pack_into("<I", block, layout.PLAYERS_OFF - 4, 1)
        self.assertIsNone(clubs.record_word(block, 0))
        with self.assertRaises(SyncError):
            clubs.record_word(block, layout.PLAYER_COUNT)
        with self.assertRaises(SyncError):
            clubs.record_word(b"\0" * 100, 5)

    def dump(self, folder, name):
        spike = real_spike_dir()
        path = spike / folder / (name + ".bin.z") if spike else None
        if path is None or not path.is_file():
            self.skipTest("spike dump %s\\%s not available" % (folder, name))
        return zlib.decompress(path.read_bytes())

    def test_every_squad_entry_of_a_real_world_is_its_record_word(self):
        # stage 21, the master at 21/01/2027 (20997 entries, 631 with that career's high word 0xE6FC)
        block = self.dump("dumps21", "m3_2027-01-21")
        n = high = 0
        for token in blockmap.clubs(block):
            if block[layout.club_off(token) + layout.SQUAD_COUNT_REL] > layout.SQUAD_MAX:
                continue
            for word, pid in clubs.squad_words(block, token):
                self.assertEqual(clubs.record_word(block, word & layout.SQUAD_SLOT_MASK), word,
                                 "club 0x%X player %d" % (token, pid))
                n, high = n + 1, high + (word >> 16 != 0)
        self.assertEqual((n, high), (20997, 631))

    def test_the_games_own_move_writes_the_record_word_not_the_old_entry(self):
        # stage 13, the master: Ciocci's entry at Bologna was zeroed by the spike's undo
        # (0x000056AF); the game moved him to Udinese on 10/08/2027 with 0xE6FC56AF
        bologna, udinese, ciocci, slot = 0x002E8015, 0x002F8026, 133191, 22191
        before, after = self.dump("dumps13", "0533_20270809_t"), self.dump("dumps13", "0534_20270810_t")
        self.assertIn((0x56AF, ciocci), clubs.squad_words(before, bologna))
        self.assertEqual(clubs.record_word(before, slot), 0xE6FC56AF)
        self.assertNotIn(ciocci, [p for _, p in clubs.squad_words(after, bologna)])
        self.assertIn((0xE6FC56AF, ciocci), clubs.squad_words(after, udinese))
        self.assertEqual(clubs.record_word(after, slot), 0xE6FC56AF)


class TableTest(unittest.TestCase):
    def test_computed_table_win_draw_away(self):
        table = clubs.computed_table(bytes(table_block()), 0x12)
        self.assertEqual(table[X], clubs.Stat(0x12, 7, 3, 2, 1, 0, 1, 5, 1, 3))
        self.assertEqual(table[Y], clubs.Stat(0x12, 1, 3, 0, 1, 2, 0, 1, 5, 1))
        self.assertEqual(set(table), {X, Y})

    def test_unplayed_match_adds_member_only(self):
        block = table_block()
        syncfake.put_matchday(block, md_off(3), 0x12, 3, [(4, X, Y)])
        syncfake.put_detail(block, 4, 0x12, 3, D(2026, 9, 9), X, Y)
        table = clubs.computed_table(bytes(block), 0x12)
        self.assertEqual(table[X].played, 3)

    def test_missing_detail_raises(self):
        block = table_block()
        syncfake.put_matchday(block, md_off(3), 0x12, 3, [(99, X, Y)])
        with self.assertRaises(SyncError):
            clubs.computed_table(bytes(block), 0x12)

    def test_detail_of_other_clubs_or_competition_raises(self):
        for name, edit in (
                ("other home", lambda b: struct.pack_into("<I", b, layout.detail_off(2) + layout.DETAIL_HOME, 0x00100005)),
                ("swapped sides", lambda b: struct.pack_into("<II", b, layout.detail_off(2) + layout.DETAIL_HOME, Y, X)),
                ("other competition", lambda b: struct.pack_into("<H", b, layout.detail_off(2) + layout.DETAIL_COMP, 0x13))):
            with self.subTest(name):
                block = table_block()
                edit(block)
                with self.assertRaisesRegex(SyncError, "match 2 "):
                    clubs.computed_table(bytes(block), 0x12)
                set_slot_comp(block, X, layout.STAT_SLOTS_REL[0], 0x12)
                set_slot_comp(block, Y, layout.STAT_SLOTS_REL[0], 0x12)
                before = bytes(block)
                with self.assertRaises(SyncError):
                    clubs.apply_table(block, 0x12)
                self.assertEqual(bytes(block), before)

    def test_apply_table_writes_only_matching_slot(self):
        block = table_block()
        for t in (X, Y):
            set_slot_comp(block, t, layout.STAT_SLOTS_REL[0], 0x12)
            set_slot_comp(block, t, layout.STAT_SLOTS_REL[1], 0x59)
        cup = [bytes(block[layout.club_off(t) + layout.STAT_SLOTS_REL[1]:][:layout.STAT_SLOT_SIZE])
               for t in (X, Y)]
        original = bytes(block)
        clubs.apply_table(block, 0x12)
        for t, c in zip((X, Y), cup):
            off = layout.club_off(t) + layout.STAT_SLOTS_REL[1]
            self.assertEqual(bytes(block[off:off + layout.STAT_SLOT_SIZE]), c)
        self.assertEqual(clubs.read_stat(bytes(block), X, 0x12),
                         clubs.computed_table(original, 0x12)[X])
        self.assertEqual(clubs.read_stat(bytes(block), Y, 0x12).points, 1)
        self.assertEqual(clubs.stat_slot_off(bytes(block), X, 0x12),
                         layout.club_off(X) + layout.STAT_SLOTS_REL[0])
        self.assertIsNone(clubs.read_stat(bytes(block), X, 0x77))

    def test_apply_table_without_slot_raises_and_writes_nothing(self):
        block = table_block()
        set_slot_comp(block, X, layout.STAT_SLOTS_REL[0], 0x12)
        before = bytes(block)
        with self.assertRaises(SyncError):
            clubs.apply_table(block, 0x12)
        self.assertEqual(bytes(block), before)


@golden.needs("return_league_diff_r3")
class GoldenTableTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.block = golden.load(golden.case("return_league_diff_r3")["written"])

    def check(self, comp):
        table = clubs.computed_table(self.block, comp)
        self.assertGreater(len(table), 0)
        bad = [hex(t) for t, s in table.items() if clubs.read_stat(self.block, t, comp) != s]
        self.assertEqual(bad, [], "clubs with stored != computed in 0x%x" % comp)

    def test_stored_equals_computed_0x52(self):
        self.check(0x52)

    def test_stored_equals_computed_0x12(self):
        self.check(0x12)
