#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
work="$1"
stage="$PWD/t60/staging/KaossDJ-G-2.0.3"
app="$work/kaossdj-kantrol.app"
test "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$app/Contents/Info.plist")" = local.kaossdj.droptest203
test ! -f "$work/KaossDJ-G_OS203.vsb"
"$app/Contents/MacOS/kaossdj-kantrol" "$stage" external
cp "$stage/"*.vsb "$stage/"*.bin "$stage/Installation.md" "$work/"
"$app/Contents/MacOS/kaossdj-kantrol" "$work" adjacent
