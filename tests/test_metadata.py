import json
from pathlib import Path

from tagrip.disc import toc_from_offsets
from tagrip.metadata import (
    parse_gnudb_query,
    parse_gnudb_read,
    parse_musicbrainz_discid,
    parse_musicbrainz_release,
    split_dtitle,
)

FIXTURES = Path(__file__).parent / "fixtures"

OFFSETS = [
    150, 17510, 33275, 45910, 57805, 78310, 94650, 109580,
    132010, 149160, 165115, 177710, 203325, 215555, 235590,
]


def test_parse_musicbrainz_fixture():
    data = json.loads((FIXTURES / "mb_discid.json").read_text(encoding="utf-8"))
    matches = parse_musicbrainz_discid(data)
    assert matches
    assert matches[0].source == "MusicBrainz"
    assert matches[0].title
    toc = toc_from_offsets(OFFSETS, 258725)
    album = parse_musicbrainz_release(matches[0].payload, toc)
    assert album.album == matches[0].title
    assert album.album_artist
    assert len(album.tracks) == 15
    assert album.tracks[0].title
    assert album.tracks[0].offset == 150
    assert album.year.startswith("2000")


def test_split_dtitle():
    assert split_dtitle("The Lanterns / Harbor Lights") == ("The Lanterns", "Harbor Lights")
    assert split_dtitle("Harbor Lights") == ("", "Harbor Lights")


def test_parse_gnudb_query_exact_and_multi():
    exact = "200 data 12345678 The Lanterns / Harbor Lights\n"
    matches = parse_gnudb_query(exact)
    assert len(matches) == 1
    assert matches[0].artist == "The Lanterns"
    assert matches[0].release_id == "12345678"

    multi = """210 Found exact matches, list follows (until terminating `.')
data 12345678 The Lanterns / Harbor Lights
data 12345679 The Lanterns / Harbor Lights (Live)
.
"""
    matches = parse_gnudb_query(multi)
    assert len(matches) == 2
    assert matches[1].title.endswith("(Live)")


def test_parse_gnudb_read():
    text = """210 data 12345678 CD database entry follows (until terminating `.')
# xmcd
DTITLE=The Lanterns / Harbor Lights
DYEAR=2004
DGENRE=Folk
TTITLE0=Low Tide Radio
TTITLE1=Paper Boats
TTITLE2=Guest Singer / Cedar and Salt
DISCID=12345678
.
"""
    album = parse_gnudb_read(text)
    assert album.album == "Harbor Lights"
    assert album.album_artist == "The Lanterns"
    assert album.year == "2004"
    assert album.genre == "Folk"
    assert album.tracks[0].title == "Low Tide Radio"
    assert album.tracks[2].artist == "Guest Singer"
    assert album.tracks[2].title == "Cedar and Salt"
