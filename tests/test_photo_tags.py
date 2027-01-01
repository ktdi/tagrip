from tagrip.models import Album, Track
from tagrip.photo_tags import GEMINI_URL, apply_tags, choose_backend, parse_reply
from tagrip.settings import Settings, save_settings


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


def test_gemini_key_selects_gemini(monkeypatch, tmp_path):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    settings = Settings(vision_model="local")
    assert choose_backend(settings)[1:] == ("local", "")
    settings.gemini_api_key = "test-key"
    assert choose_backend(settings) == (GEMINI_URL, "gemini-3.8-flash", "test-key")
    target = tmp_path / "settings.json"
    save_settings(settings, target)
    assert target.stat().st_mode & 0o777 == 0o600


def test_all_caps_becomes_title_case():
    album = Album(tracks=[Track(1), Track(2)])
    apply_tags(album, {"album": "THE END OF THE ROAD", "tracks": [
        {"number": 1, "title": "DON'T STOP"}, {"number": 2, "title": "iPhone Blues"}]})
    assert album.album == "The End of the Road"
    assert [t.title for t in album.tracks] == ["Don't Stop", "iPhone Blues"]
