import asyncio, os, sys
from google.adk import Event, Runner, Workflow
from google.adk.apps import App, ResumabilityConfig
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.genai import types

resuming = len(sys.argv) > 1

def charge(ctx):
    yield Event(message="charging...")
    if not resuming:
        os._exit(1)  # the process dies here
    yield "receipt-1"

def confirm(node_input):
    print("confirm got", node_input)

async def main():
    sessions = SqliteSessionService("repro.db")
    app = App(
        name="app",
        root_agent=Workflow(name="wf", edges=[("START", charge, confirm)]),
        resumability_config=ResumabilityConfig(is_resumable=True),
    )
    key = dict(user_id="u", session_id="s")
    if resuming:
        session = await sessions.get_session(app_name="app", **key)
        start = dict(invocation_id=session.events[-1].invocation_id)
    else:
        await sessions.create_session(app_name="app", **key)
        start = dict(new_message=types.UserContent("hi"))
    async for _ in Runner(app=app, session_service=sessions).run_async(**key, **start):
        pass
    print("run ended")

asyncio.run(main())
