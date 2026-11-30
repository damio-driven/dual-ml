"""User-side checks around the season change (spike, stage 6b). Read-only.

    python -I tools\\ssncheck.py user SRC          budget, manager area, user squad with contracts
    python -I tools\\ssncheck.py cmp A B           user squad / budget / user tables: A vs B
    python -I tools\\ssncheck.py inc A B [MAX]     tail offsets whose u8 value grows by exactly 1
                                                  (A < MAX, default 20): season-counter candidates
    python -I tools\\ssncheck.py league SRC        user league: list order, club rows +0x2EC,
                                                  first matchdays (user first?), user's matches

SRC/A/B = dump (.bin / .bin.z) or "live".
"""
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import tmtime  # noqa: E402
import trtransplant  # noqa: E402
from calmap import blockmap  # noqa: E402

BUDGET = 0x16ECC04
MANAGER = 0x17B59FC
CONTRACTS = (0x181C000, 0x181E000)
TAIL = (0x1642A30, 0x1880000)
ORDER = 0x0C15820


def load(s):
    if s == "live":
        return trtransplant.live_block()[2]
    return calmap.load(s)


def ymd(b, o):
    y, m, d = struct.unpack_from("<HBB", b, o)
    return "%02d/%02d/%04d" % (d, m, y) if 1990 < y < 2100 and 1 <= m <= 12 else "-"


def contract_entry(blk, pid):
    lo, hi = CONTRACTS
    for o in range(lo, hi - 0x18, 4):
        if struct.unpack_from("<I", blk, o + 4)[0] == pid and struct.unpack_from("<I", blk, o)[0] < 26475:
            return o
    return None


def squad(blk, tok):
    cb = trtransplant.club_base(tok)
    n = blk[cb + 0x426]
    out = []
    for i in range(40):
        slot, pid = struct.unpack_from("<II", blk, cb + 0x14C + i * 8)
        if slot == 0xFFFF or slot >= 26475:
            continue
        out.append((slot, pid))
    return n, out


def pname(blk, slot):
    o = 0x40 + slot * 0x17C
    raw = blk[o + 8:o + 48].split(b"\0")[0]
    return raw.decode("utf-8", "replace")


def pinfo(blk, slot):
    o = 0x40 + slot * 0x17C
    club = struct.unpack_from("<I", blk, o + 0xFC)[0]
    return dict(club=club, end=ymd(blk, o + 0x108), wage=struct.unpack_from("<I", blk, o + 0x12C)[0],
                loan=ymd(blk, o + 0x13C), prev=struct.unpack_from("<I", blk, o + 0x130)[0])


def cmd_user(blk):
    tok = blockmap.user_club_token(blk)
    cl = blockmap.clubs(blk)
    print("date %s  user %s 0x%08x" % (tmtime.date_fields(blk)["date"], cl[tok].name, tok))
    print("budget u32 %d  i64 %d" % (struct.unpack_from("<I", blk, BUDGET)[0], struct.unpack_from("<q", blk, BUDGET)[0]))
    print("manager area 0x%x: %s  dates %s %s" % (MANAGER - 8, blk[MANAGER - 8:MANAGER + 8].hex(), ymd(blk, MANAGER - 8),
                                                  ymd(blk, MANAGER - 4)))
    n, sq = squad(blk, tok)
    print("squad count +0x426 = %d, list %d" % (n, len(sq)))
    for slot, pid in sq:
        p = pinfo(blk, slot)
        ce = contract_entry(blk, pid)
        cs = "table@0x%x %s %s" % (ce, blk[ce + 8:ce + 0x10].hex(), ymd(blk, ce + 0x10)) if ce else "no table entry"
        print("  %5d %7d %-24s end %s wage %6d loan %s  %s" % (slot, pid, pname(blk, slot), p["end"], p["wage"], p["loan"], cs))


def cmd_cmp(a, b):
    ta, tb = blockmap.user_club_token(a), blockmap.user_club_token(b)
    print("A %s user 0x%08x   B %s user 0x%08x" % (tmtime.date_fields(a)["date"], ta, tmtime.date_fields(b)["date"], tb))
    print("budget A %d  B %d" % (struct.unpack_from("<q", a, BUDGET)[0], struct.unpack_from("<q", b, BUDGET)[0]))
    na, sa = squad(a, ta)
    nb, sb = squad(b, ta)
    ia, ib = {p for _, p in sa}, {p for _, p in sb}
    print("user club squad: A %d (%d)  B %d (%d)  common %d" % (len(sa), na, len(sb), nb, len(ia & ib)))
    for s, p in sa:
        if p not in ib:
            pb = pinfo(b, s)
            print("  only in A: %7d %-24s (in B: club 0x%08x)" % (p, pname(a, s), pb["club"]))
    for s, p in sb:
        if p not in ia:
            pa = pinfo(a, s)
            print("  only in B: %7d %-24s (in A: club 0x%08x)" % (p, pname(b, s), pa["club"]))
    nd = 0
    for s, p in sa:
        if p in ib:
            x, y = pinfo(a, s), pinfo(b, s)
            if x["end"] != y["end"] or x["wage"] != y["wage"]:
                nd += 1
                print("  differs: %-24s end %s / %s  wage %d / %d" % (pname(a, s), x["end"], y["end"], x["wage"], y["wage"]))
    print("common players with different contract end or wage: %d" % nd)


def cmd_inc(a, b, mx):
    lo, hi = TAIL
    hits = [o for o in range(lo, hi) if a[o] < mx and b[o] == a[o] + 1]
    print("u8 +1 in the tail: %d offsets" % len(hits))
    for o in hits[:400]:
        print("0x%07x %d -> %d   ctx %s" % (o, a[o], b[o], b[o - 8:o + 8].hex()))


def cmd_league(blk):
    cl = blockmap.clubs(blk)
    tok = blockmap.user_club_token(blk)
    lst = struct.unpack_from("<20I", blk, ORDER)
    print("date %s user %s" % (tmtime.date_fields(blk)["date"], calmap.name(cl, tok)))
    print("order list:", ", ".join(calmap.name(cl, t) for t in lst))
    comp = None
    for c, mds in calmap.by_comp(blk).items():
        if sum(1 for m in mds for r in m["recs"] if tok in (r["home"], r["away"])) >= 30:
            comp = c
            break
    if comp is None:
        print("no user league in the matchday array")
        return
    mds = calmap.by_comp(blk)[comp]
    first = sum(1 for m in mds if m["recs"] and tok in (m["recs"][0]["home"], m["recs"][0]["away"]))
    print("league 0x%x: %d matchdays, user first in %d" % (comp, len(mds), first))
    for m in mds[:3]:
        r = m["recs"][0]
        x = calmap.detail(blk, r["num"])
        print("  md %d #%d %s %s - %s" % (m["mdidx"], r["num"], x["date"], calmap.name(cl, r["home"]), calmap.name(cl, r["away"])))
    rows = []
    for t in lst:
        cb = trtransplant.club_base(t)
        rows.append((calmap.name(cl, t), blk[cb + 0x2EC:cb + 0x2F4].hex()))
    print("club rows +0x2EC (first 8 bytes):", "; ".join("%s %s" % r for r in rows[:6]), "...")
    nxt = tmtime.user_matches(blk, tok)[:6]
    for x in nxt:
        print("  next: #%d comp 0x%x %s %s - %s" % (x["num"], x["comp"], x["date"], calmap.name(cl, x["home"]), calmap.name(cl, x["away"])))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 2:
        print(__doc__)
        return 2
    if argv[0] == "user":
        cmd_user(load(argv[1]))
    elif argv[0] == "cmp":
        cmd_cmp(load(argv[1]), load(argv[2]))
    elif argv[0] == "inc":
        cmd_inc(load(argv[1]), load(argv[2]), int(argv[3]) if len(argv) > 3 else 20)
    elif argv[0] == "league":
        cmd_league(load(argv[1]))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
