"""Cup ties decided after extra time or on penalties (spike, stage 10, item 3).
Probe tool, test careers only. Writes only with --write, after saving the
whole live block to --pre (file must not exist); every write is read back.

Result bytes of a match (detail record, seen in stage 10 on screen and in
dumps): per side three u8, home at +0x1C, away at +0x1F:
    +0 goals in regular time, +1 goals in extra time, +2 penalty shoot-out
    goals. The screen shows regular + extra time ("TS" when extra time was
    played) and the shoot-out under the score ("Rig 7-6"). The player
    entries' goals include extra-time goals.

    python -I tools\\pmcup.py show SRC NUM [NUM...]
        decode the result bytes of these matches (and who went through)
    python -I tools\\pmcup.py copy SRC NUM [NUM...] --pre P [--write]
        live = the world that must receive the matches (the master): for
        each NUM with the same two clubs in SRC and live, played in SRC and
        unplayed live: flags = live's | 0x40, +0x1C..+0x253 from SRC (the
        unit lpsync/slsync copy for club B's matches)
    python -I tools\\pmcup.py place SRC NUM [NUM...] --pre P [--write]
        live = the master after it passed the round day: the winner of each
        NUM as SRC placed it in a later round of the same competition is
        written where the live record's side is empty (array home/away and
        detail +0x14/+0x18), as slsync.py cupfix does for club B's matches
"""
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import lpsync  # noqa: E402
import trtransplant  # noqa: E402
from calmap import blockmap  # noqa: E402

DB, DS = calmap.DETAIL_BASE, calmap.DETAIL_SIZE


def res(blk, n):
    o = DB + n * DS
    h = blk[o + 0x1C:o + 0x1F]
    a = blk[o + 0x1F:o + 0x22]
    return h, a


def decode(blk, n, cl):
    x = calmap.detail(blk, n)
    h, a = res(blk, n)
    th, ta = h[0] + h[1], a[0] + a[1]
    txt = "%s %d-%d %s" % (calmap.name(cl, x["home"]), th, ta, calmap.name(cl, x["away"]))
    if h[1] or a[1] or h[2] or a[2]:
        txt += "  (regular %d-%d, extra time %d-%d" % (h[0], a[0], h[1], a[1])
        if h[2] or a[2]:
            txt += ", penalties %d-%d" % (h[2], a[2])
        txt += ")"
    if th != ta:
        w = x["home"] if th > ta else x["away"]
    elif h[2] != a[2]:
        w = x["home"] if h[2] > a[2] else x["away"]
    else:
        w = None
    return x, txt, w


def cmd_show(argv):
    args = lpsync.args_of(argv)
    blk = calmap.load(args[0])
    cl = blockmap.clubs(blk)
    for n in map(int, args[1:]):
        x, txt, w = decode(blk, n, cl)
        print("#%d comp 0x%x rnd %d flags 0x%02x %s: %s; through: %s; bytes %s" % (
            n, x["comp"], blk[DB + n * DS + 6], blk[DB + n * DS + 7], x["date"], txt,
            calmap.name(cl, w) if w is not None else "?", blk[DB + n * DS + 0x1C:DB + n * DS + 0x24].hex(" ")))


def finish(argv, pid, base, live, new):
    lpsync.summary(live, new)
    if "--write" in argv:
        lpsync.write_live(pid, base, live, new, lpsync.opt(argv, "--pre"))
    else:
        print("dry run: nothing written")


def cmd_copy(argv):
    args = lpsync.args_of(argv)
    src = calmap.load(args[0])
    pid, base, live = trtransplant.live_block()
    cl, _, _ = lpsync.head(live, src)
    new = bytearray(live)
    for n in map(int, args[1:]):
        xs, xl = calmap.detail(src, n), calmap.detail(live, n)
        o = DB + n * DS
        if (xs["home"], xs["away"]) != (xl["home"], xl["away"]):
            print("  #%d: clubs differ, skipped" % n)
            continue
        if not src[o + 7] & 0x40:
            print("  #%d: not played in the source, skipped" % n)
            continue
        if live[o + 7] & 0x40:
            print("  #%d: already played live, skipped" % n)
            continue
        new[o + 7] = live[o + 7] | 0x40
        new[o + 0x1C:o + 0x254] = src[o + 0x1C:o + 0x254]
        print("  #%d %s" % (n, decode(src, n, cl)[1]))
    finish(argv, pid, base, live, new)


def cmd_place(argv):
    args = lpsync.args_of(argv)
    src = calmap.load(args[0])
    pid, base, live = trtransplant.live_block()
    cl, _, _ = lpsync.head(live, src)
    new = bytearray(live)
    k_done = 0
    for n in map(int, args[1:]):
        x, txt, w = decode(src, n, cl)
        pair = {x["home"], x["away"]}
        mds_s = calmap.by_comp(src).get(x["comp"], [])
        mds_m = {m["off"]: m for m in calmap.by_comp(live).get(x["comp"], [])}
        later = False
        for m in mds_s:
            if any(r["num"] == n for r in m["recs"]):
                later = True
                continue
            if not later:
                continue
            for k, r in enumerate(m["recs"]):
                for side, t in ((0, r["home"]), (4, r["away"])):
                    if t not in pair:
                        continue
                    mm = mds_m.get(m["off"])
                    rm = mm["recs"][k] if mm and k < len(mm["recs"]) else None
                    if rm is None or rm["num"] != r["num"]:
                        print("  #%d: record %d not at the same place live" % (n, r["num"]))
                        continue
                    cur = struct.unpack_from("<I", live, rm["off"] + side)[0]
                    d = DB + r["num"] * DS + 0x14 + side
                    curd = struct.unpack_from("<I", live, d)[0]
                    print("  #%d (%s; through by the bytes: %s) -> #%d %s side = %s in the source; live array %s, detail %s" % (
                        n, txt, calmap.name(cl, w) if w is not None else "?", r["num"],
                        "home" if side == 0 else "away", calmap.name(cl, t),
                        calmap.name(cl, cur), calmap.name(cl, curd)))
                    if cur == 0xFFFFFFFF and curd == 0xFFFFFFFF:
                        struct.pack_into("<I", new, rm["off"] + side, t)
                        struct.pack_into("<I", new, d, t)
                        k_done += 1
    print("placements to write: %d" % k_done)
    finish(argv, pid, base, live, new)


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    cmds = {"show": cmd_show, "copy": cmd_copy, "place": cmd_place}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    cmds[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
