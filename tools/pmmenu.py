"""Menu "ready" signal across the season (spike, stage 10, item 1).
Read-only towards the game: the product reader dualml.menustate.MenuReader
on a dualml.process.GameProcess (mask 0x0410), plus the raw values it uses.

    python -I tools\\pmmenu.py state [--n N] [--dt S]
        N readings: time, ready / on_advance / clear, c1, c2, the held
        selectors as (flag, index), game date (block 0x1642A34)
    python -I tools\\pmmenu.py log OUT [--dt 0.2]
        runs until killed: one line per change of (state, c1, c2,
        selectors) and a heartbeat every 10 s, with wall-clock time to the
        millisecond, so that screenshots taken at known times can be
        matched against the signal afterwards
    python -I tools\\pmmenu.py sample OUT
        write the bytes the recipe reads in the tests/data/menu format
        (u64 address, u32 length, bytes: c1 record, c2 record, one record
        per held selector) and print the state

The recipe is in docs/re-notes.md, "Segnale del menu (29/11/2026)".
"""
import argparse
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from dualml import menustate, process  # noqa: E402

DATE_AT = 0x1642A34


def now():
    t = time.time()
    return time.strftime("%H:%M:%S", time.localtime(t)) + ".%03d" % int((t % 1) * 1000)


class Probe:
    def __init__(self):
        self.pid = None
        self.proc = None
        self.reader = None
        self.block = None

    def attach(self):
        pid = process.find_pid()
        if pid is None:
            self.pid = self.proc = self.reader = None
            return False
        if pid != self.pid:
            self.pid = pid
            self.proc = process.GameProcess(pid)
            self.reader = menustate.MenuReader(self.proc)
            self.block = None
        return True

    def raw(self):
        """(c1, c2, [(flag, index)...]) as the reader sees them now."""
        r = self.reader
        base = r._base
        if base is None:
            return None, None, []
        d1 = self.proc.read(base + menustate.C1_AT, 0x10)
        d2 = self.proc.read(base + menustate.C2_VT_AT, 0x10)
        c1 = struct.unpack_from("<i", d1, 0)[0] if d1 and len(d1) == 0x10 else None
        c2 = struct.unpack_from("<i", d2, 8)[0] if d2 and len(d2) == 0x10 else None
        sels = []
        for a in (r._held or []):
            f = r._selector(a)
            sels.append(f if f is not None else ("x", "x"))
        return c1, c2, sels

    def date(self):
        try:
            if self.block is None:
                # find_block() gives None when two regions pass the head
                # check (seen in stage 10): take the first with a valid date
                for b in self.proc.find_blocks():
                    d = self.proc.read(b + DATE_AT, 4)
                    if d and len(d) == 4:
                        y, m, dd = struct.unpack("<HBB", d)
                        if 2000 < y < 2100 and 1 <= m <= 12 and 1 <= dd <= 31:
                            self.block = b
                            break
            if self.block is None:
                return "-"
            d = self.proc.read(self.block + DATE_AT, 4)
            if not d or len(d) != 4:
                self.block = None
                return "-"
            y, m, dd = struct.unpack("<HBB", d)
            if not (2000 < y < 2100 and 1 <= m <= 12 and 1 <= dd <= 31):
                self.block = None
                return "-"
            return "%04d-%02d-%02d" % (y, m, dd)
        except Exception:
            self.block = None
            return "-"

    def read(self):
        if not self.attach():
            return None
        st = self.reader.read()
        c1, c2, sels = self.raw()
        return st, c1, c2, sels


def fmt(st):
    def v(x):
        return "?" if x is None else ("Y" if x else "n")
    return "ready=%s adv=%s clear=%s" % (v(st.ready), v(st.on_advance), v(st.clear))


def cmd_state(a):
    p = Probe()
    for i in range(a.n):
        r = p.read()
        if r is None:
            print(now(), "no game")
        else:
            st, c1, c2, sels = r
            print(now(), fmt(st), "c1=%s c2=%s" % (c1, c2), "sel=%s" % sels, "date=%s" % p.date(), flush=True)
        if i + 1 < a.n:
            time.sleep(a.dt)


def cmd_log(a):
    p = Probe()
    last = None
    beat = 0.0
    with open(a.out, "a", encoding="utf-8") as f:
        f.write("%s start pid=%s\n" % (now(), process.find_pid()))
        f.flush()
        while True:
            try:
                r = p.read()
            except Exception as e:  # keep logging through loads and restarts
                r = None
                p.pid = None
                line = "error %r" % (e,)
            if r is None:
                key = ("nogame",)
                line = "no game"
            else:
                st, c1, c2, sels = r
                key = (st, c1, c2, tuple(sels))
                line = "%s c1=%s c2=%s sel=%s" % (fmt(st), c1, c2, sels)
            t = time.time()
            if key != last or t - beat >= 10:
                d = p.date() if r is not None else "-"
                f.write("%s %s date=%s%s\n" % (now(), line, d, "" if key != last else " (beat)"))
                f.flush()
                last, beat = key, t
            time.sleep(a.dt)


def cmd_sample(a):
    p = Probe()
    r = p.read()
    if r is None:
        print("no game")
        return 1
    st, c1, c2, sels = r
    base = p.reader._base
    recs = [(base + menustate.C1_AT - 8, 0x20), (base + menustate.C2_VT_AT, 0x18)]
    recs += [(x - 8, 0xB0) for x in (p.reader._held or [])]
    with open(a.out, "wb") as f:
        for ad, n in recs:
            d = p.proc.read(ad, n) or b""
            f.write(struct.pack("<QI", ad, len(d)) + d)
    print(now(), a.out, fmt(st), "c1=%s c2=%s sel=%s date=%s" % (c1, c2, sels, p.date()))
    return 0


def main():
    ap = argparse.ArgumentParser()
    s = ap.add_subparsers(dest="cmd", required=True)
    x = s.add_parser("state"); x.add_argument("--n", type=int, default=1); x.add_argument("--dt", type=float, default=0.5)
    x.set_defaults(f=cmd_state)
    x = s.add_parser("log"); x.add_argument("out"); x.add_argument("--dt", type=float, default=0.2); x.set_defaults(f=cmd_log)
    x = s.add_parser("sample"); x.add_argument("out"); x.set_defaults(f=cmd_sample)
    a = ap.parse_args()
    return a.f(a) or 0


if __name__ == "__main__":
    sys.exit(main())
