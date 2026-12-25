"""One node reached from several branches, and a process that dies. No question is asked.

usage: several_triggers_crash.py <sqlite file> <branches> <node to die in> [seconds `use` takes]

Run it twice on one file: the first process dies in the named node (use2 is the second run of
`use`), the second one resumes.
branches: for example silent,slow_plain. A name with "silent" in it sends a message and returns
nothing, any other returns its name. Each slow_ in front takes half a second.
"""
import asyncio
import logging
import os
import sys

from google.adk import Runner, Workflow
from google.adk.apps import App, ResumabilityConfig
from google.adk.events.event import Event
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.adk.workflow import START
from google.genai import types

logging.disable(logging.CRITICAL)
db, branches, die_in = sys.argv[1:4]
use_takes = float(sys.argv[4]) if len(sys.argv) > 4 else 0
resuming = os.path.exists(db)
KEY = dict(user_id="u", session_id="s")
uses = 0


def log(*words):
    print("    ", *words, flush=True)


def die_if_in(name):
    if name == die_in and not resuming:
        os._exit(1)


def branch(name):
    async def node(node_input):
        log(name, "runs")
        await asyncio.sleep(0.5 * name.count("slow_"))
        die_if_in(name)
        if "silent" in name:
            yield Event(message="working")
        else:
            yield name

    node.__name__ = name
    return node


async def use(node_input):
    global uses
    uses += 1
    log("use got", node_input)
    die_if_in(f"use{uses}")
    await asyncio.sleep(use_takes)
    return f"used {node_input}"


async def main():
    sessions = SqliteSessionService(db)
    edges = [(START, branch(name), use) for name in branches.split(",")]
    app = App(
        name="app",
        root_agent=Workflow(name="wf", edges=edges),
        resumability_config=ResumabilityConfig(is_resumable=True),
    )
    if resuming:
        session = await sessions.get_session(app_name="app", **KEY)
        start = dict(invocation_id=session.events[0].invocation_id)
    else:
        await sessions.create_session(app_name="app", **KEY)
        start = dict(new_message=types.UserContent("go"))
    print("  resume" if resuming else "  run", flush=True)
    try:
        async for _ in Runner(app=app, session_service=sessions).run_async(**KEY, **start):
            pass
    except Exception as e:
        log(type(e).__name__, str(e)[:160])


asyncio.run(main())
