from pathlib import Path

from tagrip.cli import main
from tagrip.http import DEFAULT_TIMEOUT
from tagrip.ripper import RipResult
from tagrip.settings import Settings


def test_http_timeout_is_short():
    assert DEFAULT_TIMEOUT <= 5


def test_cli_lookup_fake_disc_skips_network(monkeypatch, capsys):
    def boom(*_args, **_kwargs):
        raise AssertionError("online lookup should not run")

    monkeypatch.setattr("tagrip.cli.lookup_disc", boom)
    assert main(["--fake-disc", "lookup"]) == 0
    out = capsys.readouterr().out
    assert "Track 01" in out
    assert "Harbor Lights" not in out


def test_cli_lookup_online_fake_disc_prints_demo_metadata(capsys):
    assert main(["--fake-disc", "lookup", "--online"]) == 0
    out = capsys.readouterr().out
    assert "Harbor Lights" in out
    assert "Low Tide Radio" in out


def test_cli_rip_fake_disc_skips_lookup_by_default(monkeypatch, tmp_path: Path):
    captured = {}

    class FakeJob:
        def __init__(self, drive, album, settings, device, fmt=None):
            captured["album"] = album

        def run(self, progress=None):
            return RipResult(written=[])

        damaged = set()

    def boom(*_args, **_kwargs):
        raise AssertionError("online lookup should not run")

    monkeypatch.setattr("tagrip.cli.RipJob", FakeJob)
    monkeypatch.setattr("tagrip.cli.lookup_disc", boom)
    monkeypatch.setattr("tagrip.notify.send_soon", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("tagrip.cli.load_settings", lambda: Settings(output_dir=str(tmp_path)))
    assert main(["--fake-disc", "rip", "--output", str(tmp_path)]) == 0
    album = captured["album"]
    assert album.tracks[0].title == "Track 01"
    assert album.album == ""


def test_cli_rip_survives_job_without_damaged(monkeypatch, tmp_path: Path):
    class FakeJob:
        def __init__(self, drive, album, settings, device, fmt=None):
            pass

        def run(self, progress=None):
            return RipResult(written=[])

    monkeypatch.setattr("tagrip.cli.RipJob", FakeJob)
    monkeypatch.setattr("tagrip.notify.send_soon", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("tagrip.cli.load_settings", lambda: Settings(output_dir=str(tmp_path)))
    assert main(["--fake-disc", "rip", "--output", str(tmp_path)]) == 0


def test_cli_rip_lookup_flag_uses_demo_metadata(monkeypatch, tmp_path: Path):
    captured = {}

    class FakeJob:
        def __init__(self, drive, album, settings, device, fmt=None):
            captured["album"] = album

        def run(self, progress=None):
            return RipResult(written=[])

    monkeypatch.setattr("tagrip.cli.RipJob", FakeJob)
    monkeypatch.setattr("tagrip.notify.send_soon", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("tagrip.cli.load_settings", lambda: Settings(output_dir=str(tmp_path)))
    assert main(["--fake-disc", "rip", "--lookup", "--output", str(tmp_path)]) == 0
    album = captured["album"]
    assert album.album == "Harbor Lights"
    assert album.tracks[0].title == "Low Tide Radio"
