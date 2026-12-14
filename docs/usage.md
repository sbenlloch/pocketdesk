# Usage guide

![Pocketdesk running Android 14](assets/hero-light.png)

1. **Create a device.** Choose a screen profile and an Android image. Every profile works with any compatible image installed in your SDK.

   ![New device dialog](assets/new-device-light.png)

2. **Press Start Android.** If another device is already running, press **Start in another window** to open an independent session. Each device has its own window, data, volume and log. **Show device** focuses a session that already exists. Closing a window stops that Android only; other sessions keep running. Use the mouse, drag gestures and the basic keyboard on the viewer. The bottom bar offers Back, Home, Recent apps and rotation. Press **F11** for full screen and **Esc** to leave it.
3. **Install apps.** Drop one or more APKs onto the screen or use **Install APK…**. Open the app from the library or from Android.
4. **Save an image** to keep the state of Android, including APKs and their data. Stop the device before starting from an image. Restoring it rolls the device data back to the saved point. Images depend on the device, its configuration and the engine version.
5. **Add to Linux menu** creates a desktop entry for the selected app. Opening it starts Android and launches that app.

## Quick boot and sessions

Stop Android from the library, or close the window, so Pocketdesk can save the resume point. The next normal start reuses that state if the engine and its options are still compatible. Before closing, Pocketdesk asks Android to flush its disk writes, so your data also survives a later cold start. The waiting screen shows the boot, app-opening and video-connection phases with elapsed time.

**Cold start** boots from the device disk without loading the resume point. A cold start is also used when the last session ended unexpectedly or the saved point is invalid. APKs and their data are kept, including logins the app still considers valid. An app or its service may expire a session regardless of the emulator.

Named images stay available under **Images**. Restoring one reverts the whole device to the moment of capture. Automatic quick boot uses its own point and never replaces named images. [Android Emulator snapshots](https://developer.android.com/studio/run/emulator-snapshots).

## Orientation

When you create a device you can pick its initial orientation. The **Landscape** and **Portrait** buttons update that preference for later starts and for launchers of the same device. Pocketdesk re-applies it after Android boots and before showing the app. Android may keep another orientation if an activity requires it. After pressing a rotate button, the status bar tells you whether the screen adopted the change.

## Viewer performance

**Fit to window automatically** is on by default. The viewer adapts capture to the physical area available, including the HiDPI scale reported by GTK, and centres the whole image. On resize or full screen it changes the capture size without changing Android's logical dimensions, so the launcher does not reshuffle its icons. Bars may remain if the phone's aspect ratio differs from the monitor's. Turn the option off to set capture quality manually.

Manual mode has four quality levels. **Smooth** limits the long side of the video to 960 px, **Balanced** to 1280 px, **Detail** to 1600 px and **High definition** to 2560 px. The separate **Android resolution** setting changes the size the device renders together with its density, keeping the logical interface space. Use **Device native** to restore the model's measurements. Capture is never enlarged beyond the source image.

**Android interface size** changes the interface density without changing video resolution. Choose **More room (67 %)** to fit more controls on screen, for example in landscape. Press **Apply size** to try another setting. The device remembers the choice for its next start.

With a 1280 × 720 H.264 sample, **Smooth** produced 960 × 540 RGB frames, 44 % less data per frame than **Balanced**. That reduction measures viewer work, not the frame rate Android can produce.

For smooth use, enable virtualisation in your firmware and make sure your user can access `/dev/kvm`. The compact profile reduces graphics work. Software mode uses QEMU TCG and is considerably slower. [Android Emulator options](https://developer.android.com/studio/run/emulator-commandline).

## GPU, diagnostics and controls

![Settings menu](assets/settings-light.png)

In the settings menu choose **Automatic**, **Host GPU** or **Software** for Android graphics. The change applies at the device's next start. If the host GPU fails to boot, select Automatic or Software and check the log. CPU KVM acceleration is checked separately. [Emulator graphics acceleration](https://developer.android.com/studio/run/emulator-acceleration).

**Decode with VA-API** probes an accessible Linux render device. If the decoder produces no video, the viewer falls back to the CPU. Cairo still receives frames in system memory, so VA-API may add little at low resolutions. **Diagnostics and timings** shows the renderer reported by Android, the decoding mode, cumulative boot timings and the session's average received frames. [FFmpeg hardware acceleration](https://ffmpeg.org/ffmpeg.html).

The viewer uses continuous capture when the Android version announces it. On older versions, including Android 14 images, it reconnects after each segment. If Android changes the screen size on rotation, capture restarts with the new geometry and waits for the new orientation before sending clicks. Some apps fix their orientation or block screen capture.

Linux launchers open a window named after the app, without Pocketdesk's panels or the library's Android bar. **Open library** and **Diagnostics and timings** are in the top menu. The screen takes keyboard focus on opening, so you can type with the physical keyboard directly into Android fields. Boot keeps the on-screen keyboard hidden when Android detects a physical one. Use click, drag, wheel or touchpad, and right click for a long press. On Android versions with motion events available, dragging is sent as you move. **Alt+Left** sends Back, **Ctrl+V** pastes single-line ASCII text and **F11** toggles full screen. On supported devices, select, copy and undo shortcuts are sent to Android; the copy stays in Android's clipboard. APK compatibility depends on architecture, Android version, Google services and distribution type.

## Sound

The engine plays Android audio through the normal Linux output. In a graphical session Pocketdesk uses the engine executable with audio support and keeps its internal window hidden. **Automatic** output uses PulseAudio, or PipeWire with PulseAudio compatibility, if it can connect to the session. If probing gets no answer it tries ALSA. You can pick the backend manually and stop and start Android to apply it.

**Android audio** enables sound when the device starts. The speaker icon opens a slider for the device's media volume. You can also use the keyboard's media keys, or **F8** to mute, **F9** to lower and **F10** to raise the volume, even in full screen. Choose the physical output in Linux sound settings. If there is still no sound, **Diagnostics and timings** shows the selected backend, whether the PulseAudio server responds and the audio errors the engine writes. [Engine microphone controls](https://developer.android.com/studio/run/emulator-extended-controls).

The microphone starts off. With audio enabled and Android ready, press **Turn on computer microphone** in settings. Grant the app microphone permission inside Android if asked. An icon over the viewer shows access while it is on. Access is switched off when the device closes.

## Getting more speed

Start with a **Compact phone** device, the viewer on **Smooth** and **Automatic** graphics. Check in Diagnostics that KVM is available and read the reported renderer. Compare **Host GPU** with **Automatic** on the same screen before fixing a mode. Raise the resolution only after measuring, because cost per frame grows with screen area. Android boots without animation and the viewer stops capturing while the window is minimised, while the device and its audio keep running.

One possible engine improvement is to measure its shared-memory gRPC channel against the current H.264 capture. That would compare the cost of copying frames with encoding them, and allow sending mouse and keyboard events directly. High resolution only pays off if that work and Android's rendering fit the frame budget. [Engine control API](https://android.googlesource.com/platform/external/qemu/+/refs/heads/emu-35-4-release/android/android-grpc/services/emulator-controller/proto/emulator_controller.proto).

## Local files

Pocketdesk stores everything in `${XDG_DATA_HOME:-$HOME/.local/share}/pocketdesk/`: devices, installed apps, preferences, Android data, saved states and one log per device. `POCKETDESK_DATA_HOME` selects another location before you create devices. Launchers made with **Add to Linux menu** are normal desktop entries in `~/.local/share/applications/`. Nothing is written inside the install directory, so system-wide `.deb` installs stay read-only. Open **Diagnostics and timings** to see the log path. Restoring an image returns the data to the saved point; reinstalling or upgrading Pocketdesk keeps your virtual disks.

## Device catalogue

The selector includes 20 screen profiles: phones, tablets and one foldable. Resolution follows the models named and density is a virtual Android setting. The foldable profile represents the inner screen.

Profile dimensions follow the public specifications of [Google](https://support.google.com/pixelphone/answer/7158570), [Samsung Galaxy A](https://developer.samsung.com/galaxy-emulator-skin/galaxy-a.html), [Samsung Galaxy S](https://developer.samsung.com/galaxy-emulator-skin/galaxy-s.html), [Samsung Galaxy Tab](https://developer.samsung.com/galaxy-emulator-skin/galaxy-tab.html), [OnePlus](https://www.oneplus.com/fr/12/specs) and [Xiaomi](https://www.mi.com/sg/product/redmi-note-13/specs/).
