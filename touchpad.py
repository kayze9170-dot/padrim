"""Read Type B multitouch frames and optionally relay them to uinput."""

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from select import select
from time import monotonic

from evdev import InputEvent, UInput, ecodes as e

from gesture import Mode

MULTIPLE = {
    e.BTN_TOOL_DOUBLETAP,
    e.BTN_TOOL_TRIPLETAP,
    e.BTN_TOOL_QUADTAP,
    e.BTN_TOOL_QUINTTAP,
}
BUTTONS = set(range(e.BTN_MOUSE, e.BTN_JOYSTICK))
VIRTUAL_NAME = "PadRim Touchpad"


@dataclass(frozen=True)
class Pad:
    path: Path
    name: str
    identity: str
    instance: str


def touchpads():
    for pad in discover():
        yield pad.path, pad.name


def discover():
    for event in sorted(Path("/sys/class/input").glob("event*")):
        try:
            number = (event / "dev").read_text().strip()
            properties = Path("/run/udev/data", "c" + number).read_text().splitlines()
            if (
                "E:ID_INPUT_TOUCHPAD=1" in properties
                and "E:ID_INPUT_KEYBOARD=1" not in properties
            ):
                name = (event / "device/name").read_text().strip()
                if name != VIRTUAL_NAME:
                    attrs = dict(
                        line[2:].split("=", 1)
                        for line in properties
                        if line.startswith("E:") and "=" in line
                    )
                    serial = attrs.get("ID_SERIAL_SHORT")
                    location = serial or attrs.get("ID_PATH")
                    instance = str((event / "device").resolve(strict=True))
                    # Devices without a stable identifier require reselection on reconnect.
                    parts = [
                        location or instance,
                        attrs.get("ID_VENDOR_ID", ""),
                        attrs.get("ID_MODEL_ID", ""),
                        name,
                    ]
                    identity = sha256("\0".join(parts).encode()).hexdigest()
                    yield Pad(Path("/dev/input", event.name), name, identity, instance)
        except FileNotFoundError:
            continue


def check_idle(device):
    if set(device.active_keys()) & (
        BUTTONS | MULTIPLE | {e.BTN_TOUCH, e.BTN_TOOL_FINGER}
    ):
        raise RuntimeError(
            "Отпустите кнопки и уберите пальцы с тачпада перед запуском."
        )


@contextmanager
def relay(device, exclusive):
    if not exclusive:
        yield None
        return
    info = device.info
    with UInput.from_device(
        device,
        name=VIRTUAL_NAME,
        input_props=device.input_props(),
        vendor=info.vendor,
        product=info.product,
        version=info.version,
        bustype=info.bustype,
    ) as output:
        # Discard activity during virtual device creation before taking ownership.
        check_idle(device)
        device.grab()
        try:
            while select([device], [], [], 0)[0]:
                list(device.read())
            check_idle(device)
            yield output
        finally:
            device.ungrab()


class FrameRouter:
    def __init__(self, swipe, slot, output):
        self.swipe = swipe
        self.slot = slot
        self.output = output
        self.slots = {}
        self.keys = set()
        self.contacts = []
        self.restore_slots = {slot}
        self.pending = []
        self.deadline = None

    def flush(self):
        self.deadline = None
        if self.output:
            for frame in self.pending:
                for event in frame:
                    self.output.write_event(event)
                self.output.syn()
        self.pending.clear()

    def expire(self):
        self.swipe.expire(self.deadline)
        self.deadline = self.swipe.deadline
        if self.deadline is None:
            self.flush()

    def process(self, frame):
        previous = self.swipe.mode
        initial_slot = self.slot
        clicked = False
        for event in frame:
            code, value = event.code, event.value
            if event.type == e.EV_ABS:
                if code == e.ABS_MT_SLOT:
                    self.slot = value
                elif e.ABS_MT_TOUCH_MAJOR <= code <= e.ABS_MT_TOOL_Y:
                    self.slots.setdefault(self.slot, {})[code] = value
            elif event.type == e.EV_KEY:
                if value:
                    self.keys.add(code)
                    clicked |= code in BUTTONS
                else:
                    self.keys.discard(code)

        contacts = [
            (
                axes[e.ABS_MT_TRACKING_ID],
                axes.get(e.ABS_MT_POSITION_X),
                axes.get(e.ABS_MT_POSITION_Y),
            )
            for axes in self.slots.values()
            if axes.get(e.ABS_MT_TRACKING_ID, -1) >= 0
        ]
        self.contacts = contacts
        blocked = clicked or bool(self.keys & (MULTIPLE | BUTTONS))
        update = self.swipe.update(contacts, blocked)
        if previous == Mode.CONSUME or self.swipe.mode == Mode.CONSUME:
            self.restore_slots.update(self.slots)
            self.pending.clear()
            self.deadline = None
            if self.output:
                for event in frame:
                    if event.type == e.EV_KEY and event.code in BUTTONS:
                        self.output.write_event(event)
                self.output.syn()
            return update

        if self.output:
            self.pending.append(self.complete_frame(frame, initial_slot))
        if self.swipe.mode == Mode.PENDING:
            self.deadline = self.swipe.deadline
        else:
            self.flush()

    def complete_frame(self, frame, slot):
        # A suppressed gesture can change the current slot and axes. The kernel
        # reports only deltas, so restore omitted coordinates on a new contact.

        if not self.restore_slots:
            return frame
        result = [InputEvent(0, 0, e.EV_ABS, e.ABS_MT_SLOT, slot)]
        for event in frame:
            result.append(event)
            if event.type != e.EV_ABS:
                continue
            if event.code == e.ABS_MT_SLOT:
                slot = event.value
            elif event.code == e.ABS_MT_TRACKING_ID and event.value >= 0:
                if slot not in self.restore_slots:
                    continue
                self.restore_slots.remove(slot)
                for code, value in self.slots[slot].items():
                    if code != e.ABS_MT_TRACKING_ID:
                        result.append(InputEvent(0, 0, e.EV_ABS, code, value))
        return result


def gesture_updates(device, swipe, output, interval=0):
    router = FrameRouter(swipe, device.absinfo(e.ABS_MT_SLOT).value, output)
    frame = []
    pending_level = None
    next_write = 0
    while True:
        now = monotonic()
        if router.deadline is not None and now >= router.deadline:
            router.expire()
        if pending_level is not None and now >= next_write:
            next_write = now + interval
            yield None, pending_level
            pending_level = None
            continue

        # Flush the last position even if the finger stops moving.
        deadline = next_write if pending_level is not None else router.deadline
        timeout = None if deadline is None else max(0, deadline - now)
        if not select([device], [], [], timeout)[0]:
            continue
        for event in device.read():
            if event.type != e.EV_SYN:
                frame.append(event)
            elif event.code == e.SYN_DROPPED:
                raise RuntimeError("Потеряны события тачпада. Запустите PadRim заново.")
            elif event.code == e.SYN_REPORT:
                update = router.process(frame)
                frame = []
                if update is None:
                    continue
                direction, level = update
                if direction:
                    pending_level = None
                    next_write = monotonic() + interval
                    yield direction, level
                elif interval:
                    pending_level = level
