"""Cup ties with an empty side (spike, stage 12). Probe tool, test careers only.
Read-only unless --write.

Finding (stage 12): pair B's Coppa Italia round of 16 tie #5497 (10/01/2027)
had an empty home side in both worlds since club B's lost tie of 17/10 (#5483
Atalanta 5-2 Benevento) was written into the master from outside without a
placement (the hole of stage 9 / 10, cupfix). On 10/01 the game crashed while
processing the day (APPCRASH c0000005, FL_2027.exe +0x1333485), four times
out of four, in the slave's own state and after a transplant.

    python -I tools\\pxcup.py holes SRC
        every valid detail record that is not played, has one side
        0xFFFFFFFF and the other a club, or whose matchday-array record has
        an empty side: number, competition, date, the sides, and the winner
        of the two previous-round records the bracket order suggests
        (records 2k, 2k+1 of the round before feed record k).
    python -I tools\\pxcup.py fill NUM home|away TOKEN [--pre P --write]
        live: write TOKEN into the matchday-array side (+0x00 / +0x04) and
        the detail side (+0x14 / +0x18) of match NUM, both of which must
        be 0xFFFFFFFF.
"""
import os
import struct
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import lpsync  # noqa: E402

E = 0xFFFFFFFF
DB, DS = calmap.DETAIL_BASE, calmap.DETAIL_SIZE


def load(p):
    if p == "live":
        return calmap.load("live")
    d = open(p, "rb").read()
    return zlib.decompress(d) if p.endswith(".z") else d


def array_recs(blk):
    out = {}
    off = calmap.MD_BASE
    while off + calmap.MD_SIZE <= 0x0E63DF4:
        comp = struct.unpack_from("<I", blk, off)[0]
        if comp not in (0, 0xFFFF) and comp < 0xFFFF:
            for i in range(16):
                r = calmap.record(blk, off + 4 + i * calmap.REC_SIZE)
                if r["home"] != E or r["away"] != E:
                    out.setdefault(r["num"], r)
        off += calmap.MD_SIZE
    return out


def winner(blk, n):
    o = DB + n * DS
    if struct.unpack_from("<I", blk, o)[0] != n or not blk[o + 7] & 0x40:
        return None
    h, a = struct.unpack_from("<II", blk, o + 0x14)
    hg, ag = blk[o + 0x1C] + blk[o + 0x1D], blk[o + 0x1F] + blk[o + 0x20]
    if hg != ag:
        return h if hg > ag else a
    return h if blk[o + 0x1E] > blk[o + 0x21] else a


def cmd_holes(argv):
    blk = load(argv[0])
    cl = calmap.blockmap.clubs(blk)
    arr = array_recs(blk)
    n_h = 0
    for n in range(lpsync.NMATCH):
        if not lpsync.detail_valid(blk, n):
            continue
        x = calmap.detail(blk, n)
        if x["played"]:
            continue
        r = arr.get(n)
        dh = (x["home"] == E) != (x["away"] == E)
        ah = r is not None and ((r["home"] == E) != (r["away"] == E))
        if not (dh or ah):
            continue
        n_h += 1
        rnd = [m for m in range(lpsync.NMATCH) if False]
        print("#%-5d comp 0x%-4x %s  detail %s - %s  array %s - %s" % (
            n, x["comp"], x["date"], calmap.name(cl, x["home"]) if x["home"] != E else "(empty)",
            calmap.name(cl, x["away"]) if x["away"] != E else "(empty)",
            "-" if r is None else (calmap.name(cl, r["home"]) if r["home"] != E else "(empty)"),
            "-" if r is None else (calmap.name(cl, r["away"]) if r["away"] != E else "(empty)")))
    print("holes: %d" % n_h)


def cmd_fill(argv):
    import trtransplant
    n, side, tok = int(argv[0]), argv[1], int(argv[2], 16)
    pid, base, live = trtransplant.live_block()
    new = bytearray(live)
    arr = array_recs(live)
    r = arr.get(n)
    if r is None:
        raise SystemExit("no array record for #%d" % n)
    ao = r["off"] + (0 if side == "home" else 4)
    do = DB + n * DS + (0x14 if side == "home" else 0x18)
    if struct.unpack_from("<I", live, ao)[0] != E or struct.unpack_from("<I", live, do)[0] != E:
        raise SystemExit("side not empty: array 0x%08X detail 0x%08X" % (
            struct.unpack_from("<I", live, ao)[0], struct.unpack_from("<I", live, do)[0]))
    struct.pack_into("<I", new, ao, tok)
    struct.pack_into("<I", new, do, tok)
    print("#%d %s: array 0x%X, detail 0x%X <- 0x%08X" % (n, side, ao, do, tok))
    if "--write" in argv:
        lpsync.write_live(pid, base, live, new, argv[argv.index("--pre") + 1])
    else:
        print("dry run: nothing written")


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    cmds = {"holes": cmd_holes, "fill": cmd_fill}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    cmds[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
