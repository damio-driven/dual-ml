"""Shared helpers for the offline analysis of the spike dumps (01/12/2026).
Read-only: loads dump files (.bin / zlib .bin.z) only, never the game.

Offsets are relative to the Master League block (see docs/re-notes.md,
sections "Esplorazione sincronizzazione - ...").
"""
import datetime
import os
import re
import struct
import sys
import zlib

TOOLS = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(TOOLS)
for _p in (TOOLS, APP):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from dualml import blockmap  # noqa: E402

SPIKE = os.path.join(APP, ".superpowers", "spike", "2026-11-29-esplorazione-sync")

SIZE = blockmap.SIZE
PB, PS, NP = 0x40, 0x17C, 26475
CB, CS, NC = 0xADF4CC, 0x690, 731
DB, DS = 0xE9FF18, 0x254
NMATCH = (0x1600000 - DB) // DS
DATE_OFF = 0x1642A34
USER_OFF = 0x1642A3C
DAYCAL, DAYCAL_N = 0x1642A40, 366
AGENDA, AGENDA_N = 0x182157C, 12 * 16
EMPTY = 0xFFFFFFFF
_NZ = re.compile(rb"[^\x00]")


def load(path):
    data = open(path, "rb").read()
    if path.endswith(".z"):
        data = zlib.decompress(data)
    if len(data) != SIZE:
        raise ValueError("%s: %d bytes, not a block" % (path, len(data)))
    return data


def date_of(blk):
    y, m, d = struct.unpack_from("<HBB", blk, DATE_OFF)
    return datetime.date(y, m, d)


def user_token(blk):
    return struct.unpack_from("<I", blk, USER_OFF)[0]


def read_index(folder):
    """Logger dumps of a sealog folder, in sequence order."""
    out = []
    with open(os.path.join(folder, "index.txt"), encoding="utf-8") as f:
        for line in f:
            w = line.split()
            if len(w) >= 6:
                p = os.path.join(folder, "%s_%s_%s.bin.z" % (w[0], w[2].replace("-", ""), w[3]))
                out.append(dict(seq=int(w[0]), wall=w[1], date=datetime.date.fromisoformat(w[2]),
                                kind=w[3], path=p))
    return out


def prec(blk, s):
    o = PB + s * PS
    return blk[o:o + PS]


def pclub(blk, s):
    return struct.unpack_from("<I", blk, PB + s * PS + 0xFC)[0]


def pid(blk, s):
    return struct.unpack_from("<I", blk, PB + s * PS)[0]


def pname(blk, s):
    o = PB + s * PS + 8
    raw = blk[o:o + 40]
    return raw.split(b"\0")[0].decode("utf-8", "replace")


def diff_offsets(a, b):
    """Offsets where two equal-length byte strings differ."""
    if a == b:
        return []
    x = (int.from_bytes(a, "little") ^ int.from_bytes(b, "little")).to_bytes(len(a), "little")
    return [m.start() for m in _NZ.finditer(x)]


def club_names(blk):
    return {t: c.name for t, c in blockmap.clubs(blk).items()}


def club_base(tok):
    return CB + (tok & 0x3FFF) * CS


def squad(blk, tok):
    b = club_base(tok)
    return [struct.unpack_from("<I", blk, b + 0x14C + 8 * k)[0] for k in range(blk[b + 0x426])]


def detail_hdr(blk, n):
    o = DB + n * DS
    num, comp, rnd, flags = struct.unpack_from("<IHBB", blk, o)
    if num != n:
        return None
    y, mo, d = struct.unpack_from("<HBB", blk, o + 8)
    home, away = struct.unpack_from("<II", blk, o + 0x14)
    return dict(num=n, comp=comp, rnd=rnd, flags=flags, played=bool(flags & 0x40), date=(y, mo, d),
                home=home, away=away, hg=blk[o + 0x1C], ag=blk[o + 0x1F])


def detail_entries(blk, n):
    """(side, slot, id, goals, assists, b2, b3, bits) of the player entries."""
    o = DB + n * DS
    out = []
    for side, base in ((0, 0x24), (1, 0x134)):
        for k in range(17):
            e = o + base + k * 0x10
            slot, z, ident = struct.unpack_from("<HHI", blk, e)
            if slot == 0xFFFF or ident in (0, EMPTY) or slot >= NP:
                continue
            g, a, b2, b3, bits = struct.unpack_from("<BBBBI", blk, e + 8)
            out.append((side, slot, ident, g, a, b2, b3, bits))
    return out


def played_flags(blk):
    """bytearray: 1 if detail record n exists and is played."""
    out = bytearray(NMATCH)
    for n in range(NMATCH):
        o = DB + n * DS
        if struct.unpack_from("<I", blk, o)[0] == n and blk[o + 7] & 0x40:
            out[n] = 1
    return out


def valid_details(blk):
    return [n for n in range(NMATCH) if struct.unpack_from("<I", blk, DB + n * DS)[0] == n]


def fmt_d(d):
    if isinstance(d, tuple):
        return "%02d/%02d/%04d" % (d[2], d[1], d[0])
    return d.strftime("%d/%m/%Y")
