import json
from pathlib import Path

from tagrip.filenames import AUDIOBOOK_PATTERN, MUSIC_PATTERN
from tagrip.settings import Settings, default_audiobook_dir, load_settings, save_settings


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
    assert loaded.disc_type == "music"
    assert loaded.auto_lookup is False
    assert loaded.rip_mode == "secure"
    assert "{albumartist}" in loaded.filename_pattern
    assert loaded.resolved_output_dir().name == "Music"


def test_auto_lookup_roundtrip(tmp_path: Path):
    path = tmp_path / "settings.json"
    settings = Settings(output_dir=str(tmp_path / "Music"), auto_lookup=True)
    save_settings(settings, path)
    loaded = load_settings(path)
    assert loaded.auto_lookup is True


def test_disc_type_roundtrip(tmp_path: Path):
    path = tmp_path / "settings.json"
    settings = Settings(output_dir=str(tmp_path / "Music"), disc_type="audiobook")
    save_settings(settings, path)
    loaded = load_settings(path)
    assert loaded.disc_type == "audiobook"
    assert loaded.effective_pattern() == AUDIOBOOK_PATTERN


def test_legacy_custom_pattern_becomes_custom_mode(tmp_path: Path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"output_dir": str(tmp_path / "Music"), "filename_pattern": "{artist}/{title}"}),
        encoding="utf-8",
    )
    loaded = load_settings(path)
    assert loaded.disc_type == "custom"
    assert loaded.effective_pattern() == "{artist}/{title}"


def test_rip_mode_roundtrip(tmp_path: Path):
    path = tmp_path / "settings.json"
    settings = Settings(output_dir=str(tmp_path / "Music"), disc_type="audiobook", rip_mode="secure")
    save_settings(settings, path)
    loaded = load_settings(path)
    assert loaded.rip_mode == "secure"


def test_legacy_audiobook_settings_default_to_fast(tmp_path: Path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"output_dir": str(tmp_path / "Music"), "disc_type": "audiobook"}),
        encoding="utf-8",
    )
    loaded = load_settings(path)
    assert loaded.rip_mode == "fast"


def test_destination_is_remembered_per_disc_type(tmp_path: Path):
    path = tmp_path / "settings.json"
    settings = Settings.from_dict({"output_dir": str(tmp_path / "Music")})
    settings.set_output_dir(str(tmp_path / "Music"), "music")
    settings.set_output_dir(str(tmp_path / "Audiobooks"), "audiobook")
    settings.disc_type = "music"
    assert settings.resolved_output_dir() == tmp_path / "Music"
    settings.disc_type = "audiobook"
    assert settings.resolved_output_dir() == tmp_path / "Audiobooks"
    save_settings(settings, path)
    loaded = load_settings(path)
    loaded.disc_type = "audiobook"
    assert loaded.resolved_output_dir() == tmp_path / "Audiobooks"
    loaded.disc_type = "music"
    assert loaded.resolved_output_dir() == tmp_path / "Music"
    assert loaded.recent_output_dirs[0] == str(tmp_path / "Audiobooks")


def test_missing_settings_default_audiobook_folder(tmp_path: Path):
    loaded = load_settings(tmp_path / "missing.json")
    loaded.disc_type = "audiobook"
    assert loaded.resolved_output_dir() == default_audiobook_dir()


def test_music_format_is_remembered_across_audiobook_mode(tmp_path: Path):
    settings = Settings(format="mp3", opus_bitrate=160, disc_type="music")
    settings.remember_music_format()
    settings.disc_type = "audiobook"
    settings.format = "opus"
    settings.opus_bitrate = 48
    settings.restore_music_format()
    assert settings.format == "mp3"
    assert settings.opus_bitrate == 160
    path = tmp_path / "settings.json"
    settings.disc_type = "audiobook"
    settings.format = "opus"
    settings.opus_bitrate = 48
    save_settings(settings, path)
    loaded = load_settings(path)
    assert loaded.music_format == "mp3"
    loaded.restore_music_format()
    assert loaded.format == "mp3"


def test_legacy_default_pattern_stays_music(tmp_path: Path):
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps({"output_dir": str(tmp_path / "Music"), "filename_pattern": MUSIC_PATTERN}),
        encoding="utf-8",
    )
    loaded = load_settings(path)
    assert loaded.disc_type == "music"
    assert loaded.effective_pattern() == MUSIC_PATTERN
