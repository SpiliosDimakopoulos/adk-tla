# Evidence and limits

"The release" is `google-adk==2.17.1`. "Main" is commit `b970fc970` unless a line says otherwise. On
24 December 2026 main was `229e79b64`. Its workflow, runner and app code differs from `b970fc970` only in the
event summarizer, and the two short scripts of the README print the same there.

## A node that stopped after a progress message

`repros/progress_event.py` is the longer form of the README's script. It takes the session store and
`is_resumable` as arguments:

```
python repros/progress_event.py run t.db sqlite 1      # stops inside charge, after its message
python repros/progress_event.py resume t.db sqlite 1   # ran: confirm(None)
```

The result is lost in 8 of 8 combinations: the release and main (here `62c2077`), `SqliteSessionService` and
`DatabaseSessionService`, `is_resumable` on and off (`results/progress_event.txt`).

It also happens

- with `rerun_on_resume=True`, when the caller cancels the run, and for a custom `BaseAgent` that stopped
  halfway (`results/variants.txt`);
- to a `rerun_on_resume=True` node that asked the user, got its answer and died after a progress message. If it
  dies before the message it runs again (`results/answered_then_progress.txt`);
- to ADK's retry sample, unedited (`results/adk_sample.txt`). Two more resumes on the release end with the same
  `ValidationError`;
- to a `SequentialAgent` node from the start, because it stores its own `agent_state` event before its first
  sub-agent speaks.

It does not happen to a function node that stops before its first event, or to an `LlmAgent` node with a tool call
that stops before its final answer (tried with a fake model). Both run again.

`results/none_control.txt` shows why the check alone cannot be fixed: a node that sends the message and really
returns `None` leaves the same stored events as one that died.

What the guides say:

- An invocation whose process crashed can be continued ([resumability][g-resume]).
- With `rerun_on_resume=True` "the node runs again from the top" ([base_node][g-base]). With the default `False`,
  the same page says "the node does not run again", in a passage about nodes that asked the user a question.
- The [retry guide][g-retry] knows the problem for retries: a child cancelled after a message "looks finished to
  the replay".

Related work upstream:

- [#7666][7666] is the opposite error, a finished node that runs again.
- PR [#7771][7771] fixes that with a completion marker. At `91e2385c8` it gives the same results as main in the
  cases above, and at `fd2cbed09` in the short script and the retry sample, because it writes no marker for a run that left other events.
- [#8779][8779] is a neighbour in the same check: a route chosen before a question makes the node look finished.

## A node with several triggers

`repros/several_triggers.py` is the longer form of `answer_lost.py`, with real processes and a choice of branches:

```
$ python repros/several_triggers.py t2.db all 1 ask_a,slow_plain   # START->ask_a->use, START->slow_plain->use
     use got slow_plain
     use got slow_plain     # should be the user's answer
```

The answer is lost in 16 of 16 runs: the release and main, both session stores, `is_resumable` on and off, the
answer sent with and without `invocation_id` (`results/several_triggers/backends_and_call_form.txt`; the other
files named here are in the same folder).

In this graph the order in which the session store got things decides, not the order of the edges. The answer is
lost when the question was stored before the plain result and kept when it was stored after it, in 30 of 30 runs
(`stored_order.txt`). Two branches that take no time make this a race: on a busy PC, 4 of 20 such runs came
out right.

Two questions lose one answer when the second is answered first (`answers_out_of_order.txt`). Answered in order,
they lose one only with `is_resumable` on, so the stored order does not explain every graph.

It can happen without a question too: one branch returns `None` after a message, a plain branch is slower, and
the process dies while the node handles the second. `crash_no_question.txt` has this and some shapes that stay
correct.

The shared node has to leave a result or an event in the first turn. If it returns `None` and sends nothing,
nothing is stored for it (that is #7666), so it runs once more for each branch and the answer does arrive. With
PR #7771, which records such runs, the answer is lost there as well (`none_successor.txt`).

What the guides say:

- Resume "does not execute those a second time" ([workflow][g-workflow]).
- The user's response "becomes the node's output and is passed to the next node" ([request_input][g-ask]).
- The workflow guide also says that a node runs once all its predecessors have completed. That does not describe
  a node with several triggers; the sample `workflows/multi_triggers` does.

[#8358][8358] and PR [#8369][8369] are about another replay problem, a timeout in graphs with loops. With that
PR (`9d65a6d27`) applied to `229e79b64`, the script of #8358 finishes and both short scripts of the README print
what they print without it.

## Limits

- `DatabaseSessionService` was run on sqlite only, and no real language model was called.
- The test suite gives 19 passed and 14 expected failures with Python 3.12, on Windows and on Ubuntu 24.04. The
  GitHub workflow in `.github/` has not run yet; its steps were run by hand on Ubuntu.
- `results/sweep/` was recorded at `62c2077`. `_replay_interceptor.py` is the same file at `b970fc970`.
- The fuzzer's search for other shapes leaves out nodes that wait for several inputs, so it says nothing about them.
- A finding where one append raises and the process lives on has no replay with real processes.
- The model has its own limits, listed in [model.md](model.md).

[7666]: https://github.com/google/adk-python/issues/7666
[7771]: https://github.com/google/adk-python/pull/7771
[8358]: https://github.com/google/adk-python/issues/8358
[8369]: https://github.com/google/adk-python/pull/8369
[8779]: https://github.com/google/adk-python/issues/8779
[g-resume]: https://github.com/google/adk-python/blob/b970fc97097595c0849651cddedab5bc8738089a/docs/guides/apps/resumability/index.md?plain=1#L180
[g-base]: https://github.com/google/adk-python/blob/b970fc97097595c0849651cddedab5bc8738089a/docs/guides/workflow/base_node/index.md?plain=1#L107-L109
[g-retry]: https://github.com/google/adk-python/blob/b970fc97097595c0849651cddedab5bc8738089a/docs/guides/workflow/retry_config/index.md?plain=1#L130
[g-workflow]: https://github.com/google/adk-python/blob/b970fc97097595c0849651cddedab5bc8738089a/docs/guides/workflow/workflow/index.md?plain=1#L76
[g-ask]: https://github.com/google/adk-python/blob/b970fc97097595c0849651cddedab5bc8738089a/docs/guides/events/request_input/index.md?plain=1#L49
