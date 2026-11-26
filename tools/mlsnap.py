"""Whole-process snapshot of writable memory: page hashes (+ optional raw data) for differential search.
  snap <name> [--raw]     -> snap_<name>.idx (addr,hash per 4K page), snap_<name>.raw (page data, same order)
  diff <a1> <a2> <b1> <b2> -> pages stable within A and within B but different between A and B
"""
import hashlib, os, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mlscan as m
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dumps")
PG = 4096

def snap(name, raw):
    h = m.open_proc("FL_2027.exe")
    idx = open(os.path.join(OUT, f"snap_{name}.idx"), "wb")
    rf = open(os.path.join(OUT, f"snap_{name}.raw"), "wb") if raw else None
    n = 0
    for base, size in m.regions(h):
        off = 0
        while off < size:
            ln = min(m.CHUNK, size - off)
            data = m.read(h, base + off, ln)
            if data:
                for k in range(0, len(data) - PG + 1, PG):
                    pg = data[k:k + PG]
                    idx.write(struct.pack("<Q", base + off + k) + hashlib.blake2b(pg, digest_size=8).digest())
                    n += 1
                if rf: rf.write(data[:len(data) // PG * PG])
            off += ln
    print(name, "pages", n)

def load(name):
    d = open(os.path.join(OUT, f"snap_{name}.idx"), "rb").read()
    return {struct.unpack_from("<Q", d, i)[0]: (d[i + 8:i + 16], i // 16) for i in range(0, len(d), 16)}

def diff(a1, a2, b1, b2):
    A1, A2, B1, B2 = load(a1), load(a2), load(b1), load(b2)
    out = [p for p in A2 if p in A1 and p in B1 and p in B2
           and A1[p][0] == A2[p][0] and B1[p][0] == B2[p][0] and A2[p][0] != B2[p][0]]
    print("stable-but-changed pages:", len(out))
    with open(os.path.join(OUT, f"diff_{a2}_{b2}.txt"), "w") as f:
        for p in sorted(out): f.write(f"{p:X} {A2[p][1]} {B2[p][1]}\n")
    return out

if __name__ == "__main__":
    if sys.argv[1] == "snap": snap(sys.argv[2], "--raw" in sys.argv)
    else: diff(*sys.argv[2:6])
