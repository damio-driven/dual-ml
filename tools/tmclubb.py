"""Write club B's own part from the slave into the master (spike, stage 4,
part 3). Probe tool, test careers only.

    python -I tools\\tmclubb.py SRC TOKEN [--no-players] [--no-club]
                              [--pre PRE.bin.z --write]

SRC    dump of the slave (the world where TOKEN is the user club)
TOKEN  club B's token (hex), e.g. 0x00500016 (Cagliari)

Copied from SRC into the live world (the master):
- players: the WHOLE player record (0x17C) of every player whose club
  (+0xFC) is TOKEN in SRC or in the live world (so a player released or sold
  by B in the slave gets his new record too)
- club record of TOKEN: +0x14C..+0x28C (squad list 40 x (slot, id), line-up
  data) and +0x294..+0x2EC (u16 x 40 shirt numbers, more line-up data) and
  the squad count byte +0x426; NOT the user markers +0x28C..+0x293 and
  +0x41C..+0x41F, NOT the table rows from +0x2EC (use reswrite.py for the
  results and the table)
The team sheet (0x0C36000...) is not written: its layout for one club is not
known.

Without --write: dry run with the list of players. With --write: whole block
saved to PRE first, then the differing ranges are written and read back.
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
import reswrite  # noqa: E402
import trworld  # noqa: E402
from calmap import blockmap  # noqa: E402
from dualml import blockwrite, process  # noqa: E402

PB, PS, NP = 0x40, 0x17C, 26475
CB, CS = 0xADF4CC, 0x690
CLUB_RANGES = [(0x14C, 0x28C), (0x294, 0x2EC), (0x426, 0x427)]


def club_of(blk, s):
    return struct.unpack_from("<I", blk, PB + s * PS + 0xFC)[0]


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in argv if not a.startswith("--")]
    pre = reswrite.opt(argv, "--pre")
    args = [a for a in args if a != pre]
    if len(args) < 2:
        print(__doc__)
        return 2
    src = calmap.load(args[0])
    tok = int(args[1], 16)
    pid, base, live = reswrite.live_block()
    cl = blockmap.clubs(live)
    print("live: %s %s   src: %s %s   club B: %s" % (
        cl[blockmap.user_club_token(live)].name, blockmap.current_date(live),
        cl[blockmap.user_club_token(src)].name, blockmap.current_date(src), calmap.name(cl, tok)))
    new = bytearray(live)
    if "--no-players" not in argv:
        slots = sorted(s for s in range(NP) if tok in (club_of(src, s), club_of(live, s)))
        for s in slots:
            o = PB + s * PS
            if trworld.pid(src, s) != trworld.pid(live, s):
                raise SystemExit("slot %d holds another player in src" % s)
            nd = sum(1 for k in range(PS) if src[o + k] != live[o + k])
            if nd:
                print("  player %5d %-24s club live %-20s -> src %-20s  %3d bytes" % (
                    s, trworld.pname(live, s), calmap.name(cl, club_of(live, s)),
                    calmap.name(cl, club_of(src, s)), nd))
            new[o:o + PS] = src[o:o + PS]
        print("players: %d records" % len(slots))
    if "--no-club" not in argv:
        cb = CB + (tok & 0x3FFF) * CS
        for lo, hi in CLUB_RANGES:
            new[cb + lo:cb + hi] = src[cb + lo:cb + hi]
        print("club record: squad count live %d -> src %d" % (live[cb + 0x426], src[cb + 0x426]))
    rs = caldump.merge(caldump.ranges(live, bytes(new)), 16)
    print("ranges to write: %d, differing bytes: %d" % (len(rs), sum(1 for x, y in zip(live, new) if x != y)))
    if "--write" not in argv:
        print("dry run: nothing written")
        return 0
    if not pre or os.path.exists(pre):
        raise SystemExit("--pre FILE required and must not exist")
    with open(pre, "wb") as f:
        f.write(zlib.compress(live, 6))
    k = blockwrite._real_kernel32()
    h = k.OpenProcess(blockwrite.ACCESS, False, pid)
    try:
        for s, e in rs:
            n = ctypes.c_size_t(0)
            k.WriteProcessMemory(h, ctypes.c_void_p(base + s), bytes(new[s:e]), e - s, ctypes.byref(n))
    finally:
        k.CloseHandle(h)
    with process.GameProcess(pid) as p:
        bad = [s for s, e in rs if p.read(base + s, e - s) != bytes(new[s:e])]
    print("read-back:", "all equal" if not bad else "DIFFERENT")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
