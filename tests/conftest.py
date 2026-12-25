"""Most tests start a script that dies on purpose, then a second process on the same file."""
import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class BrokenRepro(Exception):
    """The script did not run as intended. Not an AssertionError, so an xfail test fails on it."""


def python_of(venv):
    for python in ("bin/python", "Scripts/python.exe"):
        path = ROOT.parent / f"venv-{venv}" / python
        if path.exists():
            return str(path)


def needs(thing, what):
    """Skip without it, except in CI (REPROS_REQUIRED=1), where nothing may be skipped silently."""
    if not thing:
        if os.environ.get("REPROS_REQUIRED"):
            raise BrokenRepro(f"{what} is missing")
        pytest.skip(f"needs {what}")
    return thing


def run(*args, code=0, python=sys.executable):
    """Output of one process. code: the exit code it must end with (None: any)."""
    p = subprocess.run(
        [python, *map(str, args)],
        cwd=ROOT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=240,
    )
    if code is not None and p.returncode != code:
        output = f"{p.stdout[-1500:]}\n{p.stderr[-2500:]}"
        raise BrokenRepro(f"exit {p.returncode}, wanted {code}\n{output}")
    return p.stdout + (p.stderr if code is None else "")
