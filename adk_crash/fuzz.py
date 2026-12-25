"""Random workflows (gen.py) through the real Runner: cut the run at one event, reopen the store with a new
service, Runner and Workflow, resume, and compare what is left with the reference interpreter.

python -m adk_crash.fuzz --seeds 0-300 [--avoid early,none] [--backends sqlite,db] [--cuts 5] [--out FILE]
Every row holds the whole case; repros/replay_case.py replays one with real processes."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import random
import re
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

from google.adk import Runner
from google.adk.apps import App, ResumabilityConfig
from google.genai import types

from .gen import Build, Reference, generate, nodes, several_triggers, short
from .sweep import KEY, TIMEOUT, Injected, injected, open_requests, service

CASE_CAP = 200
RESULTS = ("output", "ask")


def leaf(path):
    return re.sub(r"@[^/]*", "", path or "").rsplit("/", 1)[-1]


def path_of(e):
    return (e.node_info.path if e.node_info else "") or ""


def kind_of(e):
    if e.long_running_tool_ids:
        return "ask"
    if e.output is not None or e.actions.route is not None:
        return "output"
    if e.content and e.content.parts:
        return "message"
    return "state" if e.actions.state_delta else "other"


class KeyCut:
    """Fails append_event at the `occurrence`-th event of `kind` from the node at `path`; shadows one instance."""

    def __init__(self, fault):
        self.fault, self.seen, self.keys, self.fired, self.down = fault, Counter(), [], False, False

    def attach(self, svc):
        inner = svc.append_event

        async def append_event(session, event):
            if event.partial:
                return await inner(session=session, event=event)
            if self.down:
                raise Injected("store is gone")
            key = (path_of(event), kind_of(event))
            nth = self.seen[key]
            self.seen[key] += 1
            self.keys.append([*key, nth])
            f = self.fault
            if f and not self.fired and [*key, nth] == f["at"]:
                self.fired, self.down = True, f["how"] != "fail"
                if f["how"] == "ack_lost":
                    await inner(session=session, event=event)
                raise Injected(f"{f['how']} at {f['at']}")
            return await inner(session=session, event=event)

        svc.append_event = append_event


def next_input(spec, events):
    """What the caller sends next: the first message, the answers to open questions, or a plain resume."""
    if not events:
        return dict(new_message=types.UserContent("go"))
    kw = dict(invocation_id=events[0].invocation_id)
    req = open_requests(events)
    if spec["answers"] == "one":
        req = req[:1]
    if req:
        kw["new_message"] = types.Content(role="user", parts=[types.Part(function_response=types.FunctionResponse(
            id=c.id, name=c.name, response={"answer": c.args["message"]})) for c in req])
    return kw


def runner_for(spec, resumable, svc, log, **kw):
    wf = Build(spec, log, **kw).wf
    return Runner(app=App(name="app", root_agent=wf, resumability_config=ResumabilityConfig(is_resumable=resumable)), session_service=svc)


def stopped_early(spec, events, log):
    """Two sets of names: nodes stopped between an event and their result, which ADK will skip, and
    nodes that finished without leaving any event (issue 7666)."""
    known, by_path = nodes(spec["stages"]), {}
    for e in events:
        if leaf(path_of(e)) in known:
            by_path.setdefault(path_of(e), set()).add(kind_of(e))
    done = {p for k, p, _ in log if k == "done"}
    early = {leaf(p) for p, ks in by_path.items() if ks & {"message", "state"} and not ks & set(RESULTS)
             and not (known[leaf(p)]["end"] == "none" and p in done)}
    silent = {leaf(p) for p in done if p not in by_path and leaf(p) in known and known[leaf(p)]["end"] == "none"}
    return early, silent


def half_triggered(spec, log):
    """A resume finds a node that ran for some of its triggers and not yet for the others (several triggers)."""
    ran = Counter(n for n, _ in {(n, p) for k, p, n in log if k == "done"})
    return any(0 < ran[n] < c for n, c in several_triggers(spec["stages"]).items())


def judge(ref, spec, events, state, log, clean):
    """Differences between a finished run and the reference."""
    found, done = [], Counter(n for k, _, n in log if k == "done")
    known = nodes(spec["stages"])
    # An answer is the caller's message; only resumable apps also store it as the node's output. Its successor shows it.
    asks = {n for n in known if known[n]["end"] == "ask"}
    missing = sorted(n for n, c in ref.done.items() if done[n] < c)
    if missing:
        found.append(["node_never_finished", missing])
    extra = sorted(n for n in done if n not in ref.done)
    if extra:
        found.append(["node_should_not_run", extra])
    if clean:
        more = {n: [ref.done[n], done[n]] for n in ref.done if done[n] > ref.done[n] and n not in ref.parents}
        if more:
            found.append(["ran_again_without_fault", more])
    last = {path_of(e): e.output for e in events if e.output is not None}
    got = {}
    for p, v in last.items():
        if leaf(p) in ref.done and leaf(p) not in asks:
            got.setdefault(leaf(p), []).append(short(v))
    diff = {n: [ref.outs.get(n), sorted(got.get(n, []))] for n in ref.done if sorted(got.get(n, [])) != ref.outs.get(n, [])}
    if diff:
        found.append(["outputs_differ", diff])
    if state != ref.state:
        found.append(["state_differs", {k: [ref.state.get(k), state.get(k)] for k in {*ref.state, *state} if ref.state.get(k) != state.get(k)}])
    return found


async def run_case(spec, backend, resumable, faults, path):
    ref, log, found, errors, labels = Reference(spec), [], [], [], set()
    faults, keys, fired, t = list(faults), [], [], time.time()
    cut = KeyCut(faults.pop(0) if faults else None)
    for attempt in range(6 + 2 * ref.asks + 2 * len(faults)):
        svc = service(backend, path)
        if attempt == 0:
            await svc.create_session(**KEY)
        ses = await svc.get_session(**KEY)
        if cut.fired:
            cut = KeyCut(faults.pop(0) if faults else None)
        fresh = not cut.fired
        cut.down = False
        early, silent = stopped_early(spec, ses.events, log)
        labels |= {"skipped"} if early else set()
        labels |= {"7666"} if silent else set()
        labels |= {"triggers"} if half_triggered(spec, log) else set()
        before = len(cut.keys)
        cut.attach(svc)
        runner = runner_for(spec, resumable, svc, log)

        async def drive():
            async for _ in runner.run_async(user_id="u", session_id="s", **next_input(spec, ses.events)):
                pass

        err = None
        try:
            await asyncio.wait_for(drive(), TIMEOUT)
        except Exception as e:  # noqa: BLE001
            err = e
        keys += cut.keys[before:]
        hit = cut.fired and fresh
        if hit:
            fired.append(cut.fault)
        errors.append(None if err is None else f"{type(err).__name__}: {str(err)[:160]}")
        if err is not None and not injected(err):
            found.append(["unexpected_error", errors[-1]])
        if err is None and hit:
            found.append(["fault_not_reported", cut.fault])
        check = service(backend, path)
        ses = await check.get_session(**KEY)
        for s in (svc, check):
            if hasattr(s, "close"):
                await s.close()
        if err is None and not open_requests(ses.events):
            found += judge(ref, spec, ses.events, dict(ses.state), log, not fired)
            break
        if (err is not None and not injected(err)) or time.time() - t > CASE_CAP:
            break
    else:
        found.append(["never_completes", errors[-1]])
    label = None if not found else "+".join(sorted(labels)) or "UNLABELLED"
    return dict(spec=spec, backend=backend, resumable=resumable, faults=fired, label=label, found=found, errors=errors,
                attempts=len(errors), secs=round(time.time() - t, 1)), keys


def quiet():
    logging.disable(logging.CRITICAL)
    sys.stderr = open(os.devnull, "w")


def seed_job(args):
    quiet()
    seed, avoid, backends, cuts = args
    spec, rows, r = generate(seed, avoid), [], random.Random(f"cuts{seed}")
    backend, resumable = r.choice(backends), r.random() < .5
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        def one(i, faults):
            try:
                return asyncio.run(run_case(spec, backend, resumable, faults, os.path.join(d, f"{i}.db").replace("\\", "/")))
            except Exception as e:  # noqa: BLE001  a bug of ours must not look like a pass
                return dict(spec=spec, backend=backend, resumable=resumable, faults=faults, label="HARNESS",
                            found=[["harness_error", f"{type(e).__name__}: {str(e)[:300]}"]], errors=[], attempts=0, secs=0), []

        row, keys = one(0, [])
        rows.append(row)
        if row["found"] or not keys:
            return rows  # the graph is wrong without any fault: its cuts would only repeat that
        for i, at in enumerate(r.sample(keys, min(cuts, len(keys)))):
            faults = [dict(at=at, how=r.choice(("crash", "crash", "ack_lost", "fail")))]
            if r.random() < .3:
                faults.append(dict(at=r.choice(keys), how=r.choice(("crash", "ack_lost", "fail"))))
            rows.append(one(i + 1, faults)[0])
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default="0-100", help="first-last, last not included")
    ap.add_argument("--avoid", default="", help="early: no event before the result; none: no node without a result; multi: joins only")
    ap.add_argument("--backends", default="sqlite,db")
    ap.add_argument("--cuts", type=int, default=5)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--out", default="fuzz.jsonl")
    a = ap.parse_args()
    lo, hi = map(int, a.seeds.split("-"))
    avoid, t, tally, n, shown = tuple(filter(None, a.avoid.split(","))), time.time(), Counter(), 0, Counter()
    with open(a.out, "a", encoding="utf-8", newline="\n") as f, ProcessPoolExecutor(a.workers) as ex:
        for rows in ex.map(seed_job, ((s, avoid, a.backends.split(","), a.cuts) for s in range(lo, hi))):
            for row in rows:
                f.write(json.dumps(row, default=str) + "\n")
                n += 1
                if row["found"]:
                    key = (row["label"], "+".join(sorted({x[0] for x in row["found"]})), "cut" if row["faults"] else "clean")
                    tally[key] += 1
                    if (avoid or row["label"] in ("UNLABELLED", "HARNESS")) and shown[key] < 5:
                        shown[key] += 1
                        print("HIT seed", row["spec"]["seed"], key, json.dumps(row["faults"]), json.dumps(row["found"], default=str)[:400], flush=True)
            f.flush()
    print(f"{hi - lo} graphs, {n} cases, {sum(tally.values())} with a finding, {time.time() - t:.0f}s")
    for k, c in sorted(tally.items(), key=str):
        print(f"{c:6} {' | '.join(k)}")


if __name__ == "__main__":
    main()
