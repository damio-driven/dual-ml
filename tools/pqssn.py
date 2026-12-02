"""Season-change transplant into the slave when club B's new league is not
club A's (spike, stage 13). Probe tool, test careers only. Dry run unless
--write (whole live block saved to --pre first, read back).

    python -I tools\\pqssn.py SRC [--timestate] [--pre P --write]

Stage 13: the same-league pair Roma / Cagliari ended 2026-27 with Cagliari
relegated, so after the master's own season change club B's league is Serie
BKT. ssntransplant.py (stage 6b) builds the slave from SRC (the master past
its change): whole block except the slave's tail, user formation, pointer
and user markers; B's league from SRC reordered B-first; date; day calendar
by the season-change rule. Its order-list step only knows Serie A
(0x0C15820, the two users' tokens swapped); with B in another league it
leaves SRC's lists as they are. This tool runs ssntransplant.build unchanged
and then puts B first in the order list of B's new league (lpsync.order_off:
B swapped with entry 0, as the game keeps the user club first in its own
league's list); Serie A keeps SRC's list (A first, as in a different-league
pair, stage 7). Prints what it changed.
"""
import os
import struct
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import caldump  # noqa: E402
import lpsync  # noqa: E402
import ssntransplant as st  # noqa: E402
import trtransplant  # noqa: E402
from calmap import blockmap  # noqa: E402


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    args = [a for a in argv if not a.startswith("--")]
    pre = argv[argv.index("--pre") + 1] if "--pre" in argv else None
    args = [a for a in args if a != pre]
    if not args:
        print(__doc__)
        return 2
    src = calmap.load(args[0])
    pid, base, live = trtransplant.live_block()
    cl = blockmap.clubs(live)
    lu, su = blockmap.user_club_token(live), blockmap.user_club_token(src)
    print("live: %s %s   src: %s %s" % (cl[lu].name, st.cur_date(live), cl[su].name, st.cur_date(src)))
    if lu == su or st.cur_date(src) < st.cur_date(live):
        raise SystemExit("same user club, or src earlier than live")
    new, notes = st.build(src, live, "--timestate" in argv, [], True)
    for n in notes:
        print(n)
    new = bytearray(new)
    comp, _ = st.user_league(src, lu)
    if comp is not None and comp != 0x12:
        oo, n = lpsync.order_off(src, comp)
        lst = list(struct.unpack_from("<%dI" % n, src, oo))
        i = lst.index(lu)
        lst[0], lst[i] = lst[i], lst[0]
        new[oo:oo + 4 * n] = struct.pack("<%dI" % n, *lst)
        print("order list of 0x%x at 0x%x (%d clubs): %s moved %d -> 0 (swapped with %s)" % (
            comp, oo, n, calmap.name(cl, lu), i, calmap.name(cl, lst[i])))
    rr = caldump.merge(caldump.ranges(live, new), 16)
    print("to write: %d ranges, %d bytes; differing bytes: %d" % (
        len(rr), sum(e - s for s, e in rr), sum(1 for s, e in rr for i in range(s, e) if live[i] != new[i])))
    if "--write" not in argv:
        print("dry run: nothing written")
        return 0
    lpsync.write_live(pid, base, live, bytes(new), pre)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
