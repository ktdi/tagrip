from pathlib import Path

from tagrip.helpers import (
    apply_audiobook_album_defaults,
    apply_audiobook_output_defaults,
    apply_title_case,
    guess_from_filename,
    name_audiobook_tracks,
    preserve_album_fields,
    split_artist_title,
    swap_artist_title,
    title_case,
)
from tagrip.models import Album, Track
from tagrip.settings import Settings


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


def test_audiobook_track_names():
    album = Album(
        album="Defying Jihad",
        album_artist="Example Author",
        disc_number=2,
        tracks=[Track(number=1, title="Track 01"), Track(number=2, title="Track 02")],
    )
    name_audiobook_tracks(album, "disc")
    assert album.tracks[0].title == "Disc 2 Track 01"
    assert album.tracks[1].title == "Disc 2 Track 02"
    name_audiobook_tracks(album, "chapter")
    assert album.tracks[0].title == "Chapter 01"
    assert album.tracks[1].title == "Chapter 02"


def test_audiobook_defaults_set_genre_and_speech_opus():
    album = Album(album="Defying Jihad", tracks=[Track(number=1, title="Track 01")])
    assert apply_audiobook_album_defaults(album) is True
    assert album.genre == "Audiobook"
    assert apply_audiobook_album_defaults(album) is False

    settings = Settings(format="flac", opus_bitrate=160)
    assert apply_audiobook_output_defaults(settings) is True
    assert settings.format == "opus"
    assert settings.opus_bitrate == 48
    assert settings.rip_mode == "fast"

    already = Settings(format="mp3", opus_bitrate=96, rip_mode="fast")
    assert apply_audiobook_output_defaults(already) is False
    assert already.format == "mp3"
    assert already.opus_bitrate == 96
    assert already.rip_mode == "fast"


def test_preserve_album_fields_keeps_identity_for_next_disc():
    previous = Album(
        album="Defying Jihad",
        album_artist="Example Author",
        year="2016",
        genre="Audiobook",
        disc_number=2,
        disc_total=3,
        cover_bytes=b"cover",
        cover_mime="image/jpeg",
        tracks=[Track(number=1, title="Disc 1 Track 01", artist="Example Author")],
    )
    loaded = Album(
        album="Looked Up Title",
        album_artist="Someone Else",
        year="2000",
        genre="Spoken Word",
        disc_number=1,
        disc_total=1,
        tracks=[Track(number=1, title="Track 01", artist="Someone Else")],
    )
    kept = preserve_album_fields(previous, loaded)
    assert kept.album == "Defying Jihad"
    assert kept.album_artist == "Example Author"
    assert kept.year == "2016"
    assert kept.genre == "Audiobook"
    assert kept.disc_number == 2
    assert kept.disc_total == 3
    assert kept.cover_bytes == b"cover"
    assert kept.tracks[0].title == "Track 01"
    assert kept.tracks[0].artist == "Example Author"
