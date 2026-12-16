set -eu
p="${PYTHON:-/opt/homebrew/bin/python3.12}"
"$p" -B verify.py 796 0 81 178 231 232 307 310 311 > flux.log
"$p" -B stream.py 0 24 64 184 -184 232 -232 307 308 309 310 311 312 > stream.log
"$p" -B profile_bf.py > perf.log
"$p" -B route.py > route.log
