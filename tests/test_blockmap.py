import datetime, os, unittest
from dualml import blockmap as bm

DUMPS = os.path.join(os.path.dirname(__file__), "..", "dumps")
def load(name):
    with open(os.path.join(DUMPS, name), "rb") as f:
        return f.read()

ROMA, FROS = 0x001F4023, 0x04228019

class BlockmapTest(unittest.TestCase):
    def test_live_pointer_range_is_inside_the_block(self):
        self.assertEqual((bm.LIVE_POINTER_OFF, bm.LIVE_POINTER_LEN), (0x1877070, 8))
        self.assertGreaterEqual(bm.LIVE_POINTER_OFF, 0)
        self.assertLessEqual(bm.LIVE_POINTER_OFF + bm.LIVE_POINTER_LEN, bm.SIZE)

    @classmethod
    def setUpClass(cls):
        cls.roma = load("roma_start.bin")
        cls.fros = load("fros_start.bin")

    def test_size(self):
        self.assertEqual(len(self.roma), bm.SIZE)

    def test_head_recognised(self):
        self.assertTrue(bm.looks_like_block_head(self.roma[:bm.HEAD_LEN]))
        self.assertFalse(bm.looks_like_block_head(bytes(bm.HEAD_LEN)))
        self.assertFalse(bm.looks_like_block_head(b"\xff" * bm.HEAD_LEN))
        self.assertFalse(bm.looks_like_block_head(b"short"))

    def test_date(self):
        self.assertEqual(bm.current_date(self.roma), datetime.date(2026, 8, 1))
        self.assertEqual(bm.current_date(load("adv_after.bin")), datetime.date(2026, 8, 4))
        self.assertEqual(bm.current_date(load("fros_after_md1.bin")), datetime.date(2026, 8, 29))
        self.assertIsNone(bm.current_date(bytes(bm.SIZE)))

    def test_user_club(self):
        self.assertEqual(bm.user_club_token(self.roma), ROMA)
        self.assertEqual(bm.user_club_token(self.fros), FROS)

    def test_clubs(self):
        c = bm.clubs(self.roma)
        self.assertEqual(len(c), 731)
        self.assertEqual(c[ROMA], bm.Club(ROMA, 125, 35, "AS Roma"))
        self.assertEqual(c[FROS].name, "Frosinone Calcio")
        self.assertEqual(c[FROS].team_id, 4234)

    def test_players(self):
        p = bm.players(self.roma)
        self.assertEqual(len(p), 26475)
        self.assertEqual((p[0].player_id, p[0].name), (101520, "David Raya"))
        dybala = p[1195]
        self.assertEqual((dybala.player_id, dybala.name, dybala.club_token), (47179, "Paulo Dybala", ROMA))
        self.assertEqual(dybala.contract_end, datetime.date(2030, 8, 31))
        self.assertEqual(dybala.joined, datetime.date(2026, 7, 1))

    def test_roster(self):
        self.assertEqual(len(bm.roster(self.roma, ROMA)), 33)
        fr = bm.roster(self.roma, FROS)
        self.assertEqual(len(fr), 31)
        self.assertIn("Aleksa Terzić", [x.name for x in fr])

    def test_consistency(self):
        self.assertTrue(bm.is_consistent(self.roma))
        broken = bytearray(self.roma)
        broken[0x1642A3C:0x1642A40] = b"\x99\x99\x99\x09"
        self.assertFalse(bm.is_consistent(bytes(broken)))
        self.assertFalse(bm.is_consistent(bytes(bm.SIZE)))

    def test_blank_club_table_is_empty(self):
        self.assertEqual(bm.clubs(bytes(bm.SIZE)), {})

    def test_blank_club_table_with_token_zero_is_not_consistent(self):
        blank = bytearray(bm.SIZE)
        blank[:bm.HEAD_LEN] = self.roma[:bm.HEAD_LEN]
        blank[0x1642A34:0x1642A38] = self.roma[0x1642A34:0x1642A38]
        self.assertTrue(bm.looks_like_block_head(bytes(blank[:bm.HEAD_LEN])))
        self.assertIsNotNone(bm.current_date(bytes(blank)))
        self.assertEqual(bm.user_club_token(bytes(blank)), 0)
        self.assertFalse(bm.is_consistent(bytes(blank)))

    def test_is_unloaded(self):
        template = bytearray(self.roma)
        template[bm._USER_CLUB_OFF:bm._USER_CLUB_OFF + 4] = b"\xff\xff\xff\xff"
        self.assertTrue(bm.is_unloaded(bytes(template)))
        self.assertFalse(bm.is_unloaded(self.roma))
        self.assertFalse(bm.is_unloaded(b"short"))
        self.assertFalse(bm.is_unloaded(bytes(template[:bm.SIZE - 1])))
        template[bm._USER_CLUB_OFF:bm._USER_CLUB_OFF + 4] = bytes(4)
        self.assertFalse(bm.is_unloaded(bytes(template)))

    def test_bad_head_with_ffff_token_is_not_unloaded(self):
        block = bytearray(self.roma)
        block[:bm.HEAD_LEN] = bytes(bm.HEAD_LEN)
        block[bm._USER_CLUB_OFF:bm._USER_CLUB_OFF + 4] = b"\xff\xff\xff\xff"
        self.assertFalse(bm.looks_like_block_head(bytes(block[:bm.HEAD_LEN])))
        self.assertFalse(bm.is_unloaded(bytes(block)))


if __name__ == "__main__":
    unittest.main()
