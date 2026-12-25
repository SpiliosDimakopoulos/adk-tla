"""Replay one row of fuzz.py with real processes: no wrapper around the store, os._exit instead of an exception.

python repros/replay_case.py <rows.jsonl> <seed> [index among the rows of that seed that have a finding]
Every attempt is a new process. `crash` exits just before the node hands the event over, `ack_lost` as soon as the
caller has received it. Refused, because only a wrapper can do it: `fail` (one append raises, the process lives) and
`crash` before an event that no spec node writes itself (join, workflow, checkpoint, user message)."""
import asyncio
import json
import logging
import os
import subprocess
import sys
import tempfile
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from adk_crash.fuzz import judge, kind_of, leaf, next_input, path_of, runner_for  # noqa: E402
from adk_crash.gen import Reference  # noqa: E402
from adk_crash.sweep import KEY, open_requests, service  # noqa: E402

DIED = 77


class FileLog:
    def __init__(self, path):
        self.path = path

    def append(self, x):
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(x) + "\n")


def child(case_file, db, log, nth_fault):
    logging.disable(logging.CRITICAL)
    row = json.load(open(case_file, encoding="utf-8"))
    spec, faults = row["spec"], row["faults"]
    fault = faults[nth_fault] if nth_fault < len(faults) else None
    path, kind, nth = fault["at"] if fault else ("", "", -1)
    seen, given = Counter(), Counter()

    def hook(p, k):
        if fault and fault["how"] == "crash" and (p, k) == (path, kind):
            given[p, k] += 1
            if given[p, k] == nth + 1:
                os._exit(DIED)

    async def main():
        svc = service(row["backend"], db)
        if await svc.get_session(**KEY) is None:
            await svc.create_session(**KEY)
        ses = await svc.get_session(**KEY)
        # The cut's event is counted from the start of the fuzz case; a pause in between does not reset it.
        async for e in runner_for(spec, row["resumable"], svc, FileLog(log), hook=hook).run_async(user_id="u", session_id="s", **next_input(spec, ses.events)):
            if fault and not e.partial:
                key = path_of(e), kind_of(e)
                if key == (path, kind) and seen[key] == nth and fault["how"] == "ack_lost":
                    os._exit(DIED)
                seen[key] += 1

    asyncio.run(main())
    os._exit(0)


async def stored(backend, db):
    svc = service(backend, db)
    ses = await svc.get_session(**KEY)
    if hasattr(svc, "close"):
        await svc.close()
    return ses


def main():
    if sys.argv[1] == "--child":
        return child(*sys.argv[2:5], int(sys.argv[5]))
    rows = [json.loads(x) for x in open(sys.argv[1], encoding="utf-8")]
    row = [r for r in rows if r["spec"]["seed"] == int(sys.argv[2]) and r["found"]][int(sys.argv[3]) if len(sys.argv) > 3 else 0]
    print("fuzz row:", row["backend"], "resumable", row["resumable"], row["faults"], [x[0] for x in row["found"]])
    own = Reference(row["spec"]).done
    if any(f["how"] == "fail" or f["how"] == "crash" and leaf(f["at"][0]) not in own for f in row["faults"]):
        sys.exit("not replayed: this cut needs a wrapper")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        case, db, log = (os.path.join(d, n).replace("\\", "/") for n in ("case.json", "s.db", "log.jsonl"))
        json.dump(row, open(case, "w", encoding="utf-8"))
        open(log, "w").close()
        fault = 0
        for attempt in range(20):
            p = subprocess.run([sys.executable, __file__, "--child", case, db, log, str(fault)], capture_output=True, text=True, timeout=120)
            tail = p.stderr.strip().splitlines()[-1:] or [""]
            print(f"process {attempt}: exit {p.returncode} {tail[0][:200] if p.returncode not in (0, DIED) else ''}")
            fault += p.returncode == DIED
            ses = asyncio.run(stored(row["backend"], db))
            if p.returncode == 0 and not open_requests(ses.events):
                break
            if p.returncode not in (0, DIED):
                print("the resumed run ends with an error")
                return
        entries = [json.loads(x) for x in open(log, encoding="utf-8")]
        found = judge(Reference(row["spec"]), row["spec"], ses.events, dict(ses.state), entries, not fault)
        print("processes killed:", fault, "of", len(row["faults"]))
        print("after the last process:", json.dumps(found, default=str)[:1500] if found else "no difference from the reference")


main()
