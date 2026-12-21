"""Regression tests use synthetic devices, never the desktop's input or audio."""

import json
import os
import subprocess
import sys
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from PySide6.QtCore import QMetaObject, Q_ARG, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow
from PySide6.QtTest import QTest

from actions import Commands
from gui import Backend, Reader
from gesture import EdgeSwipe, defaults
from touchpad import Pad


class Cancellation(TestCase):
    def test_stop_during_player_lookup(self):
        entered, resume = Event(), Event()
        calls = []

        def lookup(*args, **kwargs):
            child = SimpleNamespace(returncode=0, terminate=lambda: None)

            def communicate(timeout):
                command = args[0]
                calls.append(command)
                if "list" in command:
                    return "org.mpris.MediaPlayer2.test 1", ""
                entered.set()
                resume.wait(1)
                return 's "Playing"', ""

            child.communicate = communicate
            return child

        with patch("actions.subprocess.Popen", lookup):
            commands = Commands(self.fail)
            commands.start()
            commands.submit("tracks", "Next", False)
            self.assertTrue(entered.wait(1))
            commands.submit("tracks", "Previous", False)
            commands.stop()
            resume.set()
            commands.join(2)
            self.assertFalse(commands.is_alive())
            self.assertEqual(len(calls), 2)
            self.assertFalse(commands.queue)

    def test_active_process_is_reaped(self):
        launched = Event()
        processes = []
        spawn = subprocess.Popen

        def child(*args, **kwargs):
            proc = spawn(
                [sys.executable, "-c", "import time; time.sleep(10)"], **kwargs
            )
            processes.append(proc)
            launched.set()
            return proc

        with patch("actions.subprocess.Popen", child):
            worker = Commands(self.fail)
            worker.start()
            worker.submit("volume", "15%", True)
            self.assertTrue(launched.wait(1))
            worker.stop()
            worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertLess(processes[0].returncode, 0)

    def test_idle_reader_wakes(self):
        r, w = os.pipe()
        reader = Reader(None, {}, False)
        device = SimpleNamespace(
            fileno=lambda: r, absinfo=lambda code: SimpleNamespace(value=0)
        )
        axis = SimpleNamespace(min=0, max=100)
        entered = Event()
        from select import select

        def wait(*args):
            entered.set()
            return select(*args)

        with patch("reader.select", wait):
            thread = Thread(
                target=reader.listen,
                args=(device, EdgeSwipe(axis, axis, defaults()), None),
                daemon=True,
            )
            thread.start()
            try:
                self.assertTrue(entered.wait(1))
                reader.stop()
                thread.join(0.5)
                self.assertFalse(thread.is_alive())
            finally:
                reader.dispose()
                os.close(w)
                os.close(r)


class Preview(Backend):
    def __init__(self):
        super().__init__()
        self.pads = [
            dict(path="/dev/input/event9", identity="A", instance="1", name="Test")
        ]
        self.starts = []
        self.stops = 0

    @Slot(result="QVariantMap")
    def load(self):
        return dict(
            self.initial(), path="/dev/input/event8", identity="A", exclusive=True
        )

    @Slot(result="QVariantList")
    def scan(self):
        return self.pads

    @Slot()
    def close(self):
        self.stops += 1

    @Slot(int, str, bool)
    def start(self, index, settings, control):
        self.starts.append((index, control))
        self.state.emit(index >= 0, "" if index >= 0 else "Выберите тачпад")


class WindowTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication(
            ["test", "-platform", "offscreen"]
        )

    def setUp(self):
        self.backend = Preview()
        self.engine = QQmlApplicationEngine()
        self.engine.setInitialProperties({"backend": self.backend})
        self.engine.load(str(Path(__file__).with_name("Main.qml")))
        self.window = self.engine.rootObjects()[0]
        self.assertIsInstance(self.window, QQuickWindow)
        self.assertEqual(self.backend.starts, [(0, False)])

    def tearDown(self):
        self.window.close()
        self.engine.deleteLater()
        QTest.qWait(20)

    def test_refresh_does_not_transfer_control(self):
        for identity in ("A", "B"):
            self.window.setProperty("deviceIndex", 0)
            self.window.setProperty("control", True)
            self.backend.pads = [
                dict(
                    path="/dev/input/event9",
                    identity=identity,
                    instance=identity,
                    name="Replacement",
                )
            ]
            QMetaObject.invokeMethod(self.window, "scan", Q_ARG("QVariant", False))
            self.assertEqual(self.backend.starts[-1], (-1, False))

    def test_unplug_and_reconnect_require_selection(self):
        self.window.setProperty("control", True)
        self.backend.pads = []
        self.backend.disconnected.emit()
        self.assertEqual(self.window.property("deviceIndex"), -1)
        self.assertFalse(self.window.property("control"))
        self.backend.pads = [
            dict(path="/dev/input/event9", identity="A", instance="2", name="Test")
        ]
        QMetaObject.invokeMethod(self.window, "scan", Q_ARG("QVariant", False))
        self.assertEqual(self.backend.starts[-1], (-1, False))

    def test_debounce(self):
        self.window.setProperty("control", True)
        for _ in range(4):
            QMetaObject.invokeMethod(self.window, "changedSettings")
        self.assertFalse(self.window.property("control"))
        self.assertEqual(self.backend.stops, 1)
        self.assertEqual(len(self.backend.starts), 1)
        QTest.qWait(250)
        self.assertEqual(self.backend.starts, [(0, False), (0, False)])

    def test_static_contact_stops_painting(self):
        def descendants(item):
            for child in item.childItems():
                yield child
                yield from descendants(child)

        paints = []
        for item in descendants(self.window.contentItem()):
            if "Canvas" in item.metaObject().className():
                item.painted.connect(lambda: paints.append(1))
        self.backend.frame.emit(
            dict(
                points=[dict(key=1, x=10, y=30, rawX=10, rawY=30)],
                status="Test",
                result="",
                edge="left",
            )
        )
        QTest.qWait(1050)
        self.assertTrue(paints)
        paints.clear()
        QTest.qWait(150)
        self.assertFalse(paints)

    def test_only_latest_request_starts_after_release(self):
        backend = Backend()
        backend.devices = [Pad(Path("/dev/input/event1"), "Test", "A", "1")]
        settings = json.dumps(backend.initial())
        with patch("gui.Reader") as factory:
            old = factory.return_value
            old.connected = False
            old.error = ""
            old.snapshot = None
            old.lost = False
            old.stop_event.is_set.return_value = False
            old.is_alive.return_value = True
            backend.start(0, settings, True)
            old.stop_event.is_set.return_value = True
            for mode in [False, True, False]:
                backend.start(0, settings, mode)
            self.assertEqual(factory.call_count, 1)
            old.is_alive.return_value = False
            backend.poll()
            self.assertEqual(factory.call_count, 2)
            self.assertFalse(factory.call_args.args[2])
            backend.close()
            self.assertIsNone(backend.pending)
