"""Cards, suspensions, injuries: candidate per-player fields along a season
(offline analysis, 01/12/2026). Read-only on dump files.

    python -I tools\\ofcards.py field DIR OFF [MASK]
        for a one-byte player field (masked), along every consecutive pair of
        logger dumps: transitions old -> new split by "played a match that
        became played in the pair" / "his club played, he did not" / "no
        club match"; then, for every player whose value became non-zero,
        how many of his club's following matches he played while it stayed
        non-zero and how long it stayed (days, club matches).
    python -I tools\\ofcards.py episodes DIR OFF MASK TRUTH.bin.z UPTO
        every episode set -> cleared of the masked field up to date UPTO,
        against the matches of the player's club read from TRUTH (a dump
        taken before the season change, so all season-1 records are there):
        does he play the next club match, the next match of the same
        competition as the match where it was set, how many matches pass.
    python -I tools\\ofcards.py who DIR OFF MASK DATE
        players with the masked field non-zero at the first dump of DATE
        (YYYY-MM-DD), with club and the dates it was set and cleared.
"""
import collections
import datetime
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ofcommon as oc  # noqa: E402


def club_matches(blk, newm):
    """club token -> list of match numbers that became played."""
    out = collections.defaultdict(list)
    who = {}
    for n in newm:
        h = oc.detail_hdr(blk, n)
        out[h["home"]].append(n)
        out[h["away"]].append(n)
        for ent in oc.detail_entries(blk, n):
            who[ent[1]] = n
    return out, who


def walk(folder):
    """yield (entry, prev, cur, newm) along the logger dumps."""
    idx = oc.read_index(folder)
    prev = prevflags = None
    for e in idx:
        cur = oc.load(e["path"])
        flags = oc.played_flags(cur)
        if prev is not None:
            newm = [n for n in range(len(flags)) if flags[n] and not prevflags[n]]
            yield e, prev, cur, newm
        prev, prevflags = cur, flags


def cmd_field(folder, off, mask):
    trans = collections.Counter()
    open_ = {}     # slot -> dict(set_date, value, club_matches, played)
    episodes = []
    for e, prev, cur, newm in walk(folder):
        cm, who = club_matches(cur, newm)
        d1 = oc.date_of(cur)
        for s in range(oc.NP):
            o = oc.PB + s * oc.PS
            va, vb = prev[o + off] & mask, cur[o + off] & mask
            club = struct.unpack_from("<I", cur, o + 0xFC)[0]
            nclub = len(cm.get(club, ()))
            if s in who:
                ctx = "played"
            elif nclub:
                ctx = "club-played-not-him"
            else:
                ctx = "no-club-match"
            if va != vb:
                trans[(ctx, va, vb)] += 1
            if s in open_:
                ep = open_[s]
                ep["club_matches"] += nclub
                ep["played"] += 1 if s in who else 0
                if vb == 0:
                    ep["end"] = d1
                    ep["end_value"] = va
                    episodes.append(ep)
                    del open_[s]
                else:
                    ep["values"].add(vb)
            elif va == 0 and vb != 0:
                open_[s] = dict(slot=s, start=d1, value=vb, values={vb}, club_matches=0, played=0,
                                set_ctx=ctx)
        sys.stdout.write("%s\r" % d1)
    print()
    print("transitions (context, old, new): count")
    for (ctx, a, b), n in sorted(trans.items(), key=lambda kv: (-kv[1])):
        print("   %-20s %3d -> %3d : %d" % (ctx, a, b, n))
    print("episodes closed: %d, still open at the end: %d" % (len(episodes), len(open_)))
    if episodes:
        dur = collections.Counter(min(60, (ep["end"] - ep["start"]).days // 7) for ep in episodes)
        cmn = collections.Counter(min(20, ep["club_matches"]) for ep in episodes)
        pl = collections.Counter(min(20, ep["played"]) for ep in episodes)
        setc = collections.Counter(ep["set_ctx"] for ep in episodes)
        print("  set in context:", dict(setc))
        print("  duration in weeks:", sorted(dur.items()))
        print("  club matches while set:", sorted(cmn.items()))
        print("  of which he played:", sorted(pl.items()))
        byval = collections.defaultdict(list)
        for ep in episodes:
            byval[ep["value"]].append(ep)
        for v, eps in sorted(byval.items()):
            print("  first value %d: %d episodes, median club matches %s, median played %s, median days %s" % (
                v, len(eps), sorted(x["club_matches"] for x in eps)[len(eps) // 2],
                sorted(x["played"] for x in eps)[len(eps) // 2],
                sorted((x["end"] - x["start"]).days for x in eps)[len(eps) // 2]))


def cmd_who(folder, off, mask, day):
    day = datetime.date.fromisoformat(day)
    idx = oc.read_index(folder)
    e = [x for x in idx if x["date"] == day][0]
    blk = oc.load(e["path"])
    names = oc.club_names(blk)
    for s in range(oc.NP):
        v = blk[oc.PB + s * oc.PS + off] & mask
        if v:
            print("%5d %-24s %-24s value %d" % (s, oc.pname(blk, s)[:24], names.get(oc.pclub(blk, s), "-")[:24], v))


def match_book(blk):
    """club -> sorted [(date, comp, num, set(slots))] of the played matches of a dump."""
    book = collections.defaultdict(list)
    for n in oc.valid_details(blk):
        h = oc.detail_hdr(blk, n)
        if not h["played"]:
            continue
        try:
            dd = datetime.date(*h["date"])
        except ValueError:
            continue
        ents = oc.detail_entries(blk, n)
        for side, tok in ((0, h["home"]), (1, h["away"])):
            book[tok].append((dd, h["comp"], n, {e[1] for e in ents if e[0] == side}))
    for v in book.values():
        v.sort()
    return book


def cmd_episodes(folder, off, mask, truth, upto):
    """Episodes of a masked flag against the matches of the player's club
    (match participation from the TRUTH dump, taken before the season change)."""
    book = match_book(oc.load(truth))
    upto = datetime.date.fromisoformat(upto)
    open_ = {}
    eps = []
    for e, prev, cur, newm in walk(folder):
        d0, d1 = oc.date_of(prev), oc.date_of(cur)
        if d1 > upto:
            break
        for s in range(oc.NP):
            o = oc.PB + s * oc.PS
            va, vb = prev[o + off] & mask, cur[o + off] & mask
            if va == vb:
                continue
            club = struct.unpack_from("<I", cur, o + 0xFC)[0]
            if va == 0:
                trig = [m for m in book.get(club, []) if d0 <= m[0] <= d1 and s in m[3]]
                open_[s] = dict(slot=s, club=club, d0=d0, d1=d1, trig=trig[-1] if trig else None)
            elif vb == 0 and s in open_:
                ep = open_.pop(s)
                ep["c0"], ep["c1"] = d0, d1
                eps.append(ep)
    # analyse
    stat = collections.Counter()
    for ep in eps:
        ms = [m for m in book.get(ep["club"], []) if m[0] > (ep["trig"][0] if ep["trig"] else ep["d1"]) and m[0] <= ep["c1"]]
        kind = "set-in-match" if ep["trig"] else "set-no-match"
        stat[(kind, "episodes")] += 1
        if not ms:
            stat[(kind, "no club match until clear")] += 1
            continue
        nxt = ms[0]
        stat[(kind, "plays next club match")] += 1 if ep["slot"] in nxt[3] else 0
        if ep["trig"]:
            same = [m for m in ms if m[1] == ep["trig"][1]]
            if same:
                stat[(kind, "has next same-comp match")] += 1
                stat[(kind, "plays next same-comp match")] += 1 if ep["slot"] in same[0][3] else 0
        last = ms[-1]
        stat[(kind, "clear after a club match he missed")] += 1 if ep["slot"] not in last[3] else 0
        stat[(kind, "club matches before clear = %d" % min(len(ms), 5))] += 1
        stat[(kind, "matches played while set = %d" % min(sum(1 for m in ms[:-1] if ep["slot"] in m[3]), 3))] += 1
        if ep["trig"]:
            stat[(kind, "clearing match same comp as trigger")] += 1 if last[1] == ep["trig"][1] else 0
    for k, v in sorted(stat.items()):
        print("  %-14s %-45s %d" % (k[0], k[1], v))
    print("open at the end:", len(open_))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 3:
        print(__doc__)
        return 2
    if argv[0] == "episodes":
        cmd_episodes(argv[1], int(argv[2], 16), int(argv[3], 16), argv[4], argv[5])
        return 0
    if argv[0] == "field":
        cmd_field(argv[1], int(argv[2], 16), int(argv[3], 16) if len(argv) > 3 else 0xFF)
    elif argv[0] == "who":
        cmd_who(argv[1], int(argv[2], 16), int(argv[3], 16), argv[4])
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
