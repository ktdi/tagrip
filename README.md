# TagRip

TagRip is a Linux desktop CD ripper whose main job is making tags easy to edit. Load an audio CD, pick a MusicBrainz or GnuDB match, fix album and track fields in one window, then rip to FLAC, MP3, Ogg Vorbis, or Opus with those tags already written.

It is built for Ubuntu 24.04 and Zorin OS 18 (GNOME / Wayland) with GTK 4 and libadwaita.

![TagRip main window with a demo album loaded](docs/screenshot-main.png)

![TagRip header with Undo and Redo controls](docs/screenshot-undo.png)

![TagRip Audiobook disc type with Disc folder path preview](docs/screenshot-disc-type.png)

## Features

- Detect the audio CD, read the TOC, and compute MusicBrainz and FreeDB disc IDs
- Automatic metadata lookup from MusicBrainz, with GnuDB / CDDB as a fallback
- Cover art from the Cover Art Archive
- Choose among multiple matching releases
- Accurate ripping with `cdparanoia`, per-track progress, and cancel
- Encode to FLAC by default; MP3, Ogg Vorbis, and Opus are available
- Tag editor:
  - click a track title or artist and type
  - album, album artist, year, genre, disc number, and cover edited once for the whole album
  - check several tracks and set a field on all of them
  - Title Case, swap artist/title, split `Artist – Title`, copy album artist, guess from filenames
  - Undo and redo for those edits, with header-bar buttons and Ctrl+Z / Ctrl+Shift+Z
- Edit tags **before** ripping, or open a folder of already-ripped files and save tags later
- After **Save Tags**, undo restores the previous file tags, including cover art; a short save history is kept for the session
- Writes Vorbis comments, ID3v2.3, and embedded cover art
- Disc type control: **Music album**, **Audiobook**, or **Custom**, remembered between sessions
  - Music album writes `{albumartist}/{album}/{track:02} - {title}`
  - Audiobook writes `{albumartist}/{album}/Disc {disc}/{disc}-{track:02} - {title}`, defaults genre to Audiobook, and suggests Opus at 48 kbps
  - Audiobook helpers name tracks `Disc 1 Track 01` or `Chapter 01`, and **Next disc** bumps the disc number while keeping album and author
  - Custom reveals the raw filename pattern field
- Configurable output folder, remembered between sessions
- Optional CLI: `tagrip lookup`, `tagrip rip`, `tagrip tag`

## Install on Ubuntu / Zorin

```bash
sudo apt update
sudo apt install \
  python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 \
  python3-mutagen python3-pil python3-requests python3-libdiscid \
  libdiscid0 cdparanoia flac lame vorbis-tools opus-tools \
  libcdio-utils
```

Then install TagRip for your user:

```bash
./scripts/install.sh
```

The launcher is `~/.local/bin/tagrip`. A **TagRip** entry is added to the application menu.

If the drive cannot be opened, add yourself to the `cdrom` group and log out and back in:

```bash
sudo usermod -aG cdrom "$USER"
```

## Run from this folder

```bash
python3 -m tagrip
```

Demo mode, which loads a fake album so you can try the tag editor without a CD drive:

```bash
python3 -m tagrip --fake-disc
```

## Use

1. Insert an audio CD and click **Load Disc**.
2. If several releases match, pick the right one.
3. Edit album fields on the left. Those values are written to every track.
4. Click a track title or artist to edit it. Check tracks and use **Set selected** to change several at once.
5. Use the helper buttons for Title Case, swapping artist and title, or copying the album artist.
6. Undo a mistaken edit with the header-bar undo button or **Ctrl+Z**. Redo with **Ctrl+Shift+Z**.
7. Choose **Music album**, **Audiobook**, or **Custom** at the bottom of the window. The output path preview updates immediately.
8. For an audiobook, use **Disc/track titles** or **Chapter titles**, then **Next disc** before loading the following CD.
9. Choose FLAC, MP3, Ogg Vorbis, or Opus, then click **Rip**. Cancel stops the current job.
10. To fix tags later, **Open → Open folder…**, edit, then **Save Tags**. If the save was wrong, undo writes the previous tags and cover art back to the files.

Music album output pattern:

```text
{albumartist}/{album}/{track:02} - {title}
```

Audiobook output pattern:

```text
{albumartist}/{album}/Disc {disc}/{disc}-{track:02} - {title}
```

Custom mode uses the filename pattern you type. Other tokens: `{artist}`, `{album}`, `{title}`, `{track}`, `{year}`, `{genre}`, `{disc}`, `{tracktotal}`.

Preferences (output folder, default disc type, custom pattern, format, device, contact email) are stored in `~/.config/tagrip/settings.json`.

MusicBrainz and GnuDB ask clients to identify themselves. Set a contact email in Preferences if you use lookup often.

## CLI

```bash
python3 -m tagrip lookup
python3 -m tagrip rip --format flac --output ~/Music
python3 -m tagrip tag ~/Music/The\ Lanterns/Harbor\ Lights --title-case
python3 -m tagrip --fake-disc lookup
```

## Tests

The drive layer is mockable, so tests do not need a CD:

```bash
python3 -m pytest
```

Tests cover disc ID calculation, filename patterns, disc-type modes, metadata parsing, tag writing for FLAC/MP3/Ogg/Opus, settings, undo/redo history, reverting a save on sample FLAC and MP3 files, and a fake-disc rip that writes tagged files.

## Project layout

```text
tagrip/           application package
tagrip/gui/       GTK 4 / libadwaita window
tagrip/disc.py    real and mock CD drives
tagrip/tags.py    Vorbis comments, ID3v2, cover art
tagrip/history.py undo/redo snapshots for edits and saves
tests/            unit tests with fixtures
scripts/install.sh
```
