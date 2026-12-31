from pathlib import Path

from tagrip.fake_disc import fake_album, fake_cover_png
from tagrip.helpers import apply_title_case, swap_artist_title
from tagrip.history import EditHistory, apply_album_snapshot, snapshot_album
from tagrip.models import Album, Track


def test_snapshot_roundtrip_restores_tags_and_cover():
    album = fake_album()
    before = snapshot_album(album)
    album.album = "Changed"
    album.tracks[0].title = "Changed Title"
    album.cover_bytes = None
    apply_album_snapshot(album, before)
    assert album.album == "Harbor Lights"
    assert album.tracks[0].title == "Low Tide Radio"
    assert album.cover_bytes == before.cover_bytes


def test_undo_redo_edit_history():
    from tagrip.history import HistoryEntry

    history = EditHistory(limit=10)
    album = fake_album()
    original = snapshot_album(album)
    history.push_edit(original, "Title Case")
    apply_title_case(album)
    after_case = snapshot_album(album)
    history.push_edit(after_case, "Swap artist/title")
    swap_artist_title(album.tracks)
    current = snapshot_album(album)

    entry = history.undo(HistoryEntry(kind="edit", label="Swap artist/title", album=current))
    assert entry is not None
    apply_album_snapshot(album, entry.album)
    assert album.tracks[0].title == after_case.tracks[0].title
    assert history.can_redo()

    entry = history.undo(HistoryEntry(kind="edit", label="Title Case", album=snapshot_album(album)))
    apply_album_snapshot(album, entry.album)
    assert album.album == "Harbor Lights"
    assert album.tracks[0].title == "Low Tide Radio"
    assert not history.can_undo()

    entry = history.redo(HistoryEntry(kind="edit", label="Title Case", album=snapshot_album(album)))
    apply_album_snapshot(album, entry.album)
    assert album.tracks[0].title == after_case.tracks[0].title


def test_history_limit_and_redo_cleared_on_new_edit():
    history = EditHistory(limit=2)
    album = Album(album="A", tracks=[Track(number=1, title="One")])
    history.push_edit(snapshot_album(album), "one")
    album.album = "B"
    history.push_edit(snapshot_album(album), "two")
    album.album = "C"
    history.push_edit(snapshot_album(album), "three")
    assert history.undo_label() == "three"
    from tagrip.history import HistoryEntry

    history.undo(HistoryEntry(kind="edit", label="three", album=snapshot_album(album)))
    assert history.can_redo()
    history.push_edit(snapshot_album(album), "four")
    assert not history.can_redo()
    # Limit keeps only the newest two undo entries.
    history.push_edit(snapshot_album(album), "five")
    labels = []
    while history.can_undo():
        entry = history.undo(HistoryEntry(kind="edit", label="x", album=snapshot_album(album)))
        labels.append(entry.label)
    assert labels == ["five", "four"]


def test_same_tags_detects_no_op():
    album = fake_album()
    assert snapshot_album(album).same_tags(snapshot_album(album))
    album.genre = "Jazz"
    assert not snapshot_album(fake_album()).same_tags(snapshot_album(album))
