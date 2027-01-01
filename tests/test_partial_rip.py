from pathlib import Path

from tagrip.disc import DriveError, MockDrive
from tagrip.fake_disc import fake_album, fake_toc
from tagrip.filenames import output_path
from tagrip.ripper import RipJob
from tagrip.settings import Settings


class FlakyDrive(MockDrive):
    def __init__(self, toc, fail_tracks):
        super().__init__(toc, rip_seconds=0.01)
        self.fail_tracks = set(fail_tracks)

    def rip_track(self, device, track_number, dest_wav, progress=None, cancel=None, mode="secure", duration_seconds=0.0):
        if track_number in self.fail_tracks:
            raise DriveError(f"cdparanoia failed while ripping track {track_number}.")
        return super().rip_track(
            device,
            track_number,
            dest_wav,
            progress=progress,
            cancel=cancel,
            mode=mode,
            duration_seconds=duration_seconds,
        )


def _settings(tmp_path: Path, **kwargs) -> Settings:
    values = dict(
        output_dir=str(tmp_path),
        filename_pattern="{albumartist}/{album}/{track:02} - {title}",
        format="flac",
        overwrite=False,
        rip_mode="secure",
    )
    values.update(kwargs)
    return Settings(**values)


def test_failed_track_does_not_stop_later_tracks(tmp_path: Path):
    album = fake_album()
    for track in album.tracks:
        track.selected = track.number <= 3
    job = RipJob(FlakyDrive(fake_toc(), {2}), album, _settings(tmp_path), "fake://disc", fmt="flac")
    result = job.run()
    assert len(result.written) == 2
    assert all(path.exists() for path in result.written)
    assert result.failed == ["Track 2: cdparanoia failed while ripping track 2."]
    assert "Track 2" in result.error
    assert album.tracks[1].status == "Failed"
    assert album.tracks[0].status == "Done"
    assert album.tracks[2].status == "Done"


def test_existing_file_counts_as_success(tmp_path: Path):
    album = fake_album()
    for track in album.tracks:
        track.selected = track.number <= 2
    settings = _settings(tmp_path)
    dest = output_path(tmp_path, settings.effective_pattern(), album, album.tracks[0], "flac")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(b"already here")
    job = RipJob(MockDrive(fake_toc(), rip_seconds=0.01), album, settings, "fake://disc", fmt="flac")
    result = job.run()
    assert not result.error
    assert not result.failed
    assert dest in result.written
    assert dest in result.skipped
    assert dest.read_bytes() == b"already here"
    assert album.tracks[0].status == "Exists"
    assert album.tracks[1].status == "Done"
    assert len(result.written) == 2
