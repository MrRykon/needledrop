#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

echo "Building NeedleDrop Linux bundle with PyInstaller..."
pyinstaller --noconfirm --clean packaging/needledrop.spec

mkdir -p dist/installer

# Write desktop entry helper inside bundle
cat > dist/NeedleDrop/needledrop.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=NeedleDrop
Comment=Lossless Spotify & YouTube Music Downloader
Exec=NeedleDrop
Icon=needledrop
Categories=AudioVideo;Audio;Music;
Terminal=false
EOF

cp packaging/icons/needledrop.png dist/NeedleDrop/needledrop.png

# Build AppImage if appimagetool is available, otherwise create portable tar.gz
if command -v appimagetool >/dev/null 2>&1; then
  APPDIR="$(mktemp -d)/NeedleDrop.AppDir"
  mkdir -p "$APPDIR/usr/bin"
  cp -R dist/NeedleDrop/* "$APPDIR/usr/bin/"
  cp packaging/icons/needledrop.png "$APPDIR/needledrop.png"
  cp dist/NeedleDrop/needledrop.desktop "$APPDIR/needledrop.desktop"
  cat > "$APPDIR/AppRun" <<'APP'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/NeedleDrop" "$@"
APP
  chmod +x "$APPDIR/AppRun"
  appimagetool "$APPDIR" dist/installer/NeedleDrop-Linux-x64.AppImage
  echo "Created Linux AppImage: dist/installer/NeedleDrop-Linux-x64.AppImage"
else
  tar -czf dist/installer/NeedleDrop-Linux-x64.tar.gz -C dist NeedleDrop
  echo "Created portable Linux bundle: dist/installer/NeedleDrop-Linux-x64.tar.gz"
fi
