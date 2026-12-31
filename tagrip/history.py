"""Undo/redo history for in-editor tag edits and saved file tags."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .models import Album, Track

DEFAULT_LIMIT = 50


@dataclass
class TrackSnapshot:
    number: int
    title: str
    artist: str


@dataclass
class AlbumSnapshot:
    album: str = ""
    album_artist: str = ""
    year: str = ""
    genre: str = ""
    disc_number: int = 1
    disc_total: int = 1
    comment: str = ""
    cover_bytes: Optional[bytes] = None
    cover_mime: str = "image/jpeg"
    tracks: list[TrackSnapshot] = field(default_factory=list)

    def same_tags(self, other: "AlbumSnapshot") -> bool:
        return (
            self.album == other.album
            and self.album_artist == other.album_artist
            and self.year == other.year
            and self.genre == other.genre
            and self.disc_number == other.disc_number
            and self.disc_total == other.disc_total
            and self.comment == other.comment
            and self.cover_bytes == other.cover_bytes
            and self.cover_mime == other.cover_mime
            and self.tracks == other.tracks
        )


@dataclass
class FileTagSnapshot:
    path: Path
    title: str = ""
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    year: str = ""
    genre: str = ""
    track_number: int = 0
    disc_number: int = 1
    disc_total: int = 1
    comment: str = ""
    cover_bytes: Optional[bytes] = None
    cover_mime: str = "image/jpeg"


@dataclass
class HistoryEntry:
    kind: str  # "edit" or "save"
    label: str
    album: Optional[AlbumSnapshot] = None
    files: Optional[list[FileTagSnapshot]] = None


def snapshot_album(album: Album) -> AlbumSnapshot:
    return AlbumSnapshot(
        album=album.album,
        album_artist=album.album_artist,
        year=album.year,
        genre=album.genre,
        disc_number=album.disc_number or 1,
        disc_total=album.disc_total or 1,
        comment=album.comment,
        cover_bytes=album.cover_bytes,
        cover_mime=album.cover_mime or "image/jpeg",
        tracks=[
            TrackSnapshot(number=track.number, title=track.title, artist=track.artist)
            for track in album.tracks
        ],
    )


def apply_album_snapshot(album: Album, snapshot: AlbumSnapshot) -> None:
    album.album = snapshot.album
    album.album_artist = snapshot.album_artist
    album.year = snapshot.year
    album.genre = snapshot.genre
    album.disc_number = snapshot.disc_number
    album.disc_total = snapshot.disc_total
    album.comment = snapshot.comment
    album.cover_bytes = snapshot.cover_bytes
    album.cover_mime = snapshot.cover_mime
    for track, saved in zip(album.tracks, snapshot.tracks):
        track.number = saved.number
        track.title = saved.title
        track.artist = saved.artist


def snapshot_file(path: Path, album: Album, track: Track) -> FileTagSnapshot:
    return FileTagSnapshot(
        path=Path(path),
        title=track.title,
        artist=track.artist,
        album=album.album,
        album_artist=album.album_artist,
        year=album.year,
        genre=album.genre,
        track_number=track.number,
        disc_number=album.disc_number or 1,
        disc_total=album.disc_total or 1,
        comment=album.comment,
        cover_bytes=album.cover_bytes,
        cover_mime=album.cover_mime or "image/jpeg",
    )


class EditHistory:
    """A short undo/redo stack of editor snapshots and file-save snapshots."""

    def __init__(self, limit: int = DEFAULT_LIMIT):
        self.limit = max(1, limit)
        self._undo: list[HistoryEntry] = []
        self._redo: list[HistoryEntry] = []

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo_label(self) -> str:
        return self._undo[-1].label if self._undo else ""

    def redo_label(self) -> str:
        return self._redo[-1].label if self._redo else ""

    def peek_undo(self) -> Optional[HistoryEntry]:
        return self._undo[-1] if self._undo else None

    def peek_redo(self) -> Optional[HistoryEntry]:
        return self._redo[-1] if self._redo else None

    def push_edit(self, before: AlbumSnapshot, label: str) -> None:
        self._push(HistoryEntry(kind="edit", label=label, album=before))

    def push_save(self, before_files: list[FileTagSnapshot], label: str = "Save tags") -> None:
        self._push(HistoryEntry(kind="save", label=label, files=list(before_files)))

    def undo(self, current: HistoryEntry) -> Optional[HistoryEntry]:
        if not self._undo:
            return None
        entry = self._undo.pop()
        self._redo.append(current)
        return entry

    def redo(self, current: HistoryEntry) -> Optional[HistoryEntry]:
        if not self._redo:
            return None
        entry = self._redo.pop()
        self._undo.append(current)
        self._trim(self._undo)
        return entry

    def _push(self, entry: HistoryEntry) -> None:
        self._undo.append(entry)
        self._redo.clear()
        self._trim(self._undo)

    def _trim(self, stack: list[HistoryEntry]) -> None:
        extra = len(stack) - self.limit
        if extra > 0:
            del stack[:extra]
