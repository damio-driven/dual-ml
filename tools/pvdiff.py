"""What changes in the user side of the block on the day the season record is
written (spike, stage 17, item A3). Read-only: dumps only.

    python -I tools\\pvdiff.py diff BEFORE AFTER [--lo 0x1640000] [--gap 8] [--max 400]
        changed ranges of the block between two dumps from --lo up, merged
        when closer than --gap bytes; offset, length, old and new bytes (first
        16), and the known field name when the range lies in one.
    python -I tools\\pvdiff.py cross A_BEFORE A_AFTER B_BEFORE B_AFTER [--lo ..] [--gap ..]
        two worlds that took the same day (A = club kept, B = club sacked):
        every range changed in either; for each, whether it changed in A, in
        B, and whether the new bytes are equal. Ranges that changed in both
        with different new bytes, or in one world only, are the candidates.
"""
import os
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402

KNOWN = [
    (0x1642A2C, 0x1642A38, "date fields"),
    (0x17B5794, 0x17B57B4, "club-spell record"),
    (0x17B59F4, 0x17B5AB4, "season record"),
    (0x1795DCC, 0x1795DCD, "hours to window close"),
    (0x1877070, 0x1877078, "pointer"),
]


def opt(argv, name, default):
    return argv[argv.index(name) + 1] if name in argv else default


def name_of(s, e):
    for a, b, n in KNOWN:
        if s < b and e > a:
            return n
    return ""


def ranges(a, b, lo, gap):
    out = []
    n = min(len(a), len(b))
    i = lo
    cur = None
    while i < n:
        if a[i] != b[i]:
            if cur and i - cur[1] <= gap:
                cur[1] = i + 1
            else:
                if cur:
                    out.append(tuple(cur))
                cur = [i, i + 1]
        i += 1
    if cur:
        out.append(tuple(cur))
    return out


def fast_ranges(a, b, lo, gap):
    # compare in 4 KiB pages first, then byte ranges inside differing pages
    out = []
    n = min(len(a), len(b))
    page = 4096
    p = lo
    while p < n:
        q = min(n, p + page)
        if a[p:q] != b[p:q]:
            out.extend(ranges(a[:q], b[:q], p, gap))
        p = q
    merged = []
    for s, e in out:
        if merged and s - merged[-1][1] <= gap:
            merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))
    return merged


def cmd_diff(argv):
    a, b = calmap.load(argv[0]), calmap.load(argv[1])
    lo, gap, mx = int(opt(argv, "--lo", "0x1640000"), 0), int(opt(argv, "--gap", "8")), int(opt(argv, "--max", "400"))
    rr = fast_ranges(a, b, lo, gap)
    print("%d ranges, %d bytes from 0x%x" % (len(rr), sum(e - s for s, e in rr), lo))
    for s, e in rr[:mx]:
        print("0x%07x %5d  %-32s -> %-32s %s" % (s, e - s, a[s:min(e, s + 16)].hex(), b[s:min(e, s + 16)].hex(), name_of(s, e)))


def cmd_cross(argv):
    a0, a1, b0, b1 = (calmap.load(x) for x in argv[:4])
    lo, gap = int(opt(argv, "--lo", "0x1640000"), 0), int(opt(argv, "--gap", "8"))
    ra, rb = fast_ranges(a0, a1, lo, gap), fast_ranges(b0, b1, lo, gap)
    allr = sorted(ra + rb)
    merged = []
    for s, e in allr:
        if merged and s - merged[-1][1] <= gap:
            merged[-1] = (merged[-1][0], max(e, merged[-1][1]))
        else:
            merged.append((s, e))
    print("A: %d ranges, B: %d ranges, union %d" % (len(ra), len(rb), len(merged)))
    for s, e in merged:
        ca, cb = a0[s:e] != a1[s:e], b0[s:e] != b1[s:e]
        same_new = a1[s:e] == b1[s:e]
        tag = "both" if ca and cb else ("A only" if ca else "B only")
        print("0x%07x %5d %-6s new %s  A %s -> %s | B %s -> %s %s" % (
            s, e - s, tag, "equal" if same_new else "DIFF",
            a0[s:min(e, s + 12)].hex(), a1[s:min(e, s + 12)].hex(),
            b0[s:min(e, s + 12)].hex(), b1[s:min(e, s + 12)].hex(), name_of(s, e)))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    cmds = {"diff": cmd_diff, "cross": cmd_cross}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    cmds[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
