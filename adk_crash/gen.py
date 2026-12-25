"""Random Workflow graphs: a JSON spec from a seed, the ADK workflow built from it, and a reference interpreter
in plain Python that says what a run must leave behind. Nothing here is measured from ADK.

A spec is a list of stages, run one after the other:
  node    one function node. early: message/state events before the result, cstate: ctx.state set in the body,
          fail: raises on its first try and has a retry_config, end: out | none | ask
  route   a node that picks one of two arms
  loop    a chain whose last node routes back until `laps` laps are done (the lap is read from the input)
  par     branches (lists of stages) merged by a join, by a node that waits for every input (gather),
          or by one node triggered once per branch and then a gather (multi)
  nested  a Workflow used as a node
  dyn     a node that calls its kids with ctx.run_node
  pw      a node that returns a list and a parallel worker over it
State is only ever set to a constant or grown as a set, so a legitimate second run changes nothing."""
from __future__ import annotations

import hashlib
import random
from collections import Counter
from typing import Any

from google.adk import Context, Event, Workflow
from google.adk.events.request_input import RequestInput
from google.adk.workflow import START, BaseNode, Edge, JoinNode, RetryConfig, node

from .graphs import _short as short


# ---- spec

class Gen:
    def __init__(self, seed, avoid=()):
        self.r, self.avoid, self.i = random.Random(seed), set(avoid), 0

    def name(self, p="n"):
        self.i += 1
        return f"{p}{self.i}"

    def node(self, ends=("out",) * 6 + ("none", "ask", "ask"), p="n"):
        r = self.r
        n = dict(t="node", name=self.name(p), end=r.choice(ends), early=[], cstate=r.random() < .1, fail=r.random() < .1)
        if r.random() < .25:
            n["early"] = r.choice((["message"], ["state"], ["message", "message"], ["state", "message"]))
        # Every draw above happens whatever is avoided, so one seed gives the same graph with the switch on and off.
        if "early" in self.avoid:
            n["early"] = []
        if "none" in self.avoid and n["end"] == "none":
            n["end"] = "out"
        return n

    def stage(self, inside):
        r = self.r
        t = r.choices(("node", "route", "loop", "par", "nested", "dyn", "pw"), (6, 1, 2, 0 if inside else 5, 1, 1, 1))[0]
        if t == "node":
            return self.node()
        if t == "route":
            return dict(t=t, router=self.node(("out",)), arms=[self.node(), self.node()], take=r.randrange(2))
        if t == "loop":
            return dict(t=t, body=[self.node(("out", "out", "ask")) for _ in range(r.randint(1, 2))], dec=self.node(("out",)), laps=r.randint(2, 3))
        if t == "nested":
            return dict(t=t, name=self.name("w"), body=[self.node() for _ in range(r.randint(1, 3))])
        if t == "dyn":
            return dict(t=t, name=self.name("d"), kids=[self.node(("out", "out", "out", "ask")) for _ in range(r.randint(1, 2))])
        if t == "pw":
            return dict(t=t, src=self.name("s"), name=self.name("p"), n=r.randint(1, 3))
        merge = r.choice(("join", "join", "gather", "multi"))
        branches = [[self.stage(True) for _ in range(r.choice((1, 1, 2, 3)))] for _ in range(r.randint(2, 3))]
        for b in branches:  # one exit per branch, and never None where the merge counts distinct inputs
            if b[-1]["t"] in ("route", "loop") or merge != "join":
                b.append(self.node(("out",)))
        mid = self.node(("out", "out", "ask")) if merge == "multi" else None
        if "multi" in self.avoid:
            merge, mid = "join", None
        return dict(t="par", branches=branches, merge=merge, name=self.name("j"), mid=mid)


def generate(seed, avoid=()):
    g = Gen(seed, avoid)
    stages = [g.stage(False) for _ in range(g.r.randint(1, 3))]
    stages.append(dict(t="node", name="z", end="out", early=[], cstate=False, fail=False))
    return dict(seed=seed, avoid=sorted(avoid), limit=g.r.choice((None, None, 1, 2)), answers=g.r.choice(("all", "one")), stages=stages)


def several_triggers(stages):
    """{node: number of triggers} for the nodes that several branches trigger one by one."""
    return {n: len(s["branches"]) for s in stages if s.get("merge", "join") != "join"
            for n in ([s["name"], s["mid"]["name"]] if s["mid"] else [s["name"]])}


def nodes(stages):
    """Every function node of the spec, by name."""
    out = {}
    for s in stages:
        if s["t"] == "node":
            out[s["name"]] = s
        for k in ("router", "dec", "mid"):
            if s.get(k):
                out[s[k]["name"]] = s[k]
        for k in ("arms", "body", "kids"):
            out.update(nodes(s.get(k, ())))
        for b in s.get("branches", ()):
            out.update(nodes(b))
    return out


# ---- values, shared by the nodes and the reference

def text(v):
    s = short(v)
    return s if len(s) < 400 else "#" + hashlib.sha1(s.encode()).hexdigest()[:10]


def value(name, v, squash=True):
    return f"{name}({text(v) if squash else short(v)})"


def lap(dec, v):
    return short(v).count(dec + "(") + 1


# ---- reference

class Reference:
    def __init__(self, spec):
        self.outs, self.done, self.state, self.asks, self.parents = {}, Counter(), {}, 0, set()
        self.final = self.run(spec["stages"], "go")
        self.outs = {k: sorted(v) for k, v in self.outs.items()}

    def out(self, name, v):
        self.done[name] += 1
        if v is not None:
            self.outs.setdefault(name, []).append(short(v))
        return v

    def node(self, n, v, squash=True):
        if "state" in n["early"] or n["cstate"]:
            self.state[n["name"]] = "set"
        x = value(n["name"], v, squash)
        self.asks += n["end"] == "ask"
        if n["end"] == "ask":  # the answer is stored as the caller's message, not as an output of the node
            self.out(n["name"], None)
            return {"answer": x}
        return self.out(n["name"], x if n["end"] == "out" else None)

    def run(self, stages, v):
        for s in stages:
            t = s["t"]
            if t == "node":
                v = self.node(s, v)
            elif t == "route":
                v = self.node(s["arms"][s["take"]], self.node(s["router"], v))
            elif t == "loop":
                for _ in range(s["laps"]):
                    for b in s["body"]:
                        v = self.node(b, v, False)
                    v = self.node(s["dec"], v, False)
            elif t == "nested":
                v = self.run(s["body"], v)
            elif t == "dyn":
                for k in s["kids"]:
                    v = self.node(k, v)
                self.parents.add(s["name"])
                v = self.out(s["name"], v)
            elif t == "pw":
                items = [f"{s['src']}.{i}" for i in range(s["n"])]
                self.out(s["src"], items)
                v = [self.out(s["name"], value(s["name"], i)) for i in items]
                self.outs[s["name"]].append(short(v))  # the list, stored under the same name
            else:
                got = [self.run(b, v) for b in s["branches"]]
                if s["merge"] == "join":
                    v = {last(b): x for b, x in zip(s["branches"], got)}
                    continue
                if s["merge"] == "multi":
                    got = [self.node(s["mid"], x) for x in got]
                self.done[s["name"]] += len(got)
                v = sorted(map(text, got))
                self.state["seen_" + s["name"]] = v
                self.outs[s["name"]] = [short(v)]
        return v


def last(branch):
    return branch[-1]["name"]


# ---- ADK workflow

class Gather(BaseNode):
    log: Any = None
    hook: Any = None
    need: int = 0

    async def _run_impl(self, *, ctx, node_input):
        self.log.append(("start", ctx.node_path, self.name))
        seen = sorted(set(ctx.state.get("seen_" + self.name) or []) | {text(node_input)})
        ctx.state["seen_" + self.name] = seen
        self.log.append(("done", ctx.node_path, self.name))
        full = len(seen) == self.need
        self.hook(ctx.node_path, "output" if full else "state")
        if full:
            yield Event(output=seen)


class Build:
    """hook(path, kind) is called just before a node hands over an event; the replay script dies in it."""

    def __init__(self, spec, log, hook=lambda path, kind: None):
        self.log, self.hook, self.edges, self.failed = log, hook, [], set()
        self.wf = self.workflow("wf", spec["stages"], max_concurrency=spec["limit"])

    def workflow(self, name, stages, **kw):
        outer, self.edges = self.edges, []
        self.chain(stages, [(START, None)])
        wf = Workflow(name=name, edges=self.edges, **kw)
        self.edges = outer
        return wf

    def link(self, exits, to):
        self.edges += [Edge(from_node=n, to_node=to, **({"route": r} if r else {})) for n, r in exits]
        return [(to, None)]

    def fn(self, n, route=None, squash=True, **opts):
        name, log, hook, failed = n["name"], self.log, self.hook, self.failed

        async def f(ctx: Context, node_input: Any):
            path = ctx.node_path
            log.append(("start", path, name))
            for kind in n["early"]:
                hook(path, kind)
                yield Event(message=f"{name} is working") if kind == "message" else Event(state={name: "set"})
            if n["fail"] and name not in failed:
                failed.add(name)
                raise ValueError(f"{name}: first try")
            if n["cstate"]:
                ctx.state[name] = "set"
            log.append(("done", path, name))
            x = value(name, node_input, squash)
            if n["end"] == "ask":
                hook(path, "ask")
                yield RequestInput(interrupt_id=f"{name}-{ctx.run_id}", message=x)
            elif n["end"] == "out":
                hook(path, "output")
                r = route(node_input) if route else None
                yield Event(output=x, **({"route": r} if r else {}))

        f.__name__ = name
        if n["fail"]:
            opts["retry_config"] = RetryConfig(max_attempts=3, initial_delay=0.001, jitter=0.0)
        return node(**opts)(f)

    def chain(self, stages, exits):
        for s in stages:
            exits = getattr(self, s["t"])(s, exits)
        return exits

    def node(self, s, exits):
        return self.link(exits, self.fn(s))

    def route(self, s, exits):
        r = self.fn(s["router"], route=lambda v: f"r{s['take']}")
        self.link(exits, r)
        arms = [self.fn(a) for a in s["arms"]]
        for i, a in enumerate(arms):
            self.link([(r, f"r{i}")], a)
        return [(a, None) for a in arms]

    def loop(self, s, exits):
        dec, body = s["dec"]["name"], [self.fn(b, squash=False) for b in s["body"]]
        d = self.fn(s["dec"], route=lambda v: "again" if lap(dec, v) < s["laps"] else "stop", squash=False)
        first = body[0]
        self.link(exits, first)
        for a, b in zip(body, body[1:] + [d]):
            self.link([(a, None)], b)
        self.link([(d, "again")], first)
        return [(d, "stop")]

    def par(self, s, exits):
        ends = [e for b in s["branches"] for e in self.chain(b, exits)]
        if s["merge"] == "join":
            return self.link(ends, JoinNode(name=s["name"]))
        if s["merge"] == "multi":
            ends = self.link(ends, self.fn(s["mid"]))
        g = Gather(name=s["name"], wait_for_output=True)
        g.log, g.hook, g.need = self.log, self.hook, len(s["branches"])
        return self.link(ends, g)

    def nested(self, s, exits):
        return self.link(exits, self.workflow(s["name"], s["body"]))

    def dyn(self, s, exits):
        kids, log, hook, name = [self.fn(k, rerun_on_resume=False) for k in s["kids"]], self.log, self.hook, s["name"]

        async def f(*, ctx: Context, node_input: Any):
            log.append(("start", ctx.node_path, name))
            x = node_input
            for k in kids:
                x = await ctx.run_node(k, node_input=x)
            log.append(("done", ctx.node_path, name))
            hook(ctx.node_path, "output")
            yield Event(output=x)

        f.__name__ = name
        return self.link(exits, node(rerun_on_resume=True)(f))

    def pw(self, s, exits):
        log, hook = self.log, self.hook

        def src(ctx: Context, node_input: Any):
            log.append(("start", ctx.node_path, s["src"]))
            log.append(("done", ctx.node_path, s["src"]))
            hook(ctx.node_path, "output")
            return [f"{s['src']}.{i}" for i in range(s["n"])]

        src.__name__ = s["src"]
        n = dict(name=s["name"], end="out", early=[], cstate=False, fail=False)
        return self.link(self.link(exits, node()(src)), self.fn(n, parallel_worker=True))
