"""The coach's season record and club-spell record, written on the game
(spike, stage 15). Test careers only. Writes into the LIVE block only, after
the whole block is saved (lpsync.write_live: --pre FILE, read back).

    python -I tools\\ptrank.py check
        print the raw bytes the offline-3 report names in the live block:
        +0x17B59FC (user token), +0x17B5A00.. the 15 result entries,
        +0x17B5794.. the club-spell record.

    python -I tools\\ptrank.py set OFF OLD NEW [OFF OLD NEW ...] --pre FILE [--write]
        OFF = block offset (hex), OLD / NEW = hex bytes of equal length.
        Refuses when the live bytes at OFF are not OLD. Without --write:
        dry run. Example (offline-3 §5):
        ptrank.py set 17b5a13 20 16 --pre dumps15\\S_rank_pre.bin.z --write

Paths are absolute or relative to the working directory.
"""
import os
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

SEASON, ENTRIES, SPELL = 0x17B59F4, 0x17B5A00, 0x17B5794


def opt(argv, name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default


def hx(b):
    return b.hex()


def cmd_check(argv):
    import trtransplant
    pid, base, blk = trtransplant.live_block()
    print("pid %d block 0x%x" % (pid, base))
    print("season  +0x%x: %s %s token %s" % (SEASON, hx(blk[SEASON:SEASON + 4]), hx(blk[SEASON + 4:SEASON + 8]),
                                            hx(blk[SEASON + 8:SEASON + 12])))
    for i in range(15):
        o = ENTRIES + 12 * i
        e = blk[o:o + 12]
        if e[:4] == b"\xff\xff\xff\xff":
            break
        print("entry %2d +0x%x: %s %s %s" % (i, o, hx(e[:4]), hx(e[4:8]), hx(e[8:12])))
    s = blk[SPELL:SPELL + 0x20]
    print("spell   +0x%x: %s" % (SPELL, " ".join(hx(s[i:i + 4]) for i in range(0, 0x20, 4))))


def cmd_set(argv):
    import trtransplant
    import lpsync
    args = [a for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] != "--pre")]
    if len(args) % 3:
        raise SystemExit("need OFF OLD NEW triples")
    pid, base, blk = trtransplant.live_block()
    nb = bytearray(blk)
    for i in range(0, len(args), 3):
        off = int(args[i], 16)
        old, new = bytes.fromhex(args[i + 1]), bytes.fromhex(args[i + 2])
        if len(old) != len(new):
            raise SystemExit("OLD and NEW differ in length at 0x%x" % off)
        cur = bytes(blk[off:off + len(old)])
        if cur != old:
            raise SystemExit("live +0x%x = %s, expected %s: nothing written" % (off, hx(cur), hx(old)))
        nb[off:off + len(new)] = new
        print("+0x%x: %s -> %s" % (off, hx(old), hx(new)))
    if "--write" not in argv:
        print("dry run: nothing written")
        return
    lpsync.write_live(pid, base, blk, nb, opt(argv, "--pre"))


def main(argv):
    if not argv or argv[0] not in ("check", "set"):
        print(__doc__)
        return 2
    {"check": cmd_check, "set": cmd_set}[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
