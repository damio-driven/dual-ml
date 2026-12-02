"""Table blocks of the outside region written on the game (spike, stage 14,
probe 10). Writes ONLY table blocks (region +0x4660 + k * 0x187C, 0x187C
bytes each) of the 0x3B0000 outside region, never its header or directory
(+0x00 .. +0x4660); and, for `swap` / `slots`, the league stat slots of two
club records in the block. Test careers only.

Every write: the live region (or block) must equal the given snapshot in
the bytes about to change (taken with `pxsnap.py snap` just before); only
differing ranges are written; read back after, must be equal.

    python -I tools\\prtab.py swap SNAP_PREFIX TOK_A TOK_B --code C --year Y [--write]
        live = a test career. In the table block of (C, Y) exchange the two
        clubs' identities: the token in the 40 club slots (+0x014, 16 bytes
        each), in the current rows (+0x318) and in the previous rows
        (+0x6DC), so club A takes club B's row, rank and values and vice
        versa; and exchange the two clubs' stat slots of competition C in
        their club records (C(t) + 0x2EC/0x300/0x314, 0x14 bytes, the code
        stays). SNAP_PREFIX = the pxsnap snapshot of the same moment
        (SNAP_PREFIX_block.bin.z / _region.bin.z); the block write saves
        SNAP_PREFIX_swap_pre.bin.z first (lpsync.write_live).
    python -I tools\\prtab.py copy MASTER_REGION SLAVE_SNAP_PREFIX [--write]
        live = the slave. The proposed rule of stage 12 section 3.5 (as
        pqtab.py predict): master block k is copied into the slave's k when
        the master's header is in use, the slave's k holds the same (code,
        year) or is free, the year is a season of the slave's directory and
        k is listed in the slave's directory slot for that year (COPY).
        SAME: identical, nothing to write. COPY+DIR and SKIP: listed, never
        written (the directory is not written). Whole 0x187C bytes per block.
    python -I tools\\prtab.py slots SRC_BLOCK TOK [TOK ...] --code C --pre P [--write]
        live = the slave: the stat slot of competition C of each club TOK
        gets the bytes of the same slot in SRC_BLOCK (a master block dump).
    python -I tools\\prtab.py show REGION [BLOCK] --code C --year Y
        the rows of the (C, Y) block with club names (BLOCK for the names)
        and, with BLOCK, each club's stat slot of competition C.
"""
import ctypes
import os
import struct
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import pqtab  # noqa: E402
import pxsnap  # noqa: E402
import resmap  # noqa: E402

B0, BS, NB = pxsnap.B0, pxsnap.BS, pxsnap.NB
SIZE = pxsnap.REGION_SIZE
CLUBS_OFF, ROWS_OFF, PREV_OFF = 0x014, 0x318, 0x6DC


def opt(argv, name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default


def find_k(r, code, year):
    ks = [k for k in range(NB) if pxsnap.hdr(r, k) == (code, year)]
    if len(ks) != 1:
        raise SystemExit("blocks with header 0x%04x/%d: %s" % (code, year, ks))
    return ks[0]


def live_region():
    import dlrank
    from dualml import process
    pid = process.find_pid()
    if not pid:
        raise SystemExit("game not running")
    with process.GameProcess(pid) as p:
        base = dlrank.region_base(p)
        data = p.read(base, SIZE)
    return pid, base, data


def write_region(pid, base, live, new, allowed):
    """write the bytes of `new` that differ from `live`, only inside the
    table blocks listed in `allowed` (k values); read back."""
    import caldump
    from dualml import blockwrite, process
    rr = caldump.merge(caldump.ranges(live, bytes(new)), 16)
    for s, e in rr:
        k0, k1 = (s - B0) // BS, (e - 1 - B0) // BS
        if s < B0 or k0 != k1 or k0 not in allowed:
            raise SystemExit("range 0x%x-0x%x is outside the allowed table blocks" % (s, e))
    kk = blockwrite._real_kernel32()
    h = kk.OpenProcess(blockwrite.ACCESS, False, pid)
    if not h:
        raise SystemExit("OpenProcess for writing failed")
    bad = 0
    try:
        for s, e in rr:
            n = ctypes.c_size_t(0)
            ok = kk.WriteProcessMemory(h, ctypes.c_void_p(base + s), bytes(new[s:e]), e - s, ctypes.byref(n))
            if not ok or n.value != e - s:
                bad += 1
    finally:
        kk.CloseHandle(h)
    with process.GameProcess(pid) as p:
        back = p.read(base, SIZE)
    nd = 0
    for k in allowed:
        o = B0 + k * BS
        if back[o:o + BS] != bytes(new[o:o + BS]):
            nd += 1
    print("region: %d ranges / %d bytes written, write failures: %d; read-back: %d blocks differ" % (
        len(rr), sum(e - s for s, e in rr), bad, nd))
    return back


def swap_tok(buf, o, n, stride, a, b):
    hits = 0
    for j in range(n):
        p = o + j * stride
        t = struct.unpack_from("<I", buf, p)[0]
        if t == a:
            struct.pack_into("<I", buf, p, b); hits += 1
        elif t == b:
            struct.pack_into("<I", buf, p, a); hits += 1
    return hits


def cmd_swap(argv):
    import trtransplant
    import lpsync
    snap = argv[0]
    a, b = int(argv[1], 16), int(argv[2], 16)
    code, year = int(opt(argv, "--code"), 0), int(opt(argv, "--year"))
    sreg = pxsnap.load(snap + "_region.bin.z")
    sblk = pxsnap.load(snap + "_block.bin.z")
    pid, base, reg = live_region()
    k = find_k(reg, code, year)
    o = B0 + k * BS
    if reg[o:o + BS] != sreg[o:o + BS]:
        raise SystemExit("live block %d differs from the snapshot" % k)
    new = bytearray(reg)
    h1 = swap_tok(new, o + CLUBS_OFF, 40, 16, a, b)
    h2 = swap_tok(new, o + ROWS_OFF, 40, 0x14, a, b)
    prevn = struct.unpack_from("<I", reg, o + PREV_OFF - 4)[0]
    h3 = swap_tok(new, o + PREV_OFF, min(prevn, 40), 0x14, a, b)
    print("block k %d (0x%04x/%d) at region +0x%x: club slots %d, rows %d, previous rows %d (count %d)" % (
        k, code, year, o, h1, h2, h3, prevn))
    # stat slots
    pid2, bbase, blk = trtransplant.live_block()
    sa, sb = resmap.slot_of(blk, a, code), resmap.slot_of(blk, b, code)
    if sa is None or sb is None:
        raise SystemExit("stat slot of 0x%x missing for one club" % code)
    for so in (sa, sb):
        if blk[so:so + 0x14] != sblk[so:so + 0x14]:
            raise SystemExit("live stat slot at 0x%x differs from the snapshot" % so)
    nb = bytearray(blk)
    nb[sa + 2:sa + 0x14], nb[sb + 2:sb + 0x14] = blk[sb + 2:sb + 0x14], blk[sa + 2:sa + 0x14]
    for t, so in ((a, sa), (b, sb)):
        print("stat slot 0x%08x at 0x%x: %s -> %s" % (t, so, resmap.read_slot(blk, so), resmap.read_slot(nb, so)))
    if "--write" not in argv:
        print("dry run: nothing written")
        return
    write_region(pid, base, reg, new, {k})
    lpsync.write_live(pid2, bbase, blk, nb, snap + "_swap_pre.bin.z")


def cmd_copy(argv):
    m = pxsnap.load(argv[0])
    s = pxsnap.load(argv[1] + "_region.bin.z")
    pid, base, live = live_region()
    seasons = pqtab.dir_seasons(s)
    if live[pxsnap.DIR0:B0] != s[pxsnap.DIR0:B0]:
        raise SystemExit("live directory differs from the snapshot")
    new = bytearray(live)
    tally, todo, other = {}, set(), []
    for k in range(NB):
        hm, hs = pxsnap.hdr(m, k), pxsnap.hdr(s, k)
        if not pqtab.in_use(hm) and not pqtab.in_use(hs):
            continue
        o = B0 + k * BS
        if not pqtab.in_use(hm):
            v = "SKIP(master not in use)"
        elif pqtab.in_use(hs) and hs != hm:
            v = "SKIP(slave holds 0x%04x/%d)" % hs
        elif hm[1] not in seasons:
            v = "SKIP(year %d not in slave directory)" % hm[1]
        elif m[o:o + BS] == s[o:o + BS]:
            v = "SAME"
        elif k not in seasons.get(hm[1], set()):
            v = "COPY+DIR(not written)"
        else:
            v = "COPY"
        key = v.split("(")[0]
        tally[key] = tally.get(key, 0) + 1
        if v == "COPY":
            if live[o:o + BS] != s[o:o + BS]:
                raise SystemExit("live block %d differs from the slave snapshot" % k)
            new[o:o + BS] = m[o:o + BS]
            todo.add(k)
        if v != "SAME":
            other.append("k %3d master 0x%04x/%d slave 0x%04x/%d %s" % (k, hm[0], hm[1], hs[0], hs[1], v))
    for line in other:
        print(line)
    print("summary: " + ", ".join("%s %d" % kv for kv in sorted(tally.items())))
    if "--write" not in argv:
        print("dry run: nothing written")
        return
    write_region(pid, base, live, new, todo)


def cmd_slots(argv):
    import trtransplant
    import lpsync
    src = pxsnap.load(argv[0])
    code = int(opt(argv, "--code"), 0)
    toks = [int(x, 16) for x in argv[1:] if not x.startswith("--") and argv[argv.index(x) - 1] not in ("--code", "--pre")]
    pid, bbase, blk = trtransplant.live_block()
    nb = bytearray(blk)
    for t in toks:
        so, sm = resmap.slot_of(blk, t, code), resmap.slot_of(src, t, code)
        if so is None or so != sm:
            raise SystemExit("slot of 0x%08x: live %s, source %s" % (t, so, sm))
        nb[so:so + 0x14] = src[so:so + 0x14]
        print("stat slot 0x%08x at 0x%x: %s -> %s" % (t, so, resmap.read_slot(blk, so), resmap.read_slot(nb, so)))
    if "--write" not in argv:
        print("dry run: nothing written")
        return
    lpsync.write_live(pid, bbase, blk, nb, opt(argv, "--pre"))


def cmd_show(argv):
    import calmap
    from dualml import blockmap
    r = pxsnap.load(argv[0])
    blk = pxsnap.load(argv[1]) if len(argv) > 1 and not argv[1].startswith("--") else None
    code, year = int(opt(argv, "--code"), 0), int(opt(argv, "--year"))
    k = find_k(r, code, year)
    o = B0 + k * BS
    cl = blockmap.clubs(blk) if blk else {}
    print("k %d (0x%04x/%d) +0x10 %s" % (k, code, year, r[o + 0x10:o + 0x14].hex()))
    for j in range(40):
        d = resmap.unpack_row(r[o + ROWS_OFF + j * 0x14:o + ROWS_OFF + (j + 1) * 0x14])
        if d["tok"] in (0, 0xFFFFFFFF):
            break
        x = ""
        if blk:
            so = resmap.slot_of(blk, d["tok"], code)
            if so:
                s = resmap.read_slot(blk, so)
                x = "| slot pts %d pl %d gf %d ga %d" % (s["pts"], s["pl"], s["gf"], s["ga"])
        nm = calmap.name(cl, d["tok"]) if blk else "%08x" % d["tok"]
        print("  %2d %-22s pts %2d pl %d w %d d %d l %d gf %d ga %d %s" % (
            d["rank"], nm[:22], d["pts"], d["pl"], d["w"], d["d"], d["l"], d["gf"], d["ga"], x))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    cmds = {"swap": cmd_swap, "copy": cmd_copy, "slots": cmd_slots, "show": cmd_show}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    cmds[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
