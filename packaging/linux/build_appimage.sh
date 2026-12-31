#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

echo "Building NeedleDrop Linux bundle with PyInstaller..."
pyinstaller --noconfirm --clean packaging/needledrop.spec

mkdir -p dist/installer

# Write bundle version metadata for upgrade detection
APP_VERSION="$(python3 -c 'import pathlib, re; m = re.search(r"__version__\s*=\s*\"([^\"]+)\"", pathlib.Path("needledrop/__init__.py").read_text(encoding="utf-8")); print(m.group(1) if m else "unknown")')"
printf '%s\n' "$APP_VERSION" > dist/NeedleDrop/VERSION
chmod 0644 dist/NeedleDrop/VERSION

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

# Zero-sudo installer with version-aware in-place update detection
cat > dist/NeedleDrop/install.sh <<'INSTALL'
#!/usr/bin/env bash
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/NeedleDrop"
IN_PLACE=0
AUTO_YES=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir)
      TARGET_DIR="$2"
      shift 2
      ;;
    --dir=*)
      TARGET_DIR="${1#--dir=}"
      shift
      ;;
    --in-place)
      IN_PLACE=1
      shift
      ;;
    -y|--yes)
      AUTO_YES=1
      shift
      ;;
    -h|--help)
      echo "Usage: ./install.sh [--dir <path>] [--in-place] [--yes]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

NEW_VER="unknown"
if [[ -f "$SRC_DIR/VERSION" ]]; then
  NEW_VER="$(tr -d '[:space:]' < "$SRC_DIR/VERSION")"
fi

if [[ "$IN_PLACE" -eq 1 ]]; then
  INSTALL_DIR="$SRC_DIR"
else
  INSTALL_DIR="$TARGET_DIR"
  SRC_REAL="$(realpath "$SRC_DIR" 2>/dev/null || echo "$SRC_DIR")"
  DST_REAL="$(realpath -m "$INSTALL_DIR" 2>/dev/null || echo "$INSTALL_DIR")"

  if [[ "$SRC_REAL" != "$DST_REAL" ]]; then
    if pgrep -x NeedleDrop >/dev/null 2>&1; then
      echo "Warning: NeedleDrop appears to be running. Please close it before updating." >&2
      if [[ "$AUTO_YES" -eq 0 ]]; then
        read -r -p "Continue anyway? [y/N] " ans
        [[ "$ans" =~ ^[Yy]$ ]] || { echo "Aborted."; exit 0; }
      fi
    fi

    EXISTING=0
    OLD_VER=""
    if [[ -f "$INSTALL_DIR/NeedleDrop" || -f "$INSTALL_DIR/VERSION" ]]; then
      EXISTING=1
      if [[ -f "$INSTALL_DIR/VERSION" ]]; then
        OLD_VER="$(tr -d '[:space:]' < "$INSTALL_DIR/VERSION")"
      fi
      [[ -n "$OLD_VER" ]] || OLD_VER="an older version"
    fi

    if [[ "$EXISTING" -eq 1 ]]; then
      if [[ "$OLD_VER" == "$NEW_VER" ]]; then
        echo "NeedleDrop v$NEW_VER is already installed at: $INSTALL_DIR"
        PROMPT="Reinstall/repair v$NEW_VER in place (settings & music preserved)? [Y/n] "
      else
        echo "Existing NeedleDrop installation detected ($OLD_VER) at: $INSTALL_DIR"
        PROMPT="Update NeedleDrop from $OLD_VER to v$NEW_VER (settings & music preserved)? [Y/n] "
      fi
      if [[ "$AUTO_YES" -eq 0 ]]; then
        read -r -p "$PROMPT" ans
        [[ -z "$ans" || "$ans" =~ ^[Yy]$ ]] || { echo "Cancelled."; exit 0; }
      fi
      rm -rf "$INSTALL_DIR/_internal" "$INSTALL_DIR/__pycache__" "$INSTALL_DIR/NeedleDrop"
    else
      echo "Installing NeedleDrop v$NEW_VER to: $INSTALL_DIR"
    fi

    mkdir -p "$INSTALL_DIR"
    cp -a "$SRC_DIR"/. "$INSTALL_DIR"/
    chmod 0755 "$INSTALL_DIR/NeedleDrop" "$INSTALL_DIR/install.sh" "$INSTALL_DIR/uninstall.sh"
  fi
fi

mkdir -p "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/256x256/apps"
cp "$INSTALL_DIR/needledrop.png" "$HOME/.local/share/icons/hicolor/256x256/apps/needledrop.png"
sed "s|^Exec=.*|Exec=$INSTALL_DIR/NeedleDrop|" "$INSTALL_DIR/needledrop.desktop" > "$HOME/.local/share/applications/needledrop.desktop"
chmod 0644 "$HOME/.local/share/applications/needledrop.desktop"
echo "NeedleDrop v$NEW_VER registered in your application menu ($HOME/.local/share/applications/needledrop.desktop)."
echo "To completely uninstall later (keeping your music), run: $INSTALL_DIR/uninstall.sh"
INSTALL
chmod 0755 dist/NeedleDrop/install.sh

# Full clean uninstaller (removes all NeedleDrop files, caches, logs, optional stems_venv & desktop entries; preserves user music)
cat > dist/NeedleDrop/uninstall.sh <<'UNINSTALL'
#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="$SCRIPT_DIR"
AUTO_YES=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir)
      INSTALL_DIR="$2"
      shift 2
      ;;
    --dir=*)
      INSTALL_DIR="${1#--dir=}"
      shift
      ;;
    -y|--yes)
      AUTO_YES=1
      shift
      ;;
    -h|--help)
      echo "Usage: ./uninstall.sh [--dir <install_dir>] [--yes]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

if [[ "$AUTO_YES" -eq 0 ]]; then
  echo "This will completely remove NeedleDrop, its settings, caches, logs, optional AI stem environment, and menu shortcut."
  echo "Your downloaded music files will NOT be deleted."
  read -r -p "Proceed with uninstall? [y/N] " ans
  [[ "$ans" =~ ^[Yy]$ ]] || { echo "Cancelled."; exit 0; }
fi

if command -v pkill >/dev/null 2>&1; then
  pkill -x NeedleDrop 2>/dev/null || true
fi

# Desktop entry & icon
rm -f "$HOME/.local/share/applications/needledrop.desktop"
rm -f "$HOME/.local/share/icons/hicolor/256x256/apps/needledrop.png"

# XDG config, cache, and data (includes settings, credentials, rules, history, logs, WebView cache, stems_venv)
CONFIG_DIR="${NEEDLEDROP_CONFIG_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/needledrop}"
CACHE_DIR="${NEEDLEDROP_CACHE_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/needledrop}"
DATA_DIR="${NEEDLEDROP_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/needledrop}"
rm -rf "$CONFIG_DIR" "$CACHE_DIR" "$DATA_DIR"

# Legacy ~/.needledrop app metadata files (never deletes ~/.needledrop/downloads)
if [[ -d "$HOME/.needledrop" ]]; then
  rm -f "$HOME/.needledrop/settings.json" \
        "$HOME/.needledrop/history.json" \
        "$HOME/.needledrop/config.json" \
        "$HOME/.needledrop/credentials.json" \
        "$HOME/.needledrop/folder_rules.json"
  rmdir "$HOME/.needledrop" 2>/dev/null || true
fi

# User-owned temporary NeedleDrop scratch folders
TMP_BASE="${TMPDIR:-/tmp}"
for pattern in "$TMP_BASE"/nd_stems_* "$TMP_BASE"/needledrop_*; do
  if [[ -e "$pattern" && -O "$pattern" ]]; then
    rm -rf "$pattern"
  fi
done

# Remove installed NeedleDrop application directory safely
SAFE_HOME="$(realpath "$HOME" 2>/dev/null || echo "$HOME")"
SAFE_DIR="$(realpath -m "$INSTALL_DIR" 2>/dev/null || echo "$INSTALL_DIR")"
if [[ -n "$SAFE_DIR" && "$SAFE_DIR" != "/" && "$SAFE_DIR" != "$SAFE_HOME" ]]; then
  if [[ -f "$SAFE_DIR/NeedleDrop" || -f "$SAFE_DIR/uninstall.sh" ]]; then
    cd "$SAFE_HOME"
    rm -rf "$SAFE_DIR"
  fi
fi

echo "NeedleDrop has been completely uninstalled. Your downloaded music files were kept."
UNINSTALL
chmod 0755 dist/NeedleDrop/uninstall.sh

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
