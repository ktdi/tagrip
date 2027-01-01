# TagRip

TagRip is a Linux desktop CD ripper whose main job is making tags easy to edit. Load an audio CD, edit album and track fields in one window, then rip to FLAC, MP3, Ogg Vorbis, or Opus with those tags already written. Online metadata lookup is optional.

It is built for Ubuntu 24.04 and Zorin OS 18 (GNOME / Wayland) with GTK 4 and libadwaita.

![TagRip main window with a demo album loaded](docs/screenshot-main.png)

![TagRip header with Undo and Redo controls](docs/screenshot-undo.png)

![TagRip Audiobook disc type with Disc folder path preview](docs/screenshot-disc-type.png)

![TagRip after loading a disc with placeholder tags and no online lookup](docs/screenshot-load-offline.png)

![TagRip continuing an audiobook on disc 2 with the saved title and author](docs/screenshot-audiobook-continue.png)

![TagRip Audiobook mode with Fast rip selected](docs/screenshot-fast-rip.png)

![TagRip destination folder control on the main window bottom bar](docs/screenshot-destination.png)

## Features

- Detect the audio CD, read the TOC and any CD-Text, and show the track list immediately
- **Load Disc** reads the drive in the background, shows a **Reading disc…** spinner, and can be cancelled. Each read attempt can wait up to 30 seconds for a slow drive. The whole load stops after 90 seconds and reports `Could not read the disc within 90 seconds. Try again.` If the drive is still spinning up before that, TagRip retries and then reports `Drive not ready, try again`
- If the saved CD device path is missing, TagRip warns and falls back to the first drive it can find
- Placeholder tags such as `Track 01` when the disc has no CD-Text
- Optional online lookup from MusicBrainz, with GnuDB / CDDB as a fallback, via **Look up online**
- Cover art from the Cover Art Archive when you look up a release
- Choose among multiple matching releases
- Preferences switch **Look up metadata automatically when loading a disc**, off by default
- Accurate ripping with `cdparanoia`, per-track progress, cancel, and a visible read speed such as `8.2x`
- Rip mode control: **Fast**, **Balanced**, or **Secure**, next to Format
  - Secure is the default for Music album and keeps full cdparanoia verification
  - Balanced uses lighter checking (`cdparanoia -Y`)
  - Fast is the default for Audiobook: `cdparanoia -Z` (paranoia checks off), drive at its normal maximum speed, and the next track is ripped while the previous track is encoded
  - Fast is meant for clean discs; use Balanced or Secure if a disc is scratched or a rip reports errors
  - The audiobook session remembers the chosen rip mode
  - If a track fails, the rip continues. The window reports `Rip finished with N failed tracks` and lists them. Files that were written stay on disk. An existing file is skipped and counts as success
  - Tracks with skips or read errors are marked **Check audio**
- Encode to FLAC by default; MP3, Ogg Vorbis, and Opus are available
- Tag editor:
  - click a track title or artist and type
  - album, album artist, year, genre, disc number, and cover edited once for the whole album
  - check several tracks and set a field on all of them
  - Title Case, swap artist/title, split `Artist – Title`, copy album artist, guess from filenames
  - Undo and redo for those edits, with header-bar buttons and Ctrl+Z / Ctrl+Shift+Z
  - **Tags from photo** reads album and track titles from a photo of the cover or track list, using a local vision server or an optional Gemini API key
  - The camera button takes that photo in the app. It needs GStreamer. If GStreamer is missing, the button is disabled and the tooltip says why
- Edit tags **before** ripping, or open a folder of already-ripped files and save tags later
- After **Save Tags**, undo restores the previous file tags, including cover art; a short save history is kept for the session
- Writes Vorbis comments, ID3v2.3, and embedded cover art
- Disc type control: **Music album**, **Audiobook**, or **Custom**, remembered between sessions
  - Music album writes `{albumartist}/{album}/{track:02} - {title}`
  - Audiobook writes `{albumartist}/{album}/Disc {disc}/{disc}-{track:02} - {title}`, defaults genre to Audiobook, and suggests Opus at 48 kbps. Leaving Audiobook mode restores the music format
  - Audiobook helpers name tracks `Disc 1 Track 01` or `Chapter 01`, and **Next disc** bumps the disc number while keeping album and author
  - In Audiobook mode, TagRip keeps an in-progress book: title, author, genre, year, cover, total discs, narrator, format, rip mode, destination folder, and track-naming style
  - Loading the next CD restores those fields and advances to the next disc that has not been ripped yet
  - The session is stored in `~/.config/tagrip` so it survives closing the app between discs
  - A banner such as `Continuing: Defying Jihad, disc 2 of 8` offers **Start new book** or **Finish book**
  - Custom reveals the raw filename pattern field
- Destination folder on the main window bottom bar, next to the path preview
  - Click the folder button to choose a folder with the GTK folder chooser
  - Recent destinations are listed beside it, and **Open folder** shows the ripped files in the file manager
  - Music album and Audiobook remember separate folders, defaulting to `~/Music` and `~/Audiobooks`
  - The same folders stay in sync with Preferences
- Optional CLI: `tagrip lookup`, `tagrip rip`, `tagrip tag`

## Install on Ubuntu / Zorin

```bash
sudo apt update
sudo apt install \
  python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 \
  python3-mutagen python3-pil python3-requests python3-libdiscid \
  libdiscid0 cdparanoia flac lame vorbis-tools opus-tools \
  libcdio-utils gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 \
  gstreamer1.0-plugins-base gstreamer1.0-plugins-good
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

1. Insert an audio CD and click **Load Disc**. TagRip reads the TOC and CD-Text only, then shows the tracks with no network wait. The window stays responsive while the drive spins up; use **Cancel** if you need to stop.
2. Edit the placeholder tags, or click **Look up online** if you want MusicBrainz or GnuDB metadata. If several releases match, pick the right one.
3. Edit album fields on the left. Those values are written to every track.
4. Click a track title or artist to edit it. Check tracks and use **Set selected** to change several at once.
5. Use the helper buttons for Title Case, swapping artist and title, or copying the album artist.
6. Undo a mistaken edit with the header-bar undo button or **Ctrl+Z**. Redo with **Ctrl+Shift+Z**.
7. Choose **Music album**, **Audiobook**, or **Custom** at the bottom of the window. Click the folder button beside the path preview to set where ripped files are saved. The output path preview updates immediately.
8. For an audiobook, enter the title and author, set the total disc count, and rip disc 1. Swap in the next CD and click **Load Disc**. TagRip restores the saved title and author and sets the disc number to the next disc that has not been ripped. Use **Start new book** on the banner to clear the session, or **Finish book** after the last disc.
9. Choose FLAC, MP3, Ogg Vorbis, or Opus, and **Fast**, **Balanced**, or **Secure**, then click **Rip**. The progress line shows the current read speed. Cancel stops the current job. A failed track does not stop the rest of the rip.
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

Preferences (music and audiobook folders, default disc type, custom pattern, format, default rip mode, device, contact email, automatic lookup, vision server, and Gemini key) are stored in `~/.config/tagrip/settings.json`. Automatic lookup is off unless you turn it on. An audiobook in progress is stored in `~/.config/tagrip/audiobook-session.json`.

Fast, Balanced, and Secure all use the already-required `cdparanoia` package. Camera capture needs the GStreamer packages listed above. Photo tags use the vision server URL in Preferences, or Gemini when an API key is set. The default local server is `http://ai.local:8080/v1`.

MusicBrainz and GnuDB ask clients to identify themselves. Set a contact email in Preferences if you use lookup often. Lookup requests use short network timeouts and run in the background.

## CLI

```bash
python3 -m tagrip lookup
python3 -m tagrip lookup --online
python3 -m tagrip rip --format flac --output ~/Music
python3 -m tagrip rip --rip-mode fast --format opus --output ~/Music
python3 -m tagrip rip --lookup --format flac --output ~/Music
python3 -m tagrip tag ~/Music/The\ Lanterns/Harbor\ Lights --title-case
python3 -m tagrip --fake-disc lookup
```

`lookup` and `rip` read the TOC and CD-Text only. Pass `--online` or `--lookup` to search MusicBrainz and GnuDB.

## Tests

The drive layer is mockable, so tests do not need a CD:

```bash
python3 -m pytest
```

Tests cover disc ID calculation, CD-Text parsing, filename patterns, disc-type modes, Fast/Balanced/Secure rip commands, audiobook session save/restore, auto-advance, and clear, metadata parsing, tag writing for FLAC/MP3/Ogg/Opus, settings, destination folders, undo/redo history, reverting a save on sample FLAC and MP3 files, CLI load without network lookup, a fake-disc rip that writes tagged files, partial rip failures, Load Disc timeout and missing-device fallback, photo-tag helpers, ntfy topic quoting, and Load Disc staying off the GTK thread with a slow mock drive.

## Project layout

```text
tagrip/           application package
tagrip/gui/       GTK 4 / libadwaita window
tagrip/disc.py    real and mock CD drives
tagrip/toc_reader.py  child-process TOC read so libdiscid cannot freeze the GUI
tagrip/tags.py    Vorbis comments, ID3v2, cover art
tagrip/history.py undo/redo snapshots for edits and saves
tagrip/session.py persisted audiobook-in-progress session
tagrip/rip_modes.py Fast/Balanced/Secure cdparanoia commands and speed text
tagrip/photo_tags.py  tags from a photo via a local vision server or Gemini
tagrip/camera.py  in-app camera capture for photo tags
tagrip/notify.py  optional ntfy notifications when a rip ends
tests/            unit tests with fixtures
scripts/install.sh
```

## Notifications

TagRip can send a push notification through [ntfy](https://ntfy.sh) when a rip ends, from both the app and the command line:

- `The CD has finished ripping`
- `The CD finished ripping with read errors` (check the tracks marked **Check audio** in the app)
- `The CD rip failed`

Cancelled rips send nothing. Messages do not include album or track names.

### Setup

Notifications are off until you create a topic:

```
mkdir -p ~/.config/tagrip
echo "tagrip-$(openssl rand -hex 8)" > ~/.config/tagrip/ntfy-topic
cat ~/.config/tagrip/ntfy-topic
```

In the ntfy app, tap **+** and subscribe to the topic that was printed. Keep it private: anyone who knows it can read the messages.

To send a test:

```
curl -d "test" "https://ntfy.sh/$(cat ~/.config/tagrip/ntfy-topic)"
```

To turn notifications off, delete `~/.config/tagrip/ntfy-topic`.
