"""Exchange two clubs' identities in one league's match records (spike,
stage 14, item A: second attempt against the 28/06 sacking). Test careers
only; writes the block, never the outside region.

    python -I tools\\prdet.py swap TOK_A TOK_B --comp C --pre P [--write]
        live: in every detail record of competition C (D(n)+0x04 == C,
        D(n)+0x00 == n) the home (+0x14) and away (+0x18) tokens equal to A
        become B and vice versa; the same in every matchday-array record of
        competition C (+0x00 home, +0x04 away). Goals, events and match
        numbers are not touched, so club A takes club B's results and vice
        versa. Whole block saved to P first (lpsync.write_live), read back.
    python -I tools\\prdet.py table SRC --comp C
        the table computed from the played detail records of C in SRC
        (pmext.py calc), for checking.
"""
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402

DB, DS = calmap.DETAIL_BASE, calmap.DETAIL_SIZE
NMATCH = (0x1600000 - DB) // DS


def opt(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def swap_in(new, off, a, b):
    t = struct.unpack_from("<I", new, off)[0]
    if t == a:
        struct.pack_into("<I", new, off, b)
        return 1
    if t == b:
        struct.pack_into("<I", new, off, a)
        return 1
    return 0


def cmd_swap(argv):
    import lpsync
    import trtransplant
    a, b = int(argv[0], 16), int(argv[1], 16)
    comp = int(opt(argv, "--comp"), 0)
    pid, base, live = trtransplant.live_block()
    new = bytearray(live)
    nd = na = 0
    for n in range(NMATCH):
        o = DB + n * DS
        if struct.unpack_from("<I", live, o)[0] != n or struct.unpack_from("<H", live, o + 4)[0] != comp:
            continue
        nd += swap_in(new, o + 0x14, a, b) + swap_in(new, o + 0x18, a, b)
    for md in calmap.matchdays(live):
        if md["comp"] != comp:
            continue
        for r in md["recs"]:
            na += swap_in(new, r["off"], a, b) + swap_in(new, r["off"] + 4, a, b)
    print("detail tokens swapped: %d; array tokens swapped: %d" % (nd, na))
    if "--write" not in argv:
        print("dry run: nothing written")
        return
    lpsync.write_live(pid, base, live, new, opt(argv, "--pre"))


def cmd_table(argv):
    import pmext
    pmext.cmd_calc([argv[0], opt(argv, "--comp")])


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    cmds = {"swap": cmd_swap, "table": cmd_table}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    cmds[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
