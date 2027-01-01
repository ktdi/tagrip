"""Main TagRip window: disc loading, tag editor, and ripping."""

from __future__ import annotations

import subprocess
import os
import tempfile
import threading
import time
from copy import deepcopy
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")

from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk

from ..photo_tags import apply_tags, choose_backend, read_photo
from ..camera import Camera, camera_unavailable_reason, save_frame
from ..disc import DriveError, RealDrive, get_drive, read_toc_resilient, resolve_device
from ..encode import available_formats
from ..fake_disc import fake_album, fake_matches, fake_toc
from ..filenames import DISC_TYPE_LABELS, DISC_TYPES, preview_path
from ..helpers import (
    apply_audiobook_album_defaults,
    apply_audiobook_output_defaults,
    apply_filename_guesses,
    apply_title_case,
    copy_album_artist,
    name_audiobook_tracks,
    preserve_album_fields,
    set_field,
    split_artist_title,
    swap_artist_title,
)
from ..history import (
    EditHistory,
    HistoryEntry,
    apply_album_snapshot,
    snapshot_album,
)
from ..metadata import MetadataError, apply_match, lookup_disc
from ..models import Album, ReleaseMatch, format_duration
from ..rip_modes import RIP_MODE_LABELS, RIP_MODES, default_rip_mode
from ..ripper import RipJob
from ..session import (
    AudiobookSession,
    apply_session_to_album,
    clear_session,
    load_session,
    save_session,
)
from ..settings import Settings, load_settings, save_settings
from ..tags import (
    detect_mime,
    load_files,
    load_folder,
    restore_file_snapshots,
    save_album_tags,
    snapshot_album_files,
)


FORMATS = [("flac", "FLAC"), ("mp3", "MP3"), ("ogg", "Ogg Vorbis"), ("opus", "Opus")]


class TrackRow(Gtk.ListBoxRow):
    def __init__(self, track, on_changed, on_toggled, on_edit_start, on_edit_end):
        super().__init__()
        self.track = track
        self.on_changed = on_changed
        self.on_edit_start = on_edit_start
        self.on_edit_end = on_edit_end
        self.add_css_class("track-row")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_margin_top(2)
        box.set_margin_bottom(2)
        self.check = Gtk.CheckButton()
        self.check.set_active(track.selected)
        self.check.set_tooltip_text("Include this track when ripping or applying helpers")
        self.check.connect("toggled", lambda *_: on_toggled(self))
        self.number = Gtk.Label(label=f"{track.number:02d}", width_chars=3, xalign=1)
        self.number.add_css_class("mono")
        self.title = Gtk.Entry()
        self.title.set_hexpand(True)
        self.title.set_text(track.title)
        self.title.set_placeholder_text("Track title")
        self.title.connect("changed", self._title_changed)
        self._watch_focus(self.title)
        self.artist = Gtk.Entry()
        self.artist.set_hexpand(True)
        self.artist.set_text(track.artist)
        self.artist.set_placeholder_text("Track artist")
        self.artist.connect("changed", self._artist_changed)
        self._watch_focus(self.artist)
        self.duration = Gtk.Label(label=format_duration(track.duration_seconds), width_chars=6, xalign=1)
        self.duration.add_css_class("mono")
        self.status = Gtk.Label(label=track.status or "", width_chars=12, xalign=0)
        self.status.add_css_class("mono")
        for widget in (self.check, self.number, self.title, self.artist, self.duration, self.status):
            box.append(widget)
        self.set_child(box)

    def _watch_focus(self, entry: Gtk.Entry) -> None:
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda *_: self.on_edit_start())
        focus.connect("leave", lambda *_: self.on_edit_end())
        entry.add_controller(focus)

    def _title_changed(self, entry: Gtk.Entry) -> None:
        self.on_edit_start()
        self.track.title = entry.get_text()
        self.on_changed()

    def _artist_changed(self, entry: Gtk.Entry) -> None:
        self.on_edit_start()
        self.track.artist = entry.get_text()
        self.on_changed()

    def refresh(self) -> None:
        self.number.set_text(f"{self.track.number:02d}")
        if self.title.get_text() != self.track.title:
            self.title.set_text(self.track.title)
        if self.artist.get_text() != self.track.artist:
            self.artist.set_text(self.track.artist)
        self.duration.set_text(format_duration(self.track.duration_seconds))
        self.status.set_text(self.track.status or "")
        self.check.set_active(self.track.selected)


class TagRipWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application, fake_disc: bool = False):
        super().__init__(application=app, title="TagRip")
        self.fake_disc = fake_disc
        self.settings: Settings = load_settings()
        self.album = Album()
        self.matches: list[ReleaseMatch] = []
        self.toc = None
        self.drive = get_drive(fake=fake_disc)
        self.rip_job: RipJob | None = None
        self._updating = False
        self._rows: list[TrackRow] = []
        self.history = EditHistory()
        self._edit_baseline = None
        self._keep_album_on_load = False
        self._lookup_token = 0
        self._lookup_busy = False
        self.audiobook_session: AudiobookSession = AudiobookSession()
        self._naming_style = ""
        self._session_hold_clear = False
        self._loading = False
        self._load_cancel = threading.Event()
        self._load_token = 0
        self._io_busy = False
        self.set_default_size(self.settings.window_width, self.settings.window_height)
        self.connect("close-request", self._on_close)
        self._install_undo_keys()

        self._install_actions()
        self.toast_overlay = Adw.ToastOverlay()
        self.set_content(self.toast_overlay)

        toolbar = Adw.ToolbarView()
        self.toast_overlay.set_child(toolbar)
        toolbar.add_top_bar(self._build_header())
        toolbar.add_top_bar(self._build_session_banner())

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        toolbar.set_content(self.stack)
        self.stack.add_named(self._build_empty(), "empty")
        self.stack.add_named(self._build_editor(), "editor")
        toolbar.add_bottom_bar(self._build_bottom())
        self._show_empty()

    # ----- chrome -----

    def _install_actions(self) -> None:
        for name, handler in (
            ("load-disc", lambda *_: self.load_disc()),
            ("open-files", lambda *_: self.open_files()),
            ("open-folder", lambda *_: self.open_folder()),
            ("save-tags", lambda *_: self.save_tags()),
            ("rip", lambda *_: self.start_rip()),
            ("choose-match", lambda *_: self.show_match_picker()),
            ("look-up-online", lambda *_: self.look_up_online()),
            ("clear-audiobook-session", lambda *_: self.clear_audiobook_session()),
            ("undo", lambda *_: self.undo()),
            ("redo", lambda *_: self.redo()),
        ):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", handler)
            self.add_action(action)

    def _build_header(self) -> Adw.HeaderBar:
        header = Adw.HeaderBar()
        load_btn = Gtk.Button(label="Load Disc")
        load_btn.add_css_class("suggested-action")
        load_btn.set_action_name("win.load-disc")
        header.pack_start(load_btn)

        open_btn = Gtk.MenuButton(label="Open")
        menu = Gio.Menu()
        menu.append("Open files…", "win.open-files")
        menu.append("Open folder…", "win.open-folder")
        open_btn.set_menu_model(menu)
        header.pack_start(open_btn)

        photo_btn = Gtk.Button(label="Tags from photo")
        photo_btn.connect("clicked", lambda *_: self.choose_tag_photo())
        header.pack_start(photo_btn)

        camera_btn = Gtk.Button(icon_name="camera-photo-symbolic")
        camera_btn.connect("clicked", lambda *_: self.take_tag_photo())
        self.camera_button = camera_btn
        self._sync_camera_button()
        header.pack_start(camera_btn)

        self.undo_button = Gtk.Button(label="Undo")
        self.undo_button.set_tooltip_text("Undo (Ctrl+Z)")
        self.undo_button.set_action_name("win.undo")
        header.pack_start(self.undo_button)

        self.redo_button = Gtk.Button(label="Redo")
        self.redo_button.set_tooltip_text("Redo (Ctrl+Shift+Z)")
        self.redo_button.set_action_name("win.redo")
        header.pack_start(self.redo_button)

        title = Adw.WindowTitle(title="TagRip", subtitle="Rip CDs and edit tags")
        header.set_title_widget(title)
        self.window_title = title

        rip_btn = Gtk.Button(label="Rip")
        rip_btn.add_css_class("suggested-action")
        rip_btn.set_action_name("win.rip")
        self.rip_button = rip_btn
        header.pack_end(rip_btn)

        save_btn = Gtk.Button(label="Save Tags")
        save_btn.set_action_name("win.save-tags")
        self.save_button = save_btn
        header.pack_end(save_btn)

        menu_btn = Gtk.MenuButton(icon_name="open-menu-symbolic")
        app_menu = Gio.Menu()
        app_menu.append("Look up online", "win.look-up-online")
        app_menu.append("Choose release…", "win.choose-match")
        app_menu.append("Start new book", "win.clear-audiobook-session")
        app_menu.append("Preferences", "app.preferences")
        app_menu.append("About TagRip", "app.about")
        app_menu.append("Quit", "app.quit")
        menu_btn.set_menu_model(app_menu)
        header.pack_end(menu_btn)
        return header

    def _build_empty(self) -> Gtk.Widget:
        page = Adw.StatusPage(
            icon_name="media-optical-symbolic",
            title="Insert an audio CD",
            description="Load a disc to read the track list, then edit tags before you rip. Online lookup is optional. You can also open files you already ripped.",
        )
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_halign(Gtk.Align.CENTER)
        load = Gtk.Button(label="Load Disc")
        load.add_css_class("suggested-action")
        load.add_css_class("pill")
        load.set_action_name("win.load-disc")
        folder = Gtk.Button(label="Open Folder")
        folder.add_css_class("pill")
        folder.set_action_name("win.open-folder")
        box.append(load)
        box.append(folder)
        page.set_child(box)
        return page

    def _build_editor(self) -> Gtk.Widget:
        root = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        root.append(self._build_album_panel())
        root.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        root.append(self._build_track_panel())
        return root

    def _build_album_panel(self) -> Gtk.Widget:
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        panel.add_css_class("album-panel")
        panel.set_size_request(280, -1)

        self.cover_button = Gtk.Button()
        self.cover_button.add_css_class("cover-frame")
        self.cover_button.set_tooltip_text("Click to choose a cover image")
        self.cover_button.connect("clicked", lambda *_: self.choose_cover())
        self.cover_picture = Gtk.Picture()
        self.cover_picture.set_content_fit(Gtk.ContentFit.COVER)
        self.cover_picture.set_size_request(196, 196)
        self.cover_button.set_child(self.cover_picture)
        panel.append(self.cover_button)

        cover_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        clear_cover = Gtk.Button(label="Remove cover")
        clear_cover.connect("clicked", lambda *_: self.clear_cover())
        cover_actions.append(clear_cover)
        panel.append(cover_actions)

        self.album_entry = self._labeled_entry(panel, "Album")
        self.album_artist_entry = self._labeled_entry(panel, "Album artist")
        self.year_entry = self._labeled_entry(panel, "Year")
        self.genre_entry = self._labeled_entry(panel, "Genre")

        disc_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        disc_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        disc_col.append(Gtk.Label(label="Disc", xalign=0))
        self.disc_spin = Gtk.SpinButton.new_with_range(1, 99, 1)
        self.disc_spin.connect("value-changed", self._album_fields_changed)
        disc_col.append(self.disc_spin)
        total_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        total_col.append(Gtk.Label(label="of", xalign=0))
        self.disc_total_spin = Gtk.SpinButton.new_with_range(1, 99, 1)
        self.disc_total_spin.connect("value-changed", self._album_fields_changed)
        total_col.append(self.disc_total_spin)
        disc_box.append(disc_col)
        disc_box.append(total_col)
        panel.append(disc_box)

        self.source_label = Gtk.Label(label="", xalign=0, wrap=True)
        self.source_label.add_css_class("mono")
        panel.append(self.source_label)

        lookup_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.lookup_button = Gtk.Button(label="Look up online")
        self.lookup_button.set_action_name("win.look-up-online")
        self.lookup_button.set_hexpand(True)
        lookup_row.append(self.lookup_button)
        self.match_button = Gtk.Button(label="Choose release…")
        self.match_button.set_action_name("win.choose-match")
        self.match_button.set_hexpand(True)
        lookup_row.append(self.match_button)
        panel.append(lookup_row)

        hint = Gtk.Label(
            label="Album fields apply to every track when you rip or save tags.",
            wrap=True,
            xalign=0,
        )
        hint.add_css_class("dim-label")
        panel.append(hint)
        return panel

    def _labeled_entry(self, panel: Gtk.Box, label: str) -> Gtk.Entry:
        panel.append(Gtk.Label(label=label, xalign=0))
        entry = Gtk.Entry()
        entry.connect("changed", self._album_fields_changed)
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda *_: self.begin_edit())
        focus.connect("leave", lambda *_: self.commit_edit("Edit album field"))
        entry.add_controller(focus)
        panel.append(entry)
        return entry

    def _build_track_panel(self) -> Gtk.Widget:
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        panel.set_hexpand(True)
        panel.set_margin_start(12)
        panel.set_margin_end(12)
        panel.set_margin_top(10)
        panel.set_margin_bottom(8)

        helpers = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        helpers.add_css_class("helper-bar")
        for label, handler in (
            ("Title Case", self.helper_title_case),
            ("Swap Artist/Title", self.helper_swap),
            ("Split Artist – Title", self.helper_split),
            ("Copy Album Artist", self.helper_copy_artist),
            ("Guess from Filenames", self.helper_guess),
        ):
            btn = Gtk.Button(label=label)
            btn.connect("clicked", lambda _b, h=handler: h())
            helpers.append(btn)
        panel.append(helpers)

        self.audiobook_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.audiobook_bar.add_css_class("helper-bar")
        for label, handler in (
            ("Disc/track titles", lambda: self.helper_audiobook_names("disc")),
            ("Chapter titles", lambda: self.helper_audiobook_names("chapter")),
            ("Next disc", self.helper_next_disc),
        ):
            btn = Gtk.Button(label=label)
            btn.connect("clicked", lambda _b, h=handler: h())
            self.audiobook_bar.append(btn)
        panel.append(self.audiobook_bar)

        apply_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        apply_bar.append(Gtk.Label(label="Set selected"))
        self.bulk_field = Gtk.DropDown.new_from_strings(["Artist", "Title"])
        apply_bar.append(self.bulk_field)
        self.bulk_value = Gtk.Entry()
        self.bulk_value.set_hexpand(True)
        self.bulk_value.set_placeholder_text("Value for checked tracks")
        apply_bar.append(self.bulk_value)
        apply_btn = Gtk.Button(label="Apply")
        apply_btn.connect("clicked", lambda *_: self.apply_bulk())
        apply_bar.append(apply_btn)
        panel.append(apply_bar)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.add_css_class("track-header")
        self.select_all = Gtk.CheckButton()
        self.select_all.set_active(True)
        self.select_all.connect("toggled", self._toggle_all)
        header.append(self.select_all)
        header.append(Gtk.Label(label="#", width_chars=3, xalign=1))
        title_h = Gtk.Label(label="Title", xalign=0)
        title_h.set_hexpand(True)
        artist_h = Gtk.Label(label="Artist", xalign=0)
        artist_h.set_hexpand(True)
        header.append(title_h)
        header.append(artist_h)
        header.append(Gtk.Label(label="Time", width_chars=6, xalign=1))
        header.append(Gtk.Label(label="Status", width_chars=12, xalign=0))
        panel.append(header)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.track_list = Gtk.ListBox()
        self.track_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.track_list.add_css_class("boxed-list")
        scrolled.set_child(self.track_list)
        panel.append(scrolled)
        return panel

    def _build_bottom(self) -> Gtk.Widget:
        bar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        bar.add_css_class("bottom-bar")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.append(Gtk.Label(label="Disc type"))
        type_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        type_box.add_css_class("linked")
        type_box.add_css_class("disc-type-bar")
        self.disc_type_buttons: dict[str, Gtk.ToggleButton] = {}
        group_leader = None
        self._updating = True
        for key in DISC_TYPES:
            btn = Gtk.ToggleButton(label=DISC_TYPE_LABELS[key])
            if group_leader is None:
                group_leader = btn
            else:
                btn.set_group(group_leader)
            type_box.append(btn)
            self.disc_type_buttons[key] = btn
        current_type = self.settings.disc_type if self.settings.disc_type in DISC_TYPES else "music"
        self.disc_type_buttons[current_type].set_active(True)
        for key, btn in self.disc_type_buttons.items():
            btn.connect("toggled", self._on_disc_type_toggled, key)
        self._updating = False
        row.append(type_box)
        row.append(Gtk.Label(label="Format"))
        self.format_dropdown = Gtk.DropDown.new_from_strings([label for _, label in FORMATS])
        current = next((i for i, (key, _) in enumerate(FORMATS) if key == self.settings.format), 0)
        self.format_dropdown.set_selected(current)
        self.format_dropdown.connect("notify::selected", lambda *_: self._on_format_changed())
        row.append(self.format_dropdown)
        row.append(Gtk.Label(label="Rip"))
        self.rip_mode_dropdown = Gtk.DropDown.new_from_strings([RIP_MODE_LABELS[key] for key in RIP_MODES])
        self.rip_mode_dropdown.set_selected(
            next((i for i, key in enumerate(RIP_MODES) if key == self.settings.effective_rip_mode()), RIP_MODES.index("secure"))
        )
        self.rip_mode_dropdown.connect("notify::selected", lambda *_: self._on_rip_mode_changed())
        row.append(self.rip_mode_dropdown)
        self.cancel_button = Gtk.Button(label="Cancel")
        self.cancel_button.set_visible(False)
        self.cancel_button.connect("clicked", lambda *_: self.cancel_current())
        row.append(self.cancel_button)
        bar.append(row)

        dest_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        dest_row.add_css_class("destination-bar")
        self.dest_button = Gtk.Button()
        self.dest_button.set_tooltip_text("Choose where ripped files are saved")
        dest_inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        dest_inner.append(Gtk.Image.new_from_icon_name("folder-symbolic"))
        self.dest_label = Gtk.Label(label="", xalign=0)
        self.dest_label.set_ellipsize(3)
        self.dest_label.set_max_width_chars(28)
        dest_inner.append(self.dest_label)
        self.dest_button.set_child(dest_inner)
        self.dest_button.connect("clicked", lambda *_: self.choose_destination())
        dest_row.append(self.dest_button)

        self.recent_dest_button = Gtk.MenuButton()
        self.recent_dest_button.set_icon_name("pan-down-symbolic")
        self.recent_dest_button.set_tooltip_text("Recent destinations")
        dest_row.append(self.recent_dest_button)

        self.open_dest_button = Gtk.Button(label="Open folder")
        self.open_dest_button.set_tooltip_text("Show the destination folder in the file manager")
        self.open_dest_button.connect("clicked", lambda *_: self.open_destination_folder())
        dest_row.append(self.open_dest_button)

        self.preview_label = Gtk.Label(label="", xalign=0)
        self.preview_label.set_hexpand(True)
        self.preview_label.add_css_class("mono")
        self.preview_label.set_ellipsize(3)  # END
        dest_row.append(self.preview_label)
        bar.append(dest_row)
        self._prefs_folder_rows: dict[str, Adw.ActionRow] = {}
        self._refresh_destination_ui()

        self.custom_pattern_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.custom_pattern_row.append(Gtk.Label(label="Filename pattern"))
        self.custom_pattern_entry = Gtk.Entry()
        self.custom_pattern_entry.set_hexpand(True)
        self.custom_pattern_entry.set_placeholder_text("{albumartist}/{album}/{track:02} - {title}")
        self.custom_pattern_entry.set_text(self.settings.filename_pattern)
        self.custom_pattern_entry.connect("changed", self._custom_pattern_changed)
        self.custom_pattern_row.append(self.custom_pattern_entry)
        bar.append(self.custom_pattern_row)

        busy = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.load_spinner = Gtk.Spinner()
        self.load_spinner.set_visible(False)
        busy.append(self.load_spinner)
        self.progress = Gtk.ProgressBar()
        self.progress.set_show_text(True)
        self.progress.set_visible(False)
        self.progress.set_hexpand(True)
        busy.append(self.progress)
        bar.append(busy)
        self._sync_disc_type_ui()
        self._update_session_banner()
        self._restore_session_async()
        return bar

    def _build_session_banner(self) -> Gtk.Widget:
        banner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        banner.add_css_class("session-banner")
        banner.set_margin_start(12)
        banner.set_margin_end(12)
        banner.set_margin_top(6)
        banner.set_margin_bottom(6)
        self.session_banner_label = Gtk.Label(label="", xalign=0)
        self.session_banner_label.set_hexpand(True)
        self.session_banner_label.set_wrap(True)
        banner.append(self.session_banner_label)
        self.session_clear_button = Gtk.Button(label="Start new book")
        self.session_clear_button.set_action_name("win.clear-audiobook-session")
        banner.append(self.session_clear_button)
        self.session_banner = banner
        banner.set_visible(False)
        return banner

    # ----- album / tracks -----

    def _show_empty(self) -> None:
        self.stack.set_visible_child_name("empty")
        self.save_button.set_sensitive(False)
        self.rip_button.set_sensitive(False)
        self.window_title.set_subtitle("Rip CDs and edit tags")
        self._update_undo_buttons()
        self._update_lookup_buttons()
        self._update_session_banner()

    def _show_editor(self) -> None:
        self.stack.set_visible_child_name("editor")
        files_mode = self.album.mode == "files"
        self.save_button.set_sensitive(files_mode)
        self.rip_button.set_sensitive(not files_mode and bool(self.album.tracks))
        self.rip_button.set_visible(not files_mode)
        self.save_button.set_visible(files_mode)
        self._update_undo_buttons()
        self._update_lookup_buttons()

    def _update_lookup_buttons(self) -> None:
        if not hasattr(self, "lookup_button"):
            return
        can_lookup = bool(self.toc) and self.album.mode != "files" and not self._lookup_busy
        self.lookup_button.set_sensitive(can_lookup)
        self.match_button.set_sensitive(bool(self.matches) and not self._lookup_busy)

    def set_album(self, album: Album) -> None:
        self.history.clear()
        self._edit_baseline = None
        self._show_album(album)

    def _rebuild_tracks(self) -> None:
        child = self.track_list.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.track_list.remove(child)
            child = nxt
        self._rows = []
        for track in self.album.tracks:
            row = TrackRow(
                track,
                self._track_edited,
                self._row_toggled,
                self.begin_edit,
                lambda: self.commit_edit("Edit track"),
            )
            self.track_list.append(row)
            self._rows.append(row)

    def _refresh_rows(self) -> None:
        self._updating = True
        for row in self._rows:
            row.refresh()
        self._updating = False
        self._refresh_preview()

    def _track_edited(self) -> None:
        if self._updating:
            return
        self.begin_edit()
        self._refresh_preview()

    def _album_fields_changed(self, *_args) -> None:
        if self._updating:
            return
        self.begin_edit()
        previous_artist = self.album.album_artist
        self.album.album = self.album_entry.get_text()
        self.album.album_artist = self.album_artist_entry.get_text()
        self.album.year = self.year_entry.get_text()
        self.album.genre = self.genre_entry.get_text()
        self.album.disc_number = int(self.disc_spin.get_value())
        self.album.disc_total = int(self.disc_total_spin.get_value())
        self._session_hold_clear = False
        if self.album.album_artist != previous_artist:
            self.album.apply_album_artist_to_tracks(previous_artist)
            self._refresh_rows()
        self._refresh_preview()
        subtitle = self.album.album or "Untitled"
        if self.album.album_artist:
            subtitle = f"{self.album.album_artist} — {subtitle}"
        self.window_title.set_subtitle(subtitle)
        self._persist_audiobook_session()
        if _args and isinstance(_args[0], Gtk.SpinButton):
            self.commit_edit("Change disc number")

    def _toggle_all(self, button: Gtk.CheckButton) -> None:
        active = button.get_active()
        for track in self.album.tracks:
            track.selected = active
        self._refresh_rows()

    def _row_toggled(self, row: TrackRow) -> None:
        row.track.selected = row.check.get_active()

    def _selected_tracks(self):
        chosen = [t for t in self.album.tracks if t.selected]
        return chosen or list(self.album.tracks)

    def _refresh_preview(self) -> None:
        fmt = FORMATS[self.format_dropdown.get_selected()][0]
        if not self.album.tracks:
            self.preview_label.set_text("")
            self._refresh_destination_ui()
            return
        preview = preview_path(self.settings.effective_pattern(), self.album, fmt)
        self.preview_label.set_text(str(self.settings.resolved_output_dir() / preview))
        self._refresh_destination_ui()

    def _on_disc_type_toggled(self, button: Gtk.ToggleButton, disc_type: str) -> None:
        if self._updating or not button.get_active():
            return
        self._set_disc_type(disc_type, apply_defaults=True)

    def _set_disc_type(self, disc_type: str, apply_defaults: bool = False) -> None:
        if disc_type not in DISC_TYPES:
            disc_type = "music"
        previous = self.settings.disc_type
        if apply_defaults and previous != "audiobook" and disc_type == "audiobook":
            self.settings.format = self._current_format() if hasattr(self, "format_dropdown") else self.settings.format
            self.settings.remember_music_format()
        self.settings.disc_type = disc_type
        if apply_defaults and disc_type == "audiobook" and previous != "audiobook":
            self._apply_audiobook_defaults()
            if self.audiobook_session.is_active() and self.audiobook_session.rip_mode:
                self._set_rip_mode(self.audiobook_session.rip_mode)
            self._toast_audiobook_defaults()
        elif apply_defaults and previous == "audiobook" and disc_type != "audiobook":
            self._restore_music_format()
            if disc_type == "music":
                self._set_rip_mode(default_rip_mode("music"))
        elif apply_defaults and disc_type == "music" and previous != "music":
            self._set_rip_mode(default_rip_mode("music"))
        save_settings(self.settings)
        self._sync_disc_type_ui()
        self._refresh_preview()
        self._refresh_destination_ui()
        if disc_type == "audiobook":
            self._persist_audiobook_session()
        self._update_session_banner()

    def _apply_audiobook_defaults(self) -> None:
        self._audiobook_notes = []
        if self.album.tracks and apply_audiobook_album_defaults(self.album):
            self._updating = True
            self.genre_entry.set_text(self.album.genre)
            self._updating = False
            self._audiobook_notes.append("genre set to Audiobook")
        if apply_audiobook_output_defaults(self.settings):
            opus_index = next((i for i, (key, _) in enumerate(FORMATS) if key == "opus"), 0)
            self.format_dropdown.set_selected(opus_index)
            self._audiobook_notes.append(f"Opus at {self.settings.opus_bitrate} kbps")
        self._set_rip_mode("fast")

    def _toast_audiobook_defaults(self) -> None:
        notes = list(getattr(self, "_audiobook_notes", []))
        mode = self._current_rip_mode()
        notes.append(f"{RIP_MODE_LABELS.get(mode, mode)} rip")
        self.toast("Audiobook mode: " + ", ".join(notes))

    def _restore_music_format(self) -> None:
        self.settings.restore_music_format()
        if hasattr(self, "format_dropdown"):
            self._updating = True
            self.format_dropdown.set_selected(
                next((i for i, (key, _) in enumerate(FORMATS) if key == self.settings.format), 0)
            )
            self._updating = False

    def _sync_disc_type_ui(self) -> None:
        if not hasattr(self, "disc_type_buttons"):
            return
        disc_type = self.settings.disc_type if self.settings.disc_type in DISC_TYPES else "music"
        self._updating = True
        self.disc_type_buttons[disc_type].set_active(True)
        self._updating = False
        if hasattr(self, "custom_pattern_row"):
            self.custom_pattern_row.set_visible(disc_type == "custom")
        if hasattr(self, "audiobook_bar"):
            self.audiobook_bar.set_visible(disc_type == "audiobook")
        self._update_session_banner()

    def _custom_pattern_changed(self, entry: Gtk.Entry) -> None:
        if self._updating:
            return
        self.settings.filename_pattern = entry.get_text() or self.settings.filename_pattern
        save_settings(self.settings)
        self._refresh_preview()

    def _apply_loaded_album(self, album: Album) -> bool:
        session_applied = False
        if self._keep_album_on_load:
            album = preserve_album_fields(self.album, album)
            self._keep_album_on_load = False
        if self.settings.disc_type == "audiobook":
            apply_audiobook_album_defaults(album)
            if self.audiobook_session.is_active():
                self._session_hold_clear = False
                apply_session_to_album(self.audiobook_session, album)
                session_applied = True
        self.set_album(album)
        if session_applied:
            self._restore_session_output()
            self._persist_audiobook_session()
        self._update_session_banner()
        return session_applied

    def _on_format_changed(self) -> None:
        if hasattr(self, "format_dropdown") and not self._updating:
            self.settings.format = self._current_format()
            self.settings.remember_music_format()
        self._refresh_preview()
        self._persist_audiobook_session()

    def _on_rip_mode_changed(self) -> None:
        if self._updating or not hasattr(self, "rip_mode_dropdown"):
            return
        self.settings.rip_mode = RIP_MODES[self.rip_mode_dropdown.get_selected()]
        save_settings(self.settings)
        self._persist_audiobook_session()

    def _current_format(self) -> str:
        return FORMATS[self.format_dropdown.get_selected()][0]

    def _current_rip_mode(self) -> str:
        if hasattr(self, "rip_mode_dropdown"):
            return RIP_MODES[self.rip_mode_dropdown.get_selected()]
        return self.settings.effective_rip_mode()

    def _set_rip_mode(self, mode: str) -> None:
        mode = mode if mode in RIP_MODES else default_rip_mode(self.settings.disc_type)
        self.settings.rip_mode = mode
        if hasattr(self, "rip_mode_dropdown"):
            self._updating = True
            self.rip_mode_dropdown.set_selected(next((i for i, key in enumerate(RIP_MODES) if key == mode), RIP_MODES.index("secure")))
            self._updating = False

    def _restore_session_output(self) -> None:
        fmt = self.audiobook_session.format
        if fmt:
            index = next((i for i, (key, _) in enumerate(FORMATS) if key == fmt), None)
            if index is not None:
                self.format_dropdown.set_selected(index)
                self.settings.format = fmt
        if self.audiobook_session.rip_mode:
            self._set_rip_mode(self.audiobook_session.rip_mode)
        if self.audiobook_session.output_dir:
            self.settings.set_output_dir(self.audiobook_session.output_dir, "audiobook")
            save_settings(self.settings)
            self._refresh_destination_ui()
            self._refresh_preview()

    def _persist_audiobook_session(self) -> None:
        if self.settings.disc_type != "audiobook":
            return
        if self._session_hold_clear:
            return
        if self.album.mode == "files":
            return
        if not (self.album.album.strip() or self.album.album_artist.strip()):
            return
        self.audiobook_session.update_from_album(
            self.album,
            format=self._current_format() if hasattr(self, "format_dropdown") else self.settings.format,
            naming_style=self._naming_style or None,
            rip_mode=self._current_rip_mode(),
            output_dir=str(self.settings.resolved_output_dir()),
        )
        snapshot = deepcopy(self.audiobook_session)
        threading.Thread(target=save_session, args=(snapshot,), daemon=True).start()
        self._update_session_banner()

    def _update_session_banner(self) -> None:
        if not hasattr(self, "session_banner"):
            return
        active = self.settings.disc_type == "audiobook" and self.audiobook_session.is_active()
        self.session_banner.set_visible(active)
        if not active:
            return
        disc_number = None
        if self.album.tracks and self.album.mode != "files":
            disc_number = self.album.disc_number or self.audiobook_session.next_disc_number()
        self.session_banner_label.set_text(self.audiobook_session.banner_text(disc_number))
        self.session_clear_button.set_label(self.audiobook_session.clear_button_label())

    def clear_audiobook_session(self) -> None:
        if not self.audiobook_session.is_active():
            self.toast("No audiobook in progress")
            return
        finished = self.audiobook_session.last_disc_ripped()
        threading.Thread(target=clear_session, daemon=True).start()
        self.audiobook_session = AudiobookSession()
        self._naming_style = ""
        self._session_hold_clear = True
        self._update_session_banner()
        self.toast("Finished this book" if finished else "Started a new book")

    def _offer_finish_book(self) -> None:
        title = self.audiobook_session.album or "this book"
        total = self.audiobook_session.disc_total or 1
        dialog = Adw.AlertDialog(
            heading="Finish this book?",
            body=f"Disc {total} of {total} of {title} has been ripped. Clear the saved title and author?",
        )
        dialog.add_response("keep", "Keep")
        dialog.add_response("finish", "Finish book")
        dialog.set_default_response("finish")
        dialog.set_close_response("keep")

        def on_response(_dialog, response):
            if response == "finish":
                self.clear_audiobook_session()

        dialog.connect("response", on_response)
        dialog.present(self)

    def _album_after_lookup(self, album: Album) -> Album:
        if self.settings.disc_type == "audiobook" and self.audiobook_session.is_active():
            current_disc = self.album.disc_number or self.audiobook_session.next_disc_number()
            apply_session_to_album(self.audiobook_session, album)
            album.disc_number = current_disc
            return album
        if self._keep_album_on_load:
            return preserve_album_fields(self.album, album)
        return album

    def _apply_looked_up_album(self, album: Album) -> None:
        self.set_album(self._album_after_lookup(album))
        self._persist_audiobook_session()

    def _record_audiobook_rip(self) -> None:
        if self.settings.disc_type != "audiobook":
            return
        self._persist_audiobook_session()
        if not self.audiobook_session.is_active():
            return
        self.audiobook_session.mark_ripped(self.album.disc_number or 1)
        snapshot = deepcopy(self.audiobook_session)
        threading.Thread(target=save_session, args=(snapshot,), daemon=True).start()
        self._update_session_banner()
        ripped = self.album.disc_number or 1
        total = self.album.disc_total or self.audiobook_session.disc_total or 1
        if ripped >= total and self.audiobook_session.last_disc_ripped():
            self._offer_finish_book()

    def _refresh_cover(self) -> None:
        if not self.album.cover_bytes:
            self.cover_picture.set_paintable(None)
            return
        try:
            texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(self.album.cover_bytes))
            self.cover_picture.set_paintable(texture)
        except Exception:
            self.cover_picture.set_paintable(None)

    # ----- undo / redo -----

    def _install_undo_keys(self) -> None:
        controller = Gtk.EventControllerKey()
        controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        controller.connect("key-pressed", self._on_undo_key)
        self.add_controller(controller)

    def _on_undo_key(self, _controller, keyval, _keycode, state) -> bool:
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        if not ctrl:
            return False
        if keyval in (Gdk.KEY_z, Gdk.KEY_Z) and shift:
            self.redo()
            return True
        if keyval in (Gdk.KEY_z, Gdk.KEY_Z):
            self.undo()
            return True
        if keyval in (Gdk.KEY_y, Gdk.KEY_Y):
            self.redo()
            return True
        return False

    def begin_edit(self) -> None:
        if self._updating or self._edit_baseline is not None:
            return
        if not self.album.tracks:
            return
        self._edit_baseline = snapshot_album(self.album)
        self._update_undo_buttons()

    def commit_edit(self, label: str = "Edit tags") -> None:
        if self._updating or self._edit_baseline is None:
            return
        before = self._edit_baseline
        self._edit_baseline = None
        if not before.same_tags(snapshot_album(self.album)):
            self.history.push_edit(before, label)
        self._update_undo_buttons()
        self._persist_audiobook_session()

    def record_action(self, label: str, mutate) -> None:
        self.commit_edit()
        before = snapshot_album(self.album)
        mutate()
        if not before.same_tags(snapshot_album(self.album)):
            self.history.push_edit(before, label)
        self._update_undo_buttons()
        self._persist_audiobook_session()

    def _current_entry_for(self, kind: str, label: str) -> HistoryEntry:
        if kind == "save":
            return HistoryEntry(kind="save", label=label, files=snapshot_album_files(self.album))
        return HistoryEntry(kind="edit", label=label, album=snapshot_album(self.album))

    def undo(self) -> None:
        self.commit_edit()
        pending = self.history.peek_undo()
        if pending is None:
            self.toast("Nothing to undo")
            return
        entry = self.history.undo(self._current_entry_for(pending.kind, pending.label))
        if entry:
            self._restore_history_entry(entry)
            self.toast(f"Undid {entry.label.lower()}")

    def redo(self) -> None:
        self.commit_edit()
        pending = self.history.peek_redo()
        if pending is None:
            self.toast("Nothing to redo")
            return
        entry = self.history.redo(self._current_entry_for(pending.kind, pending.label))
        if entry:
            self._restore_history_entry(entry)
            self.toast(f"Redid {entry.label.lower()}")

    def _restore_history_entry(self, entry: HistoryEntry) -> None:
        self._keep_album_on_load = False
        if entry.kind == "save" and entry.files is not None:
            try:
                restore_file_snapshots(entry.files)
            except Exception as exc:
                self.toast(f"Could not restore saved tags: {exc}")
                return
            paths = [str(snap.path) for snap in entry.files]
            album = load_files(paths)
            self._show_album(album)
            return
        if entry.album is not None:
            apply_album_snapshot(self.album, entry.album)
            self._show_album(self.album)

    def _show_album(self, album: Album) -> None:
        """Refresh the editor from album state without clearing undo history."""
        self.album = album
        self._updating = True
        self.album_entry.set_text(album.album)
        self.album_artist_entry.set_text(album.album_artist)
        self.year_entry.set_text(album.year)
        self.genre_entry.set_text(album.genre)
        self.disc_spin.set_value(album.disc_number or 1)
        self.disc_total_spin.set_value(album.disc_total or 1)
        source = album.source or "Manual"
        self.source_label.set_text(f"Source: {source}")
        self._updating = False
        self._rebuild_tracks()
        self._refresh_cover()
        self._refresh_preview()
        subtitle = album.album or ("Files" if album.mode == "files" else "Untitled disc")
        if album.album_artist:
            subtitle = f"{album.album_artist} — {subtitle}"
        self.window_title.set_subtitle(subtitle)
        self._show_editor()
        self._update_undo_buttons()
        self._update_session_banner()
        self._persist_audiobook_session()

    def _update_undo_buttons(self) -> None:
        if not hasattr(self, "undo_button"):
            return
        can_undo = self.history.can_undo() or self._edit_baseline is not None
        self.undo_button.set_sensitive(can_undo and bool(self.album.tracks))
        self.redo_button.set_sensitive(self.history.can_redo() and bool(self.album.tracks))
        undo_label = self.history.undo_label()
        redo_label = self.history.redo_label()
        self.undo_button.set_tooltip_text(
            f"Undo {undo_label} (Ctrl+Z)" if undo_label else "Undo (Ctrl+Z)"
        )
        self.redo_button.set_tooltip_text(
            f"Redo {redo_label} (Ctrl+Shift+Z)" if redo_label else "Redo (Ctrl+Shift+Z)"
        )

    # ----- helpers -----

    def helper_title_case(self) -> None:
        def mutate():
            apply_title_case(self.album, self._selected_tracks())
            self._show_album(self.album)

        self.record_action("Title Case", mutate)
        self.toast("Applied title case")

    def helper_swap(self) -> None:
        def mutate():
            swap_artist_title(self._selected_tracks())
            self._refresh_rows()

        self.record_action("Swap artist/title", mutate)
        self.toast("Swapped artist and title")

    def helper_split(self) -> None:
        changed = {"count": 0}

        def mutate():
            changed["count"] = split_artist_title(self._selected_tracks())
            self._refresh_rows()

        self.record_action("Split artist/title", mutate)
        self.toast(f"Split {changed['count']} track titles")

    def helper_copy_artist(self) -> None:
        def mutate():
            copy_album_artist(self.album, self._selected_tracks())
            self._refresh_rows()

        self.record_action("Copy album artist", mutate)
        self.toast("Copied album artist to tracks")

    def helper_guess(self) -> None:
        def mutate():
            apply_filename_guesses(self.album)
            self._refresh_rows()

        self.record_action("Guess from filenames", mutate)
        self.toast("Guessed tags from filenames")

    def helper_audiobook_names(self, style: str) -> None:
        def mutate():
            name_audiobook_tracks(self.album, style)
            self._refresh_rows()

        self._naming_style = style
        label = "Chapter titles" if style == "chapter" else "Disc/track titles"
        self.record_action(label, mutate)
        self._persist_audiobook_session()
        self.toast(f"Named tracks as {label.lower()}")

    def helper_next_disc(self) -> None:
        if not self.album.tracks:
            self.toast("Load a disc first")
            return

        def mutate():
            self.album.disc_number = min(99, (self.album.disc_number or 1) + 1)
            if (self.album.disc_total or 1) < self.album.disc_number:
                self.album.disc_total = self.album.disc_number
            self._show_album(self.album)

        self.record_action("Next disc", mutate)
        self._keep_album_on_load = True
        self._persist_audiobook_session()
        self.toast("Insert the next disc, then click Load Disc. Album and author will be kept.")

    def apply_bulk(self) -> None:
        field = "artist" if self.bulk_field.get_selected() == 0 else "title"

        def mutate():
            set_field(self._selected_tracks(), field, self.bulk_value.get_text())
            self._refresh_rows()

        self.record_action(f"Set selected {field}", mutate)
        self.toast(f"Updated {field} on selected tracks")

    # ----- loading -----

    def load_fake_disc(self) -> None:
        self.toc = fake_toc()
        self.drive = get_drive(fake=True, toc=self.toc)
        self._start_disc_load(fake=True)

    def load_disc(self) -> None:
        if self.fake_disc:
            self.load_fake_disc()
            return
        self._start_disc_load(fake=False)

    def _start_disc_load(self, fake: bool) -> None:
        if self._loading or self.rip_job:
            self.toast("Wait for the current job to finish")
            return
        self._lookup_token += 1
        self._lookup_busy = False
        self._load_token += 1
        token = self._load_token
        self._load_cancel = threading.Event()
        self._set_busy(True, "Reading disc…")
        self.toast("Reading disc…")
        injected = self.drive if not fake and not isinstance(self.drive, RealDrive) else None
        settings_device = self.settings.device

        def worker():
            warning = ""
            try:
                session = load_session()
                if fake:
                    drive = get_drive(fake=True, toc=fake_toc())
                    toc = drive.read_toc(cancel=self._load_cancel, on_status=self._load_status)
                else:
                    device, warning = resolve_device(settings_device)
                    drive = injected or get_drive(False)
                    release = getattr(drive, "release", None)
                    if callable(release):
                        release()
                    toc = read_toc_resilient(
                        drive,
                        device,
                        cancel=self._load_cancel,
                        on_status=self._load_status,
                    )
                album = toc.to_album()
                GLib.idle_add(self._disc_loaded, token, drive, toc, album, session, warning)
            except DriveError as exc:
                if warning:
                    GLib.idle_add(self.toast, warning)
                GLib.idle_add(self._load_failed, token, str(exc))
            except Exception as exc:
                if warning:
                    GLib.idle_add(self.toast, warning)
                GLib.idle_add(self._load_failed, token, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _load_status(self, message: str) -> None:
        GLib.idle_add(self._update_progress, 0.0, message)

    def _restore_session_async(self) -> None:
        def worker():
            session = load_session()
            GLib.idle_add(self._session_restored, session)

        threading.Thread(target=worker, daemon=True).start()

    def _session_restored(self, session: AudiobookSession) -> None:
        if self._session_hold_clear:
            return
        if self.audiobook_session.is_active():
            return
        self.audiobook_session = session
        self._naming_style = session.naming_style or self._naming_style
        self._update_session_banner()

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self._loading = busy
        self.load_spinner.set_visible(busy)
        if busy:
            self.load_spinner.start()
            self.progress.set_visible(True)
            self.progress.set_fraction(0)
            self.progress.set_text(message or "Reading disc…")
            self.cancel_button.set_visible(True)
            self.rip_button.set_sensitive(False)
        else:
            self.load_spinner.stop()
            if not self.rip_job:
                self.cancel_button.set_visible(False)
                if self.album.tracks and self.album.mode != "files":
                    self.rip_button.set_sensitive(True)

    def _disc_loaded(self, token, drive, toc, album, session, warning: str = "") -> None:
        if token != self._load_token:
            return
        self._set_busy(False)
        self.progress.set_visible(False)
        self.drive = drive
        self.toc = toc
        self.matches = []
        if warning:
            self.toast(warning)
        if session is not None:
            self.audiobook_session = session
            self._naming_style = session.naming_style or self._naming_style
        keep_fields = self._keep_album_on_load
        session_applied = self._apply_loaded_album(album)
        if session_applied:
            self.toast(self.audiobook_session.banner_text(self.album.disc_number))
        elif album.source == "CD-Text":
            self.toast("Loaded disc from CD-Text")
        elif self.fake_disc:
            self.toast("Loaded demo disc — edit any field, then rip or save")
        else:
            self.toast("Loaded disc. Edit the tags, or click Look up online.")
        if self.settings.auto_lookup and not keep_fields and not session_applied:
            self.look_up_online()

    def look_up_online(self) -> None:
        if self.album.mode == "files":
            self.toast("Online lookup is for audio CDs")
            return
        if self.toc is None:
            self.toast("Load a disc first")
            return
        if self._lookup_busy:
            self.toast("Lookup already running")
            return
        self._lookup_busy = True
        self._lookup_token += 1
        token = self._lookup_token
        self._update_lookup_buttons()
        self.toast("Looking up metadata…")

        def worker():
            matches = []
            album = None
            error = ""
            try:
                if self.fake_disc:
                    matches = fake_matches()
                    album = fake_album()
                else:
                    matches = lookup_disc(self.toc, contact=self.settings.contact_email)
                    if matches:
                        album = apply_match(matches[0], self.toc, contact=self.settings.contact_email)
            except MetadataError as exc:
                error = str(exc)
            except Exception as exc:
                error = str(exc)
            GLib.idle_add(self._lookup_finished, token, matches, album, error)

        threading.Thread(target=worker, daemon=True).start()

    def _lookup_finished(self, token, matches, album, error) -> None:
        if token != self._lookup_token:
            return
        self._lookup_busy = False
        self.matches = matches or []
        self._update_lookup_buttons()
        if error:
            self.toast(f"Online lookup failed: {error}")
            return
        if not matches:
            self.toast("No metadata match — edit the tags yourself.")
            return
        if album is not None:
            album = self._album_after_lookup(album)
            self.set_album(album)
            self._persist_audiobook_session()
        if len(matches) > 1:
            self.toast(f"Found {len(matches)} matches")
            self.show_match_picker()
        else:
            title = album.album if album is not None else matches[0].title
            self.toast(f"Loaded {title or 'release'}")

    def _load_failed(self, token, message: str) -> None:
        if token != self._load_token:
            return
        self._set_busy(False)
        self.progress.set_visible(False)
        if message == "Load cancelled.":
            self.toast("Load cancelled")
            return
        self.toast(message)
        dialog = Adw.AlertDialog(heading="Could not load disc", body=message)
        dialog.add_response("ok", "OK")
        dialog.present(self)

    def show_match_picker(self) -> None:
        if not self.matches:
            self.toast("No alternate releases to choose")
            return
        dialog = Adw.Dialog()
        dialog.set_title("Choose a release")
        dialog.set_content_width(560)
        dialog.set_content_height(420)
        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(Adw.HeaderBar())
        listbox = Gtk.ListBox()
        listbox.set_selection_mode(Gtk.SelectionMode.SINGLE)
        listbox.add_css_class("boxed-list")
        for match in self.matches:
            row = Gtk.ListBoxRow()
            label = Gtk.Label(label=match.label(), xalign=0, wrap=True)
            label.set_margin_top(8)
            label.set_margin_bottom(8)
            label.set_margin_start(10)
            label.set_margin_end(10)
            row.set_child(label)
            listbox.append(row)
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(listbox)
        scrolled.set_margin_top(8)
        scrolled.set_margin_bottom(8)
        scrolled.set_margin_start(12)
        scrolled.set_margin_end(12)
        toolbar.set_content(scrolled)
        dialog.set_child(toolbar)

        def on_activate(_box, row):
            index = row.get_index()
            dialog.close()
            self._apply_match_index(index)

        listbox.connect("row-activated", on_activate)
        dialog.present(self)

    def _apply_match_index(self, index: int) -> None:
        if index < 0 or index >= len(self.matches) or self.toc is None:
            return
        match = self.matches[index]
        if self.fake_disc:
            album = fake_album()
            if "Live" in match.title:
                album.album = match.title
                album.year = match.date
                album.source = "Demo"
            self.set_album(self._album_after_lookup(album))
            self._persist_audiobook_session()
            return
        self.toast("Loading release…")

        def worker():
            try:
                album = apply_match(match, self.toc, contact=self.settings.contact_email)
                GLib.idle_add(self._apply_looked_up_album, album)
            except Exception as exc:
                GLib.idle_add(self.toast, f"Could not load release: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    def open_files(self) -> None:
        dialog = Gtk.FileDialog(title="Open audio files")
        filt = Gtk.FileFilter()
        filt.set_name("Audio")
        for pattern in ("*.flac", "*.mp3", "*.ogg", "*.opus", "*.oga"):
            filt.add_pattern(pattern)
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(filt)
        dialog.set_filters(store)
        dialog.open_multiple(self, None, self._on_files_opened)

    def _on_files_opened(self, dialog, result) -> None:
        try:
            files = dialog.open_multiple_finish(result)
        except GLib.Error:
            return
        paths = []
        for i in range(files.get_n_items()):
            gfile = files.get_item(i)
            if gfile and gfile.get_path():
                paths.append(gfile.get_path())
        if paths:
            self._load_paths(paths)

    def open_folder(self) -> None:
        dialog = Gtk.FileDialog(title="Open album folder")
        dialog.select_folder(self, None, self._on_folder_opened)

    def _on_folder_opened(self, dialog, result) -> None:
        try:
            folder = dialog.select_folder_finish(result)
        except GLib.Error:
            return
        if folder and folder.get_path():
            self._load_folder_async(folder.get_path())

    def _load_folder_async(self, folder: str) -> None:
        if self._io_busy or self._loading:
            self.toast("Wait for the current job to finish")
            return
        self._io_busy = True
        self._set_busy(True, "Reading folder…")

        def worker():
            try:
                album = load_folder(folder)
                GLib.idle_add(self._files_loaded, album, "")
            except Exception as exc:
                GLib.idle_add(self._files_loaded, None, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _load_paths(self, paths: list[str]) -> None:
        if self._io_busy or self._loading:
            self.toast("Wait for the current job to finish")
            return
        self._io_busy = True
        self._set_busy(True, "Reading files…")

        def worker():
            try:
                album = load_files(paths)
                GLib.idle_add(self._files_loaded, album, "")
            except Exception as exc:
                GLib.idle_add(self._files_loaded, None, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _files_loaded(self, album, error: str) -> None:
        self._io_busy = False
        self._set_busy(False)
        self.progress.set_visible(False)
        if error:
            self.toast(f"Could not read files: {error}")
            return
        if album is None or not album.tracks:
            self.toast("No FLAC, MP3, Ogg, or Opus files in that folder")
            return
        self.matches = []
        self.toc = None
        self.set_album(album)
        self.toast(f"Opened {len(album.tracks)} files")

    def choose_tag_photo(self) -> None:
        if not self.album.tracks:
            self.toast("Load a disc or open files first")
            return
        dialog = Gtk.FileDialog(title="Choose a photo of the track list")
        dialog.open(self, None, self._on_tag_photo)

    def _on_tag_photo(self, dialog, result) -> None:
        try:
            path = dialog.open_finish(result).get_path()
        except GLib.Error:
            return
        if path:
            self._read_tag_photo(path)

    def _sync_camera_button(self) -> None:
        if not hasattr(self, "camera_button"):
            return
        reason = camera_unavailable_reason()
        if reason:
            self.camera_button.set_sensitive(False)
            self.camera_button.set_tooltip_text(f"Camera unavailable: {reason}")
        else:
            self.camera_button.set_sensitive(True)
            self.camera_button.set_tooltip_text("Take a photo for tags")

    def take_tag_photo(self) -> None:
        if not self.album.tracks:
            self.toast("Load a disc or open files first")
            return
        reason = camera_unavailable_reason()
        if reason:
            self.toast(f"Camera unavailable: {reason}")
            return
        self.toast("Opening camera…")

        def opener():
            try:
                camera = Camera()
            except Exception as exc:
                GLib.idle_add(self.toast, f"Camera unavailable: {exc}")
                return
            GLib.idle_add(self._show_camera_dialog, camera)

        threading.Thread(target=opener, daemon=True, name="tagrip-camera-open").start()

    def _show_camera_dialog(self, camera: Camera) -> None:
        picture = Gtk.Picture()
        picture.set_size_request(640, 480)
        capture = Gtk.Button(label="Capture", halign=Gtk.Align.CENTER, sensitive=False)
        capture.add_css_class("suggested-action")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.append(Adw.HeaderBar())
        box.append(picture)
        box.append(capture)
        capture.set_margin_bottom(12)
        dialog = Adw.Dialog(title="Take a photo of the track list")
        dialog.set_child(box)
        latest = []
        alive = [True]

        def show_frame(frame) -> None:
            if not alive[0] or not frame:
                return
            width, height, stride, data = frame
            latest[:] = [frame]
            picture.set_paintable(Gdk.MemoryTexture.new(
                width, height, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(data), stride))
            capture.set_sensitive(True)

        def poll():
            while alive[0]:
                try:
                    error = camera.error()
                    frame = None if error else camera.frame(timeout=0.05)
                except Exception as exc:
                    error = str(exc)
                    frame = None
                if error:
                    GLib.idle_add(self._camera_failed, dialog, error)
                    return
                if frame:
                    GLib.idle_add(show_frame, frame)
                time.sleep(0.02)

        def take(*_):
            if not latest:
                return
            handle, path = tempfile.mkstemp(suffix=".jpg", prefix="tagrip-photo-")
            os.close(handle)
            save_frame(latest[0], path)
            dialog.close()
            self._read_tag_photo(path, delete=True)

        def closed(*_):
            alive[0] = False
            threading.Thread(target=camera.close, daemon=True, name="tagrip-camera-close").start()

        capture.connect("clicked", take)
        dialog.connect("closed", closed)
        threading.Thread(target=poll, daemon=True, name="tagrip-camera-poll").start()
        dialog.present(self)

    def _camera_failed(self, dialog, error: str) -> None:
        self.toast(f"Camera error: {error}")
        dialog.close()

    def _read_tag_photo(self, path: str, delete: bool = False) -> None:
        album = self.album
        url, model, key = choose_backend(self.settings)
        self.progress.set_visible(True)
        self.progress.set_fraction(0)
        self.progress.set_text("Reading photo… this can take a few minutes")

        def worker():
            try:
                data = read_photo(path, url, model, key)
                GLib.idle_add(self._photo_read, album, data, "")
            except Exception as exc:
                GLib.idle_add(self._photo_read, album, None, str(exc))
            finally:
                if delete:
                    Path(path).unlink(missing_ok=True)

        threading.Thread(target=worker, daemon=True).start()

    def _photo_read(self, album, data, error: str) -> None:
        if not self.rip_job and not self._loading:
            self.progress.set_visible(False)
        if album is not self.album:
            self.toast("Disc changed, photo tags not applied")
            return
        if error:
            dialog = Adw.AlertDialog(heading="Could not read the photo", body=error)
            dialog.add_response("ok", "OK")
            dialog.present(self)
            return
        found = []

        def mutate():
            found.append(apply_tags(self.album, data))
            self._show_album(self.album)

        self.record_action("Tags from photo", mutate)
        self.toast(f"Filled {found[0]} of {len(self.album.tracks)} titles. Check them; Undo is available.")

    def choose_cover(self) -> None:
        dialog = Gtk.FileDialog(title="Choose cover image")
        dialog.open(self, None, self._on_cover_opened)

    def _on_cover_opened(self, dialog, result) -> None:
        try:
            gfile = dialog.open_finish(result)
        except GLib.Error:
            return
        path = gfile.get_path() if gfile else None
        if not path:
            return

        def worker():
            try:
                data = Path(path).read_bytes()
                GLib.idle_add(self._cover_loaded, data, "")
            except Exception as exc:
                GLib.idle_add(self._cover_loaded, None, str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _cover_loaded(self, data, error: str) -> None:
        if error or data is None:
            self.toast(f"Could not read cover: {error or 'empty file'}")
            return

        def mutate():
            self.album.cover_bytes = data
            self.album.cover_mime = detect_mime(data)
            self._refresh_cover()

        self.record_action("Change cover", mutate)
        self._persist_audiobook_session()

    def clear_cover(self) -> None:
        def mutate():
            self.album.cover_bytes = None
            self._refresh_cover()

        self.record_action("Remove cover", mutate)
        self._persist_audiobook_session()

    # ----- save / rip -----

    def save_tags(self) -> None:
        if self.album.mode != "files":
            self.toast("Tags are written when you rip. Open files to save tags in place.")
            return
        self.commit_edit()
        try:
            previous = snapshot_album_files(self.album)
            count = save_album_tags(self.album)
        except Exception as exc:
            self.toast(f"Could not save tags: {exc}")
            return
        self.history.push_save(previous)
        self._update_undo_buttons()
        self.toast(f"Saved tags to {count} files — Ctrl+Z reverts this save")

    def start_rip(self) -> None:
        if self.album.mode == "files":
            self.save_tags()
            return
        if not self.album.tracks:
            self.toast("Load a disc first")
            return
        if self.rip_job or self._loading:
            return
        fmt = FORMATS[self.format_dropdown.get_selected()][0]
        self.settings.format = fmt
        self.settings.rip_mode = self._current_rip_mode()
        save_settings(self.settings)
        if self.toc:
            device = self.toc.device
        else:
            device, warning = resolve_device(self.settings.device)
            if warning:
                self.toast(warning)
        self.rip_job = RipJob(self.drive, self.album, self.settings, device, fmt=fmt)
        self.progress.set_visible(True)
        self.progress.set_fraction(0)
        self.progress.set_text("Starting…")
        self.cancel_button.set_visible(True)
        self.rip_button.set_sensitive(False)

        def worker():
            result = self.rip_job.run(self._rip_progress)
            GLib.idle_add(self._rip_finished, result)

        threading.Thread(target=worker, daemon=True).start()

    def _rip_progress(self, index, total, frac, message) -> None:
        overall = ((index - 1) + frac) / max(total, 1)
        GLib.idle_add(self._update_progress, overall, f"{message}  ({index}/{total})")
        GLib.idle_add(self._refresh_rows)

    def _update_progress(self, fraction: float, text: str) -> None:
        self.progress.set_fraction(fraction)
        self.progress.set_text(text)

    def cancel_current(self) -> None:
        if self._loading:
            self._load_cancel.set()
            self.toast("Cancelling…")
            return
        self.cancel_rip()

    def cancel_rip(self) -> None:
        if self.rip_job:
            self.rip_job.cancel()
            self.toast("Cancelling…")

    def _rip_finished(self, result) -> None:
        damaged = bool(self.rip_job and self.rip_job.damaged)
        self.rip_job = None
        self.cancel_button.set_visible(False)
        self.rip_button.set_sensitive(True)
        self._refresh_rows()
        if result.cancelled:
            self.progress.set_text("Cancelled")
            self.toast("Rip cancelled")
            return
        failed = list(getattr(result, "failed", None) or [])
        if failed:
            message = "The CD rip failed"
        elif result.error:
            message = "The CD rip failed"
        elif damaged:
            message = "The CD finished ripping with read errors"
        else:
            message = "The CD has finished ripping"
        from .. import notify
        notify.send_soon(message)
        if failed:
            count = len(failed)
            heading = f"Rip finished with {count} failed track" + ("s" if count != 1 else "")
            body = "\n".join(failed)
            if result.written:
                body = f"Wrote {len(result.written)} tracks.\n\n{body}"
            self.progress.set_text(heading)
            self.toast(heading)
            dialog = Adw.AlertDialog(heading=heading, body=body)
            dialog.add_response("ok", "OK")
            if (
                self.settings.disc_type == "audiobook"
                and self.audiobook_session.is_active()
            ):
                dialog.add_response("mark", "Mark disc ripped anyway")
            dialog.present(self)

            def on_response(_dialog, response):
                if response == "mark":
                    self._record_audiobook_rip()

            dialog.connect("response", on_response)
            return
        if result.error:
            self.progress.set_text("Failed")
            self.toast(result.error)
            dialog = Adw.AlertDialog(heading="Rip failed", body=result.error)
            dialog.add_response("ok", "OK")
            dialog.present(self)
            return
        self.progress.set_fraction(1)
        self.progress.set_text(f"Wrote {len(result.written)} tracks")
        self.toast(f"Ripped {len(result.written)} tracks")
        self._record_audiobook_rip()

    # ----- preferences -----

    def show_preferences(self) -> None:
        prefs = Adw.PreferencesWindow(transient_for=self, modal=True)
        prefs.set_title("Preferences")
        page = Adw.PreferencesPage(title="Output", icon_name="folder-music-symbolic")
        group = Adw.PreferencesGroup(title="Files")

        music_dir = self.settings.music_output_dir or str(self.settings.resolved_output_dir())
        music_row = Adw.ActionRow(title="Music album folder", subtitle=music_dir)
        music_btn = Gtk.Button(label="Choose…")
        music_btn.set_valign(Gtk.Align.CENTER)
        music_btn.connect("clicked", lambda *_: self._choose_output_folder(music_row, "music"))
        music_row.add_suffix(music_btn)
        group.add(music_row)

        book_dir = self.settings.audiobook_output_dir or str(self.settings.resolved_output_dir())
        book_row = Adw.ActionRow(title="Audiobook folder", subtitle=book_dir)
        book_btn = Gtk.Button(label="Choose…")
        book_btn.set_valign(Gtk.Align.CENTER)
        book_btn.connect("clicked", lambda *_: self._choose_output_folder(book_row, "audiobook"))
        book_row.add_suffix(book_btn)
        group.add(book_row)
        self._prefs_folder_rows = {"music": music_row, "audiobook": book_row, "custom": music_row}

        disc_type_row = Adw.ComboRow(title="Default disc type")
        disc_type_row.set_model(Gtk.StringList.new([DISC_TYPE_LABELS[key] for key in DISC_TYPES]))
        disc_type_row.set_selected(next((i for i, key in enumerate(DISC_TYPES) if key == self.settings.disc_type), 0))
        group.add(disc_type_row)

        pattern_row = Adw.EntryRow(title="Custom filename pattern")
        pattern_row.set_text(self.settings.filename_pattern)
        group.add(pattern_row)

        format_row = Adw.ComboRow(title="Default format")
        format_row.set_model(Gtk.StringList.new([label for _, label in FORMATS]))
        format_row.set_selected(next((i for i, (key, _) in enumerate(FORMATS) if key == self.settings.format), 0))
        group.add(format_row)

        rip_mode_row = Adw.ComboRow(title="Default rip mode")
        rip_mode_row.set_model(Gtk.StringList.new([RIP_MODE_LABELS[key] for key in RIP_MODES]))
        rip_mode_row.set_selected(next((i for i, key in enumerate(RIP_MODES) if key == self.settings.effective_rip_mode()), RIP_MODES.index("secure")))
        group.add(rip_mode_row)

        overwrite = Adw.SwitchRow(title="Overwrite existing files")
        overwrite.set_active(self.settings.overwrite)
        group.add(overwrite)

        eject = Adw.SwitchRow(title="Eject disc after rip")
        eject.set_active(self.settings.eject_after_rip)
        group.add(eject)
        page.add(group)

        device_group = Adw.PreferencesGroup(title="Drive and lookup")
        device_row = Adw.EntryRow(title="CD device (blank = auto)")
        device_row.set_text(self.settings.device)
        device_group.add(device_row)
        email_row = Adw.EntryRow(title="Contact email for metadata services")
        email_row.set_text(self.settings.contact_email)
        device_group.add(email_row)
        auto_lookup = Adw.SwitchRow(title="Look up metadata automatically when loading a disc")
        auto_lookup.set_active(self.settings.auto_lookup)
        device_group.add(auto_lookup)
        vision_url_row = Adw.EntryRow(title="Vision server URL (for photo tags)")
        vision_url_row.set_text(self.settings.vision_url)
        device_group.add(vision_url_row)
        vision_model_row = Adw.EntryRow(title="Vision model name")
        vision_model_row.set_text(self.settings.vision_model)
        device_group.add(vision_model_row)
        gemini_key_row = Adw.PasswordEntryRow(title="Gemini API key (blank = use local server)")
        gemini_key_row.set_text(self.settings.gemini_api_key)
        device_group.add(gemini_key_row)
        gemini_model_row = Adw.EntryRow(title="Gemini model")
        gemini_model_row.set_text(self.settings.gemini_model)
        device_group.add(gemini_model_row)
        page.add(device_group)

        quality = Adw.PreferencesGroup(title="Encoding")
        flac_row = Adw.SpinRow.new_with_range(0, 8, 1)
        flac_row.set_title("FLAC compression")
        flac_row.set_value(self.settings.flac_compression)
        quality.add(flac_row)
        mp3_row = Adw.SpinRow.new_with_range(0, 9, 1)
        mp3_row.set_title("MP3 VBR quality (0 is best)")
        mp3_row.set_value(self.settings.mp3_quality)
        quality.add(mp3_row)
        vorbis_row = Adw.SpinRow.new_with_range(-1, 10, 1)
        vorbis_row.set_title("Ogg Vorbis quality")
        vorbis_row.set_value(self.settings.vorbis_quality)
        quality.add(vorbis_row)
        opus_row = Adw.SpinRow.new_with_range(16, 256, 8)
        opus_row.set_title("Opus bitrate (kbps)")
        opus_row.set_value(self.settings.opus_bitrate)
        quality.add(opus_row)
        page.add(quality)
        prefs.add(page)

        def on_close(*_args):
            self.settings.filename_pattern = pattern_row.get_text() or self.settings.filename_pattern
            self.settings.format = FORMATS[format_row.get_selected()][0]
            self.settings.rip_mode = RIP_MODES[rip_mode_row.get_selected()]
            chosen_type = DISC_TYPES[disc_type_row.get_selected()]
            previous_type = self.settings.disc_type
            apply_defaults = chosen_type == "audiobook" and previous_type != "audiobook"
            if previous_type != "audiobook":
                self.settings.remember_music_format()
            self.settings.disc_type = chosen_type
            if previous_type == "audiobook" and chosen_type != "audiobook":
                self.settings.restore_music_format()
            self.settings.overwrite = overwrite.get_active()
            self.settings.eject_after_rip = eject.get_active()
            self.settings.device = device_row.get_text().strip()
            self.settings.vision_url = vision_url_row.get_text().strip()
            self.settings.vision_model = vision_model_row.get_text().strip()
            self.settings.gemini_api_key = gemini_key_row.get_text().strip()
            self.settings.gemini_model = gemini_model_row.get_text().strip() or "gemini-3.8-flash"
            self.settings.contact_email = email_row.get_text().strip() or "tagrip@localhost"
            self.settings.auto_lookup = auto_lookup.get_active()
            self.settings.flac_compression = int(flac_row.get_value())
            self.settings.mp3_quality = int(mp3_row.get_value())
            self.settings.vorbis_quality = int(vorbis_row.get_value())
            self.settings.opus_bitrate = int(opus_row.get_value())
            if previous_type == "audiobook" and chosen_type != "audiobook":
                self.settings.restore_music_format()
            elif chosen_type != "audiobook":
                self.settings.remember_music_format()
            if apply_defaults:
                apply_audiobook_output_defaults(self.settings)
                if self.album.tracks and apply_audiobook_album_defaults(self.album):
                    self._updating = True
                    self.genre_entry.set_text(self.album.genre)
                    self._updating = False
            save_settings(self.settings)
            self.format_dropdown.set_selected(
                next((i for i, (key, _) in enumerate(FORMATS) if key == self.settings.format), 0)
            )
            self._set_rip_mode(self.settings.rip_mode)
            self._updating = True
            self.custom_pattern_entry.set_text(self.settings.filename_pattern)
            self._updating = False
            self._sync_disc_type_ui()
            self._refresh_preview()
            self._refresh_destination_ui()
            self._prefs_folder_rows = {}

        prefs.connect("close-request", on_close)
        prefs.present()

    def _choose_output_folder(self, row: Adw.ActionRow, disc_type: str | None = None) -> None:
        self.choose_destination(disc_type=disc_type, row=row)

    def choose_destination(self, disc_type: str | None = None, row: Adw.ActionRow | None = None) -> None:
        dialog = Gtk.FileDialog(title="Choose destination folder")
        current = self.settings.resolved_output_dir()
        if disc_type == "audiobook" and self.settings.audiobook_output_dir:
            current = Path(self.settings.audiobook_output_dir).expanduser()
        elif disc_type in {"music", "custom"} and self.settings.music_output_dir:
            current = Path(self.settings.music_output_dir).expanduser()
        if current.exists():
            dialog.set_initial_folder(Gio.File.new_for_path(str(current)))
        elif current.parent.exists():
            dialog.set_initial_folder(Gio.File.new_for_path(str(current.parent)))

        def done(dlg, result):
            try:
                folder = dlg.select_folder_finish(result)
            except GLib.Error:
                return
            if folder and folder.get_path():
                self._apply_destination(folder.get_path(), disc_type=disc_type)
                if row is not None:
                    row.set_subtitle(folder.get_path())

        dialog.select_folder(self, None, done)

    def _apply_destination(self, path: str, disc_type: str | None = None) -> None:
        chosen = self.settings.set_output_dir(path, disc_type or self.settings.disc_type)
        save_settings(self.settings)
        self._refresh_destination_ui()
        self._refresh_preview()
        self._persist_audiobook_session()
        self.toast(f"Saving ripped files to {chosen}")

    def _refresh_destination_ui(self) -> None:
        if not hasattr(self, "dest_label"):
            return
        path = str(self.settings.resolved_output_dir())
        self.dest_label.set_text(path)
        self.dest_button.set_tooltip_text(f"Destination: {path}")
        menu = Gio.Menu()
        recents = list(self.settings.recent_output_dirs)
        if path not in recents:
            recents.insert(0, path)
        for index, item in enumerate(recents[:8]):
            action_name = f"recent-dest-{index}"
            existing = self.lookup_action(action_name)
            if existing:
                self.remove_action(action_name)
            action = Gio.SimpleAction.new(action_name, None)
            action.connect("activate", lambda *_a, chosen=item: self._apply_destination(chosen))
            self.add_action(action)
            menu.append(item, f"win.{action_name}")
        if not recents:
            menu.append("No recent folders", None)
        self.recent_dest_button.set_menu_model(menu)
        kind = "audiobook" if self.settings.disc_type == "audiobook" else "music"
        row = self._prefs_folder_rows.get(kind)
        if row is not None:
            row.set_subtitle(path)
        music_row = self._prefs_folder_rows.get("music")
        if music_row is not None and self.settings.music_output_dir:
            music_row.set_subtitle(self.settings.music_output_dir)
        book_row = self._prefs_folder_rows.get("audiobook")
        if book_row is not None and self.settings.audiobook_output_dir:
            book_row.set_subtitle(self.settings.audiobook_output_dir)

    def open_destination_folder(self) -> None:
        path = self.settings.resolved_output_dir()

        def worker():
            try:
                path.mkdir(parents=True, exist_ok=True)
                GLib.idle_add(self._launch_folder, str(path), "")
            except Exception as exc:
                GLib.idle_add(self._launch_folder, str(path), str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _launch_folder(self, path: str, error: str) -> None:
        if error:
            self.toast(f"Could not open folder: {error}")
            return
        uri = Gio.File.new_for_path(path).get_uri()
        try:
            Gio.AppInfo.launch_default_for_uri(uri, None)
        except Exception:
            opener = "xdg-open"
            try:
                subprocess.Popen([opener, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError as exc:
                self.toast(f"Could not open folder: {exc}")

    def toast(self, message: str) -> None:
        self.toast_overlay.add_toast(Adw.Toast(title=message, timeout=3))

    def _on_close(self, *_args) -> bool:
        self._load_cancel.set()
        self.settings.window_width = self.get_width()
        self.settings.window_height = self.get_height()
        save_settings(self.settings)
        if (
            self.settings.disc_type == "audiobook"
            and not self._session_hold_clear
            and self.album.mode != "files"
            and (self.album.album.strip() or self.album.album_artist.strip())
        ):
            self.audiobook_session.update_from_album(
                self.album,
                format=self._current_format() if hasattr(self, "format_dropdown") else self.settings.format,
                naming_style=self._naming_style or None,
                rip_mode=self._current_rip_mode(),
                output_dir=str(self.settings.resolved_output_dir()),
            )
            save_session(self.audiobook_session)
        return False
