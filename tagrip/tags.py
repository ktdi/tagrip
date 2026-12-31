"""Read and write Vorbis comments, ID3v2 tags, and embedded cover art."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Optional

from mutagen.flac import FLAC, Picture
from mutagen.id3 import (
    APIC,
    COMM,
    ID3,
    TALB,
    TCON,
    TDRC,
    TIT2,
    TPE1,
    TPE2,
    TPOS,
    TRCK,
    ID3NoHeaderError,
)
from mutagen.mp3 import MP3
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis

from .history import FileTagSnapshot, snapshot_file
from .models import Album, Track

AUDIO_EXTENSIONS = {".flac", ".mp3", ".ogg", ".oga", ".opus"}


def detect_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


def _picture(album: Album) -> Optional[Picture]:
    if not album.cover_bytes:
        return None
    pic = Picture()
    pic.type = 3
    pic.mime = album.cover_mime or detect_mime(album.cover_bytes)
    pic.desc = "Cover"
    pic.data = album.cover_bytes
    return pic


def _track_number_text(track: Track, album: Album) -> str:
    total = album.track_total()
    if total:
        return f"{track.number}/{total}"
    return str(track.number)


def _disc_text(album: Album) -> str:
    if album.disc_total and album.disc_total > 1:
        return f"{album.disc_number}/{album.disc_total}"
    return str(album.disc_number or 1)


def write_tags(path: Path | str, album: Album, track: Track) -> None:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".flac":
        _write_flac(path, album, track)
    elif suffix == ".mp3":
        _write_mp3(path, album, track)
    elif suffix in {".ogg", ".oga"}:
        _write_ogg(path, album, track, opus=False)
    elif suffix == ".opus":
        _write_ogg(path, album, track, opus=True)
    else:
        raise ValueError(f"Unsupported audio format: {path.suffix}")


def _common_vorbis(album: Album, track: Track) -> dict[str, list[str]]:
    tags = {
        "title": [track.title or f"Track {track.number:02d}"],
        "artist": [track.artist or album.album_artist or "Unknown Artist"],
        "album": [album.album or "Unknown Album"],
        "albumartist": [album.album_artist or track.artist or "Unknown Artist"],
        "tracknumber": [str(track.number)],
        "tracktotal": [str(album.track_total())],
        "discnumber": [str(album.disc_number or 1)],
        "disctotal": [str(album.disc_total or 1)],
    }
    if album.year:
        tags["date"] = [album.year]
    if album.genre:
        tags["genre"] = [album.genre]
    if album.comment:
        tags["comment"] = [album.comment]
    return tags


def _write_flac(path: Path, album: Album, track: Track) -> None:
    audio = FLAC(path)
    audio.clear()
    for key, values in _common_vorbis(album, track).items():
        audio[key] = values
    audio.clear_pictures()
    pic = _picture(album)
    if pic:
        audio.add_picture(pic)
    audio.save()


def _write_ogg(path: Path, album: Album, track: Track, *, opus: bool) -> None:
    audio = OggOpus(path) if opus else OggVorbis(path)
    audio.clear()
    for key, values in _common_vorbis(album, track).items():
        audio[key] = values
    pic = _picture(album)
    if pic:
        audio["metadata_block_picture"] = [base64.b64encode(pic.write()).decode("ascii")]
    elif "metadata_block_picture" in audio:
        del audio["metadata_block_picture"]
    audio.save()


def _write_mp3(path: Path, album: Album, track: Track) -> None:
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        audio = MP3(path)
        audio.add_tags()
        audio.save(v2_version=3)
        tags = ID3(path)
    tags.clear()
    tags.add(TIT2(encoding=3, text=track.title or f"Track {track.number:02d}"))
    tags.add(TPE1(encoding=3, text=track.artist or album.album_artist or "Unknown Artist"))
    tags.add(TALB(encoding=3, text=album.album or "Unknown Album"))
    tags.add(TPE2(encoding=3, text=album.album_artist or track.artist or "Unknown Artist"))
    tags.add(TRCK(encoding=3, text=_track_number_text(track, album)))
    tags.add(TPOS(encoding=3, text=_disc_text(album)))
    if album.year:
        tags.add(TDRC(encoding=3, text=album.year))
    if album.genre:
        tags.add(TCON(encoding=3, text=album.genre))
    if album.comment:
        tags.add(COMM(encoding=3, lang="eng", desc="", text=album.comment))
    if album.cover_bytes:
        tags.add(
            APIC(
                encoding=3,
                mime=album.cover_mime or detect_mime(album.cover_bytes),
                type=3,
                desc="Cover",
                data=album.cover_bytes,
            )
        )
    tags.save(path, v2_version=3)


def _first(value) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return str(value[0]) if value else ""
    return str(value)


def _parse_number(text: str) -> tuple[int, int]:
    if not text:
        return 0, 0
    if "/" in text:
        left, right = text.split("/", 1)
        try:
            return int(left), int(right)
        except ValueError:
            return 0, 0
    try:
        return int(text), 0
    except ValueError:
        return 0, 0


def read_tags(path: Path | str) -> tuple[Album, Track]:
    path = Path(path)
    suffix = path.suffix.lower()
    album = Album(mode="files")
    track = Track(number=0, path=path)
    if suffix == ".flac":
        audio = FLAC(path)
        _read_vorbis(audio, album, track)
        if audio.pictures:
            album.cover_bytes = audio.pictures[0].data
            album.cover_mime = audio.pictures[0].mime or detect_mime(album.cover_bytes)
        track.duration_seconds = float(getattr(audio.info, "length", 0.0) or 0.0)
    elif suffix == ".mp3":
        _read_mp3(path, album, track)
    elif suffix in {".ogg", ".oga"}:
        audio = OggVorbis(path)
        _read_vorbis(audio, album, track)
        _read_ogg_picture(audio, album)
        track.duration_seconds = float(getattr(audio.info, "length", 0.0) or 0.0)
    elif suffix == ".opus":
        audio = OggOpus(path)
        _read_vorbis(audio, album, track)
        _read_ogg_picture(audio, album)
        track.duration_seconds = float(getattr(audio.info, "length", 0.0) or 0.0)
    else:
        raise ValueError(f"Unsupported audio format: {path.suffix}")
    track.path = path
    return album, track


def _read_vorbis(audio, album: Album, track: Track) -> None:
    track.title = _first(audio.get("title"))
    track.artist = _first(audio.get("artist"))
    album.album = _first(audio.get("album"))
    album.album_artist = _first(audio.get("albumartist") or audio.get("album artist"))
    album.year = _first(audio.get("date") or audio.get("year"))
    album.genre = _first(audio.get("genre"))
    album.comment = _first(audio.get("comment"))
    number, total = _parse_number(_first(audio.get("tracknumber")))
    track.number = number
    if total:
        pass
    disc, disc_total = _parse_number(_first(audio.get("discnumber")))
    album.disc_number = disc or 1
    album.disc_total = int(_first(audio.get("disctotal")) or disc_total or 1)


def _read_ogg_picture(audio, album: Album) -> None:
    raw = audio.get("metadata_block_picture")
    if not raw:
        return
    try:
        pic = Picture(base64.b64decode(raw[0]))
    except Exception:
        return
    album.cover_bytes = pic.data
    album.cover_mime = pic.mime or detect_mime(pic.data)


def _read_mp3(path: Path, album: Album, track: Track) -> None:
    audio = MP3(path)
    track.duration_seconds = float(getattr(audio.info, "length", 0.0) or 0.0)
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        return
    track.title = _first(tags.get("TIT2"))
    track.artist = _first(tags.get("TPE1"))
    album.album = _first(tags.get("TALB"))
    album.album_artist = _first(tags.get("TPE2"))
    album.year = _first(tags.get("TDRC") or tags.get("TYER"))
    album.genre = _first(tags.get("TCON"))
    number, total = _parse_number(_first(tags.get("TRCK")))
    track.number = number
    disc, disc_total = _parse_number(_first(tags.get("TPOS")))
    album.disc_number = disc or 1
    album.disc_total = disc_total or 1
    comments = tags.getall("COMM")
    if comments:
        album.comment = _first(comments[0].text)
    pictures = tags.getall("APIC")
    if pictures:
        album.cover_bytes = pictures[0].data
        album.cover_mime = pictures[0].mime or detect_mime(pictures[0].data)


def load_folder(folder: Path | str) -> Album:
    folder = Path(folder)
    files = sorted(
        p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS
    )
    return load_files(files)


def load_files(paths: list[Path | str]) -> Album:
    album = Album(mode="files", source="files")
    tracks: list[Track] = []
    for index, raw in enumerate(paths, start=1):
        path = Path(raw)
        file_album, track = read_tags(path)
        if index == 1:
            album.album = file_album.album
            album.album_artist = file_album.album_artist
            album.year = file_album.year
            album.genre = file_album.genre
            album.disc_number = file_album.disc_number
            album.disc_total = file_album.disc_total
            album.comment = file_album.comment
            album.cover_bytes = file_album.cover_bytes
            album.cover_mime = file_album.cover_mime
        if not track.number:
            track.number = index
        if not track.title:
            track.title = path.stem
        tracks.append(track)
    tracks.sort(key=lambda t: (t.number, str(t.path)))
    album.tracks = tracks
    if not album.album_artist and tracks:
        album.album_artist = tracks[0].artist
    return album


def save_album_tags(album: Album) -> int:
    written = 0
    for track in album.tracks:
        if track.path:
            write_tags(track.path, album, track)
            written += 1
    return written


def snapshot_album_files(album: Album) -> list[FileTagSnapshot]:
    """Capture each file's current on-disk tags, including cover art."""
    snapshots: list[FileTagSnapshot] = []
    for track in album.tracks:
        if not track.path:
            continue
        file_album, file_track = read_tags(track.path)
        snapshots.append(snapshot_file(track.path, file_album, file_track))
    return snapshots


def restore_file_snapshots(snapshots: list[FileTagSnapshot]) -> int:
    """Write a previous set of file tags back to disk."""
    restored = 0
    for snap in snapshots:
        album = Album(
            album=snap.album,
            album_artist=snap.album_artist,
            year=snap.year,
            genre=snap.genre,
            disc_number=snap.disc_number,
            disc_total=snap.disc_total,
            comment=snap.comment,
            cover_bytes=snap.cover_bytes,
            cover_mime=snap.cover_mime,
            mode="files",
        )
        track = Track(
            number=snap.track_number or 1,
            title=snap.title,
            artist=snap.artist,
            path=snap.path,
        )
        album.tracks = [track]
        write_tags(snap.path, album, track)
        restored += 1
    return restored
