"""MusicBrainz and FreeDB / GnuDB disc ID calculation."""

from __future__ import annotations

import base64
import hashlib


def musicbrainz_disc_id(first_track: int, last_track: int, leadout: int, offsets: list[int]) -> str:
    """Return the MusicBrainz Disc ID for a TOC.

    Offsets are CD sector addresses and must include the 150-sector lead-in
    (track 1 typically starts at 150).
    """
    frames = [leadout] + list(offsets)
    if len(frames) > 100:
        raise ValueError("TOC has too many tracks for a MusicBrainz disc ID")
    frames.extend([0] * (100 - len(frames)))
    payload = f"{first_track:02X}{last_track:02X}" + "".join(f"{frame:08X}" for frame in frames)
    digest = hashlib.sha1(payload.encode("ascii")).digest()
    encoded = base64.b64encode(digest).decode("ascii")
    return encoded.replace("+", ".").replace("/", "_").replace("=", "-")


def _digit_sum(value: int) -> int:
    total = 0
    while value > 0:
        total += value % 10
        value //= 10
    return total


def freedb_disc_id(offsets: list[int], leadout: int, track_count: int | None = None) -> str:
    """Return the 8-digit FreeDB / CDDB disc ID."""
    if not offsets:
        raise ValueError("TOC has no tracks")
    ntracks = track_count if track_count is not None else len(offsets)
    checksum = sum(_digit_sum(offset // 75) for offset in offsets) % 0xFF
    duration = (leadout // 75) - (offsets[0] // 75)
    disc_id = (checksum << 24) | (duration << 8) | ntracks
    return f"{disc_id:08x}"


def toc_query_string(first_track: int, last_track: int, leadout: int, offsets: list[int]) -> str:
    parts = [str(first_track), str(last_track), str(leadout)] + [str(o) for o in offsets]
    return " ".join(parts)
