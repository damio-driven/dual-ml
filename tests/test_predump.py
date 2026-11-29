import datetime, json, os, tempfile, unittest
from unittest import mock
from dualml import blockmap, predump, snapshots

D = datetime.date


class PreDumpStoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.block = bytes(range(256)) * (blockmap.SIZE // 256)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "predump")
        self.store = predump.PreDumpStore(self.root, keep=3)

    def save(self, store=None, club="AS Roma"):
        return (store or self.store).save("master", 0x001F4023, club, self.block, D(2026, 8, 4))

    def names(self):
        return sorted(os.listdir(self.root))

    def test_default_keep_is_ten(self):
        self.assertEqual(predump.KEEP, 10)
        self.assertEqual(predump.PreDumpStore(self.root).keep, 10)

    def test_round_trip(self):
        info = self.save()
        self.assertEqual((info.number, info.role, info.club_token, info.club_name, info.date),
                         (1, "master", 0x001F4023, "AS Roma", D(2026, 8, 4)))
        data, got = self.store.load(1)
        self.assertEqual(data, self.block)
        self.assertEqual(got, info)
        self.assertEqual(self.store.list(), [info])
        self.assertEqual(self.names(), ["000001.bin.z", "000001.json"])
        self.assertLess(os.path.getsize(os.path.join(self.root, "000001.bin.z")), blockmap.SIZE)
        with open(os.path.join(self.root, "000001.json"), encoding="utf-8") as f:
            meta = json.load(f)
        for key in ("number", "club_token", "club_name", "date", "size", "block_sha256",
                    "packed_size"):
            self.assertIn(key, meta)

    def test_load_missing_number_is_none(self):
        self.assertIsNone(self.store.load(1))
        self.save()
        self.assertIsNone(self.store.load(2))

    def test_numbering_continues_after_rotation_and_keeps_last_ones(self):
        for _ in range(5):
            self.save()
        self.assertEqual([i.number for i in self.store.list()], [3, 4, 5])
        self.assertEqual(self.names(), ["000003.bin.z", "000003.json", "000004.bin.z",
                                        "000004.json", "000005.bin.z", "000005.json"])
        self.assertEqual(self.save().number, 6)
        self.assertEqual([i.number for i in self.store.list()], [4, 5, 6])

    def test_numbering_continues_in_a_new_store_object(self):
        self.save()
        self.assertEqual(self.save(predump.PreDumpStore(self.root, keep=3)).number, 2)

    def test_default_keeps_last_ten(self):
        store = predump.PreDumpStore(self.root)
        for _ in range(12):
            store.save("slave", 1, "X", self.block, D(2026, 8, 4))
        self.assertEqual([i.number for i in store.list()], list(range(3, 13)))

    def test_rotation_never_deletes_the_newest(self):
        store = predump.PreDumpStore(self.root, keep=0)
        self.save(store)
        self.assertEqual([i.number for i in store.list()], [1])
        self.save(store)
        self.assertEqual([i.number for i in store.list()], [2])

    def test_rotation_error_does_not_fail_save(self):
        self.save()
        self.save()
        self.save()
        with mock.patch("os.remove", side_effect=OSError("bloccato")):
            info = self.save()
        self.assertEqual(info.number, 4)
        self.assertIn(4, [i.number for i in self.store.list()])

    def test_protected_number_survives_this_rotation(self):
        for _ in range(3):
            self.save()
        info = self.store.save("master", 0x001F4023, "AS Roma", self.block, D(2026, 8, 4),
                               protect=1)
        self.assertEqual(info.number, 4)
        self.assertEqual([i.number for i in self.store.list()], [1, 2, 3, 4])
        self.assertIsNotNone(self.store.load(1))

    def test_protect_skips_only_that_number(self):
        for _ in range(4):
            self.save()                      # [2, 3, 4]
        self.store.save("master", 1, "X", self.block, D(2026, 8, 4), protect=3)
        self.assertEqual([i.number for i in self.store.list()], [3, 4, 5])
        self.store.save("master", 1, "X", self.block, D(2026, 8, 4), protect=2)
        self.assertEqual([i.number for i in self.store.list()], [4, 5, 6])

    def test_next_plain_save_trims_back_to_keep(self):
        for _ in range(3):
            self.save()
        self.store.save("master", 1, "X", self.block, D(2026, 8, 4), protect=1)
        self.save()
        self.assertEqual([i.number for i in self.store.list()], [3, 4, 5])

    def test_protect_none_or_missing_is_a_plain_save(self):
        for _ in range(3):
            self.save()
        self.store.save("master", 1, "X", self.block, D(2026, 8, 4), protect=None)
        self.assertEqual([i.number for i in self.store.list()], [2, 3, 4])
        self.store.save("master", 1, "X", self.block, D(2026, 8, 4), protect=99)
        self.assertEqual([i.number for i in self.store.list()], [3, 4, 5])

    def test_failed_write_deletes_nothing_old(self):
        self.save()
        self.save()
        self.save()
        with mock.patch.object(snapshots, "atomic_write", side_effect=OSError("disco pieno")):
            with self.assertRaises(OSError):
                self.save()
        self.assertEqual([i.number for i in self.store.list()], [1, 2, 3])

    def test_altered_file_loads_as_none(self):
        self.save()
        path = os.path.join(self.root, "000001.bin.z")
        with open(path, "rb") as f:
            raw = bytearray(f.read())
        raw[len(raw) // 2] ^= 0xFF
        with open(path, "wb") as f:
            f.write(raw)
        self.assertIsNone(self.store.load(1))

    def test_truncated_file_loads_as_none(self):
        self.save()
        path = os.path.join(self.root, "000001.bin.z")
        with open(path, "rb") as f:
            raw = f.read()
        with open(path, "wb") as f:
            f.write(raw[:-10])
        self.assertIsNone(self.store.load(1))

    def test_wrong_size_block_raises_value_error_and_writes_nothing(self):
        with self.assertRaises(ValueError):
            self.store.save("master", 1, "X", b"short", D(2026, 8, 4))
        with self.assertRaises(ValueError):
            self.store.save("player", 1, "X", self.block, D(2026, 8, 4))
        self.assertEqual(self.store.list(), [])
        self.assertFalse(os.path.exists(self.root) and os.listdir(self.root))

    def test_uncreatable_folder_raises_oserror_without_tmp(self):
        blocker = os.path.join(self.tmp.name, "file")
        with open(blocker, "w") as f:
            f.write("x")
        store = predump.PreDumpStore(os.path.join(blocker, "predump"))
        with self.assertRaises(OSError):
            self.save(store)
        self.assertEqual(os.listdir(self.tmp.name), ["file"])

    def test_failure_writing_json_leaves_no_file_at_all(self):
        real = snapshots.atomic_write
        calls = []

        def fail_second(path, data):
            calls.append(path)
            if len(calls) == 2:
                raise OSError("disco pieno")
            real(path, data)
        with mock.patch.object(snapshots, "atomic_write", fail_second):
            with self.assertRaises(OSError):
                self.save()
        self.assertEqual(os.listdir(self.root), [])

    def test_failure_writing_bin_leaves_no_tmp(self):
        os.makedirs(self.root)
        with mock.patch("os.replace", side_effect=OSError("disco pieno")):
            with self.assertRaises(OSError):
                self.save()
        self.assertEqual(os.listdir(self.root), [])

    def test_list_skips_broken_json_and_missing_bin(self):
        for _ in range(3):
            self.save()
        with open(os.path.join(self.root, "000002.json"), "w") as f:
            f.write("{not json")
        os.remove(os.path.join(self.root, "000003.bin.z"))
        self.assertEqual([i.number for i in self.store.list()], [1])
        self.assertIsNone(self.store.load(2))
        self.assertIsNone(self.store.load(3))
        # broken entries do not make the next number collide
        self.assertEqual(self.save().number, 4)

    def test_list_and_load_on_missing_folder_do_not_raise(self):
        self.assertEqual(self.store.list(), [])
        self.assertIsNone(self.store.load(1))

    def test_list_skips_json_with_wrong_types_and_other_names(self):
        self.save()
        with open(os.path.join(self.root, "000001.json"), encoding="utf-8") as f:
            meta = json.load(f)
        meta["number"] = 2
        meta["club_token"] = "x"
        with open(os.path.join(self.root, "000002.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f)
        with open(os.path.join(self.root, "note.json"), "w") as f:
            f.write("[]")
        self.assertEqual([i.number for i in self.store.list()], [1])

    def test_json_number_must_match_file_name(self):
        self.save()
        for ext in (".json", ".bin.z"):
            os.replace(os.path.join(self.root, "000001" + ext),
                       os.path.join(self.root, "000007" + ext))
        self.assertEqual(self.store.list(), [])
        self.assertIsNone(self.store.load(7))


if __name__ == "__main__":
    unittest.main()
