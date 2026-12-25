"""Cut one append_event of a run through the real Runner, reopen the store with a new service, Runner and
Workflow, resume, and compare with a hand-written expectation and with the run that was not cut.

python -m adk_crash.sweep [--graphs a,b] [--faults none,crash,fail,ack_lost] [--backends sqlite,db] [--out FILE]
fail: this append raises once.  crash: it raises and so does every later one.  ack_lost: stored, then as crash."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

from google.adk import Runner
from google.adk.apps import App, ResumabilityConfig
from google.adk.sessions import DatabaseSessionService
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.genai import types

from .graphs import GRAPHS

KEY = dict(app_name="app", user_id="u", session_id="s")
MAX_ATTEMPTS, TIMEOUT = 8, 25  # the replay barrier gives up after 15 s


class Injected(OSError):
    pass


class Cut:
    """Shadows append_event on one service instance; nothing in ADK is patched."""

    def __init__(self, svc, kind, nth):
        self.kind, self.nth, self.n, self.down, self.fired = kind, nth, 0, False, False
        inner = svc.append_event

        async def append_event(session, event):
            if event.partial:
                return await inner(session=session, event=event)
            if self.down:
                raise Injected("store is gone")
            i, self.n = self.n, self.n + 1
            if i == self.nth and self.kind != "none":
                self.fired, self.down = True, self.kind != "fail"
                if self.kind == "ack_lost":
                    await inner(session=session, event=event)
                raise Injected(f"{self.kind} at append {i}")
            return await inner(session=session, event=event)

        svc.append_event = append_event


def service(backend, path):
    return DatabaseSessionService(f"sqlite+aiosqlite:///{path}") if backend == "db" else SqliteSessionService(path)


def open_requests(events):
    asked, answered = [], set()
    for e in events:
        for p in (e.content.parts if e.content and e.content.parts else []):
            if p.function_call and p.function_call.id in (e.long_running_tool_ids or ()):
                asked.append(p.function_call)
            if p.function_response:
                answered.add(p.function_response.id)
    return [c for c in asked if c.id not in answered]


def finished_paths(events):
    return {e.node_info.path for e in events if e.node_info and e.node_info.path and (e.output is not None or e.actions.route is not None)}


def injected(e):
    seen = set()
    while e is not None and id(e) not in seen:
        if isinstance(e, Injected) or any(injected(x) for x in getattr(e, "exceptions", ())):
            return True
        seen.add(id(e))
        e = e.__cause__ or e.__context__
    return False


async def run_case(graph, backend, resumable, kind, nth, path):
    log, found, errors, cut, appends = [], [], [], None, 0
    obs = {}
    for attempt in range(MAX_ATTEMPTS):
        svc = service(backend, path)
        g = GRAPHS[graph](log)
        if attempt == 0:
            await svc.create_session(**KEY)
            cut = Cut(svc, kind, nth)
        elif cut.kind != "none" and not cut.fired:
            cut = Cut(svc, kind, nth - cut.n)  # keep counting across pauses
        ses = await svc.get_session(**KEY)
        stored = finished_paths(ses.events)
        if not ses.events:
            kw = dict(new_message=types.UserContent("go"))
        else:
            kw = dict(invocation_id=ses.events[0].invocation_id)
            req = open_requests(ses.events)
            if req:
                kw["new_message"] = types.Content(role="user", parts=[types.Part(function_response=types.FunctionResponse(
                    id=c.id, name=c.name, response={"answer": c.id})) for c in req])
        runner = Runner(app=App(name="app", root_agent=g.wf, resumability_config=ResumabilityConfig(is_resumable=resumable)), session_service=svc)
        mark, err, fired0 = len(log), None, cut.fired

        async def drive():
            async for _ in runner.run_async(user_id="u", session_id="s", **kw):
                pass

        try:
            await asyncio.wait_for(drive(), TIMEOUT)
        except Exception as e:  # noqa: BLE001
            err = e
        errors.append(None if err is None else f"{type(err).__name__}: {str(err)[:140]}")
        if err is not None and not injected(err):
            found.append(("unexpected_error", errors[-1]))
        if err is None and cut.fired and not fired0:
            found.append(("fault_not_reported", f"append {nth}"))
        again = sorted({n for k, p, n in log[mark:] if k == "start" and p in stored and n not in g.reruns})
        if again:
            found.append(("finished_node_ran_again", again))
        check = service(backend, path)
        ses = await check.get_session(**KEY)
        for s in (svc, check):
            if hasattr(s, "close"):
                await s.close()
        if err is None and not open_requests(ses.events):
            done = Counter(n for k, _, n in log if k == "done")
            skipped = sorted(n for n, c in g.expected.items() if done[n] < c)
            if skipped:
                found.append(("node_never_finished", skipped))
            if kind == "none" and dict(done) != g.expected:
                found.append(("counts_differ_without_fault", dict(done)))
            last = [e.output for e in ses.events if e.output is not None]
            obs = {"final": last[-1] if last else None, "state": dict(ses.state)}
            break
        if err is not None and not injected(err):
            break
    else:
        found.append(("never_completes", errors[-1]))
    appends = cut.n
    return {"graph": graph, "backend": backend, "resumable": resumable, "kind": kind, "nth": nth, "fired": cut.fired,
            "appends": appends, "stored": len(ses.events), "found": found, "errors": errors, **obs}


def job(args):
    logging.disable(logging.CRITICAL)
    sys.stderr = open(os.devnull, "w")
    graph, backend, resumable, kinds = args
    out, base = [], None
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        def one(kind, nth):
            return asyncio.run(run_case(graph, backend, resumable, kind, nth, os.path.join(d, f"{kind}{nth}.db").replace("\\", "/")))

        base = one("none", 0)
        out.append(base)
        for kind in kinds:
            nth = 0
            while kind != "none" and "final" in base and nth < 200:
                r = one(kind, nth)
                if not r["fired"]:
                    break
                for k in ("final", "state"):
                    if k in r and r[k] != base[k]:
                        r["found"].append((k + "_differs", [base[k], r[k]]))
                out.append(r)
                nth += 1
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--graphs", default=",".join(GRAPHS))
    ap.add_argument("--faults", default="none,crash,fail,ack_lost")
    ap.add_argument("--backends", default="sqlite,db")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--out")
    a = ap.parse_args()
    jobs = [(g, b, r, a.faults.split(",")) for g in a.graphs.split(",") for b in a.backends.split(",") for r in (False, True)]
    t, rows = time.time(), []
    with ProcessPoolExecutor(a.workers) as ex:
        for rs in ex.map(job, jobs):
            rows += rs
    sig = {}
    for r in rows:
        for name, detail in r["found"]:
            sig.setdefault((r["graph"], name, r["kind"]), []).append((r["nth"], r["backend"], r["resumable"], detail))
    print(f"{len(rows)} cases, {sum(bool(r['found']) for r in rows)} with a finding, {time.time() - t:.0f}s")
    for (g, name, kind), hits in sorted(sig.items()):
        print(f"{g:18} {name:28} {kind:9} x{len(hits):<3} at {sorted({h[0] for h in hits})} e.g. {json.dumps(hits[0][3], default=str)[:230]}")
    if a.out:
        with open(a.out, "w", encoding="utf-8", newline="\n") as f:
            for r in rows:
                f.write(json.dumps(r, default=str) + "\n")


if __name__ == "__main__":
    main()
