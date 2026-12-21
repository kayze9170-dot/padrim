"""Gesture recognition in normalized touchpad coordinates."""

from enum import Enum, auto
from time import monotonic

EDGES = ("right", "left", "bottom", "top")
ACTIONS = ("off", "volume", "brightness", "tracks", "pause")
LIMITS = {
    "width": (2, 35),
    "threshold": (1, 30),
    "timeout": (50, 1000),
    "step": (1, 30),
}


def defaults():
    return {
        edge: dict(
            action=action,
            width=8,
            threshold=6,
            timeout=250,
            step=3,
            stepped=False,
            invert=False,
        )
        for edge, action in zip(EDGES, ACTIONS[1:4] + ("off",))
    }


class Mode(Enum):
    IDLE = auto()
    PENDING = auto()
    PASS = auto()
    CONSUME = auto()


class EdgeSwipe:
    def __init__(self, x_axis, y_axis, zones):
        self.x_axis, self.y_axis = x_axis, y_axis
        self.zones = zones
        self.mode = Mode.IDLE
        self.edge = ""
        self.status = "Ожидание касания"
        self.result = ""
        self.level = None
        self.deadline = None
        self.candidates = {}

    def normalize(self, x, y):
        def percent(value, axis):
            return max(0, min(100, 100 * (value - axis.min) / (axis.max - axis.min)))

        return percent(x, self.x_axis), percent(y, self.y_axis)

    def cancel(self, reason):
        self.status = reason
        self.deadline = None
        self.level = None
        if self.mode != Mode.CONSUME:
            self.mode = Mode.PASS

    def expire(self, now):
        self.candidates = {
            edge: end for edge, end in self.candidates.items() if end > now
        }
        self.deadline = min(self.candidates.values(), default=None)
        if not self.candidates:
            self.cancel("Время распознавания истекло")
        else:
            self.edge = next(iter(self.candidates))

    def update(self, contacts, blocked):
        if not contacts:
            if self.mode == Mode.PENDING:
                self.status = "Недостаточное движение"
            self.mode = Mode.PASS if blocked else Mode.IDLE
            self.deadline = None
            self.edge = ""
            return
        if self.mode == Mode.PASS:
            return
        if self.mode == Mode.IDLE:
            self.result = ""
        if len(contacts) != 1 or blocked:
            return self.cancel(
                "Несколько пальцев" if len(contacts) > 1 else "Кнопка или мультитач"
            )
        tracking, raw_x, raw_y = contacts[0]
        if raw_x is None or raw_y is None:
            return self.cancel("Нет координат")
        x, y = self.normalize(raw_x, raw_y)
        if self.mode == Mode.IDLE:
            self.origin = tracking, x, y
            distances = {"right": 100 - x, "left": x, "bottom": 100 - y, "top": y}
            now = monotonic()
            self.candidates = {
                edge: now + zone["timeout"] / 1000
                for edge, zone in self.zones.items()
                if zone["action"] != "off" and distances[edge] <= zone["width"]
            }
            if not self.candidates:
                return self.cancel("Вне активных зон")
            self.deadline = min(self.candidates.values())
            self.edge = next(iter(self.candidates))
            self.status = "Ожидание движения"
            self.mode = Mode.PENDING
            return
        if tracking != self.origin[0]:
            return self.cancel("Смена касания")
        direction = None
        if self.mode == Mode.PENDING:
            self.expire(monotonic())
            if not self.candidates:
                return
            dx, dy = x - self.origin[1], self.origin[2] - y
            vertical = abs(dy) > abs(dx)
            delta = dy if vertical else dx
            edge = next(
                (k for k in self.candidates if (k in ("right", "left")) == vertical),
                None,
            )
            if edge is None:
                if abs(delta) >= self.zones[self.edge]["threshold"]:
                    self.cancel("Движение поперёк зоны")
                return
            self.edge = edge
            if abs(delta) < self.zones[edge]["threshold"]:
                self.status = (
                    f"Порог {abs(delta):.1f} / {self.zones[edge]['threshold']}%"
                )
                return
            self.mode = Mode.CONSUME
            self.deadline = None
            direction = (
                ("up" if delta > 0 else "down")
                if vertical
                else ("right" if delta > 0 else "left")
            )
            self.status = (
                "Распознано "
                + {"up": "↑", "down": "↓", "right": "→", "left": "←"}[direction]
            )
        elif self.level is None:
            return

        zone = self.zones[self.edge]
        level = 100 - y if self.edge in ("right", "left") else x
        level = round(100 - level if zone["invert"] else level)
        if direction is None and (
            self.level == level
            or zone["stepped"]
            or zone["action"] in ("tracks", "pause")
        ):
            return
        self.level = level
        return direction, level


class RightEdgeSwipe(EdgeSwipe):
    def __init__(self, x_axis, y_axis, edge_percent=8, threshold_percent=6):
        zone = defaults()["right"]
        zone.update(width=edge_percent, threshold=threshold_percent)
        super().__init__(x_axis, y_axis, {"right": zone})
