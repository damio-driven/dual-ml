import dataclasses, json, os, tempfile, unittest
from dualml import config

ROMA, FROS = 0x001F4023, 0x04228019

class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "dualml.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_defaults(self):
        c = config.load(self.path, self.tmp.name)
        self.assertEqual((c.master.slot, c.slave.slot), (1, 2))
        self.assertTrue(c.save_dir.endswith(os.path.join("SPGAME", "Football Life", "2027", "save")))
        self.assertEqual(c.backup_dir, os.path.join(self.tmp.name, "backups"))
        self.assertIsNone(c.master.club_token)

    def test_round_trip(self):
        c = config.load(self.path, self.tmp.name)
        c = config.register(c, "master", ROMA, "AS Roma")
        c = config.register(c, "slave", FROS, "Frosinone Calcio")
        config.save(c, self.path)
        c2 = config.load(self.path, self.tmp.name)
        self.assertEqual((c2.master.club_token, c2.slave.club_name), (ROMA, "Frosinone Calcio"))

    def test_roles(self):
        c = config.register(config.default_config(self.tmp.name), "master", ROMA, "AS Roma")
        self.assertEqual(config.role_of(c, ROMA), "master")
        self.assertEqual(config.role_of(c, FROS), "sconosciuto")

    def test_same_club_twice_refused(self):
        c = config.register(config.default_config(self.tmp.name), "master", ROMA, "AS Roma")
        with self.assertRaises(ValueError):
            config.register(c, "slave", ROMA, "AS Roma")
        with self.assertRaises(ValueError):
            config.register(c, "altro", FROS, "Frosinone Calcio")

    def test_role_of_none_is_unknown(self):
        c = config.default_config(self.tmp.name)  # both club tokens are None
        self.assertEqual(config.role_of(c, None), "sconosciuto")

    def test_bom_file_loads(self):
        c = config.register(config.default_config(self.tmp.name), "master", ROMA, "AS Roma")
        config.save(c, self.path)
        with open(self.path, "rb") as f:
            data = f.read()
        with open(self.path, "wb") as f:
            f.write(b"\xef\xbb\xbf" + data)
        c2 = config.load(self.path, self.tmp.name)
        self.assertEqual(c2.master.club_token, ROMA)
        self.assertFalse(os.path.exists(self.path + ".rotto"))

    def test_wrong_shape_json_is_corrupt(self):
        for text in ("[1, 2]", "42", '{"save_dir": "x"}', "null"):
            with self.subTest(text=text):
                with open(self.path, "w") as f:
                    f.write(text)
                c = config.load(self.path, self.tmp.name)
                self.assertEqual((c.master.slot, c.slave.slot), (1, 2))
                self.assertTrue(os.path.exists(self.path + ".rotto"))
                self.assertFalse(os.path.exists(self.path))
                os.remove(self.path + ".rotto")

    def test_bad_slot_is_corrupt(self):
        for slot in (0, -3, "2", 1.5, True):
            with self.subTest(slot=slot):
                c = config.default_config(self.tmp.name)
                config.save(c, self.path)
                with open(self.path, encoding="utf-8") as f:
                    d = json.load(f)
                d["slave"]["slot"] = slot
                with open(self.path, "w", encoding="utf-8") as f:
                    json.dump(d, f)
                loaded = config.load(self.path, self.tmp.name)
                self.assertEqual(loaded.slave.slot, 2)
                self.assertTrue(os.path.exists(self.path + ".rotto"))
                os.remove(self.path + ".rotto")

    def test_non_ascii_club_name_round_trip(self):
        name = "Atl\u00e9tico Madrid \u00d6zil \u2013 \u65e5\u672c"
        c = config.register(config.default_config(self.tmp.name), "slave", FROS, name)
        config.save(c, self.path)
        self.assertEqual(config.load(self.path, self.tmp.name).slave.club_name, name)

    def test_register_does_not_mutate_input(self):
        c = config.default_config(self.tmp.name)
        c2 = config.register(c, "master", ROMA, "AS Roma")
        self.assertIsNone(c.master.club_token)
        self.assertEqual(c.master.club_name, "")
        self.assertEqual(c2.master.club_token, ROMA)
        self.assertIsNot(c2, c)

    def test_save_leaves_no_temp_file(self):
        config.save(config.default_config(self.tmp.name), self.path)
        self.assertEqual(os.listdir(self.tmp.name), ["dualml.json"])

    # -- always_save (2c, Task 6) -------------------------------------------
    def _write_dict(self, change):
        config.save(config.default_config(self.tmp.name), self.path)
        with open(self.path, encoding="utf-8") as f:
            d = json.load(f)
        change(d)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(d, f)

    def test_always_save_defaults_to_false(self):
        self.assertIs(config.default_config(self.tmp.name).always_save, False)
        self.assertIs(config.load(self.path, self.tmp.name).always_save, False)

    def test_file_of_the_previous_version_loads_with_the_option_off(self):
        # Review Focus 1: a dualml.json written before always_save existed
        c = config.register(config.default_config(self.tmp.name), "master", ROMA, "AS Roma")
        config.save(c, self.path)
        with open(self.path, encoding="utf-8") as f:
            d = json.load(f)
        del d["always_save"]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(d, f)
        loaded = config.load(self.path, self.tmp.name)
        self.assertIs(loaded.always_save, False)
        self.assertEqual(loaded.master.club_token, ROMA)
        self.assertFalse(os.path.exists(self.path + ".rotto"))
        self.assertTrue(os.path.exists(self.path))

    def test_always_save_round_trip(self):
        for value in (True, False):
            with self.subTest(value=value):
                c = dataclasses.replace(config.default_config(self.tmp.name), always_save=value)
                config.save(c, self.path)
                self.assertIs(config.load(self.path, self.tmp.name).always_save, value)

    def test_save_always_writes_always_save(self):
        for value in (False, True):
            with self.subTest(value=value):
                c = dataclasses.replace(config.default_config(self.tmp.name), always_save=value)
                config.save(c, self.path)
                with open(self.path, encoding="utf-8") as f:
                    self.assertIs(json.load(f)["always_save"], value)

    def test_non_boolean_always_save_is_corrupt(self):
        for value in (1, 0, "true", None, [], 1.0):
            with self.subTest(value=value):
                self._write_dict(lambda d: d.__setitem__("always_save", value))
                loaded = config.load(self.path, self.tmp.name)
                self.assertIs(loaded.always_save, False)
                self.assertTrue(os.path.exists(self.path + ".rotto"))
                self.assertFalse(os.path.exists(self.path))
                os.remove(self.path + ".rotto")

    def test_register_keeps_always_save(self):
        c = dataclasses.replace(config.default_config(self.tmp.name), always_save=True)
        self.assertIs(config.register(c, "master", ROMA, "AS Roma").always_save, True)

    def test_corrupt_file_falls_back(self):
        with open(self.path, "w") as f:
            f.write("{non json")
        c = config.load(self.path, self.tmp.name)
        self.assertEqual(c.master.slot, 1)
        self.assertTrue(os.path.exists(self.path + ".rotto"))


class MissingNextToAPairTest(unittest.TestCase):
    """F-6 (ruling R82 (2)): a missing or malformed dualml.json while a pair file, its stores
    or backup copies are in the program's folder is a plain stop, never the defaults; with
    nothing else there (a true first start) the defaults as before."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.path = os.path.join(self.dir, "dualml.json")

    def put(self, *parts, folder=False):
        target = os.path.join(self.dir, *parts)
        os.makedirs(target if folder else os.path.dirname(target), exist_ok=True)
        if not folder:
            with open(target, "wb") as f:
                f.write(b"x")

    def leftovers(self):
        """Each thing of a pair that forbids the defaults."""
        return {"coppia.json": lambda: self.put("coppia.json"),
                "coppia.json.rotto": lambda: self.put("coppia.json.rotto"),
                "coppia.json.rotto.1": lambda: self.put("coppia.json.rotto.1"),
                "written block": lambda: self.put("sync", "scritto.bin.z"),
                "base": lambda: self.put("sync", "base-" + "a" * 64 + ".bin.z"),
                "predump": lambda: self.put("predump", "000001.bin.z"),
                "photograph": lambda: self.put("snapshots", "master.bin.z"),
                "backup copy": lambda: self.put("backups", "000003", folder=True)}

    def fresh(self):
        self.tmp.cleanup()
        os.makedirs(self.dir)

    def test_missing_settings_next_to_a_pair_stop(self):
        for name, make in self.leftovers().items():
            with self.subTest(name):
                self.fresh()
                make()
                with self.assertRaises(config.Missing) as got:
                    config.load(self.path, self.dir)
                self.assertEqual((got.exception.path, got.exception.invalid, got.exception.set_aside),
                                 (self.path, False, False))
                self.assertFalse(os.path.exists(self.path))

    def test_malformed_settings_next_to_a_pair_are_set_aside_and_stop(self):
        for name, make in self.leftovers().items():
            with self.subTest(name):
                self.fresh()
                make()
                with open(self.path, "w") as f:
                    f.write("{non json")
                with self.assertRaises(config.Missing) as got:
                    config.load(self.path, self.dir)
                self.assertEqual((got.exception.invalid, got.exception.set_aside), (True, True))
                self.assertTrue(os.path.exists(self.path + ".rotto"))     # set aside, never deleted
                self.assertFalse(os.path.exists(self.path))
                # the next start: missing, and the .rotto still there
                with self.assertRaises(config.Missing) as got:
                    config.load(self.path, self.dir)
                self.assertEqual((got.exception.invalid, got.exception.set_aside), (False, True))

    def test_a_true_first_start_gives_the_defaults(self):
        c = config.load(self.path, self.dir)
        self.assertEqual((c.master.slot, c.slave.slot, c.master.club_token), (1, 2, None))
        # empty folders of the stores and files that are no pair's do not count
        for folder in ("sync", "predump", "snapshots", "backups"):
            self.put(folder, folder=True)
        self.put("backups", "recupero-20261201-101010", folder=True)
        self.put("stato.json")
        self.put("auto.lock")
        c = config.load(self.path, self.dir)
        self.assertEqual((c.master.slot, c.slave.slot), (1, 2))
        with open(self.path, "w") as f:
            f.write("{non json")
        self.assertEqual(config.load(self.path, self.dir).master.slot, 1)
        self.assertTrue(os.path.exists(self.path + ".rotto"))

    def test_valid_settings_load_whatever_is_next_to_them(self):
        for make in self.leftovers().values():
            make()
        c = config.register(config.default_config(self.dir), "master", ROMA, "AS Roma")
        config.save(c, self.path)
        self.assertEqual(config.load(self.path, self.dir), c)
