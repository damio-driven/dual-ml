"""What the world did to some players between two dumps (spike, stage 8).
Read-only.

    python -I tools\\dlwatch.py moves A B TOKEN [ID ...]
        players of club TOKEN (hex) in A or in B, plus the given player
        ids: club, owner (+0x130), loan end (+0x13C), contract end
        (+0x108), wage (+0x12C), date joined (+0x138), list flags (+0x11A)
        when they differ between A and B; squad count and squad list of
        TOKEN in both.
    python -I tools\\dlwatch.py series DIR TOKEN [ID ...]
        the same over every dump of a sealog folder (DIR\\index.txt order),
        printing each change with the date of the first dump that shows it.
"""
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import dealmap  # noqa: E402
import trworld  # noqa: E402
from calmap import blockmap  # noqa: E402

PB, PS = 0x40, 0x17C
FIELDS = [(0xFC, "<I", "club"), (0x130, "<I", "owner/prev"), (0x13C, "<HBB", "loan end"),
          (0x108, "<HBB", "contract"), (0x12C, "<I", "wage"), (0x138, "<HBB", "joined"),
          (0x11A, "<B", "+0x11A")]


def fmt(v, cl):
    if len(v) == 3:
        return "-" if v[0] == 0xFFFF else "%02d/%02d/%04d" % (v[2], v[1], v[0])
    x = v[0]
    if x == 0xFFFFFFFF:
        return "none"
    if x > 0xFFFF:
        return calmap.name(cl, x)
    return str(x)


def rec(blk, s):
    o = PB + s * PS
    return {lab: struct.unpack_from(f, blk, o + off) for off, f, lab in FIELDS}


def slots_of(blk, tok):
    b = dealmap.club_base(tok)
    return [struct.unpack_from("<I", blk, b + 0x14C + 8 * k)[0] for k in range(blk[b + 0x426])]


def compare(a, b, tok, ids, cl, tag=""):
    idx = trworld.id_index(b)
    watch = sorted(set(slots_of(a, tok)) | set(slots_of(b, tok)) | {idx[i] for i in ids})
    out = []
    for s in watch:
        ra, rb = rec(a, s), rec(b, s)
        ch = ["%s %s -> %s" % (k, fmt(ra[k], cl), fmt(rb[k], cl)) for k in ra if ra[k] != rb[k]]
        if ch:
            out.append("%s  %-24s %s" % (tag, trworld.pname(b, s)[:24], "; ".join(ch)))
    return out


def cmd_moves(argv):
    a, b = calmap.load(argv[0]), calmap.load(argv[1])
    tok = int(argv[2], 16)
    ids = [int(x) for x in argv[3:]]
    cl = blockmap.clubs(b)
    print("A %s   B %s" % (blockmap.current_date(a), blockmap.current_date(b)))
    for line in compare(a, b, tok, ids, cl):
        print(line)
    for blk, lab in ((a, "A"), (b, "B")):
        print("%s: %s squad %d" % (lab, calmap.name(cl, tok), len(slots_of(blk, tok))))


def cmd_series(argv):
    d, tok = argv[0], int(argv[1], 16)
    ids = [int(x) for x in argv[2:]]
    names = []
    for ln in open(os.path.join(d, "index.txt"), encoding="utf-8"):
        f = ln.split()
        if len(f) >= 4:
            names.append("%s_%s_%s.bin.z" % (f[0], f[2].replace("-", ""), f[3]))
    files = [os.path.join(d, n) for n in names if os.path.exists(os.path.join(d, n))]
    prev = None
    cl = None
    for f in files:
        b = calmap.load(f)
        if blockmap.user_club_token(b) is None:
            continue
        if cl is None:
            cl = blockmap.clubs(b)
        if prev is not None and blockmap.user_club_token(prev) == blockmap.user_club_token(b):
            for line in compare(prev, b, tok, ids, cl, "%s %s" % (blockmap.current_date(b), os.path.basename(f)[:4])):
                print(line)
        prev = b


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 3:
        print(__doc__)
        return 2
    {"moves": cmd_moves, "series": cmd_series}[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
