from pathlib import Path

from tagrip.filenames import expand_pattern, output_path, preview_path, sanitize_component
from tagrip.models import Album, Track


def sample_album() -> Album:
    return Album(
        album="Harbor Lights",
        album_artist="The Lanterns",
        year="2004",
        genre="Folk Rock",
        disc_number=1,
        tracks=[
            Track(number=1, title="Low Tide Radio", artist="The Lanterns"),
            Track(number=2, title="Paper Boats", artist="The Lanterns"),
        ],
    )


def test_default_pattern_pads_track_number():
    album = sample_album()
    path = expand_pattern("{albumartist}/{album}/{track:02} - {title}", album, album.tracks[0])
    assert path == "The Lanterns/Harbor Lights/01 - Low Tide Radio"


def test_pattern_supports_colon_d_suffix():
    album = sample_album()
    path = expand_pattern("{track:02d} {title}", album, album.tracks[1])
    assert path == "02 Paper Boats"


def test_sanitize_strips_path_separators():
    assert sanitize_component('AC/DC: Live?') == "AC_DC_ Live_"
    assert "/" not in sanitize_component("a/b")


def test_output_path_adds_extension(tmp_path: Path):
    album = sample_album()
    dest = output_path(tmp_path, "{track:02} - {title}", album, album.tracks[0], "flac")
    assert dest == tmp_path / "01 - Low Tide Radio.flac"


def test_preview_uses_first_track():
    album = sample_album()
    preview = preview_path("{album}/{title}", album, "mp3")
    assert preview == "Harbor Lights/Low Tide Radio.mp3"


def test_unknown_tokens_become_empty():
    album = sample_album()
    path = expand_pattern("{title}{nope}", album, album.tracks[0])
    assert path == "Low Tide Radio"
