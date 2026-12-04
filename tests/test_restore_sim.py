"""Ruling R79 (7): the W-B reviewer's random simulation of restores as a regression test.

A model of the two saves (the deals whose master write the master holds, the deals the slave
holds, the slave's own play), the backup copies (a copy only when the files changed since the
newest, `backups._create`; KEEP rotation) and the pair file, driven by seeded random ordinary
actions: record, the master's write, the delivery (gated on the digest and on the master's
write, as the product), play in the slave, «Ripristina», «Recupera slot» of either slot (step
0 and the dry run first, as the window). After every restore the pair file is true to the two
saves, or held `deals_unknown` - never silently false. Pure (`pair` functions only)."""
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


class RestoreSimulationTest(unittest.TestCase):
    def test_the_pair_file_never_ends_false_to_the_saves(self):
        found = []
        for seed in SEEDS:
            s = Sim(random.Random(seed))
            for _ in range(STEPS):
                s.step()
            found += [(seed,) + f for f in s.false]
        self.assertEqual(found[:1], [], "%d false pair files; the first's last actions shown" % len(found))


if __name__ == "__main__":
    unittest.main()
