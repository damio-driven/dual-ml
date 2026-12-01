"""Team-sheet lists of AI clubs after a transplant (spike, stage 12).
Probe tool, test careers only. Read-only unless --write.

Finding (stage 12): the master's own team sheet T(A) of its user club A is not
maintained by the game (the user plays from the formation entry 731); after
deals it can hold squad indices past A's count (Roma: 35 entries, indices
31-34, for 31 players). The slave receives that T(A) with every transplant;
in the slave A is an AI club.

    python -I tools\\pxsheet.py check SRC [TOKEN ...]
        for each club (default: every club): squad count and the team-sheet
        list (+0x220, 40 x u8, 0xFF = free); prints clubs whose list holds an
        index >= count, or a duplicate.
    python -I tools\\pxsheet.py copy SRC TOKEN [--pre P --write]
        live: T(TOKEN) +0x220..+0x257 (list and role bytes) from SRC.
"""
import os
import struct
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import lpsync  # noqa: E402

T0, TS = 0x0C4CA1C, 0x258
LIST, LEND = 0x220, 0x258


def load(p):
    d = open(p, "rb").read()
    return zlib.decompress(d) if p.endswith(".z") else d


def sheet_off(tok):
    return T0 + (tok & 0x3FFF) * TS


def bad_entries(blk, tok):
    cnt = blk[lpsync.club_base(tok) + 0x426]
    lst = [b for b in blk[sheet_off(tok) + LIST:sheet_off(tok) + LIST + 40] if b != 0xFF]
    out = [b for b in lst if b >= cnt]
    dup = len(lst) != len(set(lst))
    return cnt, lst, out, dup


def cmd_check(argv):
    blk = load(argv[0])
    toks = [int(t, 16) for t in argv[1:]]
    if not toks:
        toks = [struct.unpack_from("<I", blk, lpsync.CB + i * lpsync.CS)[0] for i in range(731)]
        toks = [t for t in toks if (t & 0x3FFF) < 731 and t != 0xFFFFFFFF]
    n = 0
    for t in toks:
        cnt, lst, out, dup = bad_entries(blk, t)
        if out or dup or toks and len(argv) > 1:
            name = blk[lpsync.club_base(t) + 4:lpsync.club_base(t) + 40].split(b"\0")[0].decode("utf-8", "replace")
            print("0x%08X %-24s count %2d list %2d entries, past count %s%s" % (t, name, cnt, len(lst), out, ", duplicates" if dup else ""))
            n += 1 if (out or dup) else 0
    print("clubs with a bad list: %d" % n)


def cmd_copy(argv):
    import trtransplant
    src = load(argv[0])
    tok = int(argv[1], 16)
    pid, base, live = trtransplant.live_block()
    new = bytearray(live)
    o = sheet_off(tok)
    new[o + LIST:o + LEND] = src[o + LIST:o + LEND]
    print("T(0x%08X) +0x220..+0x257: %d bytes differ" % (tok, sum(1 for i in range(o + LIST, o + LEND) if live[i] != new[i])))
    if "--write" in argv:
        lpsync.write_live(pid, base, live, new, argv[argv.index("--pre") + 1])
    else:
        print("dry run: nothing written")


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    cmds = {"check": cmd_check, "copy": cmd_copy}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    cmds[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
