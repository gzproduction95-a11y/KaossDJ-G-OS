#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
mkdir -p t59/proof
for item in "$@"; do
    case "$item" in
        delta) set -- build59;;
        base) set -- releasecheck midi mcu beat stress six chain replay extra;;
        accept) set -- releasecheck snap probe recovery read package;;
        held) set -- held54 combo timing assign;;
        host_panel) set -- host_panel "$PWD/t59/staging/KaossDJ-G-2.0.2/kantrol.app/Contents/Resources/Monitor.pyz";;
        *) set -- "$item";;
    esac
    log="t59/proof/$item.log"
    bash t59/env.sh "$@" > "$log" 2>&1 || { tail -15 "$log"; exit 1; }
    printf "%s " "$item"; tail -1 "$log"
done
