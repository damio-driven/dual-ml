"""Put the slave's common league back into the order the loop transplant
expects after a token swap in the played records (spike, stage 17). Test
careers only; writes the live block (whole block saved first, read back).

Why: `pvdet.py swap` exchanges two clubs' tokens in the played records of
both worlds. In the master (club A first) and in the slave (club B first,
`slsync.reorder`) the swap lands on different positions, so `slsync.py
loop-slave` / `pqloan.py slave` find "pairings differing from the slave"
and stop. Putting the slave's league back A-first (what `slsync clubb`
does on a copy) and then B-first again gives the slave the order the
master has after its own B-first reorder; matchdays that were already
consistent come out unchanged (the two reorders cancel).

    python -I tools\\pvorder.py fix MASTER_DUMP [--pre P --write]
        live = the slave. comp = the league both user clubs play; A = the
        master's user club, B = the slave's. new = reorder(reorder(live, A), B)
        with slsync.reorder. Prints the pairings differing from the
        master's B-first order before and after; writes only when after = 0.
"""
import os
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import slsync  # noqa: E402


def opt(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def cmd_fix(argv):
    import lpsync
    import trtransplant
    from dualml import blockmap
    src = calmap.load(argv[0])
    pid, base, live = trtransplant.live_block()
    a, b = blockmap.user_club_token(src), blockmap.user_club_token(live)
    comp = slsync.common_league(src, a, b)
    mref, _ = slsync.reorder(src, comp, b)
    before = slsync.check_order(mref, live, comp)
    step, s1 = slsync.reorder(bytes(live), comp, a)
    new, s2 = slsync.reorder(bytes(step), comp, b)
    after = slsync.check_order(mref, new, comp)
    print("comp 0x%x, A %08x, B %08x: pairings differing from the master's B-first order: before %d, after %d "
          "(A-first swaps %d, B-first swaps %d)" % (comp, a, b, before, after, len(s1), len(s2)))
    if after:
        raise SystemExit("still differing: nothing written")
    if "--write" not in argv:
        print("dry run: nothing written")
        return
    lpsync.write_live(pid, base, live, new, opt(argv, "--pre"))


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv or argv[0] != "fix":
        print(__doc__)
        return 2
    cmd_fix(argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
