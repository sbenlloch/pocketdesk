# Contributing

Use a branch for each change. Include the motivation, how to verify it and, for interface changes, a screenshot of the app with test content. Commit messages follow Conventional Commits, for example `fix: preserve display aspect ratio`.

## Licensing of contributions

Pocketdesk is dual-licensed (AGPL-3.0 and a [commercial licence](COMMERCIAL.md)). By opening a pull request you confirm that you wrote the change or have the right to submit it, and you grant the maintainers the right to distribute it under both licences.

## Local checks

From the repository root run:

```bash
python3 -m unittest discover -s tests -v
python3 -m compileall -q desktop.py pocketdesk tests
sh -n packaging/install.sh packaging/uninstall.sh
```

These work without Android, KVM, FFmpeg or a graphical session. The end-to-end tests need KVM and an installed SDK image and are opt-in:

```bash
POCKETDESK_E2E=1 python3 -m unittest tests.test_e2e -v
```

For manual integration testing, see the [README requirements](README.md#install) and check device creation, Android start, an authorised test APK, resizing, audio and shutdown. Test multi-session changes with two devices, closing one while the other keeps running.

## Building the .deb

```bash
packaging/deb/build.sh                          # writes dist/pocketdesk_<version>_all.deb
packaging/deb/verify-in-container.sh ubuntu:22.04   # needs Docker
```

## Structure

| Path | Responsibility |
| --- | --- |
| `desktop.py` | Entry point for Linux launchers |
| `pocketdesk/cli.py` | Diagnostics and launcher installation |
| `pocketdesk/desktop.py`, `desktop.css` | GTK windows and styling |
| `pocketdesk/studio.py` | Android Emulator, ADB, devices and persistence |
| `pocketdesk/display.py` | Capture, decoding and input events to Android |
| `pocketdesk/profiles/` | Screen profiles |
| `packaging/` | `.deb` build, per-user installer and SDK helper |
| `docs/`, `tests/` | Guides and automated tests |

## Reporting a problem

Include your Linux distribution, desktop environment, engine version, chosen Android image and the output of `pocketdesk --check`. Describe how to reproduce the problem and attach only the relevant lines from **Diagnostics and timings**. Remove user names, tokens, app data and private paths. Do not attach APKs, virtual disks or screenshots showing a personal session.
