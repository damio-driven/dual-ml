"""Structure of the sync package: module borders and layout names."""
import ast
import pathlib
import re
import unittest

from dualml import blockmap
from dualml.sync import layout as L

SYNC = pathlib.Path(__file__).resolve().parent.parent / "dualml" / "sync"
# `blockmap.py` may not be edited by this plan, so its private date reader stays in use.
ALLOWED_PRIVATE = {("blockmap", "_date_at")}


def private_uses(source: str) -> list[tuple[str, str]]:
    """(module, name) of every private name imported from, or read on, another module."""
    tree = ast.parse(source)
    modules = set()
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name.startswith("_"):
                    found.append((node.module or "", alias.name))
                else:
                    modules.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                modules.add((alias.asname or alias.name).split(".")[0])
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                and node.value.id in modules and node.attr.startswith("_") \
                and not node.attr.startswith("__"):
            found.append((node.value.id, node.attr))
    return found


class ModuleBorderTest(unittest.TestCase):
    def test_no_private_name_crosses_a_module_border(self):
        for path in sorted(SYNC.glob("*.py")):
            with self.subTest(path.name):
                uses = set(private_uses(path.read_text(encoding="utf-8"))) - ALLOWED_PRIVATE
                self.assertEqual(uses, set())

    def test_the_check_sees_a_private_import(self):
        self.assertEqual(private_uses("from dualml.sync.transplant import _pairings\n"),
                         [("dualml.sync.transplant", "_pairings")])
        self.assertEqual(private_uses("from dualml import blockmap\nblockmap._date_at(b, 0)\n"),
                         [("blockmap", "_date_at")])


class LayoutTest(unittest.TestCase):
    def test_values_repeated_from_blockmap_are_equal(self):
        self.assertEqual(L.POINTER, (blockmap.LIVE_POINTER_OFF,
                                     blockmap.LIVE_POINTER_OFF + blockmap.LIVE_POINTER_LEN))
        self.assertEqual(L.DATE_OFF, blockmap._DATE_OFF)
        self.assertEqual(L.USER_CLUB_OFF, blockmap._USER_CLUB_OFF)
        self.assertEqual((L.PLAYERS_OFF, L.PLAYER_STRIDE, L.PLAYER_CLUB_FIELD),
                         (blockmap._PLAYERS_OFF, blockmap._PLAYER_STRIDE, blockmap._PLAYER_CLUB_OFF))
        self.assertEqual((L.CLUBS_OFF, L.CLUB_STRIDE, L.CLUB_NAME_FIELD),
                         (blockmap._CLUBS_OFF, blockmap._CLUB_STRIDE, blockmap._CLUB_NAME_OFF))

    def test_every_layout_name_is_used(self):
        texts = [p.read_text(encoding="utf-8") for p in SYNC.glob("*.py")]
        texts += [p.read_text(encoding="utf-8")
                  for p in pathlib.Path(__file__).resolve().parent.glob("*.py")
                  if p.name != pathlib.Path(__file__).name]
        names = [n for n in vars(L) if n.isupper()]
        self.assertGreater(len(names), 50)
        for name in names:
            with self.subTest(name):
                uses = sum(len(re.findall(r"\b%s\b" % name, t)) for t in texts)
                self.assertGreaterEqual(uses, 2)    # its definition and one use


if __name__ == "__main__":
    unittest.main()
