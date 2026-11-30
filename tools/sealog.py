"""Season logger (spike, stage 6a: cup draws and the season change). Probe
tool, read-only towards the game.

    python -I tools\\sealog.py watch DIR [--level N]
        runs until killed. Polls the live date (12 bytes at 0x1642A2C) about
        every 2 ms. Whenever the date changes it reads the WHOLE block at once
        and queues it ("t" dump = the state right after the game wrote the new
        date); when the date has stayed the same for 4 s it reads the block
        again and queues it if it differs from the last one ("s" dump = still
        menu). A worker thread compresses the queue to
        DIR\\NNNN_YYYYMMDD_K.bin.z (zlib, NNNN = sequence number, K = t/s/m)
        and appends one line per dump to DIR\\index.txt:
            seq  wall-clock  game date  kind  read-ms  sha256(16)
        Every date change is also logged to DIR\\dates.txt. If the block
        disappears (main menu, other slot loading) it waits and finds it again.
        A file DIR\\DUMPNOW (any content) makes it queue an "m" dump at once
        and delete the file (manual dump at a chosen moment).
    python -I tools\\sealog.py index DIR
        print the index (one line per dump).
    python -I tools\\sealog.py path DIR DATE [KIND]
        path of the last dump of that game date (YYYY-MM-DD), optional kind.

Reading 25.7 MB takes about 10-30 ms; the game writes a new date about every
0.1 s during an advance, so every written date gets its own "t" dump (the
read may overlap the game's own writing of that day: "t" = written at or
before that date).
"""
import datetime
import hashlib
import os
import queue
import struct
import sys
import threading
import time
import zlib

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP not in sys.path:
    sys.path.insert(0, APP)

from dualml import blockmap  # noqa: E402

DATE_AREA = 0x1642A2C
STILL_SECS = 4.0


def _find(p):
    for base in p.find_blocks():
        blk = p.read_block(base)
        if blk is not None and blockmap.is_consistent(blk):
            return base
    return None


def watch(outdir, level):
    from dualml import process
    os.makedirs(outdir, exist_ok=True)
    idx_path = os.path.join(outdir, "index.txt")
    seq = 0
    if os.path.exists(idx_path):
        with open(idx_path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    seq = max(seq, int(line.split()[0]) + 1)
    q = queue.Queue()
    dlog = open(os.path.join(outdir, "dates.txt"), "a", encoding="utf-8")

    def worker():
        while True:
            item = q.get()
            if item is None:
                return
            n, wall, date, kind, ms, blk = item
            name = "%04d_%s_%s.bin.z" % (n, date.strftime("%Y%m%d"), kind)
            with open(os.path.join(outdir, name), "wb") as f:
                f.write(zlib.compress(blk, level))
            with open(idx_path, "a", encoding="utf-8") as f:
                f.write("%04d %s %s %s %5.1f %s\n" % (
                    n, wall, date.isoformat(), kind, ms, hashlib.sha256(blk).hexdigest()[:16]))
    th = threading.Thread(target=worker, daemon=True)
    th.start()

    def now():
        return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]

    def say(s):
        print(s, flush=True)
        dlog.write(s + "\n")
        dlog.flush()

    pid = None
    while True:
        try:
            pid = process.find_pid()
        except OSError:
            pid = None
        if not pid:
            time.sleep(2)
            continue
        try:
            p = process.GameProcess(pid)
        except Exception as e:  # noqa: BLE001
            say("%s open failed: %s" % (now(), e))
            time.sleep(2)
            continue
        base = None
        last_raw = None
        last_change = time.perf_counter()
        still_done = True
        last_sha = None
        while p.alive():
            if base is None:
                base = _find(p)
                if base is None:
                    time.sleep(1)
                    continue
                say("%s block at 0x%x" % (now(), base))
                last_raw = None
            raw = p.read(base + DATE_AREA, 12)
            if raw is None:
                base = None
                continue
            t = time.perf_counter()
            manual = os.path.exists(os.path.join(outdir, "DUMPNOW"))
            if raw != last_raw or manual or (not still_done and t - last_change >= STILL_SECS):
                t0 = time.perf_counter()
                blk = p.read_block(base)
                ms = (time.perf_counter() - t0) * 1000
                if blk is None or not blockmap.is_consistent(blk):
                    say("%s block not consistent, searching again" % now())
                    base = None
                    time.sleep(0.5)
                    continue
                y, m, d = struct.unpack_from("<HBB", raw, 8)
                try:
                    date = datetime.date(y, m, d)
                except ValueError:
                    last_raw = raw
                    continue
                sha = hashlib.sha256(blk).digest()
                if manual:
                    kind = "m"
                    try:
                        os.remove(os.path.join(outdir, "DUMPNOW"))
                    except OSError:
                        pass
                elif raw != last_raw:
                    kind = "t"
                    say("%s date %s raw %s" % (now(), date, raw.hex()))
                    last_change = t
                    still_done = False
                else:
                    kind = "s"
                    still_done = True
                if kind == "s" and sha == last_sha:
                    pass
                else:
                    q.put((seq, now(), date, kind, ms, blk))
                    seq += 1
                    last_sha = sha
                last_raw = raw
                continue
            time.sleep(0.002)
        say("%s game process gone" % now())
        p.close()


def read_index(outdir):
    out = []
    with open(os.path.join(outdir, "index.txt"), encoding="utf-8") as f:
        for line in f:
            w = line.split()
            if len(w) >= 6:
                out.append(dict(seq=int(w[0]), wall=w[1], date=w[2], kind=w[3], ms=float(w[4]), sha=w[5],
                                path=os.path.join(outdir, "%s_%s_%s.bin.z" % (w[0], w[2].replace("-", ""), w[3]))))
    return out


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8")
    if len(argv) < 2:
        print(__doc__)
        return 2
    if argv[0] == "watch":
        level = int(argv[argv.index("--level") + 1]) if "--level" in argv else 1
        watch(argv[1], level)
    elif argv[0] == "index":
        for e in read_index(argv[1]):
            print(e["seq"], e["wall"], e["date"], e["kind"], e["ms"], e["sha"])
    elif argv[0] == "path":
        es = [e for e in read_index(argv[1]) if e["date"] == argv[2] and (len(argv) < 4 or e["kind"] == argv[3])]
        print(es[-1]["path"] if es else "")
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
