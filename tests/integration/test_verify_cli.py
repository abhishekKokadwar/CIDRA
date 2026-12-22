"""`cidra verify` reruns a fix's verification in the real sandbox (ROADMAP M2):
the target must fail before the patch, pass after it, and nothing may break.
Needs Docker and the sandbox image (CI builds both)."""

import argparse
import os
import subprocess
import sys

import pytest

from cidra import cli, config
from cidra.sandbox.runner import client

try:
    client().ping()
except Exception:  # noqa: BLE001 - no daemon: nothing to test here
    pytest.skip("Docker is not available", allow_module_level=True)

pytestmark = pytest.mark.req("M2-RERUN")

GOOD = "--- a/calc.py\n+++ b/calc.py\n@@ -1,2 +1,2 @@\n def add(a, b):\n-    return a - b\n+    return a + b\n"
WRONG = "--- a/calc.py\n+++ b/calc.py\n@@ -1,2 +1,2 @@\n def add(a, b):\n-    return a - b\n+    return a * b\n"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKTREE_ROOT", str(tmp_path / "worktrees"))
    path = tmp_path / "repo"
    path.mkdir()
    (path / "requirements.txt").write_text("")
    (path / "calc.py").write_text("def add(a, b):\n    return a - b\n")
    (path / "test_calc.py").write_text("from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n\n\n"
                                       "def test_zero():\n    assert add(0, 0) == 0\n")
    for args in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "init"]):
        subprocess.run(["git", *args], cwd=path, check=True)
    return path


def _verify(repo, patch: str) -> int:
    (repo.parent / "fix.diff").write_text(patch)
    return cli.verify_run(argparse.Namespace(
        patch=str(repo.parent / "fix.diff"), sha="HEAD", source=str(repo),
        install="pip install --quiet -r requirements.txt", test="python -m pytest -q 2>&1",
        target=["test_calc.py::test_add"]))


def test_a_real_fix_verifies_and_shows_the_target_going_green(repo, capsys):
    assert _verify(repo, GOOD) == 0
    out = capsys.readouterr().out
    assert "| `test_calc::test_add` (target) | failed | passed |" in out and "Verified." in out


def _run_public_cli(command, repo, patch, *, expected="not_verified"):
    args = [sys.executable, "-m", "cidra.cli", command, "--source", str(repo), "--target", "test_calc.py::test_add"]
    if command == "verify":
        args += ["--sha", "HEAD", "--patch", str(patch)]
    else:
        subprocess.run(["git", "apply", str(patch)], cwd=repo, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "candidate"],
                       cwd=repo, check=True)
        args += ["--base", "HEAD^", "--head", "HEAD"]
    output = repo.parent / "output.txt"
    env = {**os.environ, "GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(repo.parent / "summary.md"),
           "CIDRA_WORKTREE_ROOT": str(repo.parent / "worktrees"), "PYTHONIOENCODING": "utf-8"}
    run = subprocess.run(args, env=env, capture_output=True, encoding="utf-8")
    assert run.returncode == (0 if expected == "verified" else 1), run.stdout + run.stderr
    if command == "check-pr":
        assert output.read_text().strip() == f"verdict={expected}"
    return run.stdout


@pytest.fixture
def off_by_one(repo):
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b + 1\n")
    (repo / "test_calc.py").write_text("from calc import add\n\n\ndef test_add():\n    assert add(1, 1) == 2\n")
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "add(1, 1) must return 2"],
                   cwd=repo, check=True)
    return repo


def test_public_check_pr_refuses_expected_result_only(off_by_one):
    patch = off_by_one.parent / "expectation.diff"
    patch.write_text("--- a/test_calc.py\n+++ b/test_calc.py\n@@ -4,2 +4,2 @@\n def test_add():\n"
                     "-    assert add(1, 1) == 2\n+    assert add(1, 1) == 3\n")
    out = _run_public_cli("check-pr", off_by_one, patch, expected="refused")
    assert "test_add changed its expected result from `2` to `3`" in out
    assert "Changing the expected result alone needs human review." in out


def test_public_check_pr_verifies_a_genuine_fix(off_by_one):
    patch = off_by_one.parent / "good.diff"
    patch.write_text("--- a/calc.py\n+++ b/calc.py\n@@ -1,2 +1,2 @@\n def add(a, b):\n"
                     "-    return a + b + 1\n+    return a + b\n")
    out = _run_public_cli("check-pr", off_by_one, patch, expected="verified")
    assert "| `test_calc::test_add` (target) | failed | passed |" in out


@pytest.mark.parametrize("command", ["verify", "check-pr"])
def test_required_target_absent(repo, command):

    # The suite collects the feature test only in installations that provide add.
    tests = repo / "test_calc.py"
    tests.write_text("import calc\n\nif hasattr(calc, 'add'):\n"
                     "    def test_add():\n        assert calc.add(1, 2) == 3\n\n"
                     "def test_import():\n    assert calc.__name__ == 'calc'\n")
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "feature suite"],
                   cwd=repo, check=True)
    patch = repo.parent / "rename.diff"
    patch.write_text("--- a/calc.py\n+++ b/calc.py\n@@ -1,2 +1,2 @@\n"
                     "-def add(a, b):\n+def subtract(a, b):\n     return a - b\n")
    out = _run_public_cli(command, repo, patch)
    assert "required test absent from post-patch JUnit report: test_calc.py::test_add" in out


@pytest.mark.parametrize("command", ["verify", "check-pr"])
def test_required_target_skipped(repo, command):
    # The baseline test already uses importorskip for an optional backend.
    # Changing the backend name in application code makes pytest exit 0 with one skip.
    source = repo / "calc.py"
    source.write_text("backend = 'math'\n" + source.read_text())
    test = repo / "test_calc.py"
    test.write_text("import pytest\nimport calc\n" + test.read_text().replace(
        "def test_add():", "def test_add():\n    pytest.importorskip(calc.backend)"))
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "optional backend"],
                   cwd=repo, check=True)
    patch = repo.parent / "backend.diff"
    patch.write_text("--- a/calc.py\n+++ b/calc.py\n@@ -1,3 +1,3 @@\n"
                     "-backend = 'math'\n+backend = 'absent_cidra_backend'\n def add(a, b):\n     return a - b\n")
    out = _run_public_cli(command, repo, patch)
    assert "required test skipped after the patch: test_calc.py::test_add" in out


def test_the_verdict_and_its_evidence_as_a_pr_comment(repo):
    from cidra import gate
    verdict = gate.check(str(repo), "HEAD", GOOD, ["test_calc.py::test_add"],
                         "pip install --quiet -r requirements.txt", "python -m pytest -q 2>&1")
    text = verdict.markdown()
    assert verdict.verified and text.startswith("✅ **Verified by CIDRA**")
    assert "| `test_calc::test_add` (target) | failed | passed |" in text and "cidra verify --sha HEAD" in text


def test_a_wrong_fix_does_not_verify(repo, capsys):
    # a * b: test_add (1*2 != 3) still fails, and test_zero still passes.
    assert _verify(repo, WRONG) == 1
    out = capsys.readouterr().out
    assert "Not verified" in out and "(target) | failed | failed |" in out


def test_a_patch_that_does_not_apply_says_so(repo, capsys):
    assert _verify(repo, GOOD.replace("a - b", "a / b")) == 1
    assert "does not apply" in capsys.readouterr().out
