"""Ruling R79 (7): the W-B reviewer's random simulation of restores as a regression test.

A model of the two saves (the deals whose master write the master holds, the deals the slave
holds, the slave's own play), the backup copies (a copy only when the files changed since the
newest, `backups._create`; KEEP rotation) and the pair file, driven by seeded random ordinary
actions: record, the master's write, the delivery (gated on the digest and on the master's
write, as the product), play in the slave, «Ripristina», «Recupera slot» of either slot (step
0 and the dry run first, as the window). After every restore the pair file is true to the two
saves, or held `deals_unknown` - never silently false. Pure (`pair` functions only).

Ruling R87: `ForgetSim` adds «Dimentica gli affari» (Part 14-4), the owner answering rightly or
wrongly."""
import dataclasses
import random
import unittest

from dualml import pair
from dualml.sync import deals
from tests import test_sync_steps as stp

A, B = stp.A, stp.B
KEEP = 10
SEEDS = range(600)          # the runs; 96bb8e2 gave false pair files in several of them
STEPS = 60                 # actions per run


class World:
    """master: deals whose master write it holds; slave: deals delivered; sday: the slave's play."""

    def __init__(self, master=frozenset(), slave=frozenset(), sday=0):
        self.master, self.slave, self.sday = frozenset(master), frozenset(slave), sday

    def key(self):
        return (self.master, self.slave, self.sday)

    def digest(self):
        return "D%x" % (hash((self.slave, self.sday)) & 0xFFFFFFFF)


class Sim:
    def __init__(self, rng):
        self.rng = rng
        self.files = World()
        self.copies = {}
        self.next_copy = 1
        self.p = pair.Pair(a=A, b=B, born=True, b_digest=self.files.digest())
        self.tick = 0
        self.log = []
        self.false = []

    def newest(self):
        return max(self.copies) if self.copies else None

    def create(self, rotate=True):
        n = self.newest()
        if n is not None and self.copies[n].key() == self.files.key():
            return None
        num = self.next_copy
        self.next_copy += 1
        self.copies[num] = World(self.files.master, self.files.slave, self.files.sday)
        if rotate and len(self.copies) > KEEP:
            for old in sorted(self.copies)[:len(self.copies) - KEEP]:
                del self.copies[old]
        return num

    def listed(self):
        return sorted(self.copies)

    def record(self):
        if deals.busy(self.p.deals) or self.p.blocked or self.p.pending:
            return
        k = self.p.next_deal
        d = stp.a_deal(deals.LOAN_AB, "new", number=k)
        self.p = dataclasses.replace(self.p, deals=self.p.deals + (d,), next_deal=k + 1)
        self.log.append("record %d" % k)

    def master_write(self):
        new = [d for d in self.p.deals if d.state == "new"]
        if not new or self.p.blocked:
            return
        v = self.create() or self.newest()
        n = min(d.number for d in new)
        self.files = World(self.files.master | {n}, self.files.slave, self.files.sday)
        self.p = dataclasses.replace(self.p, deals=deals.with_master_written(self.p.deals, v, self.files.digest()),
                                     b_digest=self.files.digest())
        self.log.append("write %d (copy %s)" % (n, v))
        if self.rng.random() < 0.6:
            self.create()

    def deliver(self):
        written = [d for d in self.p.deals if d.state == "master_written"]
        if not written or self.p.blocked:
            return
        if self.p.b_digest != self.files.digest() or any(d.number not in self.files.master for d in written):
            self.log.append("delivery refused")
            return
        v = self.create() or self.newest()
        self.files = World(self.files.master, self.files.slave | {d.number for d in written}, self.files.sday)
        p = dataclasses.replace(self.p, deals=deals.with_delivered(self.p.deals, v))
        self.p = pair.with_base(p, "%064x" % self.rng.getrandbits(64), v, self.listed())
        self.log.append("deliver %s (copy %s)" % ([d.number for d in written], v))
        if self.rng.random() < 0.6:
            self.create()

    def play_slave(self):
        if any(d.state in ("new", "master_written") for d in self.p.deals) and self.rng.random() < 0.8:
            return                            # mostly obeys «Non avanzare»
        self.tick += 1
        self.files = World(self.files.master, self.files.slave, 1000 + self.tick)
        self.log.append("play slave")
        if self.rng.random() < 0.7:
            self.create()

    def restore(self, role=None):
        if not self.copies:
            return
        c = self.rng.choice(self.listed())
        p0 = self.p
        try:
            if pair.restore_refusal(p0, c, role) or pair.timeline_refusal(p0, c, role):
                self.log.append("restore %s %s refused" % (c, role))
                return
            pair.after_restore(p0, c, self.newest(), partial=role is not None, role=role,
                               listed=self.listed())          # the dry run
        except ValueError:
            self.log.append("restore %s %s: dry run raises" % (c, role))
            return
        safety = self.create(rotate=False)
        newest = max(n for n in (self.newest(), safety) if n is not None)
        src = self.copies[c]
        if role is None:
            self.files = World(src.master, src.slave, src.sday)
        elif role == "master":
            self.files = World(src.master, self.files.slave, self.files.sday)
        else:
            self.files = World(self.files.master, src.slave, src.sday)
        self.p = pair.after_restore(p0, c, newest, partial=role is not None, role=role, listed=self.listed())
        self.log.append("restore %s %s (safety %s) -> %s %r" % (
            c, role or "full", safety, [(d.number, d.state) for d in self.p.deals], self.p.blocked))
        self.check(c, role)

    def check(self, c, role):
        if self.p.blocked:
            return
        truth = {}
        for n in self.files.master | self.files.slave:
            truth[n] = ("done" if n in self.files.slave and n in self.files.master
                        else "master_written" if n in self.files.master else "slave_only")
        said = {d.number: ("done" if d.state in ("done", "ended", "exercised") else d.state)
                for d in self.p.deals if d.state != "new"}
        if truth != said:
            self.false.append((c, role, truth, said, list(self.log[-12:])))

    def step(self):
        op = self.rng.choices(["record", "write", "deliver", "play", "full", "slave", "master", "copy"],
                              [3, 3, 3, 2, 3, 1, 1, 1])[0]
        {"record": self.record, "write": self.master_write, "deliver": self.deliver,
         "play": self.play_slave, "full": lambda: self.restore(None),
         "slave": lambda: self.restore("slave"), "master": lambda: self.restore("master"),
         "copy": self.create}[op]()


class ForgetSim(Sim):
    """Ruling R87: the same model with «Dimentica gli affari» (Part 14-4) - the review's
    `sim_forget.py`. While the pair is held `deals_unknown` the owner answers the forget's question:
    `honest`, only when every deal of the hold is in both worlds or in neither (as the question
    asks); else at random, rightly or wrongly. A deal forgotten while it was in one world only is
    `tainted`: the owner's wrong yes, not the product, left it split. Checked after every restore
    and every forget (`found`): `strict`, a deal of the pair whose state the saves contradict;
    `unknown`, a number never forgotten, not in the pair, in a world; `half`, a forgotten number not
    tainted, not in the pair, in one world only (an allowed action split it); `double`, a master
    write over a master that already holds the deal, or a delivery to a slave that already holds
    it (the product acting on a false pair file).

    Ruling R88: `unsure` adds the full restore of R79 (5) - the copy listing raised and no safety
    copy was made, so the newest copy is not known (the window's case: only when the files equal
    the newest copy) - the review's `sim_forget2.py`; `forgets` False: the owner never forgets
    (R79 (5) with R76's restore marks only)."""

    def __init__(self, rng, honest, unsure=False, forgets=True):
        super().__init__(rng)
        self.honest, self.unsure, self.forgetting = honest, unsure, forgets
        self.forgotten, self.tainted = set(), set()
        self.found = []
        self.forgets = self.wrong = self.refused_after = self.unsures = 0

    def report(self, kind, detail):
        self.found.append((kind, detail, list(self.log[-14:])))

    def master_write(self):
        new = [d for d in self.p.deals if d.state == "new"]
        if new and not self.p.blocked and min(d.number for d in new) in self.files.master:
            self.report("double", "master write of %d over a master holding it" % min(d.number for d in new))
        super().master_write()

    def deliver(self):
        written = [d for d in self.p.deals if d.state == "master_written"]
        if (written and not self.p.blocked and self.p.b_digest == self.files.digest()
                and all(d.number in self.files.master for d in written)):
            again = [d.number for d in written if d.number in self.files.slave]
            if again:
                self.report("double", "delivery of %s to a slave holding it" % again)
        super().deliver()

    def restore(self, role=None):
        before = len(self.log)
        super().restore(role)
        if (role is not None and self.forgotten and len(self.log) > before
                and self.log[-1].endswith(("refused", "dry run raises"))):
            self.refused_after += 1

    def restore_unsure(self):
        if not self.copies or self.copies[self.newest()].key() != self.files.key():
            return                                   # a safety copy would be made: the newest is known
        c = self.rng.choice(self.listed())
        try:
            pair.after_restore(self.p, c, self.newest(), listed=self.listed())     # the dry run
        except ValueError:
            return
        src = self.copies[c]
        self.files = World(src.master, src.slave, src.sday)
        self.p = pair.after_restore(self.p, c, None, listed=None, sure=False)
        self.unsures += 1
        self.log.append("UNSURE restore %s -> %s %r" % (c, [(d.number, d.state) for d in self.p.deals],
                                                        self.p.blocked))
        self.check(c, "unsure")

    def check(self, c, role):
        if self.p.blocked:
            return
        said = {d.number: ("done" if d.state in ("done", "ended", "exercised") else d.state)
                for d in self.p.deals if d.state != "new"}
        for n in sorted(self.files.master | self.files.slave | set(said)):
            m, s = n in self.files.master, n in self.files.slave
            truth = "done" if m and s else "master_written" if m else "slave_only" if s else None
            if n in said:
                if said[n] != truth:
                    self.report("strict", "after %s %s: deal %d said %s, saves %s" % (c, role, n, said[n], truth))
            elif truth is not None and n not in self.forgotten:
                self.report("unknown", "after %s %s: deal %d not in the pair, saves %s" % (c, role, n, truth))
            elif truth not in (None, "done") and n not in self.tainted:
                self.report("half", "after %s %s: forgotten %d not in the pair, saves %s" % (c, role, n, truth))

    def forget(self):
        if self.p.blocked != pair.DEALS_UNKNOWN or not self.forgetting:
            return
        split = {d.number for d in self.p.deals if (d.number in self.files.master) != (d.number in self.files.slave)}
        if split and (self.honest or self.rng.random() < 0.5):
            self.log.append("forget declined")
            return
        listed = self.listed()
        numbers = [d.number for d in self.p.deals]
        self.p = pair.forget_deals(self.p, max(listed, default=None), listed)   # as the controller
        self.forgotten |= set(numbers)
        self.tainted |= split
        self.forgets += 1
        self.wrong += bool(split)
        self.log.append("FORGET %s (wrong: %s)" % (numbers, sorted(split)))
        self.check("forget", None)

    def step(self):
        # the R79 (5) restore last, weight 0 unless `unsure`: the runs without it draw as before
        op = self.rng.choices(["record", "write", "deliver", "play", "full", "slave", "master", "copy", "forget",
                               "unsure"], [3, 3, 3, 2, 3, 1, 1, 1, 3, 2 if self.unsure else 0])[0]
        {"record": self.record, "write": self.master_write, "deliver": self.deliver,
         "play": self.play_slave, "full": lambda: self.restore(None),
         "slave": lambda: self.restore("slave"), "master": lambda: self.restore("master"),
         "copy": self.create, "forget": self.forget, "unsure": self.restore_unsure}[op]()


class RestoreSimulationTest(unittest.TestCase):
    def test_the_pair_file_never_ends_false_to_the_saves(self):
        found = []
        for seed in SEEDS:
            s = Sim(random.Random(seed))
            for _ in range(STEPS):
                s.step()
            found += [(seed,) + f for f in s.false]
        self.assertEqual(found[:1], [], "%d false pair files; the first's last actions shown" % len(found))

    def forget_runs(self, honest, **kw):
        """R87: the forget simulation (1500 runs of 80 actions, as the review's largest), its
        findings and its counts; `kw` to `ForgetSim` (R88)."""
        found, forgets, wrong, refused = [], 0, 0, 0
        for seed in range(1500):
            s = ForgetSim(random.Random(seed), honest, **kw)
            for _ in range(80):
                s.step()
            found += [(seed,) + f for f in s.found]
            forgets, wrong, refused = forgets + s.forgets, wrong + s.wrong, refused + s.refused_after
        return found, forgets, wrong, refused

    def test_a_forget_never_leaves_a_deal_split_by_an_allowed_action(self):
        # the owner answers as the question asks; 14-4 (d574516): 99 `half` pair files, each first
        # made by a «Recupera slot» after the forget
        found, forgets, wrong, refused = self.forget_runs(honest=True)
        self.assertEqual(found[:1], [], "%d findings; the first's last actions shown" % len(found))
        self.assertEqual(wrong, 0)
        self.assertGreater(forgets, 1000)                      # the forget is exercised
        self.assertGreater(refused, 100)                       # and so is the refusal

    def test_a_wrong_yes_splits_only_what_the_owner_said(self):
        # the owner answers at random: what a wrong yes left split stays his (`tainted`); nothing
        # else is false, split or done twice
        found, forgets, wrong, refused = self.forget_runs(honest=False)
        self.assertEqual(found[:1], [], "%d findings; the first's last actions shown" % len(found))
        self.assertGreater(wrong, 100)
        self.assertGreater(forgets - wrong, 500)

    def unsure_runs(self, **kw):
        """R88: `forget_runs` with the R79 (5) restore; its findings by kind, the restores counted."""
        found, unsures = [], 0
        for seed in range(1500):
            s = ForgetSim(random.Random(seed), unsure=True, **kw)
            for _ in range(80):
                s.step()
            found += [(seed,) + f for f in s.found]
            unsures += s.unsures
        return found, unsures

    def test_a_restore_with_the_newest_copy_not_known_holds_rather_than_forget_a_deal(self):
        # R88 (SHOULD-2): after a forget, a full restore whose newest copy is not known never leaves
        # a deal split (`half`) or a deal of the worlds missing from the pair with no hold
        # (`unknown`); f86d51e: honest 232 half / 561 unknown in the review's runs
        for honest in (True, False):
            with self.subTest(honest=honest):
                found, unsures = self.unsure_runs(honest=honest)
                bad = [f for f in found if f[1] in ("half", "unknown", "double")]
                self.assertEqual(bad[:1], [], "%d findings; the first's last actions shown" % len(bad))
                self.assertGreater(unsures, 1000)

    def test_a_restore_with_the_newest_copy_not_known_without_a_forget(self):
        # R88: the same restores with R76's restore marks only (no forget): no deal of the worlds
        # missing from the pair with no hold; f86d51e: 467 in the review's runs
        found, unsures = self.unsure_runs(honest=True, forgets=False)
        bad = [f for f in found if f[1] in ("half", "unknown", "double")]
        self.assertEqual(bad[:1], [], "%d findings; the first's last actions shown" % len(bad))
        self.assertGreater(unsures, 1000)


if __name__ == "__main__":
    unittest.main()
