import contextlib
import dataclasses
import datetime
import json
import os
import tempfile
import unittest
from unittest import mock

from dualml import blockmap, fileio, pair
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
_REAL_SLEEP = fileio.time.sleep


@contextlib.contextmanager
def unreadable(path: str, error: OSError | None = None):
    """A patch of the `open` the pair file is read with (`fileio`, F-5): opening `path`
    raises `error` (a sharing violation by default, retried with no real wait), every
    other file opens as usual. The file itself is not touched."""
    error = error or PermissionError(13, "file in uso da un altro processo")
    refused = [False]

    def fake_open(file, *args, **kwargs):
        refused[0] = os.path.abspath(str(file)) == os.path.abspath(path)
        if refused[0]:
            raise error
        return _REAL_OPEN(file, *args, **kwargs)

    def sleep(secs):                # only the retries of `path` take no time
        if not refused[0]:
            _REAL_SLEEP(secs)
        refused[0] = False
    with mock.patch.object(fileio, "open", side_effect=fake_open, create=True), \
            mock.patch.object(fileio.time, "sleep", side_effect=sleep):
        yield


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
            # m-1 (R76): the plain phrase, never the system's «[Errno 13] … 'C:\\…'»
            self.assertEqual(detail, "il file coppia.json non si legge in questo momento")
        self.assertEqual(folder_state(self.tmp.name), before)        # not renamed, not touched
        self.assertEqual(pair.load_checked(self.path), (p, False))     # the next start reads it

    def test_an_oserror_on_read_does_not_rename(self):
        pair.save(_full(), self.path)
        before = folder_state(self.tmp.name)

        class Failing:
            def __enter__(self): return self
            def __exit__(self, *exc): return False
            def read(self, *a): raise OSError(5, "errore di I/O")
        with mock.patch.object(fileio, "open", return_value=Failing(), create=True):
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
        self.assertEqual(detail, "il file coppia.json non si legge in questo momento")   # m-1 (R76)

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

    def test_base_date_round_trip_and_old_files(self):
        """T12 review S1: the date of the base is kept with it; a file of before has none."""
        p = pair.Pair(a=3, b=7, born=True, base_sha256="9a" * 32, base_date=datetime.date(2027, 6, 30))
        pair.save(p, self.path)
        self.assertEqual(pair.load(self.path), p)
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(raw["base_date"], "2027-06-30")
        del raw["base_date"]                      # a pair file of before the field
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        q = pair.load(self.path)
        self.assertEqual((q.base_date, q.base_sha256), (None, "9a" * 32))
        raw["base_date"] = "not a date"
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))

    def test_base_after_change_round_trip_old_files_and_with_base(self):
        """T14, Task 18: `base_after_change` is True only for the base of a verified season write; the
        next base, a restore and a file of before the field give False; a bad value is a broken file."""
        p = pair.with_base(pair.Pair(a=3, b=7, born=True), S1, 10, date=datetime.date(2027, 7, 1),
                           after_change=True)
        self.assertTrue(p.base_after_change)
        pair.save(p, self.path)
        self.assertEqual(pair.load(self.path), p)
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertIs(raw["base_after_change"], True)
        self.assertFalse(pair.with_base(p, S2, 20).base_after_change)                    # a later loop's base
        # T14 fix round, m1: a restore that lands on the season block keeps the flag (fail closed:
        # the undo after the change stays stopped); one that lands before it, or on another base, drops it
        self.assertTrue(pair.after_restore(p, 15, newest=16).base_after_change)
        self.assertFalse(pair.after_restore(p, 10, newest=16).base_after_change)
        later = pair.with_base(p, S2, 20)
        self.assertFalse(pair.after_restore(later, 25, newest=26).base_after_change)
        self.assertFalse(pair.after_restore(later, 15, newest=26).base_after_change)
        del raw["base_after_change"]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        self.assertFalse(pair.load(self.path).base_after_change)
        raw["base_after_change"] = "yes"
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))

    def test_with_base_sets_the_date_and_a_restore_clears_it(self):
        d = datetime.date(2027, 6, 30)
        p = pair.with_base(pair.Pair(a=3, b=7, born=True), S1, 10, date=d)
        self.assertEqual(p.base_date, d)
        self.assertEqual(pair.with_base(p, S2, 20).base_date, None)          # a base of unknown date
        self.assertEqual(pair.with_base(p, S2, None, date=d).base_date, d)
        self.assertIsNone(pair.after_restore(p, 15, newest=16).base_date)    # the restored base is another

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
        # R50 until Task 14; R41 (Task 14-1) replaces it: the `new` deal (2) is dropped by
        # every restore, and the swap (4, `master_written`, written after copy 41) is kept
        # only where no version says otherwise; the counter is never lowered
        p = dataclasses.replace(self.with_deals(), born_version=10, birth_stage="slave_done")
        p = pair.with_base(pair.with_base(p, S1, 20), S2, 30)
        swap = p.deals[1]
        for version, newest, partial, role, want in (
                (None, None, False, None, (swap,)), (35, None, False, None, ()),
                (30, 40, False, None, ()), (25, 40, True, "slave", (swap,)),
                (11, None, True, "slave", (swap,)), (None, None, True, None, (swap,)),
                (42, None, False, None, (swap,)), (45, None, True, "slave", (swap,))):
            with self.subTest(version=version, newest=newest, partial=partial, role=role):
                r = pair.after_restore(p, version, newest, partial, role)
                self.assertTrue(r.born)
                self.assertEqual((r.deals, r.next_deal), (want, 5))
        half = dataclasses.replace(p, born=False)            # a pair not born: kept too
        self.assertEqual(pair.after_restore(half, 50).deals, (swap,))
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


# -- Task 14-1: the restore rule for the deals (R41 = R53-R57 with R64, R68) ------------

DAY = datetime.date(2026, 8, 10)
DIG = {n: ("%02d" % n) * 32 for n in range(1, 10)}       # a master step digest per deal


def dl(number, state="done", kind="sale_ab", mv=None, sv=None, of_deal=None, digest=None) -> Deal:
    """A deal of the pair: `mv` / `sv` its master / slave versions."""
    return Deal(number, kind, DAY, 1000 + number, 1_000_000, state=state, master_version=mv,
                slave_version=sv, of_deal=of_deal, master_digest=digest,
                months=6 if kind in ("loan_ab", "loan_ba") else None)


def born(*deals_, bases=((10, S1), (20, S2), (30, S3)), next_deal=None) -> pair.Pair:
    """A born pair (birth before copy 5) with the bases of copies 10, 20, 30, a digest, and
    `deals_` (next number one above the highest, unless given)."""
    top = max((d.number for d in deals_), default=0)
    return pair.Pair(a=3, b=7, born=True, born_version=5, b_digest="ab" * 32, base_sha256=S3,
                     bases=bases, deals=deals_, next_deal=next_deal or top + 1)


def numbers(p: pair.Pair) -> list[int]:
    return [d.number for d in p.deals]


def state_of(p: pair.Pair, number: int) -> str | None:
    return next((d.state for d in p.deals if d.number == number), None)


class DealRestoreRuleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "coppia.json")

    # -- step 2: an unknown copy (R53, R64 OPEN-3, OPEN-4) ---------------------------------
    def test_restore_unknown_copy_drops_new_deals_and_holds(self):
        loan = dl(2, "done", "loan_ab", mv=12, sv=13)
        known = born(dl(1, "new"), loan)
        control = pair.after_restore(known, 35)
        self.assertEqual((numbers(control), control.blocked), ([2], ""))       # known: no hold
        cases = {
            "version None": (known, dict(version=None)),
            "the base below is a marker": (born(dl(1, "new"), loan, bases=((10, S1), (20, None), (30, S3))),
                                           dict(version=25)),
            "a written deal without master_version": (born(dl(1, "new"), loan, dl(3, "master_written")),
                                                      dict(version=35)),
            "a done deal without slave_version": (born(dl(1, "new"), loan, dl(3, "done", mv=31)),
                                                  dict(version=35)),
            "an ended loan without slave_version": (born(dl(1, "new"), loan, dl(3, "ended", "loan_ba", mv=31)),
                                                    dict(version=35)),
            "an exercised loan without slave_version": (
                born(dl(1, "new"), loan, dl(3, "exercised", "loan_ba", mv=31),
                     dl(4, "done", "option", mv=32, sv=33, of_deal=3)), dict(version=35)),
            "one slot, its world not known": (known, dict(version=35, partial=True)),
        }
        for name, (p, kw) in cases.items():
            with self.subTest(name):
                r = pair.after_restore(p, **kw)
                self.assertNotIn(1, numbers(r))                                  # the new deal dropped
                self.assertEqual(numbers(r), [d.number for d in p.deals if d.state != "new"])
                self.assertEqual(r.blocked, "deals_unknown")
                detail = json.loads(r.blocked_detail)
                data = detail["data"]                   # m-4 (R76): with the copies when known
                self.assertEqual((data[0] if data and isinstance(data[0], list) else data, detail["version"]),
                                 (numbers(r), kw["version"]))
                self.assertEqual(r.next_deal, p.next_deal)
                self.assertIsNone(r.b_digest)
                # nothing dropped or rolled back by version: the deals left are as they were,
                # an ended loan back to done (R56)
                self.assertEqual(r.deals, tuple(dataclasses.replace(d, state="done") if d.state == "ended"
                                                else d for d in p.deals if d.state != "new"))

    def test_restore_unknown_copy_with_only_done_sales_does_not_hold(self):
        sales = (dl(1, "done", "sale_ab", mv=21, sv=22), dl(2, "done", "sale_ba", mv=23, sv=24),
                 dl(3, "done", "swap", mv=25, sv=26))
        r = pair.after_restore(born(*sales, dl(4, "new")), None)
        self.assertEqual((r.deals, r.blocked, r.blocked_detail, r.next_deal), (sales, "", "", 5))
        r = pair.after_restore(born(dl(4, "new"), next_deal=7), None)          # nothing left
        self.assertEqual((r.deals, r.blocked, r.next_deal), ((), "", 7))

    def test_restore_unknown_copy_with_a_done_loan_holds(self):
        sale = dl(1, "done", "sale_ab", mv=21, sv=22)
        for other in (dl(2, "done", "loan_ab", mv=23, sv=24), dl(2, "done", "loan_ba", mv=23, sv=24),
                      dl(2, "ended", "loan_ab", mv=23, sv=24), dl(2, "master_written", "sale_ab", mv=23),
                      dl(2, "master_written", "swap", mv=23)):
            with self.subTest(kind=other.kind, state=other.state):
                r = pair.after_restore(born(sale, other), None)
                self.assertEqual((r.blocked, json.loads(r.blocked_detail)),
                                 ("deals_unknown", {"data": [1, 2], "version": None}))
        loan = dl(2, "exercised", "loan_ba", mv=23, sv=24)
        opt = dl(3, "done", "option", mv=25, sv=26, of_deal=2)
        r = pair.after_restore(born(sale, loan, opt), None)
        self.assertEqual((numbers(r), r.blocked), ([1, 2, 3], "deals_unknown"))

    def test_restore_after_a_recover_slot_marker_holds(self):
        # R64 OPEN-4: a «Recupera slot» leaves a marker (R16) at the newest copy; a later
        # restore of a copy after it finds the marker below and holds, although the copy
        # may be fine (accepted)
        p = born(dl(1, "done", "loan_ab", mv=12, sv=13))
        after = pair.after_restore(p, 30, newest=40, partial=True, role="slave")
        self.assertEqual(after.bases[-1], (40, None))
        self.assertEqual(after.blocked, "")
        r = pair.after_restore(after, 41)
        # m-4 (R76): the hold names copy 30, the newest one below the marker a restore of
        # judges by the versions again
        self.assertEqual((r.blocked, json.loads(r.blocked_detail)),
                         ("deals_unknown", {"data": [[1], 30, None], "version": 41}))
        self.assertEqual(pair.after_restore(r, 30).blocked, "")
        # the same restore with only done sales: no hold
        q = pair.after_restore(pair.after_restore(born(dl(1, "done", mv=12, sv=13)), 30, newest=40,
                                                  partial=True, role="slave"), 41)
        self.assertEqual(q.blocked, "")

    def test_hold_names_the_deals_and_the_copy(self):
        from dualml import appsync
        p = born(dl(1, "new"), dl(2, "done", "loan_ab", mv=12, sv=13), dl(4, "master_written", mv=31))
        # m-4 (R76): with the copy a restore of judges by the versions again, when known (20:
        # the newest below the marker)
        for version, data in ((None, (2, 4)), (25, ([2, 4], 20, None))):
            with self.subTest(version=version):
                r = pair.after_restore(dataclasses.replace(p, bases=((10, S1), (20, None))), version)
                self.assertEqual(appsync.decode_detail(r.blocked_detail), (data, version))
                self.assertEqual(r.blocked_detail, appsync.encode_detail(data, version))

    def test_hold_exits_by_restoring_a_listed_copy(self):
        p = born(dl(1, "done", "loan_ab", mv=12, sv=13), dl(2, "done", mv=31, sv=32))
        held = pair.after_restore(p, None)
        self.assertEqual(held.blocked, "deals_unknown")
        pair.save(held, self.path)
        self.assertEqual(pair.load(self.path), held)                   # the hold outlives a restart
        r = pair.after_restore(held, 25)                                # judged again from step 1
        self.assertEqual((r.blocked, r.blocked_detail, numbers(r)), ("", "", [1]))
        self.assertEqual(pair.after_restore(held, 3), pair.Pair())      # before the birth

    # -- steps 3 and 4: a known copy (R41, R54, R64 OPEN-5) --------------------------------
    def test_restore_drops_deals_written_after_the_copy(self):
        p = born(dl(1, "done", mv=19, sv=19), dl(2, "done", mv=20, sv=21), dl(3, "master_written", mv=21),
                 dl(4, "master_written", mv=19))
        r = pair.after_restore(p, 20)
        self.assertEqual(numbers(r), [1, 4])                            # 20 and 21 dropped, 19 kept
        self.assertEqual((state_of(r, 1), state_of(r, 4), r.blocked), ("done", "master_written", ""))
        self.assertEqual(numbers(pair.after_restore(p, 21)), [1, 2, 4])

    def test_restore_rolls_back_a_delivery_after_the_copy(self):
        p = born(dl(1, "done", mv=15, sv=19, digest=DIG[1]), dl(2, "done", mv=15, sv=20, digest=DIG[2]),
                 dl(3, "done", mv=15, sv=25, digest=DIG[3]))
        r = pair.after_restore(p, 20)
        self.assertEqual([(d.number, d.state, d.slave_version, d.master_version) for d in r.deals],
                         [(1, "done", 19, 15), (2, "master_written", None, 15), (3, "master_written", None, 15)])
        self.assertEqual(r.b_digest, DIG[2])                            # R68: the lowest rolled back
        self.assertEqual(r.deals[1], dataclasses.replace(p.deals[1], state="master_written", slave_version=None))

    def test_one_slot_restore_of_the_slave_rolls_back_the_delivery(self):
        p = born(dl(1, "done", mv=25, sv=26, digest=DIG[1]), dl(2, "done", mv=15, sv=19),
                 dl(3, "master_written", mv=22, digest=DIG[3]), dl(4, "new"))
        r = pair.after_restore(p, 20, newest=40, partial=True, role="slave")
        self.assertEqual([(d.number, d.state, d.slave_version) for d in r.deals],
                         [(1, "master_written", None), (2, "done", 19), (3, "master_written", None)])
        self.assertEqual((r.b_digest, r.blocked), (DIG[1], ""))
        # the base rule of a one-slot restore is unchanged (R16)
        self.assertEqual((r.base_sha256, r.bases),
                         (pair.after_restore(born(), 20, newest=40, partial=True).base_sha256,
                          pair.after_restore(born(), 20, newest=40, partial=True).bases))

    def test_one_slot_restore_drops_new_deals(self):
        for role, version in (("slave", 20), ("master", 35)):
            with self.subTest(role=role):
                p = born(dl(1, "done", mv=12, sv=13), dl(2, "new"), dl(3, "new"), next_deal=6)
                r = pair.after_restore(p, version, partial=True, role=role)
                self.assertEqual((numbers(r), r.next_deal, r.blocked), ([1], 6, ""))
                self.assertEqual(pair.restore_report(p, r, version),
                                 [("deal_dropped_restore", 2), ("deal_dropped_restore", 3)])

    def test_master_only_restore_across_a_deal_is_refused(self):
        p = born(dl(1, "done", mv=20, sv=21), dl(2, "master_written", mv=25), dl(3, "new"),
                 dl(4, "done", mv=12, sv=13))
        for version, want in ((19, (1, 2)), (20, (1, 2)), (21, (2,)), (25, (2,)), (26, ())):
            with self.subTest(version=version):
                self.assertEqual(pair.restore_refusal(p, version, "master"), want)
                if want:
                    with self.assertRaises(ValueError):
                        pair.after_restore(p, version, partial=True, role="master")
                else:
                    r = pair.after_restore(p, version, partial=True, role="master")
                    self.assertEqual([(d.number, d.state) for d in r.deals],
                                     [(1, "done"), (2, "master_written"), (4, "done")])
        for role in ("slave", None):
            self.assertEqual(pair.restore_refusal(p, 20, role), ())
        self.assertEqual(pair.restore_refusal(p, None, "master"), ())
        self.assertEqual(pair.restore_refusal(born(dl(3, "new")), 1, "master"), ())
        # only a deal past `new` counts (a new deal is never in a world)
        self.assertEqual(pair.restore_refusal(born(dl(3, "new", mv=30)), 20, "master"), ())
        # the master's slot alone after the master write: a delivery stays delivered (the
        # slave keeps it); only the slave's restore rolls it back
        q = born(dl(1, "done", mv=10, sv=30, digest=DIG[1]))
        r = pair.after_restore(q, 20, partial=True, role="master")
        self.assertEqual((r.deals, r.b_digest), (q.deals, None))

    def test_role_must_be_a_world_of_a_one_slot_restore(self):
        p = born(dl(1, "done", mv=12, sv=13))
        for kw in (dict(partial=False, role="slave"), dict(partial=True, role="both"),
                   dict(partial=False, role="master")):
            with self.subTest(**kw):
                with self.assertRaises(ValueError):
                    pair.after_restore(p, 20, **kw)

    # -- step 5: exercise and options (R55) --------------------------------------------------
    def test_restore_keeps_exercised_only_with_its_done_option(self):
        p = born(dl(1, "exercised", "loan_ab", mv=10, sv=11), dl(2, "done", "option", mv=15, sv=16, of_deal=1))
        for version, loan_state, opt_state, lines in (
                (20, "exercised", "done", []),
                (16, "done", "master_written", [("deal_loan_back", 1), ("deal_rolled_back", 2)]),
                (15, "done", None, [("deal_loan_back", 1), ("deal_dropped_restore", 2)])):
            with self.subTest(version=version):
                r = pair.after_restore(p, version)
                self.assertEqual((state_of(r, 1), state_of(r, 2)), (loan_state, opt_state))
                self.assertEqual(pair.restore_report(p, r, version), lines)
        # one slot of the slave: the option's delivery rolled back, the loan back in course
        r = pair.after_restore(p, 16, partial=True, role="slave")
        self.assertEqual((state_of(r, 1), state_of(r, 2)), ("done", "master_written"))

    def test_dropped_loan_drops_its_option(self):
        # a full restore drops the loan (written after the copy): its option goes with it
        p = born(dl(1, "done", "loan_ba", mv=20, sv=21), dl(2, "master_written", "option", mv=15, of_deal=1),
                 dl(3, "done", mv=12, sv=13))
        r = pair.after_restore(p, 20)
        self.assertEqual(numbers(r), [3])
        self.assertEqual(pair.restore_report(p, r, 20),
                         [("deal_dropped_restore", 1), ("deal_dropped_restore", 2)])
        # an unknown copy drops the new loan, and its option
        q = born(dl(1, "new", "loan_ab"), dl(2, "master_written", "option", mv=15, of_deal=1))
        r = pair.after_restore(q, None)
        self.assertEqual((numbers(r), r.blocked), ([], ""))

    def test_orphan_option_raises_and_is_rotto_at_load(self):
        for orphan in (dl(2, "done", "option", mv=15, sv=16, of_deal=9),
                       dl(2, "done", "option", mv=15, sv=16, of_deal=1)):        # deal 1 is a sale
            p = born(dl(1, "done", mv=12, sv=13), orphan)
            with self.subTest(of_deal=orphan.of_deal):
                for version in (None, 20, 35):
                    with self.assertRaises(ValueError):
                        pair.after_restore(p, version)
                pair.save(p, self.path)
                self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))
                self.assertTrue(os.path.exists(self.path + ".rotto"))
                os.remove(self.path + ".rotto")
        # with its loan the same file loads
        p = born(dl(1, "exercised", "loan_ab", mv=10, sv=11), dl(2, "done", "option", mv=15, sv=16, of_deal=1))
        pair.save(p, self.path)
        self.assertEqual(pair.load_checked(self.path), (p, False))

    # -- steps 6-8 ---------------------------------------------------------------------------
    def test_restore_turns_ended_back_to_done(self):
        p = born(dl(1, "ended", "loan_ab", mv=10, sv=11), dl(2, "ended", "loan_ba", mv=12, sv=13))
        for kw in (dict(version=20), dict(version=35, partial=True, role="slave"),
                   dict(version=35, partial=True, role="master"), dict(version=None)):
            with self.subTest(**kw):
                r = pair.after_restore(p, **kw)
                self.assertEqual([d.state for d in r.deals], ["done", "done"])
                self.assertEqual(r.deals, tuple(dataclasses.replace(d, state="done") for d in p.deals))
                self.assertEqual(pair.restore_report(p, r, kw["version"]), [])    # no line

    def test_restore_never_lowers_next_deal(self):
        p = born(dl(1, "new"), dl(2, "done", mv=20, sv=21), dl(3, "master_written", mv=22), next_deal=9)
        for kw in (dict(version=None), dict(version=20), dict(version=21, partial=True, role="slave"),
                   dict(version=30, partial=True, role="master"), dict(version=35)):
            with self.subTest(**kw):
                self.assertEqual(pair.after_restore(p, **kw).next_deal, 9)

    def test_restore_report_one_line_per_dropped_deal(self):
        p = born(dl(1, "new"), dl(2, "done", mv=20, sv=21), dl(3, "done", mv=10, sv=20),
                 dl(4, "exercised", "loan_ab", mv=10, sv=11), dl(5, "done", "option", mv=12, sv=20, of_deal=4),
                 dl(6, "done", mv=10, sv=11), dl(7, "master_written", mv=25))
        r = pair.after_restore(p, 20)
        self.assertEqual(pair.restore_report(p, r, 20),
                         [("deal_dropped_restore", 1), ("deal_dropped_restore", 2),
                          ("deal_rolled_back", 3), ("deal_loan_back", 4), ("deal_rolled_back", 5),
                          ("deal_dropped_restore", 7)])
        self.assertEqual(pair.restore_report(p, p, 20), [])

    def test_restore_before_the_birth_forgets_the_deals(self):
        p = born(dl(1, "done", mv=12, sv=13), dl(2, "new"), next_deal=8)
        r = pair.after_restore(p, 5)
        self.assertEqual(r, pair.Pair())
        self.assertEqual(r.next_deal, 1)                                # R64 OPEN-14
        self.assertEqual(pair.restore_report(p, r, 5),
                         [("deal_dropped_restore", 1), ("deal_dropped_restore", 2)])

    def test_base_rule_unchanged_with_deals(self):
        sales = (dl(1, "done", mv=2, sv=3),)                    # kept by every restore below
        for version, newest, partial, role in ((None, None, False, None), (35, None, False, None),
                                               (30, 40, False, None), (25, 40, True, "slave"),
                                               (11, None, True, "master"), (20, 40, True, "slave")):
            with self.subTest(version=version, newest=newest, partial=partial, role=role):
                with_deals = pair.after_restore(born(*sales), version, newest, partial, role)
                without = pair.after_restore(born(), version, newest, partial, role)
                self.assertEqual(dataclasses.replace(with_deals, deals=(), next_deal=1), without)

    def test_restore_drops_the_digest(self):
        # R71 (1): a known restore that keeps a written deal puts its digest back; no
        # written deal left, or an unknown copy: no digest
        p = born(dl(1, "done", mv=12, sv=13, digest=DIG[1]), dl(2, "master_written", mv=14, digest=DIG[2]))
        for kw, want in ((dict(version=None), None), (dict(version=20), DIG[2]),
                         (dict(version=35, partial=True, role="slave"), DIG[2]),
                         (dict(version=35, partial=True, role="master"), DIG[2]),
                         (dict(version=14), None), (dict(version=2), None)):
            with self.subTest(**kw):
                self.assertEqual(pair.after_restore(p, **kw).b_digest, want)
        q = born(dl(1, "done", mv=12, sv=13, digest=DIG[1]))          # no written deal at all
        for kw in (dict(version=20), dict(version=35, partial=True, role="slave"),
                   dict(version=35, partial=True, role="master")):
            with self.subTest(written=False, **kw):
                self.assertIsNone(pair.after_restore(q, **kw).b_digest)

    def test_kept_written_deal_puts_its_digest_back(self):
        # R71 (1): a deal still `master_written`, kept by a restore of a copy above its
        # master_version (full, slave only, master only): its digest, the lowest such
        p = born(dl(1, "master_written", mv=12, digest=DIG[1]), dl(3, "master_written", mv=12, digest=DIG[3]),
                 dl(4, "new"))
        for kw in (dict(version=13), dict(version=13, partial=True, role="slave"),
                   dict(version=13, partial=True, role="master"), dict(version=40, newest=45)):
            with self.subTest(**kw):
                r = pair.after_restore(p, **kw)
                self.assertEqual(([d.state for d in r.deals], r.b_digest, r.blocked),
                                 (["master_written", "master_written"], DIG[1], ""))
        # a kept written deal and a rolled-back one: the lowest master_written number
        q = born(dl(1, "done", mv=10, sv=20, digest=DIG[1]), dl(2, "master_written", mv=15, digest=DIG[2]))
        self.assertEqual(pair.after_restore(q, 18).b_digest, DIG[1])
        # an unknown copy still holds, with no digest
        r = pair.after_restore(p, None)
        self.assertEqual((r.blocked, r.b_digest), ("deals_unknown", None))

    def test_rolled_back_deal_puts_its_digest_back(self):
        p = born(dl(1, "done", mv=12, sv=13), dl(2, "done", mv=14, sv=21, digest=DIG[2]),
                 dl(3, "done", mv=14, sv=21, digest=DIG[3]))
        for kw in (dict(version=20), dict(version=21, partial=True, role="slave")):
            with self.subTest(**kw):
                r = pair.after_restore(p, **kw)
                self.assertEqual(r.b_digest, DIG[2])
        # a deal written before R68 (no digest): None, so the delivery stops
        q = born(dl(2, "done", mv=14, sv=21))
        self.assertIsNone(pair.after_restore(q, 20).b_digest)
        # nothing rolled back: None
        self.assertIsNone(pair.after_restore(p, 22).b_digest)

    # -- cancel (R43 part 2) and the file ----------------------------------------------------
    def test_cancel_deal_only_new(self):
        p = born(dl(1, "done", mv=12, sv=13), dl(2, "new"), dl(3, "master_written", mv=14), next_deal=5)
        before = p
        r = pair.cancel_deal(p, 2)
        self.assertEqual((numbers(r), r.next_deal), ([1, 3], 5))        # the number is retired
        self.assertEqual(r, dataclasses.replace(p, deals=(p.deals[0], p.deals[2])))
        self.assertIs(p, before)
        for number, code in ((1, "cancel_not_new"), (3, "cancel_not_new"), (4, "cancel_unknown"),
                             (2 + 10, "cancel_unknown")):
            with self.subTest(number=number):
                with self.assertRaises(ValueError) as e:
                    pair.cancel_deal(p, number)
                self.assertEqual(str(e.exception), code)
        for state in ("ended", "exercised"):
            with self.subTest(state=state):
                with self.assertRaises(ValueError) as e:
                    pair.cancel_deal(born(dl(1, state, "loan_ab", mv=1, sv=2)), 1)
                self.assertEqual(str(e.exception), "cancel_not_new")
        # a new loan an option names (not reachable by recording: `no_option`): never an
        # orphan option left in the file
        with self.assertRaises(ValueError) as e:
            pair.cancel_deal(born(dl(1, "new", "loan_ab"), dl(2, "new", "option", of_deal=1)), 1)
        self.assertEqual(str(e.exception), "cancel_has_option")

    def test_master_digest_round_trip_and_old_files(self):
        p = born(dl(1, "master_written", mv=12, digest=DIG[1]), dl(2, "new"))
        pair.save(p, self.path)
        self.assertEqual(pair.load(self.path), p)
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual([d["master_digest"] for d in raw["deals"]], [DIG[1], None])
        # a file written before R68: no `master_digest` key, loads None
        for d in raw["deals"]:
            del d["master_digest"]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        self.assertEqual(pair.load(self.path),
                         dataclasses.replace(p, deals=(dataclasses.replace(p.deals[0], master_digest=None),
                                                       p.deals[1])))
        # a wrong type: .rotto
        for bad in (5, ["ab"], True):
            with self.subTest(bad=bad):
                raw["deals"][0]["master_digest"] = bad
                with open(self.path, "w", encoding="utf-8") as f:
                    json.dump(raw, f)
                self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))
                os.remove(self.path + ".rotto")

    def test_old_pair_file_of_task_13_loads(self):
        # a pair file written by the code before Task 14: deals without `master_digest`,
        # the base rule's fields; it loads, and a restore judges its deals
        p = born(dl(1, "done", "loan_ab", mv=12, sv=13), dl(2, "new"))
        pair.save(p, self.path)
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        for d in raw["deals"]:
            del d["master_digest"]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        old, held = pair.load_checked(self.path)
        self.assertEqual((old, held), (p, False))
        self.assertEqual(numbers(pair.after_restore(old, 20)), [1])


# -- R76 (B-I-1): a restore that drops or rolls back deals is remembered by its safety copy -----

def _states(p: pair.Pair) -> list[tuple[int, str]]:
    return [(d.number, d.state) for d in p.deals]


class RestoreMarkTests(unittest.TestCase):
    """The marks of `pair.after_restore` (R76, B-I-1): copy 15 is the «prima del ripristino»
    copy of a restore of copy 11 that dropped the deals."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "coppia.json")

    def loan_pair(self):
        """The reviewer's (a): a done loan with option (M=12, S=13), the base of the delivery at
        13; restored to copy 11 with the safety copy 15."""
        loan = dl(1, "done", "loan_ab", mv=12, sv=13, digest=DIG[1])
        p0 = born(loan, bases=((9, S1), (13, S2)))
        return p0, pair.after_restore(p0, 11, newest=15)

    def test_the_safety_copy_puts_a_dropped_loan_back(self):
        p0, p1 = self.loan_pair()
        self.assertEqual((p1.deals, p1.blocked), ((), ""))
        self.assertEqual(pair.restore_report(p0, p1, 11), [("deal_dropped_restore", 1)])
        # «Ripristina» of copy 15: the loan as it was (state, versions, digests), no hold
        # (6366d0d: deals=(), no hold: the running loan and its option lost for ever)
        p2 = pair.after_restore(p1, 15, newest=16)
        self.assertEqual((p2.deals, p2.b_digest, p2.blocked, p2.next_deal), (p0.deals, p0.b_digest, "", 2))
        self.assertEqual(pair.restore_report(p1, p2, 15), [("deal_back_restore", 1)])
        self.assertEqual(p1.restores, (pair.RestoreMark(15, p0.deals, p0.b_digest, False),))

    def test_the_safety_copy_puts_a_written_sale_back(self):
        # the reviewer's (b): a sale only written in the master (M=12), no base entry after it
        sale = dl(1, "master_written", "sale_ab", mv=12, digest=DIG[1])
        p0 = dataclasses.replace(born(sale, bases=((9, S1),)), b_digest=DIG[1])
        p1 = pair.after_restore(p0, 11, newest=15)
        self.assertEqual((p1.deals, p1.b_digest), ((), None))
        p2 = pair.after_restore(p1, 15, newest=16)
        self.assertEqual((p2.deals, p2.b_digest, p2.blocked), ((sale,), DIG[1], ""))

    def test_a_second_restore_in_between(self):
        p0, p1 = self.loan_pair()
        p2 = pair.after_restore(p1, 9, newest=16)          # nothing changed: no new mark
        p3 = pair.after_restore(p2, 15, newest=17)
        self.assertEqual((p3.deals, p3.b_digest, p3.blocked), (p0.deals, p0.b_digest, ""))
        self.assertEqual([m.copy for m in p2.restores], [15])
        # copy 16 (made before the second restore) belongs to the timeline of the first one's
        # restored copy: no deal
        self.assertEqual(pair.after_restore(p2, 16, newest=17).deals, ())
        # a deal recorded and written on the new timeline, then the safety copy 15: deal 1 back,
        # deal 2 dropped; that restore is marked too, and its own safety copy brings deal 2 back
        d2 = dl(2, "master_written", "sale_ba", mv=16, digest=DIG[2])
        q1 = dataclasses.replace(p1, deals=(d2,), next_deal=3, b_digest=DIG[2])
        q2 = pair.after_restore(q1, 15, newest=17)
        self.assertEqual((q2.deals, q2.next_deal), (p0.deals, 3))
        self.assertEqual(pair.restore_report(q1, q2, 15), [("deal_back_restore", 1), ("deal_dropped_restore", 2)])
        self.assertEqual([m.copy for m in q2.restores], [15, 17])
        q3 = pair.after_restore(q2, 17, newest=18)
        self.assertEqual((q3.deals, q3.b_digest, q3.blocked), ((d2,), DIG[2], ""))

    def test_an_older_copy_of_the_marked_timeline_is_judged_on_its_deals(self):
        p0, p1 = self.loan_pair()
        # copy 13 was made on the timeline of copy 15, before the delivery: written in the master
        r = pair.after_restore(p1, 13, newest=16)
        self.assertEqual((_states(r), r.blocked, r.b_digest), ([(1, "master_written")], "", DIG[1]))
        self.assertEqual(pair.restore_report(p1, r, 13), [("deal_back_restore", 1)])
        self.assertEqual(pair.after_restore(p1, 12, newest=16).deals, ())     # before the write
        # copy 14: the base below it is a marker, so not known: the hold names the safety
        # copy 15 (the deals as they were) and the newest older copy judged by the versions
        r = pair.after_restore(p1, 14, newest=16)
        self.assertEqual((_states(r), r.blocked), ([(1, "done")], "deals_unknown"))
        self.assertEqual(json.loads(r.blocked_detail), {"data": [[1], 13, 15], "version": 14})

    def test_recover_slot_of_the_safety_copy(self):
        p0, p1 = self.loan_pair()
        # one slot of copy 15 would hold the loan, the other world not: refused before any file
        # moves, as R54's master-only case; the whole copy is the way
        for role in pair.ROLES:
            with self.subTest(role=role):
                self.assertEqual(pair.timeline_refusal(p1, 15, role), (1,))
                with self.assertRaises(ValueError):
                    pair.after_restore(p1, 15, newest=16, partial=True, role=role)
        self.assertEqual(pair.timeline_refusal(p1, 15, None), ())
        self.assertEqual(pair.restore_refusal(p1, 15, "master"), ())           # R54 on the pair's deals
        self.assertEqual(pair.timeline_refusal(p1, 16, "master"), ())          # the pair's own timeline
        # R54 still holds on the pair's own deals
        q = dataclasses.replace(p1, deals=(dl(2, "master_written", mv=16),), next_deal=3)
        self.assertEqual(pair.restore_refusal(q, 16, "master"), (2,))
        self.assertEqual(pair.timeline_refusal(q, 13, "slave"), (1,))
        # a mark whose deals the pair's timeline holds alike at that copy: allowed, R54 applies
        same = pair.after_restore(born(dl(1, "done", mv=12, sv=13), dl(2, "new")), 30, newest=40)
        self.assertEqual([m.copy for m in same.restores], [40])
        self.assertEqual(pair.timeline_refusal(same, 40, "slave"), ())
        r = pair.after_restore(same, 40, newest=41, partial=True, role="slave")
        self.assertEqual((_states(r), r.blocked), ([(1, "done")], ""))

    def test_a_mark_of_a_pair_not_sure_then_holds(self):
        # a write pending its check (or a stop) at the restore: the safety copy may hold an
        # unchecked write, so its deals come back held, with no digest
        loan = dl(2, "done", "loan_ab", mv=12, sv=13, digest=DIG[2])
        for extra in (dict(pending=pair.Pending("master", "deal", "x", 1, 14, None)),
                      dict(blocked="reload_differs", blocked_detail="{}")):
            with self.subTest(**{k: str(v)[:20] for k, v in extra.items()}):
                p0 = dataclasses.replace(born(loan, dl(3, "new")), **extra)
                p1 = pair.after_restore(p0, 11, newest=15)
                self.assertTrue(p1.restores[-1].held)
                p2 = pair.after_restore(p1, 15, newest=16)
                self.assertEqual((p2.deals, p2.b_digest, p2.blocked), (p0.deals, None, "deals_unknown"))
                self.assertEqual(json.loads(p2.blocked_detail)["data"][0], [2, 3])

    def test_lifetime_of_a_mark(self):
        p0, p1 = self.loan_pair()
        mark = p1.restores
        # kept while its copy may be listed; gone once every listed copy is newer (rotated away)
        self.assertEqual(pair.prune_marks(mark, [16, 15]), mark)
        self.assertEqual(pair.prune_marks(mark, [16, 17]), ())
        self.assertEqual(pair.prune_marks(mark, None), mark)
        self.assertEqual(pair.prune_marks(mark, []), mark)
        self.assertEqual(pair.with_base(p1, S4, 16, listed=[15, 16]).restores, mark)
        self.assertEqual(pair.with_base(p1, S4, 16, listed=[16, 17]).restores, ())
        self.assertEqual(pair.after_restore(p1, 16, newest=17, listed=[16, 17]).restores, ())
        self.assertEqual(pair.after_restore(p1, 16, newest=17, listed=[15, 16, 17]).restores, mark)
        # a restore to before the birth and a new registration drop them all
        self.assertEqual(pair.after_restore(p1, 3, newest=16), pair.Pair())
        self.assertEqual(pair.forget(p1).restores, ())
        # nothing changed, or no newest copy known: no mark
        self.assertEqual(pair.after_restore(born(), 11, newest=15).restores, ())
        self.assertEqual(pair.after_restore(born(dl(1, "done", mv=2, sv=3)), 11, newest=15).restores, ())
        self.assertEqual(pair.after_restore(p0, 11).restores, ())

    # -- R79 (W-B review) ---------------------------------------------------------------------
    def test_a_mark_is_never_replaced(self):
        # the reviewer's sequence (probe_mark_replace.py): a pair held deals_unknown, deal 2
        # written in the master at copy 5 (copy 8 holds the write), an older mark 3; the files
        # equal copy 10, so neither restore makes a safety copy (newest 10)
        d1 = dataclasses.replace(dl(1, "done", mv=1, sv=2))
        d2 = dl(2, "master_written", "loan_ab", mv=5, digest=DIG[2])
        p = pair.Pair(a=3, b=7, born=True, deals=(d2,), next_deal=3, blocked=pair.DEALS_UNKNOWN,
                      blocked_detail='{"data": [2], "version": 4}', bases=((2, None), (4, None)),
                      restores=(pair.RestoreMark(3, (d1,), DIG[1], False),))
        listed = list(range(1, 11))
        p = pair.after_restore(p, 1, 10, listed=listed)                  # «Ripristina» copy 1
        self.assertEqual([m.copy for m in p.restores], [3, 10])
        p = pair.after_restore(p, 9, 10, listed=listed)                  # «Ripristina» copy 9
        self.assertEqual(p.restores[-1].deals, (d2,))                   # 96bb8e2: replaced by ()
        q = pair.after_restore(p, 8, 11, listed=listed + [11])
        # copy 8's master holds deal 2's write: never "no deal and no hold"
        self.assertTrue(q.deals == (d2,) or q.blocked == pair.DEALS_UNKNOWN, (q.deals, q.blocked))
        self.assertIn(2, [d.number for d in q.deals])

    def test_recover_slot_of_a_held_pair_keeps_the_hold(self):
        held = pair.after_restore(born(dl(1, "done", "loan_ab", mv=12, sv=13)), None)
        self.assertEqual(held.blocked, "deals_unknown")
        for role, version in (("slave", 20), ("master", 35)):
            with self.subTest(role=role):
                r = pair.after_restore(held, version, newest=40, partial=True, role=role)
                self.assertEqual((r.blocked, r.blocked_detail), (held.blocked, held.blocked_detail))
                self.assertIsNone(r.b_digest)
        self.assertEqual(pair.after_restore(held, 25).blocked, "")       # a whole copy still lifts it

    def test_a_held_mark_is_not_named_as_putting_the_deals_back(self):
        p0, p1 = self.loan_pair()
        p1 = dataclasses.replace(p1, restores=(dataclasses.replace(p1.restores[0], held=True),))
        r = pair.after_restore(p1, 14, newest=16)                        # below the marker: held
        self.assertEqual(r.blocked, "deals_unknown")
        self.assertEqual(json.loads(r.blocked_detail)["data"], [[1], 13, None])   # 96bb8e2: back 15

    def test_newest_not_known_is_an_unknown_restore(self):
        p0, p1 = self.loan_pair()
        r = pair.after_restore(p0, 11, None, sure=False)
        self.assertEqual((_states(r), r.blocked, r.restores), ([(1, "done")], "deals_unknown", ()))
        r = pair.after_restore(p1, 15, None, sure=False)                 # no mark used either
        # R88 (R79 (5) changed): a copy of a mark's timeline holds that mark's deals (before: none)
        self.assertEqual((r.deals, r.blocked), (p0.deals, "deals_unknown"))
        self.assertEqual(pair.after_restore(born(), 11, None, sure=False).blocked, "")

    def test_a_new_deal_brought_back_is_registered_again(self):
        p0 = born(dl(1, "new"), dl(2, "done", "loan_ab", mv=12, sv=13))
        p1 = pair.after_restore(p0, 11, newest=15)
        p2 = pair.after_restore(p1, 15, newest=16)
        self.assertEqual(pair.restore_report(p1, p2, 15), [("deal_new_back", 1), ("deal_back_restore", 2)])

    def test_marks_in_the_file(self):
        p0, p1 = self.loan_pair()
        pair.save(p1, self.path)
        self.assertEqual(pair.load_checked(self.path), (p1, False))
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual([(m["copy"], m["b_digest"], m["held"], len(m["deals"])) for m in raw["restores"]],
                         [(15, p0.b_digest, False, 1)])
        # a file of before the marks loads unchanged, with none
        old = dict(raw)
        del old["restores"]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(old, f)
        self.assertEqual(pair.load_checked(self.path), (dataclasses.replace(p1, restores=()), False))
        # a mark not well formed: the file is set aside
        for bad in ("x", [{"copy": "15"}], [{"copy": 15, "deals": "x"}], [{"copy": 15, "held": 1}],
                    [{"copy": 15}, {"copy": 15}], [{"copy": 15, "deals": [raw["restores"][0]["deals"][0]] * 2}],
                    [{"copy": 15, "b_digest": 5}]):
            with self.subTest(bad=bad):
                with open(self.path, "w", encoding="utf-8") as f:
                    json.dump(dict(raw, restores=bad), f)
                self.assertEqual(pair.load_checked(self.path), (pair.Pair(), True))
                os.remove(self.path + ".rotto")


if __name__ == "__main__":
    unittest.main()


class BindingTests(unittest.TestCase):
    """F-6 (ruling R82 (1), (5), (6)): the pair file records the save folder, the two slots,
    their file names and the two clubs it was made for (`Pair.binding`)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.path = os.path.join(self.dir, "coppia.json")
        from dualml import config
        self.config = config
        c = config.default_config(self.dir)
        c = config.register(c, "master", 0x001F4023, "AS Roma")
        self.cfg = config.register(c, "slave", 0x05ED410F, "Wrexham AFC")

    def raw(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def test_binding_of_the_settings(self):
        b = pair.binding_of(self.cfg)
        self.assertEqual(b, pair.Binding(os.path.abspath(self.cfg.save_dir), 1, 2, "ML00000000",
                                         "ML00000001", 0x001F4023, 0x05ED410F, "AS Roma", "Wrexham AFC"))

    def test_round_trip_and_the_file_shape(self):
        b = pair.binding_of(self.cfg)
        p = dataclasses.replace(_full(), binding=b)
        pair.save(p, self.path)
        self.assertEqual(self.raw()["binding"], {
            "save_dir": b.save_dir, "master_slot": 1, "slave_slot": 2, "master_file": "ML00000000",
            "slave_file": "ML00000001", "master_club": 0x001F4023, "slave_club": 0x05ED410F,
            "master_name": "AS Roma", "slave_name": "Wrexham AFC"})
        got, state = pair.peek(self.path)
        self.assertEqual((got.binding, state), (b, pair.OK))

    def test_a_file_without_the_binding_loads_with_none(self):
        pair.save(_full(), self.path)
        self.assertIsNone(self.raw()["binding"])
        raw = self.raw()
        del raw["binding"]                                  # a file of before F-6
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        got, state = pair.peek(self.path)
        self.assertEqual(state, pair.OK)
        self.assertIsNone(got.binding)

    def test_a_malformed_binding_is_no_pair(self):
        for bad in ([1], {"save_dir": 3}, dict(dataclasses.asdict(pair.binding_of(self.cfg)),
                                                master_slot="1"),
                    dict(dataclasses.asdict(pair.binding_of(self.cfg)), master_slot=0)):
            with self.subTest(bad=bad):
                pair.save(_full(), self.path)
                raw = self.raw()
                raw["binding"] = bad
                with open(self.path, "w", encoding="utf-8") as f:
                    json.dump(raw, f)
                self.assertEqual(pair.peek(self.path), (None, pair.INVALID))

    def test_equality_ignores_the_binding(self):
        # what the pair says about the two worlds is compared; the binding is checked apart
        self.assertEqual(pair.Pair(binding=pair.binding_of(self.cfg)), pair.Pair())

    def test_differences(self):
        p = pair.Pair(a=0x001F4023, b=0x05ED410F, born=True, binding=pair.binding_of(self.cfg))
        self.assertEqual(pair.binding_differences(p, self.cfg), ())
        moved = dataclasses.replace(self.cfg, slave=dataclasses.replace(self.cfg.slave, slot=9))
        self.assertEqual(pair.binding_differences(p, moved), ("slots",))
        other = dataclasses.replace(self.cfg, save_dir=os.path.join(self.dir, "altrove"))
        self.assertEqual(pair.binding_differences(p, other), ("folder",))
        same = dataclasses.replace(self.cfg, save_dir=self.cfg.save_dir.upper() + os.sep)
        self.assertEqual(pair.binding_differences(p, same), ())
        unreg = dataclasses.replace(self.cfg, slave=self.config.World(2))
        self.assertEqual(pair.binding_differences(p, unreg), ("clubs",))
        # a born pair's own clubs count too
        self.assertEqual(pair.binding_differences(dataclasses.replace(p, a=7), self.cfg), ("clubs",))
        self.assertEqual(pair.binding_differences(dataclasses.replace(p, binding=None), self.cfg), ())

    def test_restores_keep_the_binding(self):
        b = pair.binding_of(self.cfg)
        p = pair.Pair(a=3, b=7, born=True, born_version=5, bases=((10, "a" * 64),), binding=b)
        self.assertEqual(pair.after_restore(p, 12, 13).binding, b)
        self.assertEqual(pair.after_restore(p, 12, 13, partial=True, role="slave").binding, b)
        self.assertIsNone(pair.forget(p).binding)


class ForgetDealsTests(unittest.TestCase):
    """Part 14-4 (OPEN-2, the owner's decision of 05/12, option 1): «Dimentica gli affari», the
    second way out of the R53 hold (`pair.forget_deals`): the deals go from the pair file only,
    the hold ends, `next_deal` is kept, and the forgotten deals are remembered by the newest copy
    (a held restore mark, R76 / R79) so a later restore of a copy that knew them is judged on them."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "coppia.json")
        self.loan = dl(1, "done", "loan_ab", mv=12, sv=13, digest=DIG[1])
        self.sale = dl(2, "master_written", "sale_ab", mv=31, digest=DIG[2])

    def held(self, *extra, newest=40):
        """A pair held `deals_unknown` by a restore of a copy not known (version None): a done
        loan (M=12, S=13) and a sale written in the master (M=31); `newest` the safety copy."""
        p0 = born(self.loan, self.sale, *extra, bases=((9, S1), (13, S2)))
        p1 = pair.after_restore(p0, None, newest=newest)
        self.assertEqual((p1.blocked, p1.deals), (pair.DEALS_UNKNOWN, (self.loan, self.sale)))
        return p0, p1

    def test_forget_deals_only_during_the_hold(self):
        _p0, p1 = self.held()
        stopped = dataclasses.replace(p1, blocked="reload_differs", blocked_detail="{}")
        for name, p in (("no pair", pair.Pair()), ("deals, no stop", born(self.loan, self.sale)),
                        ("another stop", stopped),
                        ("a pending write", dataclasses.replace(
                            born(self.loan), pending=pair.Pending("master", "deal", "x", 1, 14, None)))):
            with self.subTest(name):
                with self.assertRaises(ValueError) as e:
                    pair.forget_deals(p, 42, listed=list(range(6, 43)))
                self.assertEqual(str(e.exception), "forget_not_held")

    def test_hold_exits_by_forgetting_the_deals(self):
        _p0, p1 = self.held()
        listed = list(range(6, 43))
        q = pair.forget_deals(p1, 42, listed=listed)
        self.assertEqual((q.deals, q.blocked, q.blocked_detail, q.next_deal), ((), "", "", p1.next_deal))
        # nothing else of the pair changes: clubs, birth, bases, base, digest, binding, pending
        self.assertEqual(dataclasses.replace(q, deals=p1.deals, blocked=p1.blocked,
                                             blocked_detail=p1.blocked_detail, restores=p1.restores), p1)
        self.assertEqual(q.binding, p1.binding)
        kept = dataclasses.replace(p1, pending=pair.Pending("slave", "loop_slave", "x", 1, 2, None))
        self.assertEqual(pair.forget_deals(kept, 42, listed=listed).pending, kept.pending)
        # the deals are remembered by the newest copy, held: the worlds of that copy are the ones
        # whose deals are not known; R87: the mark says they were forgotten (`forgot`)
        self.assertEqual(q.restores, (pair.RestoreMark(42, p1.deals, None, True, p1.deals),))
        # doing it twice: refused, the caller changes nothing
        with self.assertRaises(ValueError):
            pair.forget_deals(q, 42, listed=listed)
        # a number is never used again (R57)
        self.assertEqual(q.next_deal, 3)

    def test_a_later_restore_of_a_copy_that_knew_the_deals(self):
        # R76 / R79 on the forget's mark (copy 42): an older copy is judged on the forgotten deals
        # by the versions, as it would have been without the forget; the forget's own copy holds
        # again; a copy made after the forget holds no deal
        _p0, p1 = self.held()
        q = pair.forget_deals(p1, 42, listed=list(range(6, 43)))
        for version in (32, 30, 20, 14):
            with self.subTest(version=version):
                r, without = pair.after_restore(q, version, newest=43), pair.after_restore(p1, version, newest=43)
                self.assertEqual((r.deals, r.b_digest, r.blocked), (without.deals, without.b_digest, without.blocked))
        r = pair.after_restore(q, 32, newest=43)
        self.assertEqual((_states(r), r.b_digest, r.blocked), ([(1, "done"), (2, "master_written")], DIG[2], ""))
        self.assertEqual(pair.restore_report(q, r, 32), [("deal_back_restore", 1), ("deal_back_restore", 2)])
        r = pair.after_restore(q, 30, newest=43)                   # before the sale's master write
        self.assertEqual((_states(r), r.blocked), ([(1, "done")], ""))
        r = pair.after_restore(q, 42, newest=43)                   # the forget's own copy
        self.assertEqual((r.deals, r.b_digest, r.blocked), (p1.deals, None, pair.DEALS_UNKNOWN))
        r = pair.after_restore(q, 43, newest=44)                   # made after the forget
        self.assertEqual((r.deals, r.blocked), ((), ""))
        # «Recupera slot» of a copy that knew the deals: the two worlds would disagree on them
        for role in pair.ROLES:
            with self.subTest(role=role):
                self.assertEqual(pair.timeline_refusal(q, 32, role), (1, 2))
                self.assertEqual(pair.timeline_refusal(q, 43, role), ())

    def test_the_holds_own_safety_copy_holds_again(self):
        # forgotten right after the restore that held (no copy made since): the newest copy is that
        # restore's own safety copy 40, so a later «Ripristina» of copy 40 holds again (safe; the
        # hold's way out is an older copy, or forgetting again) - pinned as built
        _p0, p1 = self.held()
        q = pair.forget_deals(p1, 40, listed=list(range(6, 41)))
        self.assertEqual(q.restores, (pair.RestoreMark(40, p1.deals, None, True, p1.deals),))
        r = pair.after_restore(q, 40, newest=41)
        self.assertEqual((r.deals, r.blocked), (p1.deals, pair.DEALS_UNKNOWN))
        self.assertEqual(pair.after_restore(q, 32, newest=41).blocked, "")

    def test_no_copy_to_remember(self):
        _p0, p1 = self.held()
        # no copy listed: nothing can be restored, no mark
        self.assertEqual(pair.forget_deals(p1, None, listed=[]).restores, ())
        # the restore that held made a mark (a `new` deal dropped) and no copy was made since:
        # every copy already belongs to that mark's timeline; never replaced (R79 (2))
        _p0, p1 = self.held(dl(3, "new"))
        self.assertEqual([m.copy for m in p1.restores], [40])
        q = pair.forget_deals(p1, 40, listed=list(range(6, 41)))
        # R87: that mark is not replaced (its deals, digest and held stay), it only learns which
        # deals were forgotten, so a «Recupera slot» of every copy up to it is refused
        self.assertEqual(q.restores, (dataclasses.replace(p1.restores[0], forgot=p1.deals),))
        self.assertEqual(pair.after_restore(q, 40, newest=41).deals, _p0.deals)   # R76: as it was
        for role in pair.ROLES:
            for version in (40, 32, 12):
                with self.subTest(role=role, version=version):
                    self.assertEqual(pair.forget_refusal(q, version, role), (1, 2))
        # a later copy: a mark of its own; marks older than every listed copy go (`prune_marks`)
        q = pair.forget_deals(p1, 45, listed=list(range(41, 46)))
        self.assertEqual(q.restores, (pair.RestoreMark(45, p1.deals, None, True, p1.deals),))

    def test_forgotten_pair_in_the_file(self):
        _p0, p1 = self.held()
        q = pair.forget_deals(p1, 42, listed=list(range(6, 43)))
        pair.save(q, self.path)
        self.assertEqual(pair.load_checked(self.path), (q, False))
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual((raw["deals"], raw["blocked"], raw["next_deal"]), ([], "", 3))
        self.assertEqual([(m["copy"], m["held"], len(m["deals"])) for m in raw["restores"]], [(42, True, 2)])


class ForgetRecoverTests(unittest.TestCase):
    """Ruling R87 (MUST-1): after «Dimentica gli affari», a «Recupera slot» of a copy made up to the
    forget is refused (`pair.forget_refusal`): DualML no longer knows in which worlds a forgotten deal
    is, so one slot of such a copy could split it, and the pair would say "no deal". The reviewer's
    probe: a loan A->B written into the master after copy 2 and delivered after copy 3; an unknown
    restore holds the pair (safety copy 5); the owner, rightly, answers yes and forgets."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "coppia.json")
        self.loan = dl(1, "done", "loan_ab", mv=2, sv=3)
        self.known = pair.Pair(a=3, b=7, born=True, deals=(self.loan,), next_deal=2)
        self.held = pair.after_restore(self.known, None, 5, listed=[1, 2, 3, 4, 5])
        self.forgot = pair.forget_deals(self.held, 5, [1, 2, 3, 4, 5])

    def test_the_reviewers_probe(self):
        self.assertEqual((self.held.blocked, self.forgot.deals, self.forgot.blocked),
                         (pair.DEALS_UNKNOWN, (), ""))
        # before the forget: the master's slot alone of copies 1 and 2 was refused (R54)
        for copy in (1, 2):
            self.assertEqual(pair.restore_refusal(self.held, copy, "master"), (1,))
        for role in pair.ROLES:
            for copy in (1, 2, 3, 4, 5):
                with self.subTest(role=role, copy=copy):
                    self.assertEqual(pair.forget_refusal(self.forgot, copy, role), (1,))
                    with self.assertRaises(ValueError) as e:      # 14-4: deals [], no hold
                        pair.after_restore(self.forgot, copy, 6, partial=True, role=role)
                    self.assertIn("restore_refused", str(e.exception))
            with self.subTest(role=role, copy="not known"):
                self.assertEqual(pair.forget_refusal(self.forgot, None, role), (1,))
                with self.assertRaises(ValueError):
                    pair.after_restore(self.forgot, None, 6, partial=True, role=role)
            with self.subTest(role=role, copy=6):                # made after the forget
                self.assertEqual(pair.forget_refusal(self.forgot, 6, role), ())
                out = pair.after_restore(self.forgot, 6, 7, partial=True, role=role)
                self.assertEqual((out.deals, out.blocked), ((), ""))
        # a full restore is not refused for it: it is judged on the forget's mark (R76)
        for copy in (None, 1, 2, 3, 4, 5, 6):
            self.assertEqual(pair.forget_refusal(self.forgot, copy, None), ())
        self.assertEqual(_states(pair.after_restore(self.forgot, 4, 6)), [(1, "done")])

    def test_a_full_restore_across_the_forget_carries_it_on(self):
        # the simulation's seed 142: «Ripristina» of copy 1 (before the loan's write) drops nothing
        # (the pair has no deal), but takes the worlds back to before the forget; copy 6, its safety
        # copy, holds the loan as the forget left it (in both worlds, or in neither): its master or
        # its slave alone with the other world of now could split it
        r = pair.after_restore(self.forgot, 1, 6, listed=[1, 2, 3, 4, 5, 6])
        self.assertEqual((r.deals, r.blocked), ((), ""))
        self.assertEqual([(m.copy, numbers(dataclasses.replace(r, deals=m.forgot))) for m in r.restores],
                         [(5, [1]), (6, [1])])
        for role in pair.ROLES:
            for copy in (6, 5, 1):
                with self.subTest(role=role, copy=copy):
                    self.assertEqual(pair.forget_refusal(r, copy, role), (1,))
                    with self.assertRaises(ValueError):
                        pair.after_restore(r, copy, 7, partial=True, role=role)
        # the stop on the loan's player names the forget's own copy (5), not the mark carrying it on
        self.assertEqual(pair.forgotten_players(r), {1001: (1, 5)})
        # R88 (m-a): once copy 5 and its mark have rotated away only the carrying mark (6) is left:
        # the copies before it were made after the forget, so no copy is named
        gone = pair.with_base(r, S1, 7, listed=[6, 7])
        self.assertEqual(([m.copy for m in gone.restores], pair.forgotten_players(gone)), ([6], {1001: (1, None)}))
        # «Ripristina» of a copy made after every forget carries nothing (its worlds are the
        # forget's own timeline): no mark when the deals do not change
        self.assertEqual(pair.after_restore(self.forgot, 6, 7).restores, self.forgot.restores)
        # R79 (2): no copy above the last mark (a later restore's, 8): that mark learns the forget
        q = dataclasses.replace(self.forgot, restores=self.forgot.restores + (pair.RestoreMark(8, ()),))
        r = pair.after_restore(q, 3, 8, listed=list(range(1, 9)))
        self.assertEqual([m.copy for m in r.restores], [5, 8])
        self.assertEqual((r.restores[1].deals, numbers(dataclasses.replace(r, deals=r.restores[1].forgot))),
                         ((), [1]))
        self.assertEqual(pair.forget_refusal(r, 7, "slave"), (1,))

    def test_a_restore_with_the_newest_copy_not_known_holds(self):
        # R88 (SHOULD-2; R79 (5) changed): the listing raised and no safety copy was made, so no mark
        # can be used: «Ripristina» of a copy made before the forget holds the forgotten loan
        # (f86d51e: no deal and no hold, while the master may hold the loan's write alone)
        for copy in (1, 3, 5, None):
            with self.subTest(copy=copy):
                r = pair.after_restore(self.forgot, copy, None, listed=None, sure=False)
                self.assertEqual((numbers(r), r.blocked, r.b_digest), ([1], pair.DEALS_UNKNOWN, None))
                self.assertEqual(json.loads(r.blocked_detail), {"data": [1], "version": copy})
        # a copy made after every forget and every mark: as before, no deal, no hold
        r = pair.after_restore(self.forgot, 6, None, listed=None, sure=False)
        self.assertEqual((r.deals, r.blocked), ((), ""))
        # with R76's restore marks only (no forget): a copy of a mark's timeline holds that mark's
        # deals (f86d51e: none) - copy 15 is the safety copy of a restore of 11 that dropped the loan
        loan = dl(1, "done", "loan_ab", mv=12, sv=13, digest=DIG[1])
        dropped = pair.after_restore(born(loan, bases=((9, S1), (13, S2))), 11, newest=15)
        self.assertEqual((dropped.deals, [m.copy for m in dropped.restores]), ((), [15]))
        for copy in (14, 15):
            with self.subTest(copy=copy):
                r = pair.after_restore(dropped, copy, None, listed=None, sure=False)
                self.assertEqual((r.deals, r.blocked), ((loan,), pair.DEALS_UNKNOWN))
        r = pair.after_restore(dropped, 16, None, listed=None, sure=False)
        self.assertEqual((r.deals, r.blocked), ((), ""))
        # the hold is the R53 hold: «Dimentica gli affari» ends it, a known copy is judged again
        self.assertEqual(pair.forget_deals(pair.after_restore(dropped, 14, None, sure=False), 16,
                                           list(range(9, 17))).blocked, "")
        back = pair.after_restore(pair.after_restore(dropped, 14, None, sure=False), 15, 16)   # its mark's copy
        self.assertEqual((back.deals, back.blocked), ((loan,), ""))

    def test_the_same_mark_learns_a_second_forget(self):
        # R79 (2) twice on one mark: what it already remembered stays (review's mutant N12)
        sale = dl(2, "done", "sale_ab", mv=30, sv=31)
        p = pair.Pair(a=3, b=7, born=True, deals=(sale,), next_deal=3, blocked=pair.DEALS_UNKNOWN,
                      blocked_detail='{"data": [2], "version": null}',
                      restores=(pair.RestoreMark(40, (), None, False, (self.loan,)),))
        q = pair.forget_deals(p, 40, list(range(30, 41)))
        self.assertEqual(q.restores, (pair.RestoreMark(40, (), None, False, (self.loan, sale)),))
        self.assertEqual(pair.forget_refusal(q, 35, "slave"), (1, 2))

    def test_a_hold_never_names_an_orphan_option(self):
        # R88: a mark's option whose loan was only registered goes (R55), and with nothing more
        # than the deals left there is no hold of its own
        odd = pair.RestoreMark(5, (dl(1, "new", "loan_ab"), dl(2, "done", "option", of_deal=1)))
        p = pair.Pair(a=3, b=7, born=True, next_deal=3, restores=(odd,))
        r = pair.after_restore(p, 3, None, listed=None, sure=False)
        self.assertEqual((r.deals, r.blocked), ((), ""))

    def test_the_refusal_goes_with_the_copies(self):
        # every copy up to the forget's rotated away: its mark goes, nothing left to refuse
        q = pair.with_base(self.forgot, S1, 7, listed=[6, 7])
        self.assertEqual(q.restores, ())
        for role in pair.ROLES:
            self.assertEqual(pair.forget_refusal(q, 6, role), ())
        # the refusal's text names the newest forget's copy, not a later restore's mark (copies
        # after the forget's may be recovered one slot at a time)
        later = dataclasses.replace(self.forgot, restores=self.forgot.restores + (pair.RestoreMark(8, ()),))
        self.assertEqual((pair.last_forget_copy(later), pair.forget_refusal(later, 6, "master")), (5, ()))
        self.assertIsNone(pair.last_forget_copy(self.known))
        # a pair without a forget: never
        self.assertEqual(pair.forget_refusal(self.known, 1, "slave"), ())
        self.assertEqual(pair.forget_refusal(self.held, 1, "slave"), ())

    def test_forgotten_deals_are_never_deals_again(self):
        swap = dataclasses.replace(dl(2, "done", "swap", mv=2, sv=3), other_player=2002)
        held = pair.after_restore(pair.Pair(a=3, b=7, born=True, deals=(self.loan, swap), next_deal=3),
                                  None, 5, listed=[1, 2, 3, 4, 5])
        q = pair.forget_deals(held, 5, [1, 2, 3, 4, 5])
        self.assertEqual(q.deals, ())                          # nothing offered, counted or acted on
        # only for the texts: the players of the forgotten deals, the deal and the forget's copy
        self.assertEqual(pair.forgotten_players(q), {1001: (1, 5), 1002: (2, 5), 2002: (2, 5)})
        # a deal a full restore brought back is a deal again, not a forgotten one
        back = pair.after_restore(self.forgot, 4, 6)
        self.assertEqual(numbers(back), [1])
        self.assertEqual(pair.forgotten_players(back), {})
        self.assertEqual(pair.forgotten_players(self.known), {})

    def test_the_pair_file(self):
        pair.save(self.forgot, self.path)
        self.assertEqual(pair.load_checked(self.path), (self.forgot, False))
        with open(self.path, encoding="utf-8") as f:
            raw = json.load(f)
        mark = raw["restores"][0]
        # the keys a reader of 14-4 reads are as 14-4 wrote them; `forgot` is one more key
        self.assertEqual((mark["copy"], mark["held"], mark["b_digest"], [d["number"] for d in mark["deals"]]),
                         (5, True, None, [1]))
        self.assertEqual([d["number"] for d in mark["forgot"]], [1])
        # a pair file of before R87 (no `forgot`): loads as before, a plain mark
        del mark["forgot"]
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        p = pair.load(self.path)
        self.assertEqual(p.restores, (pair.RestoreMark(5, (self.loan,), None, True),))
        self.assertEqual(pair.forget_refusal(p, 3, "slave"), ())
        # a malformed `forgot` is no pair (as a malformed deal list)
        for bad in ("x", [{"number": 1}], [dict(raw["restores"][0]["deals"][0], number=9)]):
            with self.subTest(bad=bad):
                mark["forgot"] = bad
                with open(self.path, "w", encoding="utf-8") as f:
                    json.dump(raw, f)
                self.assertEqual(pair.peek(self.path), (None, pair.INVALID))


ROMA_T, WREX_T = 0x001F4023, 0x05ED410F
MARKED_ON = datetime.date(2026, 12, 5)


class ProvaMarkTests(unittest.TestCase):
    """The "coppia di prova" marker (owner's decision of 05/12, R91): the mark a pair born with
    `nascita --coppia-di-prova` or written by a seed script carries, tied to DualML's folder, the
    save folder, the slots and the clubs it was made for (A1-A11 of the design)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.abspath(tmp.name)
        self.path = os.path.join(self.dir, "coppia.json")
        from dualml import config
        self.config = config
        c = config.default_config(self.dir)
        c = config.register(c, "master", ROMA_T, "AS Roma")
        self.cfg = config.register(c, "slave", WREX_T, "Wrexham AFC")
        self.binding = pair.binding_of(self.cfg)

    def mark(self, origin="birth", seed="", **over):
        b = self.binding
        fields = dict(origin=origin, marked_on=MARKED_ON, seed=seed, pair_dir=self.dir,
                      save_dir=b.save_dir, master_slot=b.master_slot, slave_slot=b.slave_slot,
                      master_club=b.master_club, slave_club=b.slave_club)
        fields.update(over)
        return pair.ProvaMark(**fields)

    def marked(self, mark=None, **fields):
        fields.setdefault("binding", self.binding)
        return pair.Pair(prova_mark=mark or self.mark(), **fields)

    def raw(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def write_raw(self, raw):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)

    def mark_json(self, **over):
        d = {"origin": "birth", "marked_on": "2026-12-05", "seed": "", "pair_dir": self.dir,
             "save_dir": self.binding.save_dir, "master_slot": 1, "slave_slot": 2,
             "master_club": ROMA_T, "slave_club": WREX_T}
        d.update(over)
        return d

    # -- A1, A2, A3, A4: the pair file ---------------------------------------------------
    def test_a1_round_trip_under_the_key_test_pair(self):
        self.assertEqual(pair.PROVA_ORIGINS, ("birth", "seed"))
        for mark in (self.mark(), self.mark("seed", "seed_f3.py")):
            with self.subTest(origin=mark.origin):
                p = dataclasses.replace(_full(), binding=self.binding, prova_mark=mark)
                pair.save(p, self.path)
                self.assertEqual(self.raw()["test_pair"], {
                    "origin": mark.origin, "marked_on": "2026-12-05", "seed": mark.seed,
                    "pair_dir": self.dir, "save_dir": self.binding.save_dir, "master_slot": 1,
                    "slave_slot": 2, "master_club": ROMA_T, "slave_club": WREX_T})
                got, state = pair.peek(self.path)
                self.assertEqual(state, pair.OK)
                self.assertEqual(got.prova_mark, mark)
                self.assertEqual(got, p)
                for f in dataclasses.fields(pair.ProvaMark):
                    self.assertEqual(getattr(got.prova_mark, f.name), getattr(mark, f.name))

    def test_a2_absent_or_null_is_no_mark(self):
        pair.save(_full(), self.path)
        self.assertIsNone(self.raw()["test_pair"])                 # an unmarked pair: null
        self.assertIsNone(pair.load(self.path).prova_mark)
        raw = self.raw()
        del raw["test_pair"]                                       # a file of before the marker
        self.write_raw(raw)
        got, state = pair.peek(self.path)
        self.assertEqual((state, got.prova_mark), (pair.OK, None))

    def test_a3_a_malformed_mark_is_no_pair(self):
        cases = {"bad origin": self.mark_json(origin="window"),
                 "seed empty for seed": self.mark_json(origin="seed", seed=""),
                 "seed set for birth": self.mark_json(seed="x.py"),
                 "bad date": self.mark_json(marked_on="05/12/2026"),
                 "slot 0": self.mark_json(slave_slot=0),
                 "slot not int": self.mark_json(master_slot="1"),
                 "null club": self.mark_json(master_club=None),
                 "pair_dir not text": self.mark_json(pair_dir=3),
                 # F-8 (marker review m-4): a folder the reader would resolve against its own
                 # working folder is no mark either (mark_prova refuses it too)
                 "pair_dir empty": self.mark_json(pair_dir=""),
                 "pair_dir relative": self.mark_json(pair_dir="dualml_here"),
                 "pair_dir dot": self.mark_json(pair_dir="."),
                 # F-9 (review of F-8, m-6): the save folder too (the product writes it absolute:
                 # `bind` and `mark_prova`)
                 "save_dir empty": self.mark_json(save_dir=""),
                 "save_dir relative": self.mark_json(save_dir="save"),
                 "save_dir dot": self.mark_json(save_dir="."),
                 "non-object": [1, 2]}
        for key in self.mark_json():
            missing = self.mark_json()
            del missing[key]
            cases["missing " + key] = missing
        for name, bad in cases.items():
            with self.subTest(name):
                pair.save(dataclasses.replace(_full(), binding=self.binding), self.path)
                raw = self.raw()
                raw["test_pair"] = bad
                self.write_raw(raw)
                self.assertEqual(pair.peek(self.path), (None, pair.INVALID))
                got, state, _detail, _reset = pair.load_state(self.path)
                self.assertEqual((got, state), (pair.Pair(), pair.HELD))
                self.assertTrue(os.path.exists(self.path + ".rotto"))
                os.remove(self.path + ".rotto")

    def test_a4_a_mark_with_no_binding_loads_and_is_held(self):
        pair.save(_full(), self.path)                              # binding null
        raw = self.raw()
        raw["test_pair"] = self.mark_json()
        self.write_raw(raw)
        got, state = pair.peek(self.path)
        self.assertEqual(state, pair.OK)                           # not .rotto (P5, revision 2)
        self.assertIsNone(got.binding)
        self.assertEqual(got.prova_mark, self.mark())
        self.assertEqual(pair.prova_differences(got, self.cfg, self.dir), ("no_binding",))
        self.assertFalse(pair.is_prova_pair(got, self.cfg, self.dir))
        raw["binding"] = None
        raw.pop("binding")                                         # absent, as before F-6
        self.write_raw(raw)
        got, state = pair.peek(self.path)
        self.assertEqual(state, pair.OK)
        self.assertEqual(pair.prova_differences(got, self.cfg, self.dir), ("no_binding",))

    # -- A5: the place check ---------------------------------------------------------
    def test_a5_an_unmarked_pair_has_no_difference_ever(self):
        other = dataclasses.replace(self.cfg, save_dir=os.path.join(self.dir, "altrove"),
                                    slave=self.config.World(9))
        for p in (pair.Pair(), _full(), dataclasses.replace(_full(), binding=self.binding)):
            for cfg in (self.cfg, other):
                for pair_dir in (self.dir, os.path.join(self.dir, "altra"), None):
                    with self.subTest(p=p.born, cfg=cfg.save_dir, pair_dir=pair_dir):
                        self.assertEqual(pair.prova_differences(p, cfg, pair_dir), ())
                        self.assertFalse(pair.is_prova_pair(p, cfg, pair_dir))

    def test_a5_each_code_alone_and_their_order(self):
        p = self.marked()
        self.assertEqual(pair.prova_differences(p, self.cfg, self.dir), ())
        self.assertTrue(pair.is_prova_pair(p, self.cfg, self.dir))
        other_save = dataclasses.replace(self.cfg, save_dir=os.path.join(self.dir, "altrove"))
        other_slots = dataclasses.replace(self.cfg, slave=dataclasses.replace(self.cfg.slave, slot=9))
        other_clubs = self.config.register(self.cfg, "master", 0x0000AAAA, "Inter")
        unreg = dataclasses.replace(self.cfg, slave=self.config.World(2))
        cases = (("dualml_folder", p, self.cfg, os.path.join(self.dir, "altra")),
                 ("save_folder", p, other_save, self.dir),
                 ("slots", p, other_slots, self.dir),
                 ("clubs", p, other_clubs, self.dir),
                 ("clubs", p, unreg, self.dir),
                 ("no_binding", dataclasses.replace(p, binding=None), self.cfg, self.dir))
        for code, q, cfg, pair_dir in cases:
            with self.subTest(code):
                self.assertEqual(pair.prova_differences(q, cfg, pair_dir), (code,))
                self.assertFalse(pair.is_prova_pair(q, cfg, pair_dir))
        every = dataclasses.replace(other_slots, save_dir=os.path.join(self.dir, "altrove"),
                                    master=self.config.World(1, 0x0000AAAA, "Inter"))
        self.assertEqual(pair.prova_differences(dataclasses.replace(p, binding=None), every,
                                                os.path.join(self.dir, "altra")),
                         ("no_binding", "dualml_folder", "save_folder", "slots", "clubs"))

    def test_a5_no_folder_given_is_a_difference(self):
        self.assertEqual(pair.prova_differences(self.marked(), self.cfg, None), ("dualml_folder",))
        self.assertFalse(pair.is_prova_pair(self.marked(), self.cfg, None))

    def test_a5_folders_compared_as_windows_does(self):
        # SHOULD C: DualML's folder and the save folder alike (letter case, a trailing
        # separator, "/" for "\"): the same folder
        p = self.marked()
        variants = (self.dir.upper(), self.dir + os.sep, self.dir.replace("\\", "/"))
        for v in variants:
            with self.subTest(dualml=v):
                self.assertEqual(pair.prova_differences(p, self.cfg, v), ())
        save = self.binding.save_dir
        for v in (save.upper(), save + os.sep, save.replace("\\", "/")):
            with self.subTest(save=v):
                self.assertEqual(pair.prova_differences(p, dataclasses.replace(self.cfg, save_dir=v),
                                                        self.dir), ())

    # -- A6: mark_prova ------------------------------------------------------------------
    def test_a6_mark_prova_refuses_a_pair_that_is_not_empty(self):
        empty = pair.Pair(binding=self.binding)
        not_empty = {"pending": pair.Pending("slave", "birth_slave", "x", 1, 2, None),
                     "born_version": 4, "birth_stage": "slave_done", "a": ROMA_T, "born": True,
                     "blocked": "write_failed", "deals": (dl(1, "new"),),
                     "prova_mark": self.mark()}
        for field, value in not_empty.items():
            with self.subTest(field):
                with self.assertRaises(ValueError) as e:
                    pair.mark_prova(dataclasses.replace(empty, **{field: value}), "birth", MARKED_ON,
                                    self.dir)
                self.assertEqual(str(e.exception), "prova_not_empty")

    def test_a6_mark_prova_refuses_a_binding_missing_or_bad_arguments(self):
        for name, b in (("no binding", None),
                        ("a club missing", dataclasses.replace(self.binding, slave_club=None))):
            with self.subTest(name):
                with self.assertRaises(ValueError) as e:
                    pair.mark_prova(pair.Pair(binding=b), "birth", MARKED_ON, self.dir)
                self.assertEqual(str(e.exception), "prova_no_binding")
        empty = pair.Pair(binding=self.binding)
        for name, args, kw in (("bad origin", ("window", MARKED_ON, self.dir), {}),
                               ("relative folder", ("birth", MARKED_ON, "relativa"), {}),
                               ("seed for birth", ("birth", MARKED_ON, self.dir), {"seed": "x.py"}),
                               ("no seed for seed", ("seed", MARKED_ON, self.dir), {}),
                               ("not a date", ("birth", "2026-12-05", self.dir), {})):
            with self.subTest(name):
                with self.assertRaises(ValueError):
                    pair.mark_prova(empty, *args, **kw)

    def test_a6_mark_prova_fills_from_the_binding_and_the_folder(self):
        empty = pair.Pair(binding=self.binding)
        got = pair.mark_prova(empty, "birth", MARKED_ON, self.dir)
        self.assertEqual(got.prova_mark, self.mark())
        self.assertEqual(got.binding, self.binding)
        self.assertEqual(dataclasses.replace(got, prova_mark=None), empty)
        self.assertIsNone(empty.prova_mark)                        # the input is not changed

    # -- A7, A8, A9: kept by every product path ----------------------------------------------
    def test_a7_restores_keep_the_mark(self):
        mark = self.mark()
        p = self.marked(mark, a=3, b=7, born=True, born_version=5, bases=((10, "a" * 64),))
        self.assertEqual(pair.after_restore(p, 12, 13).prova_mark, mark)                       # full
        self.assertEqual(pair.after_restore(p, 12, 13, partial=True, role="slave").prova_mark, mark)
        self.assertEqual(pair.after_restore(p, None, 13).prova_mark, mark)                     # unknown
        held = self.marked(mark, a=3, b=7, born=True, born_version=5, bases=((10, "a" * 64),),
                           deals=(dl(1, "master_written", mv=11, digest=DIG[1]),), next_deal=2)
        out = pair.after_restore(held, None, 13)
        self.assertEqual((out.blocked, out.prova_mark), (pair.DEALS_UNKNOWN, mark))           # held
        out = pair.after_restore(held, 12, 13, sure=False)
        self.assertEqual(out.prova_mark, mark)
        # a copy made before the birth: the pair goes, its mark with it
        self.assertEqual(pair.after_restore(p, 5, 13), pair.Pair())
        self.assertIsNone(pair.forget(p).prova_mark)

    def test_a8_deals_and_bases_keep_the_mark(self):
        mark = self.mark()
        p = self.marked(mark, a=3, b=7, born=True, born_version=5, deals=(dl(1, "new"),), next_deal=2)
        self.assertEqual(pair.cancel_deal(p, 1).prova_mark, mark)
        self.assertEqual(pair.with_base(p, "b" * 64, 14, [12, 13, 14]).prova_mark, mark)
        self.assertEqual(pair.with_base(p, "b" * 64, None).prova_mark, mark)
        held = pair.after_restore(self.marked(mark, a=3, b=7, born=True, born_version=5,
                                              deals=(dl(1, "master_written", mv=11, digest=DIG[1]),),
                                              next_deal=2), None, 13)
        self.assertEqual(pair.forget_deals(held, 13, [12, 13]).prova_mark, mark)

    def test_a9_a_marked_pair_is_never_empty(self):
        self.assertNotEqual(pair.Pair(prova_mark=self.mark()), pair.Pair())
        self.assertNotEqual(pair.Pair(binding=self.binding, prova_mark=self.mark()), pair.Pair())
        self.assertNotEqual(self.marked(), self.marked(self.mark("seed", "s.py")))

    # -- A10, A11: the seed scripts' two functions ----------------------------------------------
    def seeded(self, **kw):
        args = dict(cfg=self.cfg, pair_dir=self.dir, seed="seed_f3.py", on=MARKED_ON)
        fields = dict(a=ROMA_T, b=WREX_T, born=True, born_on=datetime.date(2026, 8, 1))
        fields.update(kw.pop("fields", {}))
        args.update(kw)
        return pair.seeded_prova_pair(args.pop("cfg"), args.pop("pair_dir"), args.pop("seed"),
                                      args.pop("on"), **fields)

    def test_a10_seeded_prova_pair_refusals(self):
        unreg = dataclasses.replace(self.cfg, slave=self.config.World(2))
        cases = {"binding passed": dict(fields={"binding": self.binding}),
                 "prova_mark passed": dict(fields={"prova_mark": self.mark()}),
                 "not a field": dict(fields={"colour": "red"}),
                 "a club not registered": dict(cfg=unreg),
                 "a differs": dict(fields={"a": 0x0000AAAA}),
                 "b differs": dict(fields={"b": ROMA_T}),
                 "seed empty": dict(seed=""),
                 "seed with a backslash": dict(seed="drivers\\seed.py"),
                 "seed with a slash": dict(seed="drivers/seed.py"),
                 "relative folder": dict(pair_dir="relativa"),
                 "not a date": dict(on="2026-12-05")}
        for name, kw in cases.items():
            with self.subTest(name):
                with self.assertRaises(ValueError):
                    self.seeded(**kw)

    def test_a10_seeded_prova_pair_good_case(self):
        p = self.seeded()
        self.assertEqual(p.binding, self.binding)
        self.assertEqual(p.prova_mark, self.mark("seed", "seed_f3.py"))
        self.assertEqual((p.a, p.b, p.born, p.born_on), (ROMA_T, WREX_T, True, datetime.date(2026, 8, 1)))
        self.assertTrue(pair.is_prova_pair(p, self.cfg, self.dir))

    def test_a11_save_seeded_refusals_write_nothing(self):
        good = self.seeded()
        other = os.path.join(self.dir, "altra")
        os.makedirs(other)
        cases = {"unmarked": (dataclasses.replace(good, prova_mark=None), self.path, ValueError),
                 "a birth mark": (dataclasses.replace(good, prova_mark=self.mark()), self.path, ValueError),
                 "no binding": (dataclasses.replace(good, binding=None), self.path, ValueError),
                 "another folder": (good, os.path.join(other, "coppia.json"), ValueError)}
        for name, (p, path, error) in cases.items():
            with self.subTest(name):
                before = folder_state(self.dir), folder_state(other)
                with self.assertRaises(error):
                    pair.save_seeded(p, path)
                self.assertEqual((folder_state(self.dir), folder_state(other)), before)
        for name, there in (("coppia.json", self.path), (".rotto", self.path + ".rotto"),
                            (".rotto.3", self.path + ".rotto.3")):
            with self.subTest(name):
                with open(there, "w", encoding="utf-8") as f:
                    f.write("{}")
                before = folder_state(self.dir)
                with self.assertRaises(FileExistsError):
                    pair.save_seeded(good, self.path)
                self.assertEqual(folder_state(self.dir), before)
                os.remove(there)

    def test_a11_save_seeded_good_case(self):
        p = self.seeded()
        pair.save_seeded(p, self.path)
        got, state = pair.peek(self.path)
        self.assertEqual((state, got), (pair.OK, p))
        self.assertEqual(got.binding, self.binding)
        self.assertTrue(pair.is_prova_pair(got, self.cfg, self.dir))
