from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

from evdev import InputEvent, ecodes as e

from padrim import apply_volume
from gesture import RightEdgeSwipe
from touchpad import FrameRouter, gesture_updates, relay


def axis(code, value):
    return InputEvent(0, 0, e.EV_ABS, code, value)


def finger(x=1050, y=300, slot=0):
    return [
        axis(e.ABS_MT_SLOT, slot),
        axis(e.ABS_MT_TRACKING_ID, slot + 10),
        axis(e.ABS_MT_POSITION_X, x),
        axis(e.ABS_MT_POSITION_Y, y),
    ]


def lift():
    return [axis(e.ABS_MT_TRACKING_ID, -1)]


class Gestures(TestCase):
    def setUp(self):
        swipe = RightEdgeSwipe(
            SimpleNamespace(min=100, max=1100), SimpleNamespace(min=50, max=550)
        )
        self.output = MagicMock()
        self.router = FrameRouter(swipe, 0, self.output)
        self.send = self.router.process

    def events(self):
        return [
            (call.args[0].code, call.args[0].value)
            for call in self.output.write_event.call_args_list
        ]

    def test_position_and_reversal(self):
        self.send(finger(1020))
        self.assertEqual(self.send([axis(e.ABS_MT_POSITION_Y, 270)]), ("up", 56))
        for y, level in [(120, 86), (50, 100), (300, 50), (550, 0), (425, 25)]:
            self.assertEqual(self.send([axis(e.ABS_MT_POSITION_Y, y)]), (None, level))
        self.assertIsNone(self.send([axis(e.ABS_MT_POSITION_Y, 426)]))
        self.send(lift())
        self.send(finger())
        self.assertEqual(self.send([axis(e.ABS_MT_POSITION_Y, 340)]), ("down", 42))
        self.assertEqual(self.events(), [])

    def test_second_contact_stops_volume_until_release(self):
        self.send(finger())
        self.send([axis(e.ABS_MT_POSITION_Y, 180)])
        self.assertIsNone(self.send(finger(500, slot=1)))
        self.send(lift())
        self.assertIsNone(
            self.send([axis(e.ABS_MT_SLOT, 0), axis(e.ABS_MT_POSITION_Y, 500)])
        )

    @patch("padrim.subprocess.run")
    def test_absolute_and_step_commands(self, run):
        apply_volume("up", 50, None)
        apply_volume(None, 100, None)
        apply_volume(None, 0, None)
        apply_volume("up", 50, 3)
        apply_volume(None, 70, 3)
        apply_volume("down", 20, 3)
        self.assertEqual(
            [call.args[0][-1] for call in run.call_args_list],
            ["50%", "100%", "0%", "3%+", "3%-"],
        )

    @patch("touchpad.monotonic")
    @patch("touchpad.select")
    def test_fast_swipe_flushes_last_position(self, ready, clock):
        device = MagicMock()
        device.absinfo.return_value.value = 0
        report = InputEvent(0, 0, e.EV_SYN, e.SYN_REPORT, 0)
        device.read.return_value = finger() + [report]
        for y in (220, 170, 100, 50):
            device.read.return_value.extend([axis(e.ABS_MT_POSITION_Y, y), report])
        device.read.return_value.extend(lift() + [report])
        clock.side_effect = [0, 0, 0.01, 0.04]
        ready.side_effect = [([device], [], []), ([], [], [])]
        updates = gesture_updates(device, self.router.swipe, None, 1 / 30)
        self.assertEqual(next(updates), ("up", 66))
        self.assertEqual(next(updates), (None, 100))

    def test_tap_is_replayed(self):
        self.send(finger())
        self.output.syn.assert_not_called()
        self.send(lift())
        self.assertEqual(self.output.syn.call_count, 2)
        self.assertIn((e.ABS_MT_TRACKING_ID, -1), self.events())

    def test_center_passes_immediately(self):
        self.send(finger(1019))
        self.output.syn.assert_called_once()
        self.assertIsNone(
            self.send([axis(e.ABS_MT_POSITION_X, 1060), axis(e.ABS_MT_POSITION_Y, 160)])
        )

    def test_cancel_until_release(self):
        for reason in (
            [axis(e.ABS_MT_POSITION_X, 930)],
            [InputEvent(0, 0, e.EV_KEY, e.BTN_LEFT, 1)],
            [InputEvent(0, 0, e.EV_KEY, e.BTN_TOOL_DOUBLETAP, 1)],
        ):
            with self.subTest(reason=reason):
                self.setUp()
                self.send(finger())
                self.send(reason)
                self.assertEqual(self.output.syn.call_count, 2)
                self.assertIsNone(self.send([axis(e.ABS_MT_POSITION_Y, 220)]))

    def test_second_finger(self):
        self.send(finger())
        self.send(finger(500, slot=1))
        self.send(lift())
        self.assertIsNone(
            self.send([axis(e.ABS_MT_SLOT, 0), axis(e.ABS_MT_POSITION_Y, 220)])
        )
        self.assertEqual(self.output.syn.call_count, 4)

    def test_long_hold(self):
        self.send(finger())
        self.router.expire()
        self.assertIsNone(self.send([axis(e.ABS_MT_POSITION_Y, 180)]))
        self.assertEqual(self.output.syn.call_count, 2)

    def test_missing_axis_after_hidden_contact(self):
        self.send(finger(slot=1))
        self.send([axis(e.ABS_MT_POSITION_Y, 190)])
        self.send(lift())
        self.send([axis(e.ABS_MT_TRACKING_ID, 15), axis(e.ABS_MT_POSITION_X, 700)])
        self.assertIn((e.ABS_MT_SLOT, 1), self.events())
        self.assertIn((e.ABS_MT_POSITION_Y, 190), self.events())

    @patch("touchpad.select", return_value=([], [], []))
    @patch("touchpad.UInput.from_device")
    def test_failure_releases_grab(self, create, ready):
        device = MagicMock()
        with self.assertRaises(KeyboardInterrupt):
            with relay(device, True):
                raise KeyboardInterrupt
        device.grab.assert_called_once()
        device.ungrab.assert_called_once()
        create.return_value.__exit__.assert_called_once()
