"""Club B's own deals with AI clubs, from the slave into the master (spike,
stage 10, items 5-6). Probe tool, test careers only. Writes only with
--write, after saving the whole live block to --pre (file must not exist);
every write is read back.

    python -I tools\\pmdeal.py restore DUMP --pre P [--write]
        live = any career of the same game: the whole block of DUMP is
        written except the live heap pointer 0x1877070..0x1877077 (used to
        bring back a master state that was dumped but not saved).
    python -I tools\\pmdeal.py aiside SLAVE_DUMP --pre P [--write]
        live = the master AFTER club B's player records and squad parts were
        copied from SLAVE_DUMP at the same date (lpsync/slsync clubb). For
        every player that is in club B's squad list in the master but listed
        by another club K too (B bought him from K in the slave): K drops
        him (squad list closed up, shirt number dropped, count - 1) and K's
        team-sheet list is remapped as the game does (dealwrite rules). For
        every player that left B in the slave for an AI club K (record club
        = K in SLAVE_DUMP) and is not in K's list in the master: K gets him
        (entry at index = count, lowest free shirt, count + 1, sheet remap).
"""
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import dealmap  # noqa: E402
import dealwrite as dw  # noqa: E402
import dlwrite  # noqa: E402
import lpsync  # noqa: E402
import trtransplant  # noqa: E402
from calmap import blockmap  # noqa: E402

PTR = (0x1877070, 0x1877078)
PB, PS = 0x40, 0x17C
NCLUB = 731


def squad(blk, tok):
    b = dealmap.club_base(tok)
    return [struct.unpack_from("<II", blk, b + 0x14C + 8 * k) for k in range(blk[b + 0x426])]


def cmd_restore(argv):
    args = lpsync.args_of(argv)
    src = calmap.load(args[0])
    pid, base, live = trtransplant.live_block()
    lpsync.head(live, src)
    new = bytearray(src)
    new[PTR[0]:PTR[1]] = live[PTR[0]:PTR[1]]
    finish(argv, pid, base, live, new)


def cmd_aiside(argv):
    args = lpsync.args_of(argv)
    src = calmap.load(args[0])
    pid, base, live = trtransplant.live_block()
    cl, lu, su = lpsync.head(live, src)
    p = dw.Plan(live)
    btok = su
    bsq = squad(live, btok)
    owners = {}
    for i in range(NCLUB):
        t = struct.unpack_from("<I", live, 0xADF4CC + i * 0x690)[0]
        if t & 0x3FFF != i or t == btok:
            continue
        for e in squad(live, t):
            owners.setdefault(e, []).append(t)
    touched = {}
    for e in bsq:
        for k in owners.get(e, []):
            old = squad(bytes(p.new), k)
            dw.club_remove(p, k, e[0], e[1])
            touched[k] = (touched.get(k, (old,))[0], None)
            print("  %s (slot %d, id %d) is club B's: removed from %s (count %d -> %d)" % (
                calmap.name(cl, btok), e[0], e[1], calmap.name(cl, k), len(old), len(old) - 1))
    # players that left B in the slave for an AI club
    ssq = squad(src, btok)
    old_b = set(squad(live, btok)) | set(ssq)
    for s, pidn in old_b:
        o = PB + s * PS
        k = struct.unpack_from("<I", src, o + 0xFC)[0]
        if k in (btok, 0xFFFFFFFF) or (s, pidn) in ssq:
            continue
        if (s, pidn) not in squad(bytes(p.new), k):
            old = squad(bytes(p.new), k)
            n = dw.club_add(p, k, s, pidn)
            touched[k] = (touched.get(k, (old,))[0], None)
            print("  slot %d id %d left club B for %s in the slave: added there (shirt %d)" % (s, pidn, calmap.name(cl, k), n))
    for k, (old, _) in touched.items():
        new = squad(bytes(p.new), k)
        dlwrite.remap(p, dlwrite.sheet_list(live, k), old, new, calmap.name(cl, k))
    if not touched:
        print("  nothing to fix")
    finish(argv, pid, base, live, p.new)


def finish(argv, pid, base, live, new):
    lpsync.summary(live, new)
    if "--write" in argv:
        lpsync.write_live(pid, base, live, new, lpsync.opt(argv, "--pre"))
    else:
        print("dry run: nothing written")


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    cmds = {"restore": cmd_restore, "aiside": cmd_aiside}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    cmds[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
