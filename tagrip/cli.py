"""Optional command-line interface for lookup, rip, and tag edits."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .disc import get_drive, read_toc_resilient, resolve_device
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

    lookup = sub.add_parser("lookup", help="Read the disc TOC and CD-Text; add --online to search metadata")
    lookup.add_argument("--device", default="")
    lookup.add_argument("--online", action="store_true", help="Look up MusicBrainz / GnuDB metadata")

    rip = sub.add_parser("rip", help="Rip the disc using TOC/CD-Text tags unless --lookup is given")
    rip.add_argument("--device", default="")
    rip.add_argument("--format", choices=["flac", "mp3", "ogg", "opus"], default="")
    rip.add_argument("--output", default="")
    rip.add_argument("--lookup", action="store_true", help="Look up metadata online before ripping")
    rip.add_argument("--rip-mode", choices=["fast", "balanced", "secure"], default="", help="Fast, Balanced or Secure ripping")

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


def _print_toc(toc, album) -> None:
    print(f"Device: {toc.device}")
    print(f"Tracks: {toc.track_count}")
    print(f"MusicBrainz disc ID: {toc.disc_id}")
    print(f"FreeDB ID: {toc.freedb_id}")
    if album.album or album.album_artist:
        print(f"{album.album_artist or 'Unknown artist'} — {album.album or 'Unknown album'}")
    for track in album.tracks:
        print(f"  {track.number:02d}  {track.title}")


def cmd_lookup(args, settings) -> int:
    if args.fake_disc:
        toc = fake_toc()
        album = fake_album() if args.online else toc.to_album()
        print(f"Disc ID: {toc.disc_id}")
        if args.online:
            print(f"{album.album_artist} — {album.album}")
            for track in album.tracks:
                print(f"  {track.number:02d}  {track.title}")
        else:
            _print_toc(toc, album)
        return 0
    drive = get_drive(False)
    device, warning = _cli_device(args, settings)
    if warning:
        print(warning, file=sys.stderr)
    toc = read_toc_resilient(drive, device)
    album = toc.to_album()
    _print_toc(toc, album)
    if not args.online:
        return 0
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
        settings.set_output_dir(args.output)
    if getattr(args, "rip_mode", ""):
        settings.rip_mode = args.rip_mode
    want_lookup = bool(args.lookup or settings.auto_lookup)
    if args.fake_disc:
        drive = get_drive(True)
        toc = fake_toc()
        album = fake_album() if want_lookup else toc.to_album()
        device = drive.list_devices()[0]
    else:
        drive = get_drive(False)
        device, warning = _cli_device(args, settings)
        if warning:
            print(warning, file=sys.stderr)
        toc = read_toc_resilient(drive, device)
        album = toc.to_album()
        if want_lookup:
            matches = lookup_disc(toc, contact=settings.contact_email)
            if matches:
                album = apply_match(matches[0], toc, contact=settings.contact_email)
    job = RipJob(drive, album, settings, device)

    def progress(index, total, frac, message):
        print(f"[{index}/{total}] {int(frac * 100):3d}%  {message}")

    result = job.run(progress)
    notice = None
    if not result.cancelled:
        from . import notify

        damaged = bool(getattr(job, "damaged", None))
        failed = list(getattr(result, "failed", None) or [])
        if failed or result.error:
            message = "The CD rip failed"
        elif damaged:
            message = "The CD finished ripping with read errors"
        else:
            message = "The CD has finished ripping"
        notice = notify.send_soon(message)
    if result.cancelled:
        print("Cancelled.")
        _finish_notice(notice)
        return 2
    if result.failed:
        print(
            f"Rip finished with {len(result.failed)} failed track"
            + ("s" if len(result.failed) != 1 else ""),
            file=sys.stderr,
        )
        print(result.error or "\n".join(result.failed), file=sys.stderr)
        for path in result.written:
            print(path)
        _finish_notice(notice)
        return 1
    if result.error:
        print(result.error, file=sys.stderr)
        _finish_notice(notice)
        return 1
    for path in result.written:
        print(path)
    _finish_notice(notice)
    return 0


def _cli_device(args, settings) -> tuple[str, str]:
    if args.device:
        return args.device, ""
    return resolve_device(settings.device)


def _finish_notice(notice) -> None:
    if notice is not None:
        notice.join(2)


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
