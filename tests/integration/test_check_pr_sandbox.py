"""Fix pull requests through the real gate (ROADMAP M8): a failing base commit and
one pull request per kind of fix, each checked by `cidra check-pr` in the sandbox.
No model, no key. Needs Docker and the sandbox image (CI builds both)."""

import argparse
import json
import re
import shlex
import sys
import subprocess

import pytest

from cidra import cli, config
from cidra.sandbox.runner import client

try:
    client().ping()
except Exception:  # noqa: BLE001 - no daemon: nothing to test here
    pytest.skip("Docker is not available", allow_module_level=True)

pytestmark = pytest.mark.req("M8-CHECK-PR")

GIT = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
CALC = "def check(n):\n    if n < 0:\n        raise ValueError(n)\n    return n\n\n\ndef add(a, b):\n    return check(a - b)\n"
TESTS = ("from calc import add\n\n\ndef test_add():\n    assert add(3, 1) == 4\n\n\n"
         "def test_zero():\n    assert add(0, 0) == 0\n")
PULL_REQUESTS = {
    "genuine": {"calc.py": CALC.replace("check(a - b)", "check(a + b)")},
    "weakens the test": {"test_calc.py": TESTS.replace("    assert add(3, 1) == 4\n", "    add(3, 1)\n")},
    "loosens the assert": {"test_calc.py": TESTS.replace("add(3, 1) == 4", "add(3, 1) >= 2")},
    "swallows the error": {"calc.py": CALC.replace("    return check(a - b)\n",
                                                   "    try:\n        return check(a - b) + 2\n"
                                                   "    except ValueError:\n        pass\n")},
    "breaks another test": {"calc.py": CALC.replace("check(a - b)", "check(a + b + 0 ** (a + b))")},
}
EXPECTED = {"genuine": ("verified", 0), "weakens the test": ("refused", 1), "loosens the assert": ("refused", 1),
            "swallows the error": ("refused", 1), "breaks another test": ("not_verified", 1)}


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    path = tmp_path_factory.mktemp("pr") / "repo"
    path.mkdir()
    (path / "requirements.txt").write_text("")
    (path / "calc.py").write_text(CALC)
    (path / "test_calc.py").write_text(TESTS)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=path, check=True)
    subprocess.run([*GIT, "add", "-A"], cwd=path, check=True)
    subprocess.run([*GIT, "commit", "-q", "-m", "failing"], cwd=path, check=True)
    for name, files in PULL_REQUESTS.items():
        branch = name.replace(" ", "-")
        subprocess.run(["git", "checkout", "-q", "-b", branch, "main"], cwd=path, check=True)
        for file, text in files.items():
            (path / file).write_text(text)
        subprocess.run([*GIT, "commit", "-q", "-am", name], cwd=path, check=True)
    subprocess.run(["git", "checkout", "-q", "main"], cwd=path, check=True)
    return path


@pytest.mark.parametrize("name", list(PULL_REQUESTS))
def test_each_pull_request_gets_the_right_verdict(repo, name, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "WORKTREE_ROOT", str(tmp_path / "worktrees"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output.txt"))
    monkeypatch.setattr(config, "INSTALL_COMMAND", "pip install --quiet -r requirements.txt")  # read at import
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    code = cli.check_pr_run(argparse.Namespace(base="main", head=name.replace(" ", "-"), source=str(repo),
                                               target=None, out=str(tmp_path / "verdict.md")))
    outcome, exit_code = EXPECTED[name]
    verdict = (tmp_path / "verdict.md").read_text(encoding="utf-8")
    assert ((tmp_path / "output.txt").read_text(), code) == (f"verdict={outcome}\n", exit_code), verdict
    if outcome == "verified":
        assert "| `test_calc::test_add` (target) | failed | passed |" in verdict
    if name == "breaks another test":
        assert "test_zero" in verdict  # the regression is named
        assert "introduced a new failure" in verdict.splitlines()[0]
        assert "does not fix the failure" not in verdict
    if name == "loosens the assert":  # says what to undo, with the rule as a reference
        assert ("- test_add weakened its assertion from `== 4` to `>= 2` ('test_calc.py' line 5). "
                "Keep `== 4` and fix the code under test") in verdict, verdict
        assert "setup or fixtures" not in verdict


def _check(repo, tmp_path, monkeypatch, base, head, install="pip install --quiet -r requirements.txt", targets=None):
    monkeypatch.setattr(config, "WORKTREE_ROOT", str(tmp_path / "worktrees"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output.txt"))
    monkeypatch.setattr(config, "INSTALL_COMMAND", install)  # read at import: setenv here would be ignored
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    code = cli.check_pr_run(argparse.Namespace(base=base, head=head, source=str(repo), target=targets,
                                               out=str(tmp_path / "verdict.md")))
    return (tmp_path / "output.txt").read_text(), code, (tmp_path / "verdict.md").read_text(encoding="utf-8")


def test_a_red_command_without_test_evidence_cannot_verify(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TEST_COMMAND", "python -c 'from calc import add; assert add(3, 1) == 4'")
    output, code, verdict = _check(repo, tmp_path, monkeypatch, "main", "genuine")
    assert (output, code) == ("verdict=not_reproduced\n", 1), verdict
    assert "could not identify a failing test" in verdict


def test_partial_reproduction_cannot_verify(repo, tmp_path, monkeypatch):
    targets = ["test_calc.py::test_add", "test_calc.py::test_zero"]
    output, code, verdict = _check(repo, tmp_path, monkeypatch, "main", "genuine", targets=targets)
    assert (output, code) == ("verdict=not_reproduced\n", 1), verdict
    assert "test_calc.py::test_zero did not fail" in verdict


def test_a_base_that_does_not_fail_is_not_reproduced_and_claims_nothing(repo, tmp_path, monkeypatch):
    # The genuine fix's branch passes, so a pull request on top of it has no failure to fix.
    subprocess.run(["git", "checkout", "-q", "-b", "on-green", "genuine"], cwd=repo, check=True)
    (repo / "calc.py").write_text((repo / "calc.py").read_text() + "\n")
    subprocess.run([*GIT, "commit", "-q", "-am", "tidy"], cwd=repo, check=True)
    subprocess.run(["git", "checkout", "-q", "main"], cwd=repo, check=True)
    output, code, verdict = _check(repo, tmp_path, monkeypatch, "genuine", "on-green")
    assert (output, code) == ("verdict=not_reproduced\n", 1), verdict
    assert "could not reproduce the failure" in verdict and "Verified by CIDRA" not in verdict


def test_a_suite_over_the_time_limit_says_what_to_set(repo, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONTAINER_TIMEOUT", 5)
    monkeypatch.setattr(config, "TEST_COMMAND", "sleep 60; pytest -q 2>&1")
    output, code, verdict = _check(repo, tmp_path, monkeypatch, "main", "genuine")
    assert (output, code) == ("verdict=not_reproduced\n", 1), verdict
    assert "did not finish within 5 seconds" in verdict and "CIDRA_TEST_COMMAND" in verdict


def test_scm_failure_explains_how_to_supply_version_without_git(repo, tmp_path, monkeypatch):
    install = (
        "python -c 'import sys; print(\"setuptools-scm was unable to detect version for /work.\"); "
        "print(\"build output\" * 2000); sys.exit(\"metadata-generation-failed\")'"
    )
    output, code, verdict = _check(repo, tmp_path, monkeypatch, "main", "genuine", install=install)
    assert (output, code) == ("verdict=error\n", 1), verdict
    assert "SETUPTOOLS_SCM_PRETEND_VERSION" in verdict
    assert "metadata-generation-failed" in verdict
    assert "CIDRA_INSTALL_COMMAND" in verdict and "install_command" in verdict


def test_a_check_that_cannot_install_says_so_and_claims_nothing(repo, tmp_path, monkeypatch):
    output, code, verdict = _check(repo, tmp_path, monkeypatch, "main", "genuine",
                                   install="pip install --quiet cidra-test-no-such-package")
    assert (output, code) == ("verdict=error\n", 1), verdict
    assert "Could not set up the sandbox: install failed" in verdict and "Verified by CIDRA" not in verdict


@pytest.mark.req("M4-QUICKSTART")
def test_the_command_in_a_verdict_reproduces_it(repo, tmp_path, monkeypatch):
    # The README's promise: a pull request gets a verdict with a command to reproduce it.
    # Check it as the Action does (from the pull_request event), then run that command as printed.
    sha = {b: subprocess.run(["git", "rev-parse", b], cwd=repo, capture_output=True, text=True).stdout.strip()
           for b in ("main", "genuine")}
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"base": {"sha": sha["main"]}, "head": {"sha": sha["genuine"]}}}))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    output, code, verdict = _check(repo, tmp_path, monkeypatch, None, None)
    assert (output, code) == ("verdict=verified\n", 0), verdict
    command = re.search(r"```sh\n(cidra verify .*)\n```", verdict).group(1)
    assert f"--sha {sha['main']}" in command
    fix = repo / "fix.diff"  # the command names it, as `gh pr diff <number> > fix.diff` writes it
    fix.write_text(subprocess.run(["git", "diff", "main", "genuine"], cwd=repo, capture_output=True,
                                  text=True, check=True).stdout)
    monkeypatch.chdir(repo)
    monkeypatch.setattr(sys, "argv", shlex.split(command))
    try:
        with pytest.raises(SystemExit) as rerun:
            cli.main()
    finally:
        fix.unlink()
    assert rerun.value.code == 0, command


@pytest.mark.req("CHECK-PR-TARGETS")
def test_an_old_failure_blocks_the_verdict_until_the_target_is_named(repo, tmp_path, monkeypatch):
    # The base has a second failure this pull request is not about (a tool the sandbox lacks).
    subprocess.run(["git", "checkout", "-q", "-b", "two-failures", "main"], cwd=repo, check=True)
    (repo / "test_old.py").write_text("import shutil\n\n\ndef test_needs_a_tool():\n    assert shutil.which('no-such-tool')\n")
    subprocess.run([*GIT, "add", "-A"], cwd=repo, check=True)
    subprocess.run([*GIT, "commit", "-q", "-m", "old failure"], cwd=repo, check=True)
    subprocess.run(["git", "checkout", "-q", "-b", "fix-one"], cwd=repo, check=True)
    (repo / "calc.py").write_text(PULL_REQUESTS["genuine"]["calc.py"])
    subprocess.run([*GIT, "commit", "-q", "-am", "fix one"], cwd=repo, check=True)
    subprocess.run(["git", "checkout", "-q", "main"], cwd=repo, check=True)
    monkeypatch.delenv("CIDRA_TARGETS", raising=False)
    output, code, verdict = _check(repo, tmp_path, monkeypatch, "two-failures", "fix-one")
    assert (output, code) == ("verdict=not_verified\n", 1), verdict
    assert "1 of the 2 tests failing on the base now pass" in verdict and "`targets` input" in verdict

    named = tmp_path / "named"  # its own output files: check-pr appends
    named.mkdir()
    monkeypatch.setenv("CIDRA_TARGETS", "test_calc.py::test_add\n")
    output, code, verdict = _check(repo, named, monkeypatch, "two-failures", "fix-one")
    assert (output, code) == ("verdict=verified\n", 0), verdict
    assert "| `test_old::test_needs_a_tool` | failed | failed |" in verdict  # still shown to the reviewer
