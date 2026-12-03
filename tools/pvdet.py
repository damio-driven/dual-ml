"""Exchange two clubs' identities in the PLAYED match records of one league
(spike, stage 17, item A1: club B not last before the last matchday). Test
careers only; writes the block, never the outside region.

Same as `prdet.py swap`, but only for matches whose detail record is played
(flags +0x07 bit 0x40): the matches still to be played (the last matchday)
keep their clubs, so each club plays its own remaining fixtures.

    python -I tools\\pvdet.py swap TOK_A TOK_B --comp C --pre P [--write]
        live: in every played detail record of competition C (D(n)+0x00 == n,
        D(n)+0x04 == C, D(n)+0x07 & 0x40) the home (+0x14) and away (+0x18)
        tokens equal to A become B and vice versa; the same in the
        matchday-array records of competition C whose match number is such a
        played match. Goals, events and match numbers are not touched. Whole
        block saved to P first (lpsync.write_live), read back.
    python -I tools\\pvdet.py check SRC TOK_A TOK_B --comp C
        count the played / unplayed records of C holding A or B in SRC (a
        dump or 'live'), for checking before and after.
"""
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402

DB, DS = calmap.DETAIL_BASE, calmap.DETAIL_SIZE
NMATCH = (0x1600000 - DB) // DS


def opt(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def swap_in(new, off, a, b):
    t = struct.unpack_from("<I", new, off)[0]
    if t == a:
        struct.pack_into("<I", new, off, b)
        return 1
    if t == b:
        struct.pack_into("<I", new, off, a)
        return 1
    return 0


def played_set(blk, comp):
    out, unplayed = set(), set()
    for n in range(NMATCH):
        o = DB + n * DS
        if struct.unpack_from("<I", blk, o)[0] != n or struct.unpack_from("<H", blk, o + 4)[0] != comp:
            continue
        (out if blk[o + 7] & 0x40 else unplayed).add(n)
    return out, unplayed


def cmd_swap(argv):
    import lpsync
    import trtransplant
    a, b = int(argv[0], 16), int(argv[1], 16)
    comp = int(opt(argv, "--comp"), 0)
    pid, base, live = trtransplant.live_block()
    played, unplayed = played_set(live, comp)
    new = bytearray(live)
    nd = na = 0
    for n in sorted(played):
        o = DB + n * DS
        nd += swap_in(new, o + 0x14, a, b) + swap_in(new, o + 0x18, a, b)
    skipped = 0
    for md in calmap.matchdays(live):
        if md["comp"] != comp:
            continue
        for r in md["recs"]:
            if r["num"] in played:
                na += swap_in(new, r["off"], a, b) + swap_in(new, r["off"] + 4, a, b)
            elif (r["home"] in (a, b)) or (r["away"] in (a, b)):
                skipped += 1
    print("comp 0x%x: played %d, unplayed %d; detail tokens swapped: %d; array tokens swapped: %d; "
          "unplayed array records of A/B left as they are: %d" % (comp, len(played), len(unplayed), nd, na, skipped))
    if "--write" not in argv:
        print("dry run: nothing written")
        return
    lpsync.write_live(pid, base, live, new, opt(argv, "--pre"))


def cmd_check(argv):
    if argv[0] == "live":
        import trtransplant
        blk = trtransplant.live_block()[2]
    else:
        blk = calmap.load(argv[0])
    a, b = int(argv[1], 16), int(argv[2], 16)
    comp = int(opt(argv, "--comp"), 0)
    played, unplayed = played_set(blk, comp)
    for tok in (a, b):
        p = u = 0
        for n in played | unplayed:
            o = DB + n * DS
            h, w = struct.unpack_from("<II", blk, o + 0x14)
            if tok in (h, w):
                if n in played:
                    p += 1
                else:
                    u += 1
        print("0x%08x: played %d, unplayed %d" % (tok, p, u))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    cmds = {"swap": cmd_swap, "check": cmd_check}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    cmds[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
