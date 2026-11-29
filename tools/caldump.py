"""Block dumps and whole-block diff maps (spike, stage 1: calendars).

Read-only towards the game.

    python -I tools\\caldump.py save OUT.bin.z         live block -> zlib file (+ .txt info)
    python -I tools\\caldump.py diff A B [--gap N] [--out FILE]
                                                      map of differing ranges A vs B
    python -I tools\\caldump.py info SRC               club, date, sha256

A and B are dump files (.bin / .bin.z) or "live". The diff merges ranges
closer than --gap bytes (default 16), labels each with the known area it
falls in (AREAS below; labels are guesses unless the notes say otherwise)
and prints totals per area.
"""
import hashlib
import os
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
from calmap import blockmap  # noqa: E402

# (start, end, label) - end exclusive. Known or guessed areas of the block.
AREAS = [
    (0x0000040, 0x0000040 + 26475 * 0x17C, "player records (0x17C each)"),
    (0x0ADF4CC, 0x0ADF4CC + 731 * 0x690, "club records (0x690 each)"),
    (0x0AEDC74 - 0x10000, 0x0AEDC74 + 0x40000, "player position->id table area"),
    (0x0C13000, 0x0C36000, "standings order lists (club tokens per league/group)"),
    (0x0C15820, 0x0C15870, "user league standings order (20 tokens)"),
    (0x0CB7000, 0x0CB8000, "user team formation/tactics"),
    (calmap.MD_BASE, 0x0DBC2A8, "calendar matchday array"),
    (0x0DBC2A8, 0x0E63DF4, "cup draw pool (empty matchdays at day zero)"),
    (0x0E63DF4, 0x0E9FF18, "? (after the draw pool)"),
    (calmap.DETAIL_BASE, calmap.DETAIL_BASE + 5760 * calmap.DETAIL_SIZE,
     "match detail records (0x254 per match number: date, time, teams, result, events)"),
    (calmap.DETAIL_BASE + 380 * calmap.DETAIL_SIZE, calmap.DETAIL_BASE + 760 * calmap.DETAIL_SIZE,
     "match detail records of Serie A (#380-759)"),
    (calmap.DETAIL_BASE + 3684 * calmap.DETAIL_SIZE, calmap.DETAIL_BASE + 4064 * calmap.DETAIL_SIZE,
     "match detail records of Serie B (#3684-4063)"),
    (calmap.DETAIL_BASE + 5428 * calmap.DETAIL_SIZE, calmap.DETAIL_BASE + 5760 * calmap.DETAIL_SIZE,
     "match detail records of cups (#5428-5759)"),
    (0x1642A30, 0x1642A40, "current date / user club"),
    (0x1642A40, 0x1660000, "events/objectives series"),
    (0x1675000, 0x1880000, "user-only tables, contracts, messages (see notes)"),
    (0x16ECC00, 0x16ECC08, "transfer budget"),
    (0x1819000, 0x181C000, "transfer list"),
    (0x181C3BC - 0x100, 0x181C3BC + 0x18 * 64, "user contracts table"),
    (0x181ED00, 0x1821000, "messages/notifications"),
    (0x1877070, 0x1877078, "live heap pointer (rewritten at every load)"),
]


def area(off):
    best = None
    for s, e, label in AREAS:
        if s <= off < e and (best is None or e - s < best[1] - best[0]):
            best = (s, e, label)
    return best[2] if best else "?"


def ranges(a: bytes, b: bytes, chunk: int = 4096):
    out = []
    n = min(len(a), len(b))
    for base in range(0, n, chunk):
        x, y = a[base:base + chunk], b[base:base + chunk]
        if x == y:
            continue
        i = 0
        while i < len(x):
            if x[i] != y[i]:
                j = i
                while j < len(x) and x[j] != y[j]:
                    j += 1
                out.append([base + i, base + j])
                i = j
            else:
                i += 1
    # join ranges that continue across a chunk border
    joined = []
    for r in out:
        if joined and joined[-1][1] == r[0]:
            joined[-1][1] = r[1]
        else:
            joined.append(r)
    return joined


def merge(rs, gap):
    out = []
    for s, e in rs:
        if out and s - out[-1][1] <= gap:
            out[-1][1] = e
        else:
            out.append([s, e])
    return out


def info(blk):
    cl = blockmap.clubs(blk)
    tok = blockmap.user_club_token(blk)
    c = cl.get(tok)
    return "%s (0x%08x) %s sha256 %s" % (c.name if c else "?", tok, blockmap.current_date(blk),
                                         hashlib.sha256(blk).hexdigest())


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "save" and len(argv) == 2:
        blk = calmap.load("live")
        out = argv[1]
        if os.path.exists(out):
            raise SystemExit("exists: " + out)
        with open(out, "wb") as f:
            f.write(zlib.compress(blk, 6))
        with open(out + ".txt", "w", encoding="utf-8") as f:
            f.write(info(blk) + "\n")
        print("saved", out, info(blk))
        return 0
    if cmd == "info" and len(argv) == 2:
        print(info(calmap.load(argv[1])))
        return 0
    if cmd == "diff" and len(argv) >= 3:
        gap = 16
        outf = None
        rest = argv[3:]
        if "--gap" in rest:
            gap = int(rest[rest.index("--gap") + 1])
        if "--out" in rest:
            outf = rest[rest.index("--out") + 1]
        a, b = calmap.load(argv[1]), calmap.load(argv[2])
        raw = ranges(a, b)
        mg = merge(raw, gap)
        lines = ["A: " + info(a), "B: " + info(b),
                 "raw ranges %d, differing bytes %d; merged (gap %d) ranges %d" % (
                     len(raw), sum(e - s for s, e in raw), gap, len(mg))]
        per = {}
        for s, e in raw:
            k = area(s)
            n, c = per.get(k, (0, 0))
            per[k] = (n + e - s, c + 1)
        lines.append("per area (differing bytes, raw ranges):")
        for k, (n, c) in sorted(per.items(), key=lambda t: -t[1][0]):
            lines.append("  %8d %6d  %s" % (n, c, k))
        lines.append("merged ranges:")
        for s, e in mg:
            nd = sum(min(e, y) - max(s, x) for x, y in raw if x < e and y > s)
            lines.append("  0x%07x-0x%07x len %6d diff %6d  %s" % (s, e, e - s, nd, area(s)))
        text = "\n".join(lines)
        if outf:
            with open(outf, "w", encoding="utf-8") as f:
                f.write(text + "\n")
            print("\n".join(lines[:4 + len(per)]))
            print("(%d merged ranges written to %s)" % (len(mg), outf))
        else:
            print(text)
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
