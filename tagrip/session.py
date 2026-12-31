"""Persisted audiobook-in-progress session between discs and app restarts."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

_SESSION_LOCK = threading.Lock()

from .helpers import name_audiobook_tracks
from .models import Album
from .rip_modes import RIP_MODES, normalize_rip_mode
from .settings import config_dir

SESSION_FILENAME = "audiobook-session.json"
COVER_FILENAME = "audiobook-cover.bin"
PLACEHOLDER_TITLE_PREFIX = "Track "


def session_path(directory: Path | None = None) -> Path:
    return (directory or config_dir()) / SESSION_FILENAME


def cover_path(directory: Path | None = None) -> Path:
    return (directory or config_dir()) / COVER_FILENAME


def common_track_artist(album: Album) -> str:
    artists = {track.artist.strip() for track in album.tracks if track.artist.strip()}
    if len(artists) == 1:
        return next(iter(artists))
    return ""


def is_placeholder_title(title: str) -> bool:
    text = (title or "").strip()
    return not text or text.startswith(PLACEHOLDER_TITLE_PREFIX)


@dataclass
class AudiobookSession:
    album: str = ""
    album_artist: str = ""
    year: str = ""
    genre: str = "Audiobook"
    disc_total: int = 1
    narrator: str = ""
    cover_bytes: Optional[bytes] = None
    cover_mime: str = "image/jpeg"
    format: str = ""
    naming_style: str = ""
    rip_mode: str = "fast"
    output_dir: str = ""
    ripped_discs: list[int] = field(default_factory=list)

    def is_active(self) -> bool:
        return bool(self.album.strip() or self.album_artist.strip())

    def next_disc_number(self) -> int:
        ripped = {int(n) for n in self.ripped_discs if int(n) >= 1}
        number = 1
        while number in ripped and number < 99:
            number += 1
        return number

    def mark_ripped(self, disc_number: int) -> None:
        number = max(1, int(disc_number or 1))
        if number not in self.ripped_discs:
            self.ripped_discs.append(number)
            self.ripped_discs.sort()

    def last_disc_ripped(self) -> bool:
        total = max(1, int(self.disc_total or 1))
        return total in {int(n) for n in self.ripped_discs}

    def banner_text(self, disc_number: int | None = None) -> str:
        title = self.album.strip() or "Untitled book"
        disc = disc_number if disc_number is not None else self.next_disc_number()
        total = max(1, int(self.disc_total or 1))
        return f"Continuing: {title}, disc {disc} of {total}"

    def clear_button_label(self) -> str:
        return "Finish book" if self.last_disc_ripped() else "Start new book"

    def update_from_album(
        self,
        album: Album,
        *,
        format: str = "",
        naming_style: str | None = None,
        rip_mode: str = "",
        output_dir: str = "",
    ) -> None:
        if album.album.strip():
            self.album = album.album.strip()
        if album.album_artist.strip():
            self.album_artist = album.album_artist.strip()
        if album.year.strip():
            self.year = album.year.strip()
        if album.genre.strip():
            self.genre = album.genre.strip()
        self.disc_total = max(1, int(album.disc_total or 1))
        narrator = common_track_artist(album)
        if narrator:
            self.narrator = narrator
        self.cover_bytes = album.cover_bytes
        if album.cover_bytes:
            self.cover_mime = album.cover_mime or "image/jpeg"
        if format:
            self.format = format
        if naming_style is not None:
            self.naming_style = naming_style
        if rip_mode:
            self.rip_mode = normalize_rip_mode(rip_mode)
        if output_dir:
            self.output_dir = output_dir

    def to_dict(self) -> dict[str, Any]:
        return {
            "album": self.album,
            "album_artist": self.album_artist,
            "year": self.year,
            "genre": self.genre,
            "disc_total": self.disc_total,
            "narrator": self.narrator,
            "cover_mime": self.cover_mime,
            "has_cover": bool(self.cover_bytes),
            "format": self.format,
            "naming_style": self.naming_style,
            "rip_mode": self.rip_mode,
            "output_dir": self.output_dir,
            "ripped_discs": list(self.ripped_discs),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], cover_bytes: Optional[bytes] = None) -> "AudiobookSession":
        ripped: list[int] = []
        for item in data.get("ripped_discs") or []:
            try:
                number = int(item)
            except (TypeError, ValueError):
                continue
            if number >= 1 and number not in ripped:
                ripped.append(number)
        ripped.sort()
        naming = str(data.get("naming_style") or "")
        if naming not in {"", "disc", "chapter"}:
            naming = ""
        rip_mode = str(data.get("rip_mode") or "fast")
        if rip_mode not in RIP_MODES:
            rip_mode = "fast"
        try:
            disc_total = max(1, int(data.get("disc_total") or 1))
        except (TypeError, ValueError):
            disc_total = 1
        return cls(
            album=str(data.get("album") or ""),
            album_artist=str(data.get("album_artist") or ""),
            year=str(data.get("year") or ""),
            genre=str(data.get("genre") or "Audiobook"),
            disc_total=disc_total,
            narrator=str(data.get("narrator") or ""),
            cover_bytes=cover_bytes,
            cover_mime=str(data.get("cover_mime") or "image/jpeg"),
            format=str(data.get("format") or ""),
            naming_style=naming,
            rip_mode=rip_mode,
            output_dir=str(data.get("output_dir") or ""),
            ripped_discs=ripped,
        )


def apply_session_to_album(session: AudiobookSession, album: Album) -> Album:
    """Fill album identity from the session and advance to the next unrripped disc."""
    loaded_artist = album.album_artist
    if session.album:
        album.album = session.album
    if session.album_artist:
        album.album_artist = session.album_artist
    if session.year:
        album.year = session.year
    if session.genre:
        album.genre = session.genre
    album.disc_number = session.next_disc_number()
    album.disc_total = max(session.disc_total or 1, album.disc_number)
    if session.cover_bytes:
        album.cover_bytes = session.cover_bytes
        album.cover_mime = session.cover_mime or "image/jpeg"
    artist = session.narrator or session.album_artist
    if artist:
        for track in album.tracks:
            previous_artist = track.artist
            if (
                not previous_artist
                or previous_artist == loaded_artist
                or previous_artist == album.album_artist
            ):
                track.artist = artist
    if session.naming_style and album.tracks and all(is_placeholder_title(track.title) for track in album.tracks):
        name_audiobook_tracks(album, session.naming_style)
    return album


def load_session(directory: Path | None = None) -> AudiobookSession:
    with _SESSION_LOCK:
        path = session_path(directory)
        if not path.exists():
            return AudiobookSession()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return AudiobookSession()
        if not isinstance(data, dict):
            return AudiobookSession()
        cover_bytes = None
        cover_file = cover_path(directory)
        if data.get("has_cover") and cover_file.exists():
            try:
                cover_bytes = cover_file.read_bytes()
            except OSError:
                cover_bytes = None
        return AudiobookSession.from_dict(data, cover_bytes=cover_bytes)


def save_session(session: AudiobookSession, directory: Path | None = None) -> None:
    with _SESSION_LOCK:
        root = directory or config_dir()
        root.mkdir(parents=True, exist_ok=True)
        path = session_path(root)
        cover_file = cover_path(root)
        if session.cover_bytes:
            cover_file.write_bytes(session.cover_bytes)
        elif cover_file.exists():
            cover_file.unlink()
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(session.to_dict(), indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)


def clear_session(directory: Path | None = None) -> None:
    with _SESSION_LOCK:
        path = session_path(directory)
        cover_file = cover_path(directory)
        path.unlink(missing_ok=True)
        cover_file.unlink(missing_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.unlink(missing_ok=True)
