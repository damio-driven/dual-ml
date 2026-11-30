"""Outside-block table blocks of any competition (spike, stage 10, item 4).
Read-only towards the game except `write` (test careers only).

    python -I tools\\pmext.py blocks
        live: list the table blocks of the 0x3B0000 outside region
        (k, address, u16 competition code, u16 season year, rows at +0x318)
    python -I tools\\pmext.py show CODE [--k K] [--out FILE]
        live: the block(s) of competition CODE: club slots (+0x014) and the
        current table rows (+0x318) decoded; --out saves the raw block bytes
    python -I tools\\pmext.py calc SRC CODE
        table computed from the played detail records of CODE in SRC (a dump
        or 'live'), sorted by points, goal difference, goals for
    python -I tools\\pmext.py write FILE --k K --pre P [--write]
        live = a test career: table block K of the outside region is
        replaced by FILE (0x187C bytes saved by show --out, same code);
        the whole region is saved to P first; read back after

Block layout (offline-1 item 3, sync-reference section 3): blocks of 0x187C
from region +0x4660; +0x000 u16 code, u16 year; +0x014 40 club slots of 16
bytes (token first); +0x318 current table rows of 0x14 (resmap.unpack_row).
"""
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import dlrank  # noqa: E402
import resmap  # noqa: E402
from calmap import blockmap  # noqa: E402
from dualml import process  # noqa: E402

B0, BS, NB = 0x4660, 0x187C, 240
DB, DS = calmap.DETAIL_BASE, calmap.DETAIL_SIZE


def region():
    pid = process.find_pid()
    if not pid:
        raise SystemExit("game not running")
    with process.GameProcess(pid) as p:
        base = dlrank.region_base(p)
        data = p.read(base, resmap.EXT_REGION_SIZE)
    return base, data


def rows(blk_bytes, cl):
    out = []
    for k in range(40):
        r = blk_bytes[0x318 + k * 0x14:0x318 + (k + 1) * 0x14]
        d = resmap.unpack_row(r)
        if d["tok"] in (0, 0xFFFFFFFF) or calmap.name(cl, d["tok"]).startswith("?"):
            break
        out.append(d)
    return out


def cmd_blocks(argv):
    base, data = region()
    print("region 0x%x" % base)
    for k in range(NB):
        o = B0 + k * BS
        if o + BS > len(data):
            break
        code, year = struct.unpack_from("<HH", data, o)
        if code in (0, 0xFFFF):
            continue
        n = sum(1 for j in range(40) if struct.unpack_from("<I", data, o + 0x318 + j * 0x14)[0] not in (0, 0xFFFFFFFF))
        print("k %3d +0x%06x code 0x%04x year %d rows %d" % (k, o, code, year, n))


def cmd_show(argv):
    code = int(argv[0], 0)
    kk = int(argv[argv.index("--k") + 1]) if "--k" in argv else None
    base, data = region()
    blk = calmap.load("live")
    cl = blockmap.clubs(blk)
    for k in range(NB):
        o = B0 + k * BS
        if o + BS > len(data):
            break
        c, year = struct.unpack_from("<HH", data, o)
        if c != code or (kk is not None and k != kk):
            continue
        print("k %d +0x%06x (abs 0x%x) code 0x%04x year %d" % (k, o, base + o, c, year))
        slots = [struct.unpack_from("<I", data, o + 0x14 + j * 16)[0] for j in range(40)]
        print("  club slots:", ", ".join(calmap.name(cl, t) for t in slots if t not in (0, 0xFFFFFFFF)))
        for d in rows(data[o:o + BS], cl):
            print("  %2d %-26s pts %2d pl %d w %d d %d l %d gf %d ga %d" % (
                d["rank"], calmap.name(cl, d["tok"]), d["pts"], d["pl"], d["w"], d["d"], d["l"], d["gf"], d["ga"]))
        if "--out" in argv:
            with open(argv[argv.index("--out") + 1], "wb") as f:
                f.write(data[o:o + BS])


def cmd_calc(argv):
    blk = calmap.load(argv[0])
    code = int(argv[1], 0)
    cl = blockmap.clubs(blk)
    t = {}
    for n in range((0x1600000 - DB) // DS):
        o = DB + n * DS
        if struct.unpack_from("<I", blk, o)[0] != n or struct.unpack_from("<H", blk, o + 4)[0] != code:
            continue
        h, a = struct.unpack_from("<II", blk, o + 0x14)
        for x in (h, a):
            t.setdefault(x, [0, 0, 0, 0, 0, 0, 0])
        if not blk[o + 7] & 0x40:
            continue
        hg, ag = blk[o + 0x1C] + blk[o + 0x1D], blk[o + 0x1F] + blk[o + 0x20]
        for x, f, g in ((h, hg, ag), (a, ag, hg)):
            r = t[x]
            r[1] += 1
            r[5] += f
            r[6] += g
            if f > g:
                r[0] += 3; r[2] += 1
            elif f == g:
                r[0] += 1; r[3] += 1
            else:
                r[4] += 1
    for i, (x, r) in enumerate(sorted(t.items(), key=lambda kv: (-kv[1][0], -(kv[1][5] - kv[1][6]), -kv[1][5]))):
        print("  %2d %-26s pts %2d pl %d w %d d %d l %d gf %d ga %d" % (i + 1, calmap.name(cl, x), *r))


def cmd_write(argv):
    """write FILE --k K --pre P [--write]: live = a test career; the 0x187C
    bytes of FILE (a block saved by show --out) replace table block K of the
    outside region, if block K has the same competition code; the whole
    region is saved to P first (must not exist); read back after."""
    import ctypes
    from dualml import blockwrite
    src = open(argv[0], "rb").read()
    k = int(argv[argv.index("--k") + 1])
    pre = argv[argv.index("--pre") + 1]
    base, data = region()
    o = B0 + k * BS
    if len(src) != BS or src[:2] != data[o:o + 2]:
        raise SystemExit("block %d: code 0x%04x, file code 0x%04x" % (
            k, struct.unpack_from("<H", data, o)[0], struct.unpack_from("<H", src, 0)[0]))
    nd = sum(1 for i in range(BS) if src[i] != data[o + i])
    print("block %d at 0x%x: %d bytes differ" % (k, base + o, nd))
    if "--write" not in argv:
        print("dry run: nothing written")
        return
    if os.path.exists(pre):
        raise SystemExit("--pre exists")
    with open(pre, "wb") as f:
        f.write(data)
    pid = process.find_pid()
    kk = blockwrite._real_kernel32()
    h = kk.OpenProcess(blockwrite.ACCESS, False, pid)
    try:
        n = ctypes.c_size_t(0)
        ok = kk.WriteProcessMemory(h, ctypes.c_void_p(base + o), src, BS, ctypes.byref(n))
    finally:
        kk.CloseHandle(h)
    with process.GameProcess(pid) as p:
        back = p.read(base + o, BS)
    print("write %s; read-back %s" % ("ok" if ok and n.value == BS else "FAILED", "equal" if back == src else "DIFFERENT"))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    cmds = {"blocks": cmd_blocks, "show": cmd_show, "calc": cmd_calc, "write": cmd_write}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    cmds[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
