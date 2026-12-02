"""The user club's season result as the game stores it (spike, offline 3:
where the 28/06 board evaluation and "Risultati e rosa" read the league
position). Read-only: it never writes anything.

    python -I tools\\psrank.py show SRC
        SRC = a block dump (.bin / zlib .bin.z) or "live" (read only).
        Prints the coach's season record at 0x17B59F4 (dates, club, the
        result entries: directory id, competition, flag, result byte, decoded
        rank for a league), the coach's club-spell record at 0x17B5794
        (streak words, the "sacked" bit, token, dates, matches / wins /
        losses), and, as a cross-check, the user club's rank computed from the
        played detail records of the league competition.
    python -I tools\\psrank.py plan SRC --rank N [--comp C]
        the exact bytes a writer would change so that the stored league
        result says rank N: block offset, old byte(s), new byte(s). Only
        prints. C = league competition code (default: the competition that
        occurs most often in the user club's day calendar, 0x1642A40).

Format (offline-3 report; seen in 5 worlds: Roma 1st, 3rd, 4th in Serie A,
Cagliari 20th in Serie A, Benevento 20th in Serie BKT):
    0x17B59F4  date4 season start (01/08), date4 season end (30/06),
               u32 user club token
    0x17B5A00  15 entries x 0xC, appended in the order the competitions end
               (empty entry = ffffffff ffff0000 00000000):
               +0 u32  outside-region directory id of the competition
                       (Coppa Italia 0x10, EL 0x03, Serie A 0x0A, Serie BKT 0x45)
               +4 u16  competition code (0x18, 0x06, 0x12, 0x52)
               +6 u8   flag (0x01 seen once: Roma champion; else 0)
               +7 u8   result; league: 0x0C + rank (1st 0x0D ... 20th 0x20);
                       cups: other codes (Coppa Italia "Eliminazione al
                       secondo turno" = 0x29)
               +8 u32  0
    League entry written by the game on the first day after the last league
    matchday (24/05/2027 in both worlds of pair 13); cup entries when the cup
    ends (Coppa Italia 17/05, EL 23/05). Not changed at 28/06 nor by the
    season change (01/07: record kept as it was).
    0x17B5794  club-spell record of the coach: u32 streak counters,
               u16 + u16 counters (bit 15 of the u16 at 0x17B579A set by the
               game when the coach is sacked on 28/06), u32 club token,
               date4 start, date4 end (ffff0000 = open), u32 matches,
               u16 wins, u16 losses (inferred).
"""
import collections
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402

SEASON = 0x17B59F4
ENTRIES = 0x17B5A00
ENTRY = 0xC
NENTRY = 15
SPELL = 0x17B5794
USER = 0x1642A3C
DAYCAL, DAYCAL_N = 0x1642A40, 365
CLUB0, CLUBS = 0xADF4CC, 0x690
DB, DS = 0xE9FF18, 0x254
RANK_BASE = 0x0C
LEAGUE_DIRS = {0x12: 0x0A, 0x52: 0x45, 0x11: 0x09, 0x32: 0x27, 0x73: 0x6F, 0x86: 0x89}


def opt(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def d4(b, off):
    y, m, d = struct.unpack_from("<HBB", b, off)
    return "ffff" if y == 0xFFFF else "%02d/%02d/%04d" % (d, m, y)


def club_name(b, tok):
    if tok == 0xFFFFFFFF:
        return "-"
    o = CLUB0 + (tok & 0x3FFF) * CLUBS
    if o + 0x34 > len(b) or struct.unpack_from("<I", b, o)[0] != tok:
        return "?"
    return b[o + 4:o + 0x32].split(b"\0")[0].decode("utf-8", "replace")


def entries(b):
    out = []
    for i in range(NENTRY):
        o = ENTRIES + i * ENTRY
        did, comp, flag, res, z = struct.unpack_from("<IHBBI", b, o)
        if did == 0xFFFFFFFF:
            continue
        out.append(dict(i=i, off=o, dir=did, comp=comp, flag=flag, res=res, z=z))
    return out


def user_league(b):
    c = collections.Counter()
    for k in range(DAYCAL_N):
        num, comp = struct.unpack_from("<HH", b, DAYCAL + k * 0x10)
        if num != 0xFFFF and comp not in (0x37, 0xFFFF):
            c[comp] += 1
    return c.most_common(1)[0][0] if c else None


def computed_rank(b, comp, tok):
    t = {}
    for n in range((0x1600000 - DB) // DS):
        o = DB + n * DS
        if struct.unpack_from("<I", b, o)[0] != n or struct.unpack_from("<H", b, o + 4)[0] != comp:
            continue
        if not b[o + 7] & 0x40:
            continue
        h, a = struct.unpack_from("<II", b, o + 0x14)
        gh, ga = b[o + 0x1C], b[o + 0x1F]
        for k, gf, gc in ((h, gh, ga), (a, ga, gh)):
            r = t.setdefault(k, [0, 0, 0, 0])
            r[0] += 1
            r[1] += 3 if gf > gc else (1 if gf == gc else 0)
            r[2] += gf
            r[3] += gc
    if tok not in t:
        return None, None, 0
    rows = sorted(t.items(), key=lambda kv: (-kv[1][1], -(kv[1][2] - kv[1][3]), -kv[1][2]))
    rk = [k for k, _ in rows].index(tok) + 1
    return rk, t[tok], len(rows)


def league_entry(b, comp):
    es = [e for e in entries(b) if e["comp"] == comp]
    return es[0] if es else None


def cmd_show(argv):
    b = calmap.load(argv[0])
    user = struct.unpack_from("<I", b, USER)[0]
    comp = int(opt(argv, "--comp"), 0) if opt(argv, "--comp") else user_league(b)
    print("date %s  user club %08x %s  league comp %s" % (
        d4(b, 0x1642A34), user, club_name(b, user), "-" if comp is None else "0x%02X" % comp))
    tok = struct.unpack_from("<I", b, SEASON + 8)[0]
    print("season record 0x%07x: %s - %s  club %08x %s%s" % (
        SEASON, d4(b, SEASON), d4(b, SEASON + 4), tok, club_name(b, tok),
        "" if tok == user else "   (NOT the user club)"))
    es = entries(b)
    if not es:
        print("  no result entries (the game appends them as competitions end)")
    for e in es:
        dec = ""
        if e["comp"] in LEAGUE_DIRS or e["comp"] == comp:
            dec = "league: rank %d" % (e["res"] - RANK_BASE)
        print("  entry %2d at 0x%07x: dir 0x%02X comp 0x%02X flag 0x%02X result 0x%02X  %s" % (
            e["i"], e["off"], e["dir"], e["comp"], e["flag"], e["res"], dec))
    s0, s1, s2 = struct.unpack_from("<IHH", b, SPELL)
    stok = struct.unpack_from("<I", b, SPELL + 8)[0]
    mt, w, lo = struct.unpack_from("<IHH", b, SPELL + 0x14)
    print("spell record 0x%07x: streak %08x counters %d/%d sacked-bit %d  club %08x %s  %s - %s  matches %d wins %d losses %d" % (
        SPELL, s0, s1, s2 & 0x7FFF, s2 >> 15, stok, club_name(b, stok), d4(b, SPELL + 0xC), d4(b, SPELL + 0x10), mt, w, lo))
    if comp is not None:
        rk, row, n = computed_rank(b, comp, user)
        if rk:
            print("computed from detail records (comp 0x%02X): rank %d of %d, played %d, points %d, goals %d-%d" % (
                comp, rk, n, row[0], row[1], row[2], row[3]))
        e = league_entry(b, comp)
        if e and rk and e["res"] - RANK_BASE != rk:
            print("NOTE: stored rank %d differs from the computed rank %d" % (e["res"] - RANK_BASE, rk))
    return 0


def cmd_plan(argv):
    b = calmap.load(argv[0])
    n = int(opt(argv, "--rank"))
    comp = int(opt(argv, "--comp"), 0) if opt(argv, "--comp") else user_league(b)
    user = struct.unpack_from("<I", b, USER)[0]
    tok = struct.unpack_from("<I", b, SEASON + 8)[0]
    if tok != user:
        print("season record club %08x is not the user club %08x: no plan" % (tok, user))
        return 1
    e = league_entry(b, comp)
    if e is None:
        print("no entry for comp 0x%02X yet (the game writes it on the day after the last league matchday): no plan" % comp)
        return 1
    if not 1 <= n <= 0xFF - RANK_BASE:
        print("rank out of range")
        return 1
    new_res = RANK_BASE + n
    new_flag = 0x01 if n == 1 else 0x00
    print("source %s  date %s  club %08x %s  league comp 0x%02X  entry %d" % (
        argv[0], d4(b, 0x1642A34), user, club_name(b, user), comp, e["i"]))
    print("stored: flag 0x%02X result 0x%02X (rank %d)  ->  rank %d" % (e["flag"], e["res"], e["res"] - RANK_BASE, n))
    changes = []
    if e["flag"] != new_flag:
        changes.append((e["off"] + 6, e["flag"], new_flag))
    if e["res"] != new_res:
        changes.append((e["off"] + 7, e["res"], new_res))
    if not changes:
        print("nothing to write")
        return 0
    for off, old, new in changes:
        print("write block +0x%07x: %02x -> %02x" % (off, old, new))
    if new_flag:
        print("(flag 0x01 for rank 1 is inferred from one world only)")
    print("not written: this tool only prints")
    return 0


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    cmds = {"show": cmd_show, "plan": cmd_plan}
    if len(argv) < 2 or argv[0] not in cmds:
        print(__doc__)
        return 2
    return cmds[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
