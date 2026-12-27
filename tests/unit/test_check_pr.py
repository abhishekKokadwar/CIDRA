"""`cidra check-pr` and the Action's check-pr mode (ROADMAP M8): the pull request's
base is the failing commit and its diff is the fix. No Docker here: the gate is
replaced by a recorder; tests/integration/test_check_pr_sandbox.py runs it for real."""

import argparse
import io
import json
import pathlib
import subprocess
import sys

import pytest
import yaml

from cidra import cli, gate

pytestmark = pytest.mark.req("M8-CHECK-PR")

ROOT = pathlib.Path(__file__).parents[2]
GIT = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "repo"
    path.mkdir()

    def commit(text, message):
        (path / "calc.py").write_text(text)
        subprocess.run([*GIT, "add", "-A"], cwd=path, check=True)
        subprocess.run([*GIT, "commit", "-q", "-m", message], cwd=path, check=True)
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True).stdout.strip()

    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    base = commit("def add(a, b):\n    return a - b\n", "failing")
    head = commit("def add(a, b):\n    return a + b\n", "fix")
    return path, base, head


@pytest.fixture
def seen(monkeypatch, tmp_path):
    calls = []

    def fake_check(source, sha, diff, targets, install=None, test=None):
        calls.append({"sha": sha, "diff": diff, "targets": targets})
        return gate.Verdict(gate.REFUSED, "r", {"patch_audit_reasons": ["it weakens a test"]})
    monkeypatch.setattr(gate, "check", fake_check)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output.txt"))
    monkeypatch.delenv("CIDRA_SOURCE_DIR", raising=False)
    return calls


def _args(**kw):
    return argparse.Namespace(**{"base": None, "head": None, "source": None, "target": None, "out": None, **kw})


@pytest.mark.req("CHECK-PR-TARGETS")
def test_the_actions_targets_input_names_the_tests(repo, seen, monkeypatch):
    path, base, head = repo
    monkeypatch.setenv("CIDRA_TARGETS", "test_a.py::test_x\n\n  test_b.py::test_y[1 2]  \n")
    cli.check_pr_run(_args(base=base, head=head, source=str(path)))
    cli.check_pr_run(_args(base=base, head=head, source=str(path), target=["test_c.py::test_z"]))
    monkeypatch.setenv("CIDRA_TARGETS", "")  # what the Action passes when the input is unset
    cli.check_pr_run(_args(base=base, head=head, source=str(path)))
    assert [c["targets"] for c in seen] == [["test_a.py::test_x", "test_b.py::test_y[1 2]"], ["test_c.py::test_z"], []]
    action = yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))
    step = next(s for s in action["runs"]["steps"] if s.get("id") == "check")
    assert "targets" in action["inputs"] and step["env"]["CIDRA_TARGETS"] == "${{ inputs.targets }}"


@pytest.mark.req("CHECK-PR-TARGETS")
def test_a_partial_fix_says_how_to_name_its_target():
    state = {"target_tests": ["t::a", "t::b", "t::c"], "verify_failing_tests": ["t::b", "t::c"]}
    hint = gate._unrelated_hint([], state)
    assert "1 of the 3 tests failing on the base now pass" in hint and "`targets`" in hint
    assert gate._unrelated_hint(["t::a"], state) == ""  # already named
    assert "```yaml\ntargets: |\n  " in hint and hint.endswith("\n```")  # ready to paste
    assert not any(f"  {red}\n" in hint for red in state["verify_failing_tests"])
    odd = {**state, "target_tests": [*state["target_tests"], "t::x[```\n@someone]"]}
    assert "@someone" not in gate._unrelated_hint([], odd)
    assert gate._unrelated_hint([], {**state, "regressions": ["t::d"]}) == ""  # it broke something
    assert gate._unrelated_hint([], {**state, "verify_failing_tests": state["target_tests"]}) == ""  # it fixed nothing


def test_the_pull_requests_base_and_diff_come_from_the_event(repo, seen, monkeypatch, tmp_path):
    path, base, head = repo
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"base": {"sha": base}, "head": {"sha": head}}}))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    out = tmp_path / "verdict.md"
    assert cli.check_pr_run(_args(source=str(path), out=str(out))) == 1
    [call] = seen
    assert call["sha"] == base and "-    return a - b\n+    return a + b\n" in call["diff"] and call["targets"] == []
    for written in (out, tmp_path / "summary.md"):
        assert "Refused by CIDRA's audit gate" in written.read_text(encoding="utf-8")
        assert "it weakens a test" in written.read_text(encoding="utf-8")
    assert (tmp_path / "output.txt").read_text() == "verdict=refused\n"


def test_a_branch_named_as_the_base_is_checked_at_its_commit(repo, seen):
    # The evidence and its rerun command name the failing commit: a moving branch name would not do.
    path, base, head = repo
    subprocess.run(["git", "branch", "failing", base], cwd=path, check=True)
    cli.check_pr_run(_args(source=str(path), base="failing", head=head))
    assert seen[0]["sha"] == base


def test_a_verdict_prints_on_a_console_that_cannot_show_its_emoji(monkeypatch):
    # A Windows console's code page has no ✅: printing the verdict crashed after the check.
    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", console)
    cli._safe_console()
    print(gate.Verdict(gate.VERIFIED).markdown())
    console.flush()
    assert console.buffer.getvalue().startswith(b"? **Verified by CIDRA**")


def test_a_pull_request_that_changes_nothing_is_not_verified_without_running(repo, seen, tmp_path):
    path, base, _ = repo
    assert cli.check_pr_run(_args(source=str(path), base=base, head=base)) == 1
    assert seen == [] and (tmp_path / "output.txt").read_text() == "verdict=not_verified\n"


def test_outside_a_pull_request_it_says_what_it_needs(seen, monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_EVENT_PATH", raising=False)
    assert cli.check_pr_run(_args()) == 1
    assert "pull_request event" in capsys.readouterr().out and seen == []


def test_the_action_runs_the_check_without_a_token_and_comments_without_pr_code():
    steps = {s["name"]: s for s in yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))["runs"]["steps"]}
    check, comment = steps["Check the pull request"], steps["Comment on the pull request"]
    assert "cidra check-pr" in check["run"] and check["if"] == "inputs.mode == 'check-pr'"
    assert not [k for k in check.get("env", {}) if "TOKEN" in k or "KEY" in k]  # nothing to steal
    assert "cidra" not in comment["run"].replace("cidra-verdict", "") and "pip" not in comment["run"]
    assert comment["if"].startswith("always()")  # a refusal fails the check step; it is still posted
    assert steps["Run CIDRA"]["if"] == "inputs.mode != 'check-pr'"  # fix mode is unchanged


@pytest.mark.parametrize("outcome", [gate.VERIFIED, gate.NOT_VERIFIED, gate.NOT_REPRODUCED, gate.ERROR])
def test_each_verdict_reaches_the_step_output_the_exit_code_and_the_explanation(repo, monkeypatch, tmp_path, outcome):
    # What a user reads: the step output names the verdict, only verified exits 0, and the why is in the text.
    path, base, head = repo
    monkeypatch.setattr(gate, "check", lambda *a, **k: gate.Verdict(outcome, "the reason it gives"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output.txt"))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    out = tmp_path / "verdict.md"
    code = cli.check_pr_run(_args(source=str(path), base=base, head=head, out=str(out)))
    assert ((tmp_path / "output.txt").read_text(), code) == (f"verdict={outcome}\n", 0 if outcome == gate.VERIFIED else 1)
    text = out.read_text(encoding="utf-8")
    assert text.startswith(gate._HEADLINES[outcome])
    assert ("the reason it gives" in text) == (outcome != gate.VERIFIED)  # a verified verdict needs no excuse
