"""Run saved gestures without importing or initializing Qt."""

import json
import os
import signal
import sys
from threading import Event

from reader import Reader
from settings import CONFIG, validate
from touchpad import discover


def selected_pad(settings):
    identity = settings.get("identity")
    matches = [pad for pad in discover() if pad.identity == identity]
    return matches[0] if len(matches) == 1 else None


def main():
    if os.geteuid() == 0:
        raise SystemExit("Запустите PadRim от обычного пользователя.")
    stop = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    settings = validate(json.loads(CONFIG.read_text()))
    # udev may still be applying permissions when the session starts.
    for _ in range(30):
        pad = selected_pad(settings)
        if pad and os.access(pad.path, os.R_OK):
            break
        if stop.wait(1):
            return 0
    else:
        raise SystemExit(
            "Тачпад недоступен. Откройте PadRim и проверьте выбор устройства."
        )
    reader = Reader(pad.path, settings, True, pad)
    reader.monitor = False
    reader.start()
    try:
        while reader.is_alive() and not stop.wait(1):
            if reader.error:
                print(reader.error, file=sys.stderr, flush=True)
                reader.error = ""
    finally:
        reader.stop()
        reader.join()
    if not stop.is_set():
        raise SystemExit(reader.error or "Соединение с тачпадом завершено.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
