#!/bin/bash
# The volume run on a Linux server. usage: volume.sh <graphs per setting>
cd "$(dirname "$0")/.."
N=$1 C=$(nproc) O=results/fuzz; mkdir -p $O
bash tools/setup_linux.sh || exit 1
for b in 7618 7905; do for v in 2.13.0 2.14.0 rel; do ../venv-$v/bin/python -m adk_crash.known_bugs $b; done; done >$O/known_bugs.txt 2>$O/known_bugs.err
part() { bash tools/fuzz_parts.sh ../venv-$1/bin/python $O/$2 "${@:3}" >$O/$2.txt 2>&1; echo "$2 done $(date +%T)"; }
# Known bugs: graphs that fail on the release with the bug and pass on 2.17.1.
part 2.13.0 known_bugs-213 0 600 $C --cuts 0 --avoid early,none
part 2.14.0 known_bugs-214 0 600 $C --cuts 0 --avoid early,none
part rel known_bugs-rel 0 600 $C --cuts 0 --avoid early,none
# Hunting: the known shapes are switched off, so anything found is something else.
part main hunt-main 100000 $((100000 + N)) $C --cuts 6 --avoid early,none,multi
part rel hunt-rel 100000 $((100000 + N / 3)) $C --cuts 6 --avoid early,none,multi
# Everything on: how often the known shapes bite.
part main all-main 200000 $((200000 + N / 3)) $C --cuts 6
