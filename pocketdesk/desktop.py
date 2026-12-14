#!/usr/bin/env python3
"""Native Linux desktop application for Pocketdesk."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import time

try:
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GdkPixbuf", "2.0")
    gi.require_foreign("cairo")
    from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk
except (ImportError, ValueError):
    raise SystemExit("Install python3-gi, python3-gi-cairo and gir1.2-gtk-3.0. Use the system Python.")

from . import theme as theme_module
from .display import Display, VIDEO_MODES
from .studio import (ASSETS, AUDIO_BACKENDS, AVDS, DATA, GPU_MODES, NAMES, PROFILES, RESOLUTION_MODES, UI_SCALES,
                    Studio, StudioError)

KEYS = {"BackSpace": "67", "Return": "66", "KP_Enter": "66", "Tab": "61", "Delete": "112",
        "Left": "21", "Right": "22", "Up": "19", "Down": "20", "Home": "122", "End": "123",
        "Page_Up": "92", "Page_Down": "93", "Insert": "124"}
KEY_SHORTCUTS = {"a": "29", "c": "31", "f": "34", "x": "52", "y": "53", "z": "54"}


LOGO = ASSETS / "assets" / "logo.svg"
WELCOME_STEPS = ("Create a device", "Start Android", "Drop an APK onto the screen")


def logo_pixbuf(size):
    try:
        return GdkPixbuf.Pixbuf.new_from_file_at_size(str(LOGO), size, size)
    except GLib.Error:
        return None


def label(text="", style=None):
    widget = Gtk.Label(label=text, xalign=0)
    if style:
        widget.get_style_context().add_class(style)
    return widget


def column(spacing=10):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)


def scroll(widget):
    container = Gtk.ScrolledWindow()
    container.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    container.add(widget)
    return container


def button(text, callback, style=None):
    widget = Gtk.Button(label=text)
    widget.connect("clicked", lambda _: callback())
    if style:
        widget.get_style_context().add_class(style)
    return widget


class Window(Gtk.ApplicationWindow):
    screen_rgb = (.09, .086, .078)

    def __init__(self, app, studio):
        super().__init__(application=app, title="Pocketdesk")
        self.set_default_size(1200, 770)
        self.set_size_request(820, 560)
        self.studio = studio
        self.pending_device = None
        self.library_state = None
        self.display = Display(lambda: GLib.idle_add(self.paint_latest_frame))
        self.video_mode = self.studio.options.get("video_mode", "Balanced" if self.studio.accelerated else "Smooth")
        if self.video_mode not in VIDEO_MODES:
            self.video_mode = "Balanced" if self.studio.accelerated else "Smooth"
        self.auto_resolution = self.studio.options.get("auto_resolution", True)
        self.viewport_request = None
        self.volume_syncing = False
        self.volume_timer = None
        self.hardware_decode = self.studio.options.get("hardware_decode", False)
        self.last_scroll = 0
        self.work = ThreadPoolExecutor(max_workers=1)
        self.busy = False
        self.closing = False
        self.stopping = False
        self.full = False
        self.minimized = False
        self.app_mode = False
        self.selected = None
        self.pixbuf = None
        self.bounds = None
        self.gesture = None
        self.pointer_updated = 0
        self.previous_state = None
        self.set_name("pocketdesk")
        self.connect("delete-event", self.close_request)
        self.connect("key-press-event", self.global_key)
        self.connect("window-state-event", self.window_state_changed)

        self.header = Gtk.HeaderBar(show_close_button=True, title="Pocketdesk")
        self.header.set_decoration_layout(":minimize,maximize,close")
        self.set_titlebar(self.header)
        mark = logo_pixbuf(28)
        if mark:
            self.header.pack_start(Gtk.Image.new_from_pixbuf(mark))
        self.new_button = button("New device", self.new_device)
        self.header.pack_start(self.new_button)
        self.apk_menu = Gtk.MenuButton(label="APK")
        apk_actions = Gtk.Popover.new(self.apk_menu)
        choices = column(6)
        choices.get_style_context().add_class("menu-content")
        self.apk_load = button("Load APK…", lambda: self.choose_apks())
        self.apk_publish = button("Load APK and add to menu…", lambda: self.choose_apks(register=True))
        for item in (self.apk_load, self.apk_publish):
            choices.pack_start(item, False, False, 0)
        apk_actions.add(choices)
        choices.show_all()
        self.apk_menu.set_popover(apk_actions)
        self.header.pack_start(self.apk_menu)
        self.machine = button("Diagnostics", self.diagnostics)
        self.header.pack_end(self.machine)
        self.settings = Gtk.MenuButton()
        self.settings.set_image(Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.BUTTON))
        self.settings.set_tooltip_text("Settings and app menu")
        self.settings.set_popover(self.build_settings())
        self.header.pack_end(self.settings)
        fullscreen = Gtk.Button.new_from_icon_name("view-fullscreen-symbolic", Gtk.IconSize.BUTTON)
        fullscreen.set_tooltip_text("Full screen · F11")
        fullscreen.connect("clicked", lambda _: self.toggle_full())
        self.header.pack_end(fullscreen)
        self.volume_button = Gtk.MenuButton(tooltip_text="Android media volume")
        self.volume_button.set_image(Gtk.Image.new_from_icon_name("audio-volume-medium-symbolic", Gtk.IconSize.BUTTON))
        self.volume_button.set_popover(self.build_volume())
        self.header.pack_end(self.volume_button)

        self.outer = column(0)
        self.add(self.outer)
        workspace = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self.outer.pack_start(workspace, True, True, 0)
        self.left = self.build_library()
        workspace.pack_start(self.left, False, False, 0)
        self.center = self.build_screen()
        workspace.pack_start(self.center, True, True, 0)
        self.right = self.build_tools()
        workspace.pack_end(self.right, False, False, 0)
        self.status = label("Ready", "statusbar")
        self.status.set_ellipsize(3)
        workspace.show_all()
        self.outer.pack_end(self.status, False, False, 0)
        self.show_all()
        self.refresh()
        self.timer = GLib.timeout_add(150, self.tick)

    def build_settings(self):
        popover = Gtk.Popover.new(self.settings)
        items = column(8)
        items.get_style_context().add_class("menu-content")
        items.pack_start(label("Viewer quality", "section-title"), False, False, 0)
        modes = Gtk.ComboBoxText()
        for name in VIDEO_MODES:
            if name != "Adaptive":
                modes.append(name, name)
        modes.set_active_id(self.video_mode)
        modes.connect("changed", self.change_quality)
        self.quality_combo = modes
        items.pack_start(modes, False, False, 0)
        self.fit_resolution = Gtk.CheckButton(label="Fit to window automatically")
        self.fit_resolution.set_active(self.auto_resolution)
        self.fit_resolution.connect("toggled", self.toggle_auto_resolution)
        items.pack_start(self.fit_resolution, False, False, 0)
        items.pack_start(label("Android graphics · next start", "section-title"), False, False, 0)
        graphics = Gtk.ComboBoxText()
        for value, name in GPU_MODES.items():
            graphics.append(value, name)
        graphics.set_active_id(self.studio.gpu_mode)
        graphics.connect("changed", lambda combo: self.save_option("gpu_mode", combo.get_active_id()))
        items.pack_start(graphics, False, False, 0)
        decoder = Gtk.CheckButton(label="Decode with VA-API when available")
        decoder.set_active(self.hardware_decode)
        decoder.connect("toggled", self.change_decoder)
        items.pack_start(decoder, False, False, 0)
        items.pack_start(label("Android resolution", "section-title"), False, False, 0)
        self.resolution = Gtk.ComboBoxText()
        for mode, (title, _) in RESOLUTION_MODES.items():
            self.resolution.append(mode, title)
        self.resolution.set_active_id("native")
        items.pack_start(self.resolution, False, False, 0)
        self.apply_size = button("Apply resolution", self.change_resolution)
        items.pack_start(self.apply_size, False, False, 0)
        items.pack_start(label("Android interface size", "section-title"), False, False, 0)
        self.ui_scale = Gtk.ComboBoxText()
        for mode, (title, _) in UI_SCALES.items():
            self.ui_scale.append(mode, title)
        self.ui_scale.set_active_id("normal")
        items.pack_start(self.ui_scale, False, False, 0)
        self.apply_ui_scale = button("Apply size", self.change_ui_scale)
        items.pack_start(self.apply_ui_scale, False, False, 0)
        items.pack_start(label("Sound", "section-title"), False, False, 0)
        audio = Gtk.CheckButton(label="Android audio · next start")
        audio.set_active(self.studio.options.get("audio_enabled", True))
        audio.connect("toggled", lambda toggle: self.save_option("audio_enabled", toggle.get_active()))
        items.pack_start(audio, False, False, 0)
        backend = Gtk.ComboBoxText()
        for value, name in AUDIO_BACKENDS.items():
            backend.append(value, name)
        backend.set_active_id(self.studio.options.get("audio_backend", "auto"))
        backend.connect("changed", lambda combo: self.save_option("audio_backend", combo.get_active_id()))
        items.pack_start(backend, False, False, 0)
        self.mic_button = button("Turn on computer microphone", self.toggle_microphone)
        items.pack_start(self.mic_button, False, False, 0)
        items.pack_start(button("Open library", self.leave_app_mode), False, False, 0)
        items.pack_start(button("Diagnostics and timings", self.diagnostics), False, False, 0)
        items.pack_start(button("Add Pocketdesk to menu", self.install_pocketdesk), False, False, 0)
        viewport = scroll(items)
        viewport.set_propagate_natural_height(True)
        viewport.set_max_content_height(560)
        popover.add(viewport)
        viewport.show_all()
        return popover

    def change_quality(self, combo):
        self.video_mode = combo.get_active_id()
        self.save_option("video_mode", self.video_mode)
        self.reset_display()
        self.previous_state = None
        self.show_message(f"Visor · {self.video_mode}")

    def toggle_auto_resolution(self, toggle):
        self.auto_resolution = toggle.get_active()
        self.save_option("auto_resolution", self.auto_resolution)
        self.viewport_request = None
        self.reset_display()
        self.previous_state = None
        self.update_actions()

    def build_volume(self):
        popover = Gtk.Popover.new(self.volume_button)
        items = column(8)
        items.get_style_context().add_class("menu-content")
        items.pack_start(label("Media volume", "section-title"), False, False, 0)
        self.volume_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 15, 1)
        self.volume_scale.set_size_request(210, -1)
        self.volume_scale.set_digits(0)
        self.volume_scale.get_accessible().set_name("Android media volume")
        self.volume_scale.connect("value-changed", self.queue_volume)
        items.pack_start(self.volume_scale, False, False, 0)
        popover.add(items)
        items.show_all()
        popover.connect("show", lambda _: self.run("Reading volume…", "volume", {}, self.refresh_volume))
        return popover

    def refresh_volume(self, data):
        value, minimum, maximum = data
        self.volume_syncing = True
        self.volume_scale.set_range(minimum, max(minimum + 1, maximum))
        self.volume_scale.set_value(value)
        self.volume_syncing = False

    def queue_volume(self, scale):
        if self.volume_syncing:
            return
        if self.volume_timer:
            GLib.source_remove(self.volume_timer)
        self.volume_timer = GLib.timeout_add(170, self.set_volume)

    def set_volume(self):
        if self.busy and not self.closing:
            return True
        self.volume_timer = None
        if self.studio.alive() and not self.closing:
            self.run("Adjusting volume…", "volume", {"value": round(self.volume_scale.get_value())})
        return False

    def save_option(self, key, value):
        try:
            self.studio.set_option(key, value)
        except OSError as exc:
            self.show_message(str(exc))

    def change_decoder(self, toggle):
        self.hardware_decode = toggle.get_active()
        self.save_option("hardware_decode", self.hardware_decode)
        self.reset_display()
        self.previous_state = None

    def change_resolution(self):
        mode = self.resolution.get_active_id()

        def reconnect(_):
            if not self.auto_resolution and RESOLUTION_MODES[mode][1] > 1600 and VIDEO_MODES[self.video_mode][0] < 2560:
                self.quality_combo.set_active_id("High definition")
            else:
                self.reset_display()
                self.previous_state = None
            self.show_message("Android resolution saved")

        self.run("Changing resolution…", "resolution", {"mode": mode}, reconnect)

    def change_ui_scale(self):
        def reconnect(_):
            self.reset_display()
            self.previous_state = None
            self.show_message("Interface size saved")
        self.run("Adjusting the Android interface…", "ui_scale", {"mode": self.ui_scale.get_active_id()}, reconnect)

    def toggle_microphone(self):
        enabled = not self.studio.microphone
        self.run("Updating microphone…", "microphone", {"enabled": enabled},
                 lambda _: self.show_message("Microphone on" if enabled else "Microphone off"))

    def install_pocketdesk(self):
        self.run("Adding Pocketdesk to the menu…", "install_pocketdesk", {},
                 lambda result: self.alert("Pocketdesk added to the menu", result["path"]))

    def build_library(self):
        panel = column()
        panel.set_size_request(225, -1)
        panel.get_style_context().add_class("sidebar")
        panel.pack_start(label("Devices", "section-title"), False, False, 0)
        self.engine_status = label("Checking acceleration", "engine-status")
        panel.pack_start(self.engine_status, False, False, 0)
        self.library = Gtk.ListBox()
        self.library.connect("row-selected", self.select)
        hint = label("No devices yet.\nPress New device to create your first Android.", "muted")
        hint.set_justify(Gtk.Justification.CENTER)
        hint.set_line_wrap(True)
        hint.show()
        self.library.set_placeholder(hint)
        panel.pack_start(scroll(self.library), True, True, 0)
        self.software = Gtk.CheckButton(label="Software boot")
        self.software.set_tooltip_text("Allows starting without KVM using QEMU TCG.")
        self.software.connect("toggled", lambda _: self.update_actions())
        panel.pack_start(self.software, False, False, 0)
        self.start = button("Start Android", self.start_device, "suggested-action")
        self.cold_start = button("Cold start", lambda: self.start_device(cold=True))
        self.stop = button("Stop", lambda: self.run("Stopping Android…", "stop", {}))
        for widget in (self.start, self.cold_start, self.stop):
            panel.pack_start(widget, False, False, 0)
        return panel

    def build_screen(self):
        center = column(0)
        center.get_style_context().add_class("screen")
        self.overlay = Gtk.Overlay()
        center.pack_start(self.overlay, True, True, 0)
        self.canvas = Gtk.DrawingArea(can_focus=True)
        self.canvas.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                               | Gdk.EventMask.BUTTON1_MOTION_MASK | Gdk.EventMask.SCROLL_MASK
                               | Gdk.EventMask.SMOOTH_SCROLL_MASK)
        self.canvas.connect("draw", self.draw)
        self.canvas.connect("button-press-event", self.press)
        self.canvas.connect("button-release-event", self.release)
        self.canvas.connect("motion-notify-event", self.motion)
        self.canvas.connect("focus-out-event", self.cancel_pointer)
        self.canvas.connect("scroll-event", self.wheel)
        self.canvas.connect("key-press-event", self.android_key)
        self.overlay.add(self.canvas)
        self.mic_indicator = Gtk.Image.new_from_icon_name("audio-input-microphone-symbolic", Gtk.IconSize.MENU)
        self.mic_indicator.get_style_context().add_class("microphone-indicator")
        self.mic_indicator.set_halign(Gtk.Align.END)
        self.mic_indicator.set_valign(Gtk.Align.START)
        self.mic_indicator.set_tooltip_text("Android can use the computer microphone")
        self.mic_indicator.set_no_show_all(True)
        self.overlay.add_overlay(self.mic_indicator)
        self.overlay.set_overlay_pass_through(self.mic_indicator, True)
        self.placeholder = column(12)
        self.placeholder.set_halign(Gtk.Align.CENTER)
        self.placeholder.set_valign(Gtk.Align.CENTER)
        self.placeholder.set_no_show_all(True)
        self.placeholder.get_style_context().add_class("startup-card")
        mark = logo_pixbuf(96)
        if mark:
            brand = Gtk.Image.new_from_pixbuf(mark)
            brand.show()
            self.placeholder.pack_start(brand, False, False, 6)
        self.boot_spinner = Gtk.Spinner(halign=Gtk.Align.CENTER)
        self.boot_spinner.set_size_request(38, 38)
        self.boot_spinner.set_no_show_all(True)
        self.placeholder.pack_start(self.boot_spinner, False, False, 0)
        self.empty_title = label("Welcome to Pocketdesk", "display-title")
        self.empty_title.set_xalign(.5)
        self.empty_detail = label("Make a device, start it, then drop in an APK.", "muted")
        self.empty_detail.set_xalign(.5)
        self.empty_detail.set_line_wrap(True)
        self.empty_detail.set_max_width_chars(44)
        self.boot_stage = Gtk.ProgressBar()
        self.boot_stage.set_no_show_all(True)
        self.placeholder.pack_start(self.empty_title, False, False, 0)
        self.placeholder.pack_start(self.empty_detail, False, False, 0)
        self.placeholder.pack_start(self.boot_stage, False, False, 0)
        self.welcome = column(4)
        self.welcome.set_halign(Gtk.Align.CENTER)
        self.welcome.set_no_show_all(True)
        for number, text in enumerate(WELCOME_STEPS, 1):
            step = Gtk.Box(spacing=10)
            step.get_style_context().add_class("welcome-step")
            badge = label(str(number), "step-number")
            badge.set_xalign(.5)
            badge.set_valign(Gtk.Align.CENTER)
            step.pack_start(badge, False, False, 0)
            step.pack_start(label(text), False, False, 0)
            step.show_all()
            self.welcome.pack_start(step, False, False, 0)
        self.placeholder.pack_start(self.welcome, False, False, 6)
        self.overlay.add_overlay(self.placeholder)
        self.empty_title.show()
        self.empty_detail.show()
        self.placeholder.show()

        targets = [Gtk.TargetEntry.new("text/uri-list", 0, 0)]
        self.overlay.drag_dest_set(Gtk.DestDefaults.ALL, targets, Gdk.DragAction.COPY)
        self.overlay.connect("drag-data-received", self.dropped)

        self.toolbar = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
        self.toolbar.get_style_context().add_class("toolbar")
        center.pack_end(self.toolbar, False, False, 0)
        self.android_controls = []
        for title, action in (
            ("Back", lambda: self.display.send("keyevent", "4")),
            ("Home", lambda: self.display.send("keyevent", "3")),
            ("Recent apps", lambda: self.display.send("keyevent", "187")),
            ("Portrait", lambda: self.rotate("portrait")),
            ("Landscape", lambda: self.rotate("landscape")),
        ):
            control = button(title, action)
            self.android_controls.append(control)
            self.toolbar.pack_start(control, False, False, 0)
        return center

    def build_tools(self):
        panel = column()
        panel.set_size_request(260, -1)
        panel.get_style_context().add_class("sidebar")
        panel.get_style_context().add_class("inspector")
        tabs = Gtk.Stack()
        switcher = Gtk.StackSwitcher(stack=tabs, homogeneous=True, halign=Gtk.Align.FILL)
        switcher.get_style_context().add_class("inspector-tabs")
        panel.pack_start(switcher, False, False, 0)
        panel.pack_start(tabs, True, True, 0)
        apps = column()
        self.install_btn = button("Install APK…", self.choose_apks, "suggested-action")
        apps.pack_start(self.install_btn, False, False, 0)
        self.apps = Gtk.ListBox()
        self.apps.connect("row-selected", lambda *_: self.update_actions())
        self.apps.connect("row-activated", lambda *_: self.open_app())
        self.apps_panel, self.apps_hint = self.list_panel(self.apps, "application-x-executable-symbolic",
                                                          "No installed apps")
        apps.pack_start(self.apps_panel, True, True, 0)
        self.app_actions = column(6)
        self.open_btn = button("Open app", self.open_app)
        self.shortcut_btn = button("Add to Linux menu", self.shortcut)
        for widget in (self.open_btn, self.shortcut_btn):
            self.app_actions.pack_start(widget, False, False, 0)
        apps.pack_start(self.app_actions, False, False, 0)
        tabs.add_titled(apps, "apps", "Apps")

        snapshots = column()
        self.snapshots = Gtk.ListBox()
        self.snapshots.connect("row-selected", lambda *_: self.update_actions())
        self.images_panel, self.images_hint = self.list_panel(self.snapshots, "document-save-symbolic",
                                                               "No saved images")
        snapshots.pack_start(self.images_panel, True, True, 0)
        self.save_btn = button("Save state…", self.save_snapshot, "suggested-action")
        self.restore_btn = button("Restaurar imagen", self.restore_snapshot)
        for widget in (self.save_btn, self.restore_btn):
            snapshots.pack_start(widget, False, False, 0)
        tabs.add_titled(snapshots, "images", "Images")
        return panel

    @staticmethod
    def list_panel(items, icon_name, title):
        stack = Gtk.Stack()
        card = column(8)
        card.set_valign(Gtk.Align.START)
        card.get_style_context().add_class("empty-card")
        icon = Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.LARGE_TOOLBAR)
        icon.set_halign(Gtk.Align.START)
        caption = label(title, "section-title")
        hint = label("", "muted")
        hint.set_line_wrap(True)
        hint.set_max_width_chars(27)
        for widget in (icon, caption, hint):
            card.pack_start(widget, False, False, 0)
        listing = scroll(items)
        listing.get_style_context().add_class("inspector-list")
        stack.add_named(card, "empty")
        stack.add_named(listing, "list")
        return stack, hint

    def select(self, _, row):
        if row is None:
            return
        self.selected = row.value
        self.software.set_active(self.studio.devices[self.selected].get("software", False))
        self.update_lists()
        self.update_actions()

    @staticmethod
    def fill(box, entries, selected=None):
        if selected is None and box.get_selected_row():
            selected = box.get_selected_row().value
        if getattr(box, "entries", None) == entries:
            return
        box.entries = entries
        for child in box.get_children():
            box.remove(child)
        match = None
        for value, title, detail in entries:
            row = Gtk.ListBoxRow()
            row.value = value
            content = column(2)
            content.get_style_context().add_class("item")
            first = label(title)
            first.set_ellipsize(3)
            content.pack_start(first, False, False, 0)
            if detail:
                secondary = label(detail, "muted")
                secondary.set_ellipsize(3)
                content.pack_start(secondary, False, False, 0)
            row.add(content)
            box.add(row)
            if value == selected:
                match = row
        box.show_all()
        if match or box.get_row_at_index(0):
            box.select_row(match or box.get_row_at_index(0))

    def refresh(self):
        self.state = self.studio.status()
        active = self.state["active"]
        if not self.app_mode:
            title = self.state["devices"][active]["name"] + " · Pocketdesk" if active else "Pocketdesk"
            self.set_title(title)
            self.header.set_title(title)
        self.resolution.set_active_id(self.state["devices"].get(active, {}).get("resolution", "native"))
        self.ui_scale.set_active_id(self.studio.preferred_ui_scale(active))
        self.update_library()
        self.update_lists()
        self.update_actions()
        self.software.set_visible(not self.state["accelerated"])
        self.engine_status.set_text("KVM acceleration available" if self.state["accelerated"] else "KVM acceleration not available")

    def update_lists(self):
        device = self.studio.devices.get(self.selected, {})
        self.fill(self.apps, [(package, title, package) for package, title in device.get("apps", {}).items()])
        self.fill(self.snapshots, [(name, name, "") for name in device.get("snapshots", [])])
        self.apps_panel.set_visible_child_name("list" if device.get("apps") else "empty")
        self.images_panel.set_visible_child_name("list" if device.get("snapshots") else "empty")
        self.app_actions.set_visible(bool(device.get("apps")))
        self.restore_btn.set_visible(bool(device.get("snapshots")))

    def update_library(self):
        running = self.get_application().running_devices()
        entries = [(key, device["name"], NAMES[device["profile"]] + (" · Running" if key in running else ""))
                   for key, device in self.studio.devices.copy().items()]
        if entries != self.library_state:
            self.library_state = entries
            self.fill(self.library, entries, self.selected)
            self.update_actions()

    def update_actions(self):
        if not hasattr(self, "snapshots"):
            return
        active = self.studio.active if self.studio.alive() else None
        ready = bool(active and self.studio.ready)
        selected_running = ready and self.selected == active
        running = self.get_application().running_devices()
        already_running = self.selected in running
        can_boot = self.studio.accelerated or self.software.get_active()
        start = not self.busy and bool(self.selected) and (already_running or can_boot)
        self.start.set_label("Show device" if already_running else
                             "Start in another window" if active else "Start Android")
        self.start.set_sensitive(start)
        self.cold_start.set_sensitive(start and not already_running)
        self.stop.set_sensitive(not self.busy and bool(active))
        self.install_btn.set_sensitive(not self.busy and selected_running)
        self.apk_load.set_sensitive(self.install_btn.is_sensitive())
        self.apk_publish.set_sensitive(self.install_btn.is_sensitive())
        self.apply_size.set_sensitive(not self.busy and ready)
        self.resolution.set_sensitive(not self.busy and ready)
        self.ui_scale.set_sensitive(not self.busy and ready)
        self.apply_ui_scale.set_sensitive(not self.busy and ready)
        self.quality_combo.set_sensitive(not self.auto_resolution)
        self.fit_resolution.set_sensitive(not self.busy)
        self.volume_button.set_sensitive(ready and self.studio.audio_enabled)
        self.mic_button.set_sensitive(not self.busy and ready and self.studio.audio_enabled)
        microphone = ready and self.studio.microphone
        self.mic_button.set_label("Turn off microphone" if microphone else "Turn on computer microphone")
        self.mic_indicator.set_visible(microphone)
        app = self.apps.get_selected_row()
        self.open_btn.set_sensitive(not self.busy and selected_running and app is not None)
        self.shortcut_btn.set_sensitive(not self.busy and app is not None)
        self.save_btn.set_sensitive(not self.busy and selected_running)
        self.restore_btn.set_sensitive(start and not already_running and self.snapshots.get_selected_row() is not None)
        self.apps_hint.set_text("Select an APK or drop it onto Android." if selected_running
                                else "Start this device to install an APK.")
        self.images_hint.set_text("Save the current Android state to return to this point." if selected_running
                                  else "Start this device to save its state.")
        for control in self.android_controls:
            control.set_sensitive(not self.busy and ready)

    def show_message(self, message):
        self.status.set_text(message)
        self.status.set_tooltip_text(message)

    def select_device(self, device):
        for row in self.library.get_children():
            if row.value == device:
                self.library.select_row(row)
                break

    def launch(self, device, package):
        self.present()
        self.select_device(device)
        def shown(result):
            self.app_mode = True
            name = result["name"]
            self.set_size_request(480, 320)
            self.set_title(name)
            self.header.set_title(name)
            self.header.set_subtitle(None)
            self.resize(1060, 670)
            self.reset_display()
            self.update_chrome()
            self.canvas.grab_focus()
            self.show_message(f"Opening {name}…")
        self.run("Preparing app…", "launch", {"device": device, "package": package}, shown)

    def leave_app_mode(self):
        self.app_mode = False
        self.set_size_request(820, 560)
        self.set_title("Pocketdesk")
        self.header.set_title("Pocketdesk")
        self.set_icon(None)
        self.update_chrome()

    def update_chrome(self):
        self.header.set_visible(not self.full)
        self.status.set_visible(not self.full and not self.app_mode)
        for widget in (self.left, self.right, self.new_button, self.machine, self.apk_menu):
            widget.set_visible(not self.full and not self.app_mode)
        self.toolbar.set_visible(not self.app_mode and not self.full)

    def run(self, message, action, data, done=None):
        if self.busy or self.closing:
            return
        if action in ("start", "launch"):
            self.pending_device = data["device"]
        if action == "stop" and not self.busy and not self.closing:
            self.stopping = True
        def task():
            with self.studio.lock:
                return self.studio.action(action, data)
        self.run_work(message, task, done)

    def run_work(self, message, task, done=None):
        if self.busy or self.closing:
            return
        self.busy = True
        self.show_message(message)
        self.update_actions()
        future = self.work.submit(task)
        future.add_done_callback(lambda result: GLib.idle_add(self.finish, result, done))

    def finish(self, future, done):
        self.busy = False
        self.stopping = False
        self.pending_device = None
        if self.closing:
            self.shutdown()
            return False
        try:
            result = future.result()
        except (StudioError, OSError, subprocess.TimeoutExpired, ValueError) as exc:
            self.show_message(str(exc))
            self.alert("The operation could not be completed", str(exc))
        else:
            if done:
                done(result)
            else:
                self.show_message("Ready")
        self.refresh()
        return False

    def alert(self, title, detail):
        dialog = Gtk.MessageDialog(transient_for=self, modal=True, buttons=Gtk.ButtonsType.CLOSE,
                                   message_type=Gtk.MessageType.INFO, text=title)
        dialog.format_secondary_text(detail)
        dialog.run()
        dialog.destroy()

    def diagnostics(self):
        state = self.studio.status()
        session = self.display.session
        decoder = session.decoder if session and session.decoder else "No active video"
        dimensions = f"{self.pixbuf.get_width()} × {self.pixbuf.get_height()}" if self.pixbuf else "No frames"
        audio_failure = self.studio.audio_failure() if state["active"] else ""
        backend = AUDIO_BACKENDS.get(self.studio.audio_backend, "No session")
        if self.hardware_decode and session and not session.render_node and not session.decoder:
            decoder = "CPU · no accessible VA-API device"
        times = "\n".join(f"{name}: {seconds:.2f} s" for name, seconds in self.studio.milestones.copy().items())
        if session and session.first_frame_at and session.frames > 1:
            elapsed = time.monotonic() - session.first_frame_at
            if elapsed > 1:
                times += f"\nFrames received: {(session.frames - 1) / elapsed:.1f} fps average"
        self.alert("Environment diagnostics", f"SDK: {state['sdk']}\n\n{state['acceleration']}\n\n"
                   f"GPU Android: {GPU_MODES.get(self.studio.gpu_mode, self.studio.gpu_mode)}\n"
                   f"Renderer: {self.studio.renderer or 'not reported by Android yet'}\n"
                   f"Viewer decoding: {decoder}\n\n"
                   f"Viewer resolution: {dimensions}\n"
                   f"Fit to window: {'on' if self.auto_resolution else 'manual'}\n"
                   f"Sound path: {backend} · PulseAudio {self.studio.pulse_status or 'not evaluated'}\n"
                   f"{audio_failure + chr(10) if audio_failure else ''}"
                   f"Microphone: {'enabled' if self.studio.microphone and state['active'] else 'disabled'}\n\n"
                   f"{times or 'No boot data'}\n\n"
                   f"FFmpeg viewer: {self.display.ffmpeg or 'not available'}\n\n"
                   f"Registro: {self.studio.log}" + (f"\n\n{state['error']}" if state["error"] else ""))

    def new_device(self):
        if self.busy:
            return
        state = self.studio.status()
        if not state["sdk_ready"] or not state["images"]:
            self.alert("An Android image is required", "Install Android Emulator, Platform-Tools and a compatible image in the SDK.")
            return
        dialog = Gtk.Dialog(title="New device", transient_for=self, modal=True)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        create = dialog.add_button("Create device", Gtk.ResponseType.OK)
        create.get_style_context().add_class("suggested-action")
        dialog.set_default_response(Gtk.ResponseType.OK)
        content = dialog.get_content_area()
        content.get_style_context().add_class("dialog-content")
        model = Gtk.ComboBoxText()
        for key, profile in sorted(PROFILES.items(), key=lambda item: (item[1]["category"], item[1]["name"])):
            model.append(key, f"{profile['category']} · {profile['name']} · {profile['width']} × {profile['height']}")
        model.set_active_id("pixel-9" if self.studio.accelerated else "compact")
        image = Gtk.ComboBoxText()
        for path in state["images"]:
            image.append(path, " · ".join(path.split(";")[1:]))
        image.set_active(0)
        name = Gtk.Entry(placeholder_text="Mi Android", max_length=64, activates_default=True)
        orientation = Gtk.ComboBoxText()
        orientation.append("portrait", "Portrait")
        orientation.append("landscape", "Landscape")
        name.set_text(NAMES[model.get_active_id()])
        orientation.set_active_id(PROFILES[model.get_active_id()]["defaultOrientation"])

        def model_changed(_):
            name.set_text(NAMES[model.get_active_id()])
            orientation.set_active_id(PROFILES[model.get_active_id()]["defaultOrientation"])

        model.connect("changed", model_changed)
        for title, widget in (("Model", model), ("Android image", image), ("Name", name),
                              ("Initial orientation", orientation)):
            content.pack_start(label(title), False, False, 3)
            content.pack_start(widget, False, False, 3)
        content.show_all()
        response = dialog.run()
        data = {"profile": model.get_active_id(), "image": image.get_active_id(), "name": name.get_text(),
                "orientation": orientation.get_active_id()}
        dialog.destroy()
        if response == Gtk.ResponseType.OK:
            def created(result):
                self.selected = result["device"]
                self.show_message("Device created. Press Start Android.")
            self.run("Creating device…", "create", data, created)

    def start_device(self, snapshot="", cold=False):
        app = self.get_application()
        device = self.selected
        existing = app.running_devices().get(device)
        if existing:
            existing.present()
            return
        target = app.window_for_device(device, self)
        target.select_device(device)
        target.run("Starting Android…", "start", {"device": device,
                   "software": self.software.get_active(), "snapshot": snapshot, "cold": cold},
                   lambda _: target.show_message("Android is booting."))

    def rotate(self, mode):
        def reconnect(result):
            self.reset_display()
            self.previous_state = None
            actual = result["orientation"]
            if actual == mode:
                self.show_message("Orientation applied and saved")
            elif actual:
                self.show_message("Preference saved. The screen keeps another orientation.")
            else:
                self.show_message("Preference saved. Android did not report the current orientation.")
        self.run("Changing orientation…", "orientation", {"mode": mode}, reconnect)

    def save_snapshot(self):
        dialog = Gtk.Dialog(title="Save Android state", transient_for=self, modal=True)
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Save", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        entry = Gtk.Entry(placeholder_text="my-image", max_length=40, activates_default=True)
        content = dialog.get_content_area()
        content.get_style_context().add_class("dialog-content")
        content.pack_start(label("Image name"), False, False, 4)
        content.pack_start(entry, False, False, 4)
        content.show_all()
        response = dialog.run()
        name = entry.get_text()
        dialog.destroy()
        if response == Gtk.ResponseType.OK:
            self.run("Saving image…", "save", {"name": name},
                     lambda _: self.show_message(f"Imagen guardada · {name}"))

    def restore_snapshot(self):
        row = self.snapshots.get_selected_row()
        if row:
            dialog = Gtk.MessageDialog(transient_for=self, modal=True, buttons=Gtk.ButtonsType.OK_CANCEL,
                                       message_type=Gtk.MessageType.QUESTION, text=f"Restaurar {row.value}")
            dialog.format_secondary_text("Device data will return to the moment you saved the image.")
            response = dialog.run()
            dialog.destroy()
            if response == Gtk.ResponseType.OK:
                self.start_device(row.value)

    def open_app(self):
        row = self.apps.get_selected_row()
        if row and self.open_btn.is_sensitive():
            self.run("Opening app…", "open", {"package": row.value})

    def shortcut(self):
        row = self.apps.get_selected_row()
        if row:
            self.run("Adding app to the menu…", "shortcut",
                     {"package": row.value, "device": self.selected, "install": True},
                     lambda result: self.alert("App added to the Linux menu", result["path"]))

    def choose_apks(self, register=False):
        dialog = Gtk.FileChooserNative(title="Install APK", transient_for=self,
                                       action=Gtk.FileChooserAction.OPEN,
                                       accept_label="Install and add to menu" if register else "Install")
        dialog.set_select_multiple(True)
        apk = Gtk.FileFilter(name="Archivos APK")
        apk.add_pattern("*.[aA][pP][kK]")
        dialog.add_filter(apk)
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            self.install(dialog.get_filenames(), register=register)
        dialog.destroy()

    def dropped(self, _, context, x, y, selection, info, timestamp):
        active = self.studio.active
        if self.studio.ready and self.studio.alive() and not self.busy:
            for row in self.library.get_children():
                if row.value == active:
                    self.library.select_row(row)
                    break
        paths = [Gio.File.new_for_uri(uri).get_path() for uri in selection.get_uris()]
        accepted = self.install([path for path in paths if path])
        Gtk.drag_finish(context, accepted, False, timestamp)

    def install(self, filenames, register=False):
        paths = [Path(name) for name in filenames if Path(name).suffix.lower() == ".apk"]
        if not paths or not self.install_btn.is_sensitive():
            self.show_message("Select or drop APK files while Android is running.")
            return False

        def task():
            results = []
            with self.studio.lock:
                for path in paths:
                    try:
                        result = self.studio.install(path, path.stem)
                    except (StudioError, OSError, subprocess.TimeoutExpired, ValueError) as exc:
                        results.append((False, f"{path.name} · {exc}"))
                        continue
                    if register:
                        try:
                            self.studio.shortcut({"device": self.studio.active, "package": result["package"],
                                                  "install": True})
                        except (StudioError, OSError) as exc:
                            results.append((False, f"{path.name} was installed on Android but could not be added to the menu · {exc}"))
                            continue
                    results.append((True, path.name))
            return results

        def done(results):
            failures = [text for ok, text in results if not ok]
            action = "Apps added to the menu" if register else "APKs installed"
            self.show_message(f"{action} · {len(results) - len(failures)} of {len(results)}")
            if failures:
                self.alert("Some APKs could not be installed", "\n\n".join(failures))
        self.run_work("Installing APKs…", task, done)
        return True

    def reset_display(self):
        self.display.disconnect()
        self.pixbuf = None
        self.bounds = None
        self.canvas.queue_draw()

    def window_state_changed(self, _, event):
        self.minimized = bool(event.new_window_state & Gdk.WindowState.ICONIFIED)
        return False

    def tick(self):
        if self.closing:
            self.show_boot_progress(self.studio.phase if self.studio.phase.startswith("Saving")
                                    else "Closing Android", "The device disk is kept.",
                                    animated=True)
            return True
        self.update_library()
        active = self.studio.active if self.studio.alive() else None
        serial = self.studio.serial if (active and self.studio.ready and not self.studio.launching
                                       and not self.minimized and not self.stopping) else None
        error = self.studio.error
        if not active and self.studio.process and self.studio.process.returncode and not error:
            self.studio.error = error = self.studio.log_tail() or "Android closed during boot."
        state = (active, serial, error)
        if state != self.previous_state:
            self.previous_state = state
            self.reset_display()
            if serial:
                self.show_message("Android is ready")
                try:
                    mode = "Adaptive" if self.auto_resolution else self.video_mode
                    viewport = self.capture_viewport() if self.auto_resolution else None
                    self.display.connect(serial, mode, self.hardware_decode, viewport)
                except StudioError as exc:
                    self.show_message(str(exc))
            if error:
                self.show_message(error)
            self.refresh()
        self.placeholder.set_visible(self.pixbuf is None)
        if self.pixbuf is None:
            session = self.display.session
            title = ("Welcome to Pocketdesk" if not active else "Waiting for video…" if serial
                     else (self.studio.phase or "Booting Android") + "…")
            elapsed = time.monotonic() - self.studio.started_at if active and self.studio.started_at else 0
            detail = ("Open Diagnostics to see the log." if error
                      else "Make a device, start it, then drop in an APK." if not active
                      else "Install FFmpeg to see Android." if not self.display.ffmpeg
                      else (session.error if session and session.error else f"Elapsed · {elapsed:.1f} s"))
            step = 3 if serial else 2 if self.studio.launching and self.studio.ready else 1
            self.show_boot_progress(title, detail, animated=bool(active and not self.minimized), step=step,
                                    idle=not active and not error)
        self.sync_viewport()
        return True

    def capture_viewport(self):
        scale = self.canvas.get_scale_factor()
        margin = 0 if self.full or self.app_mode else 36
        width = (self.canvas.get_allocated_width() - margin) * scale
        height = (self.canvas.get_allocated_height() - margin) * scale
        return (width, height) if min(width, height) >= 160 else None

    def sync_viewport(self):
        session = self.display.session
        if not self.auto_resolution or not session or not session.geometry or self.busy:
            return
        viewport = self.capture_viewport()
        if not viewport or viewport == session.viewport:
            return
        if viewport != self.viewport_request:
            self.viewport_request = viewport
            self.viewport_changed_at = time.monotonic()
            return
        if time.monotonic() - self.viewport_changed_at < .45 or self.gesture:
            return
        self.display.connect(session.serial, "Adaptive", self.hardware_decode, viewport)

    def show_boot_progress(self, title, detail, animated=False, step=0, idle=False):
        self.empty_title.set_text(title)
        self.empty_detail.set_text(detail)
        self.boot_spinner.set_visible(animated)
        if animated and not self.boot_spinner.get_property("active"):
            self.boot_spinner.start()
        elif not animated:
            self.boot_spinner.stop()
        self.welcome.set_visible(idle)
        self.boot_stage.set_visible(animated and step > 0)
        self.boot_stage.set_fraction(step / 4)
        self.placeholder.show()

    def paint_latest_frame(self):
        frame = self.display.take_frame()
        if frame and not self.closing:
            if "First frame" not in self.studio.milestones:
                self.studio.mark("First frame")
            width, height, pixels = frame
            self.pixbuf = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(pixels),
                GdkPixbuf.Colorspace.RGB, False, 8, width, height, width * 3)
            self.placeholder.hide()
            self.boot_spinner.stop()
            self.canvas.queue_draw()
        return False

    def draw(self, widget, cr):
        background = (0, 0, 0) if self.full else self.screen_rgb
        cr.set_source_rgb(*background)
        cr.paint()
        if self.pixbuf is None:
            return True
        width = self.pixbuf.get_width()
        height = self.pixbuf.get_height()
        view_width, view_height = widget.get_allocated_width(), widget.get_allocated_height()
        margin = 0 if self.full or self.app_mode else 18
        scale = max(.01, min((view_width - margin * 2) / width, (view_height - margin * 2) / height))
        x = (view_width - width * scale) / 2
        y = (view_height - height * scale) / 2
        self.bounds = (x, y, width * scale, height * scale, width > height)
        cr.translate(x, y)
        cr.scale(scale, scale)
        Gdk.cairo_set_source_pixbuf(cr, self.pixbuf, 0, 0)
        cr.rectangle(0, 0, width, height)
        cr.fill()
        return True

    def coordinates(self, event, clamp=False):
        if not self.bounds:
            return None
        x, y, width, height, landscape = self.bounds
        rx, ry = (event.x - x) / width, (event.y - y) / height
        if not clamp and not (0 <= rx < 1 and 0 <= ry < 1):
            return None
        return self.display.position(rx, ry, landscape)

    def press(self, widget, event):
        position = self.coordinates(event)
        if event.button not in (1, 3) or not position:
            return False
        widget.grab_focus()
        if event.button == 3:
            self.display.send("swipe", *position, *position, "500")
            return True
        session = self.display.session
        direct = bool(session and session.direct_touch)
        now = time.monotonic()
        self.gesture = (position, now, direct)
        self.pointer_updated = now
        if direct:
            self.display.send("motionevent", "DOWN", *position)
        return True

    def motion(self, _, event):
        if not self.gesture or not self.gesture[2]:
            return False
        now = time.monotonic()
        if now - self.pointer_updated >= .04:
            position = self.coordinates(event, clamp=True)
            if position:
                self.display.send("motionevent", "MOVE", *position)
                self.pointer_updated = now
        return True

    def cancel_pointer(self, *_):
        if self.gesture and self.gesture[2]:
            self.display.send("motionevent", "UP", *self.gesture[0])
        self.gesture = None
        return False

    def release(self, _, event):
        if event.button != 1 or not self.gesture:
            return False
        start, started, direct = self.gesture
        self.gesture = None
        end = self.coordinates(event, clamp=True)
        if direct:
            self.display.send("motionevent", "UP", *(end or start))
            return True
        if not end:
            return False
        elapsed = round((time.monotonic() - started) * 1000)
        stationary = sum(abs(int(a) - int(b)) for a, b in zip(start, end)) < 12
        if stationary and elapsed < 400:
            self.display.send("tap", *end)
        else:
            self.display.send("swipe", *start, *end, str(450 if stationary else max(70, min(220, elapsed // 2))))
        return True

    def wheel(self, _, event):
        point = self.coordinates(event)
        if not point:
            return False
        if event.direction == Gdk.ScrollDirection.SMOOTH:
            _, dx, dy = event.get_scroll_deltas()
        else:
            dx, dy = {Gdk.ScrollDirection.UP: (0, -1), Gdk.ScrollDirection.DOWN: (0, 1),
                      Gdk.ScrollDirection.LEFT: (-1, 0), Gdk.ScrollDirection.RIGHT: (1, 0)}.get(event.direction, (0, 0))
        now = time.monotonic()
        if now - self.last_scroll >= .12 and (dx or dy):
            self.last_scroll = now
            landscape = self.bounds[-1]
            start = self.display.position(.5, .5, landscape)
            end = self.display.position(.5 - max(-1, min(1, dx)) * .24,
                                        .5 - max(-1, min(1, dy)) * .24, landscape)
            if start and end:
                self.display.send("swipe", *start, *end, "100")
        return True

    def android_key(self, _, event):
        if not self.display.session:
            return False
        key = Gdk.keyval_name(event.keyval)
        if event.state & Gdk.ModifierType.CONTROL_MASK and key in ("v", "V"):
            Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).request_text(self.paste_text, None)
            return True
        session = self.display.session
        if session.key_combinations:
            if event.state & Gdk.ModifierType.CONTROL_MASK and key.lower() in KEY_SHORTCUTS:
                self.display.send("keycombination", "113", KEY_SHORTCUTS[key.lower()])
                return True
            if key == "ISO_Left_Tab":
                self.display.send("keycombination", "59", "61")
                return True
        if (key == "Escape" and not self.full) or (key == "Left" and event.state & Gdk.ModifierType.MOD1_MASK):
            self.display.send("keyevent", "4")
            return True
        if key in KEYS:
            self.display.send("keyevent", KEYS[key])
            return True
        value = Gdk.keyval_to_unicode(event.keyval)
        if 32 <= value <= 126 and not event.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK):
            self.display.send("text", "%s" if value == 32 else chr(value))
            return True
        return False

    def paste_text(self, _, text, data):
        if not text:
            return
        if len(text) > 1024 or any(not 32 <= ord(char) <= 126 for char in text) or "%s" in text:
            self.show_message("Direct paste supports up to 1024 ASCII characters on a single line.")
            return
        self.display.send("text", text.replace(" ", "%s"))

    def global_key(self, _, event):
        volume = {Gdk.KEY_F8: "164", Gdk.KEY_F9: "25", Gdk.KEY_F10: "24",
                  Gdk.KEY_AudioMute: "164", Gdk.KEY_AudioLowerVolume: "25",
                  Gdk.KEY_AudioRaiseVolume: "24"}.get(event.keyval)
        if volume and self.display.session and self.studio.audio_enabled:
            self.display.send("keyevent", volume)
            return True
        if event.keyval == Gdk.KEY_F11 or (self.full and event.keyval == Gdk.KEY_Escape):
            self.toggle_full()
            return True
        return False

    def toggle_full(self):
        self.full = not self.full
        if self.full:
            self.fullscreen()
            self.canvas.grab_focus()
        else:
            self.unfullscreen()
        self.update_chrome()
        self.canvas.queue_draw()

    def close_request(self, *_):
        self.closing = True
        if not self.busy:
            self.shutdown()
        return True

    def shutdown(self):
        if self.volume_timer:
            GLib.source_remove(self.volume_timer)
            self.volume_timer = None
        self.reset_display()
        self.display.input.shutdown(wait=False, cancel_futures=True)

        def stop():
            try:
                with self.studio.lock:
                    self.studio.action("stop", {})
            except (OSError, StudioError, subprocess.TimeoutExpired) as exc:
                print(exc, file=sys.stderr)
                if self.studio.alive():
                    self.studio.process.terminate()
        def finish(_):
            GLib.source_remove(self.timer)
            self.destroy()
            return False

        self.work.submit(stop).add_done_callback(lambda result: GLib.idle_add(finish, result))
        self.work.shutdown(wait=False)


class Application(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="io.pocketdesk.Pocketdesk", flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.window = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        AVDS.mkdir(parents=True, exist_ok=True)
        (DATA / "emulator").mkdir(exist_ok=True)
        self.studio = Studio()
        mark = logo_pixbuf(128)
        if mark:
            Gtk.Window.set_default_icon(mark)
        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), self.css,
                                                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self.apply_theme()
        settings = Gtk.Settings.get_default()
        for name in ("gtk-theme-name", "gtk-application-prefer-dark-theme"):
            settings.connect(f"notify::{name}", lambda *_: self.apply_theme())
        self.interface = None
        source = Gio.SettingsSchemaSource.get_default()
        if source and source.lookup("org.gnome.desktop.interface", True):
            self.interface = Gio.Settings.new("org.gnome.desktop.interface")
            self.interface.connect("changed::color-scheme", lambda *_: self.apply_theme())
            self.apply_theme()

    def apply_theme(self):
        settings = Gtk.Settings.get_default()
        scheme = self.interface.get_string("color-scheme") if getattr(self, "interface", None) else ""
        theme = theme_module.choose_theme(
            theme_module.requested_theme(), scheme,
            settings.get_property("gtk-application-prefer-dark-theme"),
            settings.get_property("gtk-theme-name") or "")
        self.css.load_from_data(theme_module.stylesheet(theme).encode())
        screen = theme_module.tokens(theme)["pd_screen"]
        Window.screen_rgb = tuple(int(screen[i:i + 2], 16) / 255 for i in (1, 3, 5))
        for window in self.get_windows():
            if hasattr(window, "canvas"):
                window.canvas.queue_draw()

    def do_activate(self):
        if self.window is None:
            self.window = self.new_window()
        self.window.present()

    def new_window(self):
        window = Window(self, Studio(self.studio))
        window.connect("destroy", self.window_closed)
        return window

    def window_closed(self, window):
        if self.window is window:
            self.window = None

    def running_devices(self):
        devices = {}
        for window in self.get_windows():
            controller = getattr(window, "studio", None)
            if controller is not None and controller.alive():
                devices[controller.active] = window
            elif getattr(window, "pending_device", None):
                devices[window.pending_device] = window
        return devices

    def window_for_device(self, device, source):
        existing = self.running_devices().get(device)
        if existing:
            target = existing
        elif not source.studio.alive() and not source.busy and not source.closing:
            target = source
        else:
            target = self.new_window()
        target.present()
        return target

    def do_command_line(self, command_line):
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--app", nargs=2, metavar=("DEVICE", "PACKAGE"))
        try:
            args = parser.parse_args(command_line.get_arguments()[1:])
        except SystemExit as exc:
            return exc.code
        if args.app:
            target = self.running_devices().get(args.app[0])
            if target is None:
                if self.window is None:
                    self.window = self.new_window()
                target = self.window_for_device(args.app[0], self.window)
            target.launch(*args.app)
        else:
            self.activate()
            if self.window.app_mode:
                self.window.leave_app_mode()
        return 0
