"""Encode WAV files to FLAC, MP3, Ogg Vorbis, or Opus."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .settings import Settings


class EncodeError(Exception):
    pass


def available_formats() -> list[str]:
    formats = []
    if shutil.which("flac") or shutil.which("ffmpeg"):
        formats.append("flac")
    if shutil.which("lame") or shutil.which("ffmpeg"):
        formats.append("mp3")
    if shutil.which("oggenc") or shutil.which("ffmpeg"):
        formats.append("ogg")
    if shutil.which("opusenc") or shutil.which("ffmpeg"):
        formats.append("opus")
    return formats or ["flac"]


def encode_wav(wav_path: Path, dest: Path, fmt: str, settings: Settings | None = None) -> None:
    settings = settings or Settings()
    dest.parent.mkdir(parents=True, exist_ok=True)
    fmt = fmt.lower()
    if fmt == "flac":
        _encode_flac(wav_path, dest, settings.flac_compression)
    elif fmt == "mp3":
        _encode_mp3(wav_path, dest, settings.mp3_quality)
    elif fmt in {"ogg", "vorbis"}:
        _encode_ogg(wav_path, dest, settings.vorbis_quality)
    elif fmt == "opus":
        _encode_opus(wav_path, dest, settings.opus_bitrate)
    else:
        raise EncodeError(f"Unknown format: {fmt}")
    if not dest.exists():
        raise EncodeError(f"Encoder did not produce {dest}")


def _run(cmd: list[str]) -> None:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise EncodeError(detail or f"Command failed: {' '.join(cmd)}")


def _encode_flac(wav_path: Path, dest: Path, compression: int) -> None:
    if shutil.which("flac"):
        _run(["flac", "-s", "-f", f"-{int(compression)}", "-o", str(dest), str(wav_path)])
        return
    _ffmpeg(wav_path, dest, ["-c:a", "flac", "-compression_level", str(int(compression))])


def _encode_mp3(wav_path: Path, dest: Path, quality: int) -> None:
    if shutil.which("lame"):
        _run(["lame", "--quiet", "-V", str(int(quality)), str(wav_path), str(dest)])
        return
    _ffmpeg(wav_path, dest, ["-c:a", "libmp3lame", "-q:a", str(int(quality))])


def _encode_ogg(wav_path: Path, dest: Path, quality: int) -> None:
    if shutil.which("oggenc"):
        _run(["oggenc", "-Q", "-q", str(int(quality)), "-o", str(dest), str(wav_path)])
        return
    _ffmpeg(wav_path, dest, ["-c:a", "libvorbis", "-q:a", str(int(quality))])


def _encode_opus(wav_path: Path, dest: Path, bitrate: int) -> None:
    if shutil.which("opusenc"):
        _run(["opusenc", "--quiet", "--bitrate", str(int(bitrate)), str(wav_path), str(dest)])
        return
    _ffmpeg(wav_path, dest, ["-c:a", "libopus", "-b:a", f"{int(bitrate)}k"])


def _ffmpeg(wav_path: Path, dest: Path, codec_args: list[str]) -> None:
    if not shutil.which("ffmpeg"):
        raise EncodeError("No encoder found. Install flac, lame, vorbis-tools, opus-tools, or ffmpeg.")
    _run(["ffmpeg", "-y", "-i", str(wav_path), *codec_args, str(dest)])
