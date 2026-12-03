import datetime
import struct
import unittest
import zlib

from dualml import blockmap
from dualml.sync import SyncError, bmatches, clubs, layout, overlay
from tests import golden, syncfake
from tests.test_sync_turns import real_spike_dir

D = datetime.date
A, B = 0x001F4023, 0x00500016          # club indexes 35 and 22
C = 0x00100005                         # a third club, index 5
DAYCAL_RANGE = (layout.DAYCAL_OFF, layout.DAYCAL_OFF + layout.DAYCAL_COUNT * layout.DAYCAL_ENTRY)


def pair():
    """(master, slave): same clubs A, B and C; user A in the master, B in the slave."""
    blocks = []
    for user in (A, B):
        block = syncfake.blank_block()
        for token, name in ((A, "A"), (B, "B"), (C, "C")):
            syncfake.put_club(block, token, name)
        syncfake.set_user(block, user)
        blocks.append(block)
    return blocks[0], blocks[1]


def fill(block, lo, hi, value):
    block[lo:hi] = bytes([value]) * (hi - lo)


def marker_ranges(token):
    return [(layout.club_off(token) + lo, layout.club_off(token) + hi)
            for lo, hi in layout.USER_MARKERS_REL]


def daycal_entry(block, index):
    off = layout.DAYCAL_OFF + index * layout.DAYCAL_ENTRY
    return bytes(block[off:off + layout.DAYCAL_ENTRY])


def set_daycal_entry(block, index, raw):
    off = layout.DAYCAL_OFF + index * layout.DAYCAL_ENTRY
    block[off:off + layout.DAYCAL_ENTRY] = raw


def empty_daycal(block):
    for k in range(layout.DAYCAL_COUNT):
        set_daycal_entry(block, k, layout.DAYCAL_EMPTY)


def day_index(date):
    return (date - D(date.year, 1, 1)).days


def match_entry(number, comp, round, club, leg=2):
    """A day-calendar match entry; `leg` 2 = single match, 0 / 1 = first / second leg."""
    return struct.pack(layout.DAYCAL_ENTRY_FORMAT, number, comp, round, leg, club)


def put_agenda(block, index, kind, date, number, comp, opponent):
    off = layout.AGENDA_OFF + index * layout.AGENDA_ENTRY
    block[off:off + layout.AGENDA_ENTRY] = bytes(layout.AGENDA_ENTRY)
    struct.pack_into("<I", block, off + layout.AGENDA_KIND, kind)
    struct.pack_into("<HBB", block, off + layout.AGENDA_DATE, date.year, date.month, date.day)
    struct.pack_into("<I", block, off + layout.AGENDA_NUMBER, number)
    struct.pack_into("<I", block, off + layout.AGENDA_COMP, comp)
    struct.pack_into("<I", block, off + layout.AGENDA_OPPONENT, opponent)


def agenda(block, index):
    off = layout.AGENDA_OFF + index * layout.AGENDA_ENTRY
    return (struct.unpack_from("<I", block, off + layout.AGENDA_NUMBER)[0],
            struct.unpack_from("<I", block, off + layout.AGENDA_OPPONENT)[0])


class CheckPairTest(unittest.TestCase):
    def test_check_pair_accepts_a_good_pair(self):
        master, slave = pair()
        overlay.check_pair(bytes(master), bytes(slave), A, B)

    def test_check_pair_rejects_template_block(self):
        master, slave = pair()
        struct.pack_into("<I", slave, layout.USER_CLUB_OFF, 0xFFFFFFFF)
        self.assertTrue(blockmap.is_unloaded(bytes(slave)))
        with self.assertRaises(SyncError):
            overlay.check_pair(bytes(master), bytes(slave), A, B)
        with self.assertRaises(SyncError):
            overlay.check_pair(bytes(slave), bytes(master), A, B)

    def test_check_pair_rejects_swapped_roles(self):
        master, slave = pair()
        with self.assertRaises(SyncError):
            overlay.check_pair(bytes(master), bytes(slave), B, A)
        with self.assertRaises(SyncError):
            overlay.check_pair(bytes(slave), bytes(master), A, B)

    def test_check_pair_rejects_same_club(self):
        master, slave = pair()
        syncfake.set_user(slave, A)
        with self.assertRaises(SyncError):
            overlay.check_pair(bytes(master), bytes(slave), A, A)

    def test_check_pair_rejects_short_block(self):
        master, slave = pair()
        with self.assertRaises(SyncError):
            overlay.check_pair(bytes(master[:-1]), bytes(slave), A, B)
        with self.assertRaises(SyncError):
            overlay.check_pair(bytes(master), bytes(slave) + b"\0", A, B)
        with self.assertRaises(SyncError):
            overlay.start_from_master(bytes(master), bytes(slave[:-1]), A, B)

    def test_check_pair_rejects_club_missing_in_one_block(self):
        slave, master = pair()            # master user B (index 22), slave user A (index 35)
        overlay.check_pair(bytes(master), bytes(slave), B, A)
        struct.pack_into("<I", master, layout.CLUBS_OFF + 30 * layout.CLUB_STRIDE, 0)
        self.assertTrue(blockmap.is_consistent(bytes(master)))   # clubs() now ends at index 29
        with self.assertRaises(SyncError):
            overlay.check_pair(bytes(master), bytes(slave), B, A)


class StartFromMasterTest(unittest.TestCase):
    def test_start_from_master_keeps_tail_formation_pointer_markers(self):
        master, slave = pair()
        overlay_ranges = [layout.TAIL, layout.FORMATION] + marker_ranges(A) + marker_ranges(B)
        player = (layout.player_off(5), layout.player_off(6))
        head4 = (layout.DATE_UNIT[0], layout.TAIL[0])
        self.assertEqual(head4, (0x1642A2C, 0x1642A30))
        for lo, hi in overlay_ranges + [player, head4]:
            fill(master, lo, hi, 0x11)
        for lo, hi in overlay_ranges + [player, head4]:
            fill(slave, lo, hi, 0x22)
        # the date and the user token lie inside the tail: keep both blocks loadable
        for block, user in ((master, A), (slave, B)):
            syncfake.set_date(block, D(2026, 8, 1))
            struct.pack_into("<I", block, layout.USER_CLUB_OFF, user)
        out = overlay.start_from_master(bytes(master), bytes(slave), A, B)
        self.assertIsInstance(out, bytearray)
        expected = bytearray(master)
        for lo, hi in overlay_ranges:
            expected[lo:hi] = slave[lo:hi]
        self.assertEqual(out, expected)
        for lo, hi in [layout.FORMATION] + marker_ranges(A) + marker_ranges(B):
            self.assertEqual(bytes(out[lo:hi]), b"\x22" * (hi - lo))
        self.assertEqual(bytes(out[layout.DAYCAL_OFF:layout.TAIL[1]]),
                         b"\x22" * (layout.TAIL[1] - layout.DAYCAL_OFF))
        self.assertEqual(bytes(out[player[0]:player[1]]), b"\x11" * (player[1] - player[0]))
        self.assertEqual(bytes(out[head4[0]:head4[1]]), b"\x11" * 4)
        self.assertEqual(blockmap.user_club_token(out), B)

    def test_pointer_is_the_slaves(self):
        master, slave = pair()
        master[layout.POINTER[0]:layout.POINTER[1]] = bytes.fromhex("1111111111110000")
        slave[layout.POINTER[0]:layout.POINTER[1]] = bytes.fromhex("2222222222220000")
        out = overlay.start_from_master(bytes(master), bytes(slave), A, B)
        self.assertEqual(bytes(out[layout.POINTER[0]:layout.POINTER[1]]),
                         bytes(slave[layout.POINTER[0]:layout.POINTER[1]]))

    def test_start_from_master_does_not_mutate_inputs(self):
        master, slave = pair()
        fill(slave, *layout.FORMATION, 0x22)
        m0, s0 = bytes(master), bytes(slave)
        overlay.start_from_master(master, slave, A, B)
        self.assertEqual((bytes(master), bytes(slave)), (m0, s0))

    def test_start_from_master_rejects_bad_pair(self):
        master, slave = pair()
        with self.assertRaises(SyncError):
            overlay.start_from_master(bytes(master), bytes(slave), B, A)


class CopyDateTest(unittest.TestCase):
    def test_copy_date_takes_the_date_unit_from_the_master(self):
        master, slave = pair()
        fill(master, *layout.DATE_UNIT, 0x11)
        syncfake.set_date(master, D(2026, 9, 22))
        out = bytearray(slave)
        overlay.copy_date(out, bytes(master))
        lo, hi = layout.DATE_UNIT
        self.assertEqual(bytes(out[lo:hi]), bytes(master[lo:hi]))
        self.assertEqual(blockmap.current_date(out), D(2026, 9, 22))
        out[lo:hi] = slave[lo:hi]
        self.assertEqual(out, slave)

    def test_copy_date_rejects_short_block(self):
        master, slave = pair()
        out = bytearray(slave)
        with self.assertRaises(SyncError):
            overlay.copy_date(out, bytes(master[:-1]))
        self.assertEqual(out, slave)


class KeepClubPlayersTest(unittest.TestCase):
    def test_keep_club_players_copies_players_of_either_world(self):
        out, source = pair()
        other = bytearray(out)
        # slot 5: at B in the source only; slot 6: at B in the other block only
        syncfake.put_player(source, 5, 77, B)
        syncfake.put_player(other, 5, 77, C)
        syncfake.put_player(out, 5, 77, C)
        syncfake.put_player(source, 6, 78, C)
        syncfake.put_player(other, 6, 78, B)
        syncfake.put_player(out, 6, 78, B)
        last = layout.PLAYER_STRIDE - 1
        source[layout.player_off(5) + last] = 0x5A     # a byte only the source holds (player 6's)
        source[layout.player_off(6) + last] = 0x6A     # player 7's (record boundary, stage 11)
        source[layout.player_off(4) + last] = 0x4A     # player 5's own, in the stride before
        syncfake.put_squad(source, B, [(5, 77)])
        syncfake.put_squad(out, B, [(6, 78)])
        source[layout.club_off(B) + layout.SQUAD_PARTS_REL[1][0]] = 0x44   # second squad part
        src0 = bytes(source)
        slots = overlay.keep_club_players(out, src0, bytes(other), B, allow_moves=True)
        self.assertEqual(slots, [5, 6])
        # stage 11: the copy unit is the bytes each player owns, P(s)-0x2D .. P(s)+0x14E,
        # not the stride P(s) .. P(s)+0x17B (that unit took player s+1's abilities)
        for slot in (5, 6):
            lo, hi = layout.player_own_range(slot)
            self.assertEqual(bytes(out[lo:hi]), src0[lo:hi])
        self.assertEqual(out[layout.player_off(4) + last], 0x4A)
        self.assertEqual(out[layout.player_off(5) + last], 0x5A)
        self.assertEqual(out[layout.player_off(6) + last], 0)          # player 7 is not B's
        base = layout.club_off(B)
        for lo, hi in layout.SQUAD_PARTS_REL:
            self.assertEqual(bytes(out[base + lo:base + hi]), src0[base + lo:base + hi])
        self.assertEqual(bytes(source), src0)

    def boundary_pair(self, b_slots, around):
        """(out, source): the strides of `around` filled with 0x11 in `out` and 0x22 in
        `source`, a player in each (club B for `b_slots`, else C); B's squad = `b_slots`."""
        out, source = pair()
        for block, value in ((out, 0x11), (source, 0x22)):
            for s in around:
                fill(block, layout.player_off(s), layout.player_off(s + 1), value)
                syncfake.put_player(block, s, 100 + s, B if s in b_slots else C)
            syncfake.put_squad(block, B, [(s, 100 + s) for s in sorted(b_slots)])
        return out, source

    def assert_only_changed(self, out, out0, ranges):
        allowed = list(ranges) + [(layout.club_off(B) + lo, layout.club_off(B) + hi)
                                  for lo, hi in layout.SQUAD_PARTS_REL]
        for lo, hi in syncfake.diff_ranges(bytes(out), out0):
            self.assertTrue(any(a <= lo and hi <= b for a, b in allowed), hex(lo))

    def test_keep_club_players_takes_his_own_bytes_not_the_next_players(self):
        # stage 11 sec 5.3: a club-B player at slot 10 between two players of another club
        out, source = self.boundary_pair({10}, range(9, 12))
        out0, src0 = bytes(out), bytes(source)
        self.assertEqual(overlay.keep_club_players(out, src0, src0, B), [10])
        p9, p10, p11 = (layout.player_off(s) for s in (9, 10, 11))
        nxt = layout.PLAYER_NEXT_REL
        # the slave's P(s-1)+0x14F..+0x17B (his abilities and age) and P(s)..P(s)+0x14E
        self.assertEqual(bytes(out[p9 + nxt:p10]), src0[p9 + nxt:p10])
        self.assertEqual(bytes(out[p10:p10 + nxt]), src0[p10:p10 + nxt])
        # the master's P(s)+0x14F..+0x17B (player s+1's abilities) and P(s-1)..P(s-1)+0x14E
        self.assertEqual(bytes(out[p10 + nxt:p11]), out0[p10 + nxt:p11])
        self.assertEqual(bytes(out[p9:p9 + nxt]), out0[p9:p9 + nxt])
        self.assert_only_changed(out, out0, [(p9 + nxt, p10 + nxt)])

    def test_keep_club_players_two_adjacent_slots(self):
        out, source = self.boundary_pair({10, 11}, range(9, 13))
        out0, src0 = bytes(out), bytes(source)
        overlay.keep_club_players(out, src0, src0, B)
        p9, p10, p11, p12 = (layout.player_off(s) for s in (9, 10, 11, 12))
        nxt = layout.PLAYER_NEXT_REL
        self.assertEqual(clubs.player_ranges(B, [10, 11])[:2], [(p9 + nxt, p10 + nxt), (p10 + nxt, p11 + nxt)])
        self.assertEqual(bytes(out[p9 + nxt:p11 + nxt]), src0[p9 + nxt:p11 + nxt])
        self.assertEqual(bytes(out[p11 + nxt:p12]), out0[p11 + nxt:p12])     # player 12's
        self.assertEqual(bytes(out[p9:p9 + nxt]), out0[p9:p9 + nxt])
        self.assert_only_changed(out, out0, [(p9 + nxt, p11 + nxt)])

    def test_keep_club_players_first_and_last_slot(self):
        last = layout.PLAYER_COUNT - 1
        out, source = self.boundary_pair({0, last}, (0, 1, last - 1, last))
        fill(source, 0, layout.PLAYERS_OFF, 0x22)               # before the record area
        out0, src0 = bytes(out), bytes(source)
        self.assertEqual(overlay.keep_club_players(out, src0, src0, B), [0, last])
        nxt = layout.PLAYER_NEXT_REL
        p0, p1, pl, end = (layout.player_off(s) for s in (0, 1, last, layout.PLAYER_COUNT))
        # slot 0: nothing below PLAYERS_OFF is taken; its own stride up to +0x14E
        self.assertEqual(bytes(out[:layout.PLAYERS_OFF]), out0[:layout.PLAYERS_OFF])
        self.assertEqual(bytes(out[p0:p0 + nxt]), src0[p0:p0 + nxt])
        self.assertEqual(bytes(out[p0 + nxt:p1]), out0[p0 + nxt:p1])
        # last slot: his bytes in the stride before; the tail of his stride is no player's
        self.assertEqual(bytes(out[pl - layout.PLAYER_NEXT_SIZE:pl + nxt]),
                         src0[pl - layout.PLAYER_NEXT_SIZE:pl + nxt])
        self.assertEqual(bytes(out[pl + nxt:end]), out0[pl + nxt:end])
        self.assert_only_changed(out, out0, [(p0, p0 + nxt), (pl - layout.PLAYER_NEXT_SIZE, pl + nxt)])

    def test_keep_club_players_refuses_a_player_whose_club_differs(self):
        for source_club, out_club in ((B, C), (C, B)):
            with self.subTest(source=source_club, out=out_club):
                out, source = pair()
                syncfake.put_player(source, 4, 76, B)          # same club in both: fine
                syncfake.put_player(out, 4, 76, B)
                syncfake.put_player(source, 5, 77, source_club)
                syncfake.put_player(out, 5, 77, out_club)
                syncfake.put_squad(source, B, [(4, 76)])
                before = bytes(out)
                pattern = "slot 5 .*player 77.*0x%X.*0x%X" % (source_club, out_club)
                with self.assertRaisesRegex(SyncError, pattern):
                    overlay.keep_club_players(out, bytes(source), bytes(out), B)
                self.assertEqual(bytes(out), before)

    def test_keep_club_players_leaves_markers_and_stat_slots(self):
        out, source = pair()
        base = layout.club_off(B)
        fill(source, base + layout.SQUAD_LIST_REL, base + layout.SQUAD_COUNT_REL + 1, 0x33)
        syncfake.put_squad(source, B, [])
        out0 = bytes(out)
        overlay.keep_club_players(out, bytes(source), bytes(source), B)
        for lo, hi in marker_ranges(B) + [(base + r, base + r + layout.STAT_SLOT_SIZE)
                                          for r in layout.STAT_SLOTS_REL]:
            self.assertEqual(bytes(out[lo:hi]), out0[lo:hi])

    def test_keep_club_players_rejects_id_mismatch(self):
        out, source = pair()
        syncfake.put_player(source, 5, 77, B)
        syncfake.put_player(out, 5, 99, B)
        syncfake.put_squad(source, B, [(5, 77)])
        before = bytes(out)
        with self.assertRaises(SyncError):
            overlay.keep_club_players(out, bytes(source), bytes(source), B)
        self.assertEqual(bytes(out), before)

    def test_keep_club_players_rejects_bad_squad_and_writes_nothing(self):
        out, source = pair()
        syncfake.put_player(source, 5, 77, B)
        syncfake.put_player(out, 5, 77, B)
        syncfake.put_squad(source, B, [(5, 77), (6, 78)])   # slot 6 holds no player 78
        before = bytes(out)
        with self.assertRaises(SyncError):
            overlay.keep_club_players(out, bytes(source), bytes(source), B)
        self.assertEqual(bytes(out), before)

    def test_keep_club_players_rejects_count_above_40(self):
        out, source = pair()
        syncfake.put_squad(source, B, [])
        source[layout.club_off(B) + layout.SQUAD_COUNT_REL] = 41
        before = bytes(out)
        with self.assertRaises(SyncError):
            overlay.keep_club_players(out, bytes(source), bytes(source), B)
        self.assertEqual(bytes(out), before)

    def test_keep_club_players_rejects_short_block(self):
        out, source = pair()
        with self.assertRaises(SyncError):
            overlay.keep_club_players(out, bytes(source[:-1]), bytes(source), B)
        with self.assertRaises(SyncError):
            overlay.keep_club_players(bytearray(out[:-1]), bytes(source), bytes(source), B)


class RecordClassesTest(unittest.TestCase):
    """Club-B record comparisons by change class (sec 2.1) and the club digest."""

    def records(self):
        x, _ = pair()
        for slot, pid in ((5, 77), (6, 78), (7, 79)):
            syncfake.put_player(x, slot, pid, B)
        syncfake.put_squad(x, B, [(5, 77), (6, 78), (7, 79)])
        return x

    def test_club_record_differences_ignores_ranges_and_masks(self):
        x = self.records()
        slots = [5, 6, 7]
        y = bytearray(x)
        y[layout.player_off(5) + 0x116] ^= 0x10                 # condition: a daily byte
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(y), slots, ()), [5])
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(y), slots, layout.PLAYER_DAILY), [])
        y = bytearray(x)
        y[layout.player_off(6) + 0x10C] ^= 0x40                 # one appearance: bit 6 of +0x10C
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(y), slots, layout.PLAYER_TIME), [6])
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(y), slots, layout.PLAYER_TIME,
                                                         layout.PLAYER_TIME_MASKS), [])
        y[layout.player_off(6) + 0x10C] ^= 0x10                 # a flag bit (0-5) of +0x10C: class c
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(y), slots, layout.PLAYER_TIME,
                                                         layout.PLAYER_TIME_MASKS), [6])
        y = bytearray(x)
        y[layout.player_off(7) + 0x108] ^= 1                    # contract end: class c
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(y), slots, layout.PLAYER_TIME,
                                                         layout.PLAYER_TIME_MASKS), [7])
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(y), [5, 6], layout.PLAYER_TIME), [])
        with self.assertRaises(SyncError):
            overlay.club_record_differences(bytes(x), bytes(y[:-1]), slots, ())

    def test_comparison_and_digest_see_his_own_abilities_not_the_next_players(self):
        # stage 11: player s's abilities are P(s-1)+0x14F..; P(s)+0x14F.. are player s+1's
        x = self.records()                                      # B at 5, 6, 7; 4 and 8 are not
        slots = [5, 6, 7]
        digest = overlay.club_digest(bytes(x), B)
        own = bytearray(x)
        own[layout.player_off(4) + 0x150] ^= 1                  # player 5's abilities
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(own), slots, ()), [5])
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(own), slots, layout.PLAYER_DAILY), [5])
        # record offset +0x150 of PLAYER_TIME (abilities) is his own byte in the stride before
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(own), slots, layout.PLAYER_TIME), [])
        self.assertNotEqual(overlay.club_digest(bytes(own), B), digest)
        mid = bytearray(x)
        mid[layout.player_off(5) + 0x150] ^= 1                  # player 6's
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(mid), slots, ()), [6])
        nxt = bytearray(x)
        nxt[layout.player_off(7) + 0x150] ^= 1                  # player 8's, not a B player
        nxt[layout.player_off(7) + 0x17B] ^= 1
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(nxt), slots, ()), [])
        self.assertEqual(overlay.club_digest(bytes(nxt), B), digest)
        kept = bytearray(x)
        kept[layout.player_off(4) + 0x17A] ^= 1                 # record +0x17A of player 5: class a/c
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(kept), slots, layout.PLAYER_TIME,
                                                         layout.PLAYER_TIME_MASKS), [5])

    def test_comparison_and_digest_of_slot_0(self):
        x, _ = pair()
        syncfake.put_player(x, 0, 1, B)
        digest = overlay.club_digest(bytes(x), B)
        y = bytearray(x)
        y[layout.PLAYERS_OFF - 1] ^= 1                          # before the record area: no player's
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(y), [0], ()), [])
        self.assertEqual(overlay.club_digest(bytes(y), B), digest)
        y[layout.player_off(0) + 0x116] ^= 1                    # a daily byte of his own
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(y), [0], ()), [0])
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(y), [0], layout.PLAYER_DAILY), [])
        y[layout.player_off(0) + 0x108] ^= 1                    # contract end: class c
        self.assertEqual(overlay.club_record_differences(bytes(x), bytes(y), [0], layout.PLAYER_TIME,
                                                         layout.PLAYER_TIME_MASKS), [0])
        self.assertNotEqual(overlay.club_digest(bytes(y), B), digest)

    def test_squad_parts_differ(self):
        x = self.records()
        y = bytearray(x)
        self.assertFalse(overlay.squad_parts_differ(bytes(x), bytes(y), B))
        y[layout.club_off(B) + layout.USER_MARKERS_REL[0][0]] ^= 1     # user markers are not squad parts
        self.assertFalse(overlay.squad_parts_differ(bytes(x), bytes(y), B))
        for lo, hi in layout.SQUAD_PARTS_REL:
            with self.subTest(part=hex(lo)):
                z = bytearray(x)
                z[layout.club_off(B) + hi - 1] ^= 1
                self.assertTrue(overlay.squad_parts_differ(bytes(x), bytes(z), B))
                self.assertFalse(overlay.squad_parts_differ(bytes(x), bytes(z), A))

    def test_club_digest_changes_with_a_contract_and_a_shirt_number_not_with_0x113(self):
        x = self.records()
        digest = overlay.club_digest(bytes(x), B)
        self.assertRegex(digest, "^[0-9a-f]{64}$")
        self.assertEqual(overlay.club_digest(bytearray(x), B), digest)
        y = bytearray(x)
        y[layout.player_off(6) + layout.PLAYER_FLAGS_REL] ^= 0xC0        # volatile at load
        self.assertEqual(overlay.club_digest(bytes(y), B), digest)
        y[layout.player_off(8) + 0x108] ^= 1                             # a player of another club
        self.assertEqual(overlay.club_digest(bytes(y), B), digest)
        contract = bytearray(x)
        contract[layout.player_off(6) + 0x108] ^= 1
        shirt = bytearray(x)
        shirt[layout.club_off(B) + 0x29A] = 7
        moved = bytearray(x)
        syncfake.put_player(moved, 7, 79, C)                              # one player fewer at B
        digests = {overlay.club_digest(bytes(b), B) for b in (contract, shirt, moved)}
        self.assertEqual(len(digests), 3)
        self.assertNotIn(digest, digests)
        self.assertNotEqual(overlay.club_digest(bytes(x), A), digest)
        with self.assertRaises(SyncError):
            overlay.club_digest(bytes(x[:-1]), B)


class GoldenRecordClassesTest(unittest.TestCase):
    """Club B's records in the master's world and in the slave (golden loops)."""

    def differences(self, case_id, ignore, masks=(), stage11=True):
        """`stage11`: the master as the stage-11 unit leaves B (`golden.stage11_loop`: a
        same-date golden master lacks the abilities of a B player whose slot s-1 is not B)."""
        c = golden.case(case_id)
        slave = golden.load(c["live_before"])
        master = golden.stage11_loop(case_id, "master") if stage11 else golden.load(c["master"])
        world = bmatches.master_world(master, slave, c["a"], c["b"])[0]
        slots = clubs.club_player_slots(slave, world, c["b"])
        self.assertGreater(len(slots), 0)
        return overlay.club_record_differences(world, slave, slots, ignore, masks)

    @golden.needs("loop_same_date_diff_r3")
    def test_same_date_diff_league_differs_only_in_daily_bytes(self):
        self.assertEqual(self.differences("loop_same_date_diff_r3", layout.PLAYER_DAILY), [])
        # without the daily bytes left out: the 11 records of the loop's `b_records_differ`
        volatile = ((layout.PLAYER_FLAGS_REL, layout.PLAYER_FLAGS_REL + 1),)
        self.assertEqual(len(self.differences("loop_same_date_diff_r3", volatile)), 11)
        # stage 11: the golden master (whole-stride return) lacks player 9808's abilities
        self.assertEqual(self.differences("loop_same_date_diff_r3", layout.PLAYER_DAILY, stage11=False), [9808])

    @golden.needs("loop_same_date_same")
    def test_same_date_same_league_differs_only_in_daily_bytes(self):
        self.assertEqual(self.differences("loop_same_date_same", layout.PLAYER_DAILY), [])
        self.assertEqual(self.differences("loop_same_date_same", layout.PLAYER_DAILY, stage11=False), [728])

    @golden.needs("loop_jump_clash")
    def test_jump_clash_differs_only_in_time_bytes(self):
        self.assertEqual(self.differences("loop_jump_clash", layout.PLAYER_TIME, layout.PLAYER_TIME_MASKS), [])

    @golden.needs("loop_jump_keep_b")
    def test_jump_keep_b_differs_in_six_records(self):
        found = self.differences("loop_jump_keep_b", layout.PLAYER_TIME, layout.PLAYER_TIME_MASKS)
        # stage 11: 6, was 5 — record byte +0x16E of player 737 lies in stride 736; the old
        # unit counted it for 736, which differed in other bytes as well
        self.assertEqual(found, [736, 737, 740, 747, 748, 754])


class RealStage11ReturnTest(unittest.TestCase):
    """Club-B return on the stage-11 dumps (sec 5.4), skipped without the spike folder
    (`DUALML_SPIKE` or its place under the repo root): master `M7_clubb_pre` (Roma,
    21/11, before the return), slave `0096` (Benevento, 21/11). `M8_bfix_written` is
    the spike's `clubb` + `bfix` result, seen on screen with França equal in both worlds."""

    NAMES = ("M7_clubb_pre.bin.z", "0096_20261121_m.bin.z", "M8_bfix_written.bin.z")
    B = 0x0422013B                         # Benevento
    FRANCA, SLOT = 151794, 1184

    @classmethod
    def setUpClass(cls):
        spike = real_spike_dir()
        paths = [spike / "dumps11" / n for n in cls.NAMES] if spike else []
        if not paths or not all(p.is_file() for p in paths):
            raise unittest.SkipTest("stage-11 dumps not available")
        cls.master, cls.slave, cls.fixed = (zlib.decompress(p.read_bytes()) for p in paths)

    def test_franca_gets_his_own_abilities_and_the_block_is_the_fixed_one(self):
        out = bytearray(self.master)
        slots = overlay.keep_club_players(out, self.slave, self.master, self.B)
        self.assertIn(self.SLOT, slots)
        self.assertEqual(clubs.player_id(out, self.SLOT), self.FRANCA)
        own = slice(layout.player_off(self.SLOT - 1) + layout.PLAYER_NEXT_REL, layout.player_off(self.SLOT))
        self.assertNotEqual(self.master[own], self.slave[own])      # he grew in B (1681 -> 1689)
        self.assertEqual(bytes(out[own]), self.slave[own])
        self.assertEqual(bytes(out), self.fixed)


class RebuildDaycalTest(unittest.TestCase):
    def block(self):
        _, slave = pair()
        empty_daycal(slave)
        syncfake.set_date(slave, D(2026, 8, 1))
        return slave

    def test_rebuild_daycal_empty_entry_bytes(self):
        block = self.block()
        syncfake.put_detail(block, 380, 0x12, 3, D(2026, 9, 20), B, C)
        syncfake.put_detail(block, 381, 0x12, 4, D(2027, 2, 1), C, B, played=True)
        syncfake.put_detail(block, 382, 0x12, 5, D(2028, 3, 1), B, C)      # year Y + 2: ignored
        syncfake.put_detail(block, 383, 0x12, 6, D(2025, 3, 1), B, C)      # year Y - 1: ignored
        syncfake.put_detail(block, 384, 0x12, 7, D(2026, 10, 1), A, C)     # not B
        set_daycal_entry(block, 10, match_entry(999, 0x12, 1, B))          # stale match entry
        changed = overlay.rebuild_daycal(block, B)
        self.assertEqual(changed, 3)
        self.assertEqual(daycal_entry(block, day_index(D(2026, 9, 20))),
                         bytes.fromhex("7c01" "1200" "03000000" "02000000") + struct.pack("<I", B))
        self.assertEqual(daycal_entry(block, day_index(D(2027, 2, 1))), match_entry(381, 0x12, 4, B))
        self.assertEqual(daycal_entry(block, 10), layout.DAYCAL_EMPTY)
        built = {day_index(D(2026, 9, 20)), day_index(D(2027, 2, 1))}
        for k in range(layout.DAYCAL_COUNT):
            if k not in built:
                self.assertEqual(daycal_entry(block, k), layout.DAYCAL_EMPTY, k)

    def test_rebuild_daycal_keeps_undrawn_placeholders(self):
        block = self.block()
        placeholder = struct.pack(layout.DAYCAL_ENTRY_FORMAT, 0xFFFF, 0x59, 46, 2, B)
        set_daycal_entry(block, 100, placeholder)
        set_daycal_entry(block, 200, placeholder)
        syncfake.put_detail(block, 5428, 0x59, 46, D(2026, 1, 1) + datetime.timedelta(days=200), B, C)
        changed = overlay.rebuild_daycal(block, B)
        self.assertEqual(changed, 1)
        self.assertEqual(daycal_entry(block, 100), placeholder)
        self.assertEqual(daycal_entry(block, 200), match_entry(5428, 0x59, 46, B))

    def test_rebuild_daycal_later_date_wins_same_index(self):
        block = self.block()
        syncfake.put_detail(block, 5430, 0x59, 3, D(2026, 10, 4), B, C)
        syncfake.put_detail(block, 5429, 0x59, 4, D(2026, 10, 4), C, B)
        overlay.rebuild_daycal(block, B)
        # same date: the higher number is later in (date, number) order
        self.assertEqual(daycal_entry(block, day_index(D(2026, 10, 4))), match_entry(5430, 0x59, 3, B))

    def test_rebuild_daycal_returns_zero_when_nothing_changes(self):
        block = self.block()
        syncfake.put_detail(block, 380, 0x12, 3, D(2026, 9, 20), B, C)
        overlay.rebuild_daycal(block, B)
        before = bytes(block)
        self.assertEqual(overlay.rebuild_daycal(block, B), 0)
        self.assertEqual(bytes(block), before)

    def test_rebuild_daycal_never_writes_index_365(self):
        block = self.block()
        # season 2028-29 (not reached on the game): 31/12/2028 is real day 365 and
        # index 364 of the non-leap layout seen in 2027-28
        syncfake.set_date(block, D(2028, 8, 1))
        off = layout.DAYCAL_OFF + 365 * layout.DAYCAL_ENTRY
        block[off:off + layout.DAYCAL_ENTRY] = bytes(range(0x30, 0x40))   # the bytes after the table
        syncfake.put_detail(block, 380, 0x12, 3, D(2028, 12, 31), B, C)
        before = bytes(block)
        self.assertEqual(day_index(D(2028, 12, 31)), 365)
        overlay.rebuild_daycal(block, B)
        self.assertEqual(daycal_entry(block, 364), match_entry(380, 0x12, 3, B))
        self.assertEqual(bytes(block[off:off + layout.DAYCAL_ENTRY]), before[off:off + layout.DAYCAL_ENTRY])
        self.assertEqual(bytes(block[off:]), before[off:])

    def test_rebuild_daycal_rejects_other_club_and_template(self):
        block = self.block()
        before = bytes(block)
        with self.assertRaises(SyncError):
            overlay.rebuild_daycal(block, A)
        struct.pack_into("<I", block, layout.USER_CLUB_OFF, 0xFFFFFFFF)
        with self.assertRaises(SyncError):
            overlay.rebuild_daycal(block, 0xFFFFFFFF)
        with self.assertRaises(SyncError):
            overlay.rebuild_daycal(bytearray(before[:-1]), B)


class RebuildDaycalSeasonTest(unittest.TestCase):
    def block(self, today):
        _, slave = pair()
        empty_daycal(slave)
        syncfake.set_date(slave, today)
        return slave

    def test_rebuild_daycal_keeps_august_to_december_after_01_01(self):
        block = self.block(D(2027, 1, 3))
        syncfake.put_detail(block, 380, 0x12, 1, D(2026, 8, 22), B, C, played=True)
        syncfake.put_detail(block, 381, 0x12, 2, D(2026, 10, 17), C, B, played=True)
        self.assertEqual(overlay.rebuild_daycal(block, B), 2)
        self.assertEqual(day_index(D(2026, 8, 22)), 233)
        self.assertEqual(day_index(D(2026, 10, 17)), 289)
        self.assertEqual(daycal_entry(block, 233), match_entry(380, 0x12, 1, B))
        self.assertEqual(daycal_entry(block, 289), match_entry(381, 0x12, 2, B))

    def test_rebuild_daycal_drops_last_season(self):
        block = self.block(D(2027, 1, 3))
        syncfake.put_detail(block, 380, 0x12, 1, D(2026, 5, 15), B, C, played=True)
        set_daycal_entry(block, 134, match_entry(380, 0x12, 1, B))
        self.assertEqual(day_index(D(2026, 5, 15)), 134)
        self.assertEqual(overlay.rebuild_daycal(block, B), 1)
        self.assertEqual(daycal_entry(block, 134), layout.DAYCAL_EMPTY)

    def test_rebuild_daycal_2027_28_uses_the_non_leap_day_of_year(self):
        # indices as the game stores them in its own 2027-28 calendars (stage 17,
        # dumps17 M_first / S_first / M_0827): March 2028 on sits one below the real
        # day of year, January and February 2028 do not
        block = self.block(D(2027, 9, 1))
        cases = ((380, D(2027, 8, 22), 233), (381, D(2027, 12, 30), 363),
                 (382, D(2028, 1, 3), 2), (383, D(2028, 2, 28), 58),
                 (384, D(2028, 3, 7), 65), (385, D(2028, 5, 23), 142))
        for number, date, _ in cases:
            syncfake.put_detail(block, number, 0x12, number - 380, date, B, C)
        self.assertEqual(overlay.rebuild_daycal(block, B), len(cases))
        for number, date, index in cases:
            with self.subTest(date=date):
                self.assertEqual(daycal_entry(block, index), match_entry(number, 0x12, number - 380, B))
        self.assertEqual(day_index(D(2028, 3, 7)), 66)         # the real day of year: not used
        self.assertEqual(daycal_entry(block, 66), layout.DAYCAL_EMPTY)

    def test_rebuild_daycal_01_07_and_30_06_of_a_leap_year_keep_their_own_index(self):
        block = self.block(D(2027, 9, 1))
        syncfake.put_detail(block, 380, 0x12, 1, D(2027, 7, 1), B, C)
        syncfake.put_detail(block, 381, 0x12, 2, D(2028, 6, 30), C, B)
        self.assertEqual(overlay.rebuild_daycal(block, B), 2)
        self.assertEqual(daycal_entry(block, 181), match_entry(380, 0x12, 1, B))
        self.assertEqual(daycal_entry(block, 180), match_entry(381, 0x12, 2, B))

    def test_rebuild_daycal_writes_the_leg_from_the_detail_flags(self):
        # as Roma's qualifier #5738 / #5739 in dumps17 M_first (flags 0x00 / 0x10) and
        # M_0827 (0x40 / 0x50, played); a league match has 0x20 / 0x60
        block = self.block(D(2027, 9, 1))
        syncfake.put_detail(block, 5738, 0x1002, 53, D(2027, 8, 19), C, B, played=True)
        syncfake.set_detail_flags(block, 5738, 0x40)
        syncfake.put_detail(block, 5739, 0x1002, 53, D(2027, 8, 26), B, C)
        syncfake.set_detail_flags(block, 5739, 0x10)
        syncfake.put_detail(block, 932, 0x12, 0, D(2027, 8, 22), B, C)
        self.assertEqual(overlay.rebuild_daycal(block, B), 3)
        self.assertEqual(daycal_entry(block, 230), match_entry(5738, 0x1002, 53, B, leg=0))
        self.assertEqual(daycal_entry(block, 237), match_entry(5739, 0x1002, 53, B, leg=1))
        self.assertEqual(daycal_entry(block, 233), match_entry(932, 0x12, 0, B, leg=2))

    def test_rebuild_daycal_writes_29_02_nowhere(self):
        # not observed: no match of any club is dated 29/02/2028 in the game's 2027-28
        # calendars; the 365-entry layout has no index of its own for that day, so the
        # match is skipped without a SyncError
        block = self.block(D(2027, 9, 1))
        syncfake.put_detail(block, 380, 0x12, 1, D(2028, 2, 28), B, C)
        syncfake.put_detail(block, 381, 0x12, 2, D(2028, 2, 29), C, B)
        syncfake.put_detail(block, 382, 0x12, 3, D(2028, 3, 1), B, C)
        self.assertEqual(overlay.rebuild_daycal(block, B), 2)
        self.assertEqual(daycal_entry(block, 58), match_entry(380, 0x12, 1, B))
        self.assertEqual(daycal_entry(block, 59), match_entry(382, 0x12, 3, B))

    def test_rebuild_daycal_rejects_undated_block(self):
        block = self.block(D(2027, 1, 3))
        block[layout.DATE_OFF:layout.DATE_OFF + 4] = bytes(4)
        with self.assertRaises(SyncError):
            overlay.rebuild_daycal(block, B)


class RealSeasonDaycalTest(unittest.TestCase):
    """The season rule changes nothing on three real 2026-27 slaves and on five 2027-28
    worlds whose calendar the game built at its own `Stagione successiva` (stage 17,
    before any transplant of the new season; spike, read only). The years rule changed
    18, 20 and 20 entries on the slaves; the real-day-of-year rule changed 18 or 20 in
    2027-28; the constant leg 2 changed 2 on the masters (Roma's two-legged qualifier)."""

    CASES = (("dumps12", "s18_0103.bin.z", 0x0422013B),             # Benevento, 03/01/2027
             ("dumps14", "s18_0131_synced_calfix.bin.z", 0x00500016),  # Cagliari, 31/01/2027
             ("dumps13", "s18_0623.bin.z", 0x00500016),             # Cagliari, 23/06/2027
             ("dumps17", "M_0701_block.bin.z", 0x001F4023),         # master Roma, 01/07/2027
             ("dumps17", "S_0701_block.bin.z", 0x00500016),         # slave Cagliari, 01/07/2027
             ("dumps17", "M_first_block.bin.z", 0x001F4023),        # master Roma, 10/07/2027
             ("dumps17", "S_first_block.bin.z", 0x00500016),        # slave Cagliari, 10/07/2027
             ("dumps17", "M_0827_block.bin.z", 0x001F4023))         # master Roma, 27/08/2027 (md1)

    def test_rebuild_daycal_changes_nothing_on_real_worlds(self):
        spike = real_spike_dir()
        paths = [(spike / d / n, club) for d, n, club in self.CASES] if spike else []
        if not paths or not all(p.is_file() for p, _ in paths):
            self.skipTest("real dumps not available")
        for path, club in paths:
            with self.subTest(dump=path.name):
                block = zlib.decompress(path.read_bytes())
                out = bytearray(block)
                self.assertEqual(overlay.rebuild_daycal(out, club), 0)
                self.assertEqual(bytes(out), block)


class FixAgendaTest(unittest.TestCase):
    def block(self):
        _, slave = pair()
        syncfake.put_detail(slave, 380, 0x12, 0, D(2026, 8, 23), B, C)        # B's match, right
        syncfake.put_detail(slave, 391, 0x12, 1, D(2026, 8, 30), A, C)        # not B's
        syncfake.put_detail(slave, 392, 0x12, 1, D(2026, 8, 30), C, B)        # B's of that day
        syncfake.put_detail(slave, 5428, 0x59, 0, D(2026, 9, 6), B, A)        # two B matches
        syncfake.put_detail(slave, 5429, 0x5A, 0, D(2026, 9, 6), C, B)
        syncfake.put_detail(slave, 5500, 0x5B, 0, D(2026, 9, 13), B, A)       # other comp only
        return slave

    def test_fix_agenda_rewrites_entries_naming_another_match(self):
        block = self.block()
        put_agenda(block, 0, 1, D(2026, 8, 23), 380, 0x12, C)
        put_agenda(block, 1, 1, D(2026, 8, 30), 391, 0x12, A)
        put_agenda(block, 2, 1, D(2026, 9, 6), 5428, 0x77, 0)    # B's match by number: kept
        put_agenda(block, 3, 1, D(2026, 9, 6), 1, 0x12, 0)       # 2 matches of B that day: left
        put_agenda(block, 4, 1, D(2026, 9, 13), 7, 0x12, 0)      # other comp: any comp taken
        put_agenda(block, 5, 0, D(2026, 8, 30), 391, 0x12, A)    # kind 0: skipped
        put_agenda(block, 6, 0xFFFFFFFF, D(2026, 8, 30), 391, 0x12, A)
        put_agenda(block, 7, 0x0E, D(2026, 8, 30), 391, 0xFFFF, A)  # non-match entry
        put_agenda(block, 8, 1, D(2026, 10, 1), 2, 0x12, A)       # no B match that day: left
        put_agenda(block, 9, 1, D(2026, 8, 30), layout.DETAIL_SCAN_COUNT, 0x12, A)  # past the scan
        before = bytes(block)
        changed = overlay.fix_agenda(block, B)
        self.assertEqual(changed, 2)
        self.assertEqual(agenda(block, 1), (392, C))
        self.assertEqual(agenda(block, 4), (5500, A))
        for i in (0, 2, 3, 5, 6, 7, 8, 9):
            off = layout.AGENDA_OFF + i * layout.AGENDA_ENTRY
            self.assertEqual(bytes(block[off:off + layout.AGENDA_ENTRY]),
                             before[off:off + layout.AGENDA_ENTRY], i)
        lo = layout.AGENDA_OFF
        hi = lo + layout.AGENDA_COUNT * layout.AGENDA_ENTRY
        self.assertEqual(bytes(block[:lo]), before[:lo])
        self.assertEqual(bytes(block[hi:]), before[hi:])

    def test_fix_agenda_prefers_same_competition(self):
        block = self.block()
        put_agenda(block, 0, 1, D(2026, 9, 6), 1, 0x5A, 0)
        self.assertEqual(overlay.fix_agenda(block, B), 1)
        self.assertEqual(agenda(block, 0), (5429, C))

    def test_fix_agenda_rejects_other_club(self):
        block = self.block()
        with self.assertRaises(SyncError):
            overlay.fix_agenda(block, A)


@golden.needs("birth_slave_diff")
class GoldenDaycalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        c = golden.case("birth_slave_diff")
        cls.b = c["b"]
        cls.written = golden.load(c["written"])
        cls.before = golden.load(c["live_before"])

    def test_rebuild_daycal_on_written_changes_nothing(self):
        out = bytearray(self.written)
        self.assertEqual(overlay.rebuild_daycal(out, self.b), 0)
        self.assertEqual(out, self.written)

    def test_rebuild_daycal_from_live_before_changes_one_entry(self):
        lo, hi = DAYCAL_RANGE
        out = bytearray(self.written)
        out[lo:hi] = self.before[lo:hi]
        self.assertNotEqual(bytes(out[lo:hi]), self.written[lo:hi])
        self.assertEqual(overlay.rebuild_daycal(out, self.b), 1)
        self.assertEqual(bytes(out[lo:hi]), self.written[lo:hi])
        self.assertEqual(out, self.written)


@golden.needs("birth_slave_same")
class GoldenAgendaBirthTest(unittest.TestCase):
    def test_fix_agenda_on_written_changes_nothing(self):
        c = golden.case("birth_slave_same")
        out = bytearray(golden.load(c["written"]))
        self.assertEqual(overlay.fix_agenda(out, c["b"]), 0)
        self.assertEqual(out, golden.load(c["written"]))


@golden.needs("loop_jump_clash")
class GoldenAgendaClashTest(unittest.TestCase):
    def test_fix_agenda_on_written_changes_nothing(self):
        c = golden.case("loop_jump_clash")
        out = bytearray(golden.load(c["written"]))
        self.assertEqual(overlay.fix_agenda(out, c["b"]), 0)
        self.assertEqual(out, golden.load(c["written"]))
