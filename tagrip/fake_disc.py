"""Built-in demo album used when no CD drive is available."""

from __future__ import annotations

import io

from .disc import toc_from_offsets
from .models import Album, DiscTOC, Track

FAKE_DEVICE = "fake://disc"

# Original demo metadata — not a real commercial release.
FAKE_TRACKS = [
    (1, "Low Tide Radio", 222),
    (2, "Paper Boats", 251),
    (3, "Cedar and Salt", 208),
    (4, "Night Ferry", 302),
    (5, "Window Seat", 235),
    (6, "Copper Line", 260),
    (7, "Harbor Lights", 287),
    (8, "After the Rain", 196),
    (9, "Northbound", 243),
    (10, "Last Light", 331),
]


def fake_toc() -> DiscTOC:
    offsets = []
    cursor = 150
    for _number, _title, seconds in FAKE_TRACKS:
        offsets.append(cursor)
        cursor += seconds * 75
    return toc_from_offsets(offsets, cursor, device=FAKE_DEVICE)


def fake_cover_png() -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    size = 500
    image = Image.new("RGB", (size, size), "#16343a")
    draw = ImageDraw.Draw(image)
    for y in range(size):
        shade = int(22 + (y / size) * 40)
        draw.line([(0, y), (size, y)], fill=(shade, 52 + y // 20, 62 + y // 16))
    draw.ellipse((70, 90, 430, 450), outline="#e7c56a", width=10)
    draw.ellipse((150, 170, 350, 370), outline="#d9efe8", width=6)
    draw.ellipse((225, 245, 275, 295), fill="#e7c56a")
    draw.rectangle((0, 400, size, size), fill="#10262b")
    try:
        font_lg = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 36)
        font_sm = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 20)
    except OSError:
        font_lg = ImageFont.load_default()
        font_sm = font_lg
    draw.text((28, 418), "HARBOR LIGHTS", fill="#f4efe2", font=font_lg)
    draw.text((28, 462), "THE LANTERNS", fill="#e7c56a", font=font_sm)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def fake_album() -> Album:
    toc = fake_toc()
    tracks = []
    for (number, title, seconds), offset, length in zip(FAKE_TRACKS, toc.offsets, toc.lengths):
        tracks.append(
            Track(
                number=number,
                title=title,
                artist="The Lanterns",
                duration_seconds=float(seconds),
                offset=offset,
                length_sectors=length,
            )
        )
    return Album(
        album="Harbor Lights",
        album_artist="The Lanterns",
        year="2004",
        genre="Folk Rock",
        disc_number=1,
        disc_total=1,
        tracks=tracks,
        cover_bytes=fake_cover_png(),
        cover_mime="image/png",
        source="Demo disc",
        release_id="demo-harbor-lights",
        mode="disc",
    )


def fake_matches() -> list:
    from .models import ReleaseMatch

    return [
        ReleaseMatch(
            source="Demo",
            title="Harbor Lights",
            artist="The Lanterns",
            date="2004",
            country="XW",
            track_count=10,
            release_id="demo-harbor-lights",
        ),
        ReleaseMatch(
            source="Demo",
            title="Harbor Lights (Live)",
            artist="The Lanterns",
            date="2006",
            country="XW",
            track_count=10,
            release_id="demo-harbor-lights-live",
            extra="alternate",
        ),
    ]
