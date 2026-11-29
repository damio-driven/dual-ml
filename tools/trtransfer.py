"""Replicate one AI-AI transfer or loan of another world in the running game
(spike, stage 3). Probe tool, test careers only.

    python -I tools\\trtransfer.py SRC PLAYER_ID [--force] [--pre PRE.bin.z --write]

SRC   dump of the world where the move happened (the master), same date.

What is written (measured in stage 3, see docs/re-notes.md "trapianto del
mondo e trasferimenti IA"):
  player record (0x17C from 0x40, same slot in both worlds):
    +0xFC  club token            +0x108 contract end (u16 y, u8 m, u8 d)
    +0x12C u32 (changes with a permanent move: wage or value, inferred)
    +0x130 previous club token (0xFFFFFFFF = none)
    +0x134 club at season start (copied as is, does not change)
    +0x138 date of the move (permanent move / free signing)
    +0x13C loan end date (0x0000FFFF = no loan)
    +0x10C bits 0-5 (bits 4-5 set after a move, meaning unknown; bits 6+
           = appearances, left as in the live world)
    +0x11A u8 (06 -> 01 on loans, meaning unknown)
  club records (0xADF4CC + index * 0x690): squad list at +0x14C, 40
  entries of (u32 record slot, u32 player id), free entries (0xFFFF, 0);
  u8 squad count at +0x426 (the load only reads that many entries);
  u16 per entry at +0x294 (shirt numbers, parallel to the list: inferred):
    old club: the entry is removed, the following ones move up, count - 1
    new club: the entry is added in the first free place, count + 1, shirt
              number taken from SRC (the number the new club gave him there)
  (first version without the count: at the next load both moved players
  became free agents and a phantom record after the array got a club)
Not written: line-up bytes of the club records (+0x294...), team sheets,
budgets, transfer news (outside the block), messages.

Checks: same date; the player's club in the live world must be the club the
SRC record names as previous club (+0x130), unless --force.
Without --write: dry run. With --write: the whole live block is saved to PRE
first (file must not exist), then the changed ranges are written and read
back.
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
import trtransplant  # noqa: E402
from calmap import blockmap  # noqa: E402
from dualml import blockwrite, process  # noqa: E402

PB, PS = 0x40, 0x17C
CB, CS = 0xADF4CC, 0x690
SQ_OFF, SQ_N = 0x14C, 40
SHIRT_OFF, COUNT_OFF = 0x294, 0x426
FREE = 0xFFFFFFFF
COPY_FIELDS = [(0xFC, 4), (0x108, 4), (0x12C, 4), (0x130, 4), (0x134, 4), (0x138, 4), (0x13C, 4), (0x11A, 1)]


def squad(blk, tok):
    base = CB + (tok & 0x3FFF) * CS + SQ_OFF
    return [struct.unpack_from("<II", blk, base + 8 * k) for k in range(SQ_N)], base


def pack_squad(entries):
    out = bytearray()
    for s, i in entries:
        out += struct.pack("<II", s, i)
    return bytes(out)


def plan(src, live, pid_):
    ixs = {struct.unpack_from("<I", src, PB + s * PS)[0]: s for s in range(26475)}
    s = ixs.get(pid_)
    if s is None or struct.unpack_from("<I", live, PB + s * PS)[0] != pid_:
        raise SystemExit("player %d not at the same record slot in both worlds" % pid_)
    o = PB + s * PS
    old = struct.unpack_from("<I", live, o + 0xFC)[0]
    new = struct.unpack_from("<I", src, o + 0xFC)[0]
    prev = struct.unpack_from("<I", src, o + 0x130)[0]
    rec = bytearray(live[o:o + PS])
    for k, n in COPY_FIELDS:
        rec[k:k + n] = src[o + k:o + k + n]
    v_live = struct.unpack_from("<H", live, o + 0x10C)[0]
    v_src = struct.unpack_from("<H", src, o + 0x10C)[0]
    struct.pack_into("<H", rec, 0x10C, (v_live & ~0x3F) | (v_src & 0x3F))
    writes = [(o, bytes(rec))]
    info = {"slot": s, "old": old, "new": new, "prev": prev}
    if old != FREE:
        ent, base = squad(live, old)
        if (s, pid_) not in ent:
            raise SystemExit("player not in the old club's squad list")
        k = ent.index((s, pid_))
        keep = [e for e in ent if e != (s, pid_)]
        keep.append((0xFFFF, 0))
        writes.append((base, pack_squad(keep)))
        cb = base - SQ_OFF
        sh = list(struct.unpack_from("<40H", live, cb + SHIRT_OFF))
        sh = sh[:k] + sh[k + 1:] + [0]
        writes.append((cb + SHIRT_OFF, struct.pack("<40H", *sh)))
        writes.append((cb + COUNT_OFF, bytes([live[cb + COUNT_OFF] - 1])))
    if new != FREE:
        ent, base = squad(live, new)
        if (s, pid_) in ent:
            raise SystemExit("player already in the new club's squad list")
        free = [k for k, e in enumerate(ent) if e[0] == 0xFFFF]
        if not free:
            raise SystemExit("new club's squad list is full")
        ent[free[0]] = (s, pid_)
        writes.append((base, pack_squad(ent)))
        cb = base - SQ_OFF
        se, _ = squad(src, new)
        num = 0
        if (s, pid_) in se:
            num = struct.unpack_from("<H", src, cb + SHIRT_OFF + 2 * se.index((s, pid_)))[0]
        sh = list(struct.unpack_from("<40H", live, cb + SHIRT_OFF))
        sh[free[0]] = num
        writes.append((cb + SHIRT_OFF, struct.pack("<40H", *sh)))
        writes.append((cb + COUNT_OFF, bytes([live[cb + COUNT_OFF] + 1])))
        info["shirt"] = num
    return writes, info


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in argv if not a.startswith("--")]
    pre = argv[argv.index("--pre") + 1] if "--pre" in argv else None
    args = [a for a in args if a != pre]
    if len(args) != 2:
        print(__doc__)
        return 2
    src = calmap.load(args[0])
    pid_ = int(args[1])
    gpid, base, live = trtransplant.live_block()
    cl = blockmap.clubs(live)
    if blockmap.current_date(live) != blockmap.current_date(src):
        raise SystemExit("dates differ: not writing")
    writes, info = plan(src, live, pid_)

    def nm(t):
        return "free" if t == FREE else cl[t].name
    print("player %d slot %d: live club %s -> %s (src previous club %s)" % (
        pid_, info["slot"], nm(info["old"]), nm(info["new"]), nm(info["prev"])))
    if info["prev"] != info["old"] and "--force" not in argv:
        raise SystemExit("live club is not the src previous club: not writing (use --force)")
    for off, data in writes:
        d = [i for i in range(len(data)) if live[off + i] != data[i]]
        print("  0x%07x len %3d: %d bytes differ (%s)" % (off, len(data), len(d), caldump.area(off)))
    if "--write" not in argv:
        print("dry run: nothing written")
        return 0
    if not pre or os.path.exists(pre):
        raise SystemExit("--pre FILE required and must not exist")
    with open(pre, "wb") as f:
        f.write(zlib.compress(live, 6))
    print("pre-write block saved:", pre)
    k = blockwrite._real_kernel32()
    h = k.OpenProcess(blockwrite.ACCESS, False, gpid)
    try:
        for off, data in writes:
            n = ctypes.c_size_t(0)
            k.WriteProcessMemory(h, ctypes.c_void_p(base + off), data, len(data), ctypes.byref(n))
    finally:
        k.CloseHandle(h)
    with process.GameProcess(gpid) as p:
        for off, data in writes:
            print("read-back 0x%07x: %s" % (off, "equal" if p.read(base + off, len(data)) == data else "DIFFERENT"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
