"""A rerun_on_resume node asks the user, is answered, runs again, and dies before its result.

usage: answered_then_progress.py ask|answer|resume <db file> [none|before|after] [one|two]
ask:    runs until the question
answer: a new process sends the answer; charge dies before or after its progress message, or not
        at all (none, the control)
resume: a new process continues the invocation
two:    charge asks two questions at once and only the first is answered
"""
import asyncio
import os
import sys

from google.adk import Event, Runner, Workflow
from google.adk.apps import App, ResumabilityConfig
from google.adk.events import RequestInput
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.adk.workflow import node
from google.genai import types

mode, db = sys.argv[1:3]
dies = sys.argv[3] if len(sys.argv) > 3 and mode == "answer" else "none"
two_questions = "two" in sys.argv[4:]
KEY = dict(user_id="u", session_id="s")


@node(rerun_on_resume=True)
def charge(ctx):
    print("  ran: charge, answers", dict(ctx.resume_inputs or {}), flush=True)
    if not ctx.resume_inputs:
        yield RequestInput(interrupt_id="q1", message="how much?")
        if two_questions:
            yield RequestInput(interrupt_id="q2", message="note?")
        return
    if dies == "before":
        os._exit(9)
    yield Event(message="charging...")
    if dies == "after":
        os._exit(9)
    yield "receipt-1"


def confirm(node_input):
    print(f"  ran: confirm({node_input})", flush=True)


async def main():
    sessions = SqliteSessionService(db)
    app = App(
        name="app",
        root_agent=Workflow(name="wf", edges=[("START", charge, confirm)]),
        resumability_config=ResumabilityConfig(is_resumable=True),
    )
    if mode == "ask":
        await sessions.create_session(app_name="app", **KEY)
        start = dict(new_message=types.UserContent("hi"))
    else:
        session = await sessions.get_session(app_name="app", **KEY)
        start = dict(invocation_id=session.events[-1].invocation_id)
    if mode == "answer":
        answer = types.FunctionResponse(
            id="q1", name="adk_request_input", response={"result": "10"}
        )
        start["new_message"] = types.UserContent(types.Part(function_response=answer))
    async for _ in Runner(app=app, session_service=sessions).run_async(**KEY, **start):
        pass
    print("  run ended without an error")


asyncio.run(main())
