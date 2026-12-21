import json
import subprocess
from unittest import TestCase
from unittest.mock import Mock, patch

from actions import Commands, show_level


@patch("actions.shutil.which", return_value="/usr/bin/omarchy-shell")
class LevelTests(TestCase):
    def check_display(self, invoke, icon, level):
        *command, payload = invoke.call_args.args
        self.assertEqual(command, ["omarchy-shell", "-q", "osd", "show"])
        self.assertEqual(
            json.loads(payload), {"icon": icon, "value": level, "max": 100}
        )

    def test_absolute_levels(self, which):
        for action, level, icon in [
            ("volume", 0, "volume-muted"),
            ("volume", 54, "volume-high"),
            ("brightness", 100, "brightness"),
        ]:
            invoke = Mock()
            show_level(action, f"{level}%", invoke)
            invoke.assert_called_once()
            self.check_display(invoke, icon, level)

    def test_steps_read_applied_value(self, which):
        invoke = Mock(side_effect=["Volume: 0.98 [MUTED]", "", "48000", "96000", ""])
        show_level("volume", "+3%", invoke)
        self.check_display(invoke, "volume-muted", 98)
        show_level("brightness", "-3%", invoke)
        self.check_display(invoke, "brightness", 50)

    def test_unavailable_shell_or_player(self, which):
        invoke = Mock()
        show_level("tracks", "Next", invoke)
        which.return_value = None
        show_level("volume", "50%", invoke)
        invoke.assert_not_called()

    def test_failed_action(self, which):
        worker = Commands(Mock())
        worker.invoke = Mock(side_effect=subprocess.CalledProcessError(1, "wpctl"))
        worker.submit("volume", "10%", True)
        worker.report.side_effect = lambda error: worker.stop()
        worker.run()
        worker.invoke.assert_called_once()
