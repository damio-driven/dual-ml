"""Cup draws and calendars through a season (spike, stage 6a). Probe tool,
read-only (works on dumps written by sealog.py).

    python -I tools\\seacal.py slots SRC
        every matchday slot of the whole array + draw pool (0x0D65F74 ..
        0x0E9FF18, 0x208 each, comp 0xFFFF = free slot): competition, round
        index, filled records, match numbers, first pairing
    python -I tools\\seacal.py draws DIR [--from SEQ] [--to SEQ]
        walk the sealog dumps of DIR in sequence order and print every change
        of the matchday slots (a slot taken by a competition, records filled
        or re-paired = a draw; records emptied = a reset) and every change of
        home/away/date/competition in the per-match detail records (results
        and played flags are ignored), dated by the game date of the first
        dump that shows it
    python -I tools\\seacal.py rounds DIR [--out FILE]
        one line per (competition, round): date the pairings first appeared,
        play dates (from the detail records), date the round was completed,
        and the date the previous round of the same competition was completed
    python -I tools\\seacal.py summary SRC
        one line per competition of the array + pool: first slot, matchdays,
        filled matches, match numbers, first pairing
    python -I tools\\seacal.py agenda SRC
        the user agenda at 0x182157C: 12 month blocks (August first) of 16
        entries of 0x20 bytes: u32 kind, date, u32 match number, u32
        competition, u32 round, u32 2/3, u32 opponent token, u32 extra
    python -I tools\\seacal.py comps SRC
        guess the country of every competition from the clubs in it (the
        league most of its clubs play in)

SRC = dump file or "live". Layout: docs/re-notes.md "Esplorazione
sincronizzazione - calendari" and "- coppe e cambio stagione".
"""
import datetime
import os
import struct
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
from calmap import blockmap  # noqa: E402

SLOT_LO = calmap.MD_BASE
SLOT_HI = 0x0E63DF4   # end of the draw pool (after it: other data)
NDETAIL = (0x1600000 - calmap.DETAIL_BASE) // calmap.DETAIL_SIZE
EMPTY = 0xFFFFFFFF

# names: leagues/cups measured at day zero (stage 1); the rest inferred from clubs
NAMES = {
    0x11: "Premier League", 0x12: "Serie A", 0x13: "LaLiga", 0x14: "Ligue 1", 0x15: "Eredivisie",
    0x16: "Liga Portugal", 0x32: "Bundesliga", 0x4F: "EFL Championship", 0x50: "LaLiga 2",
    0x51: "Ligue 2", 0x52: "Serie B", 0x73: "Pro League (BEL)", 0x74: "Premier Liga (RUS)",
    0x75: "Super League (GRE)", 0x76: "Super Lig (TUR)", 0x86: "Premiership (SCO)", 0x93: "Superliga (DEN)",
    0x17: "FA Cup (ENG)", 0x18: "Coppa Italia", 0x19: "Copa del Rey", 0x1A: "Coupe de France",
    0x1B: "KNVB Beker", 0x1C: "Taca de Portugal", 0x35: "DFB-Pokal", 0x7A: "Beker (BEL)",
    0x7B: "Cup (RUS)", 0x7C: "Cup (GRE)", 0x7D: "Cup (TUR)", 0x89: "Cup (SCO)", 0x8E: "Cup (DEN)",
    0x07: "UEFA Super Cup", 0x69: "Pre-season Cup group 1", 0x6B: "Pre-season Cup group 2",
    0x403: "Champions League league phase", 0x405: "Europa League league phase",
    0x404: "Conference League league phase (inferred)",
}


def cname(c):
    if c in NAMES:
        return NAMES[c]
    if c & 0x3FF == 2:
        return "UEFA qualifier tie %d (0x%x)" % (c >> 10, c)
    if 0x56 <= c <= 0x82:
        return "supercup 0x%x" % c
    return "comp 0x%x" % c


def load(p):
    return calmap.load(p)


def slots(blk):
    """{offset: (comp, trailer, tuple of (home, away, num, slotmd))} for every
    slot that is not free."""
    out = {}
    for off in range(SLOT_LO, SLOT_HI - calmap.MD_SIZE + 1, calmap.MD_SIZE):
        comp, = struct.unpack_from("<I", blk, off)
        if comp in (0, 0xFFFF):
            continue
        tr, = struct.unpack_from("<I", blk, off + 0x204)
        recs = []
        for k in range(calmap.RECS):
            h, a, num, ff, c2, smd = struct.unpack_from("<IIHHHH", blk, off + 4 + k * calmap.REC_SIZE)
            if h != EMPTY or a != EMPTY:
                recs.append((h, a, num, smd))
        out[off] = (comp, tr, tuple(recs))
    return out


def details(blk):
    """{num: (comp, rnd, date, home, away, played)} of every valid detail record."""
    out = {}
    base = calmap.DETAIL_BASE
    for n in range(NDETAIL):
        o = base + n * calmap.DETAIL_SIZE
        num, comp, rnd, flags = struct.unpack_from("<IHBB", blk, o)
        if num != n:
            continue
        y, m, d = struct.unpack_from("<HBB", blk, o + 8)
        home, away = struct.unpack_from("<II", blk, o + 0x14)
        out[n] = (comp, rnd, (y, m, d), home, away, bool(flags & 0x40), blk[o + 0x1C], blk[o + 0x1F])
    return out


def dumps_of(d, lo=None, hi=None):
    sys.path.insert(0, TOOLS)
    import sealog
    es = sealog.read_index(d)
    return [e for e in es if (lo is None or e["seq"] >= lo) and (hi is None or e["seq"] <= hi)]


def fmt_date(t):
    return "%04d-%02d-%02d" % t


def cmd_slots(blk):
    cl = blockmap.clubs(blk)
    for off, (comp, tr, recs) in sorted(slots(blk).items()):
        nums = [r[2] for r in recs]
        first = ("%s - %s" % (calmap.name(cl, recs[0][0]), calmap.name(cl, recs[0][1]))) if recs else "-"
        print("0x%07x comp 0x%04x %-34s idx %2d cnt %2d filled %2d nums %s  %s" % (
            off, comp, cname(comp), (tr >> 24) >> 2, tr & 0xFF, len(recs),
            ("%d-%d" % (min(nums), max(nums))) if nums else "-", first))


def cmd_draws(d, lo, hi):
    es = dumps_of(d, lo, hi)
    prev_s = prev_d = None
    cl = None
    for e in es:
        if e["kind"] not in ("t", "s", "m"):
            continue
        blk = load(e["path"])
        if cl is None:
            cl = blockmap.clubs(blk)
        s, dt = slots(blk), details(blk)
        if prev_s is not None:
            lines = []
            for off in sorted(set(s) | set(prev_s)):
                a, b = prev_s.get(off), s.get(off)
                if a == b:
                    continue
                if a is None:
                    lines.append("  slot 0x%07x NEW comp 0x%x %s idx %d filled %d" % (
                        off, b[0], cname(b[0]), (b[1] >> 24) >> 2, len(b[2])))
                elif b is None:
                    lines.append("  slot 0x%07x FREED (was comp 0x%x %s idx %d)" % (off, a[0], cname(a[0]), (a[1] >> 24) >> 2))
                else:
                    pa = [(r[0], r[1]) for r in a[2]]
                    pb = [(r[0], r[1]) for r in b[2]]
                    what = []
                    if a[0] != b[0]:
                        what.append("comp 0x%x -> 0x%x" % (a[0], b[0]))
                    if a[1] != b[1]:
                        what.append("trailer %08x -> %08x" % (a[1], b[1]))
                    if pa != pb:
                        what.append("pairings %d -> %d filled%s" % (
                            len(pa), len(pb), "" if not pa or not pb else (" (%d changed)" % sum(1 for x, y in zip(pa, pb) if x != y))))
                    if not what:
                        what.append("other record bytes")
                    lines.append("  slot 0x%07x comp 0x%x %s idx %d: %s" % (
                        off, b[0], cname(b[0]), (b[1] >> 24) >> 2, "; ".join(what)))
            ch = {}
            for n in set(dt) | set(prev_d):
                a, b = prev_d.get(n), dt.get(n)
                if a is None or b is None:
                    k = (b or a)[0]
                    ch.setdefault((k, "record appeared" if a is None else "record vanished"), []).append(n)
                    continue
                if a[:5] != b[:5]:
                    if a[3:5] != b[3:5]:
                        why = "teams set" if a[3] == EMPTY else ("teams cleared" if b[3] == EMPTY else "teams changed")
                    elif a[2] != b[2]:
                        why = "date changed"
                    else:
                        why = "comp/round changed"
                    ch.setdefault((b[0], why), []).append(n)
                elif a[5] and not b[5]:
                    ch.setdefault((b[0], "played flag cleared"), []).append(n)
            for (k, why), ns in sorted(ch.items()):
                ns.sort()
                dates = sorted({fmt_date(dt[n][2]) for n in ns if n in dt})
                lines.append("  detail comp 0x%x %s: %s, %d records #%d-#%d, play dates %s" % (
                    k, cname(k), why, len(ns), ns[0], ns[-1],
                    (dates[0] + ".." + dates[-1]) if len(dates) > 2 else ",".join(dates)))
            if lines:
                print("%s seq %d (%s)" % (e["date"], e["seq"], e["kind"]))
                print("\n".join(lines))
        prev_s, prev_d = s, dt


def cmd_rounds(d, outf):
    es = [e for e in dumps_of(d) if e["kind"] in ("t", "s", "m")]
    first_seen = {}   # (comp, idx, season) -> (date, nums)
    done = {}         # (comp, idx, season) -> date all played
    plays = {}
    season = 0
    prev_date = None
    last = None
    for e in es:
        if prev_date and e["date"] < prev_date:
            pass
        prev_date = e["date"]
        blk = load(e["path"])
        s, dt = slots(blk), details(blk)
        for off, (comp, tr, recs) in s.items():
            if not recs:
                continue
            idx = (tr >> 24) >> 2
            nums = tuple(r[2] for r in recs)
            pairs = tuple((r[0], r[1]) for r in recs)
            key = (comp, idx, off)
            if key not in first_seen or first_seen[key][2] != pairs:
                if key in first_seen and first_seen[key][2] != pairs:
                    # re-drawn: keep history
                    first_seen.setdefault(("hist",) + key, []).append(first_seen[key])
                first_seen[key] = (e["date"], nums, pairs)
                done.pop(key, None)
            pd = sorted({fmt_date(dt[n][2]) for n in nums if n in dt})
            plays[key] = pd
            if key not in done and nums and all(n in dt and dt[n][5] for n in nums):
                done[key] = e["date"]
        last = blk
    rows = []
    for key, v in first_seen.items():
        if key[0] == "hist":
            continue
        comp, idx, off = key
        rows.append((comp, idx, off, v[0], plays.get(key, []), done.get(key, "-"), len(v[1])))
    rows.sort()
    lines = []
    prev = {}
    for comp, idx, off, seen, pd, dn, n in rows:
        before = prev.get(comp, "-")
        lines.append("comp 0x%04x %-32s idx %2d slot 0x%07x matches %2d  drawn/seen %s  play %s  done %s  prev-round done %s" % (
            comp, cname(comp), idx, off, n, seen, (pd[0] + ".." + pd[-1]) if len(pd) > 1 else (pd[0] if pd else "-"), dn, before))
        prev[comp] = dn
    text = "\n".join(lines)
    if outf:
        with open(outf, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)


def cmd_comps(blk):
    cl = blockmap.clubs(blk)
    league_of = {}
    for off, (comp, tr, recs) in slots(blk).items():
        if comp in (0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x32, 0x4F, 0x50, 0x51, 0x52, 0x73, 0x74, 0x75, 0x76, 0x86, 0x93):
            for r in recs:
                league_of[r[0]] = comp
                league_of[r[1]] = comp
    seen = {}
    for off, (comp, tr, recs) in slots(blk).items():
        for r in recs:
            for t in r[:2]:
                seen.setdefault(comp, {}).setdefault(league_of.get(t, 0), 0)
                seen[comp][league_of.get(t, 0)] += 1
    for comp, d in sorted(seen.items()):
        top = sorted(d.items(), key=lambda kv: -kv[1])[:3]
        print("comp 0x%04x %-34s leagues: %s" % (comp, cname(comp), ", ".join(
            "%s x%d" % (cname(k) if k else "none", v) for k, v in top)))


def cmd_summary(blk):
    cl = blockmap.clubs(blk)
    agg = {}
    for off, (comp, tr, recs) in sorted(slots(blk).items()):
        a = agg.setdefault(comp, dict(off=off, n=0, nums=[], first=None, filled=0))
        a["n"] += 1
        a["nums"] += [r[2] for r in recs]
        a["filled"] += len(recs)
        if a["first"] is None and recs:
            a["first"] = "%s - %s" % (calmap.name(cl, recs[0][0]), calmap.name(cl, recs[0][1]))
    print("date", blockmap.current_date(blk))
    for c, a in agg.items():
        print("0x%04x %-34s off 0x%07x matchdays %2d matches %4d numbers %-11s first %s" % (
            c, cname(c)[:34], a["off"], a["n"], a["filled"],
            ("%d-%d" % (min(a["nums"]), max(a["nums"]))) if a["nums"] else "-", a["first"]))


AGENDA = 0x182157C  # 12 month blocks x 16 entries x 0x20, August first


def agenda(blk):
    out = []
    for i in range(12 * 16):
        o = AGENDA + i * 0x20
        kind, = struct.unpack_from("<I", blk, o)
        y, m, dd = struct.unpack_from("<HBB", blk, o + 4)
        num, comp, rnd, c, opp, extra = struct.unpack_from("<IIIIII", blk, o + 8)
        if kind == 0 and y == 0xFFFF:
            continue
        out.append(dict(i=i, off=o, kind=kind, date=(y, m, dd), num=num, comp=comp, rnd=rnd, c=c, opp=opp, extra=extra))
    return out


def cmd_agenda(blk):
    cl = blockmap.clubs(blk)
    for e in agenda(blk):
        print("[%3d] 0x%07x kind 0x%02x %s match %-5s comp 0x%-4x round %-3d c %d opp %-24s extra 0x%x" % (
            e["i"], e["off"], e["kind"], fmt_date(e["date"]) if e["date"][0] != 0xFFFF else "-",
            e["num"] if e["num"] != 0xFFFF else "-", e["comp"], e["rnd"], e["c"],
            calmap.name(cl, e["opp"]) if e["opp"] != EMPTY else "-", e["extra"]))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 2:
        print(__doc__)
        return 2
    opt = lambda k: (int(argv[argv.index(k) + 1]) if k in argv else None)  # noqa: E731
    if argv[0] == "slots":
        cmd_slots(load(argv[1]))
    elif argv[0] == "draws":
        cmd_draws(argv[1], opt("--from"), opt("--to"))
    elif argv[0] == "rounds":
        cmd_rounds(argv[1], argv[argv.index("--out") + 1] if "--out" in argv else None)
    elif argv[0] == "summary":
        cmd_summary(load(argv[1]))
    elif argv[0] == "agenda":
        cmd_agenda(load(argv[1]))
    elif argv[0] == "comps":
        cmd_comps(load(argv[1]))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
