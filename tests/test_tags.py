import shutil
import subprocess
from pathlib import Path

import pytest

from tagrip.disc import write_silence_wav
from tagrip.encode import encode_wav
from tagrip.fake_disc import fake_album, fake_cover_png
from tagrip.models import Album, Track
from tagrip.ripper import RipJob
from tagrip.disc import MockDrive
from tagrip.fake_disc import fake_toc
from tagrip.settings import Settings
from tagrip.tags import load_folder, read_tags, save_album_tags, write_tags


def _have(tool: str) -> bool:
    return shutil.which(tool) is not None


@pytest.fixture
def wav_file(tmp_path: Path) -> Path:
    path = tmp_path / "silence.wav"
    write_silence_wav(path, 0.2)
    return path


def _album_and_track():
    cover = fake_cover_png()
    album = Album(
        album="Harbor Lights",
        album_artist="The Lanterns",
        year="2004",
        genre="Folk Rock",
        disc_number=1,
        disc_total=1,
        cover_bytes=cover,
        cover_mime="image/png",
        tracks=[],
    )
    track = Track(number=1, title="Low Tide Radio", artist="The Lanterns")
    album.tracks = [track, Track(number=2, title="Paper Boats", artist="The Lanterns")]
    return album, track


@pytest.mark.parametrize(
    "fmt,tool",
    [("flac", "flac"), ("mp3", "lame"), ("ogg", "oggenc"), ("opus", "opusenc")],
)
def test_write_and_read_tags(tmp_path: Path, wav_file: Path, fmt: str, tool: str):
    if not _have(tool) and not _have("ffmpeg"):
        pytest.skip(f"{tool} not installed")
    dest = tmp_path / f"track.{fmt if fmt != 'ogg' else 'ogg'}"
    encode_wav(wav_file, dest, fmt)
    album, track = _album_and_track()
    write_tags(dest, album, track)
    read_album, read_track = read_tags(dest)
    assert read_track.title == "Low Tide Radio"
    assert read_track.artist == "The Lanterns"
    assert read_album.album == "Harbor Lights"
    assert read_album.album_artist == "The Lanterns"
    assert read_album.year.startswith("2004")
    assert read_album.genre == "Folk Rock"
    assert read_track.number == 1
    assert read_album.cover_bytes
    assert read_album.cover_bytes[:4] in {b"\x89PNG", b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1"} or read_album.cover_bytes.startswith(b"\x89PNG") or read_album.cover_bytes[:2] == b"\xff\xd8"


def test_save_album_tags_roundtrip(tmp_path: Path, wav_file: Path):
    album, track = _album_and_track()
    dest = tmp_path / "01.flac"
    encode_wav(wav_file, dest, "flac")
    track.path = dest
    album.tracks = [track]
    album.mode = "files"
    album.album = "Renamed Album"
    track.title = "Renamed Title"
    save_album_tags(album)
    loaded = load_folder(tmp_path)
    assert loaded.album == "Renamed Album"
    assert loaded.tracks[0].title == "Renamed Title"


def test_fake_rip_writes_tagged_flac(tmp_path: Path):
    album = fake_album()
    # Rip only the first two tracks to keep the test short.
    for track in album.tracks:
        track.selected = track.number <= 2
    toc = fake_toc()
    drive = MockDrive(toc, rip_seconds=0.05)
    settings = Settings(
        output_dir=str(tmp_path),
        filename_pattern="{albumartist}/{album}/{track:02} - {title}",
        format="flac",
        overwrite=True,
    )
    job = RipJob(drive, album, settings, toc.device, fmt="flac")
    result = job.run()
    assert not result.error, result.error
    assert len(result.written) == 2
    first = result.written[0]
    assert first.exists()
    read_album, read_track = read_tags(first)
    assert read_album.album == "Harbor Lights"
    assert read_track.title == "Low Tide Radio"
    assert read_album.cover_bytes


def test_fake_rip_audiobook_uses_disc_folder(tmp_path: Path):
    album = fake_album()
    album.genre = "Audiobook"
    album.disc_number = 2
    album.tracks[0].title = "Disc 2 Track 01"
    for track in album.tracks:
        track.selected = track.number == 1
    toc = fake_toc()
    drive = MockDrive(toc, rip_seconds=0.05)
    settings = Settings(
        output_dir=str(tmp_path),
        disc_type="audiobook",
        format="flac",
        overwrite=True,
    )
    job = RipJob(drive, album, settings, toc.device, fmt="flac")
    result = job.run()
    assert not result.error, result.error
    written = result.written[0]
    assert written.exists()
    assert written.parent.name == "Disc 2"
    assert written.name.startswith("2-01 - ")
