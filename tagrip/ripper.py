"""Rip selected tracks, encode them, and write the edited tags."""

from __future__ import annotations

import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .disc import DiscDrive, DriveError
from .encode import encode_wav
from .filenames import output_path
from .models import Album, Track
from .settings import Settings
from .tags import write_tags

ProgressCallback = Callable[[int, int, float, str], None]
# track_index (1-based among selected), total, fraction 0-1, message


@dataclass
class RipResult:
    written: list[Path]
    cancelled: bool = False
    error: str = ""


class RipJob:
    def __init__(
        self,
        drive: DiscDrive,
        album: Album,
        settings: Settings,
        device: str,
        fmt: str | None = None,
    ):
        self.drive = drive
        self.album = album
        self.settings = settings
        self.device = device
        self.fmt = (fmt or settings.format or "flac").lower()
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def run(self, progress: Optional[ProgressCallback] = None) -> RipResult:
        tracks = [t for t in self.album.tracks if t.selected]
        if not tracks:
            tracks = list(self.album.tracks)
        written: list[Path] = []
        total = len(tracks)
        base = self.settings.resolved_output_dir()
        base.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory(prefix="tagrip-") as tmp:
                tmp_dir = Path(tmp)
                for index, track in enumerate(tracks, start=1):
                    if self.cancel_event.is_set():
                        return RipResult(written=written, cancelled=True)
                    dest = output_path(
                        base,
                        self.settings.effective_pattern(),
                        self.album,
                        track,
                        self.fmt,
                    )
                    if dest.exists() and not self.settings.overwrite:
                        raise DriveError(f"File already exists: {dest}")
                    wav_path = tmp_dir / f"track{track.number:02d}.wav"

                    def track_progress(frac: float, message: str, i=index, t=track) -> None:
                        if progress:
                            # Reading is the first 80% of a track's work.
                            progress(i, total, frac * 0.8, message)

                    track.status = "Ripping"
                    self.drive.rip_track(
                        self.device,
                        track.number,
                        wav_path,
                        progress=track_progress,
                        cancel=self.cancel_event,
                    )
                    if self.cancel_event.is_set():
                        return RipResult(written=written, cancelled=True)
                    if progress:
                        progress(index, total, 0.85, f"Encoding track {track.number}")
                    track.status = "Encoding"
                    encode_wav(wav_path, dest, self.fmt, self.settings)
                    if progress:
                        progress(index, total, 0.95, f"Tagging track {track.number}")
                    write_tags(dest, self.album, track)
                    track.path = dest
                    track.status = "Done"
                    written.append(dest)
                    if progress:
                        progress(index, total, 1.0, f"Finished track {track.number}")
            if self.settings.eject_after_rip:
                self.drive.eject(self.device)
            return RipResult(written=written)
        except Exception as exc:
            if self.cancel_event.is_set() or "cancelled" in str(exc).lower():
                return RipResult(written=written, cancelled=True)
            return RipResult(written=written, error=str(exc))
