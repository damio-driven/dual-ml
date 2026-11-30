"""User-club deals: what the game writes (spike, stage 5). Read-only.

    python -I tools\\dealmap.py rows SRC PLAYER_ID
        every place in the block holding the pair (u32 record slot, u32 id)
        of the player, with the row stride guessed from the neighbouring
        rows of the same table (pairs of other players of the same club)
    python -I tools\\dealmap.py tables SRC [TOKEN]
        the user-only tables found by scanning the tail for runs of
        (slot, id) rows of the user club's players: start, stride, rows,
        order of the players (squad-list order or other)
    python -I tools\\dealmap.py club SRC TOKEN [SRC2]
        squad list (+0x14C, 40 x (slot, id)), count (+0x426) and the shirt
        numbers (u16 at +0x29A, parallel) decoded side by side (two sources: changes marked)
    python -I tools\\dealmap.py player SRC PLAYER_ID
        decoded deal fields of a player record: club +0xFC, contract end
        +0x108, wage +0x12C (x 12500 = yen on screen), previous/owner club
        +0x130, +0x134, date +0x138, loan end +0x13C, +0x10C low bits,
        club history +0xC0..+0xFB
    python -I tools\\dealmap.py diff A B [--ids ID,ID]
        whole-block diff A -> B with every range labelled: player record
        field, club record field (club name + offset), user-only table row
        (table start, stride, row index, player), budget, messages, other
    python -I tools\\dealmap.py cmpdeal GPRE GPOST WPRE WPOST
        the game's own deal (GPRE -> GPOST) against the same deal written
        from outside (WPRE -> WPOST, same starting state): every byte that
        one of the two changed and whose result differs, labelled

SRC/A/B: block dumps (.bin / .bin.z) or "live".
Offsets and meanings: docs/re-notes.md, "Esplorazione sincronizzazione -
affari del club utente (30/11/2026)".
"""
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import caldump  # noqa: E402
import trworld  # noqa: E402
from calmap import blockmap  # noqa: E402

PB, PS, NP = 0x40, 0x17C, 26475
CB, CS, NC = 0xADF4CC, 0x690, 731
TAIL = 0x1642A30
BLOCK = 0x1880000
WAGE_YEN = 12500

PLAYER_FIELDS = [
    (0xC0, 0xFC, "club history (u16 team, u16 value) pairs"),
    (0xFC, 0x100, "club token"),
    (0x100, 0x104, "nation"),
    (0x104, 0x108, "+0x104"),
    (0x108, 0x10C, "contract end"),
    (0x10C, 0x10E, "+0x10C (bits 0-5 flags, appearances >> 6)"),
    (0x10E, 0x110, "+0x10E form"),
    (0x110, 0x114, "+0x110 flags"),
    (0x114, 0x120, "+0x114..+0x11F"),
    (0x120, 0x128, "+0x120..+0x127"),
    (0x128, 0x12C, "+0x128"),
    (0x12C, 0x130, "annual wage (x12500 yen)"),
    (0x130, 0x134, "previous / owner club"),
    (0x134, 0x138, "club at season start"),
    (0x138, 0x13C, "date joined"),
    (0x13C, 0x140, "loan end"),
    (0x140, 0x17C, "+0x140..+0x17B"),
]
CLUB_FIELDS = [
    (0x14C, 0x28C, "squad list (slot, id) x40"),
    (0x28C, 0x294, "user markers"),
    (0x294, 0x29A, "+0x294 u16 / +0x296 u32"),
    (0x29A, 0x2EA, "shirt numbers u16 x40"),
    (0x2EA, 0x2EC, "+0x2EA"),
    (0x2EC, 0x328, "table rows"),
    (0x328, 0x41C, "+0x328..+0x41B"),
    (0x41C, 0x420, "user marker +0x41D"),
    (0x420, 0x426, "+0x420..+0x425"),
    (0x426, 0x427, "squad count"),
    (0x427, CS, "+0x427.."),
]


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def dstr(v):
    y, m, d = v & 0xFFFF, (v >> 16) & 0xFF, v >> 24
    if 1990 < y < 2100:
        return "%02d/%02d/%04d" % (d, m, y)
    return "%08x" % v


def club_base(tok):
    return CB + (tok & 0x3FFF) * CS


def squad(blk, tok):
    b = club_base(tok)
    return [struct.unpack_from("<II", blk, b + 0x14C + 8 * k) for k in range(40)], blk[b + 0x426]


def ix(blk):
    return trworld.id_index(blk)


def club_rows(blk, tok):
    ent, n = squad(blk, tok)
    return [(s, i) for s, i in ent[:n] if s != 0xFFFF]


def find_pair(blk, s, i, lo=0, hi=BLOCK):
    pat = struct.pack("<II", s, i)
    out = []
    j = blk.find(pat, lo)
    while 0 <= j < hi:
        if j % 4 == 0:
            out.append(j)
        j = blk.find(pat, j + 1)
    return out


def tables(blk, tok=None):
    """Scan the tail for tables of (slot, id) rows of the club's players."""
    tok = tok or blockmap.user_club_token(blk)
    rows = club_rows(blk, tok)
    pos = {}
    for k, (s, i) in enumerate(rows):
        for j in find_pair(blk, s, i, TAIL):
            pos[j] = k
    offs = sorted(pos)
    out = []
    used = set()
    for a in offs:
        if a in used:
            continue
        best = None
        for b in offs:
            if b <= a or b in used:
                continue
            st = b - a
            if st > 0x2000:
                break
            run = [a]
            while run[-1] + st in pos and run[-1] + st not in used:
                run.append(run[-1] + st)
            if len(run) >= 4 and (best is None or len(run) > len(best[1])):
                best = (st, run)
        if best:
            st, run = best
            used.update(run)
            order = [pos[r] for r in run]
            out.append((run[0], st, len(run), order))
    return out


def label_tail(off, tabs):
    for start, st, n, _ in tabs:
        # the table may have more rows than the players found (free rows)
        if start <= off < start + st * 45:
            return "table 0x%07x stride 0x%x row %d +0x%x" % (start, st, (off - start) // st, (off - start) % st)
    return None


def label(off, blk, tabs, cl):
    if PB <= off < PB + NP * PS:
        s = (off - PB) // PS
        r = (off - PB) % PS
        f = next(t for a, b, t in PLAYER_FIELDS if a <= r < b) if r >= 0xC0 else "+0x%03x" % r
        return "player slot %d id %d %s: +0x%03x %s" % (s, u32(blk, PB + s * PS), trworld.pname(blk, s)[:18], r, f)
    if CB <= off < CB + NC * CS:
        c = (off - CB) // CS
        r = (off - CB) % CS
        name = "?"
        for t, cc in cl.items():
            if (t & 0x3FFF) == c:
                name = cc.name
        f = next((t for a, b, t in CLUB_FIELDS if a <= r < b), "+0x%03x" % r)
        return "club %d %s: +0x%03x %s" % (c, name, r, f)
    if off >= TAIL:
        t = label_tail(off, tabs)
        if t:
            return t
        if 0x16ECC00 <= off < 0x16ECC08:
            return "transfer budget 0x16ECC04"
    return caldump.area(off)


def cmd_rows(argv):
    blk = calmap.load(argv[0])
    pid = int(argv[1])
    s = ix(blk).get(pid)
    tok = u32(blk, PB + s * PS + 0xFC)
    mates = [(a, b) for a, b in club_rows(blk, tok) if b != pid] if tok != 0xFFFFFFFF else []
    print("player %d slot %d club 0x%08x" % (pid, s, tok))
    for j in find_pair(blk, s, pid):
        near = []
        for a, b in mates:
            for k in find_pair(blk, a, b, max(0, j - 0x20000), j + 0x20000):
                near.append(k - j)
        strides = sorted(set(abs(d) for d in near if d))
        st = strides[0] if strides else None
        print("  0x%07x  %-45s stride %s" % (j, caldump.area(j), "0x%x" % st if st else "-"))


def cmd_tables(argv):
    blk = calmap.load(argv[0])
    tok = int(argv[1], 16) if len(argv) > 1 else None
    for start, st, n, order in tables(blk, tok):
        seq = "squad order" if order == sorted(order) else "order %s" % order
        print("0x%07x stride 0x%-5x rows found %2d  %s" % (start, st, n, seq))


def cmd_club(argv):
    blks = [calmap.load(a) for a in argv[:1] + argv[2:]]
    tok = int(argv[1], 16)
    b = club_base(tok)
    ids = [ix(x) for x in blks]
    print("club 0x%08x at 0x%07x; count %s" % (tok, b, " -> ".join(str(x[b + 0x426]) for x in blks)))
    for k in range(44):
        cells = []
        for x in blks:
            if k < 40:
                s, i = struct.unpack_from("<II", x, b + 0x14C + 8 * k)
                nm = trworld.pname(x, s)[:16] if s < NP and i else ""
                cells.append("%5s %-7s %-16s u16 %3d" % (s if s != 0xFFFF else "-", i or "", nm,
                                                         struct.unpack_from("<H", x, b + 0x29A + 2 * k)[0]))
            else:
                cells.append("%30s u16 %3d" % ("", struct.unpack_from("<H", x, b + 0x29A + 2 * k)[0]))
        mark = "*" if len(set(cells)) > 1 else " "
        print("%s %2d  %s" % (mark, k, " | ".join(cells)))


def cmd_player(argv):
    blk = calmap.load(argv[0])
    pid = int(argv[1])
    s = ix(blk)[pid]
    o = PB + s * PS
    cl = blockmap.clubs(blk)
    print("player %d slot %d %s" % (pid, s, trworld.pname(blk, s)))
    print("  club      %s" % trworld.cname(cl, u32(blk, o + 0xFC)))
    print("  contract  %s" % dstr(u32(blk, o + 0x108)))
    w = u32(blk, o + 0x12C)
    print("  wage      %d (= %s yen)" % (w, format(w * WAGE_YEN, ",")))
    print("  prev/own  %s" % trworld.cname(cl, u32(blk, o + 0x130)))
    print("  +0x134    %s" % trworld.cname(cl, u32(blk, o + 0x134)))
    print("  joined    %s" % dstr(u32(blk, o + 0x138)))
    print("  loan end  %s" % dstr(u32(blk, o + 0x13C)))
    print("  +0x10C    %04x (low 6 bits %02x)" % (struct.unpack_from("<H", blk, o + 0x10C)[0],
                                                  blk[o + 0x10C] & 0x3F))
    print("  history   %s" % " ".join("%04x:%04x" % struct.unpack_from("<HH", blk, o + k) for k in range(0xC0, 0xFC, 4)))
    print("  +0x140..  %s" % blk[o + 0x140:o + 0x17C].hex())


def cmd_diff(argv):
    a, b = calmap.load(argv[0]), calmap.load(argv[1])
    cl = blockmap.clubs(b)
    tabs = tables(b) + tables(a)
    only = None
    if "--ids" in argv:
        only = set()
        ib = ix(b)
        for i in argv[argv.index("--ids") + 1].split(","):
            only.add(ib[int(i)])
    rs = caldump.merge(caldump.ranges(a, b), 4)
    for s, e in rs:
        if only is not None and PB <= s < PB + NP * PS and (s - PB) // PS not in only:
            continue
        print("0x%07x-0x%07x %4d  %-70s %s -> %s" % (s, e, e - s, label(s, b, tabs, cl)[:70],
                                                    a[s:e].hex()[:32], b[s:e].hex()[:32]))


def cmd_cmpdeal(argv):
    """Game deal (GPRE -> GPOST) vs written deal (WPRE -> WPOST): every byte
    that one of the two changed and whose result differs."""
    gp, gq, wp, wq = (calmap.load(a) for a in argv[:4])
    cl = blockmap.clubs(gq)
    tabs = tables(gq)
    offs = []
    for s, e in caldump.ranges(gp, gq) + caldump.ranges(wp, wq):
        offs.extend(range(s, e))
    bad = sorted(set(o for o in offs if gq[o] != wq[o] and not (0x1877070 <= o < 0x1877078)))
    runs = []
    for o in bad:
        if runs and o - runs[-1][1] <= 4:
            runs[-1][1] = o + 1
        else:
            runs.append([o, o + 1])
    for s, e in runs:
        gch = gp[s:e] != gq[s:e]
        wch = wp[s:e] != wq[s:e]
        who = "both" if gch and wch else ("game only" if gch else "write only")
        print("0x%07x-0x%07x %4d %-10s %-62s game %s write %s" % (
            s, e, e - s, who, label(s, gq, tabs, cl)[:62], gq[s:e].hex()[:24], wq[s:e].hex()[:24]))
    print("differing ranges: %d, bytes %d" % (len(runs), len(bad)))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    cmds = {"cmpdeal": cmd_cmpdeal, "rows": cmd_rows, "tables": cmd_tables, "club": cmd_club, "player": cmd_player, "diff": cmd_diff}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    cmds[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
