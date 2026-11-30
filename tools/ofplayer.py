"""Player record fields: what changes them (offline analysis, 01/12/2026).
Read-only on dump files.

    python -I tools\\ofplayer.py scan DIR OUT.pkl
        walks every consecutive pair of logger dumps of DIR (index order) and
        counts, per byte offset of the 0x17C player record, the changes by
        context:
          xfer   club/owner/loan end/contract/wage changed in the same pair
          played the player has an entry in a match that became played
          squad  his club played a match in the pair, he has no entry
          user   player of the user club (none of the above)
          idle   anything else
        plus signed deltas (single bytes) and the pairs where they happen.
    python -I tools\\ofplayer.py report OUT.pkl [--min N]
        per-offset table and suggested ranges.
    python -I tools\\ofplayer.py cross A B [A2 B2 ...]
        two worlds at the same date: per offset, share of records that differ
        for the slave's user club (B), the master's user club (A), AI
        players whose club played in the last 7 days in either world, the
        others.
    python -I tools\\ofplayer.py values DIR OFF [LEN] [--slots s1,s2]
        value of a field along every dump (for chosen players, or summary).

The pickle files are written and read only by this script (local data).
"""
import collections
import datetime
import os
import pickle
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ofcommon as oc  # noqa: E402

XFER_FIELDS = [(0xFC, 4), (0x130, 4), (0x13C, 4), (0x108, 4), (0x12C, 4)]
CTX = ("xfer", "played", "squad", "user", "idle")
SPECIAL = {(12, 31, 1, 1): "0101", (6, 30, 7, 1): "0701", (7, 1, 7, 2): "0702", (8, 31, 9, 1): "0901"}


def special_of(d0, d1):
    for (m0, dd0, m1, dd1), lab in SPECIAL.items():
        if d0 < datetime.date(d1.year, m1, dd1) <= d1 and (d1 - d0).days < 40:
            return lab
    return ""


def newly_played(prev_flags, cur_flags):
    return [n for n in range(len(cur_flags)) if cur_flags[n] and not prev_flags[n]]


def scan(folder, out):
    idx = oc.read_index(folder)
    st = dict(folder=folder, pairs=[], cnt={c: collections.Counter() for c in CTX},
              npairs={c: collections.Counter() for c in CTX},
              spec={}, delta={c: collections.defaultdict(collections.Counter) for c in ("played", "squad", "idle", "user")},
              perpair=collections.defaultdict(list), changed_players=collections.Counter(),
              nplayers_ctx=[])
    prev = None
    prevflags = None
    for k, e in enumerate(idx):
        try:
            cur = oc.load(e["path"])
        except (OSError, ValueError) as ex:
            print("skip", e["path"], ex, flush=True)
            continue
        flags = oc.played_flags(cur)
        if prev is not None:
            d0, d1 = oc.date_of(prev), oc.date_of(cur)
            utok = oc.user_token(cur)
            newm = newly_played(prevflags, flags)
            played = set()
            clubs_played = set()
            for n in newm:
                h = oc.detail_hdr(cur, n)
                clubs_played.update((h["home"], h["away"]))
                for ent in oc.detail_entries(cur, n):
                    played.add(ent[1])
            lab = special_of(d0, d1)
            pi = len(st["pairs"])
            st["pairs"].append(dict(a=e["seq"] - 1, b=e["seq"], d0=d0, d1=d1, kind=e["kind"], newm=len(newm),
                                    nplayed=len(played), spec=lab))
            local = {c: collections.Counter() for c in CTX}
            ctxn = collections.Counter()
            for s in range(oc.NP):
                o = oc.PB + s * oc.PS
                ra = prev[o:o + oc.PS]
                rb = cur[o:o + oc.PS]
                if ra == rb:
                    continue
                offs = oc.diff_offsets(ra, rb)
                xfer = any(ra[f:f + w] != rb[f:f + w] for f, w in XFER_FIELDS)
                club_a = struct.unpack_from("<I", ra, 0xFC)[0]
                club_b = struct.unpack_from("<I", rb, 0xFC)[0]
                if xfer:
                    c = "xfer"
                elif s in played:
                    c = "played"
                elif club_b in clubs_played or club_a in clubs_played:
                    c = "squad"
                elif utok in (club_a, club_b):
                    c = "user"
                else:
                    c = "idle"
                ctxn[c] += 1
                for off in offs:
                    local[c][off] += 1
                    if c != "xfer":
                        dv = (rb[off] - ra[off]) & 0xFF
                        st["delta"][c][off][dv - 256 if dv > 127 else dv] += 1
                st["changed_players"][s] += 1
            st["nplayers_ctx"].append(dict(ctxn))
            for c in CTX:
                for off, n in local[c].items():
                    if lab:
                        st["spec"].setdefault(lab, collections.Counter())[(c, off)] += n
                    else:
                        st["cnt"][c][off] += n
                        st["npairs"][c][off] += 1
                    st["perpair"][(c, off)].append((pi, n))
            print("%4d %s -> %s %s new matches %4d played %5d changed %s %s" % (
                e["seq"], d0, d1, e["kind"], len(newm), len(played), dict(ctxn), lab), flush=True)
        prev, prevflags = cur, flags
    with open(out, "wb") as f:
        pickle.dump(st, f)


def load_pkl(p):
    with open(p, "rb") as f:
        return pickle.load(f)


def report(pkl, minn=1):
    st = load_pkl(pkl)
    pairs = st["pairs"]
    np_ = len([p for p in pairs if not p["spec"]])
    print("pairs %d (ordinary %d)" % (len(pairs), np_))
    hdr = "off   " + " ".join("%9s" % c for c in CTX) + "  | pairs idle/played/squad/user | special(0101,0701,0702,0901: all ctx)"
    print(hdr)
    for off in range(oc.PS):
        row = [st["cnt"][c][off] for c in CTX]
        sp = []
        for lab in ("0101", "0701", "0702", "0901"):
            cc = st["spec"].get(lab, collections.Counter())
            sp.append(sum(cc[(c, off)] for c in CTX))
        if sum(row) + sum(sp) < minn:
            continue
        print("+0x%03X " % off + " ".join("%9d" % v for v in row) +
              "  | %3d %3d %3d %3d | %s" % (st["npairs"]["idle"][off], st["npairs"]["played"][off],
                                           st["npairs"]["squad"][off], st["npairs"]["user"][off],
                                           " ".join("%6d" % v for v in sp)))


def deltas(pkl, offs):
    st = load_pkl(pkl)
    for off in offs:
        print("+0x%03X" % off)
        for c in ("played", "squad", "idle", "user"):
            d = st["delta"][c][off]
            if d:
                tot = sum(d.values())
                print("   %-6s n=%6d  %s" % (c, tot, " ".join("%+d:%d" % (k, v) for k, v in d.most_common(12))))


def timeline(pkl, off, ctx="idle"):
    st = load_pkl(pkl)
    pairs = st["pairs"]
    for pi, n in st["perpair"][(ctx, off)]:
        p = pairs[pi]
        print("  %s -> %s %s n=%d (new matches %d)" % (p["d0"], p["d1"], p["kind"], n, p["newm"]))


def cross_groups(a, b, days=7):
    """Group of each slot: B (slave user club), A (master user club), playedAI, idleAI."""
    ta, tb = oc.user_token(a), oc.user_token(b)
    da = oc.date_of(a)
    recent = set()
    for blk in (a, b):
        for n in oc.valid_details(blk):
            h = oc.detail_hdr(blk, n)
            if not h["played"]:
                continue
            try:
                dd = datetime.date(*h["date"])
            except ValueError:
                continue
            if 0 <= (da - dd).days <= days:
                recent.update((h["home"], h["away"]))
    grp = []
    for s in range(oc.NP):
        ca, cb = oc.pclub(a, s), oc.pclub(b, s)
        if tb in (ca, cb):
            g = "B"
        elif ta in (ca, cb):
            g = "A"
        elif ca != cb:
            g = "moved"
        elif ca in recent:
            g = "playedAI"
        else:
            g = "idleAI"
        grp.append(g)
    return ta, tb, grp


def cross(paths):
    tot = collections.defaultdict(collections.Counter)
    ngrp = collections.Counter()
    for i in range(0, len(paths), 2):
        a, b = oc.load(paths[i]), oc.load(paths[i + 1])
        ta, tb, grp = cross_groups(a, b)
        print("pair %s (%s) vs %s (%s)" % (os.path.basename(paths[i]), oc.date_of(a),
                                           os.path.basename(paths[i + 1]), oc.date_of(b)))
        c = collections.Counter(grp)
        print("   groups", dict(c))
        ngrp.update(c)
        for s in range(oc.NP):
            ra, rb = oc.prec(a, s), oc.prec(b, s)
            for off in oc.diff_offsets(ra, rb):
                tot[grp[s]][off] += 1
    groups = ("B", "A", "playedAI", "idleAI", "moved")
    print("records per group (all pairs):", dict(ngrp))
    print("off    " + " ".join("%9s" % g for g in groups) + "   (percent of records differing)")
    for off in range(oc.PS):
        if not any(tot[g][off] for g in groups):
            continue
        print("+0x%03X " % off + " ".join("%8.1f%%" % (100.0 * tot[g][off] / max(1, ngrp[g])) for g in groups))


def values(folder, off, ln, slots):
    idx = oc.read_index(folder)
    fmt = {1: "<B", 2: "<H", 4: "<I"}[ln]
    for e in idx:
        blk = oc.load(e["path"])
        vals = [struct.unpack_from(fmt, blk, oc.PB + s * oc.PS + off)[0] for s in slots]
        print("%04d %s %s  %s" % (e["seq"], e["date"], e["kind"], " ".join("%x" % v for v in vals)))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 2:
        print(__doc__)
        return 2
    if argv[0] == "scan":
        scan(argv[1], argv[2])
    elif argv[0] == "report":
        report(argv[1], int(argv[argv.index("--min") + 1]) if "--min" in argv else 1)
    elif argv[0] == "deltas":
        deltas(argv[1], [int(x, 16) for x in argv[2:]])
    elif argv[0] == "timeline":
        timeline(argv[1], int(argv[2], 16), argv[3] if len(argv) > 3 else "idle")
    elif argv[0] == "cross":
        cross(argv[1:])
    elif argv[0] == "values":
        slots = [int(x) for x in argv[argv.index("--slots") + 1].split(",")]
        values(argv[1], int(argv[2], 16), int(argv[3]) if len(argv) > 3 and not argv[3].startswith("--") else 1, slots)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
