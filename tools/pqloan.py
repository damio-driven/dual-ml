"""Same-league pair: loop transplant into the slave WITH club B's user side
(spike, stage 13, item B: a loan between the two clubs). Probe tool, test
careers only. Dry run unless --write (whole live block saved to --pre first,
changed ranges written and read back).

    python -I tools\\pqloan.py slave MASTER_DUMP [--budget N] [--template ID]
                              [--timestate] [--pre F --write]
        live = the slave (Cagliari), MASTER_DUMP at the same or a later
        date. The world part is slsync.py loop-slave (the common league
        reordered B-first, birth overlay kept: tail, formation, pointer,
        user markers, the league's order list; date; B's matches kept
        where the slave has them and the master does not; table slots
        recomputed; user day calendar rebuilt; agenda fixed). Then club
        B's user side exactly as dlwrite.py slave derives it from B's squad
        list old (live) -> new (master): newcomer on loan (loan end set,
        owner != B) -> rows from the template, status C2; permanent
        newcomer -> C1; leavers as dlwrite; user formation remapped;
        budget += --budget (signed yen).

dlwrite.py slave does the same user side on top of lpsync's transplant,
which keeps the slave's own league calendar order and therefore is wrong for
a same-league pair. The player's own user rows (stage 11 §10) are written
afterwards with pggrow.py rows.
"""
import os
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import dealwrite as dw  # noqa: E402
import dlwrite  # noqa: E402
import lpsync as lp  # noqa: E402
import reswrite  # noqa: E402
import slsync  # noqa: E402
import tmtransplant  # noqa: E402
import trtransplant  # noqa: E402
import trworld  # noqa: E402


def cmd_slave(argv):
    src = calmap.load(lp.args_of(argv)[0])
    pid, base, live = trtransplant.live_block()
    cl, lu, su = lp.head(live, src)
    if lu == su:
        raise SystemExit("same user club")
    if lp.dt(src) < lp.dt(live):
        raise SystemExit("master dump is earlier than the slave: backward jump refused")
    print("date jump: %s -> %s (%d days)" % (lp.dt(live), lp.dt(src), (lp.dt(src) - lp.dt(live)).days))
    comp = slsync.common_league(src, lu, su)
    new, swaps = slsync.reorder(src, comp, lu)
    bad = slsync.check_order(new, live, comp)
    print("master's league 0x%x in B-first order: %d matchdays reordered; pairings differing from the slave: %d" % (
        comp, len(swaps), bad))
    if bad:
        raise SystemExit("calendars do not match")
    slsync.overlay(new, live, comp, (lu, su))
    new[tmtransplant.DATE[0]:tmtransplant.DATE[1]] = src[tmtransplant.DATE[0]:tmtransplant.DATE[1]]
    if "--timestate" in argv:
        for lo, hi in tmtransplant.TIMESTATE:
            new[lo:hi] = src[lo:hi]
    mt = bytes(new)
    comps = lp.b_match_copy(new, live, mt, lu, cl, "master")
    if comp in comps:
        reswrite.apply_table(new, comp, cl)
    lp.squad_report(live, src, lu, cl, "slave", "master")
    slsync.daycal(new, lu, cl)
    slsync.fix_agenda(new, lu, cl)
    # club B's user side (dlwrite.py cmd_slave, unchanged rules)
    p = dw.Plan(live)
    p.new = new
    sq_old, sq_new = dlwrite.squad(live, lu), dlwrite.squad(bytes(new), lu)
    tid = dw.opt(argv, "--template")
    if tid:
        tpl = (trworld.id_index(live)[int(tid)], int(tid))
    else:
        tpl = next(e for e in sq_old if e in sq_new)
    for e in sq_old:
        if e in sq_new:
            continue
        o = lp.PB + e[0] * lp.PS
        if dlwrite.has_loan(new, o) and dlwrite.u32(new, o + 0x130) == lu:
            print("  leaver %s: loaned out to 0x%08x -> loan-out rows" % (trworld.pname(new, e[0]), dlwrite.u32(new, o + 0xFC)))
            dlwrite.tables_loan_out(p, *e)
        else:
            print("  leaver %s: permanent to 0x%08x -> rows reset, C3" % (trworld.pname(new, e[0]), dlwrite.u32(new, o + 0xFC)))
            dw.tables_remove(p, *e)
    for e in sq_new:
        o = lp.PB + e[0] * lp.PS
        if e in sq_old:
            if dlwrite.has_loan(live, o) and not dlwrite.has_loan(new, o):
                print("  %s: loan became permanent -> status %s -> C1" % (
                    trworld.pname(new, e[0]), hex(dlwrite.status_set(p, *e, 0xC1) or 0)))
            continue
        kind = "loan" if dlwrite.has_loan(new, o) and dlwrite.u32(new, o + 0x130) != lu else "buy"
        print("  newcomer %s from 0x%08x: %s rows (template %s)" % (
            trworld.pname(new, e[0]), dlwrite.u32(new, o + 0x130), kind, trworld.pname(live, tpl[0])))
        dw.tables_add(p, e[0], e[1], tpl, kind)
    dlwrite.remap(p, dw.FORM_LIST, sq_old, sq_new, "user formation")
    if dw.opt(argv, "--budget"):
        dlwrite.budget_add(p, int(dw.opt(argv, "--budget")))
        print("  budget %+d yen" % int(dw.opt(argv, "--budget")))
    lp.summary(live, new)
    if "--write" in argv:
        lp.write_live(pid, base, live, new, dw.opt(argv, "--pre"))
    else:
        print("dry run: nothing written")


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv or argv[0] != "slave":
        print(__doc__)
        return 2
    cmd_slave(argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
