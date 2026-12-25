#!/bin/bash
# fuzz.py over a seed range in parts that run at once. usage: fuzz_parts.sh <python> <out prefix> <first> <last> <parts> [fuzz options]
cd "$(dirname "$0")/.."
py=$1 out=$2 lo=$3 hi=$4 n=$5; shift 5
rm -f $out.*.jsonl
for ((i = 0; i < n; i++)); do
  "$py" -m adk_crash.fuzz --seeds $((lo + (hi - lo) * i / n))-$((lo + (hi - lo) * (i + 1) / n)) --workers 1 --out $out.$i.jsonl "$@" >$out.$i.txt 2>&1 &
done; wait
grep -h HIT $out.*.txt | cut -c1-600
cat $out.*.jsonl | "$py" -c "
import collections, json, sys
rows = [json.loads(l) for l in sys.stdin]
c = collections.Counter((r['label'], '+'.join(sorted({x[0] for x in r['found']})), 'cut' if r['faults'] else 'clean') for r in rows if r['found'])
print(len(rows), 'cases,', len({r['spec']['seed'] for r in rows}), 'graphs,', sum(c.values()), 'with a finding,', 'slowest', max(r['secs'] for r in rows), 's')
for k, v in sorted(c.items()): print(f'{v:6}', *k, sep=' | ')"
