import threading
import time
from pathlib import Path

import pytest

from tagrip.disc import (
    DriveError,
    DriveNotReady,
    MockDrive,
    RealDrive,
    looks_not_ready,
    read_toc_resilient,
    run_cancellable,
)
from tagrip.fake_disc import fake_toc
from tagrip.session import AudiobookSession, save_session


def test_looks_not_ready_matches_drive_spin_up_errors():
    assert looks_not_ready("cannot open device `/dev/cdrom'")
    assert looks_not_ready("Drive not ready, try again")
    assert not looks_not_ready("cdparanoia failed while ripping track 1.")


def test_slow_mock_drive_read_runs_off_the_calling_thread():
    drive = MockDrive(fake_toc(), read_delay=0.4)
    started = threading.Event()
    finished = threading.Event()
    caller = threading.current_thread()

    def worker():
        started.set()
        drive.read_toc()
        finished.set()

    thread = threading.Thread(target=worker)
    thread.start()
    assert started.wait(1)
    time.sleep(0.05)
    assert not finished.is_set()
    thread.join(2)
    assert finished.is_set()
    assert drive.last_read_thread is not caller
    assert drive.last_read_thread is thread


def test_resilient_read_retries_until_the_drive_is_ready():
    drive = MockDrive(fake_toc(), not_ready_attempts=2)
    statuses: list[str] = []
    toc = read_toc_resilient(drive, attempts=5, delay=0.01, on_status=statuses.append)
    assert toc.track_count == fake_toc().track_count
    assert drive.read_calls == 3
    assert any("waiting" in message.lower() or "Reading disc" in message for message in statuses)


def test_resilient_read_gives_up_with_drive_not_ready():
    drive = MockDrive(fake_toc(), not_ready_attempts=5)
    with pytest.raises(DriveError, match="Drive not ready, try again"):
        read_toc_resilient(drive, attempts=3, delay=0.01)


def test_resilient_read_stops_at_total_timeout():
    drive = MockDrive(fake_toc(), not_ready_attempts=100)
    started = time.monotonic()
    with pytest.raises(DriveError, match="within 1 seconds"):
        read_toc_resilient(drive, attempts=50, delay=0.05, total_timeout=1)
    assert time.monotonic() - started < 3


def test_resilient_read_honours_cancel():
    drive = MockDrive(fake_toc(), read_delay=1.0)
    cancel = threading.Event()

    def stop():
        time.sleep(0.1)
        cancel.set()

    threading.Thread(target=stop, daemon=True).start()
    with pytest.raises(DriveError, match="Load cancelled"):
        read_toc_resilient(drive, cancel=cancel, attempts=3, delay=0.05)


def test_run_cancellable_times_out_and_kills_the_child():
    started = time.monotonic()
    with pytest.raises(DriveNotReady, match="Drive not ready"):
        run_cancellable(["python3", "-c", "import time; time.sleep(5)"], timeout=0.4)
    assert time.monotonic() - started < 3


def test_real_drive_reads_toc_in_a_child_process(monkeypatch):
    source = Path(__file__).resolve().parents[1] / "tagrip" / "disc.py"
    text = source.read_text(encoding="utf-8")
    assert "libdiscid.read" not in text
    assert "tagrip.toc_reader" in text
    drive = RealDrive()
    monkeypatch.setattr("tagrip.disc.Path.exists", lambda self: True)
    monkeypatch.setattr(
        "tagrip.disc.run_cancellable",
        lambda *args, **kwargs: (
            0,
            '{"ok": true, "first_track": 1, "last_track": 1, "leadout": 300, '
            '"offsets": [150], "lengths": [150], "disc_id": "id", "freedb_id": "f", '
            '"toc_string": "1 1 300 150"}',
            "",
        ),
    )
    monkeypatch.setattr("tagrip.disc.read_cdtext", lambda *args, **kwargs: "")
    toc = drive.read_toc("/dev/cdrom")
    assert toc.offsets == [150]
    assert toc.disc_id == "id"


def _gtk_available() -> bool:
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        gi.require_version("Adw", "1")
        from gi.repository import Adw, Gtk

        Gtk.init()
        Adw.init()
        return True
    except Exception:
        return False


@pytest.mark.skipif(not _gtk_available(), reason="GTK 4 / libadwaita is required")
def test_load_disc_returns_immediately_with_a_slow_mock_drive(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    save_session(
        AudiobookSession(album="Defying Jihad", album_artist="Example Author", disc_total=7, ripped_discs=[1]),
        tmp_path / "config" / "tagrip",
    )

    from gi.repository import Adw, GLib

    from tagrip.gui.window import TagRipWindow
    from tagrip.settings import Settings, save_settings

    save_settings(Settings(disc_type="audiobook", output_dir=str(tmp_path / "out")), tmp_path / "config" / "tagrip" / "settings.json")

    app = Adw.Application(application_id=f"org.tagrip.LoadDiscTest{time.time_ns()}")
    app.register()
    window = TagRipWindow(app, fake_disc=False)
    drive = MockDrive(fake_toc(), read_delay=0.6)
    window.drive = drive
    window.settings.disc_type = "audiobook"

    started = time.monotonic()
    window.load_disc()
    elapsed = time.monotonic() - started
    assert elapsed < 0.25
    assert window._loading is True
    assert window.progress.get_visible() is True
    assert "Reading disc" in (window.progress.get_text() or "")

    context = GLib.MainContext.default()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and not window.album.tracks:
        while context.pending():
            context.iteration(False)
        time.sleep(0.01)

    assert window.album.tracks
    assert drive.last_read_thread is not None
    assert drive.last_read_thread is not threading.main_thread()
    assert window._loading is False
    window.destroy()
