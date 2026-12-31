"""Optional command-line interface for lookup, rip, and tag edits."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .disc import default_device, get_drive
from .fake_disc import fake_album, fake_toc
from .helpers import apply_title_case
from .metadata import apply_match, lookup_disc
from .ripper import RipJob
from .settings import load_settings, save_settings
from .tags import load_folder, save_album_tags


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tagrip", description="Rip audio CDs and edit tags.")
    parser.add_argument("--version", action="version", version=f"TagRip {__version__}")
    parser.add_argument("--fake-disc", action="store_true", help="Use the built-in demo disc")
    sub = parser.add_subparsers(dest="command")

    lookup = sub.add_parser("lookup", help="Read the disc TOC and look up metadata")
    lookup.add_argument("--device", default="")

    rip = sub.add_parser("rip", help="Rip the disc using looked-up or demo metadata")
    rip.add_argument("--device", default="")
    rip.add_argument("--format", choices=["flac", "mp3", "ogg", "opus"], default="")
    rip.add_argument("--output", default="")

    tag = sub.add_parser("tag", help="Re-save tags in a folder of audio files")
    tag.add_argument("folder")
    tag.add_argument("--title-case", action="store_true")
    tag.add_argument("--album", default="")
    tag.add_argument("--album-artist", default="")
    tag.add_argument("--year", default="")
    tag.add_argument("--genre", default="")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0
    settings = load_settings()
    if args.command == "lookup":
        return cmd_lookup(args, settings)
    if args.command == "rip":
        return cmd_rip(args, settings)
    if args.command == "tag":
        return cmd_tag(args)
    parser.print_help()
    return 1


def cmd_lookup(args, settings) -> int:
    if args.fake_disc:
        toc = fake_toc()
        album = fake_album()
        print(f"Disc ID: {toc.disc_id}")
        print(f"{album.album_artist} — {album.album}")
        for track in album.tracks:
            print(f"  {track.number:02d}  {track.title}")
        return 0
    drive = get_drive(False)
    device = args.device or default_device(settings.device)
    toc = drive.read_toc(device)
    print(f"Device: {toc.device}")
    print(f"Tracks: {toc.track_count}")
    print(f"MusicBrainz disc ID: {toc.disc_id}")
    print(f"FreeDB ID: {toc.freedb_id}")
    matches = lookup_disc(toc, contact=settings.contact_email)
    if not matches:
        print("No metadata matches.")
        return 0
    for index, match in enumerate(matches, start=1):
        print(f"{index}. {match.label()}")
    return 0


def cmd_rip(args, settings) -> int:
    if args.format:
        settings.format = args.format
    if args.output:
        settings.output_dir = args.output
    if args.fake_disc:
        drive = get_drive(True)
        album = fake_album()
        device = drive.list_devices()[0]
    else:
        drive = get_drive(False)
        device = args.device or default_device(settings.device)
        toc = drive.read_toc(device)
        matches = lookup_disc(toc, contact=settings.contact_email)
        album = apply_match(matches[0], toc, contact=settings.contact_email) if matches else toc.to_album()
    job = RipJob(drive, album, settings, device)

    def progress(index, total, frac, message):
        print(f"[{index}/{total}] {int(frac * 100):3d}%  {message}")

    result = job.run(progress)
    if result.cancelled:
        print("Cancelled.")
        return 2
    if result.error:
        print(result.error, file=sys.stderr)
        return 1
    for path in result.written:
        print(path)
    return 0


def cmd_tag(args) -> int:
    album = load_folder(Path(args.folder))
    if args.album:
        album.album = args.album
    if args.album_artist:
        album.album_artist = args.album_artist
        album.apply_album_artist_to_tracks()
    if args.year:
        album.year = args.year
    if args.genre:
        album.genre = args.genre
    if args.title_case:
        apply_title_case(album)
    written = save_album_tags(album)
    print(f"Wrote tags to {written} files.")
    return 0
