"""World transplant with a user overlay (spike, stage 3). Probe tool, test
careers only.

    python -I tools\\trtransplant.py SRC [--drop ITEM,...] [--add ITEM,...]
                                      [--pre PRE.bin.z --write]

SRC   dump of the world that is copied (the master), same date as the game.
The live world (the slave, another user club) receives SRC's whole block
EXCEPT the overlay ranges, which keep the live (slave) bytes, and the live
heap pointer at 0x1877070 (8 bytes), which is never written.

Overlay items (name: ranges, reason) - see OVERLAY below. --drop removes
items (bisecting), --add adds optional items (OPTIONAL below).

Without --write: dry run, prints the overlay and how many bytes would be
written. With --write: the whole live block is saved to PRE first (file
must not exist), then only the differing ranges are written and read back.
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
from calmap import blockmap  # noqa: E402
from dualml import blockwrite, process  # noqa: E402

PTR = (0x1877070, 0x1877078)
CB, CS = 0xADF4CC, 0x690
PB, PS, NP = 0x40, 0x17C, 26475


def club_base(tok):
    return CB + (tok & 0x3FFF) * CS


def user_comp_ranges(live):
    """Matchday array and detail records of the live user club's league."""
    user = blockmap.user_club_token(live)
    comps = {}
    for comp, mds in calmap.by_comp(live).items():
        for m in mds:
            for r in m["recs"]:
                if user in (r["home"], r["away"]):
                    comps.setdefault(comp, 0)
                    comps[comp] += 1
    lg = [c for c, n in comps.items() if n >= 30]
    out = []
    for comp in lg:
        ms = calmap.by_comp(live)[comp]
        lo, hi = ms[0]["off"], ms[-1]["off"] + calmap.MD_SIZE
        nums = sorted(r["num"] for m in ms for r in m["recs"])
        out.append((lo, hi))
        out.append((calmap.DETAIL_BASE + nums[0] * calmap.DETAIL_SIZE,
                     calmap.DETAIL_BASE + (nums[-1] + 1) * calmap.DETAIL_SIZE))
    return out


def overlay_items(live, src):
    lu, su = blockmap.user_club_token(live), blockmap.user_club_token(src)
    items = {
        # date, user club token, objectives/events series, user-only tables
        # (training, development, contracts), budget, transfer list,
        # messages, news, user match lists ... up to the end of the block:
        # every user-club reference outside the calendar lies here
        "tail": ([(0x1642A30, 0x1880000)], "user/session region: user club, objectives, user-only tables, budget, contracts, messages"),
        "formation": ([(0x0CB7000, 0x0CB8000)], "user formation and tactics"),
        "league": (user_comp_ranges(live), "user league calendar (user match first) + its detail records (results already synced)"),
        "order": ([(0x0C15820, 0x0C15870)], "user league standings-order list (user first)"),
        "clubflags": ([(club_base(t) + 0x28C, club_base(t) + 0x294) for t in (lu, su)]
                      + [(club_base(t) + 0x41C, club_base(t) + 0x420) for t in (lu, su)],
                      "club records of both user clubs: +0x28C/+0x290 (manager: 0x2DB/-11 for the user club) and +0x41C (byte +0x41D = 0 for the user club)"),
    }
    optional = {
        "userplayers": ([(PB + s * PS, PB + (s + 1) * PS) for s in range(NP)
                         if struct.unpack_from("<I", live, PB + s * PS + 0xFC)[0] == lu],
                        "whole player records of the live user club's players (slave version)"),
        "usercontract": ([(PB + s * PS + 0x120, PB + s * PS + 0x128) for s in range(NP)
                          if struct.unpack_from("<I", live, PB + s * PS + 0xFC)[0] == lu],
                         "player +0x120..+0x127 (contract detail also in the user contracts table) of the live user club"),
        "userclub": ([(club_base(lu), club_base(lu) + CS)], "whole club record of the live user club"),
    }
    return items, optional


def build(src, live, drop, add):
    items, optional = overlay_items(live, src)
    for d in drop:
        items.pop(d)
    for a in add:
        items[a] = optional[a]
    new = bytearray(src)
    for name, (rs, why) in items.items():
        for lo, hi in rs:
            new[lo:hi] = live[lo:hi]
    new[PTR[0]:PTR[1]] = live[PTR[0]:PTR[1]]
    return bytes(new), items


def live_block():
    pid = process.find_pid()
    if not pid:
        raise SystemExit("game not running")
    with process.GameProcess(pid) as p:
        found = []
        for base in p.find_blocks():
            blk = p.read_block(base)
            if blk is not None and blockmap.is_consistent(blk):
                found.append((base, blk))
    if len(found) != 1:
        raise SystemExit("loaded Master League blocks: %d" % len(found))
    return pid, found[0][0], found[0][1]


def opt_list(argv, name):
    if name not in argv:
        return []
    return [x for x in argv[argv.index(name) + 1].split(",") if x]


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in argv if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    drop, add = opt_list(argv, "--drop"), opt_list(argv, "--add")
    pre = argv[argv.index("--pre") + 1] if "--pre" in argv else None
    args = [a for a in args if a not in (pre, ",".join(drop), ",".join(add))]
    src = calmap.load(args[0])
    pid, base, live = live_block()
    cl = blockmap.clubs(live)
    lu, su = blockmap.user_club_token(live), blockmap.user_club_token(src)
    print("live: %s %s   src: %s %s" % (cl[lu].name, blockmap.current_date(live), cl[su].name,
                                         blockmap.current_date(src)))
    if blockmap.current_date(live) != blockmap.current_date(src):
        raise SystemExit("dates differ: not writing")
    if lu == su:
        raise SystemExit("same user club in both worlds: this tool is for the other world")
    new, items = build(src, live, drop, add)
    for name, (rs, why) in items.items():
        n = sum(hi - lo for lo, hi in rs)
        d = sum(1 for lo, hi in rs for i in range(lo, hi) if src[i] != live[i]) if n < 0x300000 else -1
        print("overlay %-12s %3d ranges %8d bytes, %6s differ src/live  %s" % (name, len(rs), n, d, why))
    rr = caldump.merge(caldump.ranges(live, new), 16)
    nbytes = sum(e - s for s, e in rr)
    print("to write: %d ranges, %d bytes (merged gap 16); differing bytes live->new: %d" % (
        len(rr), nbytes, sum(1 for s, e in rr for i in range(s, e) if live[i] != new[i])))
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
    print("write failures: %d; read-back differs in %d ranges (%s)" % (
        bad, len(diff), ", ".join("0x%07x-0x%07x" % (s, e) for s, e in diff[:8])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
