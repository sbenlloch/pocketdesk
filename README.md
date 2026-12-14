<div align="center">

<img src="pocketdesk/assets/logo.svg" alt="Pocketdesk logo" width="96">

# Pocketdesk

**Your Android apps, on your Linux desk.**

Run real Android in its own window, keep every login and file between sessions, and launch your apps from the Linux menu.

[Install](#install) · [Quick start](#quick-start) · [Usage guide](docs/usage.md) · [Licence](#licence)

<picture><source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.png"><img src="docs/assets/hero-light.png" alt="Pocketdesk running a Pixel 8 with Android 14 on a Linux desktop" width="820"></picture>

</div>

---

## Why Pocketdesk

| | |
| --- | --- |
| **Real Android, native feel** | A GTK 3 shell around the official Android Emulator with KVM acceleration. Resize, rotate, go full screen with `F11`, use your keyboard, mouse, speakers and microphone. |
| **Many devices at once** | Open several independent Android sessions, each in its own window. Closing one never touches the others. |
| **Your data stays put** | Each device keeps its apps and data between sessions. Resume from a quick-boot state or save named images before risky experiments. |
| **APKs in one gesture** | Drag an APK onto the screen, or pick it from a dialog. Add any installed app to the Linux application menu as a launcher. |
| **20 device profiles** | Pixels, Galaxy phones and tablets, OnePlus, Redmi, a foldable and generic sizes. |
| **Local and private** | Everything runs on your machine. No account, no cloud, no telemetry from Pocketdesk. |

### Measured on one machine

Pixel 8 profile, Android 14 (API 34), KVM, 20-thread desktop CPU. Your numbers will differ with hardware, GPU and image.

| Start | Time to "Android ready" |
| --- | --- |
| First boot of a new device | ≈ 19 s |
| Cold boot of an existing device | ≈ 11 s |
| Resume from quick-boot state | ≈ 3 s |
| Resume and open an app (until Android starts the app) | ≈ 3.3 s |

Data written before closing survives both a resume and a forced cold boot. This is covered by an end-to-end test (see [CONTRIBUTING.md](CONTRIBUTING.md)).

## A look inside

<table>
  <tr>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/assets/library-dark.png"><img src="docs/assets/library-light.png" alt="Device library with three devices"></picture><br><sub><b>Library.</b> Every device in one place, with its profile and state.</sub></td>
    <td width="50%"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/assets/new-device-dark.png"><img src="docs/assets/new-device-light.png" alt="New device dialog"></picture><br><sub><b>New device.</b> Pick a profile, an Android image and an orientation.</sub></td>
  </tr>
  <tr>
    <td colspan="2" align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/assets/settings-dark.png"><img src="docs/assets/settings-light.png" alt="Settings menu" width="300"></picture><br><sub><b>Settings.</b> Viewer quality, graphics, resolution, interface size and sound. Pocketdesk follows your light or dark system theme.</sub></td>
  </tr>
</table>

## Install

### Ubuntu 20.04, 22.04, 24.04 and 26.04 (.deb)

```bash
sudo apt install ./pocketdesk_1.1.0_all.deb
pocketdesk-setup-sdk     # downloads the Android SDK pieces; you accept Google's licences
pocketdesk
```

The same package works on all four releases. Build it yourself with `packaging/deb/build.sh`.

### From source

```bash
sudo apt install python3 python3-gi python3-gi-cairo gir1.2-gtk-3.0 ffmpeg
./packaging/install.sh        # per-user install, no root needed
```

Already have an Android SDK elsewhere? Set `ANDROID_HOME` and skip the setup helper. Details in [docs/packaging.md](docs/packaging.md).

## Quick start

1. Run `pocketdesk --check` to confirm the SDK, an Android image, FFmpeg, GTK and KVM.
2. Choose **New device**, pick a profile and press **Start Android**.
3. Drag an APK onto the screen, or use **APK → Load APK…**.
4. Use **Add to Linux menu** on any installed app to launch it like a native program.

## Status

Version 1.0. Audio and microphone depend on your PulseAudio or PipeWire setup, and some apps block screen capture or need Google services. See the [usage guide](docs/usage.md) for tuning, audio and saved states.

## Licence

Pocketdesk is open source under the [AGPL-3.0](LICENSE): you can use, study, modify and share it for free, including at work, as long as modified versions you distribute or offer over a network are released under the same licence. If you need to use it without those obligations, for example inside a closed-source product, a [commercial licence](COMMERCIAL.md) is available. Third-party components and trademarks are listed in [THIRD_PARTY.md](THIRD_PARTY.md) and [NOTICE](NOTICE).

Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).
