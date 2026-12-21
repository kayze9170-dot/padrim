import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

import autostart
import background
import gui
from gesture import defaults
from touchpad import Pad


class AutostartTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.node = root / "event8"
        self.node.touch()
        self.pad = Pad(self.node, "Pad", "stable", "instance")
        self.config = dict(
            identity="stable", path=str(self.node), zones=defaults(), exclusive=False
        )
        self.unit = root / "padrim.service"
        self.rule = root / "rule"
        self.settings = root / "config.json"
        self.settings.write_text(json.dumps(self.config))
        for target, value in [
            ("autostart.UNIT", self.unit),
            ("autostart.rule_path", Mock(return_value=self.rule)),
            ("autostart.rule_for", Mock(return_value="expected")),
            ("autostart.discover", Mock(return_value=[self.pad])),
            ("background.CONFIG", self.settings),
            ("gui.CONFIG", self.settings),
        ]:
            mock = patch(target, value)
            mock.start()
            self.addCleanup(mock.stop)

    @patch("autostart.systemctl")
    @patch("autostart.access")
    def test_enable_disable(self, access, ctl):
        autostart.configure(True, self.config)
        self.assertEqual(access.call_args.args[0], ["install", "event8"])
        self.assertIn("background.py", self.unit.read_text())
        self.assertIn("graphical-session.target", self.unit.read_text())
        self.assertNotIn("gui.py", self.unit.read_text())
        ctl.assert_called_with("enable", "padrim.service")
        self.rule.write_text("expected")
        autostart.configure(False, self.config)
        self.assertEqual(access.call_args.args[0], ["remove"])
        ctl.assert_called_with("disable", "--now", "padrim.service")

    @patch("autostart.systemctl")
    @patch("autostart.access", side_effect=RuntimeError("cancel"))
    def test_auth_cancelled(self, access, ctl):
        with self.assertRaises(RuntimeError):
            autostart.configure(True, self.config)
        self.assertFalse(self.unit.exists())
        ctl.assert_not_called()

    @patch("background.discover")
    def test_no_fallback(self, discover):
        discover.return_value = [Pad(self.node, "Other", "new", "instance")]
        self.assertIsNone(background.selected_pad(self.config))
        discover.return_value = [self.pad, self.pad]
        self.assertIsNone(background.selected_pad(self.config))
        discover.return_value = [self.pad]
        self.assertEqual(background.selected_pad(self.config), self.pad)

    @patch("background.signal.signal")
    @patch("background.discover")
    @patch("background.Reader")
    def test_worker_uses_saved_settings(self, reader, discover, handler):
        discover.return_value = [self.pad]

        def interrupt():
            handler.call_args.args[1]()
            return False

        reader.return_value.is_alive.side_effect = interrupt
        self.assertEqual(background.main(), 0)
        reader.assert_called_once_with(self.node, self.config, True, self.pad)
        self.assertFalse(reader.return_value.monitor)
        reader.return_value.stop.assert_called_once()
        reader.return_value.join.assert_called_once()
