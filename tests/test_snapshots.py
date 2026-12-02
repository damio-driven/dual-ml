import datetime, json, os, random, tempfile, unittest
from dualml import blockmap, snapshots
from dualml.sync import layout as L

D = datetime.date

class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = snapshots.SnapshotStore(os.path.join(self.tmp.name, "snapshots"))
        self.block = bytes(range(256)) * (blockmap.SIZE // 256)

    def test_round_trip(self):
        info = self.store.save("master", self.block, D(2026, 8, 4), "a" * 64)
        data, got = self.store.load("master")
        self.assertEqual(data, self.block)
        self.assertEqual(got, info)
        self.assertEqual((got.role, got.date, got.save_sha256), ("master", D(2026, 8, 4), "a" * 64))
        self.assertEqual(self.store.info("master"), info)
        self.assertIsNone(self.store.load("slave"))
        self.assertLess(os.path.getsize(os.path.join(self.store.root, "master.bin.z")), blockmap.SIZE)

    def test_overwrite_keeps_latest_and_no_temp_files(self):
        self.store.save("master", self.block, D(2026, 8, 4), "a" * 64)
        self.store.save("master", self.block, D(2026, 8, 7), "b" * 64)
        self.assertEqual(self.store.info("master").date, D(2026, 8, 7))
        self.assertEqual(sorted(os.listdir(self.store.root)), ["master.bin.z", "master.json"])

    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            self.store.save("master", b"short", D(2026, 8, 4), "a" * 64)
        with self.assertRaises(ValueError):
            self.store.save("boh", self.block, D(2026, 8, 4), "a" * 64)

    def test_corrupt_data_gives_none(self):
        self.store.save("master", self.block, D(2026, 8, 4), "a" * 64)
        with open(os.path.join(self.store.root, "master.bin.z"), "r+b") as f:
            f.seek(100); f.write(b"\x00\x00\x00\x00")
        self.assertIsNone(self.store.load("master"))
        with open(os.path.join(self.store.root, "master.json"), "w") as f:
            f.write("{")
        self.assertIsNone(self.store.info("master"))

    def _assert_no_load(self, result):
        # avoid assertIsNone: its failure message would dump the whole block
        if result is not None:
            self.fail("expected None from load, got a result")

    def _json_path(self):
        return os.path.join(self.store.root, "master.json")

    def _read_json(self):
        with open(self._json_path(), "r", encoding="utf-8") as f:
            return json.load(f)

    def _write_json(self, obj):
        with open(self._json_path(), "w", encoding="utf-8") as f:
            json.dump(obj, f)

    def test_json_missing_any_key_gives_none(self):
        self.store.save("master", self.block, D(2026, 8, 4), "a" * 64)
        valid = self._read_json()
        for key in ("role", "date", "save_sha256", "taken", "size",
                    "block_sha256", "packed_size"):
            with self.subTest(key=key):
                meta = dict(valid)
                del meta[key]
                self._write_json(meta)
                self._assert_no_load(self.store.load("master"))
                self.assertIsNone(self.store.info("master"))

    def test_json_wrong_types_gives_none(self):
        self.store.save("master", self.block, D(2026, 8, 4), "a" * 64)
        valid = self._read_json()
        cases = {
            "size as string": dict(valid, size=str(blockmap.SIZE)),
            "packed_size as bool": dict(valid, packed_size=True),
            "date as text": dict(valid, date="ieri"),
            "json is a list": [],
        }
        for name, meta in cases.items():
            with self.subTest(name):
                self._write_json(meta)
                self._assert_no_load(self.store.load("master"))
                self.assertIsNone(self.store.info("master"))

    def test_role_mismatch_gives_none(self):
        self.store.save("master", self.block, D(2026, 8, 4), "a" * 64)
        for ext in (".bin.z", ".json"):
            with open(os.path.join(self.store.root, "master" + ext), "rb") as f:
                data = f.read()
            with open(os.path.join(self.store.root, "slave" + ext), "wb") as f:
                f.write(data)
        self._assert_no_load(self.store.load("slave"))
        self.assertIsNone(self.store.info("slave"))

    def test_truncated_data_gives_none(self):
        self.store.save("master", self.block, D(2026, 8, 4), "a" * 64)
        path = os.path.join(self.store.root, "master.bin.z")
        with open(path, "rb") as f:
            data = f.read()
        with open(path, "wb") as f:
            f.write(data[:-10])
        self.assertIsNone(self.store.info("master"))
        self._assert_no_load(self.store.load("master"))

    def test_new_data_with_old_json_gives_none(self):
        self.store.save("master", self.block, D(2026, 8, 4), "a" * 64)
        with open(self._json_path(), "rb") as f:
            old_json = f.read()
        other = random.Random(1).randbytes(blockmap.SIZE)
        self.store.save("master", other, D(2026, 8, 7), "b" * 64)
        with open(self._json_path(), "wb") as f:
            f.write(old_json)
        self.assertIsNone(self.store.info("master"))
        self._assert_no_load(self.store.load("master"))

    def test_leftover_temp_removed_on_save(self):
        os.makedirs(self.store.root)
        leftover = os.path.join(self.store.root, ".snap-leftover.tmp")
        with open(leftover, "wb") as f:
            f.write(b"junk")
        self.store.save("master", self.block, D(2026, 8, 4), "a" * 64)
        self.assertEqual(sorted(os.listdir(self.store.root)), ["master.bin.z", "master.json"])


class RegionPhotographTest(unittest.TestCase):
    """The outside region's photograph, next to the block's: <role>_tabelle.bin.z / .json."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = snapshots.SnapshotStore(os.path.join(self.tmp.name, "snapshots"))
        self.region = random.Random(3).randbytes(0x1000) * (L.REGION_SIZE // 0x1000)
        self.block = bytes(range(256)) * (blockmap.SIZE // 256)

    def test_region_photograph_round_trip(self):
        self.assertIsNone(self.store.region_info("master"))
        self.assertIsNone(self.store.load_region("master"))
        self.store.save("master", self.block, D(2026, 8, 4), "a" * 64)
        info = self.store.save_region("master", self.region, D(2026, 8, 4), "a" * 64)
        data, got = self.store.load_region("master")
        self.assertEqual(data, self.region)
        self.assertEqual(got, info)
        self.assertEqual((got.role, got.date, got.save_sha256), ("master", D(2026, 8, 4), "a" * 64))
        self.assertEqual(self.store.region_info("master"), info)
        self.assertIsNone(self.store.load_region("slave"))
        self.assertEqual(sorted(os.listdir(self.store.root)),
                         ["master.bin.z", "master.json", "master_tabelle.bin.z", "master_tabelle.json"])
        self.assertEqual(self.store.load("master")[0], self.block)       # the block's untouched
        with open(os.path.join(self.store.root, "master_tabelle.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["size"], L.REGION_SIZE)

    def test_region_photograph_wrong_size_raises(self):
        for bad in (self.region[:-1], self.region + b"\0", self.block, b""):
            with self.assertRaises(ValueError):
                self.store.save_region("master", bad, D(2026, 8, 4), "a" * 64)
        with self.assertRaises(ValueError):
            self.store.save_region("boh", self.region, D(2026, 8, 4), "a" * 64)
        self.assertFalse(os.path.exists(os.path.join(self.store.root, "master_tabelle.json")))

    def test_block_and_region_files_are_not_mixed_up(self):
        self.store.save_region("master", self.region, D(2026, 8, 4), "a" * 64)
        self.assertIsNone(self.store.info("master"))
        self.assertIsNone(self.store.load("master"))
        root = self.store.root
        for ext in (".bin.z", ".json"):                    # a region under the block's names
            os.replace(os.path.join(root, "master_tabelle" + ext), os.path.join(root, "master" + ext))
        self.assertIsNone(self.store.info("master"))
        self.assertIsNone(self.store.load("master"))
        self.store.save("master", self.block, D(2026, 8, 4), "a" * 64)
        for ext in (".bin.z", ".json"):                    # a block under the region's names
            os.replace(os.path.join(root, "master" + ext), os.path.join(root, "master_tabelle" + ext))
        self.assertIsNone(self.store.region_info("master"))
        self.assertIsNone(self.store.load_region("master"))

    def test_corrupt_region_gives_none(self):
        self.store.save_region("slave", self.region, D(2026, 8, 4), "a" * 64)
        with open(os.path.join(self.store.root, "slave_tabelle.bin.z"), "r+b") as f:
            f.seek(100); f.write(b"\x00\x00\x00\x00")
        self.assertIsNone(self.store.load_region("slave"))
