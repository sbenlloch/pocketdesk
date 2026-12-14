"""Opt-in end-to-end tests that boot real Android. Run with POCKETDESK_E2E=1."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from pocketdesk import studio

HERE = Path(__file__).resolve().parent


def environment_ready():
    return (os.environ.get("POCKETDESK_E2E") == "1" and os.access("/dev/kvm", os.R_OK | os.W_OK)
            and studio.EMU.is_file() and bool(studio.images()))


@unittest.skipUnless(environment_ready(), "set POCKETDESK_E2E=1 on a machine with KVM and an SDK image")
class RealAndroidTests(unittest.TestCase):
    def scenario(self, name):
        with tempfile.TemporaryDirectory() as data:
            run = subprocess.run([sys.executable, "-I", str(HERE / "e2e_scenarios.py"), name],
                                 env=dict(os.environ, POCKETDESK_DATA_HOME=data),
                                 capture_output=True, text=True, timeout=900)
        self.assertEqual(run.returncode, 0, run.stderr[-2000:])
        return json.loads(run.stdout.strip().splitlines()[-1])

    def test_data_survives_resume_and_a_forced_cold_boot(self):
        result = self.scenario("persistence")
        self.assertTrue(result["cold"]["ready"])
        self.assertEqual(result["resume"]["mode"], "Resuming Android")
        self.assertEqual(result["after_resume"], ["kept", "42"])
        self.assertEqual(result["after_cold"], "kept")
        self.assertLess(result["resume"]["seconds"], result["cold"]["seconds"])

    def test_closing_one_device_leaves_the_other_running(self):
        result = self.scenario("devices")
        self.assertEqual(len(set(result["serials"])), 2)
        self.assertTrue(result["a"]["ready"] and result["b"]["ready"])
        self.assertTrue(result["b_alive_after_a_stops"])
        self.assertEqual(result["b_marker"], "b")
        self.assertEqual(result["b_boot_completed"], "1")

    def test_every_launch_after_the_first_resumes_quickly(self):
        runs = self.scenario("launches")["runs"]
        self.assertTrue(all(run["opened"] for run in runs))
        for run in runs[1:]:
            self.assertEqual(run["mode"], "Resuming Android")
            self.assertLess(run["seconds"], runs[0]["seconds"])

    def test_audio_engine_starts_cleanly_and_volume_responds(self):
        result = self.scenario("audio")
        self.assertTrue(result["boot"]["ready"])
        self.assertEqual(result["failure"], "")
        self.assertNotEqual(result["volume_before"][0], result["volume_after"][0])


if __name__ == "__main__":
    unittest.main()
