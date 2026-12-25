"""Two shapes behind the fuzzer findings that got no label.

usage: unlabelled.py state|retry <db file> 1|2      (1 and 2: the first and the second process)
state: a node sends a message, sets ctx.state and returns None. The first process dies when ADK
       hands the state event to the session store.
retry: a node fails once, is retried and returns None. A later node asks the user, and the second
       process sends the answer. How often does the first node run?
"""
import asyncio
import os
import sys

from google.adk import Event, Runner, Workflow
from google.adk.apps import App, ResumabilityConfig
from google.adk.events import RequestInput
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.adk.workflow import RetryConfig, node
from google.genai import types

mode, db, step = sys.argv[1:4]
KEY = dict(user_id="u", session_id="s")


def n1(ctx):
    yield Event(message="working")
    ctx.state["k"] = "set"
    print("n1 finished")


def after(ctx):
    print("after sees k =", ctx.state.get("k"))
    return "ok"


@node(retry_config=RetryConfig(max_attempts=2, initial_delay=0.01))
def flaky(ctx):
    print("flaky runs, attempt", ctx.attempt_count)
    if ctx.attempt_count == 1:
        raise ValueError("once")


def ask():
    yield RequestInput(interrupt_id="q", message="?")


class DiesAtTheStateEvent(SqliteSessionService):
    async def append_event(self, session, event):
        if step == "1" and mode == "state" and "k" in (event.actions.state_delta or {}):
            print("killed at the state event", flush=True)
            os._exit(77)
        return await super().append_event(session, event)


async def main():
    sessions = DiesAtTheStateEvent(db)
    edges = [("START", n1, after)] if mode == "state" else [("START", flaky, ask, after)]
    app = App(
        name="app",
        root_agent=Workflow(name="wf", edges=edges),
        resumability_config=ResumabilityConfig(is_resumable=True),
    )
    if step == "1":
        await sessions.create_session(app_name="app", **KEY)
        start = dict(new_message=types.UserContent("hi"))
    elif mode == "state":
        session = await sessions.get_session(app_name="app", **KEY)
        start = dict(invocation_id=session.events[-1].invocation_id)
    else:
        answer = types.FunctionResponse(id="q", name="adk_request_input", response={"result": "x"})
        start = dict(new_message=types.UserContent(types.Part(function_response=answer)))
    async for _ in Runner(app=app, session_service=sessions).run_async(**KEY, **start):
        pass

    session = await sessions.get_session(app_name="app", **KEY)
    for event in session.events:
        print(
            "  ",
            event.node_info.path if event.node_info else None,
            "msg" if event.content else "",
            f"out={event.output}",
            f"err={event.error_code}",
            dict(event.actions.state_delta) if event.actions.state_delta else "",
        )


asyncio.run(main())
