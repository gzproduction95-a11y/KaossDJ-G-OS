#!/bin/sh
set -eu
cd "$(dirname "$0")"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

product=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleName' source/GUI-Info.plist)
name="$product.app"
destination=${1:-.}
mkdir -p "$destination"
destination=$(cd "$destination" && pwd)
app="$tmp/$name"
mkdir -p "$app/Contents/MacOS"
cp source/GUI-Info.plist "$app/Contents/Info.plist"

resources="$app/Contents/Resources"
mkdir -p "$resources" "$tmp/Studio.iconset"
mkdir -p "$resources/en.lproj" "$resources/zh-Hans.lproj"
for language in en zh-Hans; do
    printf 'CFBundleDisplayName = "%s";\nCFBundleName = "%s";\n' "$product" "$product" > "$resources/$language.lproj/InfoPlist.strings"
done
python3 source/PackMonitor.py "$resources"
/usr/bin/python3 -IB "$resources/Monitor.pyz" selftest
xcrun swiftc -module-cache-path "$tmp/cache" source/StudioIcon.swift -o "$tmp/draw"
"$tmp/draw" "$tmp/Studio.iconset"
python3 source/MakeIcon.py "$tmp/Studio.iconset" "$resources/Studio.icns"
for arch in arm64 x86_64; do
    xcrun swiftc -target "$arch-apple-macos12.0" -module-cache-path "$tmp/cache" -O -parse-as-library \
        source/UpdateProtocol.swift source/MacMIDI.swift source/FlashPlan.swift source/DSPInstall.swift source/FirmwareFiles.swift source/UpdaterGUI.swift source/StudioModel.swift source/Console.swift source/Localization.swift \
        -o "$tmp/updater-$arch"
done
xcrun lipo -create "$tmp/updater-arm64" "$tmp/updater-x86_64" -output "$app/Contents/MacOS/$product"
codesign --force --sign - "$app"
codesign --verify --strict "$app"

output="$destination/$name"
if [ -e "$output" ]; then
    mv "$output" "$tmp/previous.app"
fi
if ! mv "$app" "$output"; then
    if [ -e "$tmp/previous.app" ]; then mv "$tmp/previous.app" "$output"; fi
    exit 1
fi
printf '已构建 %s\n' "$output"
