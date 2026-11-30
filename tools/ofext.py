"""The region outside the block that holds the displayed league tables and
scorer lists (offline analysis, 01/12/2026). Read-only on files.

    python -I tools\\ofext.py extract SNAP.pkz OUTDIR
        from a stage-5 region snapshot (stage5\\regsnap.py, a zlib pickle of
        {base: bytes} written locally by that script) write every region of
        0x3B0000 bytes to OUTDIR\\ext_<base>.bin
    python -I tools\\ofext.py runs EXT.bin BLOCK.bin.z
        every run of standings rows (u32 club token, u32 rank < 64) in the
        region, with its offset, length, the competition whose members match,
        and the bytes before it
    python -I tools\\ofext.py blocks EXT.bin BLOCK.bin.z
        the region cut into 0x187C-byte blocks from +0x4978: per block the
        header words, the table run, the scorer and assist runs
    python -I tools\\ofext.py files
        every saved outside-row file of the spike (.ext.bin, .rows.bin): its
        address, offset in the region, the clubs and the rank fields

The pickle files are written and read only by local spike scripts.
"""
import collections
import glob
import os
import pickle
import struct
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ofcommon as oc  # noqa: E402

EXT_SIZE = 0x3B0000
ROW = 0x14
FIRST = 0x4978
BLK = 0x187C
LIST_BASE, LIST_SIZE, LIST_END = 0x0C1301C, 0x314, 0x0C36000


def comp_lists(blk):
    """{list slot index: [tokens]} of the membership lists in the block."""
    out = {}
    i = 0
    o = LIST_BASE
    while o + LIST_SIZE <= LIST_END:
        toks = []
        for k in range(LIST_SIZE // 4):
            t = struct.unpack_from("<I", blk, o + 4 * k)[0]
            if t == oc.EMPTY:
                break
            toks.append(t)
        out[i] = toks
        i += 1
        o += LIST_SIZE
    return out


def extract(pkz, outdir):
    with open(pkz, "rb") as f:
        regs = pickle.loads(zlib.decompress(f.read()))
    os.makedirs(outdir, exist_ok=True)
    n = 0
    for base, data in regs.items():
        if len(data) == EXT_SIZE:
            p = os.path.join(outdir, "ext_%x.bin" % base)
            with open(p, "wb") as g:
                g.write(data)
            print("wrote", p)
            n += 1
    print("regions", len(regs), "ext-size", n)


def find_runs(data, clubs, minrows=4):
    """Runs of >= minrows consecutive rows whose first u32 is a club token
    and second u32 a small rank."""
    out = []
    seen = set()
    n = len(data)
    for off in range(0, n - ROW, 4):
        if off in seen:
            continue
        t, r = struct.unpack_from("<II", data, off)
        if t not in clubs or not (0 < r < 64):
            continue
        k = 0
        while off + (k + 1) * ROW <= n:
            t2, r2 = struct.unpack_from("<II", data, off + k * ROW)
            if t2 not in clubs or not (0 < r2 < 64):
                break
            seen.add(off + k * ROW)
            k += 1
        if k >= minrows:
            out.append((off, k))
    return out


def member_index(blk):
    """token -> list of competition list slots containing it."""
    idx = collections.defaultdict(list)
    for i, toks in comp_lists(blk).items():
        for t in toks:
            idx[t].append(i)
    return idx


def cmd_runs(extp, blkp):
    data = open(extp, "rb").read()
    blk = oc.load(blkp)
    clubs = oc.club_names(blk)
    lists = comp_lists(blk)
    for off, k in find_runs(data, clubs):
        toks = [struct.unpack_from("<I", data, off + i * ROW)[0] for i in range(k)]
        best = None
        for li, mem in lists.items():
            if not mem:
                continue
            inter = len(set(mem) & set(toks))
            if best is None or inter > best[1]:
                best = (li, inter, len(mem))
        pre = " ".join("%08x" % struct.unpack_from("<I", data, off - 4 * j)[0] for j in range(4, 0, -1)) if off >= 16 else ""
        blkno = (off - FIRST) / BLK
        print("+0x%06X rows %2d list %s (%d/%d)  blk %.3f  pre[%s]  first %s" % (
            off, k, best[0], best[1], best[2], blkno, pre, clubs.get(toks[0], "?")[:20]))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "extract":
        extract(argv[1], argv[2])
    elif argv[0] == "runs":
        cmd_runs(argv[1], argv[2])
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
