"""Process-wide search for deal values (spike, stage 5). Read-only.

    python -I tools\\dealscan.py find HEX [HEX...] [--ctx N] [--max N]
        every place in the game process (all committed readable private
        regions) holding the byte pattern(s); for each hit: address, region
        base and size, offset inside the Master League block when it falls
        in it, and N bytes of context (default 32) as u32 words
    python -I tools\\dealscan.py u32 VALUE [VALUE...]   same, for u32 values
    python -I tools\\dealscan.py date D/M/Y [D/M/Y...]   same, for dates
                                                        (u16 y, u8 m, u8 d)
    python -I tools\\dealscan.py pair SLOT ID            same, for the 8-byte
                                                        (slot, id) row key

Used to find where screens read values that are not in the block (contract
end on "La mia squadra", loan buy option fee/wage, transfer news).
"""
import ctypes
import ctypes.wintypes as wt
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(TOOLS)
for p in (TOOLS, APP):
    if p not in sys.path:
        sys.path.insert(0, p)

from dualml import blockmap, process  # noqa: E402

k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class MBI(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_uint64), ("AllocationBase", ctypes.c_uint64),
                ("AllocationProtect", wt.DWORD), ("PartitionId", wt.WORD), ("_a", wt.WORD),
                ("RegionSize", ctypes.c_uint64), ("State", wt.DWORD), ("Protect", wt.DWORD),
                ("Type", wt.DWORD), ("_b", wt.DWORD)]


k32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
k32.VirtualQueryEx.restype = ctypes.c_size_t
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                  ctypes.POINTER(ctypes.c_size_t)]
k32.OpenProcess.restype = wt.HANDLE


def regions(h):
    addr = 0
    m = MBI()
    while k32.VirtualQueryEx(h, ctypes.c_void_p(addr), ctypes.byref(m), ctypes.sizeof(m)):
        if m.State == 0x1000 and m.Protect in (0x04, 0x08, 0x40, 0x80) and m.RegionSize < (1 << 31):
            yield m.BaseAddress, m.RegionSize
        addr = m.BaseAddress + m.RegionSize
        if addr >= (1 << 47):
            break


def read(h, a, n):
    buf = ctypes.create_string_buffer(n)
    got = ctypes.c_size_t(0)
    if k32.ReadProcessMemory(h, ctypes.c_void_p(a), buf, n, ctypes.byref(got)) and got.value:
        return buf.raw[:got.value]
    return b""


def block_bases(pid):
    with process.GameProcess(pid) as p:
        out = []
        for base in p.find_blocks():
            blk = p.read_block(base)
            if blk is not None and blockmap.is_consistent(blk):
                out.append(base)
        return out


def scan(pats, ctx=32, mx=60):
    pid = process.find_pid()
    if not pid:
        raise SystemExit("game not running")
    bases = block_bases(pid)
    h = k32.OpenProcess(0x0410, False, pid)
    total = 0
    for pat in pats:
        print("pattern %s" % pat.hex())
        n = 0
        for base, size in regions(h):
            off = 0
            while off < size:
                chunk = min(64 << 20, size - off)
                data = read(h, base + off, chunk + len(pat) - 1)
                i = data.find(pat)
                while i >= 0 and n < mx:
                    a = base + off + i
                    inb = ["block+0x%07x" % (a - b) for b in bases if b <= a < b + 0x1880000]
                    c0 = max(0, i - ctx // 2) & ~3
                    words = " ".join("%08x" % struct.unpack_from("<I", data, k)[0]
                                     for k in range(c0, min(len(data) - 3, c0 + ctx), 4))
                    print("  0x%x region 0x%x size 0x%x %s | %s" % (a, base, size, inb[0] if inb else "outside", words))
                    n += 1
                    i = data.find(pat, i + 1)
                off += chunk
        total += n
        print("  hits: %d" % n)
    k32.CloseHandle(h)
    return total


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 2:
        print(__doc__)
        return 2
    ctx = int(argv[argv.index("--ctx") + 1]) if "--ctx" in argv else 32
    mx = int(argv[argv.index("--max") + 1]) if "--max" in argv else 60
    vals = [a for i, a in enumerate(argv[1:], 1) if not a.startswith("--") and argv[i - 1] not in ("--ctx", "--max")]
    cmd = argv[0]
    if cmd == "find":
        pats = [bytes.fromhex(v) for v in vals]
    elif cmd == "u32":
        pats = [struct.pack("<I", int(v, 0)) for v in vals]
    elif cmd == "date":
        pats = []
        for v in vals:
            d, m, y = (int(x) for x in v.split("/"))
            pats.append(struct.pack("<HBB", y, m, d))
    elif cmd == "pair":
        pats = [struct.pack("<II", int(vals[0]), int(vals[1]))]
    else:
        print(__doc__)
        return 2
    scan(pats, ctx, mx)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
