import unittest

from dualml import syncchain
from dualml.syncchain import (BORN, RELOAD, SETTLE, SWITCH, TABLES, VERIFY, WRITE,
                              Chain, Stage)


def kinds(stages):
    return [(s.kind, s.role) for s in stages]


class PlanTests(unittest.TestCase):
    def test_plan_master_to_slave_with_a_step_here(self):
        self.assertEqual(kinds(syncchain.plan("master", "slave", True)), [
            (WRITE, "master"), (RELOAD, "master"), (VERIFY, "master"),
            (SWITCH, "slave"),
            (WRITE, "slave"), (RELOAD, "slave"), (VERIFY, "slave")])

    def test_plan_slave_to_master(self):
        self.assertEqual(kinds(syncchain.plan("slave", "master", False)), [
            (SWITCH, "master"),
            (WRITE, "master"), (RELOAD, "master"), (VERIFY, "master")])

    def test_plan_stay_with_a_step(self):
        self.assertEqual(kinds(syncchain.plan("slave", "slave", True)), [
            (WRITE, "slave"), (RELOAD, "slave"), (VERIFY, "slave")])

    def test_plan_nothing(self):
        self.assertEqual(syncchain.plan("master", "master", False), ())

    def test_plan_with_tables(self):
        self.assertEqual(TABLES, "tables")
        self.assertEqual(kinds(syncchain.plan("master", "slave", False, tables_there=True)), [
            (SWITCH, "slave"), (WRITE, "slave"), (TABLES, "slave"), (RELOAD, "slave"),
            (VERIFY, "slave")])
        self.assertEqual(kinds(syncchain.plan("master", "slave", True, tables_there=True)), [
            (WRITE, "master"), (RELOAD, "master"), (VERIFY, "master"),
            (SWITCH, "slave"), (WRITE, "slave"), (TABLES, "slave"), (RELOAD, "slave"),
            (VERIFY, "slave")])
        # the tables come only with the step there: none when the click stays
        self.assertEqual(syncchain.plan("slave", "slave", True, tables_there=True),
                         syncchain.plan("slave", "slave", True))

    def test_plan_with_tables_on_the_loaded_slave(self):
        # ruling R24 (b): the slave's transplant written by a click in the slave
        stay = syncchain.plan("slave", "slave", True, tables_here=True)
        self.assertEqual(kinds(stay), [(WRITE, "slave"), (TABLES, "slave"), (RELOAD, "slave"),
                                       (VERIFY, "slave")])
        self.assertEqual(kinds(syncchain.plan("slave", "master", True, tables_here=True)), [
            (WRITE, "slave"), (TABLES, "slave"), (RELOAD, "slave"), (VERIFY, "slave"),
            (SWITCH, "master"), (WRITE, "master"), (RELOAD, "master"), (VERIFY, "master")])
        # no step here: nothing to follow
        self.assertEqual(syncchain.plan("slave", "slave", False, tables_here=True), ())
        # the same rules of Chain.done: ok and nothing go on to the reload
        for result in ("ok", "nothing"):
            with self.subTest(result=result):
                chain = Chain(stay)
                chain.done("ok")                           # WRITE slave
                self.assertEqual(chain.current(), Stage(TABLES, "slave"))
                chain.done(result)
                self.assertEqual(chain.current(), Stage(RELOAD, "slave"))
                chain.done("ok")
                self.assertTrue(chain.saved_here("slave"))
                self.assertEqual(chain.current(), Stage(VERIFY, "slave"))
        # nothing written: no tables, no reload, no check
        chain = Chain(stay)
        chain.done("nothing")
        self.assertTrue(chain.finished())
        self.assertFalse(chain.failed())
        # a failed copy ends the chain before the reload
        chain = Chain(stay)
        chain.done("ok")
        chain.done("failed")
        self.assertTrue(chain.failed())
        self.assertFalse(chain.saved_here("slave"))

    def test_birth_plan_from_scratch(self):
        self.assertEqual(kinds(syncchain.birth_plan("")), [
            (SETTLE, "master"), (SWITCH, "slave"), (SETTLE, "slave"),
            (WRITE, "slave"), (RELOAD, "slave"), (VERIFY, "slave"),
            (SWITCH, "master"),
            (WRITE, "master"), (RELOAD, "master"), (VERIFY, "master"),
            (BORN, "master")])

    def test_birth_plan_resumes_after_the_slave(self):
        self.assertEqual(kinds(syncchain.birth_plan("slave_done")), [
            (WRITE, "master"), (RELOAD, "master"), (VERIFY, "master"),
            (BORN, "master")])

    def test_birth_plan_unknown_stage(self):
        with self.assertRaises(ValueError):
            syncchain.birth_plan("bogus")


class ChainTests(unittest.TestCase):
    def walk(self, chain):
        seen = []
        while chain.current() is not None:
            seen.append(chain.current().kind)
            chain.done("ok")
        return seen

    def test_ok_walks_every_stage(self):
        chain = Chain(syncchain.plan("master", "slave", True))
        self.assertFalse(chain.finished())
        self.assertEqual(self.walk(chain), [
            WRITE, RELOAD, VERIFY, SWITCH, WRITE, RELOAD, VERIFY])
        self.assertTrue(chain.finished())
        self.assertFalse(chain.failed())

    def test_empty_chain_is_finished(self):
        chain = Chain(())
        self.assertIsNone(chain.current())
        self.assertTrue(chain.finished())

    def test_nothing_written_skips_reload_and_verify(self):
        chain = Chain(syncchain.plan("master", "slave", True))
        chain.done("nothing")
        self.assertEqual(chain.current(), Stage(SWITCH, "slave"))
        self.assertFalse(chain.saved_here("master"))

    def test_failed_write_leaves_no_stage(self):
        chain = Chain(syncchain.plan("master", "slave", True))
        chain.done("failed")
        self.assertIsNone(chain.current())
        self.assertTrue(chain.failed())
        self.assertTrue(chain.finished())
        self.assertFalse(chain.saved_here("master"))

    def test_settle_again_once_then_failed(self):
        chain = Chain(syncchain.birth_plan(""))
        chain.done("again")
        self.assertEqual(chain.current(), Stage(SETTLE, "master"))
        chain.done("again")
        self.assertIsNone(chain.current())
        self.assertTrue(chain.failed())

    def test_settle_again_budget_is_per_settle(self):
        chain = Chain(syncchain.birth_plan(""))
        chain.done("again")
        chain.done("ok")
        self.assertEqual(chain.current(), Stage(SWITCH, "slave"))
        chain.done("ok")
        self.assertEqual(chain.current(), Stage(SETTLE, "slave"))
        chain.done("again")
        self.assertEqual(chain.current(), Stage(SETTLE, "slave"))
        self.assertFalse(chain.failed())

    def test_saved_here_after_reload_until_the_next_write(self):
        chain = Chain(syncchain.plan("master", "slave", True))
        self.assertFalse(chain.saved_here("master"))
        chain.done("ok")  # WRITE
        self.assertFalse(chain.saved_here("master"))
        chain.done("ok")  # RELOAD
        self.assertTrue(chain.saved_here("master"))
        self.assertFalse(chain.saved_here("slave"))
        chain.done("ok")  # VERIFY
        chain.done("ok")  # SWITCH
        self.assertTrue(chain.saved_here("master"))
        chain.done("ok")  # WRITE slave
        self.assertTrue(chain.saved_here("master"))
        self.assertFalse(chain.saved_here("slave"))

    def test_saved_here_cleared_by_a_later_write_on_the_same_role(self):
        chain = Chain([Stage(WRITE, "master"), Stage(RELOAD, "master"),
                       Stage(WRITE, "master")])
        chain.done("ok")
        chain.done("ok")
        self.assertTrue(chain.saved_here("master"))
        chain.done("ok")
        self.assertFalse(chain.saved_here("master"))

    def test_saved_here_kept_by_a_later_write_with_nothing_to_write(self):
        # nothing was written: the reload done before still holds
        chain = Chain([Stage(WRITE, "master"), Stage(RELOAD, "master"), Stage(VERIFY, "master"),
                       Stage(WRITE, "master"), Stage(RELOAD, "master"), Stage(VERIFY, "master"),
                       Stage(SWITCH, "slave")])
        chain.done("ok")
        chain.done("ok")
        chain.done("ok")
        self.assertTrue(chain.saved_here("master"))
        chain.done("nothing")
        self.assertEqual(chain.current(), Stage(SWITCH, "slave"))
        self.assertTrue(chain.saved_here("master"))

    def test_nothing_written_skips_the_tables(self):
        chain = Chain(syncchain.plan("master", "slave", False, tables_there=True))
        chain.done("ok")                                   # SWITCH
        chain.done("nothing")                              # WRITE slave: no transplant
        self.assertIsNone(chain.current())
        self.assertTrue(chain.finished())
        self.assertFalse(chain.failed())

    def test_after_the_tables_nothing_and_ok_go_on_to_the_reload(self):
        for result in ("ok", "nothing"):
            with self.subTest(result=result):
                chain = Chain(syncchain.plan("master", "slave", False, tables_there=True))
                chain.done("ok")                           # SWITCH
                chain.done("ok")                           # WRITE slave
                self.assertEqual(chain.current(), Stage(TABLES, "slave"))
                chain.done(result)
                self.assertEqual(chain.current(), Stage(RELOAD, "slave"))
                chain.done("ok")
                self.assertTrue(chain.saved_here("slave"))
                self.assertEqual(chain.current(), Stage(VERIFY, "slave"))
        # a failed copy of the tables ends the chain before the reload
        chain = Chain(syncchain.plan("master", "slave", False, tables_there=True))
        chain.done("ok")
        chain.done("ok")
        chain.done("failed")
        self.assertTrue(chain.failed())
        self.assertIsNone(chain.current())
        self.assertFalse(chain.saved_here("slave"))

    def test_invalid_use_raises(self):
        chain = Chain(syncchain.plan("master", "slave", True))
        with self.assertRaises(ValueError):
            chain.done("bogus")
        with self.assertRaises(ValueError):
            chain.done("again")  # current is WRITE
        chain.done("ok")
        with self.assertRaises(ValueError):
            chain.done("nothing")  # current is RELOAD
        chain.done("failed")
        with self.assertRaises(ValueError):
            chain.done("ok")  # no current stage

    def test_invalid_use_leaves_chain_untouched(self):
        chain = Chain(syncchain.plan("master", "slave", True))
        with self.assertRaises(ValueError):
            chain.done("again")
        self.assertEqual(chain.current(), Stage(WRITE, "master"))


if __name__ == "__main__":
    unittest.main()
