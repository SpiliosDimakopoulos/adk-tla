# A trial fix for the skipped node

[trial_fix.patch](trial_fix.patch) goes on top of PR [#7771][7771]. It was made at `91e2385c8` and
still applies at `fd2cbed09`, where the numbers below come from (Ubuntu 24.04, Python 3.12). It is an experiment, not a
proposal. A run that sent events but has no result also stores the PR's completion marker, and on resume a node is
skipped only when the marker is there.

With it, a function node that sends a message and dies runs again, also with `rerun_on_resume=True` and after a
cancel, and so does ADK's retry sample. `SequentialAgent` and custom agents are not fixed.

[unit_test.patch](unit_test.patch) is a test for ADK's `test_workflow_failures.py`. It fails on main at
`229e79b64` and on the PR alone (the next node gets `None`), and passes with the trial fix.

It has a price:

- 12 tests in `tests/unittests/workflow` fail that pass on the PR alone: 6 count events exactly, 5 expect the old
  skip, and 1 checks the order of checkpoints (I did not look into why). I ran only that folder.
- Every such run stores one more event.
- A session saved before the change has no marker, so its finished nodes without a result would run again.

The patch leaves agents out. In a first try with every node type, 32 tests failed in the same folder against 3 on
the PR alone (on Windows, at the older commit). Most of them were about agents, which normally end with a message
and no output.

[7771]: https://github.com/google/adk-python/pull/7771
