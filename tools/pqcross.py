"""Cross-check of the product's club-B return unit for a SAME-LEAGUE pair
(spike, stage 13). Read-only.

    python -I -B tools\\pqcross.py SLAVE_DUMP MASTER_PRE [--club TOKEN]

The slave holds the common league in B-first order (slsync.reorder), so its
B matches sit at other numbers than in the master. The slave block is first
put back A-first (slsync.reorder(slave, L, A)), then pxret's cross check
runs on it: the product's keep_club_players (sync-integrazione worktree)
against lpsync clubb (players + squad parts; matches already written by
slsync clubb --no-players) + pggrow bfix, byte for byte. Player records and
squad parts are not touched by reorder, so the product's input is the same
either way; the reorder only keeps clubb's match copy from comparing B's
matches with the wrong numbers.
"""
import os
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import pxret  # noqa: E402  (puts the sync-integrazione worktree first on sys.path)
import slsync  # noqa: E402
from calmap import blockmap  # noqa: E402


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 2:
        print(__doc__)
        return 2
    pxret.say_code()
    slave, master = pxret.load(argv[0]), pxret.load(argv[1])
    b = pxret.club_of_args(argv, slave)
    a = blockmap.user_club_token(master)
    comp = slsync.common_league(master, a, b)
    back, swaps = slsync.reorder(slave, comp, a)
    print("slave's league 0x%x put back A-first: %d matchdays reordered; pairings differing from the master: %d" % (
        comp, len(swaps), slsync.check_order(back, master, comp)))
    back = bytes(back)
    prod, pslots = pxret.product_block(slave, master, b)
    prod_b, _ = pxret.product_block(back, master, b)
    print("product on the raw slave vs on the reordered slave: %d differing bytes" % sum(
        e - s for s, e in pxret.fast_runs(prod, prod_b)))
    spk, after_clubb, comps, sslots, bset = pxret.spike_block(back, master, b)
    print("product slots %d; clubb slots %d; bfix set %d; matches copied by clubb in comps %s" % (
        len(pslots), len(sslots), len(bset), sorted("0x%X" % c for c in comps)))
    if set(pslots) != set(sslots) or set(sslots) != bset:
        print("  slot sets differ: product-only %s clubb-only %s bfix-only %s" % (
            sorted(set(pslots) - set(sslots)), sorted(set(sslots) - set(pslots)), sorted(bset - set(sslots))))
    rr = pxret.fast_runs(prod, spk)
    print("product vs clubb+bfix: %d differing bytes in %d runs" % (sum(e - s for s, e in rr), len(rr)))
    for s, e in rr[:60]:
        print("  0x%07X-0x%07X (%d) %s" % (s, e, e - s, pxret.owner(s)))
    print("master -> product: %d bytes; master -> clubb+bfix: %d bytes" % (
        sum(e - s for s, e in pxret.fast_runs(master, prod)), sum(e - s for s, e in pxret.fast_runs(master, spk))))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
