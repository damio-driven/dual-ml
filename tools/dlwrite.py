"""Deals between the two owned clubs (spike, stage 8). Probe tool, test
careers only. Dry run unless --write; with --write the whole live block is
saved to --pre FILE (must not exist) first, then the changed ranges are
written and read back.

World words: A = the master's user club, B = the slave's user club (an AI
club in the master). Every deal is written first into the MASTER (live =
master, user = A), then the slave gets the master's world by the loop
transplant plus its own user-side entries (command `slave`).

    python -I tools\\dlwrite.py sell PID TOKEN [--fee N] [--wage N] [--end D/M/Y]
            [--loan-end D/M/Y] [--pre F --write]
        master: user player PID goes to club TOKEN (hex). Permanent, or a
        loan out with --loan-end (rules of the game's own loan out, stage
        5 (d)): record +0xFC TOKEN, +0x130 user (owner), +0x13C loan end,
        +0x10C |= 0x30, +0x117 |= 0x41, +0x11A = 1; user tables: rows of
        the "fill" tables KEPT, the three 0x6C squad copies close up, the
        status row moves to the end of the used rows with C2. Permanent:
        as dealwrite sell (+0x117 |= 0x40 as the game did). Budget += fee.
    python -I tools\\dlwrite.py buy PID [--fee N] [--wage N] [--end D/M/Y]
            [--loan-end D/M/Y] [--template ID] [--pre F --write]
        master: player PID of an AI club comes to the user club (dealwrite
        buy: permanent, or a loan in with --loan-end).
    python -I tools\\dlwrite.py swap IN_ID OUT_ID [--fee N] [--wage N]
            [--end D/M/Y] [--out-wage N] [--out-end D/M/Y] [--template ID]
        master: exchange, OUT_ID (user) goes to IN_ID's club, IN_ID comes
        in; --fee = cash paid by the user club (negative: received).
    python -I tools\\dlwrite.py exercise PID [--fee N] [--wage N] [--end D/M/Y]
        either world: buy option of a loan exercised from outside. Record:
        +0x13C cleared, +0x11A = 0 (the "on loan" marker; added after the
        stage-8 run, where it was poked by hand in the slave at 03/01),
        +0x138 date, +0x108 end, +0x12C wage (owner club
        stays at +0x130 = previous club). User side: if the user club is
        the owner (player loaned out): rows reset, status C3, budget +=
        fee; if the user club is the borrower: status C2 -> C1, budget -=
        fee.
    python -I tools\\dlwrite.py slave MASTER_DUMP [--budget N] [--template ID]
            [--pre F --write]
        slave: the loop transplant of lpsync.py loop-slave (master's whole
        block except tail, user formation, heap pointer, user markers; club
        B's matches kept when the master differs; day calendar rebuilt),
        then club B's user side from the squad lists old (live) -> new
        (master): permanent leaver -> rows reset + status C3; loaned-out
        leaver (owner B) -> loan-out rule above; newcomer -> rows (template
        = --template ID or the first remaining player), status C1 / C2;
        a player whose loan became permanent -> status C2 -> C1; user
        formation remapped; budget += --budget (signed yen).
    python -I tools\\dlwrite.py undo SLAVE_DUMP MASTER_BEFORE_DUMP [--pre F --write]
        master: undo the master AI's moves on club B (= the slave's user
        club) since MASTER_BEFORE_DUMP: AI arrivals at B go back to their
        club of BEFORE (transfer fields restored, squad lists, shirt
        numbers, counts and team sheets of both clubs), AI departures from
        B come back; then B's records and squad parts from the slave.
    python -I tools\\dlwrite.py restore DUMP [--pre F --write]
        put the live block back to DUMP (everything but the heap pointer):
        to undo a write made on the same loaded state
    python -I tools\\dlwrite.py sheets SRC TOKEN [TOKEN...]
        print the team-sheet list of each club and the user formation

Team sheets (found in stage 8): entries of 0x258 bytes from 0x0C4CA1C,
index = club token & 0x3FFF (u32 index at +0), u32 manager id at +4, name
at +8, formation presets, then at +0x20C the sheet header, +0x220 the 40 x
u8 squad-index list (XI first), +0x248.. role bytes. Entry 731 (one past
the last club) is the USER FORMATION (0x0CB7D84 = 0x0C4CA1C + 731*0x258 +
0x220). The user club's own entry mirrors it. Every deal remaps the lists
of the clubs involved (the user formation, the user club's entry and the
other club's entry) as the game does (dealwrite.formation_remove / _add).
Money: N in yen as on screen (stored / 12500).
"""
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import caldump  # noqa: E402
import dealmap  # noqa: E402
import dealwrite as dw  # noqa: E402
import lpsync as lp  # noqa: E402
import reswrite  # noqa: E402
import tmtransplant  # noqa: E402
import trtransplant  # noqa: E402
import trworld  # noqa: E402
from calmap import blockmap  # noqa: E402

TS0, TSS, TS_LIST = 0xC4CA1C, 0x258, 0x220
USER_ENTRY = 731
NOLOAN = struct.pack("<HBB", 0xFFFF, 0, 0)


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def sheet_list(blk, tok):
    idx = USER_ENTRY if tok is None else tok & 0x3FFF
    x = TS0 + idx * TSS
    if u32(blk, x) != idx:
        raise SystemExit("team sheet %d: index field %d" % (idx, u32(blk, x)))
    return x + TS_LIST


def squad(blk, tok):
    b = dealmap.club_base(tok)
    return [struct.unpack_from("<II", blk, b + 0x14C + 8 * k) for k in range(blk[b + 0x426])]


def remap(p, lbase, old, new, label):
    """List of squad indices at lbase: from squad list old to new, as the
    game does: leavers removed (highest index first), newcomers added."""
    before = bytes(p.new[lbase:lbase + 40])
    for k in sorted((k for k, e in enumerate(old) if e not in new), reverse=True):
        dw.formation_remove(p, k, lbase)
    mid = [e for e in old if e in new]
    if new[:len(mid)] != mid:
        print("  WARNING %s: squad order changed, newcomers not placed" % label)
        return
    for k in range(len(mid), len(new)):
        dw.formation_add(p, k, lbase)
    after = bytes(p.new[lbase:lbase + 40])
    if after != before:
        print("  %s list 0x%07x: %s -> %s" % (label, lbase, before[:20].hex(), after[:20].hex()))


def has_loan(blk, o):
    return bytes(blk[o + 0x13C:o + 0x140]) != NOLOAN


def status_move_end(p, s, pid, code):
    """Status table: row of (s, pid) moved after the last used row (the
    others close up), status byte = code (game's loan out, stage 5 (d))."""
    start, st, n = 0x17B5AB4, 0x10, 40
    rows = [bytes(p.new[start + st * k:start + st * k + st]) for k in range(n)]
    k = next(i for i, r in enumerate(rows) if struct.unpack_from("<II", r) == (s, pid))
    used = max(i for i, r in enumerate(rows) if r[0xC] != 0xC7)
    row = bytearray(rows.pop(k))
    row[0xC] = code
    rows.insert(used, bytes(row))
    p.put(start, b"".join(rows))


def tables_loan_out(p, s, pid):
    for start, st, n, rule in dw.TABLES:
        rows = [start + st * k for k in range(n)]
        hit = [r for r in rows if struct.unpack_from("<II", p.new, r) == (s, pid)]
        if not hit:
            continue
        r = hit[0]
        if rule == "status":
            status_move_end(p, s, pid, 0xC2)
        elif rule == "compact":
            k = rows.index(r)
            last = n - 1
            body = bytes(p.new[rows[k + 1]:rows[last] + st]) + dw.FREE_KEY + bytes(st - 8)
            p.put(r, body[:(last - k + 1) * st])


def status_set(p, s, pid, code):
    start, st, n = 0x17B5AB4, 0x10, 40
    for k in range(n):
        r = start + st * k
        if struct.unpack_from("<II", p.new, r) == (s, pid):
            old = p.new[r + 0xC]
            p.new[r + 0xC] = code
            return old
    return None


def budget_add(p, yen):
    v = struct.unpack_from("<i", p.new, dw.BUDGET)[0] + int(yen) // dw.WAGE_YEN
    struct.pack_into("<i", p.new, dw.BUDGET, v)


def remap_clubs(p, olds, user):
    """olds: {token: old squad}. Remap each club's team-sheet list and, for
    the user club, the user formation too."""
    for tok, old in olds.items():
        new = squad(bytes(p.new), tok)
        if new == old:
            continue
        remap(p, sheet_list(p.new, tok), old, new, "sheet %s" % hex(tok))
        if tok == user:
            remap(p, sheet_list(p.new, None), old, new, "user formation")


def do_sell(p, argv, pid, tok):
    live = p.live
    user = blockmap.user_club_token(live)
    s, o = dw.rec_off(live, pid)
    loan = dw.opt(argv, "--loan-end")
    print("sell %d %s to 0x%08x%s" % (pid, trworld.pname(live, s), tok, " (loan to %s)" % loan if loan else ""))
    struct.pack_into("<I", p.new, o + 0xFC, tok)
    struct.pack_into("<I", p.new, o + 0x130, user)
    p.new[o + 0x10C] |= 0x30
    if loan:
        p.put(o + 0x13C, dw.pdate(loan, live))
        p.new[o + 0x117] |= 0x41
        p.new[o + 0x11A] = 1
    else:
        p.new[o + 0x117] |= 0x40
        for k in range(0xF8, 0xBC, -4):
            if bytes(p.new[o + k:o + k + 4]) == bytes.fromhex(dw.opt(argv, "--hist", "0300c002")):
                p.put(o + k, bytes.fromhex("ffff0000"))
                break
        p.put(o + 0x138, dw.pdate(dw.opt(argv, "--date"), live))
        if dw.opt(argv, "--end"):
            p.put(o + 0x108, dw.pdate(dw.opt(argv, "--end"), live))
        if dw.opt(argv, "--wage"):
            struct.pack_into("<I", p.new, o + 0x12C, int(dw.opt(argv, "--wage")) // dw.WAGE_YEN)
    dw.club_remove(p, user, s, pid)
    num = dw.club_add(p, tok, s, pid, int(dw.opt(argv, "--number")) if dw.opt(argv, "--number") else None)
    print("  shirt number at the new club: %d" % num)
    if loan:
        tables_loan_out(p, s, pid)
    else:
        dw.tables_remove(p, s, pid)
    budget_add(p, int(dw.opt(argv, "--fee", "0")))


def cmd_exercise(p, argv, pid):
    live = p.live
    user = blockmap.user_club_token(live)
    s, o = dw.rec_off(live, pid)
    if not has_loan(live, o):
        raise SystemExit("player %d is not on loan" % pid)
    owner, club = u32(live, o + 0x130), u32(live, o + 0xFC)
    print("exercise option on %d %s: owner 0x%08x, borrower 0x%08x" % (pid, trworld.pname(live, s), owner, club))
    p.put(o + 0x13C, NOLOAN)
    # +0x11A = 1 marks "on loan": the game's own loan return clears it, and
    # the user's contracts screen leaves out players that still have it
    # (stage 8: Morucci was missing from `La mia squadra` until cleared)
    p.new[o + 0x11A] = 0
    p.put(o + 0x138, dw.pdate(dw.opt(argv, "--date"), live))
    if dw.opt(argv, "--end"):
        p.put(o + 0x108, dw.pdate(dw.opt(argv, "--end"), live))
    if dw.opt(argv, "--wage"):
        struct.pack_into("<I", p.new, o + 0x12C, int(dw.opt(argv, "--wage")) // dw.WAGE_YEN)
    fee = int(dw.opt(argv, "--fee", "0"))
    if owner == user:
        dw.tables_remove(p, s, pid)
        budget_add(p, fee)
        print("  user = owner: rows reset, status C3, budget + %d" % fee)
    elif club == user:
        print("  user = borrower: status %s -> C1, budget - %d" % (
            hex(status_set(p, s, pid, 0xC1) or 0), fee))
        budget_add(p, -fee)


def cmd_slave(argv):
    src = calmap.load(lp.args_of(argv)[0])
    pid, base, live = trtransplant.live_block()
    cl, lu, su = lp.head(live, src)
    if lu == su:
        raise SystemExit("same user club")
    if lp.dt(src) < lp.dt(live):
        raise SystemExit("master dump is earlier than the slave: backward jump refused")
    print("date jump: %s -> %s (%d days)" % (lp.dt(live), lp.dt(src), (lp.dt(src) - lp.dt(live)).days))
    new = bytearray(src)
    for lo, hi in (lp.TAIL, lp.FORMATION, lp.PTR):
        new[lo:hi] = live[lo:hi]
    for t in (lu, su):
        cb = lp.club_base(t)
        new[cb + 0x28C:cb + 0x294] = live[cb + 0x28C:cb + 0x294]
        new[cb + 0x41C:cb + 0x420] = live[cb + 0x41C:cb + 0x420]
    new[lp.DATE[0]:lp.DATE[1]] = src[lp.DATE[0]:lp.DATE[1]]
    comps = lp.b_match_copy(new, live, src, lu, cl, "master")
    for c in comps:
        if c == lp.user_league(live, lu):
            reswrite.apply_table(new, c, cl)
    lp.squad_report(live, src, lu, cl, "slave", "master")
    old, now = tmtransplant.rebuild_daycal(new, lu)
    print("day calendar: %d changed" % sum(1 for k in set(old) | set(now) if old.get(k) != now.get(k)))
    # club B's user side
    p = dw.Plan(live)
    p.new = new
    sq_old, sq_new = squad(live, lu), squad(bytes(new), lu)
    tid = dw.opt(argv, "--template")
    if tid:
        tpl = (trworld.id_index(live)[int(tid)], int(tid))
    else:
        tpl = next(e for e in sq_old if e in sq_new)
    for e in sq_old:
        if e in sq_new:
            continue
        o = lp.PB + e[0] * lp.PS
        if has_loan(new, o) and u32(new, o + 0x130) == lu:
            print("  leaver %s: loaned out to 0x%08x -> loan-out rows" % (trworld.pname(new, e[0]), u32(new, o + 0xFC)))
            tables_loan_out(p, *e)
        else:
            print("  leaver %s: permanent to 0x%08x -> rows reset, C3" % (trworld.pname(new, e[0]), u32(new, o + 0xFC)))
            dw.tables_remove(p, *e)
    for e in sq_new:
        if e in sq_old:
            o = lp.PB + e[0] * lp.PS
            if has_loan(live, o) and not has_loan(new, o):
                print("  %s: loan became permanent -> status %s -> C1" % (
                    trworld.pname(new, e[0]), hex(status_set(p, *e, 0xC1) or 0)))
            continue
        o = lp.PB + e[0] * lp.PS
        kind = "loan" if has_loan(new, o) and u32(new, o + 0x130) != lu else "buy"
        print("  newcomer %s from 0x%08x: %s rows (template %s)" % (
            trworld.pname(new, e[0]), u32(new, o + 0x130), kind, trworld.pname(live, tpl[0])))
        dw.tables_add(p, e[0], e[1], tpl, kind)
    remap(p, lp.FORM_LIST if hasattr(lp, "FORM_LIST") else dw.FORM_LIST, sq_old, sq_new, "user formation")
    if dw.opt(argv, "--budget"):
        budget_add(p, int(dw.opt(argv, "--budget")))
        print("  budget %+d yen" % int(dw.opt(argv, "--budget")))
    lp.summary(live, new)
    if "--write" in argv:
        lp.write_live(pid, base, live, new, dw.opt(argv, "--pre"))
    else:
        print("dry run: nothing written")


MOVE_FIELDS = [(0xC0, 0xFC), (0xFC, 0x100), (0x108, 0x10C), (0x11A, 0x11B), (0x12C, 0x140)]


def cmd_undo(argv):
    """master: undo what the master's AI did to club B since BEFORE, using
    the slave's club B (SLAVE_DUMP): players the AI brought to B go back to
    the club they had in BEFORE (transfer fields of the record restored,
    both squad lists and team sheets fixed); players the AI took away from
    B come back; then club B's player records and squad parts are copied
    from the slave (lpsync clubb rules) and B's team sheet is remapped."""
    a = lp.args_of(argv)
    src, bef = calmap.load(a[0]), calmap.load(a[1])
    pid, base, live = trtransplant.live_block()
    cl, lu, su = lp.head(live, src)
    tok = su
    p = dw.Plan(live)
    m_b, s_b = squad(live, tok), squad(src, tok)
    touched = {tok: m_b}
    for e in m_b:
        if e in s_b:
            continue
        o = lp.PB + e[0] * lp.PS
        old = u32(bef, o + 0xFC)
        print("  AI arrival %s: back to %s" % (trworld.pname(live, e[0]), calmap.name(cl, old)))
        for lo, hi in MOVE_FIELDS:
            p.new[o + lo:o + hi] = bef[o + lo:o + hi]
        if old != 0xFFFFFFFF:
            touched.setdefault(old, squad(live, old))
            dw.club_add(p, old, e[0], e[1])
    for e in s_b:
        if e in m_b:
            continue
        o = lp.PB + e[0] * lp.PS
        other = u32(live, o + 0xFC)
        print("  AI departure %s (now %s): back to %s" % (trworld.pname(live, e[0]), calmap.name(cl, other), calmap.name(cl, tok)))
        if other != 0xFFFFFFFF:
            touched.setdefault(other, squad(live, other))
            dw.club_remove(p, other, e[0], e[1])
    for e in s_b:
        o = lp.PB + e[0] * lp.PS
        p.new[o:o + lp.PS] = src[o:o + lp.PS]
    cb = lp.club_base(tok)
    for lo, hi in lp.CLUB_SQUAD:
        p.new[cb + lo:cb + hi] = src[cb + lo:cb + hi]
    for t, old in touched.items():
        new = squad(bytes(p.new), t)
        if new != old:
            remap(p, sheet_list(p.new, t), old, new, "sheet %s" % calmap.name(cl, t))
    lp.summary(live, p.new)
    if "--write" in argv:
        lp.write_live(pid, base, live, p.new, dw.opt(argv, "--pre"))
    else:
        print("dry run: nothing written")


def cmd_sheets(argv):
    blk = calmap.load(argv[0])
    cl = blockmap.clubs(blk)
    for t in [int(x, 16) for x in argv[1:]] + [None]:
        lb = sheet_list(blk, t)
        if t is None:
            print("user formation 0x%07x: %s roles %s" % (lb, blk[lb:lb + 40].hex(), blk[lb + 0x28:lb + 0x34].hex()))
            continue
        sq = squad(blk, t)
        names = [trworld.pname(blk, sq[k][0]).split()[-1] if k < len(sq) else "(%d)" % k for k in blk[lb:lb + 11]]
        print("%s 0x%07x (%d players): %s\n   XI: %s" % (calmap.name(cl, t), lb, len(sq), blk[lb:lb + 40].hex(), ", ".join(names)))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "slave":
        cmd_slave(argv[1:])
        return 0
    if argv[0] == "sheets":
        cmd_sheets(argv[1:])
        return 0
    if argv[0] == "undo":
        cmd_undo(argv[1:])
        return 0
    if argv[0] == "restore":
        # put the live block back to a saved block (all but the heap pointer)
        pre = calmap.load(lp.args_of(argv[1:])[0])
        pid, base, live = trtransplant.live_block()
        new = bytearray(pre)
        new[lp.PTR[0]:lp.PTR[1]] = live[lp.PTR[0]:lp.PTR[1]]
        lp.summary(live, new)
        if "--write" in argv:
            lp.write_live(pid, base, live, new, dw.opt(argv, "--pre"))
        return 0
    gpid, base, live = trtransplant.live_block()
    p = dw.Plan(live)
    user = blockmap.user_club_token(live)
    cmd = argv[0]
    if cmd == "sell":
        tok = int(argv[2], 16)
        olds = {user: squad(live, user), tok: squad(live, tok)}
        do_sell(p, argv, int(argv[1]), tok)
        remap_clubs(p, olds, user)
    elif cmd == "buy":
        pid = int(argv[1])
        s, o = dw.rec_off(live, pid)
        tok = u32(live, o + 0xFC)
        olds = {user: squad(live, user), tok: squad(live, tok)}
        dw.do_buy(p, argv, pid)
        remap_clubs(p, olds, user)
    elif cmd == "swap":
        in_id, out_id = int(argv[1]), int(argv[2])
        s_in, o_in = dw.rec_off(live, in_id)
        tok = u32(live, o_in + 0xFC)
        olds = {user: squad(live, user), tok: squad(live, tok)}
        sell_argv = []
        for k_out, k in (("--out-wage", "--wage"), ("--out-end", "--end")):
            if dw.opt(argv, k_out):
                sell_argv += [k, dw.opt(argv, k_out)]
        do_sell(p, sell_argv, out_id, tok)
        dw.do_buy(p, argv, in_id)
        remap_clubs(p, olds, user)
    elif cmd == "exercise":
        cmd_exercise(p, argv, int(argv[1]))
    else:
        print(__doc__)
        return 2
    rs = caldump.merge(caldump.ranges(live, bytes(p.new)), 4)
    cl = blockmap.clubs(live)
    tabs = dealmap.tables(bytes(p.new))
    for s_, e in rs:
        print("  0x%07x-0x%07x %4d %s" % (s_, e, e - s_, dealmap.label(s_, bytes(p.new), tabs, cl)[:80]))
    print("ranges %d, bytes %d" % (len(rs), sum(e - s_ for s_, e in rs)))
    if "--write" not in argv:
        print("dry run: nothing written")
        return 0
    lp.write_live(gpid, base, live, p.new, dw.opt(argv, "--pre"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
