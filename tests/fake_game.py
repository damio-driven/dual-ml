"""Fake game for the process tests.

Usage: python fake_game.py [BLOCK_FILE] [--empty] [--two] [--template]   (any order)

Commits exactly blockmap.SIZE bytes with VirtualAlloc (MEM_COMMIT|MEM_RESERVE,
PAGE_READWRITE), fills them from BLOCK_FILE, prints READY and waits until
stdin is closed. --empty allocates nothing; --two allocates two identical
regions; --template also allocates a main-menu template (the block with the
user club token set to 0xFFFFFFFF).
"""
import ctypes
import ctypes.wintypes as wt
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from dualml.blockmap import SIZE, _USER_CLUB_OFF  # noqa: E402

MEM_COMMIT = 0x1000
MEM_RESERVE = 0x2000
PAGE_READWRITE = 0x04

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.VirtualAlloc.restype = ctypes.c_void_p
k32.VirtualAlloc.argtypes = [ctypes.c_void_p, ctypes.c_size_t, wt.DWORD, wt.DWORD]


def alloc_region() -> int:
    addr = k32.VirtualAlloc(None, SIZE, MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE)
    if not addr:
        sys.exit(f"VirtualAlloc failed: error {ctypes.get_last_error()}")
    return addr


def main() -> None:
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    paths = [a for a in sys.argv[1:] if not a.startswith("--")]
    regions = []
    if "--empty" not in flags:
        if len(paths) != 1:
            sys.exit("usage: fake_game.py BLOCK_FILE [--two] | --empty")
        first = alloc_region()
        # Read straight into the region: no second SIZE-byte copy in the heap.
        view = (ctypes.c_char * SIZE).from_address(first)
        with open(paths[0], "rb") as f:
            if f.readinto(memoryview(view).cast("B")) != SIZE:
                sys.exit("block file shorter than SIZE")
        regions.append(first)
        if "--two" in flags:
            second = alloc_region()
            ctypes.memmove(second, first, SIZE)
            regions.append(second)
        if "--template" in flags:
            tpl = alloc_region()
            ctypes.memmove(tpl, first, SIZE)
            ctypes.memset(tpl + _USER_CLUB_OFF, 0xFF, 4)
            regions.append(tpl)
    print("READY", flush=True)
    sys.stdin.read()


if __name__ == "__main__":
    main()
