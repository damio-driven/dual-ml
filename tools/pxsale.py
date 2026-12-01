"""Watch for the master's AI moving a club-B player (spike, stage 12, probe 13).
Read-only on files.

    python -I tools\\pxsale.py check A B [--club TOKEN]
        two block dumps (A earlier, B later, same world): club B's squad
        list (+0x14C, count +0x426) and the club field +0xFC of every slot
        that is B's in either dump or listed in either squad list; prints
        every change (who, from, to) and "no change" otherwise. Exit code 1
        when something changed.
    python -I tools\\pxsale.py series DIR SEQ_FROM [SEQ_TO] [--club TOKEN]
        the same check over the logger dumps of DIR (index.txt), between
        consecutive dumps of different dates ('s' dump of each date when
        there is one, else the last 't'); one line per pair.
"""
import os
import struct
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import ogrow  # noqa: E402

PB, PS, NP = 0x40, 0x17C, 26475
B_DEFAULT = 0x0422013B


def load(p):
    d = open(p, "rb").read()
    return zlib.decompress(d) if p.endswith(".z") else d


def club(blk, s):
    return struct.unpack_from("<I", blk, PB + s * PS + 0xFC)[0]


def club_name(blk, tok):
    if tok == 0xFFFFFFFF:
        return "(none)"
    b = ogrow.club_base(tok)
    return blk[b + 4:b + 40].split(b"\0")[0].decode("utf-8", "replace")


def date(blk):
    y, m, d = struct.unpack_from("<HBB", blk, 0x1642A34)
    return "%02d/%02d/%d" % (d, m, y)


def check(a, b, tok):
    out = []
    la, lb = ogrow.squad(a, tok), ogrow.squad(b, tok)
    if la != lb:
        sa, sb = set(la), set(lb)
        for s, pid in sorted(sa - sb):
            out.append("squad list: %s (%d, slot %d) left B's list" % (ogrow.pname(b, s), pid, s))
        for s, pid in sorted(sb - sa):
            out.append("squad list: %s (%d, slot %d) entered B's list" % (ogrow.pname(b, s), pid, s))
        if sa == sb:
            out.append("squad list: same members, other order")
    ca, cb = a[ogrow.club_base(tok) + 0x426], b[ogrow.club_base(tok) + 0x426]
    if ca != cb:
        out.append("squad count %d -> %d" % (ca, cb))
    slots = {s for s, _ in la} | {s for s, _ in lb}
    slots |= {s for s in range(NP) if club(a, s) == tok or club(b, s) == tok}
    for s in sorted(slots):
        x, y = club(a, s), club(b, s)
        if x != y:
            out.append("club field: %s (slot %d) %s -> %s" % (ogrow.pname(b, s), s, club_name(b, x), club_name(b, y)))
    return out


def cmd_check(argv):
    tok = int(argv[argv.index("--club") + 1], 16) if "--club" in argv else B_DEFAULT
    a, b = load(argv[0]), load(argv[1])
    res = check(a, b, tok)
    print("%s -> %s: %s" % (date(a), date(b), "; ".join(res) if res else "no change"))
    return 1 if res else 0


def cmd_series(argv):
    tok = int(argv[argv.index("--club") + 1], 16) if "--club" in argv else B_DEFAULT
    args = [x for i, x in enumerate(argv) if not x.startswith("--") and (i == 0 or argv[i - 1] != "--club")]
    folder, lo = args[0], int(args[1])
    hi = int(args[2]) if len(args) > 2 else 10 ** 9
    per = {}
    for e in ogrow.read_index(folder):
        if lo <= e["seq"] <= hi and os.path.exists(e["path"]):
            k = e["date"]
            cur = per.get(k)
            if cur is None or e["kind"] == "s" or cur["kind"] != "s":
                per[k] = e
    dates = sorted(per)
    n = 0
    prev = None
    for d in dates:
        blk = load(per[d]["path"])
        if prev is not None:
            res = check(prev[1], blk, tok)
            n += 1
            print("%s (%04d) -> %s (%04d): %s" % (prev[0], prev[2], d, per[d]["seq"], "; ".join(res) if res else "no change"))
        prev = (d, blk, per[d]["seq"])
    print("pairs checked: %d" % n)
    return 0


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    cmds = {"check": cmd_check, "series": cmd_series}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    return cmds[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
