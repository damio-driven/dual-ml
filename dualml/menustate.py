"""Read-only reader of the Master League menu state.

Recipe from plan 2c, Task 1 (docs/re-notes.md, "Segnale del menu
(29/11/2026)"): two counters among the module globals plus the "selectors"
(UI objects with a cursor) in the small-object heap. Every field is None
when it cannot be determined; unknown never counts as yes.
"""
import struct
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class MenuState:
    ready: bool | None = None       # level 1: menu on screen and listening
    on_advance: bool | None = None  # level 2: cursor on the «Avanzamento» tab
    clear: bool | None = None       # level 3: no submenu, list or dialog open


UNKNOWN = MenuState()
FOUND = {"ready": True, "on_advance": True, "clear": True}   # Task 1 verdicts

# Offsets relative to the base of the main module (FL_2027.exe).
C1_AT = 0x36F95E8      # i32 c1; i32 at +8 is a check that must be 256
C1_CHECK = 256
C2_VT_AT = 0x372CFD0   # qword: method table, must be base + C2_VT; i32 c2 at +8
C2_VT = 0x2999888
SEL_VT = 0x27C1AC0     # first qword of a selector

SEL_READ = 0xA0              # bytes read from selector - 8: block head, method table, fields
SEL_FLAG = 0x90              # i32: 1 for Yes/No dialogs, 0 otherwise
SEL_INDEX = 0x94             # i32: selected entry (tab row: 0 = Avanzamento ... 5 = Sistema)
MENU_COUNTS = (130, 57)      # (c1, c2) on the still Master League menu
TABS = range(6)
MAX_REGION = 0x100000        # selectors live in small private read-write regions
SEARCH_INTERVAL = 2.0        # seconds between two full searches, at least


def head_ok(h: int) -> bool:
    """Allocator header of a live block: size class 0xB0..0x100, low nibble
    2 or 3 (bit 1: this block in use; bit 0: the previous block in use, clear
    when it was freed; bits 2 and 3 clear)."""
    return (h & 0xE) == 2 and 0xB0 <= (h & ~0xF) <= 0x100


def _full(data, size: int) -> bool:
    return isinstance(data, bytes) and len(data) == size


class MenuReader:
    def __init__(self, proc, clock=time.monotonic):
        self._proc = proc               # process.GameProcess (or a stand-in)
        self._clock = clock
        self._pid = None
        self._base: int | None = None
        self._held: list[int] | None = None  # selectors of the last search; None: nothing trustworthy
        self._lost = False                   # a held selector stopped validating since that search
        self._last_search: float | None = None

    def read(self) -> MenuState:
        """Current menu state. Never raises; a field is None when it cannot
        be determined or its level was not found."""
        if not any(FOUND.values()):
            return UNKNOWN
        try:
            st = self._read()
        except Exception:
            return UNKNOWN
        return MenuState(ready=st.ready if FOUND["ready"] else None,
                         on_advance=st.on_advance if FOUND["on_advance"] else None,
                         clear=st.clear if FOUND["clear"] else None)

    def _read(self) -> MenuState:
        pid = self._proc.pid
        if pid != self._pid:            # another process: forget everything
            self._pid, self._base = pid, None
            self._held, self._lost, self._last_search = None, False, None
        if self._base is None:
            base = self._proc.module_base()
            if not isinstance(base, int) or base <= 0:
                return UNKNOWN
            self._base = base
        counts = self._counts()
        if counts is None:
            return UNKNOWN
        sel = self._validate()
        if self._needs_search(counts, sel) and self._may_search():
            lost = self._lost
            found = self._search()
            if lost and not found:
                return UNKNOWN          # the held selector is gone and not found again
            counts = self._counts()     # fresh counters after the search
            if counts is None:
                return UNKNOWN
            sel = self._validate()
        if sel is None:
            return UNKNOWN
        return self._state(counts, sel)

    def _counts(self) -> tuple[int, int] | None:
        d1 = self._proc.read(self._base + C1_AT, 0x10)
        d2 = self._proc.read(self._base + C2_VT_AT, 0x10)
        if not _full(d1, 0x10) or not _full(d2, 0x10):
            return None
        c1, check = struct.unpack_from("<i", d1, 0)[0], struct.unpack_from("<i", d1, 8)[0]
        vt, c2 = struct.unpack_from("<Qi", d2, 0)
        if check != C1_CHECK or vt != self._base + C2_VT:
            return None                 # game changed, or no game started yet
        return c1, c2

    def _selector(self, addr: int) -> tuple[int, int] | None:
        """(flag, index) of a live selector at addr, None otherwise."""
        w = self._proc.read(addr - 8, SEL_READ)
        if not _full(w, SEL_READ):
            return None
        head, vt = struct.unpack_from("<QQ", w, 0)
        if not head_ok(head) or vt != self._base + SEL_VT:
            return None
        return struct.unpack_from("<ii", w, 8 + SEL_FLAG)

    def _validate(self) -> list[tuple[int, int]] | None:
        """Fields of every held selector, freshly read; None (and nothing
        held any more) if any of them no longer validates."""
        if self._held is None:
            return None
        out = []
        for addr in self._held:
            fields = self._selector(addr)
            if fields is None:
                self._held, self._lost = None, True
                return None
            out.append(fields)
        return out

    @staticmethod
    def _needs_search(counts, sel) -> bool:
        if sel is None or not sel:      # nothing trustworthy held, or the held list is empty
            return True
        return counts != MENU_COUNTS and len(sel) < 2   # look for a submenu or dialog

    def _may_search(self) -> bool:
        return (self._last_search is None
                or self._clock() - self._last_search >= SEARCH_INTERVAL)

    def _search(self) -> list[int]:
        self._last_search = self._clock()   # also a failing search waits its turn
        needle = struct.pack("<Q", self._base + SEL_VT)
        found = []
        for rbase, rsize in self._proc.small_private_regions(MAX_REGION):
            if rsize > MAX_REGION:
                continue
            data = self._proc.read(rbase, rsize)
            if not _full(data, rsize):
                continue                # region gone or unreadable meanwhile
            i = data.find(needle)
            while i != -1:
                addr = rbase + i
                if addr % 8 == 0 and self._selector(addr) is not None:
                    found.append(addr)
                i = data.find(needle, i + 1)
        self._held, self._lost = found, False
        return found

    @staticmethod
    def _state(counts, sel) -> MenuState:
        ready = (counts == MENU_COUNTS and len(sel) == 1
                 and sel[0][0] == 0 and sel[0][1] in TABS)
        return MenuState(ready=ready,
                         on_advance=(sel[0][1] == 0) if ready else None,
                         clear=True if ready else (False if len(sel) >= 2 else None))
