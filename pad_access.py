"""One-time polkit helper. Run with system Python in isolated mode."""

import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import NamedTemporaryFile


def rule_for(event, uid):
    if not re.fullmatch(r"event[0-9]+", event):
        raise ValueError("Неверное устройство")
    node = Path("/sys/class/input") / event
    number = (node / "dev").read_text().strip()
    fields = Path("/run/udev/data", "c" + number).read_text().splitlines()
    props = dict(
        line[2:].split("=", 1)
        for line in fields
        if line.startswith("E:") and "=" in line
    )
    if props.get("ID_INPUT_TOUCHPAD") != "1" or props.get("ID_INPUT_KEYBOARD") == "1":
        raise ValueError("Выберите тачпад")
    name = (node / "device/name").read_text().strip()
    key = "ID_SERIAL_SHORT" if props.get("ID_SERIAL_SHORT") else "ID_PATH"
    value = props.get(key, "")
    if not all(re.fullmatch(r"[\w .:+,()/@-]+", item) for item in (name, value)):
        raise ValueError("Отсутствует подходящий идентификатор тачпада")
    return (
        f'ACTION=="add", SUBSYSTEM=="input", KERNEL=="event*", '
        f'ENV{{ID_INPUT_TOUCHPAD}}=="1", ENV{{ID_INPUT_KEYBOARD}}!="1", '
        f'ENV{{{key}}}=="{value}", ATTRS{{name}}=="{name}", '
        f'RUN+="/usr/bin/setfacl -m u:{uid}:r $devnode"\n'
    )


def rule_path(uid):
    return Path(f"/etc/udev/rules.d/90-padrim-{uid}.rules")


def main():
    uid = int(os.environ["PKEXEC_UID"])
    if os.geteuid() != 0 or uid <= 0:
        raise SystemExit("Требуется подтверждение через polkit.")
    target = rule_path(uid)
    if sys.argv[1] == "remove":
        target.unlink(missing_ok=True)
    elif sys.argv[1] == "install":
        event = sys.argv[2]
        rule = rule_for(event, uid)
        device = os.open(
            "/dev/input/" + event, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
        )
        if rule_for(event, uid) != rule:
            raise ValueError("Тачпад изменился")
        with NamedTemporaryFile("w", dir=target.parent, delete=False) as tmp:
            tmp.write(rule)
            os.fchmod(tmp.fileno(), 0o644)
        Path(tmp.name).replace(target)
    else:
        raise ValueError("Неизвестная операция")
    subprocess.run(["/usr/bin/udevadm", "control", "--reload-rules"], check=True)
    if sys.argv[1] == "install":
        subprocess.run(
            ["/usr/bin/setfacl", "-m", f"u:{uid}:r", f"/proc/self/fd/{device}"],
            pass_fds=(device,),
            check=True,
        )


if __name__ == "__main__":
    main()
