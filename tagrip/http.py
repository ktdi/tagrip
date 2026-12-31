"""HTTP helpers with a MusicBrainz-friendly User-Agent and retries."""

from __future__ import annotations

import time
from typing import Optional

import requests

from . import APP_NAME, __version__

DEFAULT_TIMEOUT = 20


def user_agent(contact: str = "") -> str:
    contact = contact.strip() or "tagrip@localhost"
    return f"{APP_NAME}/{__version__} ( {contact} )"


def request(
    method: str,
    url: str,
    *,
    contact: str = "",
    timeout: int = DEFAULT_TIMEOUT,
    retries: int = 3,
    headers: Optional[dict] = None,
    **kwargs,
) -> requests.Response:
    hdrs = {"User-Agent": user_agent(contact), "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            response = requests.request(method, url, headers=hdrs, timeout=timeout, **kwargs)
            if response.status_code in {429, 503} and attempt < retries - 1:
                wait = float(response.headers.get("Retry-After", "1.2"))
                time.sleep(min(max(wait, 1.0), 5.0))
                continue
            return response
        except requests.RequestException as exc:
            last_error = exc
            if attempt < retries - 1:
                time.sleep(1.0 + attempt)
                continue
            raise
    if last_error:
        raise last_error
    raise RuntimeError(f"Request failed: {url}")


def get_json(url: str, *, contact: str = "", **kwargs) -> dict:
    response = request("GET", url, contact=contact, **kwargs)
    response.raise_for_status()
    return response.json()


def get_bytes(url: str, *, contact: str = "", **kwargs) -> tuple[bytes, str]:
    headers = kwargs.pop("headers", {})
    headers.setdefault("Accept", "*/*")
    response = request("GET", url, contact=contact, headers=headers, **kwargs)
    response.raise_for_status()
    mime = response.headers.get("Content-Type", "image/jpeg").split(";")[0].strip()
    return response.content, mime or "image/jpeg"
