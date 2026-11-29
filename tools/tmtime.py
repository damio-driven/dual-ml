"""Time in the Master League block (spike, stage 4: advance stops). Probe
tool, read-only.

    python -I tools\\tmtime.py date SRC
        current date fields: 0x1642A2C u16 day-of-year (0-based) + u16 year,
        0x1642A30 u32 days in the year, 0x1642A34 date (u16 y, u8 m, u8 d)
    python -I tools\\tmtime.py next SRC [N]
        the user club's next N unplayed matches of every competition, taken
        from the per-match detail records (date +0x08, played flag +0x07 bit
        0x40, home/away +0x14/+0x18), sorted by date - the prediction of the
        next advance stops caused by user matches; also prints the sparse
        "user event" table at 0x1642A40 (0x10-byte entries: u16 match number,
        u16 competition, u32 kind, u32 2, u32 user token; empty
        ffffffff 37 3 ffffffff) for comparison
    python -I tools\\tmtime.py watch [SECS] [--out FILE]
        poll the live date (8 bytes at 0x1642A2C) as fast as possible for SECS
        seconds (default 60) and print every change with a timestamp: how the
        date moves during an "avanti"

SRC = dump (.bin / .bin.z) or "live".
"""
import datetime
import os
import struct
import sys
import time

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
from calmap import blockmap  # noqa: E402

DATE_AREA = 0x1642A2C
EVENTS = 0x1642A40
EV_SIZE = 0x10
EV_COUNT = 64
# detail records go on past the 5,760 of the matchday array: continental
# league phases (comp 0x403...) have numbers 5,777 and up, same layout
NMATCH = (0x1600000 - calmap.DETAIL_BASE) // calmap.DETAIL_SIZE


def date_fields(blk):
    doy, year, ndays = struct.unpack_from("<HHI", blk, DATE_AREA)
    y, m, d = struct.unpack_from("<HBB", blk, DATE_AREA + 8)
    return dict(doy=doy, year=year, ndays=ndays, date=datetime.date(y, m, d))


def user_matches(blk, tok=None, unplayed=True):
    tok = tok if tok is not None else blockmap.user_club_token(blk)
    out = []
    for n in range(NMATCH):
        o = calmap.DETAIL_BASE + n * calmap.DETAIL_SIZE
        if struct.unpack_from("<I", blk, o)[0] != n:
            continue
        x = calmap.detail(blk, n)
        if tok in (x["home"], x["away"]) and (not unplayed or not x["played"]):
            d, m, y = (int(v) for v in x["date"].split("/"))
            try:
                x["dt"] = datetime.date(y, m, d)
            except ValueError:
                continue
            out.append(x)
    out.sort(key=lambda x: (x["dt"], x["num"]))
    return out


def events(blk):
    out = []
    for k in range(EV_COUNT):
        o = EVENTS + k * EV_SIZE
        a, b, c, tok = struct.unpack_from("<4I", blk, o)
        if a == 0xFFFFFFFF and tok == 0xFFFFFFFF:
            continue
        out.append(dict(k=k, off=o, num=a & 0xFFFF, comp=a >> 16, kind=b, c=c, tok=tok))
    return out


def cmd_date(blk):
    f = date_fields(blk)
    print("date %s  day-of-year(0-based) %d  year %d  days-in-year %d" % (f["date"], f["doy"], f["year"], f["ndays"]))


def cmd_next(blk, n):
    cl = blockmap.clubs(blk)
    cmd_date(blk)
    print("user club:", calmap.name(cl, blockmap.user_club_token(blk)))
    for x in user_matches(blk)[:n]:
        print("  %s  #%-5d comp 0x%-4x rnd %-3d %02dh  %s - %s" % (
            x["dt"], x["num"], x["comp"], x["rnd"], x["hour"], calmap.name(cl, x["home"]), calmap.name(cl, x["away"])))
    print("user event table 0x%x:" % EVENTS)
    for e in events(blk):
        x = calmap.detail(blk, e["num"]) if e["num"] < NMATCH else None
        print("  [%2d] 0x%07x match %-5s comp 0x%-4x kind 0x%x c %d tok %08x %s" % (
            e["k"], e["off"], e["num"] if e["num"] != 0xFFFF else "-", e["comp"], e["kind"], e["c"], e["tok"],
            ("%s %s-%s" % (x["date"], calmap.name(cl, x["home"]), calmap.name(cl, x["away"]))) if x else ""))


def cmd_watch(secs, outf):
    from dualml import process
    pid = process.find_pid()
    if not pid:
        raise SystemExit("game not running")
    out = open(outf, "a", encoding="utf-8") if outf else None

    def say(s):
        print(s, flush=True)
        if out:
            out.write(s + "\n")
            out.flush()
    with process.GameProcess(pid) as p:
        bases = [b for b in p.find_blocks() if (lambda k: k is not None and blockmap.is_consistent(k))(p.read_block(b))]
        if len(bases) != 1:
            raise SystemExit("loaded Master League blocks: %d" % len(bases))
        base = bases[0]
        t0 = time.perf_counter()
        last, n, lastt = None, 0, t0
        while time.perf_counter() - t0 < secs:
            raw = p.read(base + DATE_AREA, 12)
            n += 1
            if raw != last:
                now = time.perf_counter()
                y, m, d = struct.unpack_from("<HBB", raw, 8)
                say("%s +%7.3f s (dt %6.3f, reads %d)  %04d-%02d-%02d  raw %s" % (
                    datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3], now - t0, now - lastt, n,
                    y, m, d, raw.hex()))
                last, lastt = raw, now
        say("end: %d reads in %.1f s (%.2f ms per read)" % (n, secs, secs * 1000 / max(n, 1)))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "date":
        cmd_date(calmap.load(argv[1]))
    elif argv[0] == "next":
        cmd_next(calmap.load(argv[1]), int(argv[2]) if len(argv) > 2 else 8)
    elif argv[0] == "watch":
        rest = [a for a in argv[1:] if not a.startswith("--")]
        outf = argv[argv.index("--out") + 1] if "--out" in argv else None
        rest = [a for a in rest if a != outf]
        cmd_watch(float(rest[0]) if rest else 60.0, outf)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
