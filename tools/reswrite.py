"""Write match results and league-table slots into the running game
(spike, stage 2: results and tables). Probe tool, test careers only.

    python -I tools\\reswrite.py set NUM HG AG [--table COMP] --pre PRE.bin.z [--write]
        change the score of match NUM (detail record +0x1C / +0x1F)
    python -I tools\\reswrite.py copy SRC COMP --md 0[,1..] [--except TOK] [--only TOK]
                                  [--events] [--table] --pre PRE.bin.z [--write]
        copy the played results of matchdays MD of COMP from the dump SRC into
        the live world, pairing matches by (matchday, home, away) - not by match
        number. Copied: played flag (+0x07) and score (+0x1C-0x1F); with
        --events the whole rest of the record from +0x1C (score + player
        entries: who played, goals, assists). --except / --only: skip / keep
        the matches of club token TOK (hex).
    python -I tools\\reswrite.py table COMP --pre PRE.bin.z [--write]
        rewrite the stored table slots of COMP (club records) from the live
        detail records

    python -I tools\reswrite.py ext COMP --pre PRE.bin.z [--write]
        rewrite only the standings rows outside the block (what the screens
        show) from the live detail records

--table (set/copy): after changing results, also rewrite the stored table
slots of COMP (club records) so that they equal the table computed from the
detail records.
--ext (set/copy/table): also rewrite the standings rows outside the block
(region of 0x3B0000 bytes, see resmap.py) from the new detail records; the
old rows are saved to PRE + ".ext.bin" first.
--rows-from F.ext.bin (ext): write the rows saved in F instead of computing
them (to put back an earlier state; probe of what the game rebuilds).
Without --write: dry run, prints what would change. With --write: the whole
live block is saved to PRE first (file must not exist), then only the changed
byte ranges are written and read back.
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
import resmap  # noqa: E402
from calmap import blockmap  # noqa: E402
from dualml import blockwrite, process  # noqa: E402

DB = calmap.DETAIL_BASE
DS = calmap.DETAIL_SIZE


def live_block():
    pid = process.find_pid()
    if not pid:
        raise SystemExit("game not running")
    with process.GameProcess(pid) as p:
        found = []
        for base in p.find_blocks():
            blk = p.read_block(base)
            if blk is not None and blockmap.is_consistent(blk):
                found.append((base, blk))
    if len(found) != 1:
        raise SystemExit("loaded Master League blocks: %d" % len(found))
    return pid, found[0][0], found[0][1]


def opt(argv, name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default


def apply_table(new, comp, cl):
    t = resmap.computed_table(bytes(new), comp)
    n = 0
    for tok, s in t.items():
        off = resmap.slot_of(new, tok, comp)
        if off is None:
            print("  %s: no slot for comp 0x%x" % (calmap.name(cl, tok), comp))
            continue
        data = resmap.pack_slot(s)
        if bytes(new[off:off + resmap.SLOT_SIZE]) != data:
            n += 1
            new[off:off + resmap.SLOT_SIZE] = data
    print("table slots changed: %d" % n)


def do_set(live, new, argv, cl):
    num, hg, ag = int(argv[1]), int(argv[2]), int(argv[3])
    d = calmap.detail(live, num)
    print("#%d %s %s %d-%d %s (played %s) -> %d-%d" % (
        num, d["date"], calmap.name(cl, d["home"]), d["hg"], d["ag"], calmap.name(cl, d["away"]),
        d["played"], hg, ag))
    o = DB + num * DS
    new[o + 0x1C] = hg
    new[o + 0x1F] = ag
    return d["comp"]


def do_copy(live, new, argv, cl):
    src = calmap.load(argv[1])
    comp = calmap.parse_comp(argv[2])
    mds = [int(x) for x in opt(argv, "--md").split(",")]
    exc = opt(argv, "--except")
    only = opt(argv, "--only")
    exc = int(exc, 16) if exc else None
    only = int(only, 16) if only else None
    events = "--events" in argv
    isrc = resmap.pair_index(src, comp)
    ilive = resmap.pair_index(live, comp)
    n = 0
    for (md, h, a), ds in sorted(isrc.items(), key=lambda t: (t[0][0], t[1]["num"])):
        if md not in mds or not ds["played"]:
            continue
        if exc is not None and exc in (h, a):
            continue
        if only is not None and only not in (h, a):
            continue
        dl = ilive.get((md, h, a))
        if dl is None:
            raise SystemExit("md %d %s - %s not in live" % (md, calmap.name(cl, h), calmap.name(cl, a)))
        os_ = DB + ds["num"] * DS
        ol = DB + dl["num"] * DS
        new[ol + 7] = (live[ol + 7] & ~0x40) | (src[os_ + 7] & 0x40)
        if events:
            new[ol + 0x1C:ol + DS] = src[os_ + 0x1C:os_ + DS]
        else:
            new[ol + 0x1C:ol + 0x20] = src[os_ + 0x1C:os_ + 0x20]
        n += 1
        print("md %2d #%d<-#%d %-22s %s -> %s %s" % (
            md, dl["num"], ds["num"], calmap.name(cl, h),
            "%d-%d" % (dl["hg"], dl["ag"]) if dl["played"] else "-",
            "%d-%d" % (ds["hg"], ds["ag"]), calmap.name(cl, a)))
    print("matches copied: %d" % n)
    return comp


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv or "--pre" not in argv:
        print(__doc__)
        return 2
    pre = opt(argv, "--pre")
    pid, base, live = live_block()
    cl = blockmap.clubs(live)
    print("live: %s %s  base 0x%x" % (cl[blockmap.user_club_token(live)].name,
                                      blockmap.current_date(live), base))
    new = bytearray(live)
    cmd = argv[0]
    if cmd == "set":
        comp = do_set(live, new, argv, cl)
        tcomp = opt(argv, "--table")
        if tcomp:
            apply_table(new, calmap.parse_comp(tcomp), cl)
    elif cmd == "copy":
        comp = do_copy(live, new, argv, cl)
        if "--table" in argv:
            apply_table(new, comp, cl)
    elif cmd == "table":
        comp = calmap.parse_comp(argv[1])
        apply_table(new, comp, cl)
    elif cmd == "ext":
        comp = calmap.parse_comp(argv[1])
        argv = argv + ["--ext"]
    else:
        print(__doc__)
        return 2
    ext = None
    if "--ext" in argv:
        ct = resmap.computed_table(bytes(new), comp)
        with process.GameProcess(pid) as p:
            addrs = resmap.ext_rows_find(p, list(ct), p.find_blocks())
            # after the 2nd matchday there are two runs: the current table and
            # the previous one (kept for the movement arrows). The current one
            # equals the club slots of the live block (the game rebuilds it
            # from them); with --rows-from, or if none matches, the lowest
            # address is the current one (seen in every session so far).
            st = resmap.stored_table(live, comp)
            keys = ("pts", "pl", "w", "d", "l", "gf", "ga", "aw", "agf")
            match = [a for a in addrs if all(
                all(r[k] == st[r["tok"]][k] for k in keys)
                for r in resmap.ext_table(p, a, len(ct)))]
            if len(match) == 1:
                addrs = match
            elif addrs:
                addrs = [min(addrs)]
            if len(addrs) != 1:
                raise SystemExit("standings rows outside the block: %d runs found" % len(addrs))
            print("outside runs found: %d; current table taken at 0x%x" % (len(resmap.ext_rows_find(
                p, list(ct), p.find_blocks())), addrs[0]))
            old = p.read(addrs[0], len(ct) * resmap.ROW_SIZE)
        hint = [struct.unpack_from("<I", old, k * resmap.ROW_SIZE)[0] for k in range(len(ct))]
        rows = resmap.ext_rows_for(ct, hint)
        rowfile = opt(argv, "--rows-from")
        if rowfile:
            rows = open(rowfile, "rb").read()[8:]
            if sorted(hint) != sorted(struct.unpack_from("<I", rows, k * resmap.ROW_SIZE)[0]
                                      for k in range(len(ct))):
                raise SystemExit("rows file holds other clubs")
            print("rows taken from %s (not computed)" % rowfile)
        ext = (addrs[0], old, rows)
        print("outside rows at 0x%x: %d bytes differ" % (addrs[0], sum(1 for x, y in zip(old, rows) if x != y)))
        for k in range(len(ct)):
            r = resmap.unpack_row(rows[k * resmap.ROW_SIZE:(k + 1) * resmap.ROW_SIZE])
            print("   %2d %-24s %s" % (r["rank"], calmap.name(cl, r["tok"]), resmap.fmt(r)))
    rs = caldump.merge(caldump.ranges(live, bytes(new)), 16)
    print("ranges to write: %d, bytes differing: %d" % (
        len(rs), sum(1 for x, y in zip(live, new) if x != y) if rs else 0))
    for s, e in rs[:40]:
        print("  0x%07x-0x%07x %s" % (s, e, resmap.category(s)))
    if "--write" not in argv:
        print("dry run: nothing written")
        return 0
    if not rs and not (ext and ext[1] != ext[2]):
        print("nothing to write")
        return 0
    if os.path.exists(pre):
        raise SystemExit("pre-write dump exists: " + pre)
    with open(pre, "wb") as f:
        f.write(zlib.compress(live, 6))
    print("pre-write block saved:", pre)
    if ext:
        with open(pre + ".ext.bin", "wb") as f:
            f.write(struct.pack("<Q", ext[0]) + ext[1])
    k = blockwrite._real_kernel32()
    h = k.OpenProcess(blockwrite.ACCESS, False, pid)
    if not h:
        raise SystemExit("OpenProcess for writing failed: %d" % ctypes.get_last_error())
    try:
        for s, e in rs:
            n = ctypes.c_size_t(0)
            data = bytes(new[s:e])
            ok = k.WriteProcessMemory(h, ctypes.c_void_p(base + s), data, len(data), ctypes.byref(n))
            if not ok or n.value != len(data):
                print("write 0x%07x FAILED" % s)
        if ext:
            n = ctypes.c_size_t(0)
            ok = k.WriteProcessMemory(h, ctypes.c_void_p(ext[0]), ext[2], len(ext[2]), ctypes.byref(n))
            print("outside rows write: ok=%s written=%d" % (bool(ok), n.value))
    finally:
        k.CloseHandle(h)
    with process.GameProcess(pid) as p:
        bad = [s for s, e in rs if p.read(base + s, e - s) != bytes(new[s:e])]
        if ext and p.read(ext[0], len(ext[2])) != ext[2]:
            bad.append(ext[0])
    print("read-back: %s" % ("all equal" if not bad else "DIFFERENT at " + ", ".join("0x%x" % s for s in bad)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
