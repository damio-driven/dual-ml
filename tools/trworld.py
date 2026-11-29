"""World comparison for the transplant / AI-transfer probes (spike, stage 3).

Read-only. Sources are block dumps (.bin / .bin.z) or "live".

    python -I tools\\trworld.py moves A B [--d0 DA DB]
        players whose club (+0xFC) differs between world A and world B; with
        --d0 also the club each had in the day-zero dumps DA / DB
    python -I tools\\trworld.py squad SRC TOKEN
        players of a club (record slot, id, name, contract end, joined, +0x134)
    python -I tools\\trworld.py player ID SRC [SRC...]
        whole player record (0x17C) side by side, field by field (u32 words
        and bytes that differ between the sources are marked)
    python -I tools\\trworld.py fields A B [--ids FILE]
        per-offset count of differing bytes in the player records of the
        players that changed club, vs those that did not
    python -I tools\\trworld.py find SRC HEX [--align 4]
        offsets of a byte pattern (hex string) in the block
    python -I tools\\trworld.py clubrec ID_OR_TOKEN SRC [SRC...]
        club record (0x690) side by side, u32 words that differ marked
    python -I tools\\trworld.py idrefs SRC ID [ID...]
        every aligned u32 in the block equal to a player id or to its record
        position, grouped by area (where else a player is referenced)

Player record (0x17C from 0x40): +0x00/+0x04 id, +0x08 name, +0xFC club
token, +0x108 contract end (u16 y, u8 m, u8 d), +0x134 arrival club,
+0x138 arrival date (see docs/re-notes.md).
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

PB = 0x40
PS = 0x17C
NP = 26475
CB = 0xADF4CC
CS = 0x690


def poff(slot):
    return PB + slot * PS


def pid(blk, slot):
    return struct.unpack_from("<I", blk, poff(slot))[0]


def pclub(blk, slot):
    return struct.unpack_from("<I", blk, poff(slot) + 0xFC)[0]


def pname(blk, slot):
    raw = blk[poff(slot) + 8:poff(slot) + 48]
    return raw.split(b"\0")[0].decode("utf-8", "replace")


def pdate(blk, off):
    y, m, d = struct.unpack_from("<HBB", blk, off)
    return "%02d/%02d/%04d" % (d, m, y) if 1990 < y < 2100 else "%04x%02x%02x" % (y, m, d)


def id_index(blk):
    out = {}
    for s in range(NP):
        i = pid(blk, s)
        if i:
            out[i] = s
    return out


def cname(cl, tok):
    if tok == 0xFFFFFFFF:
        return "-"
    c = cl.get(tok)
    return c.name if c else "0x%08x" % tok


def club_token(blk, arg):
    v = int(arg, 0)
    cl = blockmap.clubs(blk)
    if v in cl:
        return v
    for t, c in cl.items():
        if c.team_id == v:
            return t
    raise SystemExit("club not found: %s" % arg)


def cmd_moves(argv):
    a, b = calmap.load(argv[0]), calmap.load(argv[1])
    d0 = None
    if "--d0" in argv:
        k = argv.index("--d0")
        d0 = (calmap.load(argv[k + 1]), calmap.load(argv[k + 2]))
    cl = blockmap.clubs(a)
    ia, ib = id_index(a), id_index(b)
    i0a = id_index(d0[0]) if d0 else {}
    i0b = id_index(d0[1]) if d0 else {}
    n = 0
    print("id       slotA slotB  name                      | club A                    | club B                    | d0 A / d0 B")
    for i, sa in sorted(ia.items(), key=lambda t: t[1]):
        sb = ib.get(i)
        if sb is None:
            continue
        ca, cb = pclub(a, sa), pclub(b, sb)
        if ca == cb:
            continue
        n += 1
        extra = ""
        if d0:
            x, y = i0a.get(i), i0b.get(i)
            extra = "%s / %s" % (cname(cl, pclub(d0[0], x)) if x is not None else "?",
                                 cname(cl, pclub(d0[1], y)) if y is not None else "?")
        print("%-8d %5d %5d  %-25s | %-25s | %-25s | %s" % (i, sa, sb, pname(a, sa)[:25], cname(cl, ca)[:25],
                                                            cname(cl, cb)[:25], extra))
    print("players with a different club: %d" % n)
    print("ids only in A: %d, only in B: %d" % (len(set(ia) - set(ib)), len(set(ib) - set(ia))))
    same_slot = sum(1 for i, s in ia.items() if ib.get(i) == s)
    print("ids at the same record slot in both: %d of %d" % (same_slot, len(ia)))


def cmd_squad(argv):
    blk = calmap.load(argv[0])
    tok = club_token(blk, argv[1])
    cl = blockmap.clubs(blk)
    n = 0
    for s in range(NP):
        if pclub(blk, s) == tok:
            o = poff(s)
            n += 1
            print("%5d %-8d %-25s end %s joined %s from %s" % (
                s, pid(blk, s), pname(blk, s)[:25], pdate(blk, o + 0x108), pdate(blk, o + 0x138),
                cname(cl, struct.unpack_from("<I", blk, o + 0x134)[0])))
    print("%s: %d players" % (cname(cl, tok), n))


def cmd_player(argv):
    want = int(argv[0])
    srcs = argv[1:]
    blks = [calmap.load(s) for s in srcs]
    recs = []
    for blk in blks:
        s = id_index(blk).get(want)
        recs.append(blk[poff(s):poff(s) + PS] if s is not None else None)
    cl = blockmap.clubs(blks[0])
    print("player %d: %s" % (want, " | ".join(
        "%s slot %s" % (os.path.basename(p), "-" if r is None else (id_index(b)[want]))
        for p, r, b in zip(srcs, recs, blks))))
    for o in range(0, PS, 4):
        ws = [struct.unpack_from("<I", r, o)[0] if r is not None and o + 4 <= len(r) else None for r in recs]
        mark = "*" if len(set(ws)) > 1 else " "
        note = ""
        if o in (0xFC, 0x134):
            note = "  " + " | ".join(cname(cl, w) if w is not None else "-" for w in ws)
        if o in (0x108, 0x138):
            note = "  " + " | ".join(pdate(r, o) if r is not None else "-" for r in recs)
        if mark == "*" or note:
            print("%s +0x%03x  %s%s" % (mark, o, "  ".join("%08x" % w if w is not None else "--------" for w in ws), note))


def cmd_fields(argv):
    a, b = calmap.load(argv[0]), calmap.load(argv[1])
    ia, ib = id_index(a), id_index(b)
    moved = {}
    stay = {}
    nm = ns = 0
    for i, sa in ia.items():
        sb = ib.get(i)
        if sb is None:
            continue
        ra = a[poff(sa):poff(sa) + PS]
        rb = b[poff(sb):poff(sb) + PS]
        tgt = moved if pclub(a, sa) != pclub(b, sb) else stay
        if tgt is moved:
            nm += 1
        else:
            ns += 1
        for k in range(PS):
            if ra[k] != rb[k]:
                tgt[k] = tgt.get(k, 0) + 1
    print("players that changed club: %d; others: %d" % (nm, ns))
    print("offset  moved(%%)   others(%%)")
    for k in sorted(set(moved) | set(stay)):
        pm = 100.0 * moved.get(k, 0) / max(nm, 1)
        po = 100.0 * stay.get(k, 0) / max(ns, 1)
        if pm >= 5 or po >= 5:
            print("+0x%03x  %6.1f  %6.1f" % (k, pm, po))


def cmd_find(argv):
    blk = calmap.load(argv[0])
    pat = bytes.fromhex(argv[1])
    al = int(argv[argv.index("--align") + 1]) if "--align" in argv else 1
    i = blk.find(pat)
    n = 0
    while i >= 0 and n < 500:
        if i % al == 0:
            print("0x%07x  %s" % (i, caldump.area(i)))
            n += 1
        i = blk.find(pat, i + 1)


def cmd_clubrec(argv):
    srcs = argv[1:]
    blks = [calmap.load(s) for s in srcs]
    tok = club_token(blks[0], argv[0])
    base = CB + (tok & 0x3FFF) * CS
    print("club 0x%08x at 0x%07x" % (tok, base))
    for o in range(0, CS, 4):
        ws = [struct.unpack_from("<I", b, base + o)[0] for b in blks]
        if len(set(ws)) > 1:
            print("* +0x%03x  %s" % (o, "  ".join("%08x" % w for w in ws)))


def cmd_idrefs(argv):
    blk = calmap.load(argv[0])
    ix = id_index(blk)
    for a in argv[1:]:
        i = int(a)
        s = ix.get(i)
        print("player %d slot %s" % (i, s))
        for val, what in ((i, "id"), (s, "slot")):
            if val is None:
                continue
            pat = struct.pack("<I", val)
            j = blk.find(pat)
            hits = []
            while j >= 0:
                if j % 4 == 0 and not (poff(s) <= j < poff(s) + PS):
                    hits.append(j)
                j = blk.find(pat, j + 1)
            if what == "slot" and len(hits) > 60:
                print("  slot value %d: %d aligned hits (too common, not listed)" % (val, len(hits)))
                continue
            for h in hits:
                print("  %-4s 0x%07x  %s" % (what, h, caldump.area(h)))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv:
        print(__doc__)
        return 2
    cmds = {"moves": cmd_moves, "squad": cmd_squad, "player": cmd_player, "fields": cmd_fields,
            "find": cmd_find, "clubrec": cmd_clubrec, "idrefs": cmd_idrefs}
    f = cmds.get(argv[0])
    if not f:
        print(__doc__)
        return 2
    f(argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
