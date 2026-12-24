"""A patch that changes dependencies is judged in the environment it asks for."""

import os
import pathlib
import subprocess
import sys

import pytest

from cidra.evidence import dependency_files
from cidra.nodes import fix
from cidra.state import SandboxResult

pytestmark = pytest.mark.req("VERIFY-DEPS")


def _diff(path, removed="six", added="# none"):
    return f"--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-{removed}\n+{added}\n"


@pytest.mark.parametrize("path", ["requirements.txt", "requirements-dev.txt", "dev-requirements.txt", "requirements/test.txt",
                                  "constraints.txt", "pyproject.toml", "api/setup.cfg", "setup.py"])
def test_a_removed_line_makes_it_a_dependency_change(path):
    assert dependency_files(_diff(path)) == [path]


def test_deletes_and_renames_count_and_source_files_do_not():
    assert dependency_files("--- a/requirements.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-six\n") == ["requirements.txt"]
    assert dependency_files("rename from requirements.txt\nrename to old.txt\n") == ["requirements.txt"]
    assert dependency_files(_diff("calc.py") + _diff("docs/requirements_guide.md")) == []


class _Session:
    def __init__(self, code=0):
        self.code, self.installs, self.ran = code, [], False

    def install(self, command, patched=()):
        self.installs.append((command, list(patched)))
        return SandboxResult(step="install", exit_code=self.code, stdout_tail="", stderr_tail="No matching distribution",
                             duration_s=0, timed_out=False)

    def run(self, step, command):
        self.ran = True
        return SandboxResult(step=step, exit_code=0, stdout_tail="", stderr_tail="", duration_s=0, timed_out=False)


def _verify(monkeypatch, session, diff):
    monkeypatch.setattr(fix, "session_for", lambda _: session)
    monkeypatch.setattr(fix.junit, "read_for_verification", lambda _: ({"test_a::test_x": "passed"}, None))
    return fix.verify_fix({"run_id": "r", "patch_applied": True, "fix_diff": diff, "target_tests": ["test_a.py::test_x"],
                           "install_command": "pip install -r requirements.txt"})


def test_reinstalls_from_the_patched_dependency_file_only(monkeypatch):
    session = _Session()
    assert _verify(monkeypatch, session, _diff("requirements.txt") + _diff("calc.py"))["verified"]
    assert session.installs == [("pip install -r requirements.txt", ["requirements.txt"])]


def test_a_source_only_patch_does_not_reinstall(monkeypatch):
    session = _Session()
    assert _verify(monkeypatch, session, _diff("calc.py"))["verified"] and not session.installs


def test_a_failed_reinstall_says_so_and_verifies_nothing(monkeypatch):
    session = _Session(code=1)
    out = _verify(monkeypatch, session, _diff("requirements.txt"))
    assert not out["verified"] and not session.ran
    assert "do not install after the patch" in out["verify_note"] and "No matching distribution" in out["verify_note"]


def test_a_patched_setup_py_is_never_run_with_network(monkeypatch):
    session = _Session()
    out = _verify(monkeypatch, session, _diff("setup.py") + _diff("calc.py"))
    assert not out["verified"] and not session.installs and not session.ran and "setup.py" in out["verify_note"]


def test_the_held_out_check_installs_what_the_patch_asks_for():
    # The evaluator has its own install after the patch. Missed, it judged a dependency
    # fix with the old packages. In a child process: eval.measure reads argv on import.
    probe = """
import contextlib, sys, types
sys.argv = ["measure.py", "--stub"]
import eval.measure as m
passed = types.SimpleNamespace(passed=True, stdout_tail="1 passed")
class Session(contextlib.nullcontext):
    def __init__(self, *a): self.enter_result = self
    apply_patch = run = lambda *a: passed
    def install(self, command, patched=()):
        print("INSTALL", command, patched)
        return passed
m.Session, m.prepare_checkout, m.remove_checkout = Session, lambda *a: "tree", lambda *a: None
diff = "".join(f"--- a/{f}\\n+++ b/{f}\\n@@ -1 +1 @@\\n-a\\n+b\\n" for f in ("requirements.txt", "setup.py", "calc.py"))
fx = {"id": "x", "repo": "r", "meta": {}, "overrides": {"install_command": "pip install -r requirements.txt", "python_version": "3.11"}}
m.held_out_check(fx, "sha", diff, {}, overlay=False)
"""
    run = subprocess.run([sys.executable, "-c", probe], cwd=pathlib.Path(__file__).parents[2], capture_output=True, text=True,
                         env={**os.environ, "CIDRA_ENV_FILE": os.devnull})
    assert "INSTALL pip install -r requirements.txt ['requirements.txt']" in run.stdout, run.stdout + run.stderr[-1500:]
