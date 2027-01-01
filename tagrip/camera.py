"""Grab webcam frames with GStreamer."""

from __future__ import annotations

from PIL import Image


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
        caps = sample.get_caps().get_structure(0)
        width, height = caps.get_value("width"), caps.get_value("height")
        buffer = sample.get_buffer()
        data = buffer.extract_dup(0, buffer.get_size())
        return width, height, len(data) // height, data

    def error(self) -> str:
        bus = self.pipeline.get_bus()
        message = bus.pop_filtered(self.Gst.MessageType.ERROR)
        return message.parse_error()[0].message if message else ""

    def close(self) -> None:
        self.pipeline.set_state(self.Gst.State.NULL)


def save_frame(frame, path: str) -> None:
    width, height, stride, data = frame
    Image.frombytes("RGB", (width, height), data, "raw", "RGB", stride).save(path, "JPEG", quality=95)
