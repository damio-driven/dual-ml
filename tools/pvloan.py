"""Loan state of players in several dumps (spike, stage 17, probe P-4: the
30/06 end of a loan between the two user clubs). Read-only: dumps only.

    python -I tools\\pvloan.py show ID[,ID...] DUMP [DUMP ...]
        per dump and player: date, user club, record +0xFC (club), +0x130
        (owner), +0x13C (loan end), +0x108 (contract end), +0x10C, +0x117,
        +0x11A, and the squad lists (Roma 0x001F4023, Cagliari 0x00500016,
        or the club in +0xFC / +0x130) that list him; then pggrow's user-table
        rows (0x16BF720 / 0x16E8E58 / 0x1675168 ...) present for him.
"""
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import dealwrite as dw  # noqa: E402
import pqsale  # noqa: E402


def d4(b, o):
    y, m, d = struct.unpack_from("<HBB", b, o)
    return "%02d/%02d/%04d" % (d, m, y) if y != 0xFFFF else "none"


def cmd_show(argv):
    ids = [int(x) for x in argv[0].split(",")]
    for path in argv[1:]:
        blk = calmap.load(path)
        user = struct.unpack_from("<I", blk, 0x17B59FC)[0]
        print("== %s  date %s  user %08x" % (os.path.basename(path), d4(blk, 0x1642A34), user))
        for pid in ids:
            s, o = dw.rec_off(blk, pid)
            fc, own = struct.unpack_from("<II", blk, o + 0xFC)[0], struct.unpack_from("<I", blk, o + 0x130)[0]
            lists = []
            for tok in sorted({0x001F4023, 0x00500016, fc, own} - {0xFFFFFFFF}):
                try:
                    if any(p == pid for _, p in pqsale.squad_masked(blk, tok)):
                        lists.append("%08x" % tok)
                except Exception:
                    pass
            print("  %d slot %d: club %08x owner %08x loan end %s contract end %s  +10C %02x +117 %02x +11A %02x  in lists %s" % (
                pid, s, fc, own, d4(blk, o + 0x13C), d4(blk, o + 0x108), blk[o + 0x10C], blk[o + 0x117], blk[o + 0x11A],
                ",".join(lists) or "-"))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 3 or argv[0] != "show":
        print(__doc__)
        return 2
    cmd_show(argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
