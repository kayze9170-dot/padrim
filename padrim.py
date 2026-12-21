"""Recognize a right-edge swipe on one Linux touchpad."""

import argparse
from contextlib import closing
from pathlib import Path
import os
import shutil
import subprocess

from evdev import InputDevice, UInputError, ecodes as e

from actions import run, show_level
from gesture import RightEdgeSwipe
from touchpad import VIRTUAL_NAME, check_idle, gesture_updates, relay, touchpads


def touchpad_axes(device):
    capabilities = device.capabilities()
    keys = set(capabilities.get(e.EV_KEY, []))
    if (
        device.name == VIRTUAL_NAME
        or e.KEY_A in keys
        or not {e.BTN_TOUCH, e.BTN_TOOL_FINGER} <= keys
        or e.BTN_TOOL_PEN in keys
        or e.INPUT_PROP_DIRECT in device.input_props()
    ):
        raise RuntimeError("Выбранное устройство не распознано как тачпад.")

    axes = dict(capabilities.get(e.EV_ABS, []))
    required = {
        e.ABS_MT_SLOT,
        e.ABS_MT_TRACKING_ID,
        e.ABS_MT_POSITION_X,
        e.ABS_MT_POSITION_Y,
    }
    if not required <= axes.keys():
        raise RuntimeError(
            "Тачпад не сообщает координаты X/Y и слоты evdev MT (тип B)."
        )

    x_axis, y_axis = axes[e.ABS_MT_POSITION_X], axes[e.ABS_MT_POSITION_Y]
    if x_axis.max <= x_axis.min or y_axis.max <= y_axis.min:
        raise RuntimeError("Диапазон координат тачпада недействителен.")
    check_idle(device)
    return x_axis, y_axis


def percent(value):
    result = float(value)
    if not 0 < result <= 100:
        raise argparse.ArgumentTypeError("укажите процент больше 0 и не больше 100")
    return result


def apply_volume(direction, level, step):
    if step is None:
        value = f"{level}%"
    elif direction:
        sign = "+" if direction == "up" else "-"
        value = f"{step:g}%{sign}"
    else:
        return
    subprocess.run(
        ["wpctl", "set-volume", "--limit", "1.0", "@DEFAULT_AUDIO_SINK@", value],
        check=True,
        timeout=2,
    )
    return value if step is None else f"{sign}{step:g}%"


def main():
    parser = argparse.ArgumentParser(
        description="Распознаёт свайп по правому краю тачпада."
    )
    parser.add_argument(
        "device",
        nargs="?",
        metavar="УСТРОЙСТВО",
        help="путь к устройству тачпада в /dev/input",
    )
    parser.add_argument(
        "--edge-percent", type=percent, default=8, help="ширина правой зоны в %% (8)"
    )
    parser.add_argument(
        "--threshold-percent", type=percent, default=6, help="порог движения в %% (6)"
    )
    parser.add_argument(
        "--step", type=percent, help="включить пошаговый режим с указанным шагом в п.п."
    )
    parser.add_argument(
        "--volume", action="store_true", help="менять громкость через wpctl"
    )
    parser.add_argument(
        "--list", action="store_true", help="показать тачпады и доступ к ним"
    )
    parser.add_argument(
        "--exclusive",
        action="store_true",
        help="фильтровать свайпы через uinput (с --volume)",
    )
    args = parser.parse_args()

    if args.list:
        for path, name in touchpads():
            access = "доступен" if os.access(path, os.R_OK) else "нет доступа на чтение"
            print(f"{path}  {name}  ({access})")
        return 0
    if not args.device:
        parser.error("выберите тачпад из --list")
    if args.exclusive and not args.volume:
        parser.error("--exclusive требует --volume")
    if args.exclusive and os.geteuid() == 0:
        parser.error("запустите --exclusive от обычного пользователя")
    if Path(args.device).resolve() not in {path for path, _ in touchpads()}:
        parser.error("устройство отсутствует в списке тачпадов (--list)")

    if args.volume and shutil.which("wpctl") is None:
        parser.exit(1, "PadRim: wpctl не найден. Установите WirePlumber.\n")

    try:
        with closing(InputDevice(args.device)) as device:
            x_axis, y_axis = touchpad_axes(device)
            swipe = RightEdgeSwipe(
                x_axis, y_axis, args.edge_percent, args.threshold_percent
            )
            with relay(device, args.exclusive) as output:
                interval = 1 / 30 if args.volume and args.step is None else 0
                for direction, level in gesture_updates(
                    device, swipe, output, interval
                ):
                    if direction:
                        print(f"right {direction}", flush=True)
                    if args.volume:
                        value = apply_volume(direction, level, args.step)
                        if value is not None:
                            show_level("volume", value, run)
    except KeyboardInterrupt:
        return 0
    except PermissionError as error:
        parser.exit(1, f"PadRim: нет доступа к {error.filename or args.device}.\n")
    except (OSError, RuntimeError, UInputError, subprocess.SubprocessError) as error:
        parser.exit(1, f"PadRim: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
