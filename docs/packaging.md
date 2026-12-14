# Install and package

Pocketdesk runs on any Linux desktop with Python 3.8 or later, GTK 3 and FFmpeg. The Android SDK is downloaded separately because Google's licences apply to it.

## Supported systems

| Ubuntu | Python | Verified in a clean container |
| --- | --- | --- |
| 20.04 LTS | 3.8 | Installs in a clean container; `--check` runs and the 20 profiles load |
| 22.04 LTS | 3.10 | Installs in a clean container; `--check` runs and the 20 profiles load |
| 24.04 LTS | 3.12 | Installs in a clean container; `--check` runs and the 20 profiles load |
| 26.04 LTS | 3.14 | Installs in a clean container; `--check` runs and the 20 profiles load |

The package is architecture-independent. The Android SDK helper supports x86_64 hosts. Running Android needs KVM (`/dev/kvm`) for good speed.

## Option 1: Debian package

```bash
sudo apt install ./pocketdesk_1.1.0_all.deb
pocketdesk-setup-sdk     # Command-line Tools, Emulator, Platform-Tools, Build-Tools, Android 14 image
pocketdesk --check
pocketdesk
```

`pocketdesk-setup-sdk` needs `curl`, `unzip` and a Java runtime, all listed as recommended packages. It shows Google's SDK licences and waits for you to accept them. Choose another API level with `POCKETDESK_API=35`. If you already have an SDK, set `ANDROID_HOME` instead.

Remove with `sudo apt remove pocketdesk`. Your devices live in `~/.local/share/pocketdesk/` and are kept.

## Option 2: per-user install from source

```bash
sudo apt install python3 python3-gi python3-gi-cairo gir1.2-gtk-3.0 ffmpeg
./packaging/install.sh        # installs into ~/.local, no root needed
./packaging/uninstall.sh      # removes it again, keeping your devices
```

Use `PREFIX=/opt/pocketdesk ./packaging/install.sh` to choose another location.

## Build the package yourself

```bash
packaging/deb/build.sh                              # dist/pocketdesk_<version>_all.deb
packaging/deb/verify-in-container.sh ubuntu:22.04   # clean-install smoke test, needs Docker
```

The build is reproducible: it uses the last commit time as the file timestamp. The version comes from `pocketdesk/__version__`.

## Layout

| Path | Purpose |
| --- | --- |
| `packaging/deb/` | `control.in`, maintainer scripts, `build.sh`, container verification |
| `packaging/files/` | Launcher wrapper, desktop entry, icon and SDK helper shared by every installer |
| `packaging/install.sh`, `uninstall.sh` | Per-user installer |

## What is and is not verified

Each release above is tested in a clean container: the package installs, `pocketdesk --check` runs, all 20 profiles load, the menu entry installs and the package removes cleanly. The test suite also runs on Python 3.8. Starting Android, the GUI and FFmpeg-based video were checked only on one Ubuntu 24.04 desktop with KVM.
