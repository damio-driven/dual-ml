import datetime
import hashlib
import os
import unittest
import zlib
from unittest import mock

from dualml import blockmap as bm
from dualml.sync import clubs, layout
from tests import golden, syncfake

REQUIRED = [
    "birth_slave_diff", "birth_master_diff", "birth_slave_brentford",
    "birth_slave_same", "birth_master_same",
    "loop_same_date_diff_r3", "loop_same_date_same", "loop_jump_keep_b", "loop_jump_clash",
    "return_league_diff_r3", "return_league_same", "return_cup_with_cupfix",
    "stops_6a", "stops_6b",
    "undo_ai_jan_s13", "undo_ai_jan_s14",
    "deal_s8_d1", "deal_s8_d2", "deal_s8_d3", "deal_s8_d4", "deal_s8_d5",
    "deal_s11_franca", "deal_s13_loan",
    "deal_s8_slave", "deal_s11_rows",
    "tables_copy_s14", "tables_skip_s13",
    "season_t3_s13",
    "deal_s8_loan6", "deal_s8_option_m", "deal_s8_slave_loans", "deal_s8_option_s",
    "deal_s18_loan_ba", "deal_s18_option_m", "deal_s18_option_s",
    "market_r167_windass", "market_q7r2_carry",
    # T13, Task 17: the season change of the pair (stage 17 same league, stage 20 different leagues)
    "season_t1_s17", "tables_change_s17", "season_w_s20", "season_master_s20", "tables_change_s20",
]
DUMP_CASES = [c for c in REQUIRED if not c.startswith("stops_")]
BLOCK_KINDS = ("block", "undo", "deal_master", "deal_slave", "season", "season_master", "market")
COMMON_KEYS = {"id", "kind", "source", "tool", "sha256"}
KIND_KEYS = {
    "undo": {"live_before", "written", "slave", "base", "a", "b", "same_league"},
    "deal_master": {"live_before", "written", "slave", "a", "b", "deal", "template"},
    "deal_slave": {"live_before", "written", "master", "a", "b", "rows_from", "template"},
    "region": {"master", "live_before", "written", "reloaded", "verdicts"},
    "season": {"master", "live_before", "written", "reloaded", "a", "b"},
    # T13: the master's league leg: `season_block` is the slave's season block (the input)
    "season_master": {"season_block", "live_before", "written", "reloaded", "a", "b"},
    # R167: the owner's real pair, DualML's own base and snapshots (b-market-design.md sec 0)
    "market": {"base", "master", "slave", "a", "b", "same_league"},
}
DEAL_KEYS = {"kind", "player", "fee", "wage", "contract_end", "loan_end", "other_player",
             "other_wage", "other_contract_end"}
DEAL_OPTIONAL_KEYS = {"months", "option_fee", "option_wage", "option_end", "loan"}
DEAL_KINDS = ("sale_ab", "sale_ba", "swap", "loan_ab", "loan_ba", "option")
REGION_SIZE = 0x3B0000
ROLES = ("master", "slave", "live_before", "written", "reloaded")


class ManifestTest(unittest.TestCase):
    def test_all_required_cases_are_listed(self):
        self.assertEqual([c["id"] for c in golden.cases()], REQUIRED)

    def test_entries_have_the_documented_fields(self):
        keys = {"id", "recipe", "source", "tool", "master", "slave", "live_before", "written",
                "reloaded", "a", "b", "same_league", "sha256"}
        for c in golden.cases():
            with self.subTest(c["id"]):
                kind = c.get("kind", "block")
                if kind == "block":
                    self.assertLessEqual(keys, set(c))
                    self.assertIsInstance(c["same_league"], bool)
                    self.assertNotEqual(c["a"], c["b"])
                    continue
                self.assertLessEqual(COMMON_KEYS | KIND_KEYS[kind], set(c))
                if "a" in KIND_KEYS[kind]:
                    self.assertNotEqual(c["a"], c["b"])
                if kind == "undo":
                    self.assertIsInstance(c["same_league"], bool)
                if kind == "deal_master":
                    self.check_deal(c["deal"])
                if kind == "deal_slave":
                    self.assertIsInstance(c["rows_from"], dict)
                    if "deals" in c:
                        self.assertIsInstance(c["deals"], list)
                        self.assertTrue(c["deals"])
                        for d in c["deals"]:
                            self.check_deal(d)
                    if not c["rows_from"]:       # {} only when every deal moves no rows
                        self.assertIn("deals", c)
                        self.assertTrue(all(d["kind"] == "option" for d in c["deals"]))
                if kind == "region":
                    self.assertTrue(c["verdicts"])

    def test_season_cases_carry_no_unknown_key(self):
        """T13: a "season" case holds the documented fields and, besides, `base` (the block the
        slave received at 30/06), `tool_entry` and `note`; a "season_master" case no extra."""
        extra = {"season": {"base", "tool_entry", "note"}, "season_master": {"note"}}
        for kind, more in extra.items():
            for c in golden.cases(kind):
                with self.subTest(c["id"]):
                    self.assertLessEqual(set(c), COMMON_KEYS | KIND_KEYS[kind] | more)

    def check_deal(self, d, nested=False):
        """A deal object: every DEAL_KEYS key, only the optional keys besides; `loan` only
        on an `option`, itself a loan with its option set and no `loan` of its own."""
        self.assertIsInstance(d, dict)
        self.assertLessEqual(DEAL_KEYS, set(d))
        self.assertLessEqual(set(d), DEAL_KEYS | DEAL_OPTIONAL_KEYS)
        self.assertIn(d["kind"], DEAL_KINDS)
        if nested:
            self.assertIn(d["kind"], ("loan_ab", "loan_ba"))
            self.assertNotIn("loan", d)
            for key in ("option_fee", "option_wage", "option_end"):
                self.assertIsNotNone(d.get(key), key)
        elif "loan" in d:
            self.assertEqual(d["kind"], "option")
            self.check_deal(d["loan"], nested=True)

    def test_check_deal_refuses_what_the_manifest_must_not_hold(self):
        loan = {k: None for k in DEAL_KEYS} | {"kind": "loan_ab", "player": 1, "fee": 1,
                                               "option_fee": 1, "option_wage": 1, "option_end": "x"}
        option = {k: None for k in DEAL_KEYS} | {"kind": "option", "player": 1, "fee": 1, "loan": loan}
        self.check_deal(option)
        for name, bad in (("a key missing", {k: v for k, v in option.items() if k != "wage"}),
                          ("an unknown key", option | {"date": "2026-10-03"}),
                          ("an unknown kind", option | {"kind": "transfer"}),
                          ("a loan on a sale", option | {"kind": "sale_ab"}),
                          ("a loan that is no loan", option | {"loan": loan | {"kind": "swap"}}),
                          ("a loan without its option", option | {"loan": loan | {"option_end": None}}),
                          ("a loan with a loan", option | {"loan": loan | {"loan": loan}})):
            with self.subTest(name):
                with self.assertRaises(AssertionError):
                    self.check_deal(bad)

    def test_swap_roles(self):
        """D3: 179091 goes A -> B on his terms at B; 184019 goes B -> A on his terms at A."""
        d = golden.case("deal_s8_d3")["deal"]
        self.assertEqual((d["kind"], d["player"], d["other_player"], d["fee"]),
                         ("swap", 179091, 184019, 100000000))
        self.assertEqual((d["wage"], d["contract_end"]), (50000000, "2029-08-31"))
        self.assertEqual((d["other_wage"], d["other_contract_end"]), (60000000, "2030-08-31"))
        self.assertIn("179091", golden.case("deal_s8_slave")["rows_from"])

    def test_cases_of_a_kind(self):
        self.assertEqual([c["id"] for c in golden.cases("region")],
                         ["tables_copy_s14", "tables_skip_s13", "tables_change_s17", "tables_change_s20"])
        self.assertEqual([c["id"] for c in golden.cases("undo")],
                         ["undo_ai_jan_s13", "undo_ai_jan_s14"])
        self.assertEqual(len(golden.cases("block")), 14)
        self.assertEqual([c["id"] for c in golden.cases("season")],
                         ["season_t3_s13", "season_t1_s17", "season_w_s20"])
        self.assertEqual([c["id"] for c in golden.cases("season_master")], ["season_master_s20"])
        self.assertEqual([c["id"] for c in golden.cases("market")],
                         ["market_r167_windass", "market_q7r2_carry"])
        self.assertEqual(golden.cases(None), golden.cases())
        self.assertEqual(golden.cases("no-such-kind"), [])

    def test_unknown_case(self):
        with self.assertRaises(KeyError):
            golden.case("nope")

    def test_every_manifest_case_is_available(self):
        """Without the golden data the recipes are not proven: fail, unless allowed."""
        if os.environ.get("DUALML_GOLDEN") == "optional":
            self.skipTest("DUALML_GOLDEN=optional: golden cases may be absent")
        self.assertEqual(golden.unavailable(), [],
                         "golden cases not available on this checkout; copy the dumps into "
                         "tests/golden_data or set DUALML_GOLDEN=optional")

    def test_unavailable_sees_a_missing_dump(self):
        golden.cases()                       # the manifest is read (and cached) first
        with mock.patch.object(golden, "DATA", golden.DATA / "no-such-folder"):
            self.assertEqual(golden.unavailable(), DUMP_CASES)

    def test_spike_dir_holds_the_exploration(self):
        d = golden.spike_dir()
        if d is None:
            self.skipTest("spike folder not found")
        self.assertTrue((d / "stage-9-report.md").is_file())


class DumpCaseTest(unittest.TestCase):
    def cases(self, kinds=BLOCK_KINDS):
        for cid in DUMP_CASES:
            if golden.case(cid).get("kind", "block") not in kinds:
                continue
            with self.subTest(cid):
                if not golden.available(cid):
                    self.skipTest("%s not available" % cid)
                yield golden.case(cid)

    def test_files_load_with_the_recorded_hash_and_are_consistent(self):
        for c in self.cases():
            if c.get("kind", "block") == "block":
                self.assertEqual(len(c["sha256"]),
                                 len({c[r] for r in ROLES + ("after_clubb",) if c.get(r)}))
            for name, digest in c["sha256"].items():
                blk = golden.load(name)
                self.assertEqual(len(blk), bm.SIZE, name)
                self.assertEqual(hashlib.sha256(blk).hexdigest(), digest, name)
                self.assertTrue(bm.is_consistent(blk), name)

    def test_region_files_have_the_region_size_and_magic(self):
        for c in self.cases(("region",)):
            self.assertEqual(len(c["sha256"]), len({c[r] for r in ROLES if c.get(r)}))
            for name, digest in c["sha256"].items():
                blk = golden.load(name)
                self.assertEqual(len(blk), REGION_SIZE, name)
                self.assertEqual(hashlib.sha256(blk).hexdigest(), digest, name)
                self.assertEqual(int.from_bytes(blk[8:12], "little"), 0x003AFFE0, name)

    def test_user_club_of_every_file_follows_its_world(self):
        for c in self.cases(("block",)):
            if c["target"] == "slave":
                # master is the input, the slave is written
                self.assertIsNotNone(c["master"])
                self.assertIsNone(c["slave"])
                own, other_role, other = "b", "master", "a"
            else:
                self.assertEqual(c["target"], "master")
                self.assertIsNotNone(c["slave"])
                self.assertIsNone(c["master"])
                own, other_role, other = "a", "slave", "b"
            for role in ("live_before", "written", "reloaded", "after_clubb"):
                if c.get(role):
                    self.assertEqual(bm.user_club_token(golden.load(c[role])), c[own], role)
            self.assertEqual(bm.user_club_token(golden.load(c[other_role])), c[other])

    def test_a_write_changes_the_block_and_never_goes_back_in_time(self):
        for c in self.cases(("block",)):
            before, written = golden.load(c["live_before"]), golden.load(c["written"])
            self.assertNotEqual(before, written)
            self.assertGreaterEqual(bm.current_date(written), bm.current_date(before))

    def test_cup_case_chain_clubb_then_cupfix(self):
        if not golden.available("return_cup_with_cupfix"):
            self.skipTest("not available")
        c = golden.case("return_cup_with_cupfix")
        pre, mid, post = (golden.load(c[k]) for k in ("live_before", "after_clubb", "written"))
        self.assertEqual(bm.current_date(pre), bm.current_date(post))
        self.assertEqual(len({pre, mid, post}), 3)

        def changed(x, y):
            return sum(hi - lo for lo, hi in syncfake.diff_ranges(x, y))
        self.assertEqual(changed(mid, post), 8)   # cupfix writes 8 bytes
        self.assertGreater(changed(pre, mid), 8)  # clubb writes the players

    def test_the_jump_cases_really_jump(self):
        for cid, days in (("loop_jump_keep_b", 3), ("loop_jump_clash", 12)):
            with self.subTest(cid):
                if not golden.available(cid):
                    self.skipTest("%s not available" % cid)
                c = golden.case(cid)
                d0 = bm.current_date(golden.load(c["live_before"]))
                d1 = bm.current_date(golden.load(c["written"]))
                self.assertEqual((d1 - d0).days, days)
                self.assertEqual(d1, bm.current_date(golden.load(c["master"])))

    def test_the_blocks_labelled_with_the_old_tools_entry(self):
        # F-10 (F-9 review m-2): the golden blocks that hold a squad entry a tool wrote, not
        # the game (Ciocci at Bologna as 0x000056AF after the spike's pqundo of stage 13; the
        # F-9 review's scan of every golden block found no other). Each case says so in
        # "tool_entry"; every other golden block holds no such entry (F-10 review m-2, below)
        labels = {c["id"]: c["tool_entry"] for c in golden.cases() if "tool_entry" in c}
        self.assertEqual({cid: t["blocks"] for cid, t in labels.items()}, {
            "undo_ai_jan_s13": ["s13_U1_undo_written"],
            "season_t3_s13": ["s13_m3_0710_first", "s13_T3_pre", "s13_T3_written", "s13_s18_0710_T3_reload"],
            "season_t1_s17": ["s17_m17_0710_first", "s17_S_T1_pre", "s17_S_T1_written", "s17_s18_0710_T1_reload",
                              "s17_s18_0630_synced_written"]})
        labelled = {}
        for cid, t in labels.items():
            c = golden.case(cid)
            self.assertLessEqual(set(t["blocks"]), set(c["sha256"]), cid)
            self.assertIn("carries the old tool's entry", t["note"])
            for name in t["blocks"]:
                labelled[name] = {(t["club"], t["player"], t["entry"])}
        # a case that lists a labelled block labels it
        for c in golden.cases():
            for name in set(c.get("sha256", ())) & set(labelled):
                self.assertIn(name, c.get("tool_entry", {}).get("blocks", ()), c["id"])
        # F-10 review m-2: every golden block on disk, in a case or not, is read. A squad
        # entry the game would not write (its u32 is not the record word of its slot, or
        # its slot is past the last record) is a tool-made entry: a block carries one only
        # where it is labelled, exactly that one; a block not labelled carries none
        files = sorted(golden.DATA.glob("*.bin.z"))
        if not files:
            self.skipTest("no golden block on this checkout")
        regions = {n for c in golden.cases("region") for n in c["sha256"]}
        for path in files:
            name = path.name[:-len(".bin.z")]
            with self.subTest(name):
                blk = zlib.decompress(path.read_bytes())    # not golden.load: its cache is left alone
                if len(blk) != bm.SIZE:
                    self.assertIn(name, regions)            # a tables-region file: no squad list
                    continue
                carried = set()
                for club in bm.clubs(blk):
                    for word, player in clubs.squad_words(blk, club):
                        slot = word & layout.SQUAD_SLOT_MASK
                        if slot >= layout.PLAYER_COUNT or clubs.record_word(blk, slot) != word:
                            carried.add((club, player, word))
                self.assertEqual(carried, labelled.get(name, set()))
                for club, player, entry in carried:
                    # his record word names that slot: it differs from the entry only in the high half
                    self.assertIsNotNone(clubs.record_word(blk, entry & layout.SQUAD_SLOT_MASK), name)

    def test_slow_decorator_skips_only_with_the_switch(self):
        ran = []

        @golden.slow
        def body():
            ran.append(True)
        for value, runs in ((None, True), ("skip", False), ("run", True)):
            with self.subTest(DUALML_SLOW=value):
                ran.clear()
                env = {k: v for k, v in os.environ.items() if k != "DUALML_SLOW"}
                if value is not None:
                    env["DUALML_SLOW"] = value
                with mock.patch.dict(os.environ, env, clear=True):
                    if runs:
                        body()
                    else:
                        with self.assertRaises(unittest.SkipTest):
                            body()
                self.assertEqual(ran, [True] if runs else [])

    def test_needs_decorator(self):
        ran = []

        @golden.needs("birth_slave_diff")
        def body():
            ran.append(True)
        body()
        self.assertEqual(ran, [True] if golden.available("birth_slave_diff") else [])


class StopsTest(unittest.TestCase):
    def test_stop_lists(self):
        for cid, folder, n in (("stops_6a", "dumps6", 349), ("stops_6b", "dumps6b", 529)):
            with self.subTest(cid):
                if not golden.available(cid):
                    self.skipTest("spike folder not found")
                self.assertEqual(golden.case(cid)["folder"], folder)
                files = golden.stop_files(cid)
                self.assertEqual([p.name[:4] for p, _ in files], ["%04d" % i for i in range(n)])
                for p, iso in files:
                    self.assertTrue(p.is_file(), p)
                    self.assertEqual(p.name[5:13], iso.replace("-", ""))
                    datetime.date.fromisoformat(iso)

    def test_stop_lists_span_what_the_reports_say(self):
        a = golden.case("stops_6a")["files"]
        self.assertEqual((a[0]["date"], a[-1]["date"]), ("2026-08-01", "2027-09-08"))
        self.assertEqual(golden.case("stops_6b")["files"][0]["date"], "2026-08-31")


if __name__ == "__main__":
    unittest.main()
