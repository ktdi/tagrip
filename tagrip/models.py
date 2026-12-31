"""Shared data models for discs, albums, tracks, and lookup matches."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


SECTORS_PER_SECOND = 75


def sectors_to_seconds(sectors: int) -> float:
    return sectors / SECTORS_PER_SECOND


def format_duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


@dataclass
class Track:
    number: int
    title: str = ""
    artist: str = ""
    duration_seconds: float = 0.0
    offset: int = 0
    length_sectors: int = 0
    path: Optional[Path] = None
    selected: bool = True
    status: str = ""

    def display_title(self) -> str:
        return self.title or f"Track {self.number:02d}"


@dataclass
class Album:
    album: str = ""
    album_artist: str = ""
    year: str = ""
    genre: str = ""
    disc_number: int = 1
    disc_total: int = 1
    comment: str = ""
    tracks: list[Track] = field(default_factory=list)
    cover_bytes: Optional[bytes] = None
    cover_mime: str = "image/jpeg"
    source: str = ""
    release_id: str = ""
    mode: str = "disc"  # "disc" or "files"

    def apply_album_artist_to_tracks(self, previous: str = "") -> None:
        """Fill empty track artists, or those that still match the old album artist."""
        for track in self.tracks:
            if not track.artist or (previous and track.artist == previous):
                track.artist = self.album_artist

    def selected_tracks(self) -> list[Track]:
        chosen = [t for t in self.tracks if t.selected]
        return chosen or list(self.tracks)

    def track_total(self) -> int:
        return len(self.tracks)


@dataclass
class DiscTOC:
    device: str
    first_track: int
    last_track: int
    leadout: int
    offsets: list[int]
    lengths: list[int]
    disc_id: str
    freedb_id: str
    toc_string: str
    cdtext_album: str = ""
    cdtext_artist: str = ""
    cdtext_titles: list[str] = field(default_factory=list)
    cdtext_artists: list[str] = field(default_factory=list)

    @property
    def track_count(self) -> int:
        return len(self.offsets)

    def duration_seconds(self) -> float:
        if not self.offsets:
            return 0.0
        return sectors_to_seconds(self.leadout - self.offsets[0])

    def has_cdtext(self) -> bool:
        return bool(
            self.cdtext_album
            or self.cdtext_artist
            or any(self.cdtext_titles)
            or any(self.cdtext_artists)
        )

    def to_album(self) -> Album:
        tracks = []
        for index, offset in enumerate(self.offsets):
            number = self.first_track + index
            length = self.lengths[index] if index < len(self.lengths) else 0
            title = ""
            artist = ""
            if index < len(self.cdtext_titles):
                title = self.cdtext_titles[index]
            if index < len(self.cdtext_artists):
                artist = self.cdtext_artists[index]
            tracks.append(
                Track(
                    number=number,
                    title=title or f"Track {number:02d}",
                    artist=artist or self.cdtext_artist,
                    duration_seconds=sectors_to_seconds(length),
                    offset=offset,
                    length_sectors=length,
                )
            )
        source = "CD-Text" if self.has_cdtext() else "disc"
        return Album(
            album=self.cdtext_album,
            album_artist=self.cdtext_artist,
            tracks=tracks,
            source=source,
        )


@dataclass
class ReleaseMatch:
    source: str
    title: str
    artist: str
    date: str = ""
    country: str = ""
    track_count: int = 0
    release_id: str = ""
    extra: str = ""
    payload: dict = field(default_factory=dict)

    def label(self) -> str:
        bits = [self.artist or "Unknown artist", self.title or "Unknown album"]
        detail = []
        if self.date:
            detail.append(self.date[:4] if len(self.date) >= 4 else self.date)
        if self.country:
            detail.append(self.country)
        if self.track_count:
            detail.append(f"{self.track_count} tracks")
        if self.source:
            detail.append(self.source)
        text = " — ".join(bits)
        if detail:
            text += "  (" + ", ".join(detail) + ")"
        if self.extra:
            text += f"  {self.extra}"
        return text
