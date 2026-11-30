"""Season change probes (spike, stage 6a). Probe tool, read-only (dumps or
"live").

    python -I tools\\seaseason.py lists SRC
        the competition membership lists in 0x0C13000-0x0C36000: slots of
        0x314 bytes from 0x0C1301C, each a run of club tokens ended by
        0xFFFFFFFF (leagues: the order shown in the menu table at day zero,
        user first; cups and UEFA rounds: their participants)
    python -I tools\\seaseason.py lcmp A B
        per list slot: clubs that left / joined between A and B, and whether
        only the order changed
    python -I tools\\seaseason.py players A B [--show N]
        player records A vs B: ids changed per slot (new / reused records),
        per-field change counts (offset ranges of the 0x17C record), club
        moves by kind (to free agent, loan back to owner, new club), and up to
        N examples per kind
    python -I tools\\seaseason.py clubs A B
        club records A vs B: change counts per offset (0x690 record) and the
        clubs whose bytes outside the squad/line-up/table areas changed
    python -I tools\\seaseason.py player SRC ID|SLOT...
        dump the main fields of some player records (club, owner, contract
        end, joined, loan end, +0x10C, +0x116..+0x11A, +0x125, wage)
    python -I tools\\seaseason.py tail A B
        changed bytes of the user-only tail (0x1642A30-0x1880000) grouped in
        ranges (gap 16), with the known labels of caldump.AREAS

Offsets relative to the block base.
"""
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import caldump  # noqa: E402
from calmap import blockmap  # noqa: E402

LIST_BASE = 0x0C1301C
LIST_SIZE = 0x314
LIST_END = 0x0C36000
P_BASE, P_SIZE, P_N = 0x40, 0x17C, 26475
C_BASE, C_SIZE = 0xADF4CC, 0x690
EMPTY = 0xFFFFFFFF


def lists(blk):
    out = []
    i = 0
    while LIST_BASE + (i + 1) * LIST_SIZE <= LIST_END:
        o = LIST_BASE + i * LIST_SIZE
        toks = []
        for k in range(LIST_SIZE // 4):
            t, = struct.unpack_from("<I", blk, o + 4 * k)
            if t == EMPTY:
                break
            toks.append(t)
        out.append((i, o, toks))
        i += 1
    return out


def nm(cl, t):
    c = cl.get(t)
    return c.name if c else ("free" if t == EMPTY else "?%08x" % t)


def cmd_lists(blk):
    cl = blockmap.clubs(blk)
    for i, o, toks in lists(blk):
        if toks:
            print("list %3d 0x%07x n=%3d  %s" % (i, o, len(toks), ", ".join(nm(cl, t) for t in toks[:6]) + (" ..." if len(toks) > 6 else "")))


def cmd_lcmp(a, b):
    cl = blockmap.clubs(b)
    la, lb = lists(a), lists(b)
    for (i, o, ta), (_, _, tb) in zip(la, lb):
        if ta == tb:
            continue
        out_ = [t for t in ta if t not in tb]
        in_ = [t for t in tb if t not in ta]
        if not out_ and not in_:
            print("list %3d 0x%07x n=%d: order only" % (i, o, len(tb)))
        else:
            print("list %3d 0x%07x n=%d->%d: out [%s] in [%s]" % (
                i, o, len(ta), len(tb), ", ".join(nm(cl, t) for t in out_), ", ".join(nm(cl, t) for t in in_)))


def prec(blk, s):
    o = P_BASE + s * P_SIZE
    pid, = struct.unpack_from("<I", blk, o)
    name = blk[o + 8:o + 48].split(b"\0")[0].decode("utf-8", "replace")
    club, = struct.unpack_from("<I", blk, o + 0xFC)
    cy, cm, cd = struct.unpack_from("<HBB", blk, o + 0x108)
    owner, = struct.unpack_from("<I", blk, o + 0x130)
    first, = struct.unpack_from("<I", blk, o + 0x134)
    jy, jm, jd = struct.unpack_from("<HBB", blk, o + 0x138)
    ly, lm, ld = struct.unpack_from("<HBB", blk, o + 0x13C)
    wage, = struct.unpack_from("<I", blk, o + 0x12C)
    return dict(slot=s, id=pid, name=name, club=club, end=(cy, cm, cd), owner=owner, first=first,
                joined=(jy, jm, jd), loan=(ly, lm, ld), wage=wage, raw=blk[o:o + P_SIZE])


def d(t):
    return "%04d-%02d-%02d" % t if t[0] != 0xFFFF and t[0] else "-"


FIELDS = [(0x00, 0x08, "id"), (0x08, 0x30, "name"), (0x30, 0xC0, "0x30-0xBF (abilities?)"),
          (0xC0, 0xFC, "club history"), (0xFC, 0x100, "club"), (0x100, 0x104, "+0x100"),
          (0x104, 0x108, "+0x104"), (0x108, 0x10C, "contract end"), (0x10C, 0x10E, "+0x10C apps"),
          (0x10E, 0x10F, "+0x10E form"), (0x10F, 0x113, "+0x10F"), (0x113, 0x114, "+0x113"),
          (0x114, 0x116, "+0x114"), (0x116, 0x117, "+0x116 cond"), (0x117, 0x118, "+0x117"),
          (0x118, 0x119, "+0x118"), (0x119, 0x11A, "+0x119 growth"), (0x11A, 0x11B, "+0x11A"),
          (0x11B, 0x120, "+0x11B"), (0x120, 0x125, "+0x120"), (0x125, 0x126, "+0x125"),
          (0x126, 0x12C, "+0x126"), (0x12C, 0x130, "wage"), (0x130, 0x134, "owner/prev club"),
          (0x134, 0x138, "club at season start"), (0x138, 0x13C, "joined"), (0x13C, 0x140, "loan end"),
          (0x140, 0x17C, "+0x140-0x17B")]


def cmd_players(a, b, show):
    cl = blockmap.clubs(b)
    cnt = {f[2]: 0 for f in FIELDS}
    newid, kinds = [], {}
    for s in range(P_N):
        o = P_BASE + s * P_SIZE
        ra, rb = a[o:o + P_SIZE], b[o:o + P_SIZE]
        if ra == rb:
            continue
        for lo, hi, lab in FIELDS:
            if ra[lo:hi] != rb[lo:hi]:
                cnt[lab] += 1
        pa, pb = prec(a, s), prec(b, s)
        if pa["id"] != pb["id"]:
            newid.append((pa, pb))
            continue
        if pa["club"] != pb["club"]:
            if pb["club"] == EMPTY:
                k = "to free agent"
            elif pa["owner"] == pb["club"] and pa["loan"][0] not in (0, 0xFFFF):
                k = "loan ended, back to owner"
            elif pa["club"] == EMPTY:
                k = "free agent signed"
            elif pb["loan"][0] not in (0, 0xFFFF) and pb["owner"] != EMPTY:
                k = "new loan"
            else:
                k = "permanent move"
            kinds.setdefault(k, []).append((pa, pb))
        elif pa["loan"] != pb["loan"] or pa["owner"] != pb["owner"]:
            kinds.setdefault("loan/owner fields changed, same club", []).append((pa, pb))
        elif pa["end"] != pb["end"]:
            kinds.setdefault("contract end changed, same club", []).append((pa, pb))
    print("A:", caldump.info(a))
    print("B:", caldump.info(b))
    print("records with a different id (new/reused slots): %d" % len(newid))
    for pa, pb in newid[:show]:
        print("   slot %5d  %d %s (%s) -> %d %s (%s, end %s, joined %s)" % (
            pa["slot"], pa["id"], pa["name"], nm(cl, pa["club"]), pb["id"], pb["name"], nm(cl, pb["club"]), d(pb["end"]), d(pb["joined"])))
    print("field changes (records):")
    for lo, hi, lab in FIELDS:
        if cnt[lab]:
            print("   %6d  %s" % (cnt[lab], lab))
    for k, v in sorted(kinds.items()):
        print("%s: %d" % (k, len(v)))
        for pa, pb in v[:show]:
            print("   slot %5d id %6d %-24s %s -> %s | owner %s -> %s | end %s -> %s | loan %s -> %s | joined %s -> %s | wage %d -> %d" % (
                pa["slot"], pa["id"], pa["name"][:24], nm(cl, pa["club"]), nm(cl, pb["club"]),
                nm(cl, pa["owner"]), nm(cl, pb["owner"]), d(pa["end"]), d(pb["end"]), d(pa["loan"]), d(pb["loan"]),
                d(pa["joined"]), d(pb["joined"]), pa["wage"], pb["wage"]))


def cmd_clubs(a, b):
    cl = blockmap.clubs(b)
    hist = {}
    who = {}
    for t, c in cl.items():
        o = C_BASE + c.index * C_SIZE
        ra, rb = a[o:o + C_SIZE], b[o:o + C_SIZE]
        if ra == rb:
            continue
        for k in range(C_SIZE):
            if ra[k] != rb[k]:
                hist[k & ~3] = hist.get(k & ~3, 0) + 1
                if not (0x14C <= k < 0x2EC) and not (0x2EC <= k < 0x328):
                    who.setdefault(t, set()).add(k & ~3)
    print("club record offsets that changed (u32-aligned: number of differing bytes over all clubs):")
    for k in sorted(hist):
        print("   +0x%03x  %d" % (k, hist[k]))
    print("clubs with changes outside +0x14C-+0x327: %d" % len(who))
    for t, offs in sorted(who.items(), key=lambda kv: cl[kv[0]].index)[:60]:
        o = C_BASE + cl[t].index * C_SIZE
        print("   %-28s %s" % (cl[t].name, " ".join("+%03x:%08x->%08x" % (k, struct.unpack_from("<I", a, o + k)[0], struct.unpack_from("<I", b, o + k)[0]) for k in sorted(offs)[:6])))


def find_slot(blk, ident):
    """ident < 26475 = a slot; otherwise a player id (searched)."""
    if ident < P_N:
        return ident
    for s in range(P_N):
        if struct.unpack_from("<I", blk, P_BASE + s * P_SIZE)[0] == ident:
            return s
    return ident


def cmd_player(blk, idents):
    cl = blockmap.clubs(blk)
    print(caldump.info(blk))
    for x in idents:
        s = find_slot(blk, x)
        p = prec(blk, s)
        r = p["raw"]
        print("slot %d id %d %s: club %s owner %s first %s end %s joined %s loan %s wage %d | +10C %04x +10E %02x +116 %02x +117 %02x +119 %02x +11A %02x +125 %02x +100 %08x +104 %08x" % (
            s, p["id"], p["name"], nm(cl, p["club"]), nm(cl, p["owner"]), nm(cl, p["first"]), d(p["end"]), d(p["joined"]),
            d(p["loan"]), p["wage"], struct.unpack_from("<H", r, 0x10C)[0], r[0x10E], r[0x116], r[0x117], r[0x119], r[0x11A], r[0x125],
            struct.unpack_from("<I", r, 0x100)[0], struct.unpack_from("<I", r, 0x104)[0]))


def cmd_tail(a, b):
    rs = caldump.merge([r for r in caldump.ranges(a, b) if r[0] >= 0x1642A30], 16)
    for s, e in rs:
        print("  0x%07x-0x%07x len %5d  %s" % (s, e, e - s, caldump.area(s)))
    print("ranges: %d" % len(rs))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 2:
        print(__doc__)
        return 2
    c = argv[0]
    if c == "lists":
        cmd_lists(calmap.load(argv[1]))
    elif c == "lcmp":
        cmd_lcmp(calmap.load(argv[1]), calmap.load(argv[2]))
    elif c == "players":
        cmd_players(calmap.load(argv[1]), calmap.load(argv[2]), int(argv[argv.index("--show") + 1]) if "--show" in argv else 5)
    elif c == "clubs":
        cmd_clubs(calmap.load(argv[1]), calmap.load(argv[2]))
    elif c == "player":
        cmd_player(calmap.load(argv[1]), [int(x, 0) for x in argv[2:]])
    elif c == "tail":
        cmd_tail(calmap.load(argv[1]), calmap.load(argv[2]))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
