"""Replace the whole in-memory Master League block with a dump file."""
import ctypes, ctypes.wintypes as wt, struct, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mlscan as m
from mlmap import SIZE, find_block
src, backup = sys.argv[1], sys.argv[2]
k = m.k32
h = k.OpenProcess(0x0400 | 0x0010 | 0x0020 | 0x0008, False, m.find_pid("FL_2027.exe"))
if not h: sys.exit(f"OpenProcess failed {ctypes.get_last_error()}")
blocks = find_block(m, h)
if len(blocks) != 1: sys.exit(f"expected 1 ML block, found {len(blocks)}")
RB = blocks[0][0]
print("block base", hex(RB))
cur = m.read(h, RB, SIZE)
if not cur or len(cur) != SIZE: sys.exit("block not readable at expected base")
open(backup, "wb").write(cur)
new = open(src, "rb").read()
if len(new) != SIZE: sys.exit("dump size mismatch")
print("before: club token", cur[0x17B59FC:0x17B5A00].hex(), "budget/100", struct.unpack_from("<i", cur, 0x16ECC04)[0])
k.WriteProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
n, CH, bad = ctypes.c_size_t(0), 0x100000, 0
for off in range(0, SIZE, CH):
    if not k.WriteProcessMemory(h, ctypes.c_void_p(RB + off), new[off:off + CH], min(CH, SIZE - off), ctypes.byref(n)):
        bad += 1
chk = m.read(h, RB, SIZE)
print("failed chunks", bad, "| after: club token", chk[0x17B59FC:0x17B5A00].hex(), "budget/100", struct.unpack_from("<i", chk, 0x16ECC04)[0],
      "| bytes differing from source right after write:", sum(1 for a in range(0, SIZE, 4096) if chk[a:a+4096] != new[a:a+4096]), "pages")
