"""Time state of one or more worlds side by side (spike, stage 14, item F:
deadline day at the same date, different hours). Read-only.

    python -I tools\\prtime.py SRC [SRC ...]
        SRC = a block dump or "live": the date (0x1642A2C) and every range of
        tmtransplant.TIMESTATE (sync-reference 1.9.5) in hex, one column per
        source; "*" marks ranges that differ between the sources.
"""
import os
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import calmap  # noqa: E402
import tmtransplant  # noqa: E402
from calmap import blockmap  # noqa: E402


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if not argv:
        print(__doc__)
        return 2
    bl = [calmap.load(a) for a in argv]
    print("date      " + "  ".join(str(blockmap.current_date(b)) for b in bl))
    for lo, hi in tmtransplant.TIMESTATE:
        vals = [b[lo:hi].hex() for b in bl]
        print("%s 0x%07x-0x%07x  %s" % ("*" if len(set(vals)) > 1 else " ", lo, hi, "  ".join(vals)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
