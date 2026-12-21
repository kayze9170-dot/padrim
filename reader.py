"""Shared evdev reader for the window and the background service."""

import errno
import os
from contextlib import closing
from select import select
from threading import Event, Thread
from time import monotonic
from evdev import InputDevice, ecodes as e
from actions import Commands, action_for
from gesture import EdgeSwipe, Mode
from padrim import touchpad_axes
from touchpad import FrameRouter, relay, discover


class Reader(Thread):
    def __init__(self, path, settings, control, pad=None):
        super().__init__(daemon=False)
        self.pad = pad
        self.lost = False
        self.monitor = True
        read_fd, write_fd = os.pipe()
        self.wake = os.fdopen(read_fd, "rb", buffering=0)
        self.signal = os.fdopen(write_fd, "wb", buffering=0)
        self.path = path
        self.settings = settings
        self.control = control
        self.stop_event = Event()
        self.connected = False
        self.error = ""
        self.snapshot = None
        self.commands = Commands(self.report)

    def report(self, message):
        self.error = message

    def stop(self):
        if not self.stop_event.is_set():
            self.stop_event.set()
            self.commands.stop()
            # Closing the sole writer wakes select with EOF, even on an idle device.
            self.signal.close()

    def dispose(self):
        self.wake.close()
        self.signal.close()

    def run(self):
        exclusive = self.control and self.settings["exclusive"]
        try:
            if exclusive and os.geteuid() == 0:
                raise RuntimeError("Запустите PadRim от обычного пользователя.")
            if self.pad not in discover():
                self.lost = True
                raise RuntimeError("Тачпад отключён. Обновите список устройств.")
            with closing(InputDevice(str(self.path))) as device:
                # Re-check after open in case the kernel reused eventN.
                if (
                    self.pad not in discover()
                    or os.fstat(device.fd).st_ino != self.path.stat().st_ino
                ):
                    self.lost = True
                    raise RuntimeError("Устройство изменилось. Выберите тачпад заново.")
                # Wait for the click that selected this device to finish.
                while e.BTN_TOUCH in device.active_keys():
                    if self.stop_event.wait(0.04):
                        return
                while not self.stop_event.is_set() and select([device], [], [], 0)[0]:
                    list(device.read())
                if self.stop_event.is_set():
                    return
                x, y = touchpad_axes(device)
                with relay(device, exclusive) as output:
                    if self.control:
                        self.commands.start()
                    self.listen(device, EdgeSwipe(x, y, self.settings["zones"]), output)
        except PermissionError as error:
            path = error.filename or self.path
            if str(path) == "/dev/uinput":
                self.report("Нет доступа к /dev/uinput. Отключите подавление курсора.")
            else:
                self.report(
                    f'Для доступа выполните в терминале sudo setfacl -m "u:$(id -un):r" {self.path} и нажмите «Обновить».'
                )
        except OSError as error:
            self.lost = error.errno in (
                errno.ENODEV,
                errno.ENOENT,
                errno.EIO,
                errno.ENXIO,
            )
            self.report(
                "Тачпад отключён. Обновите список устройств."
                if self.lost
                else str(error)
            )
        except Exception as error:
            self.report(str(error))
        finally:
            self.commands.stop()
            self.connected = False
            self.dispose()
            if self.commands.is_alive():
                self.commands.join()

    def publish(self, router):
        swipe = router.swipe
        points = []
        for key, x, y in router.contacts:
            if x is not None and y is not None:
                px, py = swipe.normalize(x, y)
                points.append(dict(key=key, x=px, y=py, rawX=x, rawY=y))
        self.snapshot = dict(
            points=points,
            edge=swipe.edge,
            status=swipe.status,
            result=swipe.result,
            active=swipe.mode == Mode.CONSUME and swipe.level is not None,
        )

    def listen(self, device, swipe, output):
        router = FrameRouter(swipe, device.absinfo(e.ABS_MT_SLOT).value, output)
        frame = []
        self.connected = True
        while not self.stop_event.is_set():
            timeout = None
            if router.deadline is not None:
                timeout = max(0, router.deadline - monotonic())
            ready = select([device, self.wake], [], [], timeout)[0]
            if self.wake in ready:
                return
            if not ready:
                if router.deadline is not None and monotonic() >= router.deadline:
                    router.expire()
                    if self.monitor:
                        self.publish(router)
                continue
            for event in device.read():
                if self.stop_event.is_set():
                    return
                if event.type != e.EV_SYN:
                    frame.append(event)
                elif event.code == e.SYN_DROPPED:
                    raise RuntimeError("Потеря событий. Нажмите «Обновить».")
                elif event.code == e.SYN_REPORT:
                    update = router.process(frame)
                    frame = []
                    if update:
                        zone = swipe.zones[swipe.edge]
                        swipe.result, value = action_for(zone, *update)
                        if self.control:
                            continuous = (
                                zone["action"] in ("volume", "brightness")
                                and not zone["stepped"]
                            )
                            self.commands.submit(zone["action"], value, continuous)
                    if self.monitor:
                        self.publish(router)
