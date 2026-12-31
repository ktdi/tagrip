from pathlib import Path

from tagrip.models import Album, DiscTOC, Track
from tagrip.session import (
    AudiobookSession,
    apply_session_to_album,
    clear_session,
    load_session,
    save_session,
)


def _placeholder_album() -> Album:
    toc = DiscTOC(
        device="fake://disc",
        first_track=1,
        last_track=2,
        leadout=400,
        offsets=[150, 250],
        lengths=[100, 150],
        disc_id="id",
        freedb_id="freedb",
        toc_string="toc",
    )
    return toc.to_album()


def test_session_save_and_restore_roundtrip(tmp_path: Path):
    session = AudiobookSession(
        album="Defying Jihad",
        album_artist="Example Author",
        year="2016",
        genre="Audiobook",
        disc_total=8,
        narrator="Example Narrator",
        cover_bytes=b"cover-bytes",
        cover_mime="image/png",
        format="opus",
        naming_style="disc",
        rip_mode="secure",
        output_dir="/tmp/Audiobooks",
        ripped_discs=[1],
    )
    save_session(session, tmp_path)
    loaded = load_session(tmp_path)
    assert loaded.is_active()
    assert loaded.album == "Defying Jihad"
    assert loaded.album_artist == "Example Author"
    assert loaded.year == "2016"
    assert loaded.genre == "Audiobook"
    assert loaded.disc_total == 8
    assert loaded.narrator == "Example Narrator"
    assert loaded.cover_bytes == b"cover-bytes"
    assert loaded.cover_mime == "image/png"
    assert loaded.format == "opus"
    assert loaded.naming_style == "disc"
    assert loaded.rip_mode == "secure"
    assert loaded.output_dir == "/tmp/Audiobooks"
    assert loaded.ripped_discs == [1]
    assert loaded.next_disc_number() == 2
    assert loaded.banner_text() == "Continuing: Defying Jihad, disc 2 of 8"


def test_session_survives_reload_from_disk(tmp_path: Path):
    save_session(
        AudiobookSession(album="Defying Jihad", album_artist="Example Author", disc_total=3),
        tmp_path,
    )
    first = load_session(tmp_path)
    second = load_session(tmp_path)
    assert first.album == second.album == "Defying Jihad"
    assert first.next_disc_number() == 1


def test_auto_advance_skips_ripped_discs():
    session = AudiobookSession(album="Defying Jihad", disc_total=4, ripped_discs=[1])
    assert session.next_disc_number() == 2
    session.mark_ripped(2)
    assert session.ripped_discs == [1, 2]
    assert session.next_disc_number() == 3
    session.mark_ripped(2)
    assert session.ripped_discs == [1, 2]


def test_auto_advance_fills_gap_in_ripped_discs():
    session = AudiobookSession(album="Defying Jihad", disc_total=4, ripped_discs=[1, 3])
    assert session.next_disc_number() == 2


def test_apply_session_restores_identity_over_placeholders():
    session = AudiobookSession(
        album="Defying Jihad",
        album_artist="Example Author",
        year="2016",
        genre="Audiobook",
        disc_total=8,
        narrator="Example Narrator",
        cover_bytes=b"cover",
        cover_mime="image/jpeg",
        naming_style="disc",
        ripped_discs=[1],
    )
    loaded = _placeholder_album()
    assert loaded.album == ""
    assert loaded.tracks[0].title == "Track 01"
    apply_session_to_album(session, loaded)
    assert loaded.album == "Defying Jihad"
    assert loaded.album_artist == "Example Author"
    assert loaded.year == "2016"
    assert loaded.genre == "Audiobook"
    assert loaded.disc_number == 2
    assert loaded.disc_total == 8
    assert loaded.cover_bytes == b"cover"
    assert loaded.tracks[0].title == "Disc 2 Track 01"
    assert loaded.tracks[1].title == "Disc 2 Track 02"
    assert loaded.tracks[0].artist == "Example Narrator"


def test_apply_session_keeps_cdtext_track_titles():
    session = AudiobookSession(
        album="Defying Jihad",
        album_artist="Example Author",
        naming_style="chapter",
        ripped_discs=[1],
        disc_total=3,
    )
    loaded = Album(
        album="Disc Two CD-Text",
        album_artist="Someone",
        tracks=[
            Track(number=1, title="The Crossing", artist="Someone"),
            Track(number=2, title="Night Road", artist="Someone"),
        ],
    )
    apply_session_to_album(session, loaded)
    assert loaded.album == "Defying Jihad"
    assert loaded.album_artist == "Example Author"
    assert loaded.disc_number == 2
    assert loaded.tracks[0].title == "The Crossing"
    assert loaded.tracks[1].title == "Night Road"
    assert loaded.tracks[0].artist == "Example Author"


def test_clear_session_removes_saved_files(tmp_path: Path):
    save_session(
        AudiobookSession(
            album="Defying Jihad",
            album_artist="Example Author",
            cover_bytes=b"cover",
            ripped_discs=[1],
        ),
        tmp_path,
    )
    assert (tmp_path / "audiobook-session.json").exists()
    assert (tmp_path / "audiobook-cover.bin").exists()
    clear_session(tmp_path)
    loaded = load_session(tmp_path)
    assert not loaded.is_active()
    assert loaded.album == ""
    assert not (tmp_path / "audiobook-session.json").exists()
    assert not (tmp_path / "audiobook-cover.bin").exists()


def test_last_disc_ripped_when_disc_equals_total():
    session = AudiobookSession(album="Defying Jihad", disc_total=3, ripped_discs=[1, 2])
    assert session.last_disc_ripped() is False
    assert session.clear_button_label() == "Start new book"
    session.mark_ripped(3)
    assert session.last_disc_ripped() is True
    assert session.clear_button_label() == "Finish book"


def test_update_from_album_keeps_title_author_and_format():
    session = AudiobookSession()
    album = Album(
        album="Defying Jihad",
        album_artist="Example Author",
        year="2016",
        genre="Audiobook",
        disc_number=1,
        disc_total=8,
        cover_bytes=b"art",
        cover_mime="image/png",
        tracks=[Track(number=1, title="Disc 1 Track 01", artist="Example Narrator")],
    )
    session.update_from_album(
        album,
        format="opus",
        naming_style="disc",
        rip_mode="fast",
        output_dir="/home/me/Audiobooks",
    )
    assert session.is_active()
    assert session.album == "Defying Jihad"
    assert session.album_artist == "Example Author"
    assert session.narrator == "Example Narrator"
    assert session.format == "opus"
    assert session.naming_style == "disc"
    assert session.rip_mode == "fast"
    assert session.output_dir == "/home/me/Audiobooks"
    assert session.cover_bytes == b"art"


def test_load_missing_session_is_inactive(tmp_path: Path):
    loaded = load_session(tmp_path)
    assert loaded.is_active() is False
    assert loaded.next_disc_number() == 1
