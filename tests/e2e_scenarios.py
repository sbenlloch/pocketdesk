"""Real-emulator scenarios, run in a subprocess with an isolated data home.

Usage: POCKETDESK_DATA_HOME=/tmp/x python3 tests/e2e_scenarios.py persistence|devices
Prints one JSON object. Needs KVM and an installed Android system image.
"""

import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pocketdesk import studio  # noqa: E402

MARKER = "/data/local/tmp/pocketdesk-marker.txt"
BOOT_TIMEOUT = 300


def boot(controller, key, **kwargs):
    started = time.monotonic()
    controller.start(key, **kwargs)
    ready = controller.ready_event.wait(BOOT_TIMEOUT) and controller.ready
    return {"mode": controller.boot_mode, "ready": bool(ready),
            "seconds": round(time.monotonic() - started, 1)}


def timed_stop(controller):
    started = time.monotonic()
    controller.stop()
    return round(time.monotonic() - started, 1)


def create(controller, name):
    image = studio.images()[0]
    return controller.create({"profile": "compact", "image": image, "name": name})["device"]


def persistence():
    controller = studio.Studio()
    key = create(controller, "persistence")
    result = {"cold": boot(controller, key)}
    controller.adb("shell", f"echo kept > {MARKER} && settings put global pocketdesk_marker 42")
    result["stop"] = timed_stop(controller)
    result["resume"] = boot(controller, key)
    result["after_resume"] = [controller.adb("shell", "cat", MARKER),
                              controller.adb("shell", "settings", "get", "global", "pocketdesk_marker")]
    result["stop_again"] = timed_stop(controller)
    result["forced_cold"] = boot(controller, key, cold=True)
    result["after_cold"] = controller.adb("shell", "cat", MARKER)
    timed_stop(controller)
    return result


def devices():
    first = studio.Studio()
    key_a, key_b = create(first, "device-a"), create(first, "device-b")
    second = studio.Studio(first)
    result = {"a": boot(first, key_a), "b": boot(second, key_b)}
    first.adb("shell", f"echo a > {MARKER}")
    second.adb("shell", f"echo b > {MARKER}")
    result["serials"] = [first.serial, second.serial]
    timed_stop(first)
    result["b_alive_after_a_stops"] = second.alive()
    result["b_marker"] = second.adb("shell", "cat", MARKER)
    result["b_boot_completed"] = second.adb("shell", "getprop", "sys.boot_completed")
    timed_stop(second)
    return result


def audio():
    import shutil
    controller = studio.Studio()
    key = create(controller, "audio")
    result = {"boot": boot(controller, key)}
    controller.adb("shell", "cmd", "media_session", "volume", "--stream", "3", "--set", "5")
    before = controller.media_volume()
    changed = controller.media_volume(min(before[2], before[0] + 3) if before[0] < before[2] else 0)
    result.update(volume_before=list(before), volume_after=list(changed), backend=controller.audio_backend,
                  failure=controller.audio_failure())
    pactl = shutil.which("pactl")
    if pactl:
        listing = studio.subprocess.run([pactl, "list", "sink-inputs"], capture_output=True, text=True)
        result["sink_inputs"] = listing.stdout.count("Sink Input #")
        result["pulse_status"] = controller.pulse_status
    timed_stop(controller)
    return result


def launches():
    controller = studio.Studio()
    key = create(controller, "launcher")
    controller.devices[key]["apps"]["com.android.settings"] = "Settings"
    controller.persist()
    runs = []
    for _ in range(4):
        started = time.monotonic()
        controller.action("launch", {"device": key, "package": "com.android.settings"})
        while "App started" not in controller.milestones and time.monotonic() - started < 120:
            time.sleep(0.02)
        runs.append({"mode": controller.boot_mode, "seconds": round(time.monotonic() - started, 1),
                     "opened": "App started" in controller.milestones})
        controller.stop()
    return {"runs": runs}


if __name__ == "__main__":
    for folder in ("avd", "emulator"):
        (studio.DATA / folder).mkdir(parents=True, exist_ok=True)
    print(json.dumps({"persistence": persistence, "devices": devices, "launches": launches, "audio": audio}[sys.argv[1]]()))
