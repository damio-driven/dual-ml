"""Apply a user-club deal from outside, by writing the block (spike, stage 5).
Probe tool, test careers only. Dry run unless --write; with --write the
whole live block is saved to --pre FILE (must not exist) first, then the
changed ranges are written and read back.

    python -I tools\\dealwrite.py poke OFF OLDHEX NEWHEX [--pre F --write]
        write NEWHEX at block offset OFF if the bytes there equal OLDHEX
    python -I tools\\dealwrite.py pokeabs ADDR OLDHEX NEWHEX [--write]
        same at an absolute process address (outside the block)
    python -I tools\\dealwrite.py buy PLAYER_ID [--fee N] [--wage N]
            [--end D/M/Y] [--date D/M/Y] [--loan-end D/M/Y] [--pre F --write]
        move a player of an AI club INTO the user club (permanent, or a
        loan when --loan-end is given): what the game itself wrote for a
        buy / loan in (stage 5, Part 1), see WHAT below
    python -I tools\\dealwrite.py sell PLAYER_ID TOKEN [--fee N] [--wage N]
            [--end D/M/Y] [--date D/M/Y] [--pre F --write]
        move a user-club player OUT to the AI club TOKEN (hex), permanent
    python -I tools\\dealwrite.py swap IN_ID OUT_ID [--fee N] [--number N]
            [--out-wage N] [...]
        an exchange: OUT_ID goes to IN_ID's club, IN_ID comes to the user
        club, in one write (sell, then buy)
    python -I tools\\dealwrite.py form-remove K [K...] [+K] [--sheet HEX]
        repair a formation list after squad-list changes, in the order they
        happened: K = squad index removed, +K = index added; default the
        user formation 0xCB7D84, --sheet = list start of an AI club's team
        sheet (Cagliari 0xC4FFCC in stage 5, found by diff)

Money: N in yen as on screen (stored / 12500). Dates default to the
block's current date. Contract end defaults to the record's.

WHAT (measured in stage 5, see docs/re-notes.md "affari del club utente"):
player record (0x40 + slot*0x17C):
  +0xFC club, +0x130 previous club (owner club for a loan), +0x138 date
  joined (permanent only), +0x13C loan end (0x0000FFFF = none), +0x12C
  annual wage (permanent only), +0x108 contract end (permanent only),
  +0x10C low bits |= 0x30, +0x11A = 1 on a loan in, club history
  (+0xC0..+0xFB, 15 pairs u16/u16) gets one pair appended
club records (0xADF4CC + idx*0x690): squad list +0x14C (40 x (slot,id)),
  leaver removed and the list closed up, newcomer appended; shirt numbers
  u16 x40 at +0x29A kept parallel (newcomer: lowest free number, or
  --number N; the game gave 6 to Mina and to Sugawara); count +0x426.
  (+0x294 u16 and +0x296 u32 are other fields: stage-3 tools that took the
  shirt array at +0x294 were off by 3 entries.)
user-only tables (tail): a row (slot, id, ...) per table, see TABLES;
  entering player -> first free row (key (0xFFFF,0) or (0,0)); leaving
  player -> row reset to (0xFFFF, 0, zeros) in place ("fill"), closed up
  ("compact", the three 0x6C tables), or kept with a status byte
  ("status", 0x17B5AB4). Row contents other than the key are copied from a
  template row (--template ID, a user player of similar kind) because the
  game's initial values were not all decoded; the contracts row
  (0x181C1C0) gets 8 zero bytes and the date joined.
budget 0x16ECC04 (i32, x12500 yen) -= fee (+= on a sale)
user formation 0xCB7D84 (40 x u8 squad index, XI first): on a sale the
  leaver's index is removed as the game does (formation_remove); the other
  club's team sheet must be repaired with form-remove --sheet (its address
  is not computed here).
Not written: the other club's team sheet (see above), ledger near
0x16EF2E4, signing history 0x1837754, lists 0x181EC58 / 0x1836AF4,
transfer events 0x1819900.., messages, outside nodes and news; the buy
option (the game does not store it in the block).
"""
import ctypes
import os
import struct
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import caldump  # noqa: E402
import dealmap  # noqa: E402
import trtransplant  # noqa: E402
import trworld  # noqa: E402
from calmap import blockmap  # noqa: E402
from dualml import blockwrite, process  # noqa: E402

PB, PS = 0x40, 0x17C
FREE_KEY = struct.pack("<II", 0xFFFF, 0)
FREE_KEYS = (FREE_KEY, bytes(8))
SHIRT = 0x29A
CONTRACTS = 0x181C1C0
WAGE_YEN = 12500
BUDGET = 0x16ECC04
# user-only tables: (start of row 0, stride, rows, rule) - start/stride from
# stage 5 scans of Roma's career; "fill" = first free row / reset in place,
# "compact" = closed up in squad order
TABLES = [
    # 03/12/2026 offline-5: the short table starts at 0x1674DA8 (40 rows of 0x18, ends at 0x1675168); 0x1674E38 was its row 6
    (0x1674DA8, 0x18, 40, "fill"),      # original squad stored in reverse
    (0x1675168, 0x2C, 69, "fill"),
    (0x16BF720, 0x170, 72, "fill"),     # rows 33-64: youth players
    (0x16E8E58, 0xC0, 72, "fill"),      # rows 33-64: youth players
    (0x16EE864, 0x34, 40, "fill"),
    (0x1719B94, 0x15FC, 40, "fill"),
    (0x17B5AB4, 0x10, 40, "status"),    # row kept; +0xC status byte
    (0x181C1C0, 0x18, 40, "fill"),
    (0x1872FB0, 0x6C, 40, "compact"),   # rebuilt at day change
    (0x187458C, 0x6C, 40, "compact"),
    (0x1875B68, 0x6C, 40, "compact"),
]
# 0x17B5AB4 +0xC: C0 original, C1 bought, C2 loaned in, C3 left (sold /
# exchanged), C4 released, C7 empty row
STATUS_IN = {"buy": 0xC1, "loan": 0xC2}
STATUS_OUT = 0xC3


def opt(argv, k, d=None):
    return argv[argv.index(k) + 1] if k in argv else d


def pdate(s, blk):
    if s is None:
        return blk[0x1642A34:0x1642A38]
    d, m, y = (int(x) for x in s.split("/"))
    return struct.pack("<HBB", y, m, d)


class Plan:
    def __init__(self, live):
        self.live = live
        self.new = bytearray(live)

    def put(self, off, data):
        self.new[off:off + len(data)] = data


def rec_off(blk, pid):
    s = trworld.id_index(blk)[pid]
    return s, PB + s * PS


def club_remove(p, tok, s, pid):
    b = dealmap.club_base(tok)
    ent = [struct.unpack_from("<II", p.new, b + 0x14C + 8 * k) for k in range(40)]
    k = ent.index((s, pid))
    keep = ent[:k] + ent[k + 1:] + [(0xFFFF, 0)]
    p.put(b + 0x14C, b"".join(struct.pack("<II", *e) for e in keep))
    sh = list(struct.unpack_from("<40H", p.new, b + SHIRT))
    sh = sh[:k] + sh[k + 1:] + [0]
    p.put(b + SHIRT, struct.pack("<40H", *sh))
    p.new[b + 0x426] -= 1


def club_add(p, tok, s, pid, number=None):
    b = dealmap.club_base(tok)
    ent = [struct.unpack_from("<II", p.new, b + 0x14C + 8 * k) for k in range(40)]
    k = p.new[b + 0x426]
    if ent[k][0] != 0xFFFF:
        raise SystemExit("club 0x%08x: entry %d not free" % (tok, k))
    p.put(b + 0x14C + 8 * k, struct.pack("<II", s, pid))
    used = set(struct.unpack_from("<40H", p.new, b + SHIRT)[:k])
    if number is None:
        number = next(n for n in range(1, 100) if n not in used)
    struct.pack_into("<H", p.new, b + SHIRT + 2 * k, number)
    p.new[b + 0x426] += 1
    return number


FORM_LIST = 0xCB7D84      # 40 x u8 squad-list index; first 11 = starting XI
FORM_ROLES = [0xCB7DAC + k for k in range(6)] + [0xCB7DB5]   # captain, takers


def formation_remove(p, k, base=FORM_LIST):
    """What the game did when squad index k left (stage 5, sale, exchange,
    and on the AI side the team sheet in 0x0C36000..): k dropped from the
    list, higher indices - 1, 0xFF appended; if k was in the XI (first 11)
    its place goes to the first bench entry (the game chose a bench player
    of the same role: not reproduced); role bytes (list+0x28..+0x2D,
    list+0x31) above k - 1, a role held by k goes to XI[0] (guess)."""
    lst = list(p.new[base:base + 40])
    if k in lst[:11] and len(lst) > 11 and lst[11] != 0xFF:
        i = lst.index(k)
        lst[i] = lst[11]
        del lst[11]
        lst.append(0xFF)
    else:
        lst = [x for x in lst if x != k] + [0xFF]
    lst = [x - 1 if x != 0xFF and x > k else x for x in lst]
    p.put(base, bytes(lst[:40]))
    for r in [base + 0x28 + j for j in range(6)] + [base + 0x31]:
        v = p.new[r]
        if v == k:
            p.new[r] = lst[0]
        elif v != 0xFF and v > k:
            p.new[r] = v - 1


def formation_add(p, k, base=FORM_LIST):
    """Newcomer at squad index k: the game had k in the list already (a
    placeholder) or put it in the first 0xFF entry."""
    lst = list(p.new[base:base + 40])
    if k not in lst and 0xFF in lst:
        lst[lst.index(0xFF)] = k
        p.put(base, bytes(lst))


def history_append(p, o, pair):
    for k in range(0xC0, 0xFC, 4):
        if struct.unpack_from("<H", p.new, o + k)[0] == 0xFFFF:
            p.put(o + k, pair)
            return


def tables_add(p, s, pid, template, kind="buy"):
    """Give the player a row in every user-only table (first free row)."""
    for start, st, n, rule in TABLES:
        rows = [start + st * k for k in range(n)]
        tpl = next((r for r in rows if struct.unpack_from("<II", p.new, r) == template), None)
        free = next((r for r in rows if bytes(p.new[r:r + 8]) in FREE_KEYS), None)
        if free is None:
            print("  table 0x%07x: no free row" % start)
            continue
        if start == CONTRACTS:
            p.put(free, struct.pack("<II", s, pid) + bytes(8) + bytes(p.live[0x1642A34:0x1642A38]) + bytes(4))
            continue
        if rule == "status":
            row = bytearray(p.new[free:free + st])
            row[0:8] = struct.pack("<II", s, pid)
            row[0xC] = STATUS_IN[kind]
            p.put(free, bytes(row))
            continue
        body = bytes(p.new[tpl + 8:tpl + st]) if tpl is not None else bytes(st - 8)
        p.put(free, struct.pack("<II", s, pid) + body)


def tables_remove(p, s, pid):
    for start, st, n, rule in TABLES:
        rows = [start + st * k for k in range(n)]
        hit = [r for r in rows if struct.unpack_from("<II", p.new, r) == (s, pid)]
        if not hit:
            continue
        r = hit[0]
        if rule == "status":
            p.new[r + 0xC] = STATUS_OUT
        elif rule == "compact":
            k = rows.index(r)
            last = n - 1
            body = bytes(p.new[rows[k + 1]:rows[last] + st]) + FREE_KEY + bytes(st - 8)
            p.put(r, body[:(last - k + 1) * st])
        else:
            # an empty row is not always zeros (0x1719B94 uses 0xFFFF
            # markers): copy the table's last row when it is empty
            last = rows[-1]
            empty = bytes(p.new[last:last + st]) if bytes(p.new[last:last + 8]) == FREE_KEY else FREE_KEY + bytes(st - 8)
            p.put(r, empty)


def do_buy(p, argv, pid):
    live = p.live
    user = blockmap.user_club_token(live)
    s, o = rec_off(live, pid)
    old = struct.unpack_from("<I", live, o + 0xFC)[0]
    loan = opt(argv, "--loan-end")
    print("buy %d %s from 0x%08x%s" % (pid, trworld.pname(live, s), old, " (loan)" if loan else ""))
    struct.pack_into("<I", p.new, o + 0xFC, user)
    struct.pack_into("<I", p.new, o + 0x130, old)
    p.new[o + 0x10C] |= 0x30
    history_append(p, o, bytes.fromhex(opt(argv, "--hist", "0300c002")))
    if loan:
        p.put(o + 0x13C, pdate(loan, live))
        p.new[o + 0x11A] = 1
    else:
        p.put(o + 0x138, pdate(opt(argv, "--date"), live))
        if opt(argv, "--end"):
            p.put(o + 0x108, pdate(opt(argv, "--end"), live))
        if opt(argv, "--wage"):
            struct.pack_into("<I", p.new, o + 0x12C, int(opt(argv, "--wage")) // WAGE_YEN)
    if old != 0xFFFFFFFF:
        club_remove(p, old, s, pid)
    num = club_add(p, user, s, pid, int(opt(argv, "--number")) if opt(argv, "--number") else None)
    print("  shirt/u16 value given: %d" % num)
    tid = int(opt(argv, "--template", "0"))
    tpl = (trworld.id_index(live)[tid], tid) if tid else (0, 0)
    tables_add(p, s, pid, tpl, "loan" if loan else "buy")
    fee = int(opt(argv, "--fee", "0")) // WAGE_YEN
    struct.pack_into("<i", p.new, BUDGET, struct.unpack_from("<i", p.new, BUDGET)[0] - fee)


def do_sell(p, argv, pid, tok):
    live = p.live
    user = blockmap.user_club_token(live)
    s, o = rec_off(live, pid)
    print("sell %d %s to 0x%08x" % (pid, trworld.pname(live, s), tok))
    struct.pack_into("<I", p.new, o + 0xFC, tok)
    struct.pack_into("<I", p.new, o + 0x130, user)
    p.new[o + 0x10C] |= 0x30
    # the game removed the user-club pair 0003:02C0 (exchange) or rewrote
    # the last pairs (sale to a foreign club); here: drop that pair only
    for k in range(0xF8, 0xBC, -4):
        if bytes(p.new[o + k:o + k + 4]) == bytes.fromhex(opt(argv, "--hist", "0300c002")):
            p.put(o + k, bytes.fromhex("ffff0000"))
            break
    p.put(o + 0x138, pdate(opt(argv, "--date"), live))
    if opt(argv, "--end"):
        p.put(o + 0x108, pdate(opt(argv, "--end"), live))
    if opt(argv, "--wage"):
        struct.pack_into("<I", p.new, o + 0x12C, int(opt(argv, "--wage")) // WAGE_YEN)
    b = dealmap.club_base(user)
    k = [struct.unpack_from("<II", p.new, b + 0x14C + 8 * j) for j in range(40)].index((s, pid))
    formation_remove(p, k)
    club_remove(p, user, s, pid)
    club_add(p, tok, s, pid)
    tables_remove(p, s, pid)
    fee = int(opt(argv, "--fee", "0")) // WAGE_YEN
    struct.pack_into("<i", p.new, BUDGET, struct.unpack_from("<i", p.new, BUDGET)[0] + fee)


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv:
        print(__doc__)
        return 2
    gpid, base, live = trtransplant.live_block()
    p = Plan(live)
    cmd = argv[0]
    if cmd == "pokeabs":
        # outside the block: absolute address, old bytes checked, no dump
        addr = int(argv[1], 16)
        oldb, newb = bytes.fromhex(argv[2]), bytes.fromhex(argv[3])
        with process.GameProcess(gpid) as gp:
            cur = gp.read(addr, len(oldb))
        if cur != oldb:
            raise SystemExit("bytes at 0x%x are %s, not %s" % (addr, cur.hex(), argv[2]))
        if "--write" not in argv:
            print("dry run: nothing written")
            return 0
        k = blockwrite._real_kernel32()
        h = k.OpenProcess(blockwrite.ACCESS, False, gpid)
        try:
            n = ctypes.c_size_t(0)
            k.WriteProcessMemory(h, ctypes.c_void_p(addr), newb, len(newb), ctypes.byref(n))
        finally:
            k.CloseHandle(h)
        with process.GameProcess(gpid) as gp:
            print("read-back:", "equal" if gp.read(addr, len(newb)) == newb else "DIFFERENT")
        return 0
    if cmd == "form-remove":
        # repair: apply formation_remove for squad indices given in the
        # order the players were removed (+K = formation_add); --sheet ADDR
        # = list base of an AI club's team sheet instead of the user's
        lbase = int(opt(argv, "--sheet"), 16) if opt(argv, "--sheet") else FORM_LIST
        for k in argv[1:]:
            if k.startswith("--"):
                break
            if k.startswith("+"):
                formation_add(p, int(k[1:], 0), lbase)
            else:
                formation_remove(p, int(k, 0), lbase)
    elif cmd == "poke":
        off = int(argv[1], 16)
        oldb, newb = bytes.fromhex(argv[2]), bytes.fromhex(argv[3])
        if live[off:off + len(oldb)] != oldb:
            raise SystemExit("bytes at 0x%x are %s, not %s" % (off, live[off:off + len(oldb)].hex(), argv[2]))
        p.put(off, newb)
    elif cmd == "buy":
        do_buy(p, argv, int(argv[1]))
    elif cmd == "sell":
        do_sell(p, argv, int(argv[1]), int(argv[2], 16))
    elif cmd == "swap":
        in_id, out_id = int(argv[1]), int(argv[2])
        s_in, o_in = rec_off(live, in_id)
        tok = struct.unpack_from("<I", live, o_in + 0xFC)[0]
        do_sell(p, ["--out-wage", opt(argv, "--out-wage", "")] if opt(argv, "--out-wage") else [], out_id, tok)
        if opt(argv, "--out-wage"):
            s_o, o_o = rec_off(live, out_id)
            struct.pack_into("<I", p.new, o_o + 0x12C, int(opt(argv, "--out-wage")) // WAGE_YEN)
        do_buy(p, argv, in_id)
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
    pre = opt(argv, "--pre")
    if not pre or os.path.exists(pre):
        raise SystemExit("--pre FILE required and must not exist")
    with open(pre, "wb") as f:
        f.write(zlib.compress(live, 6))
    k = blockwrite._real_kernel32()
    h = k.OpenProcess(blockwrite.ACCESS, False, gpid)
    try:
        for s_, e in rs:
            n = ctypes.c_size_t(0)
            k.WriteProcessMemory(h, ctypes.c_void_p(base + s_), bytes(p.new[s_:e]), e - s_, ctypes.byref(n))
    finally:
        k.CloseHandle(h)
    with process.GameProcess(gpid) as gp:
        bad = [s_ for s_, e in rs if gp.read(base + s_, e - s_) != bytes(p.new[s_:e])]
    print("read-back:", "all equal" if not bad else "DIFFERENT at %s" % bad)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
