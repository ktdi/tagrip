"""Read album tags from a photo using an OpenAI-compatible vision model."""

from __future__ import annotations

import base64
import io
import json
import os
import re
import urllib.error
import urllib.request

from PIL import Image, ImageOps

from .helpers import title_case

PROMPT = (
    "This photo shows a music album's cover, back cover or track list. "
    "Reply with only JSON: {\"album\": \"\", \"album_artist\": \"\", \"year\": \"\", "
    "\"genre\": \"\", \"tracks\": [{\"number\": 1, \"title\": \"\", \"artist\": \"\"}]}. "
    "Copy only text you can read in the photo. Leave anything else empty; never guess."
)


def parse_reply(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("The model did not return tags.")
    data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("The model did not return tags.")
    return data


GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai"


def choose_backend(settings) -> tuple[str, str, str]:
    """Return (url, model, api_key). A Gemini key takes over from the local server."""
    key = settings.gemini_api_key or os.environ.get("GEMINI_API_KEY", "")
    if key:
        return GEMINI_URL, settings.gemini_model, key
    return settings.vision_url, settings.vision_model, ""


def read_photo(path: str, url: str, model: str = "", api_key: str = "") -> dict:
    image = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    image.thumbnail((1600, 1600))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=90)
    encoded = base64.b64encode(buffer.getvalue()).decode()
    body = {
        "temperature": 0,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": PROMPT},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded}"}},
        ]}],
    }
    if model:
        body["model"] = model
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(
        url.rstrip("/") + "/chat/completions",
        data=json.dumps(body).encode(),
        headers=headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            reply = json.load(response)
    except urllib.error.HTTPError as exc:
        raise ValueError(f"Server error {exc.code}: {exc.read().decode(errors='replace')[:300]}") from exc
    return parse_reply(reply["choices"][0]["message"]["content"] or "")


def apply_tags(album, data: dict) -> int:
    """Copy non-empty values into the album. Returns how many titles were set."""

    def text(source, key):
        value = str(source.get(key) or "").strip()
        if value.isupper():  # printed in capitals; mixed case is left as read
            value = title_case(value.lower())
            # title_case also capitalises after apostrophes: Don'T -> Don't
            value = re.sub(r"(?<=\w)(['’])(S|T|M|D|Ll|Re|Ve)\b",
                           lambda m: m[1] + m[2].lower(), value)
        return value

    old_artist = album.album_artist
    for key in ("album", "album_artist", "year", "genre"):
        if text(data, key):
            setattr(album, key, text(data, key))
    album.apply_album_artist_to_tracks(old_artist)
    by_number = {}
    for item in data.get("tracks") or []:
        if isinstance(item, dict) and str(item.get("number", "")).isdigit():
            by_number[int(item["number"])] = item
    count = 0
    for track in album.tracks:
        item = by_number.get(track.number, {})
        if text(item, "title"):
            track.title = text(item, "title")
            count += 1
        if text(item, "artist"):
            track.artist = text(item, "artist")
    return count
