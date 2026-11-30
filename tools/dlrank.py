"""Player rankings (scorers / assists) outside the block (spike, stage 8).
Probe tool, test careers only. The rankings are runs of 40 rows of 0x14
bytes (u32 player slot, u32 player id, u32 club token, u32 rank, u32 count)
in the outside region of size resmap.EXT_REGION_SIZE (resmap.py rankings).

    python -I tools\\dlrank.py save OFF OUT
        live: save the 40 rows at region offset OFF (hex) to OUT and print them
    python -I tools\\dlrank.py write OFF IN --pre P [--write]
        live: write the rows of IN at region offset OFF; the whole block is
        saved to P and the old rows to P + ".rows.bin" first
    python -I tools\\dlrank.py calc SRC COMP [ROWS]
        goals per player from the played detail records of COMP (hex) in
        SRC (dump or "live"), against the counts in a saved ROWS file
"""
import ctypes
import os
import struct
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import resmap  # noqa: E402
from calmap import blockmap  # noqa: E402
from dualml import blockwrite, process  # noqa: E402

ROWS = 40 * 0x14


def region_base(p):
    bases = [b for b, size in p._writable_regions() if size == resmap.EXT_REGION_SIZE]
    if len(bases) != 1:
        raise SystemExit("outside regions of the right size: %d" % len(bases))
    return bases[0]


def show(data, blk):
    pl, cl = blockmap.players(blk), blockmap.clubs(blk)
    for k in range(40):
        pos, pid, tok, rank, cnt = struct.unpack_from("<IIIII", data, k * 0x14)
        if pos >= len(pl):
            print("   (row %d empty: %08x)" % (k, pos))
            continue
        print("   %3d %-24s %-20s %d" % (rank, pl[pos].name, calmap.name(cl, tok), cnt))


def calc(src, comp, rows_file):
    """Goals per player from the played detail records of COMP in SRC,
    compared with the counts of a saved rows file (dlrank save)."""
    blk = calmap.load(src)
    pl = blockmap.players(blk)
    db, ds = calmap.DETAIL_BASE, calmap.DETAIL_SIZE
    goals = {}
    for n in range((0x1600000 - db) // ds):
        o = db + n * ds
        if struct.unpack_from("<I", blk, o)[0] != n or not blk[o + 7] & 0x40:
            continue
        if struct.unpack_from("<H", blk, o + 4)[0] != comp:
            continue
        for side in (0x24, 0x134):
            for k in range(17):
                e = o + side + k * 0x10
                if struct.unpack_from("<H", blk, e)[0] == 0xFFFF:
                    continue
                pid = struct.unpack_from("<I", blk, e + 4)[0]
                goals[pid] = goals.get(pid, 0) + blk[e + 8]
    top = sorted(goals.items(), key=lambda t: -t[1])[:20]
    byid = {p.player_id: p.name for p in pl}
    have = {}
    if rows_file:
        data = open(rows_file, "rb").read()
        for k in range(40):
            pos, pid, tok, rank, cnt = struct.unpack_from("<IIIII", data, k * 0x14)
            if pid:
                have[pid] = cnt
    bad = 0
    for pid, g in top:
        mark = "" if not rows_file else ("ok" if have.get(pid) == g else "rows say %s" % have.get(pid))
        bad += bool(rows_file) and have.get(pid) != g
        print("   %-24s %2d  %s" % (byid.get(pid, pid), g, mark))
    if rows_file:
        print("top-20 players whose rows count differs from the detail records: %d" % bad)
    return 0


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 3:
        print(__doc__)
        return 2
    if argv[0] == "calc":
        return calc(argv[1], int(argv[2], 16), argv[3] if len(argv) > 3 else None)
    pid = process.find_pid()
    off = int(argv[1], 16)
    blk = calmap.load("live")
    with process.GameProcess(pid) as p:
        base = region_base(p)
        cur = p.read(base + off, ROWS)
    print("region 0x%x, rows at 0x%x" % (base, base + off))
    if argv[0] == "save":
        with open(argv[2], "wb") as f:
            f.write(cur)
        show(cur, blk)
        return 0
    if argv[0] == "write":
        new = open(argv[2], "rb").read()[:ROWS]
        print("now:")
        show(cur, blk)
        print("to write:")
        show(new, blk)
        if "--write" not in argv:
            print("dry run: nothing written")
            return 0
        pre = argv[argv.index("--pre") + 1]
        if os.path.exists(pre):
            raise SystemExit("exists: " + pre)
        with open(pre, "wb") as f:
            f.write(zlib.compress(blk, 6))
        with open(pre + ".rows.bin", "wb") as f:
            f.write(cur)
        k = blockwrite._real_kernel32()
        h = k.OpenProcess(blockwrite.ACCESS, False, pid)
        try:
            n = ctypes.c_size_t(0)
            k.WriteProcessMemory(h, ctypes.c_void_p(base + off), new, len(new), ctypes.byref(n))
        finally:
            k.CloseHandle(h)
        with process.GameProcess(pid) as p:
            print("read-back:", "equal" if p.read(base + off, ROWS) == new else "DIFFERENT")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
