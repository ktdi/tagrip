"""Grab webcam frames with GStreamer."""

from __future__ import annotations

from PIL import Image


def camera_unavailable_reason() -> str:
    """Return why the camera cannot be used, or an empty string when Gst is ready."""
    try:
        import gi

        gi.require_version("Gst", "1.0")
        from gi.repository import Gst

        if not Gst.is_initialized():
            Gst.init(None)
    except Exception as exc:
        return str(exc) or "GStreamer is not available"
    return ""


def frame_stride(width: int, height: int, data: bytes, stride: int | None = None) -> int:
    """Return the RGB row stride in bytes."""
    packed = width * 3
    if stride and stride >= packed:
        return int(stride)
    if height > 0:
        guessed = len(data) // height
        if guessed >= packed:
            return guessed
    return packed


class Camera:
    def __init__(self, source: str = "v4l2src") -> None:
        import gi

        gi.require_version("Gst", "1.0")
        from gi.repository import Gst

        Gst.init(None)
        self.Gst = Gst
        self.pipeline = Gst.parse_launch(
            f"{source} ! decodebin ! videoconvert ! video/x-raw,format=RGB "
            "! appsink name=sink max-buffers=1 drop=true sync=false"
        )
        self.sink = self.pipeline.get_by_name("sink")
        self.pipeline.set_state(Gst.State.PLAYING)

    def frame(self, timeout: float = 0.0):
        """Return (width, height, stride, bytes) for the newest frame, or None."""
        sample = self.sink.emit("try-pull-sample", int(timeout * self.Gst.SECOND))
        if sample is None:
            return None
        caps = sample.get_caps()
        structure = caps.get_structure(0)
        width, height = structure.get_value("width"), structure.get_value("height")
        buffer = sample.get_buffer()
        data = buffer.extract_dup(0, buffer.get_size())
        stride = _gst_stride(caps, width)
        return width, height, frame_stride(width, height, data, stride), data

    def error(self) -> str:
        bus = self.pipeline.get_bus()
        message = bus.pop_filtered(self.Gst.MessageType.ERROR)
        return message.parse_error()[0].message if message else ""

    def close(self) -> None:
        self.pipeline.set_state(self.Gst.State.NULL)


def _gst_stride(caps, width: int) -> int | None:
    try:
        import gi

        gi.require_version("GstVideo", "1.0")
        from gi.repository import GstVideo

        info = GstVideo.VideoInfo.new_from_caps(caps)
        if info is not None and info.stride:
            return int(info.stride[0])
    except Exception:
        return None
    return None


def save_frame(frame, path: str) -> None:
    width, height, stride, data = frame
    stride = frame_stride(width, height, data, stride)
    Image.frombytes("RGB", (width, height), data, "raw", "RGB", stride).save(path, "JPEG", quality=95)
