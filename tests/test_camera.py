import pytest
from PIL import Image

from tagrip.camera import Camera, save_frame


def test_capture_from_test_source(tmp_path):
    try:
        camera = Camera("videotestsrc ! video/x-raw,width=642,height=480")
    except Exception as exc:
        pytest.skip(f"GStreamer unavailable: {exc}")
    try:
        frame = camera.frame(timeout=5)
    finally:
        camera.close()
    assert frame
    save_frame(frame, str(tmp_path / "a.jpg"))
    assert Image.open(tmp_path / "a.jpg").size == (642, 480)
