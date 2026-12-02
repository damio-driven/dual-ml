"""Prediction of the proposed table-copy rule (stage 12 §3.5) between two
outside-region snapshots (spike, stage 13). Read-only; writes nothing to the
game (copy_tables and any table write are out of scope).

    python -I tools\\pqtab.py predict MASTER_REGION SLAVE_REGION [--all]

Rule (stage-12 §3.5): copy master block k into slave block k when
  (a) the master's header is in use (code not 0 / 0xFFFF, year 2000..2199),
  (b) the slave's position k holds the same (code, year) or is free,
  (c) the year is a season the slave already has in its directory
      (+0x10: 100 entries of 0xB4 = u32 id + 2 season slots of 0x58:
      u32 id, u32 year, 20 x u32 block index).
For each used position prints COPY / COPY+DIR (the slave's directory does not
list k for that season: the directory slot would have to be written too) /
SKIP(reason) / SAME (identical block),
with the parts that would change (club slots, rows, previous rows,
scorers, assists). --all lists identical blocks too. Summary at the end.
"""
import os
import struct
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import pxsnap  # noqa: E402

B0, BS, NB = pxsnap.B0, pxsnap.BS, pxsnap.NB
DIR0, DIRS = pxsnap.DIR0, pxsnap.DIRS


def dir_seasons(r):
    """{year: set of block indices} from the directory's season slots."""
    out = {}
    for i in range((B0 - DIR0) // DIRS):
        e = DIR0 + i * DIRS
        for s in range(2):
            o = e + 4 + s * 0x58
            sid, yr = struct.unpack_from("<II", r, o)
            if sid == 0xFFFF or yr in (0xFFFF, 0xFFFFFFFF):
                continue
            ks = out.setdefault(yr, set())
            for j in range(20):
                v = struct.unpack_from("<I", r, o + 8 + 4 * j)[0]
                if v == 0xFFFFFFFF:
                    break
                ks.add(v)
    return out


def in_use(h):
    c, y = h
    return c not in (0, 0xFFFF) and 2000 <= y < 2200


def cmd_predict(argv):
    m, s = pxsnap.load(argv[0]), pxsnap.load(argv[1])
    seasons = dir_seasons(s)
    msea = dir_seasons(m)
    print("slave directory seasons: %s; master: %s" % (
        ", ".join("%d (%d blocks)" % (y, len(k)) for y, k in sorted(seasons.items())),
        ", ".join("%d (%d blocks)" % (y, len(k)) for y, k in sorted(msea.items()))))
    print("directories identical: %s" % (m[DIR0:B0] == s[DIR0:B0]))
    tally = {}
    for k in range(NB):
        hm, hs = pxsnap.hdr(m, k), pxsnap.hdr(s, k)
        if not in_use(hm) and not in_use(hs):
            continue
        o = B0 + k * BS
        same = m[o:o + BS] == s[o:o + BS]
        if not in_use(hm):
            verdict = "SKIP(master not in use)"
        elif in_use(hs) and hs != hm:
            verdict = "SKIP(slave holds 0x%04x/%d)" % hs
        elif hm[1] not in seasons:
            verdict = "SKIP(year %d not in slave directory)" % hm[1]
        elif same:
            verdict = "SAME"
        elif k not in seasons.get(hm[1], set()):
            verdict = "COPY+DIR(k not in the slave's directory slot for %d)" % hm[1]
        else:
            verdict = "COPY"
        key = verdict.split("(")[0]
        tally[key] = tally.get(key, 0) + 1
        if verdict == "SAME" and "--all" not in argv:
            continue
        parts = []
        for nm, lo, hi in pxsnap.PARTS:
            n = sum(1 for i in range(o + lo, o + hi) if m[i] != s[i])
            if n:
                parts.append("%s %d" % (nm, n))
        print("k %3d master 0x%04x/%d slave 0x%04x/%d %-36s %s" % (k, hm[0], hm[1], hs[0], hs[1], verdict, ", ".join(parts)))
    print("summary: " + ", ".join("%s %d" % kv for kv in sorted(tally.items())))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv or argv[0] != "predict":
        print(__doc__)
        return 2
    cmd_predict(argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
