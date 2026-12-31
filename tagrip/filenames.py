"""Filename pattern expansion and path sanitizing."""

from __future__ import annotations

import re
from pathlib import Path

from .models import Album, Track

TOKEN_RE = re.compile(r"\{([a-zA-Z_]+)(?::0?(\d+)d?)?\}")
UNSAFE_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
WHITESPACE_RE = re.compile(r"\s+")

FORMAT_EXTENSIONS = {
    "flac": ".flac",
    "mp3": ".mp3",
    "ogg": ".ogg",
    "vorbis": ".ogg",
    "opus": ".opus",
}

DEFAULT_PATTERN = "{albumartist}/{album}/{track:02} - {title}"
MUSIC_PATTERN = DEFAULT_PATTERN
AUDIOBOOK_PATTERN = "{albumartist}/{album}/Disc {disc}/{disc}-{track:02} - {title}"
DISC_TYPES = ("music", "audiobook", "custom")
DISC_TYPE_LABELS = {
    "music": "Music album",
    "audiobook": "Audiobook",
    "custom": "Custom",
}


def pattern_for_mode(disc_type: str, custom_pattern: str = "") -> str:
    if disc_type == "audiobook":
        return AUDIOBOOK_PATTERN
    if disc_type == "custom":
        return custom_pattern or MUSIC_PATTERN
    return MUSIC_PATTERN


def sanitize_component(value: str, fallback: str = "Unknown") -> str:
    text = UNSAFE_RE.sub("_", value or "")
    text = WHITESPACE_RE.sub(" ", text).strip(" .")
    return text or fallback


def _token_value(name: str, album: Album, track: Track) -> str:
    key = name.lower()
    mapping = {
        "album": album.album or "Unknown Album",
        "albumartist": album.album_artist or track.artist or "Unknown Artist",
        "artist": track.artist or album.album_artist or "Unknown Artist",
        "title": track.title or f"Track {track.number:02d}",
        "track": str(track.number),
        "tracknumber": str(track.number),
        "year": album.year[:4] if album.year else "",
        "date": album.year or "",
        "genre": album.genre or "",
        "disc": str(album.disc_number or 1),
        "discnumber": str(album.disc_number or 1),
        "disctotal": str(album.disc_total or 1),
        "tracktotal": str(album.track_total() or len(album.tracks)),
    }
    if key not in mapping:
        return ""
    return mapping[key]


def expand_pattern(pattern: str, album: Album, track: Track) -> str:
    """Expand a filename pattern into a relative path without an extension."""

    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        width = match.group(2)
        value = _token_value(name, album, track)
        if width and value.isdigit():
            value = value.zfill(int(width))
        return value

    expanded = TOKEN_RE.sub(replace, pattern or DEFAULT_PATTERN)
    parts = [sanitize_component(part) for part in expanded.replace("\\", "/").split("/") if part]
    if not parts:
        parts = [sanitize_component(track.display_title())]
    return "/".join(parts)


def output_path(
    base_dir: Path | str,
    pattern: str,
    album: Album,
    track: Track,
    fmt: str,
) -> Path:
    ext = FORMAT_EXTENSIONS.get(fmt.lower(), ".flac")
    relative = expand_pattern(pattern, album, track)
    return Path(base_dir).expanduser() / f"{relative}{ext}"


def preview_path(pattern: str, album: Album, fmt: str = "flac") -> str:
    track = album.tracks[0] if album.tracks else Track(number=1, title="Example Title", artist=album.album_artist)
    return expand_pattern(pattern, album, track) + FORMAT_EXTENSIONS.get(fmt.lower(), ".flac")
