#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

echo "Building NeedleDrop Linux bundle with PyInstaller..."
pyinstaller --noconfirm --clean packaging/needledrop.spec

mkdir -p dist/installer

# Normalize permissions inside portable bundle
chmod 0755 dist/NeedleDrop/NeedleDrop
cp packaging/icons/needledrop.png dist/NeedleDrop/needledrop.png
chmod 0644 dist/NeedleDrop/needledrop.png

# Write desktop entry helper inside bundle
cat > dist/NeedleDrop/needledrop.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=NeedleDrop
Comment=Multi-Provider Lossless Audio & Picard Metadata Studio
Exec=NeedleDrop
Icon=needledrop
Categories=AudioVideo;Audio;Music;
Terminal=false
EOF
chmod 0644 dist/NeedleDrop/needledrop.desktop

# Zero-sudo desktop menu integration script for Linux users
cat > dist/NeedleDrop/install.sh <<'INSTALL'
#!/usr/bin/env bash
set -euo pipefail
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/256x256/apps"
cp "$APP_DIR/needledrop.png" "$HOME/.local/share/icons/hicolor/256x256/apps/needledrop.png"
sed "s|^Exec=.*|Exec=$APP_DIR/NeedleDrop|" "$APP_DIR/needledrop.desktop" > "$HOME/.local/share/applications/needledrop.desktop"
chmod 0644 "$HOME/.local/share/applications/needledrop.desktop"
echo "NeedleDrop registered in your application menu ($HOME/.local/share/applications/needledrop.desktop)."
INSTALL
chmod 0755 dist/NeedleDrop/install.sh

tar -czf dist/installer/NeedleDrop-Linux-x64.tar.gz -C dist NeedleDrop
echo "Created portable Linux bundle: dist/installer/NeedleDrop-Linux-x64.tar.gz"

# Additionally build AppImage if appimagetool is available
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
fi
