from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from gesture import EdgeSwipe, Mode, defaults
from actions import action_for, execute
from gui import Backend, save


class Edges(TestCase):
    def setUp(self):
        self.zones = defaults()
        self.zones["top"]["action"] = "pause"
        axis = SimpleNamespace(min=0, max=100)
        self.swipe = EdgeSwipe(axis, axis, self.zones)

    def move(self, x, y):
        return self.swipe.update([(1, x, y)], False)

    def test_corners(self):
        for x, y in [(2, 2), (98, 2), (98, 98), (2, 98)]:
            for end, edge in [
                ((x, 50), "left" if x == 2 else "right"),
                ((50, y), "top" if y == 2 else "bottom"),
            ]:
                self.move(x, y)
                self.assertEqual(self.move(*end)[1], 50)
                self.assertEqual(self.swipe.edge, edge)
                self.swipe.update([], False)

    def test_invert_horizontal(self):
        self.zones["top"].update(action="volume", invert=True)
        self.move(12, 1)
        self.assertEqual(self.move(30, 1), ("right", 70))
        self.assertEqual(self.move(90, 1), (None, 10))
        self.assertEqual(self.move(0, 1), (None, 100))

    def test_corner_expiration(self):
        self.zones["left"]["timeout"] = 50
        self.move(1, 99)
        self.swipe.expire(self.swipe.deadline)
        self.assertEqual(self.swipe.mode, Mode.PENDING)
        self.assertEqual(self.move(80, 99), ("right", 80))
        self.assertIsNone(self.move(30, 99))

    def test_disabled(self):
        self.zones["left"]["action"] = "off"
        self.move(1, 30)
        self.assertIsNone(self.move(1, 60))
        self.assertEqual(self.swipe.mode, Mode.PASS)

    def test_step(self):
        zone = self.zones["left"]
        zone.update(stepped=True, invert=True)
        self.move(1, 50)
        self.assertEqual(action_for(zone, *self.move(1, 40))[1], "-3%")
        self.assertIsNone(self.move(1, 10))

    @patch("actions.run")
    def test_commands(self, run):
        execute("brightness", "-3%")
        run.assert_called_with("brightnessctl", "-c", "backlight", "set", "3%-")
        execute("volume", "0%")
        self.assertEqual(run.call_args.args[-1], "0%")
        run.side_effect = ["org.mpris.MediaPlayer2.demo 1 demo", 's "Playing"', ""]
        execute("tracks", "Next")
        self.assertEqual(run.call_args.args[-1], "Next")

    def test_config(self):
        with (
            TemporaryDirectory() as tmp,
            patch("gui.CONFIG", Path(tmp) / "config.json"),
        ):
            data = dict(zones=self.zones, exclusive=True)
            save(data)
            self.assertEqual(Backend.load(None), data)
            self.zones["left"]["width"] = 80
            with self.assertRaises(ValueError):
                save(data)
