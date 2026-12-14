#!/usr/bin/env python3
"""Local controller for Android Emulator."""
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import tempfile
import zipfile

ASSETS = Path(__file__).resolve().parent
ROOT = ASSETS.parent


def data_directory():
    explicit = os.environ.get("POCKETDESK_DATA_HOME")
    if explicit:
        return Path(explicit).expanduser().resolve()
    legacy = ROOT / ".data"
    xdg = Path(os.environ.get("XDG_DATA_HOME", ""))
    base = xdg if xdg.is_absolute() else Path.home() / ".local/share"
    user_data = base / "pocketdesk"
    if user_data.exists():
        return user_data
    # A source checkout keeps working with data stored next to it.
    registry = legacy / "devices.json"
    if registry.is_file() and registry.stat().st_uid == os.getuid():
        return legacy
    return user_data


SYSTEM_ROOT = Path("/usr/lib/pocketdesk")
DATA = data_directory()
AVDS = DATA / "avd"
SDK = Path(os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
           or Path.home() / "Android/Sdk").expanduser().resolve()
EMU = SDK / "emulator/emulator"
ADB = SDK / "platform-tools/adb"
ENV = dict(os.environ, ANDROID_HOME=str(SDK), ANDROID_SDK_ROOT=str(SDK),
           ANDROID_AVD_HOME=str(AVDS), ANDROID_EMULATOR_HOME=str(DATA / "emulator"))
PROFILES = {p.stem: json.loads(p.read_text()) for p in sorted((ASSETS / "profiles").glob("*.json"))}
NAMES = {key: profile["name"] for key, profile in PROFILES.items()}
PACKAGE = re.compile(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+")
HOST = "127.0.0.1"
ORIENTATIONS = {"portrait": "0", "landscape": "1"}
GPU_MODES = {"auto": "Automatic", "host": "Host GPU", "software": "Software"}
AUDIO_BACKENDS = {"auto": "Automatic", "pa": "PipeWire / PulseAudio", "alsa": "ALSA"}
MAX_DISPLAY_EDGE = 2560
RESOLUTION_MODES = {"native": ("Device native", 0), "hd": ("1280 px", 1280),
                    "full": ("1920 px", 1920), "high": ("2560 px", 2560)}
UI_SCALES = {"wide": ("More room (67 %)", 2 / 3), "compact": ("Compact (85 %)", .85),
             "normal": ("Normal (100 %)", 1), "large": ("Large (115 %)", 1.15)}


def scaled_dimensions(width, height, limit, upscale=False):
    ratio = limit / max(width, height)
    if not upscale:
        ratio = min(1, ratio)
    return max(2, round(width * ratio / 2) * 2), max(2, round(height * ratio / 2) * 2)


def select_audio_backend(preference, env):
    audio_env = dict(env)
    runtime = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    native = runtime / "pulse" / "native"
    if not audio_env.get("PULSE_SERVER") and native.is_socket():
        audio_env["PULSE_SERVER"] = f"unix:{native}"
    backend = preference
    pulse_status = ""
    if preference in ("auto", "pa"):
        pactl = shutil.which("pactl")
        if pactl:
            try:
                probe = subprocess.run([pactl, "info"], env=audio_env, capture_output=True,
                                       timeout=2, check=False)
                pulse_status = "connected" if probe.returncode == 0 else "unreachable"
            except (OSError, subprocess.TimeoutExpired):
                pulse_status = "unreachable"
        else:
            pulse_status = "not tested (pactl is not installed)"
        if preference == "auto":
            backend = "pa" if pulse_status == "connected" or (not pactl and audio_env.get("PULSE_SERVER")) else "alsa"
    audio_env["QEMU_AUDIO_DRV"] = backend
    audio_env.pop("QEMU_AUDIO_OUT_DRV", None)
    audio_env.pop("QEMU_AUDIO_IN_DRV", None)
    return backend, audio_env, pulse_status

def display_dimensions(window):
    match = re.search(r"\bcur=(\d+)x(\d+)", window)
    return tuple(map(int, match.groups())) if match else None


class StudioError(Exception):
    pass


def output(args, timeout=30, stdin=None):
    result = subprocess.run(args, input=stdin, env=ENV, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    if result.returncode or re.search(r"(?m)^(KO:|Error:|Failure)", result.stdout):
        raise StudioError(result.stdout.strip() or f"Error {result.returncode} running {Path(args[0]).name}")
    return result.stdout.strip()


def images():
    abi = {"x86_64": "x86_64", "aarch64": "arm64-v8a"}.get(platform.machine())
    entries = SDK.glob("system-images/android-*/*/*/system.img")
    return sorted(";".join(p.parent.relative_to(SDK).parts) for p in entries if p.parent.name == abi)


def sdk_tool(name):
    choices = [SDK / "cmdline-tools/latest/bin" / name]
    choices.extend(sorted(SDK.glob(f"cmdline-tools/*/bin/{name}"), reverse=True))
    tool = next((p for p in choices if p.is_file()), None)
    if tool is None:
        raise StudioError(f"Install the Android SDK Command-line Tools to use {name}.")
    return tool


def free_port(reserved=()):
    for port in range(5554, 5683, 2):
        if port in reserved:
            continue
        with socket.socket() as console, socket.socket() as adb:
            try:
                console.bind((HOST, port))
                adb.bind((HOST, port + 1))
            except OSError:
                continue
            return port
    raise StudioError("No free ports for Android Emulator.")


def desktop_command(*arguments):
    def quote(value):
        escaped = str(value).replace("%", "%%")
        for char in ('\\', '"', '$', chr(96)):
            escaped = escaped.replace(char, '\\' + char)
        return '"' + escaped.replace('\\', '\\\\') + '"'

    if ROOT == SYSTEM_ROOT:
        return " ".join(["pocketdesk", *map(quote, arguments)])
    return " ".join(map(quote, [sys.executable, ROOT / "desktop.py", *arguments]))


def applications_directory():
    configured = Path(os.environ.get("XDG_DATA_HOME", ""))
    base = configured if configured.is_absolute() else Path.home() / ".local/share"
    return base / "applications"


def install_desktop_entry(name, contents):
    directory = applications_directory()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(contents)
            file.close()
            temporary.chmod(0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    return str(path)


def install_pocketdesk():
    return install_desktop_entry(
        "io.pocketdesk.Pocketdesk.desktop",
        "[Desktop Entry]\nType=Application\nName=Pocketdesk\n"
        "Comment=Run Android and manage APK apps\n"
        f"Exec={desktop_command()}\nIcon=io.pocketdesk.Pocketdesk\nTerminal=false\n"
        "Categories=System;Emulator;\nStartupWMClass=io.pocketdesk.Pocketdesk\n",
    )


class Studio:
    def __init__(self, shared=None):
        self.lock = threading.RLock()
        self.process = None
        self.serial = None
        self.active = None
        self.error = ""
        self.log = DATA / "emulator.log"
        self.ready = False
        self.launching = False
        self.started_at = None
        self.ready_event = threading.Event()
        self.boot_mode = ""
        self.checkpoint_path = None
        self.checkpoint_signature = None
        self.milestones = {}
        self.phase = ""
        self.renderer = ""
        self.microphone = False
        self.audio_enabled = False
        self.audio_backend = ""
        self.pulse_status = ""
        self.options_path = DATA / "options.json"
        self.registry = DATA / "devices.json"
        if shared is None:
            self.settings_lock = threading.RLock()
            self.launch_lock = threading.Lock()
            self.sessions = {}
            self.options = json.loads(self.options_path.read_text()) if self.options_path.is_file() else {}
            self.devices = json.loads(self.registry.read_text()) if self.registry.exists() else {}
            try:
                self.accel = output([EMU, "-accel-check"])
            except (OSError, StudioError, subprocess.TimeoutExpired) as exc:
                self.accel = str(exc)
        else:
            self.settings_lock = shared.settings_lock
            self.launch_lock = shared.launch_lock
            self.sessions = shared.sessions
            self.options = shared.options
            self.devices = shared.devices
            self.accel = shared.accel
        self.gpu_mode = self.options.get("gpu_mode", "auto")
        self.accelerated = self.accel.splitlines()[1:2] == ["0"]

    def mark(self, phase):
        self.phase = phase
        if self.started_at is not None:
            self.milestones.setdefault(phase, time.monotonic() - self.started_at)

    def set_option(self, key, value):
        with self.settings_lock:
            options = dict(self.options, **{key: value})
            temp = self.options_path.with_suffix(".tmp")
            temp.write_text(json.dumps(options, indent=2))
            temp.replace(self.options_path)
            self.options[key] = value

    def persist(self):
        with self.settings_lock:
            temp = self.registry.with_suffix(".tmp")
            temp.write_text(json.dumps(self.devices.copy(), indent=2, ensure_ascii=False))
            temp.replace(self.registry)

    def alive(self):
        return self.process is not None and self.process.poll() is None

    def adb(self, *args, timeout=30):
        if not self.alive():
            raise StudioError("Start a device first.")
        return output([ADB, "-s", self.serial, *args], timeout)

    def status(self):
        running = self.alive()
        if self.process is not None and not running and self.process.returncode and not self.error:
            self.error = self.log_tail()
        return {
            "profiles": [dict(p, name=NAMES[key]) for key, p in PROFILES.items()],
            "images": images(), "devices": self.devices.copy(), "accelerated": self.accelerated,
            "acceleration": self.accel, "sdk": str(SDK), "sdk_ready": EMU.is_file() and ADB.is_file(),
            "active": self.active if running else None, "ready": running and self.ready,
            "error": self.error,
        }

    def log_tail(self):
        return "\n".join(self.log.read_text(errors="replace").splitlines()[-12:]) if self.log.exists() else ""

    def create(self, data, *, key=None):
        profile = data.get("profile")
        image = data.get("image")
        name = data.get("name", "").strip()
        if profile not in PROFILES or image not in images() or not 1 <= len(name) <= 64:
            raise StudioError("Enter a name, a model and an installed Android image.")
        key = key or "studio_" + secrets.token_hex(5)
        if not re.fullmatch(r"studio_[0-9a-f]{10}", key) or key in self.devices:
            raise StudioError("The device identifier is not available.")
        path = AVDS / f"{key}.avd"
        output([sdk_tool("avdmanager"), "create", "avd", "-n", key, "-k", image,
                "-p", path], timeout=120, stdin="no\n")
        config = path / "config.ini"
        props = dict(line.split("=", 1) for line in config.read_text().splitlines() if "=" in line)
        p = PROFILES[profile]
        mode = data.get("orientation", p["defaultOrientation"])
        props.update({"hw.lcd.width": p["width"], "hw.lcd.height": p["height"],
                      "hw.lcd.density": p["dpi"], "hw.cpu.ncore": min(4, os.cpu_count() or 2),
                      "hw.ramSize": 3072, "hw.keyboard": "yes", "hw.gpu.enabled": "yes",
                      "hw.initialOrientation": mode,
                      "skin.dynamic": "yes"})
        config.write_text("".join(f"{k}={v}\n" for k, v in props.items()))
        self.devices[key] = {"name": name, "profile": profile, "image": image,
                             "snapshots": [], "apps": {}, "orientation": mode}
        self.persist()
        return {"device": key}

    def start(self, key, snapshot="", software=False, cold=False):
        with self.launch_lock:
            running = {device: session for device, session in self.sessions.items() if session.alive()}
            self.sessions.clear()
            self.sessions.update(running)
            if key in running and running[key] is not self:
                raise StudioError("The device is already open in another window.")
            occupied = {int(session.serial.rsplit("-", 1)[1]) for session in running.values()}
            self.start_process(key, snapshot, software, cold, occupied)
            self.sessions[key] = self

    def start_process(self, key, snapshot, software, cold, occupied):
        if key not in self.devices:
            raise StudioError("Select a saved device.")
        if self.alive():
            if self.active == key and not snapshot and not cold:
                return
            raise StudioError("Stop the current device before starting another or restoring an image.")
        if snapshot and snapshot not in self.devices[key]["snapshots"]:
            raise StudioError("The saved image does not exist.")
        if not self.accelerated and not software:
            raise StudioError("KVM is not available. Enable it or choose software boot.")
        port = free_port(occupied)
        self.gpu_mode = self.options.get("gpu_mode", "auto")
        args = [EMU, "-avd", key, "-port", str(port), "-gpu", self.gpu_mode,
                "-no-metrics", "-no-boot-anim"]
        audio_enabled = self.options.get("audio_enabled", True)
        if not audio_enabled:
            args.append("-no-audio")
        env = dict(os.environ, **{key: ENV[key] for key in
                   ("ANDROID_HOME", "ANDROID_SDK_ROOT", "ANDROID_AVD_HOME", "ANDROID_EMULATOR_HOME")})
        # The Linux headless executable can ship without PulseAudio support.
        # Keep the regular engine hidden while GTK owns the visible window.
        engine_window = "-qt-hide-window" if audio_enabled and (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")) else "-no-window"
        args.append(engine_window)
        backend, pulse_status = "", ""
        if audio_enabled:
            backend, env, pulse_status = select_audio_backend(self.options.get("audio_backend", "auto"), env)
        if not self.accelerated:
            args += ["-accel", "off"]
            env["ANDROID_I_WANT_MY_TCG"] = "yes"
        avd = AVDS / f"{key}.avd"
        checkpoint = avd / "pocketdesk-quickboot.json"
        emulator = EMU.stat()
        signature = {"emulator": [emulator.st_size, emulator.st_mtime_ns], "gpu": self.gpu_mode,
                     "audio": backend, "engine_window": engine_window, "kvm": self.accelerated}
        try:
            previous = json.loads(checkpoint.read_text())
        except (OSError, ValueError):
            previous = None
        resumable = previous == signature and (avd / "snapshots/default_boot/snapshot.pb").is_file()
        # A session that exits unexpectedly must never reopen an older RAM/disk snapshot.
        checkpoint.unlink(missing_ok=True)
        if snapshot:
            args += ["-snapshot", snapshot, "-no-snapshot-save", "-force-snapshot-load"]
            self.boot_mode = "Restoring image"
        elif resumable and not cold:
            self.boot_mode = "Resuming Android"
        else:
            args.append("-no-snapshot-load")
            self.boot_mode = "Booting Android"
        self.started_at = time.monotonic()
        self.milestones = {}
        self.renderer = ""
        self.mark(self.boot_mode)
        self.ready_event.clear()
        self.log = DATA / f"{key}.log"
        with self.log.open("w") as log:
            self.process = subprocess.Popen(args, env=env, stdout=log, stderr=subprocess.STDOUT)
        self.active, self.serial, self.error, self.ready = key, f"emulator-{port}", "", False
        self.microphone = False
        self.audio_enabled = audio_enabled
        self.audio_backend, self.pulse_status = backend, pulse_status
        self.checkpoint_path = checkpoint
        self.checkpoint_signature = None if snapshot else signature
        threading.Thread(target=self.monitor, args=(self.process, self.serial), daemon=True).start()

    def monitor(self, process, serial):
        while process.poll() is None:
            try:
                if output([ADB, "-s", serial, "shell", "getprop", "sys.boot_completed"], 5) == "1":
                    with self.lock:
                        if self.process is process and self.alive():
                            self.mark("Android ready")
                            try:
                                self.adb("shell", "settings", "put", "secure",
                                         "show_ime_with_hard_keyboard", "0", timeout=3)
                            except (StudioError, OSError, subprocess.TimeoutExpired):
                                pass
                            try:
                                resolution = self.devices[self.active].get("resolution", "native")
                                self.apply_resolution(resolution)
                            except (StudioError, OSError, subprocess.TimeoutExpired) as exc:
                                self.error = f"Could not apply the saved resolution. {exc}"
                            try:
                                mode = self.preferred_orientation(self.active)
                                self.apply_orientation(mode)
                                if not self.launching:
                                    self.observe_orientation(mode)
                            except (StudioError, OSError, subprocess.TimeoutExpired) as exc:
                                self.error = f"Could not apply the saved orientation. {exc}"
                            self.ready = True
                            self.ready_event.set()
                            threading.Thread(target=self.read_renderer, args=(process, serial), daemon=True).start()
                    return
            except (OSError, StudioError, subprocess.TimeoutExpired):
                pass
            time.sleep(.1)
        self.ready_event.set()

    def stop(self):
        if not self.alive():
            return
        process = self.process
        path = self.checkpoint_path
        checkpoint = path.parent / "snapshots/default_boot/snapshot.pb" if path else None
        before = checkpoint.stat().st_mtime_ns if checkpoint and checkpoint.is_file() else None
        if self.ready and self.microphone:
            try:
                self.action("microphone", {"enabled": False})
            except (StudioError, OSError, subprocess.TimeoutExpired) as exc:
                self.error = f"Could not turn off the microphone before closing. {exc}"
        self.mark("Saving quick boot" if self.ready and self.checkpoint_signature else "Closing Android")
        if self.ready:
            # Quick-boot keeps unwritten pages only in the RAM snapshot, so a
            # later cold boot would lose them. Flush them to the disk first.
            try:
                self.adb("shell", "sync", timeout=15)
            except (StudioError, OSError, subprocess.TimeoutExpired):
                pass
        try:
            self.adb("emu", "kill", timeout=8)
        except (StudioError, OSError, subprocess.TimeoutExpired):
            if process.poll() is None:
                process.terminate()
        try:
            process.wait(timeout=45)
        except subprocess.TimeoutExpired as exc:
            raise StudioError("Android is still shutting down. Check the log if it takes too long.") from exc
        if (self.checkpoint_signature and process.returncode == 0 and checkpoint and checkpoint.is_file()
                and (checkpoint.stat().st_mtime_ns != before or self.skipped_short_save())):
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(self.checkpoint_signature))
            temp.replace(path)

    def skipped_short_save(self):
        """Tell whether the engine skipped saving because the session was very short.

        The snapshot it loaded stays consistent with the disk in that case, so it
        can be resumed again instead of forcing a slow cold boot.
        """
        try:
            with self.log.open("rb") as file:
                file.seek(max(0, self.log.stat().st_size - 65536))
                tail = file.read().decode(errors="replace")
        except OSError:
            return False
        return "Not saving state: emulator ran for just" in tail

    def read_media_volume(self, *flags):
        reply = self.adb("shell", "cmd", "media_session", "volume", "--stream", "3", *flags, timeout=4)
        match = re.search(r"volume is\s+(\d+)\s+in range\s*\[\s*(\d+)\s*\.\.\s*(\d+)\s*\]", reply, re.I)
        if not match:
            raise StudioError("Android did not report the media volume level.")
        return tuple(map(int, match.groups()))

    def media_volume(self, value=None):
        if value is None:
            return self.read_media_volume("--get")
        current = self.read_media_volume("--set", str(value), "--get")
        # Android 14 images ignore --set. Fall back to the volume keys, whose
        # first press may only reveal the volume panel, so allow a few extra.
        presses, allowed = 0, min(20, abs(value - current[0]) + 3)
        while current[0] != value and presses < allowed:
            self.adb("shell", "input", "keyevent", "24" if current[0] < value else "25", timeout=4)
            presses += 1
            time.sleep(.12)
            current = self.read_media_volume("--get")
        return current

    def read_renderer(self, process, serial):
        try:
            info = output([ADB, "-s", serial, "shell", "dumpsys", "SurfaceFlinger"], 5)
        except (OSError, StudioError, subprocess.TimeoutExpired):
            return
        line = next((line.strip() for line in info.splitlines() if line.strip().startswith("GLES:")), "")
        if self.process is process:
            self.renderer = line

    def require_ready(self):
        if not self.ready or not self.alive():
            raise StudioError("Wait for Android to finish booting.")

    def preferred_ui_scale(self, key):
        device = self.devices.get(key, {})
        return device.get("ui_scale", "normal")

    def apply_resolution(self, mode, ui_scale=None):
        if mode not in RESOLUTION_MODES:
            raise StudioError("Invalid resolution.")
        if ui_scale is None:
            ui_scale = self.preferred_ui_scale(self.active)
        if ui_scale not in UI_SCALES:
            raise StudioError("Invalid interface size.")
        limit = RESOLUTION_MODES[mode][1]
        scale = UI_SCALES[ui_scale][1]
        if not limit and scale == 1:
            self.adb("shell", "wm", "size", "reset", timeout=5)
            self.adb("shell", "wm", "density", "reset", timeout=5)
            return
        size = self.adb("shell", "wm", "size", timeout=5)
        match = re.search(r"Physical size:\s*(\d+)x(\d+)", size)
        if not match:
            raise StudioError("Android did not report the device's physical resolution.")
        physical = tuple(map(int, match.groups()))
        width, height = scaled_dimensions(*physical, limit, upscale=True) if limit else physical
        reported_density = self.adb("shell", "wm", "density", timeout=5)
        density = re.search(r"Physical density:\s*(\d+)", reported_density)
        if not density:
            raise StudioError("Android did not report the device's physical density.")
        previous = re.search(r"Override density:\s*(\d+)", reported_density)
        target = max(72, round(int(density[1]) * max(width, height) / max(physical) * scale))
        self.adb("shell", "wm", "density", str(target), timeout=5)
        try:
            self.adb("shell", "wm", "size", f"{width}x{height}" if limit else "reset", timeout=5)
        except (StudioError, OSError, subprocess.TimeoutExpired):
            self.adb("shell", "wm", "density", previous[1] if previous else "reset", timeout=5)
            raise

    def audio_failure(self):
        if not self.log.is_file():
            return ""
        with self.log.open("rb") as file:
            file.seek(max(0, self.log.stat().st_size - 65536))
            tail = file.read().decode(errors="replace")
        pattern = r"could not init .*audio driver|pulseaudio: failed|alsa: (?:failed|could not)|audio: .*failed"
        return next((line for line in reversed(tail.splitlines()) if re.search(pattern, line, re.I)), "")

    def preferred_orientation(self, key):
        device = self.devices[key]
        if "orientation" in device:
            return device["orientation"]
        config = AVDS / f"{key}.avd" / "config.ini"
        if config.is_file():
            match = re.search(r"(?m)^hw\.initialOrientation\s*=\s*(portrait|landscape)\s*$",
                              config.read_text())
            if match:
                return match[1]
        return "landscape" if device.get("example") else PROFILES[device["profile"]]["defaultOrientation"]

    def observe_orientation(self, mode):
        # Android can finish the window rotation after the lock command returns.
        until = time.monotonic() + 1.0
        while True:
            dimensions = display_dimensions(self.adb("shell", "dumpsys", "window", "displays", timeout=2))
            if not dimensions:
                return {"orientation": None}
            actual = "landscape" if dimensions[0] > dimensions[1] else "portrait"
            if actual == mode or time.monotonic() >= until:
                return {"orientation": actual}
            time.sleep(.15)

    def apply_orientation(self, mode):
        rotation = ORIENTATIONS[mode]
        try:
            self.adb("shell", "wm", "user-rotation", "lock", rotation, timeout=5)
        except StudioError:
            self.adb("shell", "settings", "put", "system", "accelerometer_rotation", "0", timeout=5)
            self.adb("shell", "settings", "put", "system", "user_rotation", rotation, timeout=5)

    def inspect_apk(self, path):
        if path.stat().st_size > 1024**3:
            raise StudioError("The APK exceeds the 1 GB limit.")
        if not zipfile.is_zipfile(path):
            raise StudioError("The file is not a valid APK.")
        with zipfile.ZipFile(path) as archive:
            if "AndroidManifest.xml" not in archive.namelist():
                raise StudioError("The APK does not contain AndroidManifest.xml.")
        aapts = sorted(SDK.glob("build-tools/*/aapt"), reverse=True)
        if not aapts:
            raise StudioError("Install the Android SDK Build-Tools to identify the APK.")
        details = output([aapts[0], "dump", "badging", path])
        matched = re.search(r"(?m)^package: name='([^']+)'", details)
        if not matched or not PACKAGE.fullmatch(matched[1]):
            raise StudioError("Could not identify the Android package.")
        label = re.search(r"(?m)^application-label:'(.*)'$", details)
        return matched[1], label[1] if label else path.stem

    def install(self, path, filename=None):
        self.require_ready()
        package, label = self.inspect_apk(path)
        result = self.adb("install", "-r", path, timeout=300)
        if "Success" not in result.splitlines():
            raise StudioError(result)
        self.devices[self.active]["apps"][package] = label or filename or package
        self.persist()
        return {"package": package}

    def open_app(self, package):
        self.require_ready()
        if package not in self.devices[self.active]["apps"]:
            raise StudioError("Select an installed app from the panel.")
        component = self.adb("shell", "cmd", "package", "resolve-activity", "--brief",
                             "-a", "android.intent.action.MAIN",
                             "-c", "android.intent.category.LAUNCHER", package).splitlines()
        activity = component[-1] if component else ""
        if not re.fullmatch(re.escape(package) + r"/[.A-Za-z0-9_\$]+", activity):
            raise StudioError("The app has no launch activity available in this state.")
        self.adb("shell", "am", "start", "-n", activity)

    def action(self, action, data):
        if action == "create":
            return self.create(data)
        if action in ("start", "launch"):
            key = data.get("device")
            package = data.get("package")
            device = self.devices.get(key, {})
            if action == "launch" and package not in device.get("apps", {}):
                raise StudioError("The launcher's app is not installed on the device.")
            software = data.get("software", device.get("software", False))
            self.start(key, data.get("snapshot", ""), software, data.get("cold", False))
            if device.get("software", False) != software:
                device["software"] = software
                self.persist()
            if action == "launch":
                self.launching = True
                threading.Thread(target=self.launch_when_ready,
                                 args=(self.process, package),
                                 daemon=True).start()
                return {"name": device["apps"][package]}
            return {}
        if action == "stop":
            self.stop()
            return {}
        if action == "shortcut":
            return {"path": self.shortcut(data)}
        if action == "install_pocketdesk":
            return {"path": install_pocketdesk()}
        self.require_ready()
        if action == "volume":
            value = data.get("value")
            return self.media_volume(None if value is None else int(value))
        if action == "microphone":
            enabled = data.get("enabled") is True
            if enabled and not self.audio_enabled:
                raise StudioError("Turn on sound and restart the device to use the microphone.")
            reply = self.adb("emu", "avd", "hostmicon" if enabled else "hostmicoff", timeout=5)
            if "OK" not in reply.splitlines():
                raise StudioError(reply or "The engine did not confirm the microphone change.")
            self.microphone = enabled
            return {}
        if action == "resolution":
            mode = data.get("mode")
            self.apply_resolution(mode)
            self.devices[self.active]["resolution"] = mode
            self.persist()
            return {}
        if action == "ui_scale":
            mode = data.get("mode")
            device = self.devices[self.active]
            self.apply_resolution(device.get("resolution", "native"), mode)
            device["ui_scale"] = mode
            self.persist()
            return {}
        if action == "orientation":
            mode = data.get("mode")
            if mode not in ORIENTATIONS:
                raise StudioError("Invalid orientation.")
            self.apply_orientation(mode)
            self.devices[self.active]["orientation"] = mode
            self.persist()
            return self.observe_orientation(mode)
        elif action == "save":
            name = data.get("name", "")
            if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}", name) or name == "default_boot":
                raise StudioError("Use 1 to 40 letters, numbers, hyphens or underscores.")
            snapshots = self.devices[self.active]["snapshots"]
            if name in snapshots:
                raise StudioError("An image with that name already exists.")
            self.adb("emu", "avd", "snapshot", "save", name, timeout=180)
            snapshots.append(name)
            self.persist()
        elif action == "open":
            self.open_app(data.get("package"))
        else:
            raise StudioError("Unknown action.")
        return {}

    def launch_when_ready(self, process, package):
        try:
            self.wait_and_open(process, package)
        finally:
            self.launching = False

    def wait_and_open(self, process, package):
        until = time.monotonic() + 300
        while time.monotonic() < until:
            with self.lock:
                if self.process is not process or not self.alive():
                    return
                if self.ready:
                    try:
                        self.mark("Opening the app")
                        self.open_app(package)
                        self.mark("App started")
                    except (StudioError, OSError, subprocess.TimeoutExpired) as exc:
                        self.error = str(exc)
                    return
            self.ready_event.wait(1)
        self.error = "Android did not finish booting in time to open the app."

    def shortcut(self, data):
        key, package = data.get("device"), data.get("package")
        device = self.devices.get(key, {})
        if package not in device.get("apps", {}):
            raise StudioError("Select an installed app.")
        command = desktop_command("--app", key, package)
        name = " ".join(device["apps"][package].split()).replace("\\", "\\\\")
        icon = data.get("icon") or "applications-other"
        contents = (f"[Desktop Entry]\nType=Application\nName={name}\n"
                    f"Exec={command}\nIcon={icon}\nTerminal=false\nCategories=System;Emulator;\n"
                    "StartupWMClass=io.pocketdesk.Pocketdesk\n")
        return install_desktop_entry(f"io.pocketdesk.Pocketdesk.{key}-{package}.desktop", contents)
