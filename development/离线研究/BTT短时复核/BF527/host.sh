set -eu
${PYTHON:-python3} -B test.py build score > build/score.txt
clang -O2 -fsanitize=undefined -fno-sanitize-recover=all holdout.c -o build/hold
build/hold > holdout.csv
${PYTHON:-python3} -B metrics.py
