from pathlib import Path

from tagrip.helpers import (
    apply_title_case,
    guess_from_filename,
    split_artist_title,
    swap_artist_title,
    title_case,
)
from tagrip.models import Album, Track


def test_title_case_keeps_small_words_lower():
    assert title_case("the harbor lights of home") == "The Harbor Lights of Home"
    assert title_case("NIGHT FERRY") == "Night Ferry"


def test_swap_and_split():
    tracks = [
        Track(number=1, title="Low Tide Radio", artist="The Lanterns"),
        Track(number=2, title="The Lanterns - Paper Boats", artist=""),
    ]
    swap_artist_title(tracks[:1])
    assert tracks[0].title == "The Lanterns"
    assert tracks[0].artist == "Low Tide Radio"
    changed = split_artist_title(tracks[1:])
    assert changed == 1
    assert tracks[1].artist == "The Lanterns"
    assert tracks[1].title == "Paper Boats"


def test_guess_from_filename():
    number, title, artist = guess_from_filename(Path("03 - The Lanterns - Cedar and Salt.flac"))
    assert number == 3
    assert artist == "The Lanterns"
    assert title == "Cedar and Salt"


def test_apply_title_case_on_album():
    album = Album(
        album="harbor lights",
        album_artist="the lanterns",
        tracks=[Track(number=1, title="low tide radio", artist="the lanterns")],
    )
    apply_title_case(album)
    assert album.album == "Harbor Lights"
    assert album.tracks[0].title == "Low Tide Radio"
