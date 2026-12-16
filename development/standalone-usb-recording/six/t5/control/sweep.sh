#!/bin/bash
set -eu
cd "$(dirname "$0")"
for item in 'native verify.py' 'repeat verify.py --warm --rate 44100' 'rolling test_rolling.py' 'queue -m t5.panel.dsp.check_controller' 'extended verify.py --frames 8192 14 15 24 63 73 78 79 81 84 85 86' ; do
    name=${item%% *}
    bash env.sh ${item#* } > "../proof/$name.log" 2>&1
    echo "$name done"
    tail -1 "../proof/$name.log"
done
