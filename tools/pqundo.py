"""Undo of the master AI's moves on club B, tolerant of squad-list entries
with a high word (spike, stage 13). Probe tool, test careers only. Dry run
unless --write (whole live block saved to --pre first, read back).

    python -I tools\\pqundo.py SLAVE_DUMP MASTER_BEFORE_DUMP [--pre F --write]

Live = the master at the slave's date. The rules of dlwrite.py undo (§4.h),
with two changes:
- a squad-list entry is (u32 slot word, u32 id) and the slot is the LOW u16
  of the slot word (stage 13: the game wrote 0xE6FC56AF for slot 22191);
  entries are found by player id, not by the whole word;
- B's player records are NOT copied whole from the slave (dlwrite.py undo
  copies P(s)..P(s)+0x17B, the old unit that rolls back the next slot's
  abilities): only the move fields of the moved players are restored here
  (arrivals from MASTER_BEFORE, departures from SLAVE_DUMP), and B's squad
  parts come from the slave; the club-B return unit of the product
  (pxret.py product) runs afterwards for B's records.
Arrivals go back to their club of BEFORE (appended there, lowest free shirt,
count + 1); departures are removed from the buyer (closed up, shirt dropped,
count - 1). Team-sheet lists of every touched club are remapped
(dlwrite.remap).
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
import lpsync as lp  # noqa: E402
import trtransplant  # noqa: E402
import trworld  # noqa: E402


def squad(blk, tok):
    b = dealmap.club_base(tok)
    return [(s & 0xFFFF, pid) for s, pid in
            (struct.unpack_from("<II", blk, b + 0x14C + 8 * k) for k in range(blk[b + 0x426]))]


def remove_by_id(p, tok, pid):
    b = dealmap.club_base(tok)
    ent = [struct.unpack_from("<II", p.new, b + 0x14C + 8 * k) for k in range(40)]
    k = [i for i, e in enumerate(ent) if e[1] == pid and e[0] != 0xFFFF][0]
    keep = ent[:k] + ent[k + 1:] + [(0xFFFF, 0)]
    p.put(b + 0x14C, b"".join(struct.pack("<II", *e) for e in keep))
    sh = list(struct.unpack_from("<40H", p.new, b + dw.SHIRT))
    sh = sh[:k] + sh[k + 1:] + [0]
    p.put(b + dw.SHIRT, struct.pack("<40H", *sh))
    p.new[b + 0x426] -= 1
    return k, ent[k]


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    a = lp.args_of(argv)
    if len(a) < 2:
        print(__doc__)
        return 2
    src, bef = calmap.load(a[0]), calmap.load(a[1])
    pid, base, live = trtransplant.live_block()
    cl, lu, su = lp.head(live, src)
    tok = su
    if lp.dt(src) != lp.dt(live):
        raise SystemExit("dates differ: slave %s, live %s" % (lp.dt(src), lp.dt(live)))
    p = dw.Plan(live)
    m_b, s_b = squad(live, tok), squad(src, tok)
    touched = {tok: m_b}
    s_ids = {e[1] for e in s_b}
    m_ids = {e[1] for e in m_b}
    for e in m_b:
        if e[1] in s_ids:
            continue
        o = lp.PB + e[0] * lp.PS
        old = dlwrite.u32(bef, o + 0xFC)
        print("  AI arrival %s (slot %d): back to %s" % (trworld.pname(live, e[0]), e[0], calmap.name(cl, old)))
        for lo, hi in dlwrite.MOVE_FIELDS:
            p.new[o + lo:o + hi] = bef[o + lo:o + hi]
        if old != 0xFFFFFFFF:
            touched.setdefault(old, squad(live, old))
            n = dw.club_add(p, old, e[0], e[1])
            print("     appended to %s, shirt %d" % (calmap.name(cl, old), n))
    for e in s_b:
        if e[1] in m_ids:
            continue
        o = lp.PB + e[0] * lp.PS
        other = dlwrite.u32(live, o + 0xFC)
        print("  AI departure %s (slot %d, now %s): back to %s" % (
            trworld.pname(live, e[0]), e[0], calmap.name(cl, other), calmap.name(cl, tok)))
        if other != 0xFFFFFFFF:
            touched.setdefault(other, squad(live, other))
            k, ent = remove_by_id(p, other, e[1])
            print("     removed from %s (entry %d = 0x%08X, %d)" % (calmap.name(cl, other), k, ent[0], ent[1]))
        for lo, hi in dlwrite.MOVE_FIELDS:
            p.new[o + lo:o + hi] = src[o + lo:o + hi]
    cb = lp.club_base(tok)
    for lo, hi in lp.CLUB_SQUAD:
        p.new[cb + lo:cb + hi] = src[cb + lo:cb + hi]
    for t, old in touched.items():
        new = squad(bytes(p.new), t)
        if new != old:
            dlwrite.remap(p, dlwrite.sheet_list(p.new, t), old, new, "sheet %s" % calmap.name(cl, t))
    lp.summary(live, p.new)
    if "--write" in argv:
        lp.write_live(pid, base, live, p.new, dw.opt(argv, "--pre"))
    else:
        print("dry run: nothing written")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
