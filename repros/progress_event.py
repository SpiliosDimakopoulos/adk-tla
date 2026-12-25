"""A real process exit inside a node, after its progress message, then a second process.

usage: progress_event.py run|resume <db file> sqlite|db <is_resumable: 0|1>
"""
import asyncio
import os
import sys

from google.adk import Event, Runner, Workflow
from google.adk.apps import App, ResumabilityConfig
from google.adk.sessions import DatabaseSessionService
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.genai import types

mode, db, backend, resumable = sys.argv[1:5]
KEY = dict(user_id="u", session_id="s")


def log(text):
    print("  ran:", text, flush=True)


def prepare(node_input: str) -> str:
    log("prepare")
    return "order-17"


async def charge(node_input: str):
    log("charge")
    yield Event(message="charging the card ...")
    if mode == "run":
        os._exit(9)
    yield Event(output=f"receipt for {node_input}")


def confirm(node_input) -> str:
    log(f"confirm({node_input!r})")
    return f"done: {node_input}"


async def main():
    if backend == "db":
        sessions = DatabaseSessionService(f"sqlite+aiosqlite:///{db}")
    else:
        sessions = SqliteSessionService(db)
    app = App(
        name="app",
        root_agent=Workflow(name="wf", edges=[("START", prepare, charge, confirm)]),
        resumability_config=ResumabilityConfig(is_resumable=resumable == "1"),
    )
    if mode == "run":
        await sessions.create_session(app_name="app", **KEY)
        start = dict(new_message=types.UserContent("hi"))
    else:
        session = await sessions.get_session(app_name="app", **KEY)
        start = dict(invocation_id=session.events[-1].invocation_id)
    async for event in Runner(app=app, session_service=sessions).run_async(**KEY, **start):
        if event.output is not None:
            print("  output:", event.node_info.path, repr(event.output), flush=True)


asyncio.run(main())
