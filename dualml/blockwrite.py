"""The only module that opens the game process for writing.

Used only by `restoredump` and `syncwrite`; the window never imports it. The
handle is opened with PROCESS_QUERY_INFORMATION | PROCESS_VM_READ |
PROCESS_VM_WRITE | PROCESS_VM_OPERATION (0x0438) and the only things written
are a whole Master League block (`write`) or ranges of one (`write_ranges`,
never the live pointer), in chunks, at the base the caller found; and ranges
of the outside region (`write_region_ranges`), each inside one table block
k < TABLE_BLOCKS_WRITABLE (never the region header, the directory or the
records from block 600 on).
"""
import ctypes
import ctypes.wintypes as wt
from collections.abc import Sequence

from . import blockmap, process
from .sync import layout as L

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


_POINTER_LO = blockmap.LIVE_POINTER_OFF
_POINTER_HI = blockmap.LIVE_POINTER_OFF + blockmap.LIVE_POINTER_LEN


def _range_ok(r) -> bool:
    """`r` is a non-empty half-open range of ints inside the block that does
    not overlap the live pointer."""
    try:
        lo, hi = r
    except (TypeError, ValueError):
        return False
    if not (isinstance(lo, int) and isinstance(hi, int)):
        return False
    return 0 <= lo < hi <= blockmap.SIZE and (hi <= _POINTER_LO or lo >= _POINTER_HI)


def _region_range_ok(r) -> bool:
    """`r` is a non-empty half-open range of ints inside one table block k <
    TABLE_BLOCKS_WRITABLE of the outside region: never below TABLE_BLOCK_OFF
    (header, directory), never across two blocks, never in block 600 or after."""
    try:
        lo, hi = r
    except (TypeError, ValueError):
        return False
    if not (isinstance(lo, int) and isinstance(hi, int)):
        return False
    if not L.TABLE_BLOCK_OFF <= lo < hi:
        return False
    k = (lo - L.TABLE_BLOCK_OFF) // L.TABLE_BLOCK_STRIDE
    return k < L.TABLE_BLOCKS_WRITABLE and hi <= L.table_block_off(k) + L.TABLE_BLOCK_STRIDE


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
            if not self._put(base + off, data[off:off + CHUNK]):
                return False
        return True

    def write_ranges(self, base: int, data: bytes, ranges: Sequence[tuple[int, int]]) -> bool:
        """Write `data[lo:hi]` at `base + lo` for each half-open range, in
        order, CHUNK bytes at a time. Every range is checked before anything
        is written: False with nothing written if `data` is not exactly one
        block, the handle is closed, or a range is empty, outside the block or
        overlaps the live pointer. False, with no further write, at the first
        write that fails or is short. One pass only: the caller decides what
        next."""
        if not self._h or not base or len(data) != blockmap.SIZE:
            return False
        ranges = list(ranges)
        if not all(_range_ok(r) for r in ranges):
            return False
        return self._put_ranges(base, data, ranges)

    def write_region_ranges(self, base: int, data: bytes,
                            ranges: Sequence[tuple[int, int]]) -> bool:
        """`write_ranges` for the outside region at `base`: every range is
        checked before anything is written; False with nothing written if
        `data` is not exactly one region (REGION_SIZE bytes), the handle is
        closed, or a range is empty or does not lie inside one table block
        k < TABLE_BLOCKS_WRITABLE (`_region_range_ok`). False, with no further
        write, at the first write that fails or is short. One pass only."""
        if not self._h or not base or len(data) != L.REGION_SIZE:
            return False
        ranges = list(ranges)
        if not all(_region_range_ok(r) for r in ranges):
            return False
        return self._put_ranges(base, data, ranges)

    def _put_ranges(self, base: int, data: bytes, ranges: list[tuple[int, int]]) -> bool:
        """Write `data[lo:hi]` at `base + lo` for each checked range, in order,
        CHUNK bytes at a time; False at the first write that fails or is short."""
        for lo, hi in ranges:
            for off in range(lo, hi, CHUNK):
                if not self._put(base + off, bytes(data[off:min(off + CHUNK, hi)])):
                    return False
        return True

    def _put(self, addr: int, piece: bytes) -> bool:
        """One WriteProcessMemory of `piece` at `addr`; False if it fails or is short."""
        written = ctypes.c_size_t(0)
        if not self._k32.WriteProcessMemory(self._h, ctypes.c_void_p(addr), piece,
                                            len(piece), ctypes.byref(written)):
            return False
        return written.value == len(piece)

    def close(self) -> None:
        if self._h:
            h, self._h = self._h, None
            self._k32.CloseHandle(h)
