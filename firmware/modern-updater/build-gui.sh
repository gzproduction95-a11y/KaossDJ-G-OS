#!/bin/sh
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

name='KAOSS DJ 刷机工具.app'
app="$tmp/$name"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp source/GUI-Info.plist "$app/Contents/Info.plist"
cp ../official/KaossDJ_v0106.vsb \
   ../standalone-usb-recording/KaossDJ_1.06_Standalone_Master_48k_ReturnStatus_OFFLINE.vsb \
   ../standalone-usb-recording/KaossDJ_1.06_Standalone_SSI0_48k_DIAGNOSTIC.vsb \
   ../standalone-usb-recording/KaossDJ_1.06_Standalone_SPI_Early_Registers_OFFLINE.vsb \
   "$app/Contents/Resources/"
chmod 644 "$app/Contents/Resources/"*.vsb

for arch in arm64 x86_64; do
    xcrun swiftc -target "$arch-apple-macos12.0" -module-cache-path "$tmp/cache" -O -parse-as-library \
        source/UpdateProtocol.swift source/MacMIDI.swift source/FlashPlan.swift source/UpdaterGUI.swift \
        -o "$tmp/updater-$arch"
done
xcrun lipo -create "$tmp/updater-arm64" "$tmp/updater-x86_64" -output "$app/Contents/MacOS/KaossDJUpdater"
codesign --force --sign - "$app"
codesign --verify --strict "$app"

if [ -e "$name" ]; then
    mv "$name" "$tmp/previous.app"
fi
if ! mv "$app" "$name"; then
    if [ -e "$tmp/previous.app" ]; then mv "$tmp/previous.app" "$name"; fi
    exit 1
fi
printf '已构建 %s/%s\n' "$PWD" "$name"
