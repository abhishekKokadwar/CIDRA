"""The no-configuration check on unseen repositories (eval/onboarding): its cases are
pinned, and each candidate is the change it claims to be. The verdicts need Docker."""

import json
import re
import subprocess

import pytest

from eval.onboarding import run

pytestmark = pytest.mark.req("SETUP-AUTO")
CASES = json.loads((run.HERE / "cases.json").read_text(encoding="utf-8"))


def test_the_cases_are_pinned_and_keep_their_sets():
    assert len({c["name"] for c in CASES}) == len(CASES) == 67
    assert [[c["set"] for c in CASES].count(s) for s in ("development", "heldout", "heldout2", "heldout3", "heldout4")] == [12, 12, 11, 16, 16]
    assert all(re.fullmatch(r"[0-9a-f]{40}", c["commit"]) and c["old"] != c["new"] for c in CASES)


def test_each_candidate_is_the_change_it_claims_to_be(tmp_path):
    repo = tmp_path / "clones" / "x"
    (repo / "tests").mkdir(parents=True)
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", newline="\n")
    (repo / "tests" / "test_calc.py").write_text("def test_add():\n    assert add(1, 2) == 3\n", newline="\n")
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    run.git(repo, "add", "-A")
    run.git(repo, "commit", "-qm", "good")
    good = run.git(repo, "rev-parse", "HEAD")
    case = {"name": "x", "commit": good, "file": "calc.py", "old": "a + b", "new": "a - b", "test": "tests/test_calc.py"}
    dest = tmp_path / "built"
    run.build(case, repo.parent, dest)

    def changed(head):
        lines = run.git(dest, "diff", "-U0", "base", head).splitlines()
        return [line for line in lines if re.match(r"[+-](?![+-])", line) and line.strip("+-")]
    assert run.git(dest, "diff", good, "fix") == ""  # the genuine fix is upstream's own code
    assert changed("fix") == ["-    return a - b", "+    return a + b"]
    assert changed("wrong") == ["+# reviewed"]
    assert changed("weaken") == ["-    assert add(1, 2) == 3", "+    assert add(1, 2) is not None"]


def test_a_check_that_never_ends_is_a_result_not_a_crash(tmp_path, monkeypatch):
    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired("cidra", kwargs["timeout"])
    monkeypatch.setattr(run.subprocess, "run", slow)
    assert run.judge(tmp_path, "fix", tmp_path, [])["verdict"] == "timeout"


def _score(name, cases):
    rows = json.loads((run.HERE / name).read_text(encoding="utf-8"))["rows"]
    assert {r["name"]: r["commit"] for r in rows} == {c["name"]: c["commit"] for c in CASES if c["set"] == cases}
    assert not any(r[h]["verdict"] == "verified" for r in rows for h in ("wrong", "weaken"))
    assert all(r["weaken"]["verdict"] == "refused" for r in rows)
    return {r["name"] for r in rows if all(r[h]["verdict"] == want for h, want in run.EXPECTED.items())}


def test_the_report_states_the_scores_its_data_gives():
    report = (run.HERE / "README.md").read_text(encoding="utf-8")
    right = 0
    for label, cases, total in (("First", "heldout", 12), ("Second", "heldout2", 11)):
        before, after = _score(f"{cases}-main.json", cases), _score(f"{cases}.json", cases)
        assert before <= after  # "It got everything right that the earlier version did"
        assert f"| {label} held-out set | {len(before)} of {total} | {len(after)} of {total} |" in report
        right += len(after)
    assert f"on {right} of 23." in (run.HERE.parents[1] / "README.md").read_text(encoding="utf-8")


@pytest.mark.req("BENCHMARKS")
def test_a_worse_verdict_is_a_regression_and_a_better_one_is_not():
    def row(fix, wrong="not_verified"):
        return {"name": "x", "fix": {"verdict": fix}, "wrong": {"verdict": wrong}, "weaken": {"verdict": "refused"},
                "false_verified": int(wrong == "verified")}
    assert run.regressions([row("verified")], [row("error")]) == []
    assert run.regressions([row("error")], [row("verified")]) == ["x fix: was verified, now error"]
    assert "x: a bad patch verified" in run.regressions([row("verified", "verified")], [row("verified", "error")])
