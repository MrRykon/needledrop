#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT_DIR"

echo "Building NeedleDrop.app with PyInstaller..."
pyinstaller --noconfirm --clean packaging/needledrop.spec

mkdir -p dist/installer
DMG_PATH="dist/installer/NeedleDrop-macOS.dmg"
rm -f "$DMG_PATH"

STAGE_DIR="$(mktemp -d)"
trap 'rm -rf "$STAGE_DIR"' EXIT

cp -R dist/NeedleDrop.app "$STAGE_DIR/NeedleDrop.app"
ln -s /Applications "$STAGE_DIR/Applications"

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
