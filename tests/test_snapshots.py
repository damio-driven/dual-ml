import datetime, os, tempfile, unittest
from dualml import blockmap, snapshots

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
