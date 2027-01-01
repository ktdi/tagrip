"""CD drive access: TOC reading, device discovery, and ripping.

The drive layer is mockable so the GUI and tests can run without hardware.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path
from typing import Callable, Optional, Protocol

from .discid import freedb_disc_id, musicbrainz_disc_id, toc_query_string
from .models import DiscTOC
from .rip_modes import cdparanoia_command, format_rip_speed, reading_progress_message

ProgressCallback = Callable[[float, str], None]
StatusCallback = Callable[[str], None]

READ_ATTEMPT_TIMEOUT = 30.0
READ_TOTAL_TIMEOUT = 90.0
CDTEXT_TIMEOUT = 6.0
RETRY_ATTEMPTS = 12
RETRY_DELAY = 1.0
NOT_READY_MARKERS = (
    "not ready",
    "no medium",
    "medium not present",
    "no disc",
    "tray",
    "cannot open",
    "could not open",
    "unable to open",
    "no such file",
    "no cd",
    "ENOMEDIUM",
    "drive not ready",
)


class DriveError(Exception):
    """Raised when a CD drive cannot be read or ripped."""


class DriveNotReady(DriveError):
    """Raised when the drive is present but the disc is not ready yet."""


class DiscDrive(Protocol):
    def list_devices(self) -> list[str]:
        ...

    def read_toc(
        self,
        device: str | None = None,
        cancel: Optional[threading.Event] = None,
        on_status: Optional[StatusCallback] = None,
        timeout: Optional[float] = None,
    ) -> DiscTOC:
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


def looks_not_ready(message: str) -> bool:
    text = (message or "").lower()
    return any(marker.lower() in text for marker in NOT_READY_MARKERS)


def check_cancel(cancel: Optional[threading.Event]) -> None:
    if cancel and cancel.is_set():
        raise DriveError("Load cancelled.")


def wait_or_cancel(seconds: float, cancel: Optional[threading.Event]) -> None:
    deadline = time.monotonic() + max(0.0, seconds)
    while time.monotonic() < deadline:
        check_cancel(cancel)
        remaining = deadline - time.monotonic()
        threading.Event().wait(min(0.1, max(0.0, remaining)))
    check_cancel(cancel)


def package_parent() -> Path:
    return Path(__file__).resolve().parent.parent


def child_env() -> dict[str, str]:
    env = os.environ.copy()
    parent = str(package_parent())
    current = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = parent if not current else parent + os.pathsep + current
    return env


def run_cancellable(
    cmd: list[str],
    *,
    timeout: float,
    cancel: Optional[threading.Event] = None,
    env: Optional[dict[str, str]] = None,
) -> tuple[int, str, str]:
    """Run a command, killing it on timeout or cancel so the drive is released."""
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
    except OSError as exc:
        raise DriveError(str(exc)) from exc
    deadline = time.monotonic() + max(0.2, timeout)
    try:
        while True:
            check_cancel(cancel)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _stop_process(proc)
                raise DriveNotReady("Drive not ready, try again")
            try:
                stdout, stderr = proc.communicate(timeout=min(0.2, remaining))
                return proc.returncode or 0, stdout or "", stderr or ""
            except subprocess.TimeoutExpired:
                continue
    except DriveError:
        _stop_process(proc)
        raise
    finally:
        if proc.poll() is None:
            _stop_process(proc)


def _stop_process(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass


def read_toc_resilient(
    drive: DiscDrive,
    device: str | None = None,
    cancel: Optional[threading.Event] = None,
    on_status: Optional[StatusCallback] = None,
    attempts: int = RETRY_ATTEMPTS,
    delay: float = RETRY_DELAY,
    total_timeout: float = READ_TOTAL_TIMEOUT,
) -> DiscTOC:
    """Read a TOC, retrying while the drive spins up.

    Each attempt may wait up to READ_ATTEMPT_TIMEOUT seconds, but the whole
    load stops after total_timeout so a stuck drive cannot retry for many minutes.
    """
    last_error = "Drive not ready, try again"
    deadline = time.monotonic() + max(0.2, float(total_timeout))
    for attempt in range(max(1, attempts)):
        check_cancel(cancel)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise DriveError(
                f"Could not read the disc within {int(total_timeout)} seconds. Try again."
            )
        if on_status:
            on_status("Reading disc…" if attempt == 0 else "Drive not ready, waiting…")
        try:
            return drive.read_toc(
                device,
                cancel=cancel,
                on_status=on_status,
                timeout=min(READ_ATTEMPT_TIMEOUT, remaining),
            )
        except DriveNotReady as exc:
            last_error = str(exc) or last_error
            if attempt + 1 >= attempts or time.monotonic() >= deadline:
                break
            wait_or_cancel(min(delay, max(0.0, deadline - time.monotonic())), cancel)
    if time.monotonic() >= deadline:
        raise DriveError(
            f"Could not read the disc within {int(total_timeout)} seconds. Try again."
        )
    raise DriveError(last_error or "Drive not ready, try again")


class RealDrive:
    """Read and rip a physical audio CD using libdiscid and cdparanoia."""

    def __init__(self) -> None:
        self._active_proc: subprocess.Popen | None = None

    def list_devices(self) -> list[str]:
        return discover_devices()

    def interrupt(self) -> None:
        """Stop the running child so Cancel does not wait for its next output."""
        proc = self._active_proc
        if proc is not None and proc.poll() is None:
            proc.terminate()

    def release(self) -> None:
        """Drop any leftover child process that still holds the drive."""
        proc = self._active_proc
        self._active_proc = None
        if proc is not None:
            _stop_process(proc)

    def read_toc(
        self,
        device: str | None = None,
        cancel: Optional[threading.Event] = None,
        on_status: Optional[StatusCallback] = None,
        timeout: Optional[float] = None,
    ) -> DiscTOC:
        self.release()
        device = device or (self.list_devices()[0] if self.list_devices() else "/dev/cdrom")
        if not Path(device).exists():
            raise DriveError(f"No CD drive found at {device}.")
        check_cancel(cancel)
        if on_status:
            on_status("Reading disc…")
        budget = READ_ATTEMPT_TIMEOUT if timeout is None else max(0.2, float(timeout))
        deadline = time.monotonic() + budget
        toc, error = self._toc_from_libdiscid(device, cancel, timeout=budget)
        if toc is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise DriveNotReady("Drive not ready, try again")
            toc = self._toc_from_cdinfo(device, cancel, timeout=remaining)
        if toc is None:
            message = error or f"Could not read an audio CD in {device}."
            if looks_not_ready(message) or not error:
                raise DriveNotReady("Drive not ready, try again")
            raise DriveError(
                f"Could not read an audio CD in {device}. Insert a disc and try again."
            )
        remaining = max(0.2, deadline - time.monotonic())
        attach_cdtext(toc, read_cdtext(device, timeout=min(CDTEXT_TIMEOUT, remaining), cancel=cancel))
        return toc

    def _toc_from_libdiscid(
        self,
        device: str,
        cancel: Optional[threading.Event],
        timeout: float = READ_ATTEMPT_TIMEOUT,
    ) -> tuple[DiscTOC | None, str]:
        try:
            code, stdout, stderr = run_cancellable(
                [sys.executable, "-m", "tagrip.toc_reader", device],
                timeout=timeout,
                cancel=cancel,
                env=child_env(),
            )
        except DriveNotReady:
            raise
        except DriveError as exc:
            return None, str(exc)
        payload = _parse_json_payload(stdout) or _parse_json_payload(stderr)
        if not payload:
            message = (stderr or stdout or f"libdiscid exited with {code}").strip()
            return None, message
        if not payload.get("ok"):
            return None, str(payload.get("error") or "Could not read the disc.")
        try:
            toc = DiscTOC(
                device=device,
                first_track=int(payload["first_track"]),
                last_track=int(payload["last_track"]),
                leadout=int(payload["leadout"]),
                offsets=[int(value) for value in payload["offsets"]],
                lengths=[int(value) for value in payload["lengths"]],
                disc_id=str(payload["disc_id"]),
                freedb_id=str(payload["freedb_id"]),
                toc_string=str(payload["toc_string"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            return None, str(exc)
        return toc, ""

    def _toc_from_cdinfo(
        self,
        device: str,
        cancel: Optional[threading.Event] = None,
        timeout: float = READ_ATTEMPT_TIMEOUT,
    ) -> DiscTOC | None:
        if not shutil.which("cd-info"):
            return None
        try:
            _code, stdout, stderr = run_cancellable(
                ["cd-info", "--no-header", "-q", "-C", device],
                timeout=timeout,
                cancel=cancel,
            )
        except DriveNotReady:
            raise
        except DriveError:
            return None
        toc = parse_cdinfo_toc(stdout, device=device)
        if toc:
            attach_cdtext(toc, stdout)
            return toc
        message = (stderr or stdout).strip()
        if looks_not_ready(message):
            raise DriveNotReady("Drive not ready, try again")
        return None

    def rip_track(
        self,
        device: str,
        track_number: int,
        dest_wav: Path,
        progress: Optional[ProgressCallback] = None,
        cancel: Optional[threading.Event] = None,
        mode: str = "secure",
        duration_seconds: float = 0.0,
    ) -> bool:
        if not shutil.which("cdparanoia"):
            raise DriveError("cdparanoia is not installed. Install the cdparanoia package.")
        dest_wav.parent.mkdir(parents=True, exist_ok=True)
        self.release()
        cmd = cdparanoia_command(device, track_number, dest_wav, mode)
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        self._active_proc = proc
        # `cdparanoia -e` reports positions in 16-bit words, 1176 per sector.
        event_re = re.compile(r"\[([a-z ]+)\] @ (\d+)")
        start_sector = None
        frac = 0.0
        damaged = False
        reported_at = 0.0
        reported_damage = False
        length_sectors = max(1, int(round(duration_seconds * 75))) if duration_seconds else 0
        started = time.monotonic()
        assert proc.stderr is not None
        try:
            for line in proc.stderr:
                if cancel and cancel.is_set():
                    _stop_process(proc)
                    raise DriveError("Rip cancelled.")
                if "scsi_read error" in line:
                    damaged = True
                match = event_re.search(line)
                if not match:
                    continue
                kind, sector = match.group(1), int(match.group(2)) // 1176
                if kind in ("skip", "transport error"):
                    damaged = True
                if kind == "wrote":
                    if start_sector is None:
                        start_sector = sector
                    if length_sectors:
                        frac = min(0.99, (sector - start_sector) / length_sectors)
                # Damaged spots print thousands of lines a second; redrawing
                # the window for each one freezes it.
                now = time.monotonic()
                if progress and (now - reported_at >= 0.25 or damaged != reported_damage):
                    reported_at, reported_damage = now, damaged
                    elapsed = max(0.001, time.monotonic() - started)
                    speed = format_rip_speed(frac * duration_seconds, elapsed)
                    message = reading_progress_message(track_number, speed)
                    if damaged:
                        message += " (read errors)"
                    progress(frac, message)
            code = proc.wait()
        finally:
            _stop_process(proc)
            if self._active_proc is proc:
                self._active_proc = None
        if cancel and cancel.is_set():
            dest_wav.unlink(missing_ok=True)
            raise DriveError("Rip cancelled.")
        if code != 0 or not dest_wav.exists():
            raise DriveError(f"cdparanoia failed while ripping track {track_number}.")
        if progress:
            elapsed = max(0.001, time.monotonic() - started)
            speed = format_rip_speed(duration_seconds, elapsed)
            progress(1.0, reading_progress_message(track_number, speed).replace("Reading", "Read", 1))
        return damaged

    def eject(self, device: str) -> None:
        self.release()
        tool = shutil.which("eject")
        if not tool:
            return
        subprocess.run([tool, device], check=False, capture_output=True, timeout=15)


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


def _parse_json_payload(text: str) -> dict | None:
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            data = json.loads(raw[start : end + 1])
        except json.JSONDecodeError:
            return None
    return data if isinstance(data, dict) else None


def read_cdtext(
    device: str,
    timeout: float = 5.0,
    cancel: Optional[threading.Event] = None,
) -> str:
    """Read CD-Text with cd-info. Returns empty text when none is present."""
    if not shutil.which("cd-info"):
        return ""
    try:
        _code, stdout, _stderr = run_cancellable(
            ["cd-info", "--no-header", "-q", "-C", device],
            timeout=timeout,
            cancel=cancel,
        )
    except DriveError:
        return ""
    return stdout or ""


class MockDrive:
    """Fake drive used by --fake-disc and automated tests."""

    def __init__(
        self,
        toc: DiscTOC,
        *,
        rip_seconds: float = 0.25,
        read_delay: float = 0.0,
        not_ready_attempts: int = 0,
    ):
        self.toc = toc
        self.rip_seconds = rip_seconds
        self.read_delay = read_delay
        self.not_ready_attempts = not_ready_attempts
        self.ejected = False
        self.ripped: list[int] = []
        self.read_calls = 0
        self.last_read_thread: threading.Thread | None = None
        self.released = False

    def list_devices(self) -> list[str]:
        return [self.toc.device or "fake://disc"]

    def release(self) -> None:
        self.released = True

    def read_toc(
        self,
        device: str | None = None,
        cancel: Optional[threading.Event] = None,
        on_status: Optional[StatusCallback] = None,
        timeout: Optional[float] = None,
    ) -> DiscTOC:
        self.last_read_thread = threading.current_thread()
        self.read_calls += 1
        if on_status:
            on_status("Reading disc…")
        delay = max(0.0, self.read_delay)
        if timeout is not None:
            delay = min(delay, max(0.0, float(timeout)))
        deadline = time.monotonic() + delay
        while time.monotonic() < deadline:
            check_cancel(cancel)
            threading.Event().wait(0.05)
        check_cancel(cancel)
        if timeout is not None and self.read_delay > float(timeout):
            raise DriveNotReady("Drive not ready, try again")
        if self.read_calls <= self.not_ready_attempts:
            raise DriveNotReady("Drive not ready, try again")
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
        self.release()
        self.ejected = True


def get_drive(fake: bool = False, toc: DiscTOC | None = None) -> DiscDrive:
    if fake:
        if toc is None:
            from .fake_disc import fake_toc

            toc = fake_toc()
        return MockDrive(toc)
    return RealDrive()


def resolve_device(settings_device: str = "") -> tuple[str, str]:
    """Return the drive path and a warning when a saved path is missing."""
    wanted = settings_device or os.environ.get("TAGRIP_DEVICE")
    if wanted and Path(wanted).exists():
        return wanted, ""
    devices = discover_devices()
    chosen = devices[0] if devices else "/dev/cdrom"
    if wanted:
        return chosen, f"Saved CD device {wanted} is missing. Using {chosen}."
    return chosen, ""


def default_device(settings_device: str = "") -> str:
    device, _warning = resolve_device(settings_device)
    return device
