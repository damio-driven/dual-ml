"""Pair birth and full sync loop (spike, stage 7). Probe tool, test careers
only. Writes only with --write, after saving the whole live block to --pre.

    python -I tools\\lpsync.py dump OUT.bin.z
        save the live block (zlib) and print club / date / sha256
    python -I tools\\lpsync.py birth-slave MASTER_DUMP --pre P [--write]
        live = the slave at day zero (same date as MASTER_DUMP). The slave
        receives the master's whole block EXCEPT (kept from the live slave):
        tail 0x1642A30-0x1880000, user formation 0x0CB7000-0x0CB8000, the
        heap pointer 0x1877070, the user markers of both user clubs
        (+0x28C..+0x293, +0x41C..+0x41F), the slave's user league (matchday
        array + detail records of the league where the slave club has >= 30
        matches) and that league's order list, club B's whole player records
        (club B in either world) and club B's squad parts of its club record
        (+0x14C..+0x28B, +0x294..+0x2EB, count +0x426). The user day calendar
        0x1642A40 is rebuilt for club B from the new world (tmtransplant).
    python -I tools\\lpsync.py birth-master SLAVE_DUMP --pre P [--write]
        live = the master at the same date. Written from SLAVE_DUMP: the
        slave club's league (matchday array + detail records), its order
        list, club B's player records and squad parts (as above).
    python -I tools\\lpsync.py clubb SLAVE_DUMP --pre P [--write] [--no-players]
        live = the master. Club B's matches played in SLAVE_DUMP (any
        competition) are written into the master's records of the same match
        number (same clubs required): played flag + everything from +0x1C;
        the master's AI result is reported if the master had already played
        it. Then the league table slots of club B's league are recomputed
        from the detail records, and club B's player records and squad parts
        are copied (tmclubb rules). Outside rows: reswrite.py ext COMP.
    python -I tools\\lpsync.py loop-slave MASTER_DUMP --pre P [--write] [--timestate]
        live = the slave; MASTER_DUMP at the same or a later date. The slave
        receives the master's whole block except tail, formation, pointer and
        the user markers; date from the master (+ tmtransplant.TIMESTATE with
        --timestate); club B's matches that the slave played and the master
        has unplayed or with another result keep the slave's version (table
        recomputed); user day calendar rebuilt. Reports club B's squad
        differences (master AI moves).
    python -I tools\\lpsync.py diff A B [--out F]
        differing bytes of two dumps by region (finer than resmap diff: per
        competition for calendars/detail records, per club for club records,
        per tail table).
    python -I tools\\lpsync.py squad SRC TOKEN
        club TOKEN's players (slot, id, name, contract end) and its squad list
"""
import ctypes
import datetime
import hashlib
import os
import struct
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import caldump  # noqa: E402
import resmap  # noqa: E402
import reswrite  # noqa: E402
import trtransplant  # noqa: E402
import trworld  # noqa: E402
import tmtransplant  # noqa: E402
from calmap import blockmap  # noqa: E402
from dualml import blockwrite, process  # noqa: E402

TAIL = (0x1642A30, 0x1880000)
FORMATION = (0x0CB7000, 0x0CB8000)
PTR = trtransplant.PTR
DATE = tmtransplant.DATE
ORDER_AREA = (0x0C13000, 0x0C36000)
PB, PS, NP = 0x40, 0x17C, 26475
CB, CS = 0xADF4CC, 0x690
CLUB_SQUAD = [(0x14C, 0x28C), (0x294, 0x2EC), (0x426, 0x427)]
DB, DS = calmap.DETAIL_BASE, calmap.DETAIL_SIZE
NMATCH = (0x1600000 - DB) // DS


def club_base(tok):
    return CB + (tok & 0x3FFF) * CS


def club_of(blk, s):
    return struct.unpack_from("<I", blk, PB + s * PS + 0xFC)[0]


def members(blk, comp):
    m = set()
    for md in calmap.by_comp(blk).get(comp, []):
        for r in md["recs"]:
            m.add(r["home"])
            m.add(r["away"])
    m.discard(0xFFFFFFFF)
    return m


def user_league(blk, tok):
    for comp, mds in calmap.by_comp(blk).items():
        if sum(1 for m in mds for r in m["recs"] if tok in (r["home"], r["away"])) >= 30:
            return comp
    return None


def league_ranges(blk, comp):
    ms = calmap.by_comp(blk)[comp]
    lo, hi = ms[0]["off"], ms[-1]["off"] + calmap.MD_SIZE
    nums = sorted(r["num"] for m in ms for r in m["recs"])
    return [(lo, hi), (DB + nums[0] * DS, DB + (nums[-1] + 1) * DS)]


def order_off(blk, comp):
    mem = members(blk, comp)
    n = len(mem)
    hits = []
    for o in range(ORDER_AREA[0], ORDER_AREA[1] - 4 * n, 4):
        if struct.unpack_from("<I", blk, o)[0] in mem and set(struct.unpack_from("<%dI" % n, blk, o)) == mem:
            hits.append(o)
    if len(hits) != 1:
        raise SystemExit("order list of comp 0x%x: %d candidates" % (comp, len(hits)))
    return hits[0], n


def b_slots(a, b, tok):
    return sorted(s for s in range(NP) if tok in (club_of(a, s), club_of(b, s)))


def detail_valid(blk, n):
    return struct.unpack_from("<I", blk, DB + n * DS)[0] == n


def club_matches(blk, tok):
    out = []
    for n in range(NMATCH):
        if not detail_valid(blk, n):
            continue
        x = calmap.detail(blk, n)
        if tok in (x["home"], x["away"]):
            out.append(x)
    return out


def write_live(pid, base, live, new, pre):
    rr = caldump.merge(caldump.ranges(live, bytes(new)), 16)
    if not pre or os.path.exists(pre):
        raise SystemExit("--pre FILE required and must not exist")
    with open(pre, "wb") as f:
        f.write(zlib.compress(live, 6))
    print("pre-write block saved:", pre)
    k = blockwrite._real_kernel32()
    h = k.OpenProcess(blockwrite.ACCESS, False, pid)
    if not h:
        raise SystemExit("OpenProcess for writing failed: %d" % ctypes.get_last_error())
    bad = 0
    try:
        for s, e in rr:
            n = ctypes.c_size_t(0)
            ok = k.WriteProcessMemory(h, ctypes.c_void_p(base + s), bytes(new[s:e]), e - s, ctypes.byref(n))
            if not ok or n.value != e - s:
                bad += 1
    finally:
        k.CloseHandle(h)
    with process.GameProcess(pid) as p:
        back = p.read_block(base)
    diff = caldump.ranges(back, bytes(new))
    print("write failures: %d; read-back differs in %d ranges" % (bad, len(diff)))
    wf = pre.replace("_pre", "_written") if "_pre" in pre else pre + ".written"
    with open(wf, "wb") as f:
        f.write(zlib.compress(bytes(new), 6))
    print("written block saved:", wf)


def summary(live, new):
    rr = caldump.merge(caldump.ranges(live, bytes(new)), 16)
    print("to write: %d ranges, %d bytes; differing bytes: %d" % (
        len(rr), sum(e - s for s, e in rr), sum(1 for s, e in rr for i in range(s, e) if live[i] != new[i])))


def opt(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def args_of(argv):
    skip = set()
    for name in ("--pre", "--out"):
        if name in argv:
            skip.add(argv.index(name) + 1)
    return [a for i, a in enumerate(argv) if not a.startswith("--") and i not in skip]


def head(live, src):
    cl = blockmap.clubs(live)
    lu, su = blockmap.user_club_token(live), blockmap.user_club_token(src)
    print("live: %s %s   src: %s %s" % (calmap.name(cl, lu), blockmap.current_date(live),
                                         calmap.name(cl, su), blockmap.current_date(src)))
    return cl, lu, su


def dt(blk):
    y, m, d = struct.unpack_from("<HBB", blk, DATE[0] + 8)
    return datetime.date(y, m, d)


# ---------------------------------------------------------------- commands

def cmd_dump(argv):
    out = argv[0]
    if os.path.exists(out):
        raise SystemExit("exists: " + out)
    blk = calmap.load("live")
    with open(out, "wb") as f:
        f.write(zlib.compress(blk, 6))
    print(caldump.info(blk))
    print("saved", out)


def copy_squad(new, src, tok, slots):
    for s in slots:
        o = PB + s * PS
        if trworld.pid(src, s) != trworld.pid(new, s):
            raise SystemExit("slot %d holds another player" % s)
        new[o:o + PS] = src[o:o + PS]
    cb = club_base(tok)
    for lo, hi in CLUB_SQUAD:
        new[cb + lo:cb + hi] = src[cb + lo:cb + hi]


def cmd_birth_slave(argv):
    src = calmap.load(args_of(argv)[0])
    pid, base, live = trtransplant.live_block()
    cl, lu, su = head(live, src)
    if lu == su:
        raise SystemExit("same user club")
    if dt(src) != dt(live):
        raise SystemExit("dates differ")
    new = bytearray(src)
    for lo, hi in (TAIL, FORMATION, PTR):
        new[lo:hi] = live[lo:hi]
    for t in (lu, su):
        cb = club_base(t)
        new[cb + 0x28C:cb + 0x294] = live[cb + 0x28C:cb + 0x294]
        new[cb + 0x41C:cb + 0x420] = live[cb + 0x41C:cb + 0x420]
    comp = user_league(live, lu)
    for lo, hi in league_ranges(live, comp):
        new[lo:hi] = live[lo:hi]
    oo, n = order_off(live, comp)
    new[oo:oo + 4 * n] = live[oo:oo + 4 * n]
    slots = b_slots(live, src, lu)
    copy_squad(new, live, lu, slots)
    print("kept from the slave: league 0x%x (+ order list 0x%x), %d player records of %s, squad parts" % (
        comp, oo, len(slots), calmap.name(cl, lu)))
    old, now = tmtransplant.rebuild_daycal(new, lu)
    ch = sorted(k for k in set(old) | set(now) if old.get(k) != now.get(k))
    print("day calendar: %d entries before, %d after, %d changed" % (len(old), len(now), len(ch)))
    for k in ch:
        for tag, d in (("was", old), ("now", now)):
            if k in d:
                num, c = struct.unpack_from("<HH", d[k], 0)
                x = calmap.detail(bytes(new), num) if num != 0xFFFF else None
                print("   day %3d %s #%-5s comp 0x%-4x %s" % (k, tag, num, c, "" if x is None else "%s %s - %s" % (
                    x["date"], calmap.name(cl, x["home"]), calmap.name(cl, x["away"]))))
    summary(live, new)
    if "--write" in argv:
        write_live(pid, base, live, new, opt(argv, "--pre"))
    else:
        print("dry run: nothing written")


def cmd_birth_master(argv):
    src = calmap.load(args_of(argv)[0])
    pid, base, live = trtransplant.live_block()
    cl, lu, su = head(live, src)
    if dt(src) != dt(live):
        raise SystemExit("dates differ")
    comp = user_league(src, su)
    a = calmap.by_comp(src)[comp]
    b = calmap.by_comp(live)[comp]
    if [m["off"] for m in a] != [m["off"] for m in b]:
        raise SystemExit("matchday layout differs")
    new = bytearray(live)
    for lo, hi in league_ranges(src, comp):
        new[lo:hi] = src[lo:hi]
    oo, n = order_off(src, comp)
    oo2, _ = order_off(live, comp)
    if oo != oo2:
        raise SystemExit("order list at another offset")
    new[oo:oo + 4 * n] = src[oo:oo + 4 * n]
    slots = b_slots(live, src, su)
    copy_squad(new, src, su, slots)
    print("from the slave: league 0x%x (+ order list 0x%x), %d player records of %s, squad parts" % (
        comp, oo, len(slots), calmap.name(cl, su)))
    summary(live, new)
    if "--write" in argv:
        write_live(pid, base, live, new, opt(argv, "--pre"))
    else:
        print("dry run: nothing written")


def b_match_copy(new, src, live, tok, cl, label):
    """Club tok's matches played in src: into new (same match number, same
    clubs). Returns the set of competitions touched."""
    comps = set()
    for x in club_matches(src, tok):
        if not x["played"]:
            continue
        n = x["num"]
        if not detail_valid(live, n):
            print("  #%d not in %s" % (n, label))
            continue
        y = calmap.detail(live, n)
        if (y["home"], y["away"]) != (x["home"], x["away"]):
            print("  #%d: other clubs in %s (%s - %s)" % (n, label, calmap.name(cl, y["home"]), calmap.name(cl, y["away"])))
            continue
        o = DB + n * DS
        if live[o + 7] & 0x40 and live[o + 0x1C:o + DS] == src[o + 0x1C:o + DS]:
            continue
        note = "unplayed" if not y["played"] else "PLAYED %d-%d (other version)" % (y["hg"], y["ag"])
        print("  #%-5d comp 0x%-4x %s %s %d-%d %s   (%s had: %s)" % (
            n, x["comp"], x["date"], calmap.name(cl, x["home"]), x["hg"], x["ag"], calmap.name(cl, x["away"]),
            label, note))
        new[o + 7] = (live[o + 7] & ~0x40) | (src[o + 7] & 0x40)
        new[o + 0x1C:o + DS] = src[o + 0x1C:o + DS]
        comps.add(x["comp"])
    return comps


def squad_report(a, b, tok, cl, la, lb):
    sa = {trworld.pid(a, s): s for s in range(NP) if club_of(a, s) == tok}
    sb = {trworld.pid(b, s): s for s in range(NP) if club_of(b, s) == tok}
    print("%s: %d players in %s, %d in %s" % (calmap.name(cl, tok), len(sa), la, len(sb), lb))
    for i in sorted(set(sa) - set(sb)):
        s = sa[i]
        print("   only in %s: %s -> in %s at %s" % (la, trworld.pname(a, s), lb, calmap.name(cl, club_of(b, s))))
    for i in sorted(set(sb) - set(sa)):
        s = sb[i]
        print("   only in %s: %s -> in %s at %s" % (lb, trworld.pname(b, s), la, calmap.name(cl, club_of(a, s))))
    cb = club_base(tok)
    print("   squad count %s %d, %s %d; squad parts equal: %s" % (
        la, a[cb + 0x426], lb, b[cb + 0x426],
        all(a[cb + lo:cb + hi] == b[cb + lo:cb + hi] for lo, hi in CLUB_SQUAD)))


def cmd_clubb(argv):
    src = calmap.load(args_of(argv)[0])
    pid, base, live = trtransplant.live_block()
    cl, lu, su = head(live, src)
    tok = su
    new = bytearray(live)
    comps = b_match_copy(new, src, live, tok, cl, "master")
    lg = user_league(src, tok)
    if lg in comps:
        reswrite.apply_table(new, lg, cl)
    squad_report(src, live, tok, cl, "slave", "master")
    if "--no-players" not in argv:
        slots = b_slots(live, src, tok)
        copy_squad(new, src, tok, slots)
        print("player records copied: %d; squad parts copied" % len(slots))
    summary(live, new)
    if "--write" in argv:
        write_live(pid, base, live, new, opt(argv, "--pre"))
    else:
        print("dry run: nothing written")


def cmd_loop_slave(argv):
    src = calmap.load(args_of(argv)[0])
    pid, base, live = trtransplant.live_block()
    cl, lu, su = head(live, src)
    if lu == su:
        raise SystemExit("same user club")
    if dt(src) < dt(live):
        raise SystemExit("master dump is earlier than the slave: backward jump refused")
    print("date jump: %s -> %s (%d days)" % (dt(live), dt(src), (dt(src) - dt(live)).days))
    new = bytearray(src)
    for lo, hi in (TAIL, FORMATION, PTR):
        new[lo:hi] = live[lo:hi]
    for t in (lu, su):
        cb = club_base(t)
        new[cb + 0x28C:cb + 0x294] = live[cb + 0x28C:cb + 0x294]
        new[cb + 0x41C:cb + 0x420] = live[cb + 0x41C:cb + 0x420]
    new[DATE[0]:DATE[1]] = src[DATE[0]:DATE[1]]
    if "--timestate" in argv:
        for lo, hi in tmtransplant.TIMESTATE:
            new[lo:hi] = src[lo:hi]
        print("time state: %d ranges from the master" % len(tmtransplant.TIMESTATE))
    comps = b_match_copy(new, live, src, lu, cl, "master")
    for c in comps:
        if c == user_league(live, lu):
            reswrite.apply_table(new, c, cl)
    if comps:
        print("club B's matches kept from the slave in comps: %s" % ", ".join("0x%x" % c for c in comps))
    squad_report(live, src, lu, cl, "slave", "master")
    old, now = tmtransplant.rebuild_daycal(new, lu)
    ch = sorted(k for k in set(old) | set(now) if old.get(k) != now.get(k))
    print("day calendar: %d entries before, %d after, %d changed" % (len(old), len(now), len(ch)))
    summary(live, new)
    if "--write" in argv:
        write_live(pid, base, live, new, opt(argv, "--pre"))
    else:
        print("dry run: nothing written")


TAIL_AREAS = [
    (0x1642A2C, 0x1642A40, "date / user club"),
    (0x1642A40, 0x1642A40 + 366 * 16, "user day calendar"),
    (0x16EC000, 0x16ED000, "budget area 0x16ECxxx"),
    (0x1819000, 0x181C000, "transfer list"),
    (0x181C000, 0x181E000, "user contracts table 0x181Cxxx"),
    (0x181ED00, 0x1821000, "messages"),
    (0x182157C, 0x182157C + 12 * 16 * 0x20, "user agenda"),
    (0x1877070, 0x1877078, "heap pointer"),
]


def region(off, cache):
    if off < PB:
        return "block header"
    if PB <= off < PB + NP * PS:
        return "player records +0x%03x" % ((off - PB) % PS)
    if CB <= off < CB + 731 * CS:
        k = (off - CB) % CS
        for s in resmap.SLOTS:
            if s <= k < s + 0x14:
                return "club records: stat slot +0x%03x" % s
        if 0x14C <= k < 0x2EC:
            return "club records: squad/line-up +0x14C-0x2EB"
        return "club records: other"
    if ORDER_AREA[0] <= off < ORDER_AREA[1]:
        return "standings order lists"
    if 0x0C36000 <= off < 0x0CB7000:
        return "team sheets 0x0C36000-0x0CB7000"
    if FORMATION[0] <= off < FORMATION[1]:
        return "user formation"
    if calmap.MD_BASE <= off < DB:
        comp = cache.get(("md", (off - calmap.MD_BASE) // calmap.MD_SIZE))
        return "matchday array comp 0x%x" % comp if comp is not None else "calendar array / draw pool"
    if DB <= off < DB + NMATCH * DS:
        n = (off - DB) // DS
        comp = cache.get(("dt", n))
        k = (off - DB) % DS
        part = "header" if k < 0x1C else ("score" if k < 0x20 else "entries")
        return "detail records comp 0x%x %s" % (comp if comp is not None else 0xFFFF, part)
    for lo, hi, lab in TAIL_AREAS:
        if lo <= off < hi:
            return "tail: " + lab
    if TAIL[0] <= off < TAIL[1]:
        return "tail: other 0x%04x0000" % (off >> 16)
    return "other 0x%05x000" % (off >> 12)


def cmd_diff(argv):
    a, b = (calmap.load(x) for x in args_of(argv)[:2])
    cache = {}
    for i, m in enumerate(calmap.matchdays(b)):
        cache[("md", i)] = m["comp"]
    for n in range(NMATCH):
        if detail_valid(b, n):
            cache[("dt", n)] = struct.unpack_from("<H", b, DB + n * DS + 4)[0]
    raw = caldump.ranges(a, b)
    per = {}
    rng = {}
    for s, e in raw:
        for o in range(s, e):
            k = region(o, cache)
            per[k] = per.get(k, 0) + 1
        k = region(s, cache)
        rng.setdefault(k, []).append((s, e))
    clubs = {}
    for s, e in raw:
        if CB <= s < CB + 731 * CS:
            t = (s - CB) // CS
            clubs[t] = clubs.get(t, 0) + (e - s)
    players = {(s - PB) // PS for s, e in raw if PB <= s < PB + NP * PS}
    cl = blockmap.clubs(b)
    idx = {t & 0x3FFF: t for t in cl}
    lines = ["A: " + caldump.info(a), "B: " + caldump.info(b),
             "differing bytes %d in %d raw ranges; player records touched %d; club records touched %d" % (
                 sum(e - s for s, e in raw), len(raw), len(players), len(clubs))]
    for k, n in sorted(per.items(), key=lambda t: -t[1]):
        rs = rng.get(k, [])
        lines.append("%8d  %-48s %5d ranges  %s" % (n, k, len(rs), " ".join("0x%07x-0x%07x" % (s, e) for s, e in rs[:4])))
    lines.append("club records by club (bytes):")
    for t, n in sorted(clubs.items(), key=lambda t: -t[1])[:25]:
        lines.append("   %-26s %d" % (calmap.name(cl, idx.get(t, 0xFFFFFFFF)), n))
    text = "\n".join(lines)
    print(text)
    out = opt(argv, "--out")
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.write(text + "\n")


def cmd_squad(argv):
    blk = calmap.load(argv[0])
    tok = int(argv[1], 16)
    cl = blockmap.clubs(blk)
    n = 0
    for s in range(NP):
        if club_of(blk, s) == tok:
            o = PB + s * PS
            y, m, d = struct.unpack_from("<HBB", blk, o + 0x108)
            print("  %5d %7d %-26s contract %02d/%02d/%04d  +0x120 %s" % (
                s, trworld.pid(blk, s), trworld.pname(blk, s)[:26], d, m, y, blk[o + 0x120:o + 0x128].hex()))
            n += 1
    cb = club_base(tok)
    print("%s: %d players, squad count +0x426 = %d" % (calmap.name(cl, tok), n, blk[cb + 0x426]))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv:
        print(__doc__)
        return 2
    cmds = {"dump": cmd_dump, "birth-slave": cmd_birth_slave, "birth-master": cmd_birth_master,
            "clubb": cmd_clubb, "loop-slave": cmd_loop_slave, "diff": cmd_diff, "squad": cmd_squad}
    if argv[0] not in cmds:
        print(__doc__)
        return 2
    cmds[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
