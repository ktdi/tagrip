"""Rip selected tracks, encode them, and write the edited tags."""

from __future__ import annotations

import tempfile
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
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
    failed: list[str] = field(default_factory=list)
    skipped: list[Path] = field(default_factory=list)


@dataclass
class _PendingTrack:
    index: int
    track: Track
    wav_path: Path
    dest: Path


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
        self.damaged: set[int] = set()
        self.failed: list[str] = []
        self.skipped: list[Path] = []

    def cancel(self) -> None:
        self.cancel_event.set()
        interrupt = getattr(self.drive, "interrupt", None)
        if callable(interrupt):
            interrupt()

    def run(self, progress: Optional[ProgressCallback] = None) -> RipResult:
        tracks = [t for t in self.album.tracks if t.selected]
        if not tracks:
            tracks = list(self.album.tracks)
        for track in self.album.tracks:
            track.status = ""
        written: list[Path] = []
        total = len(tracks)
        base = self.settings.resolved_output_dir()
        base.mkdir(parents=True, exist_ok=True)
        try:
            with tempfile.TemporaryDirectory(prefix="tagrip-") as tmp:
                tmp_dir = Path(tmp)
                if self.settings.effective_rip_mode() == "fast":
                    written = self._run_pipelined(tracks, tmp_dir, base, total, progress)
                else:
                    written = self._run_sequential(tracks, tmp_dir, base, total, progress)
            if self.cancel_event.is_set():
                return RipResult(written=written, cancelled=True, failed=list(self.failed), skipped=list(self.skipped))
            if self.settings.eject_after_rip and not self.failed:
                self.drive.eject(self.device)
            return RipResult(
                written=written,
                error="\n".join(self.failed),
                failed=list(self.failed),
                skipped=list(self.skipped),
            )
        except Exception as exc:
            if self.cancel_event.is_set() or "cancelled" in str(exc).lower():
                return RipResult(written=written, cancelled=True, failed=list(self.failed), skipped=list(self.skipped))
            return RipResult(written=written, error=str(exc), failed=list(self.failed), skipped=list(self.skipped))
        finally:
            release = getattr(self.drive, "release", None)
            if callable(release):
                release()

    def _record_failure(self, track: Track, exc: Exception) -> None:
        track.status = "Failed"
        self.failed.append(f"Track {track.number}: {exc}")

    def _destination(self, base: Path, track: Track) -> Path:
        dest = output_path(
            base,
            self.settings.effective_pattern(),
            self.album,
            track,
            self.fmt,
        )
        return dest

    def _skip_existing(self, track: Track, dest: Path) -> bool:
        """Leave an existing file in place. That skip counts as success."""
        if dest.exists() and not self.settings.overwrite:
            track.path = dest
            track.status = "Exists"
            self.skipped.append(dest)
            return True
        return False

    def _rip_one(
        self,
        track: Track,
        wav_path: Path,
        index: int,
        total: int,
        progress: Optional[ProgressCallback],
    ) -> None:
        def track_progress(frac: float, message: str, i=index) -> None:
            if progress:
                # Reading is the first 80% of a track's work.
                progress(i, total, frac * 0.8, message)

        track.status = "Ripping"
        damaged = self.drive.rip_track(
            self.device,
            track.number,
            wav_path,
            progress=track_progress,
            cancel=self.cancel_event,
            mode=self.settings.effective_rip_mode(),
            duration_seconds=track.duration_seconds,
        )
        if damaged:
            self.damaged.add(track.number)

    def _encode_and_tag(
        self,
        pending: _PendingTrack,
        total: int,
        progress: Optional[ProgressCallback],
    ) -> Path:
        if progress:
            progress(pending.index, total, 0.85, f"Encoding track {pending.track.number}")
        pending.track.status = "Encoding"
        encode_wav(pending.wav_path, pending.dest, self.fmt, self.settings)
        if progress:
            progress(pending.index, total, 0.95, f"Tagging track {pending.track.number}")
        write_tags(pending.dest, self.album, pending.track)
        pending.track.path = pending.dest
        pending.track.status = (
            "Check audio" if pending.track.number in self.damaged else "Done"
        )
        if progress:
            progress(pending.index, total, 1.0, f"Finished track {pending.track.number}")
        pending.wav_path.unlink(missing_ok=True)
        return pending.dest

    def _run_sequential(
        self,
        tracks: list[Track],
        tmp_dir: Path,
        base: Path,
        total: int,
        progress: Optional[ProgressCallback],
    ) -> list[Path]:
        written: list[Path] = []
        for index, track in enumerate(tracks, start=1):
            if self.cancel_event.is_set():
                return written
            wav_path = tmp_dir / f"track{track.number:02d}.wav"
            try:
                dest = self._destination(base, track)
                if self._skip_existing(track, dest):
                    written.append(dest)
                    continue
                self._rip_one(track, wav_path, index, total, progress)
            except DriveError as exc:
                if self.cancel_event.is_set():
                    return written
                self._record_failure(track, exc)
                continue
            if self.cancel_event.is_set():
                return written
            written.append(
                self._encode_and_tag(
                    _PendingTrack(index=index, track=track, wav_path=wav_path, dest=dest),
                    total,
                    progress,
                )
            )
        return written

    def _run_pipelined(
        self,
        tracks: list[Track],
        tmp_dir: Path,
        base: Path,
        total: int,
        progress: Optional[ProgressCallback],
    ) -> list[Path]:
        """Rip the next track while the previous track is encoded."""
        written: list[Path] = []
        pending: _PendingTrack | None = None
        encode_future: Future[Path] | None = None
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="tagrip-encode") as pool:
            try:
                for index, track in enumerate(tracks, start=1):
                    if self.cancel_event.is_set():
                        break
                    wav_path = tmp_dir / f"track{track.number:02d}.wav"
                    try:
                        dest = self._destination(base, track)
                        if self._skip_existing(track, dest):
                            if encode_future is not None and pending is not None:
                                written.append(encode_future.result())
                                encode_future = None
                                pending = None
                            written.append(dest)
                            continue
                        self._rip_one(track, wav_path, index, total, progress)
                    except DriveError as exc:
                        if self.cancel_event.is_set():
                            break
                        if encode_future is not None and pending is not None:
                            written.append(encode_future.result())
                            encode_future = None
                            pending = None
                        self._record_failure(track, exc)
                        continue
                    if self.cancel_event.is_set():
                        break
                    if encode_future is not None and pending is not None:
                        written.append(encode_future.result())
                    pending = _PendingTrack(index=index, track=track, wav_path=wav_path, dest=dest)
                    encode_future = pool.submit(self._encode_and_tag, pending, total, progress)
                if encode_future is not None and not self.cancel_event.is_set():
                    written.append(encode_future.result())
            except Exception:
                self.cancel_event.set()
                if encode_future is not None:
                    encode_future.cancel()
                raise
        return written
