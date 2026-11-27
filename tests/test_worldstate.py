import datetime, json, os, tempfile, unittest
from dualml import worldstate as ws

D = datetime.date

class WorldStateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "stato.json")

    def test_remember_and_lookup(self):
        s = ws.remember(ws.State(), "a" * 64, "master", D(2026, 8, 4))
        self.assertEqual(ws.content_of(s, "a" * 64), ws.Content("master", D(2026, 8, 4)))
        self.assertIsNone(ws.content_of(s, "b" * 64))
        self.assertIsNone(ws.content_of(s, None))

    def test_forget_role_removes_only_that_role(self):
        s = ws.remember(ws.State(), "a" * 64, "master", D(2026, 8, 4))
        s = ws.remember(s, "b" * 64, "slave", D(2026, 8, 5))
        s = ws.set_last_good(s, "master", "a" * 64)
        s = ws.set_last_good(s, "slave", "b" * 64)
        s2 = ws.forget_role(s, "slave")
        self.assertEqual(s2.known, (("a" * 64, ws.Content("master", D(2026, 8, 4))),))
        self.assertEqual(s2.last_good, (("master", "a" * 64),))
        self.assertEqual(len(s.known), 2)        # input unchanged

    def test_remember_does_not_change_input(self):
        s0 = ws.State()
        ws.remember(s0, "a" * 64, "master", D(2026, 8, 4))
        self.assertEqual(s0, ws.State())

    def test_same_hash_is_replaced_not_duplicated(self):
        s = ws.remember(ws.State(), "a" * 64, "master", D(2026, 8, 4))
        s = ws.remember(s, "a" * 64, "slave", D(2026, 8, 5))
        self.assertEqual(len(s.known), 1)
        self.assertEqual(ws.content_of(s, "a" * 64).role, "slave")

    def test_oldest_evicted_but_never_last_good(self):
        s = ws.remember(ws.State(), "g" * 64, "master", D(2026, 8, 1))
        s = ws.set_last_good(s, "master", "g" * 64)
        for i in range(ws.KNOWN_MAX + 5):
            s = ws.remember(s, "%064x" % i, "slave", D(2026, 8, 2))
        self.assertEqual(len(s.known), ws.KNOWN_MAX)
        self.assertIsNotNone(ws.content_of(s, "g" * 64))
        self.assertIsNone(ws.content_of(s, "%064x" % 0))

    def test_round_trip(self):
        s = ws.remember(ws.State(), "a" * 64, "master", D(2026, 8, 4))
        s = ws.set_last_good(s, "master", "a" * 64)
        ws.save(s, self.path)
        self.assertEqual(ws.load(self.path), s)
        self.assertEqual(os.listdir(self.tmp.name), ["stato.json"])   # nessun file temporaneo

    def test_missing_file_is_empty(self):
        self.assertEqual(ws.load(self.path), ws.State())

    def test_malformed_file_is_set_aside(self):
        for bad in ("{", "[]", json.dumps({"known": [{"sha256": "x", "role": "boh",
                                                       "date": "2026-08-04"}], "last_good": {}}),
                    json.dumps({"known": [{"sha256": "x", "role": "master", "date": "ieri"}],
                                "last_good": {}})):
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(bad)
            self.assertEqual(ws.load(self.path), ws.State())
            self.assertTrue(os.path.exists(self.path + ".rotto"))
            os.remove(self.path + ".rotto")

    def test_bom_file_loads(self):
        ws.save(ws.remember(ws.State(), "a" * 64, "master", D(2026, 8, 4)), self.path)
        with open(self.path, "rb") as f:
            data = f.read()
        with open(self.path, "wb") as f:
            f.write(b"\xef\xbb\xbf" + data)
        self.assertEqual(len(ws.load(self.path).known), 1)
