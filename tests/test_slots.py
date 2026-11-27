import datetime, os, tempfile, unittest
from dualml import blockmap, monitor, slots, worldstate as ws

D = datetime.date
ROMA = blockmap.Club(0x1F4023, 125, 35, "AS Roma")

def loaded(role, date):
    return monitor.Status(monitor.LOADED, role=role, club=ROMA, date=date)

class SlotTrackerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.paths = {"master": os.path.join(self.tmp.name, "ML00000000"),
                      "slave": os.path.join(self.tmp.name, "ML00000001")}
        self.n = 0
        self.write("master", b"m0"); self.write("slave", b"s0")
        self.t = slots.SlotTracker(self.paths)

    def write(self, role, data):
        self.n += 1                      # mtime sempre diverso, anche a pari dimensione
        with open(self.paths[role], "wb") as f:
            f.write(data)
        os.utime(self.paths[role], ns=(self.n * 10**9, self.n * 10**9))

    def test_startup_hashes_files_without_events(self):
        self.assertEqual(self.t.check(None), [])
        self.assertEqual(len(self.t.current["master"]), 64)
        self.assertNotEqual(self.t.current["master"], self.t.current["slave"])

    def test_save_is_attributed_after_two_stable_checks(self):
        st = loaded("master", D(2026, 8, 4))
        self.t.check(st)
        self.write("master", b"m1")
        self.assertEqual(self.t.check(st), [])
        self.assertIsNone(self.t.current["master"])          # sta cambiando
        ev = self.t.check(st)
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0].role, ev[0].name, ev[0].loaded_role, ev[0].date),
                         ("master", "ML00000000", "master", D(2026, 8, 4)))
        self.assertEqual(self.t.current["master"], ev[0].sha256)
        self.assertEqual(self.t.check(st), [])               # una volta sola

    def test_date_changed_during_save_is_not_attributed(self):
        self.t.check(loaded("master", D(2026, 8, 4)))
        self.write("master", b"m1")
        self.t.check(loaded("master", D(2026, 8, 4)))
        ev = self.t.check(loaded("master", D(2026, 8, 7)))
        self.assertEqual((ev[0].loaded_role, ev[0].date), (None, None))

    def test_unregistered_world_is_not_attributed(self):
        st = loaded("sconosciuto", D(2026, 8, 4))
        self.t.check(st); self.write("master", b"m1"); self.t.check(st)
        ev = self.t.check(st)
        self.assertEqual((ev[0].loaded_role, ev[0].date), (None, None))

    def test_change_with_no_world_loaded_is_not_attributed(self):
        st = monitor.Status(monitor.NO_GAME)
        self.t.check(st); self.write("slave", b"s1"); self.t.check(st)
        ev = self.t.check(st)
        self.assertEqual((ev[0].role, ev[0].loaded_role), ("slave", None))

    def test_wrong_slot_event_names_slot_and_loaded_world(self):
        st = loaded("master", D(2026, 8, 4))
        self.t.check(st); self.write("slave", b"roma!"); self.t.check(st)
        ev = self.t.check(st)
        self.assertEqual((ev[0].role, ev[0].loaded_role), ("slave", "master"))

    def test_first_change_decides_when_file_keeps_changing(self):
        self.t.check(loaded("master", D(2026, 8, 4)))
        self.write("master", b"m1"); self.t.check(loaded("master", D(2026, 8, 4)))
        self.write("master", b"m2"); self.t.check(loaded("master", D(2026, 8, 4)))
        ev = self.t.check(loaded("master", D(2026, 8, 4)))
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0].loaded_role, "master")

    def test_hash_error_is_retried(self):
        calls = []
        def hasher(path):
            calls.append(path)
            if len(calls) == 3:                 # i primi due sono l'avvio
                raise OSError("locked")
            return "%064x" % len(calls)
        t = slots.SlotTracker(self.paths, hasher=hasher)
        st = loaded("master", D(2026, 8, 4))
        t.check(st); self.write("master", b"m1"); t.check(st)
        self.assertEqual(t.check(st), [])       # hash fallito
        self.assertIsNone(t.current["master"])
        ev = t.check(st)                        # riprovato
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0].loaded_role, ev[0].date), ("master", D(2026, 8, 4)))

    def test_missing_file(self):
        os.remove(self.paths["slave"])
        t = slots.SlotTracker(self.paths)
        self.assertEqual(t.check(None), [])
        self.assertIsNone(t.current["slave"])

    def test_missing_file_while_pending_keeps_pending_and_world(self):
        st = loaded("master", D(2026, 8, 4))
        self.t.check(st)
        self.write("master", b"m1"); self.t.check(st)
        self.assertEqual(self.t.changing(), ("master",))
        os.remove(self.paths["master"])
        self.t.check(loaded("master", D(2026, 8, 7)))
        self.assertEqual(self.t.changing(), ("master",))
        self.assertIsNone(self.t.current["master"])
        self.write("master", b"m2")
        self.t.check(loaded("master", D(2026, 8, 7)))
        ev = self.t.check(loaded("master", D(2026, 8, 7)))
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0].loaded_role, ev[0].date), (None, None))   # world at first change was 4/8
        self.assertEqual(self.t.changing(), ())

    def test_missing_file_without_pending_stays_idle(self):
        self.t.check(None)
        os.remove(self.paths["slave"])
        self.t.check(None)
        self.assertEqual(self.t.changing(), ())

    def test_changing_lists_roles_being_written(self):
        st = loaded("master", D(2026, 8, 4))
        self.t.check(st)
        self.assertEqual(self.t.changing(), ())
        self.write("master", b"m1"); self.write("slave", b"s1")
        self.t.check(st)
        self.assertEqual(self.t.changing(), ("master", "slave"))
        self.t.check(st)
        self.assertEqual(self.t.changing(), ())

    def test_signature_change_during_hash_discards_it(self):
        state = {"n": 0}
        def hasher(path):
            state["n"] += 1
            if state["n"] == 3:                  # first hash after the two of startup
                self.write("master", b"m-changed-during-hash")
            return "%064x" % state["n"]
        t = slots.SlotTracker(self.paths, hasher=hasher)
        st = loaded("master", D(2026, 8, 4))
        t.check(st); self.write("master", b"m1"); t.check(st)
        self.assertEqual(t.check(st), [])        # hash discarded
        self.assertIsNone(t.current["master"])
        self.assertEqual(t.changing(), ("master",))
        self.assertEqual(t.check(st), [])        # new change noticed
        ev = t.check(st)                         # settled now
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0].loaded_role, "master")
        self.assertEqual(t.current["master"], ev[0].sha256)

    def test_missing_file_pending_too_long_becomes_unreadable(self):
        st = loaded("master", D(2026, 8, 4))
        self.t.check(st)
        self.assertEqual(self.t.unreadable(), ())
        self.write("master", b"m1"); self.t.check(st)
        os.remove(self.paths["master"])
        for _ in range(slots.PENDING_LIMIT):
            self.t.check(st)
        self.assertEqual(self.t.changing(), ("master",))
        self.assertEqual(self.t.unreadable(), ())
        self.t.check(st)
        self.assertEqual(self.t.changing(), ())
        self.assertEqual(self.t.unreadable(), ("master",))
        self.write("master", b"m2")                   # a later settle still attributes
        self.t.check(st)
        ev = self.t.check(st)
        self.assertEqual((len(ev), ev[0].loaded_role, ev[0].date), (1, "master", D(2026, 8, 4)))
        self.assertEqual((self.t.changing(), self.t.unreadable()), ((), ()))

    def test_hash_failing_too_long_becomes_unreadable_then_settles(self):
        fail = {"on": False}
        def hasher(path):
            if fail["on"]:
                raise OSError("locked")
            return "%064x" % (1 if path.endswith("0") else 2)
        t = slots.SlotTracker(self.paths, hasher=hasher)
        st = loaded("master", D(2026, 8, 4))
        t.check(st); self.write("master", b"m1"); fail["on"] = True
        t.check(st)                                   # the change is noticed
        for _ in range(slots.PENDING_LIMIT):
            t.check(st)
        self.assertEqual(t.changing(), ("master",))
        t.check(st)
        self.assertEqual((t.changing(), t.unreadable()), ((), ("master",)))
        fail["on"] = False
        ev = t.check(st)
        self.assertEqual(len(ev), 1)
        self.assertEqual((t.changing(), t.unreadable()), ((), ()))

    def test_fresh_change_restarts_the_count(self):
        st = loaded("master", D(2026, 8, 4))
        self.t.check(st)
        self.write("master", b"m1"); self.t.check(st)
        os.remove(self.paths["master"])
        for _ in range(slots.PENDING_LIMIT + 1):
            self.t.check(st)
        self.assertEqual(self.t.unreadable(), ("master",))
        self.write("master", b"m2"); self.t.check(st)
        self.assertEqual((self.t.changing(), self.t.unreadable()), (("master",), ()))

    def test_missing_lists_absent_files(self):
        self.assertEqual(self.t.missing(), ())
        self.t.check(None)
        os.remove(self.paths["slave"])
        self.t.check(None)
        self.assertEqual(self.t.missing(), ("slave",))


class ApplyTest(unittest.TestCase):
    def test_right_slot_sets_last_good(self):
        e = slots.SlotEvent("master", "ML00000000", "a" * 64, "master", D(2026, 8, 4))
        s = slots.apply(ws.State(), e)
        self.assertEqual(ws.content_of(s, "a" * 64), ws.Content("master", D(2026, 8, 4)))
        self.assertEqual(ws.last_good_of(s, "master"), "a" * 64)

    def test_wrong_slot_is_remembered_as_other_role(self):
        e = slots.SlotEvent("slave", "ML00000001", "b" * 64, "master", D(2026, 8, 4))
        s = slots.apply(ws.State(), e)
        self.assertEqual(ws.content_of(s, "b" * 64).role, "master")
        self.assertIsNone(ws.last_good_of(s, "slave"))

    def test_unattributed_event_changes_nothing(self):
        e = slots.SlotEvent("slave", "ML00000001", "b" * 64, None, None)
        self.assertEqual(slots.apply(ws.State(), e), ws.State())
