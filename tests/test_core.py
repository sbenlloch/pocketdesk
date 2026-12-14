import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pocketdesk import display, studio


class CatalogueTests(unittest.TestCase):
    def test_profiles_are_available_with_stable_identifiers(self):
        self.assertGreaterEqual(len(studio.PROFILES), 20)
        self.assertIn("pixel-9", studio.PROFILES)
        self.assertIn("compact", studio.PROFILES)
        self.assertTrue((studio.ASSETS / "desktop.css").is_file())
        for key, profile in studio.PROFILES.items():
            with self.subTest(profile=key):
                self.assertEqual(profile["id"], key)
                self.assertTrue(profile["name"])
                self.assertTrue(all(profile[field] > 0 for field in ("width", "height", "dpi")))
                self.assertIn(profile["defaultOrientation"], studio.ORIENTATIONS)

    def test_capture_limit_fits_viewport_without_enlarging_source(self):
        self.assertEqual(display.capture_limit((1080, 2424), 2560, (282, 642)), 633)
        self.assertEqual(display.capture_limit((1280, 720), 2560, (3840, 2160)), 1280)
        self.assertEqual(display.capture_limit((1440, 3120), 1600, None), 1600)


class LauncherTests(unittest.TestCase):
    def test_install_main_entry_under_xdg_data_home(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict("os.environ", {"XDG_DATA_HOME": directory}):
                installed = Path(studio.install_pocketdesk())
            self.assertEqual(installed.parent, Path(directory) / "applications")
            self.assertIn("Name=Pocketdesk", installed.read_text())
            self.assertIn(str(studio.ROOT / "desktop.py"), installed.read_text())
            self.assertTrue((studio.ROOT / "desktop.py").is_file())


class SessionTests(unittest.TestCase):
    def test_multiple_controllers_share_preferences_and_library(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(studio, "DATA", Path(directory)), patch.object(
                studio, "output", return_value="accel:\n0"
            ):
                first = studio.Studio()
                second = studio.Studio(first)
                second.set_option("auto_resolution", False)
                second.devices["studio_example"] = {"name": "Example"}
                first.persist()
            self.assertIs(first.devices, second.devices)
            self.assertIsNot(first.ready_event, second.ready_event)
            self.assertFalse(first.options["auto_resolution"])
            self.assertEqual(json.loads(first.registry.read_text())["studio_example"]["name"], "Example")

    def test_resolution_changes_density_proportionally(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(studio, "DATA", Path(directory)), patch.object(studio, "output", return_value=""):
                controller = studio.Studio()
            with patch.object(controller, "adb", side_effect=[
                "Physical size: 1080x2424", "Physical density: 422", "", ""
            ]) as adb:
                controller.apply_resolution("hd")
            self.assertEqual(adb.call_args_list[2].args, ("shell", "wm", "density", "223"))
            self.assertEqual(adb.call_args_list[3].args, ("shell", "wm", "size", "570x1280"))

    def test_wide_interface_size_gives_more_layout_space_at_native_resolution(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(studio, "DATA", Path(directory)), patch.object(studio, "output", return_value=""):
                controller = studio.Studio()
            controller.active = "phone"
            controller.devices["phone"] = {"ui_scale": "wide"}
            with patch.object(controller, "adb", side_effect=[
                "Physical size: 720x1280", "Physical density: 320", "", ""
            ]) as adb:
                controller.apply_resolution("native")
            self.assertEqual(adb.call_args_list[2].args, ("shell", "wm", "density", "213"))
            self.assertEqual(adb.call_args_list[3].args, ("shell", "wm", "size", "reset"))


if __name__ == "__main__":
    unittest.main()
