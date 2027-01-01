"""Persistent user settings stored under XDG_CONFIG_HOME."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from .filenames import DISC_TYPES, MUSIC_PATTERN, pattern_for_mode
from .rip_modes import RIP_MODES, default_rip_mode, normalize_rip_mode


def config_dir() -> Path:
    root = os.environ.get("XDG_CONFIG_HOME")
    if root:
        return Path(root) / "tagrip"
    return Path.home() / ".config" / "tagrip"


RECENT_LIMIT = 8


def default_music_dir() -> Path:
    xdg = os.environ.get("XDG_MUSIC_DIR")
    if xdg:
        return Path(xdg)
    return Path.home() / "Music"


def default_audiobook_dir() -> Path:
    return Path.home() / "Audiobooks"


def _clean_recent(paths: object) -> list[str]:
    recent: list[str] = []
    if not isinstance(paths, list):
        return recent
    for item in paths:
        text = str(item or "").strip()
        if text and text not in recent:
            recent.append(text)
        if len(recent) >= RECENT_LIMIT:
            break
    return recent


@dataclass
class Settings:
    output_dir: str = ""
    music_output_dir: str = ""
    audiobook_output_dir: str = ""
    recent_output_dirs: list[str] = field(default_factory=list)
    disc_type: str = "music"
    filename_pattern: str = MUSIC_PATTERN
    format: str = "flac"
    music_format: str = "flac"
    flac_compression: int = 5
    mp3_quality: int = 2
    vorbis_quality: int = 6
    opus_bitrate: int = 160
    music_opus_bitrate: int = 160
    device: str = ""
    vision_url: str = "http://ai.local:8080/v1"
    vision_model: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    contact_email: str = "tagrip@localhost"
    auto_lookup: bool = False
    eject_after_rip: bool = False
    overwrite: bool = False
    rip_mode: str = "secure"
    window_width: int = 1120
    window_height: int = 760

    def resolved_output_dir(self) -> Path:
        typed = self.audiobook_output_dir if self.disc_type == "audiobook" else self.music_output_dir
        if typed:
            return Path(typed).expanduser()
        if self.output_dir:
            return Path(self.output_dir).expanduser()
        if self.disc_type == "audiobook":
            return default_audiobook_dir()
        return default_music_dir()

    def remember_destination(self, path: str) -> None:
        resolved = str(Path(path).expanduser())
        recent = [resolved]
        for item in self.recent_output_dirs:
            if item and item != resolved:
                recent.append(item)
        self.recent_output_dirs = recent[:RECENT_LIMIT]

    def set_output_dir(self, path: str, disc_type: str | None = None) -> Path:
        resolved = str(Path(path).expanduser())
        kind = disc_type or self.disc_type
        if kind == "audiobook":
            self.audiobook_output_dir = resolved
        else:
            self.music_output_dir = resolved
        self.output_dir = resolved
        self.remember_destination(resolved)
        return Path(resolved)

    def effective_pattern(self) -> str:
        return pattern_for_mode(self.disc_type, self.filename_pattern)

    def effective_rip_mode(self) -> str:
        return normalize_rip_mode(self.rip_mode)

    def remember_music_format(self) -> None:
        """Keep the music/custom format so leaving Audiobook mode can restore it."""
        if self.disc_type == "audiobook":
            return
        self.music_format = self.format or "flac"
        self.music_opus_bitrate = int(self.opus_bitrate or 160)

    def restore_music_format(self) -> None:
        self.format = self.music_format or "flac"
        self.opus_bitrate = int(self.music_opus_bitrate or 160)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Settings":
        known = {f.name for f in fields(cls)}
        filtered = {k: v for k, v in data.items() if k in known}
        if "recent_output_dirs" in filtered:
            filtered["recent_output_dirs"] = _clean_recent(filtered.get("recent_output_dirs"))
        settings = cls(**filtered)
        if not settings.output_dir:
            settings.output_dir = str(default_music_dir())
        if not settings.music_output_dir:
            settings.music_output_dir = settings.output_dir or str(default_music_dir())
        if not settings.audiobook_output_dir:
            settings.audiobook_output_dir = str(default_audiobook_dir())
        if settings.disc_type not in DISC_TYPES:
            settings.disc_type = "music"
        # Older settings files only stored a pattern. Keep a non-default pattern as Custom.
        if "disc_type" not in data and settings.filename_pattern not in {"", MUSIC_PATTERN}:
            settings.disc_type = "custom"
        if "rip_mode" not in data or settings.rip_mode not in RIP_MODES:
            settings.rip_mode = default_rip_mode(settings.disc_type)
        else:
            settings.rip_mode = normalize_rip_mode(settings.rip_mode)
        if "music_format" not in data:
            settings.music_format = settings.format if settings.disc_type != "audiobook" else "flac"
        if "music_opus_bitrate" not in data:
            settings.music_opus_bitrate = (
                settings.opus_bitrate if settings.disc_type != "audiobook" else 160
            )
        return settings


def settings_path() -> Path:
    return config_dir() / "settings.json"


def load_settings(path: Path | None = None) -> Settings:
    target = path or settings_path()
    if not target.exists():
        return Settings.from_dict({})
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return Settings.from_dict({})
    if not isinstance(data, dict):
        return Settings.from_dict({})
    return Settings.from_dict(data)


def save_settings(settings: Settings, path: Path | None = None) -> None:
    target = path or settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.touch(mode=0o600, exist_ok=True)
    target.chmod(0o600)  # the file can hold an API key
    target.write_text(json.dumps(settings.to_dict(), indent=2) + "\n", encoding="utf-8")
