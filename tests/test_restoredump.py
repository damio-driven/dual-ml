import datetime, os, struct, subprocess, sys, tempfile, unittest
from unittest import mock
from dualml import blockmap as bm, blockwrite, menustate, predump, process, restoredump as rd

D = datetime.date
ROMA = (125 << 14) | 0
FROSINONE = (126 << 14) | 1
BASE = 0x2A0000000
NOW = 1_800_000_000.0

# texts of the brief, verbatim
NOT_RUNNING = "Il gioco non è avviato."
ADMIN = "Avvia questo comando come amministratore."
NO_ML = ("Nessuna Master League caricata, oppure più di una: carica il mondo giusto e "
         "fermati sul menu.")
BAD_DUMP = "Dump n. %d non leggibile o alterato."
OTHER = "Il dump è di %s, nel gioco c'è %s: carica il mondo giusto."
MENU = "Il menu della Master League non è pronto."
LOCKED = "DualML sta eseguendo un passaggio automatico: aspetta che finisca."
IN_GAME = "Nel gioco: %s al %s"
IN_DUMP = "Nel dump:  %s al %s"
CANCELLED = "Annullato."
SAVED = "Blocco attuale salvato come dump n. %d."
DONE = ("Ripristino completato. Controlla il menu del gioco, poi salva dal gioco nello "
        "slot giusto.")
DONE_DIFF = ("Ripristino completato. Le date erano diverse: la classifica è rimasta quella "
             "di prima. Non salvare se tieni a questa carriera.")
FAILED = ("Ripristino NON riuscito: la memoria non corrisponde al dump. Per tornare "
          "indietro: ripristina il dump n. %d, oppure esci senza salvare e ricarica.")
# texts this task adds
USAGE = ("Uso: python -m dualml.restoredump [numero del dump | percorso di un file .bin.z] "
         "[--si]")
NO_DUMPS = "Nessun dump disponibile."
PROMPT = "Scrivi ripristina per scrivere il dump nel gioco: "
SAVE_FAILED = "Blocco attuale non salvato (%s): non scrivo nulla."
CHANGED = "Il gioco è cambiato mentre aspettavo la conferma: non scrivo nulla."
DATES_DIFFER = ("ATTENZIONE: le date sono diverse. Dopo il ripristino la classifica resterà "
                "quella della data caricata nel gioco fino al prossimo «avanti».")


def make_block(user, date):
    """A consistent block of the real size: two player records, the two
    clubs, the date and the user club. user 0xFFFFFFFF: the main-menu template."""
    buf = bytearray(bm.SIZE)
    for k in (0, 1):
        off = bm._PLAYERS_OFF + k * bm._PLAYER_STRIDE
        struct.pack_into("<II", buf, off, 1000 + k, 1000 + k)
        buf[off + 8:off + 12] = b"Nome"
    for i, (token, name) in enumerate(((ROMA, b"AS Roma"), (FROSINONE, b"Frosinone"))):
        off = bm._CLUBS_OFF + i * bm._CLUB_STRIDE
        struct.pack_into("<I", buf, off, token)
        buf[off + 4:off + 4 + len(name)] = name
    struct.pack_into("<HBB", buf, bm._DATE_OFF, date.year, date.month, date.day)
    struct.pack_into("<I", buf, bm._USER_CLUB_OFF, user)
    return bytes(buf)


GAME_BLOCK = make_block(ROMA, D(2026, 8, 5))       # loaded in the game
DUMP_BLOCK = make_block(ROMA, D(2026, 8, 12))      # the dump to restore
OTHER_BLOCK = make_block(FROSINONE, D(2026, 8, 9))
TEMPLATE = make_block(0xFFFFFFFF, D(2026, 7, 1))


def info(number=4, role="master", token=ROMA, name="AS Roma", date=D(2026, 8, 12)):
    return predump.DumpInfo(number, role, token, name, date,
                            datetime.datetime(2026, 11, 29, 14, 2, 33))


READY = menustate.MenuState(True, True, True)


class FakeGame:
    """Stands in for restoredump.RealGame: no process is opened."""
    def __init__(self, events, blocks=((BASE, GAME_BLOCK),), menu=READY, role="master",
                 open_exc=None, write_ok=True, write_exc=None, readback="written",
                 menus=None):
        self.events, self._blocks, self._menu, self.role = events, list(blocks), menu, role
        self.open_exc, self.write_ok, self.write_exc = open_exc, write_ok, write_exc
        self.readback, self.writes, self.closed, self.written = readback, [], 0, None
        # menus: one reading per call, in order (then `menu` again)
        self._menus = list(menus) if menus is not None else []

    def open(self):
        self.events.append("open")
        if self.open_exc:
            raise self.open_exc

    def blocks(self):
        return list(self._blocks)

    def menu(self):
        self.events.append("menu")
        return self._menus.pop(0) if self._menus else self._menu

    def role_of(self, token):
        self.events.append(("role", token))
        return self.role

    def write(self, base, data):
        self.events.append(("write", base))
        self.writes.append((base, data))
        if self.write_exc:
            raise self.write_exc
        if self.write_ok:
            self.written = data
        return self.write_ok

    def read_block(self, base):
        self.events.append(("read", base))
        return self.written if self.readback == "written" else self.readback

    def close(self):
        self.closed += 1


class FakeStore:
    """Stands in for predump.PreDumpStore: dumps in a dict, saves recorded."""
    def __init__(self, events, dumps=None, save_exc=None, next_number=7, on_save=None,
                 root=None):
        self.events, self.save_exc, self.next_number = events, save_exc, next_number
        self.dumps = {4: (DUMP_BLOCK, info())} if dumps is None else dumps
        self.saved, self.protected, self.on_save = [], [], on_save
        if root is not None:
            self.root = root

    def list(self):
        return [self.dumps[n][1] for n in sorted(self.dumps)]

    def load(self, number):
        return self.dumps.get(number)

    def save(self, role, club_token, club_name, block, date, protect=None):
        self.events.append("save")
        if self.save_exc:
            raise self.save_exc
        self.saved.append((role, club_token, club_name, block, date))
        self.protected.append(protect)
        if self.on_save:
            self.on_save()
        return info(self.next_number, role, club_token, club_name, date)


class RunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.lock = os.path.join(self.tmp.name, "auto.lock")
        patcher = mock.patch.object(rd, "LOCK_PATH", self.lock)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.events, self.out, self.asked, self.asked_at = [], [], [], []
        self.answer = "ripristina"

    def ask(self, prompt):
        self.asked.append(prompt)
        self.asked_at.append(len(self.out))
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer

    def run_rd(self, argv=("4",), game=None, store=None, **kw):
        self.game = game or FakeGame(self.events, **kw)
        self.store = store or FakeStore(self.events)
        return rd.run(list(argv), store=self.store, game=self.game, out=self.out.append,
                      ask=self.ask, clock=lambda: NOW)

    def write_lock(self, content):
        with open(self.lock, "w", encoding="utf-8") as f:
            f.write(content)

    def assert_refused(self, code, text):
        self.assertEqual(code, 1)
        self.assertEqual(self.out[-1], text)
        self.assertEqual(self.game.writes, [])
        self.assertNotIn("save", self.events)
        self.assertEqual(self.asked, [])

    # -- listing and usage ------------------------------------------------
    def test_no_arguments_lists_the_dumps(self):
        store = FakeStore(self.events, dumps={
            2: (DUMP_BLOCK, info(2, "slave", FROSINONE, "Frosinone", D(2026, 8, 9))),
            4: (DUMP_BLOCK, info())})
        code = self.run_rd([], store=store)
        self.assertEqual(code, 0)
        self.assertEqual(self.out, ["2  Frosinone  09/08/2026  14:02",
                                    "4  AS Roma  12/08/2026  14:02"])
        self.assertEqual(self.events, [])   # the game is not even opened

    def test_no_arguments_and_no_dumps(self):
        code = self.run_rd([], store=FakeStore(self.events, dumps={}))
        self.assertEqual((code, self.out), (0, [NO_DUMPS]))

    def test_wrong_usage_exits_2_without_opening_the_game(self):
        for argv in (["abc"], ["4", "5"], ["--forza"], ["--si"], ["-4"], ["4.5"],
                     [os.path.join(self.tmp.name, "dump.bin.z")],
                     [os.path.join(self.tmp.name, "000004.json")], ["٣"]):
            self.out.clear()
            with self.subTest(argv=argv):
                self.assertEqual(self.run_rd(argv), 2)
                self.assertEqual(self.out, [USAGE])
        self.assertEqual(self.events, [])

    def test_usage_text_is_italian_and_exact(self):
        self.assertEqual(rd.USAGE, USAGE)
        self.assertEqual((rd.NO_DUMPS, rd.PROMPT, rd.SAVE_FAILED, rd.CHANGED, rd.DATES_DIFFER),
                         (NO_DUMPS, PROMPT, SAVE_FAILED, CHANGED, DATES_DIFFER))
        self.assertEqual((rd.DONE, rd.DONE_OTHER_DATE), (DONE, DONE_DIFF))
        self.assertEqual(rd.LOCK_MAX_AGE, 300.0)

    # -- refusals, each with zero writes ------------------------------------
    def test_game_not_running(self):
        for exc in (rd.GameNotRunning(), process.ProcessGone("x")):
            self.events.clear()
            self.out.clear()
            with self.subTest(exc=exc):
                self.assert_refused(self.run_rd(open_exc=exc), NOT_RUNNING)
                self.assertEqual(self.game.closed, 1)

    def test_access_denied_asks_for_administrator(self):
        self.assert_refused(self.run_rd(open_exc=process.AccessDenied("x")), ADMIN)

    def test_main_menu_template_only_is_refused(self):
        self.assert_refused(self.run_rd(blocks=[(BASE, TEMPLATE)]), NO_ML)

    def test_no_block_or_unreadable_block(self):
        for blocks in ([], [(BASE, None)], [(BASE, GAME_BLOCK[:-1])]):
            self.out.clear()
            with self.subTest(n=len(blocks)):
                self.assert_refused(self.run_rd(blocks=blocks), NO_ML)

    def test_two_loaded_blocks_are_refused(self):
        self.assert_refused(self.run_rd(blocks=[(BASE, GAME_BLOCK), (BASE + bm.SIZE, GAME_BLOCK)]),
                            NO_ML)

    def test_template_beside_the_loaded_block_is_fine(self):
        code = self.run_rd(["4", "--si"], blocks=[(BASE - bm.SIZE, TEMPLATE), (BASE, GAME_BLOCK)])
        self.assertEqual(code, 0)
        self.assertEqual([b for b, _ in self.game.writes], [BASE])

    def test_missing_dump(self):
        self.assert_refused(self.run_rd(["9"]), BAD_DUMP % 9)

    def test_dump_that_is_not_a_consistent_block_is_refused(self):
        store = FakeStore(self.events, dumps={4: (bytes(bm.SIZE), info())})
        self.assert_refused(self.run_rd(store=store), BAD_DUMP % 4)

    def test_dump_whose_block_holds_another_club_is_refused(self):
        store = FakeStore(self.events, dumps={4: (OTHER_BLOCK, info())})
        self.assert_refused(self.run_rd(store=store), BAD_DUMP % 4)

    def test_altered_dump_on_disk_is_refused(self):
        root = os.path.join(self.tmp.name, "predump")
        real = predump.PreDumpStore(root)
        real.save("master", ROMA, "AS Roma", DUMP_BLOCK, D(2026, 8, 12))
        path = os.path.join(root, "000001.bin.z")
        with open(path, "r+b") as f:
            f.seek(100)
            b = f.read(1)
            f.seek(100)
            f.write(bytes([b[0] ^ 0xFF]))
        self.assert_refused(self.run_rd(["1"], store=real), BAD_DUMP % 1)

    def test_dump_of_the_other_world(self):
        store = FakeStore(self.events, dumps={4: (OTHER_BLOCK, info(
            4, "slave", FROSINONE, "Frosinone", D(2026, 8, 9)))})
        self.assert_refused(self.run_rd(store=store), OTHER % ("Frosinone", "AS Roma"))

    def test_menu_not_ready(self):
        self.assert_refused(self.run_rd(menu=menustate.MenuState(False, True, True)), MENU)

    def test_menu_unknown_does_not_refuse(self):
        for menu in (menustate.UNKNOWN, menustate.MenuState(None, False, False), None):
            self.events.clear()
            self.out.clear()
            with self.subTest(menu=menu):
                self.assertEqual(self.run_rd(["4", "--si"], menu=menu), 0)
                self.assertEqual(self.events.count("menu"), 3)   # unknown at all three
                self.assertEqual(len(self.game.writes), 1)

    # -- a ready first reading must stay ready right up to the write ------
    UNKNOWN_MENU = menustate.MenuState(None, None, None)

    def test_menu_ready_then_unknown_after_the_confirmation_refuses(self):
        for argv in (["4"], ["4", "--si"]):
            for second in (self.UNKNOWN_MENU, None):
                self.events.clear()
                self.out.clear()
                self.asked.clear()
                with self.subTest(argv=argv, second=second):
                    code = self.run_rd(argv, menus=[READY, second, READY])
                    self.assertEqual((code, self.out[-1]), (1, MENU))
                    self.assertEqual(self.game.writes, [])
                    self.assertNotIn("save", self.events)

    def test_menu_ready_then_unknown_right_before_the_write_refuses(self):
        for third in (self.UNKNOWN_MENU, None, menustate.MenuState(False, True, True)):
            self.events.clear()
            self.out.clear()
            with self.subTest(third=third):
                code = self.run_rd(["4", "--si"], menus=[READY, READY, third])
                self.assertEqual((code, self.out[-1]), (1, MENU))
                self.assertEqual(self.game.writes, [])
                # read after the preventive dump, right before the write
                self.assertEqual(self.events[-2:], ["save", "menu"])

    def test_menu_ready_at_all_three_readings_writes(self):
        self.assertEqual(self.run_rd(menus=[READY, READY, READY]), 0)
        self.assertEqual(self.events.count("menu"), 3)
        self.assertEqual(len(self.game.writes), 1)
        i = self.events.index(("write", BASE))
        self.assertEqual(self.events[i - 2:i], ["save", "menu"])   # the last read is the menu

    def test_menu_unknown_then_not_ready_right_before_the_write_refuses(self):
        code = self.run_rd(["4", "--si"], menus=[self.UNKNOWN_MENU, self.UNKNOWN_MENU,
                                                 menustate.MenuState(False, None, None)])
        self.assertEqual((code, self.out[-1]), (1, MENU))
        self.assertEqual(self.game.writes, [])

    def test_menu_unknown_then_ready_then_unknown_writes(self):
        # the first reading decides: unknown at the start is "not checked"
        menus = [self.UNKNOWN_MENU, READY, self.UNKNOWN_MENU]
        self.assertEqual(self.run_rd(["4", "--si"], menus=menus), 0)
        self.assertEqual(len(self.game.writes), 1)

    def test_young_lock_refuses(self):
        self.write_lock(repr(NOW - 299))
        self.assert_refused(self.run_rd(), LOCKED)

    def test_lock_dated_in_the_future_refuses(self):
        # the clock was set back after the window wrote it: still a run
        for content in (repr(NOW + 5), repr(NOW + 3600), "inf"):
            self.events.clear()
            self.out.clear()
            self.write_lock(content)
            with self.subTest(content=content):
                self.assert_refused(self.run_rd(), LOCKED)

    def test_old_or_strange_lock_does_not_refuse(self):
        for content in (repr(NOW - 301), repr(NOW - 300), "", "boh",
                        "nan", "-inf", "\xff\xfe"):
            self.events.clear()
            self.out.clear()
            self.write_lock(content)
            with self.subTest(content=content):
                self.assertEqual(self.run_rd(["4", "--si"]), 0)

    def test_unreadable_lock_does_not_refuse(self):
        os.mkdir(self.lock)   # a folder: open() fails
        self.assertEqual(self.run_rd(["4", "--si"]), 0)

    def test_binary_lock_does_not_refuse(self):
        with open(self.lock, "wb") as f:
            f.write(b"\xff\xfe\x00")
        self.assertEqual(self.run_rd(["4", "--si"]), 0)

    # -- confirmation -------------------------------------------------------
    def test_shows_both_worlds_then_asks(self):
        self.run_rd()
        self.assertEqual(self.out[:2], [IN_GAME % ("AS Roma", "05/08/2026"),
                                        IN_DUMP % ("AS Roma", "12/08/2026")])
        self.assertEqual(self.asked, [PROMPT])

    def test_different_dates_warn_before_the_question(self):
        self.assertEqual(self.run_rd(), 0)
        self.assertEqual(self.out[:3], [IN_GAME % ("AS Roma", "05/08/2026"),
                                        IN_DUMP % ("AS Roma", "12/08/2026"), DATES_DIFFER])
        self.assertEqual(self.asked_at, [3])     # the prompt comes right after the warning
        self.assertEqual(self.out[-1], DONE_DIFF)
        self.assertEqual(len(self.game.writes), 1)

    def test_different_dates_warn_with_si_too(self):
        self.assertEqual(self.run_rd(["4", "--si"]), 0)
        self.assertEqual(self.out[2], DATES_DIFFER)
        self.assertEqual(self.out[-2:], [SAVED % 7, DONE_DIFF])
        self.assertEqual(self.out.count(DATES_DIFFER), 1)

    def test_different_dates_then_no_cancels(self):
        self.answer = "no"
        self.assertEqual(self.run_rd(), 1)
        self.assertEqual(self.out[2:], [DATES_DIFFER, CANCELLED])
        self.assertEqual(self.game.writes, [])

    def test_same_date_no_warning(self):
        same = make_block(ROMA, D(2026, 8, 5))
        store = FakeStore(self.events, dumps={4: (same, info(date=D(2026, 8, 5)))})
        self.assertEqual(self.run_rd(store=store), 0)
        self.assertNotIn(DATES_DIFFER, self.out)
        self.assertEqual(self.out[:2], [IN_GAME % ("AS Roma", "05/08/2026"),
                                        IN_DUMP % ("AS Roma", "05/08/2026")])
        self.assertEqual(self.asked_at, [2])
        self.assertEqual(self.out[-1], DONE)

    def test_final_text_depends_on_the_dates(self):
        same = make_block(ROMA, D(2026, 8, 5))
        for dump, date, final, other in ((same, D(2026, 8, 5), DONE, DONE_DIFF),
                                         (DUMP_BLOCK, D(2026, 8, 12), DONE_DIFF, DONE)):
            for argv in (["4"], ["4", "--si"]):
                self.events.clear()
                self.out.clear()
                store = FakeStore(self.events, dumps={4: (dump, info(date=date))})
                with self.subTest(date=date, argv=argv):
                    self.assertEqual(self.run_rd(argv, store=store), 0)
                    self.assertEqual(self.out[-1], final)
                    self.assertNotIn(other, self.out)
                    self.assertEqual(len(self.game.writes), 1)

    def test_failure_text_is_the_same_for_both_dates(self):
        self.assertEqual(self.run_rd(readback=None), 1)
        self.assertEqual(self.out[-1], FAILED % 7)
        self.assertNotIn(DONE_DIFF, self.out)

    def test_wrong_confirmation_cancels(self):
        for answer in ("", "si", "RIPRISTINA", "ripristina!", EOFError(), KeyboardInterrupt()):
            self.events.clear()
            self.out.clear()
            self.answer = answer
            with self.subTest(answer=answer):
                self.assertEqual(self.run_rd(), 1)
                self.assertEqual(self.out[-1], CANCELLED)
                self.assertEqual(self.game.writes, [])
                self.assertNotIn("save", self.events)

    def test_confirmation_with_spaces_is_accepted(self):
        self.answer = "  ripristina \n"
        self.assertEqual(self.run_rd(), 0)

    def test_si_skips_the_question(self):
        self.assertEqual(self.run_rd(["--si", "4"]), 0)
        self.assertEqual(self.asked, [])
        self.assertEqual(self.out[:2], [IN_GAME % ("AS Roma", "05/08/2026"),
                                        IN_DUMP % ("AS Roma", "12/08/2026")])

    def test_game_changed_while_asking(self):
        changes = {
            "other base": [(BASE + bm.SIZE, GAME_BLOCK)],
            "other date": [(BASE, make_block(ROMA, D(2026, 8, 6)))],
        }
        for what, blocks in changes.items():
            self.events.clear()
            self.out.clear()
            game = FakeGame(self.events)
            def ask(prompt, game=game, blocks=blocks):
                game._blocks = blocks
                return "ripristina"
            with self.subTest(what=what):
                code = rd.run(["4"], store=FakeStore(self.events), game=game,
                              out=self.out.append, ask=ask, clock=lambda: NOW)
                self.assertEqual((code, self.out[-1]), (1, CHANGED))
                self.assertEqual(game.writes, [])
                self.assertNotIn("save", self.events)

    def test_checks_repeated_after_the_confirmation(self):
        cases = {
            "main menu": ([(BASE, TEMPLATE)], READY, None, NO_ML),
            "other world": ([(BASE, OTHER_BLOCK)], READY, None, OTHER % ("AS Roma", "Frosinone")),
            "menu": ([(BASE, GAME_BLOCK)], menustate.MenuState(False, None, None), None, MENU),
            "lock": ([(BASE, GAME_BLOCK)], READY, repr(NOW - 10), LOCKED),
        }
        for what, (blocks, menu, lock, text) in cases.items():
            self.events.clear()
            self.out.clear()
            if os.path.exists(self.lock):
                os.remove(self.lock)
            game = FakeGame(self.events)
            def ask(prompt, game=game, blocks=blocks, menu=menu, lock=lock):
                game._blocks, game._menu = blocks, menu
                if lock:
                    self.write_lock(lock)
                return "ripristina"
            with self.subTest(what=what):
                code = rd.run(["4"], store=FakeStore(self.events), game=game,
                              out=self.out.append, ask=ask, clock=lambda: NOW)
                self.assertEqual((code, self.out[-1]), (1, text))
                self.assertEqual(game.writes, [])
                self.assertNotIn("save", self.events)

    # -- the write ------------------------------------------------------------
    def test_success(self):
        code = self.run_rd()
        self.assertEqual(code, 0)
        self.assertEqual(self.out[-2:], [SAVED % 7, DONE_DIFF])
        self.assertEqual(self.game.writes, [(BASE, DUMP_BLOCK)])
        self.assertEqual(self.game.closed, 1)

    def test_preventive_dump_then_write_then_read_back(self):
        self.run_rd()
        self.assertEqual([e for e in self.events if e == "save" or isinstance(e, tuple)
                          and e[0] in ("write", "read")],
                         ["save", ("write", BASE), ("read", BASE)])

    def test_preventive_dump_holds_the_current_block(self):
        self.run_rd()
        self.assertEqual(self.store.saved, [("master", ROMA, "AS Roma", GAME_BLOCK, D(2026, 8, 5))])
        self.assertIn(("role", ROMA), self.events)

    def test_role_falls_back_to_the_dump_role(self):
        store = FakeStore(self.events, dumps={4: (DUMP_BLOCK, info(role="slave"))})
        self.run_rd(store=store, role="sconosciuto")
        self.assertEqual(self.store.saved[0][0], "slave")

    def test_failed_preventive_dump_refuses(self):
        store = FakeStore(self.events, save_exc=OSError("disco pieno"))
        self.assertEqual(self.run_rd(store=store), 1)
        self.assertEqual(self.out[-1], SAVE_FAILED % "disco pieno")
        self.assertEqual(self.game.writes, [])

    def test_different_read_back_fails_with_the_preventive_number(self):
        code = self.run_rd(readback=GAME_BLOCK)
        self.assertEqual(code, 1)
        self.assertEqual(self.out[-2:], [SAVED % 7, FAILED % 7])
        self.assertEqual(len(self.game.writes), 1)   # no second attempt

    def test_unreadable_read_back_fails(self):
        self.assertEqual(self.run_rd(readback=None), 1)
        self.assertEqual(self.out[-1], FAILED % 7)

    def test_failed_write_fails_once(self):
        for kw in (dict(write_ok=False), dict(write_exc=OSError("x")),
                   dict(write_exc=process.AccessDenied("x"))):
            self.events.clear()
            self.out.clear()
            with self.subTest(kw=kw):
                self.assertEqual(self.run_rd(**kw), 1)
                self.assertEqual(self.out[-1], FAILED % 7)
                self.assertEqual(len(self.game.writes), 1)
                self.assertNotIn(("read", BASE), self.events)

    def test_path_argument_loads_the_dump_next_to_it(self):
        other = os.path.join(self.tmp.name, "altrove")
        predump.PreDumpStore(other).save("master", ROMA, "AS Roma", DUMP_BLOCK, D(2026, 8, 12))
        self.assertEqual(self.run_rd([os.path.join(other, "000001.bin.z"), "--si"]), 0)
        self.assertEqual(self.game.writes, [(BASE, DUMP_BLOCK)])
        self.assertEqual(self.store.saved[0][3], GAME_BLOCK)   # saved in the main store

    def test_path_argument_without_its_json(self):
        other = os.path.join(self.tmp.name, "altrove")
        predump.PreDumpStore(other).save("master", ROMA, "AS Roma", DUMP_BLOCK, D(2026, 8, 12))
        os.remove(os.path.join(other, "000001.json"))
        self.assert_refused(self.run_rd([os.path.join(other, "000001.bin.z")]), BAD_DUMP % 1)


    # -- review fixes: protected dump, check right before the write ---------
    def test_number_argument_protects_the_restored_dump(self):
        self.run_rd()
        self.assertEqual(self.store.protected, [4])

    def test_path_elsewhere_protects_nothing(self):
        other = os.path.join(self.tmp.name, "altrove")
        predump.PreDumpStore(other).save("master", ROMA, "AS Roma", DUMP_BLOCK, D(2026, 8, 12))
        store = FakeStore(self.events, root=os.path.join(self.tmp.name, "predump"))
        self.assertEqual(self.run_rd([os.path.join(other, "000001.bin.z"), "--si"],
                                     store=store), 0)
        self.assertEqual(store.protected, [None])

    def test_path_inside_the_store_protects_its_number(self):
        root = os.path.join(self.tmp.name, "predump")
        predump.PreDumpStore(root).save("master", ROMA, "AS Roma", DUMP_BLOCK, D(2026, 8, 12))
        store = FakeStore(self.events, dumps={}, root=root + os.sep)
        path = os.path.join(self.tmp.name, "x", "..", "predump", "000001.bin.z")
        self.assertEqual(self.run_rd([path, "--si"], store=store), 0)
        self.assertEqual(store.protected, [1])

    def full_store(self):
        root = os.path.join(self.tmp.name, "predump")
        store = predump.PreDumpStore(root)
        for _ in range(predump.KEEP):
            store.save("master", ROMA, "AS Roma", DUMP_BLOCK, D(2026, 8, 12))
        self.assertEqual([i.number for i in store.list()], list(range(1, 11)))
        return store

    def test_restoring_the_oldest_of_ten_keeps_it(self):
        store = self.full_store()
        self.assertEqual(self.run_rd(["1", "--si"], store=store), 0)
        self.assertEqual(self.out[-2:], [SAVED % 11, DONE_DIFF])
        self.assertEqual(store.load(1)[0], DUMP_BLOCK)
        self.assertEqual([i.number for i in store.list()], list(range(1, 12)))
        store.save("master", ROMA, "AS Roma", DUMP_BLOCK, D(2026, 8, 12))   # plain save
        self.assertEqual([i.number for i in store.list()], list(range(3, 13)))

    def test_failed_restore_of_the_oldest_of_ten_keeps_it(self):
        store = self.full_store()
        self.assertEqual(self.run_rd(["1", "--si"], store=store, readback=GAME_BLOCK), 1)
        self.assertEqual(self.out[-1], FAILED % 11)
        self.assertEqual(store.load(1)[0], DUMP_BLOCK)
        self.assertEqual(store.load(11)[0], GAME_BLOCK)

    def test_game_changed_between_the_preventive_dump_and_the_write(self):
        changes = {
            "other base": [(BASE + bm.SIZE, GAME_BLOCK)],
            "other club": [(BASE, make_block(FROSINONE, D(2026, 8, 5)))],
            "other date": [(BASE, make_block(ROMA, D(2026, 8, 6)))],
            "main menu": [(BASE, TEMPLATE)],
            "no block": [],
            "two blocks": [(BASE, GAME_BLOCK), (BASE + bm.SIZE, GAME_BLOCK)],
        }
        for what, blocks in changes.items():
            self.events.clear()
            self.out.clear()
            game = FakeGame(self.events)
            def change(game=game, blocks=blocks):
                game._blocks = blocks
            store = FakeStore(self.events, on_save=change)
            with self.subTest(what=what):
                code = self.run_rd(["4", "--si"], game=game, store=store)
                self.assertEqual(code, 1)
                self.assertEqual(self.out[-2:], [SAVED % 7, CHANGED])
                self.assertEqual(game.writes, [])
                self.assertEqual(len(store.saved), 1)   # the preventive dump stays

    def test_lock_young_between_the_preventive_dump_and_the_write(self):
        game = FakeGame(self.events)
        store = FakeStore(self.events, on_save=lambda: self.write_lock(repr(NOW - 1)))
        code = self.run_rd(["4", "--si"], game=game, store=store)
        self.assertEqual(code, 1)
        self.assertEqual(self.out[-2:], [SAVED % 7, LOCKED])
        self.assertEqual(game.writes, [])

    def test_save_failure_keeps_the_os_error_text(self):
        store = FakeStore(self.events, save_exc=OSError(28, "No space left on device"))
        self.assertEqual(self.run_rd(store=store), 1)
        self.assertEqual(self.out[-1],
                         "Blocco attuale non salvato ([Errno 28] No space left on device): "
                         "non scrivo nulla.")
        self.assertEqual(self.game.writes, [])


    # -- the live pointer the game rewrites at every load ---------------------
    def with_pointer(self, block, value):
        off, n = bm.LIVE_POINTER_OFF, bm.LIVE_POINTER_LEN
        return block[:off] + struct.pack("<Q", value) + block[off + n:]

    def pointer(self, block):
        off = bm.LIVE_POINTER_OFF
        return struct.unpack_from("<Q", block, off)[0]

    def pointer_case(self, live=0x1D2C3B4A0, old=0x1A0B0C0D0, **kw):
        self.live = self.with_pointer(GAME_BLOCK, live)
        self.dump = self.with_pointer(DUMP_BLOCK, old)
        store = FakeStore(self.events, dumps={4: (self.dump, info())}, **kw)
        return store

    def test_written_data_keeps_the_live_pointer(self):
        store = self.pointer_case()
        self.assertEqual(self.run_rd(["4", "--si"], store=store, blocks=[(BASE, self.live)]), 0)
        (base, written), = self.game.writes
        off, n = bm.LIVE_POINTER_OFF, bm.LIVE_POINTER_LEN
        self.assertEqual(base, BASE)
        self.assertEqual(len(written), bm.SIZE)
        self.assertEqual(self.pointer(written), 0x1D2C3B4A0)
        self.assertEqual(written[:off], self.dump[:off])
        self.assertEqual(written[off + n:], self.dump[off + n:])
        self.assertNotEqual(written[:off], self.live[:off])    # the rest is the dump

    def test_read_back_is_compared_with_the_patched_data(self):
        store = self.pointer_case()
        self.assertEqual(self.run_rd(["4", "--si"], store=store, blocks=[(BASE, self.live)]), 0)
        self.assertEqual(self.out[-1], DONE_DIFF)
        self.events.clear()
        self.out.clear()
        store = self.pointer_case()
        code = self.run_rd(["4", "--si"], store=store, blocks=[(BASE, self.live)],
                           readback=self.dump)            # the old pointer came back
        self.assertEqual((code, self.out[-1]), (1, FAILED % 7))

    def test_live_pointer_comes_from_the_last_read_before_the_write(self):
        game = FakeGame(self.events)
        store = self.pointer_case(on_save=lambda: setattr(
            game, "_blocks", [(BASE, self.with_pointer(GAME_BLOCK, 0x1EEEE0000))]))
        game._blocks = [(BASE, self.live)]
        self.assertEqual(self.run_rd(["4", "--si"], game=game, store=store), 0)
        self.assertEqual(self.pointer(game.writes[0][1]), 0x1EEEE0000)
        self.assertEqual(self.pointer(store.saved[0][3]), 0x1D2C3B4A0)   # dumped as read

    def test_dump_is_not_changed(self):
        store = self.pointer_case()
        original = bytes(self.dump)
        self.run_rd(["4", "--si"], store=store, blocks=[(BASE, self.live)])
        self.assertIs(store.load(4)[0], self.dump)
        self.assertEqual(self.dump, original)

    def test_dump_file_is_not_changed(self):
        root = os.path.join(self.tmp.name, "predump")
        real = predump.PreDumpStore(root)
        dump = self.with_pointer(DUMP_BLOCK, 0x1A0B0C0D0)
        real.save("master", ROMA, "AS Roma", dump, D(2026, 8, 12))
        paths = [os.path.join(root, "000001" + ext) for ext in (".bin.z", ".json")]
        def contents():
            out = []
            for p in paths:
                with open(p, "rb") as f:
                    out.append(f.read())
            return out
        before = contents()
        live = self.with_pointer(GAME_BLOCK, 0x1D2C3B4A0)
        self.assertEqual(self.run_rd(["1", "--si"], store=real, blocks=[(BASE, live)]), 0)
        self.assertEqual(contents(), before)
        self.assertEqual(real.load(1)[0], dump)
        self.assertEqual(self.pointer(real.load(2)[0]), 0x1D2C3B4A0)   # preventive, as read


class RefusalTest(unittest.TestCase):
    def test_none_when_everything_is_fine(self):
        self.assertIsNone(rd.refusal(GAME_BLOCK, DUMP_BLOCK, info(), READY, None))
        self.assertIsNone(rd.refusal(GAME_BLOCK, DUMP_BLOCK, info(), None, 300.0))

    def test_order(self):
        not_ready = menustate.MenuState(False, None, None)
        other = info(4, "slave", FROSINONE, "Frosinone")
        self.assertEqual(rd.refusal(None, None, rd.Unread(4), not_ready, 1.0), NO_ML)
        self.assertEqual(rd.refusal(GAME_BLOCK, None, rd.Unread(4), not_ready, 1.0), BAD_DUMP % 4)
        self.assertEqual(rd.refusal(GAME_BLOCK, OTHER_BLOCK, other, not_ready, 1.0),
                         OTHER % ("Frosinone", "AS Roma"))
        self.assertEqual(rd.refusal(GAME_BLOCK, DUMP_BLOCK, info(), not_ready, 1.0), MENU)
        self.assertEqual(rd.refusal(GAME_BLOCK, DUMP_BLOCK, info(), READY, 1.0), LOCKED)

    def test_need_ready_refuses_unknown(self):
        unknown = menustate.MenuState(None, None, None)
        for menu in (unknown, None):
            with self.subTest(menu=menu):
                self.assertIsNone(rd.refusal(GAME_BLOCK, DUMP_BLOCK, info(), menu, None))
                self.assertEqual(rd.refusal(GAME_BLOCK, DUMP_BLOCK, info(), menu, None,
                                            need_ready=True), MENU)
        self.assertIsNone(rd.refusal(GAME_BLOCK, DUMP_BLOCK, info(), READY, None,
                                     need_ready=True))

    def test_lock_age_limits(self):
        for age, refused in ((0.0, True), (299.0, True), (299.999, True), (300.0, False),
                             (301.0, False), (-0.5, True), (-3600.0, True),
                             (float("-inf"), True), (None, False),
                             (float("nan"), False), (float("inf"), False)):
            with self.subTest(age=age):
                got = rd.refusal(GAME_BLOCK, DUMP_BLOCK, info(), READY, age)
                self.assertEqual(got, LOCKED if refused else None)


class LockAgeTest(unittest.TestCase):
    def test_lock_age(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "auto.lock")
            self.assertIsNone(rd.lock_age(path, lambda: NOW))
            with open(path, "w") as f:
                f.write(repr(NOW - 12.5))
            self.assertEqual(rd.lock_age(path, lambda: NOW), 12.5)
            with open(path, "w") as f:
                f.write("x")
            self.assertIsNone(rd.lock_age(path, lambda: NOW))


class FakeProc:
    def __init__(self, pid, alive=True):
        self.pid, self._alive, self.closed = pid, alive, 0
        self.blocks = {BASE: GAME_BLOCK, BASE + bm.SIZE: None}
    def find_blocks(self): return list(self.blocks)
    def read_block(self, base): return self.blocks[base]
    def alive(self): return self._alive
    def close(self): self.closed += 1


class RealGameTest(unittest.TestCase):
    def game(self):
        return rd.RealGame("unused.json", ".")

    def test_not_running(self):
        for found in (mock.Mock(return_value=None), mock.Mock(side_effect=OSError("x"))):
            with self.subTest(found=found), mock.patch.object(process, "find_pid", found):
                with self.assertRaises(rd.GameNotRunning):
                    self.game().open()

    def test_open_read_and_write_through_block_writer(self):
        proc = FakeProc(77)
        writer = mock.MagicMock()
        writer.return_value.__enter__.return_value.write.return_value = True
        with mock.patch.object(process, "find_pid", return_value=77), \
                mock.patch.object(process, "GameProcess", return_value=proc) as gp, \
                mock.patch.object(blockwrite, "BlockWriter", writer):
            g = self.game()
            g.open()
            gp.assert_called_once_with(77)
            self.assertEqual(g.blocks(), [(BASE, GAME_BLOCK), (BASE + bm.SIZE, None)])
            self.assertIsInstance(g.menu(), menustate.MenuState)
            writer.assert_not_called()
            self.assertTrue(g.write(BASE, DUMP_BLOCK))
            writer.assert_called_once_with(77)
            writer.return_value.__enter__.return_value.write.assert_called_once_with(
                BASE, DUMP_BLOCK)
            self.assertEqual(g.read_block(BASE), GAME_BLOCK)
            g.close()
            self.assertEqual(proc.closed, 1)

    def test_no_write_handle_when_the_game_is_gone(self):
        writer = mock.MagicMock()
        with mock.patch.object(process, "find_pid", return_value=77), \
                mock.patch.object(process, "GameProcess", return_value=FakeProc(77, alive=False)), \
                mock.patch.object(blockwrite, "BlockWriter", writer):
            g = self.game()
            g.open()
            self.assertFalse(g.write(BASE, DUMP_BLOCK))
        writer.assert_not_called()

    def test_role_reads_the_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            from dualml import config
            path = os.path.join(tmp, "dualml.json")
            cfg = config.register(config.default_config(tmp), "slave", ROMA, "AS Roma")
            config.save(cfg, path)
            g = rd.RealGame(path, tmp)
            self.assertEqual(g.role_of(ROMA), "slave")
            self.assertEqual(g.role_of(FROSINONE), "sconosciuto")

    def test_no_role_from_default_settings_next_to_a_pair(self):
        # F-6 (R82 (2)): settings missing next to a pair file give no role, never the defaults'
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "coppia.json"), "w") as f:
                f.write("{}")
            g = rd.RealGame(os.path.join(tmp, "dualml.json"), tmp)
            with mock.patch("dualml.config.default_config", side_effect=AssertionError("defaults")):
                self.assertEqual(g.role_of(ROMA), "sconosciuto")


class MainTest(unittest.TestCase):
    def test_main_wires_the_real_objects(self):
        with mock.patch.object(rd, "run", return_value=0) as run:
            self.assertEqual(rd.main(["4"]), 0)
        args, kw = run.call_args
        self.assertEqual(args, (["4"],))
        self.assertEqual(kw["store"].root, os.path.join(rd.APP_DIR, "predump"))
        self.assertIsInstance(kw["game"], rd.RealGame)
        self.assertIs(kw["out"], print)
        self.assertIs(kw["ask"], input)
        self.assertIs(kw["clock"], rd.time.time)

    def test_paths(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        self.assertEqual(rd.APP_DIR, here)
        self.assertEqual(rd.LOCK_PATH, os.path.join(here, "auto.lock"))


class ImportIsolationTest(unittest.TestCase):
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def test_window_does_not_import_restoredump(self):
        code = "import sys, dualml.app; print('dualml.restoredump' in sys.modules)"
        got = subprocess.run([sys.executable, "-c", code], cwd=self.ROOT, capture_output=True,
                             text=True, timeout=60)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(got.stdout.strip(), "False")

    def test_window_never_names_blockwrite(self):
        # the window reaches the game's memory only through syncwrite.write_block;
        # appsync.py is checked once it exists
        for name in ("app.py", "appsync.py"):
            path = os.path.join(self.ROOT, "dualml", name)
            if name != "app.py" and not os.path.exists(path):
                continue
            with self.subTest(name), open(path, encoding="utf-8") as f:
                self.assertNotRegex(f.read(), r"\bblockwrite\b")


if __name__ == "__main__":
    unittest.main()
