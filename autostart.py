"""Per-user systemd integration for PadRim."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile

from pad_access import rule_for, rule_path
from touchpad import discover

ROOT = Path(__file__).resolve().parent
UNIT = Path.home() / ".config/systemd/user/padrim.service"
MARKER = "# Managed by PadRim\n"


def systemctl(*args):
    subprocess.run(
        ["systemctl", "--user", *args],
        check=True,
        timeout=12,
        capture_output=True,
        text=True,
    )


def managed():
    return UNIT.is_file() and UNIT.read_text().startswith(MARKER)


def enabled():
    return (
        managed()
        and (UNIT.parent / "graphical-session.target.wants" / UNIT.name).is_symlink()
    )


def unit_text():
    def quote(path):
        return (
            '"'
            + str(path)
            .replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("%", "%%")
            .replace("$", "$$")
            + '"'
        )

    return (
        MARKER
        + f"""[Unit]
Description=PadRim touchpad gestures
PartOf=graphical-session.target
After=graphical-session-pre.target

[Service]
Type=exec
ExecStart={quote(sys.executable)} -B {quote(ROOT / "background.py")}
NoNewPrivileges=yes
TimeoutStopSec=5

[Install]
WantedBy=graphical-session.target
"""
    )


def access(args, reason):
    command = ["/usr/bin/python3", "-I", "-S", str(ROOT / "pad_access.py"), *args]
    if shutil.which("omarchy-shell"):
        subprocess.run(
            [
                "omarchy-shell",
                "-q",
                "omarchy.polkit",
                "expect",
                " ".join(command),
                reason,
            ],
            capture_output=True,
            timeout=5,
        )
    result = subprocess.run(["pkexec", *command], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(
            "Доступ не подтверждён. Проверьте права и повторите попытку."
        )


def configure(wanted, settings):
    if UNIT.exists() and not managed():
        raise RuntimeError("Уже существует сторонняя служба padrim.service.")
    rule = rule_path(os.getuid())
    if not wanted:
        if rule.exists():
            access(["remove"], "PadRim удалит правило доступа к тачпаду при входе")
        if managed():
            systemctl("disable", "--now", UNIT.name)
        return
    pads = [p for p in discover() if p.identity == settings.get("identity")]
    if len(pads) != 1 or str(pads[0].path) != settings.get("path"):
        raise ValueError("Выберите тачпад и обновите список устройств.")
    pad = pads[0]
    expected = rule_for(pad.path.name, os.getuid())
    if (
        not rule.exists()
        or rule.read_text() != expected
        or not os.access(pad.path, os.R_OK)
    ):
        access(
            ["install", pad.path.name],
            "PadRim настроит чтение выбранного тачпада после перезагрузки",
        )
    if pad not in discover() or not os.access(pad.path, os.R_OK):
        raise RuntimeError("Тачпад недоступен. Обновите список устройств.")
    UNIT.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=UNIT.parent, delete=False) as tmp:
        tmp.write(unit_text())
    Path(tmp.name).replace(UNIT)
    systemctl("daemon-reload")
    systemctl("enable", UNIT.name)
