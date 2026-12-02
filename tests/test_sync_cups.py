"""Cup records with one empty side the game would process (cups.holes)."""
import datetime
import struct
import unittest
import zlib

from dualml.sync import cups, layout, matches, turns
from tests import syncfake
from tests import test_sync_turns as real

D = datetime.date
CUP = 0x18
F1, F2, F3, F4 = 0x00100011, 0x00100012, 0x00100013, 0x00100014
FIRST = 6000                          # feeders #6000, #6001; the record they feed #6002
HOLE = FIRST + 2
ROUND = 47                            # round of the feeders; the fed record is in ROUND + 1
FEED_DAY, DAY, SECOND_DAY = D(2027, 1, 1), D(2027, 1, 10), D(2027, 1, 17)


def set_position(block, md, index, position, round):
    """Slot field (position << 6 | round) of the array record at `index` of matchday `md`."""
    struct.pack_into("<H", block, layout.record_off(md, index) + layout.RECORD_SLOT,
                     (position << layout.RECORD_POSITION_SHIFT) | round)


def bracket(block, md=None, played=(True, True), feeders=True, home=layout.NO_TOKEN,
            detail_away=F3, comp=CUP, feed_day=FEED_DAY, day=DAY, seeded=False):
    """Round ROUND at `md`: #6000 F1 - F2 and #6001 F3 - F4 on `feed_day`, at slot
    positions 4 and 5 (array indexes 0 and 1); `played` per feeder (F1 and F3 win).
    Round ROUND + 1 in the next matchday slot: #6002 `home` - F3 on `day`, slot
    position 2 (array index 0), fed by positions 4 and 5. `feeders` False leaves round
    ROUND out. `detail_away`: the away side of #6002's detail record. `seeded`: round
    ROUND holds only #6000 (position 4, the one feeder of #6002's empty side), played
    as `played[0]`."""
    md = layout.MATCHDAY_OFF if md is None else md
    if feeders:
        ties = ((FIRST, F1, F2),) if seeded else ((FIRST, F1, F2), (FIRST + 1, F3, F4))
        syncfake.put_matchday(block, md, comp, ROUND, list(ties))
        for index, (number, h, a) in enumerate(ties):
            set_position(block, md, index, 4 + index, ROUND)
            syncfake.put_detail(block, number, comp, ROUND, feed_day, h, a,
                                played=played[index], goals=(2, 0))
    nxt = md + layout.MATCHDAY_STRIDE
    syncfake.put_matchday(block, nxt, comp, ROUND + 1, [(HOLE, home, F3)])
    set_position(block, nxt, 0, 2, ROUND + 1)
    syncfake.put_detail(block, HOLE, comp, ROUND + 1, day, home, detail_away)


def world(today=D(2027, 1, 3), **kw):
    block = syncfake.blank_block()
    syncfake.set_date(block, today)
    bracket(block, **kw)
    return bytes(block)


class HolesTest(unittest.TestCase):
    def test_holes_finds_an_unplaced_side_with_played_feeders(self):
        block = world()
        self.assertEqual(cups.holes(block, DAY), [cups.Hole(HOLE, CUP, DAY, "home")])
        # the array complete, the detail record's away side empty
        block = world(home=F1, detail_away=layout.NO_TOKEN)
        self.assertEqual(cups.holes(block, DAY), [cups.Hole(HOLE, CUP, DAY, "away")])
        # both sides placed: no hole
        self.assertEqual(cups.holes(world(home=F1), DAY), [])

    def test_holes_ignores_a_future_draw(self):
        self.assertEqual(cups.holes(world(played=(True, False)), DAY), [])

    def test_holes_ignores_a_side_the_game_places_tomorrow(self):
        self.assertEqual(cups.holes(world(today=FEED_DAY), DAY), [])     # feeders played today

    def test_holes_ignores_records_after_until(self):
        self.assertEqual(cups.holes(world(), DAY - datetime.timedelta(days=1)), [])

    def test_holes_without_feeders_is_a_hole(self):
        self.assertEqual(cups.holes(world(feeders=False), DAY), [cups.Hole(HOLE, CUP, DAY, "home")])
        # neither feeder position exists (record 2 is fed by 4 and 5), the ties unplayed
        block = bytearray(world(played=(False, False)))
        set_position(block, layout.MATCHDAY_OFF, 0, 8, ROUND)
        set_position(block, layout.MATCHDAY_OFF, 1, 9, ROUND)
        self.assertEqual(cups.holes(bytes(block), DAY), [cups.Hole(HOLE, CUP, DAY, "home")])

    def test_seeded_round_waits_for_its_single_feeder(self):
        self.assertEqual(cups.holes(world(seeded=True, played=(False,)), DAY), [])

    def test_seeded_round_with_its_feeder_played_is_a_hole(self):
        self.assertEqual(cups.holes(world(seeded=True, played=(True,)), DAY),
                         [cups.Hole(HOLE, CUP, DAY, "home")])
        self.assertEqual(cups.holes(world(today=FEED_DAY, seeded=True, played=(True,)), DAY), [])

    def test_outside_feeder_played_today_is_a_hole(self):
        # F1's tie #6000 was written from outside on the block's date: never placed by the game
        block = world(today=FEED_DAY, seeded=True, played=(True,))
        self.assertEqual(cups.holes(block, DAY, outside_club=F1), [cups.Hole(HOLE, CUP, DAY, "home")])
        self.assertEqual(cups.holes(block, DAY), [])

    def test_outside_feeder_played_after_today_is_a_hole(self):
        block = world(today=FEED_DAY - datetime.timedelta(days=2), seeded=True, played=(True,))
        self.assertEqual(cups.holes(block, DAY, outside_club=F2), [cups.Hole(HOLE, CUP, DAY, "home")])
        self.assertEqual(cups.holes(block, DAY), [])

    def test_outside_club_does_not_touch_other_feeders(self):
        other = 0x0422013B                                        # on no feeder
        self.assertEqual(cups.holes(world(today=FEED_DAY), DAY, outside_club=other), [])
        # one feeder written from outside, the other played today by the game: it waits
        self.assertEqual(cups.holes(world(today=FEED_DAY), DAY, outside_club=F1), [])
        # an outside club on an unplayed feeder: still a future draw
        self.assertEqual(cups.holes(world(seeded=True, played=(False,)), DAY, outside_club=F1), [])

    def second_leg(self, first_home=layout.NO_TOKEN, second=(F3, layout.NO_TOKEN), **kw):
        """`world` plus #6003, the second leg of #6002 (a detail record only, flags 0x10,
        on SECOND_DAY, same round), sides `second`; #6002's home is `first_home`."""
        block = bytearray(world(home=first_home, **kw))
        syncfake.put_detail(block, HOLE + 1, CUP, ROUND + 1, SECOND_DAY, *second)
        syncfake.set_detail_flags(block, HOLE + 1, 0x10)
        return bytes(block)

    def test_second_leg_takes_the_feeders_of_its_first_leg(self):
        leg = cups.Hole(HOLE + 1, CUP, SECOND_DAY, "away")
        self.assertEqual(cups.holes(self.second_leg(), SECOND_DAY),
                         [cups.Hole(HOLE, CUP, DAY, "home"), leg])
        self.assertEqual(cups.holes(self.second_leg(played=(True, False)), SECOND_DAY), [])
        # the first leg placed, the second leg's side still empty
        self.assertEqual(cups.holes(self.second_leg(first_home=F1), SECOND_DAY), [leg])
        self.assertEqual(cups.holes(self.second_leg(first_home=F1, today=FEED_DAY), SECOND_DAY), [])

    def test_second_leg_without_a_first_leg_is_a_hole(self):
        # its filled club F4 is on no first leg's opposite side
        block = self.second_leg(second=(F4, layout.NO_TOKEN), played=(True, False))
        self.assertEqual(cups.holes(block, SECOND_DAY), [cups.Hole(HOLE + 1, CUP, SECOND_DAY, "away")])
        # F3 on the same side as in the first leg: not its second leg either
        block = self.second_leg(second=(layout.NO_TOKEN, F3), played=(True, False))
        self.assertEqual(cups.holes(block, SECOND_DAY), [cups.Hole(HOLE + 1, CUP, SECOND_DAY, "home")])

    def test_holes_are_in_date_and_number_order(self):
        block = syncfake.blank_block()
        syncfake.set_date(block, D(2027, 1, 3))
        bracket(block)
        later = layout.MATCHDAY_OFF + 2 * layout.MATCHDAY_STRIDE
        syncfake.put_matchday(block, later, 0x19, 3, [(5000, layout.NO_TOKEN, F2)])
        syncfake.put_detail(block, 5000, 0x19, 3, D(2027, 1, 9), layout.NO_TOKEN, F2)
        self.assertEqual(cups.holes(bytes(block), DAY),
                         [cups.Hole(5000, 0x19, D(2027, 1, 9), "home"), cups.Hole(HOLE, CUP, DAY, "home")])

    def test_slot_position_is_read_from_the_record(self):
        block = world()
        rounds = {md.round: [(f.number, f.position, f.slot_position) for f in md.fixtures]
                  for md in matches.league_matchdays(block, CUP)}
        self.assertEqual(rounds, {ROUND: [(FIRST, 0, 4), (FIRST + 1, 1, 5)], ROUND + 1: [(HOLE, 0, 2)]})


def load_spike(name):
    spike = real.real_spike_dir()
    if spike is None:
        raise unittest.SkipTest("spike folder not found (set %s)" % real.SPIKE_ENV)
    with open(spike / "dumps12" / (name + ".bin.z"), "rb") as f:
        return zlib.decompress(f.read())


class RealHolesTest(unittest.TestCase):
    """Stage 12 sec 3.1: Coppa Italia #5497 of 10/01/2027 with its home side empty in
    both worlds, then filled (`pxcup.py fill 5497 home`). Spike dumps, read only."""

    def test_the_stage_12_hole_and_its_fill(self):
        for world_name in ("C2_cupfill_s", "C3_cupfill_m"):
            with self.subTest(world=world_name):
                self.assertEqual(cups.holes(load_spike(world_name + "_pre"), D(2027, 1, 10)),
                                 [cups.Hole(5497, 0x18, D(2027, 1, 10), "home")])
                self.assertEqual(cups.holes(load_spike(world_name + "_written"), D(2027, 1, 10)), [])

    def test_the_june_play_off_waits_for_its_feeders(self):
        # BKT promotion play-off 0x55 (master, 13/06/2027): round 46 at positions 1, 2 (seeded
        # round 52), second legs #10386 / #10388 with no array record; the game passed
        # 15/06 and 18/06 without closing
        for name in ("m17_0630w_20270613_2", "0447_20270613_t"):
            with self.subTest(block=name):
                block = load_spike(name)
                self.assertEqual(cups.holes(block, turns.next_stop(block)), [])


if __name__ == "__main__":
    unittest.main()
