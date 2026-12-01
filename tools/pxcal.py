"""Per-day calendar of the user club across the year boundary (spike, stage 12).
Probe tool, test careers only. Read-only unless --write.

Finding (stage 12): after 01/01 the game keeps, at the day-of-year index of
every match of the user club dated in the first half of the season (August -
December of the previous year), that match's entry; the rebuild rule of
tmtransplant.py / dualml.sync.overlay.rebuild_daycal (years Y and Y+1, Y =
the current year) finds no match there and writes the empty entry, so a
same-date transplant at 03/01 wiped 18 entries (22/08 ... 30/12) of the
slave's calendar.

    python -I tools\\pxcal.py rule SRC [--club TOKEN]
        compare the calendar stored in SRC with (a) the years-Y/Y+1 rule and
        (b) the season-window rule: every detail record of the club dated in
        the current season (01/07 of the season year .. 30/06 next year),
        index = day of year of its own date, entry = u16 number, u16 comp,
        u32 round (detail +0x06), u32 2, u32 club; other indices keep a
        0xFFFF placeholder or are empty. Prints the differing indices.
    python -I tools\\pxcal.py restore SRC [--pre P --write]
        live = the user's world: indices whose live entry differs from SRC's
        and whose SRC entry names a match of the season (rule b) get SRC's
        entry back (repair of a wipe).
"""
import datetime
import os
import struct
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import lpsync  # noqa: E402
import tmtransplant  # noqa: E402

CAL, ENT, N = 0x1642A40, 16, 365


def load(p):
    d = open(p, "rb").read()
    return zlib.decompress(d) if p.endswith(".z") else d


def cur_date(blk):
    y, m, d = struct.unpack_from("<HBB", blk, 0x1642A34)
    return datetime.date(y, m, d)


def entries(blk):
    return [bytes(blk[CAL + i * ENT:CAL + (i + 1) * ENT]) for i in range(N)]


def ddate(s):
    d, m, y = (int(v) for v in s.split("/"))
    return datetime.date(y, m, d)


def season_rule(blk, tok):
    today = cur_date(blk)
    sy = today.year if today.month >= 7 else today.year - 1
    lo, hi = datetime.date(sy, 7, 1), datetime.date(sy + 1, 7, 1)
    built = {}
    for x in sorted(lpsync.club_matches(blk, tok), key=lambda x: (ddate(x["date"]), x["num"])):
        d = ddate(x["date"])
        if not lo <= d < hi:
            continue
        i = (d - datetime.date(d.year, 1, 1)).days
        if i >= N:
            continue
        built[i] = struct.pack("<HHIII", x["num"], x["comp"], x["rnd"], 2, tok)
    cur = entries(blk)
    out = []
    for i in range(N):
        if i in built:
            out.append(built[i])
        else:
            num = struct.unpack_from("<H", cur[i], 0)[0]
            out.append(cur[i] if (num == 0xFFFF and cur[i] != EMPTY) else EMPTY)
    return out


EMPTY = None


def empty_entry():
    return bytes.fromhex("ffffffff370000000300000" + "0ffffffff")


def year_rule(blk, tok):
    new = bytearray(blk)
    tmtransplant.rebuild_daycal(new, tok)
    return entries(new)


def cmd_rule(argv):
    blk = load(argv[0])
    tok = int(argv[argv.index("--club") + 1], 16) if "--club" in argv else struct.unpack_from("<I", blk, 0x1642A3C)[0]
    have = entries(blk)
    for name, ent in (("years Y/Y+1 rule", year_rule(blk, tok)), ("season-window rule", season_rule(blk, tok))):
        diff = [i for i in range(N) if ent[i] != have[i]]
        print("%s: %d indices differ from the stored calendar (%s)" % (name, len(diff), cur_date(blk)))
        for i in diff[:40]:
            d = datetime.date(2001, 1, 1) + datetime.timedelta(i)
            print("   %3d (%02d/%02d) stored %s rule %s" % (i, d.day, d.month, have[i].hex(" ", 4), ent[i].hex(" ", 4)))


def cmd_restore(argv):
    import trtransplant
    src = load(argv[0])
    pid, base, live = trtransplant.live_block()
    tok = struct.unpack_from("<I", live, 0x1642A3C)[0]
    want = season_rule(src, tok)
    have, old = entries(live), entries(src)
    new = bytearray(live)
    n = 0
    for i in range(N):
        num = struct.unpack_from("<H", old[i], 0)[0]
        if have[i] != old[i] and old[i] == want[i] and num != 0xFFFF:
            new[CAL + i * ENT:CAL + (i + 1) * ENT] = old[i]
            n += 1
    print("entries restored: %d" % n)
    if "--write" in argv:
        lpsync.write_live(pid, base, live, new, argv[argv.index("--pre") + 1])
    else:
        print("dry run: nothing written")


def main(argv):
    global EMPTY
    EMPTY = empty_entry()
    sys.stdout.reconfigure(encoding="utf-8")
    cmds = {"rule": cmd_rule, "restore": cmd_restore}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    cmds[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
