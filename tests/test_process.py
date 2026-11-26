import os, subprocess, sys, unittest
from dualml import blockmap as bm, process

HERE = os.path.dirname(__file__)
DUMP = os.path.join(HERE, "..", "dumps", "roma_start.bin")

def start(*args):
    p = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_game.py"), *args],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline().strip() == "READY"
    return p

def stop(p):
    p.stdin.close(); p.wait(timeout=10); p.stdout.close()

class ProcessTest(unittest.TestCase):
    def test_find_pid_missing(self):
        self.assertIsNone(process.find_pid("no_such_game_123.exe"))

    def test_read_only_access(self):
        p = start("--empty")
        try:
            with process.GameProcess(p.pid) as g:
                self.assertEqual(g.access_mask, 0x0410)
        finally:
            stop(p)

    def test_block_found_and_read(self):
        p = start(DUMP)
        try:
            with process.GameProcess(p.pid) as g:
                base = g.find_block()
                self.assertIsNotNone(base)
                block = g.read_block(base)
                self.assertEqual(len(block), bm.SIZE)
                self.assertEqual(bm.user_club_token(block), 0x001F4023)
        finally:
            stop(p)

    def test_no_block(self):
        p = start("--empty")
        try:
            with process.GameProcess(p.pid) as g:
                self.assertIsNone(g.find_block())
        finally:
            stop(p)

    def test_two_blocks_is_ambiguous(self):
        p = start(DUMP, "--two")
        try:
            with process.GameProcess(p.pid) as g:
                self.assertIsNone(g.find_block())
        finally:
            stop(p)

    def test_find_blocks_lists_every_candidate(self):
        p = start(DUMP, "--two")
        try:
            with process.GameProcess(p.pid) as g:
                bases = g.find_blocks()
                self.assertEqual(len(bases), 2)
                self.assertEqual(bases, sorted(bases))
                self.assertIsNone(g.find_block())
        finally:
            stop(p)

    def test_process_exit(self):
        p = start(DUMP)
        g = process.GameProcess(p.pid)
        base = g.find_block()
        stop(p)
        self.assertFalse(g.alive())
        self.assertIsNone(g.read(base, 16))
        self.assertIsNone(g.find_block())
        g.close()

    def test_bad_pid(self):
        with self.assertRaises(process.ProcessGone):
            process.GameProcess(0x7FFFFFF0)
