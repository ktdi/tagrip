"""Fast and Secure rip-mode helpers: command building and speed text."""

from __future__ import annotations

from pathlib import Path

RIP_MODES = ("fast", "balanced", "secure")
RIP_MODE_LABELS = {
    "fast": "Fast",
    "balanced": "Balanced",
    "secure": "Secure",
}


def normalize_rip_mode(mode: str | None) -> str:
    value = (mode or "").strip().lower()
    return value if value in RIP_MODES else "secure"


def default_rip_mode(disc_type: str | None) -> str:
    return "fast" if disc_type == "audiobook" else "secure"


def cdparanoia_command(
    device: str,
    track_number: int,
    dest_wav: Path | str,
    mode: str = "secure",
) -> list[str]:
    """Build the cdparanoia command for one track.

    Secure keeps full paranoia verification. Fast disables paranoia checks
    (`-Z`) so a clean disc can be read at drive speed. cdparanoia already
    requests maximum drive speed unless `-S` is given.
    """
    cmd = ["cdparanoia", "-d", device, "-e"]
    if normalize_rip_mode(mode) == "fast":
        cmd.append("-Z")
    elif normalize_rip_mode(mode) == "balanced":
        cmd.append("-Y")  # lighter checking than full paranoia
    cmd.extend([str(int(track_number)), str(dest_wav)])
    return cmd


def format_rip_speed(audio_seconds: float, elapsed_seconds: float) -> str:
    if audio_seconds <= 0 or elapsed_seconds <= 0:
        return ""
    speed = audio_seconds / elapsed_seconds
    if speed >= 100:
        return f"{speed:.0f}x"
    return f"{speed:.1f}x"


def reading_progress_message(track_number: int, speed_text: str = "") -> str:
    message = f"Reading track {track_number}"
    if speed_text:
        return f"{message}  {speed_text}"
    return message
