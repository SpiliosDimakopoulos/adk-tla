"""Which other nodes are skipped when they are stopped between their first event and their result?

usage: variants.py <case> run|early|full|resume <db file>
case:   function, cancel, rerun_true, sequential, custom_agent or llm_agent
run:    the process stops after the first event (case cancel: the caller cancels the run instead)
early:  it stops before that event
full:   it never stops, the control
resume: a new process continues the invocation
"""
import asyncio
import os
import sys

from google.adk import Event, Runner, Workflow
from google.adk.agents import Agent, BaseAgent, SequentialAgent
from google.adk.apps import App, ResumabilityConfig
from google.adk.models import BaseLlm, LlmResponse
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.adk.workflow import node
from google.genai import types

case, mode, db = sys.argv[1:4]
KEY = dict(user_id="u", session_id="s")


def log(text):
    print("  ran:", text, flush=True)


def model_text(text):
    return types.Content(role="model", parts=[types.Part(text=text)])


async def before_first_event():
    if mode == "early":
        os._exit(9)


async def before_result():
    if mode == "run":
        if case == "cancel":
            await asyncio.sleep(60)  # until the caller gives up
        os._exit(9)


async def charge(node_input):
    log("charge")
    await before_first_event()
    yield Event(message="charging ...")
    await before_result()
    log("charge finished")
    yield Event(output="receipt")


class Speaker(BaseAgent):
    """Sends one message. The first speaker can stop early, the last one before its message."""

    last: bool = False

    async def _run_async_impl(self, ctx):
        log(self.name)
        if self.last:
            await before_result()
        else:
            await before_first_event()
        yield Event(
            author=self.name,
            invocation_id=ctx.invocation_id,
            content=model_text(self.name + " done"),
        )


class TwoHalves(BaseAgent):
    async def _run_async_impl(self, ctx):
        log("two: first half")
        await before_first_event()
        yield Event(
            author=self.name, invocation_id=ctx.invocation_id, content=model_text("first half")
        )
        await before_result()
        log("two: second half")
        yield Event(
            author=self.name, invocation_id=ctx.invocation_id, content=model_text("second half")
        )


class FakeModel(BaseLlm):
    """First a text and a tool call, then the answer, before which the process stops."""

    async def generate_content_async(self, llm_request, stream=False):
        answered = any(p.function_response for c in llm_request.contents for p in c.parts or [])
        log(f"model, tool answered: {answered}")
        if answered:
            await before_result()
            yield LlmResponse(content=model_text("answer"))
        else:
            await before_first_event()
            call = types.FunctionCall(name="look", args={})
            parts = [types.Part(text="looking"), types.Part(function_call=call)]
            yield LlmResponse(content=types.Content(role="model", parts=parts))


def look() -> str:
    """Looks."""
    log("tool")
    return "seen"


def confirm(node_input) -> str:
    log(f"confirm({node_input!r})")
    return "done"


def node_under_test():
    if case in ("function", "cancel"):
        return charge
    if case == "rerun_true":
        return node(rerun_on_resume=True)(charge)
    if case == "sequential":
        speakers = [Speaker(name="s1"), Speaker(name="s2", last=True)]
        return SequentialAgent(name="seq", sub_agents=speakers)
    if case == "custom_agent":
        return TwoHalves(name="two")
    if case == "llm_agent":
        return Agent(name="llm", model=FakeModel(model="fake"), tools=[look])
    sys.exit(f"unknown case: {case}")


async def main():
    middle = node_under_test()
    print("  rerun_on_resume:", getattr(middle, "rerun_on_resume", "default"))
    sessions = SqliteSessionService(db)
    app = App(
        name="app",
        root_agent=Workflow(name="wf", edges=[("START", middle, confirm)]),
        resumability_config=ResumabilityConfig(is_resumable=True),
    )
    if mode == "resume":
        session = await sessions.get_session(app_name="app", **KEY)
        start = dict(invocation_id=session.events[-1].invocation_id)
    else:
        await sessions.create_session(app_name="app", **KEY)
        start = dict(new_message=types.UserContent("hi"))

    async def drive():
        async for _ in Runner(app=app, session_service=sessions).run_async(**KEY, **start):
            pass

    try:
        await asyncio.wait_for(drive(), 4 if mode == "run" and case == "cancel" else 40)
        print("  run ended without an error")
    except asyncio.TimeoutError:
        print("  run cancelled by its caller")


asyncio.run(main())
