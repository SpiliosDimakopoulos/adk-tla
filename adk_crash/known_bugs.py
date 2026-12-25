"""Two ADK bugs that are fixed today, as fuzzer cases. Nothing is cut or killed in them.

usage: <python with that ADK> -m adk_crash.known_bugs 7618|7905

The fuzzer must flag 7618 on 2.13.0 and 7905 on 2.14.0, and neither on the latest release.
"""
import asyncio
import os
import sys
import tempfile

import google.adk.version as version

from .fuzz import run_case


def n(name, end="out"):
    return dict(t="node", name=name, end=end, early=[], cstate=False, fail=False)


def par(merge, *branches):
    return dict(t="par", merge=merge, name="j", mid=None, branches=list(branches))


SPECS = {
    "7618": dict(limit=1, answers="all", stages=[
        par("join", [dict(t="loop", body=[n("q", "ask")], dec=n("dec"), laps=2), n("e")], [n("s1"), n("s2"), n("s3")]), n("z")]),
    "7905": dict(limit=None, answers="all", stages=[par("gather", [n("b")], [n("c")]), n("q", "ask"), n("z")]),
}

if __name__ == "__main__":
    for resumable in (False, True):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            row, _ = asyncio.run(run_case(SPECS[sys.argv[1]], "sqlite", resumable, [], os.path.join(d, "t.db").replace("\\", "/")))
        print(version.__version__, sys.argv[1], "resumable", resumable, row["label"], str(row["found"])[:260], flush=True)
