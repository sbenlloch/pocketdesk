"""Decode the emulator's Android framebuffer and send desktop input."""
import os
import re
import shlex
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .studio import ADB, ENV, MAX_DISPLAY_EDGE, StudioError, display_dimensions, output, scaled_dimensions

VIDEO_MODES = {
    "Adaptive": (MAX_DISPLAY_EDGE, 14_000_000),
    "Smooth": (960, 3_000_000),
    "Balanced": (1280, 5_000_000),
    "Detail": (1600, 8_000_000),
    "High definition": (2560, 14_000_000),
}


def capture_limit(size, limit, viewport):
    if not viewport or not size:
        return limit
    ratio = min(viewport[0] / size[0], viewport[1] / size[1], 1)
    return min(limit, max(320, round(max(size) * ratio)))


class Display:
    def __init__(self, on_frame=None):
        self.lock = threading.Lock()
        self.frame = None
        self.session = None
        self.input = ThreadPoolExecutor(max_workers=1)
        self.ffmpeg = shutil.which("ffmpeg")
        self.on_frame = on_frame
        self.notification_pending = False

    def connect(self, serial, mode="Balanced", hardware_decode=False, viewport=None):
        self.disconnect()
        if not self.ffmpeg:
            raise StudioError("Install FFmpeg to show Android in the window.")
        session = ScreenSession(serial, *VIDEO_MODES[mode])
        session.viewport = viewport
        if hardware_decode:
            session.render_node = next((str(node) for node in sorted(Path("/dev/dri").glob("renderD*"))
                                        if os.access(node, os.R_OK | os.W_OK)), None)
            session.decoder = "Testing VA-API" if session.render_node else "CPU · no accessible VA-API device"
        self.session = session
        threading.Thread(target=self.stream, args=(session,), daemon=True).start()
        threading.Thread(target=self.watch_geometry, args=(session,), daemon=True).start()

    def disconnect(self):
        session, self.session = self.session, None
        if session:
            with session.lock:
                session.stopped.set()
                for process in session.processes:
                    if process.poll() is None:
                        process.terminate()
                if session.shell:
                    shell = session.shell
                    if shell.poll() is None:
                        shell.terminate()
                    threading.Thread(target=self.close_input, args=(shell,), daemon=True).start()
        with self.lock:
            self.frame = None

    def take_frame(self):
        with self.lock:
            self.notification_pending = False
            return self.frame

    @staticmethod
    def close_input(shell):
        try:
            shell.wait(timeout=2)
        except subprocess.TimeoutExpired:
            shell.kill()
            shell.wait()
        try:
            shell.stdin.close()
        except OSError:
            pass

    def stream(self, session):
        while self.session is session:
            try:
                self.decode(session)
            except (OSError, ValueError, StudioError, subprocess.TimeoutExpired) as exc:
                session.error = str(exc)
            if self.session is session:
                session.stopped.wait(.15 if session.received_frame else .7)

    @staticmethod
    def geometry(serial):
        return display_dimensions(output([ADB, "-s", serial, "shell", "dumpsys", "window", "displays"], 3))

    def watch_geometry(self, session):
        while not session.stopped.wait(.8):
            try:
                geometry = self.geometry(session.serial)
            except (OSError, StudioError, subprocess.TimeoutExpired):
                continue
            with session.lock:
                if session.stopped.is_set():
                    return
                if geometry and session.geometry and geometry != session.geometry:
                    session.geometry = geometry
                    session.reorienting = True
                    for process in session.processes:
                        if process.poll() is None:
                            process.terminate()

    def decode(self, session):
        current = self.geometry(session.serial)
        if session.size is None:
            size = output([ADB, "-s", session.serial, "shell", "wm", "size"], 5)
            matches = re.findall(r"(\d+)x(\d+)", size)
            if not matches and current is None:
                raise StudioError("Android did not report the screen size.")
            session.size = tuple(map(int, matches[-1])) if matches else current
            try:
                help_text = output([ADB, "-s", session.serial, "shell", "screenrecord", "--help"], 3)
                if re.search(r"set to 0\s+to remove the time limit", help_text, re.IGNORECASE):
                    session.capture_limit = "0"
            except (OSError, StudioError, subprocess.TimeoutExpired):
                pass
            try:
                input_help = output([ADB, "-s", session.serial, "shell", "input", "--help"], 3)
                session.direct_touch = "motionevent" in input_help
                session.key_combinations = "keycombination" in input_help
            except (OSError, StudioError, subprocess.TimeoutExpired):
                pass
        cap = capture_limit(current or session.size, session.limit, session.viewport)
        args = [ADB, "-s", session.serial, "exec-out", "screenrecord", "--output-format=h264",
                "--bit-rate", str(session.bitrate), "--time-limit", session.capture_limit]
        if current and not session.use_native_size:
            w, h = scaled_dimensions(*current, cap)
            args += ["--size", f"{w}x{h}"]
        args.append("-")
        # Encoders and RGB conversion use even dimensions.
        cap += cap % 2
        filtering = "bicubic" if cap > 1600 else "fast_bilinear"
        scale = (f"scale=w='min(iw,{cap})':h='min(ih,{cap})':"
                 f"force_original_aspect_ratio=decrease:force_divisible_by=2:flags={filtering}")
        recorder = decoder = None
        received_frame = False
        try:
            with session.lock:
                if session.stopped.is_set():
                    return
                session.geometry = current
                session.reorienting = False
                recorder = subprocess.Popen(
                    args,
                    env=ENV, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                )
                session.processes.append(recorder)
                hw = ["-hwaccel", "vaapi", "-hwaccel_device", session.render_node] if session.render_node else []
                decoder = subprocess.Popen(
                    [self.ffmpeg, "-nostdin", "-loglevel", "error", "-probesize", "4096",
                     "-analyzeduration", "0", "-flags", "low_delay", "-threads", "1",
                     *hw, "-f", "h264", "-i", "pipe:0", "-vf", scale,
                     "-an", "-threads", "1", "-c:v", "ppm", "-f", "image2pipe", "pipe:1"],
                    stdin=recorder.stdout, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                )
                session.processes.append(decoder)
                recorder.stdout.close()
            while self.session is session and decoder.stdout.readline().strip() == b"P6":
                width, height = map(int, decoder.stdout.readline().split())
                if not 0 < width <= cap or not 0 < height <= cap or decoder.stdout.readline().strip() != b"255":
                    raise StudioError("The viewer received an invalid frame.")
                length = width * height * 3
                pixels = decoder.stdout.read(length)
                if len(pixels) != length:
                    break
                received_frame = True
                session.received_frame = True
                if not session.decoder.startswith("CPU"):
                    session.decoder = "VA-API" if session.render_node else "CPU"
                now = time.monotonic()
                session.first_frame_at = session.first_frame_at or now
                session.frames += 1
                notify = False
                with self.lock:
                    if self.session is session:
                        self.frame = (width, height, pixels)
                        if self.on_frame and not self.notification_pending:
                            self.notification_pending = notify = True
                if notify:
                    self.on_frame()
                session.error = ""
        finally:
            for process in (decoder, recorder):
                if process:
                    if process.poll() is None:
                        process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    if process.stdout:
                        process.stdout.close()
            with session.lock:
                session.processes.clear()
        if self.session is session:
            if not received_frame and not session.reorienting:
                if session.render_node:
                    session.render_node = None
                    session.decoder = "CPU (VA-API unavailable)"
                elif session.capture_limit == "0":
                    session.capture_limit = "180"
                else:
                    session.use_native_size = not session.use_native_size
            session.error = "Reconnecting the Android viewer…"

    def send(self, *args):
        session = self.session
        if session is None:
            return

        def command():
            if self.session is session:
                try:
                    with session.lock:
                        if session.stopped.is_set():
                            return
                        if session.shell is None or session.shell.poll() is not None:
                            session.shell = subprocess.Popen([ADB, "-s", session.serial, "shell", "-T"],
                                env=ENV, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, text=True)
                        shell = session.shell
                    shell.stdin.write(shlex.join(("input", *args)) + "\n")
                    shell.stdin.flush()
                except OSError as exc:
                    session.error = str(exc)

        self.input.submit(command)

    def position(self, x, y, landscape):
        if self.session is None or self.session.size is None:
            return None
        session = self.session
        if session.reorienting:
            return None
        if session.geometry:
            width, height = session.geometry
            if landscape != (width > height):
                return None
        else:
            short, long = sorted(session.size)
            width, height = (long, short) if landscape else (short, long)
        return str(max(0, min(width - 1, int(x * width)))), str(max(0, min(height - 1, int(y * height))))


class ScreenSession:
    def __init__(self, serial, limit=1280, bitrate=5_000_000):
        self.serial = serial
        self.limit = limit
        self.bitrate = bitrate
        self.use_native_size = False
        self.size = None
        self.viewport = None
        self.error = ""
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        self.processes = []
        self.shell = None
        self.geometry = None
        self.reorienting = False
        self.render_node = None
        self.decoder = ""
        self.received_frame = False
        self.first_frame_at = None
        self.frames = 0
        self.capture_limit = "180"
        self.direct_touch = False
        self.key_combinations = False
