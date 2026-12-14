"""Command-line entry point for Pocketdesk."""

import argparse
import importlib
import shutil
import subprocess
import sys

from . import studio


def check_environment():
    controller = studio.Studio()
    state = controller.status()
    requirements = {
        "Android Emulator and ADB": state["sdk_ready"],
        "Android image for this machine": bool(state["images"]),
        "FFmpeg": bool(shutil.which("ffmpeg")),
    }
    try:
        studio.sdk_tool("avdmanager")
    except studio.StudioError:
        requirements["Command-line Tools"] = False
    else:
        requirements["Command-line Tools"] = True
    requirements["Build-Tools (aapt)"] = any(studio.SDK.glob("build-tools/*/aapt"))
    try:
        importlib.import_module(".desktop", __package__)
    except SystemExit:
        requirements["GTK 3 and Cairo"] = False
    else:
        requirements["GTK 3 and Cairo"] = True
    print(f"Android SDK · {state['sdk']}")
    for name, available in requirements.items():
        print(f"{'OK' if available else 'Missing'} · {name}")
    print(f"KVM · {'available' if state['accelerated'] else 'not available'}")
    return 0 if all(requirements.values()) else 1


def main(argv=None):
    if argv is None:
        argv = sys.argv[1:]
    parser = argparse.ArgumentParser(description="Pocketdesk, Android on your Linux desktop.")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--check", action="store_true", help="check local dependencies")
    actions.add_argument("--install-menu", action="store_true",
                         help="add Pocketdesk to the user's application menu")
    actions.add_argument("--app", nargs=2, metavar=("DEVICE", "PACKAGE"), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.check:
            return check_environment()
        if args.install_menu:
            print(studio.install_pocketdesk())
            return 0
    except (studio.StudioError, OSError, subprocess.TimeoutExpired, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    from .desktop import Application
    return Application().run([sys.argv[0], *argv])
