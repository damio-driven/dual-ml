import dataclasses
import datetime
import json
import os
import tempfile
import unittest
from unittest import mock

from dualml import blockmap, pair
from dualml.sync.deals import Deal
from dualml.sync.usertables import OwnRows


def _full():
    return pair.Pair(
        a=3, b=7, born=True, born_on=datetime.date(2027, 3, 4), birth_stage="slave_done",
        b_digest="ab" * 32,
        pending=pair.Pending(role="slave", recipe="return", written_sha256="cd" * 32,
                             dump=12, version=5, b_digest="ef" * 32),
        blocked="reload_differs", blocked_detail="detail", base_sha256="12" * 32)


_REAL_OPEN = open


def unreadable(path: str, error: OSError | None = None):
    """A patch of `pair`'s `open`: opening `path` raises `error` (a sharing violation by
    default), every other file opens as usual. The file itself is not touched."""
    error = error or PermissionError(13, "file in uso da un altro processo")

    def fake_open(file, *args, **kwargs):
        if os.path.abspath(str(file)) == os.path.abspath(path):
            raise error
        return _REAL_OPEN(file, *args, **kwargs)
    return mock.patch.object(pair, "open", side_effect=fake_open, create=True)


def folder_state(folder: str) -> dict:
    """{name: bytes} of every file in `folder`: a call that changes nothing leaves it equal."""
    out = {}
    for name in sorted(os.listdir(folder)):
        full = os.path.join(folder, name)
        if os.path.isfile(full):
            with _REAL_OPEN(full, "rb") as f:
                out[name] = f.read()
        else:
            out[name] = None
    return out


class PairFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "coppia.json")

    # -- R30: a file that cannot be read now is not set aside ---------------------------
    def test_an_oserror_on_open_does_not_rename(self):
        p = _full()
        pair.save(p, self.path)
        before = folder_state(self.tmp.name)
        with unreadable(self.path):
            self.assertEqual(pair.load_full(self.path), (pair.Pair(), True, False))   # held
            self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))
            got, state, detail, reset = pair.load_state(self.path)
            self.assertEqual((got, state, reset), (pair.Pair(), pair.UNREADABLE, False))
            self.assertIn("file in uso", detail)
        self.assertEqual(folder_state(self.tmp.name), before)        # not renamed, not touched
        self.assertEqual(pair.load_checked(self.path), (p, False))     # the next start reads it

    def test_an_oserror_on_read_does_not_rename(self):
        pair.save(_full(), self.path)
        before = folder_state(self.tmp.name)

        class Failing:
            def __enter__(self): return self
            def __exit__(self, *exc): return False
            def read(self, *a): raise OSError(5, "errore di I/O")
        with mock.patch.object(pair, "open", return_value=Failing(), create=True):
            self.assertEqual(pair.load_state(self.path)[1], pair.UNREADABLE)
            self.assertEqual(pair.load_full(self.path), (pair.Pair(), True, False))
        self.assertEqual(folder_state(self.tmp.name), before)

    def test_load_state_sets_aside_only_content_that_is_not_a_pair(self):
        self.assertEqual(pair.load_state(self.path), (pair.Pair(), pair.MISSING, "", False))
        p = _full()
        pair.save(p, self.path)
        self.assertEqual(pair.load_state(self.path), (p, pair.OK, "", False))
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{rotto")
        got, state, _detail, _reset = pair.load_state(self.path)
        self.assertEqual((got, state), (pair.Pair(), pair.HELD))
        self.assertFalse(os.path.exists(self.path))
        self.assertTrue(os.path.exists(self.path + ".rotto"))
        self.assertEqual(pair.load_state(self.path)[:2], (pair.Pair(), pair.HELD))

    def test_peek_tells_five_states_and_touches_nothing(self):
        def peek():
            before = folder_state(self.tmp.name)
            got = pair.peek(self.path)
            self.assertEqual(folder_state(self.tmp.name), before)   # byte for byte, file and folder
            return got
        self.assertEqual(peek(), (None, pair.MISSING))
        p = _full()
        pair.save(p, self.path)
        self.assertEqual(peek(), (p, pair.OK))
        with unreadable(self.path):
            self.assertEqual(peek(), (None, pair.UNREADABLE))
        for bad in ("{rotto", "[1, 2]", '{"born": 1}', "\udcff".encode("utf-8", "surrogatepass")):
            with self.subTest(bad=bad):
                with open(self.path, "wb") as f:
                    f.write(bad.encode("utf-8") if isinstance(bad, str) else bad)
                self.assertEqual(peek(), (None, pair.INVALID))         # never renamed by peek
                self.assertTrue(os.path.exists(self.path))
                self.assertFalse(os.path.exists(self.path + ".rotto"))
        pair.save(p, self.path)
        with open(self.path + ".rotto", "w", encoding="utf-8") as f:
            f.write("{rotto")
        self.assertEqual(peek(), (None, pair.HELD))                    # a good file beside it: still held
        self.assertEqual(pair.peek_detail(self.path), (None, pair.HELD, ""))
        with unreadable(self.path, OSError(5, "errore di I/O")):
            os.remove(self.path + ".rotto")
            got, state, detail = pair.peek_detail(self.path)
        self.assertEqual((got, state), (None, pair.UNREADABLE))
        self.assertIn("errore di I/O", detail)

    def test_round_trip_all_fields(self):
        p = _full()
        pair.save(p, self.path)
        self.assertEqual(pair.load(self.path), p)
        q = pair.Pair(pending=pair.Pending("master", "birth", "00", 1, None, None))
        pair.save(q, self.path)
        self.assertEqual(pair.load(self.path), q)

    def test_missing_file_gives_empty_pair(self):
        self.assertEqual(pair.load(self.path), pair.Pair())

    def test_malformed_file_is_renamed_rotto(self):
        good = {"a": 1, "b": 2, "born": True, "born_on": "2027-03-04",
                "birth_stage": "slave_done", "b_digest": "x",
                "pending": {"role": "master", "recipe": "r", "written_sha256": "s",
                            "dump": 1, "version": None, "b_digest": None},
                "blocked": "write_failed", "blocked_detail": "d"}
        bad = {"a": "1", "b": 1.5, "born": 1, "born_on": 5, "birth_stage": "other",
               "b_digest": 3, "pending": "x", "blocked": 1, "blocked_detail": None}
        cases = [(k, v) for k, v in bad.items()]
        cases += [("pending", dict(good["pending"], dump="1")),
                  ("pending", dict(good["pending"], role=1)),
                  ("pending", {k: v for k, v in good["pending"].items() if k != "recipe"}),
                  ("born_on", "not a date"), ("a", True)]
        for key, value in cases:
            with self.subTest(key=key, value=value):
                with open(self.path, "w", encoding="utf-8") as f:
                    json.dump(dict(good, **{key: value}), f)
                self.assertEqual(pair.load(self.path), pair.Pair())
                self.assertFalse(os.path.exists(self.path))
                self.assertTrue(os.path.exists(self.path + ".rotto"))
                os.remove(self.path + ".rotto")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("[1, 2]")
        self.assertEqual(pair.load(self.path), pair.Pair())
        self.assertTrue(os.path.exists(self.path + ".rotto"))

    def test_load_checked_tells_a_broken_file(self):
        # M6: the caller learns that the file was set aside
        self.assertEqual(pair.load_checked(self.path), (pair.Pair(), False))     # missing
        p = _full()
        pair.save(p, self.path)
        self.assertEqual(pair.load_checked(self.path), (p, False))
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{rotto")
        self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))
        self.assertTrue(os.path.exists(self.path + ".rotto"))
        self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))      # the hold stays

    def test_rotto_on_disk_holds_after_restart(self):
        # Task 20: a restart finds no coppia.json but the .rotto beside it: still broken
        with open(self.path + ".rotto", "w", encoding="utf-8") as f:
            f.write("{rotto")
        self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))
        self.assertEqual(pair.load_full(self.path), (pair.Pair(), True, False))
        # whatever the path holds: a good file does not lift the hold, and stays where it is
        pair.save(_full(), self.path)
        self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))
        self.assertEqual(pair.load(self.path), pair.Pair())
        self.assertEqual(pair.load_checked(self.path)[1], True)
        with open(self.path + ".rotto", encoding="utf-8") as f:
            self.assertEqual(f.read(), "{rotto")                 # never touched or deleted

    def test_clear_broken_renames_to_the_first_free_number(self):
        pair.clear_broken(self.path)                             # nothing there: nothing to do
        self.assertEqual(os.listdir(self.tmp.name), [])
        for n, text in enumerate(("one", "two", "three"), 1):
            with open(self.path + ".rotto", "w", encoding="utf-8") as f:
                f.write(text)
            pair.clear_broken(self.path)
            self.assertFalse(os.path.exists(self.path + ".rotto"))
            self.assertEqual(pair.load_checked(self.path), (pair.Pair(), False))
            with open("%s.rotto.%d" % (self.path, n), encoding="utf-8") as f:
                self.assertEqual(f.read(), text)
        self.assertEqual(sorted(os.listdir(self.tmp.name)),
                         ["coppia.json.rotto.1", "coppia.json.rotto.2", "coppia.json.rotto.3"])

    def test_old_pair_file_drops_the_digest(self):
        # no `digest_unit`: written before 2851dc3, the digests are stale by construction
        p = _full()
        pair.save(p, self.path)
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        del raw["digest_unit"]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        loaded, broken, reset = pair.load_full(self.path)
        self.assertEqual((broken, reset), (False, True))
        self.assertIsNone(loaded.b_digest)
        self.assertIsNone(loaded.pending.b_digest)
        self.assertEqual(dataclasses.replace(loaded, b_digest=p.b_digest, pending=p.pending), p)
        pair.save(loaded, self.path)
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["digest_unit"], 2)
        self.assertEqual(pair.load_full(self.path), (loaded, False, False))
        self.assertEqual((pair.DIGEST_UNIT, loaded.digest_unit), (2, 2))

    def test_old_pair_file_without_a_digest_resets_nothing(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"a": 1, "b": 2, "born": True}, f)
        self.assertEqual(pair.load_full(self.path)[1:], (False, False))

    def test_file_of_a_newer_version_with_unknown_keys_loads(self):
        p = _full()
        pair.save(p, self.path)
        with open(self.path, encoding="utf-8") as f:
            d = json.load(f)
        d["future"] = {"x": 1}
        d["pending"]["extra"] = 1
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(d, f)
        self.assertEqual(pair.load(self.path), p)

    def test_after_restore_keeps_birth_drops_pending_block_and_digest(self):
        r = pair.after_restore(_full())
        self.assertEqual(r, pair.Pair(a=3, b=7, born=True, born_on=datetime.date(2027, 3, 4),
                                      birth_stage="slave_done"))

    def test_base_sha256_round_trip_and_old_files(self):
        p = pair.Pair(a=3, b=7, born=True, base_sha256="9a" * 32)
        pair.save(p, self.path)
        self.assertEqual(pair.load(self.path), p)
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(raw["base_sha256"], "9a" * 32)
        del raw["base_sha256"]                    # a pair born before the base existed
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        self.assertIsNone(pair.load(self.path).base_sha256)
        raw["base_sha256"] = 5
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))

    def test_pending_with_the_tables_round_trip_and_old_files(self):
        pend = pair.Pending("slave", "loop_slave", "cd" * 32, 12, 5, None,
                            region_sha256="ee" * 32, region_blocks=(3, 5, 7))
        p = pair.Pair(a=3, b=7, born=True, pending=pend)
        pair.save(p, self.path)
        self.assertEqual(pair.load(self.path), p)
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual((raw["pending"]["region_sha256"], raw["pending"]["region_blocks"]),
                         ("ee" * 32, [3, 5, 7]))
        # a pending of before the tables: no keys, no tables
        del raw["pending"]["region_sha256"], raw["pending"]["region_blocks"]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        self.assertEqual(pair.load(self.path).pending,
                         dataclasses.replace(pend, region_sha256=None, region_blocks=()))
        # malformed: the file is set aside
        for key, value in (("region_sha256", 5), ("region_blocks", "3"), ("region_blocks", [3, "5"]),
                           ("region_blocks", [3, True]), ("region_blocks", {"3": 1})):
            with self.subTest(key=key, value=value):
                bad = dict(raw, pending=dict(raw["pending"], **{key: value}))
                with open(self.path, "w", encoding="utf-8") as f:
                    json.dump(bad, f)
                self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))
                os.remove(self.path + ".rotto")

    def test_pending_records_the_slot_sha(self):
        # M1: the sha256 of the world's slot file when the write was recorded
        pend = pair.Pending("slave", "loop_slave", "cd" * 32, 12, 5, None, slot_sha256="5a" * 32)
        p = pair.Pair(a=3, b=7, born=True, pending=pend)
        pair.save(p, self.path)
        self.assertEqual(pair.load(self.path), p)
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(raw["pending"]["slot_sha256"], "5a" * 32)
        # a pending of before the field: no key, not known
        del raw["pending"]["slot_sha256"]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        self.assertEqual(pair.load(self.path).pending, dataclasses.replace(pend, slot_sha256=None))
        self.assertIsNone(pair.Pending("slave", "loop_slave", "cd" * 32, 12, 5, None).slot_sha256)
        # malformed: the file is set aside
        for value in (5, ["5a"], True):
            with self.subTest(value=value):
                bad = dict(raw, pending=dict(raw["pending"], slot_sha256=value))
                with open(self.path, "w", encoding="utf-8") as f:
                    json.dump(bad, f)
                self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))
                os.remove(self.path + ".rotto")

    def test_born_version_round_trip_and_old_files(self):
        p = pair.Pair(a=3, b=7, birth_stage="slave_done", born_version=41)
        pair.save(p, self.path)
        self.assertEqual(pair.load(self.path), p)
        with open(self.path, encoding="utf-8") as f:
            d = json.load(f)
        del d["born_version"]                         # a file of before this field
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(d, f)
        self.assertEqual(pair.load(self.path), dataclasses.replace(p, born_version=None))
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(dict(d, born_version="41"), f)
        self.assertEqual(pair.load(self.path), pair.Pair())  # a bad type: .rotto

    def test_after_restore_of_a_pair_not_born_forgets_its_birth_stage(self):
        half = pair.Pair(a=3, b=7, birth_stage="slave_done", born_version=41,
                         pending=pair.Pending("master", "birth_master", "00", 2, 42, None))
        self.assertEqual(pair.after_restore(half), pair.Pair(a=3, b=7, born_version=41))
        self.assertEqual(pair.after_restore(half, 50), pair.Pair(a=3, b=7, born_version=41))

    def test_after_restore_to_the_copy_before_the_birth_forgets_the_pair(self):
        born = dataclasses.replace(_full(), born_version=41)
        for version in (41, 40, 1):
            with self.subTest(version=version):
                self.assertEqual(pair.after_restore(born, version), pair.Pair())
        kept = pair.Pair(a=3, b=7, born=True, born_on=datetime.date(2027, 3, 4),
                         birth_stage="slave_done", born_version=41)
        self.assertEqual(pair.after_restore(born, 42), kept)
        # a number unknown on either side: as before
        self.assertEqual(pair.after_restore(born), kept)
        self.assertEqual(pair.after_restore(_full(), 1), pair.after_restore(_full()))

    def test_forget_gives_empty_pair(self):
        self.assertEqual(pair.forget(_full()), pair.Pair())


def _every_field_deal() -> Deal:
    """A deal with every field set once (values that no other field shares)."""
    return Deal(number=4, kind="swap", date=datetime.date(2026, 8, 10), player=179091,
                fee=-50_000_000, wage=50_000_000, contract_end=datetime.date(2029, 8, 31),
                months=6, loan_end=datetime.date(2026, 12, 31), other_player=184019,
                other_wage=60_000_000, other_contract_end=datetime.date(2030, 8, 31),
                option_fee=400_000_000, option_wage=40_000_000,
                option_end=datetime.date(2028, 8, 31), of_deal=2, release_fee=1_000_000,
                bonus_appearance=12_500, bonus_win=25_000, bonus_clean_sheet=37_500,
                solidarity=10, rows=OwnRows(b"\x01\x02", b"\xab", b""),
                other_rows=OwnRows(b"\xff" * 3, b"\x00", b"\x10\x20"), state="master_written",
                master_version=41, slave_version=42)


class DealsInThePairFileTests(unittest.TestCase):
    """Task 10: the deals between the two clubs and their counter in coppia.json."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "coppia.json")

    def with_deals(self):
        plain = Deal(2, "loan_ab", datetime.date(2026, 10, 3), 170711, 20_000_000)
        return pair.Pair(a=3, b=7, born=True, deals=(plain, _every_field_deal()), next_deal=5)

    def raw(self):
        pair.save(self.with_deals(), self.path)
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def test_pair_round_trip_with_deals_and_rows(self):
        p = self.with_deals()
        pair.save(p, self.path)
        self.assertEqual(pair.load_checked(self.path), (p, False))
        raw = self.raw()
        self.assertEqual(raw["next_deal"], 5)
        plain, full = raw["deals"]
        self.assertEqual(set(full), {f.name for f in dataclasses.fields(Deal)})
        self.assertEqual(set(plain), set(full))                # every field, null where not set
        self.assertEqual((plain["rows"], plain["other_rows"], plain["state"], plain["master_version"]),
                         (None, None, "new", None))
        self.assertEqual(full["rows"], {"dev": "0102", "hist": "ab", "points": ""})
        self.assertEqual(full["other_rows"], {"dev": "ffffff", "hist": "00", "points": "1020"})
        self.assertEqual((full["date"], full["contract_end"], full["option_end"]),
                         ("2026-08-10", "2029-08-31", "2028-08-31"))
        self.assertEqual((full["master_version"], full["slave_version"], full["fee"]),
                         (41, 42, -50_000_000))
        self.assertEqual(pair.Pair(), pair.Pair(deals=(), next_deal=1))

    def test_old_pair_file_without_deals_loads_with_none(self):
        raw = self.raw()
        del raw["deals"], raw["next_deal"]                    # a file of before the deals
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        p = pair.load(self.path)
        self.assertEqual((p.deals, p.next_deal), ((), 1))
        self.assertEqual(p, dataclasses.replace(self.with_deals(), deals=(), next_deal=1))

    def test_malformed_deal_is_rotto(self):
        raw = self.raw()
        full = raw["deals"][1]

        def deal(**kw):
            return [raw["deals"][0], dict(full, **kw)]
        cases = {
            "deals not a list": dict(deals={"4": full}),
            "deals a string": dict(deals="x"),
            "deals null": dict(deals=None),
            "a deal not an object": dict(deals=[5]),
            "number a string": dict(deals=deal(number="4")),
            "player a float": dict(deals=deal(player=1.5)),
            "fee missing": dict(deals=[raw["deals"][0], {k: v for k, v in full.items() if k != "fee"}]),
            "kind missing": dict(deals=[raw["deals"][0], {k: v for k, v in full.items() if k != "kind"}]),
            "wage a string": dict(deals=deal(wage="1")),
            "months a bool": dict(deals=deal(months=True)),
            "master_version a string": dict(deals=deal(master_version="41")),
            "slave_version a float": dict(deals=deal(slave_version=4.0)),
            "rows a string": dict(deals=deal(rows="0102")),
            "rows without points": dict(deals=deal(rows={"dev": "01", "hist": "02"})),
            "rows with a number": dict(deals=deal(rows={"dev": 1, "hist": "02", "points": ""})),
            "kind unknown": dict(deals=deal(kind="transfer")),
            "state unknown": dict(deals=deal(state="pending")),
            "state a number": dict(deals=deal(state=1)),
            "date missing": dict(deals=deal(date=None)),
            "date not ISO": dict(deals=deal(date="10/08/2026")),
            "date basic ISO": dict(deals=deal(date="20260810")),
            "date not a day": dict(deals=deal(date="2026-02-30")),
            "loan_end a number": dict(deals=deal(loan_end=20261231)),
            "other_contract_end not ISO": dict(deals=deal(other_contract_end="2030-8-31")),
            "hex odd": dict(deals=deal(rows={"dev": "abc", "hist": "", "points": ""})),
            "hex not hex": dict(deals=deal(other_rows={"dev": "zz", "hist": "", "points": ""})),
            "hex with a space": dict(deals=deal(rows={"dev": "01 02", "hist": "", "points": ""})),
            "number zero": dict(deals=deal(number=0)),
            "number negative": dict(deals=deal(number=-4)),
            "number twice": dict(deals=deal(number=2)),
            "number at next_deal": dict(deals=deal(number=5)),
            "number above next_deal": dict(deals=deal(number=9)),
            "number a bool": dict(deals=[dict(raw["deals"][0], number=True)]),
            "next_deal zero": dict(next_deal=0, deals=[]),
            "next_deal negative": dict(next_deal=-1, deals=[]),
            "next_deal a string": dict(next_deal="5"),
            "next_deal a bool": dict(next_deal=True, deals=[]),
            "next_deal a float": dict(next_deal=5.0),
            "next_deal null": dict(next_deal=None),
        }
        for name, change in cases.items():
            with self.subTest(name):
                with open(self.path, "w", encoding="utf-8") as f:
                    json.dump(dict(raw, **change), f)
                self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))
                self.assertTrue(os.path.exists(self.path + ".rotto"))
                os.remove(self.path + ".rotto")
        # the same file without the change loads (the cases above are what breaks it)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        self.assertEqual(pair.load_checked(self.path), (self.with_deals(), False))

    def test_after_restore_carries_the_deals_unchanged(self):
        # R50: R41's deal rule (drop or roll back by version) is Task 14's; until then
        # every restore that keeps the pair keeps the deals and the counter as they are
        p = dataclasses.replace(self.with_deals(), born_version=10, birth_stage="slave_done")
        p = pair.with_base(pair.with_base(p, S1, 20), S2, 30)
        for version, newest, partial in ((None, None, False), (35, None, False), (30, 40, False),
                                         (25, 40, True), (11, None, True), (None, None, True)):
            with self.subTest(version=version, newest=newest, partial=partial):
                r = pair.after_restore(p, version, newest, partial)
                self.assertTrue(r.born)
                self.assertEqual((r.deals, r.next_deal), (p.deals, 5))
        half = dataclasses.replace(p, born=False)            # a pair not born: kept too
        self.assertEqual(pair.after_restore(half, 50).deals, p.deals)
        # the copy before the birth, and a forget: nothing of the pair holds
        for version in (10, 3):
            with self.subTest(version=version):
                self.assertEqual(pair.after_restore(p, version), pair.Pair())
        self.assertEqual(pair.forget(p), pair.Pair())
        self.assertEqual((pair.Pair().deals, pair.Pair().next_deal), ((), 1))


S1, S2, S3, S4 = "11" * 32, "22" * 32, "33" * 32, "44" * 32


class BaseFollowsRestoreTests(unittest.TestCase):
    """Ruling R10: every base records the backup version made before its write; a
    restore makes current the base with the greatest version below the copy restored."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "coppia.json")

    def three(self):
        p = pair.Pair(a=3, b=7, born=True)
        for sha, version in ((S1, 10), (S2, 20), (S3, 30)):
            p = pair.with_base(p, sha, version)
        return p

    def test_with_base_records_the_version_and_makes_it_current(self):
        p = self.three()
        self.assertEqual((p.base_sha256, p.bases), (S3, ((10, S1), (20, S2), (30, S3))))
        # a base with no backup version: current, but no restore can find a base any more
        self.assertEqual(pair.with_base(p, S4, None), dataclasses.replace(p, base_sha256=S4, bases=()))

    def test_restore_of_the_last_copy_gives_the_base_before_it(self):
        p = self.three()
        # the copy made before the last transplant, or any later one before the next
        for version, want in ((30, S2), (25, S2), (21, S2), (20, S1), (11, S1), (31, S3), (99, S3)):
            with self.subTest(version=version):
                self.assertEqual(pair.after_restore(p, version).base_sha256, want)
        r = pair.after_restore(p, 30)
        self.assertEqual(r.bases, ((10, S1), (20, S2), (30, None)))   # S3 dropped from the pair
        self.assertEqual(pair.after_restore(p, 20).bases, ((10, S1), (20, None)))

    def test_restore_older_than_every_base_or_unknown_gives_no_base(self):
        p = self.three()
        for version in (10, 3, None):
            with self.subTest(version=version):
                r = pair.after_restore(p, version)
                self.assertIsNone(r.base_sha256)
                self.assertEqual(pair.after_restore(r, 99).base_sha256, None)

    def test_a_copy_of_the_abandoned_future_gives_no_base(self):
        # restored 20 while 30 was the base: 21..40 (40 the "prima del ripristino" copy)
        # belong to the world left behind; its bases S2 and S3 are gone, so they give none
        p = pair.after_restore(self.three(), 20, newest=40)
        self.assertEqual((p.base_sha256, p.bases), (S1, ((10, S1), (20, None), (40, S1))))
        for version, want in ((20, S1), (25, None), (31, None), (40, None), (41, S1)):
            with self.subTest(version=version):
                self.assertEqual(pair.after_restore(p, version).base_sha256, want)
        # with no base dropped the restored world and the one left behind share S3
        p = pair.after_restore(self.three(), 35, newest=40)
        self.assertEqual(p.bases, ((10, S1), (20, S2), (30, S3), (40, S3)))
        self.assertEqual([pair.after_restore(p, v).base_sha256 for v in (35, 38, 40, 41)],
                         [S3, S3, S3, S3])
        # a new base after the restore
        p = pair.with_base(pair.after_restore(self.three(), 20, newest=40), S4, 45)
        self.assertEqual([pair.after_restore(p, v).base_sha256 for v in (41, 45, 46)], [S1, S1, S4])

    def test_bases_no_backup_can_need_are_pruned(self):
        p = self.three()
        # backups 10..30 rotated away: 31..35 listed, all after the base of version 30
        q = pair.with_base(p, S4, 40, listed=[45, 40, 35, 31])
        self.assertEqual(q.bases, ((30, S3), (40, S4)))
        # every listed version keeps the base with the greatest version below it
        q = pair.with_base(p, S4, 40, listed=[40, 22, 21, 15])
        self.assertEqual(q.bases, ((10, S1), (20, S2), (30, S3), (40, S4)))
        # R16: only a prefix goes (below the entry the oldest listed copy needs): a
        # listing that misses a middle copy (its meta.json locked a moment) keeps its base
        q = pair.with_base(p, S4, 40, listed=[41, 40, 15])
        self.assertEqual(q.bases, ((10, S1), (20, S2), (30, S3), (40, S4)))
        self.assertEqual(pair.after_restore(q, 25).base_sha256, S2)    # copy 25 readable again
        q = pair.with_base(p, S4, 40, listed=[41, 40, 35, 21])
        self.assertEqual(q.bases, ((20, S2), (30, S3), (40, S4)))
        # markers are kept from that entry up
        r = pair.with_base(pair.after_restore(p, 20, newest=40), S4, 45, listed=[45, 41, 25])
        self.assertEqual(r.bases, ((20, None), (40, S1), (45, S4)))
        for listed in ([41, 40, 15], [41, 40, 35, 31]):
            q = pair.with_base(p, S4, 40, listed=listed)
            for v in listed:
                self.assertEqual(pair.after_restore(q, v).base_sha256,
                                 pair.after_restore(pair.with_base(p, S4, 40), v).base_sha256)
        # no listing (it could not be read): nothing is pruned
        self.assertEqual(len(pair.with_base(p, S4, 40).bases), 4)

    def test_a_one_slot_restore_never_guesses_the_base(self):
        # R16: a one-slot restore that drops a base: no base (markers kept)
        p = self.three()
        r = pair.after_restore(p, 30, newest=40, partial=True)
        self.assertEqual((r.base_sha256, r.bases), (None, ((10, S1), (20, S2), (30, None), (40, None))))
        self.assertIsNone(pair.after_restore(p, 30, partial=True).base_sha256)
        # nothing dropped (a copy after the last transplant): the base stays
        r = pair.after_restore(p, 35, newest=40, partial=True)
        self.assertEqual(r, pair.after_restore(p, 35, newest=40))
        self.assertEqual(r.base_sha256, S3)

    def test_bases_round_trip_and_a_malformed_entry_is_rotto(self):
        p = pair.after_restore(self.three(), 20, newest=40)
        pair.save(p, self.path)
        self.assertEqual(pair.load(self.path), p)
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(raw["bases"], [[10, S1], [20, None], [40, S1]])
        for bad in ("x", [[10]], [["10", S1]], [[10, 5]], [[True, S1]], [[20, S1], [10, S2]],
                    [[10, S1], [10, S2]], [10, S1], [{"version": 10}]):
            with self.subTest(bad=bad):
                with open(self.path, "w", encoding="utf-8") as f:
                    json.dump(dict(raw, bases=bad), f)
                self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))
                os.remove(self.path + ".rotto")

    def test_an_old_pair_file_keeps_its_base_until_a_restore(self):
        p = pair.Pair(a=3, b=7, born=True, base_sha256=S1)
        pair.save(p, self.path)
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        del raw["bases"]                              # a file of before the versions
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        old = pair.load(self.path)
        self.assertEqual((old.base_sha256, old.bases), (S1, ()))
        for version in (None, 5, 500):
            with self.subTest(version=version):
                self.assertIsNone(pair.after_restore(old, version).base_sha256)


class BaseStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.written = pair.WrittenStore(self.tmp.name)

    def block(self, n):
        return bytes([n]) * blockmap.SIZE

    def test_one_file_per_base_next_to_the_written_block(self):
        base = pair.base_store(self.written)
        one, two = base.save(self.block(1)), base.save(self.block(2))
        self.written.save(self.block(3))
        self.assertEqual(sorted(os.listdir(self.tmp.name)),
                         sorted(["base-%s.bin.z" % one, "base-%s.bin.z" % two, "scritto.bin.z"]))
        self.assertEqual((base.load(one), base.load(two)), (self.block(1), self.block(2)))
        self.written.clear()                          # clearing the written block keeps the bases
        self.assertEqual(base.load(one), self.block(1))
        self.assertIsNone(base.load("0" * 64))
        self.assertIsNone(base.load("../scritto"))   # never a path out of a hash
        self.assertIsNone(pair.base_store(object()))     # a store with no folder: no base

    def test_prune_keeps_the_bases_named(self):
        base = pair.base_store(self.written)
        one, two = base.save(self.block(1)), base.save(self.block(2))
        self.written.save(self.block(3))
        base.prune({two})
        self.assertEqual(sorted(os.listdir(self.tmp.name)), sorted(["base-%s.bin.z" % two, "scritto.bin.z"]))
        self.assertIsNone(base.load(one))

    def test_the_base_of_an_old_pair_file_is_read_from_its_one_file(self):
        sha = pair.WrittenStore(self.tmp.name, pair.BASE_NAME).save(self.block(4))
        base = pair.base_store(self.written)
        self.assertEqual(base.load(sha), self.block(4))
        base.prune({sha})                             # still the base: kept
        self.assertEqual(base.load(sha), self.block(4))
        new = base.save(self.block(5))
        base.prune({new})
        self.assertEqual(os.listdir(self.tmp.name), ["base-%s.bin.z" % new])


class WrittenStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = pair.WrittenStore(self.tmp.name)

    def test_written_store_round_trip(self):
        block = bytes(range(256)) * (blockmap.SIZE // 256) + bytes(blockmap.SIZE % 256)
        sha = self.store.save(block)
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "scritto.bin.z")))
        self.assertEqual(self.store.load(sha), block)
        other = b"\x01" * blockmap.SIZE
        sha2 = self.store.save(other)
        self.assertEqual(self.store.load(sha2), other)
        self.assertIsNone(self.store.load(sha))
        self.store.clear()
        self.assertIsNone(self.store.load(sha2))
        self.store.clear()

    def test_written_store_wrong_hash_is_none(self):
        self.store.save(b"\x02" * blockmap.SIZE)
        self.assertIsNone(self.store.load("0" * 64))
        self.assertIsNone(pair.WrittenStore(os.path.join(self.tmp.name, "none")).load("0" * 64))

    def test_the_stores_of_the_tables_sit_next_to_the_written_block(self):
        from dualml.sync import layout as L
        region = b"\x05" * L.REGION_SIZE
        tables, before = pair.tables_store(self.store), pair.tables_before_store(self.store)
        self.assertEqual((tables.root, tables.name), (self.tmp.name, "tabelle.bin.z"))
        self.assertEqual((before.root, before.name), (self.tmp.name, "tabelle_prima.bin.z"))
        sha = tables.save(region)
        self.assertEqual(tables.load(sha), region)
        before.save(b"\x06" * L.REGION_SIZE)
        self.assertEqual(tables.load(sha), region)           # one file each
        self.assertIsNone(self.store.load(sha))               # not the block's store
        # a store in memory has no folder: no tables store
        self.assertIsNone(pair.tables_store(object()))
        self.assertIsNone(pair.tables_before_store(object()))

    def test_written_store_no_temp_left_after_a_failed_write(self):
        with mock.patch("os.replace", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                self.store.save(b"\x03" * blockmap.SIZE)
        self.assertEqual(os.listdir(self.tmp.name), [])


if __name__ == "__main__":
    unittest.main()
