"""Club-B squad watch with the squad-list entry read as u16 slot + u16 high
word (spike, stage 13). Read-only on files.

Finding (stage 13): an AI arrival written by the game into a squad list can
carry a non-zero HIGH u16 in the entry's first u32 (Giuseppe Ciocci, slot
22191 = 0x56AF, entry 0xE6FC56AF, Cagliari's list in the master on 19/01/2027);
the low u16 is the slot. ogrow.squad / pxsale.py read the whole u32 as the
slot and crash on it. This tool masks the slot to its low u16 and reports the
high word when it is not zero.

    python -I tools\\pqsale.py check A B [--club TOKEN]
        as pxsale.py check (exit code 1 when something changed), slot = low
        u16 of the entry; prints entries with a non-zero high word.
"""
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import ogrow  # noqa: E402
import pxsale  # noqa: E402


def squad_masked(blk, tok):
    b = ogrow.club_base(tok)
    out = []
    for k in range(blk[b + 0x426]):
        s, pid = struct.unpack_from("<II", blk, b + 0x14C + 8 * k)
        out.append((s & 0xFFFF, pid))
    return out


def high_words(blk, tok):
    b = ogrow.club_base(tok)
    out = []
    for k in range(blk[b + 0x426]):
        s, pid = struct.unpack_from("<II", blk, b + 0x14C + 8 * k)
        if s >> 16:
            out.append((k, s, pid))
    return out


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 3 or argv[0] != "check":
        print(__doc__)
        return 2
    ogrow.squad = squad_masked
    tok = int(argv[argv.index("--club") + 1], 16) if "--club" in argv else pxsale.B_DEFAULT
    a, b = pxsale.load(argv[1]), pxsale.load(argv[2])
    res = pxsale.check(a, b, tok)
    hw = high_words(b, tok)
    tag = "%s -> %s: " % (pxsale.date(a), pxsale.date(b))
    print(tag + ("; ".join(res) if res else "no change"))
    for k, s, pid in hw:
        print("  list entry %d: u32 0x%08X (slot %d, high word 0x%04X), id %d" % (k, s, s & 0xFFFF, s >> 16, pid))
    return 1 if res else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
