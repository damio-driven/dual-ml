"""The game's order for clubs level on points (offline analysis, 01/12/2026).
Read-only on files.

Sources of tables sorted by the game:
  - every league table block of a full outside-region snapshot (stage 5,
    extracted with ofext.py) with the block dump taken at the same moment;
  - the 400-byte outside rows saved before each write (*.ext.bin: 8-byte
    address + 20 rows) with the block dump of the same name;
  - the membership lists rewritten on 02/07 from the final tables (only
    lists whose order follows the points, either way).

    python -I tools\\oftie.py ext EXT.bin BLOCK.bin.z
    python -I tools\\oftie.py files DIR [DIR ...]
    python -I tools\\oftie.py lists BEFORE.bin.z AFTER.bin.z
    python -I tools\\oftie.py all EXT.bin BLOCK.bin.z DIR... -- BEFORE AFTER

For every group of two or more clubs on the same points each hypothesis
splits the group into ordered tiers (clubs it cannot separate share a
tier). hit = the game's order runs through the tiers in order and no tie
is left that the game broke; undecided = consistent, a tie left; miss =
contradicted. Rank check (tables whose rank field is not by points only):
clubs share the game's rank exactly when they share a tier. Results are
split by competition.
"""
import collections
import glob
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ofcommon as oc  # noqa: E402
import ofext  # noqa: E402

ROW = 0x14
HDR0 = 0x4660           # first table block header in the outside region
CUR, PREV = 0x318, 0x6DC


def unpack_row(r):
    tok, rank, pts = struct.unpack_from("<IIB", r)
    v = int.from_bytes(r[9:12], "little")
    g = int.from_bytes(r[12:15], "little")
    return dict(tok=tok, rank=rank, pts=pts, w=v & 0x3F, l=(v >> 6) & 0x3F, d=(v >> 12) & 0x3F,
                aw=(v >> 18) & 0x3F, gf=g & 0xFFF, ga=(g >> 12) & 0xFFF, pl=r[15],
                agf=struct.unpack_from("<I", r, 16)[0])


def comp_matches(blk, comp, toks):
    """played matches of comp between clubs of toks: (home, away, hg, ag)."""
    out = []
    for n in oc.valid_details(blk):
        h = oc.detail_hdr(blk, n)
        if h["comp"] != comp or not h["played"]:
            continue
        if h["home"] in toks and h["away"] in toks:
            out.append((h["home"], h["away"], h["hg"], h["ag"]))
    return out


def h2h(group, matches):
    """mini table among the group: tok -> (pts, gd, gf, away gf)."""
    t = {x: [0, 0, 0, 0] for x in group}
    for hm, aw, hg, ag in matches:
        if hm in t and aw in t:
            t[hm][1] += hg - ag
            t[hm][2] += hg
            t[aw][1] += ag - hg
            t[aw][2] += ag
            t[aw][3] += ag
            if hg > ag:
                t[hm][0] += 3
            elif hg < ag:
                t[aw][0] += 3
            else:
                t[hm][0] += 1
                t[aw][0] += 1
    return {k: tuple(v) for k, v in t.items()}


def gd(r):
    return r["gf"] - r["ga"]


def tiers_by_key(group, key):
    ks = sorted(group, key=key, reverse=True)
    out = []
    for r in ks:
        if out and key(out[-1][0]) == key(r):
            out[-1].append(r)
        else:
            out.append([r])
    return out


def tiers_recursive_h2h(group, matches, then=("GD", "GF"), h2h_gd=False):
    """mini-league among the group (points; optionally its goal difference
    and goals); if it splits the group, recurse into each part; otherwise
    the overall criteria in `then`."""
    if len(group) == 1:
        return [group]
    mini = h2h([r["tok"] for r in group], matches)

    def mkey(r):
        m = mini[r["tok"]]
        return (m[0], m[1], m[2]) if h2h_gd else (m[0],)
    parts = tiers_by_key(group, mkey)
    if len(parts) > 1:
        out = []
        for p in parts:
            out.extend(tiers_recursive_h2h(p, matches, then, h2h_gd))
        return out

    def okey(r):
        return tuple(gd(r) if c == "GD" else r["gf"] if c == "GF" else r["w"] for c in then)
    return tiers_by_key(group, okey)


def hyps(ctx):
    H = collections.OrderedDict()
    ms = ctx["matches"]

    def grp_h2h(g):
        return h2h([r["tok"] for r in g], ms)
    H["pts only"] = lambda g: [g]
    H["GD,GF"] = lambda g: tiers_by_key(g, lambda r: (gd(r), r["gf"]))
    H["GD,GF,W"] = lambda g: tiers_by_key(g, lambda r: (gd(r), r["gf"], r["w"]))
    H["GD,GF,awayGF"] = lambda g: tiers_by_key(g, lambda r: (gd(r), r["gf"], r["agf"]))
    H["GD,GF,recursive H2H"] = lambda g: [t2 for t in tiers_by_key(g, lambda r: (gd(r), r["gf"]))
                                          for t2 in tiers_recursive_h2h(t, ms, then=())]
    H["H2H pts (once),GD,GF"] = lambda g: (lambda m: tiers_by_key(g, lambda r: (m[r["tok"]][0], gd(r), r["gf"])))(grp_h2h(g))
    H["H2H pts,gd,gf (once),GD,GF"] = lambda g: (lambda m: tiers_by_key(g, lambda r: m[r["tok"]][:3] + (gd(r), r["gf"])))(grp_h2h(g))
    H["recursive H2H pts,GD,GF"] = lambda g: tiers_recursive_h2h(g, ms)
    H["recursive H2H pts,gd,gf,GD,GF"] = lambda g: tiers_recursive_h2h(g, ms, h2h_gd=True)
    H["GD,GF,list order"] = lambda g: tiers_by_key(g, lambda r: (gd(r), r["gf"], -ctx["listpos"].get(r["tok"], 999)))
    H["GD,GF,previous table"] = lambda g: tiers_by_key(g, lambda r: (gd(r), r["gf"], -ctx["prevpos"].get(r["tok"], 999)))
    return H


class Score:
    def __init__(self):
        self.res = collections.Counter()      # (comp, hyp, outcome)
        self.rank = collections.Counter()     # (comp, hyp, ok/bad)
        self.groups = collections.Counter()
        self.tables = collections.Counter()
        self.examples = collections.defaultdict(list)


def score_table(rows, ctx, sc, label, comp):
    """rows in the game's order; groups = same points."""
    H = hyps(ctx)
    sc.tables[comp] += 1
    bypts = collections.defaultdict(list)
    for r in rows:
        bypts[r["pts"]].append(r)
    for pts, grp in bypts.items():
        if len(grp) < 2:
            continue
        sc.groups[comp] += 1
        pos = {r["tok"]: i for i, r in enumerate(grp)}
        pts_only_rank = len({r["rank"] for r in grp}) == 1
        sc.res[(comp, "_ranks", "points-only" if pts_only_rank else "tie-broken")] += 1
        for name, f in H.items():
            tiers = f(list(grp))
            seq = [pos[r["tok"]] for t in tiers for r in sorted(t, key=lambda r: pos[r["tok"]])]
            consistent = seq == sorted(seq)
            undecided = any(len(t) > 1 for t in tiers)
            out = "hit" if consistent and not undecided else ("undecided" if consistent else "miss")
            if out == "miss" and len(sc.examples[(comp, name)]) < 2:
                sc.examples[(comp, name)].append((label, pts, [(ctx["names"].get(r["tok"], "?")[:12], gd(r), r["gf"], r["rank"]) for r in grp]))
            sc.res[(comp, name, out)] += 1
            if not pts_only_rank:
                tier_of = {}
                for i, t in enumerate(tiers):
                    for r in t:
                        tier_of[r["tok"]] = i
                ok = all((a["rank"] == b["rank"]) == (tier_of[a["tok"]] == tier_of[b["tok"]])
                         for a in grp for b in grp if a is not b)
                sc.rank[(comp, name, "ok" if ok else "bad")] += 1


def ctx_for(blk, comp, rows, prev_rows=None):
    toks = [r["tok"] for r in rows]
    names = oc.club_names(blk)
    ms = comp_matches(blk, comp, set(toks)) if comp is not None else []
    lists = ofext.comp_lists(blk)
    best = None
    for li, mem in lists.items():
        inter = len(set(mem) & set(toks))
        if best is None or inter > best[1]:
            best = (li, inter)
    listpos = {t: i for i, t in enumerate(lists[best[0]])} if best else {}
    prevpos = {r["tok"]: i for i, r in enumerate(prev_rows or [])}
    return dict(matches=ms, listpos=listpos, names=names, prevpos=prevpos)


def comp_of_toks(blk, toks):
    import calmap
    best = None
    seen = collections.defaultdict(set)
    for md in calmap.matchdays(blk):
        for r in md["recs"]:
            seen[md["comp"]].update((r["home"], r["away"]))
    for c, s in seen.items():
        inter = len(s & set(toks))
        if best is None or inter > best[1]:
            best = (c, inter)
    return best[0] if best else None


def read_rows(data, off, names):
    out = []
    for i in range(64):
        r = unpack_row(data[off + i * ROW:off + (i + 1) * ROW])
        if r["tok"] not in names:
            break
        out.append(r)
    return out


def cmd_ext(extp, blkp, sc):
    data = open(extp, "rb").read()
    blk = oc.load(blkp)
    names = oc.club_names(blk)
    n_tables = 0
    k = 0
    while HDR0 + (k + 1) * ofext.BLK <= len(data):
        h = HDR0 + k * ofext.BLK
        comp, year = struct.unpack_from("<HH", data, h)
        k += 1
        if comp == 0xFFFF or not (2000 <= year < 2100):
            continue
        rows = read_rows(data, h + CUR, names)
        if len(rows) < 4 or all(r["pl"] == 0 for r in rows):
            continue
        n_tables += 1
        score_table(rows, ctx_for(blk, comp, rows, read_rows(data, h + PREV, names)), sc,
                    "ext blk %d comp 0x%x" % (k - 1, comp), comp)
    print("ext snapshot: %d tables" % n_tables)


def cmd_files(dirs, sc):
    n = 0
    for d in dirs:
        for p in sorted(glob.glob(os.path.join(d, "*.ext.bin"))):
            raw = open(p, "rb").read()
            rows_raw = raw[8:] if len(raw) == 408 else raw
            bp = p[:-len(".ext.bin")]
            if not os.path.exists(bp):
                continue
            blk = oc.load(bp)
            names = oc.club_names(blk)
            rows = [unpack_row(rows_raw[i * ROW:(i + 1) * ROW]) for i in range(len(rows_raw) // ROW)]
            rows = [r for r in rows if r["tok"] in names]
            if len(rows) < 4 or all(r["pl"] == 0 for r in rows):
                continue
            comp = comp_of_toks(blk, [r["tok"] for r in rows])
            n += 1
            score_table(rows, ctx_for(blk, comp, rows), sc, os.path.basename(p), comp)
    print("saved outside-row files: %d tables" % n)


def cmd_lists(before_p, after_p, sc):
    """02/07 membership lists against the final tables of 30/06."""
    import resmap
    before, after = oc.load(before_p), oc.load(after_p)
    lb, la = ofext.comp_lists(before), ofext.comp_lists(after)
    used = 0
    for li, mem_after in la.items():
        mem_before = lb.get(li, [])
        if len(mem_before) < 10:
            continue
        comp = comp_of_toks(before, mem_before)
        if comp is None:
            continue
        ct = resmap.computed_table(before, comp)
        if set(ct) != set(mem_before):
            continue
        stay = [t for t in mem_after if t in ct]
        if len(stay) < 8:
            continue
        pts = [ct[t]["pts"] for t in stay]
        desc = sum(1 for a, b in zip(pts, pts[1:]) if a > b)
        asc = sum(1 for a, b in zip(pts, pts[1:]) if a < b)
        if max(desc, asc) < 0.9 * (desc + asc):
            continue   # not a table order (the user's league is random)
        order = stay if desc >= asc else list(reversed(stay))
        rows = []
        for t in order:
            s = ct[t]
            rows.append(dict(tok=t, rank=0, pts=s["pts"], w=s["w"], l=s["l"], d=s["d"], aw=s["aw"], gf=s["gf"],
                             ga=s["ga"], pl=s["pl"], agf=s["agf"]))
        used += 1
        score_table(rows, ctx_for(before, comp, rows), sc, "list %d comp 0x%x%s" % (li, comp, "" if desc >= asc else " (reversed)"),
                    ("final", comp))
    print("02/07 lists used as final tables: %d" % used)


def report(sc):
    comps = sorted({k[0] for k in sc.res}, key=str)
    names = list(hyps(dict(matches=[], names={}, listpos={}, prevpos={})).keys())
    tot = collections.Counter()
    for comp in comps:
        lab = ("final table comp 0x%x" % comp[1]) if isinstance(comp, tuple) else "comp 0x%x" % comp
        print("== %s: %d tables, %d tied groups; rank fields of the groups: points-only %d, tie-broken %d" % (
            lab, sc.tables[comp], sc.groups[comp], sc.res[(comp, "_ranks", "points-only")],
            sc.res[(comp, "_ranks", "tie-broken")]))
        for nm in names:
            h, u, m = (sc.res[(comp, nm, x)] for x in ("hit", "undecided", "miss"))
            ok, bad = sc.rank[(comp, nm, "ok")], sc.rank[(comp, nm, "bad")]
            for x, v in (("hit", h), ("undecided", u), ("miss", m), ("rok", ok), ("rbad", bad)):
                tot[(nm, x)] += v
            print("   %-32s hit %3d  undecided %3d  miss %3d   rank agrees %3d / %3d" % (nm, h, u, m, ok, ok + bad))
            for ex in sc.examples.get((comp, nm), [])[:1]:
                if nm in ("GD,GF", "recursive H2H pts,GD,GF"):
                    print("        e.g. miss %s pts %d: %s" % (ex[0], ex[1], ex[2]))
    print("== all competitions")
    for nm in names:
        n = tot[(nm, "hit")] + tot[(nm, "undecided")] + tot[(nm, "miss")]
        print("   %-32s hit %3d  undecided %3d  miss %3d  (not contradicted %.0f%%)  rank agrees %3d / %3d" % (
            nm, tot[(nm, "hit")], tot[(nm, "undecided")], tot[(nm, "miss")],
            100.0 * (tot[(nm, "hit")] + tot[(nm, "undecided")]) / max(1, n), tot[(nm, "rok")],
            tot[(nm, "rok")] + tot[(nm, "rbad")]))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 2:
        print(__doc__)
        return 2
    sc = Score()
    if argv[0] == "ext":
        cmd_ext(argv[1], argv[2], sc)
    elif argv[0] == "files":
        cmd_files(argv[1:], sc)
    elif argv[0] == "lists":
        cmd_lists(argv[1], argv[2], sc)
    elif argv[0] == "all":
        cut = argv.index("--")
        cmd_ext(argv[1], argv[2], sc)
        cmd_files(argv[3:cut], sc)
        cmd_lists(argv[cut + 1], argv[cut + 2], sc)
    else:
        print(__doc__)
        return 2
    report(sc)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
