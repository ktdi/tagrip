from pathlib import Path

from tagrip.disc import MockDrive
from tagrip.fake_disc import fake_album, fake_toc
from tagrip.rip_modes import (
    cdparanoia_command,
    default_rip_mode,
    format_rip_speed,
    normalize_rip_mode,
    reading_progress_message,
)
from tagrip.ripper import RipJob
from tagrip.settings import Settings


def test_secure_command_keeps_full_paranoia():
    cmd = cdparanoia_command("/dev/cdrom", 3, "/tmp/track03.wav", "secure")
    assert cmd[:4] == ["cdparanoia", "-d", "/dev/cdrom", "-e"]
    assert "-Z" not in cmd
    assert cmd[-2:] == ["3", "/tmp/track03.wav"]


def test_fast_command_disables_paranoia():
    cmd = cdparanoia_command("/dev/sr0", 6, Path("/tmp/track06.wav"), "fast")
    assert "-Z" in cmd
    assert cmd.index("-Z") < cmd.index("6")
    assert cmd[-2:] == ["6", "/tmp/track06.wav"]


def test_default_rip_mode_by_disc_type():
    assert default_rip_mode("music") == "secure"
    assert default_rip_mode("custom") == "secure"
    assert default_rip_mode("audiobook") == "fast"
    assert normalize_rip_mode("FAST") == "fast"
    assert normalize_rip_mode("nope") == "secure"


def test_format_rip_speed_and_progress_message():
    assert format_rip_speed(16.4, 2.0) == "8.2x"
    assert format_rip_speed(0, 2.0) == ""
    assert reading_progress_message(6, "8.2x") == "Reading track 6  8.2x"


def test_fast_pipeline_rip_writes_tagged_tracks(tmp_path: Path):
    album = fake_album()
    for track in album.tracks:
        track.selected = track.number <= 2
    toc = fake_toc()
    drive = MockDrive(toc, rip_seconds=0.05)
    settings = Settings(
        output_dir=str(tmp_path),
        filename_pattern="{albumartist}/{album}/{track:02} - {title}",
        format="flac",
        overwrite=True,
        rip_mode="fast",
    )
    messages: list[str] = []

    def progress(index, total, frac, message):
        messages.append(message)

    job = RipJob(drive, album, settings, toc.device, fmt="flac")
    result = job.run(progress)
    assert not result.error, result.error
    assert len(result.written) == 2
    assert all(path.exists() for path in result.written)
    assert any("x" in message and "Reading track" in message for message in messages)


def test_balanced_uses_lighter_checking():
    cmd = cdparanoia_command("/dev/sr0", 1, "t.wav", "balanced")
    assert "-Y" in cmd and "-Z" not in cmd
    assert normalize_rip_mode("Balanced") == "balanced"
