"""Review F-3 m5: the seed script checks everything that can refuse before any write, and backs
up the test slots it overwrites. Runs on temporary folders; the stage-19 sources come from
DUALML_SPIKE (the script reads them, never writes them)."""
import contextlib
import datetime
import dataclasses
import io
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "tools"))

import seed_f3_walk_pair as seed          # noqa: E402
from dualml import backups, config        # noqa: E402

D = datetime.date


class SeedTest(unittest.TestCase):
    def setUp(self):
        if not os.path.isdir(seed.COPY):
            self.skipTest("DUALML_SPIKE does not hold stage 19's copy 12")
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.app = os.path.join(self.tmp, "app")
        self.saves = os.path.join(self.tmp, "save")
        os.makedirs(self.app)
        os.makedirs(self.saves)
        cfg = config.default_config(self.app)
        cfg = dataclasses.replace(cfg, save_dir=self.saves)
        cfg = config.register(config.register(cfg, "master", seed.ROMA, "AS Roma"),
                              "slave", seed.CAGLIARI, "Cagliari")
        config.save(cfg, os.path.join(self.app, "dualml.json"))
        self.slots = [os.path.join(self.saves, backups.slot_filename(cfg.master.slot)),
                      os.path.join(self.saves, backups.slot_filename(cfg.slave.slot))]

    real_plan = staticmethod(seed.plan)

    def tree(self):
        return sorted(os.path.relpath(os.path.join(d, f), self.tmp)
                      for d, _, fs in os.walk(self.tmp) for f in fs)

    def put_slots(self):
        for i, path in enumerate(self.slots):
            with open(path, "wb") as f:
                f.write(b"owner slot %d" % i)

    def test_install_backs_up_the_slots_it_overwrites_beside_them(self):
        self.put_slots()
        p = seed.plan(self.app)
        seed.install(p, D(2026, 12, 9))
        for i, path in enumerate(self.slots):
            beside = [n for n in os.listdir(self.saves)
                      if n.startswith(os.path.basename(path) + ".prima-")]
            self.assertEqual(len(beside), 1)
            with open(os.path.join(self.saves, beside[0]), "rb") as f:
                self.assertEqual(f.read(), b"owner slot %d" % i)
            with open(path, "rb") as f:
                self.assertNotEqual(f.read(), b"owner slot %d" % i)   # the seed's copy is in place
        self.assertTrue(os.path.exists(os.path.join(self.app, "coppia.json")))

    def test_install_with_empty_slots_needs_no_backup(self):
        seed.install(seed.plan(self.app), D(2026, 12, 9))
        self.assertEqual([n for n in os.listdir(self.saves) if ".prima-" in n], [])

    def test_an_existing_pair_refuses_before_any_write(self):
        self.put_slots()
        for name in ("coppia.json", "coppia.json.rotto-1"):
            with self.subTest(name=name):
                path = os.path.join(self.app, name)
                with open(path, "w") as f:
                    f.write("{}")
                before = self.tree()
                with self.assertRaises(FileExistsError):
                    seed.install(seed.plan(self.app), D(2026, 12, 9))
                self.assertEqual(self.tree(), before)         # no base, no slot, no backup, no snapshot
                os.remove(path)

    def test_main_says_the_refusal_and_writes_nothing(self):
        self.put_slots()
        with open(os.path.join(self.app, "coppia.json"), "w") as f:
            f.write("{}")
        before = self.tree()
        for argv in ([], ["--scrivi"]):                       # the dry run says it too
            out = io.StringIO()
            with mock.patch.object(seed.restoredump, "APP_DIR", self.app), \
                    mock.patch.object(seed, "plan", side_effect=lambda: self.real_plan(self.app)), \
                    contextlib.redirect_stdout(out):
                self.assertEqual(seed.main(argv), 1)
            self.assertIn("Seed rifiutato", out.getvalue())
            self.assertNotIn("Traceback", out.getvalue())
            self.assertEqual(self.tree(), before)

    def test_dry_run_writes_nothing_and_a_run_writes(self):
        before = self.tree()
        out = io.StringIO()
        with mock.patch.object(seed, "plan", side_effect=lambda: self.real_plan(self.app)), \
                contextlib.redirect_stdout(out):
            self.assertEqual(seed.main([]), 0)
            self.assertEqual(self.tree(), before)
            self.assertEqual(seed.main(["--scrivi"]), 0)
        self.assertIn("Coppia di prova scritta", out.getvalue())
        self.assertTrue(os.path.exists(os.path.join(self.app, "coppia.json")))

    def test_a_missing_save_folder_refuses_before_any_write(self):
        shutil.rmtree(self.saves)
        before = self.tree()
        with self.assertRaises((OSError, ValueError)):
            seed.install(seed.plan(self.app), D(2026, 12, 9))
        self.assertEqual(self.tree(), before)

    def test_a_bad_dump_refuses_before_any_write(self):
        self.put_slots()
        good = seed.plan(self.app)
        for what, bad in (("size", b"\x00" * 100),
                          ("date", bytes(len(good["blocks"]["slave"])))):
            with self.subTest(what=what):
                p = dict(good, blocks=dict(good["blocks"], slave=bad))
                before = self.tree()
                with self.assertRaises(ValueError):
                    seed.install(p, D(2026, 12, 9))
                self.assertEqual(self.tree(), before)


if __name__ == "__main__":
    unittest.main()
