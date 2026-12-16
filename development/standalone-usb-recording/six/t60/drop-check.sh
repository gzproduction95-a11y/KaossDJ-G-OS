#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
src=../../modern-updater/source
stage="$PWD/t60/staging/KaossDJ-G-2.0.3"
work=$(mktemp -d "${TMPDIR:-/tmp}/dropcheck.XXXXXX")
echo "$work"
app="$work/kaossdj-kantrol.app"
cp -R "$stage/kaossdj-kantrol.app" "$app"
/usr/libexec/PlistBuddy -c 'Set :CFBundleIdentifier local.kaossdj.droptest203' "$app/Contents/Info.plist"
xcrun swiftc -parse-as-library -module-cache-path "$work/cache" -D PREVIEW "$src"/{UpdateProtocol,MacMIDI,FlashPlan,DSPInstall,FirmwareFiles,UpdaterGUI,StudioModel,Console,Localization}.swift t60/PreviewDrop.swift -o "$work/preview"
mv "$work/preview" "$app/Contents/MacOS/kaossdj-kantrol"
codesign --force --sign - "$app"
bash t60/drop-run.sh "$work"
