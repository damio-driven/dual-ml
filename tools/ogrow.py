"""Player growth: where the game keeps a user-club player's development
(offline analysis 2, 30/11/2026). Read-only on dump files; never opens a
process, never sends keys, never writes a save or a block.

Material: the logger folders of the spike (zlib-compressed 25 MB blocks,
`NNNN_YYYYMMDD_k.bin.z` listed in `index.txt`), e.g. dumps6 (master Roma
01/08/2026 -> 08/09/2027) and dumps8 (stage-8 deals).

Run from the DualML folder (Python 3.13, standard library only):

    python -I tools\\ogrow.py extract DIR CACHE [--step N] [--from SEQ] [--to SEQ]
        decompress each dump of DIR (index order; every N-th, plus the
        dumps around 31/12-01/01 and 30/06-02/07 when --step > 1) and keep in
        CACHE\\NNNN.pkl: date, user token, user squad, the 0x17C records of
        the user squad and of every player keyed in a user table, the whole
        tail 0x1642A30-0x1880000 (zlib), and the list of changed 16-byte
        granules outside player records and detail records (against the
        previous kept dump).
    python -I tools\\ogrow.py tailmap CACHE [--min N]
        changed 16-byte granules over all kept pairs, grouped in ranges, per
        block region; tail ranges changed in >= N pairs (default 20) listed
        with the per-player table and row they fall in.
    python -I tools\\ogrow.py fields CACHE
        for each per-player table (rows matched by player id between kept
        dumps): per byte column of the row, the number of (row, pair)
        changes, how many went up / down, how many in the season-change
        pairs (30/06 -> 02/07) and at 31/12 -> 01/01.
    python -I tools\\ogrow.py series CACHE [--ids id1,id2,...] [--every N]
        per player along the kept dumps: the 25 abilities of the record, the
        0x16BF720 counters, overall (+0x164), the 0x16EE864 u16 (+0x08) and
        the 0x1675168 counters; only dumps where one of them changed.
    python -I tools\\ogrow.py hist CACHE
        0x16E8E58 rows (overall history): age byte, number of entries, the
        last entries, printed whenever a row changes.
    python -I tools\\ogrow.py events CACHE
        ability changes of the record for every player with a 0x16BF720 row:
        per player up / down counts, counter rates (units per day), and the
        test "does an ability change coincide with a counter wrap".
    python -I tools\\ogrow.py ai DIR SEQ1 SEQ2 [SEQ3 ...]
        whole dumps: ability changes of every player between consecutive
        chosen dumps, by class (user club / youth rows / AI club / free
        agent) and age (record +0x148).
    python -I tools\\ogrow.py moved DIR SEQ1 SEQ2 ... --ids ID [ID ...]
        for chosen players along chosen dumps of one career: club, ability
        sum and delta, and the row each user table holds for him (status
        code, overall, u16 +0x08 of 0x16EE864).

CACHE is a scratch folder; its pickles are written and read only by this
script (local, trusted data).
"""
import collections
import datetime
import os
import pickle
import re
import struct
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(TOOLS)
SPIKE = os.path.join(APP, ".superpowers", "spike", "2026-11-29-esplorazione-sync")

# Block layout (docs/sync-reference.md section 0, 1)
SIZE = 0x1880000
PB, PS, NP = 0x40, 0x17C, 26475
CB, CS = 0xADF4CC, 0x690
DB, DE = 0xE9FF18, 0x1600000          # detail records (skipped in the granule map)
DATE_OFF, USER_OFF = 0x1642A34, 0x1642A3C
TAIL0, TAIL1 = 0x1642A30, 0x1880000
POINTER = (0x1877070, 0x1877078)
GRAN = 16

# Per-player user tables of the tail (sync-reference 1.9.3, dealwrite.TABLES)
TABLES = [
    # 03/12/2026 offline-5: the short table starts at 0x1674DA8 (40 rows of 0x18, ends at 0x1675168); 0x1674E38 was its row 6
    (0x1674DA8, 0x18, 40, "short row"),
    (0x1675168, 0x2C, 69, "training settings"),
    # dealwrite.TABLES says 72 rows; rows 72-73 were used in dumps6 (youth
    # intake 2027), the next structures start after 82 rows (0x16C6CE0 and
    # 0x16ECC04): 82 is an inferred bound
    (0x16BF720, 0x170, 82, "ability/training values"),
    (0x16E8E58, 0xC0, 82, "overall history"),
    (0x16EE864, 0x34, 40, "training points"),
    (0x1719B94, 0x15FC, 40, "career spells"),
    (0x17B5AB4, 0x10, 40, "status"),
    (0x181C1C0, 0x18, 40, "contracts row"),
    (0x1872FB0, 0x6C, 40, "squad copy 1"),
    (0x187458C, 0x6C, 40, "squad copy 2"),
    (0x1875B68, 0x6C, 40, "squad copy 3"),
]
TABLE_BY_START = {t[0]: t for t in TABLES}
EXAMPLES = [117373, 160615, 63520, 144278, 47179]   # Svilar, Pisilli, Cristante, Castro, Dybala
_NZ = re.compile(rb"[^\x00]+")


# ---------------------------------------------------------------- loading

def load(path):
    data = open(path, "rb").read()
    if path.endswith(".z"):
        data = zlib.decompress(data)
    if len(data) != SIZE:
        raise ValueError("%s: %d bytes, not a block" % (path, len(data)))
    return data


def read_index(folder):
    """Logger dumps of a folder, in sequence order (index.txt)."""
    out = []
    with open(os.path.join(folder, "index.txt"), encoding="utf-8") as f:
        for line in f:
            w = line.split()
            if len(w) >= 4:
                p = os.path.join(folder, "%s_%s_%s.bin.z" % (w[0], w[2].replace("-", ""), w[3]))
                out.append(dict(seq=int(w[0]), date=datetime.date.fromisoformat(w[2]), kind=w[3], path=p))
    return out


def folder_of(name):
    return name if os.path.isdir(name) else os.path.join(SPIKE, name)


def date_of(blk):
    y, m, d = struct.unpack_from("<HBB", blk, DATE_OFF)
    return datetime.date(y, m, d)


def u32(blk, o):
    return struct.unpack_from("<I", blk, o)[0]


def pid(blk, s):
    return u32(blk, PB + s * PS)


def pname(blk, s):
    o = PB + s * PS + 8
    return blk[o:o + 40].split(b"\0")[0].decode("utf-8", "replace")


def abilities(rec):
    """The 25 packed 7-bit values of a player record (current abilities):
    bits 24-30 of u32 +0x14C, then four 7-bit fields (bits 0-6, 7-13, 14-20,
    21-27) of each u32 +0x150, +0x154, ... +0x164 (bit layout measured from the
    changed-bit positions of dumps6; GK values are indices 14-17)."""
    out = [(struct.unpack_from("<I", rec, 0x14C)[0] >> 24) & 0x7F]
    for w in range(0x150, 0x168, 4):
        v = struct.unpack_from("<I", rec, w)[0]
        out += [(v >> s) & 0x7F for s in (0, 7, 14, 21)]
    return out


def club_base(tok):
    return CB + (tok & 0x3FFF) * CS


def squad(blk, tok):
    b = club_base(tok)
    return [struct.unpack_from("<II", blk, b + 0x14C + 8 * k) for k in range(blk[b + 0x426])]


def table_keys(blk):
    """{(table start): [(row, slot, id)]} for rows whose key is a valid player."""
    out = {}
    for t, st, n, _ in TABLES:
        rows = []
        for r in range(n):
            s, i = struct.unpack_from("<II", blk, t + st * r)
            if 0 < i != 0xFFFFFFFF and s < NP and pid(blk, s) == i:
                rows.append((r, s, i))
        out[t] = rows
    return out


def granules(a, b, skip):
    """Set of 16-byte granule indices where a and b differ, outside skip ranges."""
    out = set()
    lo = 0
    for s0, s1 in sorted(skip) + [(SIZE, SIZE)]:
        if lo < s0:
            x = (int.from_bytes(a[lo:s0], "little") ^ int.from_bytes(b[lo:s0], "little")).to_bytes(s0 - lo, "little")
            for m in _NZ.finditer(x):
                for g in range((lo + m.start()) // GRAN, (lo + m.end() - 1) // GRAN + 1):
                    out.add(g)
        lo = max(lo, s1)
    return out


SKIP = [(PB, PB + NP * PS), (DB, DE), POINTER]


# ---------------------------------------------------------------- extract

def special_near(d):
    """Dates always kept when sampling: year end and season change."""
    return (d.month == 12 and d.day >= 28) or (d.month == 1 and d.day <= 3) or \
        (d.month == 6 and d.day >= 28) or (d.month == 7 and d.day <= 3)


def cmd_extract(argv):
    folder, cache = folder_of(argv[0]), argv[1]
    step = int(opt(argv, "--step", "1"))
    lo, hi = int(opt(argv, "--from", "0")), int(opt(argv, "--to", "999999"))
    os.makedirs(cache, exist_ok=True)
    idx = [e for e in read_index(folder) if lo <= e["seq"] <= hi]
    keep = [e for k, e in enumerate(idx) if k % step == 0 or k == len(idx) - 1 or special_near(e["date"])]
    prev = None
    for e in keep:
        out = os.path.join(cache, "%04d.pkl" % e["seq"])
        try:
            blk = load(e["path"])
        except (OSError, ValueError) as ex:
            print("skip", e["path"], ex, flush=True)
            continue
        if os.path.exists(out) and prev is not None:
            prev = blk
            continue
        utok = u32(blk, USER_OFF)
        sq = squad(blk, utok) if utok != 0xFFFFFFFF else []
        keys = table_keys(blk)
        slots = {s for s, _ in sq} | {s for rows in keys.values() for _, s, _ in rows}
        recs = {s: blk[PB + s * PS:PB + (s + 1) * PS] for s in slots}
        gr = sorted(granules(prev, blk, SKIP)) if prev is not None else None
        rec = dict(seq=e["seq"], date=date_of(blk), kind=e["kind"], user=utok, squad=sq,
                   recs=recs, tail=zlib.compress(blk[TAIL0:TAIL1], 6), gran=gr,
                   names={s: pname(blk, s) for s in slots})
        with open(out, "wb") as f:
            pickle.dump(rec, f, protocol=pickle.HIGHEST_PROTOCOL)
        print("%04d %s user %08x squad %d granules %s" % (e["seq"], rec["date"], utok, len(sq),
                                                          "-" if gr is None else len(gr)), flush=True)
        prev = blk


def opt(argv, k, d=None):
    return argv[argv.index(k) + 1] if k in argv else d


# ---------------------------------------------------------------- cache access

def cache_list(cache):
    return sorted(os.path.join(cache, f) for f in os.listdir(cache) if f.endswith(".pkl"))


def cache_iter(cache):
    for p in cache_list(cache):
        with open(p, "rb") as f:
            r = pickle.load(f)
        r["tailb"] = zlib.decompress(r["tail"])
        yield r


def tget(r, off, n):
    """n bytes of the tail at block offset off."""
    return r["tailb"][off - TAIL0:off - TAIL0 + n]


def rows_by_id(r, t):
    """{id: row bytes} of table t (start) in cached dump r."""
    _, st, n, _ = TABLE_BY_START[t]
    out = {}
    for k in range(n):
        row = tget(r, t + st * k, st)
        s, i = struct.unpack_from("<II", row, 0)
        if 0 < i != 0xFFFFFFFF and s < NP:
            out.setdefault(i, (k, row))
    return out


def where(o):
    for t, st, n, nm in TABLES:
        if t <= o < t + st * n:
            return "%s 0x%07x row %d +0x%x" % (nm, t, (o - t) // st, (o - t) % st)
    return ""


REGIONS = [(0x40, 0x998314, "player records"), (0x998314, 0xADF4CC, "after records"),
           (0xADF4CC, 0xC0B1FC, "club records"), (0xC0B1FC, 0xC36000, "order lists"),
           (0xC36000, 0xC4CA1C, "0xC36000-sheets"), (0xC4CA1C, 0xCB7000, "team sheets"),
           (0xCB7000, 0xCB8000, "user formation"), (0xCB8000, 0xD65F74, "before matchdays"),
           (0xD65F74, 0xE63DF4, "matchday array"), (0xE63DF4, 0xE9FF18, "before details"),
           (0xE9FF18, 0x1600000, "detail records"), (0x1600000, TAIL0, "0x1600000-tail"),
           (TAIL0, TAIL1, "tail")]


def region(o):
    for a, b, nm in REGIONS:
        if a <= o < b:
            return nm
    return "head"


def cmd_tailmap(argv):
    cache = argv[0]
    mn = int(opt(argv, "--min", "20"))
    cnt = collections.Counter()
    npairs = 0
    for p in cache_list(cache):
        with open(p, "rb") as f:
            r = pickle.load(f)
        if r["gran"] is None:
            continue
        npairs += 1
        cnt.update(r["gran"])
    ranges = []
    for x in sorted(cnt):
        if ranges and x - ranges[-1][1] <= 2:
            ranges[-1][1] = x
            ranges[-1][2] = max(ranges[-1][2], cnt[x])
        else:
            ranges.append([x, x, cnt[x]])
    per = collections.Counter()
    for a, b, _ in ranges:
        per[region(a * GRAN)] += (b - a + 1) * GRAN
    print("kept pairs %d, changed ranges %d (player and detail records not scanned)" % (npairs, len(ranges)))
    for k, v in per.most_common():
        print("   %-18s %8d bytes in changed granules" % (k, v))
    for a, b, mx in ranges:
        o = a * GRAN
        if o >= TAIL0 and mx >= mn:
            print("0x%07x-0x%07x %6d bytes, changed in %3d pairs  %s" % (o, (b + 1) * GRAN, (b - a + 1) * GRAN, mx, where(o)))


def pair_kind(d0, d1):
    if d0.month == 6 and d1.month == 7 or (d0.month == 7 and d1.month == 7 and d0.day <= 1 and d1.day >= 2):
        return "season"
    if d0.month == 12 and d1.month == 1:
        return "newyear"
    return "normal"


def cmd_fields(argv):
    cache = argv[0]
    prev = None
    st = {t[0]: collections.defaultdict(collections.Counter) for t in TABLES}
    for r in cache_iter(cache):
        cur = {t[0]: rows_by_id(r, t[0]) for t in TABLES}
        if prev is not None:
            kind = pair_kind(prev[0], r["date"])
            for t, stride, n, nm in TABLES:
                for i, (k, row) in cur[t].items():
                    if i not in prev[1][t]:
                        continue
                    row0 = prev[1][t][i][1]
                    if row0 == row:
                        continue
                    for c in range(8, min(stride, 0x200)):
                        if row0[c] != row[c]:
                            e = st[t][c]
                            e[kind] += 1
                            e["up" if row[c] > row0[c] else "down"] += 1
        prev = (r["date"], cur)
    for t, stride, n, nm in TABLES:
        cols = sorted(st[t])
        print("table 0x%07x (%s), stride 0x%x: %d byte columns changed" % (t, nm, stride, len(cols)))
        for c in cols:
            e = st[t][c]
            print("   +0x%03x normal %5d newyear %4d season %4d  up %5d down %5d" % (
                c, e["normal"], e["newyear"], e["season"], e["up"], e["down"]))


def opt_ids(argv):
    v = opt(argv, "--ids")
    return [int(x) for x in v.split(",")] if v else EXAMPLES


def u16s(row, off, n):
    return struct.unpack_from("<%dH" % n, row, off)


def cmd_series(argv):
    cache = argv[0]
    ids = opt_ids(argv)
    prev = {}
    for r in cache_iter(cache):
        bf = rows_by_id(r, 0x16BF720)
        tp = rows_by_id(r, 0x16EE864)
        stt = rows_by_id(r, 0x1675168)
        for i in ids:
            if i not in bf:
                continue
            row = bf[i][1]
            s = struct.unpack_from("<I", row)[0]
            rec = r["recs"].get(s)
            state = (tuple(abilities(rec)) if rec else None, row[0x164],
                     u16s(tp[i][1], 8, 1)[0] if i in tp else None,
                     u16s(stt[i][1], 8, 6) if i in stt else None)
            # print when abilities, overall or club stats change (the u16 of
            # 0x16EE864 moves almost daily and is shown, not used as trigger)
            if i not in prev or (prev[i][0], prev[i][1], prev[i][3]) != (state[0], state[1], state[3]):
                cnt = u16s(row, 0x30, 29)
                print("%04d %s %6d %-20s abil %s ov %d u16@16EE864+8 %s stats %s" % (
                    r["seq"], r["date"], i, r["names"].get(s, "?")[:20],
                    " ".join("%2d" % x for x in state[0]) if state[0] else "-", state[1], state[2], state[3]))
                print("      counters %s" % " ".join("%4d" % x for x in cnt))
            prev[i] = state


def cmd_hist(argv):
    cache = argv[0]
    prev = {}
    for r in cache_iter(cache):
        for i, (k, row) in rows_by_id(r, 0x16E8E58).items():
            body = row[8:]
            if prev.get(i) == body:
                continue
            n = len(body.rstrip(b"\0"))
            s = struct.unpack_from("<I", row)[0]
            print("%04d %s row %2d %6d %-20s age %2d entries %2d last %s" % (
                r["seq"], r["date"], k, i, r["names"].get(s, "?")[:20], body[0], n - 1,
                " ".join(str(x) for x in body[max(1, n - 6):n])))
            prev[i] = body


def cmd_events(argv):
    """Ability changes vs counter wraps (16BF720 +0x30, 29 x u16)."""
    cache = argv[0]
    series = collections.defaultdict(list)
    names = {}
    for r in cache_iter(cache):
        for i, (k, row) in rows_by_id(r, 0x16BF720).items():
            s = struct.unpack_from("<I", row)[0]
            if s in r["recs"]:
                series[i].append((r["date"], r["seq"], abilities(r["recs"][s]), u16s(row, 0x30, 29)))
                names[i] = (r["names"].get(s, "?"), r["recs"][s][AGE_OFF] & 0x3F)
    coinc = tot_ab = tot_wrap = 0
    print("   id  name                 age  ups downs  wraps up/down  counter rate sum (units/day, first 60 kept dumps)")
    for i, L in series.items():
        ups = dns = wu = wd = 0
        for (d0, q0, a0, c0), (d1, q1, a1, c1) in zip(L, L[1:]):
            if q1 != q0 + 1 or pair_kind(d0, d1) != "normal":
                continue
            ch = [k for k in range(25) if a0[k] != a1[k]]
            ups += sum(1 for k in ch if a1[k] > a0[k])
            dns += sum(1 for k in ch if a1[k] < a0[k])
            wr = [k for k in range(29) if abs(c1[k] - c0[k]) > 5000]
            wu += sum(1 for k in wr if c1[k] < c0[k])
            wd += sum(1 for k in wr if c1[k] > c0[k])
            tot_ab += len(ch)
            tot_wrap += len(wr)
            if ch and wr:
                coinc += 1
        days = rate = 0
        for (d0, _, _, c0), (d1, _, _, c1) in zip(L[:60], L[1:61]):
            days += (d1 - d0).days
            rate += sum(((c1[k] - c0[k] + 5000) % 10000) - 5000 for k in range(1, 29))
        print("%6d %-20s %3d  %3d %5d  %5d/%-5d  %8.1f" % (i, names[i][0][:20], names[i][1], ups, dns, wu, wd,
                                                          rate / max(1, days)))
    print("ability changes %d, counter wraps %d, pairs where both happen for the same player %d" % (tot_ab, tot_wrap, coinc))


# ---------------------------------------------------------------- AI comparison

AGE_OFF = 0x148   # u8 (6 bits used): age at career start; static (sync-reference 2.1 "+0x140-+0x14E never")


def age_bucket(a):
    return "<=20" if a <= 20 else "21-24" if a <= 24 else "25-28" if a <= 28 else "29-31" if a <= 31 else ">=32"


def player_class(blk, s, utok, youth):
    club = u32(blk, PB + s * PS + 0xFC)
    if club == utok:
        return "user"
    if s in youth:
        return "youth"
    return "free" if club == 0xFFFFFFFF else "ai"


def cmd_ai(argv):
    """Ability changes of every player between chosen dumps, by class and age."""
    folder = folder_of(argv[0])
    seqs = [int(x) for x in argv[1:]]
    idx = {e["seq"]: e for e in read_index(folder)}
    prev = None
    for sq in seqs:
        blk = load(idx[sq]["path"])
        ab = [abilities(blk[PB + s * PS:PB + (s + 1) * PS]) for s in range(NP)]
        if prev is not None:
            pblk, pab, pseq = prev
            utok = u32(blk, USER_OFF)
            youth = {s for _, s, _ in table_keys(pblk)[0x16BF720] if u32(pblk, PB + s * PS + 0xFC) != utok}
            st = collections.defaultdict(lambda: [0, 0, 0, 0])   # players, changed, points up, points down
            for s in range(NP):
                if pid(blk, s) == 0:
                    continue
                cls = player_class(pblk, s, utok, youth)
                key = (cls, age_bucket(blk[PB + s * PS + AGE_OFF] & 0x3F))
                e = st[key]
                e[0] += 1
                up = sum(max(0, a - b) for a, b in zip(ab[s], pab[s]))
                dn = sum(max(0, b - a) for a, b in zip(ab[s], pab[s]))
                if up or dn:
                    e[1] += 1
                e[2] += up
                e[3] += dn
            print("%04d %s -> %04d %s (%d days)" % (pseq, date_of(pblk), sq, date_of(blk), (date_of(blk) - date_of(pblk)).days))
            for key in sorted(st):
                n, c, u, d = st[key]
                print("   %-6s age %-6s players %6d changed %6d (%5.1f %%)  points +%6d -%6d  per player +%.2f -%.2f" % (
                    key[0], key[1], n, c, 100.0 * c / max(1, n), u, d, u / max(1, n), d / max(1, n)))
        prev = (blk, ab, sq)


# ---------------------------------------------------------------- moved players

def find_slot(blk, ident):
    for s in range(NP):
        if pid(blk, s) == ident:
            return s
    return None


def cmd_moved(argv):
    """Rows and abilities of chosen players along chosen dumps of one career."""
    folder = folder_of(argv[0])
    sep = argv.index("--ids")
    seqs = [int(x) for x in argv[1:sep]]
    ids = [int(x) for x in argv[sep + 1:]]
    idx = {e["seq"]: e for e in read_index(folder)}
    slots = {}
    prevab = {}
    for sq in seqs:
        blk = load(idx[sq]["path"])
        utok = u32(blk, USER_OFF)
        print("%04d %s user %08x" % (sq, date_of(blk), utok))
        for i in ids:
            if i not in slots:
                slots[i] = find_slot(blk, i)
            s = slots[i]
            o = PB + s * PS
            ab = abilities(blk[o:o + PS])
            rows = []
            for t, st, n, nm in TABLES:
                hit = [r for r in range(n) if struct.unpack_from("<II", blk, t + st * r) == (s, i)]
                if hit:
                    extra = ""
                    if t == 0x17B5AB4:
                        extra = ":%02X" % blk[t + st * hit[0] + 0xC]
                    if t == 0x16BF720:
                        extra = ":ov%d" % blk[t + st * hit[0] + 0x164]
                    if t == 0x16EE864:
                        extra = ":tp%d" % struct.unpack_from("<H", blk, t + st * hit[0] + 8)[0]
                    rows.append("%x[%s]%s" % (t, ",".join(map(str, hit)), extra))
            d = ""
            if i in prevab:
                d = " delta +%d -%d" % (sum(max(0, a - b) for a, b in zip(ab, prevab[i])),
                                        sum(max(0, b - a) for a, b in zip(ab, prevab[i])))
            prevab[i] = ab
            print("   %6d %-22s club %08x age0 %2d sum %4d%s rows %s" % (
                i, pname(blk, s)[:22], u32(blk, o + 0xFC), blk[o + AGE_OFF] & 0x3F, sum(ab), d, " ".join(rows) or "-"))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if not argv:
        print(__doc__)
        return 2
    cmd = globals().get("cmd_" + argv[0])
    if cmd is None:
        print(__doc__)
        return 2
    return cmd(argv[1:]) or 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
