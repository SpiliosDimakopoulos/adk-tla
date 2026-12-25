# adk-tla

Does a workflow in Google's Agent Development Kit ([adk-python](https://github.com/google/adk-python)) really
continue where it stopped? The code here cuts a run at every event that ADK stores, resumes it, and compares the
result with what the workflow should have produced. The two cases below were then repeated with real processes,
and a small TLA+ model shows why they happen.

Both cases lose a node's result without an error. They happen on `google-adk==2.17.1` and on main at
`229e79b64` (24 December 2026).

```
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt      # Windows: .venv\Scripts\python
```

## 1. A node that stopped after a progress message is skipped

`charge` sends "charging..." and the process dies before it returns its receipt. On resume `charge` does not
run again, and `confirm` gets `None`.

```
$ python repros/skipped_after_progress.py            # the process dies inside charge, prints nothing
$ python repros/skipped_after_progress.py resume
confirm got None
run ended
```

The script keeps its session in `repro.db`; delete that file before you start again.

ADK's own [retry sample][sample] does this too when it is stopped after "Getting weather...". There the next
node declares a `str` input, so the resume fails with a `ValidationError`, and so does every later one I tried.

On resume, ADK takes a node that stored events but no output as finished with `None` ([code][intercept]).
A node that really returned `None` leaves the same events behind, so the check cannot tell the two apart and
removing it would run finished nodes again. The store needs one more fact: that the node finished. PR
[#7771][7771] adds such a marker for nodes that left no event at all, and names the others as a follow-up. I
[tried that follow-up](docs/trial_fix.md): it fixes this case, but 12 of ADK's workflow tests fail with it.
[docs/unit_test.patch](docs/unit_test.patch) adds a test for this case to ADK's own suite.

## 2. A node with several triggers loses the user's answer

`use` is reached from two branches and runs once for each. One branch asks the user a question, the other
looks something up. After the answer, `use` gets the lookup result a second time and never sees the answer.
Nothing has to crash.

```
$ python repros/answer_lost.py
--- user: hi
use got lookup result
--- user: the answer
use got lookup result
```

ADK numbers the runs of a node in the order its triggers arrive ([code][start]). After a resume they can arrive
in another order, and then a stored run is matched to the wrong trigger. A fix would have to store which trigger
started each run. In the model that alone is not enough, because replayed runs can then block each other.

Issue [#8358][8358] and PR [#8369][8369] are about replay in graphs with loops and may have the same cause. I
have not compared them with this case, so I do not claim that it is new.

## More

- [docs/evidence.md](docs/evidence.md): versions, session stores and variants tried, what is not affected,
  what ADK's guides promise, and the limits of all this.
- [docs/how_it_checks.md](docs/how_it_checks.md): the sweep, the fuzzer, and how to run them.
- [docs/model.md](docs/model.md): the TLA+ model and what it says about possible fixes.

```
.venv/bin/python -m pytest tests -q -rxXs
```

The tests state what the guides promise, so the ones for these two cases are expected failures. If ADK fixes
them they start to pass, the suite fails, and this page needs an update.

The completion marker is the work of AkshayShah03 in [#7771][7771], for issue [#7666][7666]. The method comes from
[langgraph-tla](https://github.com/SpiliosDimakopoulos/langgraph-tla). MIT license.

[7666]: https://github.com/google/adk-python/issues/7666
[7771]: https://github.com/google/adk-python/pull/7771
[8358]: https://github.com/google/adk-python/issues/8358
[8369]: https://github.com/google/adk-python/pull/8369
[sample]: https://github.com/google/adk-python/blob/b970fc97097595c0849651cddedab5bc8738089a/contributing/samples/workflows/retry/agent.py
[intercept]: https://github.com/google/adk-python/blob/b970fc97097595c0849651cddedab5bc8738089a/src/google/adk/workflow/utils/_replay_interceptor.py#L183-L196
[start]: https://github.com/google/adk-python/blob/b970fc97097595c0849651cddedab5bc8738089a/src/google/adk/workflow/_workflow.py#L822-L838
