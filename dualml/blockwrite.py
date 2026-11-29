"""The only module that opens the game process for writing.

Used only by `restoredump`; the window never imports it. The handle is
opened with PROCESS_QUERY_INFORMATION | PROCESS_VM_READ | PROCESS_VM_WRITE |
PROCESS_VM_OPERATION (0x0438) and the only thing written is a whole Master
League block, in chunks, at the base the caller found.
"""
import ctypes
import ctypes.wintypes as wt

from . import blockmap, process

CHUNK = 0x100000
PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_WRITE = 0x0020
ACCESS = (process.PROCESS_QUERY_INFORMATION | process.PROCESS_VM_READ
          | PROCESS_VM_WRITE | PROCESS_VM_OPERATION)


def _real_kernel32():
    """A kernel32 of its own with 64-bit safe prototypes (handles and
    addresses as pointers, sizes as size_t). Nothing is opened here."""
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wt.HANDLE
    k.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k.WriteProcessMemory.restype = wt.BOOL
    k.WriteProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                     ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    k.CloseHandle.restype = wt.BOOL
    k.CloseHandle.argtypes = [wt.HANDLE]
    return k


class BlockWriter:
    def __init__(self, pid: int, kernel32=None):
        """Open `pid` for writing. process.AccessDenied (error 5) or
        process.ProcessGone (any other error) if it cannot be opened."""
        self.pid = pid
        self._k32 = kernel32 if kernel32 is not None else _real_kernel32()
        self._h = self._k32.OpenProcess(ACCESS, False, pid)
        if not self._h:
            self._h = None
            err = ctypes.get_last_error()
            if err == process.ERROR_ACCESS_DENIED:
                raise process.AccessDenied(f"OpenProcess({pid}) for writing: access denied")
            raise process.ProcessGone(f"OpenProcess({pid}) for writing failed: error {err}")

    def __enter__(self) -> "BlockWriter":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def write(self, base: int, data: bytes) -> bool:
        """Write a whole block at `base`, CHUNK bytes at a time. False, with
        no further chunk written, at the first chunk that fails or is short;
        False with nothing written if `data` is not exactly one block or the
        handle is closed. One pass only: the caller decides what next."""
        if not self._h or not base or len(data) != blockmap.SIZE:
            return False
        for off in range(0, len(data), CHUNK):
            piece = data[off:off + CHUNK]
            written = ctypes.c_size_t(0)
            if not self._k32.WriteProcessMemory(self._h, ctypes.c_void_p(base + off), piece,
                                                len(piece), ctypes.byref(written)):
                return False
            if written.value != len(piece):
                return False
        return True

    def close(self) -> None:
        if self._h:
            h, self._h = self._h, None
            self._k32.CloseHandle(h)
