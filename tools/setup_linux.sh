#!/bin/bash
# Virtualenvs beside the repo: rel (the latest release), main (a pinned commit), and the two releases
# whose known bugs adk_crash/known_bugs.py looks for.
set -e
cd "$(dirname "$0")/.."
MAIN=${ADK_MAIN:-b970fc97097595c0849651cddedab5bc8738089a}
mk() { [ -x ../venv-$1/bin/python ] || { python3 -m venv ../venv-$1 && ../venv-$1/bin/pip -q install "$2" sqlalchemy aiosqlite greenlet pytest; }; }
mk rel "google-adk==2.17.1" &
mk 2.13.0 "google-adk==2.13.0" &
mk 2.14.0 "google-adk==2.14.0" &
mk main "google-adk @ git+https://github.com/google/adk-python@$MAIN" &
wait
for v in rel main 2.13.0 2.14.0; do ../venv-$v/bin/python -c "import google.adk.version as v; print('$v', v.__version__)"; done
