# How it checks

A node that runs twice is never counted as a finding, because ADK promises at-least-once. A finding is a result
that is lost, wrong or never produced, or a finished node that runs again without any fault.

## The sweep

`adk_crash/sweep.py` puts 17 hand-written graphs through the real `Runner`. In each run one `append_event`
crashes, fails once, or is stored while its caller never hears back. A fresh service, `Runner` and `Workflow` then
resume, and the result is compared with one written by hand.

On Linux, for the release and main (`62c2077`) and for each of the two session stores, that is 1021 cases with 14
findings, the same 14 each time. 12 are the skipped node and 2 are [#7666][7666] (`results/sweep/`).

```
.venv/bin/python -m adk_crash.sweep --help
```

## The fuzzer

`adk_crash/gen.py` makes random workflows with routes, loops, joins, nested workflows, dynamic nodes, parallel
workers, retries and questions. A small interpreter that does not use ADK says what each run must leave behind, and
`adk_crash/fuzz.py` compares. It found the case with several triggers.

A finding of a known shape gets a label. The label says that the shape was present, not that it caused the
difference. `--avoid` leaves the known shapes out, to look for others:

- Without the known shapes: 3000 graphs on main (`b970fc970`) and 1000 on 2.17.1, 26,956 runs with up to two
  faults each, no finding.
- With them, on main: 791 of 5,911 runs over 1000 graphs differ from the interpreter. 6 had no label; they are
  variants of the skipped node and of #7666 (`results/fuzz/`).

```
.venv/bin/python -m adk_crash.fuzz --seeds 0-20 --out fuzz.jsonl
.venv/bin/python repros/replay_case.py fuzz.jsonl <seed>    # one finding again, with real processes
```

## Bugs that ADK has fixed

The checks should catch bugs that are known to be there. `adk_crash/known_bugs.py` builds the graphs of
[#7618][7618] and [#7905][7905]. The fuzzer flags the first on 2.13.0 and the second on 2.14.0, and neither on
2.17.1. It sees #7905 as a replay timeout; the repeated run that the issue reports is caught by the sweep.

Of 600 random graphs without any fault it flags 139 on 2.13.0 and 130 on 2.14.0. On 2.17.1 it flags 13, all among
those, and all have a node with several triggers.

## Session stores

`adk_crash/store.py` puts a fault at every database call of one append. Both stores keep all of the events or none,
on both versions. The other lines it prints are known upstream or fixed on main (`results/store/README.md`).

```
.venv/bin/python -m adk_crash.store
```

## The tests

```
.venv/bin/python -m pytest tests -q -rxXs
```

The three files can run side by side. A test that lacks something is skipped and says what it needs:
`ADK_SAMPLE_RETRY` is the path of the retry sample's `agent.py`, which is not in the pip package, and the checks on
old releases look for `../venv-2.13.0` and `../venv-2.14.0`.

[7618]: https://github.com/google/adk-python/issues/7618
[7666]: https://github.com/google/adk-python/issues/7666
[7905]: https://github.com/google/adk-python/issues/7905
