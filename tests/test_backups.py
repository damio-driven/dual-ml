import os, tempfile, unittest
from unittest import mock
from dualml import backups

class BackupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.save = os.path.join(self.tmp.name, "save"); os.mkdir(self.save)
        self.root = os.path.join(self.tmp.name, "backups")
        self.write(1, b"roma-1"); self.write(2, b"fros-1")
        self.store = backups.BackupStore(self.root, self.save, (1, 2))

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, slot, data):
        with open(os.path.join(self.save, backups.slot_filename(slot)), "wb") as f:
            f.write(data)

    def read(self, slot):
        with open(os.path.join(self.save, backups.slot_filename(slot)), "rb") as f:
            return f.read()

    def test_slot_filename(self):
        self.assertEqual(backups.slot_filename(1), "ML00000000")
        self.assertEqual(backups.slot_filename(3), "ML00000002")
        with self.assertRaises(ValueError):
            backups.slot_filename(0)

    def test_slot_filename_is_hexadecimal_like_the_game(self):
        # the game's save folder holds ML00000000 ... ML00000009, ML0000000A ... ML0000000F,
        # ML00000010 ... ML00000013 for slots 1 to 20
        for slot, name in ((1, "ML00000000"), (10, "ML00000009"), (11, "ML0000000A"),
                           (16, "ML0000000F"), (17, "ML00000010"), (20, "ML00000013")):
            self.assertEqual(backups.slot_filename(slot), name)

    def test_slot_of_filename_round_trips(self):
        for slot in range(1, 21):
            self.assertEqual(backups.slot_of_filename(backups.slot_filename(slot)), slot)

    def test_create_and_list(self):
        v = self.store.create("manuale")
        self.assertEqual((v.number, v.reason), (1, "manuale"))
        self.assertEqual(set(v.files), {"ML00000000", "ML00000001"})
        self.assertEqual([x.number for x in self.store.list()], [1])

    def test_unchanged_files_make_no_version(self):
        self.store.create("a")
        self.assertIsNone(self.store.create("b"))
        self.assertEqual(len(self.store.list()), 1)

    def test_rotation_keeps_ten(self):
        for i in range(13):
            self.write(1, b"roma-%d" % (i + 2))
            self.store.create("auto")
        nums = [v.number for v in self.store.list()]
        self.assertEqual(nums, list(range(13, 3, -1)))
        self.assertEqual(len(os.listdir(self.root)), 10)

    def _sha1(self):
        import hashlib
        return hashlib.sha256(b"roma-1").hexdigest()

    def test_pinned_hash_survives_rotation(self):
        self.store.create("auto")
        self.store.keep = {"ML00000000": self._sha1()}
        for i in range(12):
            self.write(1, b"roma-x%d" % i)
            self.store.create("auto")
        self.assertEqual(self.store.find_version("ML00000000", self._sha1()), 1)
        self.assertEqual(len(self.store.list()), 11)

    def test_without_pin_old_version_is_rotated_away(self):
        self.store.create("auto")
        for i in range(12):
            self.write(1, b"roma-x%d" % i)
            self.store.create("auto")
        self.assertIsNone(self.store.find_version("ML00000000", self._sha1()))
        self.assertEqual(len(self.store.list()), 10)

    def test_pin_with_unknown_hash_changes_nothing(self):
        self.store.create("auto")
        self.store.keep = {"ML00000000": "f" * 64}
        for i in range(12):
            self.write(1, b"roma-x%d" % i)
            self.store.create("auto")
        self.assertEqual(len(self.store.list()), 10)

    def test_pin_keeps_newest_of_equal_versions(self):
        self.store.create("auto")
        self.write(1, b"roma-y"); self.store.create("auto")
        self.write(1, b"roma-1"); self.store.create("auto")     # same content as v1
        self.store.keep = {"ML00000000": self._sha1()}
        for i in range(12):
            self.write(1, b"roma-x%d" % i)
            self.store.create("auto")
        self.assertEqual(self.store.find_version("ML00000000", self._sha1()), 3)

    def test_missing_file_is_recorded(self):
        os.remove(os.path.join(self.save, "ML00000001"))
        v = self.store.create("manuale")
        self.assertEqual(v.files, ("ML00000000",))
        self.assertEqual(v.missing, ("ML00000001",))

    def test_both_missing(self):
        os.remove(os.path.join(self.save, "ML00000000"))
        os.remove(os.path.join(self.save, "ML00000001"))
        self.assertIsNone(self.store.create("manuale"))

    def test_restore(self):
        self.store.create("a")
        self.write(1, b"roma-2"); self.write(2, b"fros-2")
        self.store.restore(1, game_running=False)
        self.assertEqual((self.read(1), self.read(2)), (b"roma-1", b"fros-1"))
        latest = self.store.list()[0]
        self.assertEqual(latest.reason, "prima del ripristino")
        with open(os.path.join(latest.path, "ML00000000"), "rb") as f:
            self.assertEqual(f.read(), b"roma-2")

    def test_pair_above_slot_ten_touches_only_its_own_files(self):
        # slots 11 and 12 are ML0000000A / ML0000000B; ML00000010 / ML00000011 (the decimal
        # names) are really game slots 17 and 18 and must never be copied or replaced
        def put(name, data):
            with open(os.path.join(self.save, name), "wb") as f:
                f.write(data)

        def get(name):
            with open(os.path.join(self.save, name), "rb") as f:
                return f.read()

        put("ML0000000A", b"slot-11-a"); put("ML0000000B", b"slot-12-a")
        put("ML00000010", b"slot-17"); put("ML00000011", b"slot-18")
        store = backups.BackupStore(self.root, self.save, (11, 12))
        v = store.create("a")
        self.assertEqual(set(v.files), {"ML0000000A", "ML0000000B"})
        self.assertEqual(set(os.listdir(v.path)) - {"meta.json"}, {"ML0000000A", "ML0000000B"})
        put("ML0000000A", b"slot-11-b"); put("ML0000000B", b"slot-12-b")
        store.restore(v.number, game_running=False)
        self.assertEqual((get("ML0000000A"), get("ML0000000B")), (b"slot-11-a", b"slot-12-a"))
        self.assertEqual((get("ML00000010"), get("ML00000011")), (b"slot-17", b"slot-18"))
        safety = store.list()[0]
        self.assertEqual(set(safety.files), {"ML0000000A", "ML0000000B"})

    def test_restore_refused_while_game_runs(self):
        self.store.create("a")
        self.write(1, b"roma-2")
        with self.assertRaises(backups.RestoreRefused):
            self.store.restore(1, game_running=True)
        self.assertEqual(self.read(1), b"roma-2")

    def test_restore_unknown_version(self):
        with self.assertRaises(KeyError):
            self.store.restore(99, game_running=False)

    def test_numbers_survive_reopen_and_stale_tmp_is_removed(self):
        self.store.create("a")
        os.mkdir(os.path.join(self.root, ".tmp-000002"))
        store2 = backups.BackupStore(self.root, self.save, (1, 2))
        self.assertFalse(os.path.exists(os.path.join(self.root, ".tmp-000002")))
        self.write(1, b"roma-9")
        self.assertEqual(store2.create("b").number, 2)

    def test_restore_oldest_of_keep_versions(self):
        self.store.create("auto")
        for i in range(backups.KEEP - 1):
            self.write(1, b"roma-%d" % (i + 2))
            self.store.create("auto")
        self.assertEqual([v.number for v in self.store.list()], list(range(backups.KEEP, 0, -1)))
        self.write(1, b"roma-changed")
        v = self.store.restore(1, game_running=False)
        self.assertEqual(v.number, 1)
        self.assertEqual((self.read(1), self.read(2)), (b"roma-1", b"fros-1"))
        self.assertIn(1, [x.number for x in self.store.list()])

    def test_restore_failure_midway_rolls_back(self):
        self.store.create("a")
        self.write(1, b"roma-2"); self.write(2, b"fros-2")
        real = os.replace
        def flaky(src, dst):
            if ".dualml-restore-ML00000001" in src:
                raise PermissionError("locked")
            return real(src, dst)
        with mock.patch.object(backups.os, "replace", flaky),              mock.patch.object(backups.time, "sleep"):
            with self.assertRaises(backups.RestoreFailed):
                self.store.restore(1, game_running=False)
        self.assertEqual((self.read(1), self.read(2)), (b"roma-2", b"fros-2"))
        self.assertEqual([n for n in os.listdir(self.save) if n.startswith(".dualml")], [])

    def test_restore_staged_copy_hash_mismatch_touches_nothing(self):
        self.store.create("a")
        self.write(1, b"roma-2"); self.write(2, b"fros-2")
        real = backups._copy_hashing
        def bad_stage(src, dst):
            h = real(src, dst)
            return "0" * 64 if ".dualml-restore-" in dst else h
        with mock.patch.object(backups, "_copy_hashing", bad_stage):
            with self.assertRaises(ValueError):
                self.store.restore(1, game_running=False)
        self.assertEqual((self.read(1), self.read(2)), (b"roma-2", b"fros-2"))
        self.assertEqual([n for n in os.listdir(self.save) if n.startswith(".dualml")], [])

    def test_restore_failure_carries_facts(self):
        self.store.create("a")
        self.write(1, b"roma-2"); self.write(2, b"fros-2")
        real = os.replace
        def flaky(src, dst):
            if ".dualml-restore-ML00000001" in src:
                raise PermissionError("locked")
            return real(src, dst)
        with mock.patch.object(backups.os, "replace", flaky),              mock.patch.object(backups.time, "sleep"):
            with self.assertRaises(backups.RestoreFailed) as cm:
                self.store.restore(1, game_running=False)
        e = cm.exception
        self.assertEqual((e.version, e.safety_version, e.rolled_back), (1, 2, True))
        self.assertIn("rimessi a posto", str(e))
        self.assertIn("versione 2", str(e))

    def test_restore_forward_replace_retries_transient_lock(self):
        self.store.create("a")
        self.write(1, b"roma-2"); self.write(2, b"fros-2")
        real = os.replace
        hits = []
        def flaky(src, dst):
            if ".dualml-restore-ML00000001" in src and not hits:
                hits.append(1)
                raise PermissionError("locked")
            return real(src, dst)
        with mock.patch.object(backups.os, "replace", flaky),              mock.patch.object(backups.time, "sleep"):
            self.store.restore(1, game_running=False)
        self.assertEqual(hits, [1])
        self.assertEqual((self.read(1), self.read(2)), (b"roma-1", b"fros-1"))
        self.assertEqual([n for n in os.listdir(self.save) if n.startswith(".dualml")], [])

    def test_restore_failure_without_safety_and_rollback_failed(self):
        self.store.create("a")   # files identical to version 1: no safety copy
        real = os.replace
        def flaky(src, dst):
            if ".dualml-restore-ML00000001" in src:
                raise PermissionError("locked")
            if ".dualml-undo-" in src:
                raise PermissionError("undo locked")
            return real(src, dst)
        self.write(1, b"roma-2")  # differs -> safety copy exists; revert it
        self.write(1, b"roma-1")
        with mock.patch.object(backups.os, "replace", flaky), \
             mock.patch.object(backups.time, "sleep"):
            with self.assertRaises(backups.RestoreFailed) as cm:
                self.store.restore(1, game_running=False)
        e = cm.exception
        self.assertEqual((e.version, e.safety_version, e.rolled_back), (1, None, False))
        self.assertIn("incoerenti", str(e))
        self.assertIn("Nessuna copia", str(e))

    def test_restore_success_records_safety_version(self):
        self.store.create("a")
        self.store.restore(1, game_running=False)
        self.assertIsNone(self.store.last_safety_version)
        self.write(1, b"roma-2")
        self.store.restore(1, game_running=False)
        self.assertEqual(self.store.last_safety_version, 2)

    def test_staging_oserror_touches_nothing(self):
        self.store.create("a")
        self.write(1, b"roma-2"); self.write(2, b"fros-2")
        real = backups._copy_hashing
        def failing(src, dst):
            if ".dualml-restore-" in dst:
                raise OSError("disk full")
            return real(src, dst)
        with mock.patch.object(backups, "_copy_hashing", failing):
            with self.assertRaises(backups.RestoreNotStarted) as cm:
                self.store.restore(1, game_running=False)
        self.assertIsInstance(cm.exception, OSError)
        self.assertIn("non sono stati toccati", str(cm.exception))
        self.assertEqual((self.read(1), self.read(2)), (b"roma-2", b"fros-2"))
        self.assertEqual([n for n in os.listdir(self.save) if n.startswith(".dualml")], [])

    def test_stale_temp_files_removed_at_restore(self):
        self.store.create("a")
        stale = [".dualml-restore-ML00000000", ".dualml-undo-ML00000001"]
        keep = [".dualml-other", "notes.txt", "ML00000009"]
        for n in stale + keep:
            with open(os.path.join(self.save, n), "wb") as f:
                f.write(b"x")
        with self.assertRaises(backups.RestoreRefused):
            self.store.restore(1, game_running=True)
        self.assertTrue(all(os.path.exists(os.path.join(self.save, n)) for n in stale))
        self.store.restore(1, game_running=False)
        self.assertFalse(any(os.path.exists(os.path.join(self.save, n)) for n in stale))
        self.assertTrue(all(os.path.exists(os.path.join(self.save, n)) for n in keep))

    def test_broken_meta_is_not_listed_nor_counted_nor_deleted(self):
        self.store.create("a")
        broken = os.path.join(self.root, "000002")
        os.mkdir(broken)                      # no meta.json
        bad = os.path.join(self.root, "000003")
        os.mkdir(bad)
        with open(os.path.join(bad, "meta.json"), "w") as f:
            f.write("{not json")
        self.assertEqual([v.number for v in self.store.list()], [1])
        with self.assertRaises(KeyError):
            self.store.restore(2, game_running=False)
        for i in range(backups.KEEP):
            self.write(1, b"roma-%d" % (i + 10))
            self.store.create("auto")
        nums = [v.number for v in self.store.list()]
        self.assertEqual(len(nums), backups.KEEP)       # broken ones did not count
        self.assertEqual(nums[0], 4 + backups.KEEP - 1)  # numbering skipped broken folders
        self.assertTrue(os.path.isdir(broken) and os.path.isdir(bad))

    def test_restore_version_with_missing_file(self):
        os.remove(os.path.join(self.save, "ML00000001"))
        v = self.store.create("a")
        self.assertEqual(v.missing, ("ML00000001",))
        self.write(1, b"roma-2"); self.write(2, b"fros-2")
        self.store.restore(1, game_running=False)
        self.assertEqual((self.read(1), self.read(2)), (b"roma-1", b"fros-2"))

    def test_restore_corrupted_version_raises_value_error(self):
        v = self.store.create("a")
        self.write(1, b"roma-2")
        with open(os.path.join(v.path, "ML00000000"), "wb") as f:
            f.write(b"tampered")
        with self.assertRaises(ValueError):
            self.store.restore(1, game_running=False)
        self.assertEqual(self.read(1), b"roma-2")
        self.assertEqual(len(self.store.list()), 1)   # no safety copy either

    def test_truncated_backup_does_not_block_new_copy(self):
        v = self.store.create("a")
        with open(os.path.join(v.path, "ML00000000"), "wb") as f:
            f.write(b"ro")                    # truncated, meta hashes unchanged
        v2 = self.store.create("b")
        self.assertIsNotNone(v2)
        with open(os.path.join(v2.path, "ML00000000"), "rb") as f:
            self.assertEqual(f.read(), b"roma-1")

    def test_discard_reports_failure(self):
        self.store.create("a")
        with mock.patch.object(backups.shutil, "rmtree", side_effect=PermissionError("locked")):
            self.assertFalse(self.store.discard(1))
        self.assertEqual([v.number for v in self.store.list()], [1])
        self.assertTrue(self.store.discard(1))
        self.assertTrue(self.store.discard(1))   # already gone: True

    def test_discard_removes_version(self):
        self.store.create("a")
        self.write(1, b"roma-2")
        self.store.create("b")
        self.store.discard(2)
        self.assertEqual([v.number for v in self.store.list()], [1])
        self.store.discard(2)  # already gone: no error
        self.assertEqual([v.number for v in self.store.list()], [1])

    def test_hashes_and_find_version(self):
        self.write(1, b"roma-1"); self.write(2, b"fros-1")
        v1 = self.store.create("a")
        self.write(1, b"roma-2")
        v2 = self.store.create("b")
        h1 = self.store.hashes(v1.number)
        self.assertEqual(set(h1), {"ML00000000", "ML00000001"})
        self.assertEqual(self.store.find_version("ML00000001", h1["ML00000001"]), v2.number)  # la più recente
        self.assertEqual(self.store.find_version("ML00000000", h1["ML00000000"]), v1.number)
        self.assertIsNone(self.store.find_version("ML00000000", "0" * 64))
        self.assertIsNone(self.store.hashes(99))

    def test_find_version_skips_incomplete(self):
        self.write(1, b"roma-1"); self.write(2, b"fros-1")
        v1 = self.store.create("a")
        h = self.store.hashes(v1.number)["ML00000000"]
        self.store.mark_incomplete(v1.number)
        self.assertIsNone(self.store.find_version("ML00000000", h))

    def test_restore_only_one_file(self):
        self.write(1, b"roma-1"); self.write(2, b"fros-1")
        v1 = self.store.create("a")
        self.write(1, b"roma-2"); self.write(2, b"ROMA-IN-WRONG-SLOT")
        self.store.restore(v1.number, game_running=False, only=("ML00000001",))
        self.assertEqual(self.read(1), b"roma-2")      # non toccato
        self.assertEqual(self.read(2), b"fros-1")      # recuperato
        safety = self.store.last_safety_version
        self.assertEqual(set(self.store.hashes(safety)), {"ML00000000", "ML00000001"})

    def test_restore_only_unknown_name_refused_before_any_write(self):
        self.write(1, b"roma-1"); self.write(2, b"fros-1")
        v1 = self.store.create("a")
        self.write(2, b"x")
        before = len(self.store.list())
        with self.assertRaises(ValueError):
            self.store.restore(v1.number, game_running=False, only=("ML00000009",))
        self.assertEqual(self.read(2), b"x")
        self.assertEqual(len(self.store.list()), before)


class RetryRenameTest(unittest.TestCase):
    def test_retries_then_succeeds(self):
        calls, sleeps = [], []
        def rename(a, b):
            calls.append((a, b))
            if len(calls) <= 3:
                raise PermissionError("busy")
        backups._retry_rename("x", "y", rename=rename, sleep=sleeps.append)
        self.assertEqual(len(calls), 4)
        self.assertEqual([round(x, 2) for x in sleeps], [0.05, 0.10, 0.15])

    def test_exhaustion_raises(self):
        calls, sleeps = [], []
        def rename(a, b):
            calls.append(1)
            raise PermissionError("busy")
        with self.assertRaises(PermissionError):
            backups._retry_rename("x", "y", rename=rename, sleep=sleeps.append)
        self.assertEqual(len(calls), backups.RENAME_ATTEMPTS)
        self.assertLess(sum(sleeps), 3)
        self.assertGreater(sum(sleeps), 1.5)

    def test_other_errors_not_retried(self):
        calls = []
        def rename(a, b):
            calls.append(1)
            raise FileNotFoundError("x")
        with self.assertRaises(FileNotFoundError):
            backups._retry_rename("x", "y", rename=rename, sleep=lambda s: None)
        self.assertEqual(len(calls), 1)


class RestoreSafetyTest(BackupTest):
    def test_failed_rollback_moves_originals_to_recupero(self):
        self.store.create("a")
        self.write(1, b"roma-2"); self.write(2, b"fros-2")
        real = os.replace
        def flaky(src, dst):
            if ".dualml-restore-ML00000001" in src:
                raise PermissionError("locked")
            if ".dualml-undo-" in src:
                raise PermissionError("undo locked")
            return real(src, dst)
        with mock.patch.object(backups.os, "replace", flaky), \
             mock.patch.object(backups.time, "sleep"):
            with self.assertRaises(backups.RestoreFailed) as cm:
                self.store.restore(1, game_running=False)
        e = cm.exception
        self.assertFalse(e.rolled_back)
        rescue = [d for d in os.listdir(self.root) if d.startswith("recupero-")]
        self.assertEqual(len(rescue), 1)
        self.assertIn(rescue[0], str(e))
        with open(os.path.join(self.root, rescue[0], "ML00000000"), "rb") as f:
            self.assertEqual(f.read(), b"roma-2")
        self.assertEqual([n for n in os.listdir(self.save) if n.startswith(".dualml-undo")], [])

    def test_identical_latest_but_damaged_forces_safety_copy(self):
        self.store.create("a")
        self.write(1, b"roma-2")
        v2 = self.store.create("b")
        with open(os.path.join(v2.path, "ML00000000"), "wb") as f:   # same size, other bytes
            f.write(b"roma-Y")
        # saves still equal v2's recorded hashes, but v2's stored file is damaged
        self.store.restore(1, game_running=False)
        self.assertEqual(self.store.last_safety_version, 3)
        self.assertEqual(self.read(1), b"roma-1")

    def test_identical_latest_intact_makes_no_safety_copy(self):
        self.store.create("a")
        self.store.restore(1, game_running=False)
        self.assertIsNone(self.store.last_safety_version)


class UndoSafetyTest(BackupTest):
    def put_undo(self, data=b"precious"):
        p = os.path.join(self.save, ".dualml-undo-ML00000000")
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_stale_undo_is_moved_not_deleted(self):
        self.store.create("a")
        p = self.put_undo()
        self.store.restore(1, game_running=False)
        self.assertFalse(os.path.exists(p))
        rescue = [d for d in os.listdir(self.root) if d.startswith("recupero-")]
        self.assertEqual(len(rescue), 1)
        with open(os.path.join(self.root, rescue[0], "ML00000000"), "rb") as f:
            self.assertEqual(f.read(), b"precious")

    def test_stale_undo_move_failure_blocks_restore(self):
        self.store.create("a")
        self.write(1, b"roma-2")
        p = self.put_undo()
        with mock.patch.object(backups.BackupStore, "_move_verified",
                               side_effect=OSError("disk full")):
            with self.assertRaises(backups.RestoreNotStarted) as cm:
                self.store.restore(1, game_running=False)
        self.assertIn(p, str(cm.exception))
        self.assertIn("recupero", str(cm.exception))
        self.assertTrue(os.path.exists(p))
        self.assertEqual(self.read(1), b"roma-2")

    def test_move_verified_cleans_part_and_keeps_source(self):
        os.makedirs(self.root, exist_ok=True)
        src = self.put_undo()
        with mock.patch.object(backups.os, "replace", side_effect=OSError("x")):
            with self.assertRaises(OSError):
                backups.BackupStore._move_verified(src, self.root, "ML00000000")
        self.assertTrue(os.path.exists(src))
        self.assertEqual([n for n in os.listdir(self.root) if n.endswith(".part")], [])

    def test_move_verified_hash_mismatch(self):
        os.makedirs(self.root, exist_ok=True)
        src = self.put_undo()
        def bad_copy(s, d):
            open(d, "wb").close()
            return "bad"
        with mock.patch.object(backups, "_copy_hashing", side_effect=bad_copy):
            with self.assertRaises(OSError):
                backups.BackupStore._move_verified(src, self.root, "ML00000000")
        self.assertTrue(os.path.exists(src))
        self.assertEqual(os.listdir(self.root), [])

    def test_failed_rescue_lists_left_paths(self):
        self.store.create("a")
        self.write(1, b"roma-2"); self.write(2, b"fros-2")
        real = os.replace
        def flaky(src, dst):
            if ".dualml-restore-ML00000001" in src:
                raise PermissionError("locked")
            if ".dualml-undo-" in src:
                raise PermissionError("undo locked")
            return real(src, dst)
        with mock.patch.object(backups.os, "replace", flaky), \
             mock.patch.object(backups.time, "sleep"), \
             mock.patch.object(backups.BackupStore, "_move_verified",
                               side_effect=OSError("no")):
            with self.assertRaises(backups.RestoreFailed) as cm:
                self.store.restore(1, game_running=False)
        p = os.path.join(self.save, ".dualml-undo-ML00000000")
        self.assertIn(p, str(cm.exception))
        self.assertTrue(os.path.exists(p))


class IncompleteVersionTest(BackupTest):
    def test_mark_and_list(self):
        v = self.store.create("a")
        self.assertFalse(self.store.list()[0].incomplete)
        self.assertTrue(self.store.mark_incomplete(v.number))
        self.assertTrue(self.store.list()[0].incomplete)
        self.assertFalse(self.store.mark_incomplete(99))

    def test_restore_incomplete_refused_before_writes(self):
        self.store.create("a")
        self.store.mark_incomplete(1)
        self.write(1, b"roma-2")
        with self.assertRaises(backups.IncompleteVersion) as cm:
            self.store.restore(1, game_running=False)
        self.assertIsInstance(cm.exception, ValueError)
        self.assertIn("incompleta", str(cm.exception))
        self.assertEqual(self.read(1), b"roma-2")
        self.assertEqual(len(self.store.list()), 1)


class IncompleteIsNotProofTest(BackupTest):
    def test_incomplete_latest_is_not_identical(self):
        self.store.create("a")
        self.write(1, b"roma-2")
        v = self.store.create("b")
        self.assertTrue(self.store.mark_incomplete(v.number))
        again = self.store.create("c")   # saves unchanged since the incomplete copy
        self.assertIsNotNone(again)
        self.assertEqual(again.number, v.number + 1)
        self.assertFalse(self.store.list()[0].incomplete)

    def test_restore_makes_fresh_safety_when_latest_incomplete(self):
        self.store.create("a")
        self.write(1, b"roma-2")
        v = self.store.create("b")
        self.store.mark_incomplete(v.number)
        self.store.restore(1, game_running=False)
        safety = self.store.last_safety_version
        self.assertIsNotNone(safety)
        self.assertGreater(safety, v.number)
        by_no = {x.number: x for x in self.store.list()}
        self.assertFalse(by_no[safety].incomplete)
        self.assertEqual(self.read(1), b"roma-1")

    def test_latest_intact_false_when_incomplete(self):
        v = self.store.create("a")
        self.assertTrue(self.store._latest_intact())
        self.store.mark_incomplete(v.number)
        self.assertFalse(self.store._latest_intact())


class RescueDirTest(UndoSafetyTest):
    def test_last_rescue_dir_set_and_reset(self):
        self.store.create("a")
        self.assertIsNone(self.store.last_rescue_dir)
        self.put_undo()
        self.store.restore(1, game_running=False)
        d = self.store.last_rescue_dir
        self.assertTrue(d and os.path.isdir(d))
        self.assertTrue(os.path.basename(d).startswith("recupero-"))
        self.store.restore(1, game_running=False)
        self.assertIsNone(self.store.last_rescue_dir)
        self.store.last_rescue_dir = d
        self.store.last_safety_version = 7
        with self.assertRaises(backups.RestoreRefused):
            self.store.restore(1, game_running=True)
        self.assertIsNone(self.store.last_rescue_dir)
        self.assertIsNone(self.store.last_safety_version)

    def test_move_verified_retries_transient_lock(self):
        os.makedirs(self.root, exist_ok=True)
        src = self.put_undo()
        real = os.replace
        hits = []
        def flaky(a, b):
            if not hits:
                hits.append(1)
                raise PermissionError("locked")
            return real(a, b)
        with mock.patch.object(backups.os, "replace", flaky),              mock.patch.object(backups.time, "sleep"):
            backups.BackupStore._move_verified(src, self.root, "ML00000000")
        self.assertEqual(hits, [1])
        self.assertFalse(os.path.exists(src))
        self.assertEqual(os.listdir(self.root), ["ML00000000"])

    def test_part_verified_from_disk(self):
        os.makedirs(self.root, exist_ok=True)
        src = self.put_undo()
        real = backups._copy_hashing
        def lying(s, d):
            h = real(s, d)
            with open(d, "r+b") as f:
                f.write(b"X")   # disk differs from what was hashed in memory
            return h
        with mock.patch.object(backups, "_copy_hashing", side_effect=lying):
            with self.assertRaises(OSError):
                backups.BackupStore._move_verified(src, self.root, "ML00000000")
        self.assertTrue(os.path.exists(src))
        self.assertEqual(os.listdir(self.root), [])


class ForeignVersionTest(BackupTest):
    """F-6 (ruling R82 (4)): a copy made for other slots is never restored by a store of these
    slots - refused before any file moves; a copy's meta.json names the slots it covers (its
    files and its missing ones), a copy of before as well."""

    def other_store(self):
        self.write(9, b"wrex-1")
        return backups.BackupStore(self.root, self.save, (1, 9))

    def save_folder(self):
        out = {}
        for n in sorted(os.listdir(self.save)):
            with open(os.path.join(self.save, n), "rb") as f:
                out[n] = f.read()
        return out

    def test_the_meta_names_the_slots_it_covers(self):
        os.remove(os.path.join(self.save, backups.slot_filename(2)))
        v = self.store.create("manuale")
        self.assertEqual((v.files, v.missing), (("ML00000000",), ("ML00000001",)))
        self.assertIsNone(self.store.foreign(v.number))      # made for these slots, one missing
        self.assertEqual(self.other_store().foreign(v.number), (1, 2))

    def test_a_copy_of_other_slots_is_refused_before_anything_moves(self):
        v = self.store.create("manuale")                     # slots 1 and 2
        other = self.other_store()
        self.write(1, b"roma-2")
        before, copies = self.save_folder(), sorted(os.listdir(self.root))
        for only in (None, ("ML00000000",)):
            with self.subTest(only=only):
                with self.assertRaises(backups.ForeignVersion) as got:
                    if only is None:
                        other.restore(v.number, game_running=False)
                    else:
                        other.restore(v.number, game_running=False, only=only)
                self.assertEqual((got.exception.number, got.exception.slots), (v.number, (1, 2)))
                self.assertIsNone(other.last_safety_version)   # no "prima del ripristino" copy
                self.assertEqual(self.save_folder(), before)   # no save file touched
                self.assertEqual(sorted(os.listdir(self.root)), copies)
        self.assertIsNone(other.foreign(99))                   # no such copy: not judged here
        other.restore(other.create("manuale").number, game_running=False)   # its own: restored
