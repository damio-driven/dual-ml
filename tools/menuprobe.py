"""Read-only probe for the Master League menu signal (plan 2c, Task 1).

Never writes to the target process: the handle is opened with
PROCESS_QUERY_INFORMATION | PROCESS_VM_READ (0x0410) only.

Addresses may be written as hex (0x1234 or 1234) or as module-relative
expressions: mod+0x1234 (mod = base of FL_2027.exe).

Usage (python -I menuprobe.py ...):
  mod                                   module base, size, PE sections
  regions [--min N]                     writable committed regions
  new  NAME VALUE [--size 4] [--mod]    full scan (or module only), save hits
  next NAME VALUE                       keep hits now equal to VALUE
  list NAME [--max 40]                  show hits with current value
  ptrs ADDR [--span 0x400] [--mod]      qwords pointing into [ADDR-span, ADDR+span]
  chain BASE OFF [OFF ...]              follow a pointer chain, print each step
  vt MODOFF [--field OFF --size 4]      objects whose first qword == mod+MODOFF
  head ADDR [--back 0x800]              qwords before ADDR that point into the module
  dump ADDR [LEN]                       hex dump
  snap NAME SPEC [SPEC ...]             save bytes: SPEC = modrw | ADDR:LEN
  cmp A=s1,s2 B=s3,s4 [--size 4]        offsets constant in class A, never that value in B
  tabcmp s1=V1 s2=V2 ... [--size 4]     offsets whose value equals Vi in snapshot si
  watch ADDR[:SIZE] ... [--n 10 --dt 0.5]  sample values over time
  state [--n N --dt S]                  menu state with the Task 1 recipe + timings
  sample OUT.bin                        write the bytes the recipe reads (test sample)
  --fast (before the command)           search only private PAGE_READWRITE heap
Hits and snapshots live in the folder named by MENUPROBE_DIR (default: ./probe).
The recipe itself is documented in docs/re-notes.md, "Segnale del menu (29/11/2026)".
"""
import argparse
import array
import ctypes
import ctypes.wintypes as wt
import json
import os
import struct
import sys
import time

GAME_EXE = "FL_2027.exe"
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
MEM_COMMIT = 0x1000
PAGE_GUARD = 0x100
PAGE_NOACCESS = 0x01
WRITABLE = (0x04, 0x08, 0x40, 0x80)
CHUNK = 64 * 1024 * 1024
USER_END = 0x7FFFFFFFFFFF
TH32CS_SNAPPROCESS = 0x2

OUT = os.environ.get("MENUPROBE_DIR") or os.path.join(os.getcwd(), "probe")

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)


class MBI(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wt.DWORD), ("PartitionId", wt.WORD),
                ("RegionSize", ctypes.c_size_t), ("State", wt.DWORD),
                ("Protect", wt.DWORD), ("Type", wt.DWORD)]


class MODINFO(ctypes.Structure):
    _fields_ = [("lpBaseOfDll", ctypes.c_void_p), ("SizeOfImage", wt.DWORD),
                ("EntryPoint", ctypes.c_void_p)]


class PE32W(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD),
                ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                ("pcPriClassBase", wt.LONG), ("dwFlags", wt.DWORD),
                ("szExeFile", wt.WCHAR * 260)]


k32.OpenProcess.restype = wt.HANDLE
k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k32.VirtualQueryEx.restype = ctypes.c_size_t
k32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.POINTER(MBI), ctypes.c_size_t]
k32.ReadProcessMemory.restype = wt.BOOL
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                  ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
k32.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(PE32W)]
k32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(PE32W)]
psapi.EnumProcessModulesEx.argtypes = [wt.HANDLE, ctypes.POINTER(ctypes.c_void_p), wt.DWORD,
                                       ctypes.POINTER(wt.DWORD), wt.DWORD]
psapi.GetModuleInformation.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.POINTER(MODINFO), wt.DWORD]


def find_pid(name=GAME_EXE):
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    e = PE32W(); e.dwSize = ctypes.sizeof(e)
    ok = k32.Process32FirstW(snap, ctypes.byref(e))
    while ok:
        if e.szExeFile.lower() == name.lower():
            k32.CloseHandle(snap)
            return e.th32ProcessID
        ok = k32.Process32NextW(snap, ctypes.byref(e))
    k32.CloseHandle(snap)
    sys.exit(f"process not running: {name}")


class Proc:
    def __init__(self):
        self.pid = find_pid()
        self.h = k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, self.pid)
        if not self.h:
            sys.exit(f"OpenProcess failed: error {ctypes.get_last_error()}")
        self._mod = None

    def read(self, addr, size):
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t(0)
        if not k32.ReadProcessMemory(self.h, ctypes.c_void_p(addr), buf, size, ctypes.byref(got)):
            return None
        return buf.raw[:got.value]

    def q(self, addr):
        d = self.read(addr, 8)
        return struct.unpack("<Q", d)[0] if d and len(d) == 8 else None

    def module(self):
        """(base, size) of the main module (first in the module list)."""
        if self._mod is None:
            mods = (ctypes.c_void_p * 1)()
            need = wt.DWORD()
            if not psapi.EnumProcessModulesEx(self.h, mods, ctypes.sizeof(mods), ctypes.byref(need), 3):
                sys.exit(f"EnumProcessModulesEx failed: {ctypes.get_last_error()}")
            mi = MODINFO()
            psapi.GetModuleInformation(self.h, mods[0], ctypes.byref(mi), ctypes.sizeof(mi))
            self._mod = (mi.lpBaseOfDll, mi.SizeOfImage)
        return self._mod

    def sections(self):
        base, _ = self.module()
        hdr = self.read(base, 0x1000)
        e_lfanew = struct.unpack_from("<I", hdr, 0x3C)[0]
        nsec = struct.unpack_from("<H", hdr, e_lfanew + 6)[0]
        optsz = struct.unpack_from("<H", hdr, e_lfanew + 20)[0]
        off = e_lfanew + 24 + optsz
        out = []
        for i in range(nsec):
            name = hdr[off:off + 8].rstrip(b"\0").decode("latin-1")
            vsize, rva = struct.unpack_from("<II", hdr, off + 8)
            ch = struct.unpack_from("<I", hdr, off + 36)[0]
            out.append((name, rva, vsize, ch))
            off += 40
        return out

    def regions(self, writable=True, lo=0, hi=USER_END):
        addr, mbi = lo, MBI()
        while addr < hi and k32.VirtualQueryEx(self.h, ctypes.c_void_p(addr), ctypes.byref(mbi),
                                               ctypes.sizeof(mbi)):
            base, size, prot = mbi.BaseAddress or 0, mbi.RegionSize, mbi.Protect
            if (mbi.State == MEM_COMMIT and not prot & PAGE_GUARD and prot != PAGE_NOACCESS
                    and (not writable or (prot & 0xFF) in WRITABLE)):
                yield base, size, prot, mbi.Type
            addr = base + size

    def mod_rw(self):
        """Writable committed ranges inside the main module."""
        base, size = self.module()
        return [(b, s) for b, s, _, _ in self.regions(True, base, base + size)]

    def addr(self, text):
        t = text.strip().lower()
        if t.startswith("mod"):
            base, _ = self.module()
            rest = t[3:]
            return base + (int(rest, 0) if rest else 0)
        return int(t, 16) if not t.startswith("0x") else int(t, 0)

    def rel(self, a):
        base, size = self.module()
        return f"mod+0x{a - base:X}" if base <= a < base + size else f"{a:X}"


def chunks(p, ranges):
    for base, size in ranges:
        off = 0
        while off < size:
            n = min(CHUNK, size - off)
            data = p.read(base + off, n)
            if data:
                yield base + off, data
            off += n


FAST = False


def all_rw(p):
    """Writable regions; with FAST only private read-write heap (no image,
    no write-combined GPU memory)."""
    if FAST:
        return [(b, s) for b, s, prot, typ in p.regions() if prot == 0x04 and typ == 0x20000]
    return [(b, s) for b, s, _, _ in p.regions()]


FMT = {1: "<b", 2: "<h", 4: "<i", 8: "<q"}


def path(name, ext):
    os.makedirs(OUT, exist_ok=True)
    return os.path.join(OUT, f"{name}.{ext}")


def cmd_mod(a, p):
    base, size = p.module()
    print(f"pid {p.pid}  base {base:X}  size {size:X}")
    for name, rva, vsize, ch in p.sections():
        print(f"  {name:8} rva {rva:9X} vsize {vsize:9X} ch {ch:08X}")
    rw = merge(p.mod_rw())
    print("writable ranges:", ", ".join(f"{p.rel(b)}+{s:X}" for b, s in rw[:20]),
          "..." if len(rw) > 20 else "", f"total {sum(s for _, s in rw) / 2**20:.1f} MiB")


def merge(ranges):
    out = []
    for b, s in ranges:
        if out and out[-1][0] + out[-1][1] == b:
            out[-1] = (out[-1][0], out[-1][1] + s)
        else:
            out.append((b, s))
    return out


def data_ranges(p):
    """Writable parts of the module's .data, .bss and .data1 sections (globals)."""
    base, _ = p.module()
    want = [(base + rva, base + rva + vs) for n, rva, vs, _ in p.sections()
            if n in (".data", ".bss", ".data1")]
    out = []
    for b, s in p.mod_rw():
        for lo, hi in want:
            a0, a1 = max(b, lo), min(b + s, hi)
            if a0 < a1:
                out.append((a0, a1 - a0))
    return merge(out)


def cmd_regions(a, p):
    tot = 0
    for b, s, prot, typ in p.regions():
        if s >= a.min:
            print(f"{b:016X} {s:10X} prot {prot:03X} type {typ:X}")
            tot += s
    print(f"total {tot / 2**20:.0f} MiB")


def cmd_new(a, p):
    needle = struct.pack(FMT[a.size], a.value)
    hits = array.array("Q")
    ranges = p.mod_rw() if a.mod else all_rw(p)
    scanned = 0
    for base, data in chunks(p, ranges):
        scanned += len(data)
        i = data.find(needle)
        while i != -1:
            if (base + i) % a.size == 0:
                hits.append(base + i)
            i = data.find(needle, i + 1)
    with open(path(a.name, "hits"), "wb") as f:
        f.write(struct.pack("<I", a.size)); hits.tofile(f)
    print(f"scanned {scanned / 2**20:.0f} MiB, {len(hits)} hits")


def load_hits(name):
    with open(path(name, "hits"), "rb") as f:
        size = struct.unpack("<I", f.read(4))[0]
        hits = array.array("Q"); hits.frombytes(f.read())
    return size, hits


def cmd_next(a, p):
    size, hits = load_hits(a.name)
    needle = struct.pack(FMT[size], a.value)
    keep = array.array("Q", (x for x in hits if p.read(x, size) == needle))
    with open(path(a.name, "hits"), "wb") as f:
        f.write(struct.pack("<I", size)); keep.tofile(f)
    print(f"{len(hits)} -> {len(keep)} hits")


def cmd_list(a, p):
    size, hits = load_hits(a.name)
    print(f"{len(hits)} hits")
    for x in hits[:a.max]:
        d = p.read(x, size)
        print(f"{x:016X} {p.rel(x):>16}  {struct.unpack(FMT[size], d)[0] if d else None}")


def cmd_ptrs(a, p):
    t = p.addr(a.addr)
    lo, hi = t - a.span, t + a.span
    ranges = p.mod_rw() if a.mod else all_rw(p)
    n = 0
    for base, data in chunks(p, ranges):
        mv = memoryview(data)[:len(data) // 8 * 8].cast("Q")
        for i, v in enumerate(mv):
            if lo <= v <= hi:
                print(f"{p.rel(base + i * 8):>18} -> {v:X} (target{v - t:+#x})")
                n += 1
                if n >= a.max:
                    return
    print(f"{n} pointers")


def cmd_chain(a, p):
    cur = p.addr(a.base)
    print(f"start {p.rel(cur)}")
    for off in a.offs:
        v = p.q(cur)
        if v is None:
            print(f"  read failed at {cur:X}"); return
        cur = v + int(off, 0)
        print(f"  [{v:X}] + {off} = {cur:X}")
    d = p.read(cur, 64) or b""
    print(f"  {d.hex(' ')}")


def scan_q(p, value, ranges):
    out = []
    needle = struct.pack("<Q", value)
    for base, data in chunks(p, ranges):
        i = data.find(needle)
        while i != -1:
            if (base + i) % 8 == 0:
                out.append(base + i)
            i = data.find(needle, i + 1)
    return out


def cmd_vt(a, p):
    base, _ = p.module()
    t0 = time.perf_counter()
    objs = scan_q(p, base + int(a.modoff, 0), all_rw(p))
    dt = time.perf_counter() - t0
    for o in objs[:a.max]:
        extra = ""
        if a.field is not None:
            d = p.read(o + int(a.field, 0), a.size)
            extra = f"  [{a.field}] = {struct.unpack(FMT[a.size], d)[0] if d else None}"
        print(f"{o:016X}{extra}")
    print(f"{len(objs)} objects, scan {dt:.2f} s")


def cmd_head(a, p):
    t = p.addr(a.addr)
    mb, ms = p.module()
    start = (t - a.back) & ~7
    d = p.read(start, (t - start) + 8 + a.fwd) or b""
    for i in range(0, len(d) - 7, 8):
        v = struct.unpack_from("<Q", d, i)[0]
        if mb <= v < mb + ms:
            print(f"{start + i:X} (addr{start + i - t:+#x}) -> mod+0x{v - mb:X}")


def cmd_dump(a, p):
    start = p.addr(a.addr)
    data = p.read(start, a.length) or b""
    for i in range(0, len(data), 16):
        row = data[i:i + 16]
        text = "".join(chr(b) if 32 <= b < 127 else "." for b in row)
        print(f"{start + i:016X} +{i:04X}  {row.hex(' '):<47}  {text}")


def cmd_snap(a, p):
    parts, meta = [], []
    for spec in a.specs:
        if spec == "modrw":
            rngs = merge(p.mod_rw())
        elif spec == "data":
            rngs = data_ranges(p)
        else:
            s, n = spec.split(":")
            rngs = [(p.addr(s), int(n, 0))]
        for b, n in rngs:
            d = p.read(b, n)
            if d is None or len(d) != n:
                print(f"read failed {b:X}+{n:X}"); continue
            meta.append({"addr": b, "len": n, "rel": p.rel(b)})
            parts.append(d)
    with open(path(a.name, "snap"), "wb") as f:
        for d in parts:
            f.write(d)
    mb, _ = p.module()
    with open(path(a.name, "json"), "w") as f:
        json.dump({"pid": p.pid, "modbase": mb, "time": time.time(), "ranges": meta}, f)
    print(f"{a.name}: {sum(len(d) for d in parts)} bytes, {len(meta)} ranges")


def load_snap(name):
    with open(path(name, "json")) as f:
        meta = json.load(f)
    with open(path(name, "snap"), "rb") as f:
        data = f.read()
    return meta, data


def keyed(meta, data, size):
    """{key: values} with key = module-relative offset or absolute address."""
    out, pos = {}, 0
    for r in meta["ranges"]:
        chunk = data[pos:pos + r["len"]]
        pos += r["len"]
        rel = r["rel"]
        key0 = int(rel[4:], 16) if rel.startswith("mod+") else r["addr"]
        yield key0, chunk


def offsets_view(name, size):
    meta, data = load_snap(name)
    res = {}
    for key0, chunk in keyed(meta, data, size):
        n = len(chunk) // size
        mv = memoryview(chunk)[:n * size].cast({1: "b", 2: "h", 4: "i", 8: "q"}[size])
        res[key0] = mv
    return res


def cmd_cmp(a, p=None):
    classes = {}
    for spec in a.classes:
        lab, names = spec.split("=")
        classes[lab] = names.split(",")
    labs = list(classes)
    A, others = labs[0], labs[1:]
    views = {n: offsets_view(n, a.size) for ns in classes.values() for n in ns}
    first = views[classes[A][0]]
    found = 0
    for key0, mv in first.items():
        for i in range(len(mv)):
            va = mv[i]
            if any(views[n][key0][i] != va for n in classes[A][1:]):
                continue
            if any(views[n][key0][i] == va for lb in others for n in classes[lb]):
                continue
            vals = " | ".join(lb + ":" + ",".join(str(views[n][key0][i]) for n in classes[lb])
                              for lb in labs)
            print(f"{key0 + i * a.size:X}  {vals}")
            found += 1
            if found >= a.max:
                return
    print(f"{found} candidates")


def cmd_tabcmp(a, p=None):
    pairs = [s.split("=") for s in a.pairs]
    views = [(offsets_view(n, a.size), int(v)) for n, v in pairs]
    first, v0 = views[0]
    found = 0
    for key0, mv in first.items():
        for i in range(len(mv)):
            if mv[i] != v0:
                continue
            if all(vw[key0][i] == v for vw, v in views[1:]):
                print(f"{key0 + i * a.size:X}")
                found += 1
                if found >= a.max:
                    return
    print(f"{found} candidates")


def cmd_watch(a, p):
    specs = []
    for s in a.addrs:
        ad, _, sz = s.partition(":")
        specs.append((p.addr(ad), int(sz or 4)))
    for _ in range(a.n):
        vals = []
        for ad, sz in specs:
            d = p.read(ad, sz)
            vals.append(str(struct.unpack(FMT[sz], d)[0]) if d and len(d) == sz else "?")
        print(time.strftime("%H:%M:%S"), " ".join(vals), flush=True)
        time.sleep(a.dt)


# --- candidate recipe (Task 1 result), module-relative offsets -------------
UI_LIST_COUNT = 0x36F95E8   # i32, 130 on the still Master League menu
UI_LIST_CAP = 0x36F95F0     # i32, always 256 (sanity)
UI_MGR_VT_AT = 0x372CFD0    # qword, == mod + UI_MGR_VT (sanity)
UI_MGR_VT = 0x2999888
UI_MGR_COUNT = 0x372CFD8    # i32, 57 on the still Master League menu
SEL_VT = 0x27C1AC0          # first qword of a selection widget (cursor list)
SEL_FLAG, SEL_INDEX = 0x90, 0x94
MENU_COUNTS = (130, 57)
SMALL_REGION = 0x100000


def small_heap(p):
    return [(b, s) for b, s, prot, typ in p.regions()
            if prot == 0x04 and typ == 0x20000 and s <= SMALL_REGION]


def find_widgets(p):
    vt = p.module()[0] + SEL_VT
    out = []
    for a in scan_q(p, vt, small_heap(p)):
        if head_ok(p.q(a - 8)):
            out.append(a)
    return out


def head_ok(h):
    """Allocator header of a live block: size class 0xB0..0x100, low nibble
    2 or 3 (bit 1: this block in use; bit 0: the previous block in use)."""
    return h is not None and (h & 0xE) == 2 and 0xB0 <= (h & ~0xF) <= 0x100


def read_state(p, widgets):
    """(ready, on_advance, clear, detail) with None = unknown."""
    base = p.module()[0]
    d1 = p.read(base + UI_LIST_COUNT, 0x10)
    d2 = p.read(base + UI_MGR_VT_AT, 0x10)
    if not d1 or not d2 or len(d1) < 0x10 or len(d2) < 0x10:
        return None, None, None, "read failed"
    c1, cap = struct.unpack_from("<i", d1, 0)[0], struct.unpack_from("<i", d1, 8)[0]
    vt, c2 = struct.unpack_from("<Qi", d2, 0)
    if cap != 256 or vt != base + UI_MGR_VT:
        return None, None, None, f"layout changed (cap {cap}, vt {vt:X})"
    sel = []
    for a in widgets:
        w = p.read(a - 8, 0xA0)
        if (not w or len(w) < 0xA0 or not head_ok(struct.unpack_from("<Q", w, 0)[0])
                or struct.unpack_from("<Q", w, 8)[0] != base + SEL_VT):
            return None, None, None, "widget gone"
        sel.append(struct.unpack_from("<ii", w, 8 + SEL_FLAG))
    counts_ok = (c1, c2) == MENU_COUNTS
    row = len(sel) == 1 and sel[0][0] == 0 and 0 <= sel[0][1] <= 5
    ready = counts_ok and row
    on_adv = (sel[0][1] == 0) if ready else None
    clear = True if ready else (False if len(sel) >= 2 else None)
    return ready, on_adv, clear, f"c1 {c1} c2 {c2} widgets {sel}"


def cmd_state(a, p):
    t0 = time.perf_counter()
    w = find_widgets(p)
    t1 = time.perf_counter()
    for _ in range(a.n):
        t2 = time.perf_counter()
        st = read_state(p, w)
        t3 = time.perf_counter()
        print(time.strftime("%H:%M:%S"), st, f"search {t1 - t0:.3f}s read {1000 * (t3 - t2):.2f}ms", flush=True)
        if a.n > 1:
            time.sleep(a.dt)
            if st[3] == "widget gone" or not w:
                t0 = time.perf_counter(); w = find_widgets(p); t1 = time.perf_counter()


def cmd_sample(a, p):
    """Write the bytes the recipe reads to a test sample: records of
    (u64 address, u32 length, bytes)."""
    base = p.module()[0]
    w = find_widgets(p)
    recs = [(base + UI_LIST_COUNT - 8, 0x20), (base + UI_MGR_VT_AT, 0x18)]
    recs += [(x - 8, 0xB0) for x in w]
    with open(a.out, "wb") as f:
        for ad, n in recs:
            d = p.read(ad, n)
            f.write(struct.pack("<QI", ad, n) + d)
    print(a.out, read_state(p, w))


def main():
    ap = argparse.ArgumentParser()
    s = ap.add_subparsers(dest="cmd", required=True)
    x = s.add_parser("mod"); x.set_defaults(f=cmd_mod)
    x = s.add_parser("regions"); x.add_argument("--min", type=lambda v: int(v, 0), default=0); x.set_defaults(f=cmd_regions)
    x = s.add_parser("new"); x.add_argument("name"); x.add_argument("value", type=lambda v: int(v, 0))
    x.add_argument("--size", type=int, default=4, choices=(1, 2, 4, 8)); x.add_argument("--mod", action="store_true"); x.set_defaults(f=cmd_new)
    x = s.add_parser("next"); x.add_argument("name"); x.add_argument("value", type=lambda v: int(v, 0)); x.set_defaults(f=cmd_next)
    x = s.add_parser("list"); x.add_argument("name"); x.add_argument("--max", type=int, default=40); x.set_defaults(f=cmd_list)
    x = s.add_parser("ptrs"); x.add_argument("addr"); x.add_argument("--span", type=lambda v: int(v, 0), default=0x400)
    x.add_argument("--mod", action="store_true"); x.add_argument("--max", type=int, default=200); x.set_defaults(f=cmd_ptrs)
    x = s.add_parser("chain"); x.add_argument("base"); x.add_argument("offs", nargs="*"); x.set_defaults(f=cmd_chain)
    x = s.add_parser("vt"); x.add_argument("modoff"); x.add_argument("--field"); x.add_argument("--size", type=int, default=4)
    x.add_argument("--max", type=int, default=50); x.set_defaults(f=cmd_vt)
    x = s.add_parser("head"); x.add_argument("addr"); x.add_argument("--back", type=lambda v: int(v, 0), default=0x800)
    x.add_argument("--fwd", type=lambda v: int(v, 0), default=0); x.set_defaults(f=cmd_head)
    x = s.add_parser("dump"); x.add_argument("addr"); x.add_argument("length", type=lambda v: int(v, 0), nargs="?", default=256); x.set_defaults(f=cmd_dump)
    x = s.add_parser("snap"); x.add_argument("name"); x.add_argument("specs", nargs="+"); x.set_defaults(f=cmd_snap)
    x = s.add_parser("cmp"); x.add_argument("classes", nargs="+"); x.add_argument("--size", type=int, default=4)
    x.add_argument("--max", type=int, default=200); x.set_defaults(f=cmd_cmp, noproc=True)
    x = s.add_parser("tabcmp"); x.add_argument("pairs", nargs="+"); x.add_argument("--size", type=int, default=4)
    x.add_argument("--max", type=int, default=200); x.set_defaults(f=cmd_tabcmp, noproc=True)
    x = s.add_parser("watch"); x.add_argument("addrs", nargs="+"); x.add_argument("--n", type=int, default=10)
    x.add_argument("--dt", type=float, default=0.5); x.set_defaults(f=cmd_watch)
    x = s.add_parser("state"); x.add_argument("--n", type=int, default=1); x.add_argument("--dt", type=float, default=0.25)
    x.set_defaults(f=cmd_state)
    x = s.add_parser("sample"); x.add_argument("out"); x.set_defaults(f=cmd_sample)
    ap.add_argument("--fast", action="store_true", help="heap only (private, PAGE_READWRITE)")
    a = ap.parse_args()
    global FAST
    FAST = a.fast
    a.f(a, None if getattr(a, "noproc", False) else Proc())


if __name__ == "__main__":
    main()
