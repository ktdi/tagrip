"""Persistent user settings stored under XDG_CONFIG_HOME."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from .filenames import DISC_TYPES, MUSIC_PATTERN, pattern_for_mode
from .rip_modes import RIP_MODES, default_rip_mode, normalize_rip_mode


def config_dir() -> Path:
    root = os.environ.get("XDG_CONFIG_HOME")
    if root:
        return Path(root) / "tagrip"
    return Path.home() / ".config" / "tagrip"


def default_music_dir() -> Path:
    xdg = os.environ.get("XDG_MUSIC_DIR")
    if xdg:
        return Path(xdg)
    return Path.home() / "Music"


@dataclass
class Settings:
    output_dir: str = ""
    disc_type: str = "music"
    filename_pattern: str = MUSIC_PATTERN
    format: str = "flac"
    flac_compression: int = 5
    mp3_quality: int = 2
    vorbis_quality: int = 6
    opus_bitrate: int = 160
    device: str = ""
    contact_email: str = "tagrip@localhost"
    auto_lookup: bool = False
    eject_after_rip: bool = False
    overwrite: bool = False
    rip_mode: str = "secure"
    window_width: int = 1120
    window_height: int = 760

    def resolved_output_dir(self) -> Path:
        if self.output_dir:
            return Path(self.output_dir).expanduser()
        return default_music_dir()

    def effective_pattern(self) -> str:
        return pattern_for_mode(self.disc_type, self.filename_pattern)

    def effective_rip_mode(self) -> str:
        return normalize_rip_mode(self.rip_mode)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Settings":
        known = {f.name for f in fields(cls)}
        filtered = {k: v for k, v in data.items() if k in known}
        settings = cls(**filtered)
        if not settings.output_dir:
            settings.output_dir = str(default_music_dir())
        if settings.disc_type not in DISC_TYPES:
            settings.disc_type = "music"
        # Older settings files only stored a pattern. Keep a non-default pattern as Custom.
        if "disc_type" not in data and settings.filename_pattern not in {"", MUSIC_PATTERN}:
            settings.disc_type = "custom"
        if "rip_mode" not in data or settings.rip_mode not in RIP_MODES:
            settings.rip_mode = default_rip_mode(settings.disc_type)
        else:
            settings.rip_mode = normalize_rip_mode(settings.rip_mode)
        return settings


def settings_path() -> Path:
    return config_dir() / "settings.json"


def load_settings(path: Path | None = None) -> Settings:
    target = path or settings_path()
    if not target.exists():
        settings = Settings()
        settings.output_dir = str(default_music_dir())
        return settings
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        settings = Settings()
        settings.output_dir = str(default_music_dir())
        return settings
    if not isinstance(data, dict):
        settings = Settings()
        settings.output_dir = str(default_music_dir())
        return settings
    return Settings.from_dict(data)


def save_settings(settings: Settings, path: Path | None = None) -> None:
    target = path or settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(settings.to_dict(), indent=2) + "\n", encoding="utf-8")
