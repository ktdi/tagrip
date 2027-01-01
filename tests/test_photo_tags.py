from tagrip.models import Album, Track
from tagrip.photo_tags import apply_tags, parse_reply


def test_apply_photo_tags_keeps_unknown_values():
    album = Album(year="1999", tracks=[Track(1), Track(2, title="Keep")])
    data = parse_reply(
        '```json\n{"album": "A", "album_artist": "B", "year": "", '
        '"tracks": [{"number": 1, "title": "One"}]}\n```'
    )
    assert apply_tags(album, data) == 1
    assert (album.album, album.year) == ("A", "1999")
    assert [t.title for t in album.tracks] == ["One", "Keep"]
    assert album.tracks[1].artist == "B"
