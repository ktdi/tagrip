import os

from tagrip.disc import RealDrive, default_device, resolve_device


def test_progress_units_and_skip(tmp_path, monkeypatch):
    fake = tmp_path / "cdparanoia"
    fake.write_text(
        "#!/bin/sh\nfor a; do out=$a; done\n"
        'echo "##: -2 [wrote] @ 0" >&2\n'
        'echo "##: -2 [wrote] @ 10319400" >&2\n'  # sector 8775 of 17550
        'echo "##: 6 [skip] @ 10319400" >&2\n'
        ': > "$out"\n'
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    seen = []
    damaged = RealDrive().rip_track(
        "x", 1, tmp_path / "t.wav",
        progress=lambda f, m: seen.append(f), duration_seconds=234,
    )
    assert damaged
    # first report, damage notice, final report
    assert seen == [0.0, 0.5, 1.0]


def test_progress_is_rate_limited(tmp_path, monkeypatch):
    fake = tmp_path / "cdparanoia"
    fake.write_text(
        "#!/bin/sh\nfor a; do out=$a; done\n"
        "i=0; while [ $i -lt 5000 ]; do echo '##: 0 [read] @ 0' >&2; i=$((i+1)); done\n"
        ': > "$out"\n'
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    seen = []
    RealDrive().rip_track(
        "x", 1, tmp_path / "t.wav",
        progress=lambda f, m: seen.append(f), duration_seconds=234,
    )
    assert len(seen) < 20


def test_missing_saved_device_falls_back(monkeypatch):
    monkeypatch.setattr("tagrip.disc.discover_devices", lambda: ["/dev/sr1"])
    assert default_device("/nonexistent/cdrom") == "/dev/sr1"
    device, warning = resolve_device("/nonexistent/cdrom")
    assert device == "/dev/sr1"
    assert "missing" in warning
    assert "/nonexistent/cdrom" in warning
    assert "/dev/sr1" in warning
