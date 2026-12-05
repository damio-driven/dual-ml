"""Task 10: the deal model, its functions, and the preconditions of a deal between
the two user clubs (`dualml.sync.deals`)."""
import ast
import copy
import dataclasses
import datetime
import pathlib
import re
import struct
import tempfile
import unittest
import zlib
from unittest import mock

from dualml import blockmap
from dualml.sync import SyncError, clubs, deals, gate, layout as L, overlay, proven, transplant, usertables
from dualml.sync.deals import Deal
from tests import golden, syncfake
from tests.test_sync_turns import SPIKE_ENV, real_spike_dir
from tests.test_sync_usertables import TOOLS_SPOT, rows_keyed, where

D = datetime.date
A = 0x001F4023                    # AS Roma
B = 0x0422013B                    # Benevento
W = 0x05ED410F                    # Wrexham
OWN = [(0x22, 0x0280), (0x29, 0x0280), (0x24, 0x0280)]     # a player's own entries 0-2
PART = {A: [(0x12, 0x0340), (0x18, 0x0280), (0x02, 0x02C0)],
        B: [(0x52, 0x0340), (0x18, 0x0280)],
        W: [(0x4F, 0x0340), (0x17, 0x0280)]}
A_PLAYER, A_SLOT = 5000, 100      # the deal's player of club A
B_PLAYER, B_SLOT = 6000, 200      # the deal's player of club B
SUMMER = D(2026, 8, 10)


def put_entries(block: bytearray, slot: int, entries) -> None:
    """Entries 0..14 of the player in `slot` (`None` = an empty entry), the rest empty."""
    lo, hi = L.COMP_ENTRIES
    off = L.player_off(slot) + lo
    for i in range((hi - lo) // 4):
        e = entries[i] if i < len(entries) else None
        code, value = L.COMP_EMPTY if e is None else e
        struct.pack_into("<HH", block, off + 4 * i, code, value)


def world(user: int, date: D, b: int = B, mates: dict | None = None) -> bytearray:
    """A block of `user` at `date`, clubs A and `b`: the deal's player of A (slot 100)
    and of `b` (slot 200), each with his club's entries, and `mates[club]` club-mates
    (5 by default) from slot 101 / 201 on; each club's squad list holds its players.
    The user tables are zero: every row free."""
    mates = {A: 5, b: 5} if mates is None else mates
    blk = syncfake.blank_block()
    syncfake.put_club(blk, A, "Club A")
    syncfake.put_club(blk, b, "Club B")
    syncfake.set_user(blk, user)
    syncfake.set_date(blk, date)
    for club, slot, pid in ((A, A_SLOT, A_PLAYER), (b, B_SLOT, B_PLAYER)):
        squad = []
        for i in range(1 + mates.get(club, 0)):
            syncfake.put_player(blk, slot + i, pid + i, club)
            put_entries(blk, slot + i, OWN + PART[club])
            squad.append((slot + i, pid + i))
        syncfake.put_squad(blk, club, squad)
    return blk


POINTS_TABLE = 0x16EE864          # a user table of rule "fill", 40 rows
STATUS_TABLE = 0x17B5AB4


def fill_table(blk: bytearray, start: int = POINTS_TABLE, keep=None) -> None:
    """Key every row of user table `start` (no free row left); `keep` = (row, (slot, id))
    keys that row with that player instead."""
    s, stride, n, _ = next(t for t in L.USER_TABLES if t[0] == start)
    for k in range(n):
        struct.pack_into("<II", blk, s + stride * k, 7000 + k, 700000 + k)
    if keep is not None:
        struct.pack_into("<II", blk, s + stride * keep[0], *keep[1])


def keep_status_row(blk: bytearray, slot: int, pid: int) -> None:
    """A status row kept for (slot, pid), C3 (a former player: R52)."""
    struct.pack_into("<II", blk, STATUS_TABLE + 0x10 * 5, slot, pid)
    blk[STATUS_TABLE + 0x10 * 5 + L.STATUS_REL] = L.STATUS_LEFT


def pair_at(date: D, b: int = B, mates: dict | None = None, slave_date: D | None = None):
    master = world(A, date, b, mates)
    slave = world(b, slave_date or date, b, mates)
    return bytes(master), bytes(slave)


def deal(kind: str, **kw) -> Deal:
    base = dict(number=1, kind=kind, date=SUMMER, player=A_PLAYER, fee=20_000_000)
    if kind in (deals.SALE_BA, deals.LOAN_BA):
        base["player"] = B_PLAYER
    if kind == deals.SWAP:
        base["other_player"] = B_PLAYER
    if kind in (deals.LOAN_AB, deals.LOAN_BA):
        base.update(months=6, loan_end=D(2026, 12, 31))
    base.update(kw)
    return Deal(**base)


def loan_with_option(kind=deals.LOAN_AB, **kw) -> Deal:
    base = dict(number=1, months=6, loan_end=D(2026, 12, 31), option_fee=400_000_000,
                option_wage=40_000_000, option_end=D(2029, 8, 31), state="done")
    base.update(kw)
    return deal(kind, **base)


def option_of(loan: Deal, **kw) -> Deal:
    base = dict(number=2, kind=deals.OPTION, date=D(2026, 11, 18), player=loan.player,
                fee=loan.option_fee or 0, wage=loan.option_wage, contract_end=loan.option_end,
                of_deal=loan.number)
    base.update(kw)
    return Deal(**base)


ALL = frozenset(deals.FUNCTIONS)


class DatesTest(unittest.TestCase):
    def test_window_open_by_date(self):
        for date, open_, name in ((D(2026, 8, 31), True, "summer"), (D(2026, 9, 1), False, None),
                                  (D(2027, 1, 1), True, "winter"), (D(2027, 2, 1), False, None),
                                  (D(2026, 7, 1), True, "summer"), (D(2026, 6, 30), False, None),
                                  (D(2027, 1, 31), True, "winter"), (D(2026, 12, 31), False, None)):
            with self.subTest(date=date):
                self.assertIs(deals.window_open(date), open_)
                self.assertEqual(deals.window_of(date), name)

    def test_loan_end_for_both_windows_and_lengths(self):
        for date, months, end in ((D(2026, 8, 10), 6, D(2026, 12, 31)),
                                  (D(2026, 8, 10), 12, D(2027, 6, 30)),
                                  (D(2027, 1, 3), 6, D(2027, 6, 30)),     # P-1's date
                                  (D(2027, 1, 3), 12, D(2027, 12, 31)),
                                  (D(2027, 1, 15), 6, D(2027, 6, 30)),
                                  (D(2027, 1, 15), 12, D(2027, 12, 31))):
            with self.subTest(date=date, months=months):
                self.assertEqual(deals.loan_end_for(date, months), end)

    def test_loan_end_for_outside_a_window_or_other_length_raises(self):
        for date, months in ((D(2026, 9, 10), 6), (D(2026, 8, 10), 9), (D(2027, 2, 1), 12),
                             (D(2026, 8, 10), 0), (D(2026, 8, 10), True)):
            with self.subTest(date=date, months=months):
                with self.assertRaises(SyncError):
                    deals.loan_end_for(date, months)

    def test_contract_end_for(self):
        for date, years, end in ((D(2026, 8, 10), 3, D(2029, 8, 31)),
                                 (D(2026, 8, 1), 1, D(2027, 8, 31)),
                                 (D(2027, 1, 3), 1, D(2028, 8, 31)),      # P-1's screens
                                 (D(2027, 1, 3), 2, D(2029, 8, 31))):
            with self.subTest(date=date, years=years):
                self.assertEqual(deals.contract_end_for(date, years), end)

    def test_option_end_for_counts_from_the_loan_end(self):
        for loan_end, years, end in ((D(2027, 6, 30), 1, D(2028, 8, 31)),
                                     (D(2026, 12, 31), 3, D(2029, 8, 31)),
                                     (D(2027, 12, 31), 1, D(2028, 8, 31)),
                                     (D(2026, 12, 31), 5, D(2031, 8, 31))):
            with self.subTest(loan_end=loan_end, years=years):
                self.assertEqual(deals.option_end_for(loan_end, years), end)
        for years in (0, 6, -1, True, None):
            with self.subTest(years=years):
                with self.assertRaises(SyncError):
                    deals.option_end_for(D(2026, 12, 31), years)


class ModelTest(unittest.TestCase):
    def test_names(self):
        self.assertEqual(deals.KINDS, ("sale_ab", "sale_ba", "swap", "loan_ab", "loan_ba", "option"))
        self.assertEqual((deals.SALE_AB, deals.SALE_BA, deals.SWAP, deals.LOAN_AB, deals.LOAN_BA,
                          deals.OPTION), deals.KINDS)
        self.assertEqual(deals.FUNCTIONS, (
            "sale_ab", "sale_ba", "swap", "loan_ab_1231", "loan_ab_0630", "loan_ba_1231",
            "loan_ba_0630", "loan_ab_jan_1y", "loan_ba_jan_1y", "option_owner_a", "option_owner_b"))
        self.assertEqual(deals.TERMS, ("release_fee", "bonus_appearance", "bonus_win",
                                       "bonus_clean_sheet", "solidarity"))
        self.assertEqual(deals.STATES, ("new", "master_written", "done", "ended", "exercised"))

    def test_deal_fields_and_defaults(self):
        names = [f.name for f in dataclasses.fields(Deal)]
        self.assertEqual(names, [
            "number", "kind", "date", "player", "fee", "wage", "contract_end", "months",
            "loan_end", "other_player", "other_wage", "other_contract_end", "option_fee",
            "option_wage", "option_end", "of_deal", "release_fee", "bonus_appearance",
            "bonus_win", "bonus_clean_sheet", "solidarity", "rows", "other_rows", "state",
            "master_version", "slave_version", "master_digest"])        # master_digest: R68, Task 14
        d = Deal(1, deals.SALE_AB, SUMMER, 7, 100)
        self.assertEqual((d.state, d.master_version, d.slave_version, d.rows, d.master_digest),
                         ("new", None, None, None, None))
        with self.assertRaises(dataclasses.FrozenInstanceError):
            d.state = "done"

    def test_function_of_every_function(self):
        winter = D(2027, 1, 15)
        cases = {
            "sale_ab": (deal(deals.SALE_AB), None),
            "sale_ba": (deal(deals.SALE_BA), None),
            "swap": (deal(deals.SWAP), None),
            "loan_ab_1231": (deal(deals.LOAN_AB), None),
            "loan_ab_0630": (deal(deals.LOAN_AB, months=12, loan_end=D(2027, 6, 30)), None),
            "loan_ba_1231": (deal(deals.LOAN_BA), None),
            "loan_ba_0630": (deal(deals.LOAN_BA, months=12, loan_end=D(2027, 6, 30)), None),
            "loan_ab_jan_1y": (deal(deals.LOAN_AB, date=winter, months=12, loan_end=D(2027, 12, 31)), None),
            "loan_ba_jan_1y": (deal(deals.LOAN_BA, date=winter, months=12, loan_end=D(2027, 12, 31)), None),
            "option_owner_a": (option_of(loan_with_option()), loan_with_option()),
            "option_owner_b": (option_of(loan_with_option(deals.LOAN_BA)), loan_with_option(deals.LOAN_BA)),
        }
        self.assertEqual(set(cases), set(deals.FUNCTIONS))
        for name, (d, loan) in cases.items():
            with self.subTest(name):
                self.assertEqual(deals.function_of(d, loan), name)
        # the plan's edge cases
        self.assertEqual(deals.function_of(deal(deals.LOAN_BA, date=winter, months=6,
                                                loan_end=D(2027, 6, 30))), "loan_ba_0630")
        self.assertEqual(deals.function_of(deal(deals.LOAN_AB, months=12, loan_end=D(2027, 6, 30))),
                         "loan_ab_0630")
        jan_1y = dict(date=winter, months=12)
        for bad in (deal(deals.LOAN_AB, loan_end=D(2027, 3, 15)), deal(deals.LOAN_BA, loan_end=None),
                    deal("transfer"),
                    # a 12-month winter loan must end 31/12 of the deal's year
                    deal(deals.LOAN_AB, loan_end=D(2027, 6, 30), **jan_1y),
                    deal(deals.LOAN_BA, loan_end=D(2028, 12, 31), **jan_1y),
                    deal(deals.LOAN_AB, loan_end=D(2027, 12, 30), **jan_1y),
                    deal(deals.LOAN_BA, loan_end=None, **jan_1y)):
            with self.subTest(bad=bad):
                with self.assertRaises(SyncError):
                    deals.function_of(bad)

    def test_function_of_an_option_never_guesses(self):
        loan = loan_with_option()
        opt = option_of(loan)
        for bad_loan in (None, deal(deals.SALE_AB, number=1), dataclasses.replace(loan, number=7),
                         option_of(loan, number=1)):
            with self.subTest(loan=bad_loan):
                with self.assertRaises(SyncError):
                    deals.function_of(opt, bad_loan)

    def test_terms_of(self):
        self.assertEqual(deals.terms_of(deal(deals.SALE_AB)), frozenset())
        self.assertEqual(deals.terms_of(deal(deals.SALE_AB, release_fee=0)), frozenset())
        self.assertEqual(deals.terms_of(deal(deals.SALE_AB, release_fee=1)), frozenset({"release_fee"}))
        every = deal(deals.SALE_BA, release_fee=5, bonus_appearance=1, bonus_win=2,
                     bonus_clean_sheet=3, solidarity=10)
        self.assertEqual(deals.terms_of(every), frozenset(deals.TERMS))

    def test_loan_of_finds_the_loan_or_raises(self):
        loan = loan_with_option()
        other = deal(deals.SALE_BA, number=3)
        opt = option_of(loan)
        self.assertEqual(deals.loan_of(opt, [other, loan, opt]), loan)
        self.assertEqual(deals.loan_of(option_of(loan_with_option(deals.LOAN_BA)),
                                       (loan_with_option(deals.LOAN_BA),)),
                         loan_with_option(deals.LOAN_BA))
        for all_deals in ([other, opt], [], [dataclasses.replace(other, number=1), opt],
                          [loan, dataclasses.replace(loan, fee=1), opt]):
            with self.subTest(all_deals=all_deals):
                with self.assertRaises(SyncError):
                    deals.loan_of(opt, all_deals)
        with self.assertRaises(SyncError):                     # not an option
            deals.loan_of(loan, [loan])
        with self.assertRaises(SyncError):                     # an option of nothing
            deals.loan_of(dataclasses.replace(opt, of_deal=None), [loan])

    def test_explained_only_master_written(self):
        found = deals.explained([
            deal(deals.SALE_AB, number=1, player=11, state="master_written"),
            deal(deals.SWAP, number=2, player=21, other_player=22, state="master_written"),
            deal(deals.SALE_BA, number=3, player=31, state="new"),
            deal(deals.LOAN_AB, number=4, player=41, state="done"),
            deal(deals.LOAN_BA, number=5, player=51, state="ended"),
            deal(deals.SWAP, number=6, player=61, other_player=62, state="exercised"),
        ])
        self.assertEqual(found, frozenset({11, 21, 22}))
        self.assertEqual(deals.explained(()), frozenset())

    def test_proven_deal_switches(self):
        self.assertEqual(proven.DEAL_KINDS, frozenset())
        self.assertEqual(proven.DEAL_TERMS, frozenset())
        self.assertEqual(proven.PROBED_DEALS, frozenset(deals.FUNCTIONS))
        self.assertIn("option_owner_b", proven.PROBED_DEALS)
        self.assertLessEqual(proven.DEAL_KINDS, frozenset(deals.FUNCTIONS))
        self.assertLessEqual(proven.DEAL_TERMS, frozenset(deals.TERMS))


class ClubEntriesTest(unittest.TestCase):
    def club(self, parts, club=B, first=300):
        """A block with one player of `club` per entry list of `parts`, slots from `first`."""
        blk = syncfake.blank_block()
        syncfake.put_club(blk, club, "X")
        for i, part in enumerate(parts):
            syncfake.put_player(blk, first + i, 9000 + i, club)
            put_entries(blk, first + i, OWN + part)
        return blk

    def test_club_entries_takes_the_lowest_slot_holding_the_majority_codes(self):
        cup, league = (0x18, 0x0280), (0x52, 0x0340)
        parts = [
            [(0x18, 0x0280), None, (0x52, 0x0341)],           # 300, id 9000: the deal's player
            [(0x52, 0x0340), (0x18, 0x0280), (0x05, 0x02C0)], # 301: one code more
            [(0x18, 0x0283), None, None, (0x52, 0x0342)],     # 302: the club-mate (cards, a hole)
            [(0x52, 0x0340), (0x18, 0x0280)],                 # 303: exact, a higher slot
            [(0x52, 0x0340), (0x18, 0x0280)],                 # 304
            [(0x52, 0x0340), (0x18, 0x0280)],                 # 305
            [(0x52, 0x0340), (0x18, 0x0280)],                 # 306
        ]
        blk = self.club(parts)
        before = bytes(blk)
        self.assertEqual(deals.club_entries(blk, B, {9000}), (cup, league))
        self.assertEqual(deals._club_mate(blk, B, {9000}), (302, 6))
        self.assertEqual(bytes(blk), before)                  # never mutated
        # with the deal's player counted he is the club-mate, card bits cleared
        self.assertEqual(deals.club_entries(blk, B), (cup, league))
        # the club-mate's order is kept: 303 holds the league first
        self.assertEqual(deals.club_entries(blk, B, {9000, 9002}), (league, cup))
        # exactly 5 players besides the deal's pass (301, 303..306), 4 raise
        self.assertEqual(deals._club_mate(blk, B, {9000, 9002}), (303, 5))
        with self.assertRaises(SyncError) as e:
            deals.club_entries(blk, B, {9000, 9002, 9006})
        self.assertEqual(str(e.exception), "club_entries")
        # another club token: nothing is special about B
        other = self.club(parts, club=W)
        self.assertEqual(deals.club_entries(other, W, {9000}), (cup, league))
        with self.assertRaises(SyncError):
            deals.club_entries(other, B)                      # no player of B there

    def test_club_entries_majority_is_more_than_half_and_a_tie_refuses(self):
        x, y = (0x52, 0x0340), (0x18, 0x0280)
        # 4 of 7 hold Y: Y is the club's, the club-mate holds {X, Y} (the lowest such slot)
        blk = self.club([[x]] * 3 + [[x, y]] * 4)
        self.assertEqual(deals.club_entries(blk, B), (x, y))
        self.assertEqual(deals._club_mate(blk, B, ()), (303, 7))
        # 3 of 7 hold Y: not the club's, the club-mate holds {X}
        blk = self.club([[x, y]] * 3 + [[x]] * 4)
        self.assertEqual(deals.club_entries(blk, B), (x,))
        self.assertEqual(deals._club_mate(blk, B, ()), (303, 7))
        # 3 of 6 hold Y: whether Y is the club's cannot be told; refused, never picked
        # (no such tie in 586 clubs of 5+ players in four real dumps, measured 03/12)
        for parts in ([[x, y]] * 3 + [[x]] * 3, [[x]] * 3 + [[x, y]] * 3):
            with self.subTest(parts=parts):
                with self.assertRaises(SyncError) as e:
                    deals.club_entries(self.club(parts), B)
                self.assertEqual(str(e.exception), "club_entries")

    def test_club_entries_fails_closed(self):
        # every code held by 4 of 6 players, no player holding all three
        ab = [[(0x52, 0x0340), (0x07, 0x02C0)], [(0x52, 0x0340), (0x09, 0x02C0)],
              [(0x07, 0x02C0), (0x09, 0x02C0)]] * 2
        for name, parts in (("no player holds exactly the majority codes", ab),
                            ("the majority codes are empty", [[]] * 6),
                            ("fewer than 5 players", [[(0x52, 0x0340)]] * 4)):
            with self.subTest(name):
                with self.assertRaises(SyncError) as e:
                    deals.club_entries(self.club(parts), B)
                self.assertEqual(str(e.exception), "club_entries")
        # the player's own entries 0-2 never count
        blk = self.club([[(0x52, 0x0340)]] * 5)
        put_entries(blk, 300, [(0x52, 0x0340), (0x18, 0x0280), (0x99, 0x0280), (0x52, 0x0340)])
        self.assertEqual(deals.club_entries(blk, B), ((0x52, 0x0340),))
        self.assertEqual(deals._club_mate(blk, B, ()), (300, 5))


class RefusalsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.master, cls.slave = pair_at(SUMMER)
        cls.digest = overlay.club_digest(cls.slave, B)

    def refuse(self, d, *, master=None, slave=None, b=B, digest=None, busy=False, enabled=ALL,
               terms=frozenset(), loan=None):
        return deals.refusals(master or self.master, slave or self.slave, A, b,
                              self.digest if digest is None else digest, busy, d,
                              enabled, terms, loan)

    def test_refusals_in_order(self):
        sale = deal(deals.SALE_AB)
        self.assertEqual(self.refuse(sale), [])
        closed = pair_at(D(2026, 9, 10))
        short = pair_at(SUMMER, mates={A: 5, B: 3})          # B: 4 players, none of the deal
        other_date = pair_at(SUMMER, slave_date=D(2026, 8, 11))
        autumn = pair_at(D(2026, 11, 18))                     # outside any window
        loan = loan_with_option(option_fee=None)
        full_slave = bytearray(self.slave)
        fill_table(full_slave)
        kept_slave = bytearray(self.slave)
        keep_status_row(kept_slave, A_SLOT, A_PLAYER)
        one = {
            "kind_not_proven": dict(d=sale, enabled=ALL - {"sale_ab"}),
            "term_not_proven": dict(d=deal(deals.SALE_AB, release_fee=1)),
            "pair_busy": dict(d=sale, busy=True),
            "dates_differ": dict(d=sale, master=other_date[0], slave=other_date[1],
                                 digest=overlay.club_digest(other_date[1], B)),
            "b_not_returned": dict(d=sale, digest="00" * 32),
            "window_closed": dict(d=sale, master=closed[0], slave=closed[1],
                                  digest=overlay.club_digest(closed[1], B)),
            "club_entries_unknown": dict(d=sale, master=short[0], slave=short[1],
                                         digest=overlay.club_digest(short[1], B)),
            "no_option": dict(d=option_of(loan), loan=loan, master=autumn[0], slave=autumn[1],
                              digest=overlay.club_digest(autumn[1], B)),
            "table_full": dict(d=sale, slave=bytes(full_slave),
                               digest=overlay.club_digest(full_slave, B)),
            "newcomer_has_rows": dict(d=sale, slave=bytes(kept_slave),
                                      digest=overlay.club_digest(kept_slave, B)),
        }
        for code, kw in one.items():
            with self.subTest(code):
                self.assertEqual(self.refuse(**kw), [code])
        # R51: a sale on 18/11 is refused window_closed, the exercise of an option is not
        self.assertEqual(self.refuse(deal(deals.SALE_AB, date=D(2026, 11, 18)), master=autumn[0],
                                     slave=autumn[1], digest=overlay.club_digest(autumn[1], B)),
                         ["window_closed"])
        good = loan_with_option()
        self.assertEqual(self.refuse(option_of(good), loan=good, master=autumn[0], slave=autumn[1],
                                     digest=overlay.club_digest(autumn[1], B)), [])
        # everything at once, in the documented order: a sale (club entries) ...
        order = ["kind_not_proven", "term_not_proven", "pair_busy", "dates_differ",
                 "b_not_returned", "window_closed"]
        closed_short = (world(A, D(2026, 9, 10), mates={A: 5, B: 3}),
                        world(B, D(2026, 9, 11), mates={A: 5, B: 3}))
        for blk in closed_short:            # R49, R52: every world full, the newcomer kept
            fill_table(blk)
            keep_status_row(blk, A_SLOT, A_PLAYER)
        closed_short = tuple(bytes(blk) for blk in closed_short)
        got = self.refuse(deal(deals.SALE_AB, release_fee=1), master=closed_short[0],
                          slave=closed_short[1], digest="00" * 32, busy=True, enabled=frozenset())
        # R60: with earlier refusals the tables are not read: table_full and
        # newcomer_has_rows are left out although both worlds hold them
        self.assertEqual(got, order + ["club_entries_unknown"])
        # ... and an option on 18/11 (its loan without an option), which never asks the club
        # entries, brings no newcomer and is not refused window_closed (R51)
        got = self.refuse(option_of(loan, release_fee=1), master=closed_short[0],
                          slave=closed_short[1], digest="00" * 32, busy=True, enabled=frozenset(),
                          loan=loan)
        self.assertEqual(got, order[:-1] + ["no_option"])
        # the newcomer's codes, which appear together only when nothing earlier refuses, in
        # their order: table_full, then newcomer_has_rows
        both = bytearray(self.slave)
        fill_table(both)
        keep_status_row(both, A_SLOT, A_PLAYER)
        self.assertEqual(self.refuse(sale, slave=bytes(both), digest=overlay.club_digest(both, B)),
                         ["table_full", "newcomer_has_rows"])
        # one earlier refusal is enough to leave them out (R60)
        self.assertEqual(self.refuse(sale, slave=bytes(both), digest=overlay.club_digest(both, B),
                                     busy=True), ["pair_busy"])

    def test_refusals_with_a_stale_slave_give_b_not_returned(self):
        # R60, Task 11 review M1: B's player absent from B's squad list on the slave (the
        # slave moved on since the recorded digest) gives the b_not_returned line, not the
        # SyncError of his slot; the slot stays read from B's own world
        stale = bytearray(self.slave)
        syncfake.put_squad(stale, B, [(B_SLOT + i, B_PLAYER + i) for i in range(1, 6)])
        self.assertNotEqual(overlay.club_digest(stale, B), self.digest)
        for kind in (deals.SALE_BA, deals.LOAN_BA, deals.SWAP):
            with self.subTest(kind):
                self.assertEqual(self.refuse(deal(kind), slave=bytes(stale)), ["b_not_returned"])
                with self.assertRaises(SyncError):          # newcomer_refusals alone still raises
                    deals.newcomer_refusals(self.master, bytes(stale), A, B, deal(kind))

    def test_newcomer_who_is_a_market_row_of_the_receiving_club_is_refused(self):
        # R59: R52 as worded; a newcomer keyed in the receiving club's short table as a
        # market row (a player of the other club, no status row) is refused
        # newcomer_has_rows, although R48 would overwrite a market row; blocks unchanged
        for kind, side, club, newcomer in ((deals.SALE_AB, "slave", B, (A_SLOT, A_PLAYER)),
                                           (deals.LOAN_AB, "slave", B, (A_SLOT, A_PLAYER)),
                                           (deals.SALE_BA, "master", A, (B_SLOT, B_PLAYER)),
                                           (deals.LOAN_BA, "master", A, (B_SLOT, B_PLAYER))):
            with self.subTest(kind):
                blocks = {"master": bytearray(self.master), "slave": bytearray(self.slave)}
                struct.pack_into("<II", blocks[side], L.SHORT_TABLE + 0x18 * 4, *newcomer)
                blocks[side][L.SHORT_TABLE + 0x18 * 4 + 8] = 0x14
                self.assertEqual(usertables.short_kinds(bytes(blocks[side]), club)[4], "market")
                before = {k: bytes(v) for k, v in blocks.items()}
                self.assertEqual(deals.newcomer_refusals(blocks["master"], blocks["slave"], A, B,
                                                         deal(kind)), ["newcomer_has_rows"])
                self.assertEqual(self.refuse(deal(kind), master=bytes(blocks["master"]),
                                             slave=bytes(blocks["slave"]),
                                             digest=overlay.club_digest(blocks["slave"], B)),
                                 ["newcomer_has_rows"])
                self.assertEqual({k: bytes(v) for k, v in blocks.items()}, before)

    def test_no_loan_end_unknown_for_a_12_month_january_loan(self):
        master, slave = pair_at(D(2027, 1, 15))
        for kind in (deals.LOAN_AB, deals.LOAN_BA):
            with self.subTest(kind):
                d = deal(kind, date=D(2027, 1, 15), months=12, loan_end=D(2027, 12, 31))
                got = deals.refusals(master, slave, A, B, overlay.club_digest(slave, B), False, d,
                                     frozenset(), frozenset())
                self.assertEqual(got, ["kind_not_proven"])
                self.assertEqual(deals.refusals(master, slave, A, B, overlay.club_digest(slave, B),
                                                False, d, ALL, frozenset()), [])

    def newcomer(self, kind, master=None, slave=None):
        loan = loan_with_option() if kind == deals.OPTION else None
        d = option_of(loan) if loan else deal(kind)
        return deals.newcomer_refusals(bytes(master or self.master), bytes(slave or self.slave),
                                       A, B, d, loan)

    def test_newcomer_refusals_table_full(self):
        # R49: free tables for every kind: nothing
        for kind in deals.KINDS:
            with self.subTest(kind, tables="free"):
                self.assertEqual(self.newcomer(kind), [])
        full_m, full_s = bytearray(self.master), bytearray(self.slave)
        fill_table(full_m)
        fill_table(full_s, 0x1875B68)
        # the receiving world only: the slave for A -> B, the master for B -> A
        for kind, want_m, want_s in ((deals.SALE_AB, [], ["table_full"]), (deals.LOAN_AB, [], ["table_full"]),
                                     (deals.SALE_BA, ["table_full"], []), (deals.LOAN_BA, ["table_full"], []),
                                     (deals.OPTION, [], [])):
            with self.subTest(kind, full="master"):
                self.assertEqual(self.newcomer(kind, master=full_m), want_m)
            with self.subTest(kind, full="slave"):
                self.assertEqual(self.newcomer(kind, slave=full_s), want_s)
            with self.subTest(kind, full="both"):
                self.assertEqual(self.newcomer(kind, master=full_m, slave=full_s),
                                 ["table_full"] if kind != deals.OPTION else [])
        # a short table of 40 rows of unknown kind (keys that are no player: the low u16
        # 0xFCE6 is past the last slot) is full too. Correction of 05/12/2026 (F-10): these
        # bytes were written bytes.fromhex("e6fc4bed00009eb8"), as if a real key that is no
        # player; the real row so printed is a market row of player 40632 keyed with his
        # record word 0xE6FC4BED, and these bytes are it with each u32's bytes swapped
        alien = bytearray(self.slave)
        for k in range(40):
            struct.pack_into("<II", alien, L.SHORT_TABLE + 0x18 * k, 0xED4BFCE6, 0xB89E0000)
        self.assertEqual(self.newcomer(deals.SALE_AB, slave=alien), ["table_full"])
        # a swap: each world judged after the removal of its leaver (B's player in the
        # slave, A's player in the master); table_full listed once
        freed_m, freed_s = bytearray(self.master), bytearray(self.slave)
        fill_table(freed_m, keep=(17, (A_SLOT, A_PLAYER)))
        fill_table(freed_s, keep=(3, (B_SLOT, B_PLAYER)))
        wrong_m, wrong_s = bytearray(self.master), bytearray(self.slave)
        fill_table(wrong_m, keep=(17, (A_SLOT + 1, A_PLAYER + 1)))   # a club-mate, not the leaver
        fill_table(wrong_s, keep=(3, (B_SLOT + 1, B_PLAYER + 1)))
        for name, master, slave, want in (("freed by both leavers", freed_m, freed_s, []),
                                          ("master still full", wrong_m, freed_s, ["table_full"]),
                                          ("slave still full", freed_m, wrong_s, ["table_full"]),
                                          ("both still full", full_m, full_s, ["table_full"])):
            with self.subTest("swap", case=name):
                self.assertEqual(self.newcomer(deals.SWAP, master=master, slave=slave), want)

    def test_newcomer_refusals_newcomer_has_rows(self):
        # R52: the newcomer already keyed in a user table of the receiving world
        kept_m, kept_s = bytearray(self.master), bytearray(self.slave)
        keep_status_row(kept_m, B_SLOT, B_PLAYER)        # B's player, a former player of A
        keep_status_row(kept_s, A_SLOT, A_PLAYER)        # A's player, a former player of B
        for kind, want_m, want_s in ((deals.SALE_AB, [], ["newcomer_has_rows"]),
                                     (deals.LOAN_AB, [], ["newcomer_has_rows"]),
                                     (deals.SALE_BA, ["newcomer_has_rows"], []),
                                     (deals.LOAN_BA, ["newcomer_has_rows"], []),
                                     (deals.SWAP, ["newcomer_has_rows"], ["newcomer_has_rows"]),
                                     (deals.OPTION, [], [])):
            with self.subTest(kind, kept="master"):
                self.assertEqual(self.newcomer(kind, master=kept_m), want_m)
            with self.subTest(kind, kept="slave"):
                self.assertEqual(self.newcomer(kind, slave=kept_s), want_s)
        # after table_full, each listed once
        both = bytearray(kept_s)
        fill_table(both)
        self.assertEqual(self.newcomer(deals.SALE_AB, slave=both), ["table_full", "newcomer_has_rows"])
        both_m = bytearray(kept_m)
        fill_table(both_m)
        self.assertEqual(self.newcomer(deals.SWAP, master=both_m, slave=both),
                         ["table_full", "newcomer_has_rows"])

    def test_newcomer_refusals_player_not_in_his_squad_raises(self):
        # the slot of a moving player is read from his club's squad list, never guessed
        for kind, world_name, club in ((deals.SALE_AB, "master", A), (deals.SALE_BA, "slave", B),
                                       (deals.SWAP, "master", A), (deals.SWAP, "slave", B)):
            with self.subTest(kind, world=world_name):
                blocks = {"master": bytearray(self.master), "slave": bytearray(self.slave)}
                syncfake.put_squad(blocks[world_name], club, [])
                with self.assertRaises(SyncError):
                    deals.newcomer_refusals(bytes(blocks["master"]), bytes(blocks["slave"]), A, B,
                                            deal(kind))

    def test_newcomer_refusals_is_the_extension_point(self):
        sale = deal(deals.SALE_AB)
        with mock.patch.object(deals, "newcomer_refusals", return_value=["table_full"]) as nr:
            self.assertEqual(self.refuse(sale), ["table_full"])
            nr.assert_called_once_with(self.master, self.slave, A, B, sale, None)
        loan = loan_with_option(option_fee=None)
        closed_short = (bytes(world(A, D(2026, 9, 10), mates={A: 5, B: 3})),
                        bytes(world(B, D(2026, 9, 11), mates={A: 5, B: 3})))
        order =["kind_not_proven", "term_not_proven", "pair_busy", "dates_differ",
                 "b_not_returned", "window_closed"]
        # R60: with earlier refusals newcomer_refusals is not asked; those are returned
        for d, lo, want in ((deal(deals.SALE_AB, release_fee=1), None, order + ["club_entries_unknown"]),
                            (option_of(loan, release_fee=1), loan, order[:-1] + ["no_option"])):
            with self.subTest(d.kind):
                with mock.patch.object(deals, "newcomer_refusals", return_value=["table_full"]) as nr:
                    got = self.refuse(d, master=closed_short[0], slave=closed_short[1],
                                      digest="00" * 32, busy=True, enabled=frozenset(), loan=lo)
                    self.assertEqual(nr.call_count, 0)
                self.assertEqual(got, want)
        with mock.patch.object(deals, "newcomer_refusals", return_value=["x", "y"]):
            self.assertEqual(self.refuse(sale), ["x", "y"])

    def test_common_refusals_are_the_middle_four(self):
        middle = ("pair_busy", "dates_differ", "b_not_returned", "window_closed")
        closed = pair_at(D(2026, 9, 10), slave_date=D(2026, 9, 11))
        for master, slave, digest, busy in ((self.master, self.slave, self.digest, False),
                                            (self.master, self.slave, self.digest, True),
                                            (self.master, self.slave, None, False),
                                            (closed[0], closed[1], "00", True)):
            with self.subTest(busy=busy, digest=digest):
                common = deals.common_refusals(master, slave, A, B, digest, busy)
                full = deals.refusals(master, slave, A, B, digest, busy, deal(deals.SALE_AB),
                                      frozenset(), frozenset({"release_fee"}))
                self.assertEqual(common, [c for c in full if c in middle])
                self.assertEqual(full, ["kind_not_proven"] + common)
        self.assertEqual(deals.common_refusals(closed[0], closed[1], A, B, "00", True), list(middle))
        self.assertEqual(deals.common_refusals(self.master, self.slave, A, B, None, False),
                         ["b_not_returned"])

    def test_a_block_without_a_valid_date_raises(self):
        for which in ("master", "slave"):
            for raw in (b"\x00\x00\x00\x00", b"\xff\xff\x00\x00", struct.pack("<HBB", 2026, 2, 30)):
                with self.subTest(which=which, raw=raw):
                    blocks = {"master": bytearray(self.master), "slave": bytearray(self.slave)}
                    blocks[which][L.DATE_OFF:L.DATE_OFF + 4] = raw
                    with self.assertRaises(SyncError):
                        deals.common_refusals(bytes(blocks["master"]), bytes(blocks["slave"]),
                                              A, B, self.digest, False)
                    with self.assertRaises(SyncError):
                        deals.refusals(bytes(blocks["master"]), bytes(blocks["slave"]), A, B,
                                       self.digest, False, deal(deals.SALE_AB), ALL, frozenset())

    def test_an_option_without_its_loan_raises(self):
        loan = loan_with_option()
        for bad in (None, deal(deals.SALE_AB, number=1)):
            with self.subTest(loan=bad):
                with self.assertRaises(SyncError):
                    self.refuse(option_of(loan), loan=bad)

    def test_no_option_for_a_loan_without_option_or_ended(self):
        date = D(2026, 11, 18)
        for kind in (deals.LOAN_AB, deals.LOAN_BA):
            good = loan_with_option(kind)
            bad = {
                "no option fee": dataclasses.replace(good, option_fee=None),
                "ended": dataclasses.replace(good, state="ended"),
                "exercised": dataclasses.replace(good, state="exercised"),
                "not done yet": dataclasses.replace(good, state="new"),
                "written in the master only": dataclasses.replace(good, state="master_written"),
                "ends that day": dataclasses.replace(good, loan_end=date),
                "ended before": dataclasses.replace(good, loan_end=D(2026, 11, 17)),
                "no end": dataclasses.replace(good, loan_end=None),
            }
            with self.subTest(kind=kind, loan="good"):
                self.assertNotIn("no_option", self.refuse(option_of(good, date=date), loan=good))
            for name, loan in bad.items():
                with self.subTest(kind=kind, loan=name):
                    got = self.refuse(option_of(loan, date=date), loan=loan)
                    self.assertIn("no_option", got)
                    self.assertNotIn("club_entries_unknown", got)

    def test_club_entries_unknown_for_the_receiving_club(self):
        receiving = {deals.SALE_AB: ("b",), deals.LOAN_AB: ("b",), deals.SALE_BA: ("a",),
                     deals.LOAN_BA: ("a",), deals.SWAP: ("a", "b")}
        for b in (B, W):
            for kind, clubs_in in receiving.items():
                for short_side in ("a", "b"):
                    short = A if short_side == "a" else b
                    full = b if short_side == "a" else A
                    for case in ("four", "no exact"):
                        with self.subTest(b=hex(b), kind=kind, short=short_side, case=case):
                            d = deal(kind)
                            first, pid = (A_SLOT, A_PLAYER) if short == A else (B_SLOT, B_PLAYER)
                            in_deal = pid in (d.player, d.other_player)
                            besides = 4 if case == "four" else 6   # players besides the deal's
                            m = world(A, SUMMER, b, mates={short: besides - (0 if in_deal else 1),
                                                           full: 5})
                            if case == "no exact":     # each code held by 4 of 6, no one whole
                                start = first + 1 if in_deal else first
                                for i in range(6):
                                    put_entries(m, start + i, OWN + [[(0x60, 0x340), (0x61, 0x280)],
                                                                     [(0x60, 0x340), (0x62, 0x280)],
                                                                     [(0x61, 0x280), (0x62, 0x280)]][i % 3])
                            s = world(b, SUMMER, b)
                            got = deals.refusals(bytes(m), bytes(s), A, b, overlay.club_digest(s, b),
                                                 False, d, ALL, frozenset())
                            want = ["club_entries_unknown"] if short_side in clubs_in else []
                            self.assertEqual(got, want)
            with self.subTest(b=hex(b), kind="option"):
                loan = loan_with_option()
                m = world(A, D(2026, 11, 18), b, mates={A: 0, b: 0})
                s = world(b, D(2026, 11, 18), b)
                got = deals.refusals(bytes(m), bytes(s), A, b, overlay.club_digest(s, b), False,
                                     option_of(loan, number=2), ALL, frozenset(), loan)
                self.assertEqual(got, [])


class GoldenDealFieldsTest(unittest.TestCase):
    """The record fields of `layout` that a deal writes, read in the new goldens as the
    stage-8 and stage-18 writes left them (read only; the writes are Task 12's)."""

    @staticmethod
    def field(block, slot, rel, fmt="<I"):
        return struct.unpack_from(fmt, block, L.player_off(slot) + rel)[0]

    def date(self, block, slot, rel):
        return blockmap.date_at(block, L.player_off(slot) + rel)

    @golden.needs("deal_s8_loan6")
    def test_loan_ab_of_mora(self):
        c = golden.case("deal_s8_loan6")
        pre, written, slot = golden.load(c["live_before"]), golden.load(c["written"]), 1192
        self.assertEqual(self.field(written, slot, L.PLAYER_ID), c["deal"]["player"])
        self.assertEqual(self.date(pre, slot, L.PLAYER_LOAN_END), None)          # FF FF 00 00
        self.assertEqual(self.date(written, slot, L.PLAYER_LOAN_END).isoformat(), c["deal"]["loan_end"])
        self.assertEqual(self.field(written, slot, L.PLAYER_PREV_CLUB), c["a"])   # the owner
        self.assertEqual(self.field(written, slot, L.PLAYER_CLUB_FIELD), c["b"])
        self.assertEqual((pre[L.player_off(slot) + L.PLAYER_LOAN_FLAG],
                          written[L.player_off(slot) + L.PLAYER_LOAN_FLAG]), (0, 1))
        self.assertEqual(written[L.player_off(slot) + L.PLAYER_FLAGS] & 0x30, 0x30)
        before, after = (b[L.player_off(slot) + L.PLAYER_DEAL_BYTE] for b in (pre, written))
        self.assertEqual(after, before | 0x41)                                    # the loan-out recipe
        for rel in (L.PLAYER_JOINED, L.PLAYER_CONTRACT_END, L.PLAYER_WAGE):       # unchanged
            self.assertEqual(self.field(pre, slot, rel), self.field(written, slot, rel))

    def check_option(self, cid, slot, loan_flag):
        c = golden.case(cid)
        pre, written = golden.load(c["live_before"]), golden.load(c["written"])
        d = c["deal"]
        self.assertEqual(self.field(written, slot, L.PLAYER_ID), d["player"])
        self.assertEqual(self.date(pre, slot, L.PLAYER_LOAN_END).isoformat(), d["loan"]["loan_end"])
        self.assertIsNone(self.date(written, slot, L.PLAYER_LOAN_END))
        self.assertEqual(self.date(written, slot, L.PLAYER_JOINED), blockmap.current_date(written))
        self.assertEqual(self.date(written, slot, L.PLAYER_CONTRACT_END).isoformat(), d["contract_end"])
        self.assertEqual(self.field(written, slot, L.PLAYER_WAGE) * L.MONEY_UNIT, d["wage"])
        self.assertEqual(written[L.player_off(slot) + L.PLAYER_LOAN_FLAG], loan_flag)

    @golden.needs("deal_s8_option_m")
    def test_option_of_morucci_keeps_the_loan_flag_as_written(self):
        # +0x11A = 0 was poked by hand later (stage 8 sec 4): 1 in this write
        self.check_option("deal_s8_option_m", 1201, 1)

    @golden.needs("deal_s18_option_m")
    def test_option_of_pierozzi(self):
        self.check_option("deal_s18_option_m", 9819, 0)


class RealClubEntriesTest(unittest.TestCase):
    """Wrexham's entries read from the block, as offline-6 sec 3 measured (dump)."""
    CASES = (("dumps5", "A1_pre", 29, 8500, ((0x4F, 0x0340), (0x17, 0x0280))),
             ("dumps10", "N_S_0124", 30, 7830, ((0x4F, 0x0340), (0x17, 0x0280))),
             ("dumps12", "s18_0523", 30, 7053, ((0x17, 0x0280), (0x4F, 0x0340))))

    def test_club_entries_of_wrexham(self):
        spike = real_spike_dir()
        paths = [spike / folder / (name + ".bin.z") for folder, name, *_ in self.CASES] if spike else []
        if not paths or not all(p.is_file() for p in paths):
            self.skipTest("spike dumps not found (set %s)" % SPIKE_ENV)
        for path, (_folder, name, count, slot, entries) in zip(paths, self.CASES):
            with self.subTest(name):
                block = zlib.decompress(path.read_bytes())
                found = deals.club_entries(block, W)
                self.assertEqual(set(found), {(0x4F, 0x0340), (0x17, 0x0280)})
                self.assertEqual(found, entries)
                self.assertEqual(deals._club_mate(block, W, ()), (slot, count))


# -- Task 12: the master side of a deal ------------------------------------------------

EMPTY = L.COMP_EMPTY
NEW_ROWS = usertables.OwnRows(dev=bytes([0xD1]) * 0x168, hist=bytes([0xD2]) * 0xB8,
                              points=bytes([0xD3]) * 0x2C)
AUTUMN = D(2026, 11, 18)
ROLE = 2                          # every role byte of the synthetic team sheets
JOINED, CONTRACT, WAGE_UNITS = D(2025, 7, 1), D(2028, 8, 31), 1000
SHORT_FIRST = 10                  # the short row of A's i-th player is row 10 + i
BUDGET0 = 100_000


def put_sheet(blk: bytearray, token: int | None, values) -> None:
    """Team sheet of `token` (None: the user formation, entry 731): its index field, its
    squad-index list and its role bytes (`ROLE`)."""
    index = L.USER_SHEET if token is None else token & L.CLUB_INDEX_MASK
    entry = L.SHEET_OFF + index * L.SHEET_STRIDE
    struct.pack_into("<I", blk, entry + L.SHEET_INDEX, index)
    values = list(values)
    lst = bytes(values) + bytes([L.LIST_EMPTY]) * (L.SQUAD_MAX - len(values))
    blk[entry + L.SHEET_LIST_REL:entry + L.SHEET_LIST_REL + L.SQUAD_MAX] = lst
    for lo, hi in L.SHEET_ROLES_REL:
        blk[entry + lo:entry + hi] = bytes([ROLE]) * (hi - lo)


def sheet_of(blk: bytes, token: int | None) -> tuple[list[int], list[int]]:
    """(the squad-index list less its 0xFF tail, the role bytes) of a team sheet."""
    index = L.USER_SHEET if token is None else token & L.CLUB_INDEX_MASK
    entry = L.SHEET_OFF + index * L.SHEET_STRIDE
    lst = list(blk[entry + L.SHEET_LIST_REL:entry + L.SHEET_LIST_REL + L.SQUAD_MAX])
    while lst and lst[-1] == L.LIST_EMPTY:
        lst.pop()
    return lst, [blk[entry + r] for lo, hi in L.SHEET_ROLES_REL for r in range(lo, hi)]


def table_body(ti: int, i: int, stride: int) -> bytes:
    """The recognisable body of A's i-th player in user table number `ti`."""
    return bytes([0x10 + 8 * ti + i]) * (stride - 8)


def deal_world(date: D = SUMMER, mates: dict | None = None) -> bytearray:
    """`world(A, date)` made ready for `master_side`: shirts 1.. of both clubs; the team
    sheets of A, B and the user formation (index fields, lists 0..n-1, role bytes `ROLE`);
    every player on no loan (+0x13C FF FF 00 00, +0x11A 0) with a joined date, contract
    end and wage; A's user tables: every row free (status rows C7) but A's players', who
    hold row i of every table (short row `SHORT_FIRST` + i, status C1), with
    `table_body`; budget `BUDGET0` units."""
    mates = {A: 5, B: 5} if mates is None else mates
    blk = world(A, date, B, mates)
    for club, first in ((A, A_SLOT), (B, B_SLOT)):
        n = 1 + mates.get(club, 0)
        struct.pack_into("<%dH" % n, blk, L.club_off(club) + L.SHIRTS_REL, *range(1, n + 1))
        put_sheet(blk, club, range(n))
        for i in range(n):
            p = L.player_off(first + i)
            blk[p + L.PLAYER_LOAN_END:p + L.PLAYER_LOAN_END + 4] = bytes.fromhex("FFFF0000")
            struct.pack_into("<I", blk, p + L.PLAYER_PREV_CLUB, 0xFFFFFFFF)
            struct.pack_into("<HBB", blk, p + L.PLAYER_JOINED, JOINED.year, JOINED.month, JOINED.day)
            struct.pack_into("<HBB", blk, p + L.PLAYER_CONTRACT_END, CONTRACT.year, CONTRACT.month,
                             CONTRACT.day)
            struct.pack_into("<I", blk, p + L.PLAYER_WAGE, WAGE_UNITS)
            blk[p + L.PLAYER_FLAGS] = 0x81
            blk[p + L.PLAYER_DEAL_BYTE] = 0x12
    put_sheet(blk, None, range(1 + mates.get(A, 0)))
    for start, stride, n, rule in L.USER_TABLES:
        for k in range(n):
            struct.pack_into("<II", blk, start + stride * k, *L.ROW_FREE_KEYS[0])
            if rule == "status":
                blk[start + stride * k + L.STATUS_REL] = L.STATUS_EMPTY
    for i in range(1 + mates.get(A, 0)):
        for ti, (start, stride, n, rule) in enumerate(L.USER_TABLES):
            off = start + stride * (SHORT_FIRST + i if rule == "short" else i)
            struct.pack_into("<II", blk, off, A_SLOT + i, A_PLAYER + i)
            if rule == "status":
                blk[off + L.STATUS_REL] = L.STATUS_BOUGHT
            else:
                blk[off + 8:off + stride] = table_body(ti, i, stride)
    struct.pack_into("<i", blk, L.BUDGET_OFF, BUDGET0)
    return blk


def loaned_world(owner: str) -> bytearray:
    """`deal_world` at `AUTUMN` after a loan with option (`loan_with_option`, ending
    31/12/2026): owner "a" - A's player at B (B's list, +0x130 A, +0x11A 1), his status row
    C2; owner "b" - B's player at A (A's list, +0x130 B, +0x11A 1), his rows in A's tables
    at row 20 (short row 30), status C2."""
    blk = deal_world(AUTUMN)
    if owner == "a":
        slot, pid, at, frm = A_SLOT, A_PLAYER, B, A
        syncfake.put_squad(blk, A, [(A_SLOT + i, A_PLAYER + i) for i in range(1, 6)])
        syncfake.put_squad(blk, B, [(B_SLOT + i, B_PLAYER + i) for i in range(6)] + [(slot, pid)])
        blk[STATUS_TABLE + L.STATUS_REL] = L.STATUS_LOAN_IN
    else:
        slot, pid, at, frm = B_SLOT, B_PLAYER, A, B
        syncfake.put_squad(blk, A, [(A_SLOT + i, A_PLAYER + i) for i in range(6)] + [(slot, pid)])
        syncfake.put_squad(blk, B, [(B_SLOT + i, B_PLAYER + i) for i in range(1, 6)])
        for ti, (start, stride, n, rule) in enumerate(L.USER_TABLES):
            off = start + stride * (30 if rule == "short" else 20)
            struct.pack_into("<II", blk, off, slot, pid)
            if rule == "status":
                blk[off + L.STATUS_REL] = L.STATUS_LOAN_IN
            else:
                blk[off + 8:off + stride] = bytes([0xE0 + ti]) * (stride - 8)
    p = L.player_off(slot)
    struct.pack_into("<I", blk, p + L.PLAYER_CLUB_FIELD, at)
    struct.pack_into("<I", blk, p + L.PLAYER_PREV_CLUB, frm)
    struct.pack_into("<HBB", blk, p + L.PLAYER_LOAN_END, 2026, 12, 31)
    blk[p + L.PLAYER_LOAN_FLAG] = 1
    return blk


def full_deal(kind: str, **kw) -> Deal:
    """`deal(kind)` with every field its branch writes: wage 30 M and end 31/08/2029 of a
    sale, the newcomer's rows `NEW_ROWS`, a swap's B side 60 M and 31/08/2030."""
    base = {}
    if kind in (deals.SALE_AB, deals.SALE_BA, deals.SWAP):
        base.update(wage=30_000_000, contract_end=D(2029, 8, 31))
    if kind in (deals.SALE_BA, deals.LOAN_BA):
        base["rows"] = NEW_ROWS
    if kind == deals.SWAP:
        base.update(other_wage=60_000_000, other_contract_end=D(2030, 8, 31), other_rows=NEW_ROWS)
    base.update(kw)
    return deal(kind, **base)


SIDES = ("sale_ab", "sale_ba", "swap", "loan_ab", "loan_ba", "option_a", "option_b")


def side_case(name: str):
    """(master, deal, loan) of a synthetic case: a kind, or an option of owner a / b."""
    if name.startswith("option"):
        owner = name[-1]
        loan = loan_with_option(deals.LOAN_AB if owner == "a" else deals.LOAN_BA)
        return loaned_world(owner), option_of(loan), loan
    return deal_world(), full_deal(name), None


def budget(blk: bytes) -> int:
    return struct.unpack_from("<i", blk, L.BUDGET_OFF)[0]


def rec(blk: bytes, slot: int, rel: int, fmt: str = "<I"):
    return struct.unpack_from(fmt, blk, L.player_off(slot) + rel)[0]


def rec_date(blk: bytes, slot: int, rel: int):
    return bytes(blk[L.player_off(slot) + rel:L.player_off(slot) + rel + 4])


def date4(d: D) -> bytes:
    return struct.pack("<HBB", d.year, d.month, d.day)


class MoveEntriesTest(unittest.TestCase):
    def test_move_entries_keeps_shared_clears_old_adds_new(self):
        blk = syncfake.blank_block()
        slot = 50
        # entry 3 old, entry 4 shared with card bits 2, entry 5 empty, entry 6 old
        put_entries(blk, slot, OWN + [(0x73, 0x0300), (0x12, 0x0342), None, (0x7A, 0x0280)])
        before = bytes(blk)
        new = ((0x12, 0x0340), (0x18, 0x0280), (0x02, 0x02C0))
        self.assertIsNone(deals.move_entries(blk, slot, new))
        got = deals._entries(blk, slot)
        self.assertEqual(got[:3], OWN)                                   # entries 0-2 untouched
        self.assertEqual(got[3:], [(0x18, 0x0280), (0x12, 0x0342), (0x02, 0x02C0), EMPTY] + [EMPTY] * 8)
        lo, hi = L.COMP_ENTRIES
        changed = syncfake.diff_ranges(before, bytes(blk))
        p = L.player_off(slot)
        self.assertTrue(all(p + lo + 12 <= s and e <= p + hi for s, e in changed), changed)
        # too few empty entries: 12 shared codes held, a 13th to add
        held = [(c, 0x0280) for c in range(1, 13)]
        put_entries(blk, slot, OWN + held)
        before = bytes(blk)
        with self.assertRaises(SyncError):
            deals.move_entries(blk, slot, held + [(0x13, 0x0280)])
        self.assertEqual(bytes(blk), before)
        # the same 12 codes: nothing to add, nothing changes
        deals.move_entries(blk, slot, held)
        self.assertEqual(bytes(blk), before)


class MasterSideTest(unittest.TestCase):
    def run_side(self, name, **kw):
        master, d, loan = side_case(name)
        return master, d, loan, deals.master_side(bytes(master), None, A, B, d, loan, **kw)

    def check_record(self, master, out, slot, *, club, prev, sale, d, wage=None, end=None,
                     deal_byte=0):
        p = L.player_off(slot)
        self.assertEqual(rec(out, slot, L.PLAYER_CLUB_FIELD), club)
        self.assertEqual(rec(out, slot, L.PLAYER_PREV_CLUB), prev)
        self.assertEqual(out[p + L.PLAYER_FLAGS], master[p + L.PLAYER_FLAGS] | 0x30)
        self.assertEqual(out[p + L.PLAYER_DEAL_BYTE], master[p + L.PLAYER_DEAL_BYTE] | deal_byte)
        if sale:
            self.assertEqual(rec_date(out, slot, L.PLAYER_JOINED), date4(d.date))
            self.assertEqual(rec_date(out, slot, L.PLAYER_CONTRACT_END), date4(end))
            self.assertEqual(rec(out, slot, L.PLAYER_WAGE), wage // L.MONEY_UNIT)
            self.assertEqual(rec_date(out, slot, L.PLAYER_LOAN_END), bytes.fromhex("FFFF0000"))
            self.assertEqual(out[p + L.PLAYER_LOAN_FLAG], 0)
        else:
            self.assertEqual(rec_date(out, slot, L.PLAYER_LOAN_END), date4(d.loan_end))
            self.assertEqual(out[p + L.PLAYER_LOAN_FLAG], 1)
            for rel in (L.PLAYER_JOINED, L.PLAYER_CONTRACT_END, L.PLAYER_WAGE):   # unchanged
                self.assertEqual(rec(out, slot, rel), rec(master, slot, rel))

    def check_entries(self, master, out, slot, club_part):
        got = deals._entries(out, slot)
        self.assertEqual(got[:3], deals._entries(master, slot)[:3])
        self.assertEqual(deals._club_part(got), club_part)

    def expect_tables(self, master, steps) -> bytes:
        e = bytearray(master)
        for op, *args in steps:
            getattr(usertables, op)(e, *args)
        return bytes(e)

    def check_tables(self, out, expected):
        for start, stride, n, _ in L.USER_TABLES:
            self.assertEqual(out[start:start + stride * n], expected[start:start + stride * n], hex(start))

    def test_each_kind_and_branch(self):
        a_players = [(A_SLOT + i, A_PLAYER + i) for i in range(6)]
        b_players = [(B_SLOT + i, B_PLAYER + i) for i in range(6)]
        a_out, b_out = (A_SLOT, A_PLAYER), (B_SLOT, B_PLAYER)
        tpl0, tpl1 = (A_SLOT, A_PLAYER), (A_SLOT + 1, A_PLAYER + 1)
        removed, roles_down = [0, 1, 2, 3, 4], [ROLE - 1] * 7
        for name in SIDES:
            with self.subTest(name):
                master, d, loan, out = self.run_side(name)
                self.assertIsInstance(out, bytearray)
                units = d.fee // L.MONEY_UNIT
                if name in ("sale_ab", "loan_ab"):
                    sale = name == "sale_ab"
                    self.check_record(master, out, A_SLOT, club=B, prev=A, sale=sale, d=d, wage=d.wage,
                                      end=d.contract_end, deal_byte=0x40 if sale else 0x41)
                    self.check_entries(master, out, A_SLOT, PART[B])
                    self.assertEqual(clubs_of(out), (a_players[1:], b_players + [a_out]))
                    self.assertEqual(shirts_of(out), ([2, 3, 4, 5, 6], [1, 2, 3, 4, 5, 6, 7]))
                    self.assertEqual(sheet_of(out, A), (removed, roles_down))
                    self.assertEqual(sheet_of(out, None), (removed, roles_down))
                    self.assertEqual(sheet_of(out, B), (list(range(7)), [ROLE] * 7))
                    self.check_tables(out, self.expect_tables(
                        master, [("remove" if sale else "loan_out", A_SLOT, A_PLAYER)]))
                    self.assertEqual(budget(out), BUDGET0 + units)
                elif name in ("sale_ba", "loan_ba"):
                    sale = name == "sale_ba"
                    self.check_record(master, out, B_SLOT, club=A, prev=B, sale=sale, d=d, wage=d.wage,
                                      end=d.contract_end)
                    self.check_entries(master, out, B_SLOT, PART[A])
                    self.assertEqual(clubs_of(out), (a_players + [b_out], b_players[1:]))
                    self.assertEqual(shirts_of(out), ([1, 2, 3, 4, 5, 6, 7], [2, 3, 4, 5, 6]))
                    self.assertEqual(sheet_of(out, A), (list(range(7)), [ROLE] * 7))
                    self.assertEqual(sheet_of(out, None), (list(range(7)), [ROLE] * 7))
                    self.assertEqual(sheet_of(out, B), (removed, roles_down))
                    status = L.STATUS_BOUGHT if sale else L.STATUS_LOAN_IN
                    self.check_tables(out, self.expect_tables(
                        master, [("add", B_SLOT, B_PLAYER, NEW_ROWS, status, d.date, A, tpl0)]))
                    self.assertEqual(budget(out), BUDGET0 - units)
                elif name == "swap":
                    self.check_record(master, out, A_SLOT, club=B, prev=A, sale=True, d=d, wage=d.wage,
                                      end=d.contract_end, deal_byte=0x40)
                    self.check_record(master, out, B_SLOT, club=A, prev=B, sale=True, d=d,
                                      wage=d.other_wage, end=d.other_contract_end)
                    self.check_entries(master, out, A_SLOT, PART[B])
                    self.check_entries(master, out, B_SLOT, PART[A])
                    self.assertEqual(clubs_of(out), (a_players[1:] + [b_out], b_players[1:] + [a_out]))
                    # B gives A's player shirt 7 while its own still holds 1; A gives B's player 1
                    self.assertEqual(shirts_of(out), ([2, 3, 4, 5, 6, 1], [2, 3, 4, 5, 6, 7]))
                    for token in (A, None, B):
                        self.assertEqual(sheet_of(out, token), (list(range(6)), roles_down))
                    self.check_tables(out, self.expect_tables(
                        master, [("remove", A_SLOT, A_PLAYER),
                                 ("add", B_SLOT, B_PLAYER, NEW_ROWS, L.STATUS_BOUGHT, d.date, A, tpl1)]))
                    self.assertEqual(budget(out), BUDGET0 - units)
                else:
                    owner_a = name == "option_a"
                    slot = A_SLOT if owner_a else B_SLOT
                    p = L.player_off(slot)
                    self.assertEqual(rec_date(out, slot, L.PLAYER_LOAN_END), bytes.fromhex("FFFF0000"))
                    self.assertEqual(out[p + L.PLAYER_LOAN_FLAG], 0)
                    self.assertEqual(rec_date(out, slot, L.PLAYER_JOINED), date4(d.date))
                    self.assertEqual(rec_date(out, slot, L.PLAYER_CONTRACT_END), date4(d.contract_end))
                    self.assertEqual(rec(out, slot, L.PLAYER_WAGE), d.wage // L.MONEY_UNIT)
                    for rel in (L.PLAYER_CLUB_FIELD, L.PLAYER_PREV_CLUB):
                        self.assertEqual(rec(out, slot, rel), rec(master, slot, rel))
                    for blk_range in ((p + L.COMP_ENTRIES[0], p + L.COMP_ENTRIES[1]),
                                      (p + L.PLAYER_FLAGS, p + L.PLAYER_FLAGS + 1),
                                      (p + L.PLAYER_DEAL_BYTE, p + L.PLAYER_DEAL_BYTE + 1)):
                        self.assertEqual(out[slice(*blk_range)], master[slice(*blk_range)])
                    self.assertEqual(clubs_of(out), clubs_of(master))
                    self.assertEqual(shirts_of(out), shirts_of(master))
                    for token in (A, None, B):
                        self.assertEqual(sheet_of(out, token), sheet_of(master, token))
                    if owner_a:
                        self.check_tables(out, self.expect_tables(master, [("remove", slot, A_PLAYER)]))
                        self.assertEqual(budget(out), BUDGET0 + units)
                    else:
                        self.check_tables(out, self.expect_tables(
                            master, [("set_status", slot, B_PLAYER, L.STATUS_BOUGHT)]))
                        self.assertEqual(usertables.rows_of(out, slot, B_PLAYER),
                                         usertables.rows_of(master, slot, B_PLAYER))
                        self.assertEqual(budget(out), BUDGET0 - units)

    def test_swap_cash_paid_by_b(self):
        master = deal_world()
        d = full_deal(deals.SWAP, fee=-50_000_000)
        out = deals.master_side(bytes(master), None, A, B, d)
        self.assertEqual(budget(out) - BUDGET0, 4_000)
        self.assertEqual((rec(out, A_SLOT, L.PLAYER_CLUB_FIELD), rec(out, B_SLOT, L.PLAYER_CLUB_FIELD)), (B, A))

    def test_swap_newcomer_takes_the_freed_rows(self):
        # R49: A's fill table 0x16EE864 has no free row until A's player leaves
        master = deal_world()
        fill_table(master, keep=None)
        for i in range(6):                       # A's players keep their rows 0-5
            struct.pack_into("<II", master, POINTS_TABLE + 0x34 * i, A_SLOT + i, A_PLAYER + i)
        self.assertEqual(usertables.missing_tables(bytes(master), A), [POINTS_TABLE])
        d = full_deal(deals.SWAP)
        out = deals.master_side(bytes(master), None, A, B, d)
        for start, stride, n, rule in L.USER_TABLES:
            if rule == "fill":
                held = [k for k in range(n) if struct.unpack_from("<II", master, start + stride * k) == (A_SLOT, A_PLAYER)]
                now = [k for k in range(n) if struct.unpack_from("<II", out, start + stride * k) == (B_SLOT, B_PLAYER)]
                self.assertEqual(now, held, hex(start))
        # the same world in the reversed order (newcomer first): table_full
        rev = bytearray(master)
        with self.assertRaises(SyncError) as e:
            usertables.add(rev, B_SLOT, B_PLAYER, NEW_ROWS, L.STATUS_BOUGHT, d.date, A,
                           (A_SLOT + 1, A_PLAYER + 1))
        self.assertTrue(str(e.exception).startswith("table_full"), str(e.exception))

    def test_loan_ab_ending_30_06_writes_that_end(self):
        d = deal(deals.LOAN_AB, months=12, loan_end=D(2027, 6, 30))
        out = deals.master_side(bytes(deal_world()), None, A, B, d)
        self.assertEqual(rec_date(out, A_SLOT, L.PLAYER_LOAN_END), date4(D(2027, 6, 30)))

    def test_option_owner_b_sets_c1_and_charges_a(self):
        master, d, loan = side_case("option_b")
        out = deals.master_side(bytes(master), None, A, B, d, loan)
        status = STATUS_TABLE + 0x10 * 20
        self.assertEqual((master[status + L.STATUS_REL], out[status + L.STATUS_REL]),
                         (L.STATUS_LOAN_IN, L.STATUS_BOUGHT))
        for start, stride, n, rule in L.USER_TABLES:           # A's rows unchanged
            if rule != "status":
                self.assertEqual(out[start:start + stride * n], master[start:start + stride * n], hex(start))
        self.assertEqual(budget(out), BUDGET0 - d.fee // L.MONEY_UNIT)
        p = L.player_off(B_SLOT)
        self.assertEqual(out[p + L.PLAYER_LOAN_FLAG], 0)
        self.assertEqual(rec_date(out, B_SLOT, L.PLAYER_LOAN_END), bytes.fromhex("FFFF0000"))

    def test_option_clears_the_loan_flag(self):
        for name, slot in (("option_a", A_SLOT), ("option_b", B_SLOT)):
            with self.subTest(name):
                master, d, loan = side_case(name)
                p = L.player_off(slot)
                self.assertEqual(master[p + L.PLAYER_LOAN_FLAG], 1)
                out = deals.master_side(bytes(master), None, A, B, d, loan)
                self.assertEqual(out[p + L.PLAYER_LOAN_FLAG], 0)
                self.assertEqual(rec_date(out, slot, L.PLAYER_LOAN_END), bytes.fromhex("FFFF0000"))

    def test_the_loan_byte_written_is_whole(self):
        # F-12 review m-3 (R125): a loan writes +0x11A exactly 1, as the game's loan start does
        # (11,921 of 12,045 starts, dumps), whatever list bits the player held (6: on the
        # transfer and loan lists, as 74 % of players the day before a start); an option writes
        # exactly 0 over a loan that holds 3, 5 or 7 (on loan and listed by his borrower)
        for name, slot in (("loan_ab", A_SLOT), ("loan_ba", B_SLOT)):
            for held in (2, 4, 6):
                with self.subTest(name, held=held):
                    master, d, loan = side_case(name)
                    master[L.player_off(slot) + L.PLAYER_LOAN_FLAG] = held
                    out = deals.master_side(bytes(master), None, A, B, d, loan)
                    self.assertEqual(out[L.player_off(slot) + L.PLAYER_LOAN_FLAG], 1)
        for name, slot in (("option_a", A_SLOT), ("option_b", B_SLOT)):
            for held in (3, 5, 7):
                with self.subTest(name, held=held):
                    master, d, loan = side_case(name)
                    master[L.player_off(slot) + L.PLAYER_LOAN_FLAG] = held
                    out = deals.master_side(bytes(master), None, A, B, d, loan)
                    self.assertEqual(out[L.player_off(slot) + L.PLAYER_LOAN_FLAG], 0)

    def test_terms_raise_until_they_have_a_recipe(self):
        for name in SIDES:
            master, d, loan = side_case(name)
            for term in deals.TERMS:
                with self.subTest(name, term=term):
                    with self.assertRaises(SyncError) as e:
                        deals.master_side(bytes(master), None, A, B, dataclasses.replace(d, **{term: 1}), loan)
                    self.assertEqual(str(e.exception), "terms")

    def test_no_usable_club_mate_raises_and_writes_nothing(self):
        # the receiving club has 4 players besides the deal's
        for name, short in (("sale_ab", B), ("loan_ab", B), ("sale_ba", A), ("loan_ba", A),
                            ("swap", A), ("swap", B)):
            with self.subTest(name, short=hex(short)):
                d = full_deal(name)
                first = A_PLAYER if short == A else B_PLAYER     # the club's player of slot 100 / 200
                besides = 4 - (0 if first in deals._moving(d) else 1)
                master = deal_world(mates={short: besides, (B if short == A else A): 5})
                m, before = bytes(master), bytes(master)
                with self.assertRaises(SyncError) as e:
                    deals.master_side(m, None, A, B, d)
                self.assertEqual(str(e.exception), "club_entries")
                self.assertEqual(m, before)

    def r48_world(self) -> bytearray:
        """`deal_world` with 34 more players of A (slots 1000-1033, A's entries, not in
        the list), keyed in the short rows besides A's own: 40 own short rows."""
        master = deal_world()
        free = [k for k in range(40) if not SHORT_FIRST <= k < SHORT_FIRST + 6]
        for j, k in enumerate(free):
            syncfake.put_player(master, 1000 + j, 90000 + j, A)
            put_entries(master, 1000 + j, OWN + PART[A])
            master[L.player_off(1000 + j) + L.PLAYER_LOAN_END:L.player_off(1000 + j) + L.PLAYER_LOAN_END + 4] = \
                bytes.fromhex("FFFF0000")
            struct.pack_into("<II", master, L.SHORT_TABLE + 0x18 * k, 1000 + j, 90000 + j)
        self.assertEqual(usertables.short_kinds(bytes(master), A), ["own"] * 40)
        return master

    def test_sale_ba_with_40_own_short_rows_raises(self):
        master = bytes(self.r48_world())
        with self.assertRaises(SyncError) as e:
            deals.master_side(master, None, A, B, full_deal(deals.SALE_BA))
        self.assertIn("0x1674DA8", str(e.exception))
        self.assertTrue(str(e.exception).startswith("table_full"))

    def test_sale_ba_with_a_full_short_table_overwrites_a_market_row(self):
        master = self.r48_world()
        # rows 3 and 7: B's players 6001 and 6002 (no status row): market rows
        for k, i in ((3, 1), (7, 2)):
            struct.pack_into("<II", master, L.SHORT_TABLE + 0x18 * k, B_SLOT + i, B_PLAYER + i)
        struct.pack_into("<II", master, L.STATS_TABLE + 0x2C * 30, B_SLOT + 1, B_PLAYER + 1)
        kinds = usertables.short_kinds(bytes(master), A)
        self.assertEqual([k for k, v in enumerate(kinds) if v == "market"], [3, 7])
        out = deals.master_side(bytes(master), None, A, B, full_deal(deals.SALE_BA))
        off = L.SHORT_TABLE + 0x18 * 3
        self.assertEqual(struct.unpack_from("<II", out, off), (B_SLOT, B_PLAYER))
        self.assertEqual(out[off + 8:off + 0x18], bytes([0x1E]) + bytes(15))
        self.assertEqual(struct.unpack_from("<II", out, L.SHORT_TABLE + 0x18 * 7), (B_SLOT + 2, B_PLAYER + 2))
        self.assertEqual(usertables.rows_of(out, B_SLOT + 1, B_PLAYER + 1), [L.STATS_TABLE])
        self.assertEqual(out[L.STATS_TABLE + 0x2C * 30:L.STATS_TABLE + 0x2C * 31],
                         master[L.STATS_TABLE + 0x2C * 30:L.STATS_TABLE + 0x2C * 31])

    def test_newcomer_with_rows_is_refused(self):
        # R52: a kept status row of B's player in A's tables; R59: B's player himself a
        # market row of A's short table
        kept = deal_world()
        struct.pack_into("<II", kept, STATUS_TABLE + 0x10 * 30, B_SLOT, B_PLAYER)
        kept[STATUS_TABLE + 0x10 * 30 + L.STATUS_REL] = L.STATUS_LEFT
        market = deal_world()
        struct.pack_into("<II", market, L.SHORT_TABLE + 0x18 * 4, B_SLOT, B_PLAYER)
        market[L.SHORT_TABLE + 0x18 * 4 + 8] = 0x14
        self.assertEqual(usertables.short_kinds(bytes(market), A)[4], "market")
        for name, master in (("kept status row", kept), ("market row", market)):
            for kind in (deals.SALE_BA, deals.LOAN_BA, deals.SWAP):
                with self.subTest(name, kind=kind):
                    m = bytes(master)
                    with self.assertRaises(SyncError) as e:
                        deals.master_side(m, None, A, B, full_deal(kind))
                    self.assertTrue(str(e.exception).startswith("newcomer_has_rows"), str(e.exception))
                    self.assertEqual(m, bytes(master))

    def spells_body(self, blk, slot, pid) -> bytes:
        start, stride, n, _ = next(t for t in L.USER_TABLES if t[0] == 0x1719B94)
        [off] = [start + stride * k for k in range(n)
                 if struct.unpack_from("<II", blk, start + stride * k) == (slot, pid)]
        return bytes(blk[off + 8:off + stride])

    def test_template(self):
        # R58: None = template_of(master, A, the deal's players); a given one is used as given
        master = bytes(deal_world())
        for kind in (deals.SALE_BA, deals.LOAN_BA, deals.SWAP):
            d = full_deal(kind)
            with self.subTest(kind, template=None):
                tpl = usertables.template_of(master, A, deals._moving(d))
                self.assertNotIn(tpl[1], deals._moving(d))       # never the deal's own players
                out = deals.master_side(master, None, A, B, d)
                self.assertEqual(self.spells_body(out, B_SLOT, B_PLAYER), self.spells_body(master, *tpl))
                if kind == deals.SWAP:
                    self.assertEqual(tpl, (A_SLOT + 1, A_PLAYER + 1))
                    self.assertNotEqual(self.spells_body(out, B_SLOT, B_PLAYER),
                                        self.spells_body(master, A_SLOT, A_PLAYER))
            with self.subTest(kind, template="given"):
                given = (A_SLOT + 3, A_PLAYER + 3)
                out = deals.master_side(master, None, A, B, d, template=given)
                self.assertEqual(self.spells_body(out, B_SLOT, B_PLAYER), self.spells_body(master, *given))

    def test_preconditions(self):
        def moved(blk, slot, club):
            struct.pack_into("<I", blk, L.player_off(slot) + L.PLAYER_CLUB_FIELD, club)
        cases = []
        for kind, slot, club in ((deals.SALE_AB, A_SLOT, A), (deals.LOAN_AB, A_SLOT, A),
                                 (deals.SALE_BA, B_SLOT, B), (deals.LOAN_BA, B_SLOT, B),
                                 (deals.SWAP, A_SLOT, A), (deals.SWAP, B_SLOT, B)):
            wrong = deal_world()
            moved(wrong, slot, A if club == B else B)
            absent = deal_world()
            pid = A_PLAYER if club == A else B_PLAYER
            syncfake.put_squad(absent, club, [e for e in clubs_squad(absent, club) if e[1] != pid])
            cases += [("%s %d at the wrong club" % (kind, slot), wrong, full_deal(kind), None),
                      ("%s %d not in the list" % (kind, slot), absent, full_deal(kind), None)]
        for owner in ("a", "b"):
            master, d, loan = side_case("option_" + owner)
            slot = A_SLOT if owner == "a" else B_SLOT
            no_loan = bytearray(master)
            no_loan[L.player_off(slot) + L.PLAYER_LOAN_END:L.player_off(slot) + L.PLAYER_LOAN_END + 4] = \
                bytes.fromhex("FFFF0000")
            other_owner = bytearray(master)
            struct.pack_into("<I", other_owner, L.player_off(slot) + L.PLAYER_PREV_CLUB, 0x00500016)
            cases += [("option %s without its loan" % owner, master, d, None),
                      ("option %s with a sale for loan" % owner, master, d, deal(deals.SALE_AB, number=1)),
                      ("option %s with another loan" % owner, master, d, dataclasses.replace(loan, number=7)),
                      ("option %s on no running loan" % owner, no_loan, d, loan),
                      ("option %s of another owner" % owner, other_owner, d, loan),
                      ("option %s wage None" % owner, master, dataclasses.replace(d, wage=None), loan),
                      ("option %s end None" % owner, master, dataclasses.replace(d, contract_end=None), loan)]
        world0 = deal_world()
        for kind, field in ((deals.SALE_AB, "wage"), (deals.SALE_AB, "contract_end"),
                            (deals.SALE_BA, "wage"), (deals.SALE_BA, "contract_end"), (deals.SALE_BA, "rows"),
                            (deals.SWAP, "wage"), (deals.SWAP, "contract_end"), (deals.SWAP, "other_player"),
                            (deals.SWAP, "other_wage"), (deals.SWAP, "other_contract_end"),
                            (deals.SWAP, "other_rows"), (deals.LOAN_AB, "loan_end"),
                            (deals.LOAN_BA, "loan_end"), (deals.LOAN_BA, "rows")):
            cases.append(("%s %s None" % (kind, field), world0, full_deal(kind, **{field: None}), None))
        for name, master, d, loan in cases:
            with self.subTest(name):
                m = bytes(master)
                with self.assertRaises(SyncError):
                    deals.master_side(m, None, A, B, d, loan)
                self.assertEqual(m, bytes(master))

    def refuses(self, master, a, b, d, loan, pattern):
        """`master_side` raises SyncError matching `pattern` (the named refusal, not a
        later one), returns nothing and leaves the input block unchanged."""
        m = bytearray(master)
        with self.assertRaisesRegex(SyncError, pattern):
            deals.master_side(m, None, a, b, d, loan)
        self.assertEqual(m, master)

    def test_refusals_beyond_the_brief(self):
        # ruling R62: a = b, user club not a, fee not whole, option on another player's
        # loan, self-swap
        for name in SIDES:
            master, d, loan = side_case(name)
            with self.subTest("a == b", side=name):
                self.refuses(master, A, A, d, loan, "same club")
            with self.subTest("the master's user club is not a", side=name):
                other = bytearray(master)
                struct.pack_into("<I", other, L.USER_CLUB_OFF, B)
                self.refuses(other, A, B, d, loan, "user club is 0x%X, not club A" % B)
            for fee in (20_000_000.0, 1.5, "20000000", True, None):
                with self.subTest("fee not whole", side=name, fee=fee):
                    self.refuses(master, A, B, dataclasses.replace(d, fee=fee), loan, "not a whole amount")
        for owner in ("a", "b"):
            master, d, loan = side_case("option_" + owner)
            with self.subTest("option on another player's loan", owner=owner):
                self.refuses(master, A, B, d, dataclasses.replace(loan, player=loan.player + 1),
                             "is on player %d, its loan 1 on player %d" % (d.player, loan.player + 1))
        for player in (A_PLAYER, B_PLAYER):
            with self.subTest("self-swap", player=player):
                d = full_deal(deals.SWAP, player=player, other_player=player)
                self.refuses(deal_world(), A, B, d, None, "swap of player %d with himself" % player)

    def test_option_checks_mirror_the_slave_side(self):
        # R76 (M-1): the master's option branch checks what `slave_side` checks on its mirror:
        # owner A - A holds the loan's kept rows (`remove` would skip a missing one); both
        # owners - the player's status row in A's tables is C2 (`set_status` would overwrite)
        master, d, loan = side_case("option_a")
        for start, stride, _, rule in L.USER_TABLES:
            if rule not in ("fill", "short", "status"):
                continue
            with self.subTest("owner a without a kept row", table=hex(start)):
                m = bytearray(master)
                [k] = rows_keyed(m, start, A_SLOT, A_PLAYER)
                struct.pack_into("<II", m, start + stride * k, *L.ROW_FREE_KEYS[0])
                self.refuses(bytes(m), A, B, d, loan,
                             "has no kept row in table 0x%X of the master" % start)
        for owner, slot, pid in (("a", A_SLOT, A_PLAYER), ("b", B_SLOT, B_PLAYER)):
            master, d, loan = side_case("option_" + owner)
            with self.subTest("status C1", owner=owner):
                c1 = bytearray(master)
                [k] = rows_keyed(c1, STATUS_TABLE, slot, pid)
                c1[STATUS_TABLE + 0x10 * k + L.STATUS_REL] = L.STATUS_BOUGHT
                self.refuses(bytes(c1), A, B, d, loan, "status 0xC1 in the master")

    def test_amounts_not_in_units_are_refused(self):
        # R76 (M-8, 14-3 deferred (b)): the writers' backstop; the recording paths refuse such
        # an amount first (R75), and before this the writers rounded down
        world0 = deal_world()
        for kind, field in ((deals.SALE_AB, "wage"), (deals.SALE_BA, "wage"), (deals.SWAP, "wage"),
                            (deals.SWAP, "other_wage"), (deals.SALE_AB, "fee"), (deals.LOAN_BA, "fee"),
                            (deals.SWAP, "fee")):
            with self.subTest(kind, field=field):
                self.refuses(world0, A, B, full_deal(kind, **{field: 30_010_000}), None, "not a multiple of")
        for owner in ("a", "b"):
            master, d, loan = side_case("option_" + owner)
            for field in ("wage", "fee"):
                with self.subTest("option " + owner, field=field):
                    self.refuses(master, A, B, dataclasses.replace(d, **{field: 400_005_000}), loan,
                                 "not a multiple of")

    def test_wrong_field_types(self):
        # R62: a field of the wrong type is refused as None is (`_need`), bool never an int
        world0 = deal_world()
        cases = []
        for kind in (deals.SALE_AB, deals.SALE_BA, deals.SWAP):
            for wage in ("30000000", 30_000_000.0, True):
                cases.append((kind, "wage", wage))
            cases.append((kind, "contract_end", "2029-08-31"))
        for kind in (deals.LOAN_AB, deals.LOAN_BA):
            cases += [(kind, "loan_end", "2027-06-30"), (kind, "loan_end", 20270630)]
        for kind in (deals.SALE_BA, deals.LOAN_BA):
            cases.append((kind, "rows", (NEW_ROWS.dev, NEW_ROWS.hist, NEW_ROWS.points)))
        cases += [(deals.SWAP, "other_player", str(B_PLAYER)), (deals.SWAP, "other_player", True),
                  (deals.SWAP, "other_player", float(B_PLAYER)), (deals.SWAP, "other_wage", "60000000"),
                  (deals.SWAP, "other_wage", False), (deals.SWAP, "other_contract_end", "2030-08-31"),
                  (deals.SWAP, "other_rows", NEW_ROWS.dev[:4])]
        for kind, field, value in cases:
            with self.subTest(kind, field=field, value=value):
                self.refuses(world0, A, B, full_deal(kind, **{field: value}), None,
                             r"\): %s is %s" % (field, re.escape(repr(value))))
        for owner in ("a", "b"):
            master, d, loan = side_case("option_" + owner)
            for field, value in (("wage", "40000000"), ("wage", True), ("wage", 4e7),
                                 ("contract_end", "2029-08-31")):
                with self.subTest("option " + owner, field=field, value=value):
                    self.refuses(master, A, B, dataclasses.replace(d, **{field: value}), loan,
                                 r"\): %s is %s" % (field, re.escape(repr(value))))

    def test_a_remap_that_cannot_place_the_newcomers_raises(self):
        # ruling R6: `squads.remap` False on any sheet -> SyncError; the branch is out of
        # reach of today's club_remove / club_add, so a stub returns False on one sheet
        real = deals.squads.remap
        master = deal_world()
        sheets = (("A's sheet", deals.squads.sheet_list_off(master, A), A),
                  ("the user formation", deals.squads.sheet_list_off(master, None), A),
                  ("B's sheet", deals.squads.sheet_list_off(master, B), B))
        for kind in (deals.SALE_AB, deals.SALE_BA, deals.SWAP, deals.LOAN_AB, deals.LOAN_BA):
            for what, target, club in sheets:
                with self.subTest(kind, sheet=what):
                    seen = []

                    def remap(out, off, old, new):
                        seen.append(off)
                        return False if off == target else real(out, off, old, new)
                    with mock.patch.object(deals.squads, "remap", side_effect=remap):
                        self.refuses(master, A, B, full_deal(kind), None,
                                     "team sheet list 0x%X of club 0x%X" % (target, club))
                    self.assertIn(target, seen)

    def test_deal_date_must_be_the_masters_date(self):
        for name in SIDES:
            master, d, loan = side_case(name)
            for days in (-1, 1):
                with self.subTest(name, days=days):
                    m, d2 = bytearray(master), dataclasses.replace(d, date=d.date + datetime.timedelta(days))
                    with self.assertRaises(SyncError):
                        deals.master_side(m, None, A, B, d2, loan)
                    self.assertEqual(m, master)

    def test_a_moving_player_on_loan_raises(self):
        for kind, slot in ((deals.SALE_AB, A_SLOT), (deals.SALE_BA, B_SLOT), (deals.LOAN_AB, A_SLOT),
                           (deals.LOAN_BA, B_SLOT), (deals.SWAP, A_SLOT), (deals.SWAP, B_SLOT)):
            for how in ("+0x13C", "+0x11A"):
                with self.subTest(kind, slot=slot, how=how):
                    master = deal_world()
                    p = L.player_off(slot)
                    if how == "+0x13C":
                        struct.pack_into("<HBB", master, p + L.PLAYER_LOAN_END, 2027, 6, 30)
                    else:
                        master[p + L.PLAYER_LOAN_FLAG] = 1
                    m = bytes(master)
                    with self.assertRaises(SyncError):
                        deals.master_side(m, None, A, B, full_deal(kind))
                    self.assertEqual(m, bytes(master))

    def test_slave_is_not_read(self):
        class Poison:
            def __getattribute__(self, name):
                raise AssertionError("the slave was read (%s)" % name)
        slave = bytes(world(B, SUMMER))
        other = bytes(syncfake.blank_block())
        for name in SIDES:
            with self.subTest(name):
                master, d, loan = side_case(name)
                m = bytes(master)
                got = deals.master_side(m, None, A, B, d, loan)
                for s in (slave, other, Poison()):
                    self.assertEqual(deals.master_side(m, s, A, B, d, loan), got)

    def test_master_side_never_mutates_its_inputs(self):
        cases = [(name, *side_case(name)) for name in SIDES]
        r48 = self.r48_world()
        cases.append(("raise in add (table_full)", r48, full_deal(deals.SALE_BA), None))
        cases.append(("raise before any write (date)", deal_world(), full_deal(deals.SALE_AB, date=SUMMER + datetime.timedelta(1)), None))
        for name, master, d, loan in cases:
            with self.subTest(name):
                m = bytearray(master)
                s = bytearray(world(B, SUMMER))
                before = (bytes(m), bytes(s), copy.deepcopy(d), copy.deepcopy(loan), d.rows)
                try:
                    deals.master_side(m, s, A, B, d, loan)
                except SyncError:
                    self.assertTrue(name.startswith("raise"), name)
                self.assertEqual((bytes(m), bytes(s), d, loan, d.rows), before)

    def allowed(self) -> list[tuple[int, int]]:
        out = []
        for slot in (A_SLOT, B_SLOT):
            p = L.player_off(slot)
            out += [(p + 0xC0, p + 0x100), (p + 0x108, p + 0x10D), (p + 0x117, p + 0x118),
                    (p + 0x11A, p + 0x11B), (p + 0x12C, p + 0x140)]
        for club in (A, B):
            out += [(L.club_off(club) + lo, L.club_off(club) + hi) for lo, hi in L.SQUAD_PARTS_REL]
        for index in (A & L.CLUB_INDEX_MASK, B & L.CLUB_INDEX_MASK, L.USER_SHEET):
            entry = L.SHEET_OFF + index * L.SHEET_STRIDE
            out.append((entry + L.SHEET_LIST_REL, entry + L.SHEET_STRIDE))
        out += [(s, s + st * n) for s, st, n, _ in L.USER_TABLES]
        out.append((L.BUDGET_OFF, L.BUDGET_OFF + 4))
        return out

    def test_master_side_writes_only_the_named_regions(self):
        allowed = self.allowed()
        for name in SIDES:
            with self.subTest(name):
                master, d, loan = side_case(name)
                out = deals.master_side(bytes(master), None, A, B, d, loan)
                changed = syncfake.diff_ranges(bytes(master), bytes(out))
                self.assertTrue(changed)
                bad = [(hex(s), e - s) for s, e in changed
                       if not any(lo <= s and e <= hi for lo, hi in allowed)]
                self.assertEqual(bad, [])


def put_record_word(blk: bytearray, slot: int, word: int) -> None:
    struct.pack_into("<I", blk, L.player_off(slot) + L.PLAYER_SQUAD_WORD_REL, word)


def put_entry_word(blk: bytearray, club: int, player: int, word: int) -> None:
    """The first u32 of `player`'s entry in `club`'s squad list."""
    i = [p for _, p in clubs.squad_words(blk, club)].index(player)
    struct.pack_into("<I", blk, clubs.squad_list_off(club) + i * L.SQUAD_ENTRY, word)


def entry_word(blk: bytes, club: int, player: int) -> int:
    [word] = [w for w, p in clubs.squad_words(blk, club) if p == player]
    return word


class OptionHighWordKeyTest(unittest.TestCase):
    """F-10 (ruling R102): an option's checks and writes find the loan's rows keyed with
    the player's record word, high word kept, as the game keys them; the status rows are
    read through `usertables.status_of` (one key rule, no copy in `deals`). The high word
    is made up: no career's value is assumed."""
    HW = 0x5A5A << 16

    def rekey(self, blk: bytearray, slot: int, pid: int) -> None:
        """His record word `HW | slot`, and every user-table key (slot, pid) made that word."""
        put_record_word(blk, slot, self.HW | slot)
        for start, stride, n, _ in L.USER_TABLES:
            for k in range(n):
                if struct.unpack_from("<II", blk, start + stride * k) == (slot, pid):
                    struct.pack_into("<II", blk, start + stride * k, self.HW | slot, pid)

    def test_an_option_on_rows_keyed_with_the_record_word(self):
        for owner in ("a", "b"):
            with self.subTest(owner=owner):
                master, d, loan = side_case("option_" + owner)
                slot = A_SLOT if owner == "a" else B_SLOT
                bare = deals.master_side(bytes(master), None, A, B, d, loan)
                keyed = bytearray(master)
                self.rekey(keyed, slot, d.player)
                out = deals.master_side(bytes(keyed), None, A, B, d, loan)
                self.rekey(bare, slot, d.player)
                self.assertEqual(bytes(out), bytes(bare))         # the same write, his keys kept
                self.assertEqual(usertables.status_of(out, slot, d.player),
                                 [L.STATUS_LEFT if owner == "a" else L.STATUS_BOUGHT])


class DeliveryWordTest(unittest.TestCase):
    """F-9 (review of F-8, SHOULD-1): the moved player's entry in the receiving club gets
    the squad word of his record (`clubs.record_word`, high word kept), as the game's own
    moves write it; his old entry's raw word when the record's word does not name his
    slot; never the bare slot when either holds his high word."""

    HIGH = 0x5A5A << 16               # made up: the high word is one value per career, none assumed

    def deliver(self, name, record=None, entry=None):
        master, d, loan = side_case(name)
        slot, pid, leaves, joins = ((A_SLOT, A_PLAYER, A, B) if name in ("sale_ab", "loan_ab")
                                    else (B_SLOT, B_PLAYER, B, A))
        if record is not None:
            put_record_word(master, slot, record(slot))
        if entry is not None:
            put_entry_word(master, leaves, pid, entry(slot))
        out = deals.master_side(bytes(master), None, A, B, d, loan)
        return entry_word(out, joins, pid)

    def test_the_record_word_with_its_high_word(self):
        for name in ("sale_ab", "loan_ab", "sale_ba", "loan_ba"):
            with self.subTest(name):
                self.assertEqual(self.deliver(name, record=lambda s: self.HIGH | s,
                                              entry=lambda s: self.HIGH | s) >> 16, self.HIGH >> 16)

    def test_the_record_word_over_an_old_entry_zeroed(self):
        # stage 13: the game moved Ciocci with his record's word, not Bologna's zeroed entry
        for name in ("sale_ab", "sale_ba"):
            with self.subTest(name):
                slot = A_SLOT if name == "sale_ab" else B_SLOT
                self.assertEqual(self.deliver(name, record=lambda s: self.HIGH | s), self.HIGH | slot)

    def test_the_old_entry_when_the_record_word_does_not_name_the_slot(self):
        for name in ("sale_ab", "sale_ba"):
            with self.subTest(name):
                slot = A_SLOT if name == "sale_ab" else B_SLOT
                self.assertEqual(self.deliver(name, entry=lambda s: self.HIGH | s), self.HIGH | slot)
                self.assertEqual(self.deliver(name, record=lambda s: self.HIGH | (s + 1),
                                              entry=lambda s: self.HIGH | s), self.HIGH | slot)

    def test_the_bare_slot_when_neither_holds_a_high_word(self):
        for name in ("sale_ab", "sale_ba"):
            with self.subTest(name):
                slot = A_SLOT if name == "sale_ab" else B_SLOT
                self.assertEqual(self.deliver(name), slot)
                self.assertEqual(self.deliver(name, record=lambda s: s), slot)

    def test_a_swap_gives_each_player_his_own_word(self):
        master, d, loan = side_case("swap")
        put_record_word(master, A_SLOT, self.HIGH | A_SLOT)
        put_record_word(master, B_SLOT, (0x1234 << 16) | B_SLOT)
        out = deals.master_side(bytes(master), None, A, B, d, loan)
        self.assertEqual(entry_word(out, B, A_PLAYER), self.HIGH | A_SLOT)
        self.assertEqual(entry_word(out, A, B_PLAYER), (0x1234 << 16) | B_SLOT)


class RealDeliveryWordTest(unittest.TestCase):
    """F-9 (SHOULD-1) on real data read in place: stage 21's master before the undo
    (`D_m_0128_undo_pre`, AS Roma at 28/01/2027), where Cagliari's Giuseppe Ciocci holds
    0xE6FC56AF in Cagliari's list and in his record. A sale or a loan of him to AS Roma
    gives AS Roma's new entry all 32 bits, and (F-10) the keys of his new rows in AS Roma's
    user tables; nothing else differs from the same delivery of a player whose word has no
    high word."""

    CIOCCI, SLOT = 133191, 22191

    @classmethod
    def setUpClass(cls):
        from tests.test_sync_steps import RA, RB, stage21
        (cls.master,) = stage21("D_m_0128_undo_pre")
        cls.a, cls.b = RA, RB

    def deal_of(self, kind):
        kw = dict(rows=NEW_ROWS)
        if kind == deals.SALE_BA:
            kw.update(wage=30_000_000, contract_end=D(2029, 6, 30))
        else:
            kw.update(loan_end=D(2027, 6, 30))
        return deal(kind, player=self.CIOCCI, date=blockmap.current_date(self.master), **kw)

    def test_the_new_entry_keeps_the_high_word(self):
        self.assertEqual(entry_word(self.master, self.b, self.CIOCCI), 0xE6FC56AF)
        self.assertEqual(clubs.record_word(self.master, self.SLOT), 0xE6FC56AF)
        for kind in (deals.SALE_BA, deals.LOAN_BA):
            with self.subTest(kind):
                out = deals.master_side(self.master, None, self.a, self.b, self.deal_of(kind))
                self.assertEqual(entry_word(out, self.a, self.CIOCCI), 0xE6FC56AF)
                # the same delivery with the high word gone, in the record and the entry
                bare = bytearray(self.master)
                put_record_word(bare, self.SLOT, self.SLOT)
                put_entry_word(bare, self.b, self.CIOCCI, self.SLOT)
                other = deals.master_side(bytes(bare), None, self.a, self.b, self.deal_of(kind))
                self.assertEqual(entry_word(other, self.a, self.CIOCCI), self.SLOT)
                i = [p for _, p in clubs.squad_words(out, self.a)].index(self.CIOCCI)
                at = clubs.squad_list_off(self.a) + i * L.SQUAD_ENTRY
                rec = L.player_off(self.SLOT) + L.PLAYER_SQUAD_WORD_REL
                # F-10: his new rows in AS Roma's user tables are keyed with the record word too
                keys = [start + stride * k for start, stride, n, _ in L.USER_TABLES for k in range(n)
                        if struct.unpack_from("<II", out, start + stride * k)[1] == self.CIOCCI]
                self.assertEqual(len(keys), len(L.USER_TABLES))
                for off in keys:
                    self.assertEqual(struct.unpack_from("<II", out, off), (0xE6FC56AF, self.CIOCCI))
                    self.assertEqual(struct.unpack_from("<II", other, off), (self.SLOT, self.CIOCCI))
                self.assertEqual(syncfake.diff_ranges(bytes(out), bytes(other)),
                                 sorted([(rec + 2, rec + 4), (at + 2, at + 4)] + [(off + 2, off + 4) for off in keys]))

    def test_an_old_entry_zeroed_still_gives_the_record_word(self):
        # as stage 13's spike undo left Ciocci's entry at Bologna, and the game then moved him
        zeroed = bytearray(self.master)
        put_entry_word(zeroed, self.b, self.CIOCCI, self.SLOT)
        out = deals.master_side(bytes(zeroed), None, self.a, self.b, self.deal_of(deals.SALE_BA))
        self.assertEqual(entry_word(out, self.a, self.CIOCCI), 0xE6FC56AF)


def clubs_squad(blk, club):
    return clubs.squad(bytes(blk), club)


def clubs_of(blk) -> tuple[list, list]:
    return clubs_squad(blk, A), clubs_squad(blk, B)


def shirts_of(blk) -> tuple[list, list]:
    return tuple(list(struct.unpack_from("<%dH" % len(clubs_squad(blk, c)), blk, L.club_off(c) + L.SHIRTS_REL))
                 for c in (A, B))


# -- Task 13: the slave side of a deal -------------------------------------------------

SLAVE_ROWS = usertables.OwnRows(dev=bytes([0xB1]) * 0x168, hist=bytes([0xB2]) * 0xB8,
                                points=bytes([0xB3]) * 0x2C)
B_BUDGET0 = 50_000                  # B's budget in the slave, units


def b_body(ti: int, i: int, stride: int) -> bytes:
    """The recognisable body of B's i-th player in user table number `ti` (the slave)."""
    return bytes([0x60 + 8 * ti + i]) * (stride - 8)


def b_tables(blk: bytearray, players: int = 6) -> None:
    """The slave's user tables: every row free (status rows C7) but B's first `players`
    players', who hold row i of every table (short row `SHORT_FIRST` + i, status C1), with
    `b_body`; budget `B_BUDGET0` units."""
    for start, stride, n, rule in L.USER_TABLES:
        for k in range(n):
            off = start + stride * k
            blk[off:off + stride] = bytes(stride)
            struct.pack_into("<II", blk, off, *L.ROW_FREE_KEYS[0])
            if rule == "status":
                blk[off + L.STATUS_REL] = L.STATUS_EMPTY
    for i in range(players):
        for ti, (start, stride, n, rule) in enumerate(L.USER_TABLES):
            off = start + stride * (SHORT_FIRST + i if rule == "short" else i)
            struct.pack_into("<II", blk, off, B_SLOT + i, B_PLAYER + i)
            if rule == "status":
                blk[off + L.STATUS_REL] = L.STATUS_BOUGHT
            else:
                blk[off + 8:off + stride] = b_body(ti, i, stride)
    struct.pack_into("<i", blk, L.BUDGET_OFF, B_BUDGET0)


def as_slave(blk: bytearray) -> bytearray:
    """`blk` (a `deal_world`) as the slave holds it: user club B, B's user tables, the
    user formation over B's squad list (role bytes `ROLE`)."""
    syncfake.set_user(blk, B)
    b_tables(blk)
    put_sheet(blk, None, range(len(clubs_squad(blk, B))))
    return blk


def loaned_slave(owner: str) -> bytearray:
    """`loaned_world(owner)` as the slave holds it: owner "a" - A's player loaned in, his
    rows added to B's tables with C2; owner "b" - B's player loaned out, B's tables after
    `usertables.loan_out` (fill and short rows kept, status C2)."""
    blk = as_slave(loaned_world(owner))
    if owner == "a":
        b_tables(blk)
        usertables.add(blk, A_SLOT, A_PLAYER, SLAVE_ROWS, L.STATUS_LOAN_IN, D(2026, 8, 10), B,
                       (B_SLOT + 1, B_PLAYER + 1))
    else:
        b_tables(blk)
        usertables.loan_out(blk, B_SLOT, B_PLAYER)
    put_sheet(blk, None, range(len(clubs_squad(blk, B))))
    return blk


def delivered(master_after: bytes, slave_before: bytes) -> bytearray:
    """The loop's block without its other steps: the master's block with the slave's user
    side (`TAIL`, `FORMATION`)."""
    out = bytearray(master_after)
    for lo, hi in (L.TAIL, L.FORMATION):
        out[lo:hi] = slave_before[lo:hi]
    return out


def slave_deal(kind: str, **kw) -> Deal:
    """`full_deal(kind)` in state `master_written`, with A's player's rows `SLAVE_ROWS`
    when he arrives at B."""
    base = {"state": "master_written"}
    if kind in (deals.SALE_AB, deals.LOAN_AB, deals.SWAP):
        base["rows"] = SLAVE_ROWS
    base.update(kw)
    return full_deal(kind, **base)


def slave_case(name: str, **kw):
    """(slave_before, out, pending, all_deals) of a synthetic case: `out` = the master after
    `master_side` with the slave's user side."""
    if name.startswith("option"):
        owner = name[-1]
        master, d, loan = side_case(name)
        d = dataclasses.replace(d, state="master_written", **kw)
        slave = loaned_slave(owner)
        after = deals.master_side(bytes(master), None, A, B, d, loan)
        return bytes(slave), delivered(after, slave), [d], [loan, d]
    master = deal_world()
    slave = as_slave(deal_world())
    d = slave_deal(name, **kw)
    after = deals.master_side(bytes(master), None, A, B, d)
    return bytes(slave), delivered(after, slave), [d], [d]


def b_budget(blk: bytes) -> int:
    return struct.unpack_from("<i", blk, L.BUDGET_OFF)[0]


def user_side(blk: bytes) -> list[bytes]:
    """The bytes `slave_side` may write: the user tables, the budget, the user formation's
    list and role bytes."""
    entry = L.SHEET_OFF + L.USER_SHEET * L.SHEET_STRIDE
    return ([bytes(blk[s:s + st * n]) for s, st, n, _ in L.USER_TABLES]
            + [bytes(blk[L.BUDGET_OFF:L.BUDGET_OFF + 4]),
               bytes(blk[entry + L.SHEET_LIST_REL:entry + L.SHEET_STRIDE])])


class SlaveSideTest(unittest.TestCase):
    def run_side(self, name, **kw):
        slave, out, pending, all_deals = slave_case(name)
        before = bytes(out)
        notes = deals.slave_side(out, slave, A, B, pending, all_deals, **kw)
        return slave, before, out, pending, notes

    def expect(self, slave, steps) -> bytes:
        e = bytearray(slave)
        for op, *args in steps:
            getattr(usertables, op)(e, *args)
        return bytes(e)

    def check_tables(self, out, expected):
        for start, stride, n, _ in L.USER_TABLES:
            self.assertEqual(out[start:start + stride * n], expected[start:start + stride * n], hex(start))

    def refuses(self, slave, out, pending, all_deals, pattern, a=A, b=B, **kw):
        """`slave_side` raises SyncError matching `pattern` and leaves `out` unchanged."""
        before = bytes(out)
        with self.assertRaisesRegex(SyncError, pattern):
            deals.slave_side(out, slave, a, b, pending, all_deals, **kw)
        self.assertEqual(bytes(out), before)

    def test_each_kind_and_branch(self):
        b0 = (B_SLOT, B_PLAYER)
        removed, roles_down = [0, 1, 2, 3, 4], [ROLE - 1] * 7
        for name in SIDES:
            with self.subTest(name):
                slave, before, out, (d,), notes = self.run_side(name)
                self.assertEqual(notes, [gate.Finding("deal_received", gate.NOTE, (d.number, d.kind, d.player))])
                units = d.fee // L.MONEY_UNIT
                if name in ("sale_ab", "loan_ab"):
                    status = L.STATUS_BOUGHT if name == "sale_ab" else L.STATUS_LOAN_IN
                    self.check_tables(out, self.expect(slave, [
                        ("add", A_SLOT, A_PLAYER, SLAVE_ROWS, status, d.date, B, b0)]))
                    self.assertEqual(b_budget(out), B_BUDGET0 - units)
                    self.assertEqual(sheet_of(out, None), (list(range(7)), [ROLE] * 7))
                elif name in ("sale_ba", "loan_ba"):
                    op = "remove" if name == "sale_ba" else "loan_out"
                    self.check_tables(out, self.expect(slave, [(op, B_SLOT, B_PLAYER)]))
                    self.assertEqual(b_budget(out), B_BUDGET0 + units)
                    self.assertEqual(sheet_of(out, None), (removed, roles_down))
                elif name == "swap":
                    self.check_tables(out, self.expect(slave, [
                        ("remove", B_SLOT, B_PLAYER),
                        ("add", A_SLOT, A_PLAYER, SLAVE_ROWS, L.STATUS_BOUGHT, d.date, B,
                         (B_SLOT + 1, B_PLAYER + 1))]))
                    self.assertEqual(b_budget(out), B_BUDGET0 + units)
                    self.assertEqual(sheet_of(out, None), (list(range(6)), roles_down))
                elif name == "option_a":
                    self.check_tables(out, self.expect(slave, [("set_status", A_SLOT, A_PLAYER, L.STATUS_BOUGHT)]))
                    self.assertEqual(b_budget(out), B_BUDGET0 - units)
                    self.assertEqual(sheet_of(out, None), sheet_of(slave, None))
                else:
                    self.check_tables(out, self.expect(slave, [("remove", B_SLOT, B_PLAYER)]))
                    self.assertEqual(b_budget(out), B_BUDGET0 + units)
                    self.assertEqual(sheet_of(out, None), sheet_of(slave, None))
                # nothing else: the records, the squads and the other sheets are the master's
                before = bytearray(before)
                for start, stride, n, _ in L.USER_TABLES:
                    before[start:start + stride * n] = out[start:start + stride * n]
                before[L.BUDGET_OFF:L.BUDGET_OFF + 4] = out[L.BUDGET_OFF:L.BUDGET_OFF + 4]
                entry = L.SHEET_OFF + L.USER_SHEET * L.SHEET_STRIDE
                before[entry:entry + L.SHEET_STRIDE] = out[entry:entry + L.SHEET_STRIDE]
                self.assertEqual(bytes(before), bytes(out))

    def test_option_owner_b_in_the_slave_resets_b_rows(self):
        slave, _, out, (d,), _ = self.run_side("option_b")
        self.assertEqual(sorted(usertables.rows_of(slave, B_SLOT, B_PLAYER)),
                         sorted(t[0] for t in L.USER_TABLES if t[3] in ("fill", "short", "status")))
        self.assertEqual(usertables.rows_of(out, B_SLOT, B_PLAYER), [STATUS_TABLE])
        [k] = rows_keyed(out, STATUS_TABLE, B_SLOT, B_PLAYER)
        self.assertEqual(out[STATUS_TABLE + 0x10 * k + L.STATUS_REL], L.STATUS_LEFT)
        self.assertEqual(b_budget(out), B_BUDGET0 + d.fee // L.MONEY_UNIT)

    def test_option_owner_b_after_the_record_copy(self):
        # stage 18 sec 3.1 step 8, 3.3: `out` already holds the master's record after the
        # option, so the loan is read from the deal records and `slave_before` only
        slave, out, pending, all_deals = slave_case("option_b")
        p = L.player_off(B_SLOT)
        self.assertEqual((rec(out, B_SLOT, L.PLAYER_CLUB_FIELD), rec_date(out, B_SLOT, L.PLAYER_LOAN_END),
                          out[p + L.PLAYER_LOAN_FLAG]), (A, L.LOAN_END_NONE, 0))
        self.assertEqual((rec_date(slave, B_SLOT, L.PLAYER_LOAN_END), slave[p + L.PLAYER_LOAN_FLAG]),
                         (date4(D(2026, 12, 31)), 1))
        notes = deals.slave_side(out, slave, A, B, pending, all_deals)
        self.assertEqual([f.code for f in notes], ["deal_received"])
        self.assertEqual(usertables.rows_of(out, B_SLOT, B_PLAYER), [STATUS_TABLE])
        self.assertEqual(b_budget(out), B_BUDGET0 + pending[0].fee // L.MONEY_UNIT)

    def test_option_owner_b_without_kept_rows_raises(self):
        slave, out, pending, all_deals = slave_case("option_b")
        cases = []
        none = bytearray(slave)
        for start, stride, n, _ in L.USER_TABLES:
            for k in rows_keyed(none, start, B_SLOT, B_PLAYER):
                struct.pack_into("<II", none, start + stride * k, *L.ROW_FREE_KEYS[0])
        cases.append(("no row", none))
        for start, stride, n, rule in L.USER_TABLES:
            if rule in ("fill", "short", "status"):
                one = bytearray(slave)
                [k] = rows_keyed(one, start, B_SLOT, B_PLAYER)
                struct.pack_into("<II", one, start + stride * k, *L.ROW_FREE_KEYS[0])
                cases.append(("row of 0x%X missing" % start, one))
        c1 = bytearray(slave)
        [k] = rows_keyed(c1, STATUS_TABLE, B_SLOT, B_PLAYER)
        c1[STATUS_TABLE + 0x10 * k + L.STATUS_REL] = L.STATUS_BOUGHT
        cases.append(("status C1", c1))
        for name, s in cases:
            with self.subTest(name):
                o = delivered(bytes(out), s)        # the user side of `out` follows the slave
                self.refuses(bytes(s), o, pending, all_deals, "kept row|status 0x")

    def test_swap_cash_paid_by_b_in_the_slave(self):
        slave, out, pending, all_deals = slave_case("swap", fee=-50_000_000)
        deals.slave_side(out, slave, A, B, pending, all_deals)
        self.assertEqual(b_budget(out) - B_BUDGET0, -4_000)
        self.assertEqual(usertables.rows_of(out, B_SLOT, B_PLAYER), [STATUS_TABLE])
        self.assertEqual(usertables.rows_of(out, A_SLOT, A_PLAYER), [t[0] for t in L.USER_TABLES])
        self.assertEqual(usertables.own_rows(out, A_SLOT, A_PLAYER), SLAVE_ROWS)

    def test_swap_leaver_frees_the_rows_for_the_newcomer(self):
        # R49: B's fill table 0x16EE864 has no free row until B's player leaves
        slave, out, pending, all_deals = slave_case("swap")
        s = bytearray(slave)
        fill_table(s)
        for i in range(6):
            struct.pack_into("<II", s, POINTS_TABLE + 0x34 * i, B_SLOT + i, B_PLAYER + i)
        self.assertEqual(usertables.missing_tables(bytes(s), B), [POINTS_TABLE])
        o = delivered(bytes(out), s)
        deals.slave_side(o, bytes(s), A, B, pending, all_deals)
        for start, stride, n, rule in L.USER_TABLES:
            if rule == "fill":
                self.assertEqual(rows_keyed(o, start, A_SLOT, A_PLAYER), rows_keyed(s, start, B_SLOT, B_PLAYER),
                                 hex(start))
        # the same world in the reversed order (newcomer first): table_full
        rev = delivered(bytes(out), s)
        with self.assertRaises(SyncError) as e:
            usertables.add(rev, A_SLOT, A_PLAYER, SLAVE_ROWS, L.STATUS_BOUGHT, pending[0].date, B,
                           (B_SLOT + 1, B_PLAYER + 1))
        self.assertTrue(str(e.exception).startswith("table_full"), str(e.exception))

    def test_unexplained_squad_difference_raises(self):
        for name in ("sale_ab", "sale_ba", "option_a"):
            slave, out, pending, all_deals = slave_case(name)
            squad = clubs_squad(out, B)
            for what, entries in (("one more", squad + [(B_SLOT + 9, B_PLAYER + 9)]),
                                  ("one less", [e for e in squad if e[1] != B_PLAYER + 2])):
                with self.subTest(name, what=what):
                    o = bytearray(out)
                    if what == "one more":
                        syncfake.put_player(o, B_SLOT + 9, B_PLAYER + 9, B)
                    syncfake.put_squad(o, B, entries)
                    self.refuses(slave, o, pending, all_deals, "squad")
        # R66 (4): the newcomer missing from B's list in `out` (his record still at B)
        slave, out, pending, all_deals = slave_case("sale_ab")
        self.assertEqual(rec(out, A_SLOT, L.PLAYER_CLUB_FIELD), B)
        o = bytearray(out)
        syncfake.put_squad(o, B, [e for e in clubs_squad(out, B) if e[1] != A_PLAYER])
        self.refuses(slave, o, pending, all_deals, "^club B's squad in the delivered block")

    def short_world(self, kinds) -> tuple[bytes, bytearray, list, list]:
        """A `sale_ab` case whose slave short table holds `kinds` ("own" / "market") in every
        row but B's own rows 10-15: 34 more players at slots 1000-1033 (club B for "own",
        club 0x00500016 for "market") in both worlds."""
        master = deal_world()
        slave = as_slave(deal_world())
        other = 0x00500016
        free = [k for k in range(40) if not SHORT_FIRST <= k < SHORT_FIRST + 6]
        for j, k in enumerate(free):
            club = B if kinds(k) == "own" else other
            for blk in (master, slave):
                syncfake.put_player(blk, 1000 + j, 90000 + j, club)
                put_entries(blk, 1000 + j, OWN + PART[B])
                blk[L.player_off(1000 + j) + L.PLAYER_LOAN_END:L.player_off(1000 + j) + L.PLAYER_LOAN_END + 4] = \
                    L.LOAN_END_NONE
            struct.pack_into("<II", slave, L.SHORT_TABLE + 0x18 * k, 1000 + j, 90000 + j)
        d = slave_deal(deals.SALE_AB)
        after = deals.master_side(bytes(master), None, A, B, d)
        return bytes(slave), delivered(after, slave), [d], [d]

    def test_40_own_short_rows_in_the_slave_raises(self):
        slave, out, pending, all_deals = self.short_world(lambda k: "own")
        self.assertEqual(usertables.short_kinds(slave, B), ["own"] * 40)
        self.refuses(slave, out, pending, all_deals, r"^table_full 0x1674DA8$")

    def test_market_row_overwritten_in_the_slave(self):
        slave, out, pending, all_deals = self.short_world(lambda k: "market" if k in (3, 7) else "own")
        self.assertEqual([k for k, v in enumerate(usertables.short_kinds(slave, B)) if v == "market"], [3, 7])
        market = struct.unpack_from("<II", slave, L.SHORT_TABLE + 0x18 * 3)
        struct.pack_into("<II", out, L.STATS_TABLE + 0x2C * 30, *market)       # his statistics row
        s = bytearray(slave)
        s[L.STATS_TABLE + 0x2C * 30:L.STATS_TABLE + 0x2C * 31] = out[L.STATS_TABLE + 0x2C * 30:L.STATS_TABLE + 0x2C * 31]
        notes = deals.slave_side(out, bytes(s), A, B, pending, all_deals)
        self.assertEqual([f.code for f in notes], ["deal_received"])          # no finding for the row (R63 (6))
        off = L.SHORT_TABLE + 0x18 * 3
        self.assertEqual(struct.unpack_from("<II", out, off), (A_SLOT, A_PLAYER))
        self.assertEqual(out[off + 8:off + 0x18], bytes([0x1E]) + bytes(15))
        self.assertEqual(struct.unpack_from("<II", out, L.SHORT_TABLE + 0x18 * 7),
                         struct.unpack_from("<II", slave, L.SHORT_TABLE + 0x18 * 7))
        self.assertEqual(usertables.rows_of(out, *market), [L.STATS_TABLE])
        self.assertEqual(out[L.STATS_TABLE + 0x2C * 30:L.STATS_TABLE + 0x2C * 31],
                         s[L.STATS_TABLE + 0x2C * 30:L.STATS_TABLE + 0x2C * 31])

    def test_newcomer_with_rows_is_refused(self):
        # R52: a kept C3 status row of A's player in B's tables; R59: A's player himself a
        # market row of B's short table
        for kind in (deals.SALE_AB, deals.LOAN_AB, deals.SWAP):
            slave, out, pending, all_deals = slave_case(kind)
            kept = bytearray(slave)
            struct.pack_into("<II", kept, STATUS_TABLE + 0x10 * 30, A_SLOT, A_PLAYER)
            kept[STATUS_TABLE + 0x10 * 30 + L.STATUS_REL] = L.STATUS_LEFT
            market = bytearray(slave)
            struct.pack_into("<II", market, L.SHORT_TABLE + 0x18 * 4, A_SLOT, A_PLAYER)
            market[L.SHORT_TABLE + 0x18 * 4 + 8] = 0x14
            self.assertEqual(usertables.short_kinds(bytes(market), B)[4], "market")
            for what, s in (("kept status row", kept), ("market row", market)):
                with self.subTest(kind, what=what):
                    self.refuses(bytes(s), delivered(bytes(out), s), pending, all_deals, "^newcomer_has_rows")

    def spells_body(self, blk, slot, pid) -> bytes:
        start, stride, n, _ = next(t for t in L.USER_TABLES if t[0] == 0x1719B94)
        [off] = [start + stride * k for k in range(n)
                 if struct.unpack_from("<II", blk, start + stride * k) == (slot, pid)]
        return bytes(blk[off + 8:off + stride])

    def test_template(self):
        # R58: None = template_of(slave_before, B, the deals' players); a given one as given
        for kind in (deals.SALE_AB, deals.LOAN_AB, deals.SWAP):
            slave, out, pending, all_deals = slave_case(kind)
            with self.subTest(kind, template=None):
                tpl = usertables.template_of(slave, B, deals._moving(pending[0]))
                self.assertNotIn(tpl[1], deals._moving(pending[0]))
                o = bytearray(out)
                deals.slave_side(o, slave, A, B, pending, all_deals)
                self.assertEqual(self.spells_body(o, A_SLOT, A_PLAYER), self.spells_body(slave, *tpl))
                if kind == deals.SWAP:
                    self.assertEqual(tpl, (B_SLOT + 1, B_PLAYER + 1))
                    self.assertNotEqual(self.spells_body(o, A_SLOT, A_PLAYER),
                                        self.spells_body(slave, B_SLOT, B_PLAYER))
                else:
                    self.assertEqual(tpl, (B_SLOT, B_PLAYER))
            with self.subTest(kind, template="given"):
                given = (B_SLOT + 3, B_PLAYER + 3)
                o = bytearray(out)
                deals.slave_side(o, slave, A, B, pending, all_deals, template=given)
                self.assertEqual(self.spells_body(o, A_SLOT, A_PLAYER), self.spells_body(slave, *given))

    def test_slave_side_refuses_as_r62(self):
        # ruling R62 mirrored: each refusal by its own message, `out` unchanged
        for name in SIDES:
            slave, out, pending, all_deals = slave_case(name)
            with self.subTest("user club of slave_before", side=name):
                s = bytearray(slave)
                struct.pack_into("<I", s, L.USER_CLUB_OFF, A)
                self.refuses(bytes(s), bytearray(out), pending, all_deals,
                             "the slave's user club is 0x%X, not club B" % A)
            with self.subTest("user club of out", side=name):
                o = bytearray(out)
                struct.pack_into("<I", o, L.USER_CLUB_OFF, A)
                self.refuses(slave, o, pending, all_deals, "the delivered block's user club is 0x%X, not club B" % A)
            with self.subTest("a == b", side=name):
                self.refuses(slave, bytearray(out), pending, all_deals, "same club", a=B)
            for fee in (1.5, True, 20_000_000.0, "20000000", None):
                with self.subTest("fee", side=name, fee=fee):
                    d = dataclasses.replace(pending[0], fee=fee)
                    self.refuses(slave, bytearray(out), [d], [x if x.number != d.number else d for x in all_deals],
                                 "not a whole amount")
        for kind in (deals.SALE_AB, deals.LOAN_AB, deals.SWAP):
            slave, out, pending, all_deals = slave_case(kind)
            for value in (None, (SLAVE_ROWS.dev, SLAVE_ROWS.hist, SLAVE_ROWS.points), "rows"):
                with self.subTest("rows not OwnRows", kind=kind, value=type(value).__name__):
                    d = dataclasses.replace(pending[0], rows=value)
                    self.refuses(slave, bytearray(out), [d], [d], r"\): rows is ")
        slave, out, pending, all_deals = slave_case("swap")
        for value in (None, str(B_PLAYER), True, float(B_PLAYER)):
            with self.subTest("other_player not an int", value=value):
                d = dataclasses.replace(pending[0], other_player=value)
                self.refuses(slave, bytearray(out), [d], [d], r"\): other_player is %s" % re.escape(repr(value)))
        for owner in ("a", "b"):
            slave, out, (d,), (loan, _) = slave_case("option_" + owner)
            with self.subTest("option on another player's loan", owner=owner):
                other = dataclasses.replace(loan, player=loan.player + 1)
                self.refuses(slave, bytearray(out), [d], [other, d],
                             "is on player %d, its loan 1 on player %d" % (d.player, loan.player + 1))
        for player in (A_PLAYER, B_PLAYER):
            with self.subTest("self-swap", player=player):
                slave, out, (d,), _ = slave_case("swap")
                d = dataclasses.replace(d, player=player, other_player=player)
                self.refuses(slave, bytearray(out), [d], [d], "swap of player %d with himself" % player)

    def test_slave_side_other_refusals(self):
        cases = []
        # R61 (5): a moving player whose slave record shows a running loan
        for kind, slot in ((deals.SALE_AB, A_SLOT), (deals.LOAN_AB, A_SLOT), (deals.SALE_BA, B_SLOT),
                           (deals.LOAN_BA, B_SLOT), (deals.SWAP, A_SLOT), (deals.SWAP, B_SLOT)):
            for how in ("+0x13C", "+0x11A"):
                slave, out, pending, all_deals = slave_case(kind)
                s = bytearray(slave)
                p = L.player_off(slot)
                if how == "+0x13C":
                    struct.pack_into("<HBB", s, p + L.PLAYER_LOAN_END, 2027, 6, 30)
                else:
                    s[p + L.PLAYER_LOAN_FLAG] = 1
                cases.append(("%s %d on loan %s" % (kind, slot, how), bytes(s), out, pending, all_deals,
                              "running loan"))
        for owner in ("a", "b"):
            slave, out, pending, all_deals = slave_case("option_" + owner)
            slot = A_SLOT if owner == "a" else B_SLOT
            no_loan = bytearray(slave)
            no_loan[L.player_off(slot) + L.PLAYER_LOAN_END:L.player_off(slot) + L.PLAYER_LOAN_END + 4] = L.LOAN_END_NONE
            cases.append(("option %s on no loan" % owner, bytes(no_loan), out, pending, all_deals, "not on loan:"))
            wrong = bytearray(slave)
            struct.pack_into("<I", wrong, L.player_off(slot) + L.PLAYER_PREV_CLUB, 0x00500016)
            cases.append(("option %s of another owner" % owner, bytes(wrong), out, pending, all_deals,
                          "not on loan from club"))
            c1 = bytearray(slave)
            [k] = rows_keyed(c1, STATUS_TABLE, slot, A_PLAYER if owner == "a" else B_PLAYER)
            c1[STATUS_TABLE + 0x10 * k + L.STATUS_REL] = L.STATUS_BOUGHT
            cases.append(("option %s status C1" % owner, bytes(c1), delivered(bytes(out), c1), pending, all_deals,
                          "status 0xC1"))
            cases.append(("option %s without its loan" % owner, slave, out, pending, pending, "absent"))
        for kind, club, pid in ((deals.SALE_AB, A, A_PLAYER), (deals.SALE_BA, B, B_PLAYER),
                                (deals.SWAP, A, A_PLAYER), (deals.SWAP, B, B_PLAYER)):
            slave, out, pending, all_deals = slave_case(kind)
            absent = bytearray(slave)
            syncfake.put_squad(absent, club, [e for e in clubs_squad(absent, club) if e[1] != pid])
            cases.append(("%s %d not in his club's list" % (kind, pid), bytes(absent), out, pending, all_deals,
                          "not in the squad of club"))
            slot = A_SLOT if pid == A_PLAYER else B_SLOT
            other_id = bytearray(out)
            struct.pack_into("<I", other_id, L.player_off(slot), pid + 77)
            cases.append(("%s %d: another id in out" % (kind, pid), slave, other_id, pending, all_deals,
                          "of the delivered block holds"))
            other_club = bytearray(out)
            struct.pack_into("<I", other_club, L.player_off(slot) + L.PLAYER_CLUB_FIELD, club)
            cases.append(("%s %d: the old club in out" % (kind, pid), slave, other_club, pending, all_deals,
                          "of the delivered block holds"))
        for name in SIDES:
            slave, out, pending, all_deals = slave_case(name)
            for what, off in (("a user table", STATUS_TABLE + 0x10 * 39 + 3), ("the budget", L.BUDGET_OFF),
                              ("the user formation", L.SHEET_OFF + L.USER_SHEET * L.SHEET_STRIDE
                               + L.SHEET_ROLES_REL[0][0])):
                o = bytearray(out)
                o[off] ^= 0x5A
                cases.append(("%s: %s of out differs" % (name, what), slave, o, pending, all_deals,
                              "user side differs"))
            for term in deals.TERMS:
                d = dataclasses.replace(pending[0], **{term: 1})
                cases.append(("%s term %s" % (name, term), slave, out, [d],
                              [x if x.number != d.number else d for x in all_deals], "^terms$"))
            d = dataclasses.replace(pending[0], kind="gift")
            cases.append(("%s unknown kind" % name, slave, out, [d], [d], "unknown deal kind"))
        for name, slave, out, pending, all_deals, pattern in cases:
            with self.subTest(name):
                self.refuses(slave, bytearray(out), pending, all_deals, pattern)

    def test_a_master_without_the_write_is_named(self):
        # R76 (A-I-1): `out` is the master's world before the deal's write - every kind
        # refuses with `deals.NotInMaster` (a SyncError carrying the deal's number), out
        # unchanged; an option's exercise is read in `out` as `master_side` writes it
        for name in SIDES:
            slave, out, pending, all_deals = slave_case(name)
            o = delivered(bytes(side_case(name)[0]), slave)
            with self.subTest(name):
                before = bytes(o)
                with self.assertRaises(deals.NotInMaster) as e:
                    deals.slave_side(o, slave, A, B, pending, all_deals)
                self.assertIsInstance(e.exception, SyncError)
                self.assertEqual(e.exception.number, pending[0].number)
                self.assertEqual(bytes(o), before)
                # the same deals with the master's write: delivered
                self.assertEqual([f.code for f in deals.slave_side(out, slave, A, B, pending, all_deals)],
                                 ["deal_received"])

    def test_slave_side_refuses_another_date(self):
        # R63 (5), the backstop: the step stops before this is reached
        for name in SIDES:
            slave, out, pending, all_deals = slave_case(name)
            for days in (-1, 1):
                with self.subTest(name, days=days):
                    d = dataclasses.replace(pending[0], date=pending[0].date + datetime.timedelta(days))
                    self.refuses(slave, bytearray(out), [d], [x if x.number != d.number else d for x in all_deals],
                                 "is dated %s, the slave is at" % d.date)

    def test_slave_side_remap_false_raises(self):
        # R6: `squads.remap` False on the user formation -> SyncError, out unchanged
        for name in ("sale_ab", "sale_ba", "swap", "loan_ab", "loan_ba"):
            with self.subTest(name):
                slave, out, pending, all_deals = slave_case(name)
                with mock.patch.object(deals.squads, "remap", return_value=False) as remap:
                    self.refuses(slave, out, pending, all_deals, "user formation 0x%X" % deals.squads.sheet_list_off(out, None))
                remap.assert_called_once()

    def two_deals(self):
        """Deal 1 `sale_ba` (B's player to A), deal 2 `sale_ab` (A's player to B), both
        written in the master in number order: (slave, out, pending)."""
        master = deal_world()
        slave = as_slave(deal_world())
        d1 = slave_deal(deals.SALE_BA, number=1)
        d2 = slave_deal(deals.SALE_AB, number=2)
        after = deals.master_side(bytes(master), None, A, B, d1)
        after = deals.master_side(bytes(after), None, A, B, d2)
        return bytes(slave), delivered(after, slave), [d1, d2]

    def test_two_deals_leavers_first(self):
        slave, out, pending = self.two_deals()
        notes = deals.slave_side(out, slave, A, B, list(reversed(pending)), pending)
        self.assertEqual([f.data for f in notes], [(1, "sale_ba", B_PLAYER), (2, "sale_ab", A_PLAYER)])
        self.check_tables(out, self.expect(slave, [
            ("remove", B_SLOT, B_PLAYER),
            ("add", A_SLOT, A_PLAYER, SLAVE_ROWS, L.STATUS_BOUGHT, pending[1].date, B, (B_SLOT + 1, B_PLAYER + 1))]))
        self.assertEqual(b_budget(out), B_BUDGET0)           # + fee - fee

    def test_two_deals_on_one_player_or_number_raise(self):
        # beyond the brief, fail closed: a player in two delivered deals, a number twice
        slave, out, pending = self.two_deals()
        d1, d2 = pending
        again = dataclasses.replace(d2, number=3)
        self.refuses(slave, out, [d1, d2, again], [d1, d2, again], "player %d is in another deal too" % A_PLAYER)
        self.refuses(slave, out, [d1, dataclasses.replace(d2, number=1)], pending, "not unique")

    def test_slave_side_is_atomic(self):
        slave, out, pending = self.two_deals()
        # the second deal refuses late: A's player holds a kept row in B's tables (`add`)
        s = bytearray(slave)
        struct.pack_into("<II", s, STATUS_TABLE + 0x10 * 30, A_SLOT, A_PLAYER)
        s[STATUS_TABLE + 0x10 * 30 + L.STATUS_REL] = L.STATUS_LEFT
        self.refuses(bytes(s), delivered(bytes(out), s), pending, pending, "^newcomer_has_rows")
        # the remap, after every table write
        with mock.patch.object(deals.squads, "remap", return_value=False):
            self.refuses(slave, out, pending, pending, "user formation")

    def test_slave_side_never_mutates_its_other_inputs(self):
        for name in SIDES:
            with self.subTest(name):
                slave, out, pending, all_deals = slave_case(name)
                before = (bytes(slave), copy.deepcopy(pending), copy.deepcopy(all_deals), pending[0].rows)
                pending_t, all_t = list(pending), list(all_deals)
                deals.slave_side(out, slave, A, B, pending_t, all_t)
                self.assertEqual((bytes(slave), pending_t, all_t, pending_t[0].rows), before)

    def allowed(self) -> list[tuple[int, int]]:
        entry = L.SHEET_OFF + L.USER_SHEET * L.SHEET_STRIDE
        return ([(s, s + st * n) for s, st, n, _ in L.USER_TABLES]
                + [(L.BUDGET_OFF, L.BUDGET_OFF + 4), (entry + L.SHEET_LIST_REL, entry + L.SHEET_STRIDE)])

    def test_slave_side_writes_only_the_named_regions(self):
        allowed = self.allowed()
        for name in SIDES:
            with self.subTest(name):
                _, before, out, _, _ = self.run_side(name)
                changed = syncfake.diff_ranges(before, bytes(out))
                self.assertTrue(changed)
                bad = [(hex(s), e - s) for s, e in changed if not any(lo <= s and e <= hi for lo, hi in allowed)]
                self.assertEqual(bad, [])

    def test_slave_side_accepts_a_set_slave_version(self):
        # R54: a deal back in `master_written` after a one-slot restore is delivered again
        for name in SIDES:
            with self.subTest(name):
                slave, out, pending, all_deals = slave_case(name)
                o1, o2 = bytearray(out), bytearray(out)
                deals.slave_side(o1, slave, A, B, pending, all_deals)
                d = dataclasses.replace(pending[0], slave_version=7)
                deals.slave_side(o2, slave, A, B, [d], [x if x.number != d.number else d for x in all_deals])
                self.assertEqual(o1, o2)


# -- R58: no product caller passes a template -------------------------------------------

def template_callers(root, names=("master_side",)) -> list[tuple[str, int]]:
    """(path, line) of every call under `root` (*.py) of a function named in `names`
    whose arguments name `template` (or pass `**`, which could hide it); and, fail closed,
    of every other way to reach such a function that a call scan cannot follow: a bare
    reference that is not the callee of a call (an alias `f = deals.master_side`, an
    argument of `functools.partial`, a value returned or stored), a string equal to the
    name (`getattr(deals, "master_side")`), an import of it under another name."""
    hits = []
    for path in sorted(pathlib.Path(root).rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        callees = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                f = node.func
                name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
                if name in names and any(k.arg in ("template", None) for k in node.keywords):
                    hits.append((str(path), node.lineno))
            elif isinstance(node, (ast.Name, ast.Attribute)):
                name = node.attr if isinstance(node, ast.Attribute) else node.id
                if name in names and id(node) not in callees:
                    hits.append((str(path), node.lineno))
            elif isinstance(node, ast.Constant):
                if isinstance(node.value, str) and node.value in names:
                    hits.append((str(path), node.lineno))
            elif isinstance(node, ast.ImportFrom):
                if any(al.name in names and al.asname not in (None, al.name) for al in node.names):
                    hits.append((str(path), node.lineno))
    return sorted(hits)


SIDE_NAMES = ("master_side", "slave_side")       # the functions taking `template` (R58)


class TemplateCallersTest(unittest.TestCase):
    def test_no_product_caller_passes_a_template(self):
        import dualml
        with self.subTest("the scan finds such a call"):
            with tempfile.TemporaryDirectory() as tmp:
                pathlib.Path(tmp, "sub").mkdir()
                pathlib.Path(tmp, "sub", "caller.py").write_text(
                    "from dualml.sync import deals\n"
                    "deals.master_side(m, s, a, b, d)\n"
                    "deals.master_side(m, s, a, b, d, None, template=(1, 2))\n", encoding="utf-8")
                self.assertEqual([line for _, line in template_callers(tmp)], [3])
        tricks = {
            "alias": "from dualml.sync import deals\n"
                     "ms = deals.master_side\n"
                     "ms(m, s, a, b, d, None, template=(1, 2))\n",
            "partial": "import functools\n"
                       "from dualml.sync import deals\n"
                       "f = functools.partial(deals.master_side, template=(1, 2))\n",
            "getattr": "from dualml.sync import deals\n"
                       "getattr(deals, \"master_side\")(m, s, a, b, d, None, template=(1, 2))\n",
            "import as": "from dualml.sync.deals import master_side as ms\n"
                         "ms(m, s, a, b, d, None, template=(1, 2))\n",
            "bare name": "from dualml.sync.deals import master_side\n"
                         "handlers = [master_side]\n",
        }
        want = {"alias": [2], "partial": [3], "getattr": [2], "import as": [1], "bare name": [2]}
        # Task 13 (R58): the same scan for `slave_side`, a call passing `template` and every
        # form above
        for trick, src in list(tricks.items()):
            tricks["slave " + trick] = src.replace("master_side", "slave_side")
            want["slave " + trick] = want[trick]
        tricks["slave call"] = ("from dualml.sync import deals\n"
                                "deals.slave_side(o, s, a, b, p)\n"
                                "deals.slave_side(o, s, a, b, p, (), template=(1, 2))\n"
                                "deals.slave_side(o, s, a, b, p, **kw)\n")
        want["slave call"] = [3, 4]
        for trick, src in tricks.items():
            with self.subTest("the scan finds a reference it cannot follow", trick=trick):
                with tempfile.TemporaryDirectory() as tmp:
                    pathlib.Path(tmp, "caller.py").write_text(src, encoding="utf-8")
                    self.assertEqual([line for _, line in template_callers(tmp, SIDE_NAMES)], want[trick])
        with self.subTest("`names` reaches another function"):
            with tempfile.TemporaryDirectory() as tmp:
                pathlib.Path(tmp, "caller.py").write_text(
                    "from dualml.sync import deals\n"
                    "deals.master_side(m, s, a, b, d)\n"
                    "deals.slave_side(m, s, a, b, d, template=(1, 2))\n"
                    "g = deals.slave_side\n", encoding="utf-8")
                self.assertEqual([line for _, line in template_callers(tmp)], [])
                self.assertEqual([line for _, line in template_callers(tmp, ("master_side", "slave_side"))],
                                 [3, 4])
        self.assertEqual(template_callers(pathlib.Path(dualml.__file__).parent, SIDE_NAMES), [])


# -- goldens (manifest deal_master) ----------------------------------------------------

def golden_day(v):
    return None if v is None else D.fromisoformat(v)


def golden_deal(c: dict, x: bytes, slave: bytes | None) -> tuple[Deal, Deal | None]:
    """The `Deal` (and its loan) of a `deal_master` case, dated `live_before`'s date; the
    newcomer's rows from the case's slave."""
    g = c["deal"]
    date = blockmap.current_date(x)
    fields = dict(kind=g["kind"], date=date, player=g["player"], fee=g["fee"], wage=g["wage"],
                  contract_end=golden_day(g["contract_end"]), loan_end=golden_day(g["loan_end"]),
                  months=g.get("months"), other_player=g["other_player"], other_wage=g["other_wage"],
                  other_contract_end=golden_day(g["other_contract_end"]))
    if g["kind"] == deals.OPTION:
        lo = g["loan"]
        # the loan's own date is not in the manifest; master_side never reads it
        loan = Deal(number=1, kind=lo["kind"], date=date, player=lo["player"], fee=lo["fee"],
                    months=lo["months"], loan_end=golden_day(lo["loan_end"]),
                    option_fee=lo["option_fee"], option_wage=lo["option_wage"],
                    option_end=golden_day(lo["option_end"]), state="done")
        return Deal(number=2, of_deal=1, **fields), loan
    newcomer = g["other_player"] if g["kind"] == deals.SWAP else (
        g["player"] if g["kind"] in (deals.SALE_BA, deals.LOAN_BA) else None)
    if newcomer is not None:
        slot = deals._squad_slot(x, c["b"], newcomer)
        rows = usertables.own_rows(slave, slot, newcomer)
        fields["other_rows" if g["kind"] == deals.SWAP else "rows"] = rows
    return Deal(number=1, **fields), None


def golden_template(x: bytes, tid: int) -> tuple[int, int]:
    found = {struct.unpack_from("<II", x, s + st * k) for s, st, n, _ in L.USER_TABLES for k in range(n)
             if struct.unpack_from("<II", x, s + st * k)[1] == tid}
    assert len(found) == 1, found
    return found.pop()


class GoldenMasterSideTest(unittest.TestCase):
    """`master_side` on the 11 `deal_master` goldens against `written`, outside the
    stated exceptions (R47's entries, the O-5 short-table rule, R37's newcomer rows)."""
    BUDGET = {"deal_s8_d1": 48_000, "deal_s8_d2": -20_000, "deal_s8_d3": -8_000, "deal_s8_d4": 4_000,
              "deal_s8_d5": -2_400, "deal_s11_franca": 40_000, "deal_s13_loan": 1_600,
              "deal_s8_loan6": 1_600, "deal_s8_option_m": 32_000, "deal_s18_loan_ba": -1_600,
              "deal_s18_option_m": -24_000}
    SHORT_ROW = {"deal_s8_d2": 27, "deal_s8_d3": 27, "deal_s8_d5": 27, "deal_s18_loan_ba": 5}
    SHORT_DIFF = {"deal_s8_d2": (6, 27), "deal_s8_d3": (26, 27), "deal_s8_d5": (27,), "deal_s18_loan_ba": (5,)}
    OWN_ROW = {"deal_s8_d2": (12, 12, 12), "deal_s8_d3": (13, 13, 13), "deal_s8_d5": (65, 65, 33),
               "deal_s18_loan_ba": (66, 66, 34)}

    def run_case(self, cid: str, slave_none: bool = False):
        c = golden.case(cid)
        x, w = golden.load(c["live_before"]), golden.load(c["written"])
        slave = golden.load(c["slave"]) if c["slave"] else None
        d, loan = golden_deal(c, x, slave)
        tpl = golden_template(x, c["template"]) if c["template"] else None
        out = deals.master_side(x, None if slave_none else slave, c["a"], c["b"], d, loan, template=tpl)
        return c, x, w, d, loan, out

    def check(self, cid: str):
        c, x, w, d, loan, out = self.run_case(cid)
        a, b = c["a"], c["b"]
        e = bytearray(w)
        # entries range of each moved player (R47): the rule on live_before's record
        moving = deals._moving(d)
        movers = []
        if d.kind in (deals.SALE_AB, deals.LOAN_AB, deals.SWAP):
            movers.append((deals._squad_slot(x, a, d.player), d.player, b))
        if d.kind in (deals.SALE_BA, deals.LOAN_BA):
            movers.append((deals._squad_slot(x, b, d.player), d.player, a))
        if d.kind == deals.SWAP:
            movers.append((deals._squad_slot(x, b, d.other_player), d.other_player, a))
        rule = bytearray(x)
        for slot, pid, club in movers:
            self.assertEqual(rec(x, slot, L.PLAYER_PREV_CLUB), 0xFFFFFFFF)     # measured 03/12
            deals.move_entries(rule, slot, deals.club_entries(x, club, moving))
        for slot, pid, club in movers:
            lo, hi = (L.player_off(slot) + r for r in L.COMP_ENTRIES)
            self.assertNotEqual(w[lo:hi], rule[lo:hi], "%s: entries of %d equal written" % (cid, pid))
            self.assertEqual(out[lo:lo + 12], x[lo:lo + 12])
            e[lo + 12:hi] = rule[lo + 12:hi]       # entries 0-2: written's (equal to live, measured)
        # the newcomer rows (a)-(d)
        if cid in self.SHORT_ROW:
            slot, pid, _ = movers[-1]
            key = struct.pack("<II", slot, pid)
            s = bytearray(x)
            if d.kind == deals.SWAP:
                usertables.remove(s, movers[0][0], movers[0][1])
            self.assertEqual(usertables.short_place(bytes(s), a), ("free", self.SHORT_ROW[cid]))
            off = L.SHORT_TABLE + 0x18 * self.SHORT_ROW[cid]
            s[off:off + 0x18] = key + bytes([0x1E]) + bytes(0x0F)
            # written's short table but the rows the rule changes (measured 03/12): the
            # rule's row, and where the tools wrote elsewhere their row (d2 row 6) or the
            # leaver's row they reused (d3 row 26), as `remove` frees it
            short = [slice(L.SHORT_TABLE + 0x18 * k, L.SHORT_TABLE + 0x18 * (k + 1)) for k in range(40)]
            self.assertEqual(L.SHORT_TABLE + 0x18 * 40, L.STATS_TABLE)
            differ = tuple(k for k, r in enumerate(short) if s[r] != w[r])
            self.assertEqual(differ, self.SHORT_DIFF[cid])
            self.assertIn(self.SHORT_ROW[cid], differ)
            for k in differ:
                e[short[k]] = s[short[k]]
            rows = d.other_rows if d.kind == deals.SWAP else d.rows
            for (start, _, _), body, k in zip(L.OWN_ROWS, (rows.dev, rows.hist, rows.points), self.OWN_ROW[cid]):
                stride, n = next((t[1], t[2]) for t in L.USER_TABLES if t[0] == start)
                self.assertEqual(rows_keyed(out, start, slot, pid), [k], hex(start))
                e[start + stride * k:start + stride * (k + 1)] = key + body
            [k] = rows_keyed(out, L.STATS_TABLE, slot, pid)
            stats = slice(L.STATS_TABLE + 0x2C * k, L.STATS_TABLE + 0x2C * (k + 1))
            # (c) key + zeros (R37); it happens to equal written in d2, d3, d5 only (measured)
            self.assertEqual(w[stats] == key + bytes(0x24), cid != "deal_s18_loan_ba")
            e[stats] = key + bytes(0x24)
            if cid == "deal_s18_loan_ba":            # (d) the tools' write at the old origin
                self.assertNotEqual(w[TOOLS_SPOT[0]:TOOLS_SPOT[1]], x[TOOLS_SPOT[0]:TOOLS_SPOT[1]])
                e[TOOLS_SPOT[0]:TOOLS_SPOT[1]] = x[TOOLS_SPOT[0]:TOOLS_SPOT[1]]
        if cid == "deal_s8_option_m":                # Morucci's +0x11A: 1 written, 0 now
            p = L.player_off(1201)
            self.assertEqual((w[p + L.PLAYER_LOAN_FLAG], out[p + L.PLAYER_LOAN_FLAG]), (1, 0))
            e[p + L.PLAYER_LOAN_FLAG] = 0
        self.assertEqual(budget(out) - budget(x), self.BUDGET[cid])
        diffs = syncfake.diff_ranges(bytes(e), bytes(out))
        self.assertEqual(diffs, [], "%s: %s" % (cid, [(where(lo), hi - lo) for lo, hi in diffs[:12]]))

    @golden.needs("deal_s8_d1")
    def test_deal_s8_d1(self):
        self.check("deal_s8_d1")

    @golden.needs("deal_s8_d2")
    def test_deal_s8_d2(self):
        self.check("deal_s8_d2")

    @golden.needs("deal_s8_d3")
    def test_deal_s8_d3(self):
        self.check("deal_s8_d3")

    @golden.needs("deal_s8_d4")
    def test_deal_s8_d4(self):
        self.check("deal_s8_d4")

    @golden.needs("deal_s8_d5")
    def test_deal_s8_d5(self):
        self.check("deal_s8_d5")

    @golden.needs("deal_s11_franca")
    def test_deal_s11_franca(self):
        self.check("deal_s11_franca")

    @golden.needs("deal_s13_loan")
    def test_deal_s13_loan(self):
        self.check("deal_s13_loan")

    @golden.needs("deal_s8_loan6")
    def test_deal_s8_loan6(self):
        self.check("deal_s8_loan6")

    @golden.needs("deal_s8_option_m")
    def test_deal_s8_option_m(self):
        self.check("deal_s8_option_m")

    @golden.needs("deal_s18_loan_ba")
    def test_deal_s18_loan_ba(self):
        self.check("deal_s18_loan_ba")

    @golden.needs("deal_s18_option_m")
    def test_deal_s18_option_m(self):
        self.check("deal_s18_option_m")

    def test_the_manifest_template_on_goldens(self):
        # R58: the product's template (template_of: squad position 0) is not the tools'
        # 106671; measured 03/12 (Task 12) where that changes the block: nowhere in d2, d3,
        # d5 (the two templates' bodies are equal where they are copied), one byte of
        # Mannini's 0x1719B94 row in deal_s18_loan_ba
        for cid, want in (("deal_s8_d2", []), ("deal_s8_d3", []), ("deal_s8_d5", []),
                          ("deal_s18_loan_ba", [(0x174871D, 0x174871E)])):
            with self.subTest(cid):
                if not golden.available(cid):
                    self.skipTest("golden case %s not available" % cid)
                c, x, _, d, loan, out = self.run_case(cid)
                self.assertEqual(usertables.template_of(x, c["a"], deals._moving(d)), (1174, 117373))
                self.assertEqual(golden_template(x, c["template"]), (1182, 106671))
                plain = deals.master_side(x, None, c["a"], c["b"], d, loan)
                self.assertEqual(syncfake.diff_ranges(bytes(out), bytes(plain)), want)

    def test_slave_is_not_read_on_goldens(self):
        for cid in ("deal_s8_d2", "deal_s18_loan_ba"):
            with self.subTest(cid):
                if not golden.available(cid):
                    self.skipTest("golden case %s not available" % cid)
                with_slave = self.run_case(cid)[-1]
                self.assertEqual(self.run_case(cid, slave_none=True)[-1], with_slave)


# -- goldens (manifest deal_slave) -----------------------------------------------------

SLAVE_GOLDENS = ("deal_s8_slave", "deal_s8_slave_loans", "deal_s8_option_s", "deal_s18_option_s")


def slave_golden_deals(c: dict, x: bytes) -> tuple[list[Deal], list[Deal]]:
    """(pending, all_deals) of a `deal_slave` case, dated `live_before`'s date, state
    `master_written`: `deal_s8_slave` takes D1-D5 from `deal_s8_d1` ... `deal_s8_d5`
    (numbered 1-5); an option is numbered 2, its loan 1 (`done`). A newcomer's `rows` from
    his `rows_from` dump, his slot from A's squad list there."""
    specs = ([golden.case("deal_s8_d%d" % i)["deal"] for i in range(1, 6)] if c["id"] == "deal_s8_slave"
             else c["deals"])
    date = blockmap.current_date(x)
    pending = []
    for number, g in enumerate(specs, 1):
        if g["kind"] == deals.OPTION:
            lo = g["loan"]
            loan = Deal(number=1, kind=lo["kind"], date=date, player=lo["player"], fee=lo["fee"],
                        months=lo["months"], loan_end=golden_day(lo["loan_end"]), option_fee=lo["option_fee"],
                        option_wage=lo["option_wage"], option_end=golden_day(lo["option_end"]), state="done")
            option = Deal(number=2, kind=deals.OPTION, date=date, player=g["player"], fee=g["fee"],
                          wage=g["wage"], contract_end=golden_day(g["contract_end"]), of_deal=1,
                          state="master_written")
            return [option], [loan, option]
        rows = None
        if g["kind"] in (deals.SALE_AB, deals.LOAN_AB, deals.SWAP):
            src = golden.load(c["rows_from"][str(g["player"])])
            rows = usertables.own_rows(src, deals._squad_slot(src, c["a"], g["player"]), g["player"])
        pending.append(Deal(number=number, kind=g["kind"], date=date, player=g["player"], fee=g["fee"],
                            wage=g["wage"], contract_end=golden_day(g["contract_end"]),
                            loan_end=golden_day(g["loan_end"]), months=g.get("months"),
                            other_player=g["other_player"], other_wage=g["other_wage"],
                            other_contract_end=golden_day(g["other_contract_end"]), rows=rows,
                            state="master_written"))
    return pending, list(pending)


# R76 (A-I-1): the slave's delivery of an option needs the master's world to show the
# exercise as `master_side` writes it, +0x11A 0 included. On the game the tools' exercise
# left Morucci's +0x11A at 1 (`deal_s8_option_m`'s one-byte exception, "1 written, 0 now"),
# and the tools' `written` slave copied it; the product's master holds 0. The case is given
# the master's world as the product writes it: that one byte, the master golden's exception
TOOLS_LOAN_FLAG = {"deal_s8_option_s": 1201}       # case: the slot whose +0x11A the tools left 1


def as_product_master(cid: str, block: bytes) -> bytearray:
    """`block` (a `deal_slave` case's master world) with +0x11A 0 at the slot of
    `TOOLS_LOAN_FLAG` (where the tools left 1); unchanged for the other cases."""
    out = bytearray(block)
    slot = TOOLS_LOAN_FLAG.get(cid)
    if slot is not None:
        p = L.player_off(slot)
        if out[p + L.PLAYER_LOAN_FLAG] != 1:
            raise AssertionError("%s: +0x11A of slot %d is not the tools' 1" % (cid, slot))
        out[p + L.PLAYER_LOAN_FLAG] = 0
    return out


def slave_golden_out(c: dict) -> bytearray:
    """`written` with its `TAIL` and `FORMATION` replaced by `live_before`'s: the
    transplant without the user side (plan L582); the master's world as the product writes
    it (`as_product_master`)."""
    x, w = golden.load(c["live_before"]), golden.load(c["written"])
    out = as_product_master(c["id"], w)
    for lo, hi in (L.TAIL, L.FORMATION):
        out[lo:hi] = x[lo:hi]
    return out


def user_rows_differing(x: bytes, y: bytes) -> dict[int, tuple[int, ...]]:
    """{table start: the rows that differ} over `layout.USER_TABLES`."""
    found = {}
    for s, st, n, _ in L.USER_TABLES:
        rows = tuple(k for k in range(n) if x[s + st * k:s + st * (k + 1)] != y[s + st * k:s + st * (k + 1)])
        if rows:
            found[s] = rows
    return found


def b_plain_check(master: bytes, out: bytes, b: int) -> tuple[list[int], bool]:
    """The plain same-date comparison of `gate.check_loop` (`explained` empty) between the
    master and the slave's output: B's records (`PLAYER_DAILY` ignored), B's squad parts."""
    slots = clubs.club_player_slots(out, master, b)
    return (overlay.club_record_differences(master, out, slots, L.PLAYER_DAILY),
            overlay.squad_parts_differ(master, out, b))


class GoldenSlaveSideTest(unittest.TestCase):
    """`slave_side` on the four `deal_slave` goldens against `written`, outside the stated
    exceptions: (a) the short rows by the rule (O-5, R48), (b) the newcomers' `OWN_ROWS`
    rows, (c) the newcomers' statistics rows (R37), (d) the tools' write at `0x1675180`."""
    BUDGET = {"deal_s8_slave": -21_600, "deal_s8_slave_loans": -3_200, "deal_s8_option_s": -32_000,
              "deal_s18_option_s": 24_000}
    SHORT, FILL_DEV, FILL_HIST, FILL_POINTS = L.SHORT_TABLE, 0x16BF720, 0x16E8E58, 0x16EE864
    ROWS_DIFFER = {
        "deal_s8_slave": {SHORT: (6, 15, 18), FILL_DEV: (21, 24, 65), FILL_HIST: (21, 24, 65),
                          FILL_POINTS: (21, 24, 33)},
        "deal_s8_slave_loans": {SHORT: (5, 6), L.STATS_TABLE: (0, 1, 33, 34), FILL_DEV: (65, 66),
                                FILL_HIST: (65, 66), FILL_POINTS: (33, 34)},
        "deal_s8_option_s": {}, "deal_s18_option_s": {}}
    # newcomer: (short row, rows in the three OWN_ROWS tables, statistics row), measured
    NEWCOMERS = {
        "deal_s8_slave": {139830: (18, (21, 21, 21), 21), 179091: (15, (24, 24, 24), 24),
                          160615: (6, (65, 65, 33), 33)},
        "deal_s8_slave_loans": {170711: (6, (65, 65, 33), 33), 182082: (5, (66, 66, 34), 34)}}

    def run_case(self, cid: str, with_template: bool = True):
        c = golden.case(cid)
        x, w = golden.load(c["live_before"]), golden.load(c["written"])
        pending, all_deals = slave_golden_deals(c, x)
        tpl = golden_template(x, c["template"]) if c["template"] and with_template else None
        out = slave_golden_out(c)
        notes = deals.slave_side(out, x, c["a"], c["b"], pending, all_deals, template=tpl)
        return c, x, w, pending, notes, out

    def check(self, cid: str):
        c, x, w, pending, notes, out = self.run_case(cid)
        a, b = c["a"], c["b"]
        self.assertEqual(blockmap.current_date(x), blockmap.current_date(w))
        self.assertEqual((blockmap.user_club_token(x), blockmap.user_club_token(w)), (b, b))
        self.assertEqual(notes, [gate.Finding("deal_received", gate.NOTE, (d.number, d.kind, d.player))
                                 for d in pending])
        self.assertEqual(budget(out) - budget(x), self.BUDGET[cid])
        self.assertEqual(budget(out), budget(w))
        self.assertEqual(user_rows_differing(out, w), self.ROWS_DIFFER[cid])
        e = bytearray(w)
        squad = dict((pid, slot) for slot, pid in clubs.squad(out, b))
        for pid, (short_row, own, stats_row) in self.NEWCOMERS.get(cid, {}).items():
            slot = squad[pid]
            key = struct.pack("<II", slot, pid)
            d = next(d for d in pending if d.player == pid)
            # (a) his short row: the row `short_place` gives, key + 1E then zeros (O-5, R48)
            self.assertEqual(rows_keyed(out, L.SHORT_TABLE, slot, pid), [short_row])
            row = slice(L.SHORT_TABLE + 0x18 * short_row, L.SHORT_TABLE + 0x18 * (short_row + 1))
            self.assertEqual(out[row], key + bytes([L.NEWCOMER_SHORT]) + bytes(0x0F))
            e[row] = out[row]
            # (b) his OWN_ROWS rows: key + his own rows (the tools wrote the template's there)
            for (start, _, _), body, k in zip(L.OWN_ROWS, (d.rows.dev, d.rows.hist, d.rows.points), own):
                stride = next(t[1] for t in L.USER_TABLES if t[0] == start)
                self.assertEqual(rows_keyed(out, start, slot, pid), [k], hex(start))
                self.assertNotEqual(w[start + stride * k:start + stride * (k + 1)], key + body)
                e[start + stride * k:start + stride * (k + 1)] = key + body
            # (c) his statistics row: key + zeros (R37); equal to written in deal_s8_slave only
            self.assertEqual(rows_keyed(out, L.STATS_TABLE, slot, pid), [stats_row])
            stats = slice(L.STATS_TABLE + 0x2C * stats_row, L.STATS_TABLE + 0x2C * (stats_row + 1))
            self.assertEqual(w[stats] == key + bytes(0x24), cid == "deal_s8_slave")
            e[stats] = key + bytes(0x24)
        if cid == "deal_s8_slave_loans":            # (d) the tools' Morucci row, not reproduced
            self.assertNotEqual(w[TOOLS_SPOT[0]:TOOLS_SPOT[1]], x[TOOLS_SPOT[0]:TOOLS_SPOT[1]])
            e[TOOLS_SPOT[0]:TOOLS_SPOT[1]] = x[TOOLS_SPOT[0]:TOOLS_SPOT[1]]
        if cid in TOOLS_LOAN_FLAG:                  # (e) the master's +0x11A as the product writes it
            p = L.player_off(TOOLS_LOAN_FLAG[cid])
            self.assertEqual((w[p + L.PLAYER_LOAN_FLAG], out[p + L.PLAYER_LOAN_FLAG]), (1, 0))
            e[p + L.PLAYER_LOAN_FLAG] = 0
        diffs = syncfake.diff_ranges(bytes(e), bytes(out))
        self.assertEqual(diffs, [], "%s: %s" % (cid, [(where(lo), hi - lo) for lo, hi in diffs[:12]]))

    @golden.needs("deal_s8_slave")
    def test_deal_s8_slave(self):
        self.check("deal_s8_slave")

    @golden.needs("deal_s8_slave_loans")
    def test_deal_s8_slave_loans(self):
        self.check("deal_s8_slave_loans")

    @golden.needs("deal_s8_option_s")
    def test_deal_s8_option_s(self):
        self.check("deal_s8_option_s")

    @golden.needs("deal_s18_option_s")
    def test_deal_s18_option_s(self):
        self.check("deal_s18_option_s")

    def test_the_manifest_template_on_slave_goldens(self):
        # R58: the product's template (template_of, squad position 0: 184018) is not the
        # tools' 131142; measured 03/12 (Task 13): no change in deal_s8_slave (their bodies
        # are equal where they are copied); 9 bytes of each newcomer's 0x1719B94 row (rows
        # 33 and 34) in deal_s8_slave_loans
        want = {"deal_s8_slave": [],
                "deal_s8_slave_loans": [(0x1747120, 0x1747123), (0x1747128, 0x174712C), (0x1747140, 0x1747141),
                                        (0x174714C, 0x174714D), (0x174871C, 0x174871F), (0x1748724, 0x1748728),
                                        (0x174873C, 0x174873D), (0x1748748, 0x1748749)]}
        for cid, ranges in want.items():
            with self.subTest(cid):
                if not golden.available(cid):
                    self.skipTest("golden case %s not available" % cid)
                c, x, _, pending, _, out = self.run_case(cid)
                moving = frozenset().union(*(deals._moving(d) for d in pending))
                self.assertEqual(usertables.template_of(x, c["b"], moving), (9808, 184018))
                self.assertEqual(golden_template(x, c["template"]), (9821, 131142))
                plain = self.run_case(cid, with_template=False)[-1]
                self.assertEqual(syncfake.diff_ranges(bytes(out), bytes(plain)), ranges)
                self.assertTrue(all(0x1719B94 <= lo and hi <= 0x1719B94 + 0x15FC * 40 for lo, hi in ranges))

    def test_post_check_measure(self):
        # R63 (1): the plain comparison (explained empty) between the master and the slave's
        # output passes on all four goldens, on slave_side's golden result and, for the two
        # whole-step cases, on the loop's block after slave_side (measured 03/12): so
        # `steps.slave_step` runs it as a post-check
        for cid in SLAVE_GOLDENS:
            with self.subTest(cid):
                if not golden.available(cid):
                    self.skipTest("golden case %s not available" % cid)
                c, x, _, pending, _, out = self.run_case(cid)
                m = bytes(as_product_master(cid, golden.load(c["master"])))
                self.assertEqual(b_plain_check(m, bytes(out), c["b"]), ([], False))
                if cid in ("deal_s8_slave", "deal_s8_slave_loans"):
                    r = transplant.loop_slave(m, x, c["a"], c["b"])
                    deals.slave_side(r.block, x, c["a"], c["b"], pending, pending)
                    self.assertEqual(b_plain_check(m, bytes(r.block), c["b"]), ([], False))
                    # without the deals the slave's own B differs from the master's
                    self.assertNotEqual(b_plain_check(m, x, c["b"]), ([], False))


# -- real data: the game's own moves (R47) ----------------------------------------------

class RealMoveEntriesTest(unittest.TestCase):
    """`club_entries` + `move_entries` against the game's own moves (spike dumps read in
    place): entries 0-2 byte-equal, 3-14 set-equal; byte-equality as measured."""

    def check(self, folder, pre_name, post_name, slot, club, read, byte_equal):
        spike = real_spike_dir()
        paths = [spike / folder / (n + ".bin.z") for n in (pre_name, post_name)] if spike else []
        if not paths or not all(p.is_file() for p in paths):
            self.skipTest("spike dumps not found (set %s)" % SPIKE_ENV)
        pre, post = (zlib.decompress(p.read_bytes()) for p in paths)
        pid = rec(pre, slot, L.PLAYER_ID)
        self.assertEqual(rec(post, slot, L.PLAYER_ID), pid)
        self.assertNotEqual(rec(pre, slot, L.PLAYER_CLUB_FIELD), club)
        self.assertEqual(rec(post, slot, L.PLAYER_CLUB_FIELD), club)
        entries = deals.club_entries(pre, club, {pid})
        self.assertEqual(entries, read)
        out = bytearray(pre)
        deals.move_entries(out, slot, entries)
        got, want = deals._entries(out, slot), deals._entries(post, slot)
        self.assertEqual(got[:3], want[:3])
        self.assertEqual(sorted(deals._club_part(got)), sorted(deals._club_part(want)))
        self.assertEqual(got == want, byte_equal)

    def test_entries_as_the_game_into_club_b(self):
        # De Schutter, Benevento: rule 52:0340 18:0280, the game 18:0280 52:0340
        self.check("dumps10", "N_S21_pre", "N_S_0124", 10399, B, ((0x52, 0x0340), (0x18, 0x0280)), False)

    def test_entries_as_the_game_into_club_a(self):
        roma = ((0x12, 0x0340), (0x18, 0x0280), (0x03, 0x02C0))
        for folder, pre, post, slot, read, equal in (
                ("dumps5", "A1_pre", "A1_post", 734, roma, True),              # Mina
                ("dumps5", "C1_pre", "C1_info", 733, roma, True),              # Zé Pedro
                ("dumps5", "E1_pre", "E1_post", 739, roma, True),              # Sugawara
                ("dumps18", "P2_pre", "P2_move", 10335,                         # Barry
                 ((0x12, 0x0340), (0x18, 0x0280), (0x02, 0x02C0)), False)):
            with self.subTest(pre):
                self.check(folder, pre, post, slot, A, read, equal)


# -- Task 14-1: the deal states and the pure helpers -----------------------------------

LOAN_END = D(2026, 12, 31)


def loan_worlds(owner: str, dm: D, ds: D | None = None, returned: str = ""):
    """(master, slave) of a running loan with option (`loaned_world(owner)`,
    `loaned_slave(owner)`) at `dm` / `ds`. `returned`: the worlds ("m", "s", "ms") where
    the player is back at his owner as the game's loan return leaves him (+0xFC the
    owner, +0x13C FF FF 00 00, +0x11A 0); his squad lists are left as they are."""
    master, slave = loaned_world(owner), loaned_slave(owner)
    syncfake.set_date(master, dm)
    syncfake.set_date(slave, ds or dm)
    slot, club = (A_SLOT, A) if owner == "a" else (B_SLOT, B)
    for name, blk in (("m", master), ("s", slave)):
        if name in returned:
            p = L.player_off(slot)
            struct.pack_into("<I", blk, p + L.PLAYER_CLUB_FIELD, club)
            blk[p + L.PLAYER_LOAN_END:p + L.PLAYER_LOAN_END + 4] = L.LOAN_END_NONE
            blk[p + L.PLAYER_LOAN_FLAG] = 0
    return bytes(master), bytes(slave)


def done_loan(kind=deals.LOAN_AB, **kw) -> Deal:
    return loan_with_option(kind, **kw)


class LoanStateTest(unittest.TestCase):
    def test_loan_state_running_ended_not_ended(self):
        after = D(2027, 1, 1)
        for owner, kind in (("a", deals.LOAN_AB), ("b", deals.LOAN_BA)):
            loan = done_loan(kind)
            with self.subTest(kind):
                # either world on or before the end: running, whatever the records show
                for dm, ds in ((LOAN_END, LOAN_END), (after, LOAN_END), (LOAN_END, after),
                               (D(2026, 11, 18), D(2026, 11, 18))):
                    self.assertEqual(deals.loan_state(*loan_worlds(owner, dm, ds, "ms"), loan),
                                     "running", (dm, ds))
                # both later: back at the owner in both blocks -> ended
                m, s = loan_worlds(owner, after, after, "ms")
                self.assertEqual(deals.loan_state(m, s, loan), "ended")
                # back in one world only -> not_ended
                for returned in ("m", "s", ""):
                    self.assertEqual(deals.loan_state(*loan_worlds(owner, after, after, returned), loan),
                                     "not_ended", returned)
                # each of the three fields alone keeps it not ended (in either world)
                slot, club = (A_SLOT, A) if owner == "a" else (B_SLOT, B)
                p = L.player_off(slot)
                borrower = B if owner == "a" else A
                for what in ("club", "loan_end", "flag"):
                    for world in (0, 1):
                        blocks = [bytearray(m), bytearray(s)]
                        blk = blocks[world]
                        if what == "club":
                            struct.pack_into("<I", blk, p + L.PLAYER_CLUB_FIELD, borrower)
                        elif what == "loan_end":
                            blk[p + L.PLAYER_LOAN_END:p + L.PLAYER_LOAN_END + 4] = date4(LOAN_END)
                        else:
                            blk[p + L.PLAYER_LOAN_FLAG] = 1
                        self.assertEqual(deals.loan_state(bytes(blocks[0]), bytes(blocks[1]), loan),
                                         "not_ended", (what, world))
                # found in neither squad list: not_ended
                gone = bytearray(m)
                syncfake.put_squad(gone, A, [])
                syncfake.put_squad(gone, B, [])
                self.assertEqual(deals.loan_state(bytes(gone), s, loan), "not_ended")
                # the slot of the list holds another player: not_ended
                other = bytearray(s)
                struct.pack_into("<I", other, p + L.PLAYER_ID, 999_999)
                self.assertEqual(deals.loan_state(m, bytes(other), loan), "not_ended")

    def test_loan_state_ended_by_bit_0(self):
        # F-12 (R120 S1): back at the owner, no loan end, +0x11A 2 / 4 / 6 is ended - not rare
        # (F-12 review S-1: a loan cut short leaves 2 / 4 / 6 in 1,402 of 1,481, and the owner
        # may list him after the return: Mannini 6 on 03/01, dumps18); bit 0 still set (1, 3)
        # is not. With `layout.LOAN_MARK_BIT0` False only 0 is ended, as before
        after = D(2027, 1, 1)
        for owner, kind in (("a", deals.LOAN_AB), ("b", deals.LOAN_BA)):
            m, s = loan_worlds(owner, after, after, "ms")
            p = L.player_off(A_SLOT if owner == "a" else B_SLOT)
            for flag in (1, 2, 3, 4, 6):
                for world in (0, 1):
                    for mark in (True, False):
                        blocks = [bytearray(m), bytearray(s)]
                        blocks[world][p + L.PLAYER_LOAN_FLAG] = flag
                        want = "ended" if mark and flag & 1 == 0 else "not_ended"
                        with self.subTest(kind=kind, flag=flag, world=world, bit0=mark), \
                                mock.patch.object(L, "LOAN_MARK_BIT0", mark):
                            self.assertEqual(deals.loan_state(bytes(blocks[0]), bytes(blocks[1]), done_loan(kind)),
                                             want)

    def test_loan_state_reads_the_owners_list_first(self):
        # the player listed by his owner (his slot there) and by the borrower at another
        # slot that shows the loan: the owner's entry decides
        m, s = loan_worlds("a", D(2027, 1, 1), D(2027, 1, 1), "ms")
        blocks = []
        for blk in (m, s):
            blk = bytearray(blk)
            syncfake.put_squad(blk, A, [(A_SLOT + i, A_PLAYER + i) for i in range(6)])
            syncfake.put_squad(blk, B, [(B_SLOT + i, B_PLAYER + i) for i in range(6)] + [(300, A_PLAYER)])
            syncfake.put_player(blk, 300, A_PLAYER, B)
            blocks.append(bytes(blk))
        self.assertEqual(deals.loan_state(*blocks, done_loan()), "ended")

    def test_loan_state_refuses_what_is_not_a_loan(self):
        m, s = loan_worlds("a", D(2027, 1, 1))
        for bad in (deal(deals.SALE_AB), deal(deals.SALE_AB, loan_end=LOAN_END),
                    option_of(done_loan(), loan_end=LOAN_END), done_loan(loan_end=None)):
            with self.subTest(bad.kind):
                with self.assertRaises(SyncError):
                    deals.loan_state(m, s, bad)
        m0, s0 = bytes(m), bytes(s)
        deals.loan_state(m, s, done_loan())
        self.assertEqual((m, s), (m0, s0))

    def spike(self, folder, *names):
        spike = real_spike_dir()
        paths = [spike / folder / (n + ".bin.z") for n in names] if spike else []
        if not paths or not all(p.is_file() for p in paths):
            self.skipTest("spike dumps not found (set %s)" % SPIKE_ENV)
        return [zlib.decompress(p.read_bytes()) for p in paths]

    def test_loan_state_on_real_data(self):
        mora = Deal(1, deals.LOAN_AB, D(2026, 11, 18), 170711, 20_000_000, months=6,
                    loan_end=LOAN_END, state="done")
        mannini = Deal(1, deals.LOAN_BA, D(2026, 8, 27), 166143, 20_000_000, months=6,
                       loan_end=LOAN_END, state="done")
        for folder, names, loan, want in (
                ("dumps8", ("L_M_0103", "L_S_0103"), mora, "ended"),
                ("dumps18", ("0208_20270101_s", "0168_20270101_s"), mannini, "ended"),
                ("dumps18", ("0206_20261231_s", "0166_20261231_s"), mannini, "running")):
            with self.subTest(names):
                master, slave = self.spike(folder, *names)
                self.assertEqual(deals.loan_state(master, slave, loan), want)


def states(*pairs, kind=deals.SALE_AB) -> tuple[Deal, ...]:
    """Deals numbered from 1, one per (state, extra fields) pair."""
    return tuple(deal(kind, number=i + 1, state=s, **kw) for i, (s, kw) in enumerate(pairs))


class DealStatesTest(unittest.TestCase):
    def test_busy_counts_only_new_and_master_written(self):
        for state, want in (("new", True), ("master_written", True), ("done", False),
                            ("ended", False), ("exercised", False)):
            with self.subTest(state):
                self.assertEqual(deals.busy((deal(deals.SALE_AB, state="done", number=9),
                                             deal(deals.SALE_AB, state=state))), want)
        self.assertFalse(deals.busy(()))

    def test_with_master_written_moves_the_lowest_new(self):
        all_deals = (deal(deals.SALE_AB, number=3, state="new"), deal(deals.SALE_BA, number=1, state="done"),
                     deal(deals.SWAP, number=2, state="new"))
        before = copy.deepcopy(all_deals)
        got = deals.with_master_written(all_deals, 17, "ab" * 32)
        self.assertEqual(all_deals, before)
        self.assertEqual(got, (all_deals[0], all_deals[1],
                               dataclasses.replace(all_deals[2], state="master_written",
                                                   master_version=17, master_digest="ab" * 32)))
        # the hand-over: no version, no digest
        got = deals.with_master_written(all_deals, None)
        self.assertEqual((got[2].state, got[2].master_version, got[2].master_digest),
                         ("master_written", None, None))
        for none_new in ((), (deal(deals.SALE_AB, state="master_written"),), (deal(deals.SALE_AB, state="done"),)):
            with self.subTest(none_new):
                with self.assertRaises(SyncError):
                    deals.with_master_written(none_new, 5)

    def test_with_delivered_moves_every_master_written_and_exercises_the_loan(self):
        loan = done_loan(number=1)
        opt = option_of(loan, number=2, state="master_written", master_version=8)
        sale = deal(deals.SALE_BA, number=3, state="master_written", master_version=8)
        new = deal(deals.SALE_AB, number=4, state="new")
        other = done_loan(deals.LOAN_BA, number=5, player=B_PLAYER)
        all_deals = (loan, opt, sale, new, other)
        got = deals.with_delivered(all_deals, 9)
        self.assertEqual(got, (dataclasses.replace(loan, state="exercised"),
                               dataclasses.replace(opt, state="done", slave_version=9),
                               dataclasses.replace(sale, state="done", slave_version=9), new, other))
        self.assertEqual(all_deals, (loan, opt, sale, new, other))
        # nothing written: nothing moves
        self.assertEqual(deals.with_delivered((loan, new), 9), (loan, new))
        # an option already done (its loan exercised) is not delivered again: a later
        # delivery leaves both as they are
        old_loan = dataclasses.replace(loan, state="exercised")
        old_opt = dataclasses.replace(opt, state="done", slave_version=4)
        got = deals.with_delivered((old_loan, old_opt, sale), 11)
        self.assertEqual(got, (old_loan, old_opt, dataclasses.replace(sale, state="done", slave_version=11)))
        # an option whose loan cannot be found, or is not done: never guessed
        for bad in ((opt,), (dataclasses.replace(loan, state="new"), opt)):
            with self.subTest(bad=bad):
                with self.assertRaises(SyncError):
                    deals.with_delivered(bad, 9)

    def test_with_ended_from_loan_state(self):
        m, s = loan_worlds("a", D(2027, 1, 1), D(2027, 1, 1), "ms")
        loan = done_loan(number=1)
        sale = deal(deals.SALE_AB, number=2, state="done")
        running = done_loan(number=3, loan_end=D(2027, 6, 30))
        broken = done_loan(number=4, loan_end=None)
        newloan = done_loan(number=5, state="new")
        got = deals.with_ended((loan, sale, running, broken, newloan), m, s)
        self.assertEqual(got, (dataclasses.replace(loan, state="ended"), sale, running, broken, newloan))
        m2, s2 = loan_worlds("a", D(2027, 1, 1), D(2027, 1, 1), "m")       # not ended in the slave
        self.assertEqual(deals.with_ended((loan,), m2, s2), (loan,))

    def test_option_due_window_of_30_days(self):
        today = D(2026, 12, 1)
        cases = (done_loan(number=1, loan_end=today + datetime.timedelta(days=29)),
                 done_loan(number=2, loan_end=today + datetime.timedelta(days=30)),
                 done_loan(number=3, loan_end=today + datetime.timedelta(days=31)),
                 done_loan(number=4, loan_end=today, option_fee=None),
                 done_loan(number=5, loan_end=today, state="exercised"),
                 done_loan(number=6, loan_end=today - datetime.timedelta(days=1)),
                 done_loan(deals.LOAN_BA, number=7, player=B_PLAYER, loan_end=today),
                 done_loan(number=8, loan_end=today, state="master_written"),
                 deal(deals.SALE_AB, number=9, state="done"))
        self.assertEqual(deals.option_due(tuple(reversed(cases)), today),
                         [(1, A_PLAYER, cases[0].loan_end), (2, A_PLAYER, cases[1].loan_end),
                          (7, B_PLAYER, today)])
        self.assertEqual(deals.option_due((), today), [])
        # R71 (3): a loan whose option deal is recorded (any state) is not due any more
        for state in ("new", "master_written", "done"):
            with self.subTest(option=state):
                opt = option_of(cases[0], number=10, state=state)
                self.assertEqual(deals.option_due((cases[0], cases[1], opt), today),
                                 [(2, A_PLAYER, cases[1].loan_end)])

    def test_on_loan_is_master_sides_rule(self):
        master = loaned_world("a")                     # A's player at B, on loan
        self.assertTrue(deals.on_loan(bytes(master), B, A_PLAYER))
        self.assertFalse(deals.on_loan(bytes(master), B, B_PLAYER))
        for loan_end, flag, want in ((L.LOAN_END_NONE, 0, False), (L.LOAN_END_NONE, 1, True),
                                     (date4(LOAN_END), 0, True)):
            blk = bytearray(master)
            p = L.player_off(A_SLOT)
            blk[p + L.PLAYER_LOAN_END:p + L.PLAYER_LOAN_END + 4] = loan_end
            blk[p + L.PLAYER_LOAN_FLAG] = flag
            with self.subTest(flag=flag, loan_end=loan_end):
                self.assertEqual(deals.on_loan(bytes(blk), B, A_PLAYER), want)
                self.assertEqual(deals.on_loan(bytes(blk), B, A_PLAYER),
                                 deals._on_loan(bytes(blk), A_SLOT))
        # F-12 (R120 S1): the loan mark is bit 0 of +0x11A (3, 5, 7: on loan and listed by
        # the AI); with `layout.LOAN_MARK_BIT0` False only 1 marks it, as before
        for flag in (2, 3, 4, 5, 6, 7):
            for mark in (True, False):
                blk = bytearray(master)
                p = L.player_off(A_SLOT)
                blk[p + L.PLAYER_LOAN_END:p + L.PLAYER_LOAN_END + 4] = L.LOAN_END_NONE
                blk[p + L.PLAYER_LOAN_FLAG] = flag
                with self.subTest(flag=flag, bit0=mark), mock.patch.object(L, "LOAN_MARK_BIT0", mark):
                    self.assertEqual(deals.on_loan(bytes(blk), B, A_PLAYER), mark and flag & 1 == 1)
                    blk[p + L.PLAYER_LOAN_END:p + L.PLAYER_LOAN_END + 4] = date4(LOAN_END)
                    self.assertTrue(deals.on_loan(bytes(blk), B, A_PLAYER))     # the end alone
        # not in the club's list, or his record at another club: never guessed
        for club, player in ((A, A_PLAYER), (B, 424242)):
            with self.subTest(club=club, player=player):
                with self.assertRaises(SyncError):
                    deals.on_loan(bytes(master), club, player)


class NewcomerDetailsTest(unittest.TestCase):
    def details_cases(self):
        """(label, master, slave, deal): every shape newcomer_refusals knows."""
        out = []
        for kind in (deals.SALE_AB, deals.SALE_BA, deals.SWAP, deals.LOAN_AB, deals.LOAN_BA):
            m, s = pair_at(SUMMER)
            out.append((kind + " free", m, s, deal(kind)))
            for target in ("master", "slave"):
                for what in ("fill", "rows", "both"):
                    mm, ss = bytearray(m), bytearray(s)
                    blk = mm if target == "master" else ss
                    if what in ("fill", "both"):
                        fill_table(blk)
                    if what in ("rows", "both"):
                        newcomer = (B_SLOT, B_PLAYER) if target == "master" else (A_SLOT, A_PLAYER)
                        keep_status_row(blk, *newcomer)
                    out.append(("%s %s %s" % (kind, target, what), bytes(mm), bytes(ss), deal(kind)))
        loan = done_loan()
        out.append(("option", *pair_at(SUMMER), option_of(loan)))
        return out

    def test_newcomer_details_agree_with_newcomer_refusals(self):
        seen = set()
        for label, m, s, d in self.details_cases():
            with self.subTest(label):
                loan = done_loan() if d.kind == deals.OPTION else None
                codes = [c for c, _club, _data in deals.newcomer_details(m, s, A, B, d, loan)]
                want = deals.newcomer_refusals(m, s, A, B, d, loan)
                self.assertEqual(list(dict.fromkeys(codes)), want)
                seen.add(tuple(want))
        self.assertEqual(seen, {(), ("table_full",), ("newcomer_has_rows",),
                                ("table_full", "newcomer_has_rows")})

    def test_newcomer_details_full_unknown_and_table(self):
        m, s = pair_at(SUMMER)
        # a fill table full in the slave: case "table", that table, club B
        ss = bytearray(s)
        fill_table(ss)
        self.assertEqual(deals.newcomer_details(m, bytes(ss), A, B, deal(deals.SALE_AB)),
                         [("table_full", B, ("table", POINTS_TABLE))])
        # two such tables full: the first in table order is named
        fill_table(ss, L.STATS_TABLE)
        self.assertLess(L.STATS_TABLE, POINTS_TABLE)
        self.assertEqual(deals.newcomer_details(m, bytes(ss), A, B, deal(deals.SALE_AB)),
                         [("table_full", B, ("table", L.STATS_TABLE))])
        ss = bytearray(s)
        fill_table(ss)
        # the short table: every row an own player -> "full"; a row of no player -> "unknown"
        short = next(t for t in L.USER_TABLES if t[3] == "short")
        for case in ("full", "unknown"):
            mm = bytearray(m)
            start, stride, n, _ = short
            for k in range(n):
                if case == "full":
                    slot = 400 + k
                    syncfake.put_player(mm, slot, 90_000 + k, A)
                    struct.pack_into("<II", mm, start + stride * k, slot, 90_000 + k)
                else:
                    struct.pack_into("<II", mm, start + stride * k, 5 + k, 0)
            with self.subTest(case):
                self.assertEqual(usertables.short_place(bytes(mm), A)[0], case)
                self.assertEqual(deals.newcomer_details(bytes(mm), s, A, B, deal(deals.SALE_BA)),
                                 [("table_full", A, (case, L.SHORT_TABLE))])
        # rows kept: the newcomer named, with his receiving club
        ss = bytearray(s)
        keep_status_row(ss, A_SLOT, A_PLAYER)
        self.assertEqual(deals.newcomer_details(m, bytes(ss), A, B, deal(deals.SALE_AB)),
                         [("newcomer_has_rows", B, (A_PLAYER,))])
        # a swap with both worlds full: one line per club, table_full first, then the rows
        mm, ss = bytearray(m), bytearray(s)
        fill_table(mm)
        fill_table(ss)
        keep_status_row(mm, B_SLOT, B_PLAYER)
        self.assertEqual(deals.newcomer_details(bytes(mm), bytes(ss), A, B, deal(deals.SWAP)),
                         [("table_full", B, ("table", POINTS_TABLE)),
                          ("table_full", A, ("table", POINTS_TABLE)),
                          ("newcomer_has_rows", A, (B_PLAYER,))])
        self.assertEqual((bytes(mm), bytes(ss)), (bytes(mm), bytes(ss)))
        # an option moves nobody
        self.assertEqual(deals.newcomer_details(m, s, A, B, option_of(done_loan()), done_loan()), [])


if __name__ == "__main__":
    unittest.main()
