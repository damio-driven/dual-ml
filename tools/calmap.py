"""Calendar tables of the Master League block (spike, stage 1: calendars).

Read-only. Decodes the fixture tables of all leagues and cups from a block
dump (.bin, or .bin.z = zlib) or from the running game ("live").

Run from any folder (paths are explicit):
    python -I tools\\calmap.py tables SRC                 list competitions
    python -I tools\\calmap.py show SRC COMP [MD]         fixtures of a competition
    python -I tools\\calmap.py cmp SRC_A SRC_B [COMP...]  compare two worlds
    python -I tools\\calmap.py club SRC TOKEN             fixtures of one club
SRC   = dump file, or "live"
COMP  = competition code, hex (0x12) or decimal

Layout (measured 29/11/2026, see docs/re-notes.md "Esplorazione
sincronizzazione - calendari"):
  matchday array from MD_BASE, MD_SIZE bytes each:
    +0x000 u32  competition code
    +0x004 16 x match record (REC_SIZE)
    +0x204 u32  trailer: low byte = matches in this matchday,
                top byte >> 2 = round index (league: matchday 0-37;
                cups: 46, 47, ...)
  match record (0x20):
    +0x00 u32 home club token   +0x04 u32 away club token
    +0x08 u16 match number      +0x0A u16 0xFFFF
    +0x0C u16 competition       +0x0E u16 (slot << 6) | matchday
    +0x10 4 x u32               leagues: always 0x07F7FFFF; cups: links
                                (u16 comp, u16 slot/round) to other rounds
  per-match detail records from DETAIL_BASE, DETAIL_SIZE bytes, index =
  match number: date, kick-off hour, home, away, played flag, goals (see
  detail()). Results live here, not in the matchday array.
"""
import os
import struct
import sys
import zlib

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP not in sys.path:
    sys.path.insert(0, APP)

from dualml import blockmap  # noqa: E402

MD_BASE = 0xD65F74
MD_SIZE = 0x208
REC_SIZE = 0x20
RECS = 16
EMPTY_TOKEN = 0xFFFFFFFF


def load(src: str) -> bytes:
    """A whole block from a dump file (.bin or zlib .bin.z) or 'live'."""
    if src == "live":
        from dualml import process
        pid = process.find_pid()
        if not pid:
            raise SystemExit("game not running")
        with process.GameProcess(pid) as p:
            out = []
            for base in p.find_blocks():
                blk = p.read_block(base)
                if blk is not None and blockmap.is_consistent(blk):
                    out.append(blk)
        if len(out) != 1:
            raise SystemExit("loaded Master League blocks: %d" % len(out))
        return out[0]
    data = open(src, "rb").read()
    if src.endswith(".z"):
        data = zlib.decompress(data)
    if len(data) != blockmap.SIZE:
        raise SystemExit("%s: %d bytes, not a block" % (src, len(data)))
    return data


def parse_comp(s: str) -> int:
    return int(s, 16) if s.lower().startswith("0x") else int(s)


def record(blk: bytes, off: int):
    home, away, num, ff, comp, slotmd = struct.unpack_from("<IIHHHH", blk, off)
    tail = blk[off + 0x10:off + 0x20]
    return dict(off=off, home=home, away=away, num=num, ff=ff, comp=comp,
                slot=slotmd >> 6, md=slotmd & 0x3F, tail=tail)


def matchdays(blk: bytes):
    """Every matchday of the array, in order: dict(off, comp, count, mdidx,
    trailer, recs) where recs holds only the non-empty records."""
    out = []
    off = MD_BASE
    while off + MD_SIZE <= len(blk):
        comp = struct.unpack_from("<I", blk, off)[0]
        if comp == 0 or comp >= 0xFFFF:
            break
        trailer = struct.unpack_from("<I", blk, off + 0x204)[0]
        recs = []
        for i in range(RECS):
            r = record(blk, off + 4 + i * REC_SIZE)
            if r["home"] != EMPTY_TOKEN or r["away"] != EMPTY_TOKEN:
                recs.append(r)
        out.append(dict(off=off, comp=comp, count=trailer & 0xFF,
                        mdidx=(trailer >> 24) >> 2, trailer=trailer, recs=recs))
        off += MD_SIZE
    return out


def by_comp(blk: bytes):
    comps = {}
    for md in matchdays(blk):
        comps.setdefault(md["comp"], []).append(md)
    return comps


def extra_records(blk: bytes, lo: int = 0xDB0000, hi: int = 0xDD0000):
    """Match-shaped records outside the matchday array (cup draws etc.)."""
    cl = blockmap.clubs(blk)
    end = MD_BASE + len(matchdays(blk)) * MD_SIZE
    out = []
    for off in range(max(lo, end), hi - REC_SIZE, 4):
        if blk[off + 10:off + 12] == b"\xff\xff":
            h, a = struct.unpack_from("<II", blk, off)
            if h in cl and a in cl:
                out.append(record(blk, off))
    return out


def name(cl, tok):
    if tok == EMPTY_TOKEN:
        return "-"
    c = cl.get(tok)
    return c.name if c else "?%08x" % tok


def cmd_tables(blk):
    cl = blockmap.clubs(blk)
    user = blockmap.user_club_token(blk)
    print("user club:", name(cl, user), "date:", blockmap.current_date(blk))
    for comp, mds in by_comp(blk).items():
        n = sum(len(m["recs"]) for m in mds)
        teams = {t for m in mds for r in m["recs"] for t in (r["home"], r["away"])}
        first = mds[0]["recs"][0] if mds[0]["recs"] else None
        print("comp 0x%04x  off 0x%07x  matchdays %2d  matches %4d  clubs %3d  numbers %s  first %s%s" % (
            comp, mds[0]["off"], len(mds), n, len(teams),
            ("%d-%d" % (min(r["num"] for m in mds for r in m["recs"]),
                        max(r["num"] for m in mds for r in m["recs"]))) if n else "-",
            ("%s - %s" % (name(cl, first["home"]), name(cl, first["away"]))) if first else "-",
            "  <- user" if user in teams else ""))
    ex = extra_records(blk)
    if ex:
        print("records outside the matchday array:")
        for r in ex:
            print("  0x%07x comp 0x%04x num %d md %d slot %d  %s - %s  tail %s" % (
                r["off"], r["comp"], r["num"], r["md"], r["slot"],
                name(cl, r["home"]), name(cl, r["away"]), r["tail"].hex()))


def cmd_show(blk, comp, md=None):
    cl = blockmap.clubs(blk)
    mds = by_comp(blk).get(comp, [])
    for i, m in enumerate(mds):
        if md is not None and i != md:
            continue
        print("md %2d  off 0x%07x  trailer %08x (count %d, idx %d)" % (
            i, m["off"], m["trailer"], m["count"], m["mdidx"]))
        for r in m["recs"]:
            print("   #%-5d slot %2d md %2d  %-28s - %-28s %s" % (
                r["num"], r["slot"], r["md"], name(cl, r["home"]), name(cl, r["away"]),
                "" if r["tail"] == b"\xff\xff\xf7\x07" * 4 else r["tail"].hex()))


def pairs(m):
    return [(r["home"], r["away"]) for r in m["recs"]]


def cmd_cmp(a, b, comps=None):
    cl = blockmap.clubs(a)
    ca, cb = by_comp(a), by_comp(b)
    for comp in sorted(set(ca) | set(cb)):
        if comps and comp not in comps:
            continue
        ma, mb = ca.get(comp, []), cb.get(comp, [])
        if [pairs(m) for m in ma] == [pairs(m) for m in mb] and \
                a[ma[0]["off"]:ma[-1]["off"] + MD_SIZE] == b[mb[0]["off"]:mb[-1]["off"] + MD_SIZE]:
            print("comp 0x%04x: identical (%d matchdays)" % (comp, len(ma)))
            continue
        print("comp 0x%04x: DIFFERENT" % comp)
        same_md = same_set = flipped = 0
        set_b = {frozenset(map(frozenset, pairs(m))): i for i, m in enumerate(mb)}
        for i, (x, y) in enumerate(zip(ma, mb)):
            px, py = pairs(x), pairs(y)
            ux = {frozenset(p) for p in px}
            uy = {frozenset(p) for p in py}
            j = set_b.get(frozenset(ux))
            note = []
            if px == py:
                same_md += 1
                note.append("identical")
            elif ux == uy:
                same_set += 1
                ha = set(px) == set(py)
                note.append("same pairings, %s, %s" % (
                    "same order" if [frozenset(p) for p in px] == [frozenset(p) for p in py] else "other order",
                    "same home/away" if ha else "home/away differ"))
            else:
                note.append("other pairings")
                if j is not None:
                    note.append("= B md %d" % j)
            print("  md %2d: %s" % (i, "; ".join(note)))
        print("  summary: identical %d, same set %d, of %d" % (same_md, same_set, min(len(ma), len(mb))))


def cmd_club(blk, tok):
    cl = blockmap.clubs(blk)
    for comp, mds in by_comp(blk).items():
        for i, m in enumerate(mds):
            for k, r in enumerate(m["recs"]):
                if tok in (r["home"], r["away"]):
                    print("comp 0x%04x md %2d pos %2d #%-5d %s - %s" % (
                        comp, i, k, r["num"], name(cl, r["home"]), name(cl, r["away"])))


DETAIL_BASE = 0xE9FF18   # per-match detail records, indexed by match number
DETAIL_SIZE = 0x254


def detail(blk: bytes, num: int):
    """Detail record of match `num`: +0 u32 number, +4 u16 competition,
    +6 u8 round index, +7 flags (0x40 = played), +8 date, +0x0C u32 (0/1,
    meaning unknown), +0x10 u32 kick-off hour, +0x14 home, +0x18 away,
    +0x1C u8 home goals, +0x1F u8 away goals, then event entries."""
    o = DETAIL_BASE + num * DETAIL_SIZE
    n, comp, rnd, flags = struct.unpack_from("<IHBB", blk, o)
    y, mo, d = struct.unpack_from("<HBB", blk, o + 8)
    x, hour, home, away = struct.unpack_from("<IIII", blk, o + 0x0C)
    return dict(num=n, comp=comp, rnd=rnd, flags=flags, date="%02d/%02d/%04d" % (d, mo, y),
                x=x, hour=hour, home=home, away=away,
                hg=blk[o + 0x1C], ag=blk[o + 0x1F], played=bool(flags & 0x40))


def cmd_results(blk, comp, upto=None):
    cl = blockmap.clubs(blk)
    for i, m in enumerate(by_comp(blk).get(comp, [])):
        if upto is not None and i > upto:
            break
        for r in m["recs"]:
            d = detail(blk, r["num"])
            same = (d["home"], d["away"]) == (r["home"], r["away"])
            print("md %2d #%-5d %s %02dh  %-24s %s  %-24s%s" % (
                i, r["num"], d["date"], d["hour"], name(cl, r["home"]),
                ("%d-%d" % (d["hg"], d["ag"])) if d["played"] else " - ",
                name(cl, r["away"]), "" if same else "  [detail: %s - %s]" % (
                    name(cl, d["home"]), name(cl, d["away"]))))


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "tables":
        cmd_tables(load(argv[1]))
    elif cmd == "show":
        cmd_show(load(argv[1]), parse_comp(argv[2]), int(argv[3]) if len(argv) > 3 else None)
    elif cmd == "cmp":
        cmd_cmp(load(argv[1]), load(argv[2]), [parse_comp(c) for c in argv[3:]] or None)
    elif cmd == "results":
        cmd_results(load(argv[1]), parse_comp(argv[2]), int(argv[3]) if len(argv) > 3 else None)
    elif cmd == "club":
        cmd_club(load(argv[1]), parse_comp(argv[2]))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
