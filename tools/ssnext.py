"""League rows outside the block after a season-change transplant (spike,
stage 6b). Probe tool, test careers only.

    python -I tools\\ssnext.py find COMP              list runs of 20 rows (0x14 bytes) outside
                                                    the block whose tokens are mostly clubs
    python -I tools\\ssnext.py write COMP ADDR --pre PRE.bin [--write]
                                                    rewrite the 20 rows at ADDR from the live
                                                    detail records (new membership, resmap rules)

resmap.ext_rows_find (stage 2) only finds a run whose token set equals the
current members of COMP: after a season change written by a transplant the
run outside the block can still hold the OLD season's clubs (relegated
clubs in, promoted out), so it is not found and reswrite.py ext stops.
Here a run is accepted when >= 14 of its 20 tokens are club tokens of the
block and the rank field is < 64. The old rows are saved to PRE first.
"""
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import resmap  # noqa: E402
from calmap import blockmap  # noqa: E402
from dualml import blockwrite, process  # noqa: E402

ROW = 0x14
N = 20


def find_runs(p, clubs, members, bases):
    out = []
    regs = [(b, s) for b, s in p._writable_regions()
            if s == resmap.EXT_REGION_SIZE and not any(b <= x < b + s for x in bases)]
    for base, size in regs:
        data = p.read(base, size)
        if not data:
            continue
        for t in members:
            i = data.find(struct.pack("<I", t))
            while i != -1:
                start = i - ((i - 0) % 4)
                # walk back while the previous row holds a club token
                while start - ROW >= 0 and struct.unpack_from("<I", data, start - ROW)[0] in clubs:
                    start -= ROW
                if start + N * ROW <= len(data):
                    toks = [struct.unpack_from("<I", data, start + k * ROW)[0] for k in range(N)]
                    ranks = [struct.unpack_from("<I", data, start + k * ROW + 4)[0] for k in range(N)]
                    good = sum(1 for x in toks if x in clubs)
                    if good >= 14 and all(r < 64 for r in ranks):
                        a = base + start
                        if a not in [x[0] for x in out]:
                            out.append((a, toks, data[start:start + N * ROW]))
                i = data.find(struct.pack("<I", t), i + 1)
    return out


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 2:
        print(__doc__)
        return 2
    comp = calmap.parse_comp(argv[1])
    pid = process.find_pid()
    if not pid:
        raise SystemExit("game not running")
    blk = calmap.load("live")
    cl = blockmap.clubs(blk)
    ct = resmap.computed_table(blk, comp)
    members = list(ct)
    with process.GameProcess(pid) as p:
        if argv[0] == "find":
            for a, toks, raw in find_runs(p, set(cl), members, p.find_blocks()):
                inn = sum(1 for t in toks if t in ct)
                print("run at 0x%x: %d of 20 are current members" % (a, inn))
                for k in range(N):
                    r = resmap.unpack_row(raw[k * ROW:(k + 1) * ROW])
                    print("   %2d %-24s %s%s" % (r["rank"], calmap.name(cl, r["tok"]), resmap.fmt(r),
                                               "" if r["tok"] in ct else "   (not a member now)"))
            return 0
        if argv[0] == "write":
            addr = int(argv[2], 16)
            pre = argv[argv.index("--pre") + 1]
            old = p.read(addr, N * ROW)
            new = resmap.ext_rows_for(ct, list(struct.unpack_from("<20I", blk, 0x0C15820)))
            for k in range(N):
                r = resmap.unpack_row(new[k * ROW:(k + 1) * ROW])
                print("   %2d %-24s %s" % (r["rank"], calmap.name(cl, r["tok"]), resmap.fmt(r)))
            if "--write" not in argv:
                print("dry run")
                return 0
            if os.path.exists(pre):
                raise SystemExit("pre file exists")
            with open(pre, "wb") as f:
                f.write(old)
            import ctypes
            k = blockwrite._real_kernel32()
            h = k.OpenProcess(blockwrite.ACCESS, False, pid)
            n = ctypes.c_size_t(0)
            ok = k.WriteProcessMemory(h, ctypes.c_void_p(addr), new, len(new), ctypes.byref(n))
            k.CloseHandle(h)
            print("write ok=%s n=%d; read-back %s" % (bool(ok), n.value, "equal" if p.read(addr, len(new)) == new else "DIFFERENT"))
            return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
