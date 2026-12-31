from tagrip.discid import freedb_disc_id, musicbrainz_disc_id, toc_query_string
from tagrip.disc import parse_cdinfo_toc, toc_from_offsets
from tagrip.fake_disc import fake_toc


# libdiscid test vector from python3-libdiscid
FIRST = 1
LAST = 15
SECTORS = 258725
OFFSETS = [
    150, 17510, 33275, 45910, 57805, 78310, 94650, 109580,
    132010, 149160, 165115, 177710, 203325, 215555, 235590,
]
MB_ID = "TqvKjMu7dMliSfmVEBtrL7sBSno-"
FREEDB_ID = "b60d770f"


def test_musicbrainz_disc_id_matches_known_vector():
    assert musicbrainz_disc_id(FIRST, LAST, SECTORS, OFFSETS) == MB_ID


def test_freedb_disc_id_matches_known_vector():
    assert freedb_disc_id(OFFSETS, SECTORS) == FREEDB_ID


def test_toc_from_offsets_ids():
    toc = toc_from_offsets(OFFSETS, SECTORS)
    assert toc.disc_id == MB_ID
    assert toc.freedb_id == FREEDB_ID
    assert toc.track_count == 15
    assert toc.lengths[0] == OFFSETS[1] - OFFSETS[0]


def test_toc_query_string():
    text = toc_query_string(FIRST, LAST, SECTORS, OFFSETS)
    assert text.startswith("1 15 258725 150 ")


def test_fake_toc_has_ten_tracks():
    toc = fake_toc()
    assert toc.track_count == 10
    assert toc.disc_id
    assert toc.offsets[0] == 150


def test_parse_cdinfo_toc():
    sample = """
CD-ROM Track List (1 - 2)
  #: MSF       LSN    Type   Green? Copy? Channels Premphasis?
  1: 00:02:00  000000 audio  false  no    2        no
  2: 03:26:40  015490 audio  false  no    2        no
170: 06:10:00  027600 leadout
"""
    toc = parse_cdinfo_toc(sample, device="/dev/sr0")
    assert toc is not None
    assert toc.track_count == 2
    assert toc.offsets == [150, 15640]
    assert toc.leadout == 27750
