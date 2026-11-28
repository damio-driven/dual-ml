import unittest

from dualml import keys

EXT = 0x0001
UP = 0x0002
SCAN = 0x0008


class FakeUser32:
    """Records what SendInput receives; never touches the real system."""

    def __init__(self, title="SP Football Life 2027", hwnd=1234, send_ok=True,
                 set_fg_ok=True):
        self.title = title
        self.hwnd = hwnd
        self.send_ok = send_ok
        self.set_fg_ok = set_fg_ok
        self.sent = []
        self.focused = []
        self.events = []
        self.fail_at = set()   # indices of SendInput calls that fail (0 = first call)

    def GetForegroundWindow(self):
        return 99

    def GetWindowTextW(self, hwnd, buf, n):
        buf.value = self.title
        return len(self.title)

    def FindWindowW(self, cls, title):
        self.events.append(("find", cls, title))
        return self.hwnd or None

    def SetForegroundWindow(self, hwnd):
        self.focused.append(hwnd)
        return 1 if self.set_fg_ok else 0

    def SendInput(self, n, ptr, size):
        inp = ptr._obj
        index = sum(1 for e in self.events if e == ("send",))
        self.events.append(("send",))
        if not self.send_ok or index in self.fail_at:
            return 0
        self.sent.append((inp.u.ki.wScan, inp.u.ki.dwFlags))
        return n


def sender(u, sleeps=None):
    return keys.KeySender(u, sleep=(sleeps.append if sleeps is not None else lambda s: None))


class KeySenderTest(unittest.TestCase):
    def test_press_sends_down_then_up_with_scan_code(self):
        u = FakeUser32(title="SP Football Life 2027")
        self.assertTrue(keys.KeySender(u, sleep=lambda s: None).press("down"))
        self.assertEqual(u.sent, [(0x50, 0x0008 | 0x0001), (0x50, 0x0008 | 0x0001 | 0x0002)])

    def test_press_sends_nothing_when_another_window_is_in_front(self):
        u = FakeUser32(title="Blocco note")
        self.assertFalse(keys.KeySender(u, sleep=lambda s: None).press("enter"))
        self.assertEqual(u.sent, [])

    def test_enter_is_not_extended(self):
        u = FakeUser32()
        self.assertTrue(sender(u).press("enter"))
        self.assertEqual(u.sent, [(0x1C, SCAN), (0x1C, SCAN | UP)])

    def test_unknown_key_raises_value_error(self):
        u = FakeUser32()
        with self.assertRaises(ValueError):
            sender(u).press("space")
        self.assertEqual(u.sent, [])

    def test_title_must_match_exactly(self):
        for title in ("SP Football Life 2027 - x", "sp football life 2027", " SP Football Life 2027", ""):
            u = FakeUser32(title=title)
            ks = sender(u)
            self.assertFalse(ks.game_in_front(), title)
            self.assertFalse(ks.press("up"), title)
            self.assertEqual(u.sent, [], title)
        self.assertTrue(sender(FakeUser32()).game_in_front())

    def test_focus_game_false_when_window_missing(self):
        u = FakeUser32(hwnd=0)
        self.assertFalse(sender(u).focus_game())
        self.assertEqual(u.focused, [])

    def test_focus_game_brings_window_to_front(self):
        u = FakeUser32(hwnd=777)
        self.assertTrue(sender(u).focus_game())
        self.assertEqual(u.focused, [777])
        self.assertEqual(u.sent, [])

    def test_send_input_failure_returns_false(self):
        u = FakeUser32(send_ok=False)
        self.assertFalse(sender(u).press("down"))
        self.assertEqual(u.sent, [])

    def test_press_holds_between_down_and_up(self):
        u = FakeUser32()
        sleeps = []
        self.assertTrue(sender(u, sleeps).press("left"))
        self.assertEqual(sleeps, [keys.HOLD_MS / 1000])
        self.assertEqual(u.sent, [(0x4B, SCAN | EXT), (0x4B, SCAN | EXT | UP)])

    def test_window_checked_before_every_press(self):
        u = FakeUser32()
        ks = sender(u)
        self.assertTrue(ks.press("up"))
        u.title = "Altro"
        self.assertFalse(ks.press("up"))
        self.assertEqual(len(u.sent), 2)

    def sends(self, u):
        return u.events.count(("send",))

    def test_up_sent_even_if_foreground_lost_while_held(self):
        u = FakeUser32()
        def sleep(s):
            u.title = "Blocco note"              # another window comes forward mid-press
        self.assertTrue(keys.KeySender(u, sleep=sleep).press("down"))
        self.assertEqual(u.sent, [(0x50, SCAN | EXT), (0x50, SCAN | EXT | UP)])

    def test_up_retried_once_after_failure(self):
        u = FakeUser32()
        u.fail_at = {1}
        self.assertTrue(sender(u).press("enter"))
        self.assertEqual(self.sends(u), 3)
        self.assertEqual(u.sent, [(0x1C, SCAN), (0x1C, SCAN | UP)])

    def test_up_failing_twice_returns_false(self):
        u = FakeUser32()
        u.fail_at = {1, 2}
        self.assertFalse(sender(u).press("enter"))
        self.assertEqual(self.sends(u), 3)

    def test_sleep_raising_still_sends_up(self):
        u = FakeUser32()
        def sleep(s):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            keys.KeySender(u, sleep=sleep).press("left")
        self.assertEqual(u.sent, [(0x4B, SCAN | EXT), (0x4B, SCAN | EXT | UP)])

    def test_input_struct_size(self):
        import ctypes
        want = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        self.assertEqual(ctypes.sizeof(keys.INPUT), want)

    def test_scan_table(self):
        self.assertEqual(keys.SCAN, {
            "up": (0x48, True), "down": (0x50, True), "left": (0x4B, True),
            "right": (0x4D, True), "enter": (0x1C, False), "esc": (0x01, False)})
        self.assertEqual((keys.GAME_TITLE, keys.HOLD_MS), ("SP Football Life 2027", 60))


if __name__ == "__main__":
    unittest.main()
