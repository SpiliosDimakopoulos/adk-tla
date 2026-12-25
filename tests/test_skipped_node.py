"""A node that is stopped after its first event and before its result is skipped on resume.

The xfail tests state what the guides promise. They are strict, so they fail when ADK changes and
the README has to change with it.
"""
import os

import pytest
from conftest import needs, run

wrong_today = pytest.mark.xfail(
    strict=True, raises=AssertionError, reason="skipped on resume in google-adk 2.17.1"
)
backends = pytest.mark.parametrize("svc", ["sqlite", "db"])
resumable = pytest.mark.parametrize("res", ["0", "1"])
PROGRESS_EVENT = "repros/progress_event.py"
VARIANTS = "repros/variants.py"
ADK_SAMPLE = "repros/adk_sample.py"


@backends
@resumable
@wrong_today
def test_stopped_node_gives_its_result_to_the_next(tmp_path, svc, res):
    db = (tmp_path / "s.db").as_posix()
    first = run(PROGRESS_EVENT, "run", db, svc, res, code=9)
    if "ran: charge" not in first or "confirm" in first:
        raise RuntimeError(first)
    second = run(PROGRESS_EVENT, "resume", db, svc, res)
    if "ran: confirm(" not in second:
        raise RuntimeError(second)
    assert "ran: confirm('receipt for order-17')" in second


@pytest.mark.parametrize("case", ["function", "rerun_true"])
@wrong_today
def test_stopped_after_its_first_event(tmp_path, case):
    db = (tmp_path / "s.db").as_posix()
    run(VARIANTS, case, "run", db, code=9)
    second = run(VARIANTS, case, "resume", db)
    if "ran: confirm(" not in second:
        raise RuntimeError(second)
    assert "ran: confirm('receipt')" in second


@pytest.mark.parametrize("case", ["function", "rerun_true"])
def test_control_never_stopped(tmp_path, case):
    db = (tmp_path / "s.db").as_posix()
    assert "ran: confirm('receipt')" in run(VARIANTS, case, "full", db)


@pytest.mark.parametrize("case", ["function", "rerun_true"])
def test_control_stopped_before_its_first_event(tmp_path, case):
    db = (tmp_path / "s.db").as_posix()
    run(VARIANTS, case, "early", db, code=9)
    assert "ran: confirm('receipt')" in run(VARIANTS, case, "resume", db)


def sample():
    """ADK's contributing/samples/workflows/retry/agent.py; it is not in the pip package."""
    path = os.environ.get("ADK_SAMPLE_RETRY")
    return needs(path, "ADK_SAMPLE_RETRY=<path of ADK's workflows/retry/agent.py>")


def test_control_adk_sample_never_stopped(tmp_path):
    db = (tmp_path / "s.db").as_posix()
    assert "The weather is sunny" in run(ADK_SAMPLE, sample(), "full", db)


@wrong_today
def test_adk_sample_continues_after_a_stop(tmp_path):
    db = (tmp_path / "s.db").as_posix()
    run(ADK_SAMPLE, sample(), "run", db, code=9)
    second = run(ADK_SAMPLE, sample(), "resume", db, code=None)
    if "stored:" not in second or not ("ValidationError" in second or "run ended" in second):
        raise RuntimeError(second)
    assert "The weather is sunny" in second
