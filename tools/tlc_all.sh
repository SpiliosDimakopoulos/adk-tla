#!/usr/bin/env bash
# Every cfg, four at a time, into results/tlc/ (or the folder given), then one verdict line for each.
cd "$(dirname "$0")/.."; out=${1:-results/tlc}; mkdir -p "$out"
bash tools/get_tla.sh || exit 1
printf '%s\n' spec/*.cfg | xargs -P 4 -I{} sh -c 'n=$(basename {} .cfg); bash tools/run_tlc.sh {} "'"$out"'/$n.out" || echo "$n: broken run"' || exit 1
for c in spec/*.cfg; do n=$(basename "$c" .cfg)
  echo "$n: $(grep -hoE 'Invariant [A-Za-z0-9]+ is violated|Temporal properties were violated|No error has been found' "$out/$n.out" | sort | tr '\n' ' ')"
done | tee "$out/verdicts.txt"
