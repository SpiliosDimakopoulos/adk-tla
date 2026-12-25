"""The fuzzer finds two bugs that ADK has since fixed, and is quiet where nothing is known."""
import pytest
from conftest import needs, python_of, run


@pytest.mark.parametrize("bug,version", [("7618", "2.13.0"), ("7905", "2.14.0")])
def test_known_bug_is_caught(bug, version):
    python = needs(python_of(version), f"../venv-{version} (tools/setup_linux.sh)")
    lines = run("-m", "adk_crash.known_bugs", bug, python=python).splitlines()
    assert len(lines) == 2 and all(line.startswith(version) for line in lines)
    assert any(not line.endswith("[]") for line in lines), lines


@pytest.mark.parametrize("bug", ["7618", "7905"])
def test_fixed_bug_is_quiet(bug):
    lines = run("-m", "adk_crash.known_bugs", bug).splitlines()
    assert len(lines) == 2 and all(line.endswith("[]") for line in lines), lines


def test_fuzz_with_known_shapes_off(tmp_path):
    out = run(
        "-m", "adk_crash.fuzz", "--seeds", "100000-100006", "--cuts", "2", "--workers", "2",
        "--avoid", "early,none,multi", "--out", tmp_path / "f.jsonl",
    )
    assert "6 graphs" in out and " 0 with a finding" in out, out


def test_store_faults_all_or_nothing_sqlite():
    out = run(
        "-m", "adk_crash.store", "--backends", "sqlite", "--parts", "before,after,cancel"
    )
    assert "sqlite: 33 faults, 0 findings" in out, out
