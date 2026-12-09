"""F-3 brief Part 8 (O10): the walk-acceptance "coppia di prova" from stage 19's copy 12.

    python tools/seed_f3_walk_pair.py [--scrivi]

Copy 12 of stage 19 (`stage19\\app_J\\backups\\000012`, made 03/12 19:57): the master
(AS Roma, `J_m_0131_jump`) at 31/01/2027 with three AI moves on Cagliari, the slave
(Cagliari) at 28/01/2027. The seed installs, for DualML's own folder (`restoredump.APP_DIR`,
absolute, the one the mark reader needs):

- the two slot files of copy 12 into the test slots of DualML's settings (`dualml.json`:
  the master's slot and the slave's, which must hold AS Roma and Cagliari as registered
  clubs), each checked against copy 12's `meta.json` sha256 first;
- the base: stage 19's seeded base of 03/01 (`stage19\\app_J\\sync\\base-*.bin.z`) in
  `pair.base_store`, with `base_sha256` set in the pair;
- `coppia.json` through `pair.seeded_prova_pair` / `pair.save_seeded` (the mark of this
  script, `on` = the day it runs): `born`, `born_on` 03/01/2027, `a`, `b`, `base_sha256`,
  `b_digest` None (copy 12's own: stage 19's notes, line 30, "coppia.json b_digest stays null
  after verified master return_b steps (seeded pair J)");
- the photographs of both worlds (`snapshots\\`), from the dumps named below, each recorded
  with the sha256 of the slot file it stands for.

NOT CONFIRMED (F-3 report): which stage-19 dump is copy 12's slave at 28/01
(`s3_2027-01-28` is the default; `s2_2027-01-28` is the other 28/01 dump) - the controller
checks the pairing (as for copies 16/18, from `stage19\\notes.txt` and `dumps19\\index.txt`)
before the script is run with `--scrivi`.

Without `--scrivi` nothing is written: the script says what it would install, and refuses
what a run would refuse. Everything that can refuse (`check`: `coppia.json` or a
`coppia.json.rotto*` already in DualML's folder, a save folder that is not there) is checked
before the first write. A run copies each test slot file it will overwrite beside it
(`<file>.prima-<time>`) first, writes the pair file last, and never touches any slot other than
the two test slots of the settings. It is a declared seed script for a test session; `seedpair.py` is unchanged.
"""
import datetime
import glob
import hashlib
import json
import os
import shutil
import sys
import zlib

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from dualml import backups, blockmap, config, pair, restoredump, snapshots   # noqa: E402

SPIKE = os.environ.get("DUALML_SPIKE") or os.path.join(
    HERE, ".superpowers", "spike", "2026-11-29-esplorazione-sync")
COPY = os.path.join(SPIKE, "stage19", "app_J", "backups", "000012")
BASES = os.path.join(SPIKE, "stage19", "app_J", "sync", "base-*.bin.z")
DUMPS = os.path.join(SPIKE, "dumps19")
MASTER_DUMP, SLAVE_DUMP = "J_m_0131_jump", "s3_2027-01-28"
STAGE19_FILES = {"master": "ML00000007", "slave": "ML00000008"}     # stage 19's slots 8 and 9
ROMA, CAGLIARI = 0x001F4023, 0x00500016
BORN_ON = datetime.date(2027, 1, 3)
SEED = os.path.basename(__file__)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def plan(app_dir: str = restoredump.APP_DIR) -> dict:
    """What the seed installs (paths, hashes, fields), read only; ValueError when a source is
    missing or does not match copy 12, or the settings do not hold the test pair's clubs."""
    cfg = config.load(os.path.join(app_dir, "dualml.json"), app_dir)
    if (cfg.master.club_token, cfg.slave.club_token) != (ROMA, CAGLIARI):
        raise ValueError("the settings must register AS Roma as master and Cagliari as slave")
    with open(os.path.join(COPY, "meta.json"), encoding="utf-8") as f:
        meta = json.load(f)
    files = {}
    for role, name in STAGE19_FILES.items():
        path = os.path.join(COPY, name)
        with open(path, "rb") as f:
            data = f.read()
        if _sha(data) != meta["sha256"][name]:
            raise ValueError("%s does not match copy 12's meta.json" % path)
        slot = getattr(cfg, role).slot
        files[role] = (path, os.path.join(cfg.save_dir, backups.slot_filename(slot)), _sha(data))
    bases = sorted(glob.glob(BASES))
    if len(bases) != 1:
        raise ValueError("stage 19's base not found (one base-*.bin.z expected)")
    with open(bases[0], "rb") as f:
        base = zlib.decompress(f.read())
    blocks = {}
    for role, name in (("master", MASTER_DUMP), ("slave", SLAVE_DUMP)):
        with open(os.path.join(DUMPS, name + ".bin.z"), "rb") as f:
            blocks[role] = zlib.decompress(f.read())
    return {"cfg": cfg, "files": files, "base": base, "blocks": blocks, "app_dir": app_dir}


def check(p: dict, on: datetime.date) -> pair.Pair:
    """Everything that can refuse, before any write (review F-3 m5): builds the seeded pair
    (ValueError), and refuses (FileExistsError) over an existing `coppia.json` or
    `coppia.json.rotto*`, (ValueError) a save folder that is not there, a dump of the wrong size or without a date. Reads only."""
    app_dir, cfg = p["app_dir"], p["cfg"]
    seeded = pair.seeded_prova_pair(cfg, app_dir, SEED, on, a=ROMA, b=CAGLIARI, born=True,
                                    born_on=BORN_ON, base_sha256=_sha(p["base"]), b_digest=None)
    path = os.path.join(app_dir, "coppia.json")
    if os.path.exists(path) or glob.glob(glob.escape(path + ".rotto") + "*"):
        raise FileExistsError(path)
    for role, block in p["blocks"].items():       # what `snaps.save` and `current_date` need
        if len(block) != blockmap.SIZE:
            raise ValueError("the %s dump is %d bytes, %d expected" % (role, len(block), blockmap.SIZE))
        if blockmap.current_date(block) is None:
            raise ValueError("the %s dump has no readable date" % role)
    for src, dst, _sha256 in p["files"].values():
        if not os.path.isdir(os.path.dirname(dst)):
            raise ValueError("the save folder %s is not there" % os.path.dirname(dst))
        if os.path.isdir(dst):
            raise ValueError("%s is a folder" % dst)
    return seeded


def _backup(dst: str, stamp: str) -> str | None:
    """A copy of the slot file `dst` holds, beside it, as `<file>.prima-<stamp>` (never over an
    older one); None when there is no file. Checked equal before the slot is touched."""
    if not os.path.exists(dst):
        return None
    keep, n = "%s.prima-%s" % (dst, stamp), 1
    while os.path.exists(keep):
        n += 1
        keep = "%s.prima-%s-%d" % (dst, stamp, n)
    shutil.copyfile(dst, keep)
    with open(dst, "rb") as f, open(keep, "rb") as g:
        if f.read() != g.read():
            raise OSError("backup of %s does not match" % dst)
    return keep


def install(p: dict, on: datetime.date, now: datetime.datetime | None = None) -> pair.Pair:
    """Writes what `plan` found. Everything that can refuse is checked first (`check`: nothing
    is written then); the slot files it will overwrite are copied beside them
    (`<file>.prima-<time>`) before the first write; the pair file goes last."""
    app_dir = p["app_dir"]
    seeded = check(p, on)
    stamp = (now or datetime.datetime.now()).strftime("%Y%m%d-%H%M%S")
    kept = [_backup(dst, stamp) for _src, dst, _sha256 in p["files"].values()]
    p["backups"] = [k for k in kept if k]
    store = pair.base_store(pair.WrittenStore(os.path.join(app_dir, "sync")))
    store.save(p["base"])
    for role, (src, dst, _sha256) in p["files"].items():
        shutil.copyfile(src, dst)
    snaps = snapshots.SnapshotStore(os.path.join(app_dir, "snapshots"))
    for role, block in p["blocks"].items():
        snaps.save(role, block, blockmap.current_date(block), p["files"][role][2])
    pair.save_seeded(seeded, os.path.join(app_dir, "coppia.json"))
    return seeded


def main(argv) -> int:
    write = "--scrivi" in argv
    try:
        p = plan()
        check(p, datetime.date.today())              # the dry run refuses what a run would refuse
    except (OSError, ValueError, KeyError) as e:     # FileExistsError is an OSError
        print("Seed rifiutato: %s" % e)
        return 1
    for role, (src, dst, sha) in p["files"].items():
        print("%s: %s -> %s (sha256 %s…)" % (role, src, dst, sha[:8]))
        if os.path.exists(dst):
            print("  il file che c'è ora in %s viene copiato accanto (.prima-<ora>) prima di scrivere" % dst)
    for role, block in p["blocks"].items():
        print("fotografia %s: %s" % (role, blockmap.current_date(block)))
    print("base: %s…" % _sha(p["base"])[:8])
    if not write:
        print("Nessuna scrittura (senza --scrivi).")
        return 0
    try:
        install(p, datetime.date.today())
    except (OSError, ValueError) as e:
        print("Seed rifiutato: %s" % e)
        return 1
    for k in p.get("backups", []):
        print("Copia di sicurezza: %s" % k)
    print("Coppia di prova scritta in %s." % p["app_dir"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
