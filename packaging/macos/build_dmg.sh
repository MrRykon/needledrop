#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

echo "Building NeedleDrop.app with PyInstaller..."
pyinstaller --noconfirm --clean packaging/needledrop.spec

echo "Signing NeedleDrop.app..."
if [[ -n "${MACOS_SIGN_IDENTITY:-}" ]]; then
  codesign --force --deep --options runtime --timestamp --sign "$MACOS_SIGN_IDENTITY" dist/NeedleDrop.app
else
  # Ad-hoc signature prevents Apple Silicon macOS from reporting the app as "damaged"
  codesign --force --deep --sign - dist/NeedleDrop.app
fi

mkdir -p dist/installer
DMG_PATH="dist/installer/NeedleDrop-macOS.dmg"
rm -f "$DMG_PATH"

STAGE_DIR="$(mktemp -d)"
trap 'rm -rf "$STAGE_DIR"' EXIT

cp -R dist/NeedleDrop.app "$STAGE_DIR/NeedleDrop.app"
ln -s /Applications "$STAGE_DIR/Applications"

# Include a one-click clean uninstaller inside the DMG (preserves downloaded music libraries)
cat > "$STAGE_DIR/Uninstall NeedleDrop.command" <<'UNINSTALL_MAC'
#!/usr/bin/env bash
set -euo pipefail

AUTO_YES=0
if [[ "${1:-}" == "--yes" || "${1:-}" == "-y" ]]; then
  AUTO_YES=1
fi

if [[ "$AUTO_YES" -eq 0 ]]; then
  echo "This will completely remove NeedleDrop.app, settings, caches, logs, preferences, and optional AI stem environment."
  echo "Your downloaded music files will NOT be deleted."
  read -r -p "Proceed with uninstall? [y/N] " ans
  [[ "$ans" =~ ^[Yy]$ ]] || { echo "Cancelled."; exit 0; }
fi

if command -v pkill >/dev/null 2>&1; then
  pkill -x NeedleDrop 2>/dev/null || true
fi

rm -rf "/Applications/NeedleDrop.app" "$HOME/Applications/NeedleDrop.app"
rm -rf "$HOME/Library/Application Support/needledrop"
rm -rf "$HOME/Library/Caches/needledrop"
rm -f "$HOME/Library/Preferences/com.mrrykon.needledrop.plist"

if [[ -d "$HOME/.needledrop" ]]; then
  rm -f "$HOME/.needledrop/settings.json" \
        "$HOME/.needledrop/history.json" \
        "$HOME/.needledrop/config.json" \
        "$HOME/.needledrop/credentials.json" \
        "$HOME/.needledrop/folder_rules.json"
  rmdir "$HOME/.needledrop" 2>/dev/null || true
fi

TMP_BASE="${TMPDIR:-/tmp}"
for pattern in "$TMP_BASE"/nd_stems_* "$TMP_BASE"/needledrop_* /tmp/nd_stems_* /tmp/needledrop_*; do
  if [[ -e "$pattern" && -O "$pattern" ]]; then
    rm -rf "$pattern"
  fi
done

echo "NeedleDrop has been completely uninstalled. Your downloaded music files were kept."
UNINSTALL_MAC
chmod 0755 "$STAGE_DIR/Uninstall NeedleDrop.command"

for attempt in 1 2 3; do
  if hdiutil create \
    -volname "NeedleDrop" \
    -srcfolder "$STAGE_DIR" \
    -ov -format UDZO \
    "$DMG_PATH"; then
    break
  fi
  echo "hdiutil create failed on attempt $attempt; retrying in 3s..."
  rm -f "$DMG_PATH"
  sleep 3
done
test -f "$DMG_PATH"

echo "Created macOS installer: $DMG_PATH"
