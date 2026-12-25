import asyncio
from google.adk import Runner, Workflow
from google.adk.events import RequestInput
from google.adk.sessions import InMemorySessionService
from google.genai import types

def ask():
    yield RequestInput(interrupt_id="q", message="Which one?")

async def lookup():
    await asyncio.sleep(0.5)
    return "lookup result"

def use(node_input):
    print("use got", node_input)
    return "used " + str(node_input)

async def main():
    sessions = InMemorySessionService()
    wf = Workflow(name="wf", edges=[("START", ask, use), ("START", lookup, use)])
    runner = Runner(app_name="app", node=wf, session_service=sessions)
    key = dict(user_id="u", session_id="s")
    await sessions.create_session(app_name="app", **key)
    answer = types.FunctionResponse(id="q", name="adk_request_input", response={"result": "the answer"})
    for part in (types.Part(text="hi"), types.Part(function_response=answer)):
        print("--- user:", part.text or "the answer")
        async for _ in runner.run_async(new_message=types.UserContent(part), **key):
            pass

asyncio.run(main())
