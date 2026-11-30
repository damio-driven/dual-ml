"""Season-change transplant on the slave side (spike, stage 6b). Probe tool,
test careers only.

    python -I tools\\ssntransplant.py SRC [--timestate] [--extra FILE]
                                       [--keep-daycal] [--pre PRE.bin.z --write]
    python -I tools\\ssntransplant.py cand BEFORE AFTER SRC [--gap N]
    python -I tools\\ssntransplant.py daycal DUMP [TOKEN]

Transplant (first form). SRC = dump of the master world at a date >= the live
world's date (the same date for test T1, a later one for T2/T3). The live
world (the slave, another user club) receives SRC's whole block except:

- tail 0x1642A30-0x1880000 (user/session region: user club, budget, user
  tables, messages ...) and the user formation 0x0CB7000-0x0CB8000: kept
  from the live world (stage 3 overlay);
- the user markers of both user clubs' records (+0x28C..+0x293,
  +0x41C..+0x41F): kept from the live world (stage 3);
- the live heap pointer 0x1877070 (8 bytes): never written.

Unlike trtransplant.py/tmtransplant.py the user league calendar is NOT kept
from the live world: at the season change the slave's own calendar is its
own new draw (or the old season's), so the NEW season comes from SRC:

- the user league (the competition where the live user club has >= 30
  matches in SRC's matchday array) is SRC's calendar reordered "user
  first" for the live user club (calwrite.py --user-first logic: home/away
  swapped between record 0 and the user's record in each matchday; detail
  records: +0x0C..+0x1B swapped; the result part from +0x1C stays with
  the record, so this is right only while the league has no played match,
  i.e. at the season change - not for a jump inside a season);
- the order list 0x0C15820 (20 tokens) is SRC's with the two user clubs'
  tokens swapped (live user first);
- date 0x1642A2C..0x1642A38 from SRC;
- --timestate: the 9 tail ranges of tmtransplant.TIMESTATE from SRC;
- --extra FILE: more ranges from SRC, one "0xLO 0xHI" per line (# comments);
- the user day calendar 0x1642A40 (365 x 0x10) is rebuilt for the live user
  club from the new world's detail records, ONLY with matches dated inside
  the current season (01/07/Y .. 30/06/Y+1); --keep-daycal: leave it.

Without --write: dry run. With --write: the whole live block is saved to
PRE first (must not exist), then only differing ranges are written and read
back. The league rows outside the block are not written (reswrite.py ext).

cand: tail bytes (0x1642A30-0x1880000) that changed between BEFORE and AFTER
(the slave's own advance) AND are equal in AFTER and SRC (master at the same
date as AFTER): time-state candidates (stage 4 method). Prints merged ranges.

daycal: list the non-empty entries of the user day calendar of a dump, and
compare them with the table rebuilt from its own detail records.
"""
import ctypes
import datetime
import os
import struct
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import caldump  # noqa: E402
import trtransplant  # noqa: E402
import tmtime  # noqa: E402
import tmtransplant  # noqa: E402
from calmap import blockmap  # noqa: E402
from dualml import blockwrite, process  # noqa: E402

TAIL = (0x1642A30, 0x1880000)
FORMATION = (0x0CB7000, 0x0CB8000)
ORDER = (0x0C15820, 0x0C15870)
DATE = tmtransplant.DATE
DAYCAL, DAYCAL_N, EMPTY = tmtransplant.DAYCAL, tmtransplant.DAYCAL_N, tmtransplant.EMPTY
DB, DS = calmap.DETAIL_BASE, calmap.DETAIL_SIZE


def cur_date(blk):
    return tmtime.date_fields(blk)["date"]


def season_window(d):
    y = d.year if d.month >= 7 else d.year - 1
    return datetime.date(y, 7, 1), datetime.date(y + 1, 6, 30)


def user_league(blk, tok):
    for comp, mds in calmap.by_comp(blk).items():
        if sum(1 for m in mds for r in m["recs"] if tok in (r["home"], r["away"])) >= 30:
            return comp, mds
    return None, None


def user_first(new, mds, tok):
    """Reorder SRC's league in `new` so that tok's match is record 0."""
    moved = 0
    for m in mds:
        recs = m["recs"]
        idx = [k for k, r in enumerate(recs) if tok in (r["home"], r["away"])]
        if not idx or idx[0] == 0:
            continue
        k = idx[0]
        a = m["off"] + 4
        b = m["off"] + 4 + k * calmap.REC_SIZE
        ta, tb = bytes(new[a:a + 8]), bytes(new[b:b + 8])
        new[a:a + 8], new[b:b + 8] = tb, ta
        x = DB + recs[0]["num"] * DS
        y = DB + recs[k]["num"] * DS
        dx, dy = bytes(new[x + 0x0C:x + 0x1C]), bytes(new[y + 0x0C:y + 0x1C])
        new[x + 0x0C:x + 0x1C], new[y + 0x0C:y + 0x1C] = dy, dx
        moved += 1
    return moved


def day_index(dt):
    """Index used by the game: day of year in a 365-day year (seen: 2028
    dates after February use the non-leap index; 29/02 itself not seen)."""
    d = min(dt.day, 28) if dt.month == 2 else dt.day
    return (datetime.date(2027, dt.month, d) - datetime.date(2027, 1, 1)).days


def build_daycal(blk, tok):
    """{day index: entry} for tok from blk's detail records. Per index: the
    earliest match dated today or later; if none, the latest past match of
    the current season (01/07 .. today)."""
    today = cur_date(blk)
    lo, _ = season_window(today)
    fut, past = {}, {}
    for x in tmtime.user_matches(blk, tok, unplayed=False):
        dt = x["dt"]
        k = day_index(dt)
        e = struct.pack("<HHIII", x["num"], x["comp"], x["rnd"], 2, tok)
        if dt >= today:
            if k not in fut or dt < fut[k][0]:
                fut[k] = (dt, e)
        elif dt >= lo:
            if k not in past or dt > past[k][0]:
                past[k] = (dt, e)
    out = {k: v[1] for k, v in past.items()}
    out.update({k: v[1] for k, v in fut.items()})
    return out


def daycal_entries(blk):
    return tmtransplant.daycal_entries(blk)


def rebuild_daycal(new, tok):
    old = daycal_entries(new)
    built = build_daycal(bytes(new), tok)
    for k in range(DAYCAL_N):
        o = DAYCAL + k * 16
        e = built.get(k)
        if e is None:
            cur = bytes(new[o:o + 16])
            if cur != EMPTY and struct.unpack_from("<H", cur, 0)[0] == 0xFFFF:
                continue  # non-match entry (cup round not drawn yet): keep
            new[o:o + 16] = EMPTY
        else:
            new[o:o + 16] = e
    return old, daycal_entries(new)


def read_extra(path):
    rr = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.split("#")[0].strip()
            if line:
                a, b = line.split()[:2]
                rr.append((int(a, 16), int(b, 16)))
    return rr


def build(src, live, timestate, extra, daycal):
    lu, su = blockmap.user_club_token(live), blockmap.user_club_token(src)
    new = bytearray(src)
    notes = []
    for lo, hi in (TAIL, FORMATION):
        new[lo:hi] = live[lo:hi]
    for t in (lu, su):
        cb = trtransplant.club_base(t)
        new[cb + 0x28C:cb + 0x294] = live[cb + 0x28C:cb + 0x294]
        new[cb + 0x41C:cb + 0x420] = live[cb + 0x41C:cb + 0x420]
    new[trtransplant.PTR[0]:trtransplant.PTR[1]] = live[trtransplant.PTR[0]:trtransplant.PTR[1]]
    # new season's user league from SRC, user first for the live user club
    comp, mds = user_league(src, lu)
    if comp is None:
        notes.append("WARNING: live user club has no league in SRC's matchday array")
    else:
        n = user_first(new, mds, lu)
        notes.append("user league 0x%x from SRC, %d matchdays, %d reordered user-first" % (comp, len(mds), n))
    # order list: SRC's with the two user tokens swapped
    lst = list(struct.unpack_from("<20I", src, ORDER[0]))
    if lu in lst and su in lst:
        i, j = lst.index(lu), lst.index(su)
        lst[i], lst[j] = lst[j], lst[i]
        new[ORDER[0]:ORDER[0] + 80] = struct.pack("<20I", *lst)
        notes.append("order list: SRC's, tokens swapped (live user at %d -> %d)" % (i, j))
    else:
        notes.append("WARNING: order list: user tokens not both in SRC's list (live %s, src %s)" % (lu in lst, su in lst))
    new[DATE[0]:DATE[1]] = src[DATE[0]:DATE[1]]
    if timestate:
        for lo, hi in tmtransplant.TIMESTATE:
            new[lo:hi] = src[lo:hi]
        notes.append("time state: %d ranges from SRC" % len(tmtransplant.TIMESTATE))
    for lo, hi in extra:
        new[lo:hi] = src[lo:hi]
    if extra:
        notes.append("extra: %d ranges, %d bytes from SRC" % (len(extra), sum(h - l for l, h in extra)))
    if daycal:
        old, now = rebuild_daycal(new, lu)
        ch = sorted(k for k in set(old) | set(now) if old.get(k) != now.get(k))
        notes.append("day calendar: %d entries before, %d after, %d changed" % (len(old), len(now), len(ch)))
    return bytes(new), notes


def cmd_transplant(argv):
    args = [a for a in argv if not a.startswith("--")]
    pre = argv[argv.index("--pre") + 1] if "--pre" in argv else None
    extra_f = argv[argv.index("--extra") + 1] if "--extra" in argv else None
    args = [a for a in args if a not in (pre, extra_f)]
    src = calmap.load(args[0])
    pid, base, live = trtransplant.live_block()
    cl = blockmap.clubs(live)
    lu, su = blockmap.user_club_token(live), blockmap.user_club_token(src)
    print("live: %s %s   src: %s %s" % (cl[lu].name, cur_date(live), cl[su].name, cur_date(src)))
    if lu == su:
        raise SystemExit("same user club in both worlds")
    if cur_date(src) < cur_date(live):
        raise SystemExit("src is earlier than live")
    extra = read_extra(extra_f) if extra_f else []
    new, notes = build(src, live, "--timestate" in argv, extra, "--keep-daycal" not in argv)
    for n in notes:
        print(n)
    rr = caldump.merge(caldump.ranges(live, new), 16)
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
            ok = k.WriteProcessMemory(h, ctypes.c_void_p(base + s), new[s:e], e - s, ctypes.byref(n))
            if not ok or n.value != e - s:
                bad += 1
    finally:
        k.CloseHandle(h)
    with process.GameProcess(pid) as p:
        back = p.read_block(base)
    diff = caldump.ranges(back, new)
    print("write failures: %d; read-back differs in %d ranges" % (bad, len(diff)))
    with open(pre.replace("_pre", "_written") if "_pre" in pre else pre + ".written", "wb") as f:
        f.write(zlib.compress(new, 6))
    return 0


def cmd_cand(argv):
    gap = int(argv[argv.index("--gap") + 1]) if "--gap" in argv else 4
    args = [a for a in argv if not a.startswith("--") and a != str(gap)]
    before, after, src = (calmap.load(a) for a in args[:3])
    lo, hi = TAIL
    idx = [i for i in range(lo, hi) if before[i] != after[i] and after[i] == src[i]
           and not (trtransplant.PTR[0] <= i < trtransplant.PTR[1])]
    rr = []
    for i in idx:
        if rr and i - rr[-1][1] <= gap:
            rr[-1][1] = i + 1
        else:
            rr.append([i, i + 1])
    print("before %s  after %s  src %s" % (cur_date(before), cur_date(after), cur_date(src)))
    print("candidate bytes: %d in %d ranges (gap %d)" % (len(idx), len(rr), gap))
    for s, e in rr:
        print("0x%07x 0x%07x  # %3d  before %s  after %s" % (
            s, e, e - s, before[s:e].hex()[:32], after[s:e].hex()[:32]))
    return 0


def cmd_daycal(argv):
    blk = calmap.load(argv[0])
    tok = int(argv[1], 16) if len(argv) > 1 else blockmap.user_club_token(blk)
    cl = blockmap.clubs(blk)
    have = daycal_entries(blk)
    built = build_daycal(blk, tok)
    print("date %s  user %s  entries %d  rebuilt %d" % (cur_date(blk), calmap.name(cl, tok), len(have), len(built)))
    for k in sorted(set(have) | set(built)):
        e = have.get(k)
        s = "-" if e is None else "#%d c0x%x r%d" % (struct.unpack_from("<H", e, 0)[0], struct.unpack_from("<H", e, 2)[0],
                                                     struct.unpack_from("<I", e, 4)[0])
        b = built.get(k)
        t = "-" if b is None else "#%d c0x%x" % struct.unpack_from("<HH", b, 0)
        flag = "" if (e == b) else "   <-- differs"
        print("day %3d  have %-22s rebuilt %-16s%s" % (k, s, t, flag))
    return 0


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "cand":
        return cmd_cand(argv[1:])
    if argv[0] == "daycal":
        return cmd_daycal(argv[1:])
    return cmd_transplant(argv)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
