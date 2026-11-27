"""Send simulated keys to the game window (probe for plan 2b).

Usage:  python -I keyprobe.py [--focus] [--vk] <keys> [repeat] [pause_ms]

<keys> is one key or a comma-separated sequence: down,down,enter
Keys are sent with SendInput as scan codes (--vk: as virtual keys through
keybd_event). Nothing is sent unless the foreground window title is the
game's. --focus tries to bring the game window to the foreground first.
"""
import ctypes
import sys
import time
from ctypes import wintypes

TITLE = "SP Football Life 2027"
HOLD_MS = 60

# name -> (scan code, extended, virtual key)
KEYS = {
    "up": (0x48, True, 0x26), "down": (0x50, True, 0x28),
    "left": (0x4B, True, 0x25), "right": (0x4D, True, 0x27),
    "enter": (0x1C, False, 0x0D), "esc": (0x01, False, 0x1B),
    "space": (0x39, False, 0x20), "backspace": (0x0E, False, 0x08),
    "tab": (0x0F, False, 0x09),
    "a": (0x1E, False, 0x41), "s": (0x1F, False, 0x53),
    "d": (0x20, False, 0x44), "w": (0x11, False, 0x57),
    "q": (0x10, False, 0x51), "e": (0x12, False, 0x45),
    "x": (0x2D, False, 0x58), "z": (0x2C, False, 0x5A),
    "c": (0x2E, False, 0x43), "v": (0x2F, False, 0x56),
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


user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.GetForegroundWindow.restype = wintypes.HWND
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]


def foreground_title():
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(user32.GetForegroundWindow(), buf, 256)
    return buf.value


def focus():
    hwnd = user32.FindWindowW(None, TITLE)
    if not hwnd:
        return False
    if foreground_title() == TITLE:
        return True
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    # Sharing the input queue with the foreground thread lets this process
    # take the foreground (an Alt tap would open the window's system menu).
    kernel32 = ctypes.WinDLL("kernel32")
    me = kernel32.GetCurrentThreadId()
    other = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
    user32.AttachThreadInput(me, other, True)
    user32.SetForegroundWindow(hwnd)
    user32.AttachThreadInput(me, other, False)
    time.sleep(0.5)
    if foreground_title() == TITLE:
        return True
    # Last resort: a real click on the title bar (SetForegroundWindow is
    # refused when this process does not own the foreground).
    user32.SetProcessDPIAware()
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    user32.SetCursorPos(r.left + 300, r.top + 16)
    time.sleep(0.2)
    user32.mouse_event(2, 0, 0, 0, 0)
    time.sleep(0.05)
    user32.mouse_event(4, 0, 0, 0, 0)
    # The game ignores keys for a moment after it regains the foreground.
    time.sleep(2.5)
    return foreground_title() == TITLE


def _send_scan(scan, extended, up):
    flags = KEYEVENTF_SCANCODE
    if extended:
        flags |= KEYEVENTF_EXTENDEDKEY
    if up:
        flags |= KEYEVENTF_KEYUP
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.u.ki = KEYBDINPUT(0, scan, flags, 0, 0)
    if user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT)) != 1:
        raise ctypes.WinError(ctypes.get_last_error())


def press(name, use_vk=False, hold_ms=HOLD_MS):
    scan, extended, vk = KEYS[name]
    if use_vk:
        ext = KEYEVENTF_EXTENDEDKEY if extended else 0
        user32.keybd_event(vk, scan, ext, 0)
        time.sleep(hold_ms / 1000)
        user32.keybd_event(vk, scan, ext | KEYEVENTF_KEYUP, 0)
    else:
        _send_scan(scan, extended, False)
        time.sleep(hold_ms / 1000)
        _send_scan(scan, extended, True)


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    flags = {a for a in argv if a.startswith("--")}
    if not args or flags - {"--focus", "--vk"}:
        print(__doc__)
        return 2
    names = args[0].lower().split(",")
    unknown = [n for n in names if n not in KEYS]
    if unknown:
        print("unknown key: %s (known: %s)" % (unknown[0], " ".join(sorted(KEYS))))
        return 2
    repeat = int(args[1]) if len(args) > 1 else 1
    pause_ms = int(args[2]) if len(args) > 2 else 400
    if "--focus" in flags and not focus():
        print("cannot bring '%s' to the foreground (now: %r)" % (TITLE, foreground_title()))
        return 1
    for _ in range(repeat):
        for name in names:
            if foreground_title() != TITLE:
                print("stopped: foreground window is %r" % foreground_title())
                return 1
            press(name, "--vk" in flags)
            time.sleep(pause_ms / 1000)
    print("sent %s x%d" % (",".join(names), repeat))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
