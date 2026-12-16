#!/bin/sh
set -eu
if [ "$#" -ne 3 ]; then
    echo 'Usage: sh sign-release.sh recording|paired-recording|standalone-spi EXPECTED_SHA256 DELIVERED.vsb' >&2
    exit 2
fi
base=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
build=$(mktemp -d)
trap 'rm -rf "$build"' EXIT
xcrun swiftc -parse-as-library -module-cache-path "$build/cache" \
    "$base/source/UpdateProtocol.swift" "$base/source/SignRelease.swift" -o "$build/sign-release"
"$build/sign-release" "$base/.release-signing/ed25519.key" "$@"
