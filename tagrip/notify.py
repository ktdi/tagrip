"""Push a message to ntfy when a rip ends."""

from __future__ import annotations

import threading
import urllib.parse
import urllib.request

from .settings import config_dir


def topic_url(topic: str) -> str:
    """Build the ntfy URL, quoting the topic so it stays one path segment."""
    return "https://ntfy.sh/" + urllib.parse.quote(topic, safe="")


def send(message: str) -> None:
    try:
        topic = (config_dir() / "ntfy-topic").read_text().strip()
        if not topic:
            return
        request = urllib.request.Request(
            topic_url(topic),
            data=message.encode("utf-8"),
            headers={"Title": "TagRip"},
        )
        urllib.request.urlopen(request, timeout=10).close()
    except Exception as exc:  # a failed notification must not break a rip
        print(f"ntfy notification not sent: {exc}")


def send_soon(message: str) -> threading.Thread:
    """Send without blocking the caller. The thread is not a daemon so a short CLI wait can finish it."""
    thread = threading.Thread(target=send, args=(message,), name="tagrip-ntfy")
    thread.start()
    return thread
