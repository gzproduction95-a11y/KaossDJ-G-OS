#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
mkdir -p t61/proof
release=${KDJ_RELEASE:-"$PWD/t61/staging/KaossDJ-G-2.0.4"}
for item in "$@"; do
    case "$item" in
        delta) set -- build61;;
        base) set -- releasecheck midi mcu beat stress six chain replay extra;;
        accept) set -- releasecheck snap probe recovery read package;;
        held) set -- held54 combo timing assign;;
        install61) set -- install61 "$release";;
        host_panel) set -- host_panel "$release/kaossdj-kantrol.app/Contents/Resources/Monitor.pyz";;
        *) set -- "$item";;
    esac
    log="t61/proof/$item.log"
    bash t61/env.sh "$@" > "$log" 2>&1 || { tail -15 "$log"; exit 1; }
    printf "%s " "$item"; tail -1 "$log"
done
