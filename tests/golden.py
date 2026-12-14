"""Golden dumps of the proven sync writes (spike of 29/11-01/12/2026).

Each case in `golden_data/MANIFEST.json` names the block before a proven write
(`live_before`), the block the tool wrote (`written`), the block read back after
save and reload (`reloaded`, or None) and the dump of the other world that was the
input of the write (`master` or `slave`). `target` says which world was written:
"slave" when `master` is the input, "master" when `slave` is the input.
Files are zlib-compressed whole blocks, `golden_data/<name>.bin.z`; they are
git-ignored, so a case is skipped where its files are absent. The two `stops_*`
cases copy no dump: they list the dump files of one career, in file order, read in
place from the spike folder (see `spike_dir`).

The sha256 in the manifest is the hash of the decompressed file. Besides the "block"
cases above (no `kind` field), the manifest has cases of the later features, each with a
`kind` (see `cases`); their files are whole blocks too, except the "region" kind.
"""
import functools
import json
import os
import pathlib
import unittest
import zlib

DATA = pathlib.Path(__file__).resolve().parent / "golden_data"
_SPIKE = (".superpowers", "spike", "2026-11-29-esplorazione-sync")


@functools.lru_cache(maxsize=1)
def _manifest():
    with open(DATA / "MANIFEST.json", encoding="utf-8") as f:
        return json.load(f)


def cases(kind: str | None = None) -> list[dict]:
    """The manifest entries of `kind`, in manifest order (None: every entry).

    An entry without a `kind` field is a "block" case. The other kinds are "undo",
    "deal_master", "deal_slave", "region" (tables-region dumps of `0x3B0000` bytes),
    "season" and "season_master" (T13); see the manifest for the fields of each.
    """
    return [c for c in _manifest()["cases"] if kind is None or c.get("kind", "block") == kind]


def case(case_id: str) -> dict:
    """The manifest entry of `case_id` (KeyError when unknown)."""
    for c in _manifest()["cases"]:
        if c["id"] == case_id:
            return c
    raise KeyError(case_id)


@functools.lru_cache(maxsize=1)
def spike_dir() -> pathlib.Path | None:
    """Spike folder of the exploration: the first ancestor of `tests` that holds it."""
    here = pathlib.Path(__file__).resolve().parent
    for anc in (here, *here.parents):
        p = anc.joinpath(*_SPIKE)
        if p.is_dir():
            return p
    return None


def path(name: str) -> pathlib.Path:
    return DATA / (name + ".bin.z")


# Up to 8 decompressed blocks of 25 MB stay cached (about 200 MB) for the whole run,
# plus the blocks the golden test classes keep until their tearDownClass: measured
# acceptable on the development machine; lower maxsize if memory becomes a problem.
@functools.lru_cache(maxsize=8)
def load(name: str) -> bytes:
    """Decompressed block of `golden_data/<name>.bin.z` (length `blockmap.SIZE`)."""
    with open(path(name), "rb") as f:
        return zlib.decompress(f.read())


def available(case_id: str) -> bool:
    """True when the case is usable: none of it missing, all its files present."""
    c = case(case_id)
    if c.get("missing"):
        return False
    if "folder" in c:
        d = spike_dir()
        return d is not None and (d / c["folder"]).is_dir()
    return all(path(n).is_file() for n in c["sha256"])


def unavailable() -> list[str]:
    """Ids of the manifest cases that are not usable on this checkout."""
    return [c["id"] for c in cases() if not available(c["id"])]


def needs(case_id: str):
    """Decorator: skip the test unless the case is available."""
    return unittest.skipUnless(available(case_id), "golden case %s not available" % case_id)


def slow(test):
    """Decorator: skip the test when the environment has DUALML_SLOW=skip (the two
    `stops_*` tests, about 70 s); by default it runs. Read at run time."""
    @functools.wraps(test)
    def run(*args, **kwargs):
        if os.environ.get("DUALML_SLOW") == "skip":
            raise unittest.SkipTest("DUALML_SLOW=skip: slow golden test skipped")
        return test(*args, **kwargs)
    return run


def stage11_unit(block: bytes, base: bytes, source: bytes, b: int) -> bytes:
    """`block` with club `b`'s player copy as the stage-11 copy unit gives it.

    The spike tools of these cases (`lpsync` / `slsync clubb`, `loop-slave --keep-b`)
    copied whole strides P(s)..P(s)+0x17B, whose last 0x2D bytes are player s+1's
    (record boundary, stage 11); the same unit made the masters of the later loops.
    As `pggrow.py bfix`: for each slot s of `b` (club field `b` in `source` or `base`),
    P(s)-0x2D..P(s) (his abilities and age) from `source`; for each such s whose s+1
    is not `b`'s, P(s)+0x14F..+0x17B (player s+1's) from `base`. Slot 0 takes nothing
    below the record area (`layout.player_own_range`).
    """
    from dualml.sync import clubs, layout as L
    slots = clubs.club_player_slots(source, base, b)
    out = bytearray(block)
    for s in slots:
        lo, _ = L.player_own_range(s)
        out[lo:L.player_off(s)] = source[lo:L.player_off(s)]
    for s in slots:
        if s + 1 not in slots:
            lo, hi = L.player_off(s) + L.PLAYER_NEXT_REL, L.player_off(s + 1)
            out[lo:hi] = base[lo:hi]
    return bytes(out)


def stage11_loop(case_id: str, name: str) -> bytes:
    """Block `name` ("master", "written" or "reloaded") of a loop case as the stage-11
    unit gives it (`stage11_unit`).

    Same date: the golden master holds club B as the spike's whole-stride return of
    that same date left it, so the master is the one the stage-11 return leaves (the
    loop then writes those bytes, and so do written and reload). `--keep-b`: written
    and reload are the stage-11 copy from the slave. A jump without `--keep-b` and the
    master of a jump (it lived its own days after that return) are unchanged.
    """
    from dualml import blockmap
    c = case(case_id)
    master, slave = load(c["master"]), load(c["live_before"])
    same_date = blockmap.current_date(master) == blockmap.current_date(slave)
    if name == "master":
        return stage11_unit(master, master, slave, c["b"]) if same_date else master
    block = load(c[name])
    if same_date or "--keep-b" in c["tool"]:
        return stage11_unit(block, master, slave, c["b"])
    return block


def stop_files(case_id: str) -> list[tuple[pathlib.Path, str]]:
    """(path in the spike folder, ISO date) of a `stops_*` case, in file order."""
    c = case(case_id)
    folder = spike_dir() / c["folder"]
    return [(folder / e["file"], e["date"]) for e in c["files"]]
