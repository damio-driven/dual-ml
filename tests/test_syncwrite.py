import datetime, struct, unittest
from unittest import mock
from dualml import backups, blockmap, blockwrite, config, menustate, monitor, predump, syncwrite
from dualml.sync import layout as L, standings, verify
from tests import syncfake
from tests.test_blockwrite import FakeKernel32, HANDLE, PID

BASE = 0x2A0000000
READY = menustate.MenuState(True, True, True)
OTHER_CLUB = (1 << 14) | 1
PTR_LO, PTR_HI = blockmap.LIVE_POINTER_OFF, blockmap.LIVE_POINTER_OFF + blockmap.LIVE_POINTER_LEN


def _touches_pointer(lo, hi):
    return lo < PTR_HI and hi > PTR_LO


class WriteRangesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.block = bytes(range(256)) * (blockmap.SIZE // 256)

    def writer(self, **kw):
        self.k32 = FakeKernel32(**kw)
        return blockwrite.BlockWriter(PID, kernel32=self.k32)

    def test_write_ranges_writes_only_the_ranges(self):
        w = self.writer()
        ranges = [(0x10, 0x20), (0x1000, 0x1001), (PTR_LO - 0x10, PTR_LO), (PTR_HI, PTR_HI + 4)]
        self.assertTrue(w.write_ranges(BASE, self.block, ranges))
        self.assertEqual([(h, a, s, b) for h, a, s, b in self.k32.writes],
                         [(HANDLE, BASE + lo, hi - lo, self.block[lo:hi]) for lo, hi in ranges])

    def test_write_ranges_splits_long_ranges_in_chunks(self):
        w = self.writer()
        lo, hi = 0x10, 0x10 + 2 * blockwrite.CHUNK + 5
        self.assertTrue(w.write_ranges(BASE, self.block, [(lo, hi)]))
        self.assertEqual([(a, s) for _, a, s, _ in self.k32.writes],
                         [(BASE + lo, blockwrite.CHUNK),
                          (BASE + lo + blockwrite.CHUNK, blockwrite.CHUNK),
                          (BASE + lo + 2 * blockwrite.CHUNK, 5)])
        self.assertEqual(b"".join(b for _, _, _, b in self.k32.writes), self.block[lo:hi])

    def test_write_ranges_refuses_a_range_touching_the_pointer(self):
        for bad in ((PTR_LO, PTR_HI), (PTR_LO - 1, PTR_LO + 1), (PTR_HI - 1, PTR_HI),
                    (PTR_LO + 3, PTR_LO + 4), (0, blockmap.SIZE)):
            with self.subTest(bad=bad):
                w = self.writer()
                # a good range first: nothing at all is written
                self.assertFalse(w.write_ranges(BASE, self.block, [(0x10, 0x20), bad]))
                self.assertEqual(self.k32.writes, [])

    def test_write_ranges_refuses_bad_input(self):
        cases = {
            "empty range": (BASE, self.block, [(0x10, 0x20), (0x30, 0x30)]),
            "reversed range": (BASE, self.block, [(0x10, 0x20), (0x31, 0x30)]),
            "negative": (BASE, self.block, [(-1, 4)]),
            "past the block": (BASE, self.block, [(blockmap.SIZE - 4, blockmap.SIZE + 1)]),
            "not an int": (BASE, self.block, [(0x10, 0x20), (0x30, 0x40 + 0.0)]),
            "short data": (BASE, self.block[:-1], [(0x10, 0x20)]),
            "long data": (BASE, self.block + b"\0", [(0x10, 0x20)]),
            "no base": (0, self.block, [(0x10, 0x20)]),
        }
        for name, (base, data, ranges) in cases.items():
            with self.subTest(name):
                w = self.writer()
                self.assertFalse(w.write_ranges(base, data, ranges))
                self.assertEqual(self.k32.writes, [])

    def test_write_ranges_refuses_after_close(self):
        w = self.writer()
        w.close()
        self.assertFalse(w.write_ranges(BASE, self.block, [(0x10, 0x20)]))
        self.assertEqual(self.k32.writes, [])

    def test_write_ranges_stops_at_the_first_failure(self):
        ranges = [(0x10, 0x20), (0x100, 0x110), (0x200, 0x210), (0x300, 0x310)]
        for kw in ({"fail_at": 1}, {"short_at": 1}):
            with self.subTest(**kw):
                w = self.writer(**kw)
                self.assertFalse(w.write_ranges(BASE, self.block, ranges))
                self.assertEqual([a for _, a, _, _ in self.k32.writes], [BASE + 0x10, BASE + 0x100])


class FakeGame:
    """Stands in for the game of `syncwrite.write_block`: every call is logged
    in `log`, written ranges are applied to an in-memory copy."""
    def __init__(self, log, block, base=BASE, loads=None, menus=None, write_ok=True,
                 write_exc=None, readback="memory"):
        self.log, self.base = log, base
        self.memory = {base: bytes(block)}
        # one answer per call, in order; the last one is repeated
        self.loads = list(loads) if loads is not None else [(base, bytes(block))]
        self.menus = list(menus) if menus is not None else [READY]
        self.write_ok, self.write_exc, self.readback = write_ok, write_exc, readback
        self.writes = []

    @staticmethod
    def _next(answers):
        return answers.pop(0) if len(answers) > 1 else answers[0]

    def loaded(self):
        self.log.append("loaded")
        return self._next(self.loads)

    def menu(self):
        self.log.append("menu")
        return self._next(self.menus)

    def write_ranges(self, base, data, ranges):
        self.log.append("write_ranges")
        self.writes.append((base, list(ranges)))
        if self.write_exc:
            raise self.write_exc
        if self.write_ok:
            mem = bytearray(self.memory[base])
            for lo, hi in ranges:
                mem[lo:hi] = data[lo:hi]
            self.memory[base] = bytes(mem)
        return self.write_ok

    def read_block(self, base):
        self.log.append("read_block")
        if isinstance(self.readback, Exception):
            raise self.readback
        return self.memory.get(base) if self.readback == "memory" else self.readback


class FakePreDumps:
    """Stands in for predump.PreDumpStore: saves recorded, nothing on disk."""
    def __init__(self, log, exc=None, number=7):
        self.log, self.exc, self.number, self.saved = log, exc, number, []

    def save(self, role, club_token, club_name, block, date):
        self.log.append("predump save")
        if self.exc:
            raise self.exc
        self.saved.append((role, club_token, club_name, block, date))
        return predump.DumpInfo(self.number, role, club_token, club_name, date,
                                datetime.datetime(2026, 12, 1, 10, 0))


class FakeBackups:
    """Stands in for backups.BackupStore: creations recorded, nothing on disk."""
    def __init__(self, log, exc=None, number=12, none=False):
        self.log, self.exc, self.number, self.none, self.created = log, exc, number, none, []

    def create(self, reason):
        self.log.append("backup create")
        if self.exc:
            raise self.exc
        self.created.append(reason)
        if self.none:
            return None
        return backups.Version(self.number, datetime.datetime(2026, 12, 1, 10, 0), reason,
                               ("ML00000000", "ML00000001"), (), "unused")

    def list(self):
        """No copy listed (a listing that reads: R79 (5) holds only when it raises)."""
        return []


class WriteBlockTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        block = syncfake.blank_block()
        cls.token = blockmap.user_club_token(block)
        cls.expected = bytes(block)
        syncfake.put_player(block, 0, 5, cls.token)
        block[PTR_LO - 0x10:PTR_LO] = b"\x11" * 0x10    # right before the pointer
        block[PTR_HI:PTR_HI + 2] = b"\x22\x22"            # right after it
        cls.out = bytes(block)
        cls.diff = verify.diff_ranges(cls.expected, cls.out)
        other = bytearray(cls.expected)
        syncfake.set_date(other, datetime.date(2026, 8, 2))
        cls.other_date = bytes(other)

    def setUp(self):
        self.log = []
        self.predumps = FakePreDumps(self.log)
        self.backups = FakeBackups(self.log)

    def game(self, **kw):
        self.g = FakeGame(self.log, self.expected, **kw)
        return self.g

    def write(self, game=None, out=None, expected=None):
        return syncwrite.write_block(game if game is not None else self.game(),
                                     self.expected if expected is None else expected,
                                     self.out if out is None else out,
                                     role="slave", club_name="Club 0",
                                     predumps=self.predumps, backups=self.backups)

    def assert_refused(self, got, code):
        self.assertFalse(got.ok)
        self.assertFalse(got.wrote)
        self.assertEqual(got.code, code)
        self.assertEqual(self.g.writes, [])

    def test_constants(self):
        self.assertEqual(syncwrite.BACKUP_REASON, "prima della sincronizzazione")
        self.assertEqual(syncwrite.Outcome(True, False, "nothing"),
                         syncwrite.Outcome(True, False, "nothing", "", 0, 0, None, None, None))

    def test_happy_path_order(self):
        got = self.write()
        self.assertEqual(self.log, ["loaded", "menu", "predump save", "backup create",
                                    "loaded", "menu", "write_ranges", "read_block"])
        self.assertTrue(got.ok)
        self.assertTrue(got.wrote)
        self.assertEqual(got.code, "ok")
        self.assertGreaterEqual(len(self.diff), 3)
        self.assertEqual(got.ranges, len(self.diff))
        self.assertEqual(got.nbytes, sum(hi - lo for lo, hi in self.diff))
        self.assertEqual((got.dump, got.version), (7, 12))
        self.assertEqual(got.readback, self.out)
        self.assertEqual(self.g.writes, [(BASE, self.diff)])
        self.assertFalse(any(_touches_pointer(lo, hi) for lo, hi in self.g.writes[0][1]))
        self.assertTrue(any(hi == PTR_LO for lo, hi in self.diff))
        self.assertTrue(any(lo == PTR_HI for lo, hi in self.diff))
        self.assertEqual(self.g.memory[BASE], self.out)
        self.assertEqual(self.predumps.saved,
                         [("slave", self.token, "Club 0", self.expected, datetime.date(2026, 8, 1))])
        self.assertEqual(self.backups.created, ["prima della sincronizzazione"])

    def test_backup_none_is_fine(self):
        self.backups.none = True
        got = self.write()
        self.assertEqual((got.ok, got.wrote, got.code, got.version), (True, True, "ok", None))

    # Review Focus 1: the game changes between the recipe's dump and the write

    def test_block_changed_before_the_safety_copy(self):
        got = self.write(self.game(loads=[(BASE, self.other_date)]))
        self.assert_refused(got, "changed")
        self.assertEqual(self.log, ["loaded"])
        self.assertEqual(self.predumps.saved, [])
        self.assertEqual(self.backups.created, [])

    def test_block_changed_after_the_safety_copy(self):
        got = self.write(self.game(loads=[(BASE, self.expected), (BASE, self.other_date)]))
        self.assert_refused(got, "changed")
        self.assertEqual(self.log, ["loaded", "menu", "predump save", "backup create", "loaded"])
        self.assertEqual(len(self.predumps.saved), 1)

    def test_base_changed(self):
        got = self.write(self.game(loads=[(BASE, self.expected), (BASE + 0x1000, self.expected)]))
        self.assert_refused(got, "changed")
        self.assertNotIn("write_ranges", self.log)

    def test_two_loaded_worlds(self):
        got = self.write(self.game(loads=[None]))
        self.assert_refused(got, "no_world")
        self.assertEqual(self.log, ["loaded"])
        self.log.clear()
        # the second reading finds zero or several worlds: the block is not the same any more
        got = self.write(self.game(loads=[(BASE, self.expected), None]))
        self.assert_refused(got, "changed")
        self.assertNotIn("write_ranges", self.log)

    def test_menu_unknown_refuses(self):
        for menu in (menustate.UNKNOWN, None, menustate.MenuState(False, True, True),
                     menustate.MenuState(None, True, True),
                     menustate.MenuState(True, False, True),
                     menustate.MenuState(True, True, False)):
            with self.subTest(menu=menu):
                self.log.clear()
                got = self.write(self.game(menus=[menu]))
                self.assert_refused(got, "menu")
                self.assertEqual(self.log, ["loaded", "menu"])
                self.assertEqual(self.predumps.saved, [])

    def test_menu_ready_with_unknown_levels_writes(self):
        got = self.write(self.game(menus=[menustate.MenuState(True, None, None)]))
        self.assertEqual((got.ok, got.wrote, got.code), (True, True, "ok"))

    def test_menu_not_ready_at_the_second_reading(self):
        for second in (menustate.MenuState(False, None, False), menustate.UNKNOWN,
                       menustate.MenuState(True, True, False)):
            with self.subTest(second=second):
                self.log.clear()
                got = self.write(self.game(menus=[READY, second]))
                self.assert_refused(got, "menu")
                self.assertEqual(self.log, ["loaded", "menu", "predump save", "backup create",
                                            "loaded", "menu"])

    # the block to write

    def test_out_with_another_pointer_is_refused(self):
        out = bytearray(self.out)
        out[PTR_LO] ^= 0xFF
        got = self.write(self.game(), out=bytes(out))
        self.assert_refused(got, "bad_block")
        self.assertEqual(self.log, [])

    def test_out_of_another_club_is_refused(self):
        out = bytearray(self.out)
        syncfake.set_user(out, OTHER_CLUB)
        self.assertTrue(blockmap.is_consistent(out))
        got = self.write(self.game(), out=bytes(out))
        self.assert_refused(got, "bad_block")
        self.assertEqual(self.log, [])

    def test_out_not_a_block_is_refused(self):
        broken = bytearray(self.out)
        broken[L.DATE_OFF:L.DATE_OFF + 4] = b"\0\0\0\0"
        self.assertFalse(blockmap.is_consistent(broken))
        for name, out in (("short", self.out[:-1]), ("long", self.out + b"\0"),
                          ("inconsistent", bytes(broken)), ("none", None)):
            with self.subTest(name):
                self.log.clear()
                got = syncwrite.write_block(self.game(), self.expected, out, role="slave",
                                            club_name="Club 0", predumps=self.predumps,
                                            backups=self.backups)
                self.assert_refused(got, "bad_block")
                self.assertEqual(self.log, [])

    def test_nothing_to_write_makes_no_copy(self):
        got = self.write(self.game(), out=self.expected)
        self.assertEqual(got, syncwrite.Outcome(True, False, "nothing"))
        self.assertEqual(self.log, ["loaded", "menu"])
        self.assertEqual((self.predumps.saved, self.backups.created, self.g.writes), ([], [], []))

    # Review Focus 5: a safety copy that cannot be made, a write that fails

    def test_predump_failure_refuses(self):
        for exc in (OSError("predump non scrivibile"), ValueError("unknown role")):
            with self.subTest(exc=exc):
                self.log.clear()
                self.predumps.exc = exc
                got = self.write()
                self.assert_refused(got, "safety")
                self.assertIn(str(exc), got.detail)
                self.assertEqual(self.log, ["loaded", "menu", "predump save"])
                self.assertEqual(self.backups.created, [])

    def test_a_backup_held_by_another_program_is_told_plainly(self):
        # F-5b (R73 (4)): a copy that still fails after the retries: no raw WinError
        self.backups.exc = PermissionError(13, "Accesso negato", "C:\\x\\backups\\000012")
        got = self.write()
        self.assert_refused(got, "safety")
        self.assertEqual(got.detail, "il file 000012 è aperto in un altro programma")

    def test_backup_failure_refuses(self):
        self.backups.exc = OSError("unità di backup assente")
        got = self.write()
        self.assert_refused(got, "safety")
        self.assertIn("unità di backup assente", got.detail)
        self.assertEqual(got.dump, 7)
        self.assertEqual(self.log, ["loaded", "menu", "predump save", "backup create"])

    def test_failed_write_reports_and_does_not_retry(self):
        for kw in ({"write_ok": False}, {"write_exc": OSError("partial")}):
            with self.subTest(**kw):
                self.log.clear()
                got = self.write(self.game(**kw))
                self.assertFalse(got.ok)
                self.assertTrue(got.wrote)
                self.assertEqual(got.code, "write_failed")
                self.assertEqual(len(self.g.writes), 1)
                self.assertEqual(self.log[-1], "write_ranges")
                self.assertEqual((got.dump, got.version), (7, 12))

    # the intent record (ruling F3): on disk before the first byte

    def write_with(self, record, game=None):
        return syncwrite.write_block(game if game is not None else self.game(), self.expected,
                                     self.out, role="slave", club_name="Club 0",
                                     predumps=self.predumps, backups=self.backups,
                                     before_write=record)

    def test_before_write_runs_after_the_second_reading_and_before_the_write(self):
        seen = []

        def record(dump, version):
            self.log.append("before_write")
            seen.append((dump, version))
        got = self.write_with(record)
        self.assertEqual(self.log, ["loaded", "menu", "predump save", "backup create",
                                    "loaded", "menu", "before_write", "write_ranges", "read_block"])
        self.assertEqual(seen, [(7, 12)])
        self.assertEqual((got.ok, got.code), (True, "ok"))
        # no version made now: None is passed
        self.log.clear()
        seen.clear()
        self.backups.none = True
        self.write_with(record)
        self.assertEqual(seen, [(7, None)])

    def test_before_write_failure_is_a_safety_refusal_with_zero_writes(self):
        for exc, detail in ((OSError("disco pieno"), "disco pieno"), (ValueError(), "ValueError")):
            with self.subTest(exc=type(exc).__name__):
                self.log.clear()

                def record(dump, version):
                    self.log.append("before_write")
                    raise exc
                got = self.write_with(record)
                self.assert_refused(got, "record")
                self.assertEqual(got.detail, detail)
                self.assertEqual((got.dump, got.version), (7, 12))
                self.assertEqual(self.log[-1], "before_write")
                self.assertNotIn("write_ranges", self.log)

    def test_before_write_is_not_called_on_a_refusal(self):
        called = []
        record = lambda dump, version: called.append(dump)
        for game, out in ((self.game(loads=[(BASE, self.other_date)]), None),
                          (self.game(loads=[(BASE, self.expected), (BASE, self.other_date)]), None),
                          (self.game(menus=[READY, menustate.UNKNOWN]), None),
                          (self.game(), self.expected)):
            syncwrite.write_block(game, self.expected, out or self.out, role="slave",
                                  club_name="Club 0", predumps=self.predumps, backups=self.backups,
                                  before_write=record)
        self.predumps.exc = OSError("predump")
        self.write_with(record)
        self.assertEqual(called, [])

    def test_an_empty_error_text_gives_the_exception_name(self):
        self.predumps.exc = OSError()
        self.assertEqual(self.write().detail, "OSError")
        self.predumps.exc = None
        self.log.clear()
        self.assertEqual(self.write(self.game(write_exc=OSError())).detail, "OSError")

    def test_readback_mismatch_is_write_failed(self):
        for readback in (self.expected, None, OSError("gone")):
            with self.subTest(readback=type(readback).__name__):
                self.log.clear()
                got = self.write(self.game(readback=readback))
                self.assertEqual((got.ok, got.code), (False, "write_failed"))
                self.assertEqual(len(self.g.writes), 1)
                self.assertEqual(self.log[-2:], ["write_ranges", "read_block"])
                self.assertEqual(self.log.count("read_block"), 1)


REGION_BASE = 0x7FF4E5240000


class RegionGame(FakeGame):
    """A FakeGame that also holds the outside region at `region_base` (in the
    same `memory`). `regions`: the answers of `region()`, one per call, the
    last one repeated (None: the region in memory, as found now)."""
    def __init__(self, log, block, region, region_base=REGION_BASE, regions=None,
                 region_ok=True, region_exc=None, region_readback="memory", **kw):
        super().__init__(log, block, **kw)
        self.region_base = region_base
        self.memory[region_base] = bytes(region)
        self.regions = list(regions) if regions is not None else None
        self.region_ok, self.region_exc, self.region_readback = region_ok, region_exc, region_readback
        self.region_writes = []

    def region(self):
        self.log.append("region")
        if self.regions is None:
            return self.region_base, self.memory[self.region_base]
        return self._next(self.regions)

    def write_region_ranges(self, base, data, ranges):
        self.log.append("write_region_ranges")
        self.region_writes.append((base, list(ranges)))
        if self.region_exc:
            raise self.region_exc
        if self.region_ok:
            mem = bytearray(self.memory[base])
            for lo, hi in ranges:
                mem[lo:hi] = data[lo:hi]
            self.memory[base] = bytes(mem)
        return self.region_ok

    def read_region(self, base):
        self.log.append("read_region")
        if isinstance(self.region_readback, Exception):
            raise self.region_readback
        return self.memory.get(base) if self.region_readback == "memory" else self.region_readback


class FakeCopyStore:
    """Stands in for the store of the whole region before a write (`pair.WrittenStore`)."""
    def __init__(self, log, exc=None):
        self.log, self.exc, self.saved = log, exc, []

    def save(self, data):
        self.log.append("copy save")
        if self.exc:
            raise self.exc
        self.saved.append(bytes(data))
        return "sha"


def tables_pair():
    """(master region, live slave region, out): blocks 3 and 5 of 2026 differ and
    are listed in the slave's directory, block 7 is free in the slave and listed
    (all three COPY); block 9 is the master's but not listed (COPY_DIR); block 11
    holds another competition in the slave (SKIP)."""
    from tests.test_sync_standings import region
    directory = {2026: [3, 5, 7, 11]}
    slave = region({3: (0x12, 2026), 5: (0x52, 2026), 11: (0x99, 2026)}, fill=0x01,
                   directory=directory)
    master = region({3: (0x12, 2026), 5: (0x52, 2026), 7: (0x12, 2026), 9: (0x52, 2026),
                     11: (0x12, 2026)}, fill=0x22, directory=directory)
    out, _verdicts = standings.copy_tables(master, slave)
    return bytes(master), bytes(slave), bytes(out)


def whole(k):
    off = L.table_block_off(k)
    return off, off + L.TABLE_BLOCK_STRIDE


class WriteRegionTest(unittest.TestCase):
    """`write_region`: the outside region through the same order of checks as a block."""

    @classmethod
    def setUpClass(cls):
        cls.master, cls.expected, cls.out = tables_pair()
        other = bytearray(cls.expected)
        other[whole(3)[0] + 0x400] ^= 0xFF                # the game changed a table
        cls.other = bytes(other)

    def setUp(self):
        self.log = []
        self.copies = FakeCopyStore(self.log)
        self.backups = FakeBackups(self.log)

    def game(self, **kw):
        self.g = RegionGame(self.log, syncfake.blank_block(), self.expected, **kw)
        return self.g

    def write(self, game=None, out=None, expected=None, before_write=None, role="slave"):
        return syncwrite.write_region(game if game is not None else self.game(),
                                      self.expected if expected is None else expected,
                                      self.out if out is None else out, role=role,
                                      copy_store=self.copies, backups=self.backups,
                                      before_write=before_write)

    def assert_refused(self, got, code):
        self.assertEqual((got.ok, got.wrote, got.code), (False, False, code))
        self.assertEqual(self.g.region_writes, [])
        self.assertNotIn("write_region_ranges", self.log)
        self.assertEqual(self.g.memory[REGION_BASE], self.expected)

    def test_region_happy_path_order(self):
        seen = []

        def record(version):
            self.log.append("before_write")
            seen.append(version)
        got = self.write(before_write=record)
        self.assertEqual(self.log, ["region", "menu", "copy save", "backup create", "region", "menu",
                                    "before_write", "write_region_ranges", "read_region"])
        self.assertEqual((got.ok, got.wrote, got.code, got.version, got.dump), (True, True, "ok", 12, None))
        # whole COPY blocks only, in order: never the COPY_DIR block 9 nor the SKIP block 11
        self.assertEqual(self.g.region_writes, [(REGION_BASE, [whole(3), whole(5), whole(7)])])
        self.assertEqual((got.ranges, got.nbytes), (3, 3 * L.TABLE_BLOCK_STRIDE))
        self.assertEqual(self.g.memory[REGION_BASE], self.out)
        self.assertEqual(got.readback, self.out)
        self.assertEqual(self.copies.saved, [self.expected])
        self.assertEqual(self.backups.created, [syncwrite.BACKUP_REASON])
        self.assertEqual(seen, [12])
        # nothing of the block was touched
        self.assertEqual(self.g.writes, [])
        # without an intent record: the same order
        self.log.clear()
        self.assertEqual(self.write().code, "ok")
        self.assertEqual(self.log, ["region", "menu", "copy save", "backup create", "region", "menu",
                                    "write_region_ranges", "read_region"])

    # Review Focus 2: the region found twice, not found, or moved

    def test_region_changed_after_the_safety_copy(self):
        for name, second in (("other bytes", (REGION_BASE, self.other)),
                             ("moved", (REGION_BASE + 0x10000, self.expected)),
                             ("gone", None)):
            with self.subTest(name):
                self.log.clear()
                got = self.write(self.game(regions=[(REGION_BASE, self.expected), second]))
                self.assert_refused(got, "changed")
                self.assertEqual(self.log, ["region", "menu", "copy save", "backup create", "region"])
        # changed before the safety copy: no copy at all
        self.log.clear()
        self.copies.saved.clear()
        got = self.write(self.game(regions=[(REGION_BASE, self.other)]))
        self.assert_refused(got, "changed")
        self.assertEqual((self.log, self.copies.saved), (["region"], []))

    def test_region_moved_with_the_same_bytes_is_changed(self):
        # ruling R21: the caller's reading was at REGION_BASE; the gate finds the same
        # bytes elsewhere (a reload) at its first reading
        got = syncwrite.write_region(self.game(regions=[(REGION_BASE + 0x10000, self.expected)]),
                                     self.expected, self.out, role="slave", copy_store=self.copies,
                                     backups=self.backups, base=REGION_BASE)
        self.assert_refused(got, "changed")
        self.assertEqual(self.log, ["region"])
        self.assertEqual((self.copies.saved, self.backups.created), ([], []))
        # the same base: written
        self.log.clear()
        got = syncwrite.write_region(self.game(), self.expected, self.out, role="slave",
                                     copy_store=self.copies, backups=self.backups, base=REGION_BASE)
        self.assertEqual(got.code, "ok")

    def test_block_reloaded_after_the_safety_copy_is_changed(self):
        # ruling R23: a reload of the slave's own save gives back the same region at the
        # same base; the transplant is gone: checked right before the write
        answers = [False]

        def still_there():
            self.log.append("still_there")
            return answers[0]

        def record(version):
            self.log.append("before_write")
        got = syncwrite.write_region(self.game(), self.expected, self.out, role="slave",
                                     copy_store=self.copies, backups=self.backups,
                                     before_write=record, base=REGION_BASE, still_there=still_there)
        self.assert_refused(got, "changed")
        self.assertEqual(self.log, ["region", "menu", "copy save", "backup create", "region", "menu",
                                    "still_there"])
        # still there: the intent record and the write follow
        answers[0] = True
        self.log.clear()
        got = syncwrite.write_region(self.game(), self.expected, self.out, role="slave",
                                     copy_store=self.copies, backups=self.backups,
                                     before_write=record, base=REGION_BASE, still_there=still_there)
        self.assertEqual(got.code, "ok")
        self.assertEqual(self.log, ["region", "menu", "copy save", "backup create", "region", "menu",
                                    "still_there", "before_write", "write_region_ranges",
                                    "read_region"])

    def test_region_not_found(self):
        got = self.write(self.game(regions=[None]))
        self.assert_refused(got, "no_world")
        self.assertEqual(self.log, ["region"])
        self.assertEqual((self.copies.saved, self.backups.created), ([], []))

    def test_two_regions_found_is_no_world(self):
        # the real monitor and process: two regions of that size and magic, never a guess
        from tests.test_process import PRIVATE, RW, RegionProc
        mon = monitor.Monitor(config.default_config("."))
        mon._proc = RegionProc([(0x1000000, L.REGION_SIZE, RW, PRIVATE),
                                (0x2000000, L.REGION_SIZE, RW, PRIVATE)],
                               {0x1000000: self.expected, 0x2000000: self.expected})
        mon._pid = PID
        game = syncwrite.MonitorGame(mon)
        with mock.patch.object(syncwrite.blockwrite, "BlockWriter",
                               side_effect=AssertionError("opened")), \
                mock.patch.object(mon, "read_menu", side_effect=AssertionError("menu read")):
            got = self.write(game)
        self.assertEqual((got.ok, got.wrote, got.code), (False, False, "no_world"))
        self.assertEqual((self.copies.saved, self.backups.created), ([], []))

    def test_region_without_a_directory_is_no_world(self):
        # ruling R18: a lone allocation of that size and magic is not the tables region
        from tests.test_sync_standings import region
        free = bytearray(region({3: (0x12, 2026)}))
        for i in range(L.REGION_DIR_COUNT):
            for s in range(L.REGION_DIR_SEASONS):
                o = L.REGION_DIR_OFF + i * L.REGION_DIR_ENTRY + 4 + s * L.REGION_DIR_SEASON
                struct.pack_into("<I", free, o, L.REGION_DIR_FREE_ID)
        self.assertEqual(standings.directory_seasons(bytes(free)), {})
        # a zeroed directory parses as season 0: no season the game plays either
        zeroed = bytes(region({3: (0x12, 2026)}))
        self.assertEqual(list(standings.directory_seasons(zeroed)), [0])
        for bare in (bytes(free), zeroed):
            self.log.clear()
            got = self.write(self.game(regions=[(REGION_BASE, bare)]))
            self.assert_refused(got, "no_world")
            self.assertEqual(self.log, ["region"])

    def test_region_range_outside_copy_blocks_is_bad_block(self):
        def changed(at, data=b"\x5a"):
            out = bytearray(self.out)
            out[at:at + len(data)] = data
            return bytes(out)
        in_use_2026 = struct.pack("<HH", 0x52, 2026)
        cases = {
            "header": changed(L.REGION_MAGIC_OFF + 4),
            "directory": changed(L.REGION_DIR_OFF + 0x40),
            # block 9 in use but not listed in the slave's directory
            "COPY_DIR block": changed(whole(9)[0], in_use_2026),
            # block 13 free in both, its data changed
            "free block": changed(whole(13)[0] + 0x10),
            # block 11 of another competition in the slave
            "SKIP block": changed(whole(11)[0], in_use_2026),
            "block 600": changed(L.table_block_off(L.TABLE_BLOCKS_WRITABLE) + 4),
            "the end": changed(L.REGION_SIZE - 1),
            "short": self.out[:-1],
            "no magic": changed(L.REGION_MAGIC_OFF, b"\0"),
            "not bytes": None,
        }
        for name, out in cases.items():
            with self.subTest(name):
                self.log.clear()
                got = syncwrite.write_region(self.game(), self.expected, out, role="slave",
                                             copy_store=self.copies, backups=self.backups)
                self.assert_refused(got, "bad_block")
                self.assertEqual(self.log, [])
        # an expected region that is not one, and a write into the master
        for expected, role in ((self.expected[:-1], "slave"), (self.expected, "master")):
            self.log.clear()
            self.assert_refused(self.write(expected=expected, role=role), "bad_block")
            self.assertEqual(self.log, [])

    def test_region_menu_not_ready_refuses(self):
        for menus, log in (([menustate.UNKNOWN], ["region", "menu"]),
                           ([READY, menustate.MenuState(True, True, False)],
                            ["region", "menu", "copy save", "backup create", "region", "menu"])):
            with self.subTest(log=len(log)):
                self.log.clear()
                self.assert_refused(self.write(self.game(menus=menus)), "menu")
                self.assertEqual(self.log, log)

    def test_region_nothing_to_write_makes_no_copy(self):
        got = self.write(self.game(), out=self.expected)
        self.assertEqual(got, syncwrite.Outcome(True, False, "nothing"))
        self.assertEqual(self.log, ["region", "menu"])
        self.assertEqual((self.copies.saved, self.backups.created, self.g.region_writes), ([], [], []))

    def test_region_safety_copy_failure_refuses(self):
        self.copies.exc = OSError("disco pieno")
        got = self.write()
        self.assert_refused(got, "safety")
        self.assertEqual((got.detail, self.log[-1]), ("disco pieno", "copy save"))
        self.assertEqual(self.backups.created, [])
        self.copies.exc, self.backups.exc = None, OSError("unità assente")
        self.log.clear()
        self.assert_refused(self.write(), "safety")
        self.assertEqual(self.log[-1], "backup create")

        def record(version):
            raise OSError("sola lettura")
        self.backups.exc = None
        got = self.write(before_write=record)
        self.assert_refused(got, "record")
        self.assertEqual(got.detail, "sola lettura")

    def test_region_readback_mismatch_is_write_failed(self):
        for kw in ({"region_readback": self.expected}, {"region_readback": None},
                   {"region_readback": OSError("gone")}, {"region_ok": False},
                   {"region_exc": OSError("parziale")}):
            with self.subTest(kw=list(kw)):
                self.log.clear()
                got = self.write(self.game(**kw))
                self.assertEqual((got.ok, got.wrote, got.code), (False, True, "write_failed"))
                self.assertEqual(len(self.g.region_writes), 1)
                self.assertEqual(self.log.count("write_region_ranges"), 1)


class FakeMonitor:
    """Stands in for monitor.Monitor."""
    def __init__(self, base, block, pid=PID, menu=READY, region=None):
        self.base, self.block, self._pid, self.menu = base, block, pid, menu
        self.region, self.region_reads = region, 0

    def loaded_base(self): return self.base
    def read_loaded_block(self): return self.block if self.base is not None else None
    def read_menu(self): return self.menu
    def pid(self): return self._pid

    def read_region(self):
        self.region_reads += 1
        return self.region


class MonitorGameTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.block = bytes(syncfake.blank_block())

    def test_reads_through_the_monitor(self):
        g = syncwrite.MonitorGame(FakeMonitor(BASE, self.block))
        self.assertEqual(g.loaded(), (BASE, self.block))
        self.assertEqual(g.menu(), READY)
        self.assertEqual(g.read_block(BASE), self.block)
        self.assertIsNone(g.read_block(BASE + 0x1000))
        self.assertIsNone(syncwrite.MonitorGame(FakeMonitor(None, self.block)).loaded())
        self.assertIsNone(syncwrite.MonitorGame(FakeMonitor(BASE, None)).loaded())

    def test_write_opens_a_writer_for_the_one_call(self):
        k32 = FakeKernel32()
        made, real = [], blockwrite.BlockWriter
        def writer(pid):
            made.append(pid)
            return real(pid, kernel32=k32)
        g = syncwrite.MonitorGame(FakeMonitor(BASE, self.block))
        with mock.patch.object(syncwrite.blockwrite, "BlockWriter", writer):
            self.assertTrue(g.write_ranges(BASE, self.block, [(0x10, 0x20)]))
        self.assertEqual(made, [PID])
        self.assertEqual([(a, s) for _, a, s, _ in k32.writes], [(BASE + 0x10, 0x10)])
        self.assertEqual(k32.closed, [HANDLE])

    def test_write_without_a_game_writes_nothing(self):
        g = syncwrite.MonitorGame(FakeMonitor(BASE, self.block, pid=None))
        with mock.patch.object(syncwrite.blockwrite, "BlockWriter",
                               side_effect=AssertionError("opened")):
            self.assertFalse(g.write_ranges(BASE, self.block, [(0x10, 0x20)]))
            self.assertFalse(g.write_region_ranges(REGION_BASE, b"r", [whole(0)]))

    def test_region_reads_search_afresh_every_time(self):
        region = bytes(L.REGION_SIZE)
        mon = FakeMonitor(BASE, self.block, region=(REGION_BASE, region))
        g = syncwrite.MonitorGame(mon)
        self.assertEqual(g.region(), (REGION_BASE, region))
        self.assertEqual(g.read_region(REGION_BASE), region)
        self.assertIsNone(g.read_region(REGION_BASE + 0x10000))     # moved: not the region written
        self.assertEqual(mon.region_reads, 3)
        mon.region = None
        self.assertIsNone(g.region())
        self.assertIsNone(g.read_region(REGION_BASE))

    def test_region_write_opens_a_writer_for_the_one_call(self):
        k32 = FakeKernel32()
        made, real = [], blockwrite.BlockWriter

        def writer(pid):
            made.append(pid)
            return real(pid, kernel32=k32)
        region = bytes(L.REGION_SIZE)
        g = syncwrite.MonitorGame(FakeMonitor(BASE, self.block))
        with mock.patch.object(syncwrite.blockwrite, "BlockWriter", writer):
            self.assertTrue(g.write_region_ranges(REGION_BASE, region, [whole(2)]))
            # the writer's own bound: never the directory
            self.assertFalse(g.write_region_ranges(REGION_BASE, region, [(L.REGION_DIR_OFF, 0x100)]))
        self.assertEqual(made, [PID, PID])
        self.assertEqual([(a, s) for _, a, s, _ in k32.writes],
                         [(REGION_BASE + whole(2)[0], L.TABLE_BLOCK_STRIDE)])
        self.assertEqual(k32.closed, [HANDLE, HANDLE])


if __name__ == "__main__":
    unittest.main()
