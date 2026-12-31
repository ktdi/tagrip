"""CD drive access: TOC reading, device discovery, and ripping.

The drive layer is mockable so the GUI and tests can run without hardware.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
import wave
from pathlib import Path
from typing import Callable, Optional, Protocol

from .discid import freedb_disc_id, musicbrainz_disc_id, toc_query_string
from .models import DiscTOC
from .rip_modes import cdparanoia_command, format_rip_speed, reading_progress_message

ProgressCallback = Callable[[float, str], None]


class DriveError(Exception):
    """Raised when a CD drive cannot be read or ripped."""


class DiscDrive(Protocol):
    def list_devices(self) -> list[str]:
        ...

    def read_toc(self, device: str | None = None) -> DiscTOC:
        ...

    def rip_track(
        self,
        device: str,
        track_number: int,
        dest_wav: Path,
        progress: Optional[ProgressCallback] = None,
        cancel: Optional[threading.Event] = None,
        mode: str = "secure",
        duration_seconds: float = 0.0,
    ) -> None:
        ...

    def eject(self, device: str) -> None:
        ...


def toc_from_offsets(
    offsets: list[int],
    leadout: int,
    *,
    device: str = "",
    first_track: int = 1,
    lengths: list[int] | None = None,
) -> DiscTOC:
    if not offsets:
        raise DriveError("The disc table of contents is empty.")
    last_track = first_track + len(offsets) - 1
    if lengths is None:
        lengths = []
        for index, offset in enumerate(offsets):
            end = offsets[index + 1] if index + 1 < len(offsets) else leadout
            lengths.append(max(0, end - offset))
    try:
        import libdiscid

        disc = libdiscid.put(first_track, last_track, leadout, offsets)
        disc_id = disc.id
        freedb_id = disc.freedb_id
        toc_string = disc.toc
        lengths = list(disc.track_lengths)
    except Exception:
        disc_id = musicbrainz_disc_id(first_track, last_track, leadout, offsets)
        freedb_id = freedb_disc_id(offsets, leadout)
        toc_string = toc_query_string(first_track, last_track, leadout, offsets)
    return DiscTOC(
        device=device,
        first_track=first_track,
        last_track=last_track,
        leadout=leadout,
        offsets=list(offsets),
        lengths=list(lengths),
        disc_id=disc_id,
        freedb_id=freedb_id,
        toc_string=toc_string,
    )


def discover_devices() -> list[str]:
    found: list[str] = []
    for pattern in ("/dev/sr*", "/dev/cdrom", "/dev/dvd", "/dev/scd*"):
        for path in sorted(Path("/").glob(pattern.lstrip("/"))):
            resolved = str(path)
            if resolved not in found and path.exists():
                found.append(resolved)
    # Prefer the canonical cdrom symlink first when present.
    if "/dev/cdrom" in found:
        found.remove("/dev/cdrom")
        found.insert(0, "/dev/cdrom")
    return found


def write_silence_wav(path: Path, seconds: float, rate: int = 44100) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = max(1, int(seconds * rate))
    with wave.open(str(path), "w") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(b"\x00\x00\x00\x00" * frames)


class RealDrive:
    """Read and rip a physical audio CD using libdiscid and cdparanoia."""

    def list_devices(self) -> list[str]:
        return discover_devices()

    def read_toc(self, device: str | None = None) -> DiscTOC:
        device = device or (self.list_devices()[0] if self.list_devices() else "/dev/cdrom")
        if not Path(device).exists():
            raise DriveError(f"No CD drive found at {device}.")
        try:
            import libdiscid

            disc = libdiscid.read(device)
        except Exception as exc:
            toc = self._toc_from_cdinfo(device)
            if toc:
                return toc
            raise DriveError(
                f"Could not read an audio CD in {device}. Insert a disc and try again."
            ) from exc
        offsets = list(disc.track_offsets)
        toc = DiscTOC(
            device=device,
            first_track=disc.first_track,
            last_track=disc.last_track,
            leadout=disc.sectors,
            offsets=offsets,
            lengths=list(disc.track_lengths),
            disc_id=disc.id,
            freedb_id=disc.freedb_id,
            toc_string=disc.toc,
        )
        attach_cdtext(toc, read_cdtext(device))
        return toc

    def _toc_from_cdinfo(self, device: str) -> DiscTOC | None:
        if not shutil.which("cd-info"):
            return None
        try:
            result = subprocess.run(
                ["cd-info", "--no-header", "-q", "-C", device],
                capture_output=True,
                text=True,
                timeout=20,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        toc = parse_cdinfo_toc(result.stdout, device=device)
        if toc:
            attach_cdtext(toc, result.stdout)
        return toc

    def rip_track(
        self,
        device: str,
        track_number: int,
        dest_wav: Path,
        progress: Optional[ProgressCallback] = None,
        cancel: Optional[threading.Event] = None,
        mode: str = "secure",
        duration_seconds: float = 0.0,
    ) -> None:
        if not shutil.which("cdparanoia"):
            raise DriveError("cdparanoia is not installed. Install the cdparanoia package.")
        dest_wav.parent.mkdir(parents=True, exist_ok=True)
        cmd = cdparanoia_command(device, track_number, dest_wav, mode)
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        sector_re = re.compile(r"@\s*(\d+)")
        start_sector = None
        last_sector = None
        length_sectors = max(1, int(round(duration_seconds * 75))) if duration_seconds else 0
        started = time.monotonic()
        assert proc.stderr is not None
        try:
            for line in proc.stderr:
                if cancel and cancel.is_set():
                    proc.terminate()
                    raise DriveError("Rip cancelled.")
                match = sector_re.search(line)
                if match:
                    sector = int(match.group(1))
                    if start_sector is None:
                        start_sector = sector
                    last_sector = sector
                    if progress and start_sector is not None and last_sector is not None:
                        span = max(1, last_sector - start_sector)
                        if length_sectors:
                            frac = min(0.99, span / length_sectors)
                        else:
                            # cdparanoia does not always report the end sector up front;
                            # keep the UI moving with a bounded estimate.
                            frac = min(0.95, span / (span + 2000))
                        elapsed = max(0.001, time.monotonic() - started)
                        audio_seconds = frac * duration_seconds if duration_seconds else span / 75
                        speed = format_rip_speed(audio_seconds, elapsed)
                        progress(frac, reading_progress_message(track_number, speed))
            code = proc.wait()
        finally:
            if proc.poll() is None:
                proc.kill()
        if cancel and cancel.is_set():
            dest_wav.unlink(missing_ok=True)
            raise DriveError("Rip cancelled.")
        if code != 0 or not dest_wav.exists():
            raise DriveError(f"cdparanoia failed while ripping track {track_number}.")
        if progress:
            elapsed = max(0.001, time.monotonic() - started)
            audio_seconds = duration_seconds or ((last_sector or 0) - (start_sector or 0)) / 75
            speed = format_rip_speed(audio_seconds, elapsed)
            progress(1.0, reading_progress_message(track_number, speed).replace("Reading", "Read", 1))

    def eject(self, device: str) -> None:
        tool = shutil.which("eject")
        if not tool:
            return
        subprocess.run([tool, device], check=False, capture_output=True)


CDINFO_TRACK_RE = re.compile(
    r"^\s*(\d+|170):\s+\d+:\d+:\d+\s+(\d+)\s+(\w+)",
    re.MULTILINE,
)


def parse_cdinfo_toc(text: str, device: str = "") -> DiscTOC | None:
    """Parse `cd-info` track output into a DiscTOC.

    cd-info reports LSN values that start at 0 for track 1. MusicBrainz offsets
    include the 150-sector lead-in, so 150 is added.
    """
    audio: list[tuple[int, int]] = []
    leadout_lsn = None
    for match in CDINFO_TRACK_RE.finditer(text):
        number, lsn, kind = match.group(1), int(match.group(2)), match.group(3).lower()
        if number == "170" or kind == "leadout":
            leadout_lsn = lsn
            continue
        if kind.startswith("audio"):
            audio.append((int(number), lsn + 150))
    if not audio or leadout_lsn is None:
        return None
    audio.sort()
    first = audio[0][0]
    offsets = [offset for _, offset in audio]
    toc = toc_from_offsets(offsets, leadout_lsn + 150, device=device, first_track=first)
    attach_cdtext(toc, text)
    return toc


CDTEXT_HEADER_RE = re.compile(
    r"CD-Text(?:\s+for)?\s+(Disc|Track\s+(\d+))\s*:?",
    re.IGNORECASE,
)
CDTEXT_FIELD_RE = re.compile(r"^\s*(TITLE|PERFORMER)\s*:\s*(.*)$", re.IGNORECASE)


def parse_cdtext(text: str) -> dict[str, object]:
    """Parse CD-Text blocks from cd-info output."""
    album = ""
    artist = ""
    titles: dict[int, str] = {}
    artists: dict[int, str] = {}
    current: str | int | None = None
    for raw in text.splitlines():
        header = CDTEXT_HEADER_RE.search(raw)
        if header:
            current = "disc" if header.group(1).lower().startswith("disc") else int(header.group(2))
            continue
        field = CDTEXT_FIELD_RE.match(raw)
        if not field or current is None:
            continue
        key, value = field.group(1).upper(), field.group(2).strip()
        if not value:
            continue
        if current == "disc":
            if key == "TITLE":
                album = value
            elif key == "PERFORMER":
                artist = value
        elif key == "TITLE":
            titles[int(current)] = value
        elif key == "PERFORMER":
            artists[int(current)] = value
    return {"album": album, "artist": artist, "titles": titles, "artists": artists}


def attach_cdtext(toc: DiscTOC, text: str) -> DiscTOC:
    info = parse_cdtext(text or "")
    toc.cdtext_album = str(info["album"] or "")
    toc.cdtext_artist = str(info["artist"] or "")
    titles = info["titles"] if isinstance(info["titles"], dict) else {}
    artists = info["artists"] if isinstance(info["artists"], dict) else {}
    toc.cdtext_titles = []
    toc.cdtext_artists = []
    for index in range(toc.track_count):
        number = toc.first_track + index
        toc.cdtext_titles.append(str(titles.get(number, "") or ""))
        toc.cdtext_artists.append(str(artists.get(number, "") or ""))
    return toc


def read_cdtext(device: str, timeout: float = 5.0) -> str:
    """Read CD-Text with cd-info. Returns empty text when none is present."""
    if not shutil.which("cd-info"):
        return ""
    try:
        result = subprocess.run(
            ["cd-info", "--no-header", "-q", "-C", device],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout or ""


class MockDrive:
    """Fake drive used by --fake-disc and automated tests."""

    def __init__(self, toc: DiscTOC, *, rip_seconds: float = 0.25):
        self.toc = toc
        self.rip_seconds = rip_seconds
        self.ejected = False
        self.ripped: list[int] = []

    def list_devices(self) -> list[str]:
        return [self.toc.device or "fake://disc"]

    def read_toc(self, device: str | None = None) -> DiscTOC:
        return self.toc

    def rip_track(
        self,
        device: str,
        track_number: int,
        dest_wav: Path,
        progress: Optional[ProgressCallback] = None,
        cancel: Optional[threading.Event] = None,
        mode: str = "secure",
        duration_seconds: float = 0.0,
    ) -> None:
        steps = 8
        started = time.monotonic()
        for step in range(steps):
            if cancel and cancel.is_set():
                dest_wav.unlink(missing_ok=True)
                raise DriveError("Rip cancelled.")
            if progress:
                frac = (step + 1) / steps
                elapsed = max(0.001, time.monotonic() - started)
                audio_seconds = (duration_seconds or self.rip_seconds) * frac
                speed = format_rip_speed(audio_seconds, elapsed)
                progress(frac, reading_progress_message(track_number, speed))
            threading.Event().wait(self.rip_seconds / steps)
        write_silence_wav(dest_wav, max(0.2, min(self.rip_seconds, 1.0)))
        self.ripped.append(track_number)
        if progress:
            elapsed = max(0.001, time.monotonic() - started)
            speed = format_rip_speed(duration_seconds or self.rip_seconds, elapsed)
            progress(1.0, reading_progress_message(track_number, speed).replace("Reading", "Read", 1))

    def eject(self, device: str) -> None:
        self.ejected = True


def get_drive(fake: bool = False, toc: DiscTOC | None = None) -> DiscDrive:
    if fake:
        if toc is None:
            from .fake_disc import fake_toc

            toc = fake_toc()
        return MockDrive(toc)
    return RealDrive()


def default_device(settings_device: str = "") -> str:
    if settings_device:
        return settings_device
    env = os.environ.get("TAGRIP_DEVICE")
    if env:
        return env
    devices = discover_devices()
    return devices[0] if devices else "/dev/cdrom"
