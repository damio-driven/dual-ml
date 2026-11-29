"""Write one competition's calendar from a dump into the running game
(spike, stage 1: calendars). Probe tool, test careers only.

    python -I tools\\calwrite.py SRC COMP --pre PRE.bin.z [--details] [--user-first] [--write]

SRC    dump (.bin / .bin.z) of the world whose calendar is copied (the master)
COMP   competition code (0x12 = Serie A)
--pre  where the whole live block is saved before any write (required; the
       file must not exist)
--details     also copy the per-match detail records (table at DETAIL_BASE,
              DETAIL_SIZE bytes per match number: number, competition,
              date, kick-off time, home, away, events)
--user-first  reorder each matchday so that the match of the LIVE world's
              user club is the first record (probe b): the pairings (home,
              away and, with --details, flag/time/home/away of the detail
              record) are swapped between record 0 and the user's record;
              match numbers and slot fields stay where they are
--write       actually write; without it: dry run (prints what would change)

Checks before writing: the live block has exactly the same matchday layout
for COMP (offsets and competition codes) and the same date as SRC. After
writing, every range is read back and compared.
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
from calmap import blockmap  # noqa: E402
from dualml import blockwrite, process  # noqa: E402

DETAIL_BASE = calmap.DETAIL_BASE
DETAIL_SIZE = calmap.DETAIL_SIZE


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


def build(src, live, comp, details, user_first):
    """New bytes for the ranges: list of (offset, bytes)."""
    ms = calmap.by_comp(src).get(comp)
    ml = calmap.by_comp(live).get(comp)
    if not ms or not ml or [m["off"] for m in ms] != [m["off"] for m in ml]:
        raise SystemExit("matchday layout differs between SRC and live for comp 0x%x" % comp)
    lo, hi = ms[0]["off"], ms[-1]["off"] + calmap.MD_SIZE
    cal = bytearray(src[lo:hi])
    nums = sorted(r["num"] for m in ms for r in m["recs"])
    dlo = DETAIL_BASE + nums[0] * DETAIL_SIZE
    dhi = DETAIL_BASE + (nums[-1] + 1) * DETAIL_SIZE
    det = bytearray(src[dlo:dhi])
    for n in nums:
        o = (n - nums[0]) * DETAIL_SIZE
        got = struct.unpack_from("<IH", det, o)
        if got != (n, comp):
            raise SystemExit("detail record %d: unexpected head %r" % (n, got))
    if user_first:
        user = blockmap.user_club_token(live)
        moved = 0
        for m in ms:
            recs = m["recs"]
            idx = [k for k, r in enumerate(recs) if user in (r["home"], r["away"])]
            if not idx or idx[0] == 0:
                continue
            k = idx[0]
            a = m["off"] + 4 - lo
            b = m["off"] + 4 + k * calmap.REC_SIZE - lo
            # swap home/away tokens (8 bytes) of record 0 and record k
            cal[a:a + 8], cal[b:b + 8] = cal[b:b + 8], cal[a:a + 8]
            if details:
                n0, nk = recs[0]["num"], recs[k]["num"]
                x = (n0 - nums[0]) * DETAIL_SIZE
                y = (nk - nums[0]) * DETAIL_SIZE
                # +0x0C flag, +0x10 kick-off, +0x14 home, +0x18 away
                det[x + 0x0C:x + 0x1C], det[y + 0x0C:y + 0x1C] = det[y + 0x0C:y + 0x1C], det[x + 0x0C:x + 0x1C]
            moved += 1
        print("user-first: %d matchdays reordered" % moved)
    out = [(lo, bytes(cal))]
    if details:
        out.append((dlo, bytes(det)))
    return out


def ndiff(a, b):
    return sum(1 for x, y in zip(a, b) if x != y)


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    flags = [a for a in argv if a.startswith("--")]
    if len(args) < 2 or "--pre" not in argv:
        print(__doc__)
        return 2
    pre = argv[argv.index("--pre") + 1]
    args = [a for a in args if a != pre]
    src = calmap.load(args[0])
    comp = calmap.parse_comp(args[1])
    pid, base, live = live_block()
    cl = blockmap.clubs(live)
    print("live: %s %s  base 0x%x" % (cl[blockmap.user_club_token(live)].name,
                                      blockmap.current_date(live), base))
    print("src:  %s %s" % (cl[blockmap.user_club_token(src)].name, blockmap.current_date(src)))
    if blockmap.current_date(live) != blockmap.current_date(src):
        raise SystemExit("dates differ: not writing")
    plan = build(src, live, comp, "--details" in flags, "--user-first" in flags)
    total = 0
    for off, data in plan:
        d = ndiff(live[off:off + len(data)], data)
        total += d
        print("range 0x%07x-0x%07x (%d bytes): %d bytes differ from live" % (off, off + len(data), len(data), d))
    if "--write" not in flags:
        print("dry run: nothing written")
        return 0
    if os.path.exists(pre):
        raise SystemExit("pre-write dump exists: " + pre)
    with open(pre, "wb") as f:
        f.write(zlib.compress(live, 6))
    print("pre-write block saved:", pre)
    k = blockwrite._real_kernel32()
    h = k.OpenProcess(blockwrite.ACCESS, False, pid)
    if not h:
        raise SystemExit("OpenProcess for writing failed: %d" % ctypes.get_last_error())
    try:
        for off, data in plan:
            n = ctypes.c_size_t(0)
            ok = k.WriteProcessMemory(h, ctypes.c_void_p(base + off), data, len(data), ctypes.byref(n))
            print("write 0x%07x: ok=%s written=%d" % (off, bool(ok), n.value))
    finally:
        k.CloseHandle(h)
    with process.GameProcess(pid) as p:
        for off, data in plan:
            back = p.read(base + off, len(data))
            print("read-back 0x%07x: %s" % (off, "equal" if back == data else "DIFFERENT"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
