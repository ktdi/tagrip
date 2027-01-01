#!/usr/bin/env bash
# Install TagRip for the current user on Ubuntu / Zorin OS.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PREFIX="${PREFIX:-$HOME/.local}"
SHARE="$PREFIX/share/tagrip"
BIN="$PREFIX/bin"
APPDIR="$PREFIX/share/applications"
ICONDIR="$PREFIX/share/icons/hicolor/scalable/apps"

need_pkg() {
  local pkg="$1"
  if ! dpkg -s "$pkg" >/dev/null 2>&1; then
    missing+=("$pkg")
  fi
}

missing=()
for pkg in \
  python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 \
  python3-mutagen python3-pil python3-requests python3-libdiscid \
  libdiscid0 cdparanoia flac lame vorbis-tools opus-tools \
  libcdio-utils gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 \
  gstreamer1.0-plugins-base gstreamer1.0-plugins-good
do
  need_pkg "$pkg"
done

if ((${#missing[@]})); then
  echo "Missing packages: ${missing[*]}"
  echo "Install them with:"
  echo "  sudo apt update"
  echo "  sudo apt install ${missing[*]}"
  exit 1
fi

mkdir -p "$SHARE" "$BIN" "$APPDIR" "$ICONDIR"
rm -rf "$SHARE/tagrip"
cp -a "$ROOT/tagrip" "$SHARE/tagrip"

cat > "$BIN/tagrip" <<EOF
#!/usr/bin/env python3
import sys
sys.path.insert(0, "$SHARE")
from tagrip.__main__ import main
raise SystemExit(main())
EOF
chmod +x "$BIN/tagrip"

cp "$ROOT/data/org.tagrip.TagRip.desktop" "$APPDIR/org.tagrip.TagRip.desktop"
# Point Exec at the installed launcher if ~/.local/bin is not on PATH for the desktop.
sed -i "s|^Exec=tagrip|Exec=$BIN/tagrip|" "$APPDIR/org.tagrip.TagRip.desktop"
cp "$ROOT/data/tagrip.svg" "$ICONDIR/tagrip.svg"

if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$APPDIR" >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -f "$PREFIX/share/icons/hicolor" >/dev/null 2>&1 || true
fi

echo "Installed TagRip to $BIN/tagrip"
echo "Make sure $BIN is on your PATH, then run: tagrip"
echo "If the CD drive cannot be opened, add your user to the cdrom group:"
echo "  sudo usermod -aG cdrom \$USER"
echo "then log out and back in."
