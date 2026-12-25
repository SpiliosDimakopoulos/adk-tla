"""Why resume cannot tell "returned None" from "stopped halfway": both leave the same stored events.

usage: none_control.py died|finished|resume <db file>
died:     the process stops in charge, after its message
finished: charge sends the same message and returns nothing; the process stops as confirm starts
resume:   a new process prints what is stored and continues the invocation
"""
import asyncio
import os
import sys

from google.adk import Event, Runner, Workflow
from google.adk.apps import App, ResumabilityConfig
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.genai import types

mode, db = sys.argv[1:3]
KEY = dict(user_id="u", session_id="s")


def charge(ctx):
    print("  ran: charge", flush=True)
    yield Event(message="charging...")
    if mode == "died":
        os._exit(9)


def confirm(node_input):
    if mode == "finished":
        os._exit(9)
    print(f"  ran: confirm({node_input})", flush=True)


async def main():
    sessions = SqliteSessionService(db)
    app = App(
        name="app",
        root_agent=Workflow(name="wf", edges=[("START", charge, confirm)]),
        resumability_config=ResumabilityConfig(is_resumable=True),
    )
    if mode == "resume":
        session = await sessions.get_session(app_name="app", **KEY)
        for event in session.events:
            where = event.node_info.path if event.node_info else event.author
            text = event.content.parts[0].text if event.content else None
            print("  stored:", where, "|", text, "| output", event.output)
        start = dict(invocation_id=session.events[-1].invocation_id)
    else:
        await sessions.create_session(app_name="app", **KEY)
        start = dict(new_message=types.UserContent("hi"))
    async for _ in Runner(app=app, session_service=sessions).run_async(**KEY, **start):
        pass
    print("  run ended without an error")


asyncio.run(main())
