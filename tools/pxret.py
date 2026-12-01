"""Product return unit of club B on the game (spike, stage 12, item A).
Probe tool, test careers only. Read-only unless --write.

The product code is imported from the worktree of branch sync-integrazione
(`.worktrees\\sync-integrazione`, first on sys.path; run with python -I -B so
nothing is written there). The script prints dualml.sync.__file__ and
asserts layout.PLAYER_NEXT_REL, so the report shows the corrected code ran.

    python -I -B tools\\pxret.py product SLAVE_DUMP MASTER_PRE [--club TOKEN]
                                 [--out F] [--live] [--pre P --write]
        out = bytearray(MASTER_PRE); dualml.sync.overlay.keep_club_players(
        out, slave, master, B) (the copy of club B's players and squad parts,
        which calls clubs.player_ranges). B = the slave's user club unless
        --club. --out saves the product block (zlib). --live: the live block
        must equal MASTER_PRE (refused otherwise); with --write the differing
        ranges are written by the spike writer (lpsync.write_live: whole
        block saved to --pre first, read back).
    python -I -B tools\\pxret.py cross SLAVE_DUMP MASTER_PRE [--club TOKEN]
                                [--out F]
        the spike's path on a copy of MASTER_PRE: lpsync clubb (club B's
        played matches, table recompute, player records + squad parts, unit
        P(s)..P(s)+0x17B) followed by pggrow bfix (P(s-1)+0x14F..+0x17B from
        the slave; P(s)+0x14F..+0x17B back from MASTER_PRE where s+1 is not
        a B player); then compares with the product's block byte for byte
        and lists every differing byte run by offset and owner.
    python -I -B tools\\pxret.py owners A B
        differing byte runs between two dumps with their owner (player slot
        by the stage-11 boundary, club record, other region).
"""
import os
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(TOOLS)
WT = os.path.join(APP, ".worktrees", "sync-integrazione")
sys.path.insert(0, TOOLS)
sys.path.insert(0, WT)          # the product code of sync-integrazione first

import dualml  # noqa: E402
import dualml.sync  # noqa: E402
from dualml.sync import clubs as P_clubs, layout as P_layout, overlay as P_overlay  # noqa: E402

assert os.path.normcase(os.path.abspath(dualml.sync.__file__)).startswith(os.path.normcase(os.path.abspath(WT))), dualml.sync.__file__
assert hasattr(P_layout, "PLAYER_NEXT_REL"), "old product code (no PLAYER_NEXT_REL)"

import calmap  # noqa: E402
import lpsync  # noqa: E402
import ogrow  # noqa: E402
from dualml import blockmap  # noqa: E402

PB, PS, NP = 0x40, 0x17C, 26475
OWN_LO, OWN_HI = 0x14F, 0x17C


def say_code():
    print("product code: dualml.sync from %s" % dualml.sync.__file__)
    print("  layout.PLAYER_NEXT_REL = 0x%X, player_own_range(1184) = (0x%X, 0x%X)" % (
        P_layout.PLAYER_NEXT_REL, *P_layout.player_own_range(1184)))


def load(p):
    data = open(p, "rb").read()
    return zlib.decompress(data) if p.endswith(".z") else data


def save(p, blk):
    if os.path.exists(p):
        raise SystemExit("exists: " + p)
    with open(p, "wb") as f:
        f.write(zlib.compress(bytes(blk), 6))
    print("saved", p)


def opt(argv, k, d=None):
    return argv[argv.index(k) + 1] if k in argv else d


def club_of_args(argv, slave):
    t = opt(argv, "--club")
    return int(t, 16) if t else blockmap.user_club_token(slave)


def product_block(slave, master, b):
    out = bytearray(master)
    slots = P_overlay.keep_club_players(out, slave, master, b)
    return out, slots


def spike_block(slave, master, b):
    """lpsync clubb (with players) then pggrow bfix, on a copy of master."""
    cl = blockmap.clubs(master)
    new = bytearray(master)
    comps = lpsync.b_match_copy(new, slave, master, b, cl, "master")
    lg = lpsync.user_league(slave, b)
    if lg in comps:
        lpsync.reswrite.apply_table(new, lg, cl)
    slots = lpsync.b_slots(master, slave, b)
    lpsync.copy_squad(new, slave, b, slots)
    after_clubb = bytes(new)
    bset = {s for s, _ in ogrow.squad(slave, b)}
    for s in sorted(bset):
        q = PB + (s - 1) * PS
        new[q + OWN_LO:q + OWN_HI] = slave[q + OWN_LO:q + OWN_HI]
        if s + 1 not in bset:
            o = PB + s * PS
            new[o + OWN_LO:o + OWN_HI] = master[o + OWN_LO:o + OWN_HI]
    return new, after_clubb, comps, slots, bset


def owner(off):
    s = P_layout.player_owner(off)
    if s is not None:
        rel = off - P_layout.player_off(s)
        return "player slot %d %s0x%03X" % (s, "+" if rel >= 0 else "-", abs(rel))
    if lpsync.CB <= off < lpsync.CB + 731 * lpsync.CS:
        return "club record %d +0x%03X" % ((off - lpsync.CB) // lpsync.CS, (off - lpsync.CB) % lpsync.CS)
    return lpsync.region(off, {})


def runs(a, b):
    out, i, n = [], 0, len(a)
    while i < n:
        if a[i] != b[i]:
            j = i
            while j < n and a[j] != b[j]:
                j += 1
            out.append((i, j))
            i = j
        else:
            i += 1
    return out


def fast_runs(a, b):
    """Differing runs, skipping equal 64 KB chunks first."""
    out = []
    step = 0x10000
    for lo in range(0, len(a), step):
        hi = min(lo + step, len(a))
        if a[lo:hi] != b[lo:hi]:
            for s, e in runs(a[lo:hi], b[lo:hi]):
                if out and out[-1][1] == lo + s:
                    out[-1] = (out[-1][0], lo + e)
                else:
                    out.append((lo + s, lo + e))
    return out


def names(blk, s):
    try:
        return ogrow.pname(blk, s)
    except Exception:  # noqa: BLE001
        return "?"


def cmd_product(argv):
    say_code()
    slave, master = load(argv[0]), load(argv[1])
    b = club_of_args(argv, slave)
    out, slots = product_block(slave, master, b)
    rr = fast_runs(master, out)
    print("club B 0x%08X: %d slots copied; differing: %d bytes in %d runs" % (
        b, len(slots), sum(e - s for s, e in rr), len(rr)))
    touched = sorted({P_layout.player_owner(s) for s, e in rr if P_layout.player_owner(s) is not None})
    for s in touched:
        a, c = ogrow.abilities(master[PB + (s - 1) * PS:PB + s * PS]), ogrow.abilities(out[PB + (s - 1) * PS:PB + s * PS])
        tag = "B" if s in slots else "neighbour?"
        print("  slot %5d %-26s %-10s values sum %d -> %d" % (s, names(out, s), tag, sum(a), sum(c)))
    if opt(argv, "--out"):
        save(opt(argv, "--out"), out)
    if "--live" in argv:
        import trtransplant
        pid, base, live = trtransplant.live_block()
        if live != master:
            d = fast_runs(master, live)
            raise SystemExit("live block differs from MASTER_PRE in %d runs (first %s): refused" % (
                len(d), ["0x%X-0x%X %s" % (s, e, owner(s)) for s, e in d[:5]]))
        print("live block == MASTER_PRE")
        if "--write" in argv:
            lpsync.write_live(pid, base, live, out, opt(argv, "--pre"))
        else:
            print("dry run: nothing written")


def cmd_cross(argv):
    say_code()
    slave, master = load(argv[0]), load(argv[1])
    b = club_of_args(argv, slave)
    prod, pslots = product_block(slave, master, b)
    spk, after_clubb, comps, sslots, bset = spike_block(slave, master, b)
    print("product slots %d; clubb slots %d; bfix set (slave squad list) %d; matches copied by clubb in comps %s" % (
        len(pslots), len(sslots), len(bset), sorted("0x%X" % c for c in comps)))
    if set(pslots) != set(sslots) or set(sslots) != bset:
        print("  slot sets differ: product-only %s clubb-only %s bfix-only %s" % (
            sorted(set(pslots) - set(sslots)), sorted(set(sslots) - set(pslots)), sorted(bset - set(sslots))))
    rr = fast_runs(prod, spk)
    print("product vs clubb+bfix: %d differing bytes in %d runs" % (sum(e - s for s, e in rr), len(rr)))
    for s, e in rr[:60]:
        print("  0x%07X-0x%07X (%d) %s" % (s, e, e - s, owner(s)))
    rp = fast_runs(master, prod)
    rc = fast_runs(master, after_clubb)
    print("master -> product: %d bytes; master -> clubb only: %d bytes; master -> clubb+bfix: %d bytes" % (
        sum(e - s for s, e in rp), sum(e - s for s, e in rc), sum(e - s for s, e in fast_runs(master, spk))))
    if opt(argv, "--out"):
        save(opt(argv, "--out"), spk)


def cmd_owners(argv):
    a, b = load(argv[0]), load(argv[1])
    rr = fast_runs(a, b)
    print("%d differing bytes in %d runs" % (sum(e - s for s, e in rr), len(rr)))
    for s, e in rr[:200]:
        print("  0x%07X-0x%07X (%d) %s" % (s, e, e - s, owner(s)))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    cmds = {"product": cmd_product, "cross": cmd_cross, "owners": cmd_owners}
    if not argv or argv[0] not in cmds:
        print(__doc__)
        return 2
    cmds[argv[0]](argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
