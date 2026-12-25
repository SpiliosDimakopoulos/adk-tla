"""Hand-written Workflow graphs. Each builder takes a log and returns (workflow, expected).

`expected` is written by hand, not measured: how often each node must finish in a run without faults.
Nodes named in `reruns` may run again on resume by documented design (rerun_on_resume=True)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from google.adk import Context, Event, Workflow
from google.adk.events.request_input import RequestInput
from google.adk.workflow import START, BaseNode, JoinNode, RetryConfig, node


@dataclass
class Graph:
    wf: Any
    expected: dict
    reruns: set = field(default_factory=set)


def step(log, name, **opts):
    def fn(ctx: Context, node_input: Any) -> str:
        log.append(("start", ctx.node_path, name))
        out = f"{name}({node_input if isinstance(node_input, str) else _short(node_input)})"
        log.append(("done", ctx.node_path, name))
        return out

    fn.__name__ = name
    return node(**opts)(fn) if opts else fn


def _short(v):
    if isinstance(v, dict):
        return "{" + ",".join(f"{k}:{_short(v[k])}" for k in sorted(v)) + "}"
    if isinstance(v, list):
        return "[" + ",".join(map(_short, v)) + "]"
    parts = getattr(v, "parts", None)
    return parts[0].text if parts else str(v)


def yielder(log, name, *before, output=True, route=None):
    """Generator node: yields the events built by `before`, then its output."""

    async def fn(ctx: Context, node_input: Any):
        log.append(("start", ctx.node_path, name))
        for make in before:
            yield make()
        log.append(("done", ctx.node_path, name))
        if output:
            yield Event(output=f"{name}({_short(node_input)})", **({"route": route} if route else {}))

    fn.__name__ = name
    return fn


def ask(log, name):
    def fn(ctx: Context, node_input: Any):
        log.append(("start", ctx.node_path, name))
        log.append(("done", ctx.node_path, name))
        return RequestInput(interrupt_id=f"{name}-{ctx.run_id}", message="ok?")

    fn.__name__ = name
    return fn


def once(*names):
    return {n: 1 for n in names}


def chain(log):
    a, b, c = (step(log, n) for n in "abc")
    return Graph(Workflow(name="wf", edges=[(START, a, b, c)]), once("a", "b", "c"))


def progress(log):
    b = yielder(log, "b", lambda: Event(message="working"))
    return Graph(Workflow(name="wf", edges=[(START, step(log, "a"), b, step(log, "c"))]), once("a", "b", "c"))


def state_then_output(log):
    b = yielder(log, "b", lambda: Event(state={"k": 1}))
    return Graph(Workflow(name="wf", edges=[(START, step(log, "a"), b, step(log, "c"))]), once("a", "b", "c"))


def ctx_state(log):
    def b(ctx: Context, node_input: Any):
        log.append(("start", ctx.node_path, "b"))
        ctx.state["total"] = (ctx.state.get("total") or 0) + 1
        log.append(("done", ctx.node_path, "b"))
        return "b"

    return Graph(Workflow(name="wf", edges=[(START, step(log, "a"), b, step(log, "c"))]), once("a", "b", "c"))


def fan_join(log, **kw):
    ps = tuple(step(log, n) for n in ("p", "q", "r"))
    j = JoinNode(name="join")
    return Graph(Workflow(name="wf", edges=[(START, step(log, "a"), ps, j, step(log, "z"))], **kw), once("a", "p", "q", "r", "z"))


def fan_join_limit1(log):
    return fan_join(log, max_concurrency=1)


def routed(log):
    b = yielder(log, "b", route="left")
    edges = [(START, step(log, "a"), b, {"left": step(log, "l"), "right": step(log, "r")})]
    return Graph(Workflow(name="wf", edges=edges), once("a", "b", "l"))


def loop(log):
    def b(ctx: Context, node_input: Any):
        log.append(("start", ctx.node_path, "b"))
        i = (ctx.state.get("i") or 0) + 1
        ctx.state["i"] = i
        log.append(("done", ctx.node_path, "b"))
        return Event(output=f"b{i}", route="again" if i < 3 else "stop")

    a = step(log, "a")
    return Graph(Workflow(name="wf", edges=[(START, a, b), (b, {"again": a, "stop": step(log, "z")})]), {"a": 3, "b": 3, "z": 1})


def retry(log):
    seen = []

    def b(ctx: Context, node_input: Any):
        log.append(("start", ctx.node_path, "b"))
        if not seen:
            seen.append(1)
            raise ValueError("first try")
        log.append(("done", ctx.node_path, "b"))
        return "b"

    bn = node(retry_config=RetryConfig(max_attempts=3, initial_delay=0.001, jitter=0.0))(b)
    return Graph(Workflow(name="wf", edges=[(START, step(log, "a"), bn, step(log, "c"))]), once("a", "b", "c"))


def hitl(log):
    return Graph(Workflow(name="wf", edges=[(START, step(log, "a"), ask(log, "ask"), step(log, "c"))]), once("a", "ask", "c"))


def none_before_hitl(log):
    b = yielder(log, "b", output=False)
    return Graph(Workflow(name="wf", edges=[(START, b, ask(log, "ask"), step(log, "c"))]), once("b", "ask", "c"))


def hitl_fan(log):
    ps = (step(log, "p"), ask(log, "ask"))
    return Graph(Workflow(name="wf", edges=[(START, ps, JoinNode(name="join"), step(log, "z"))]), once("p", "ask", "z"))


def hitl_loop_limit1(log):
    def dec(ctx: Context, node_input: Any):
        log.append(("start", ctx.node_path, "dec"))
        i = (ctx.state.get("i") or 0) + 1
        ctx.state["i"] = i
        log.append(("done", ctx.node_path, "dec"))
        return Event(output=f"dec{i}", route="again" if i < 2 else "stop")

    q, e, j = ask(log, "ask"), step(log, "e"), JoinNode(name="join")
    s3 = step(log, "s3")
    edges = [(START, q, dec), (dec, {"again": q, "stop": e}), (START, step(log, "s1"), step(log, "s2"), s3), ((e, s3), j, step(log, "z"))]
    return Graph(Workflow(name="wf", edges=edges, max_concurrency=1), {"ask": 2, "dec": 2, "e": 1, "s1": 1, "s2": 1, "s3": 1, "z": 1})


def nested(log):
    inner = Workflow(name="inner", edges=[(START, step(log, "i1"), step(log, "i2"))])
    return Graph(Workflow(name="wf", edges=[(START, step(log, "a"), inner, step(log, "c"))]), once("a", "i1", "i2", "c"))


def dynamic(log):
    k1, k2 = step(log, "k1", rerun_on_resume=False), step(log, "k2", rerun_on_resume=False)

    @node(rerun_on_resume=True)
    async def parent(*, ctx: Context, node_input: Any):
        log.append(("start", ctx.node_path, "parent"))
        x = await ctx.run_node(k1, node_input="x")
        y = await ctx.run_node(k2, node_input=x)
        log.append(("done", ctx.node_path, "parent"))
        yield Event(output=y)

    return Graph(Workflow(name="wf", edges=[(START, step(log, "a"), parent, step(log, "c"))]), once("a", "k1", "k2", "parent", "c"), {"parent"})


def parallel_worker(log):
    def src(ctx: Context, node_input: Any):
        log.append(("start", ctx.node_path, "src"))
        log.append(("done", ctx.node_path, "src"))
        return ["1", "2", "3"]

    w = step(log, "w", parallel_worker=True)
    return Graph(Workflow(name="wf", edges=[(START, src, w, step(log, "c"))]), {"src": 1, "w": 3, "c": 1})


class Gather(BaseNode):
    log: Any = None

    async def _run_impl(self, *, ctx, node_input):
        self.log.append(("start", ctx.node_path, self.name))
        seen = sorted(list(ctx.state.get("seen") or []) + [node_input])
        ctx.state["seen"] = seen
        self.log.append(("done", ctx.node_path, self.name))
        if len(seen) == 2:
            yield Event(output=seen)


def gather_hitl(log):
    g = Gather(name="gather", wait_for_output=True)
    g.log = log
    edges = [(START, step(log, "b"), g), (START, step(log, "c"), g), (g, ask(log, "ask"), step(log, "z"))]
    return Graph(Workflow(name="wf", edges=edges), {"b": 1, "c": 1, "gather": 2, "ask": 1, "z": 1})


GRAPHS = {f.__name__: f for f in (
    chain, progress, state_then_output, ctx_state, fan_join, fan_join_limit1, routed, loop, retry, hitl,
    none_before_hitl, hitl_fan, hitl_loop_limit1, nested, dynamic, parallel_worker, gather_hitl)}
