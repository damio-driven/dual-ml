"""Single-instance guard: a named Windows mutex."""
import ctypes
import ctypes.wintypes as wt

MUTEX_NAME = "Local\\DualMasterLeague"

ERROR_FILE_NOT_FOUND = 2
ERROR_ACCESS_DENIED = 5
SYNCHRONIZE = 0x00100000
ERROR_ALREADY_EXISTS = 183

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateMutexW.restype = wt.HANDLE
_k32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
_k32.OpenMutexW.restype = wt.HANDLE
_k32.OpenMutexW.argtypes = [wt.DWORD, wt.BOOL, wt.LPCWSTR]
_k32.CloseHandle.restype = wt.BOOL
_k32.CloseHandle.argtypes = [wt.HANDLE]


def acquire(name: str = MUTEX_NAME) -> int | None:
    """Handle if this is the first owner; None if another instance owns it."""
    ctypes.set_last_error(0)
    handle = _k32.CreateMutexW(None, False, name)
    err = ctypes.get_last_error()
    if not handle:
        if err == ERROR_ACCESS_DENIED:
            return None
        raise ctypes.WinError(err)
    if err == ERROR_ALREADY_EXISTS:
        _k32.CloseHandle(handle)
        return None
    return handle


def exists(name: str = MUTEX_NAME) -> bool:
    """True while some instance owns the mutex (DualML's window is open). Only
    opens it to look: never creates it, never takes it. Raises OSError when
    the answer is unknown."""
    ctypes.set_last_error(0)
    handle = _k32.OpenMutexW(SYNCHRONIZE, False, name)
    err = ctypes.get_last_error()
    if handle:
        _k32.CloseHandle(handle)
        return True
    if err == ERROR_FILE_NOT_FOUND:
        return False
    if err == ERROR_ACCESS_DENIED:      # it exists, owned by another account's process
        return True
    raise ctypes.WinError(err)


def release(handle: int | None) -> None:
    if handle is not None:
        _k32.CloseHandle(handle)
