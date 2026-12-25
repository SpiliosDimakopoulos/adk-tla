"""A node reached from several branches without a JoinNode, over a resume.

Its stored runs are matched to the branches by number, but the branches may finish in another order
than in the first run. Then one result is handed over twice and another never.
"""
import pytest
from conftest import run

wrong_today = pytest.mark.xfail(
    strict=True, raises=AssertionError, reason="one result lost on resume in google-adk 2.17.1"
)


def result_of(branch):
    return f"yes to {branch}" if "ask" in branch else branch


def times_seen(tmp_path, answers, resumable, branches, backend="sqlite"):
    """For each branch, how many runs of the shared node got its result."""
    db = (tmp_path / "s.db").as_posix()
    out = run("repros/several_triggers.py", db, answers, resumable, branches, backend)
    names = branches.split(",")
    runs = {}  # a resumable app stores a replayed output again under the same path
    for line in out.split("stored:")[1].splitlines():
        path, arrow, output = line.partition("->")
        if arrow and runs.setdefault(path.strip(), output) != output:
            raise RuntimeError(out)
    if len(runs) != len(names):
        raise RuntimeError(out)
    return [sum(result_of(name) in output for output in runs.values()) for name in names]


@pytest.mark.parametrize("backend", ["sqlite", "db"])
@pytest.mark.parametrize("resumable", ["0", "1"])
@wrong_today
def test_question_stored_before_a_plain_result(tmp_path, resumable, backend):
    # slow_ fixes the order in which the two are stored; two instant branches would race for it
    assert times_seen(tmp_path, "all", resumable, "ask_a,slow_plain", backend) == [1, 1]


@pytest.mark.parametrize("resumable", ["0", "1"])
@wrong_today
def test_second_question_answered_first(tmp_path, resumable):
    assert times_seen(tmp_path, "last", resumable, "ask_a,ask_b") == [1, 1]


@pytest.mark.parametrize("backend", ["sqlite", "db"])
@pytest.mark.parametrize("resumable", ["0", "1"])
@pytest.mark.parametrize("branches", ["plain,slow_ask_a", "slow_ask_a,plain"])
def test_control_plain_result_stored_first(tmp_path, branches, resumable, backend):
    assert times_seen(tmp_path, "all", resumable, branches, backend) == [1, 1]


@wrong_today
def test_no_question_silent_branch_and_a_stop(tmp_path):
    db = (tmp_path / "s.db").as_posix()
    command = ("repros/several_triggers_crash.py", db, "silent,slow_plain", "use2", "1")
    first = run(*command, code=1)
    got = [line.strip() for line in first.splitlines() if "use got" in line]
    if got != ["use got None", "use got slow_plain"]:
        raise RuntimeError(first)
    second = run(*command)
    if "use got" not in second:
        raise RuntimeError(second)
    assert "use got slow_plain" in second
