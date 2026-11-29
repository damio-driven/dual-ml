"""Results, league tables and per-match player data of the Master League
block (spike, stage 2: results and tables). Read-only.

Run from any folder (paths are explicit):
    python -I tools\\resmap.py table SRC COMP           stored table (club records) vs table
                                                        computed from the match detail records
    python -I tools\\resmap.py results SRC COMP [MD]    results per matchday (detail records)
    python -I tools\\resmap.py match SRC NUM            one detail record: header + player entries
    python -I tools\\resmap.py cmpres SRC_A SRC_B COMP  same results in both worlds? (paired by
                                                        club, not by match number)
    python -I tools\\resmap.py find COMP                live only: search the whole process for
                                                        copies of the stored table entries
                                                        (outside the block)
    python -I tools\\resmap.py ext COMP                 live only: the standings rows the screens
                                                        show (region outside the block) vs the
                                                        computed table and the club slots
    python -I tools\\resmap.py rankings N              live only: player rankings (goals,
                                                        assists...) stored outside the block,
                                                        first N rows of each
    python -I tools\\resmap.py diff A B [--out F]       matchday diff classified by category
SRC = dump (.bin / .bin.z) or "live". COMP = competition code (0x12 Serie A).

Layout (measured 29/11/2026, docs/re-notes.md "Esplorazione sincronizzazione -
risultati e classifiche"):
  club record (CLUB_BASE + index * CLUB_SIZE, index = token & 0x3FFF) holds
  three competition stat slots of 0x14 bytes at +0x2EC (league), +0x300
  (national cup), +0x314 (continental / other):
    +0x00 u16 competition (0xFFFF = none)   +0x02 u8 points   +0x03 u8 played
    +0x04 u8 won  +0x05 u8 drawn  +0x06 u8 lost  +0x07 u8 away wins
    +0x08 u32 goals for   +0x0C u32 goals against   +0x10 u32 away goals for
  detail record (calmap.detail): +0x07 flag 0x40 = played, +0x1C home goals,
  +0x1F away goals; player entries of 0x10 bytes from +0x24 (home, 17) and
  +0x134 (away, 17): u16 player position, u16 0, u32 player id, u8 goals,
  u8 assists, u8, u8 (always 0 so far), u32 bits: minutes (bits 0-6, 90),
  rating x10 (bits 7-13, 50-65), line-up slot (bits 14-20), 3 (bits 21+).
  pos 0xFFFF = empty.
  player record +0x10C: u32 >> 6 low bits = appearances counter (+1 per
  match played).
"""
import ctypes
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import caldump  # noqa: E402
from calmap import blockmap  # noqa: E402

CLUB_BASE = 0xADF4CC
CLUB_SIZE = 0x690
NCLUBS = 731
SLOTS = (0x2EC, 0x300, 0x314)
SLOT_SIZE = 0x14
PLAYER_BASE = 0x40
PLAYER_SIZE = 0x17C
NPLAYERS = 26475
ENTRY_HOME = 0x24
ENTRY_AWAY = 0x134
ENTRIES = 17


def club_off(tok):
    return CLUB_BASE + (tok & 0x3FFF) * CLUB_SIZE


def slot_of(blk, tok, comp):
    """Offset of the stat slot of club `tok` for competition `comp`, or None."""
    o = club_off(tok)
    for s in SLOTS:
        if struct.unpack_from("<H", blk, o + s)[0] == comp:
            return o + s
    return None


def read_slot(blk, off):
    comp, pts, pl, w, d, l, aw = struct.unpack_from("<HBBBBBB", blk, off)
    gf, ga, agf = struct.unpack_from("<III", blk, off + 8)
    return dict(comp=comp, pts=pts, pl=pl, w=w, d=d, l=l, aw=aw, gf=gf, ga=ga, agf=agf)


def pack_slot(s):
    return struct.pack("<HBBBBBBIII", s["comp"], s["pts"], s["pl"], s["w"], s["d"], s["l"],
                       s["aw"], s["gf"], s["ga"], s["agf"])


def league_matches(blk, comp):
    """(matchday index, matchday record, detail) for every match of comp."""
    out = []
    for i, m in enumerate(calmap.by_comp(blk).get(comp, [])):
        for r in m["recs"]:
            out.append((i, r, calmap.detail(blk, r["num"])))
    return out


def computed_table(blk, comp):
    """Stat slots computed from the played detail records of comp."""
    t = {}
    for _, r, d in league_matches(blk, comp):
        for tok in (r["home"], r["away"]):
            t.setdefault(tok, dict(comp=comp, pts=0, pl=0, w=0, d=0, l=0, aw=0, gf=0, ga=0, agf=0))
        if not d["played"]:
            continue
        h, a = t[r["home"]], t[r["away"]]
        hg, ag = d["hg"], d["ag"]
        h["pl"] += 1
        a["pl"] += 1
        h["gf"] += hg
        h["ga"] += ag
        a["gf"] += ag
        a["ga"] += hg
        a["agf"] += ag
        if hg > ag:
            h["w"] += 1
            h["pts"] += 3
            a["l"] += 1
        elif hg < ag:
            a["w"] += 1
            a["aw"] += 1
            a["pts"] += 3
            h["l"] += 1
        else:
            h["d"] += 1
            a["d"] += 1
            h["pts"] += 1
            a["pts"] += 1
    return t


def stored_table(blk, comp):
    t = {}
    for tok in computed_table(blk, comp):
        off = slot_of(blk, tok, comp)
        t[tok] = read_slot(blk, off) if off is not None else None
    return t


def sort_key(item):
    tok, s = item
    return (-s["pts"], -(s["gf"] - s["ga"]), -s["gf"])


def fmt(s):
    return "%2d pt  %2d gp  %2d-%2d-%2d  %2d:%2d  aw %d agf %d" % (
        s["pts"], s["pl"], s["w"], s["d"], s["l"], s["gf"], s["ga"], s["aw"], s["agf"])


def cmd_table(blk, comp):
    cl = blockmap.clubs(blk)
    comp_t = computed_table(blk, comp)
    st = stored_table(blk, comp)
    bad = 0
    print("%s %s  comp 0x%x  (stored = club records; computed = detail records)" % (
        cl[blockmap.user_club_token(blk)].name, blockmap.current_date(blk), comp))
    for pos, (tok, s) in enumerate(sorted(comp_t.items(), key=sort_key), 1):
        so = st[tok]
        same = so == s
        bad += not same
        print("%2d %-24s computed %s%s" % (pos, calmap.name(cl, tok), fmt(s),
                                           "" if same else "\n   %-24s STORED   %s" % (
                                               "", fmt(so) if so else "no slot")))
    print("stored == computed for %d of %d clubs" % (len(comp_t) - bad, len(comp_t)))


def cmd_results(blk, comp, md=None):
    calmap.cmd_results(blk, comp, md)


def entries(blk, num):
    o = calmap.DETAIL_BASE + num * calmap.DETAIL_SIZE
    out = []
    for side, start in (("H", ENTRY_HOME), ("A", ENTRY_AWAY)):
        for i in range(ENTRIES):
            e = o + start + i * 0x10
            pos, pad, pid, g, a, c1, c2, bits = struct.unpack_from("<HHIBBBBI", blk, e)
            if pos == 0xFFFF:
                continue
            out.append(dict(side=side, i=i, off=e, bits=bits, pos=pos, pid=pid, g=g, a=a, c1=c1, c2=c2,
                            minutes=bits & 0x7F, rating=(bits >> 7) & 0x7F, slot=(bits >> 14) & 0x7F))
    return out


def cmd_match(blk, num):
    cl = blockmap.clubs(blk)
    pl = blockmap.players(blk)
    d = calmap.detail(blk, num)
    print("#%d comp 0x%x rnd %d flags %02x %s %02dh  %s %d-%d %s  (+0x0C=%d)" % (
        num, d["comp"], d["rnd"], d["flags"], d["date"], d["hour"], calmap.name(cl, d["home"]),
        d["hg"], d["ag"], calmap.name(cl, d["away"]), d["x"]))
    for e in entries(blk, num):
        p = pl[e["pos"]] if e["pos"] < len(pl) else None
        print("  %s%2d +0x%03x pos %5d id %6d %-26s g %d a %d %d %d  min %d rating %d slot %d" % (
            e["side"], e["i"], e["off"] - calmap.DETAIL_BASE - num * calmap.DETAIL_SIZE,
            e["pos"], e["pid"], p.name if p else "?", e["g"], e["a"], e["c1"], e["c2"],
            e["minutes"], e["rating"], e["slot"]))


def pair_index(blk, comp):
    """{(md, home, away): detail} for comp."""
    return {(i, r["home"], r["away"]): d for i, r, d in league_matches(blk, comp)}


def cmd_cmpres(a, b, comp):
    cl = blockmap.clubs(a)
    ia, ib = pair_index(a, comp), pair_index(b, comp)
    same = diff = missing = 0
    for k, da in sorted(ia.items(), key=lambda t: (t[0][0], t[1]["num"])):
        db = ib.get(k)
        if db is None:
            missing += 1
            print("md %2d %s - %s: not in B" % (k[0], calmap.name(cl, k[1]), calmap.name(cl, k[2])))
            continue
        ra = (da["played"], da["hg"], da["ag"])
        rb = (db["played"], db["hg"], db["ag"])
        if ra == rb:
            same += 1
        else:
            diff += 1
            print("md %2d %-24s - %-24s A %s  B %s" % (
                k[0], calmap.name(cl, k[1]), calmap.name(cl, k[2]),
                "%d-%d" % ra[1:] if ra[0] else "-", "%d-%d" % rb[1:] if rb[0] else "-"))
    print("same %d, different %d, missing in B %d" % (same, diff, missing))
    ta, tb = stored_table(a, comp), stored_table(b, comp)
    nd = [t for t in ta if ta[t] != tb.get(t)]
    print("stored table slots different: %d%s" % (len(nd), (" (" + ", ".join(
        calmap.name(cl, t) for t in nd) + ")") if nd else ""))


def cmd_find(comp):
    """Search all writable memory of the game for each club's stored slot."""
    from dualml import process
    pid = process.find_pid()
    if not pid:
        raise SystemExit("game not running")
    with process.GameProcess(pid) as p:
        bases = [b for b in p.find_blocks()]
        blk = calmap.load("live")
        live_base = None
        for b in bases:
            if p.read(b + 0x1642A34, 8) == blk[0x1642A34:0x1642A3C]:
                live_base = b
        cl = blockmap.clubs(blk)
        st = stored_table(blk, comp)
        needles = {tok: pack_slot(s) for tok, s in st.items() if s and s["pl"]}
        if not needles:
            print("no played slots to search for")
            return
        print("block base 0x%x; searching %d slots" % (live_base or 0, len(needles)))
        hits = {}
        for base, size in p._writable_regions():
            if live_base and base <= live_base < base + size:
                continue
            off = 0
            while off < size:
                n = min(64 << 20, size - off)
                data = p.read(base + off, n)
                if data:
                    for tok, nd in needles.items():
                        i = data.find(nd)
                        while i != -1:
                            hits.setdefault(tok, []).append(base + off + i)
                            i = data.find(nd, i + 1)
                off += n
        for tok, addrs in hits.items():
            print("%-24s %s" % (calmap.name(cl, tok), " ".join("0x%x" % x for x in addrs[:8])))
        print("clubs found outside the block: %d of %d" % (len(hits), len(needles)))


# ---- standings rows outside the block --------------------------------------
# A private region of 0x3B0000 bytes outside the block (the same one that holds
# the user club id, see re-notes "Club utente") holds per-competition standings
# rows, sorted as shown on screen, ROW_SIZE bytes each:
#   +0x00 u32 club token     +0x04 u32 rank (1 + clubs with more points)
#   +0x08 u8 points
#   +0x09 24 bits: won (bits 0-5) | lost (6-11) | drawn (12-17) | away wins (18-23)
#   +0x0C 24 bits: goals for (bits 0-11) | goals against (12-23)
#   +0x0F u8 played          +0x10 u32 away goals for
EXT_REGION_SIZE = 0x3B0000
ROW_SIZE = 0x14


def unpack_row(r):
    tok, rank, pts = struct.unpack_from("<IIB", r)
    v = int.from_bytes(r[9:12], "little")
    g = int.from_bytes(r[12:15], "little")
    return dict(tok=tok, rank=rank, comp=None, pts=pts, w=v & 0x3F, l=(v >> 6) & 0x3F,
                d=(v >> 12) & 0x3F, aw=(v >> 18) & 0x3F, gf=g & 0xFFF, ga=(g >> 12) & 0xFFF,
                pl=r[15], agf=struct.unpack_from("<I", r, 16)[0])


def pack_row(tok, rank, s):
    v = s["w"] | (s["l"] << 6) | (s["d"] << 12) | (s["aw"] << 18)
    g = s["gf"] | (s["ga"] << 12)
    return (struct.pack("<IIB", tok, rank, s["pts"]) + v.to_bytes(3, "little") +
            g.to_bytes(3, "little") + bytes([s["pl"]]) + struct.pack("<I", s["agf"]))


def ext_rows_find(p, toks, block_bases=()):
    """Addresses of every run of len(toks) standings rows of these clubs
    outside the block. Regions of EXT_REGION_SIZE are searched first; the
    rest only if nothing is found there."""
    want = set(toks)
    n = len(toks)
    regs = [(b, s) for b, s in p._writable_regions()
            if not any(b <= x < b + s for x in block_bases)]
    found = []
    for pick in (lambda s: s == EXT_REGION_SIZE, lambda s: s != EXT_REGION_SIZE):
        for base, size in regs:
            if not pick(size):
                continue
            off = 0
            while off < size:
                ln = min(64 << 20, size - off)
                data = p.read(base + off, ln)
                if data:
                    tok0 = struct.pack("<I", next(iter(want)))
                    for t in want:
                        nd = struct.pack("<I", t)
                        i = data.find(nd)
                        while i != -1:
                            # candidate row k of a run: walk back to the run start
                            start = i
                            while start - ROW_SIZE >= 0 and struct.unpack_from(
                                    "<I", data, start - ROW_SIZE)[0] in want:
                                start -= ROW_SIZE
                            if start + n * ROW_SIZE <= len(data):
                                run = [struct.unpack_from("<I", data, start + k * ROW_SIZE)[0] for k in range(n)]
                                if set(run) == want and struct.unpack_from("<I", data, start + 4)[0] < 64:
                                    a = base + off + start
                                    if a not in found:
                                        found.append(a)
                            i = data.find(nd, i + 1)
                    del tok0
                off += ln
        if found:
            break
    return found


def ext_table(p, addr, n):
    data = p.read(addr, n * ROW_SIZE)
    return [unpack_row(data[k * ROW_SIZE:(k + 1) * ROW_SIZE]) for k in range(n)]


def ext_rows_for(table, order_hint=None):
    """Sorted rows (bytes) for a computed table {tok: slot}: points desc,
    goal difference desc, goals for desc, then order_hint (list of tokens)."""
    hint = {t: i for i, t in enumerate(order_hint or [])}
    items = sorted(table.items(), key=lambda kv: (-kv[1]["pts"], -(kv[1]["gf"] - kv[1]["ga"]),
                                                  -kv[1]["gf"], hint.get(kv[0], 99)))
    out = b""
    for tok, s in items:
        rank = 1 + sum(1 for x in table.values() if x["pts"] > s["pts"])
        out += pack_row(tok, rank, s)
    return out


def cmd_ext(comp):
    from dualml import process
    pid = process.find_pid()
    if not pid:
        raise SystemExit("game not running")
    blk = calmap.load("live")
    cl = blockmap.clubs(blk)
    ct = computed_table(blk, comp)
    st = stored_table(blk, comp)
    with process.GameProcess(pid) as p:
        addrs = ext_rows_find(p, list(ct), p.find_blocks())
        if not addrs:
            print("no standings rows found outside the block")
            return
        for a in addrs:
            rows = ext_table(p, a, len(ct))
            same = sum(1 for r in rows if all(r[k] == ct[r["tok"]][k] for k in
                                              ("pts", "pl", "w", "d", "l", "gf", "ga", "aw", "agf")))
            print("rows at 0x%x: %d of %d equal to the table computed from the detail records" % (
                a, same, len(rows)))
            for r in rows:
                c = ct[r["tok"]]
                s = st[r["tok"]]
                flag = "" if all(r[k] == c[k] for k in ("pts", "pl", "w", "d", "l", "gf", "ga")) else "  <> computed " + fmt(c)
                flag += "" if s is None or all(r[k] == s[k] for k in ("pts", "pl", "w", "d", "l", "gf", "ga")) else "  <> club slot " + fmt(s)
                print("  %2d %-24s %s%s" % (r["rank"], calmap.name(cl, r["tok"]), fmt(r), flag))


def cmd_rankings(maxrows=12):
    """Player rankings (goals / assists) stored outside the block: runs of
    0x14-byte rows u32 position, u32 player id, u32 club token, u32 rank,
    u32 count, in the EXT_REGION_SIZE region."""
    from dualml import process
    pid = process.find_pid()
    blk = calmap.load("live")
    pl = blockmap.players(blk)
    cl = blockmap.clubs(blk)
    with process.GameProcess(pid) as p:
        for base, size in p._writable_regions():
            if size != EXT_REGION_SIZE:
                continue
            d = p.read(base, size)

            def ok(o):
                pos, pid_, tok, rank, cnt = struct.unpack_from("<IIIII", d, o)
                return pos < len(pl) and pl[pos].player_id == pid_ and pid_ and tok in cl and 0 < rank < 1000 and cnt < 200

            o = 0
            while o + 0x14 <= len(d):
                if ok(o):
                    s = o
                    while s + 0x14 <= len(d) and ok(s):
                        s += 0x14
                    n = (s - o) // 0x14
                    if n >= 3:
                        print("run at 0x%x (region +0x%x), %d rows" % (base + o, o, n))
                        for k in range(min(n, maxrows)):
                            pos, pid_, tok, rank, cnt = struct.unpack_from("<IIIII", d, o + k * 0x14)
                            print("   %3d %-24s %-20s %d" % (rank, pl[pos].name, calmap.name(cl, tok), cnt))
                    o = s
                else:
                    o += 4


# ---- classified diff -------------------------------------------------------

def category(off):
    if PLAYER_BASE <= off < PLAYER_BASE + NPLAYERS * PLAYER_SIZE:
        return "player records +0x%03x" % ((off - PLAYER_BASE) % PLAYER_SIZE)
    if CLUB_BASE <= off < CLUB_BASE + NCLUBS * CLUB_SIZE:
        k = (off - CLUB_BASE) % CLUB_SIZE
        for s in SLOTS:
            if s <= k < s + SLOT_SIZE:
                return "club records: competition stat slot +0x%03x" % s
        if 0x154 <= k < 0x2EC:
            return "club records +0x154-0x2EB (squad/lineup lists?)"
        return "club records other +0x%03x" % k
    if calmap.DETAIL_BASE <= off < calmap.DETAIL_BASE + 5760 * calmap.DETAIL_SIZE:
        k = (off - calmap.DETAIL_BASE) % calmap.DETAIL_SIZE
        if k < 0x1C:
            return "detail records: header +0x%02x" % k
        if k < 0x20:
            return "detail records: score +0x1C-0x1F"
        return "detail records: player entries"
    if 0x0C13000 <= off < 0x0C36000:
        return "standings order lists"
    if 0x0C36000 <= off < 0x0CB7000:
        return "team sheets 0x0C36000-0x0CB7000 (AI lineups, manager names; inferred)"
    if 0x0CB7000 <= off < 0x0CB8000:
        return "user formation/tactics"
    if calmap.MD_BASE <= off < 0x0E9FF18:
        return "calendar array / draw pool"
    if 0x1642A30 <= off < 0x1642A40:
        return "date / user club"
    if 0x181ED00 <= off < 0x1821000:
        return "messages"
    if 0x1675000 <= off < 0x1880000:
        return "user-only tables 0x%04xxxx" % (off >> 16)
    return "other 0x%04xxxx" % (off >> 16)


def cmd_diff(a, b, outf=None):
    raw = caldump.ranges(a, b)
    per = {}
    for s, e in raw:
        for o in range(s, e):
            k = category(o)
            per[k] = per.get(k, 0) + 1
    lines = ["A: " + caldump.info(a), "B: " + caldump.info(b),
             "differing bytes %d in %d raw ranges" % (sum(e - s for s, e in raw), len(raw))]
    groups = {}
    for k, n in per.items():
        g = k.split(" +")[0] if k.startswith("player records") else k
        groups.setdefault(g, []).append((k, n))
    for g, items in sorted(groups.items(), key=lambda t: -sum(n for _, n in t[1])):
        lines.append("%8d  %s" % (sum(n for _, n in items), g))
        if g == "player records":
            lines.append("          fields: " + " ".join("%s:%d" % (k.split()[-1], n) for k, n in sorted(items)))
    # records touched
    nplayers = len({(s - PLAYER_BASE) // PLAYER_SIZE for s, e in raw
                    if PLAYER_BASE <= s < PLAYER_BASE + NPLAYERS * PLAYER_SIZE})
    nclubs = len({(s - CLUB_BASE) // CLUB_SIZE for s, e in raw if CLUB_BASE <= s < CLUB_BASE + NCLUBS * CLUB_SIZE})
    played = [n for n in range(5760) if calmap.detail(b, n)["played"] and not calmap.detail(a, n)["played"]]
    comps = {}
    for n in played:
        c = calmap.detail(b, n)["comp"]
        comps[c] = comps.get(c, 0) + 1
    lines.append("player records touched %d, club records touched %d" % (nplayers, nclubs))
    lines.append("matches newly played: %d %s" % (len(played), " ".join(
        "0x%x:%d" % kv for kv in sorted(comps.items()))))
    text = "\n".join(lines)
    print(text)
    if outf:
        with open(outf, "w", encoding="utf-8") as f:
            f.write(text + "\n")


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "table":
        cmd_table(calmap.load(argv[1]), calmap.parse_comp(argv[2]))
    elif cmd == "results":
        cmd_results(calmap.load(argv[1]), calmap.parse_comp(argv[2]), int(argv[3]) if len(argv) > 3 else None)
    elif cmd == "match":
        cmd_match(calmap.load(argv[1]), int(argv[2]))
    elif cmd == "cmpres":
        cmd_cmpres(calmap.load(argv[1]), calmap.load(argv[2]), calmap.parse_comp(argv[3]))
    elif cmd == "find":
        cmd_find(calmap.parse_comp(argv[1]))
    elif cmd == "ext":
        cmd_ext(calmap.parse_comp(argv[1]))
    elif cmd == "rankings":
        cmd_rankings(int(argv[1]))
    elif cmd == "diff":
        outf = argv[argv.index("--out") + 1] if "--out" in argv else None
        cmd_diff(calmap.load(argv[1]), calmap.load(argv[2]), outf)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
