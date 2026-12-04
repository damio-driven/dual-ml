import unittest
import uuid
from unittest import mock

from tests import screenguard     # before dualml.app: no test shows a window (R75 (3))
from dualml import app, instance, synctext


def _name():
    return "Local\\DualML-test-" + uuid.uuid4().hex


class InstanceTests(unittest.TestCase):
    def test_first_acquires_second_refused(self):
        name = _name()
        h = instance.acquire(name)
        self.addCleanup(instance.release, h)
        self.assertIsNotNone(h)
        self.assertIsNone(instance.acquire(name))

    def test_acquire_again_after_release(self):
        name = _name()
        h = instance.acquire(name)
        self.assertIsNotNone(h)
        instance.release(h)
        h2 = instance.acquire(name)
        self.addCleanup(instance.release, h2)
        self.assertIsNotNone(h2)

    def test_exists_probes_without_taking(self):
        name = _name()
        self.assertFalse(instance.exists(name))
        self.assertFalse(instance.exists(name))           # the probe created nothing
        h = instance.acquire(name)
        self.addCleanup(instance.release, h)
        self.assertIsNotNone(h)
        self.assertTrue(instance.exists(name))
        self.assertTrue(instance.exists(name))
        self.assertIsNone(instance.acquire(name))         # still owned by the first

    def test_exists_false_after_release(self):
        name = _name()
        h = instance.acquire(name)
        instance.release(h)
        self.assertFalse(instance.exists(name))
        h2 = instance.acquire(name)                       # the probe did not take it
        self.addCleanup(instance.release, h2)
        self.assertIsNotNone(h2)

    def test_release_none_is_noop(self):
        instance.release(None)

    def test_main_refuses_when_guard_taken(self):
        with mock.patch.object(instance, "acquire", return_value=None), \
                mock.patch("tkinter.messagebox.showinfo") as info, \
                mock.patch("tkinter.Tk") as tk_cls, \
                mock.patch("dualml.config.load") as load:
            app.main()
        info.assert_called_once_with("Dual Master League",
                                     synctext.ALREADY_RUNNING)
        tk_cls.return_value.withdraw.assert_called_once()
        load.assert_not_called()

    def test_main_starts_anyway_when_acquire_raises_and_releases(self):
        with mock.patch.object(instance, "acquire", side_effect=OSError("boom")), \
                mock.patch.object(instance, "release") as rel, \
                mock.patch("dualml.config.load", side_effect=RuntimeError("stop")):
            with self.assertRaises(RuntimeError):
                app.main()
        rel.assert_called_once_with(None)

    def test_main_releases_handle_on_every_path(self):
        with mock.patch.object(instance, "acquire", return_value=123), \
                mock.patch.object(instance, "release") as rel, \
                mock.patch("dualml.config.load", side_effect=RuntimeError("stop")):
            with self.assertRaises(RuntimeError):
                app.main()
        rel.assert_called_once_with(123)


def tearDownModule():
    screenguard.assert_nothing_mapped()      # R75 (3): no window was shown by these tests


if __name__ == "__main__":
    unittest.main()
