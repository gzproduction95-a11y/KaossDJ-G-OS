#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
mkdir -p t60/proof
for item in "$@"; do
    case "$item" in
        delta) set -- build60;;
        base) set -- releasecheck midi mcu beat stress six chain replay extra;;
        accept) set -- releasecheck snap probe recovery read package;;
        held) set -- held54 combo timing assign;;
        host_panel) set -- host_panel "$PWD/t60/staging/KaossDJ-G-2.0.3/kaossdj-kantrol.app/Contents/Resources/Monitor.pyz";;
        *) set -- "$item";;
    esac
    log="t60/proof/$item.log"
    bash t60/env.sh "$@" > "$log" 2>&1 || { tail -15 "$log"; exit 1; }
    printf "%s " "$item"; tail -1 "$log"
done
