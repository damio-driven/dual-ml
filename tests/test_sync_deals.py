"""Task 10: the deal model, its functions, and the preconditions of a deal between
the two user clubs (`dualml.sync.deals`)."""
import dataclasses
import datetime
import struct
import unittest
import zlib
from unittest import mock

from dualml import blockmap
from dualml.sync import SyncError, deals, layout as L, overlay, proven, usertables
from dualml.sync.deals import Deal
from tests import golden, syncfake
from tests.test_sync_turns import SPIKE_ENV, real_spike_dir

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
            "master_version", "slave_version"])
        d = Deal(1, deals.SALE_AB, SUMMER, 7, 100)
        self.assertEqual((d.state, d.master_version, d.slave_version, d.rows), ("new", None, None, None))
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
        # a short table of 40 rows of unknown kind (keys that are no player) is full too
        alien = bytearray(self.slave)
        for k in range(40):
            alien[L.SHORT_TABLE + 0x18 * k:L.SHORT_TABLE + 0x18 * k + 8] = bytes.fromhex("e6fc4bed00009eb8")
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


if __name__ == "__main__":
    unittest.main()
