"""Product return unit of club B on the game, product code taken from a
directory (spike, stage 16). Test careers only. Read-only unless --write.

Same as `pxret.py product`, but the product package `dualml` is imported from
CODE_DIR (first on sys.path) instead of `.worktrees\\sync-integrazione`, which
stage 16 must not read. Stage 16 fills CODE_DIR with
`git archive <commit of sync-integrazione> dualml | tar -x -C CODE_DIR`
(the branch's committed code, from the object store). Run with python -I -B.

    python -I -B tools\\puret.py product CODE_DIR SLAVE_DUMP MASTER_PRE
                                 [--club TOKEN] [--live] [--pre P --write]
        out = bytearray(MASTER_PRE); dualml.sync.overlay.keep_club_players(
        out, slave, master, B). B = the slave's user club unless --club.
        --live: the live block must equal MASTER_PRE (refused otherwise);
        with --write the differing ranges are written by the spike writer
        (lpsync.write_live: whole block saved to --pre first, read back).
"""
import os
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))


def load(p):
    data = open(p, "rb").read()
    return zlib.decompress(data) if p.endswith(".z") else data


def opt(argv, k, d=None):
    return argv[argv.index(k) + 1] if k in argv else d


def fast_runs(a, b):
    out = []
    step = 0x10000
    for lo in range(0, len(a), step):
        hi = min(lo + step, len(a))
        if a[lo:hi] == b[lo:hi]:
            continue
        i = lo
        while i < hi:
            if a[i] != b[i]:
                j = i
                while j < hi and a[j] != b[j]:
                    j += 1
                if out and out[-1][1] == i:
                    out[-1] = (out[-1][0], j)
                else:
                    out.append((i, j))
                i = j
            else:
                i += 1
    return out


def cmd_product(argv):
    code = os.path.abspath(argv[0])
    sys.path.insert(0, TOOLS)
    sys.path.insert(0, code)
    import dualml.sync
    from dualml.sync import layout as P_layout, overlay as P_overlay
    from dualml import blockmap
    assert os.path.normcase(os.path.abspath(dualml.sync.__file__)).startswith(os.path.normcase(code)), dualml.sync.__file__
    assert hasattr(P_layout, "PLAYER_NEXT_REL"), "old product code (no PLAYER_NEXT_REL)"
    print("product code: dualml.sync from %s" % dualml.sync.__file__)
    print("  layout.PLAYER_NEXT_REL = 0x%X" % P_layout.PLAYER_NEXT_REL)
    slave, master = load(argv[1]), load(argv[2])
    t = opt(argv, "--club")
    b = int(t, 16) if t else blockmap.user_club_token(slave)
    out = bytearray(master)
    slots = P_overlay.keep_club_players(out, slave, master, b)
    rr = fast_runs(master, out)
    print("club B 0x%08X: %d slots copied; differing: %d bytes in %d runs" % (
        b, len(slots), sum(e - s for s, e in rr), len(rr)))
    if "--live" in argv:
        import lpsync
        import trtransplant
        pid, base, live = trtransplant.live_block()
        if live != master:
            d = fast_runs(master, live)
            raise SystemExit("live block differs from MASTER_PRE in %d runs (first %s): refused" % (
                len(d), ["0x%X-0x%X" % (s, e) for s, e in d[:5]]))
        print("live block == MASTER_PRE")
        if "--write" in argv:
            lpsync.write_live(pid, base, live, out, opt(argv, "--pre"))
        else:
            print("dry run: nothing written")


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv or argv[0] != "product" or len(argv) < 4:
        print(__doc__)
        return 2
    cmd_product(argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
