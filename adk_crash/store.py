"""Session-service checks below the Runner: faults at every driver call of one append_events, and timestamps that tie.

python -m adk_crash.store [--backends sqlite,db] [--parts before,after,cancel,ties,clock]
Contract (base_session_service.py, append_events): "must store all of the events or none of them, in order".
Faults are raised by aiosqlite's Connection._execute, the one call both services use to reach the database."""
from __future__ import annotations

import argparse
import asyncio
import os
import sqlite3
import tempfile
import time
from collections import Counter

import aiosqlite
from google.adk.events import Event, EventActions
from google.adk.errors._stale_session_error import StaleSessionError
from google.genai import types

from .sweep import KEY, service

ORIG = aiosqlite.core.Connection._execute


class Driver:
    """Counts driver calls while armed; the nth one fails: before it runs, after it ran, or as a cancellation."""

    def __init__(self, nth=-1, kind="before"):
        self.nth, self.kind, self.n, self.names, self.fired = nth, kind, 0, [], False

    def __enter__(self):
        me = self

        async def _execute(conn, fn, *a, **k):
            i, me.n = me.n, me.n + 1
            me.names.append(getattr(fn, "__name__", str(fn)))
            if i != me.nth:
                return await ORIG(conn, fn, *a, **k)
            me.fired = True
            if me.kind == "after":
                await ORIG(conn, fn, *a, **k)
            raise asyncio.CancelledError() if me.kind == "cancel" else sqlite3.OperationalError("disk I/O error")

        aiosqlite.core.Connection._execute = _execute
        return self

    def __exit__(self, *exc):
        aiosqlite.core.Connection._execute = ORIG


def ev(text, ts, **delta):
    return Event(author="u", invocation_id="i", timestamp=ts, actions=EventActions(state_delta=delta),
                 content=types.Content(role="user", parts=[types.Part(text=text)]))


def view(s):
    """What a caller can see: texts in order, and state without temp keys."""
    return [e.content.parts[0].text for e in s.events], {k: v for k, v in s.state.items() if not k.startswith("temp:")}


async def fresh(backend, path):
    svc = service(backend, path)
    try:
        return view(await svc.get_session(**KEY))
    finally:
        await svc.close()


async def one_fault(backend, nth, kind):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        path = os.path.join(d, "s.db")
        svc = service(backend, path)
        s = await svc.create_session(**KEY)
        t = time.time()
        await svc.append_event(s, ev("e0", t, a=0))
        before = view(s)
        batch = [ev("e1", t + 1, **{"a": 1, "user:u": 1, "temp:t": 1}), ev("e2", t + 2, **{"b": 2, "app:x": 1})]
        after = (["e0", "e1", "e2"], {"a": 1, "b": 2, "user:u": 1, "app:x": 1})
        if "append_events" not in type(svc).__dict__:  # the default: one append per event, so all-or-none holds per event
            batch, after = [ev("e1", t + 1, **{"a": 1, "b": 2, "user:u": 1, "app:x": 1, "temp:t": 1})], (["e0", "e1"], after[1])
        err = None
        with Driver(nth, kind) as drv:
            try:
                await svc.append_events(s, batch)
            except (Exception, asyncio.CancelledError) as e:
                err = type(e).__name__
        if not drv.fired:
            await svc.close()
            return None
        bad, mem, store = [], view(s), await fresh(backend, path)
        if store not in (before, after):
            bad.append(f"stored in part: {store}")
        if err and mem != before:
            bad.append(f"error raised, session changed: {mem}")
        if err and "temp:t" in s.state:
            bad.append("error raised, temp state applied")
        if not err and (mem != after or store != after):
            bad.append(f"no error, but memory {mem} store {store}")
        retry = "-"
        if err:  # the documented recovery: the same events sent again
            try:
                await svc.append_events(s, batch)
                retry = "ok"
            except Exception as e:
                retry = type(e).__name__
            store2 = await fresh(backend, path)
            if store2 != after:
                bad.append(f"after the retry ({retry}): {store2}")
            if store == before and retry != "ok":
                bad.append(f"nothing was stored, retry refused: {retry}")
        await svc.close()
        return drv.names[nth], "stored" if store == after else "not stored", err, retry, bad


async def faults(backend, kinds):
    c, findings, slow, t0 = Counter(), [], (0,), time.time()
    for kind in kinds:
        nth = 0
        while (r := await one_fault(backend, nth, kind)) is not None:
            c[(kind, r[1], str(r[2]), r[3])] += 1
            slow = max(slow, (round(time.time() - t0, 1), kind, nth, r[0]))
            t0 = time.time()
            findings += [(kind, nth, r[0], b) for b in r[4]]
            nth += 1
    print(f"{backend}: {sum(c.values())} faults, {len(findings)} findings, slowest {slow}", flush=True)
    for k, v in sorted(c.items()):
        print(f"  {v:4}", " | ".join(k))
    for f in findings:
        print("  FINDING", *f)


async def ties(backend, n=60):
    """Two events of equal timestamp in one call; then a stale writer whose rival's event ties with the last one."""
    swapped = missed = 0
    for i in range(n):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            path, t = os.path.join(d, "s.db"), time.time()
            svc = service(backend, path)
            s = await svc.create_session(**KEY)
            await svc.append_events(s, [ev("first", t), ev("second", t)])
            swapped += (await fresh(backend, path))[0] != ["first", "second"]
            if i < 20:
                one, two = await svc.get_session(**KEY), await svc.get_session(**KEY)
                await svc.append_event(one, ev("rival", t))
                try:
                    await svc.append_event(two, ev("stale", t + 1))
                    missed += 1
                except StaleSessionError:
                    pass
            await svc.close()
    print(f"{backend}: equal timestamps: reloaded in another order {swapped} of {n}; stale writer accepted {missed} of 20")


async def clock(backend, n=60):
    """No timestamp set by us: events get ADK's own, one append after the other."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        path = os.path.join(d, "s.db")
        svc = service(backend, path)
        s = await svc.create_session(**KEY)
        for i in range(n):
            await svc.append_event(s, Event(author="u", invocation_id="i", content=types.Content(
                role="user", parts=[types.Part(text=str(i))])))
        got = (await fresh(backend, path))[0]
        ts = [e.timestamp for e in s.events]
        await svc.close()
    print(f"{backend}: ADK's own timestamps, {n} appends: {sum(a == b for a, b in zip(ts, ts[1:]))} ties,"
          f" {sum(int(a) > int(b) for a, b in zip(got, got[1:]))} neighbours reloaded in the wrong order")


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("--backends", default="sqlite,db")
    p.add_argument("--parts", default="before,after,cancel,ties,clock")
    a = p.parse_args()
    parts = a.parts.split(",")
    for b in a.backends.split(","):
        if kinds := [k for k in parts if k in ("before", "after", "cancel")]:
            await faults(b, kinds)
        if "ties" in parts:
            await ties(b)
        if "clock" in parts:
            await clock(b)


if __name__ == "__main__":
    asyncio.run(main())
