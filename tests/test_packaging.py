"""Checks for the installers and the Debian package."""

from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

import pocketdesk

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = [*REPO.glob("packaging/**/*.sh"), REPO / "packaging/files/pocketdesk",
           REPO / "packaging/files/pocketdesk-setup-sdk",
           REPO / "packaging/deb/postinst", REPO / "packaging/deb/postrm"]


class ShellScriptTests(unittest.TestCase):
    def test_scripts_parse_and_are_executable(self):
        for script in SCRIPTS:
            with self.subTest(script=script.name):
                self.assertTrue(script.is_file())
                self.assertTrue(script.stat().st_mode & 0o111, "not executable")
                subprocess.run(["sh", "-n", str(script)], check=True)


class DesktopEntryTests(unittest.TestCase):
    def test_entry_is_complete_and_points_to_an_installed_icon(self):
        text = (REPO / "packaging/files/io.pocketdesk.Pocketdesk.desktop").read_text()
        fields = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
        for key in ("Type", "Name", "Exec", "Icon", "Categories", "StartupWMClass"):
            self.assertIn(key, fields)
        self.assertEqual(fields["Exec"], "pocketdesk")
        self.assertTrue((REPO / "packaging/files" / f"{fields['Icon']}.svg").is_file())


@unittest.skipUnless(shutil.which("dpkg-deb"), "dpkg-deb is not installed")
class DebianPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.out, True)
        built = subprocess.run([REPO / "packaging/deb/build.sh", cls.out], check=True,
                               capture_output=True, text=True).stdout.strip()
        cls.deb = Path(built)

    def dpkg(self, *args):
        return subprocess.run(["dpkg-deb", *args, str(self.deb)], check=True,
                              capture_output=True, text=True).stdout

    def test_name_and_version_follow_the_source(self):
        self.assertEqual(self.deb.name, f"pocketdesk_{pocketdesk.__version__}_all.deb")
        self.assertIn(f"Version: {pocketdesk.__version__}", self.dpkg("-I"))

    def test_metadata_supports_every_target_release(self):
        control = self.dpkg("-f")
        self.assertIn("Architecture: all", control)
        depends = re.search(r"^Depends: (.*)$", control, re.M).group(1)
        for requirement in ("python3 (>= 3.8)", "python3-gi", "python3-gi-cairo",
                            "gir1.2-gtk-3.0", "ffmpeg"):
            self.assertIn(requirement, depends)

    def test_payload_contains_the_application_and_legal_files(self):
        listing = self.dpkg("-c")
        for path in ("./usr/bin/pocketdesk", "./usr/bin/pocketdesk-setup-sdk",
                     "./usr/lib/pocketdesk/desktop.py",
                     "./usr/lib/pocketdesk/pocketdesk/desktop.css",
                     "./usr/lib/pocketdesk/pocketdesk/profiles/pixel-9.json",
                     "./usr/share/applications/io.pocketdesk.Pocketdesk.desktop",
                     "./usr/share/icons/hicolor/scalable/apps/io.pocketdesk.Pocketdesk.svg",
                     "./usr/lib/pocketdesk/pocketdesk/assets/logo.svg",
                     "./usr/lib/pocketdesk/pocketdesk/themes/light.css",
                     "./usr/lib/pocketdesk/pocketdesk/themes/dark.css",
                     "./usr/lib/pocketdesk/pocketdesk/theme.py",
                     "./usr/share/doc/pocketdesk/LICENSE",
                     "./usr/share/doc/pocketdesk/copyright",
                     "./usr/share/doc/pocketdesk/COMMERCIAL.md"):
            self.assertIn(path, listing)
        self.assertNotIn("__pycache__", listing)
        self.assertNotIn(".apk", listing)
        self.assertNotIn(".data", listing)

    def test_files_are_owned_by_root(self):
        for line in self.dpkg("-c").splitlines():
            self.assertIn("root/root", line)

    def test_build_is_reproducible(self):
        second = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, second, True)
        again = subprocess.run([REPO / "packaging/deb/build.sh", second], check=True,
                               capture_output=True, text=True).stdout.strip()
        self.assertEqual(self.deb.read_bytes(), Path(again).read_bytes())


class LicenceTests(unittest.TestCase):
    def test_agpl_is_the_only_open_source_licence_and_a_commercial_one_is_documented(self):
        self.assertIn("GNU AFFERO GENERAL PUBLIC LICENSE", (REPO / "LICENSE").read_text())
        self.assertFalse((REPO / "LICENSES").exists())
        self.assertIn("commercial", (REPO / "COMMERCIAL.md").read_text().lower())


if __name__ == "__main__":
    unittest.main()
