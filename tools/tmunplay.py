"""Make a played match "not played" again (spike, stage 4, case Y: the
user's match that the master's AI already played before the date jump).
Probe tool, test careers only.

    python -I tools\\tmunplay.py NUM --from UNPLAYED_DUMP [--date-from DUMP]
                                  [--pre PRE.bin.z --write]

NUM            detail record number of the match in the live world
--from         a dump where match NUM is still unplayed (the slave before the
               jump): the played flag (+0x07 bit 0x40) and everything from
               +0x1C (score and player entries) are copied from it
--date-from    also take the date bytes (0x1642A2C-0x1642A37) and the tail
               time-state ranges of tmtransplant.TIMESTATE from this dump (to
               move the world back to the match day)
The league table slots (+0x2EC of every club of the competition) are then
recomputed from the detail records, as reswrite.py table does. The outside
standings rows are NOT written: run reswrite.py ext COMP afterwards.
Player records (appearances +0x10C, form +0x10E ...) of the AI match are
NOT undone.

Without --write: dry run. With --write: whole block saved to PRE first.
"""
import ctypes
import os
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import caldump  # noqa: E402
import reswrite  # noqa: E402
import tmtransplant  # noqa: E402
from calmap import blockmap  # noqa: E402
from dualml import blockwrite, process  # noqa: E402

DB, DS = calmap.DETAIL_BASE, calmap.DETAIL_SIZE


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv or "--from" not in argv:
        print(__doc__)
        return 2
    num = int(argv[0])
    src = calmap.load(reswrite.opt(argv, "--from"))
    pre = reswrite.opt(argv, "--pre")
    pid, base, live = reswrite.live_block()
    cl = blockmap.clubs(live)
    new = bytearray(live)
    d0, d1 = calmap.detail(live, num), calmap.detail(src, num)
    if (d0["home"], d0["away"]) != (d1["home"], d1["away"]):
        raise SystemExit("match %d has other clubs in the --from dump" % num)
    o = DB + num * DS
    print("#%d %s %s %s-%s (played %s) -> from dump: played %s" % (
        num, d0["date"], calmap.name(cl, d0["home"]), d0["hg"], d0["ag"], d0["played"], d1["played"]))
    new[o + 7] = (live[o + 7] & ~0x40) | (src[o + 7] & 0x40)
    new[o + 0x1C:o + DS] = src[o + 0x1C:o + DS]
    datefrom = reswrite.opt(argv, "--date-from")
    if datefrom:
        dsrc = calmap.load(datefrom)
        new[tmtransplant.DATE[0]:tmtransplant.DATE[1]] = dsrc[tmtransplant.DATE[0]:tmtransplant.DATE[1]]
        for lo, hi in tmtransplant.TIMESTATE:
            new[lo:hi] = dsrc[lo:hi]
        print("date ->", blockmap.current_date(bytes(new)))
    reswrite.apply_table(new, d0["comp"], cl)
    rs = caldump.merge(caldump.ranges(live, bytes(new)), 16)
    print("ranges to write: %d" % len(rs))
    if "--write" not in argv:
        print("dry run: nothing written")
        return 0
    if not pre or os.path.exists(pre):
        raise SystemExit("--pre FILE required and must not exist")
    with open(pre, "wb") as f:
        f.write(zlib.compress(live, 6))
    k = blockwrite._real_kernel32()
    h = k.OpenProcess(blockwrite.ACCESS, False, pid)
    try:
        for s, e in rs:
            n = ctypes.c_size_t(0)
            k.WriteProcessMemory(h, ctypes.c_void_p(base + s), bytes(new[s:e]), e - s, ctypes.byref(n))
    finally:
        k.CloseHandle(h)
    with process.GameProcess(pid) as p:
        bad = [s for s, e in rs if p.read(base + s, e - s) != bytes(new[s:e])]
    print("read-back:", "all equal" if not bad else "DIFFERENT")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
