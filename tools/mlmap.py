"""Layout knowledge of the Master League memory block (FL_2027.exe)."""
import struct
RB = 0x7ff4e4f60000          # block base (observed, stable across loads in one session)
SIZE = 0x1880000
P, ST = 0x40, 0x17C          # player record array: offset in block, stride
OFF_CLUB, OFF_NAT, OFF_END, OFF_CLUB2, OFF_JOIN = 0xFC, 0x100, 0x108, 0x134, 0x138
def token(idx, tid): return (tid << 14) | idx
def rec(slot): return P + slot * ST
def name(d, slot):
    o = rec(slot); return d[o + 8:o + 48].split(b"\0")[0].decode("utf8", "replace")
def players(d):
    n = 0
    while True:
        a, b = struct.unpack_from("<II", d, rec(n))
        if a != b or a == 0: return n
        n += 1
def roster(d, tok):
    return [s for s in range(players(d)) if struct.unpack_from("<I", d, rec(s) + OFF_CLUB)[0] == tok]

SIG = struct.pack("<II", 101520, 101520) + b"David Raya\0"   # first player record, at block+0x40
def find_block(m, h):
    """Locate the ML block in a live process: returns list of base addresses."""
    out = []
    for base, size in m.regions(h):
        if size < SIZE: continue
        head = m.read(h, base, 0x100)
        if head and head[P:P + len(SIG)] == SIG: out.append((base, size))
    return out
