"""Adwaita application entry point."""

from __future__ import annotations

import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")

from gi.repository import Adw, Gdk, Gio, Gtk

from .. import APP_ID
from .window import TagRipWindow


def _load_css() -> None:
    css_path = Path(__file__).with_name("style.css")
    if not css_path.exists():
        return
    provider = Gtk.CssProvider()
    provider.load_from_path(str(css_path))
    display = Gdk.Display.get_default()
    if display:
        Gtk.StyleContext.add_provider_for_display(
            display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )


class TagRipApp(Adw.Application):
    def __init__(self, fake_disc: bool = False):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.fake_disc = fake_disc
        self.connect("activate", self.on_activate)
        self.connect("startup", self.on_startup)

    def on_startup(self, *_args) -> None:
        _load_css()
        self._add_action("preferences", self.on_preferences)
        self._add_action("about", self.on_about)
        self._add_action("quit", lambda *_: self.quit())
        self.set_accels_for_action("app.quit", ["<Ctrl>q"])
        self.set_accels_for_action("win.load-disc", ["<Ctrl>d"])
        self.set_accels_for_action("win.open-files", ["<Ctrl>o"])
        self.set_accels_for_action("win.save-tags", ["<Ctrl>s"])
        self.set_accels_for_action("win.rip", ["<Ctrl>r"])
        self.set_accels_for_action("win.undo", ["<Ctrl>z"])
        self.set_accels_for_action("win.redo", ["<Ctrl><Shift>z", "<Ctrl>y"])

    def _add_action(self, name, callback) -> None:
        action = Gio.SimpleAction.new(name, None)
        action.connect("activate", callback)
        self.add_action(action)

    def on_activate(self, *_args) -> None:
        window = self.props.active_window
        if window is None:
            window = TagRipWindow(self, fake_disc=self.fake_disc)
        window.present()
        if self.fake_disc and not window.album.tracks:
            window.load_fake_disc()

    def on_preferences(self, *_args) -> None:
        window = self.props.active_window
        if window:
            window.show_preferences()

    def on_about(self, *_args) -> None:
        from .. import APP_NAME, __version__

        about = Adw.AboutDialog(
            application_name=APP_NAME,
            application_icon=APP_ID,
            version=__version__,
            comments="Rip audio CDs and edit tags without fighting the metadata.",
            license_type=Gtk.License.MIT_X11,
            developers=["TagRip contributors"],
        )
        about.present(self.props.active_window)


def run_app(fake_disc: bool = False) -> int:
    app = TagRipApp(fake_disc=fake_disc)
    return app.run(sys.argv[:1])
