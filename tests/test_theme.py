"""Theme selection, token completeness and colour contrast."""

import re
import unittest

from pocketdesk import theme


class ChoiceTests(unittest.TestCase):
    def test_explicit_choice_wins_over_the_desktop(self):
        self.assertEqual(theme.choose_theme("light", "prefer-dark", True, "Yaru-dark"), "light")
        self.assertEqual(theme.choose_theme("dark", "default", False, "Adwaita"), "dark")

    def test_desktop_preferences_are_followed_in_order(self):
        self.assertEqual(theme.choose_theme("", "prefer-dark"), "dark")
        self.assertEqual(theme.choose_theme("", "", True), "dark")
        self.assertEqual(theme.choose_theme("", "", False, "Yaru-dark"), "dark")
        self.assertEqual(theme.choose_theme("", "default", False, "Adwaita"), "light")
        self.assertEqual(theme.choose_theme(), "light")

    def test_unknown_preference_is_ignored(self):
        self.assertEqual(theme.choose_theme("neon"), "light")


class TokenTests(unittest.TestCase):
    def test_both_themes_define_the_same_tokens(self):
        self.assertEqual(set(theme.tokens("light")), set(theme.tokens("dark")))
        self.assertGreaterEqual(len(theme.tokens("light")), 14)

    def test_stylesheet_only_uses_defined_tokens(self):
        css = (theme.ASSETS / "desktop.css").read_text()
        used = set(re.findall(r"@(pd_\w+)", css))
        for name in theme.THEMES:
            with self.subTest(theme=name):
                self.assertEqual(used - set(theme.tokens(name)), set())

    def test_no_gradients_or_literal_colours_in_components(self):
        css = (theme.ASSETS / "desktop.css").read_text()
        self.assertNotIn("gradient", css)
        literal = [c for c in re.findall(r"#[0-9a-fA-F]{3,8}\b", css)]
        self.assertEqual(literal, ["#14192b"])  # text on the light microphone badge


class ContrastTests(unittest.TestCase):
    def check(self, name, pairs):
        colors = theme.tokens(name)
        for front, back, minimum in pairs:
            with self.subTest(theme=name, front=front, back=back):
                self.assertGreaterEqual(theme.contrast(colors[front], colors[back]), minimum)

    PAIRS = [
        ("pd_text", "pd_bg", 7), ("pd_text", "pd_surface", 7), ("pd_text", "pd_raised", 7),
        ("pd_muted", "pd_bg", 4.5), ("pd_muted", "pd_surface", 4.5), ("pd_muted", "pd_raised", 4.5),
        ("pd_on_accent", "pd_accent", 4.5), ("pd_accent", "pd_bg", 3), ("pd_accent", "pd_raised", 3),
        ("pd_screen_text", "pd_screen", 7), ("pd_screen_muted", "pd_screen", 4.5),
        ("pd_screen_accent", "pd_screen", 4.5),
        ("pd_ok", "pd_surface", 3), ("pd_warn", "pd_surface", 3), ("pd_danger", "pd_surface", 3),
    ]

    def test_light_theme_is_readable(self):
        self.check("light", self.PAIRS)

    def test_dark_theme_is_readable(self):
        self.check("dark", self.PAIRS)

    def test_contrast_helper_matches_known_values(self):
        self.assertAlmostEqual(theme.contrast("#000000", "#ffffff"), 21, places=1)
        self.assertAlmostEqual(theme.contrast("#777777", "#777777"), 1, places=3)


if __name__ == "__main__":
    unittest.main()
