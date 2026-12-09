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

Without `--scrivi` nothing is written: the script says what it would install. With it, it
refuses when `coppia.json` (or a `coppia.json.rotto*`) is already in DualML's folder
(`pair.save_seeded`), and never touches any slot other than the two test slots of the
settings. It is a declared seed script for a test session; `seedpair.py` is unchanged.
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


def install(p: dict, on: datetime.date) -> pair.Pair:
    """Writes what `plan` found; refuses (FileExistsError) over an existing pair file."""
    app_dir, cfg = p["app_dir"], p["cfg"]
    store = pair.base_store(pair.WrittenStore(os.path.join(app_dir, "sync")))
    base_sha = store.save(p["base"])
    seeded = pair.seeded_prova_pair(cfg, app_dir, SEED, on, a=ROMA, b=CAGLIARI, born=True,
                                    born_on=BORN_ON, base_sha256=base_sha, b_digest=None)
    pair.save_seeded(seeded, os.path.join(app_dir, "coppia.json"))
    for role, (src, dst, _sha256) in p["files"].items():
        shutil.copyfile(src, dst)
    snaps = snapshots.SnapshotStore(os.path.join(app_dir, "snapshots"))
    for role, block in p["blocks"].items():
        snaps.save(role, block, blockmap.current_date(block), p["files"][role][2])
    return seeded


def main(argv) -> int:
    write = "--scrivi" in argv
    try:
        p = plan()
    except (OSError, ValueError, KeyError) as e:
        print("Seed rifiutato: %s" % e)
        return 1
    for role, (src, dst, sha) in p["files"].items():
        print("%s: %s -> %s (sha256 %s…)" % (role, src, dst, sha[:8]))
    for role, block in p["blocks"].items():
        print("fotografia %s: %s" % (role, blockmap.current_date(block)))
    print("base: %s…" % _sha(p["base"])[:8])
    if not write:
        print("Nessuna scrittura (senza --scrivi).")
        return 0
    install(p, datetime.date.today())
    print("Coppia di prova scritta in %s." % p["app_dir"])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
