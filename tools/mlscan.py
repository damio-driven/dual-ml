"""Read-only memory scanner for the Master League feasibility probe.

Never writes to the target process: the handle is opened with
PROCESS_QUERY_INFORMATION | PROCESS_VM_READ only.

Usage (python -I mlscan.py ...):
  new  <name> <value> [--size 4] [--proc FL_2027.exe]   full scan, save hits
  next <name> <value>                                   keep hits now equal to value
  list <name> [--max 40]                                show hits with current value
  dump <hex_addr> [length]                              hex dump around an address
"""
import argparse
import ctypes
import ctypes.wintypes as wt
import os
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
MEM_COMMIT = 0x1000
PAGE_GUARD = 0x100
PAGE_NOACCESS = 0x01
WRITABLE = (0x04, 0x08, 0x40, 0x80)  # RW, WRITECOPY, EXEC_RW, EXEC_WRITECOPY
CHUNK = 64 * 1024 * 1024

k32 = ctypes.WinDLL("kernel32", use_last_error=True)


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


k32.OpenProcess.restype = wt.HANDLE
k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k32.VirtualQueryEx.restype = ctypes.c_size_t
k32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
k32.ReadProcessMemory.restype = wt.BOOL
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                  ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]


def find_pid(name):
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"],
                         capture_output=True, text=True).stdout
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) > 1 and parts[0].lower() == name.lower():
            return int(parts[1])
    sys.exit(f"process not running: {name}")


def open_proc(name):
    h = k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, find_pid(name))
    if not h:
        sys.exit(f"OpenProcess failed: error {ctypes.get_last_error()}")
    return h


def regions(h):
    addr, mbi = 0, MBI()
    while k32.VirtualQueryEx(h, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)):
        base, size = mbi.BaseAddress or 0, mbi.RegionSize
        prot = mbi.Protect
        if (mbi.State == MEM_COMMIT and not prot & PAGE_GUARD and prot != PAGE_NOACCESS
                and (prot & 0xFF) in WRITABLE):
            yield base, size
        addr = base + size
        if addr >= 0x7FFFFFFFFFFF:
            break


def read(h, addr, size):
    buf = ctypes.create_string_buffer(size)
    got = ctypes.c_size_t(0)
    if not k32.ReadProcessMemory(h, ctypes.c_void_p(addr), buf, size, ctypes.byref(got)):
        return None
    return buf.raw[:got.value]


def pack(value, size):
    return struct.pack({1: "<b", 2: "<h", 4: "<i", 8: "<q"}[size], value)


def hits_path(name):
    return os.path.join(HERE, f"hits_{name}.txt")


def load(name):
    with open(hits_path(name)) as f:
        size = int(f.readline())
        return size, [int(line, 16) for line in f if line.strip()]


def save(name, size, addrs):
    with open(hits_path(name), "w") as f:
        f.write(f"{size}\n")
        f.writelines(f"{a:X}\n" for a in addrs)


def cmd_new(a):
    h = open_proc(a.proc)
    needle, hits, scanned = pack(a.value, a.size), [], 0
    for base, size in regions(h):
        off = 0
        while off < size:
            n = min(CHUNK, size - off)
            data = read(h, base + off, n)
            if data:
                scanned += len(data)
                i = data.find(needle)
                while i != -1:
                    if (base + off + i) % a.size == 0:
                        hits.append(base + off + i)
                    i = data.find(needle, i + 1)
            off += n
    save(a.name, a.size, hits)
    print(f"scanned {scanned / 2**20:.0f} MiB, {len(hits)} hits -> {hits_path(a.name)}")


def cmd_next(a):
    h = open_proc(a.proc)
    size, addrs = load(a.name)
    needle = pack(a.value, size)
    keep = [x for x in addrs if read(h, x, size) == needle]
    save(a.name, size, keep)
    print(f"{len(addrs)} -> {len(keep)} hits")


def cmd_list(a):
    h = open_proc(a.proc)
    size, addrs = load(a.name)
    print(f"{len(addrs)} hits")
    for x in addrs[:a.max]:
        d = read(h, x, size)
        val = int.from_bytes(d, "little", signed=True) if d else None
        print(f"{x:016X}  {val}")


def cmd_dump(a):
    h = open_proc(a.proc)
    start = int(a.addr, 16)
    data = read(h, start, a.length) or b""
    for i in range(0, len(data), 16):
        row = data[i:i + 16]
        text = "".join(chr(b) if 32 <= b < 127 else "." for b in row)
        print(f"{start + i:016X}  {row.hex(' '):<47}  {text}")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--proc", default="FL_2027.exe")
    s = p.add_subparsers(dest="cmd", required=True)
    x = s.add_parser("new"); x.add_argument("name"); x.add_argument("value", type=int)
    x.add_argument("--size", type=int, default=4, choices=(1, 2, 4, 8)); x.set_defaults(f=cmd_new)
    x = s.add_parser("next"); x.add_argument("name"); x.add_argument("value", type=int); x.set_defaults(f=cmd_next)
    x = s.add_parser("list"); x.add_argument("name"); x.add_argument("--max", type=int, default=40); x.set_defaults(f=cmd_list)
    x = s.add_parser("dump"); x.add_argument("addr"); x.add_argument("length", type=int, nargs="?", default=256); x.set_defaults(f=cmd_dump)
    a = p.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
