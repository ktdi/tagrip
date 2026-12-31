"""Quick tag-editing helpers: title case, artist/title swap, filename guesses."""

from __future__ import annotations

import re
from pathlib import Path

from .models import Album, Track

SMALL_WORDS = {
    "a",
    "an",
    "the",
    "and",
    "but",
    "or",
    "nor",
    "for",
    "so",
    "yet",
    "as",
    "at",
    "by",
    "in",
    "of",
    "on",
    "to",
    "vs",
    "vs.",
    "via",
    "from",
    "into",
    "onto",
    "with",
}

SPLIT_RE = re.compile(r"\s+[-–—/]\s+")
TRACK_PREFIX_RE = re.compile(
    r"^(?:(?:\d{1,2})[-_.\s]+)?(?:track[-_.\s]*)?(\d{1,2})[-_.\s]+(.+)$",
    re.IGNORECASE,
)
LEADING_NUM_RE = re.compile(r"^(\d{1,2})[-_.\s]+(.+)$")


def title_case(text: str) -> str:
    if not text:
        return text
    words = re.split(r"(\s+)", text.strip())
    result: list[str] = []
    word_index = 0
    last_word_index = sum(1 for part in words if part and not part.isspace()) - 1
    for part in words:
        if not part or part.isspace():
            result.append(part)
            continue
        lower = part.lower()
        if word_index != 0 and word_index != last_word_index and lower in SMALL_WORDS:
            result.append(lower)
        else:
            result.append(_capitalize_token(part))
        word_index += 1
    return "".join(result)


def _capitalize_token(token: str) -> str:
    if not token:
        return token
    # Keep all-caps acronyms of length 2-4 if the user already wrote them that way
    # after a dedicated upper/lower pass; title case always recapitalizes.
    pieces = re.split(r"([-/'’])", token)
    out = []
    for piece in pieces:
        if piece in {"-", "/", "'", "’"} or not piece:
            out.append(piece)
        else:
            out.append(piece[:1].upper() + piece[1:].lower())
    return "".join(out)


def apply_title_case(album: Album, tracks: list[Track] | None = None) -> None:
    album.album = title_case(album.album)
    album.album_artist = title_case(album.album_artist)
    album.genre = title_case(album.genre)
    for track in tracks if tracks is not None else album.tracks:
        track.title = title_case(track.title)
        track.artist = title_case(track.artist)


def swap_artist_title(tracks: list[Track]) -> None:
    for track in tracks:
        track.artist, track.title = track.title, track.artist


def split_artist_title(tracks: list[Track]) -> int:
    """Split 'Artist - Title' values stored in the title field. Returns changed count."""
    changed = 0
    for track in tracks:
        parts = SPLIT_RE.split(track.title, maxsplit=1)
        if len(parts) == 2 and parts[0] and parts[1]:
            track.artist, track.title = parts[0].strip(), parts[1].strip()
            changed += 1
    return changed


def copy_album_artist(album: Album, tracks: list[Track] | None = None) -> None:
    for track in tracks if tracks is not None else album.tracks:
        track.artist = album.album_artist


def fill_track_numbers(album: Album) -> None:
    for index, track in enumerate(album.tracks, start=1):
        track.number = index


def set_field(tracks: list[Track], field: str, value: str) -> None:
    for track in tracks:
        if field == "title":
            track.title = value
        elif field == "artist":
            track.artist = value
        elif field == "number":
            try:
                track.number = int(value)
            except ValueError:
                continue


def guess_from_filename(path: Path) -> tuple[int | None, str, str]:
    """Return (track_number, title, artist) guessed from a filename stem."""
    stem = path.stem
    match = LEADING_NUM_RE.match(stem)
    number = None
    rest = stem
    if match:
        number = int(match.group(1))
        rest = match.group(2)
    parts = SPLIT_RE.split(rest, maxsplit=1)
    if len(parts) == 2:
        return number, parts[1].strip(), parts[0].strip()
    return number, rest.replace("_", " ").strip(), ""


def apply_filename_guesses(album: Album) -> None:
    for track in album.tracks:
        if not track.path:
            continue
        number, title, artist = guess_from_filename(track.path)
        if number:
            track.number = number
        if title and (not track.title or track.title.startswith("Track ")):
            track.title = title
        if artist and not track.artist:
            track.artist = artist
