"""Key sender for the game window.

The only module that calls SendInput. Keys go out as scan codes, and only
while the foreground window title is exactly the game's: the check runs
before every key.
"""
import ctypes
import time
from ctypes import wintypes

GAME_TITLE = "SP Football Life 2027"
HOLD_MS = 60

# name -> (scan code, extended)
SCAN = {
    "up": (0x48, True), "down": (0x50, True),
    "left": (0x4B, True), "right": (0x4D, True),
    "enter": (0x1C, False), "esc": (0x01, False),
}

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
INPUT_KEYBOARD = 1

ULONG_PTR = ctypes.c_size_t


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _U(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def _real_user32():
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    u.SendInput.restype = wintypes.UINT
    u.GetForegroundWindow.restype = wintypes.HWND
    u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    u.FindWindowW.restype = wintypes.HWND
    u.SetForegroundWindow.argtypes = [wintypes.HWND]
    u.SetForegroundWindow.restype = wintypes.BOOL
    u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    return u


class KeySender:
    def __init__(self, user32=None, sleep=time.sleep):
        self._u = user32 if user32 is not None else _real_user32()
        self._sleep = sleep

    def game_in_front(self) -> bool:
        buf = ctypes.create_unicode_buffer(256)
        self._u.GetWindowTextW(self._u.GetForegroundWindow(), buf, 256)
        return buf.value == GAME_TITLE

    def focus_game(self) -> bool:
        """Ask Windows to bring the game window forward. Nothing else: no
        Alt tap, no click. False when the window is missing or refused."""
        hwnd = self._u.FindWindowW(None, GAME_TITLE)
        if not hwnd:
            return False
        return bool(self._u.SetForegroundWindow(hwnd))

    def _send(self, scan: int, extended: bool, up: bool) -> bool:
        flags = KEYEVENTF_SCANCODE
        if extended:
            flags |= KEYEVENTF_EXTENDEDKEY
        if up:
            flags |= KEYEVENTF_KEYUP
        inp = INPUT(type=INPUT_KEYBOARD)
        inp.u.ki = KEYBDINPUT(0, scan, flags, 0, 0)
        return self._u.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) == 1

    def press(self, name: str) -> bool:
        if name not in SCAN:
            raise ValueError(f"unknown key: {name!r}")
        if not self.game_in_front():
            return False
        scan, extended = SCAN[name]
        if not self._send(scan, extended, False):
            return False
        try:
            self._sleep(HOLD_MS / 1000)
        finally:
            # release even if the game lost the foreground meanwhile, or the hold
            # raised: never leave a key down; one retry if the release fails
            up = self._send(scan, extended, True) or self._send(scan, extended, True)
        return up
