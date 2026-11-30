"""Next stop of "Avanti": a predictor over one block dump, scored against the
stops of a logged run (offline analysis, 01/12/2026). Read-only on files.

    python -I tools\\ofstop.py stops DIR DRIVELOG [--gap SECS]
        the stops of the run: dates the driver log names (start date,
        "Avanti from", "match day", "advance done, date", "submenu at",
        "Stagione successiva from") and, as a check, dates after which the
        logger's dates.txt shows a wall-clock gap >= SECS (default 3)
    python -I tools\\ofstop.py predict DIR DRIVELOG [--verbose] [--use maf]
                                     [--from YYYY-MM-DD] [--upto YYYY-MM-DD]
        for every stop S, the block of the last dump dated S; the predicted
        next stop = the earliest of
          (m) next unplayed match of the user club (all detail records),
          (a) next agenda entry of kind 0x0E (0x182157C),
          (d) next day in the per-day calendar (0x1642A40) with a match,
          (f) fixed dates: 30/06 (season end), 01/07, 27/08 (league-phase
              draw day), 31/08 (deadline day), 31/12, 01/01;
        and its score against the real next stop: exact; safe (the real
        stop comes earlier than predicted: the master stops sooner); UNSAFE
        (the real stop comes later than predicted: the master would run past
        the predicted date), each miss listed with what the real stop was.
        --use LETTERS picks the sources (default "maf": the per-day calendar
        "d" holds cup-round placeholders #0xFFFF that cause unsafe misses).
"""
import collections
import datetime
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ofcommon as oc  # noqa: E402

DATE_RE = r"(20\d\d-\d\d-\d\d)"
PATTERNS = [r"drive start .*date=" + DATE_RE, r"from " + DATE_RE, r"match day " + DATE_RE,
            r"done, date " + DATE_RE, r"submenu at " + DATE_RE]


def log_stops(logpath):
    out = set()
    with open(logpath, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith(" "):
                continue
            for p in PATTERNS:
                m = re.search(p, line)
                if m:
                    out.add(datetime.date.fromisoformat(m.group(1)))
    return sorted(out)


def gap_stops(folder, secs):
    rows = []
    with open(os.path.join(folder, "dates.txt"), encoding="utf-8") as f:
        for line in f:
            m = re.match(r"(\S+) date (\S+) raw", line)
            if m:
                rows.append((datetime.datetime.fromisoformat(m.group(1)), datetime.date.fromisoformat(m.group(2))))
    out = set()
    for (t0, d0), (t1, d1) in zip(rows, rows[1:]):
        if (t1 - t0).total_seconds() >= secs:
            out.add(d0)
    return sorted(out)


def user_match_dates(blk, today):
    tok = oc.user_token(blk)
    out = []
    for n in oc.valid_details(blk):
        h = oc.detail_hdr(blk, n)
        if tok not in (h["home"], h["away"]) or h["played"]:
            continue
        try:
            d = datetime.date(*h["date"])
        except ValueError:
            continue
        if d > today:
            out.append((d, "match #%d comp 0x%x" % (n, h["comp"])))
    return out


def agenda_dates(blk, today):
    out = []
    for i in range(oc.AGENDA_N):
        o = oc.AGENDA + i * 0x20
        kind = struct.unpack_from("<I", blk, o)[0]
        y, m, d = struct.unpack_from("<HBB", blk, o + 4)
        extra = struct.unpack_from("<I", blk, o + 0x1C)[0]
        if kind != 0x0E or y == 0xFFFF:
            continue
        try:
            dd = datetime.date(y, m, d)
        except ValueError:
            continue
        if dd > today:
            out.append((dd, "agenda 0x0E extra 0x%x" % extra))
    return out


def daycal_dates(blk, today):
    """per-day calendar: entry index = day of the year (0-based) of the
    current calendar year; entries before today's index belong to next year."""
    out = []
    for k in range(365):
        a, b, c, tok = struct.unpack_from("<4I", blk, oc.DAYCAL + k * 0x10)
        if a == 0xFFFFFFFF:
            continue
        d = datetime.date(today.year, 1, 1) + datetime.timedelta(days=k)
        if d <= today:
            d = datetime.date(today.year + 1, 1, 1) + datetime.timedelta(days=k)
        out.append((d, "daycal #%d comp 0x%x" % (a & 0xFFFF, a >> 16)))
    return out


def fixed_dates(today):
    y = today.year
    out = []
    for d, why in ((datetime.date(y, 6, 30), "season end 30/06"), (datetime.date(y, 8, 31), "deadline 31/08"),
                   (datetime.date(y, 7, 1), "01/07"), (datetime.date(y, 8, 27), "draw day 27/08"),
                   (datetime.date(y, 12, 31), "31/12"), (datetime.date(y + 1, 1, 1), "01/01")):
        if d > today:
            out.append((d, why))
    return out


def predict(blk, today, use=("m", "a", "d", "f")):
    cands = []
    if "m" in use:
        cands += user_match_dates(blk, today)
    if "a" in use:
        cands += agenda_dates(blk, today)
    if "d" in use:
        cands += daycal_dates(blk, today)
    if "f" in use:
        cands += fixed_dates(today)
    if not cands:
        return None, "none"
    best = min(c[0] for c in cands)
    return best, "; ".join(sorted({w for d, w in cands if d == best}))


def cmd_predict(folder, logpath, verbose, use, lo=None, hi=None):
    stops = [d for d in log_stops(logpath) if (lo is None or d >= lo) and (hi is None or d <= hi)]
    idx = oc.read_index(folder)
    last = {}
    for e in idx:
        last[e["date"]] = e
    res = collections.Counter()
    late = []
    early = []
    for s0, s1 in zip(stops, stops[1:]):
        if s0 not in last:
            res["no dump"] += 1
            continue
        blk = oc.load(last[s0]["path"])
        today = oc.date_of(blk)
        p, why = predict(blk, today, use)
        if p is None:
            res["no prediction"] += 1
            continue
        if p == s1:
            k = "exact"
        elif p < s1:
            # the master goes on past the predicted stop: unsafe
            k = "UNSAFE"
            late.append((s0, s1, p, why))
        else:
            # the master stops before the predicted stop: safe
            k = "safe"
            early.append((s0, s1, p, why))
        res[k] += 1
        if verbose:
            print("%s -> real %s predicted %s %-5s %s" % (s0, s1, p, k, why))
    print("sources %s: %s over %d transitions" % ("".join(use), dict(res), len(stops) - 1))
    for s0, s1, p, why in late:
        print("  UNSAFE at %s: real next stop %s is LATER than predicted %s (%s)" % (s0, s1, p, why))
    for s0, s1, p, why in early:
        print("  safe   at %s: real next stop %s is earlier than predicted %s (%s)" % (s0, s1, p, why))
    return late, early


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 3:
        print(__doc__)
        return 2
    if argv[0] == "stops":
        secs = float(argv[argv.index("--gap") + 1]) if "--gap" in argv else 3.0
        a = log_stops(argv[2])
        b = gap_stops(argv[1], secs)
        print("log stops (%d): %s" % (len(a), " ".join(d.strftime("%d/%m/%y") for d in a)))
        print("gap stops (%d): %s" % (len(b), " ".join(d.strftime("%d/%m/%y") for d in b)))
        print("in log only:", " ".join(d.strftime("%d/%m/%y") for d in sorted(set(a) - set(b))))
        print("in gaps only:", " ".join(d.strftime("%d/%m/%y") for d in sorted(set(b) - set(a))))
    elif argv[0] == "predict":
        use = tuple(argv[argv.index("--use") + 1]) if "--use" in argv else ("m", "a", "f")
        lo = datetime.date.fromisoformat(argv[argv.index("--from") + 1]) if "--from" in argv else None
        hi = datetime.date.fromisoformat(argv[argv.index("--upto") + 1]) if "--upto" in argv else None
        cmd_predict(argv[1], argv[2], "--verbose" in argv, use, lo, hi)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
