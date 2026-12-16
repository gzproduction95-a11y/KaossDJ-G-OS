#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
unset PYTHONOPTIMIZE
PY=${KDJ_PY:-/opt/homebrew/bin/python3.12}
export PYTHONPATH="${KDJ_DEPS:-/tmp/kaoss-bridge.LT6BqjFs/deps}${PYTHONPATH:+:$PYTHONPATH}"
"$PY" - <<'PY'
from envlab import ROOT
from hashlib import sha256
import csv
for pattern,h in [('*.vsb','0b99a7ea7f8657624edcb316bab9d6f408e1c3ab02b5916800f02c569edd4a42'),('*.bin','c7c1d93ccba8db04cba619cb272d9eb63c78a6bca2b77cb3157f382019331b4a')]:
    p,=(ROOT/'固件交付/KDP8-R10.3').glob(pattern)
    assert sha256(p.read_bytes()).hexdigest()==h
with open('edges.csv') as f:
    assert [list(map(int,r[:3])) for r in csv.reader(f)]==[[p,352,512] for p in range(66,87)]
print("PASS R10.3 SHA-256 and cached onset measurements")
PY
for f in transport.py monitor.py replay.py check_controls.py check_bpm.py uart_audit.py aux_wire.py check_join.py check_refresh.py aux_receive.py resource_model.py mixed_cpus.py; do
    echo "$f"
    "$PY" "$f"
done
if [[ "${1:-}" == "--render" ]]; then
    "$PY" render_edges.py
fi
