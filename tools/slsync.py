"""Same-league pair: birth, loop and date jump (spike, stage 9). Probe tool,
test careers only. Writes only with --write, after saving the whole live
block to --pre (file must not exist); every write is read back.

Words: A = the master's user club, B = the slave's user club, both in the
same league L (found as the league where both have >= 30 matches). The
common calendar of L is the MASTER's draw (A's match first in every
matchday). The slave holds the same calendar with B's match moved to the
first place of every matchday ("B-first order"):

    reorder(blk, L, T): in every matchday of L, swap the PAIRINGS of record 0
    and of the record holding club T: in the matchday array only home/away
    (+0x00..+0x07) move, match number, 0xFFFF, competition and the
    (slot << 6 | matchday) field stay at their positions; in the detail
    records the whole body from +0x07 (played flag, date, +0x0C, kick-off,
    home, away, score, player entries) moves between the two match numbers,
    the head (+0x00 number, +0x04 competition, +0x06 round) stays.
    So the match number goes with the POSITION, as in the game's own draws
    (the user's match is always the first number of the matchday), and the
    same match has another number in the two worlds unless one of the two
    clubs is in it (A-B clash: first in both). reorder is its own inverse
    for a given world: reorder(master, L, B) = the slave's order and
    reorder(slave, L, A) = the master's order.

    python -I tools\\slsync.py dump OUT.bin.z
    python -I tools\\slsync.py order SRC [TOKEN]
        positions of A and B (or TOKEN) in every matchday of L, clash days
    python -I tools\\slsync.py birth-slave MASTER_DUMP --pre P [--write] [--whole]
        live = the slave at day zero, same date. The slave receives the
        master's whole block, with L in the B-first order, EXCEPT (kept
        from the slave): tail 0x1642A30-0x1880000, user formation
        0x0CB7000-0x0CB8000, heap pointer, user markers of both user clubs
        (+0x28C..+0x293, +0x41C..+0x41F), L's order list (B first), club
        B's whole player records and squad parts (+0x14C..+0x28B,
        +0x294..+0x2EB, count +0x426). Then the user day calendar
        0x1642A40 is rebuilt for B and the agenda entries (0x182157C,
        kept from the slave) that name a match get B's match of that day
        in the new world (number, opponent).
        --whole: probe only (the other choice): B's array record swapped
        whole with record 0 (match number and slot field go with the
        pairing), detail records left as the master's.
    python -I tools\\slsync.py birth-master SLAVE_DUMP --pre P [--write]
        live = the master, same date: club B's player records and squad
        parts from the slave (L's calendar is the master's own).
    python -I tools\\slsync.py clubb SLAVE_DUMP --pre P [--write] [--no-players]
        live = the master. The slave's L is put back in the A-first order
        (reorder(slave, L, A)), then club B's played matches (any
        competition) go into the master's record of the same number (same
        clubs required): played flag + everything from +0x1C; table slots
        of L recomputed; club B's player records and squad parts copied
        unless --no-players (only at the same date: stage 8 rule).
    python -I tools\\slsync.py loop-slave MASTER_DUMP --pre P [--write] [--timestate] [--keep-b]
        live = the slave; MASTER_DUMP at the same or a later date. The slave
        receives reorder(master, L, B) with the birth overlay (tail,
        formation, pointer, user markers, L's order list); date from the
        master (+ tmtransplant.TIMESTATE with --timestate); B's matches that
        the slave played and the master has unplayed or otherwise keep the
        slave's version (table recomputed); user day calendar rebuilt;
        agenda entries fixed. --keep-b: club B's player records and squad
        parts stay the slave's (date jump: the master's copies of B lack the
        slave's matches; the master gets them at the next same-date sync).
    python -I tools\\slsync.py cupfix SLAVE_DUMP --pre P [--write]
        live = the master, after club B's cup matches were written with
        clubb and the master passed their day: the game skips a match that
        is already played and leaves its winner's place in the next round
        empty; the slave's placement of the winner (array home/away and
        detail +0x14/+0x18) is copied where the master's side is empty.
    python -I tools\\slsync.py cmp MASTER SLAVE [--out F]
        region diff of reorder(MASTER, L, B) against SLAVE (= what is left
        once the documented in-matchday order is taken out), plus the raw
        count of L's array and detail bytes that differ without reorder.
"""
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import caldump  # noqa: E402
import lpsync  # noqa: E402
import reswrite  # noqa: E402
import trtransplant  # noqa: E402
import tmtransplant  # noqa: E402
from calmap import blockmap  # noqa: E402

DB, DS = calmap.DETAIL_BASE, calmap.DETAIL_SIZE
AGENDA = 0x182157C
AGENDA_N = 12 * 16
NMATCH = lpsync.NMATCH


def common_league(blk, a, b):
    for comp, mds in calmap.by_comp(blk).items():
        na = sum(1 for m in mds for r in m["recs"] if a in (r["home"], r["away"]))
        nb = sum(1 for m in mds for r in m["recs"] if b in (r["home"], r["away"]))
        if na >= 30 and nb >= 30:
            return comp
    raise SystemExit("no league with both clubs")


def reorder(blk, comp, tok, whole=False):
    """B-first (tok-first) order of comp: see the module doc. Returns
    (new bytearray, list of (matchday, k, num0, numk) swaps).
    whole=True (probe of the other choice, birth-slave --whole): the two
    0x20 array records are swapped whole (match number and slot field go
    WITH the pairing) and the detail records are not touched."""
    new = bytearray(blk)
    swaps = []
    for i, m in enumerate(calmap.by_comp(blk)[comp]):
        recs = m["recs"]
        idx = [k for k, r in enumerate(recs) if tok in (r["home"], r["away"])]
        if not idx or idx[0] == 0:
            continue
        k = idx[0]
        a = m["off"] + 4
        b = m["off"] + 4 + k * calmap.REC_SIZE
        if whole:
            R = calmap.REC_SIZE
            new[a:a + R], new[b:b + R] = blk[b:b + R], blk[a:a + R]
            swaps.append((i, k, recs[0]["num"], recs[k]["num"]))
            continue
        new[a:a + 8], new[b:b + 8] = blk[b:b + 8], blk[a:a + 8]
        n0, nk = recs[0]["num"], recs[k]["num"]
        x, y = DB + n0 * DS, DB + nk * DS
        new[x + 7:x + DS], new[y + 7:y + DS] = blk[y + 7:y + DS], blk[x + 7:x + DS]
        swaps.append((i, k, n0, nk))
    return new, swaps


def check_order(a, b, comp):
    """Number of (matchday, position) whose pairing differs between a and b."""
    ma, mb = calmap.by_comp(a)[comp], calmap.by_comp(b)[comp]
    bad = 0
    for x, y in zip(ma, mb):
        for r, s in zip(x["recs"], y["recs"]):
            if (r["home"], r["away"], r["num"]) != (s["home"], s["away"], s["num"]):
                bad += 1
    return bad


def fix_agenda(new, tok, cl):
    """Agenda entries (kept from the slave) that name a match: B's match of
    that day and competition in the new world (number + opponent)."""
    blk = bytes(new)
    ch = 0
    for i in range(AGENDA_N):
        o = AGENDA + i * 0x20
        kind, y, mo, d, num, comp = struct.unpack_from("<IHBBII", blk, o)
        if kind in (0, 0xFFFFFFFF) or num >= NMATCH or comp == 0xFFFF:
            continue
        date = "%02d/%02d/%04d" % (d, mo, y)
        cur = calmap.detail(blk, num) if lpsync.detail_valid(blk, num) else None
        if cur and tok in (cur["home"], cur["away"]) and cur["date"] == date:
            continue
        hit = [x for x in lpsync.club_matches(blk, tok) if x["date"] == date and x["comp"] == (comp & 0xFFFF)]
        if not hit:
            hit = [x for x in lpsync.club_matches(blk, tok) if x["date"] == date]
        if len(hit) != 1:
            print("   agenda %d kind 0x%x %s #%d: %d matches of B that day, left as is" % (i, kind, date, num, len(hit)))
            continue
        x = hit[0]
        opp = x["away"] if x["home"] == tok else x["home"]
        old_opp = struct.unpack_from("<I", blk, o + 0x18)[0]
        struct.pack_into("<I", new, o + 8, x["num"])
        struct.pack_into("<I", new, o + 0x18, opp)
        ch += 1
        print("   agenda %d kind 0x%x %s: #%d %s -> #%d %s - %s (B %s)" % (
            i, kind, date, num, calmap.name(cl, old_opp), x["num"], calmap.name(cl, x["home"]),
            calmap.name(cl, x["away"]), "home" if x["home"] == tok else "AWAY"))
    print("agenda entries changed: %d" % ch)


def overlay(new, live, comp, tokens):
    for lo, hi in (lpsync.TAIL, lpsync.FORMATION, lpsync.PTR):
        new[lo:hi] = live[lo:hi]
    for t in tokens:
        cb = lpsync.club_base(t)
        new[cb + 0x28C:cb + 0x294] = live[cb + 0x28C:cb + 0x294]
        new[cb + 0x41C:cb + 0x420] = live[cb + 0x41C:cb + 0x420]
    oo, n = lpsync.order_off(live, comp)
    new[oo:oo + 4 * n] = live[oo:oo + 4 * n]
    return oo


def daycal(new, tok, cl):
    old, now = tmtransplant.rebuild_daycal(new, tok)
    ch = sorted(k for k in set(old) | set(now) if old.get(k) != now.get(k))
    print("day calendar: %d entries before, %d after, %d changed" % (len(old), len(now), len(ch)))
    for k in ch[:12]:
        for tag, d in (("was", old), ("now", now)):
            if k in d:
                num, c = struct.unpack_from("<HH", d[k], 0)
                x = calmap.detail(bytes(new), num) if num != 0xFFFF else None
                print("   day %3d %s #%-5s comp 0x%-4x %s" % (k, tag, num, c, "" if x is None else "%s %s - %s" % (
                    x["date"], calmap.name(cl, x["home"]), calmap.name(cl, x["away"]))))


def finish(argv, pid, base, live, new):
    lpsync.summary(live, new)
    if "--write" in argv:
        lpsync.write_live(pid, base, live, new, lpsync.opt(argv, "--pre"))
    else:
        print("dry run: nothing written")


def cmd_order(argv):
    blk = calmap.load(argv[0])
    cl = blockmap.clubs(blk)
    u = blockmap.user_club_token(blk)
    others = [int(argv[1], 16)] if len(argv) > 1 else []
    for i, m in enumerate(calmap.by_comp(blk)[0x12]):
        recs = m["recs"]
        pos = {t: k for k, r in enumerate(recs) for t in (r["home"], r["away"])}
        x = calmap.detail(blk, recs[0]["num"])
        line = "md%2d %s first #%d %s - %s (%s)" % (i + 1, x["date"], recs[0]["num"], calmap.name(cl, recs[0]["home"]),
                                                    calmap.name(cl, recs[0]["away"]), "played" if x["played"] else "unplayed")
        for t in others:
            line += "; %s at %d" % (calmap.name(cl, t), pos.get(t, -1))
        print(line)
    print("user:", calmap.name(cl, u))


def cmd_birth_slave(argv):
    src = calmap.load(lpsync.args_of(argv)[0])
    pid, base, live = trtransplant.live_block()
    cl, lu, su = lpsync.head(live, src)
    if lu == su:
        raise SystemExit("same user club")
    if lpsync.dt(src) != lpsync.dt(live):
        raise SystemExit("dates differ")
    comp = common_league(src, lu, su)
    new, swaps = reorder(src, comp, lu, whole="--whole" in argv)
    print("league 0x%x: master's draw, %d matchdays reordered B-first%s" % (
        comp, len(swaps), " (--whole: records swapped whole, detail records untouched)" if "--whole" in argv else ""))
    oo = overlay(new, live, comp, (lu, su))
    slots = lpsync.b_slots(live, src, lu)
    lpsync.copy_squad(new, live, lu, slots)
    print("kept from the slave: order list 0x%x, %d player records of %s, squad parts" % (
        oo, len(slots), calmap.name(cl, lu)))
    daycal(new, lu, cl)
    fix_agenda(new, lu, cl)
    finish(argv, pid, base, live, new)


def cmd_birth_master(argv):
    src = calmap.load(lpsync.args_of(argv)[0])
    pid, base, live = trtransplant.live_block()
    cl, lu, su = lpsync.head(live, src)
    if lpsync.dt(src) != lpsync.dt(live):
        raise SystemExit("dates differ")
    comp = common_league(live, lu, su)
    back, _ = reorder(src, comp, lu)
    print("slave's league 0x%x put back A-first: pairings differing from the master: %d" % (
        comp, check_order(back, live, comp)))
    new = bytearray(live)
    slots = lpsync.b_slots(live, src, su)
    lpsync.copy_squad(new, src, su, slots)
    print("from the slave: %d player records of %s, squad parts" % (len(slots), calmap.name(cl, su)))
    finish(argv, pid, base, live, new)


def cmd_clubb(argv):
    src = calmap.load(lpsync.args_of(argv)[0])
    pid, base, live = trtransplant.live_block()
    cl, lu, su = lpsync.head(live, src)
    tok = su
    comp = common_league(live, lu, su)
    back, _ = reorder(src, comp, lu)
    bad = check_order(back, live, comp)
    print("slave's league 0x%x put back A-first: pairings differing from the master: %d" % (comp, bad))
    if bad:
        raise SystemExit("calendars do not match")
    new = bytearray(live)
    comps = lpsync.b_match_copy(new, bytes(back), live, tok, cl, "master")
    if comp in comps:
        reswrite.apply_table(new, comp, cl)
    lpsync.squad_report(src, live, tok, cl, "slave", "master")
    if "--no-players" not in argv:
        slots = lpsync.b_slots(live, src, tok)
        lpsync.copy_squad(new, src, tok, slots)
        print("player records copied: %d; squad parts copied" % len(slots))
    finish(argv, pid, base, live, new)


def cmd_loop_slave(argv):
    src = calmap.load(lpsync.args_of(argv)[0])
    pid, base, live = trtransplant.live_block()
    cl, lu, su = lpsync.head(live, src)
    if lu == su:
        raise SystemExit("same user club")
    if lpsync.dt(src) < lpsync.dt(live):
        raise SystemExit("master dump is earlier than the slave: backward jump refused")
    print("date jump: %s -> %s (%d days)" % (lpsync.dt(live), lpsync.dt(src), (lpsync.dt(src) - lpsync.dt(live)).days))
    comp = common_league(src, lu, su)
    new, swaps = reorder(src, comp, lu)
    bad = check_order(new, live, comp)
    print("master's league 0x%x in B-first order: %d matchdays reordered; pairings differing from the slave: %d" % (
        comp, len(swaps), bad))
    if bad:
        raise SystemExit("calendars do not match")
    overlay(new, live, comp, (lu, su))
    new[tmtransplant.DATE[0]:tmtransplant.DATE[1]] = src[tmtransplant.DATE[0]:tmtransplant.DATE[1]]
    if "--timestate" in argv:
        for lo, hi in tmtransplant.TIMESTATE:
            new[lo:hi] = src[lo:hi]
        print("time state: %d ranges from the master" % len(tmtransplant.TIMESTATE))
    mt = bytes(new)
    comps = lpsync.b_match_copy(new, live, mt, lu, cl, "master")
    if comp in comps:
        reswrite.apply_table(new, comp, cl)
    if comps:
        print("club B's matches kept from the slave in comps: %s" % ", ".join("0x%x" % c for c in comps))
    lpsync.squad_report(live, src, lu, cl, "slave", "master")
    if "--keep-b" in argv:
        slots = lpsync.b_slots(live, src, lu)
        nb = sum(1 for s in slots for i in range(lpsync.PS)
                 if new[lpsync.PB + s * lpsync.PS + i] != live[lpsync.PB + s * lpsync.PS + i])
        lpsync.copy_squad(new, live, lu, slots)
        print("--keep-b: club B's %d player records and squad parts kept from the slave (%d record bytes differed)" % (
            len(slots), nb))
    daycal(new, lu, cl)
    fix_agenda(new, lu, cl)
    finish(argv, pid, base, live, new)


def cmd_cmp(argv):
    args = lpsync.args_of(argv)
    m, s = calmap.load(args[0]), calmap.load(args[1])
    a, b = blockmap.user_club_token(m), blockmap.user_club_token(s)
    comp = common_league(m, a, b)
    mt, swaps = reorder(m, comp, b)
    ms = calmap.by_comp(m)[comp]
    lo, hi = ms[0]["off"], ms[-1]["off"] + calmap.MD_SIZE
    nums = sorted(r["num"] for x in ms for r in x["recs"])
    dlo, dhi = DB + nums[0] * DS, DB + (nums[-1] + 1) * DS
    raw_a = sum(1 for i in range(lo, hi) if m[i] != s[i])
    raw_d = sum(1 for i in range(dlo, dhi) if m[i] != s[i])
    print("without reorder: league 0x%x array %d bytes, detail records %d bytes differ" % (comp, raw_a, raw_d))
    print("reorder(master, B-first): %d matchdays; pairings differing from the slave: %d" % (
        len(swaps), check_order(mt, s, comp)))
    print("after reorder: array %d bytes, detail records %d bytes differ" % (
        sum(1 for i in range(lo, hi) if mt[i] != s[i]), sum(1 for i in range(dlo, dhi) if mt[i] != s[i])))
    tmp = os.path.join(os.environ.get("TEMP", "."), "slsync_cmp_mt.bin")
    with open(tmp, "wb") as f:
        f.write(bytes(mt))
    try:
        rest = [tmp, args[1]] + (["--out", lpsync.opt(argv, "--out")] if "--out" in argv else [])
        lpsync.cmd_diff(rest)
    finally:
        os.remove(tmp)


def cmd_cupfix(argv):
    """Cup winner of club B's matches written from outside: the master skips
    a match that is already played and does not carry its winner into the
    next round. Copy the slave's placement: for every cup match of B played
    in the slave, the record of a later round of the same competition that
    holds one of its two clubs in the slave gets that club on the same side
    in the master, if the master has an empty side there (array home/away
    and detail +0x14/+0x18)."""
    src = calmap.load(lpsync.args_of(argv)[0])
    pid, base, live = trtransplant.live_block()
    cl, lu, su = lpsync.head(live, src)
    new = bytearray(live)
    lg = common_league(live, lu, su)
    n = 0
    for x in lpsync.club_matches(src, su):
        if not x["played"] or x["comp"] == lg:
            continue
        pair = {x["home"], x["away"]}
        mds_s = calmap.by_comp(src).get(x["comp"], [])
        mds_m = {m["off"]: m for m in calmap.by_comp(live).get(x["comp"], [])}
        later = False
        for m in mds_s:
            if any(r["num"] == x["num"] for r in m["recs"]):
                later = True
                continue
            if not later:
                continue
            for k, r in enumerate(m["recs"]):
                for side, t in ((0, r["home"]), (4, r["away"])):
                    if t not in pair:
                        continue
                    mm = mds_m.get(m["off"])
                    rm = mm["recs"][k] if mm and k < len(mm["recs"]) else None
                    if rm is None or rm["num"] != r["num"]:
                        print("  #%d: record %d not at the same place in the master" % (x["num"], r["num"]))
                        continue
                    cur = struct.unpack_from("<I", live, rm["off"] + side)[0]
                    d = DB + r["num"] * DS + 0x14 + side
                    curd = struct.unpack_from("<I", live, d)[0]
                    print("  #%d winner %s -> #%d %s side: master array %s, detail %s" % (
                        x["num"], calmap.name(cl, t), r["num"], "home" if side == 0 else "away",
                        calmap.name(cl, cur), calmap.name(cl, curd)))
                    if cur == 0xFFFFFFFF and curd == 0xFFFFFFFF:
                        struct.pack_into("<I", new, rm["off"] + side, t)
                        struct.pack_into("<I", new, d, t)
                        n += 1
    print("cup placements written: %d" % n)
    finish(argv, pid, base, live, new)


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    cmds = {"dump": lpsync.cmd_dump, "order": cmd_order, "birth-slave": cmd_birth_slave,
            "birth-master": cmd_birth_master, "clubb": cmd_clubb, "loop-slave": cmd_loop_slave, "cmp": cmd_cmp,
            "cupfix": cmd_cupfix}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    cmds[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
