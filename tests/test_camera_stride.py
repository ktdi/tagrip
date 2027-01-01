from pathlib import Path

from PIL import Image

from tagrip.camera import camera_unavailable_reason, frame_stride, save_frame


def test_padded_rgb_stride_is_kept(tmp_path: Path):
    width, height = 2, 2
    stride = 8  # 2 pixels * 3 bytes, padded to 8
    data = bytes([
        255, 0, 0, 0, 255, 0, 0, 0,
        0, 0, 255, 255, 255, 0, 0, 0,
    ])
    assert frame_stride(width, height, data, stride) == 8
    path = tmp_path / "frame.jpg"
    save_frame((width, height, stride, data), str(path))
    assert Image.open(path).size == (width, height)


def test_camera_unavailable_reason_is_text():
    reason = camera_unavailable_reason()
    assert isinstance(reason, str)
