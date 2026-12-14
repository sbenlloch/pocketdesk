"""Colour theme selection and stylesheet assembly (no GTK needed)."""

import os
from pathlib import Path
import re

ASSETS = Path(__file__).resolve().parent
THEMES = ("light", "dark")
TOKEN = re.compile(r"@define-color\s+(\w+)\s+(#[0-9a-fA-F]{6})\s*;")


def choose_theme(preference="", color_scheme="", prefer_dark=False, theme_name=""):
    """Pick ``light`` or ``dark`` from an explicit choice or the desktop settings."""
    if preference in THEMES:
        return preference
    if color_scheme == "prefer-dark" or prefer_dark or "dark" in theme_name.lower():
        return "dark"
    return "light"


def tokens(theme):
    """Return the theme's colour tokens as ``{name: '#rrggbb'}``."""
    text = (ASSETS / "themes" / f"{theme}.css").read_text()
    return dict(TOKEN.findall(text))


def stylesheet(theme):
    """Return the complete stylesheet for a theme."""
    return (ASSETS / "themes" / f"{theme}.css").read_text() + "\n" + (ASSETS / "desktop.css").read_text()


def requested_theme():
    """Return the theme forced through ``POCKETDESK_THEME``, if any."""
    return os.environ.get("POCKETDESK_THEME", "")


def luminance(color):
    """Relative luminance of ``#rrggbb`` as defined by WCAG 2."""
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(first, second):
    """WCAG contrast ratio between two ``#rrggbb`` colours."""
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)
