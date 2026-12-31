from pathlib import Path

from tagrip.settings import Settings, load_settings, save_settings


def test_settings_roundtrip(tmp_path: Path):
    path = tmp_path / "settings.json"
    settings = Settings(
        output_dir=str(tmp_path / "Music"),
        filename_pattern="{artist}/{title}",
        format="mp3",
        contact_email="me@example.com",
    )
    save_settings(settings, path)
    loaded = load_settings(path)
    assert loaded.format == "mp3"
    assert loaded.filename_pattern == "{artist}/{title}"
    assert loaded.contact_email == "me@example.com"


def test_load_missing_settings_returns_defaults(tmp_path: Path):
    loaded = load_settings(tmp_path / "missing.json")
    assert loaded.format == "flac"
    assert "{albumartist}" in loaded.filename_pattern
    assert loaded.resolved_output_dir().name == "Music"
