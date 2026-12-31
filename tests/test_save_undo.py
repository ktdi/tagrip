from pathlib import Path

import pytest

from tagrip.disc import write_silence_wav
from tagrip.encode import encode_wav
from tagrip.fake_disc import fake_cover_png
from tagrip.history import EditHistory, HistoryEntry
from tagrip.models import Album, Track
from tagrip.tags import (
    load_folder,
    read_tags,
    restore_file_snapshots,
    save_album_tags,
    snapshot_album_files,
    write_tags,
)


def _write_sample(path: Path, fmt: str, album: Album, track: Track) -> None:
    wav = path.with_suffix(".wav")
    write_silence_wav(wav, 0.2)
    encode_wav(wav, path, fmt)
    write_tags(path, album, track)


def _album_for(path: Path, title: str, cover: bytes | None) -> tuple[Album, Track]:
    track = Track(number=1, title=title, artist="The Lanterns", path=path)
    album = Album(
        album="Harbor Lights",
        album_artist="The Lanterns",
        year="2004",
        genre="Folk Rock",
        cover_bytes=cover,
        cover_mime="image/png" if cover else "image/jpeg",
        tracks=[track],
        mode="files",
    )
    return album, track


@pytest.mark.parametrize("fmt", ["flac", "mp3"])
def test_revert_save_restores_tags_and_cover(tmp_path: Path, fmt: str):
    path = tmp_path / f"01.{fmt}"
    original_cover = fake_cover_png()
    album, track = _album_for(path, "Low Tide Radio", original_cover)
    _write_sample(path, fmt, album, track)

    history = EditHistory()
    previous = snapshot_album_files(album)
    history.push_save(previous)

    album.album = "Harbor Lights Deluxe"
    track.title = "Low Tide Radio Edit"
    album.cover_bytes = None
    save_album_tags(album)

    saved_album, saved_track = read_tags(path)
    assert saved_album.album == "Harbor Lights Deluxe"
    assert saved_track.title == "Low Tide Radio Edit"
    assert not saved_album.cover_bytes

    current = snapshot_album_files(album)
    entry = history.undo(HistoryEntry(kind="save", label="Save tags", files=current))
    assert entry is not None
    restore_file_snapshots(entry.files)

    restored_album, restored_track = read_tags(path)
    assert restored_album.album == "Harbor Lights"
    assert restored_track.title == "Low Tide Radio"
    assert restored_album.cover_bytes == original_cover

    redone = history.redo(HistoryEntry(kind="save", label="Save tags", files=snapshot_album_files(album)))
    restore_file_snapshots(redone.files)
    again_album, again_track = read_tags(path)
    assert again_album.album == "Harbor Lights Deluxe"
    assert again_track.title == "Low Tide Radio Edit"
    assert not again_album.cover_bytes


def test_save_history_keeps_multiple_steps(tmp_path: Path):
    path = tmp_path / "01.flac"
    album, track = _album_for(path, "Low Tide Radio", fake_cover_png())
    _write_sample(path, "flac", album, track)
    history = EditHistory()

    history.push_save(snapshot_album_files(album))
    album.album = "First Save"
    save_album_tags(album)

    history.push_save(snapshot_album_files(album))
    album.album = "Second Save"
    track.title = "Second Title"
    save_album_tags(album)

    entry = history.undo(HistoryEntry(kind="save", label="Save tags", files=snapshot_album_files(album)))
    restore_file_snapshots(entry.files)
    loaded = load_folder(tmp_path)
    assert loaded.album == "First Save"
    assert loaded.tracks[0].title == "Low Tide Radio"

    entry = history.undo(HistoryEntry(kind="save", label="Save tags", files=snapshot_album_files(album)))
    restore_file_snapshots(entry.files)
    loaded = load_folder(tmp_path)
    assert loaded.album == "Harbor Lights"
    assert loaded.tracks[0].title == "Low Tide Radio"
    assert loaded.cover_bytes
