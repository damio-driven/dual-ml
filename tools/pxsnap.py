"""Outside-region snapshots at the season change (spike, stage 12, probe 10).
Read-only towards the game.

    python -I tools\\pxsnap.py snap OUTDIR NAME
        live: the whole block (OUTDIR\\NAME_block.bin.z) and the whole
        0x3B0000 outside region (OUTDIR\\NAME_region.bin.z), read one right
        after the other; prints date, user club, region base.
    python -I tools\\pxsnap.py blocks REGION [BLOCK]
        every table position k whose header is not 0/0 or FFFF/FFFF: code,
        season year, the product validity rule (dualml.sync.standings._valid
        of sync-integrazione: year in 2000..2199 and u32 +0x08 == 1), the
        u32 at +0x04 / +0x08 / +0x0C / +0x10, club slots used (+0x014),
        current rows with a club (+0x318), the previous-table count word
        (+0x6D8), scorer and assist rows used (+0xAD8, +0xE04); with BLOCK
        (a block dump of the same moment) also the first rows by name.
    python -I tools\\pxsnap.py cmp REGION_A REGION_B
        per table position: appeared / disappeared / header changed / bytes
        changed in the club slots, current rows, previous rows, scorers,
        assists, rest; and the directory (+0x10) entries that changed.
    python -I tools\\pxsnap.py dir REGION
        the directory at +0x10 (entries of 0xB4: u32 id, u32 id, u32 year,
        u32 block indices until 0xFFFFFFFF).
"""
import os
import struct
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

REGION_SIZE = 0x3B0000
B0, BS = 0x4660, 0x187C
NB = (REGION_SIZE - B0) // BS
DIR0, DIRS = 0x10, 0xB4
PARTS = [("head", 0x000, 0x014), ("clubs", 0x014, 0x294), ("mid", 0x294, 0x318), ("rows", 0x318, 0x6D8),
         ("prevcnt", 0x6D8, 0x6DC), ("prev", 0x6DC, 0xAD8), ("scorers", 0xAD8, 0xE04),
         ("assists", 0xE04, 0x1130), ("tail", 0x1130, BS)]


def load(p):
    d = open(p, "rb").read()
    return zlib.decompress(d) if p.endswith(".z") else d


def hdr(r, k):
    o = B0 + k * BS
    return struct.unpack_from("<HH", r, o)


def valid(r, k):
    """the product rule (standings._valid): year 2000..2199 and u32 +0x08 == 1"""
    o = B0 + k * BS
    c, y = hdr(r, k)
    return 2000 <= y < 2200 and struct.unpack_from("<I", r, o + 8)[0] == 1


def used(r, k):
    return hdr(r, k) not in ((0, 0), (0xFFFF, 0xFFFF))


def nrows(r, o, n=40, stride=0x14):
    c = 0
    for j in range(n):
        t = struct.unpack_from("<I", r, o + j * stride)[0]
        if t not in (0, 0xFFFFFFFF):
            c += 1
    return c


def nclubs(r, o):
    return sum(1 for j in range(40) if struct.unpack_from("<I", r, o + 0x14 + j * 16)[0] not in (0, 0xFFFFFFFF))


def cmd_snap(argv):
    import calmap
    import dlrank
    from dualml import process, blockmap
    out, name = argv[0], argv[1]
    os.makedirs(out, exist_ok=True)
    pb, pr = os.path.join(out, name + "_block.bin.z"), os.path.join(out, name + "_region.bin.z")
    for p in (pb, pr):
        if os.path.exists(p):
            raise SystemExit("exists: " + p)
    blk = calmap.load("live")
    pid = process.find_pid()
    with process.GameProcess(pid) as p:
        base = dlrank.region_base(p)
        reg = p.read(base, REGION_SIZE)
    with open(pb, "wb") as f:
        f.write(zlib.compress(blk, 6))
    with open(pr, "wb") as f:
        f.write(zlib.compress(reg, 6))
    cl = blockmap.clubs(blk)
    print("%s: date %s user %s region 0x%x magic 0x%08x -> %s, %s" % (
        name, blockmap.current_date(blk), calmap.name(cl, blockmap.user_club_token(blk)), base,
        struct.unpack_from("<I", reg, 8)[0], pb, pr))


def cmd_blocks(argv):
    r = load(argv[0])
    names = None
    if len(argv) > 1:
        import calmap
        from dualml import blockmap
        blk = load(argv[1])
        cl = blockmap.clubs(blk)
        pl = blockmap.players(blk)
        names = (cl, pl, calmap)
    print("k    off       code   year valid  +04 +08 +0C +10       clubs rows prevcnt scor asst")
    for k in range(NB):
        if not used(r, k):
            continue
        o = B0 + k * BS
        c, y = hdr(r, k)
        w = struct.unpack_from("<IIII", r, o + 4)
        print("%3d +0x%06x 0x%04x %5d %-5s %3d %3d %3d 0x%08x %4d %4d %7d %4d %4d" % (
            k, o, c, y, "Y" if valid(r, k) else "n", w[0], w[1], w[2], w[3], nclubs(r, o), nrows(r, o + 0x318),
            struct.unpack_from("<I", r, o + 0x6D8)[0], nrows(r, o + 0xAD8, stride=0x14), nrows(r, o + 0xE04)))
        if names:
            cl, pl, calmap = names
            rows = []
            for j in range(3):
                t, rank = struct.unpack_from("<II", r, o + 0x318 + j * 0x14)
                if t in (0, 0xFFFFFFFF):
                    break
                rows.append("%d %s %dp" % (rank, calmap.name(cl, t)[:16], r[o + 0x318 + j * 0x14 + 8]))
            sc = []
            for j in range(2):
                pos, pid, t, rank, cnt = struct.unpack_from("<IIIII", r, o + 0xAD8 + j * 0x14)
                if pos < len(pl):
                    sc.append("%s %d" % (pl[pos].name[:16], cnt))
            print("        rows: %s | scorers: %s" % ("; ".join(rows), "; ".join(sc)))


def cmd_cmp(argv):
    a, b = load(argv[0]), load(argv[1])
    for k in range(NB):
        ua, ub = used(a, k), used(b, k)
        if not ua and not ub:
            continue
        o = B0 + k * BS
        ha, hb = hdr(a, k), hdr(b, k)
        if a[o:o + BS] == b[o:o + BS]:
            continue
        if not ua:
            tag = "APPEARED 0x%04x/%d" % hb
        elif not ub:
            tag = "GONE (was 0x%04x/%d, now %04x/%d)" % (ha + hb)
        elif ha != hb:
            tag = "HEADER 0x%04x/%d -> 0x%04x/%d" % (ha + hb)
        else:
            tag = "0x%04x/%d" % ha
        parts = []
        for nm, lo, hi in PARTS:
            n = sum(1 for i in range(o + lo, o + hi) if a[i] != b[i])
            if n:
                parts.append("%s %d" % (nm, n))
        print("k %3d %-40s %s" % (k, tag, ", ".join(parts)))
    da, db = a[DIR0:B0], b[DIR0:B0]
    if da != db:
        n = (B0 - DIR0) // DIRS
        for i in range(n):
            x, y = a[DIR0 + i * DIRS:DIR0 + (i + 1) * DIRS], b[DIR0 + i * DIRS:DIR0 + (i + 1) * DIRS]
            if x != y:
                print("dir %3d: %s -> %s" % (i, dir_entry(x), dir_entry(y)))
    other = sum(1 for i in range(0, DIR0) if a[i] != b[i])
    if other:
        print("region header bytes changed: %d" % other)


def dir_entry(e):
    i1, i2, yr = struct.unpack_from("<III", e, 0)
    ks = []
    for j in range(3, len(e) // 4):
        v = struct.unpack_from("<I", e, j * 4)[0]
        if v == 0xFFFFFFFF:
            break
        ks.append(v)
    return "(0x%x, 0x%x, %d, %s)" % (i1, i2, yr, ks[:12])


def cmd_dir(argv):
    r = load(argv[0])
    n = (B0 - DIR0) // DIRS
    for i in range(n):
        e = r[DIR0 + i * DIRS:DIR0 + (i + 1) * DIRS]
        if e.count(0) == len(e):
            continue
        print("%3d %s" % (i, dir_entry(e)))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    cmds = {"snap": cmd_snap, "blocks": cmd_blocks, "cmp": cmd_cmp, "dir": cmd_dir}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    cmds[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
