# The model

`spec/AdkReplay.tla` has a few branches that all lead to one node, a store that only grows, crashes and resume.
Two constants pick the mechanism: `Marker` is how a finished run without a result is told from a stopped one, and
`RunIds` is how a stored run finds its trigger. Each file `spec/<name>.cfg` is one choice of these. 11 end in a
violation and 6 hold.

```
bash tools/tlc_all.sh out/tlc        # all of them; compare with results/tlc/verdicts.txt
python tools/trace.py results/tlc/skipped_message_then_crash.out    # a counterexample, one line per step
```

This needs Java, bash, curl and sha256sum; `tools/get_tla.sh` fetches the pinned `tla2tools.jar`.

"States" are distinct states. Where a rule is violated, they are the ones found when TLC stopped.

| cfg | verdict | states | what it says |
|---|---|---|---|
| **Stored events, no stored result** | | | |
| i7666 | `FinishedNotRerun` violated | 5 | [#7666][7666]: a finished node that left no event runs again |
| i7666_pr7771 | holds | 27 | the same with the marker of PR [#7771][7771] |
| skipped_message_then_crash | `InputIsTheResult` violated | 18 | a node stopped between its message and its result is skipped |
| skipped_pr7771 | `InputIsTheResult` violated | 18 | the same with #7771's marker, which is not written for a run that left other events |
| skipped_always_rerun | `FinishedNotRerun` violated | 8 | no skip at all: a node that returned `None` after a message runs again |
| skipped_marker_on_every_run | holds | 66 | a marker for every run without a result, every kind of node |
| **Several triggers of one node, matched by number (the code)** | | | |
| triggers_ask_and_value | `EveryBranchUsed` violated | 39 | a question and a plain branch, no crash |
| triggers_two_asks | `EveryBranchUsed` violated | 68 | two questions answered one at a time, `is_resumable` on |
| triggers_two_asks_not_resumable | `EveryBranchUsed` violated | 69 | the same with `is_resumable` off |
| triggers_silent_branch_crash | `EveryBranchUsed` violated | 275 | a branch that returns `None` after a message, a plain branch, one crash |
| triggers_silent_branch_marker | `EveryBranchUsed` violated | 402 | the same with a marker for every run without a result |
| triggers_silent_and_two_values_crash | `EveryBranchUsed` violated | 4,459 | a silent branch and two plain ones, one crash |
| triggers_two_values_crash | holds | 353 | two plain branches and crashes: the recorded order protects the match |
| **Several triggers, other ways to match** | | | |
| fix_source_only | `NoDivergence` violated | 12,327 | runs matched by source only, `is_resumable` off: replays block each other |
| fix_both | holds | 18,505 | marker, source, and later triggers may pass a blocked one; three kinds of branch, two crashes |
| fix_both_not_resumable | holds | 16,834 | the same with `is_resumable` off |
| fix_both_silent | holds | 15,831 | the same fixes, two questions and a silent branch |

## What it suggests for a fix

The skipped node needs a marker for every run that ends without a result. Removing the skip only trades it for the
error of #7666.

For several triggers, stored runs have to be matched by the branch that triggered them. That alone is not enough,
because replays can then block each other. In a loop the same branch triggers a node several times, so a real fix
has to identify the single trigger, not only its branch. The model has no loops and says nothing about that.

## How far to trust it

Every kind of violation in the code as it is was seen on the real library too. The rows about other rules
(`skipped_always_rerun`, `skipped_marker_on_every_run`, `triggers_silent_branch_marker`, `fix_*`) are the model only.

It has been wrong once. The first version predicted a loss that ADK does not have, because replays that finish
together are sorted by their recorded order. The spec now does that.

Not modelled: routes, joins, loops, retries, nested workflows, `rerun_on_resume`. The model assumes that replays
finish before any node really runs. Without that assumption two plain branches fail as well, which was not seen in
reality.

[7666]: https://github.com/google/adk-python/issues/7666
[7771]: https://github.com/google/adk-python/pull/7771
