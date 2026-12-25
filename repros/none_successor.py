"""Two branches lead to a node that returns None and sends nothing: does it still see the answer?

usage: none_successor.py [value]    value: the node returns something instead
"""
import asyncio
import sys

from google.adk import Runner, Workflow
from google.adk.events import RequestInput
from google.adk.sessions import InMemorySessionService
from google.genai import types

KEY = dict(user_id="u", session_id="s")


def ask():
    yield RequestInput(interrupt_id="q", message="Which one?")


async def lookup():
    await asyncio.sleep(0.5)
    return "lookup result"


def use(node_input):
    print("use got", node_input)
    if "value" in sys.argv:
        return f"used {node_input}"


async def main():
    sessions = InMemorySessionService()
    workflow = Workflow(name="wf", edges=[("START", ask, use), ("START", lookup, use)])
    runner = Runner(app_name="app", node=workflow, session_service=sessions)
    await sessions.create_session(app_name="app", **KEY)
    answer = types.FunctionResponse(
        id="q", name="adk_request_input", response={"result": "the answer"}
    )
    for part in (types.Part(text="hi"), types.Part(function_response=answer)):
        print("--- user:", part.text or "the answer")
        async for _ in runner.run_async(new_message=types.UserContent(part), **KEY):
            pass


asyncio.run(main())
