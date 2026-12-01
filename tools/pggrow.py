"""Growth that travels with the player (spike, stage 11, probe 7).
Probe tool, test careers only. Read-only unless a command says --write;
with --write the whole live block is saved to --pre FILE (must not exist)
first, then the changed ranges are written and read back (lpsync.write_live).

    python -I tools\\pggrow.py show SRC --ids ID[,ID...] [--rows]
        SRC = a block dump (.bin / .bin.z) or "live". Per player: club, age
        (+0x148), career-start overall (+0x149), the 25 stored 7-bit values
        of +0x14C..+0x167 (ogrow.abilities order) and their sum; with --rows
        also the user-table rows: 0x16BF720 (row, cached overall +0x164,
        29 counters +0x30), 0x16E8E58 (age, history bytes), 0x16EE864 u16
        +0x08, 0x1675168 season stats, 0x1674E38 +0x08.
    python -I tools\\pggrow.py screen SRC --id ID
        the 25 stored values in the order of the player page (Abilita 2/9,
        then 3/9), with the screen names (map of stage 11 check 1).
    python -I tools\\pggrow.py diff A B [--club TOKEN]
        players whose 25 stored values changed between two dumps (user club
        of B by default): name, sum A -> B, changed indices.
    python -I tools\\pggrow.py rows SRC_DUMP ID [--pre F --write]
        live = the world that has just received player ID as a newcomer
        (rows from a template, dlwrite.py slave). Overwrite his rows with
        the bodies he had in SRC_DUMP (the world he left, taken before the
        deal): 0x16BF720 +0x08..+0x16F, 0x16E8E58 +0x08..+0xBF, 0x16EE864
        +0x08..+0x33; 0x1675168 body zeros (newcomer value, stage 5);
        0x1674E38 +0x08 = 0x1E, rest zeros (newcomer value). Contracts,
        status, career spells and the 0x6C copies are left as dlwrite wrote
        them.
    python -I tools\\pggrow.py bfix SLAVE_DUMP MASTER_PRE [--club TOKEN] [--pre F --write]
        live = the master right after `lpsync.py clubb` copied club B's
        records. For each club-B player s: P(s-1)+0x14F..+0x17B (his own
        25 values, current age, ...) from the slave; and, where s+1 is not
        a club-B player, P(s)+0x14F..+0x17B back from MASTER_PRE (the
        record copy wrote the slave's copy of player s+1 there).
    python -I tools\\pggrow.py wraps DIR SEQ_FROM SEQ_TO
        dump series of one career: ability changes of the user squad against
        0x16BF720 counter wraps and appearances (COUNTER_TO_SCREEN).
"""
import os
import struct
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import ogrow  # noqa: E402

PB, PS = 0x40, 0x17C
T_DEV, T_HIST, T_TP, T_STAT, T_SHORT = 0x16BF720, 0x16E8E58, 0x16EE864, 0x1675168, 0x1674E38
STRIDE = {T_DEV: 0x170, T_HIST: 0xC0, T_TP: 0x34, T_STAT: 0x2C, T_SHORT: 0x18}
NROWS = {T_DEV: 82, T_HIST: 82, T_TP: 40, T_STAT: 69, T_SHORT: 40}

# stage 11 check 1: screen order (player page "Abilita" 2/9 then 3/9) ->
# index into ogrow.abilities(); filled from the on-screen reading
SCREEN = [
    ("Comportamento offensivo", 0), ("Controllo palla", 4), ("Dribbling", 3),
    ("Possesso stretto", 5), ("Passaggio rasoterra", 7), ("Passaggio alto", 8),
    ("Finalizzazione", 6), ("Colpo di testa", 9), ("Calci piazzati", 12),
    ("Tiro a giro", 13), ("Velocita", 18), ("Accelerazione", 22),
    ("Potenza di tiro", 21), ("Elevazione", 23), ("Contatto fisico", 19),
    ("Controllo corpo", 20), ("Resistenza", 24),
    ("Comportamento difensivo", 1), ("Recupero palla", 10), ("Aggressivita", 11),
    ("Comportamento PT", 2), ("Presa PT", 14), ("Respinta PT", 15),
    ("Riflessi PT", 16), ("Estensione PT", 17),
]
# stage 11 check 1 (150 of 150 values on screen, 6 players): the 25 values
# shown for the player of slot s are NOT in his own record but in the
# 0x17C block before it, P(s-1)+0x14C bits 24-30 .. +0x167 (= P(s)-0x30 ..
# P(s)-0x15); his current age (screen "Eta") is P(s-1)+0x168. In other
# words the bytes P(s)+0x14F..+0x17B of "record s" belong to player s+1.


def own_abilities(blk, s):
    """The 25 values shown on the player page of slot s, ogrow order."""
    q = PB + (s - 1) * PS
    return ogrow.abilities(blk[q:q + PS])


def screen_order(ab):
    return [ab[k] for _, k in SCREEN]


def cur_age(blk, s):
    return blk[PB + (s - 1) * PS + 0x168]


def load(src):
    if src == "live":
        import trtransplant
        return trtransplant.live_block()[2]
    data = open(src, "rb").read()
    if src.endswith(".z"):
        data = zlib.decompress(data)
    return data


def opt(argv, k, d=None):
    return argv[argv.index(k) + 1] if k in argv else d


def id_slot(blk, pid):
    for s in range(ogrow.NP):
        if ogrow.u32(blk, PB + s * PS) == pid and ogrow.u32(blk, PB + s * PS + 4) == pid:
            return s
    raise SystemExit("player %d not found" % pid)


def row_of(blk, table, s, pid):
    st = STRIDE[table]
    for r in range(NROWS[table]):
        if struct.unpack_from("<II", blk, table + st * r) == (s, pid):
            return r, table + st * r
    return None, None


def club_name(blk, tok):
    if tok == 0xFFFFFFFF:
        return "(none)"
    b = ogrow.club_base(tok)
    return blk[b + 4:b + 50].split(b"\0")[0].decode("utf-8", "replace")


def show_player(blk, pid, rows):
    s = id_slot(blk, pid)
    o = PB + s * PS
    rec = blk[o:o + PS]
    ab = own_abilities(blk, s)
    tok = ogrow.u32(blk, o + 0xFC)
    print("%d %s slot %d club %s age0 %d age %d ovr0 %d" % (pid, ogrow.pname(blk, s), s, club_name(blk, tok), rec[0x148], cur_age(blk, s), rec[0x149]))
    sc = screen_order(ab)
    print("  screen: %s | %s | GK %s  sum %d" % (" ".join("%2d" % v for v in sc[:17]), " ".join("%2d" % v for v in sc[17:20]), " ".join("%2d" % v for v in sc[20:]), sum(ab)))
    if not rows:
        return
    r, x = row_of(blk, T_DEV, s, pid)
    if x is None:
        print("  0x16BF720: no row")
    else:
        c = struct.unpack_from("<29H", blk, x + 0x30)
        print("  0x16BF720 row %d: ovr %d set %s role %d" % (r, blk[x + 0x164], blk[x + 8:x + 0x16].hex(), blk[x + 0xF8]))
        print("    counters %s" % " ".join(str(v) for v in c))
    r, x = row_of(blk, T_HIST, s, pid)
    if x is None:
        print("  0x16E8E58: no row")
    else:
        h = bytes(blk[x + 9:x + 0xC0]).rstrip(b"\0")
        print("  0x16E8E58 row %d: age %d, %d entries, last %s" % (r, blk[x + 8], len(h), " ".join(str(v) for v in h[-10:])))
    r, x = row_of(blk, T_TP, s, pid)
    print("  0x16EE864: %s" % ("no row" if x is None else "row %d tp %d" % (r, struct.unpack_from("<H", blk, x + 8)[0])))
    r, x = row_of(blk, T_STAT, s, pid)
    print("  0x1675168: %s" % ("no row" if x is None else "row %d %s" % (r, struct.unpack_from("<18H", blk, x + 8))))
    r, x = row_of(blk, T_SHORT, s, pid)
    print("  0x1674E38: %s" % ("no row" if x is None else "row %d +8=%d" % (r, blk[x + 8])))


def cmd_show(argv):
    blk = load(argv[0])
    y, m, d = struct.unpack_from("<HBB", blk, 0x1642A34)
    print("date %02d/%02d/%d user %s" % (d, m, y, club_name(blk, ogrow.u32(blk, 0x1642A3C))))
    for pid in [int(x) for x in opt(argv, "--ids").split(",")]:
        show_player(blk, pid, "--rows" in argv)


def cmd_screen(argv):
    blk = load(argv[0])
    pid = int(opt(argv, "--id"))
    s = id_slot(blk, pid)
    ab = own_abilities(blk, s)
    for name, k in SCREEN:
        print("%-26s %s" % (name, ab[k]))


def cmd_diff(argv):
    a, b = load(argv[0]), load(argv[1])
    tok = int(opt(argv, "--club"), 16) if opt(argv, "--club") else ogrow.u32(b, 0x1642A3C)
    for s, pid in ogrow.squad(b, tok):
        x, y = screen_order(own_abilities(a, s)), screen_order(own_abilities(b, s))
        if x != y:
            ch = ["%d:%d>%d" % (k, x[k], y[k]) for k in range(25) if x[k] != y[k]]
            print("%-28s %d %4d -> %4d  %s" % (ogrow.pname(b, s), pid, sum(x), sum(y), " ".join(ch)))


def cmd_rows(argv):
    import lpsync as lp
    import trtransplant
    src = load(argv[0])
    pid = int(argv[1])
    gpid, base, live = trtransplant.live_block()
    s = id_slot(live, pid)
    if id_slot(src, pid) != s:
        raise SystemExit("slot differs between the worlds")
    new = bytearray(live)
    for t, lo, hi in ((T_DEV, 8, 0x170), (T_HIST, 8, 0xC0), (T_TP, 8, 0x34)):
        r_src, x_src = row_of(src, t, s, pid)
        r_dst, x_dst = row_of(live, t, s, pid)
        if x_src is None or x_dst is None:
            raise SystemExit("table 0x%07x: row missing (src %s, live %s)" % (t, r_src, r_dst))
        new[x_dst + lo:x_dst + hi] = src[x_src + lo:x_src + hi]
        print("0x%07x: src row %d -> live row %d (%d bytes)" % (t, r_src, r_dst, hi - lo))
    r, x = row_of(live, T_STAT, s, pid)
    if x is not None:
        new[x + 8:x + 0x2C] = bytes(0x24)
        print("0x1675168 row %d: body zeros" % r)
    r, x = row_of(live, T_SHORT, s, pid)
    if x is not None:
        new[x + 8:x + 0x18] = bytes([0x1E]) + bytes(0xF)
        print("0x1674E38 row %d: +8 = 0x1E, rest zeros" % r)
    diff =[i for i in range(0x1642A30, 0x1880000) if live[i] != new[i]]
    print("bytes differing: %d" % len(diff))
    if "--write" in argv:
        lp.write_live(gpid, base, live, new, opt(argv, "--pre"))
    else:
        print("dry run: nothing written")


OWN_LO, OWN_HI = 0x14F, 0x17C    # bytes of block s-1 that belong to player s

# stage 11 (dump series dumps11, 62 pairs with exactly one counter wrap):
# 0x16BF720 counter k (u16 at row +0x30 + 2k) -> screen ability index (SCREEN
# order); a wrap 9999 -> 0 gives +1, 0 -> 99xx gives -1. Counters 3 and
# 15-18 are 0 for outfield players (GK abilities, k=15,16,18 seen on GKs);
# 0, 19, 27, 28 not linked to an ability in this material.
COUNTER_TO_SCREEN = {1: 0, 2: 17, 4: 2, 5: 1, 6: 3, 7: 6, 8: 4, 9: 5, 10: 7, 11: 18,
                     12: 19, 13: 8, 14: 9, 15: 21, 16: 22, 18: 24, 20: 10, 21: 14,
                     22: 15, 23: 12, 24: 11, 25: 13, 26: 16}


def cmd_wraps(argv):
    """DIR SEQ_FROM SEQ_TO: over the 't' dumps of a logger folder, for the
    user squad: ability changes against counter wraps and appearances."""
    import collections
    folder, lo, hi = argv[0], int(argv[1]), int(argv[2])
    idx = [e for e in ogrow.read_index(folder) if e["kind"] == "t" and lo <= e["seq"] <= hi]
    prev, tot, chg = None, collections.Counter(), collections.Counter()
    hit = collections.Counter()
    for e in idx:
        b = load(e["path"])
        cur = {}
        for s, pid in ogrow.squad(b, ogrow.u32(b, 0x1642A3C)):
            r, x = row_of(b, T_DEV, s, pid)
            rs, xs = row_of(b, T_STAT, s, pid)
            if x is None or xs is None:
                continue
            cur[pid] = (screen_order(own_abilities(b, s)), struct.unpack_from("<29H", b, x + 0x30),
                        struct.unpack_from("<H", b, xs + 0xA)[0])
        if prev:
            for pid, (a, c, ap) in cur.items():
                if pid not in prev:
                    continue
                a0, c0, ap0 = prev[pid]
                ups = {k for k in range(29) if c[k] < c0[k] and c0[k] - c[k] > 5000}
                dns = {k for k in range(29) if c[k] > c0[k] and c[k] - c0[k] > 5000}
                n = sum(1 for k in range(25) if a[k] != a0[k])
                key = (ap > ap0, bool(ups or dns))
                tot[key] += 1
                chg[key] += n
                for k in ups | dns:
                    j = COUNTER_TO_SCREEN.get(k)
                    want = 1 if k in ups else -1
                    hit["mapped wrap"] += 1
                    if j is not None and a[j] - a0[j] == want:
                        hit["mapped wrap with the predicted +-1"] += 1
        prev = cur
    for k in sorted(tot):
        print("played=%-5s wrap=%-5s player-pairs %4d ability changes %4d" % (k[0], k[1], tot[k], chg[k]))
    print(dict(hit))


def cmd_bfix(argv):
    """live = the master right after club B's records were copied from the
    slave (lpsync clubb). Club B's players' own ability bytes live in the
    block BEFORE their record (P(s-1)+0x14F..+0x17B), which the record copy
    misses, while the copied record carries P(s)+0x14F..+0x17B = player
    s+1's bytes. Fix: for each B player s, bytes P(s-1)+0x14F..+0x17B from
    the slave; for each copied record whose s+1 is not a B player, bytes
    P(s)+0x14F..+0x17B back from MASTER_PRE (the master before the copy)."""
    import lpsync as lp
    import trtransplant
    sl, pre = load(argv[0]), load(argv[1])
    gpid, base, live = trtransplant.live_block()
    tok = int(opt(argv, "--club"), 16) if opt(argv, "--club") else ogrow.u32(sl, 0x1642A3C)
    bset = {s for s, _ in ogrow.squad(sl, tok)}
    new = bytearray(live)
    for s in sorted(bset):
        q = PB + (s - 1) * PS
        new[q + OWN_LO:q + OWN_HI] = sl[q + OWN_LO:q + OWN_HI]
        if s + 1 not in bset:
            o = PB + s * PS
            new[o + OWN_LO:o + OWN_HI] = pre[o + OWN_LO:o + OWN_HI]
    n = 0
    for s in sorted(bset):
        for x in (PB + (s - 1) * PS, PB + s * PS):
            n += sum(1 for i in range(x + OWN_LO, x + OWN_HI) if live[i] != new[i])
    print("club B players: %d; bytes differing: %d" % (len(bset), n))
    for s in sorted(bset):
        a, b = screen_order(own_abilities(live, s)), screen_order(own_abilities(new, s))
        if a != b:
            print("  %-26s sum %d -> %d" % (ogrow.pname(live, s), sum(a), sum(b)))
        if s + 1 not in bset:
            a, b = own_abilities(live, s + 1), own_abilities(new, s + 1)
            if a != b:
                print("  (neighbour) %-22s sum %d -> %d" % (ogrow.pname(live, s + 1), sum(a), sum(b)))
    if "--write" in argv:
        lp.write_live(gpid, base, live, new, opt(argv, "--pre"))
    else:
        print("dry run: nothing written")


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv:
        print(__doc__)
        return 2
    cmd = {"show": cmd_show, "screen": cmd_screen, "diff": cmd_diff, "rows": cmd_rows,
           "bfix": cmd_bfix, "wraps": cmd_wraps}.get(argv[0])
    if not cmd:
        print(__doc__)
        return 2
    cmd(argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
