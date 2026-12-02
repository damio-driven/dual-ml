import dataclasses
import datetime
import json
import os
import tempfile
import unittest
from unittest import mock

from dualml import blockmap, pair


def _full():
    return pair.Pair(
        a=3, b=7, born=True, born_on=datetime.date(2027, 3, 4), birth_stage="slave_done",
        b_digest="ab" * 32,
        pending=pair.Pending(role="slave", recipe="return", written_sha256="cd" * 32,
                             dump=12, version=5, b_digest="ef" * 32),
        blocked="reload_differs", blocked_detail="detail", base_sha256="12" * 32)


class PairFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "coppia.json")

    def test_round_trip_all_fields(self):
        p = _full()
        pair.save(p, self.path)
        self.assertEqual(pair.load(self.path), p)
        q = pair.Pair(pending=pair.Pending("master", "birth", "00", 1, None, None))
        pair.save(q, self.path)
        self.assertEqual(pair.load(self.path), q)

    def test_missing_file_gives_empty_pair(self):
        self.assertEqual(pair.load(self.path), pair.Pair())

    def test_malformed_file_is_renamed_rotto(self):
        good = {"a": 1, "b": 2, "born": True, "born_on": "2027-03-04",
                "birth_stage": "slave_done", "b_digest": "x",
                "pending": {"role": "master", "recipe": "r", "written_sha256": "s",
                            "dump": 1, "version": None, "b_digest": None},
                "blocked": "write_failed", "blocked_detail": "d"}
        bad = {"a": "1", "b": 1.5, "born": 1, "born_on": 5, "birth_stage": "other",
               "b_digest": 3, "pending": "x", "blocked": 1, "blocked_detail": None}
        cases = [(k, v) for k, v in bad.items()]
        cases += [("pending", dict(good["pending"], dump="1")),
                  ("pending", dict(good["pending"], role=1)),
                  ("pending", {k: v for k, v in good["pending"].items() if k != "recipe"}),
                  ("born_on", "not a date"), ("a", True)]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                with open(self.path, "w", encoding="utf-8") as f:
                    json.dump(dict(good, **{key: value}), f)
                self.assertEqual(pair.load(self.path), pair.Pair())
                self.assertFalse(os.path.exists(self.path))
                self.assertTrue(os.path.exists(self.path + ".rotto"))
                os.remove(self.path + ".rotto")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("[1, 2]")
        self.assertEqual(pair.load(self.path), pair.Pair())
        self.assertTrue(os.path.exists(self.path + ".rotto"))

    def test_load_checked_tells_a_broken_file(self):
        # M6: the caller learns that the file was set aside
        self.assertEqual(pair.load_checked(self.path), (pair.Pair(), False))     # missing
        p = _full()
        pair.save(p, self.path)
        self.assertEqual(pair.load_checked(self.path), (p, False))
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{rotto")
        self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))
        self.assertTrue(os.path.exists(self.path + ".rotto"))
        self.assertEqual(pair.load_checked(self.path), (pair.Pair(), False))     # set aside once

    def test_old_pair_file_drops_the_digest(self):
        # no `digest_unit`: written before 2851dc3, the digests are stale by construction
        p = _full()
        pair.save(p, self.path)
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        del raw["digest_unit"]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        loaded, broken, reset = pair.load_full(self.path)
        self.assertEqual((broken, reset), (False, True))
        self.assertIsNone(loaded.b_digest)
        self.assertIsNone(loaded.pending.b_digest)
        self.assertEqual(dataclasses.replace(loaded, b_digest=p.b_digest, pending=p.pending), p)
        pair.save(loaded, self.path)
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["digest_unit"], 2)
        self.assertEqual(pair.load_full(self.path), (loaded, False, False))
        self.assertEqual((pair.DIGEST_UNIT, loaded.digest_unit), (2, 2))

    def test_old_pair_file_without_a_digest_resets_nothing(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"a": 1, "b": 2, "born": True}, f)
        self.assertEqual(pair.load_full(self.path)[1:], (False, False))

    def test_file_of_a_newer_version_with_unknown_keys_loads(self):
        p = _full()
        pair.save(p, self.path)
        with open(self.path, encoding="utf-8") as f:
            d = json.load(f)
        d["future"] = {"x": 1}
        d["pending"]["extra"] = 1
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(d, f)
        self.assertEqual(pair.load(self.path), p)

    def test_after_restore_keeps_birth_drops_pending_block_and_digest(self):
        r = pair.after_restore(_full())
        self.assertEqual(r, pair.Pair(a=3, b=7, born=True, born_on=datetime.date(2027, 3, 4),
                                      birth_stage="slave_done"))

    def test_base_sha256_round_trip_and_old_files(self):
        p = pair.Pair(a=3, b=7, born=True, base_sha256="9a" * 32)
        pair.save(p, self.path)
        self.assertEqual(pair.load(self.path), p)
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(raw["base_sha256"], "9a" * 32)
        del raw["base_sha256"]                    # a pair born before the base existed
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        self.assertIsNone(pair.load(self.path).base_sha256)
        raw["base_sha256"] = 5
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))

    def test_born_version_round_trip_and_old_files(self):
        p = pair.Pair(a=3, b=7, birth_stage="slave_done", born_version=41)
        pair.save(p, self.path)
        self.assertEqual(pair.load(self.path), p)
        with open(self.path, encoding="utf-8") as f:
            d = json.load(f)
        del d["born_version"]                         # a file of before this field
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(d, f)
        self.assertEqual(pair.load(self.path), dataclasses.replace(p, born_version=None))
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(dict(d, born_version="41"), f)
        self.assertEqual(pair.load(self.path), pair.Pair())  # a bad type: .rotto

    def test_after_restore_of_a_pair_not_born_forgets_its_birth_stage(self):
        half = pair.Pair(a=3, b=7, birth_stage="slave_done", born_version=41,
                         pending=pair.Pending("master", "birth_master", "00", 2, 42, None))
        self.assertEqual(pair.after_restore(half), pair.Pair(a=3, b=7, born_version=41))
        self.assertEqual(pair.after_restore(half, 50), pair.Pair(a=3, b=7, born_version=41))

    def test_after_restore_to_the_copy_before_the_birth_forgets_the_pair(self):
        born = dataclasses.replace(_full(), born_version=41)
        for version in (41, 40, 1):
            with self.subTest(version=version):
                self.assertEqual(pair.after_restore(born, version), pair.Pair())
        kept = pair.Pair(a=3, b=7, born=True, born_on=datetime.date(2027, 3, 4),
                         birth_stage="slave_done", born_version=41)
        self.assertEqual(pair.after_restore(born, 42), kept)
        # a number unknown on either side: as before
        self.assertEqual(pair.after_restore(born), kept)
        self.assertEqual(pair.after_restore(_full(), 1), pair.after_restore(_full()))

    def test_forget_gives_empty_pair(self):
        self.assertEqual(pair.forget(_full()), pair.Pair())


class WrittenStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = pair.WrittenStore(self.tmp.name)

    def test_written_store_round_trip(self):
        block = bytes(range(256)) * (blockmap.SIZE // 256) + bytes(blockmap.SIZE % 256)
        sha = self.store.save(block)
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "scritto.bin.z")))
        self.assertEqual(self.store.load(sha), block)
        other = b"\x01" * blockmap.SIZE
        sha2 = self.store.save(other)
        self.assertEqual(self.store.load(sha2), other)
        self.assertIsNone(self.store.load(sha))
        self.store.clear()
        self.assertIsNone(self.store.load(sha2))
        self.store.clear()

    def test_base_store_is_a_named_file_next_to_the_written_block(self):
        base = pair.base_store(self.store)
        self.assertEqual((base.root, base.name), (self.tmp.name, "base.bin.z"))
        sha = base.save(b"" * blockmap.SIZE)
        written = self.store.save(b"" * blockmap.SIZE)
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["base.bin.z", "scritto.bin.z"])
        self.assertEqual(base.load(sha), b"" * blockmap.SIZE)
        self.store.clear()                        # clearing the written block keeps the base
        self.assertIsNone(self.store.load(written))
        self.assertEqual(base.load(sha), b"" * blockmap.SIZE)
        self.assertIsNone(pair.base_store(object()))     # a store with no folder: no base

    def test_written_store_wrong_hash_is_none(self):
        self.store.save(b"\x02" * blockmap.SIZE)
        self.assertIsNone(self.store.load("0" * 64))
        self.assertIsNone(pair.WrittenStore(os.path.join(self.tmp.name, "none")).load("0" * 64))

    def test_written_store_no_temp_left_after_a_failed_write(self):
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                self.store.save(b"\x03" * blockmap.SIZE)
        self.assertEqual(os.listdir(self.tmp.name), [])


if __name__ == "__main__":
    unittest.main()
