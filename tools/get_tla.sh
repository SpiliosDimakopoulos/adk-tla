#!/usr/bin/env bash
# Fetch tla2tools.jar v1.7.4, the last fixed release (v1.8.0 is a rolling tag), and check its sha256.
# The .out files in results/tlc came from a v1.8.0 build; the verdicts are the same.
cd "$(dirname "$0")"
URL=https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar
if ! test -s tla2tools.jar; then
  curl -fsSL -o tla2tools.jar.tmp "$URL" && mv tla2tools.jar.tmp tla2tools.jar || { rm -f tla2tools.jar.tmp; exit 1; }
fi
got=$(sha256sum tla2tools.jar | cut -d' ' -f1)
want=$(cat tla2tools.sha256)
if [ "$got" != "$want" ]; then
  echo "tla2tools.jar sha256 $got does not match pinned $want" >&2
  exit 1
fi
echo "tla2tools.jar ok ($got)"
