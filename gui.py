"""PadRim desktop settings and live touchpad diagnostics."""

import fcntl
import json
import os
import sys
import subprocess
from pathlib import Path
from threading import Thread
from tempfile import NamedTemporaryFile

import tomli
from PySide6.QtCore import QObject, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine

from gesture import defaults
from reader import Reader
from settings import CONFIG, validate
from touchpad import discover
import autostart

THEME = Path.home() / ".local/state/omarchy/current/theme/colors.toml"


def save(data):
    validate(data)
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=CONFIG.parent, delete=False) as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    Path(f.name).replace(CONFIG)


def palette():
    try:
        return tomli.loads(THEME.read_text())
    except (OSError, ValueError):
        return {}


class Backend(QObject):
    frame = Signal("QVariantMap")
    state = Signal(bool, str)
    colors = Signal("QVariantMap")
    disconnected = Signal()
    saved = Signal(str, bool)
    saving = False
    save_thread = None

    def __init__(self):
        super().__init__()
        self.reader = None
        self.last = None
        self.last_event = None
        self.last_state = None
        self.devices = []
        self.pending = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(17)
        self.theme_timer = QTimer(self)
        self.theme_timer.timeout.connect(self.refresh_theme)
        self.theme_timer.start(1500)
        self.theme = None

    @Slot()
    def refresh_theme(self):
        current = palette()
        if current != self.theme:
            self.theme = current
            self.colors.emit(current)

    @Slot(result="QVariantMap")
    def initial(self):
        return dict(zones=defaults(), exclusive=False)

    @Slot(result="QVariantMap")
    def load(self):
        try:
            return validate(json.loads(CONFIG.read_text()))
        except FileNotFoundError:
            return self.initial()
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return dict(
                self.initial(),
                warning="Ошибка чтения настроек. Загружены стандартные значения.",
            )

    @Slot(result=bool)
    def startupEnabled(self):
        return autostart.enabled()

    @Slot(str, bool)
    def apply(self, settings, wanted):
        if self.saving:
            return
        self.saving = True

        def commit():
            message = ""
            try:
                data = validate(json.loads(settings))
                if wanted or autostart.enabled():
                    autostart.configure(wanted, data)
                save(data)
            except (
                OSError,
                ValueError,
                TypeError,
                KeyError,
                RuntimeError,
                subprocess.SubprocessError,
            ) as error:
                message = f"Не удалось сохранить настройки. {error}"
            finally:
                self.saving = False
                self.saved.emit(message, autostart.enabled())

        self.save_thread = Thread(target=commit, name="PadRim settings", daemon=False)
        self.save_thread.start()

    @Slot(result="QVariantList")
    def scan(self):
        self.devices = list(discover())
        return [
            dict(
                name=pad.name,
                path=str(pad.path),
                identity=pad.identity,
                instance=pad.instance,
            )
            for pad in self.devices
        ]

    @Slot()
    def close(self):
        self.pending = None
        if self.reader:
            self.reader.stop()

    @Slot(int, str, bool)
    def start(self, index, settings, control):
        self.close()
        self.last = self.last_state = None
        if not 0 <= index < len(self.devices):
            self.state.emit(
                False,
                "Выберите тачпад."
                if self.devices
                else "Подключите тачпад и нажмите «Обновить».",
            )
            return
        self.pending = self.devices[index], validate(json.loads(settings)), control
        self.poll()

    def poll(self):
        # Only the newest request may open a device, after the previous grab is gone.
        if self.reader and self.reader.stop_event.is_set():
            if self.reader.is_alive():
                return
            self.reader = None
        if self.pending:
            pad, settings, control = self.pending
            self.pending = None
            self.reader = Reader(pad.path, settings, control, pad)
            self.reader.start()
        if not self.reader:
            return
        if not self.reader.is_alive():
            error = self.reader.error
            lost = self.reader.lost
            self.reader = None
            if lost:
                self.disconnected.emit()
            self.state.emit(False, error)
            return
        state = self.reader.connected, self.reader.error
        if state != self.last_state:
            self.last_state = state
            self.state.emit(*state)
        snapshot = self.reader.snapshot
        if snapshot and snapshot is not self.last and snapshot != self.last:
            if "--diagnostics" in sys.argv and not self.reader.control:
                event = (snapshot["edge"], snapshot["active"], len(snapshot["points"]))
                if event != self.last_event:
                    print("Gesture", *event, flush=True)
                    self.last_event = event
            self.last = snapshot
            self.frame.emit(snapshot)


def main():
    os.environ.setdefault("QT_QUICK_CONTROLS_STYLE", "Basic")
    app = QGuiApplication(sys.argv)
    app.setApplicationName("PadRim")
    backend = Backend()
    engine = QQmlApplicationEngine()
    engine.setInitialProperties({"backend": backend})
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", str(CONFIG.parent)))
    runtime.mkdir(parents=True, exist_ok=True)
    with (runtime / "padrim-window.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        if autostart.managed():
            autostart.systemctl("stop", autostart.UNIT.name)
        try:
            engine.load(str(Path(__file__).with_name("Main.qml")))
            if not engine.rootObjects():
                return 1
            return app.exec()
        finally:
            backend.close()
            if backend.reader:
                backend.reader.join()
            if backend.save_thread:
                backend.save_thread.join()
            if autostart.enabled():
                autostart.systemctl("start", autostart.UNIT.name)


if __name__ == "__main__":
    sys.exit(main())
