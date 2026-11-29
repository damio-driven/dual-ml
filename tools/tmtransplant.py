"""Date-jump world transplant (spike, stage 4). Probe tool, test careers only.

    python -I tools\\tmtransplant.py SRC [--keep-date] [--no-daycal] [--timestate]
                                      [--user-results] [--pre PRE.bin.z --write]

Like trtransplant.py (stage 3: the live world - the slave, another user
club - receives SRC's whole block except the user overlay: tail from
0x1642A30, user formation 0x0CB7000, user league calendar + its detail
records, order list 0x0C15820, user markers in both user clubs' records; the
live heap pointer at 0x1877070 is never written), but SRC may be at a LATER
date than the live world (the master ahead in time):

- date: the 12 bytes at 0x1642A2C (u16 day-of-year 0-based, u16 year, u32
  days in the year, u16 y / u8 m / u8 d) are taken from SRC (the tail
  overlay would keep the slave's old date). --keep-date: do not.
- user day calendar (0x1642A40, one 0x10-byte entry per day of the year,
  index = day-of-year 0-based: u16 match number, u16 competition, u32 round,
  u32 2, u32 user token; empty = ffffffff 37 3 ffffffff): rebuilt for the
  live user club from the new world's detail records (every unplayed or
  played match of the user club, any competition, keyed by its date).
  --no-daycal: keep the slave's table as is.
- the user league's detail records are taken from SRC for the results
  (played flag +0x07 bit 0x40 and +0x1C..end: score and player entries) of
  matches NOT involving the live user club, paired by (round, home, away):
  the overlay keeps the slave's league calendar (user first), which would
  otherwise keep the slave's old (unplayed) state for the jumped days.
  The user club's own matches keep the live state (unplayed) unless
  --user-results is given (then they come from SRC too: the AI's result).
- --timestate: also take from SRC the few tail bytes listed in TIMESTATE
  (world time state kept in the tail: second date copies, deadline-day hours
  left, window flags). Added after the first date-jump probe hung.

Without --write: dry run. With --write: the whole live block is saved to PRE
first (file must not exist), then only differing ranges are written and read
back. The league table rows outside the block are NOT written here: run
reswrite.py ext COMP afterwards.
"""
import ctypes
import os
import struct
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import caldump  # noqa: E402
import resmap  # noqa: E402
import trtransplant  # noqa: E402
import tmtime  # noqa: E402
from calmap import blockmap  # noqa: E402
from dualml import blockwrite, process  # noqa: E402

DATE = (0x1642A2C, 0x1642A38)
DAYCAL = 0x1642A40
DAYCAL_N = 365  # days-in-year field at 0x1642A30 (365 in 2026/27); entry 365 is other data
EMPTY = struct.pack("<4I", 0xFFFFFFFF, 0x37, 3, 0xFFFFFFFF)
DB, DS = calmap.DETAIL_BASE, calmap.DETAIL_SIZE
# --timestate: tail bytes that a normal advance 31/08 -> 19/09 changed in the
# slave AND that are equal in the master at 19/09 (so world time state, not
# user data): a second date (0x1674DA4, 0x178948A), deadline-day hours left
# (0x1795DCC) and window flags (0x1795D50, 0x17894A8, 0x1789518), period
# records (0x1872AB7). Found by comparing dumps, meaning inferred.
TIMESTATE = [(0x1674DA4, 0x1674DA7), (0x178948A, 0x178948C), (0x17894A8, 0x17894A9),
             (0x17894C2, 0x17894C4), (0x1789518, 0x1789519), (0x1795D50, 0x1795D51),
             (0x1795DCC, 0x1795DCD), (0x182447D, 0x182447F), (0x1872AB7, 0x1872AC0)]


def daycal_entries(blk):
    out = {}
    for k in range(DAYCAL_N):
        e = blk[DAYCAL + k * 16:DAYCAL + (k + 1) * 16]
        if e != EMPTY:
            out[k] = e
    return out


def rebuild_daycal(new, tok):
    """Day calendar of user club `tok` from the detail records of `new`."""
    import datetime
    year = struct.unpack_from("<H", new, DATE[0] + 2)[0]
    old = daycal_entries(new)
    built = {}
    for x in tmtime.user_matches(new, tok, unplayed=False):
        dt = x["dt"]
        k = (dt - datetime.date(dt.year, 1, 1)).days
        # one season spans two years: the table is indexed by day of year
        if dt.year not in (year, year + 1):
            continue
        rnd = x["rnd"]
        built[k] = struct.pack("<HHIII", x["num"], x["comp"], rnd, 2, tok)
    for k in range(DAYCAL_N):
        o = DAYCAL + k * 16
        e = built.get(k)
        if e is None:
            # keep non-match entries (number 0xFFFF: cup round not drawn yet)
            cur = bytes(new[o:o + 16])
            num = struct.unpack_from("<H", cur, 0)[0]
            if cur != EMPTY and num == 0xFFFF:
                continue
            new[o:o + 16] = EMPTY
        else:
            # match of the user club on this day in the new world
            new[o:o + 16] = e
    return old, daycal_entries(new)


def copy_league_results(new, src, live, comp, user, user_results):
    isrc = resmap.pair_index(src, comp)
    ilive = resmap.pair_index(live, comp)
    n = 0
    for key, ds in isrc.items():
        md, h, a = key
        dl = ilive.get(key)
        if dl is None:
            continue
        if user in (h, a) and not user_results:
            continue
        os_, ol = DB + ds["num"] * DS, DB + dl["num"] * DS
        if src[os_ + 7] & 0x40 == live[ol + 7] & 0x40 and src[os_ + 0x1C:os_ + DS] == live[ol + 0x1C:ol + DS]:
            continue
        new[ol + 7] = (live[ol + 7] & ~0x40) | (src[os_ + 7] & 0x40)
        new[ol + 0x1C:ol + DS] = src[os_ + 0x1C:os_ + DS]
        n += 1
    return n


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in argv if not a.startswith("--")]
    pre = argv[argv.index("--pre") + 1] if "--pre" in argv else None
    args = [a for a in args if a != pre]
    if not args:
        print(__doc__)
        return 2
    src = calmap.load(args[0])
    pid, base, live = trtransplant.live_block()
    cl = blockmap.clubs(live)
    lu, su = blockmap.user_club_token(live), blockmap.user_club_token(src)
    print("live: %s %s   src: %s %s" % (cl[lu].name, blockmap.current_date(live), cl[su].name,
                                         blockmap.current_date(src)))
    if lu == su:
        raise SystemExit("same user club in both worlds")
    if blockmap.current_date(src) < blockmap.current_date(live):
        raise SystemExit("src is earlier than live: not a forward jump")
    new, items = trtransplant.build(src, live, [], [])
    new = bytearray(new)
    if "--keep-date" not in argv:
        new[DATE[0]:DATE[1]] = src[DATE[0]:DATE[1]]
        print("date taken from src:", blockmap.current_date(bytes(new)))
    if "--timestate" in argv:
        for lo, hi in TIMESTATE:
            new[lo:hi] = src[lo:hi]
        print("time-state bytes of the tail taken from src: %d ranges" % len(TIMESTATE))
    lg = [c for c, mds in calmap.by_comp(live).items()
          if sum(1 for m in mds for r in m["recs"] if lu in (r["home"], r["away"])) >= 30]
    for comp in lg:
        n = copy_league_results(new, src, live, comp, lu, "--user-results" in argv)
        print("league 0x%x: results copied from src into the user-first calendar: %d matches" % (comp, n))
    if "--no-daycal" not in argv:
        old, now = rebuild_daycal(new, lu)
        gone = sorted(set(old) - set(now))
        added = sorted(k for k in now if old.get(k) != now[k])
        print("day calendar: %d entries before, %d after; changed/added %d, removed %d" % (
            len(old), len(now), len(added), len(gone)))
        for k in added[:20]:
            num, comp = struct.unpack_from("<HH", now[k], 0)
            x = calmap.detail(bytes(new), num)
            print("   day %3d  #%-5d comp 0x%-4x %s %s - %s%s" % (k, num, comp, x["date"], calmap.name(cl, x["home"]),
                                                            calmap.name(cl, x["away"]),
                                                            "  (was #%d)" % struct.unpack_from("<H", old[k], 0)[0] if k in old else ""))
        for k in gone[:10]:
            print("   day %3d removed (was #%d)" % (k, struct.unpack_from("<H", old[k], 0)[0]))
    rr = caldump.merge(caldump.ranges(live, bytes(new)), 16)
    print("to write: %d ranges, %d bytes; differing bytes: %d" % (
        len(rr), sum(e - s for s, e in rr), sum(1 for s, e in rr for i in range(s, e) if live[i] != new[i])))
    if "--write" not in argv:
        print("dry run: nothing written")
        return 0
    if not pre or os.path.exists(pre):
        raise SystemExit("--pre FILE required and must not exist")
    with open(pre, "wb") as f:
        f.write(zlib.compress(live, 6))
    print("pre-write block saved:", pre)
    k = blockwrite._real_kernel32()
    h = k.OpenProcess(blockwrite.ACCESS, False, pid)
    if not h:
        raise SystemExit("OpenProcess for writing failed: %d" % ctypes.get_last_error())
    bad = 0
    try:
        for s, e in rr:
            n = ctypes.c_size_t(0)
            ok = k.WriteProcessMemory(h, ctypes.c_void_p(base + s), bytes(new[s:e]), e - s, ctypes.byref(n))
            if not ok or n.value != e - s:
                bad += 1
    finally:
        k.CloseHandle(h)
    with process.GameProcess(pid) as p:
        back = p.read_block(base)
    diff = caldump.ranges(back, bytes(new))
    print("write failures: %d; read-back differs in %d ranges" % (bad, len(diff)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
