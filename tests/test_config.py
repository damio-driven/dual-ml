import os, tempfile, unittest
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

    def test_corrupt_file_falls_back(self):
        with open(self.path, "w") as f:
            f.write("{non json")
        c = config.load(self.path, self.tmp.name)
        self.assertEqual(c.master.slot, 1)
        self.assertTrue(os.path.exists(self.path + ".rotto"))
