import dataclasses
import datetime
import unittest

from dualml import advisor as ad, autoswitch as au, config, menustate as ms, monitor

CFG = config.Config("save", "bk",
                    config.World(1, 0x1F4023, "AS Roma"),
                    config.World(2, 0x04228019, "Frosinone"))

SAVE_ADVICE = ad.Advice(ad.SAVE, "Passaggio a Frosinone: salva nello slot 1.", "master")
LOAD_ADVICE = ad.Advice(ad.LOAD, "Passaggio: torna al menu principale e carica lo slot 2.", "slave")
PLAY_ADVICE = ad.Advice(ad.PLAY, "Gioca con AS Roma.", "master")


DAY = datetime.date(2026, 8, 4)          # date of the loaded world in every harness run
NEXT_DAY = datetime.date(2026, 8, 5)


def loaded(role, date=DAY):
    return monitor.Status(monitor.LOADED, role=role, date=date)


NO_ML = monitor.Status(monitor.NO_ML)
TAIL = " Controlla il gioco e continua a mano."


class Harness:
    """Fake clock (0.1 s per turn) around a real Switcher; collects keys and messages."""

    def __init__(self, status=None, advice=SAVE_ADVICE):
        self.sw = au.Switcher(CFG)
        self.now = 0.0
        self.status = status or loaded("master")
        self.advice = advice
        self.in_front = True
        self.key_ok = True
        self.log = []          # (time, key)
        self.messages = []

    def start(self):
        self.sw.start(self.now, self.status, self.advice)

    def step(self):
        self.now = round(self.now + 0.1, 6)
        t = self.sw.tick(self.now, self.status, self.advice, self.in_front, self.key_ok)
        self.assertions(t)
        for k in t.keys:
            self.log.append((self.now, k))
        if t.message:
            self.messages.append(t.message)
        return t

    def assertions(self, t):
        assert len(t.keys) <= 1

    def run(self, seconds):
        for _ in range(int(round(seconds * 10))):
            self.step()

    def until(self, phase, limit=120.0):
        for _ in range(int(limit * 10)):
            if self.sw.phase == phase:
                return
            self.step()
        raise AssertionError("never reached %s (at %s)" % (phase, self.sw.phase))

    def keys(self):
        return [k for _, k in self.log]


def full_run(h):
    """Drive a switch to the end, answering like the game would."""
    h.start()
    for _ in range(20000):
        ph = h.sw.phase
        if ph == au.WAIT_SAVED:
            h.run(1.0)
            h.advice = LOAD_ADVICE
        elif ph == au.WAIT_MENU:
            h.run(1.0)
            h.status = NO_ML
        elif ph == au.WAIT_LOADED:
            h.run(1.0)
            h.status = loaded("slave")
        elif ph in (au.DONE, au.FAILED):
            return
        h.step()
    raise AssertionError("did not finish")


class KeyListTest(unittest.TestCase):
    def test_save_keys_slot_2(self):
        self.assertEqual(au.save_keys(2),
            ["right"] * 5 + ["enter", "enter"] + ["up"] * 22 + ["down", "enter", "right", "enter"])

    def test_load_keys_slot_1(self):
        self.assertEqual(au.load_keys(1),
            ["enter", "down", "down", "enter"] + ["up"] * 22 + ["enter"])

    def test_exit_keys(self):
        self.assertEqual(au.exit_keys(), ["esc", "right", "enter"])

    def test_constants(self):
        self.assertEqual((au.FOCUS_WAIT, au.KEY_PAUSE, au.UP_PRESSES, au.TABS_RIGHT),
                         (2.5, 0.9, 22, 5))
        self.assertEqual((au.SAVE_TIMEOUT, au.EXIT_TIMEOUT, au.LOAD_TIMEOUT, au.SETTLE),
                         (30.0, 15.0, 45.0, 10.0))


class StartTest(unittest.TestCase):
    def test_start_from_save_advice_enters_focus(self):
        h = Harness()
        h.start()
        self.assertEqual(h.sw.phase, au.FOCUS)
        self.assertTrue(h.sw.running())

    def test_start_refused_when_no_world_loaded_or_advice_is_play(self):
        sw = au.Switcher(CFG)
        self.assertFalse(sw.can_start(NO_ML, SAVE_ADVICE))
        self.assertFalse(sw.can_start(loaded("master"), PLAY_ADVICE))
        self.assertFalse(sw.can_start(loaded(""), SAVE_ADVICE))
        self.assertFalse(sw.can_start(monitor.Status(monitor.NO_GAME), LOAD_ADVICE))
        self.assertTrue(sw.can_start(loaded("master"), SAVE_ADVICE))
        self.assertTrue(sw.can_start(loaded("master"), LOAD_ADVICE))
        self.assertFalse(sw.can_start(loaded("slave"), LOAD_ADVICE))     # same world: nothing to load
        self.assertFalse(sw.can_start(loaded("master"), ad.Advice(ad.LOAD, "x", "")))
        self.assertFalse(sw.can_start(loaded("master"), ad.Advice(ad.LOAD, "x", "altro")))
        for st, adv in ((NO_ML, SAVE_ADVICE), (loaded("master"), PLAY_ADVICE)):
            with self.assertRaises(ValueError):
                sw.start(0.0, st, adv)
        self.assertEqual(sw.phase, au.IDLE)

    def test_start_refused_while_running(self):
        h = Harness()
        h.start()
        self.assertFalse(h.sw.can_start(h.status, h.advice))

    def test_can_start_again_after_done_and_failed(self):
        h = Harness()
        full_run(h)
        self.assertEqual(h.sw.phase, au.DONE)
        self.assertTrue(h.sw.can_start(loaded("slave"), SAVE_ADVICE))
        h2 = Harness()
        h2.start()
        h2.sw.stop()
        self.assertTrue(h2.sw.can_start(loaded("master"), SAVE_ADVICE))


class FocusTest(unittest.TestCase):
    def test_no_key_before_focus_wait(self):
        h = Harness()
        h.start()
        h.run(2.4)
        self.assertEqual(h.keys(), [])
        self.assertEqual(h.sw.phase, au.FOCUS)
        h.run(0.3)
        self.assertEqual(h.keys(), ["right"])
        self.assertEqual(h.sw.phase, au.SAVING)

    def test_losing_foreground_during_focus_restarts_the_wait(self):
        h = Harness()
        h.start()
        h.run(2.0)
        h.in_front = False
        h.run(0.5)
        h.in_front = True
        h.run(2.3)
        self.assertEqual(h.keys(), [])
        self.assertEqual(h.sw.phase, au.FOCUS)
        h.run(0.3)
        self.assertEqual(h.keys(), ["right"])
        self.assertTrue(h.sw.running())

    def test_start_from_load_advice_skips_saving(self):
        h = Harness(status=loaded("master"), advice=LOAD_ADVICE)
        h.start()
        h.until(au.WAIT_MENU)
        self.assertEqual(h.keys(), ["esc", "right", "enter"])


class KeyPhaseTest(unittest.TestCase):
    def test_keys_are_at_least_key_pause_apart(self):
        h = Harness()
        h.start()
        h.until(au.WAIT_SAVED)
        times = [t for t, _ in h.log]
        self.assertEqual(len(times), len(au.save_keys(1)))
        for a, b in zip(times, times[1:]):
            self.assertGreaterEqual(b - a, au.KEY_PAUSE - 1e-6)

    def test_losing_foreground_while_sending_stops_everything(self):
        h = Harness()
        h.start()
        h.run(3.5)
        sent = len(h.log)
        self.assertGreater(sent, 0)
        h.in_front = False
        h.step()
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, ["Passaggio automatico fermato: il gioco non è in primo piano."])
        h.in_front = True
        h.run(5.0)
        self.assertEqual(len(h.log), sent)
        self.assertEqual(h.messages, ["Passaggio automatico fermato: il gioco non è in primo piano."])

    def test_key_not_sent_fails(self):
        h = Harness()
        h.start()
        h.run(2.6)
        self.assertEqual(len(h.log), 1)
        h.key_ok = False
        t = h.step()
        self.assertEqual(t.keys, ())
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, [au.MSG_FOREGROUND])
        h.key_ok = True
        h.run(5.0)
        self.assertEqual(len(h.log), 1)

    def test_key_not_sent_on_last_key_of_phase_fails(self):
        h = Harness()
        h.start()
        h.until(au.WAIT_SAVED)
        h.key_ok = False
        h.step()
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, [au.MSG_FOREGROUND])


class FullSwitchTest(unittest.TestCase):
    def test_full_switch_from_save_advice_sends_save_exit_load_in_order(self):
        h = Harness()
        full_run(h)
        self.assertEqual(h.sw.phase, au.DONE)
        self.assertEqual(h.keys(), au.save_keys(1) + au.exit_keys() + au.load_keys(2))
        self.assertEqual(h.messages, ["Passaggio automatico completato."])

    def test_full_switch_from_load_advice_sends_exit_then_load(self):
        h = Harness(status=loaded("master"), advice=LOAD_ADVICE)
        full_run(h)
        self.assertEqual(h.keys(), au.exit_keys() + au.load_keys(2))
        self.assertEqual(h.sw.phase, au.DONE)

    def test_save_uses_slot_of_loaded_world_and_load_the_other(self):
        h = Harness(status=loaded("slave"), advice=ad.Advice(ad.SAVE, "x", "slave"))
        h.start()
        h.until(au.WAIT_SAVED)
        self.assertEqual(h.keys(), au.save_keys(2))
        h.advice = ad.Advice(ad.LOAD, "y", "master")
        h.until(au.WAIT_MENU)
        h.status = NO_ML
        h.until(au.WAIT_LOADED)
        self.assertEqual(h.keys(), au.save_keys(2) + au.exit_keys() + au.load_keys(1))

    def test_settling_completes_after_settle_and_only_once(self):
        h = Harness()
        h.start()
        h.until(au.WAIT_SAVED)
        h.advice = LOAD_ADVICE
        h.until(au.WAIT_MENU)
        h.status = NO_ML
        h.until(au.WAIT_LOADED)
        h.status = loaded("slave")
        h.step()
        self.assertEqual(h.sw.phase, au.SETTLING)
        h.run(au.SETTLE - 0.3)
        self.assertEqual(h.sw.phase, au.SETTLING)
        h.run(0.5)
        self.assertEqual(h.sw.phase, au.DONE)
        self.assertEqual(h.messages, ["Passaggio automatico completato."])
        h.run(5.0)
        self.assertEqual(h.messages, ["Passaggio automatico completato."])


class WaitSavedTest(unittest.TestCase):
    def _saved(self):
        h = Harness()
        h.start()
        h.until(au.WAIT_SAVED)
        return h

    def test_wrong_slot_advice_after_save_stops_before_exit(self):
        h = self._saved()
        h.advice = ad.Advice(ad.WRONG_SLOT, "ATTENZIONE: lo slot 1 contiene Frosinone.", "master")
        h.run(2.0)
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertNotIn("esc", h.keys())
        self.assertEqual(h.messages, ["Passaggio automatico fermato: ATTENZIONE: lo slot 1 contiene Frosinone."])

    def test_every_unexpected_advice_stops(self):
        for kind in (ad.FOREIGN, ad.BLIND, ad.OLD_SAVE, ad.UNREGISTERED, ad.WRONG_SLOT, ad.PLAY,
                     ad.WAIT, ad.LEARN):
            h = self._saved()
            h.advice = ad.Advice(kind, "testo " + kind, "master")
            h.step()
            self.assertEqual(h.sw.phase, au.FAILED, kind)
            self.assertEqual(h.messages, ["Passaggio automatico fermato: testo " + kind])

    def test_load_advice_for_other_role_stops(self):
        h = self._saved()
        h.advice = ad.Advice(ad.LOAD, "carica lo slot 1", "master")
        h.step()
        self.assertEqual(h.sw.phase, au.FAILED)

    def test_wait_copy_and_save_advice_are_waited_for(self):
        h = self._saved()
        for adv in (ad.Advice(ad.WAIT_COPY, "Attendo", "master"), SAVE_ADVICE):
            h.advice = adv
            h.run(5.0)
            self.assertEqual(h.sw.phase, au.WAIT_SAVED)
        self.assertNotIn("esc", h.keys())

    def test_save_timeout_stops(self):
        h = self._saved()
        h.advice = ad.Advice(ad.WAIT_COPY, "Attendo", "master")
        h.run(29.5)
        self.assertEqual(h.sw.phase, au.WAIT_SAVED)
        h.run(0.6)
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, ["Passaggio automatico fermato: il salvataggio non è arrivato." + TAIL])
        self.assertNotIn("esc", h.keys())

    def test_timeout_counts_from_the_tick_of_the_last_key(self):
        h = self._saved()
        t_last = h.log[-1][0]
        h.advice = ad.Advice(ad.WAIT_COPY, "Attendo", "master")
        while h.sw.phase == au.WAIT_SAVED:
            h.step()
        self.assertAlmostEqual(h.now - t_last, au.SAVE_TIMEOUT, places=3)


class WaitMenuAndLoadTest(unittest.TestCase):
    def _menu(self):
        h = Harness(status=loaded("master"), advice=LOAD_ADVICE)
        h.start()
        h.until(au.WAIT_MENU)
        return h

    def test_exit_timeout_stops(self):
        h = self._menu()
        h.run(14.5)
        self.assertEqual(h.sw.phase, au.WAIT_MENU)
        h.run(0.6)
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, ["Passaggio automatico fermato: il gioco non è tornato al menu principale." + TAIL])
        self.assertEqual(h.keys(), au.exit_keys())

    def test_menu_reached_starts_loading(self):
        h = self._menu()
        h.status = NO_ML
        h.until(au.WAIT_LOADED)
        self.assertEqual(h.keys(), au.exit_keys() + au.load_keys(2))

    def test_other_world_loaded_stops(self):
        h = self._menu()
        h.status = NO_ML
        h.until(au.WAIT_LOADED)
        h.status = loaded("master")
        h.step()
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, ["Passaggio automatico fermato: è stato caricato un altro mondo."])

    def test_unregistered_world_loaded_stops(self):
        h = self._menu()
        h.status = NO_ML
        h.until(au.WAIT_LOADED)
        h.status = loaded("")
        h.step()
        self.assertEqual(h.sw.phase, au.FAILED)

    def test_load_timeout_stops(self):
        h = self._menu()
        h.status = NO_ML
        h.until(au.WAIT_LOADED)
        h.run(44.5)
        self.assertEqual(h.sw.phase, au.WAIT_LOADED)
        h.run(0.6)
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, ["Passaggio automatico fermato: il caricamento non è arrivato." + TAIL])


class StopTest(unittest.TestCase):
    def test_game_closed_mid_run_stops(self):
        for state in (monitor.NO_GAME, monitor.NO_ACCESS, monitor.NO_LIST, monitor.BAD_LAYOUT):
            for phase in (au.FOCUS, au.SAVING, au.WAIT_SAVED, au.EXITING, au.WAIT_MENU, au.LOADING,
                          au.WAIT_LOADED, au.SETTLING):
                h = Harness()
                full_until(h, phase)
                h.status = monitor.Status(state)
                h.step()
                self.assertEqual(h.sw.phase, au.FAILED, (state, phase))
                self.assertEqual(h.messages, ["Passaggio automatico fermato: il gioco non risponde."])
                n = len(h.log)
                h.run(3.0)
                self.assertEqual(len(h.log), n)

    def test_done_and_failed_send_nothing_more(self):
        h = Harness()
        full_run(h)
        n = len(h.log)
        h.run(10.0)
        self.assertEqual(len(h.log), n)
        self.assertEqual(h.messages, ["Passaggio automatico completato."])
        h2 = Harness()
        h2.start()
        h2.in_front = False
        h2.run(3.0)       # focus never reached, nothing sent
        h2.in_front = True
        h2.run(2.6)
        h2.in_front = False
        h2.step()
        self.assertEqual(h2.sw.phase, au.FAILED)
        m = list(h2.messages)
        n = len(h2.log)
        h2.in_front = True
        h2.run(10.0)
        self.assertEqual(len(h2.log), n)
        self.assertEqual(h2.messages, m)

    def test_idle_sends_nothing(self):
        h = Harness()
        h.run(5.0)
        self.assertEqual(h.log, [])
        self.assertEqual(h.messages, [])

    def test_stop_sends_nothing_more(self):
        h = Harness()
        h.start()
        h.run(4.0)
        n = len(h.log)
        self.assertGreater(n, 0)
        h.sw.stop("Fermato dall'utente.")
        self.assertEqual(h.sw.phase, au.FAILED)
        h.run(10.0)
        self.assertEqual(len(h.log), n)
        self.assertEqual(h.messages, ["Fermato dall'utente."])

    def test_stop_default_reason_and_idle_noop(self):
        h = Harness()
        h.sw.stop()
        self.assertEqual(h.sw.phase, au.IDLE)
        h.run(1.0)
        self.assertEqual(h.messages, [])
        h.start()
        h.sw.stop()
        h.step()
        self.assertEqual(h.messages, ["Fermato."])

    def test_stop_after_done_does_nothing(self):
        h = Harness()
        full_run(h)
        h.sw.stop("tardi")
        self.assertEqual(h.sw.phase, au.DONE)
        h.run(1.0)
        self.assertEqual(h.messages, ["Passaggio automatico completato."])


def full_until(h, phase):
    """Drive a Harness until `phase` is reached, answering like the game."""
    h.start()
    for _ in range(20000):
        if h.sw.phase == phase:
            return
        ph = h.sw.phase
        if ph == au.WAIT_SAVED:
            h.run(1.0); h.advice = LOAD_ADVICE
        elif ph == au.WAIT_MENU:
            h.run(1.0); h.status = NO_ML
        elif ph == au.WAIT_LOADED:
            h.run(1.0); h.status = loaded("slave")
        h.step()
    raise AssertionError("never reached %s" % phase)


STATE_CHANGED = ("Passaggio automatico fermato: lo stato del gioco è cambiato."
                 " Controlla il gioco e continua a mano.")
NOT_FRONT = "Passaggio automatico fermato: il gioco non è in primo piano."


class GuardTest(unittest.TestCase):
    """The engine re-checks world and advice before every key."""

    def assert_stopped(self, h, message):
        n = len(h.log)
        h.run(5.0)
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, [message])
        self.assertEqual(len(h.log), n)

    def test_p1_other_world_and_play_advice_while_not_in_front_never_saves(self):
        h = Harness()
        h.start()
        h.in_front = False
        h.run(5.0)
        h.status = loaded("slave")
        h.advice = PLAY_ADVICE
        h.in_front = True
        self.assert_stopped(h, STATE_CHANGED)
        self.assertEqual(h.log, [])

    def test_p2_main_menu_during_focus_never_sends_save_keys(self):
        h = Harness()
        h.start()
        h.run(1.0)
        h.status = NO_ML
        self.assert_stopped(h, STATE_CHANGED)
        self.assertEqual(h.log, [])

    def test_advice_changed_during_focus_stops(self):
        h = Harness()
        h.start()
        h.run(1.0)
        h.advice = PLAY_ADVICE
        self.assert_stopped(h, "Passaggio automatico fermato: Gioca con AS Roma.")
        self.assertEqual(h.log, [])

    def test_load_start_focus_requires_load_advice_for_target(self):
        h = Harness(status=loaded("master"), advice=LOAD_ADVICE)
        h.start()
        h.run(1.0)
        h.advice = ad.Advice(ad.SAVE, "Salva.", "master")
        self.assert_stopped(h, "Passaggio automatico fermato: Salva.")
        self.assertEqual(h.log, [])

    def test_advice_changed_to_play_during_saving_stops(self):
        h = Harness()
        h.start()
        h.run(2.6)
        h.run(1.9)
        self.assertGreaterEqual(len(h.log), 2)
        h.advice = PLAY_ADVICE
        self.assert_stopped(h, "Passaggio automatico fermato: Gioca con AS Roma.")

    def test_other_role_loaded_during_saving_stops(self):
        h = Harness()
        h.start()
        h.run(2.6)
        h.run(1.9)
        self.assertGreaterEqual(len(h.log), 2)
        h.status = loaded("slave")
        self.assert_stopped(h, STATE_CHANGED)

    def test_p3_world_loaded_during_loading_stops_remaining_keys(self):
        h = Harness(status=loaded("master"), advice=LOAD_ADVICE)
        h.start()
        h.until(au.WAIT_MENU)
        h.status = NO_ML
        h.until(au.LOADING)
        h.run(6.0)       # past the post-exit wait, load keys under way
        self.assertGreater(len(h.log), 4)
        h.status = loaded("slave")
        self.assert_stopped(h, STATE_CHANGED)

    def test_p4_wrong_slot_during_exiting_stops(self):
        h = Harness(status=loaded("master"), advice=LOAD_ADVICE)
        h.start()
        h.until(au.EXITING)
        h.advice = ad.Advice(ad.WRONG_SLOT, "ATTENZIONE: slot.", "master")
        self.assert_stopped(h, "Passaggio automatico fermato: ATTENZIONE: slot.")
        self.assertEqual(h.keys(), ["esc"])

    def test_exiting_requires_load_advice_for_target(self):
        h = Harness(status=loaded("master"), advice=LOAD_ADVICE)
        h.start()
        h.until(au.EXITING)
        h.advice = ad.Advice(ad.LOAD, "carica lo slot 1", "master")
        self.assert_stopped(h, "Passaggio automatico fermato: carica lo slot 1")

    def test_exiting_state_guard_on_the_transition_tick(self):
        h = Harness()
        h.start()
        h.until(au.WAIT_SAVED)
        h.advice = LOAD_ADVICE
        h.status = loaded("slave")      # save "arrives" together with another world: do not press esc
        self.assert_stopped(h, STATE_CHANGED)
        self.assertNotIn("esc", h.keys())

    def test_unexpected_advice_stops_wait_phases_and_loading(self):
        for phase in (au.LOADING, au.WAIT_MENU, au.WAIT_LOADED, au.SETTLING):
            for kind in (ad.WRONG_SLOT, ad.FOREIGN, ad.BLIND, ad.OLD_SAVE, ad.UNREGISTERED):
                h = Harness()
                full_until(h, phase)
                h.advice = ad.Advice(kind, "testo " + kind, "")
                self.assert_stopped(h, "Passaggio automatico fermato: testo " + kind)

    def test_other_advice_kinds_do_not_stop_wait_phases(self):
        for phase in (au.LOADING, au.WAIT_MENU, au.WAIT_LOADED, au.SETTLING):
            h = Harness()
            full_until(h, phase)
            h.advice = ad.Advice(ad.LEARN, "Slot non rilevato", "slave")
            h.step()
            self.assertNotEqual(h.sw.phase, au.FAILED, phase)

    def test_focus_timeout(self):
        for t0 in (0.0, 100.0):
            h = Harness()
            h.now = t0
            h.start()
            h.in_front = False
            h.run(29.7)
            self.assertEqual(h.sw.phase, au.FOCUS)
            h.run(0.5)
            self.assertEqual(h.sw.phase, au.FAILED)
            self.assertEqual(h.messages, [NOT_FRONT])
            self.assertEqual(h.log, [])

    def test_load_start_pins_target_to_advice_role(self):
        h = Harness(status=loaded("slave"), advice=ad.Advice(ad.LOAD, "carica", "master"))
        h.start()
        h.until(au.WAIT_MENU)
        h.status = NO_ML
        h.until(au.WAIT_LOADED)
        self.assertEqual(h.keys(), au.exit_keys() + au.load_keys(1))
        h.status = loaded("slave")      # not the target
        h.step()
        self.assertEqual(h.sw.phase, au.FAILED)

    def test_save_start_target_is_the_other_role(self):
        h = Harness(status=loaded("slave"), advice=ad.Advice(ad.SAVE, "x", "slave"))
        h.start()
        h.until(au.WAIT_SAVED)
        h.advice = ad.Advice(ad.LOAD, "carica", "slave")     # not the other role
        h.step()
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertNotIn("esc", h.keys())


class PostWaitTest(unittest.TestCase):
    """The game ignores keys for a while after the last save key and the last exit key."""

    def exit_wait(self):
        """Save-start run, LOAD advice not yet given. Returns (harness, time of last save key)."""
        h = Harness()
        h.start()
        h.until(au.WAIT_SAVED)
        return h, h.log[-1][0]

    def load_wait(self):
        """Load-start run, main menu not yet seen. Returns (harness, time of last exit key)."""
        h = Harness(status=loaded("master"), advice=LOAD_ADVICE)
        h.start()
        h.until(au.WAIT_MENU)
        return h, h.log[-1][0]

    def test_no_exit_key_before_post_save_wait_even_if_advice_is_early(self):
        h, t_last = self.exit_wait()
        n = len(h.log)
        h.run(1.5)
        h.advice = LOAD_ADVICE
        h.run(6.5)
        self.assertEqual(h.keys()[n:n + 1], ["esc"])
        first = h.log[n][0]
        self.assertGreaterEqual(first - t_last, 6.0 - 1e-6)
        self.assertLess(first - t_last, 6.0 + 0.15)
        self.assertEqual(h.keys()[n:], au.exit_keys()[:len(h.keys()) - n])

    def test_exit_key_goes_out_on_the_advice_tick_when_advice_is_late(self):
        h, t_last = self.exit_wait()
        n = len(h.log)
        h.run(8.0)
        h.advice = LOAD_ADVICE
        t = h.step()
        self.assertEqual(t.keys, ("esc",))
        self.assertEqual(len(h.log), n + 1)

    def test_no_load_key_before_post_exit_wait_even_if_menu_is_early(self):
        h, t_last = self.load_wait()
        n = len(h.log)
        h.run(0.7)
        h.status = NO_ML
        h.run(5.0)
        self.assertEqual(h.keys()[n:n + 1], ["enter"])
        first = h.log[n][0]
        self.assertGreaterEqual(first - t_last, 4.0 - 1e-6)
        self.assertLess(first - t_last, 4.0 + 0.15)

    def test_load_key_goes_out_on_the_menu_tick_when_menu_is_late(self):
        h, t_last = self.load_wait()
        n = len(h.log)
        h.run(6.0)
        h.status = NO_ML
        t = h.step()
        self.assertEqual(t.keys, ("enter",))
        self.assertEqual(len(h.log), n + 1)

    def test_load_start_first_exit_key_right_after_focus_wait(self):
        h = Harness(status=loaded("master"), advice=LOAD_ADVICE)
        h.start()
        h.run(2.4)
        self.assertEqual(h.keys(), [])
        h.run(0.2)
        self.assertEqual(h.keys(), ["esc"])

    def test_timeouts_still_count_from_the_last_key_of_the_phase(self):
        h, t_last = self.load_wait()
        h.run(14.5)
        self.assertEqual(h.sw.phase, au.WAIT_MENU)
        h.run(0.6)
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, [au.MSG_EXIT_TIMEOUT])

    def assert_stopped_without_key(self, h, message):
        n = len(h.log)
        h.step()
        h.run(8.0)
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, [message])
        self.assertEqual(len(h.log), n)

    def in_exit_wait(self):
        h, _ = self.exit_wait()
        h.advice = LOAD_ADVICE
        h.run(1.0)
        self.assertEqual(h.sw.phase, au.EXITING)
        self.assertEqual(h.keys(), au.save_keys(1))      # still waiting: no exit key yet
        return h

    def in_load_wait(self):
        h, _ = self.load_wait()
        h.status = NO_ML
        h.run(1.0)
        self.assertEqual(h.sw.phase, au.LOADING)
        self.assertEqual(h.keys(), au.exit_keys())       # still waiting: no load key yet
        return h

    def test_foreground_lost_during_post_save_wait_stops(self):
        h = self.in_exit_wait()
        h.in_front = False
        self.assert_stopped_without_key(h, au.MSG_FOREGROUND)

    def test_foreground_lost_during_post_exit_wait_stops(self):
        h = self.in_load_wait()
        h.in_front = False
        self.assert_stopped_without_key(h, au.MSG_FOREGROUND)

    def test_state_violation_during_post_save_wait_stops(self):
        h = self.in_exit_wait()
        h.status = loaded("slave")
        self.assert_stopped_without_key(h, STATE_CHANGED)

    def test_advice_violation_during_post_save_wait_stops(self):
        h = self.in_exit_wait()
        h.advice = ad.Advice(ad.WRONG_SLOT, "ATTENZIONE: slot.", "master")
        self.assert_stopped_without_key(h, "Passaggio automatico fermato: ATTENZIONE: slot.")

    def test_state_violation_during_post_exit_wait_stops(self):
        h = self.in_load_wait()
        h.status = loaded("slave")
        self.assert_stopped_without_key(h, STATE_CHANGED)

    def test_advice_violation_during_post_exit_wait_stops(self):
        h = self.in_load_wait()
        h.advice = ad.Advice(ad.BLIND, "illeggibile", "")
        self.assert_stopped_without_key(h, "Passaggio automatico fermato: illeggibile")

    def test_constants(self):
        self.assertEqual((au.POST_SAVE_WAIT, au.POST_EXIT_WAIT), (6.0, 4.0))


class MessageTest(unittest.TestCase):
    def test_failure_messages_are_exact(self):
        self.assertEqual(au.MSG_FOREGROUND, "Passaggio automatico fermato: il gioco non è in primo piano.")
        self.assertEqual(au.MSG_SAVE_TIMEOUT,
                         "Passaggio automatico fermato: il salvataggio non è arrivato. Controlla il gioco e continua a mano.")
        self.assertEqual(au.MSG_EXIT_TIMEOUT,
                         "Passaggio automatico fermato: il gioco non è tornato al menu principale. Controlla il gioco e continua a mano.")
        self.assertEqual(au.MSG_LOAD_TIMEOUT,
                         "Passaggio automatico fermato: il caricamento non è arrivato. Controlla il gioco e continua a mano.")
        self.assertEqual(au.MSG_OTHER_WORLD, "Passaggio automatico fermato: è stato caricato un altro mondo.")
        self.assertEqual(au.MSG_NOT_RESPONDING, "Passaggio automatico fermato: il gioco non risponde.")
        self.assertEqual(au.MSG_STATE_CHANGED, STATE_CHANGED)
        self.assertEqual(au.FOCUS_TIMEOUT, 30.0)
        self.assertEqual(au.MSG_DONE, "Passaggio automatico completato.")

    def test_transition_message_is_emitted_once(self):
        h = Harness()
        h.start()
        h.until(au.WAIT_SAVED)
        h.advice = ad.Advice(ad.BLIND, "illeggibile", "")
        h.run(5.0)
        self.assertEqual(h.messages, ["Passaggio automatico fermato: illeggibile"])

    def test_tail_is_public(self):
        self.assertEqual(au.TAIL, " Controlla il gioco e continua a mano.")
        self.assertFalse(hasattr(au, "_TAIL"))
        for msg in (au.MSG_SAVE_TIMEOUT, au.MSG_EXIT_TIMEOUT, au.MSG_LOAD_TIMEOUT,
                    au.MSG_STATE_CHANGED):
            self.assertTrue(msg.endswith(au.TAIL), msg)


class DateGuardTest(unittest.TestCase):
    """The engine never presses "avanti": a date change before the exit means
    keys went astray or the user is playing."""

    def move_date(self, h, date=NEXT_DAY):
        h.status = monitor.Status(monitor.LOADED, role=h.status.role, date=date)

    def assert_stopped_from_now(self, h):
        n = len(h.log)
        t = h.step()                                # the violating tick
        self.assertEqual(t.keys, ())
        self.assertEqual(h.sw.phase, au.FAILED)
        h.run(10.0)
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, [STATE_CHANGED])
        self.assertEqual(len(h.log), n)

    def test_date_change_in_focus_stops(self):
        h = Harness()
        h.start()
        h.run(1.0)
        self.move_date(h)
        self.assert_stopped_from_now(h)
        self.assertEqual(h.log, [])

    def test_date_change_in_saving_stops(self):
        h = Harness()
        h.start()
        while len(h.log) < 7:                       # reviewer's probe: date moved after key 7
            h.step()
        self.assertEqual(h.sw.phase, au.SAVING)
        self.move_date(h)
        self.assert_stopped_from_now(h)
        self.assertEqual(len(h.log), 7)

    def test_date_change_in_saving_between_keys_stops(self):
        h = Harness()
        h.start()
        while len(h.log) < 3:
            h.step()
        self.move_date(h)
        h.step()                                    # inside KEY_PAUSE: no key due anyway
        h.run(5.0)
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, [STATE_CHANGED])
        self.assertEqual(len(h.log), 3)

    def test_date_change_in_wait_saved_stops(self):
        h = Harness()
        h.start()
        h.until(au.WAIT_SAVED)
        self.move_date(h)                           # advice still SAVE: would be waited for
        self.assert_stopped_from_now(h)
        self.assertNotIn("esc", h.keys())

    def test_date_change_with_load_advice_in_wait_saved_sends_no_esc(self):
        h = Harness()
        h.start()
        h.until(au.WAIT_SAVED)
        h.run(7.0)                                  # past the post-save wait
        h.advice = LOAD_ADVICE
        self.move_date(h)
        self.assert_stopped_from_now(h)
        self.assertNotIn("esc", h.keys())

    def test_date_change_during_post_save_wait_stops(self):
        h = Harness()
        h.start()
        h.until(au.WAIT_SAVED)
        h.advice = LOAD_ADVICE
        h.run(1.0)
        self.assertEqual(h.sw.phase, au.EXITING)
        self.assertEqual(h.keys(), au.save_keys(1))  # no exit key yet
        self.move_date(h)
        self.assert_stopped_from_now(h)
        self.assertNotIn("esc", h.keys())

    def test_date_change_in_exiting_stops(self):
        h = Harness(status=loaded("master"), advice=LOAD_ADVICE)
        h.start()
        h.until(au.EXITING)
        self.assertEqual(h.keys(), ["esc"])
        self.move_date(h)
        self.assert_stopped_from_now(h)
        self.assertEqual(h.keys(), ["esc"])

    def test_missing_date_counts_as_changed(self):
        for phase in (au.FOCUS, au.SAVING, au.WAIT_SAVED):
            h = Harness()
            h.start()
            h.until(phase)
            self.move_date(h, None)
            self.assert_stopped_from_now(h)
        h = Harness(status=loaded("master"), advice=LOAD_ADVICE)
        h.start()
        h.until(au.EXITING)
        self.move_date(h, None)
        self.assert_stopped_from_now(h)

    def test_date_not_checked_after_the_exit(self):
        for phase in (au.WAIT_MENU, au.LOADING, au.WAIT_LOADED, au.SETTLING):
            h = Harness()
            full_until(h, phase)
            if h.status.state == monitor.LOADED:
                self.move_date(h)
            h.step()
            self.assertNotEqual(h.sw.phase, au.FAILED, phase)
            self.assertEqual(h.messages, [], phase)


class LoadAdviceGuardTest(unittest.TestCase):
    """In WAIT_MENU and LOADING a load advice must name the target."""

    def test_load_advice_for_another_role_stops(self):
        for phase in (au.WAIT_MENU, au.LOADING):
            h = Harness()
            full_until(h, phase)
            n = len(h.log)
            h.advice = ad.Advice(ad.LOAD, "Carica lo slot 1 (AS Roma).", "master")
            t = h.step()
            self.assertEqual(t.keys, (), phase)
            h.run(5.0)
            self.assertEqual(h.sw.phase, au.FAILED, phase)
            self.assertEqual(h.messages, ["Passaggio automatico fermato: Carica lo slot 1 (AS Roma)."])
            self.assertEqual(len(h.log), n)

    def test_load_advice_for_target_and_learn_keep_going(self):
        for phase in (au.WAIT_MENU, au.LOADING):
            for adv in (ad.Advice(ad.LOAD, "Carica lo slot 2 (Frosinone).", "slave"),
                        ad.Advice(ad.LEARN, "Slot non rilevato", "master")):
                h = Harness()
                full_until(h, phase)
                h.advice = adv
                h.run(3.0)
                self.assertNotEqual(h.sw.phase, au.FAILED, (phase, adv.kind))


class RestartTest(unittest.TestCase):
    """After a stop the same Switcher starts clean: full key list, all waits."""

    def reference(self):
        h = Harness()
        full_run(h)
        return [(round(t, 3), k) for t, k in h.log]

    def restart_and_compare(self, h):
        self.assertEqual(h.sw.phase, au.FAILED)
        h.log, h.messages = [], []
        h.status, h.advice = loaded("master"), SAVE_ADVICE
        t0 = h.now
        full_run(h)
        self.assertEqual(h.sw.phase, au.DONE)
        self.assertEqual(h.keys(), au.save_keys(1) + au.exit_keys() + au.load_keys(2))
        self.assertEqual([(round(t - t0, 3), k) for t, k in h.log], self.reference())
        self.assertEqual(h.messages, [au.MSG_DONE])
        times = [t for t, _ in h.log]
        n = len(au.save_keys(1))
        self.assertGreaterEqual(times[0] - t0, au.FOCUS_WAIT - 1e-6)
        self.assertGreaterEqual(times[n] - times[n - 1], au.POST_SAVE_WAIT - 1e-6)
        self.assertGreaterEqual(times[n + 3] - times[n + 2], au.POST_EXIT_WAIT - 1e-6)

    def test_restart_after_stop_during_saving(self):
        h = Harness()
        h.start()
        while len(h.log) < 7:
            h.step()
        h.sw.stop("Fermato.")
        h.step()
        self.restart_and_compare(h)

    def test_restart_after_stop_during_post_save_wait(self):
        h = Harness()
        h.start()
        h.until(au.WAIT_SAVED)
        h.advice = LOAD_ADVICE
        h.run(1.0)
        self.assertEqual(h.sw.phase, au.EXITING)     # inside the post-save wait
        h.sw.stop("Fermato.")
        h.step()
        self.restart_and_compare(h)

    def test_restart_after_failure_during_saving(self):
        h = Harness()
        h.start()
        while len(h.log) < 4:
            h.step()
        h.in_front = False
        h.step()
        h.in_front = True
        self.restart_and_compare(h)


READY = ms.MenuState(ready=True, on_advance=True, clear=True)
MENU_TEXT = ("Passaggio automatico fermato: il menu del gioco non è pronto."
             " Controlla il gioco e continua a mano.")


def menu(**fields):
    return monitor.Status(monitor.LOADED, role="master", date=DAY,
                          menu=ms.MenuState(**fields))


class MenuSignalTest(unittest.TestCase):
    """FOCUS does not begin the keys while a field of the menu signal is False."""

    BLOCKING = ({"ready": False}, {"ready": True, "on_advance": False, "clear": True},
                {"clear": False}, {"ready": False, "clear": False})

    def assert_held_then_resumes(self, h):
        h.start()
        h.run(5.0)
        self.assertEqual(h.keys(), [])
        self.assertEqual(h.sw.phase, au.FOCUS)
        h.status = dataclasses.replace(h.status, menu=READY)
        h.run(2.4)                                  # a full FOCUS_WAIT again
        self.assertEqual(h.keys(), [])
        h.run(0.3)
        self.assertEqual(h.keys(), ["right"])
        self.assertEqual(h.sw.phase, au.SAVING)

    def test_a_false_field_holds_the_keys_and_resumes_after_focus_wait(self):
        for fields in self.BLOCKING:
            with self.subTest(fields=fields):
                self.assert_held_then_resumes(Harness(status=menu(**fields)))

    def test_false_field_until_focus_timeout_fails_with_menu_message(self):
        for fields in self.BLOCKING:
            with self.subTest(fields=fields):
                h = Harness(status=menu(**fields))
                h.start()
                h.run(29.8)
                self.assertEqual(h.sw.phase, au.FOCUS)
                h.run(0.5)
                self.assertEqual(h.sw.phase, au.FAILED)
                self.assertEqual(h.messages, [MENU_TEXT])
                self.assertEqual(h.log, [])

    def test_menu_message_is_exact(self):
        self.assertEqual(au.MSG_MENU, MENU_TEXT)
        self.assertTrue(au.MSG_MENU.endswith(au.TAIL))

    def test_foreground_lost_after_the_menu_held_fails_with_foreground_message(self):
        h = Harness(status=menu(ready=False))
        h.start()
        h.run(10.0)
        h.in_front = False
        h.run(25.0)
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, [NOT_FRONT])
        self.assertEqual(h.log, [])

    def test_none_fields_hold_nothing(self):
        for fields in ({}, {"ready": None, "on_advance": None, "clear": None}):
            with self.subTest(fields=fields):
                h = Harness(status=menu(**fields))
                h.start()
                h.run(2.7)
                self.assertEqual(h.keys(), ["right"])

    def test_status_without_menu_holds_nothing(self):
        class Bare:                               # an older stand-in without .menu
            state, role, date = monitor.LOADED, "master", DAY
        h = Harness(status=Bare())
        h.start()
        h.run(2.7)
        self.assertEqual(h.keys(), ["right"])

    def test_signal_not_looked_at_after_the_first_key(self):
        for fields in self.BLOCKING:
            with self.subTest(fields=fields):
                h = Harness(status=menu(ready=True, on_advance=True, clear=True))
                h.start()
                h.run(2.7)
                self.assertEqual(h.keys(), ["right"])
                h.status = menu(**fields)             # e.g. ready=False during SAVING
                h.until(au.WAIT_SAVED)
                self.assertEqual(h.keys(), au.save_keys(1))

    def test_load_start_is_held_too(self):
        h = Harness(status=menu(ready=False), advice=LOAD_ADVICE)
        h.start()
        h.run(5.0)
        self.assertEqual(h.keys(), [])
        h.status = menu(ready=True, on_advance=True, clear=True)
        h.run(2.7)
        self.assertEqual(h.keys(), ["esc"])

    def test_untrusted_ready_false_does_not_hold(self):
        for fields in ({"ready": False}, {"ready": False, "clear": None}):
            with self.subTest(fields=fields):
                h = Harness(status=menu(**fields))
                h.sw.start(h.now, h.status, h.advice, trust_ready=False)
                h.run(2.4)
                self.assertEqual(h.keys(), [])
                h.run(0.3)
                self.assertEqual(h.keys(), ["right"])

    def test_untrusted_still_held_by_on_advance_and_clear(self):
        for fields in ({"ready": False, "clear": False},
                       {"ready": True, "on_advance": False, "clear": True}):
            with self.subTest(fields=fields):
                h = Harness(status=menu(**fields))
                h.sw.start(h.now, h.status, h.advice, trust_ready=False)
                h.run(10.0)
                self.assertEqual(h.keys(), [])
                self.assertEqual(h.sw.phase, au.FOCUS)

    def test_trust_ready_is_reset_by_the_next_start(self):
        h = Harness(status=menu(ready=False))
        h.sw.start(h.now, h.status, h.advice, trust_ready=False)
        h.sw.stop()
        h.step()
        h.start()                                 # default: ready is trusted again
        h.run(5.0)
        self.assertEqual(h.keys(), [])

    # -- require_ready: the window started from a ready reading (Task 10) ----
    UNKNOWN_READY = ({}, {"ready": None, "on_advance": True, "clear": True})

    def require_start(self, h):
        h.sw.start(h.now, h.status, h.advice, require_ready=True)

    def test_require_ready_holds_an_unknown_reading(self):
        for fields in self.UNKNOWN_READY:
            with self.subTest(fields=fields):
                h = Harness(status=menu(**fields))
                self.require_start(h)
                h.run(5.0)
                self.assertEqual(h.keys(), [])
                self.assertEqual(h.sw.phase, au.FOCUS)

    def test_require_ready_unknown_until_focus_timeout_fails_with_menu_message(self):
        for fields in self.UNKNOWN_READY:
            with self.subTest(fields=fields):
                h = Harness(status=menu(**fields))
                self.require_start(h)
                h.run(29.8)
                self.assertEqual(h.sw.phase, au.FOCUS)
                h.run(0.5)
                self.assertEqual(h.sw.phase, au.FAILED)
                self.assertEqual(h.messages, [MENU_TEXT])
                self.assertEqual(h.log, [])

    def test_require_ready_unknown_then_ready_waits_a_full_focus_wait(self):
        h = Harness(status=menu())
        self.require_start(h)
        h.run(1.0)
        self.assertEqual(h.keys(), [])
        h.status = menu(ready=True, on_advance=True, clear=True)   # first ready tick at 1.1
        h.run(2.4)                                  # FOCUS_WAIT not over yet
        self.assertEqual(h.keys(), [])
        h.run(0.3)
        self.assertEqual(h.keys(), ["right"])
        self.assertEqual(h.sw.phase, au.SAVING)

    def test_require_ready_with_ready_true_goes_as_usual(self):
        h = Harness(status=menu(ready=True, on_advance=True, clear=True))
        self.require_start(h)
        h.run(2.4)
        self.assertEqual(h.keys(), [])
        h.run(0.3)
        self.assertEqual(h.keys(), ["right"])

    def test_require_ready_still_held_by_on_advance_and_clear(self):
        for fields in ({"ready": True, "on_advance": False, "clear": True},
                       {"ready": True, "on_advance": True, "clear": False}):
            with self.subTest(fields=fields):
                h = Harness(status=menu(**fields))
                self.require_start(h)
                h.run(10.0)
                self.assertEqual(h.keys(), [])
                self.assertEqual(h.sw.phase, au.FOCUS)

    def test_require_ready_is_reset_by_the_next_start(self):
        h = Harness(status=menu())
        self.require_start(h)
        h.sw.stop()
        h.step()
        h.start()                                 # default: unknown holds nothing again
        h.run(2.7)
        self.assertEqual(h.keys(), ["right"])


SAVE_TIMEOUT_TEXT = "Passaggio automatico fermato: il salvataggio non è arrivato." + TAIL


class ForceHarness(Harness):
    """Harness whose start passes force_save and whose ticks pass `saved`."""

    def __init__(self, status=None, advice=LOAD_ADVICE, force_save=True):
        super().__init__(status, advice)
        self.force_save = force_save
        self.saved = False

    def start(self):
        self.sw.start(self.now, self.status, self.advice, force_save=self.force_save)

    def step(self):
        self.now = round(self.now + 0.1, 6)
        t = self.sw.tick(self.now, self.status, self.advice, self.in_front, self.key_ok,
                         saved=self.saved)
        self.assertions(t)
        for k in t.keys:
            self.log.append((self.now, k))
        if t.message:
            self.messages.append(t.message)
        return t


def forced_full_run(h):
    """Like full_run, but the advice stays LOAD across the save and the slot
    event (saved) arrives one second into WAIT_SAVED."""
    h.start()
    for _ in range(20000):
        ph = h.sw.phase
        if ph == au.WAIT_SAVED and not h.saved:
            h.run(1.0)
            h.saved = True
        elif ph == au.WAIT_MENU:
            h.run(1.0)
            h.status = NO_ML
        elif ph == au.WAIT_LOADED:
            h.run(1.0)
            h.status = loaded("slave")
        elif ph in (au.DONE, au.FAILED):
            return
        h.step()
    raise AssertionError("did not finish")


class ForceSaveTest(unittest.TestCase):
    """2c Task 6, rule 2: from the "carica" advice with force_save the run
    saves first, and leaves only once the slot event proves the save."""

    def wait_saved(self):
        h = ForceHarness(status=loaded("master"))
        h.start()
        h.until(au.WAIT_SAVED)
        return h, h.log[-1][0]

    def test_load_start_with_force_save_saves_exits_and_loads(self):
        h = ForceHarness(status=loaded("master"))
        forced_full_run(h)
        self.assertEqual(h.sw.phase, au.DONE)
        self.assertEqual(h.keys(), au.save_keys(1) + au.exit_keys() + au.load_keys(2))
        self.assertEqual(h.messages, ["Passaggio automatico completato."])

    def test_save_keys_use_the_slot_of_the_loaded_world_and_load_the_advice_role(self):
        h = ForceHarness(status=loaded("slave"), advice=ad.Advice(ad.LOAD, "carica 1", "master"))
        h.start()
        h.until(au.WAIT_SAVED)
        self.assertEqual(h.keys(), au.save_keys(2))
        h.saved = True
        h.until(au.WAIT_MENU)
        h.status = NO_ML
        h.until(au.WAIT_LOADED)
        self.assertEqual(h.keys(), au.save_keys(2) + au.exit_keys() + au.load_keys(1))

    def test_load_advice_alone_is_not_proof_of_the_save(self):
        h, _ = self.wait_saved()
        n = len(h.log)
        h.run(20.0)                                 # LOAD -> slave all along, no slot event
        self.assertEqual(h.sw.phase, au.WAIT_SAVED)
        self.assertEqual(len(h.log), n)
        self.assertNotIn("esc", h.keys())

    def test_no_slot_event_within_save_timeout_stops(self):
        h, t_last = self.wait_saved()
        while h.sw.phase == au.WAIT_SAVED:
            h.step()
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertAlmostEqual(h.now - t_last, au.SAVE_TIMEOUT, places=3)
        self.assertEqual(h.messages, [SAVE_TIMEOUT_TEXT])
        self.assertNotIn("esc", h.keys())
        h.saved = True
        h.run(5.0)
        self.assertNotIn("esc", h.keys())

    def test_saved_with_load_advice_exits(self):
        h, t_last = self.wait_saved()
        h.run(8.0)
        h.saved = True
        t = h.step()
        self.assertEqual(t.keys, ("esc",))
        self.assertEqual(h.sw.phase, au.EXITING)

    def test_saved_is_latched(self):
        h, _ = self.wait_saved()
        h.run(1.0)
        h.saved = True
        h.advice = ad.Advice(ad.WAIT_COPY, "Attendo", "master")
        h.step()                                    # saved seen while the copy is awaited
        h.saved = False
        h.run(3.0)
        self.assertEqual(h.sw.phase, au.WAIT_SAVED)
        h.advice = LOAD_ADVICE
        h.run(3.0)                                  # past POST_SAVE_WAIT
        self.assertIn("esc", h.keys())

    def test_saved_still_waits_for_the_load_advice(self):
        for adv in (ad.Advice(ad.WAIT_COPY, "Attendo", "master"), SAVE_ADVICE):
            with self.subTest(kind=adv.kind):
                h, _ = self.wait_saved()
                h.saved = True
                h.advice = adv
                h.run(10.0)
                self.assertEqual(h.sw.phase, au.WAIT_SAVED)
                self.assertNotIn("esc", h.keys())
                h.advice = LOAD_ADVICE
                t = h.step()
                self.assertEqual(t.keys, ("esc",))

    def test_saved_with_save_or_wait_copy_until_timeout_stops(self):
        h, t_last = self.wait_saved()
        h.saved = True
        h.advice = SAVE_ADVICE
        while h.sw.phase == au.WAIT_SAVED:
            h.step()
        self.assertAlmostEqual(h.now - t_last, au.SAVE_TIMEOUT, places=3)
        self.assertEqual(h.messages, [SAVE_TIMEOUT_TEXT])
        self.assertNotIn("esc", h.keys())

    def test_every_other_advice_in_wait_saved_stops_with_its_text(self):
        others = [ad.Advice(kind, "testo " + kind, "master")
                  for kind in (ad.FOREIGN, ad.BLIND, ad.OLD_SAVE, ad.UNREGISTERED,
                               ad.WRONG_SLOT, ad.PLAY, ad.WAIT, ad.LEARN)]
        others.append(ad.Advice(ad.LOAD, "testo carica master", "master"))
        for saved in (False, True):
            for adv in others:
                with self.subTest(saved=saved, kind=adv.kind, role=adv.role):
                    h, _ = self.wait_saved()
                    h.run(7.0)
                    h.saved = saved
                    h.advice = adv
                    h.step()
                    self.assertEqual(h.sw.phase, au.FAILED)
                    self.assertEqual(h.messages, ["Passaggio automatico fermato: " + adv.text])
                    self.assertNotIn("esc", h.keys())

    def test_no_exit_key_before_post_save_wait_even_if_saved_is_early(self):
        h, t_last = self.wait_saved()
        n = len(h.log)
        h.saved = True
        h.run(6.5)
        self.assertEqual(h.keys()[n:n + 1], ["esc"])
        first = h.log[n][0]
        self.assertGreaterEqual(first - t_last, au.POST_SAVE_WAIT - 1e-6)
        self.assertLess(first - t_last, au.POST_SAVE_WAIT + 0.15)

    def test_focus_and_saving_expect_load_advice_for_the_target(self):
        h = ForceHarness(status=loaded("master"))
        h.start()
        h.run(2.7)
        self.assertEqual(h.keys(), ["right"])       # LOAD -> slave: the save keys go out
        for phase_steps in (0.0, 5.0):
            for adv in (SAVE_ADVICE, ad.Advice(ad.LOAD, "carica lo slot 1", "master"),
                        PLAY_ADVICE, ad.Advice(ad.WAIT_COPY, "Attendo", "master")):
                with self.subTest(after=phase_steps, kind=adv.kind, role=adv.role):
                    h = ForceHarness(status=loaded("master"))
                    h.start()
                    h.run(1.0 + phase_steps)        # FOCUS, or SAVING after 5 s
                    expected = au.SAVING if phase_steps else au.FOCUS
                    self.assertEqual(h.sw.phase, expected)
                    n = len(h.log)
                    h.advice = adv
                    t = h.step()
                    self.assertEqual(t.keys, ())
                    self.assertEqual(h.sw.phase, au.FAILED)
                    self.assertEqual(h.messages, ["Passaggio automatico fermato: " + adv.text])
                    h.run(5.0)
                    self.assertEqual(len(h.log), n)

    def test_saved_before_the_last_save_key_is_not_proof(self):
        # the reviewer's probe: saved=True for one FOCUS tick only, and saved=True
        # on every FOCUS and SAVING tick; then never again in WAIT_SAVED
        for early in ("one focus tick", "focus and saving"):
            with self.subTest(early):
                h = ForceHarness(status=loaded("master"))
                h.start()
                h.saved = True
                h.step()
                self.assertEqual(h.sw.phase, au.FOCUS)
                if early == "one focus tick":
                    h.saved = False
                h.until(au.WAIT_SAVED)          # the tick of the last save key gets it too
                self.assertEqual(h.keys(), au.save_keys(1))
                h.saved = False
                while h.sw.phase == au.WAIT_SAVED:
                    h.step()
                self.assertEqual(h.sw.phase, au.FAILED)
                self.assertEqual(h.messages, [SAVE_TIMEOUT_TEXT])
                self.assertNotIn("esc", h.keys())

    def test_saved_early_changes_nothing(self):
        """An early saved=True gives the same run as none at all: same keys at the
        same times, and the exit only after saved=True in WAIT_SAVED."""
        runs = []
        for early in (False, True):
            h = ForceHarness(status=loaded("master"))
            h.saved = early
            h.start()
            h.until(au.WAIT_SAVED)
            h.saved = False
            h.run(10.0)
            self.assertEqual(h.sw.phase, au.WAIT_SAVED)
            h.saved = True
            h.step()
            runs.append((h.log, h.messages, h.sw.phase))
        self.assertEqual(runs[0], runs[1])
        self.assertEqual(runs[1][0][-1][1], "esc")
        self.assertEqual(runs[1][2], au.EXITING)

    def test_saved_first_seen_in_wait_saved_proceeds(self):
        h, t_last = self.wait_saved()
        h.saved = True
        h.step()                                    # first WAIT_SAVED tick: latched
        h.saved = False
        h.run(6.0)
        self.assertEqual(h.keys()[-1:], ["esc"])
        first_esc = [t for t, k in h.log if k == "esc"][0]
        self.assertGreaterEqual(first_esc - t_last, au.POST_SAVE_WAIT - 1e-6)

    def test_date_change_in_wait_saved_stops_even_when_saved(self):
        h, _ = self.wait_saved()
        h.run(7.0)
        h.saved = True
        h.status = loaded("master", NEXT_DAY)
        t = h.step()
        self.assertEqual(t.keys, ())
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, [STATE_CHANGED])
        self.assertNotIn("esc", h.keys())

    def test_date_change_in_saving_stops(self):
        h = ForceHarness(status=loaded("master"))
        h.start()
        while len(h.log) < 5:
            h.step()
        h.status = loaded("master", NEXT_DAY)
        h.step()
        h.run(5.0)
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, [STATE_CHANGED])
        self.assertEqual(len(h.log), 5)

    def test_force_save_off_keeps_the_load_start_as_today(self):
        h = ForceHarness(status=loaded("master"), force_save=False)
        h.saved = True
        forced_full_run(h)
        self.assertEqual(h.keys(), au.exit_keys() + au.load_keys(2))
        self.assertEqual(h.sw.phase, au.DONE)

    def test_save_start_with_force_save_is_identical_to_today(self):
        plain = Harness()
        full_run(plain)
        forced = ForceHarness(status=loaded("master"), advice=SAVE_ADVICE)
        forced.start()
        for _ in range(20000):                      # full_run, with saved never set
            ph = forced.sw.phase
            if ph == au.WAIT_SAVED:
                forced.run(1.0)
                forced.advice = LOAD_ADVICE
            elif ph == au.WAIT_MENU:
                forced.run(1.0)
                forced.status = NO_ML
            elif ph == au.WAIT_LOADED:
                forced.run(1.0)
                forced.status = loaded("slave")
            elif ph in (au.DONE, au.FAILED):
                break
            forced.step()
        self.assertEqual(forced.log, plain.log)
        self.assertEqual(forced.messages, plain.messages)
        self.assertEqual(forced.sw.phase, au.DONE)

    def test_save_start_ignores_saved(self):
        h = ForceHarness(status=loaded("master"), advice=SAVE_ADVICE)
        h.start()
        h.until(au.WAIT_SAVED)
        h.saved = True                               # advice still SAVE: waited for, as today
        h.run(10.0)
        self.assertEqual(h.sw.phase, au.WAIT_SAVED)
        self.assertNotIn("esc", h.keys())
        h.saved = False
        h.advice = LOAD_ADVICE                       # today's proof: the advice alone
        t = h.step()
        self.assertEqual(t.keys, ("esc",))
        h2 = ForceHarness(status=loaded("master"), advice=SAVE_ADVICE)
        h2.start()
        h2.until(au.WAIT_SAVED)
        h2.advice = ad.Advice(ad.WAIT_COPY, "Attendo", "master")
        while h2.sw.phase == au.WAIT_SAVED:
            h2.step()
        self.assertEqual(h2.messages, [SAVE_TIMEOUT_TEXT])

    def test_force_save_is_reset_by_the_next_start(self):
        h = ForceHarness(status=loaded("master"))
        h.start()
        h.sw.stop()
        h.step()
        h.messages.clear()
        h.sw.start(h.now, h.status, h.advice)        # default: no forced save
        h.until(au.WAIT_MENU)
        self.assertEqual(h.keys(), au.exit_keys())

    def test_saved_is_reset_by_the_next_start(self):
        h, _ = self.wait_saved()
        h.saved = True
        h.step()                                     # latched, still within POST_SAVE_WAIT
        h.sw.stop()
        h.step()
        h.saved = False
        h.log.clear()
        h.start()
        h.until(au.WAIT_SAVED)
        h.run(20.0)
        self.assertEqual(h.sw.phase, au.WAIT_SAVED)
        self.assertNotIn("esc", h.keys())

    def test_trust_ready_and_force_save_together(self):
        h = ForceHarness(status=menu(ready=False))
        h.sw.start(h.now, h.status, h.advice, trust_ready=False, force_save=True)
        h.run(2.7)
        self.assertEqual(h.keys(), ["right"])

def ready_loaded(role, date=DAY):
    return monitor.Status(monitor.LOADED, role=role, date=date,
                          menu=ms.MenuState(ready=True, on_advance=True, clear=True))


class ReloadHarness(ForceHarness):
    """Harness for a save-and-reload run: PLAY advice throughout by default."""

    def __init__(self, status=None, advice=PLAY_ADVICE, require_ready=True):
        super().__init__(status, advice)
        self.require_ready = require_ready

    def start(self):
        self.sw.start_reload(self.now, self.status, require_ready=self.require_ready)


def reload_run(h, world):
    """Drive a reload to the end: the slot event arrives one second into
    WAIT_SAVED, then the menu, then the same world again."""
    h.start()
    for _ in range(20000):
        ph = h.sw.phase
        if ph == au.WAIT_SAVED and not h.saved:
            h.run(1.0)
            h.saved = True
        elif ph == au.WAIT_MENU:
            h.run(1.0)
            h.status = NO_ML
        elif ph == au.WAIT_LOADED:
            h.run(1.0)
            h.status = loaded(world)
        elif ph in (au.DONE, au.FAILED):
            return
        h.step()
    raise AssertionError("did not finish")


class ReloadRunTest(unittest.TestCase):
    def test_reload_run_key_sequence(self):
        for world, slot in (("master", 1), ("slave", 2)):
            with self.subTest(world=world):
                h = ReloadHarness(status=ready_loaded(world))
                reload_run(h, world)
                self.assertEqual(h.sw.phase, au.DONE)
                self.assertEqual(h.keys(),
                                 au.save_keys(slot) + au.exit_keys() + au.load_keys(slot))
                self.assertEqual(h.messages, [au.MSG_DONE])

    def test_waits_for_the_slot_event_not_for_the_advice(self):
        h = ReloadHarness(status=ready_loaded("master"))
        h.start()
        h.until(au.WAIT_SAVED)
        t_last = h.log[-1][0]
        while h.sw.phase == au.WAIT_SAVED:
            h.step()
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertAlmostEqual(h.now - t_last, au.SAVE_TIMEOUT, places=3)
        self.assertEqual(h.messages, [au.MSG_SAVE_TIMEOUT])
        self.assertNotIn("esc", h.keys())

    def test_saved_before_wait_saved_is_not_latched(self):
        # a slot event seen before the last save key proves nothing about this save
        h = ReloadHarness(status=ready_loaded("master"))
        h.start()
        h.saved = True                              # every FOCUS and SAVING tick
        h.until(au.WAIT_SAVED)
        self.assertEqual(h.keys(), au.save_keys(1))
        h.saved = False
        while h.sw.phase == au.WAIT_SAVED:
            h.step()
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, [au.MSG_SAVE_TIMEOUT])
        self.assertNotIn("esc", h.keys())

    def test_other_world_loaded_fails(self):
        h = ReloadHarness(status=ready_loaded("master"))
        h.start()
        h.until(au.WAIT_SAVED)
        h.saved = True
        h.until(au.WAIT_MENU)
        h.status = NO_ML
        h.until(au.WAIT_LOADED)
        h.status = loaded("slave")
        h.run(0.2)
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, [au.MSG_OTHER_WORLD])

    def test_bad_advice_stops(self):
        for kind in au._BAD_ADVICE:
            with self.subTest(kind=kind):
                h = ReloadHarness(status=ready_loaded("master"))
                h.start()
                h.until(au.WAIT_SAVED)
                h.saved = True
                h.advice = ad.Advice(kind, "Consiglio storto.", "master")
                h.step()
                self.assertEqual(h.sw.phase, au.FAILED)
                self.assertEqual(h.messages, [au._STOP + "Consiglio storto."])
                self.assertNotIn("esc", h.keys())

    def test_date_change_before_exit_stops(self):
        h = ReloadHarness(status=ready_loaded("master"))
        h.start()
        h.until(au.WAIT_SAVED)
        h.saved = True
        h.status = loaded("master", NEXT_DAY)
        h.run(0.2)
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertEqual(h.messages, [au.MSG_STATE_CHANGED])
        self.assertNotIn("esc", h.keys())

    def test_cannot_start_while_running(self):
        h = ReloadHarness(status=ready_loaded("master"))
        h.start()
        self.assertFalse(h.sw.can_start_reload(h.status))
        with self.assertRaises(ValueError):
            h.sw.start_reload(h.now, h.status)

    def test_cannot_start_without_a_loaded_world(self):
        sw = au.Switcher(CFG)
        for status in (NO_ML, monitor.Status(monitor.LOADED, role="other", date=DAY)):
            self.assertFalse(sw.can_start_reload(status))
            with self.assertRaises(ValueError):
                sw.start_reload(0.0, status)
        self.assertTrue(sw.can_start_reload(loaded("slave")))

    def test_can_start_again_after_done_and_failed(self):
        h = ReloadHarness(status=ready_loaded("master"))
        reload_run(h, "master")
        self.assertTrue(h.sw.can_start_reload(h.status))
        h.sw.stop()                                  # no-op once DONE
        h2 = ReloadHarness(status=ready_loaded("master"))
        h2.start()
        h2.sw.stop()
        self.assertEqual(h2.sw.phase, au.FAILED)
        self.assertTrue(h2.sw.can_start_reload(loaded("master")))

    def test_require_ready_holds_an_unknown_menu(self):
        h2 = ReloadHarness(status=loaded("master"))
        h2.start()
        h2.run(5.0)
        self.assertEqual(h2.keys(), [])
        h3 = ReloadHarness(status=loaded("master"), require_ready=False)
        h3.start()
        h3.run(3.0)
        self.assertEqual(h3.keys(), ["right"])

    def test_stop_ends_the_run(self):
        h = ReloadHarness(status=ready_loaded("master"))
        h.start()
        h.until(au.WAIT_SAVED)
        h.sw.stop("Fermato.")
        h.saved = True
        h.run(10.0)
        self.assertEqual(h.sw.phase, au.FAILED)
        self.assertNotIn("esc", h.keys())

    def test_normal_switch_unchanged(self):
        h = Harness(status=loaded("master"))
        full_run(h)
        self.assertEqual(h.sw.phase, au.DONE)
        self.assertEqual(h.keys(), au.save_keys(1) + au.exit_keys() + au.load_keys(2))


if __name__ == "__main__":
    unittest.main()
