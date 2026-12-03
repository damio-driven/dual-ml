"""A player's own user rows into the world he joins (spike, stage 18, probe
P-3: the B -> A direction). Probe tool, test careers only. Dry run unless
--write; with --write the whole live block is saved to --pre FILE (must not
exist) first, then the changed ranges are written and read back
(lpsync.write_live).

    python -I tools\\pwrows.py rows SRC_DUMP ID [ID...] [--pre F --write]
        live = the world that has just received player ID (dlwrite.py buy
        in the master, or dlwrite.py slave). SRC_DUMP = the world he left,
        taken before the deal. For 0x16BF720 (+0x08..+0x16F, 82 rows),
        0x16E8E58 (+0x08..+0xBF, 82 rows), 0x16EE864 (+0x08..+0x33, 40
        rows): his row in SRC; in live his row or, when he has none (stage
        17: `dlwrite buy` gives no row in 0x16BF720 when the first 72 rows
        are taken), the first free row (key FFFF0000 00000000 or zeros)
        below the table's row count, keyed (slot, id); the body is SRC's.
        0x1675168 body zeros and 0x1674E38 +0x08 = 0x1E (newcomer values,
        as pggrow.py rows), where he has a row. Everything else as dlwrite
        wrote it. pggrow.py rows refuses when a live row is missing; this
        is the same copy with the row created.
    python -I tools\\pwrows.py show DUMP ID [ID...]
        his row index in each of the five tables (or "none").
"""
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import pggrow as pg  # noqa: E402

FREE = (struct.pack("<II", 0xFFFF, 0), bytes(8))
COPY = ((pg.T_DEV, 8, 0x170), (pg.T_HIST, 8, 0xC0), (pg.T_TP, 8, 0x34))


def free_row(blk, t):
    st = pg.STRIDE[t]
    for r in range(pg.NROWS[t]):
        if bytes(blk[t + st * r:t + st * r + 8]) in FREE:
            return r, t + st * r
    return None, None


def plan_rows(src, live, new, pid):
    s = pg.id_slot(live, pid)
    if pg.id_slot(src, pid) != s:
        raise SystemExit("slot differs between the worlds")
    print("%d slot %d" % (pid, s))
    for t, lo, hi in COPY:
        r_src, x_src = pg.row_of(src, t, s, pid)
        if x_src is None:
            raise SystemExit("table 0x%07x: no row in SRC" % t)
        r_dst, x_dst = pg.row_of(bytes(new), t, s, pid)
        made = ""
        if x_dst is None:
            r_dst, x_dst = free_row(bytes(new), t)
            if x_dst is None:
                raise SystemExit("table 0x%07x: no free row in %d" % (t, pg.NROWS[t]))
            new[x_dst:x_dst + 8] = struct.pack("<II", s, pid)
            made = " (row created)"
        new[x_dst + lo:x_dst + hi] = src[x_src + lo:x_src + hi]
        print("  0x%07x: src row %d -> live row %d%s" % (t, r_src, r_dst, made))
    r, x = pg.row_of(bytes(new), pg.T_STAT, s, pid)
    if x is not None:
        new[x + 8:x + 0x2C] = bytes(0x24)
        print("  0x1675168 row %d: body zeros" % r)
    r, x = pg.row_of(bytes(new), pg.T_SHORT, s, pid)
    if x is not None:
        new[x + 8:x + 0x18] = bytes([0x1E]) + bytes(0xF)
        print("  0x1674E38 row %d: +8 = 0x1E, rest zeros" % r)


def cmd_rows(argv):
    import lpsync as lp
    import trtransplant
    src = pg.load(argv[0])
    ids = [int(a) for a in argv[1:] if a.isdigit()]
    gpid, base, live = trtransplant.live_block()
    new = bytearray(live)
    for pid in ids:
        plan_rows(src, live, new, pid)
    diff = [i for i in range(len(live)) if live[i] != new[i]]
    print("bytes differing: %d (from 0x%x to 0x%x)" % (len(diff), diff[0] if diff else 0, diff[-1] if diff else 0))
    if "--write" in argv:
        lp.write_live(gpid, base, live, new, pg.opt(argv, "--pre"))
    else:
        print("dry run: nothing written")


def cmd_show(argv):
    blk = pg.load(argv[0])
    for pid in (int(a) for a in argv[1:]):
        s = pg.id_slot(blk, pid)
        out = []
        for t in (pg.T_DEV, pg.T_HIST, pg.T_TP, pg.T_STAT, pg.T_SHORT):
            r, _ = pg.row_of(blk, t, s, pid)
            out.append("0x%07x:%s" % (t, "none" if r is None else r))
        fr = free_row(blk, pg.T_DEV)[0]
        print("%d slot %d  %s  (first free 0x16BF720 row %s)" % (pid, s, " ".join(out), fr))


def main(argv):
    if not argv or argv[0] not in ("rows", "show"):
        print(__doc__)
        return 2
    {"rows": cmd_rows, "show": cmd_show}[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
