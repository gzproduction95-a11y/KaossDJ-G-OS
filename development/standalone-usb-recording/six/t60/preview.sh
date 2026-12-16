#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
src=../../modern-updater/source
stage=t60/staging/KaossDJ-G-2.0.3
work=$(mktemp -d "${TMPDIR:-/tmp}/preview.XXXXXX")
out="$PWD/t60/proof"
mkdir -p "$out"
app="$work/kaossdj-kantrol.app"
cp -R "$stage/kaossdj-kantrol.app" "$app"
cp "$stage/"*.vsb "$stage/"*.bin "$work/"
/usr/libexec/PlistBuddy -c 'Set :CFBundleIdentifier local.kaossdj.preview203' "$app/Contents/Info.plist"
xcrun swiftc -parse-as-library -module-cache-path "$work/cache" -D PREVIEW "$src"/{UpdateProtocol,MacMIDI,FlashPlan,DSPInstall,FirmwareFiles,UpdaterGUI,StudioModel,Console,Localization}.swift t60/PreviewName.swift -o "$work/preview"
mv "$work/preview" "$app/Contents/MacOS/kaossdj-kantrol"
codesign --force --sign - "$app"
"$app/Contents/MacOS/kaossdj-kantrol" "$out"
