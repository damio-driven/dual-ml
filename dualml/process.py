"""Read-only access to the game process.

The process handle is opened with PROCESS_QUERY_INFORMATION | PROCESS_VM_READ
only: nothing in this module can write to the game's memory.
"""
import ctypes
import ctypes.wintypes as wt
import struct

from .blockmap import HEAD_LEN, SIZE, looks_like_block_head
from .sync import layout as L

GAME_EXE = "FL_2027.exe"

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
STILL_ACTIVE = 259
ERROR_ACCESS_DENIED = 5
ERROR_NO_MORE_FILES = 18
TH32CS_SNAPPROCESS = 0x00000002
MEM_COMMIT = 0x1000
MEM_PRIVATE = 0x20000
PAGE_NOACCESS = 0x01
PAGE_READWRITE = 0x04
LIST_MODULES_ALL = 0x03
PAGE_GUARD = 0x100
WRITABLE = (0x04, 0x08, 0x40, 0x80)  # RW, WRITECOPY, EXEC_RW, EXEC_WRITECOPY
USER_SPACE_END = 0x7FFFFFFFFFFF
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class MBI(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wt.DWORD),
        ("PartitionId", wt.WORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wt.DWORD),
        ("Protect", wt.DWORD),
        ("Type", wt.DWORD),
    ]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("cntUsage", wt.DWORD),
        ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wt.DWORD),
        ("cntThreads", wt.DWORD),
        ("th32ParentProcessID", wt.DWORD),
        ("pcPriClassBase", wt.LONG),
        ("dwFlags", wt.DWORD),
        ("szExeFile", wt.WCHAR * 260),
    ]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.OpenProcess.restype = wt.HANDLE
_k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_k32.CloseHandle.restype = wt.BOOL
_k32.CloseHandle.argtypes = [wt.HANDLE]
_k32.GetExitCodeProcess.restype = wt.BOOL
_k32.GetExitCodeProcess.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
_k32.VirtualQueryEx.restype = ctypes.c_size_t
_k32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
_k32.ReadProcessMemory.restype = wt.BOOL
_k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                   ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
_k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
_k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
_k32.Process32FirstW.restype = wt.BOOL
_k32.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
_k32.Process32NextW.restype = wt.BOOL
_k32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]

_psapi = ctypes.WinDLL("psapi", use_last_error=True)
_psapi.EnumProcessModulesEx.restype = wt.BOOL
_psapi.EnumProcessModulesEx.argtypes = [wt.HANDLE, ctypes.POINTER(ctypes.c_void_p), wt.DWORD,
                                        ctypes.POINTER(wt.DWORD), wt.DWORD]


class ProcessGone(Exception):
    """The game process cannot be opened (not running or already exited)."""


class AccessDenied(Exception):
    """The game process exists but may not be opened (error 5): typically the
    game runs elevated and this program does not."""


def find_pid(exe_name: str = GAME_EXE) -> int | None:
    """Pid of the game, None if it is not running. Raises OSError when the
    process list itself cannot be read (then nobody knows if it runs)."""
    snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE_VALUE:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            if entry.szExeFile.lower() == exe_name.lower():
                return entry.th32ProcessID
            ok = _k32.Process32NextW(snap, ctypes.byref(entry))
        err = ctypes.get_last_error()
        if err != ERROR_NO_MORE_FILES:
            # the list ended with a real failure, not at its end: unknown
            raise ctypes.WinError(err)
        return None
    finally:
        _k32.CloseHandle(snap)


class GameProcess:
    def __init__(self, pid: int):
        self.pid = pid
        self.access_mask = PROCESS_QUERY_INFORMATION | PROCESS_VM_READ
        self._h = _k32.OpenProcess(self.access_mask, False, pid)
        if not self._h:
            err = ctypes.get_last_error()
            if err == ERROR_ACCESS_DENIED:
                raise AccessDenied(f"OpenProcess({pid}) failed: access denied")
            raise ProcessGone(f"OpenProcess({pid}) failed: error {err}")

    def __enter__(self) -> "GameProcess":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        if self._h:
            _k32.CloseHandle(self._h)
            self._h = None

    def alive(self) -> bool:
        if not self._h:
            return False
        code = wt.DWORD()
        if not _k32.GetExitCodeProcess(self._h, ctypes.byref(code)):
            return False
        return code.value == STILL_ACTIVE

    def read(self, addr: int, size: int) -> bytes | None:
        if not self._h or size <= 0:
            return None
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t(0)
        if not _k32.ReadProcessMemory(self._h, ctypes.c_void_p(addr), buf, size,
                                      ctypes.byref(got)):
            return None
        if got.value != size:
            return None
        return buf.raw

    def module_base(self) -> int | None:
        """Load address of the main module (the first in the module list),
        None if it cannot be read."""
        if not self._h:
            return None
        mods = (ctypes.c_void_p * 1)()
        needed = wt.DWORD()
        if not _psapi.EnumProcessModulesEx(self._h, mods, ctypes.sizeof(mods),
                                           ctypes.byref(needed), LIST_MODULES_ALL):
            return None
        if needed.value < ctypes.sizeof(ctypes.c_void_p) or not mods[0]:
            return None
        return mods[0]

    def _committed_regions(self):
        """(base, size, protect, type) of every committed region."""
        if not self._h:
            return
        addr, mbi = 0, MBI()
        while addr < USER_SPACE_END and _k32.VirtualQueryEx(
                self._h, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)):
            base, size = mbi.BaseAddress or 0, mbi.RegionSize
            if mbi.State == MEM_COMMIT:
                yield base, size, mbi.Protect, mbi.Type
            addr = base + size

    def _writable_regions(self):
        for base, size, prot, _ in self._committed_regions():
            if _writable(prot):
                yield base, size

    def small_private_regions(self, max_size: int):
        """(base, size) of committed private regions with protection exactly
        PAGE_READWRITE and at most max_size bytes (the small-object heap)."""
        for base, size, prot, typ in self._committed_regions():
            if typ == MEM_PRIVATE and prot == PAGE_READWRITE and size <= max_size:
                yield base, size

    def find_blocks(self) -> list[int]:
        found = []
        for base, size in self._writable_regions():
            if size != SIZE:
                continue
            head = self.read(base, HEAD_LEN)
            if head is not None and looks_like_block_head(head):
                found.append(base)
        return found

    def is_block_region(self, base: int) -> bool:
        """True when `base` still starts a committed writable region of exactly SIZE
        bytes: a base `find_blocks` would list (its head aside). One query, no read."""
        if not self._h:
            return False
        mbi = MBI()
        if not _k32.VirtualQueryEx(self._h, ctypes.c_void_p(base), ctypes.byref(mbi),
                                   ctypes.sizeof(mbi)):
            return False
        return ((mbi.BaseAddress or 0) == base and mbi.RegionSize == SIZE
                and mbi.State == MEM_COMMIT and _writable(mbi.Protect))

    def find_block(self) -> int | None:
        found = self.find_blocks()
        return found[0] if len(found) == 1 else None

    def read_block(self, base: int) -> bytes | None:
        return self.read(base, SIZE)

    def find_regions(self) -> list[int]:
        """Bases of the candidates for the outside region (sec R 3): committed
        private writable regions of exactly REGION_SIZE bytes whose u32 at
        REGION_MAGIC_OFF is REGION_MAGIC."""
        found = []
        for base, size, prot, typ in self._committed_regions():
            if typ != MEM_PRIVATE or size != L.REGION_SIZE or not _writable(prot):
                continue
            magic = self.read(base + L.REGION_MAGIC_OFF, 4)
            if magic is not None and struct.unpack("<I", magic)[0] == L.REGION_MAGIC:
                found.append(base)
        return found

    def find_region(self) -> int | None:
        """The base of the outside region when exactly one is found; None for
        zero or several (never a guess)."""
        found = self.find_regions()
        return found[0] if len(found) == 1 else None

    def read_region(self, base: int) -> bytes | None:
        return self.read(base, L.REGION_SIZE)


def _writable(prot: int) -> bool:
    """A protection that allows writing and is neither a guard page nor no-access."""
    return not prot & PAGE_GUARD and prot != PAGE_NOACCESS and (prot & 0xFF) in WRITABLE
