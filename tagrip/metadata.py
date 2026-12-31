"""Album metadata lookup via MusicBrainz, Cover Art Archive, and GnuDB."""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urlencode

from .http import get_bytes, get_json, request
from .models import Album, DiscTOC, ReleaseMatch, Track

MB_BASE = "https://musicbrainz.org/ws/2"
CAA_BASE = "https://coverartarchive.org"
GNUD_URL = "https://gnudb.gnudb.org/~cddb/cddb.cgi"
# HTTP fallback if the TLS endpoint is unavailable.
GNUD_URL_HTTP = "http://gnudb.gnudb.org/~cddb/cddb.cgi"


class MetadataError(Exception):
    pass


def artist_credit_name(credits: list | None) -> str:
    if not credits:
        return ""
    parts = []
    for item in credits:
        name = item.get("name") or (item.get("artist") or {}).get("name") or ""
        parts.append(name)
        join = item.get("joinphrase") or ""
        if join:
            parts.append(join)
    return "".join(parts).strip()


def parse_musicbrainz_release(release: dict, toc: DiscTOC | None = None) -> Album:
    media_list = release.get("media") or []
    medium = _pick_medium(media_list, toc)
    tracks: list[Track] = []
    for item in medium.get("tracks") or []:
        number = int(item.get("position") or item.get("number") or len(tracks) + 1)
        title = item.get("title") or (item.get("recording") or {}).get("title") or f"Track {number:02d}"
        artist = artist_credit_name(item.get("artist-credit")) or artist_credit_name(
            (item.get("recording") or {}).get("artist-credit")
        )
        length_ms = item.get("length") or (item.get("recording") or {}).get("length") or 0
        duration = (length_ms or 0) / 1000.0
        offset = 0
        length_sectors = 0
        if toc and 1 <= number <= toc.track_count:
            idx = number - toc.first_track
            if 0 <= idx < toc.track_count:
                offset = toc.offsets[idx]
                length_sectors = toc.lengths[idx]
                if not duration:
                    duration = length_sectors / 75.0
        tracks.append(
            Track(
                number=number,
                title=title,
                artist=artist,
                duration_seconds=duration,
                offset=offset,
                length_sectors=length_sectors,
            )
        )
    if toc and not tracks:
        album = toc.to_album()
    else:
        album = Album(tracks=tracks)
    album.album = release.get("title") or ""
    album.album_artist = artist_credit_name(release.get("artist-credit"))
    album.year = (release.get("date") or "")[:10]
    album.disc_number = int(medium.get("position") or 1)
    album.disc_total = len(media_list) or 1
    album.release_id = release.get("id") or ""
    album.source = "MusicBrainz"
    genres = release.get("genres") or (release.get("release-group") or {}).get("genres") or []
    if genres:
        best = max(genres, key=lambda g: g.get("count") or 0)
        album.genre = (best.get("name") or "").title()
    if not album.album_artist:
        album.album_artist = tracks[0].artist if tracks else ""
    for track in album.tracks:
        if not track.artist:
            track.artist = album.album_artist
    return album


def _pick_medium(media_list: list, toc: DiscTOC | None) -> dict:
    if not media_list:
        return {}
    if toc:
        for medium in media_list:
            if int(medium.get("track-count") or 0) == toc.track_count:
                discs = medium.get("discs") or []
                if not discs:
                    return medium
                for disc in discs:
                    if disc.get("id") == toc.disc_id:
                        return medium
                return medium
    return media_list[0]


def parse_musicbrainz_discid(data: dict, toc: DiscTOC | None = None) -> list[ReleaseMatch]:
    matches: list[ReleaseMatch] = []
    for release in data.get("releases") or []:
        media = release.get("media") or []
        track_count = 0
        if media:
            track_count = int(media[0].get("track-count") or len(media[0].get("tracks") or []))
        matches.append(
            ReleaseMatch(
                source="MusicBrainz",
                title=release.get("title") or "",
                artist=artist_credit_name(release.get("artist-credit")),
                date=release.get("date") or "",
                country=release.get("country") or "",
                track_count=track_count,
                release_id=release.get("id") or "",
                extra=release.get("disambiguation") or "",
                payload=release,
            )
        )
    stub = data.get("cdstub") or data.get("cd-stub")
    if stub:
        matches.append(
            ReleaseMatch(
                source="MusicBrainz stub",
                title=stub.get("title") or "",
                artist=stub.get("artist") or "",
                track_count=int(stub.get("track-count") or 0),
                release_id=stub.get("id") or "",
                payload=stub,
            )
        )
    return matches


def album_from_cdstub(stub: dict, toc: DiscTOC | None = None) -> Album:
    names = stub.get("track-names") or stub.get("tracks") or []
    tracks: list[Track] = []
    if names:
        for index, name in enumerate(names, start=1):
            title = name if isinstance(name, str) else (name.get("title") or f"Track {index:02d}")
            tracks.append(Track(number=index, title=title, artist=stub.get("artist") or ""))
    elif toc:
        tracks = toc.to_album().tracks
        for track in tracks:
            track.artist = stub.get("artist") or ""
    album = Album(
        album=stub.get("title") or "",
        album_artist=stub.get("artist") or "",
        tracks=tracks,
        source="MusicBrainz stub",
        release_id=stub.get("id") or "",
    )
    return album


def lookup_musicbrainz(toc: DiscTOC, contact: str = "") -> list[ReleaseMatch]:
    toc_param = toc.toc_string.replace(" ", "+")
    query = urlencode(
        {
            "inc": "artists+recordings+release-groups+artist-credits+genres",
            "fmt": "json",
            "cdstubs": "yes",
        }
    )
    url = f"{MB_BASE}/discid/{toc.disc_id}?{query}&toc={toc_param}"
    try:
        data = get_json(url, contact=contact)
    except Exception:
        # Fuzzy TOC search if the exact disc ID is unknown.
        url = f"{MB_BASE}/discid/-?{query}&toc={toc_param}"
        data = get_json(url, contact=contact)
    if data.get("error"):
        return []
    return parse_musicbrainz_discid(data, toc)


def fetch_musicbrainz_release(release_id: str, contact: str = "") -> dict:
    query = urlencode(
        {
            "inc": "artists+recordings+release-groups+artist-credits+genres",
            "fmt": "json",
        }
    )
    return get_json(f"{MB_BASE}/release/{release_id}?{query}", contact=contact)


def fetch_cover_art(release_id: str, release_group_id: str = "", contact: str = "") -> tuple[Optional[bytes], str]:
    urls = []
    if release_id:
        urls.append(f"{CAA_BASE}/release/{release_id}/front-500")
        urls.append(f"{CAA_BASE}/release/{release_id}/front")
    if release_group_id:
        urls.append(f"{CAA_BASE}/release-group/{release_group_id}/front-500")
    for url in urls:
        try:
            data, mime = get_bytes(url, contact=contact, headers={"Accept": "image/*"})
            if data:
                return data, mime if mime.startswith("image/") else "image/jpeg"
        except Exception:
            continue
    return None, "image/jpeg"


def apply_match(match: ReleaseMatch, toc: DiscTOC, contact: str = "") -> Album:
    if match.source.startswith("MusicBrainz stub"):
        album = album_from_cdstub(match.payload, toc)
    elif match.source == "MusicBrainz":
        payload = match.payload
        media = payload.get("media") or []
        has_tracks = bool(media and media[0].get("tracks"))
        if not has_tracks and match.release_id:
            payload = fetch_musicbrainz_release(match.release_id, contact=contact)
        album = parse_musicbrainz_release(payload, toc)
        group_id = ((payload.get("release-group") or {}).get("id")) or ""
        cover, mime = fetch_cover_art(album.release_id, group_id, contact=contact)
        if cover:
            album.cover_bytes = cover
            album.cover_mime = mime
    elif match.source == "GnuDB":
        album = read_gnudb(match.payload.get("category", "data"), match.release_id, toc, contact)
        cover_url = match.payload.get("cover") or ""
        if cover_url:
            try:
                data, mime = get_bytes(cover_url, contact=contact, headers={"Accept": "image/*"})
                album.cover_bytes = data
                album.cover_mime = mime
            except Exception:
                pass
    else:
        album = toc.to_album()
    # Keep disc timings from the TOC even when metadata omitted them.
    for track, offset, length in zip(album.tracks, toc.offsets, toc.lengths):
        track.offset = offset
        track.length_sectors = length
        if not track.duration_seconds:
            track.duration_seconds = length / 75.0
    return album


# ----- GnuDB / CDDB -----

HELLO_NAME = "tagrip"


def _gnudb_hello(contact: str) -> str:
    email = contact.strip() or "tagrip@localhost"
    if "@" not in email:
        email = "tagrip@localhost"
    user, _, host = email.partition("@")
    return f"{user}+{host or 'localhost'}+{HELLO_NAME}+0.1.0"


def gnudb_query_command(toc: DiscTOC) -> str:
    offsets = "+".join(str(o) for o in toc.offsets)
    seconds = int(toc.leadout // 75)
    return f"cddb+query+{toc.freedb_id}+{toc.track_count}+{offsets}+{seconds}"


def parse_gnudb_query(text: str) -> list[ReleaseMatch]:
    lines = [line.rstrip("\r") for line in text.splitlines() if line.strip()]
    if not lines:
        return []
    code = lines[0][:3]
    matches: list[ReleaseMatch] = []
    if code == "200":
        matches.append(_parse_gnudb_query_line(lines[0][4:]))
    elif code in {"210", "211"}:
        for line in lines[1:]:
            if line == ".":
                break
            matches.append(_parse_gnudb_query_line(line))
    return [m for m in matches if m.release_id]


def _parse_gnudb_query_line(line: str) -> ReleaseMatch:
    # "data 9a09348a Pink Floyd / THE WALL"
    parts = line.split(" ", 2)
    category = parts[0] if parts else "data"
    disc_id = parts[1] if len(parts) > 1 else ""
    dtitle = parts[2] if len(parts) > 2 else ""
    artist, title = split_dtitle(dtitle)
    return ReleaseMatch(
        source="GnuDB",
        title=title,
        artist=artist,
        release_id=disc_id,
        payload={"category": category, "dtitle": dtitle},
    )


def split_dtitle(dtitle: str) -> tuple[str, str]:
    if " / " in dtitle:
        artist, title = dtitle.split(" / ", 1)
        return artist.strip(), title.strip()
    return "", dtitle.strip()


def parse_gnudb_read(text: str, toc: DiscTOC | None = None) -> Album:
    fields: dict[str, str] = {}
    cover = ""
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if line.startswith("# Cover:"):
            cover = line.split(":", 1)[1].strip()
            continue
        if not line or line.startswith("#") or line == "." or line.startswith("210"):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        fields[key] = fields.get(key, "") + value
    artist, title = split_dtitle(fields.get("DTITLE", ""))
    album = Album(
        album=title,
        album_artist=artist,
        year=fields.get("DYEAR", ""),
        genre=fields.get("DGENRE", "").title(),
        source="GnuDB",
        release_id=fields.get("DISCID", ""),
    )
    track_titles: dict[int, str] = {}
    for key, value in fields.items():
        match = re.fullmatch(r"TTITLE(\d+)", key)
        if match:
            track_titles[int(match.group(1))] = value
    count = len(track_titles) or (toc.track_count if toc else 0)
    tracks = []
    for index in range(count):
        raw_title = track_titles.get(index, f"Track {index + 1:02d}")
        track_artist = artist
        track_title = raw_title
        if " / " in raw_title:
            track_artist, track_title = split_dtitle(raw_title)
        duration = 0.0
        offset = 0
        length_sectors = 0
        if toc and index < toc.track_count:
            offset = toc.offsets[index]
            length_sectors = toc.lengths[index]
            duration = length_sectors / 75.0
        tracks.append(
            Track(
                number=index + 1,
                title=track_title,
                artist=track_artist,
                duration_seconds=duration,
                offset=offset,
                length_sectors=length_sectors,
            )
        )
    album.tracks = tracks
    if cover:
        album.comment = album.comment  # keep comment untouched
        album.release_id = album.release_id
        # Stash cover URL on the first unused field via source annotation.
        album.source = "GnuDB"
        setattr(album, "_cover_url", cover)
    return album


def lookup_gnudb(toc: DiscTOC, contact: str = "") -> list[ReleaseMatch]:
    params = {
        "cmd": gnudb_query_command(toc).replace("+", " "),
        "hello": _gnudb_hello(contact).replace("+", " "),
        "proto": "6",
    }
    last_error = None
    for base in (GNUD_URL, GNUD_URL_HTTP):
        try:
            response = request(
                "GET",
                base,
                contact=contact,
                params=params,
                headers={"Accept": "text/plain"},
            )
            response.raise_for_status()
            return parse_gnudb_query(response.text)
        except Exception as exc:
            last_error = exc
            continue
    if last_error:
        raise MetadataError(f"GnuDB lookup failed: {last_error}") from last_error
    return []


def read_gnudb(category: str, disc_id: str, toc: DiscTOC, contact: str = "") -> Album:
    params = {
        "cmd": f"cddb read {category} {disc_id}",
        "hello": _gnudb_hello(contact).replace("+", " "),
        "proto": "6",
    }
    last_error = None
    for base in (GNUD_URL, GNUD_URL_HTTP):
        try:
            response = request(
                "GET",
                base,
                contact=contact,
                params=params,
                headers={"Accept": "text/plain"},
            )
            response.raise_for_status()
            album = parse_gnudb_read(response.text, toc)
            cover_url = getattr(album, "_cover_url", "")
            if cover_url:
                try:
                    data, mime = get_bytes(cover_url, contact=contact, headers={"Accept": "image/*"})
                    album.cover_bytes = data
                    album.cover_mime = mime
                except Exception:
                    pass
            return album
        except Exception as exc:
            last_error = exc
            continue
    raise MetadataError(f"GnuDB read failed: {last_error}")


def lookup_disc(toc: DiscTOC, contact: str = "") -> list[ReleaseMatch]:
    matches: list[ReleaseMatch] = []
    errors: list[str] = []
    try:
        matches.extend(lookup_musicbrainz(toc, contact=contact))
    except Exception as exc:
        errors.append(f"MusicBrainz: {exc}")
    if not matches:
        try:
            matches.extend(lookup_gnudb(toc, contact=contact))
        except Exception as exc:
            errors.append(f"GnuDB: {exc}")
    if not matches and errors:
        raise MetadataError("; ".join(errors))
    return matches
