# The volume run of the fuzzer (23 Dec 2026)

`tools/volume.sh 3000` on Linux, main = `b970fc970`, release = 2.17.1. The raw rows (40 MB) are not in
git; `<part>.txt` is the summary of a part and `<part>.hits.jsonl` has every row with a finding.

| Part | Version | Graphs | Runs | With a finding |
|---|---|---|---|---|
| hunt-main, known shapes left out | main | 3000 | 20,208 | 0 |
| hunt-rel, known shapes left out | 2.17.1 | 1000 | 6,748 | 0 |
| all-main, everything on | main | 1000 | 5,911 | 791 |
| known_bugs-213, no faults | 2.13.0 | 600 | 600 | 139 |
| known_bugs-214, no faults | 2.14.0 | 600 | 600 | 130 |
| known_bugs-rel, no faults | 2.17.1 | 600 | 600 | 13 |

126 of the 139 and 117 of the 130 are clean on 2.17.1. The 13 are flagged on all three releases.

A label says that a known shape was present when the run resumed, not that it caused the difference.

**Rows without a label.** The 23 on the old releases are replay timeouts. The 6 on main are two shapes, both on
2.17.1 too (`repros/unlabelled.py`, `results/unlabelled.txt`):
- 5: a node fails once, is retried and returns `None`. Only the error is stored, so it runs again (#7666).
- 1: a node sent a message, set `ctx.state` and returned, and the process died before the state was stored.
  On resume the node is skipped and the change is lost. Same cause as behaviour 1.

**Replays with real processes** (`repros/replay_case.py`, on Windows, `replays.txt`): every row without a label, all 13
of known_bugs-rel and a random row of each other kind, 85 in all. 78 end the same way (for 4 of them only the part that is
printed was compared). 4 were refused, their cut needs a wrapper. 3 show no difference: in one the cut never
fired, it is the state case above; in two the lost node is in a parallel branch and has to be halfway
at the moment of the crash, which the replay did not hit.
