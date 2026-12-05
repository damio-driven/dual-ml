"""Task 11: the user club tables of a player who moves between the two user clubs
(`dualml.sync.usertables`): his own rows, add, remove, loan out, status, budget; the
short table `0x1674DA8` and its own / market / unknown rows (rulings R37, R46, R48, R52)."""
import datetime
import struct
import unittest
import zlib

from dualml import blockmap
from dualml.sync import SyncError, clubs, layout as L, usertables as U
from dualml.sync.usertables import OwnRows
from tests import golden, syncfake
from tests.test_sync_turns import SPIKE_ENV, real_spike_dir

D = datetime.date
CLUB = 0x001F4023                 # AS Roma: the receiving user club of the synthetic worlds
OTHER = 0x0422013B                # Benevento: another club
DATE = D(2026, 8, 10)
(SHORT, STATS, DEV, HIST, POINTS, SPELLS, STATUS, CONTRACTS,
 COPY1, COPY2, COPY3) = (t[0] for t in L.USER_TABLES)
TPL = (900, 90000)                # the template player of CLUB
NEW = (500, 50000)                # the newcomer, a player of OTHER
ROWS = OwnRows(dev=bytes([0x11]) * 0x168, hist=bytes([0x22]) * 0xB8, points=bytes([0x33]) * 0x2C)
FREE = L.ROW_FREE_KEYS[0]
# the tools' "short row" at their old origin 0x1674E38 + 35 x 0x18: statistics row 0
# +0x18..+0x2B and statistics row 1's slot (O-5, offline-5 sec 4); never reproduced
TOOLS_SPOT = (0x1675180, 0x1675198)
# A key that names no player: its u32 0xED4BFCE6 has the low u16 0xFCE6, past the last
# slot (26474), and its id 0xB89E0000 is no player's. Correction of 05/12/2026 (F-10): it
# was written bytes.fromhex("e6fc4bed00009eb8") and called a real key of Roma at
# 02/07/2027 (dumps6\0278). That real row, read as two u32s, is REAL_HIGH_KEY below: a
# market row of player 40632, no key that is no player. The bytes here are that row's
# with each u32's bytes swapped, which is what the old constant held.
ALIEN_KEY = struct.pack("<II", 0xED4BFCE6, 0xB89E0000)
# dumps6\0278 short row 6 as it is: player 40632 (slot 19437, no club) keyed with his
# record word 0xE6FC4BED; 0xE6FC is the high word of that career only (stage 20's is 0xE656)
REAL_HIGH_KEY = struct.pack("<II", 0xE6FC4BED, 40632)
# a made-up high word for the synthetic worlds: the module never names a career's value
HW = 0x5A5A << 16


def put_word(blk: bytearray, slot: int, word: int) -> None:
    """The record word of `slot` (`layout.PLAYER_SQUAD_WORD_REL`)."""
    struct.pack_into("<I", blk, L.player_off(slot) + L.PLAYER_SQUAD_WORD_REL, word)


def tbl(start: int) -> tuple[int, int, int, str]:
    return next(t for t in L.USER_TABLES if t[0] == start)


def row_off(start: int, k: int) -> int:
    s, stride, n, _ = tbl(start)
    assert 0 <= k < n, (hex(start), k)
    return s + stride * k


def key_at(blk: bytes, start: int, k: int) -> tuple[int, int]:
    return struct.unpack_from("<II", blk, row_off(start, k))


def body_at(blk: bytes, start: int, k: int) -> bytes:
    off = row_off(start, k)
    return bytes(blk[off + 8:off + tbl(start)[1]])


def put_row(blk: bytearray, start: int, k: int, key, body: bytes | None = None) -> None:
    """Key row `k` of table `start` with `key` ((slot, id) or 8 raw bytes); `body`, when
    given, fills the rest of the row (padded with zeros)."""
    off = row_off(start, k)
    if isinstance(key, bytes):
        blk[off:off + 8] = key
    else:
        struct.pack_into("<II", blk, off, *key)
    if body is not None:
        size = tbl(start)[1] - 8
        blk[off + 8:off + 8 + size] = body.ljust(size, b"\0")[:size]


def rows_keyed(blk: bytes, start: int, slot: int, pid: int) -> list[int]:
    _, _, n, _ = tbl(start)
    return [k for k in range(n) if key_at(blk, start, k) == (slot, pid)]


def free_world() -> bytearray:
    """CLUB (the user) and OTHER; every user-table row free: key (0xFFFF, 0), zero body,
    the status rows `STATUS_EMPTY`."""
    blk = syncfake.blank_block()
    syncfake.put_club(blk, CLUB, "Club")
    syncfake.put_club(blk, OTHER, "Other")
    syncfake.set_user(blk, CLUB)
    syncfake.set_date(blk, DATE)
    for start, stride, n, rule in L.USER_TABLES:
        for k in range(n):
            put_row(blk, start, k, FREE)
            if rule == "status":
                blk[start + stride * k + L.STATUS_REL] = L.STATUS_EMPTY
    return blk


def tpl_body(start: int) -> bytes:
    """The template's recognisable body in table `start`."""
    return bytes([0x40 + [t[0] for t in L.USER_TABLES].index(start)]) * (tbl(start)[1] - 8)


def world() -> bytearray:
    """`free_world` with the template player of CLUB (in its squad list): row 0 of every
    fill table and of COPY2 / COPY3 with `tpl_body`, row 39 of the short table, row 0 of
    the status table (C0); no row in COPY1. The newcomer is a record of OTHER."""
    blk = free_world()
    syncfake.put_player(blk, TPL[0], TPL[1], CLUB)
    syncfake.put_squad(blk, CLUB, [TPL])
    syncfake.put_player(blk, NEW[0], NEW[1], OTHER)
    for start, _, _, rule in L.USER_TABLES:
        if rule == "fill" or start in (COPY2, COPY3):
            put_row(blk, start, 0, TPL, tpl_body(start))
    put_row(blk, SHORT, 39, TPL, b"\x20")
    put_row(blk, STATUS, 0, TPL)
    blk[row_off(STATUS, 0) + L.STATUS_REL] = 0xC0
    return blk


def put_status(blk: bytearray, k: int, key, status: int) -> None:
    put_row(blk, STATUS, k, key)
    blk[row_off(STATUS, k) + L.STATUS_REL] = status


def short_world(kinds: list[str]) -> tuple[bytearray, dict[int, tuple[int, int]]]:
    """`world()` with the 40 short rows by kind: "own" (a player of CLUB), "loaned" (CLUB's
    player loaned out: club OTHER, +0x11A 1, +0x130 CLUB, a status row C2), "market" (a
    player of OTHER, no status row), "agent" (a free agent: club NO_TOKEN, no status row),
    "left" (a former player: club OTHER, a status row C3), "alien" (a key that is no
    player), "mismatch" (a key whose id is not the record's at its slot, club CLUB),
    "free". With a record word `HW | slot` and the key's u32 that word (F-10): "hw_own",
    "hw_loaned" (his status row keyed with the word too), "hw_agent", "hw_left"; with that
    record word and another key: "hw_bare" (a free agent keyed with the bare slot),
    "hw_other" (a free agent keyed with another high word). Returns the block and {row:
    key as two u32s}."""
    assert len(kinds) == 40
    blk = world()
    keys = {}
    status_row = 1
    for k, kind in enumerate(kinds):
        slot, pid = 1000 + k, 100000 + k
        if kind == "free":
            put_row(blk, SHORT, k, FREE, b"")
            continue
        if kind == "alien":
            put_row(blk, SHORT, k, ALIEN_KEY, b"\x14")
            keys[k] = struct.unpack("<II", ALIEN_KEY)
            continue
        high = kind.startswith("hw_")
        base = kind[3:] if high else kind
        base = {"bare": "agent", "other": "agent"}.get(base, base)
        club = {"own": CLUB, "loaned": OTHER, "market": OTHER, "agent": L.NO_TOKEN,
                "left": OTHER, "mismatch": CLUB}[base]
        syncfake.put_player(blk, slot, pid, club)
        word = slot
        if high:
            put_word(blk, slot, HW | slot)
            word = {"hw_bare": slot, "hw_other": (HW + 0x10000) | slot}.get(kind, HW | slot)
        if base == "mismatch":
            pid += 1                          # the record at `slot` holds 100000 + k
        if base == "loaned":
            off = L.player_off(slot)
            blk[off + L.PLAYER_LOAN_FLAG] = 1
            struct.pack_into("<I", blk, off + L.PLAYER_PREV_CLUB, CLUB)
        if base in ("loaned", "left"):
            put_status(blk, status_row, (word, pid), L.STATUS_LOAN_IN if base == "loaned" else L.STATUS_LEFT)
            status_row += 1
        put_row(blk, SHORT, k, (word, pid), b"\x14" if base in ("market", "agent") else b"\x30")
        keys[k] = (word, pid)
    return blk, keys


def assert_only_rows_changed(test, before: bytes, after: bytes, rows) -> None:
    """Every byte that differs lies in one of `rows` ((table, index) pairs)."""
    spans = [(row_off(t, k), row_off(t, k) + tbl(t)[1]) for t, k in rows]
    for lo, hi in syncfake.diff_ranges(before, after):
        test.assertTrue(any(a <= lo and hi <= b for a, b in spans), "changed 0x%X..0x%X" % (lo, hi))


class LayoutTest(unittest.TestCase):
    def test_user_tables(self):
        self.assertEqual(L.USER_TABLES, (
            (0x1674DA8, 0x18, 40, "short"), (0x1675168, 0x2C, 69, "fill"),
            (0x16BF720, 0x170, 82, "fill"), (0x16E8E58, 0xC0, 82, "fill"),
            (0x16EE864, 0x34, 40, "fill"), (0x1719B94, 0x15FC, 40, "fill"),
            (0x17B5AB4, 0x10, 40, "status"), (0x181C1C0, 0x18, 40, "fill"),
            (0x1872FB0, 0x6C, 40, "compact"), (0x187458C, 0x6C, 40, "compact"),
            (0x1875B68, 0x6C, 40, "compact")))
        self.assertEqual(L.SHORT_TABLE, 0x1674DA8)
        self.assertEqual(L.STATS_TABLE, 0x1675168)
        # the short table ends where statistics row 0 begins (O-5)
        self.assertEqual(L.SHORT_TABLE + 40 * 0x18, L.STATS_TABLE)
        self.assertEqual(L.ROW_FREE_KEYS, ((0xFFFF, 0), (0, 0)))
        self.assertEqual((L.STATUS_REL, L.STATUS_BOUGHT, L.STATUS_LOAN_IN, L.STATUS_LEFT, L.STATUS_EMPTY),
                         (0x0C, 0xC1, 0xC2, 0xC3, 0xC7))
        self.assertEqual(L.OWN_ROWS, ((0x16BF720, 0x08, 0x170), (0x16E8E58, 0x08, 0xC0),
                                      (0x16EE864, 0x08, 0x34)))
        self.assertEqual((L.NEWCOMER_SHORT, L.CONTRACTS_TABLE, L.BUDGET_OFF), (0x1E, 0x181C1C0, 0x16ECC04))
        # the tables lie in the tail, apart, and the budget in none of them
        spans = sorted((s, s + st * n) for s, st, n, _ in L.USER_TABLES)
        for (_, hi), (lo, _) in zip(spans, spans[1:]):
            self.assertLessEqual(hi, lo)
        self.assertTrue(all(L.TAIL[0] <= lo and hi <= L.TAIL[1] for lo, hi in spans))
        self.assertFalse(any(lo <= L.BUDGET_OFF < hi for lo, hi in spans))


class OwnRowsTest(unittest.TestCase):
    def test_own_rows_reads_the_three_bodies(self):
        blk = world()
        put_row(blk, DEV, 3, NEW, ROWS.dev)
        put_row(blk, HIST, 4, NEW, ROWS.hist)
        put_row(blk, POINTS, 5, NEW, ROWS.points)
        self.assertEqual(U.own_rows(bytes(blk), *NEW), ROWS)

    def test_own_rows_missing_or_twice_raises(self):
        blk = world()
        put_row(blk, DEV, 3, NEW, ROWS.dev)
        put_row(blk, HIST, 4, NEW, ROWS.hist)
        with self.assertRaises(SyncError) as e:
            U.own_rows(bytes(blk), *NEW)
        self.assertIn("0x16EE864", str(e.exception))
        put_row(blk, POINTS, 5, NEW, ROWS.points)
        put_row(blk, HIST, 7, NEW, ROWS.hist)
        with self.assertRaises(SyncError) as e:
            U.own_rows(bytes(blk), *NEW)
        self.assertIn("0x16E8E58", str(e.exception))


class FillRowsTest(unittest.TestCase):
    def keyed(self) -> bytearray:
        blk = world()
        for start, k in ((DEV, 3), (HIST, 4), (POINTS, 5), (STATS, 6)):
            put_row(blk, start, k, NEW, b"\x77" * 0x200)
        put_row(blk, SHORT, 30, NEW, b"\x28\x01\x02\x03")
        return blk

    def test_fill_rows_writes_the_newcomer_bodies(self):
        blk = self.keyed()
        before = bytes(blk)
        U.fill_rows(blk, *NEW, ROWS)
        self.assertEqual(body_at(blk, DEV, 3), ROWS.dev)
        self.assertEqual(body_at(blk, HIST, 4), ROWS.hist)
        self.assertEqual(body_at(blk, POINTS, 5), ROWS.points)
        self.assertEqual(body_at(blk, STATS, 6), bytes(0x24))
        self.assertEqual(body_at(blk, SHORT, 30), bytes([L.NEWCOMER_SHORT]) + bytes(0x0F))
        assert_only_rows_changed(self, before, blk, [(DEV, 3), (HIST, 4), (POINTS, 5), (STATS, 6), (SHORT, 30)])
        for t, k in ((DEV, 3), (HIST, 4), (POINTS, 5), (STATS, 6), (SHORT, 30)):
            self.assertEqual(key_at(blk, t, k), NEW)

    def test_fill_rows_without_a_row_raises_naming_the_table(self):
        for start, k in ((DEV, 3), (HIST, 4), (POINTS, 5), (STATS, 6), (SHORT, 30)):
            with self.subTest(table=hex(start)):
                blk = self.keyed()
                put_row(blk, start, k, FREE)
                before = bytes(blk)
                with self.assertRaises(SyncError) as e:
                    U.fill_rows(blk, *NEW, ROWS)
                self.assertIn("0x%X" % start, str(e.exception))
                self.assertEqual(bytes(blk), before)

    def test_fill_rows_with_two_rows_raises(self):
        blk = self.keyed()
        put_row(blk, SHORT, 31, NEW)
        before = bytes(blk)
        with self.assertRaises(SyncError):
            U.fill_rows(blk, *NEW, ROWS)
        self.assertEqual(bytes(blk), before)

    def test_own_rows_of_a_wrong_length_raise_and_change_nothing(self):
        bad = (OwnRows(ROWS.dev[:-1], ROWS.hist, ROWS.points), OwnRows(ROWS.dev, ROWS.hist + b"\0", ROWS.points),
               OwnRows(ROWS.dev, ROWS.hist, b""))
        for rows in bad:
            with self.subTest(lengths=(len(rows.dev), len(rows.hist), len(rows.points))):
                blk = self.keyed()
                before = bytes(blk)
                with self.assertRaises(SyncError):
                    U.fill_rows(blk, *NEW, rows)
                self.assertEqual(bytes(blk), before)
                blk = world()
                before = bytes(blk)
                with self.assertRaises(SyncError):
                    U.add(blk, *NEW, rows, L.STATUS_BOUGHT, DATE, CLUB, TPL)
                self.assertEqual(bytes(blk), before)


class AddTest(unittest.TestCase):
    def add(self, blk, status=L.STATUS_BOUGHT, template=TPL, rows=ROWS, new=NEW):
        return U.add(blk, *new, rows, status, DATE, CLUB, template)

    def test_add_writes_each_table_as_the_recipe(self):
        blk = world()
        # the free status row's other bytes are kept (R37)
        off = row_off(STATUS, 1)
        blk[off + 8:off + 16] = bytes([0xAA, 0xBB, 0xCC, 0xDD, L.STATUS_EMPTY, 0xEE, 0xFF, 0x11])
        before = bytes(blk)
        self.assertIsNone(self.add(blk))
        changed = [(SHORT, 38), (STATUS, 1), (COPY1, 0)] + [
            (t, 1) for t in (STATS, DEV, HIST, POINTS, SPELLS, CONTRACTS, COPY2, COPY3)]
        assert_only_rows_changed(self, before, blk, changed)
        for t, k in changed:
            self.assertEqual(key_at(blk, t, k), NEW, hex(t))
        self.assertEqual(body_at(blk, SHORT, 38), bytes([0x1E]) + bytes(0x0F))
        self.assertEqual(body_at(blk, STATS, 1), bytes(0x24))
        self.assertEqual(body_at(blk, DEV, 1), ROWS.dev)
        self.assertEqual(body_at(blk, HIST, 1), ROWS.hist)
        self.assertEqual(body_at(blk, POINTS, 1), ROWS.points)
        self.assertEqual(body_at(blk, SPELLS, 1), tpl_body(SPELLS))       # R37: the template's
        self.assertEqual(body_at(blk, CONTRACTS, 1), bytes(8) + struct.pack("<HBB", 2026, 8, 10) + bytes(4))
        self.assertEqual(body_at(blk, STATUS, 1), bytes([0xAA, 0xBB, 0xCC, 0xDD, 0xC1, 0xEE, 0xFF, 0x11]))
        self.assertEqual(body_at(blk, COPY1, 0), bytes(0x64))            # no template row there
        self.assertEqual(body_at(blk, COPY2, 1), tpl_body(COPY2))
        self.assertEqual(body_at(blk, COPY3, 1), tpl_body(COPY3))

    def test_add_loan_in_status(self):
        blk = world()
        self.add(blk, status=L.STATUS_LOAN_IN)
        self.assertEqual(blk[row_off(STATUS, 1) + L.STATUS_REL], 0xC2)

    def test_add_refuses_another_status(self):
        for status in (0xC0, L.STATUS_LEFT, L.STATUS_EMPTY, 0):
            with self.subTest(status=hex(status)):
                blk = world()
                before = bytes(blk)
                with self.assertRaises(SyncError):
                    self.add(blk, status=status)
                self.assertEqual(bytes(blk), before)

    def test_add_takes_the_highest_free_short_row(self):
        blk, _ = short_world(["free"] * 6 + ["own"] * 34)
        self.assertIsNone(self.add(blk))
        self.assertEqual(key_at(blk, SHORT, 5), NEW)
        self.assertEqual([k for k in range(6) if key_at(blk, SHORT, k) == FREE], [0, 1, 2, 3, 4])

    def test_add_takes_the_first_free_row_of_the_other_tables(self):
        blk = world()
        put_row(blk, DEV, 1, (901, 90001), b"\x01")
        put_row(blk, COPY2, 1, (901, 90001), b"\x01")
        self.add(blk)
        self.assertEqual(key_at(blk, DEV, 2), NEW)
        self.assertEqual(key_at(blk, COPY2, 2), NEW)
        self.assertEqual(key_at(blk, HIST, 1), NEW)

    def test_add_takes_a_free_row_keyed_zero(self):
        blk = world()
        put_row(blk, HIST, 1, (901, 90001), b"\x01")
        put_row(blk, HIST, 2, (0, 0))
        self.add(blk)
        self.assertEqual(key_at(blk, HIST, 2), NEW)

    def test_add_takes_row_72_and_beyond(self):
        blk = world()
        for k in range(1, 72):
            put_row(blk, DEV, k, (2000 + k, 200000 + k), b"\x05")
        self.add(blk)
        self.assertEqual(key_at(blk, DEV, 72), NEW)
        self.assertEqual(body_at(blk, DEV, 72), ROWS.dev)
        blk2 = world()
        for k in range(1, 81):
            put_row(blk2, DEV, k, (2000 + k, 200000 + k), b"\x05")
        self.add(blk2)
        self.assertEqual(key_at(blk2, DEV, 81), NEW)          # the last of the 82 rows

    def test_add_with_40_own_rows_raises_and_changes_nothing(self):
        blk, _ = short_world(["own"] * 38 + ["loaned"] * 2)
        before = bytes(blk)
        with self.assertRaises(SyncError) as e:
            self.add(blk)
        self.assertEqual(str(e.exception), "table_full 0x1674DA8")
        self.assertEqual(bytes(blk), before)

    def test_add_overwrites_the_lowest_market_row(self):
        kinds = ["own"] * 40
        kinds[2] = kinds[7] = "market"
        kinds[4] = "alien"
        blk, keys = short_world(kinds)
        market = keys[2]
        # the market player's other rows (the game left Aaban's alone)
        put_row(blk, DEV, 5, market, b"\x66" * 10)
        put_row(blk, HIST, 6, market, b"\x67" * 10)
        before = bytes(blk)
        self.assertEqual(self.add(blk), (2, *market))
        self.assertEqual(key_at(blk, SHORT, 2), NEW)
        self.assertEqual(body_at(blk, SHORT, 2), bytes([0x1E]) + bytes(0x0F))
        self.assertEqual(key_at(blk, SHORT, 7), keys[7])
        for t, k in ((DEV, 5), (HIST, 6)):
            self.assertEqual(bytes(blk[row_off(t, k):row_off(t, k) + tbl(t)[1]]),
                             before[row_off(t, k):row_off(t, k) + tbl(t)[1]])
        changed = [(SHORT, 2), (STATUS, 1), (COPY1, 0)] + [
            (t, 1) for t in (STATS, DEV, HIST, POINTS, SPELLS, CONTRACTS, COPY2, COPY3)]
        assert_only_rows_changed(self, before, blk, changed)

    def test_a_free_agent_row_is_a_market_row(self):
        kinds = ["own"] * 40
        kinds[9] = "agent"
        blk, keys = short_world(kinds)
        self.assertEqual(self.add(blk), (9, *keys[9]))

    def test_add_never_overwrites_a_row_of_unknown_kind(self):
        for unknown in (["alien", "left"], ["mismatch"], ["left"], ["alien"]):
            with self.subTest(unknown=unknown):
                kinds = ["own"] * 40
                for i, kind in enumerate(unknown):
                    kinds[3 + 10 * i] = kind
                blk, _ = short_world(kinds)
                before = bytes(blk)
                with self.assertRaises(SyncError) as e:
                    self.add(blk)
                self.assertEqual(str(e.exception), "table_full 0x1674DA8")
                self.assertEqual(bytes(blk), before)

    def test_add_without_a_free_row_in_another_table_raises_naming_it(self):
        for start in (STATS, DEV, HIST, POINTS, SPELLS, STATUS, CONTRACTS, COPY1, COPY2, COPY3):
            with self.subTest(table=hex(start)):
                blk = world()
                _, _, n, _ = tbl(start)
                for k in range(n):
                    if key_at(blk, start, k) == FREE:
                        put_row(blk, start, k, (3000 + k, 300000 + k))
                before = bytes(blk)
                with self.assertRaises(SyncError) as e:
                    self.add(blk)
                self.assertEqual(str(e.exception), "table_full 0x%X" % start)
                self.assertEqual(bytes(blk), before)

    def test_add_is_atomic(self):
        # the last table has no free row: the earlier tables are left untouched
        blk = world()
        for k in range(40):
            if key_at(blk, COPY3, k) == FREE:
                put_row(blk, COPY3, k, (3000 + k, 300000 + k))
        before = bytes(blk)
        with self.assertRaises(SyncError):
            self.add(blk)
        self.assertEqual(bytes(blk), before)

    def test_add_needs_the_template_in_every_fill_table(self):
        for start in (STATS, DEV, HIST, POINTS, SPELLS, CONTRACTS):
            with self.subTest(table=hex(start)):
                blk = world()
                put_row(blk, start, 0, FREE, b"")
                before = bytes(blk)
                with self.assertRaises(SyncError):
                    self.add(blk)
                self.assertEqual(bytes(blk), before)

    def test_compact_table_without_a_template_row_gets_a_zero_body(self):
        blk = world()
        put_row(blk, COPY2, 0, FREE, b"")
        put_row(blk, COPY1, 0, (901, 90001), b"\x09" * 0x64)
        self.add(blk)
        self.assertEqual((key_at(blk, COPY2, 0), body_at(blk, COPY2, 0)), (NEW, bytes(0x64)))
        self.assertEqual((key_at(blk, COPY1, 1), body_at(blk, COPY1, 1)), (NEW, bytes(0x64)))
        self.assertEqual((key_at(blk, COPY3, 1), body_at(blk, COPY3, 1)), (NEW, tpl_body(COPY3)))

    def test_newcomer_already_keyed_raises_naming_the_table(self):
        # R52: a kept C3 status row (a former player bought back) and a row in one other table
        cases = {"status": [(STATUS, 3)], "other": [(SPELLS, 4)], "both": [(SPELLS, 4), (STATUS, 3)]}
        for name, rows in cases.items():
            with self.subTest(name):
                blk = world()
                for t, k in rows:
                    if t == STATUS:
                        put_status(blk, k, NEW, L.STATUS_LEFT)
                    else:
                        put_row(blk, t, k, NEW, b"\x01")
                before = bytes(blk)
                self.assertEqual(U.rows_of(bytes(blk), *NEW), [t for t, _ in rows])
                with self.assertRaises(SyncError) as e:
                    self.add(blk)
                self.assertEqual(str(e.exception),
                                 "newcomer_has_rows " + " ".join("0x%X" % t for t, _ in rows))
                self.assertEqual(bytes(blk), before)

    def test_newcomer_who_is_a_market_row_of_the_short_table_raises(self):
        # R59: R52 as worded; the newcomer (a player of OTHER, no status row) keyed in
        # CLUB's short table as a market row is refused, although R48 would overwrite a
        # market row; `out` unchanged
        blk = world()
        put_row(blk, SHORT, 7, NEW, b"\x14")
        self.assertEqual(U.short_kinds(bytes(blk), CLUB)[7], "market")
        self.assertEqual(U.short_place(bytes(blk), CLUB), ("free", 38))
        before = bytes(blk)
        with self.assertRaises(SyncError) as e:
            self.add(blk)
        self.assertEqual(str(e.exception), "newcomer_has_rows 0x%X" % SHORT)
        self.assertEqual(bytes(blk), before)
        # the same when no free short row is left and his own row is the only market row
        kinds = ["own"] * 40
        kinds[3] = "market"
        blk, keys = short_world(kinds)
        self.assertEqual(U.short_place(bytes(blk), CLUB), ("market", 3))
        before = bytes(blk)
        with self.assertRaises(SyncError) as e:
            U.add(blk, *keys[3], ROWS, L.STATUS_BOUGHT, DATE, CLUB, TPL)
        self.assertEqual(str(e.exception), "newcomer_has_rows 0x%X" % SHORT)
        self.assertEqual(bytes(blk), before)

    def test_rows_of(self):
        blk = world()
        self.assertEqual(U.rows_of(bytes(blk), *NEW), [])
        self.assertEqual(U.rows_of(bytes(blk), *TPL),
                         [t[0] for t in L.USER_TABLES if t[0] != COPY1])
        put_row(blk, SHORT, 0, NEW)
        put_row(blk, COPY3, 39, NEW)
        put_row(blk, DEV, 81, NEW)
        self.assertEqual(U.rows_of(bytes(blk), *NEW), [SHORT, DEV, COPY3])
        self.assertEqual(U.rows_of(bytes(blk), NEW[0], NEW[1] + 1), [])

    def test_add_never_mutates_its_inputs(self):
        rows = OwnRows(bytes(ROWS.dev), bytes(ROWS.hist), bytes(ROWS.points))
        blk = world()
        self.add(blk, rows=rows)
        self.assertEqual(rows, ROWS)


class ShortTableTest(unittest.TestCase):
    def test_short_kinds(self):
        kinds = ["own", "loaned", "market", "agent", "left", "alien", "mismatch", "free"] * 5
        blk, _ = short_world(kinds)
        want = [{"loaned": "own", "agent": "market", "left": "unknown", "alien": "unknown",
                 "mismatch": "unknown"}.get(k, k) for k in kinds]
        self.assertEqual(U.short_kinds(bytes(blk), CLUB), want)

    def test_short_kinds_of_keys_with_the_record_word(self):
        # F-10: the game keys a row with the player's record word (high word kept); the
        # kind is read on the key's low u16, so the record word gives the kind of its
        # bare twin. A key whose high word is not the record's names no player: unknown,
        # as every high-word key was before F-10 (open for a game probe)
        kinds = ["hw_own", "hw_loaned", "hw_agent", "hw_left", "hw_bare", "hw_other", "own", "free"] * 5
        blk, _ = short_world(kinds)
        want = [{"hw_own": "own", "hw_loaned": "own", "hw_agent": "market", "hw_left": "unknown",
                 "hw_bare": "market", "hw_other": "unknown"}.get(k, k) for k in kinds]
        self.assertEqual(U.short_kinds(bytes(blk), CLUB), want)
        # the clubless high-word market row is the one the game's 02/07 fill made (dumps6\0278)
        blk = world()
        syncfake.put_player(blk, 19437, 40632, L.NO_TOKEN)
        put_word(blk, 19437, 0xE6FC4BED)
        put_row(blk, SHORT, 6, REAL_HIGH_KEY, b"\x14")
        self.assertEqual(U.short_kinds(bytes(blk), CLUB)[6], "market")
        put_word(blk, 19437, 19437)               # the same key, his record without the high word
        self.assertEqual(U.short_kinds(bytes(blk), CLUB)[6], "unknown")

    def test_a_loan_out_needs_its_status_row_and_the_club_as_owner(self):
        kinds = ["own"] * 40
        kinds[0] = "loaned"
        blk, keys = short_world(kinds)
        self.assertEqual(U.short_kinds(bytes(blk), CLUB)[0], "own")
        off = L.player_off(keys[0][0])
        for name, field, value in (("not on loan", L.PLAYER_LOAN_FLAG, 0),
                                   ("owner another club", L.PLAYER_PREV_CLUB, OTHER)):
            with self.subTest(name):
                b2 = bytearray(blk)
                if field == L.PLAYER_LOAN_FLAG:
                    b2[off + field] = value
                else:
                    struct.pack_into("<I", b2, off + field, value)
                self.assertEqual(U.short_kinds(bytes(b2), CLUB)[0], "unknown")
        with self.subTest("no status row"):           # then it is a market row
            b2 = bytearray(blk)
            put_status(b2, 1, FREE, L.STATUS_EMPTY)
            self.assertEqual(U.short_kinds(bytes(b2), CLUB)[0], "market")
        # F-12 (R120 S1): the loan mark is bit 0 of +0x11A (3, 5, 7: on loan and listed by
        # his borrower); with `L.LOAN_MARK_BIT0` False only 1, as before
        from unittest import mock
        for value in (2, 3, 4, 5, 6, 7):
            for mark in (True, False):
                with self.subTest(flag=value, bit0=mark), mock.patch.object(L, "LOAN_MARK_BIT0", mark):
                    b2 = bytearray(blk)
                    b2[off + L.PLAYER_LOAN_FLAG] = value
                    self.assertEqual(U.short_kinds(bytes(b2), CLUB)[0],
                                     "own" if mark and value & 1 else "unknown")

    def test_short_place_each_outcome(self):
        cases = (
            (["free"] * 6 + ["own"] * 34, ("free", 5)),
            (["own", "free", "market", "free"] + ["own"] * 36, ("free", 3)),
            (["own"] * 3 + ["market"] * 2 + ["alien"] + ["own"] * 34, ("market", 3)),
            (["own"] * 38 + ["loaned"] * 2, ("full", None)),
            (["own"] * 39 + ["left"], ("unknown", None)),
            (["alien"] + ["own"] * 39, ("unknown", None)),
        )
        for kinds, want in cases:
            with self.subTest(want=want):
                blk, _ = short_world(kinds)
                self.assertEqual(U.short_place(bytes(blk), CLUB), want)

    def test_missing_tables_each_outcome(self):
        def full(blk, start):
            for k in range(tbl(start)[2]):
                if key_at(blk, start, k) in L.ROW_FREE_KEYS:
                    put_row(blk, start, k, (3000 + k, 300000 + k))
        self.assertEqual(U.missing_tables(bytes(world()), CLUB), [])
        for kinds, want in ((["own"] * 40, [SHORT]), (["own"] * 39 + ["left"], [SHORT]),
                            (["own"] * 39 + ["market"], [])):
            with self.subTest(kinds=kinds[-1]):
                blk, _ = short_world(kinds)
                self.assertEqual(U.missing_tables(bytes(blk), CLUB), want)
        for starts in ((STATUS,), (COPY3,), (DEV, CONTRACTS, COPY1)):
            with self.subTest(starts=starts):
                blk = world()
                for s in starts:
                    full(blk, s)
                self.assertEqual(U.missing_tables(bytes(blk), CLUB), list(starts))
        blk, _ = short_world(["own"] * 40)
        full(blk, SPELLS)
        self.assertEqual(U.missing_tables(bytes(blk), CLUB), [SHORT, SPELLS])


class OverwrittenMarketRowsTest(unittest.TestCase):
    """Task 14-1 (rulings R61 (4), R63 (6)): the market rows of the short table a write
    overwrites, the kinds read before the write."""

    def test_add_over_a_full_market_table_gives_one_entry(self):
        kinds = ["own"] * 40
        kinds[2] = kinds[7] = "market"
        kinds[4] = "alien"
        blk, keys = short_world(kinds)
        before = bytes(blk)
        after = bytearray(blk)
        U.add(after, *NEW, ROWS, L.STATUS_BOUGHT, DATE, CLUB, TPL)
        after = bytes(after)
        self.assertEqual(U.overwritten_market_rows(before, after, CLUB), [(2, keys[2], NEW)])
        # a market row and an unknown row changed by hand: only the market one is told
        other = bytearray(after)
        put_row(other, SHORT, 7, (1234, 4321), b"\x14")
        put_row(other, SHORT, 4, (1235, 4322), b"\x14")
        self.assertEqual(U.overwritten_market_rows(before, bytes(other), CLUB),
                         [(2, keys[2], NEW), (7, keys[7], (1234, 4321))])
        # the kinds are read in `before`, never in `after` (there row 2 is the newcomer's)
        self.assertEqual(U.short_kinds(after, CLUB)[2], "unknown")

    def test_add_into_a_free_row_gives_none(self):
        kinds = ["own"] * 30 + ["market"] * 5 + ["free"] * 5
        blk, _keys = short_world(kinds)
        before = bytes(blk)
        after = bytearray(blk)
        U.add(after, *NEW, ROWS, L.STATUS_BOUGHT, DATE, CLUB, TPL)
        self.assertEqual(U.overwritten_market_rows(before, bytes(after), CLUB), [])
        self.assertEqual(U.overwritten_market_rows(before, before, CLUB), [])

    def test_inputs_unchanged(self):
        kinds = ["own"] * 40
        kinds[2] = "market"
        blk, _keys = short_world(kinds)
        after = bytearray(blk)
        U.add(after, *NEW, ROWS, L.STATUS_BOUGHT, DATE, CLUB, TPL)
        b0, a0 = bytes(blk), bytes(after)
        U.overwritten_market_rows(blk, after, CLUB)                 # bytearrays, read only
        self.assertEqual((bytes(blk), bytes(after)), (b0, a0))


class TemplateTest(unittest.TestCase):
    def test_template_of_is_the_first_squad_player_with_every_fill_row(self):
        blk = world()
        lacking, second = (901, 90001), (902, 90002)
        for slot, pid in (lacking, second):
            syncfake.put_player(blk, slot, pid, CLUB)
        syncfake.put_squad(blk, CLUB, [lacking, TPL, second])
        for start, _, _, rule in L.USER_TABLES:
            if rule == "fill":
                put_row(blk, start, 1, second, b"\x01")
                if start != SPELLS:
                    put_row(blk, start, 2, lacking, b"\x01")
        self.assertEqual(U.template_of(bytes(blk), CLUB), TPL)
        self.assertEqual(U.template_of(bytes(blk), CLUB, leave_out={TPL[1]}), second)
        with self.assertRaises(SyncError):
            U.template_of(bytes(blk), CLUB, leave_out=(TPL[1], second[1]))
        with self.assertRaises(SyncError):
            U.template_of(bytes(blk), OTHER)


class RemoveTest(unittest.TestCase):
    P = (700, 70000)

    def world(self) -> bytearray:
        blk = world()
        syncfake.put_player(blk, *self.P, CLUB)
        for start, _, _, rule in L.USER_TABLES:
            if rule == "fill":
                put_row(blk, start, 1, self.P, b"\x5A" * 0x2000)
        put_row(blk, SHORT, 38, self.P, b"\x30\x00\x31\x54")
        # SPELLS: the table's last row is free with 0xFFFF markers; POINTS: the last row is used
        put_row(blk, SPELLS, 39, FREE, b"\xFF\xFF\x00\x00" * 0x57F)
        put_row(blk, POINTS, 39, (3999, 399999), b"\x01")
        # CONTRACTS: the last row keyed (0, 0), free but not the game's free key
        put_row(blk, CONTRACTS, 39, (0, 0), b"\x01\x02")
        # COPY2: rows 0 (template), 1 (P), 2, 3 used; COPY3: P in its last row
        put_row(blk, COPY2, 1, self.P, b"\x5A")
        put_row(blk, COPY2, 2, (801, 80001), b"\x02" * 0x64)
        put_row(blk, COPY2, 3, (802, 80002), b"\x03" * 0x64)
        put_row(blk, COPY3, 39, self.P, b"\x5A")
        # status: template C0, P C1, then two more and the empty rows
        put_status(blk, 1, self.P, 0xC1)
        put_status(blk, 2, (801, 80001), 0xC0)
        put_status(blk, 3, (802, 80002), 0xC2)
        return blk

    def test_remove_resets_fill_rows_and_closes_compact(self):
        blk = self.world()
        before = bytes(blk)
        U.remove(blk, *self.P)
        for start in (STATS, DEV, HIST):
            with self.subTest(table=hex(start)):
                last = tbl(start)[2] - 1
                self.assertEqual(blk[row_off(start, 1):row_off(start, 2)],
                                 before[row_off(start, last):row_off(start, last) + tbl(start)[1]])
        self.assertEqual((key_at(blk, SPELLS, 1), body_at(blk, SPELLS, 1)), (FREE, body_at(before, SPELLS, 39)))
        self.assertEqual((key_at(blk, POINTS, 1), body_at(blk, POINTS, 1)), (FREE, bytes(0x2C)))
        # as tables_remove: only (0xFFFF, 0) in the last row makes it the empty row
        self.assertEqual((key_at(blk, CONTRACTS, 1), body_at(blk, CONTRACTS, 1)), (FREE, bytes(0x10)))
        self.assertEqual((key_at(blk, SHORT, 38), body_at(blk, SHORT, 38)), (FREE, bytes(0x10)))
        self.assertEqual([key_at(blk, COPY2, k) for k in range(5)], [TPL, (801, 80001), (802, 80002), FREE, FREE])
        self.assertEqual(body_at(blk, COPY2, 1), b"\x02" * 0x64)
        self.assertEqual((key_at(blk, COPY2, 39), body_at(blk, COPY2, 39)), (FREE, bytes(0x64)))
        self.assertEqual((key_at(blk, COPY3, 39), body_at(blk, COPY3, 39)), (FREE, bytes(0x64)))
        self.assertEqual((key_at(blk, STATUS, 1), blk[row_off(STATUS, 1) + L.STATUS_REL]), (self.P, 0xC3))
        self.assertEqual(U.rows_of(bytes(blk), *self.P), [STATUS])

    def test_remove_of_a_player_without_rows_changes_nothing(self):
        blk = self.world()
        before = bytes(blk)
        U.remove(blk, *NEW)
        self.assertEqual(bytes(blk), before)

    def test_loan_out_keeps_fill_rows_and_moves_status_to_the_end(self):
        blk = self.world()
        before = bytes(blk)
        U.loan_out(blk, *self.P)
        for start, _, n, rule in L.USER_TABLES:
            if rule in ("fill", "short"):
                lo, hi = start, start + tbl(start)[1] * n
                self.assertEqual(blk[lo:hi], before[lo:hi], hex(start))
        self.assertEqual([key_at(blk, COPY2, k) for k in range(4)], [TPL, (801, 80001), (802, 80002), FREE])
        self.assertEqual(key_at(blk, COPY3, 39), FREE)
        # the status row after the last used row (status != C7), the others closed up, C2
        self.assertEqual([key_at(blk, STATUS, k) for k in range(5)],
                         [TPL, (801, 80001), (802, 80002), self.P, FREE])
        self.assertEqual([blk[row_off(STATUS, k) + L.STATUS_REL] for k in range(5)],
                         [0xC0, 0xC0, 0xC2, 0xC2, L.STATUS_EMPTY])
        self.assertEqual(body_at(blk, STATUS, 3)[:4], body_at(before, STATUS, 1)[:4])

    def test_loan_out_with_no_status_row_other_than_c7_raises(self):
        # Task 11 review M2: his status row the only row and itself C7: no last used row,
        # SyncError (not ValueError from max()), `out` unchanged (his compact row too)
        blk = free_world()
        put_status(blk, 3, self.P, L.STATUS_EMPTY)
        put_row(blk, COPY2, 0, self.P, b"\x5A")
        put_row(blk, COPY2, 1, (801, 80001), b"\x02")
        before = bytes(blk)
        with self.assertRaises(SyncError) as e:
            U.loan_out(blk, *self.P)
        self.assertIn("0x%X" % STATUS, str(e.exception))
        self.assertEqual(bytes(blk), before)

    def test_set_status(self):
        blk = self.world()
        before = bytes(blk)
        U.set_status(blk, *self.P, L.STATUS_BOUGHT)
        self.assertEqual(blk[row_off(STATUS, 1) + L.STATUS_REL], 0xC1)
        U.set_status(blk, *self.P, L.STATUS_LEFT)
        self.assertEqual(syncfake.diff_ranges(before, blk), [(row_off(STATUS, 1) + 0x0C, row_off(STATUS, 1) + 0x0D)])
        blk2 = self.world()
        before = bytes(blk2)
        with self.assertRaises(SyncError):
            U.set_status(blk2, *NEW, L.STATUS_BOUGHT)
        self.assertEqual(bytes(blk2), before)


class HighWordKeyTest(unittest.TestCase):
    """F-10 (ruling R102): a player's rows keyed with his record word (`clubs.record_word`:
    slot in the low u16, his career's high word above), as the game keys them. Every
    reader matches a row by the key's low u16 and the id, when the key's u32 is the bare
    slot or that record word; `add` writes the record word of the block it writes into.
    The high word is made up (`HW`): no career's value is assumed."""
    P = (700, 70000)

    def world(self, word=None) -> bytearray:
        """`RemoveTest.world` with P's record word `word` (default `HW | 700`) and every
        row of his keyed with it."""
        word = HW | self.P[0] if word is None else word
        blk = world()
        syncfake.put_player(blk, *self.P, CLUB)
        put_word(blk, self.P[0], word)
        key = (word, self.P[1])
        for start, _, _, rule in L.USER_TABLES:
            if rule == "fill":
                put_row(blk, start, 1, key, b"\x5A" * 0x2000)
        put_row(blk, SHORT, 38, key, b"\x30\x00\x31\x54")
        put_row(blk, COPY2, 1, key, b"\x5A")
        put_row(blk, COPY2, 2, (801, 80001), b"\x02" * 0x64)
        put_row(blk, COPY3, 39, key, b"\x5A")
        put_status(blk, 1, key, 0xC1)
        put_status(blk, 2, (801, 80001), 0xC0)
        put_status(blk, 3, (802, 80002), 0xC2)
        return blk

    def test_rows_of_and_own_rows_find_the_rows_keyed_with_the_record_word(self):
        blk = self.world()
        mine = [t[0] for t in L.USER_TABLES if t[0] != COPY1]
        self.assertEqual(U.rows_of(bytes(blk), *self.P), mine)
        for start, k in ((DEV, 1), (HIST, 1), (POINTS, 1)):
            put_row(blk, start, k, (HW | self.P[0], self.P[1]),
                    {DEV: ROWS.dev, HIST: ROWS.hist, POINTS: ROWS.points}[start])
        self.assertEqual(U.own_rows(bytes(blk), *self.P), ROWS)
        self.assertEqual(U.status_of(bytes(blk), *self.P), [0xC1])
        # the id still decides, and the slot is the low u16 only
        self.assertEqual(U.rows_of(bytes(blk), self.P[0], self.P[1] + 1), [])
        self.assertEqual(U.rows_of(bytes(blk), HW | self.P[0], self.P[1]), [])

    def test_a_bare_key_is_still_his(self):
        # rows written with the bare slot (the product before F-10) stay his: as before
        blk = self.world(word=self.P[0])
        put_word(blk, self.P[0], HW | self.P[0])
        self.assertEqual(U.rows_of(bytes(blk), *self.P), [t[0] for t in L.USER_TABLES if t[0] != COPY1])

    def test_a_key_whose_high_word_is_not_the_records_is_no_row_of_his(self):
        # not settled by the dumps (every high-word key there is its slot's record word):
        # left as before F-10, no row of anyone, never changed (open for a game probe)
        for name, record in (("another high word", (HW + 0x10000) | self.P[0]), ("no high word", self.P[0]),
                             ("record of another slot", HW | (self.P[0] + 1))):
            with self.subTest(name):
                blk = self.world()
                put_word(blk, self.P[0], record)
                self.assertEqual(U.rows_of(bytes(blk), *self.P), [])
                self.assertEqual(U.status_of(bytes(blk), *self.P), [])
                before = bytes(blk)
                U.remove(blk, *self.P)
                U.loan_out(blk, *self.P)
                self.assertEqual(bytes(blk), before)
                with self.assertRaises(SyncError):
                    U.set_status(blk, *self.P, L.STATUS_LEFT)
                self.assertEqual(U.short_kinds(bytes(blk), CLUB)[38], "unknown")

    def test_the_slot_range_guard_at_the_last_slot(self):
        # F-10 review m-1 (mutant B8, `slot <= PLAYER_COUNT`): a key's low u16 is a player's
        # slot only below PLAYER_COUNT. The last slot keyed with its record word is his; a
        # key with a high word whose low u16 is PLAYER_COUNT (0x676B) or past it names no
        # player: "unknown", no row of anyone, and no record word is read for it (that read
        # raises). A bare key past the last slot is "unknown" too, as before F-10
        last = L.PLAYER_COUNT - 1
        blk = world()
        syncfake.put_player(blk, last, 70001, OTHER)
        put_word(blk, last, HW | last)
        keys = {10: (HW | last, 70001), 11: (HW | L.PLAYER_COUNT, 70002),
                12: (HW | (L.PLAYER_COUNT + 1), 70003), 13: (L.PLAYER_COUNT, 70004)}
        self.assertEqual(keys[11][0], 0x5A5A676B)
        for k, key in keys.items():
            put_row(blk, SHORT, k, key, b"\x30")
            put_row(blk, SPELLS, k, key, b"\x5A")
        self.assertEqual(U.short_kinds(bytes(blk), CLUB)[10:14], ["market", "unknown", "unknown", "unknown"])
        self.assertEqual(U.rows_of(bytes(blk), last, 70001), [t[0] for t in L.USER_TABLES if t[0] in (SHORT, SPELLS)])
        for slot, pid in ((L.PLAYER_COUNT, 70002), (L.PLAYER_COUNT + 1, 70003), (last, 70002), (last, 70003)):
            with self.subTest(slot=slot, pid=pid):
                self.assertEqual(U.rows_of(bytes(blk), slot, pid), [])
        self.assertEqual(U.rows_of(bytes(blk), *TPL), [t[0] for t in L.USER_TABLES if t[0] != COPY1])
        self.assertEqual(U.short_place(bytes(blk), CLUB), ("free", 38))

    def test_remove_with_rows_keyed_with_the_record_word(self):
        blk = self.world()
        U.remove(blk, *self.P)
        for start in (STATS, DEV, HIST, POINTS, SPELLS, CONTRACTS, SHORT):
            k = 38 if start == SHORT else 1
            self.assertEqual(key_at(blk, start, k), FREE, hex(start))
        self.assertEqual([key_at(blk, COPY2, k) for k in range(3)], [TPL, (801, 80001), FREE])
        self.assertEqual(key_at(blk, COPY3, 39), FREE)
        self.assertEqual((key_at(blk, STATUS, 1), blk[row_off(STATUS, 1) + L.STATUS_REL]),
                         ((HW | self.P[0], self.P[1]), L.STATUS_LEFT))
        self.assertEqual(U.rows_of(bytes(blk), *self.P), [STATUS])

    def test_loan_out_with_rows_keyed_with_the_record_word(self):
        blk = self.world()
        before = bytes(blk)
        U.loan_out(blk, *self.P)
        self.assertEqual(blk[DEV:DEV + 0x170 * 82], before[DEV:DEV + 0x170 * 82])
        self.assertEqual([key_at(blk, COPY2, k) for k in range(3)], [TPL, (801, 80001), FREE])
        self.assertEqual([key_at(blk, STATUS, k) for k in range(5)],
                         [TPL, (801, 80001), (802, 80002), (HW | self.P[0], self.P[1]), FREE])
        self.assertEqual(blk[row_off(STATUS, 3) + L.STATUS_REL], L.STATUS_LOAN_IN)

    def test_set_status_on_a_row_keyed_with_the_record_word(self):
        blk = self.world()
        before = bytes(blk)
        U.set_status(blk, *self.P, L.STATUS_LEFT)
        self.assertEqual(syncfake.diff_ranges(before, blk),
                         [(row_off(STATUS, 1) + L.STATUS_REL, row_off(STATUS, 1) + L.STATUS_REL + 1)])
        self.assertEqual(U.status_of(bytes(blk), *self.P), [L.STATUS_LEFT])

    def test_add_writes_the_newcomers_record_word(self):
        blk = world()
        put_word(blk, NEW[0], HW | NEW[0])
        before = bytes(blk)
        U.add(blk, *NEW, ROWS, L.STATUS_BOUGHT, DATE, CLUB, TPL)
        changed = [(SHORT, 38), (STATUS, 1), (COPY1, 0)] + [
            (t, 1) for t in (STATS, DEV, HIST, POINTS, SPELLS, CONTRACTS, COPY2, COPY3)]
        assert_only_rows_changed(self, before, blk, changed)
        for t, k in changed:
            self.assertEqual(key_at(blk, t, k), (HW | NEW[0], NEW[1]), hex(t))
        self.assertEqual(U.rows_of(bytes(blk), *NEW), [t[0] for t in L.USER_TABLES])
        self.assertEqual(body_at(blk, DEV, 1), ROWS.dev)
        self.assertEqual(body_at(blk, SHORT, 38), bytes([L.NEWCOMER_SHORT]) + bytes(0x0F))
        # with a record word of no high word, that word: the bare slot
        blk = world()
        put_word(blk, NEW[0], NEW[0])
        U.add(blk, *NEW, ROWS, L.STATUS_BOUGHT, DATE, CLUB, TPL)
        self.assertEqual(key_at(blk, DEV, 1), NEW)

    def test_add_without_a_record_word_of_his_slot_writes_the_bare_slot(self):
        # the record word does not name his slot (a block taken mid-load holds 0 there):
        # not settled, the bare slot as before F-10
        for word in (0, HW | (NEW[0] + 1)):
            with self.subTest(word=hex(word)):
                blk = world()
                put_word(blk, NEW[0], word)
                U.add(blk, *NEW, ROWS, L.STATUS_BOUGHT, DATE, CLUB, TPL)
                self.assertEqual([key_at(blk, t, 1) for t in (STATS, DEV, CONTRACTS)], [NEW] * 3)

    def test_add_refuses_a_newcomer_already_keyed_with_his_record_word(self):
        # R52: no second row for him
        cases = {"status": [(STATUS, 3)], "short": [(SHORT, 7)], "both": [(SPELLS, 4), (STATUS, 3)]}
        for name, rows in cases.items():
            with self.subTest(name):
                blk = world()
                put_word(blk, NEW[0], HW | NEW[0])
                key = (HW | NEW[0], NEW[1])
                for t, k in rows:
                    if t == STATUS:
                        put_status(blk, k, key, L.STATUS_LEFT)
                    else:
                        put_row(blk, t, k, key, b"\x01")
                before = bytes(blk)
                with self.assertRaises(SyncError) as e:
                    U.add(blk, *NEW, ROWS, L.STATUS_BOUGHT, DATE, CLUB, TPL)
                self.assertEqual(str(e.exception),
                                 "newcomer_has_rows " + " ".join("0x%X" % t for t, _ in sorted(rows)))
                self.assertEqual(bytes(blk), before)

    def test_a_template_keyed_with_the_record_word(self):
        # TPL's entry and rows with his record word: he is the template, his bodies copied
        blk = world()
        word = HW | TPL[0]
        put_word(blk, TPL[0], word)
        syncfake.put_squad(blk, CLUB, [(word, TPL[1])])
        for start, _, _, rule in L.USER_TABLES:
            if rule == "fill" or start in (COPY2, COPY3):
                put_row(blk, start, 0, (word, TPL[1]))
        self.assertEqual(U.template_of(bytes(blk), CLUB), TPL)
        U.add(blk, *NEW, ROWS, L.STATUS_BOUGHT, DATE, CLUB, TPL)
        self.assertEqual(body_at(blk, SPELLS, 1), tpl_body(SPELLS))
        self.assertEqual(body_at(blk, COPY2, 1), tpl_body(COPY2))


class BudgetTest(unittest.TestCase):
    def budget(self, value: int) -> bytearray:
        blk = world()
        struct.pack_into("<i", blk, L.BUDGET_OFF, value)
        return blk

    def read(self, blk) -> int:
        return struct.unpack_from("<i", blk, L.BUDGET_OFF)[0]

    def test_budget_add_in_units(self):
        for yen, units in ((600_000_000, 48_000), (20_000_000, 1_600), (0, 0), (12_500, 1),
                           (-20_000_000, -1_600), (-270_000_000, -21_600), (-12_500, -1)):
            with self.subTest(yen=yen):
                blk = self.budget(1_000)
                U.budget_add(blk, yen)
                self.assertEqual(self.read(blk), 1_000 + units)

    def test_budget_add_refuses_an_amount_not_in_units(self):
        # R76 (M-8, 14-3 deferred (b)): the recording paths refuse such an amount since R75;
        # the writer is the backstop, never a floor (before: rounded down, R46)
        for yen in (20_010_000, 12_499, 1, -20_010_000, -12_499, -1):
            with self.subTest(yen=yen):
                blk = self.budget(1_000)
                before = bytes(blk)
                with self.assertRaisesRegex(SyncError, "not a multiple of"):
                    U.budget_add(blk, yen)
                self.assertEqual(bytes(blk), before)

    def test_budget_add_outside_an_i32_raises(self):
        for start, yen in ((2**31 - 2, 25_000), (-2**31 + 1, -25_000)):
            with self.subTest(start=start):
                blk = self.budget(start)
                before = bytes(blk)
                with self.assertRaises(SyncError):
                    U.budget_add(blk, yen)
                self.assertEqual(bytes(blk), before)
        blk = self.budget(2**31 - 2)
        U.budget_add(blk, 12_500)
        self.assertEqual(self.read(blk), 2**31 - 1)


# -- goldens ---------------------------------------------------------------------------

def table_ranges() -> list[tuple[int, int]]:
    return sorted((s, s + st * n) for s, st, n, _ in L.USER_TABLES)


def where(off: int) -> str:
    for s, st, n, _ in L.USER_TABLES:
        if s <= off < s + st * n:
            return "0x%X (table 0x%X row %d +0x%X)" % (off, s, (off - s) // st, (off - s) % st)
    return "0x%X" % off


class GoldenFillRowsTest(unittest.TestCase):
    """Golden `deal_s11_rows`: França's rows (stage 11), with the short table at 0x1674DA8."""

    @golden.needs("deal_s11_rows")
    def test_deal_s11_rows(self):
        c = golden.case("deal_s11_rows")
        pre, written = golden.load(c["live_before"]), golden.load(c["written"])
        slot, pid = 1184, 151794
        rows = U.own_rows(golden.load(c["rows_from"][str(pid)]), slot, pid)
        # (1) as dumped: rows 0-5 free, no short row for him
        out = bytearray(pre)
        with self.assertRaises(SyncError) as e:
            U.fill_rows(out, slot, pid, rows)
        self.assertIn("0x1674DA8", str(e.exception))
        self.assertEqual(bytes(out), pre)
        self.assertEqual([k for k in range(40) if key_at(pre, SHORT, k) in L.ROW_FREE_KEYS], list(range(6)))
        # (2) row 5 keyed first, then his rows
        copy = bytearray(pre)
        put_row(copy, SHORT, 5, (slot, pid), b"")
        out = bytearray(copy)
        U.fill_rows(out, slot, pid, rows)
        expect = bytearray(copy)
        for start, k in ((DEV, 66), (HIST, 66), (POINTS, 34)):
            self.assertEqual(rows_keyed(pre, start, slot, pid), [k])
            lo = row_off(start, k)
            expect[lo:lo + tbl(start)[1]] = written[lo:lo + tbl(start)[1]]
        self.assertEqual(rows_keyed(pre, STATS, slot, pid), [34])
        lo = row_off(STATS, 34)
        expect[lo + 8:lo + 0x2C] = bytes(0x24)
        lo = row_off(SHORT, 5)
        expect[lo + 8:lo + 0x18] = bytes([0x1E]) + bytes(0x0F)
        self.assertEqual(out[TOOLS_SPOT[0]:TOOLS_SPOT[1]], pre[TOOLS_SPOT[0]:TOOLS_SPOT[1]])
        self.assertNotEqual(written[TOOLS_SPOT[0]:TOOLS_SPOT[1]], pre[TOOLS_SPOT[0]:TOOLS_SPOT[1]])
        diffs = syncfake.diff_ranges(bytes(expect), bytes(out))
        self.assertEqual(diffs, [], [where(lo) for lo, _ in diffs[:10]])


class GoldenUserTablesTest(unittest.TestCase):
    """R37 / R48 on the user tables of six deal goldens: the result of the functions on
    `live_before`, in the recipe's order, against `written` (Task 11's own check)."""

    def template(self, block: bytes, tid: int) -> tuple[int, int]:
        """The template's (slot, id) from his key in the user tables."""
        found = {key_at(block, s, k) for s, _, n, _ in L.USER_TABLES for k in range(n)
                 if key_at(block, s, k)[1] == tid}
        self.assertEqual(len(found), 1, found)
        return found.pop()

    def check(self, cid: str, club: int, steps, short_rows=None, spot=False):
        """`steps`: ("remove" | "loan_out", slot, id) or ("add", slot, id, rows, status).
        `short_rows`: the measured short row of each newcomer, in order."""
        c = golden.case(cid)
        x, w = golden.load(c["live_before"]), golden.load(c["written"])
        self.assertEqual(blockmap.user_club_token(x), club)
        date = blockmap.current_date(x)
        tpl = self.template(x, c["template"]) if c.get("template") else None
        e = bytearray(x)
        short = bytearray(x[SHORT:STATS])                 # the short table by the rule
        newcomers, got_rows = [], []
        for op, slot, pid, *rest in steps:
            self.assertEqual(clubs.player_id(x, slot), pid)
            if op == "remove":
                U.remove(e, slot, pid)
                for k in rows_keyed(x, SHORT, slot, pid):
                    short[0x18 * k:0x18 * k + 0x18] = struct.pack("<II", *FREE) + bytes(0x10)
            elif op == "loan_out":
                U.loan_out(e, slot, pid)
            else:
                rows, status = rest
                free = [k for k in range(40) if struct.unpack_from("<II", short, 0x18 * k) in L.ROW_FREE_KEYS]
                self.assertTrue(free)
                k = max(free)
                got_rows.append(k)
                short[0x18 * k:0x18 * k + 0x18] = struct.pack("<II", slot, pid) + bytes([0x1E]) + bytes(0x0F)
                self.assertIsNone(U.add(e, slot, pid, rows, status, date, club, tpl))
                newcomers.append((slot, pid, rows))
        if short_rows is not None:
            self.assertEqual(got_rows, short_rows)
        # (2)(i) the short table by the rule
        self.assertEqual(bytes(e[SHORT:STATS]), bytes(short))
        # (2)(ii) the newcomer bodies; their rows masked in (1)
        masked = [(SHORT, STATS)]
        for slot, pid, rows in newcomers:
            for (start, lo, hi), body in zip(L.OWN_ROWS, (rows.dev, rows.hist, rows.points)):
                [k] = rows_keyed(e, start, slot, pid)
                self.assertEqual(body_at(e, start, k), body)
                masked.append((row_off(start, k), row_off(start, k) + tbl(start)[1]))
            [k] = rows_keyed(e, STATS, slot, pid)
            self.assertEqual(body_at(e, STATS, k), bytes(0x24))
            masked.append((row_off(STATS, k), row_off(STATS, k) + 0x2C))
        # (2)(iii) the tools' write at the old origin is not reproduced
        if spot:
            self.assertEqual(e[TOOLS_SPOT[0]:TOOLS_SPOT[1]], x[TOOLS_SPOT[0]:TOOLS_SPOT[1]])
            self.assertNotEqual(w[TOOLS_SPOT[0]:TOOLS_SPOT[1]], x[TOOLS_SPOT[0]:TOOLS_SPOT[1]])
            masked.append(TOOLS_SPOT)
        # (1) every other byte of the user tables equals `written`
        bad = []
        for lo, hi in table_ranges():
            for a, b in syncfake.diff_ranges(bytes(e[lo:hi]), w[lo:hi]):
                a, b = a + lo, b + lo
                if not any(m0 <= a and b <= m1 for m0, m1 in masked):
                    bad.append((a, b))
        self.assertEqual(bad, [], "%s: %s" % (cid, [(where(a), b - a) for a, b in bad[:12]]))
        # (3) nothing outside the user tables
        edges = [0] + [v for r in table_ranges() for v in r] + [len(x)]
        for lo, hi in zip(edges[::2], edges[1::2]):
            self.assertTrue(e[lo:hi] == x[lo:hi], "%s: changed outside the tables 0x%X..0x%X" % (cid, lo, hi))
        return e

    @golden.needs("deal_s8_d2")
    def test_deal_s8_d2(self):
        rows = U.own_rows(golden.load("s8_S_load"), 9829, 41011)
        self.check("deal_s8_d2", 0x001F4023, [("add", 9829, 41011, rows, L.STATUS_BOUGHT)], short_rows=[27])

    @golden.needs("deal_s18_loan_ba")
    def test_deal_s18_loan_ba(self):
        rows = U.own_rows(golden.load("s18_S3_0827"), 9827, 166143)
        self.check("deal_s18_loan_ba", 0x001F4023, [("add", 9827, 166143, rows, L.STATUS_LOAN_IN)],
                   short_rows=[5], spot=True)

    @golden.needs("deal_s8_slave_loans")
    def test_deal_s8_slave_loans(self):
        src = golden.load("s8_L1_pre")
        steps = [("add", slot, pid, U.own_rows(src, slot, pid), L.STATUS_LOAN_IN)
                 for slot, pid in ((1192, 170711), (1201, 182082))]
        self.check("deal_s8_slave_loans", 0x0422013B, steps, short_rows=[6, 5], spot=True)

    @golden.needs("deal_s8_slave")
    def test_deal_s8_slave(self):
        c = golden.case("deal_s8_slave")
        x, master, b = golden.load(c["live_before"]), golden.load(c["master"]), c["b"]
        leavers = {41011: "remove", 184019: "remove", 112461: "loan_out"}
        status = {139830: L.STATUS_BOUGHT, 179091: L.STATUS_BOUGHT, 160615: L.STATUS_LOAN_IN}
        steps = [(leavers[pid], slot, pid) for slot, pid in clubs.squad(x, b) if pid in leavers]
        self.assertEqual(len(steps), 3)
        new = [(slot, pid) for slot, pid in clubs.squad(master, b) if pid in status]
        self.assertEqual([pid for _, pid in new], [139830, 179091, 160615])
        steps += [("add", slot, pid, U.own_rows(golden.load(c["rows_from"][str(pid)]), slot, pid), status[pid])
                  for slot, pid in new]
        self.check("deal_s8_slave", b, steps)

    @golden.needs("deal_s8_d1")
    def test_deal_s8_d1(self):
        self.check("deal_s8_d1", 0x001F4023, [("remove", 1186, 139830)])

    @golden.needs("deal_s8_d4")
    def test_deal_s8_d4(self):
        self.check("deal_s8_d4", 0x001F4023, [("loan_out", 1191, 160615)])


# -- real data (spike dumps read in place, read only) ----------------------------------

def spike_block(test: unittest.TestCase, rel: str) -> bytes:
    spike = real_spike_dir()
    path = spike / rel if spike else None
    if path is None or not path.is_file():
        test.skipTest("spike dump %s not found (set %s)" % (rel, SPIKE_ENV))
    return zlib.decompress(path.read_bytes())


ROMA, BENEVENTO, WREXHAM = 0x001F4023, 0x0422013B, 0x05ED410F


class RealShortTableTest(unittest.TestCase):
    def test_short_place_as_the_game(self):
        for rel, club, place in ((r"dumps6\0038_20260831_s.bin.z", ROMA, ("free", 6)),
                                 (r"dumps18\0007_20260805_t.bin.z", ROMA, ("free", 5))):
            with self.subTest(rel):
                blk = spike_block(self, rel)
                self.assertEqual(blockmap.user_club_token(blk), club)
                self.assertEqual(U.short_place(blk, club), place)
        # Benevento 22/01/2027: full; the game put De Schutter over W. Aaban's row 0 (market)
        before = spike_block(self, r"dumps10\0127_20270122_t.bin.z")
        self.assertEqual(blockmap.user_club_token(before), BENEVENTO)
        self.assertEqual(U.short_place(before, BENEVENTO), ("market", 0))
        aaban = key_at(before, SHORT, 0)
        after = spike_block(self, r"dumps10\0128_20270123_t.bin.z")
        self.assertEqual(key_at(after, SHORT, 0), (10399, clubs.player_id(after, 10399)))
        self.assertEqual(clubs.player_club(after, 10399), BENEVENTO)
        tables = [t for t in U.rows_of(before, *aaban) if t != SHORT]
        self.assertTrue(tables)
        for start in tables:
            self.assertEqual(rows_keyed(after, start, *aaban), rows_keyed(before, start, *aaban), hex(start))
        self.assertEqual(U.rows_of(after, *aaban), tables)

    def test_short_table_kinds_on_real_worlds(self):
        # F-10: the rows keyed with a clubless player's record word, high word kept, are
        # market rows (R48); before F-10 they were "unknown" (dumps6\0278 row 6, dumps17\0088
        # row 6, dumps13\0534 rows 0 and 4, dumps20\0815 rows 0, 1, 26). No row is unknown
        cases = ((r"dumps18\0208_20270101_s.bin.z", ROMA, {"own": 34, "market": [0, 1, 2, 3, 4, 5]}),
                 (r"dumps6\0278_20270702_t.bin.z", ROMA,
                  {"own": 27, "market": [0, 1, 2, 3, 4, 5, 6, 14, 15, 26, 27, 32, 33]}),
                 (r"dumps17\0088_20270702_t.bin.z", ROMA, {"own": 30, "market": [0, 1, 2, 3, 4, 5, 6, 15, 27, 32]}),
                 (r"dumps13\0534_20270810_t.bin.z", ROMA,
                  {"own": 30, "market": [0, 1, 2, 3, 4, 5, 6, 15, 27, 32]}),
                 # stage 20, the owner's Roma + Wrexham career: high word 0xE656, Wrexham's tables
                 (r"dumps20\0815_20270706_t.bin.z", WREXHAM,
                  {"own": 26, "market": [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 26, 31, 35]}))
        for rel, club, want in cases:
            with self.subTest(rel):
                self.check(spike_block(self, rel), want, club)
        with self.subTest("s13_L1_loan_m_pre"):
            if not golden.available("deal_s13_loan"):
                self.skipTest("golden case deal_s13_loan not available")
            self.check(golden.load("s13_L1_loan_m_pre"), {"own": 33, "market": [0, 1, 2, 3, 4, 5, 6]})

    def check(self, blk: bytes, want: dict, club: int = ROMA):
        self.assertEqual(blockmap.user_club_token(blk), club)
        kinds = U.short_kinds(blk, club)
        self.assertEqual(kinds.count("own"), want["own"])
        self.assertEqual([k for k, v in enumerate(kinds) if v == "market"], want["market"])
        self.assertEqual([k for k, v in enumerate(kinds) if v == "unknown"], want.get("unknown", []))
        self.assertEqual(kinds.count("free"), 0)
        self.assertEqual(U.short_place(blk, club), ("market", want["market"][0]))

    def test_a_kept_status_row_after_a_loan_end(self):
        # R52: Mannini's loan to Roma ended 31/12; his status row stays in Roma's table
        blk = spike_block(self, r"dumps18\0208_20270101_s.bin.z")
        self.assertEqual(clubs.player_id(blk, 9827), 166143)
        self.assertEqual(U.rows_of(blk, 9827, 166143), [STATUS])


class RealHighWordKeyTest(unittest.TestCase):
    """F-10 (ruling R102) on stored dumps read in place: rows keyed with the record word,
    in two careers (high word 0xE6FC of stages 1-19, 0xE656 of stage 20)."""
    # (dump, club, row of the short table, slot, id, his record word)
    KEYED = ((r"dumps6\0278_20270702_t.bin.z", ROMA, 6, 19437, 40632, 0xE6FC4BED),
             (r"dumps13\0534_20270810_t.bin.z", ROMA, 0, 20474, 104097, 0xE6FC4FFA),
             (r"dumps13\0534_20270810_t.bin.z", ROMA, 4, 21091, 116060, 0xE6FC5263),
             (r"dumps20\0815_20270706_t.bin.z", WREXHAM, 0, 20945, 113758, 0xE65651D1))
    # (dump, club, slot, id, record word) of a high-word player of an AI club with no row
    UNKEYED = ((r"dumps6\0278_20270702_t.bin.z", ROMA, 19410, 17554, 0xE6FC4BD2),
               (r"dumps20\0815_20270706_t.bin.z", WREXHAM, 19504, 47124, 0xE6564C30))

    def test_a_row_keyed_with_the_record_word_is_found(self):
        for rel, club, k, slot, pid, word in self.KEYED:
            with self.subTest(rel=rel, row=k):
                blk = spike_block(self, rel)
                self.assertEqual(key_at(blk, SHORT, k), (word, pid))
                self.assertEqual(clubs.record_word(blk, slot), word)
                self.assertEqual(clubs.player_club(blk, slot), L.NO_TOKEN)
                self.assertEqual(U.rows_of(blk, slot, pid), [SHORT, DEV, HIST])
                self.assertEqual(U.short_kinds(blk, club)[k], "market")

    def test_a_row_with_no_high_word_is_found(self):
        # the rows of a player whose record word is the bare slot: as before F-10
        blk = spike_block(self, r"dumps6\0278_20270702_t.bin.z")
        slot, pid = key_at(blk, SHORT, 0)
        self.assertEqual(clubs.record_word(blk, slot), slot)
        self.assertIn(SHORT, U.rows_of(blk, slot, pid))
        self.assertEqual(U.short_kinds(blk, ROMA)[0], "market")
        tpl = U.template_of(blk, ROMA)
        self.assertEqual(clubs.record_word(blk, tpl[0]), tpl[0])
        fill = {t[0] for t in L.USER_TABLES if t[3] == "fill"}
        self.assertLessEqual(fill, set(U.rows_of(blk, *tpl)))

    def test_a_high_word_newcomer_is_keyed_with_his_record_word(self):
        for rel, club, slot, pid, word in self.UNKEYED:
            with self.subTest(rel):
                blk = spike_block(self, rel)
                self.assertEqual((clubs.player_id(blk, slot), clubs.record_word(blk, slot)), (pid, word))
                self.assertEqual(U.rows_of(blk, slot, pid), [])
                out = bytearray(blk)
                market = U.short_place(blk, club)[1]
                got = U.add(out, slot, pid, ROWS, L.STATUS_BOUGHT, blockmap.current_date(blk), club,
                            U.template_of(blk, club))
                self.assertEqual(got, (market, *key_at(blk, SHORT, market)))
                self.assertEqual(U.rows_of(bytes(out), slot, pid), [t[0] for t in L.USER_TABLES])
                for start, _, n, _ in L.USER_TABLES:
                    mine = [key_at(out, start, k) for k in range(n) if key_at(out, start, k)[1] == pid]
                    self.assertEqual(mine, [(word, pid)], hex(start))       # never the bare slot

    def test_no_second_row_for_a_player_keyed_with_his_record_word(self):
        rel, club, _, slot, pid, _ = self.KEYED[0]
        blk = spike_block(self, rel)
        out = bytearray(blk)
        with self.assertRaises(SyncError) as e:
            U.add(out, slot, pid, ROWS, L.STATUS_BOUGHT, blockmap.current_date(blk), club,
                  U.template_of(blk, club))
        self.assertEqual(str(e.exception), "newcomer_has_rows 0x%X 0x%X 0x%X" % (SHORT, DEV, HIST))
        self.assertEqual(bytes(out), blk)

    def test_a_statistics_row_keyed_slot_zero_is_left_as_before(self):
        # dumps8\0080 (stage 8, Benevento, 13/10/2026): statistics row 1 keyed (0, 185002),
        # his slot 9809. It is the spike tools' short row written at the old origin
        # (TOOLS_SPOT holds key (1201, 182082), its last u32 0 over row 1's slot; 0079 held
        # (9809, 185002) there). Not a game key: F-10 leaves it unmatched, as before
        blk = spike_block(self, r"dumps8\0080_20261013_t.bin.z")
        self.assertEqual(key_at(blk, STATS, 1), (0, 185002))
        self.assertEqual(struct.unpack_from("<II", blk, TOOLS_SPOT[0]), (1201, 182082))
        self.assertEqual(blk[TOOLS_SPOT[1] - 4:TOOLS_SPOT[1]], bytes(4))
        self.assertEqual(clubs.player_id(blk, 9809), 185002)
        self.assertEqual(U.rows_of(blk, 9809, 185002), [t[0] for t in L.USER_TABLES if t[0] != STATS])
        self.assertEqual(U.rows_of(blk, 0, 185002), [STATS])


class RealOwnRowsTest(unittest.TestCase):
    def test_own_rows_b_to_a_of_stage_18(self):
        slave = spike_block(self, r"dumps18\S3_0827.bin.z")
        master = spike_block(self, r"dumps18\L3_rows_written.bin.z")
        for (slot, pid), in_slave, in_master in (((9827, 166143), [19, 19, 19], [66, 66, 34]),
                                                 ((9819, 147211), [11, 11, 11], [67, 67, 35])):
            with self.subTest(pid=pid):
                self.assertEqual(U.own_rows(slave, slot, pid), U.own_rows(master, slot, pid))
                self.assertEqual([rows_keyed(slave, t, slot, pid) for t, _, _ in L.OWN_ROWS],
                                 [[k] for k in in_slave])
                self.assertEqual([rows_keyed(master, t, slot, pid) for t, _, _ in L.OWN_ROWS],
                                 [[k] for k in in_master])


if __name__ == "__main__":
    unittest.main()
