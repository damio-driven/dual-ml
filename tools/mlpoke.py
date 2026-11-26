"""Write one int32 into FL_2027.exe, only if the current value matches `expect`."""
import ctypes, ctypes.wintypes as wt, struct, sys
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import mlscan as m
addr, expect, value = int(sys.argv[1], 16), int(sys.argv[2]), int(sys.argv[3])
k = m.k32
h = k.OpenProcess(0x0400 | 0x0010 | 0x0020 | 0x0008, False, m.find_pid("FL_2027.exe"))
if not h: sys.exit(f"OpenProcess failed {ctypes.get_last_error()}")
cur = struct.unpack("<i", m.read(h, addr, 4))[0]
if cur != expect: sys.exit(f"abort: current value {cur}, expected {expect}")
k.WriteProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
n = ctypes.c_size_t(0)
ok = k.WriteProcessMemory(h, ctypes.c_void_p(addr), struct.pack("<i", value), 4, ctypes.byref(n))
print("written" if ok else f"write failed {ctypes.get_last_error()}", struct.unpack("<i", m.read(h, addr, 4))[0])
