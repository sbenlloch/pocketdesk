"""Mocked, hardware-free tests for the launch, audio and storage logic."""

import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import patch

from pocketdesk import display, studio

REPO = Path(__file__).resolve().parents[1]


def run_backend(preference, env, pactl=None, returncode=0):
    """Call select_audio_backend with a fake pactl result."""
    completed = types.SimpleNamespace(returncode=returncode)
    with patch.object(studio.shutil, "which", return_value=pactl), \
            patch.object(studio.subprocess, "run", return_value=completed) as run:
        return studio.select_audio_backend(preference, env), run


class AudioBackendTests(unittest.TestCase):
    ENV = {"XDG_RUNTIME_DIR": "/nonexistent-runtime"}

    def test_manual_alsa_never_probes_pulseaudio(self):
        (backend, env, status), run = run_backend("alsa", self.ENV, "/usr/bin/pactl")
        self.assertEqual((backend, status), ("alsa", ""))
        self.assertEqual(env["QEMU_AUDIO_DRV"], "alsa")
        run.assert_not_called()

    def test_auto_prefers_pulseaudio_when_the_server_answers(self):
        (backend, _, status), _ = run_backend("auto", self.ENV, "/usr/bin/pactl")
        self.assertEqual((backend, status), ("pa", "connected"))

    def test_auto_falls_back_to_alsa_when_the_server_is_unreachable(self):
        (backend, _, status), _ = run_backend("auto", self.ENV, "/usr/bin/pactl", returncode=1)
        self.assertEqual((backend, status), ("alsa", "unreachable"))

    def test_auto_without_pactl_trusts_an_explicit_pulse_server(self):
        env = dict(self.ENV, PULSE_SERVER="unix:/tmp/x")
        (backend, _, status), _ = run_backend("auto", env, None)
        self.assertEqual(backend, "pa")
        self.assertIn("not tested", status)
        (backend, _, _), _ = run_backend("auto", self.ENV, None)
        self.assertEqual(backend, "alsa")

    def test_probe_timeout_counts_as_unreachable(self):
        with patch.object(studio.shutil, "which", return_value="/usr/bin/pactl"), \
                patch.object(studio.subprocess, "run",
                             side_effect=subprocess.TimeoutExpired("pactl", 2)):
            backend, _, status = studio.select_audio_backend("auto", self.ENV)
        self.assertEqual((backend, status), ("alsa", "unreachable"))

    def test_stale_engine_audio_variables_are_removed_and_input_is_untouched(self):
        env = dict(self.ENV, QEMU_AUDIO_OUT_DRV="oss", QEMU_AUDIO_IN_DRV="oss")
        (_, audio_env, _), _ = run_backend("alsa", env)
        self.assertNotIn("QEMU_AUDIO_OUT_DRV", audio_env)
        self.assertNotIn("QEMU_AUDIO_IN_DRV", audio_env)
        self.assertIn("QEMU_AUDIO_OUT_DRV", env)

    def test_native_pulse_socket_is_discovered(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as runtime:
            pulse = Path(runtime, "pulse")
            pulse.mkdir()
            server = socket.socket(socket.AF_UNIX)
            self.addCleanup(server.close)
            server.bind(str(pulse / "native"))
            (_, env, _), _ = run_backend("alsa", {"XDG_RUNTIME_DIR": runtime})
        self.assertEqual(env["PULSE_SERVER"], f"unix:{pulse / 'native'}")


class AudioFailureTests(unittest.TestCase):
    def failure(self, text):
        with tempfile.TemporaryDirectory() as folder:
            log = Path(folder, "emulator.log")
            log.write_text(text)
            return studio.Studio.audio_failure(types.SimpleNamespace(log=log))

    def test_detects_real_engine_audio_errors(self):
        for line in ("emulator: ERROR: could not init pa audio driver",
                     "pulseaudio: failed to connect to server",
                     "alsa: Could not initialize DAC",
                     "audio: Failed to create voice `goldfish_audio_in'"):
            with self.subTest(line=line):
                self.assertEqual(self.failure("boot ok\n" + line + "\nready\n"), line)

    def test_ignores_clean_logs_and_missing_files(self):
        self.assertEqual(self.failure("emulator: Android booted\n"), "")
        missing = types.SimpleNamespace(log=Path("/nonexistent/emulator.log"))
        self.assertEqual(studio.Studio.audio_failure(missing), "")

    def test_reports_the_most_recent_failure(self):
        text = "alsa: failed once\nrecovered\npulseaudio: failed twice\n"
        self.assertEqual(self.failure(text), "pulseaudio: failed twice")


class DataDirectoryTests(unittest.TestCase):
    def resolve(self, root, home, **env):
        clean = {key: value for key, value in os.environ.items()
                 if key not in ("POCKETDESK_DATA_HOME", "XDG_DATA_HOME")}
        with patch.dict(os.environ, dict(clean, **env), clear=True), \
                patch.object(studio, "ROOT", Path(root)), \
                patch.object(Path, "home", return_value=Path(home)):
            return studio.data_directory()

    def test_explicit_override_wins(self):
        with tempfile.TemporaryDirectory() as folder:
            explicit = Path(folder, "custom")
            self.assertEqual(self.resolve(folder, folder, POCKETDESK_DATA_HOME=str(explicit)),
                             explicit.resolve())

    def test_new_installs_use_xdg_data_home(self):
        with tempfile.TemporaryDirectory() as folder:
            xdg = Path(folder, "xdg")
            self.assertEqual(self.resolve(folder, folder, XDG_DATA_HOME=str(xdg)),
                             xdg / "pocketdesk")

    def test_home_is_the_fallback_without_xdg(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.resolve(folder, folder),
                             Path(folder, ".local/share/pocketdesk"))

    def test_existing_legacy_data_is_kept_when_owned_by_the_user(self):
        with tempfile.TemporaryDirectory() as folder:
            legacy = Path(folder, ".data")
            legacy.mkdir()
            (legacy / "devices.json").write_text("{}")
            self.assertEqual(self.resolve(folder, folder, XDG_DATA_HOME=str(Path(folder, "x"))), legacy)

    def test_user_data_beats_legacy_data(self):
        with tempfile.TemporaryDirectory() as folder:
            legacy = Path(folder, ".data")
            legacy.mkdir()
            (legacy / "devices.json").write_text("{}")
            current = Path(folder, "xdg", "pocketdesk")
            current.mkdir(parents=True)
            self.assertEqual(self.resolve(folder, folder, XDG_DATA_HOME=str(Path(folder, "xdg"))), current)


class ProfileSchemaTests(unittest.TestCase):
    def test_every_profile_file_is_valid_and_unique(self):
        names, ids = set(), set()
        for path in sorted((studio.ASSETS / "profiles").glob("*.json")):
            data = json.loads(path.read_text())
            with self.subTest(profile=path.stem):
                self.assertEqual(data["id"], path.stem)
                self.assertIn(data["category"], {"Phones", "Tablets", "Foldables"})
                self.assertNotIn(data["id"], ids)
                self.assertNotIn(data["name"], names)
                ids.add(data["id"])
                names.add(data["name"])
                self.assertTrue(480 <= data["width"] <= 4000 and 480 <= data["height"] <= 4000)
                self.assertTrue(120 <= data["dpi"] <= 640)
                self.assertIn(data["defaultOrientation"], studio.ORIENTATIONS)
        self.assertEqual(len(ids), 20)


class BrandTests(unittest.TestCase):
    def test_logo_is_valid_svg_and_the_packaged_icon_matches(self):
        import xml.etree.ElementTree as xml
        logo = REPO / "pocketdesk/assets/logo.svg"
        self.assertTrue(xml.parse(logo).getroot().tag.endswith("svg"))
        icon = REPO / "packaging/files/io.pocketdesk.Pocketdesk.svg"
        self.assertEqual(logo.read_bytes(), icon.read_bytes())

    def test_the_former_product_name_is_gone(self):
        allowed = {"tests/test_advanced.py"}
        listed = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True).stdout.split()
        for name in listed:
            path = REPO / name
            if name in allowed or path.suffix in (".png", ".deb") or not path.is_file():
                continue
            with self.subTest(path=name):
                self.assertNotIn("emul" + "droid", path.read_text().lower())


class EnglishOnlyTests(unittest.TestCase):
    def test_sources_and_docs_contain_no_spanish_accents(self):
        paths = [*REPO.glob("pocketdesk/*.py"), *REPO.glob("pocketdesk/*.css"),
                 *REPO.glob("pocketdesk/profiles/*.json"), *REPO.glob("docs/*.md"),
                 *REPO.glob("*.md"), *REPO.glob("packaging/**/*")]
        for path in filter(Path.is_file, paths):
            text = path.read_text()
            with self.subTest(path=str(path.relative_to(REPO))):
                self.assertIsNone(re.search("[áéíóúñ¿¡]", text))
                self.assertIsNone(re.search(
                    r"\b(Ejecutar|aplicaciones|dispositivos?|Iniciar|Detener|Guardar|Cargar)\b", text))

    def test_unknown_saved_quality_falls_back_to_a_known_mode(self):
        self.assertIn("Balanced", display.VIDEO_MODES)
        self.assertIn("Smooth", display.VIDEO_MODES)


class LaunchArgumentTests(unittest.TestCase):
    """Check the emulator command line without starting an emulator."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.folder, ignore_errors=True))
        engine = self.folder / "emulator"
        engine.write_text("#!/bin/sh\n")
        (self.folder / "avd" / "studio_aaaaaaaaaa.avd").mkdir(parents=True)
        shared = types.SimpleNamespace(
            settings_lock=threading.RLock(), launch_lock=threading.Lock(), sessions={},
            options={"audio_enabled": True}, devices={"studio_aaaaaaaaaa": {"snapshots": ["saved"]}},
            accel="x\n0")
        for target, value in (("DATA", self.folder), ("AVDS", self.folder / "avd"), ("EMU", engine)):
            patcher = patch.object(studio, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for patcher in (patch.object(studio, "free_port", return_value=5554),
                        patch.object(studio, "select_audio_backend",
                                     side_effect=lambda pref, env: ("pa", env, "connected")),
                        patch.object(studio.threading, "Thread"),
                        patch.dict(os.environ, {"DISPLAY": ":9"})):
            patcher.start()
            self.addCleanup(patcher.stop)
        popen = patch.object(studio.subprocess, "Popen")
        self.popen = popen.start()
        self.addCleanup(popen.stop)
        self.shared = shared
        self.avd = self.folder / "avd" / "studio_aaaaaaaaaa.avd"

    def launch(self, **kwargs):
        controller = studio.Studio(self.shared)
        controller.start_process("studio_aaaaaaaaaa", kwargs.get("snapshot", ""), False,
                                 kwargs.get("cold", False), set())
        return controller, self.popen.call_args.args[0]

    def make_resumable(self, controller):
        (self.avd / "snapshots/default_boot").mkdir(parents=True, exist_ok=True)
        (self.avd / "snapshots/default_boot/snapshot.pb").write_text("x")
        (self.avd / "pocketdesk-quickboot.json").write_text(json.dumps(controller.checkpoint_signature))

    def test_first_start_is_a_cold_boot(self):
        _, args = self.launch()
        self.assertIn("-no-snapshot-load", args)
        self.assertEqual(args[args.index("-port") + 1], "5554")

    def test_matching_checkpoint_resumes_and_is_consumed_at_once(self):
        first, _ = self.launch()
        self.make_resumable(first)
        controller, args = self.launch()
        self.assertNotIn("-no-snapshot-load", args)
        self.assertEqual(controller.boot_mode, "Resuming Android")
        # An unexpected exit must never reopen this state later.
        self.assertFalse((self.avd / "pocketdesk-quickboot.json").exists())

    def test_cold_flag_ignores_a_valid_checkpoint(self):
        first, _ = self.launch()
        self.make_resumable(first)
        _, args = self.launch(cold=True)
        self.assertIn("-no-snapshot-load", args)

    def test_changed_options_invalidate_the_checkpoint(self):
        first, _ = self.launch()
        self.make_resumable(first)
        self.shared.options["gpu_mode"] = "software"
        _, args = self.launch()
        self.assertIn("-no-snapshot-load", args)

    def test_named_image_loads_without_saving_over_it(self):
        controller, args = self.launch(snapshot="saved")
        for flag in ("-snapshot", "-no-snapshot-save", "-force-snapshot-load"):
            self.assertIn(flag, args)
        self.assertIsNone(controller.checkpoint_signature)

    def test_unknown_named_image_is_rejected(self):
        with self.assertRaises(studio.StudioError):
            self.launch(snapshot="missing")

    def test_audio_runs_with_a_hidden_window_in_a_graphical_session(self):
        _, args = self.launch()
        self.assertIn("-qt-hide-window", args)
        self.assertNotIn("-no-audio", args)

    def test_disabling_audio_uses_the_headless_engine(self):
        self.shared.options["audio_enabled"] = False
        _, args = self.launch()
        self.assertIn("-no-audio", args)
        self.assertIn("-no-window", args)

    def test_audio_without_a_display_falls_back_to_headless(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("DISPLAY", None)
            os.environ.pop("WAYLAND_DISPLAY", None)
            _, args = self.launch()
        self.assertIn("-no-window", args)


class StopCheckpointTests(unittest.TestCase):
    """The quick-boot checkpoint must survive sessions the engine does not save."""

    class FakeProcess:
        returncode = None

        def poll(self):
            return self.returncode

        def wait(self, timeout=None):
            self.returncode = 0

    def stop_with_log(self, log_text, rewrite_snapshot=False):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        snapshot = folder / "snapshots/default_boot/snapshot.pb"
        snapshot.parent.mkdir(parents=True)
        snapshot.write_text("state")
        shared = types.SimpleNamespace(
            settings_lock=threading.RLock(), launch_lock=threading.Lock(), sessions={},
            options={}, devices={}, accel="x\n0")
        with patch.object(studio, "DATA", folder):
            controller = studio.Studio(shared)
        controller.log = folder / "device.log"
        controller.log.write_text(log_text)
        controller.process = self.FakeProcess()
        controller.ready = True
        controller.checkpoint_path = folder / "pocketdesk-quickboot.json"
        controller.checkpoint_signature = {"gpu": "auto"}
        orig = snapshot.stat().st_mtime_ns
        controller.adb = lambda *args, **kwargs: (
            os.utime(snapshot, ns=(orig + 5, orig + 5)) if rewrite_snapshot and args[:2] == ("emu", "kill") else "")
        controller.stop()
        return controller.checkpoint_path

    def test_saved_snapshot_keeps_the_checkpoint(self):
        path = self.stop_with_log("Saving snapshot 'default_boot' took 800 ms\n", rewrite_snapshot=True)
        self.assertEqual(json.loads(path.read_text()), {"gpu": "auto"})

    def test_short_session_that_was_not_saved_stays_resumable(self):
        path = self.stop_with_log("WARNING | Not saving state: emulator ran for just 1004 ms (<1500 ms)\n")
        self.assertEqual(json.loads(path.read_text()), {"gpu": "auto"})

    def test_unsaved_session_without_that_message_is_not_resumable(self):
        path = self.stop_with_log("emulator: something else happened\n")
        self.assertFalse(path.exists())

    def test_flushes_disk_before_killing_the_emulator(self):
        calls = []
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(folder, ignore_errors=True))
        shared = types.SimpleNamespace(settings_lock=threading.RLock(), launch_lock=threading.Lock(),
                                       sessions={}, options={}, devices={}, accel="x\n0")
        with patch.object(studio, "DATA", folder):
            controller = studio.Studio(shared)
        controller.process, controller.ready = self.FakeProcess(), True
        controller.adb = lambda *args, **kwargs: calls.append(args) or ""
        controller.stop()
        self.assertEqual(calls[0], ("shell", "sync"))
        self.assertEqual(calls[1], ("emu", "kill"))


class ShortcutTests(unittest.TestCase):
    def controller(self, folder):
        shared = types.SimpleNamespace(
            settings_lock=threading.RLock(), launch_lock=threading.Lock(), sessions={},
            options={}, accel="x\n0",
            devices={"studio_aaaaaaaaaa": {"apps": {"com.example.app": "My  Fancy\\App"}}})
        with patch.object(studio, "DATA", Path(folder)):
            return studio.Studio(shared)

    def test_shortcut_lands_in_the_user_menu_and_never_in_the_install_directory(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch.dict(os.environ, {"XDG_DATA_HOME": folder}):
            path = Path(self.controller(folder).shortcut(
                {"device": "studio_aaaaaaaaaa", "package": "com.example.app"}))
            text = path.read_text()
            self.assertEqual(path.parent, Path(folder, "applications"))
            self.assertTrue(path.name.startswith("io.pocketdesk.Pocketdesk."))
            self.assertIn("Name=My Fancy\\\\App", text)
            self.assertIn("--app", text)
            self.assertIn("studio_aaaaaaaaaa", text)
            self.assertIn("StartupWMClass=io.pocketdesk.Pocketdesk", text)
            self.assertNotIn(str(studio.ROOT / "launchers"), text)
            self.assertFalse((studio.ROOT / "launchers").exists())

    def test_shortcut_for_an_app_that_is_not_installed_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(studio.StudioError):
                self.controller(folder).shortcut({"device": "studio_aaaaaaaaaa", "package": "missing.app"})

    def test_exec_line_quotes_shell_metacharacters(self):
        command = studio.desktop_command("--app", "dev", "com.a$b`c\"d%")
        self.assertIn('\\$', command)
        self.assertIn('%%', command)
        self.assertIn('\\"', command)


class MediaVolumeTests(unittest.TestCase):
    """Android 14 images ignore ``--set``; only the volume keys change the level."""

    class FakeAndroid:
        def __init__(self, level=5, maximum=15, honours_set=False, panel_first=True):
            self.level, self.maximum = level, maximum
            self.honours_set, self.panel_hidden = honours_set, panel_first
            self.keys = 0

        def adb(self, *args, timeout=0):
            if args[:3] == ("shell", "cmd", "media_session"):
                if "--set" in args and self.honours_set:
                    self.level = int(args[args.index("--set") + 1])
                return f"[V] volume is {self.level} in range [0..{self.maximum}]"
            if args[:3] == ("shell", "input", "keyevent"):
                self.keys += 1
                if self.panel_hidden:      # the first press only shows the volume panel
                    self.panel_hidden = False
                else:
                    self.level = max(0, min(self.maximum, self.level + (1 if args[3] == "24" else -1)))
                return ""
            raise AssertionError(args)

    def controller(self, android):
        with patch.object(studio, "output", return_value=""):
            controller = studio.Studio()
        controller.adb = android.adb
        return controller

    def test_reading_does_not_press_any_key(self):
        android = self.FakeAndroid()
        self.assertEqual(self.controller(android).media_volume(), (5, 0, 15))
        self.assertEqual(android.keys, 0)

    def test_set_is_used_when_the_image_honours_it(self):
        android = self.FakeAndroid(honours_set=True)
        self.assertEqual(self.controller(android).media_volume(11), (11, 0, 15))
        self.assertEqual(android.keys, 0)

    def test_volume_keys_are_the_fallback_for_raising_and_lowering(self):
        android = self.FakeAndroid()
        controller = self.controller(android)
        with patch.object(studio.time, "sleep"):
            self.assertEqual(controller.media_volume(9)[0], 9)
            self.assertEqual(controller.media_volume(2)[0], 2)

    def test_limits_are_respected_and_the_loop_always_ends(self):
        android = self.FakeAndroid(level=14)
        with patch.object(studio.time, "sleep"):
            self.assertEqual(self.controller(android).media_volume(15)[0], 15)
            stuck = self.FakeAndroid(level=3, maximum=3)
            self.assertEqual(self.controller(stuck).media_volume(15)[0], 3)
        self.assertLess(stuck.keys, 25)


class SystemInstallTests(unittest.TestCase):
    def test_menu_entries_use_the_installed_command_on_a_system_install(self):
        with patch.object(studio, "ROOT", studio.SYSTEM_ROOT):
            self.assertEqual(studio.desktop_command(), "pocketdesk")
            self.assertEqual(studio.desktop_command("--app", "dev", "com.a.b"),
                             'pocketdesk "--app" "dev" "com.a.b"')

    def test_source_checkouts_keep_using_the_interpreter_and_script(self):
        command = studio.desktop_command("--check")
        self.assertIn(sys.executable, command)
        self.assertIn("desktop.py", command)


class ApkInspectionTests(unittest.TestCase):
    def inspect(self, builder):
        import zipfile
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "app.apk")
            builder(path, zipfile)
            with patch.object(studio, "output", return_value=""):
                controller = studio.Studio()
            return controller.inspect_apk(path)

    def test_non_zip_files_are_rejected(self):
        with self.assertRaisesRegex(studio.StudioError, "not a valid APK"):
            self.inspect(lambda path, zipfile: path.write_text("not a zip"))

    def test_zip_without_a_manifest_is_rejected(self):
        def build(path, zipfile):
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("classes.dex", "x")
        with self.assertRaisesRegex(studio.StudioError, "AndroidManifest"):
            self.inspect(build)

    def test_oversized_files_are_rejected_before_being_opened(self):
        class Huge:
            def stat(self):
                return types.SimpleNamespace(st_size=1024 ** 3 + 1)
        with patch.object(studio, "output", return_value=""):
            controller = studio.Studio()
        with self.assertRaisesRegex(studio.StudioError, "1 GB"):
            controller.inspect_apk(Huge())


class ScalingMathTests(unittest.TestCase):
    def test_scaled_dimensions_never_enlarge_unless_asked_and_stay_even(self):
        self.assertEqual(studio.scaled_dimensions(720, 1280, 2560), (720, 1280))
        self.assertEqual(studio.scaled_dimensions(720, 1280, 2560, upscale=True), (1440, 2560))
        for size in ((1080, 2424), (1200, 1920), (1081, 2401)):
            for limit in (960, 1280, 1920):
                width, height = studio.scaled_dimensions(*size, limit)
                self.assertTrue(width % 2 == 0 and height % 2 == 0 and max(width, height) <= limit)

    def test_every_ui_scale_and_resolution_mode_is_well_formed(self):
        for scale in studio.UI_SCALES.values():
            self.assertTrue(0 < scale[1] <= 1.5)
        for label, limit in studio.RESOLUTION_MODES.values():
            self.assertTrue(label and limit >= 0)


class RepositoryHygieneTests(unittest.TestCase):
    """Guard what must never reach a public repository."""

    @classmethod
    def setUpClass(cls):
        if not (REPO / ".git").exists() or not shutil_which("git"):
            raise unittest.SkipTest("not a git checkout")
        cls.tracked = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True,
                                     text=True).stdout.split()

    def test_no_protected_or_binary_app_files_are_tracked(self):
        banned = (".apk", ".apks", ".xapk", ".aab", ".img", ".qcow2", ".jks", ".keystore", ".log", ".deb")
        self.assertEqual([name for name in self.tracked if name.endswith(banned)], [])
        self.assertEqual([name for name in self.tracked if name.startswith(("apks/", ".data/", "dist/"))], [])

    def test_no_personal_paths_or_addresses_in_tracked_text(self):
        pattern = re.compile(r"/home/[a-z0-9][a-z0-9_.-]*/|[\w.+-]+@(?!users\.noreply\.github\.com|pocketdesk\.invalid)[\w-]+\.[a-z]{2,}", re.I)
        for name in self.tracked:
            path = REPO / name
            if path.suffix in (".png", ".svg") or not path.is_file():
                continue
            text = path.read_text()
            if name in ("COMMERCIAL.md", "SECURITY.md"):  # may carry a public contact address
                text = re.sub(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", "", text)
            with self.subTest(path=name):
                self.assertEqual(pattern.findall(text), [])

    @unittest.skipUnless(os.environ.get("POCKETDESK_CHECK_AUTHORS") == "1",
                         "release check: set POCKETDESK_CHECK_AUTHORS=1")
    def test_commit_authors_use_a_noreply_address(self):
        log = subprocess.run(["git", "log", "--format=%ae%n%ce"], cwd=REPO, capture_output=True, text=True)
        for address in set(log.stdout.split()):
            self.assertTrue(address.endswith("users.noreply.github.com") or address == "noreply@pocketdesk.invalid",
                            address)

    def test_third_party_app_names_are_absent(self):
        for name in self.tracked:
            path = REPO / name
            if path.suffix == ".png" or not path.is_file() or name == "tests/test_advanced.py":
                continue
            self.assertNotIn("av" + "app", path.read_text().lower(), name)


def shutil_which(command):
    return __import__("shutil").which(command)


class EntryPointTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-m", "pocketdesk", *args], cwd=REPO,
                              capture_output=True, text=True, timeout=30)

    def test_module_entry_point_prints_help(self):
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("--check", result.stdout)

    def test_check_reports_each_requirement(self):
        env_home = tempfile.mkdtemp()
        result = subprocess.run([sys.executable, "-m", "pocketdesk", "--check"], cwd=REPO,
                                capture_output=True, text=True, timeout=60,
                                env=dict(os.environ, ANDROID_HOME=env_home,
                                         POCKETDESK_DATA_HOME=env_home + "/data"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("Missing · Android Emulator and ADB", result.stdout)
        self.assertIn("KVM ·", result.stdout)


if __name__ == "__main__":
    unittest.main()
