import os, random, struct, unittest
from unittest import mock
from dualml import menustate, process
from dualml.menustate import MenuState, MenuReader, UNKNOWN
from tests.test_process import start, stop

HERE = os.path.dirname(__file__)
DATA = os.path.join(HERE, "data", "menu")
BASE = 0x140000000
C1_AT = BASE + 0x36F95E8
C2_AT = BASE + 0x372CFD8

T, F, N = True, False, None
# Expected (ready, on_advance, clear) per sample, from tests/data/menu/README.md.
EXPECTED = {
    "menu_avanzamento.bin": (T, T, T),
    "menu_avanzamento_roma.bin": (T, T, T),
    "menu_scheda2.bin": (T, F, T),
    "menu_sistema.bin": (T, F, T),
    "sottomenu_avanzamento.bin": (F, N, F),
    "sottomenu_sistema.bin": (F, N, F),
    "elenco_salva.bin": (F, N, N),
    "conferma_sovrascrivi.bin": (F, N, F),
    "finestra_uscita.bin": (F, N, F),
    "risultati_giornata.bin": (F, N, N),
    "classifica.bin": (F, N, N),
    "animazione_calendario.bin": (F, N, N),
    "messaggi.bin": (F, N, N),
    "menu_principale.bin": (F, N, F),
    "elenco_carica.bin": (F, N, N),
    "caricamento.bin": (F, N, N),
    "titolo.bin": (N, N, N),
}


def load(name):
    """Records (address, bytes) of a sample file (format in its README)."""
    with open(os.path.join(DATA, name), "rb") as f:
        data = f.read()
    out, i = [], 0
    while i < len(data):
        addr, n = struct.unpack_from("<QI", data, i)
        i += 12
        out.append((addr, data[i:i + n]))
        i += n
    return out


class Clock:
    def __init__(self, t=100.0):
        self.t = t
    def __call__(self):
        return self.t


class SampleProc:
    """Stands in for process.GameProcess: serves every record as its own
    region; reads must fall entirely inside one record."""
    def __init__(self, records, pid=4242, base=BASE):
        self.pid, self.base = pid, base
        self.mem = dict(records)
        self.searches = 0
        self.reads = 0
    def module_base(self):
        return self.base
    def read(self, addr, size):
        self.reads += 1
        for a, d in self.mem.items():
            if a <= addr and addr + size <= a + len(d):
                return d[addr - a:addr - a + size]
        return None
    def small_private_regions(self, max_size):
        self.searches += 1
        return [(a, len(d)) for a, d in self.mem.items() if len(d) <= max_size]

    # helpers for the tests
    def selectors(self):
        """Record addresses (selector - 8) of the selector records."""
        return [a for a, d in self.mem.items() if len(d) == 0xB0]
    def poke(self, addr, data):
        for a, d in self.mem.items():
            if a <= addr and addr + len(data) <= a + len(d):
                b = bytearray(d)
                b[addr - a:addr - a + len(data)] = data
                self.mem[a] = bytes(b)
                return
        raise KeyError(hex(addr))
    def set_counts(self, c1, c2):
        self.poke(C1_AT, struct.pack("<i", c1))
        self.poke(C2_AT, struct.pack("<i", c2))


def reader(name, clock=None, **kw):
    proc = SampleProc(load(name), **kw)
    return proc, MenuReader(proc, clock=clock or Clock())


def selector_record(source="menu_avanzamento.bin", index=0):
    """A selector record (head, method table, fields) taken from a sample."""
    return [d for a, d in load(source) if len(d) == 0xB0][index]


class SampleTest(unittest.TestCase):
    def test_every_sample_has_an_expectation(self):
        files = {f for f in os.listdir(DATA) if f.endswith(".bin")}
        self.assertEqual(files, set(EXPECTED))

    def test_each_sample(self):
        for name, want in EXPECTED.items():
            with self.subTest(name):
                proc, r = reader(name)
                self.assertEqual(r.read(), MenuState(*want))
                self.assertEqual(r.read(), MenuState(*want))   # held addresses: same answer

    def test_found_values(self):
        self.assertEqual(menustate.FOUND, {"ready": True, "on_advance": True, "clear": True})
        self.assertEqual(UNKNOWN, MenuState(None, None, None))

    def test_steady_menu_does_not_search_again(self):
        clock = Clock()
        proc, r = reader("menu_avanzamento.bin", clock)
        for _ in range(10):
            self.assertEqual(r.read(), MenuState(T, T, T))
            clock.t += 1
        self.assertEqual(proc.searches, 1)


class FoundGateTest(unittest.TestCase):
    def test_level_not_found_is_always_none(self):
        for key in ("ready", "on_advance", "clear"):
            found = dict(menustate.FOUND, **{key: False})
            with self.subTest(key), mock.patch.dict(menustate.FOUND, found):
                for name in ("menu_avanzamento.bin", "sottomenu_sistema.bin", "caricamento.bin"):
                    proc, r = reader(name)
                    self.assertIsNone(getattr(r.read(), key))

    def test_nothing_found_is_unknown_without_reading(self):
        with mock.patch.dict(menustate.FOUND, {"ready": False, "on_advance": False, "clear": False}):
            proc, r = reader("menu_avanzamento.bin")
            self.assertEqual(r.read(), UNKNOWN)
            self.assertEqual((proc.reads, proc.searches), (0, 0))


class BadReadTest(unittest.TestCase):
    def assertNoTrue(self, st):
        self.assertNotIn(True, (st.ready, st.on_advance, st.clear), st)

    def test_reads_returning_none(self):
        proc, r = reader("menu_avanzamento.bin")
        proc.read = lambda addr, size: None
        self.assertEqual(r.read(), UNKNOWN)

    def test_short_reads(self):
        proc, r = reader("menu_avanzamento.bin")
        real = proc.read
        proc.read = lambda addr, size: (real(addr, size) or b"")[:size - 1]
        self.assertEqual(r.read(), UNKNOWN)

    def test_module_base_unknown(self):
        proc, r = reader("menu_avanzamento.bin")
        proc.module_base = lambda: None
        self.assertEqual(r.read(), UNKNOWN)

    def test_check_fields_wrong(self):
        proc, r = reader("menu_avanzamento.bin")
        proc.poke(BASE + 0x36F95F0, struct.pack("<i", 255))      # c1 check != 256
        self.assertEqual(r.read(), UNKNOWN)
        proc, r = reader("menu_avanzamento.bin")
        proc.poke(BASE + 0x372CFD0, struct.pack("<Q", BASE + 0x2999880))  # c2 check
        self.assertEqual(r.read(), UNKNOWN)
        proc, r = reader("menu_avanzamento.bin", base=BASE + 0x10000)   # other module base
        self.assertEqual(r.read(), UNKNOWN)

    def test_check_fails_after_ready(self):
        proc, r = reader("menu_avanzamento.bin")
        self.assertEqual(r.read(), MenuState(T, T, T))
        proc.poke(BASE + 0x36F95F0, struct.pack("<i", 0))         # back to the title screen
        self.assertEqual(r.read(), UNKNOWN)

    def test_selector_fields_out_of_range(self):
        sel = SampleProc(load("menu_avanzamento.bin")).selectors()[0]
        for flag, index in ((1, 0), (0, 6), (0, -1), (2, 3), (0, 0x7FFFFFFF)):
            with self.subTest(flag=flag, index=index):
                proc, r = reader("menu_avanzamento.bin")
                proc.poke(sel + 0x98, struct.pack("<ii", flag, index))
                self.assertEqual(r.read(), MenuState(F, N, N))

    def test_bad_block_head_is_not_a_selector(self):
        sel = SampleProc(load("menu_avanzamento.bin")).selectors()[0]
        for head in (0xB4, 0xA3, 0x113, 0xB0, 0, 0xFFFFFFFFFFFFFFFF):
            with self.subTest(head=hex(head)):
                proc, r = reader("menu_avanzamento.bin")
                proc.poke(sel, struct.pack("<Q", head))
                self.assertEqual(r.read(), MenuState(F, N, N))

    def test_head_limits_accepted(self):
        sel = SampleProc(load("menu_avanzamento.bin")).selectors()[0]
        for head in (0xB3, 0xC3, 0x103):
            with self.subTest(head=hex(head)):
                proc, r = reader("menu_avanzamento.bin")
                proc.poke(sel, struct.pack("<Q", head))
                self.assertEqual(r.read(), MenuState(T, T, T))

    @staticmethod
    def with_low_nibble(proc, sel, nibble):
        """The selector record at `sel` with the low nibble of its head changed."""
        head = struct.unpack_from("<Q", proc.mem[sel], 0)[0]
        proc.poke(sel, struct.pack("<Q", (head & ~0xF) | nibble))
        return head

    def test_live_selector_whose_previous_block_is_free(self):
        # seen on the real game on 29/11/2026: the live row selector with
        # head 0xB2 / 0xC2 (bit 0, "previous block in use", clear)
        for name, want in EXPECTED.items():
            if want[0] is not True:
                continue
            with self.subTest(name):
                proc, r = reader(name)
                sel = proc.selectors()[0]
                self.assertEqual(self.with_low_nibble(proc, sel, 2) & 0xF, 3)
                self.assertEqual(r.read(), MenuState(*want))

    def test_head_with_bit_1_clear_is_not_a_selector(self):
        for name, want in EXPECTED.items():
            if want[0] is not True:
                continue
            for nibble in (1, 0):
                with self.subTest(name, nibble=nibble):
                    proc, r = reader(name)
                    self.with_low_nibble(proc, proc.selectors()[0], nibble)
                    self.assertEqual(r.read(), MenuState(F, N, N))   # as with no selector

    def test_two_selectors_one_head_ending_in_2(self):
        for name in ("sottomenu_avanzamento.bin", "sottomenu_sistema.bin"):
            for i in (0, 1):
                with self.subTest(name, changed=i):
                    proc, r = reader(name)
                    sels = proc.selectors()
                    self.assertEqual(len(sels), 2)
                    self.with_low_nibble(proc, sels[i], 2)
                    heads = sorted(struct.unpack_from("<Q", proc.mem[s], 0)[0] & 0xF for s in sels)
                    self.assertEqual(heads, [2, 3])
                    self.assertEqual(r.read(), MenuState(F, N, F))   # counted as two

    def test_misaligned_method_table_is_ignored(self):
        rec = selector_record()
        proc = SampleProc([(a, d) for a, d in load("caricamento.bin")]
                          + [(0x10000, b"\0\0\0\0" + rec)])     # selector at 0x1000C
        proc.set_counts(130, 57)
        self.assertEqual(MenuReader(proc, clock=Clock()).read(), MenuState(F, N, N))

    def test_garbage_never_true(self):
        rng = random.Random(7)
        for name in EXPECTED:
            for _ in range(20):
                recs = [(a, bytes(rng.randrange(256) for _ in d)) for a, d in load(name)]
                r = MenuReader(SampleProc(recs), clock=Clock())
                self.assertNoTrue(r.read())

    def test_garbage_in_selector_fields_only(self):
        rng = random.Random(11)
        for _ in range(200):
            proc, r = reader("menu_avanzamento.bin")
            sel = proc.selectors()[0]
            proc.poke(sel + 0x98, struct.pack("<ii", rng.randrange(-5, 10), rng.randrange(-5, 10)))
            st = r.read()
            flag, index = struct.unpack_from("<ii", proc.mem[sel], 0x98)
            if flag == 0 and 0 <= index <= 5:
                self.assertEqual(st, MenuState(T, index == 0, T))
            else:
                self.assertEqual(st, MenuState(F, N, N))

    def test_os_errors_never_raise(self):
        def boom(*a, **k):
            raise OSError("gone")
        for attr in ("module_base", "read", "small_private_regions"):
            with self.subTest(attr):
                proc, r = reader("menu_avanzamento.bin")
                setattr(proc, attr, boom)
                self.assertEqual(r.read(), UNKNOWN)

    def test_error_in_the_middle_of_a_search(self):
        proc, r = reader("menu_avanzamento.bin")
        def regions(max_size):
            yield 0x1000, 0x100
            raise OSError("VirtualQueryEx")
        proc.small_private_regions = regions
        self.assertEqual(r.read(), UNKNOWN)

    def test_any_exception_never_raises(self):
        proc, r = reader("menu_avanzamento.bin")
        proc.read = lambda addr, size: 12345          # not bytes at all
        self.assertEqual(r.read(), UNKNOWN)
        r = MenuReader(object(), clock=Clock())       # nothing a process has
        self.assertEqual(r.read(), UNKNOWN)


class StaleAddressTest(unittest.TestCase):
    """Review Focus 3: never 'yes' from an old address."""

    def setUp(self):
        self.clock = Clock()
        self.proc, self.r = reader("menu_avanzamento.bin", self.clock)
        self.assertEqual(self.r.read(), MenuState(T, T, T))
        self.assertEqual(self.proc.searches, 1)
        self.old = self.proc.selectors()[0]

    def test_gone_within_two_seconds_is_unknown_without_search(self):
        self.proc.poke(self.old, bytes(0xB0))              # block freed and cleared
        self.clock.t += 1.9
        self.assertEqual(self.r.read(), UNKNOWN)
        self.assertEqual(self.proc.searches, 1)
        self.assertEqual(self.r.read(), UNKNOWN)          # still nothing trustworthy held

    def test_gone_then_found_elsewhere(self):
        rec = self.proc.mem.pop(self.old)                  # another world loaded:
        self.proc.mem[0x30000000] = rec                    # same selector, new address
        self.clock.t += 2
        self.assertEqual(self.r.read(), MenuState(T, T, T))
        self.assertEqual(self.proc.searches, 2)
        self.proc.poke(0x30000000 + 0x9C, struct.pack("<i", 3))   # cursor moves: new address read
        self.assertEqual(self.r.read(), MenuState(T, F, T))

    def test_gone_and_not_found_is_unknown(self):
        del self.proc.mem[self.old]
        self.clock.t += 2
        self.assertEqual(self.r.read(), UNKNOWN)
        self.assertEqual(self.proc.searches, 2)
        st = self.r.read()                                 # nothing held: never ready
        self.assertIsNot(st.ready, True)
        self.assertEqual(st, MenuState(F, N, N))

    def test_old_address_with_freed_head_is_not_used(self):
        # the block was freed: the allocator changed its head, bytes otherwise intact
        self.proc.poke(self.old, struct.pack("<Q", 0xB0))
        self.clock.t += 0.5
        self.assertEqual(self.r.read(), UNKNOWN)
        self.clock.t += 2
        self.assertEqual(self.r.read(), UNKNOWN)            # searched: nothing live found again
        self.assertEqual(self.proc.searches, 2)
        self.assertEqual(self.r.read(), MenuState(F, N, N))  # from now on: nothing held

    def test_old_address_with_other_method_table_is_not_used(self):
        self.proc.poke(self.old + 8, struct.pack("<Q", BASE + 0x27C1AC8))
        self.assertEqual(self.r.read(), UNKNOWN)

    def test_short_read_of_held_selector(self):
        real = self.proc.read
        self.proc.read = lambda addr, size: real(addr, size)[:0x10] if addr == self.old else real(addr, size)
        self.assertEqual(self.r.read(), UNKNOWN)

    def test_new_pid_drops_everything(self):
        self.proc.pid = 5555                                # same object, other process
        self.clock.t += 0.1
        self.assertEqual(self.r.read(), MenuState(T, T, T))
        self.assertEqual(self.proc.searches, 2)            # searched at once, no 2 s wait

    def test_new_pid_rereads_module_base(self):
        self.proc.pid = 5555
        self.proc.base = BASE + 0x100000                    # counters now unreadable there
        self.assertEqual(self.r.read(), UNKNOWN)


class SearchRuleTest(unittest.TestCase):
    def test_empty_list_searches_every_two_seconds(self):
        clock = Clock()
        proc, r = reader("caricamento.bin", clock)
        times = [0, 0.5, 1.9, 2.0, 3.0, 3.99, 4.0, 4.5]
        searches = []
        for dt in times:
            clock.t = 100 + dt
            self.assertEqual(r.read(), MenuState(F, N, N))
            searches.append(proc.searches)
        self.assertEqual(searches, [1, 1, 1, 2, 2, 2, 3, 3])

    def test_empty_list_with_menu_counts_finds_the_row(self):
        clock = Clock()
        proc, r = reader("caricamento.bin", clock)
        proc.set_counts(130, 57)
        self.assertEqual(r.read(), MenuState(F, N, N))     # loading: no selector yet
        proc.mem[0x20000000] = selector_record()            # the row appears
        clock.t += 1
        self.assertEqual(r.read(), MenuState(F, N, N))     # not seen before the next search
        clock.t += 1
        self.assertEqual(r.read(), MenuState(T, T, T))
        self.assertEqual(proc.searches, 2)

    def test_other_counts_with_one_selector_search_for_the_second(self):
        clock = Clock()
        proc, r = reader("menu_avanzamento.bin", clock)
        self.assertEqual(r.read(), MenuState(T, T, T))
        proc.set_counts(137, 67)                            # submenu opened
        proc.mem[0x20000000] = selector_record("sottomenu_avanzamento.bin", 1)
        clock.t += 0.1
        self.assertEqual(r.read(), MenuState(F, N, N))     # counters alone say "not ready"
        self.assertEqual(proc.searches, 1)
        clock.t += 1.9
        self.assertEqual(r.read(), MenuState(F, N, F))     # second selector found
        self.assertEqual(proc.searches, 2)
        for _ in range(5):                                  # two held: no more searches
            clock.t += 2
            self.assertEqual(r.read(), MenuState(F, N, F))
        self.assertEqual(proc.searches, 2)

    def test_other_counts_with_one_selector_keep_searching(self):
        clock = Clock()
        proc, r = reader("classifica.bin", clock)
        for _ in range(4):
            self.assertEqual(r.read(), MenuState(F, N, N))
            clock.t += 1
        self.assertEqual(proc.searches, 2)                  # t = 0 and t = 2

    def test_submenu_closed_back_to_ready(self):
        clock = Clock()
        proc, r = reader("sottomenu_sistema.bin", clock)
        self.assertEqual(r.read(), MenuState(F, N, F))
        index = {a: struct.unpack_from("<i", proc.mem[a], 0x9C)[0] for a in proc.selectors()}
        self.assertEqual(sorted(index.values()), [0, 5])
        sub = [a for a, i in index.items() if i == 0][0]   # the row stays on «Sistema» (5)
        del proc.mem[sub]                                   # submenu closed
        proc.set_counts(130, 57)
        clock.t += 0.5
        self.assertEqual(r.read(), UNKNOWN)                 # held selector gone, no search yet
        clock.t += 1.5
        self.assertEqual(r.read(), MenuState(T, F, T))     # row on «Sistema»
        self.assertEqual(proc.searches, 2)

    def test_failing_search_is_also_rate_limited(self):
        clock = Clock()
        proc, r = reader("menu_avanzamento.bin", clock)
        calls = []
        def boom(max_size):
            calls.append(max_size)
            raise OSError("VirtualQueryEx")
        proc.small_private_regions = boom
        for _ in range(5):
            self.assertEqual(r.read(), UNKNOWN)
            clock.t += 0.6
        self.assertEqual(calls, [0x100000, 0x100000])       # t = 0 and t = 2.4

    def test_search_skips_unreadable_regions(self):
        proc, r = reader("menu_avanzamento.bin")
        regions = proc.small_private_regions
        proc.small_private_regions = lambda m: [(0x7000, 0x1000)] + regions(m)
        self.assertEqual(r.read(), MenuState(T, T, T))

    def test_clock_default_is_monotonic(self):
        import inspect, time
        self.assertIs(inspect.signature(MenuReader).parameters["clock"].default, time.monotonic)


class ProcessHelpersTest(unittest.TestCase):
    def test_module_base_and_regions_of_a_real_process(self):
        p = start("--empty")
        try:
            with process.GameProcess(p.pid) as g:
                base = g.module_base()
                self.assertIsInstance(base, int)
                self.assertEqual(g.read(base, 2), b"MZ")
                regions = list(g.small_private_regions(0x100000))
                self.assertTrue(regions)
                for b, s in regions:
                    self.assertLessEqual(s, 0x100000)
                    self.assertIsNotNone(g.read(b, min(s, 0x1000)))
        finally:
            stop(p)

    def test_closed_handle(self):
        p = start("--empty")
        g = process.GameProcess(p.pid)
        try:
            stop(p)
            g.close()
            self.assertIsNone(g.module_base())
            self.assertEqual(list(g.small_private_regions(0x100000)), [])
        finally:
            g.close()

    def test_real_process_without_the_game_is_unknown(self):
        p = start("--empty")
        try:
            with process.GameProcess(p.pid) as g:
                self.assertEqual(MenuReader(g).read(), UNKNOWN)
        finally:
            stop(p)


if __name__ == "__main__":
    unittest.main()
