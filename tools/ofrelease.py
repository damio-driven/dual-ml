"""The 01/07 releases and the 02/07 renewals of the season change
(offline analysis, 01/12/2026). Read-only on dump files.

    python -I tools\\ofrelease.py DIR BEFORE AFTER NEXT LATER
        BEFORE = dump at 30/06 (menu), AFTER = 01/07 after `Stagione
        successiva`, NEXT = 02/07, LATER = a dump some weeks later.
        For every player released at BEFORE -> AFTER (club -> none) and for
        comparable players who were not: fields that change in the release,
        features at 30/06 that separate the two groups, the fate on 02/07
        and later (same club again, other club, still free).
"""
import collections
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ofcommon as oc  # noqa: E402


def u32(b, s, off):
    return struct.unpack_from("<I", b, oc.PB + s * oc.PS + off)[0]


def u16(b, s, off):
    return struct.unpack_from("<H", b, oc.PB + s * oc.PS + off)[0]


def dt(b, s, off):
    y, m, d = struct.unpack_from("<HBB", b, oc.PB + s * oc.PS + off)
    return (y, m, d)


def byte(b, s, off):
    return b[oc.PB + s * oc.PS + off]


def feats(b, s):
    c = dt(b, s, 0x108)
    return dict(contract_year=c[0], contract_md=(c[1], c[2]), loan=u32(b, s, 0x13C) != 0x0000FFFF,
                b10c=u16(b, s, 0x10C) & 0x3F, apps=u16(b, s, 0x10C) >> 6, f10f=byte(b, s, 0x10F),
                f11a=byte(b, s, 0x11A), f117=byte(b, s, 0x117), age=byte(b, s, 0x168), wage=u32(b, s, 0x12C),
                joined=dt(b, s, 0x138), f113=byte(b, s, 0x113), f120=byte(b, s, 0x120), f17a=byte(b, s, 0x17A))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 5:
        print(__doc__)
        return 2
    d = argv[0]
    before, after, nxt, later = (oc.load(os.path.join(d, x)) for x in argv[1:5])
    names = oc.club_names(before)
    rel, stay = [], []
    for s in range(oc.NP):
        c0, c1 = u32(before, s, 0xFC), u32(after, s, 0xFC)
        if c0 != oc.EMPTY and c1 == oc.EMPTY:
            rel.append(s)
        elif c0 != oc.EMPTY and c1 == c0:
            stay.append(s)
    print("released at 30/06 -> 01/07: %d; stayed with the same club: %d" % (len(rel), len(stay)))
    # fields changed in the release
    ch = collections.Counter()
    for s in rel:
        for off in oc.diff_offsets(oc.prec(before, s), oc.prec(after, s)):
            ch[off] += 1
    print("bytes changed in the released records (offset: players):")
    print("  " + " ".join("+0x%03X:%d" % (o, n) for o, n in sorted(ch.items())))
    ex = rel[:3]
    for s in ex:
        a, b = oc.prec(before, s), oc.prec(after, s)
        print("  example %s (%s): %s" % (oc.pname(before, s), names.get(u32(before, s, 0xFC), "?"),
                                          ", ".join("+0x%03X %02x->%02x" % (o, a[o], b[o]) for o in oc.diff_offsets(a, b))))
    # features
    for lab, grp in (("released", rel), ("stayed", stay)):
        f = [feats(before, s) for s in grp]
        n = len(f)
        print("\n%s (%d) at 30/06:" % (lab, n))
        for key in ("contract_year", "contract_md", "loan", "b10c", "f10f", "f11a", "f120", "f17a"):
            c = collections.Counter(x[key] for x in f)
            print("  %-14s %s" % (key, ", ".join("%s:%d" % (k, v) for k, v in c.most_common(10))))
        for key in ("age", "apps", "wage"):
            vals = sorted(x[key] for x in f)
            print("  %-14s median %s  p10 %s  p90 %s" % (key, vals[n // 2], vals[n // 10], vals[9 * n // 10]))
    # fate
    fate = collections.Counter()
    for s in rel:
        c0 = u32(before, s, 0xFC)
        cn, cl = u32(nxt, s, 0xFC), u32(later, s, 0xFC)
        k2 = "same club" if cn == c0 else ("free" if cn == oc.EMPTY else "other club")
        kl = "same club" if cl == c0 else ("free" if cl == oc.EMPTY else "other club")
        fate[(k2, kl)] += 1
    print("\nfate of the released (02/07, later):", dict(fate))
    # what differs between re-signed same club and the others, at 30/06
    same = [s for s in rel if u32(nxt, s, 0xFC) == u32(before, s, 0xFC)]
    other = [s for s in rel if s not in same]
    for lab, grp in (("re-signed by same club 02/07", same), ("not re-signed by same club", other)):
        f = [feats(before, s) for s in grp]
        if not f:
            continue
        n = len(f)
        print("\n%s (%d):" % (lab, n))
        for key in ("contract_year", "b10c", "f10f", "f11a"):
            c = collections.Counter(x[key] for x in f)
            print("  %-14s %s" % (key, ", ".join("%s:%d" % (k, v) for k, v in c.most_common(8))))
        for key in ("age", "apps", "wage"):
            vals = sorted(x[key] for x in f)
            print("  %-14s median %s  p10 %s  p90 %s" % (key, vals[n // 2], vals[n // 10], vals[9 * n // 10]))
    # the re-signing: fields at 02/07 against 30/06
    if same:
        print("\nre-signed by the same club, 30/06 -> 02/07:")
        wd = collections.Counter()
        cy = collections.Counter()
        for s in same:
            w0, w1 = u32(before, s, 0x12C), u32(nxt, s, 0x12C)
            wd["lower" if w1 < w0 else ("same" if w1 == w0 else "higher")] += 1
            cy[(dt(before, s, 0x108)[0], dt(nxt, s, 0x108)[0])] += 1
        print("  wage:", dict(wd))
        print("  contract year before -> after:", ", ".join("%s->%s:%d" % (a, b, n) for (a, b), n in cy.most_common(10)))
        for s in same[:5]:
            print("  e.g. %-22s %-20s contract %s -> %s wage %d -> %d joined %s -> %s +0x10C %04x -> %04x" % (
                oc.pname(before, s)[:22], names.get(u32(before, s, 0xFC), "?")[:20], dt(before, s, 0x108),
                dt(nxt, s, 0x108), u32(before, s, 0x12C), u32(nxt, s, 0x12C), dt(before, s, 0x138), dt(nxt, s, 0x138),
                u16(before, s, 0x10C), u16(nxt, s, 0x10C)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
