# Changelog

## 1.1.0 - 2026-12-14

### Design
- A calmer, more human look: warm paper and charcoal neutrals, one ink-blue accent, flat surfaces and thin lines instead of gradients and glow.
- Light and dark themes that follow the system setting (or `POCKETDESK_THEME=light|dark`), with contrast checked in tests.
- Quieter welcome screen, plain list selection and new logo.

### Packaging
- The `.deb` ships the theme files and keeps launchers in the user's menu, not in the install directory.

## 1.0.0 - 2026-12-14

First public release.

### Features
- GTK library with 20 device profiles and several parallel Android sessions, each in its own window.
- APK installation by file chooser or drag and drop, and Linux menu launchers for any installed app.
- Adaptive viewer, full screen, keyboard, mouse, media volume, and audio and microphone controls with backend diagnostics.
- Per-device persistent data, quick boot (about 3 s to resume, 11 s cold, 19 s for a device's first boot on the reference machine) and named images.
- Dark midnight theme with a welcome screen, device cards and themed dialogs.
- `.deb` package for Ubuntu 20.04, 22.04, 24.04 and 26.04, a per-user installer and `pocketdesk-setup-sdk` to fetch the Android SDK.
- Dual licence: AGPL-3.0 and a commercial licence.

### Reliability
- The media volume slider works on Android 14 images, which ignore the standard set command; Pocketdesk falls back to the volume keys.
- Quick boot stays available after very short sessions, which the emulator does not save. Before, every second app launch fell back to a slow cold boot.
- Android flushes disk writes before the emulator closes, so data written shortly before shutdown survives a later cold boot.
- Launchers are written to `~/.local/share/applications/`, never inside the install directory.
