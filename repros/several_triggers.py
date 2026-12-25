"""One node reached from several branches, some of which ask the user a question. No crash.

usage: several_triggers.py <sqlite file> all|one|last <is_resumable: 0|1> <branches>
                           [sqlite|db] [inv|noinv]

branches: for example ask_a,plain. Each is an edge START -> branch -> use, in the order given.
    A name with "ask" in it asks a question, any other returns its name;
    slow_... takes half a second.
all|one|last: answer all open questions together, or one at a time from either end.
noinv: send the answer without invocation_id, as the example in the guide does.

`use` must see the result of each branch once.
"""
import asyncio
import logging
import sys

from google.adk import Context, Runner, Workflow
from google.adk.apps import App, ResumabilityConfig
from google.adk.events.request_input import RequestInput
from google.adk.sessions import DatabaseSessionService
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.adk.workflow import START
from google.genai import types

logging.disable(logging.CRITICAL)
db, answers, resumable, branches = sys.argv[1:5]
backend = sys.argv[5] if len(sys.argv) > 5 else "sqlite"
send_invocation_id = "noinv" not in sys.argv[6:]
KEY = dict(user_id="u", session_id="s")


def branch(name):
    async def ask(ctx: Context, node_input):
        await asyncio.sleep(0.5 if name.startswith("slow_") else 0)
        return RequestInput(interrupt_id=name, message=name)

    async def plain(node_input):
        await asyncio.sleep(0.5 if name.startswith("slow_") else 0)
        return name

    node = ask if "ask" in name else plain
    node.__name__ = name
    return node


def use(node_input):
    print("     use got", node_input)
    return f"used {node_input}"


def open_questions(events):
    parts = [part for event in events if event.content for part in event.content.parts or []]
    answered = {part.function_response.id for part in parts if part.function_response}
    calls = [part.function_call for part in parts if part.function_call]
    return [call for call in calls if call.id not in answered]


def answer(call):
    return types.Part(
        function_response=types.FunctionResponse(
            id=call.id, name=call.name, response={"answer": "yes to " + call.id}
        )
    )


async def main():
    if backend == "db":
        sessions = DatabaseSessionService(f"sqlite+aiosqlite:///{db}")
    else:
        sessions = SqliteSessionService(db)
    edges = [(START, branch(name), use) for name in branches.split(",")]
    app = App(
        name="app",
        root_agent=Workflow(name="wf", edges=edges),
        resumability_config=ResumabilityConfig(is_resumable=resumable == "1"),
    )
    await sessions.create_session(app_name="app", **KEY)

    message = types.UserContent("go")
    invocation_id = None
    for turn in range(5):
        sent = [p.function_response.id if p.function_response else p.text for p in message.parts]
        print("   turn", turn, "sends", sent)
        runner = Runner(app=app, session_service=sessions)
        try:
            async for _ in runner.run_async(
                invocation_id=invocation_id, new_message=message, **KEY
            ):
                pass
        except Exception as e:
            print("    ", type(e).__name__, str(e)[:200])

        events = (await sessions.get_session(app_name="app", **KEY)).events
        if send_invocation_id:
            invocation_id = events[0].invocation_id
        questions = open_questions(events)
        if not questions:
            break
        if answers == "one":
            questions = questions[:1]
        elif answers == "last":
            questions = questions[-1:]
        message = types.Content(role="user", parts=[answer(q) for q in questions])

    print("   stored:")
    for event in events:
        if event.output is not None and "use" in event.node_info.path:
            print("    ", event.node_info.path, "->", event.output)


asyncio.run(main())
