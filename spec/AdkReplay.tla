----------------------------- MODULE AdkReplay -----------------------------
(* How an ADK Workflow is resumed from its stored events, reduced to two
   mechanisms of google/adk-python b970fc970 (the same in release 2.17.1):

   1. what a node with stored events but no stored result does on resume
      (workflow/utils/_replay_interceptor.py, check_interception, case 6);
   2. how a stored run of a node with several triggers is matched to a trigger
      (workflow/_workflow.py, _start_node_task: a counter per node, in the
      order the triggers arrive).

   Graph: START -> b -> use, one edge pair per branch b, and no JoinNode, so
   `use` runs once per branch. Storing one event is atomic. A crash loses
   everything but the store. Resume starts from START again and replays.
   Assumed: a replay takes no time, so on resume no branch that really runs
   stores or returns anything while a replay can still make progress.

   Left out: routes, joins, loops, retries, nested workflows, rerun_on_resume,
   a crash while an event is stored (all or nothing in the shipped stores). *)
EXTENDS Naturals, Sequences, FiniteSets

CONSTANTS
  Kind,       \* one kind per branch: "value" stores its result; "msgvalue" stores a message,
              \* then its result; "none" returns None; "msgnone" stores a message, then
              \* returns None; "ask" asks the user, and the answer is its result
  Marker,     \* what tells a finished run without a result from one that was stopped:
              \* "none"    2.17.1 and main: nothing; stored events mean finished
              \* "pr7771"  PR 7771: a marker, only for runs that stored no other event
              \* "all"     a marker for every run without a result
              \* "rerun"   nothing; stored events without a result mean stopped
  RunIds,     \* how a stored run of `use` finds its trigger:
              \* "arrival" by number, in the order the triggers arrive (the code)
              \* "source"  by the branch that triggered it
              \* "source+order" the same, and a trigger whose stored run may not pass yet
              \*           lets later triggers go first
  Resumable,  \* is_resumable: a replayed result that was not stored yet is stored on resume
  MaxCrashes

Branches == 1..Len(Kind)
None == <<"None", 0>>
Result(b) == CASE Kind[b] \in {"value", "msgvalue"} -> <<"result of", b>>
               [] Kind[b] = "ask" -> <<"answer to", b>>
               [] OTHER -> None

VARIABLES
  store,    \* the session's events, in order
  phase,    \* "run", "asking" (the user), "done", "diverged" (ADK's replay timeout)
  br,       \* branch -> "run", "mid" (its message is stored), "replay", "waiting", "done"
  order,    \* this turn's recorded order of results (ReplaySequenceBarrier)
  passed,   \* the runs that finished in this turn
  buf,      \* triggers of `use` not started yet
  started,  \* runs of `use` started in this turn
  cur,      \* the run of `use` in progress, or <<>>
  crashes,
  finished, \* history: branches that returned, as far as their code can tell
  reran     \* history: branches executed again after they had returned

vars == <<store, phase, br, order, passed, buf, started, cur, crashes, finished, reran>>

Has(s, k, what) == \E i \in 1..Len(s) : s[i].run = k /\ s[i].what = what
Ev(k, what) == [run |-> k, what |-> what, input |-> <<>>]
B(b) == <<"branch", b>>
U(r) == <<"use", r>>
Range(q) == {q[i] : i \in 1..Len(q)}

(* _scan_sequence: a result or a question places a run; a question's place moves
   if a result follows; a result's place is final. Messages place nothing. *)
RECURSIVE Scan(_, _, _, _)
Scan(s, i, q, final) ==
  IF i > Len(s) THEN q
  ELSE LET e == s[i] IN
       IF e.what \notin {"result", "question"} \/ e.run \in final
       THEN Scan(s, i + 1, q, final)
       ELSE Scan(s, i + 1, Append(SelectSeq(q, LAMBDA k : k # e.run), e.run),
                 IF e.what = "result" THEN final \cup {e.run} ELSE final)

(* check_interception for a branch: run it, or replay it from the store. *)
Replays(s, b) ==
  \/ \E w \in {"result", "question", "marker"} : Has(s, B(b), w)
  \/ Has(s, B(b), "message") /\ Marker \in {"none", "pr7771"}

(* What a replayed branch hands on: its stored result or answer, else None. *)
Replayed(s, b) == IF Has(s, B(b), "result") \/ Has(s, B(b), "answer") THEN Result(b) ELSE None

Turn(s) ==
  /\ store' = s
  /\ phase' = "run"
  /\ br' = [b \in Branches |-> IF Replays(s, b) THEN "replay" ELSE "run"]
  /\ order' = Scan(s, 1, <<>>, {})
  /\ passed' = {} /\ buf' = <<>> /\ started' = 0 /\ cur' = <<>>
  /\ reran' = reran \cup {b \in finished : ~Replays(s, b)}

Init ==
  /\ store = <<>> /\ phase = "run" /\ br = [b \in Branches |-> "run"]
  /\ order = <<>> /\ passed = {} /\ buf = <<>> /\ started = 0 /\ cur = <<>>
  /\ crashes = 0 /\ finished = {} /\ reran = {}

(* A replayed run waits for every run recorded before it. *)
MayPass(k) == \A i, j \in 1..Len(order) : (order[j] = k /\ i < j) => order[i] \in passed

ReplaysFirst ==
  /\ \A b \in Branches : ~(br[b] = "replay" /\ MayPass(B(b)))
  /\ cur # <<>> => ~(Has(store, cur[1].run, "result") /\ MayPass(cur[1].run))

Trigger(b, v) == buf' = Append(buf, [source |-> b, input |-> v])

Message(b) ==
  /\ phase = "run" /\ ReplaysFirst /\ br[b] = "run" /\ Kind[b] \in {"msgvalue", "msgnone"}
  /\ store' = Append(store, Ev(B(b), "message"))
  /\ br' = [br EXCEPT ![b] = "mid"]
  /\ UNCHANGED <<phase, order, passed, buf, started, cur, crashes, finished, reran>>

Return(b) ==
  /\ phase = "run" /\ ReplaysFirst
  /\ br[b] = IF Kind[b] \in {"msgvalue", "msgnone"} THEN "mid" ELSE "run"
  /\ passed' = passed \cup {B(b)}
  /\ IF Kind[b] = "ask"
     THEN /\ store' = Append(store, Ev(B(b), "question"))
          /\ br' = [br EXCEPT ![b] = "waiting"]
          /\ UNCHANGED <<buf, finished>>
     ELSE /\ store' = IF Result(b) # None THEN Append(store, Ev(B(b), "result"))
                      ELSE IF Marker = "all" \/ (Marker = "pr7771" /\ Kind[b] = "none")
                      THEN Append(store, Ev(B(b), "marker"))
                      ELSE store
          /\ br' = [br EXCEPT ![b] = "done"]
          /\ finished' = finished \cup {b}
          /\ Trigger(b, Result(b))
  /\ UNCHANGED <<phase, order, started, cur, crashes, reran>>

(* Replays that finish together are handled in recorded order, and those without
   a recorded place after them (_run_loop, sorted_done). *)
Replay(b) ==
  /\ phase = "run" /\ br[b] = "replay" /\ MayPass(B(b))
  /\ B(b) \notin Range(order) =>
       \A c \in Branches : br[c] = "replay" /\ B(c) \in Range(order) => ~MayPass(B(c))
  /\ passed' = passed \cup {B(b)}
  /\ IF Has(store, B(b), "question") /\ ~Has(store, B(b), "answer")
     THEN /\ br' = [br EXCEPT ![b] = "waiting"]
          /\ UNCHANGED <<store, buf>>
     ELSE /\ br' = [br EXCEPT ![b] = "done"]
          /\ Trigger(b, Replayed(store, b))
          /\ store' = IF Resumable /\ Replayed(store, b) # None /\ ~Has(store, B(b), "result")
                      THEN Append(store, Ev(B(b), "result")) ELSE store
  /\ UNCHANGED <<phase, order, started, cur, crashes, finished, reran>>

RunOf(t) == U(IF RunIds = "arrival" THEN started + 1 ELSE t.source)
Blocked(t) == RunIds = "source+order" /\ Has(store, RunOf(t), "result") /\ ~MayPass(RunOf(t))

StartUse ==
  /\ phase = "run" /\ cur = <<>>
  /\ \E i \in 1..Len(buf) :
       /\ ~Blocked(buf[i]) /\ \A j \in 1..(i - 1) : Blocked(buf[j])
       /\ cur' = <<[run |-> RunOf(buf[i]), trigger |-> buf[i]]>>
       /\ buf' = SubSeq(buf, 1, i - 1) \o SubSeq(buf, i + 1, Len(buf))
  /\ started' = started + 1
  /\ UNCHANGED <<store, phase, br, order, passed, crashes, finished, reran>>

(* A stored run is replayed whatever its trigger is now; else `use` runs. Its
   result records what it was given. *)
FinishUse ==
  /\ phase = "run" /\ cur # <<>>
  /\ LET k == cur[1].run IN
     /\ IF Has(store, k, "result")
        THEN MayPass(k) /\ UNCHANGED store
        ELSE store' = Append(store, [run |-> k, what |-> "result", input |-> cur[1].trigger])
     /\ passed' = passed \cup {k}
  /\ cur' = <<>>
  /\ UNCHANGED <<phase, br, order, buf, started, crashes, finished, reran>>

Quiet == cur = <<>> /\ buf = <<>> /\ \A b \in Branches : br[b] \in {"waiting", "done"}

EndTurn ==
  /\ phase = "run" /\ Quiet
  /\ phase' = IF \E b \in Branches : br[b] = "waiting" THEN "asking" ELSE "done"
  /\ UNCHANGED <<store, br, order, passed, buf, started, cur, crashes, finished, reran>>

Answer(b) ==
  /\ phase = "asking" /\ br[b] = "waiting"
  /\ Turn(Append(store, Ev(B(b), "answer")))
  /\ UNCHANGED <<crashes, finished>>

CrashAndResume ==
  /\ phase = "run" /\ crashes < MaxCrashes
  /\ crashes' = crashes + 1
  /\ Turn(store)
  /\ UNCHANGED finished

Step == \/ \E b \in Branches : Message(b) \/ Return(b) \/ Replay(b)
        \/ StartUse \/ FinishUse \/ EndTurn

(* Every replayed run waits for another: ADK raises "Replay divergence". *)
Diverge ==
  /\ phase = "run" /\ ~ENABLED Step
  /\ phase' = "diverged"
  /\ UNCHANGED <<store, br, order, passed, buf, started, cur, crashes, finished, reran>>

Next == \/ Step \/ CrashAndResume \/ Diverge
        \/ \E b \in Branches : Answer(b)
        \/ phase \in {"done", "diverged"} /\ UNCHANGED vars

Spec == Init /\ [][Next]_vars /\ WF_vars(Step) /\ WF_vars(\E b \in Branches : Answer(b))

UseInputs == {store[i].input : i \in {j \in 1..Len(store) : store[j].run[1] = "use"}}

(* `use` is only ever given what the branch really returned, *)
InputIsTheResult == \A t \in UseInputs : t.input = Result(t.source)
(* and once the workflow is done, it has been given every branch's result. *)
EveryBranchUsed == phase = "done" => \A b \in Branches : \E t \in UseInputs : t.source = b
(* A node that returned is not executed a second time. *)
FinishedNotRerun == reran = {}
NoDivergence == phase # "diverged"
Ends == <>(phase \in {"done", "diverged"})
=============================================================================
