"""ADK's own sample contributing/samples/workflows/retry/agent.py, not edited, in the real Runner.

usage: adk_sample.py <path of agent.py> run|full|stored|resume <db file>
run:    the process stops inside get_weather, where the sample calls random.random(), after its
        message is stored
full:   it never stops, the control
stored: only prints what the store holds
resume: a new process continues the invocation
"""
import asyncio
import importlib.util
import os
import sys
from types import SimpleNamespace

from google.adk import Runner
from google.adk.apps import App, ResumabilityConfig
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.genai import types

path, mode, db = sys.argv[1:4]
KEY = dict(app_name="app", user_id="u", session_id="s")

spec = importlib.util.spec_from_file_location("sample", path)
sample = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sample)


def stop():
    print("  stopping inside get_weather", flush=True)
    os._exit(9)


# Replaces the name `random` in the sample only; 0.99 is a call that succeeds.
sample.random = SimpleNamespace(random=stop if mode == "run" else lambda: 0.99)


def source_of(event):
    return event.node_info.path if event.node_info else event.author


def text_of(event):
    return event.content.parts[0].text if event.content else None


async def main():
    sessions = SqliteSessionService(db)
    if mode == "stored":
        for event in (await sessions.get_session(**KEY)).events:
            print("  stored:", source_of(event), "|", text_of(event),
                  "| output", event.output, "| error", event.error_code,
                  "| waiting for", list(event.long_running_tool_ids or []))
        return
    if mode == "resume":
        session = await sessions.get_session(**KEY)
        print("  stored:", [(source_of(event), text_of(event)) for event in session.events])
        start = dict(invocation_id=session.events[-1].invocation_id)
    else:
        await sessions.create_session(**KEY)
        start = dict(new_message=types.UserContent("hi"))
    app = App(
        name="app",
        root_agent=sample.root_agent,
        resumability_config=ResumabilityConfig(is_resumable=True),
    )
    runner = Runner(app=app, session_service=sessions)
    async for event in runner.run_async(user_id="u", session_id="s", **start):
        print("  event:", source_of(event), "|", text_of(event), "| output", event.output)
    print("  run ended without an error")


asyncio.run(main())
