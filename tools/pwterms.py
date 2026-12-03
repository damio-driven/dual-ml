"""Where the game keeps the terms of a transfer (spike, stage 18, probe P-2).
Read-only: dumps only (zlib block dumps written by lpsync.py / sealog.py).

    python -I tools\\pwterms.py find DUMP VALUE [VALUE...] [--lo 0x0] [--hi END]
        every offset of the block where VALUE is stored as u32 LE, as u64 LE
        (only if > 0xFFFFFFFF or with --u64), and as u16 LE when VALUE < 65536
        and --u16 is given; with the u32 words around it.
    python -I tools\\pwterms.py near DUMP V1 V2 [V3...] [--win 64] [--size 4]
        offsets where all the values occur, each as an integer of --size bytes
        (1, 2, 4) at an aligned position, within --win bytes of the first one.
    python -I tools\\pwterms.py yen VALUE_YEN
        the forms a yen amount can take: yen, /100 (reply messages), /12,500
        (records, budget), as decimal and hex.
    python -I tools\\pwterms.py changed A B V [V...] [--size 4]
        offsets where B holds one of the values and A held something else
        (the value appeared between the two dumps).

Values: decimal or 0x-hex. Offsets are block offsets.
"""
import struct
import sys
import zlib


def load(path):
    with open(path, "rb") as f:
        return zlib.decompress(f.read())


def num(s):
    return int(s, 0)


def opt(argv, name, default, conv=num):
    if name in argv:
        i = argv.index(name)
        v = conv(argv[i + 1])
        del argv[i:i + 2]
        return v
    return default


def words(b, off, n=6):
    s = max(0, (off & ~3) - 8)
    return " ".join("%08x" % struct.unpack_from("<I", b, s + 4 * k)[0] for k in range(n) if s + 4 * k + 4 <= len(b))


def finds(b, pat, lo, hi):
    out = []
    i = b.find(pat, lo, hi)
    while i >= 0:
        out.append(i)
        i = b.find(pat, i + 1, hi)
    return out


def cmd_find(argv):
    u16 = "--u16" in argv
    u64 = "--u64" in argv
    argv = [a for a in argv if a not in ("--u16", "--u64")]
    lo = opt(argv, "--lo", 0)
    hi = opt(argv, "--hi", None)
    b = load(argv[0])
    hi = len(b) if hi is None else hi
    for v in map(num, argv[1:]):
        forms = []
        if v <= 0xFFFFFFFF:
            forms.append(("u32", struct.pack("<I", v)))
        if v > 0xFFFFFFFF or u64:
            forms.append(("u64", struct.pack("<Q", v)))
        if u16 and v < 0x10000:
            forms.append(("u16", struct.pack("<H", v)))
        for name, pat in forms:
            hits = finds(b, pat, lo, hi)
            print("%d (0x%x) as %s: %d hits" % (v, v, name, len(hits)))
            for h in hits[:40]:
                print("  0x%07x  %s" % (h, words(b, h)))


def cmd_near(argv):
    win = opt(argv, "--win", 64)
    size = opt(argv, "--size", 4)
    b = load(argv[0])
    vals = [num(x) for x in argv[1:]]
    fmt = {1: "<B", 2: "<H", 4: "<I"}[size]
    first = finds(b, struct.pack(fmt, vals[0]), 0, len(b))
    n = 0
    for f in first:
        if f % size:
            continue
        ok = True
        for v in vals[1:]:
            pat = struct.pack(fmt, v)
            hs = [h for h in finds(b, pat, max(0, f - win), min(len(b), f + win)) if h % size == 0]
            if not hs:
                ok = False
                break
        if ok:
            n += 1
            if n <= 40:
                print("0x%07x  %s" % (f, b[max(0, f - 16):f + 48].hex(" ", 4)))
    print("%d places" % n)


def cmd_yen(argv):
    y = num(argv[0])
    for name, v in (("yen", y), ("/100", y // 100), ("/12500", y // 12500)):
        print("%-7s %d  0x%x" % (name, v, v))


def cmd_changed(argv):
    size = opt(argv, "--size", 4)
    a = load(argv[0])
    b = load(argv[1])
    fmt = {1: "<B", 2: "<H", 4: "<I"}[size]
    for v in map(num, argv[2:]):
        pat = struct.pack(fmt, v)
        hits = [h for h in finds(b, pat, 0, len(b)) if a[h:h + size] != pat]
        print("%d (0x%x) new in B as %d-byte int: %d" % (v, v, size, len(hits)))
        for h in hits[:40]:
            print("  0x%07x  A %s  B %s" % (h, a[max(0, h - 8):h + 16].hex(" ", 4), b[max(0, h - 8):h + 16].hex(" ", 4)))


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    cmd = argv[0]
    fn = {"find": cmd_find, "near": cmd_near, "yen": cmd_yen, "changed": cmd_changed}.get(cmd)
    if fn is None:
        print(__doc__)
        return 2
    fn(argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
