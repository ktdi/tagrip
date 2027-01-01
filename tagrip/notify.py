"""Push a message to ntfy when a rip ends."""
import urllib.request

from .settings import config_dir


def send(message: str) -> None:
    try:
        topic = (config_dir() / "ntfy-topic").read_text().strip()
        if not topic:
            return
        request = urllib.request.Request(
            f"https://ntfy.sh/{topic}",
            data=message.encode("utf-8"),
            headers={"Title": "TagRip"},
        )
        urllib.request.urlopen(request, timeout=10).close()
    except Exception as exc:  # a failed notification must not break a rip
        print(f"ntfy notification not sent: {exc}")
