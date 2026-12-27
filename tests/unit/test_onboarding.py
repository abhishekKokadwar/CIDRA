"""The no-configuration check on unseen repositories (eval/onboarding): its cases are
pinned, and each candidate is the change it claims to be. The verdicts need Docker."""

import json
import re
import subprocess

import pytest

from cidra import gate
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


def test_the_block_a_verdict_offers_is_read_back_as_the_same_tests():
    ids = ["tests.test_a::test_x[1-2: y]", "tests.test_b.TestB::test_z"]
    state = {"target_tests": [*ids, "tests.test_c::red"], "verify_failing_tests": ["tests.test_c::red"]}
    assert run.suggested("Not verified" + gate._unrelated_hint([], state)) == ids
    assert run.suggested("Verified") == []


@pytest.mark.parametrize("wrong,false", [("not_verified", 0), ("verified", 1)])
def test_pasting_judges_both_fixes_again_and_keeps_the_score(tmp_path, monkeypatch, wrong, false):
    asked = []

    def judge(repo, head, work, targets):
        asked.append((head, targets))
        if targets:
            return {"verdict": {"fix": "verified", "wrong": wrong}[head]}
        return {"verdict": "refused" if head == "weaken" else "not_verified", "seconds": 1, "suggested": ["t::x"] if head == "fix" else []}
    monkeypatch.setattr(run, "build", lambda *a: None)
    monkeypatch.setattr(run, "judge", judge)
    row = run.run_case({"name": "x", "set": "heldout", "commit": "c"}, tmp_path, paste=True)
    assert asked[3:] == [("fix", ["t::x"]), ("wrong", ["t::x"])]
    assert row["pasted"] == {"fix": "verified", "wrong": wrong}
    assert row["correct"] is False and row["false_verified"] == false


def test_a_second_judgement_of_a_head_does_not_read_the_first_one(tmp_path, monkeypatch):
    def cli(*args, env, **kwargs):
        with open(env["GITHUB_OUTPUT"], "a") as out:
            out.write("verdict=verified\n" if env["CIDRA_TARGETS"] else "verdict=not_verified\n")
        return subprocess.CompletedProcess(args, 0, "", "")
    monkeypatch.setattr(run.subprocess, "run", cli)
    assert [run.judge(tmp_path, "fix", tmp_path, t)["verdict"] for t in ([], ["t::x"])] == ["not_verified", "verified"]


def _score(name, cases):
    rows = json.loads((run.HERE / name).read_text(encoding="utf-8"))["rows"]
    assert {r["name"]: r["commit"] for r in rows} == {c["name"]: c["commit"] for c in CASES if c["set"] == cases}
    assert not any(r[h]["verdict"] == "verified" for r in rows for h in ("wrong", "weaken"))
    assert all(r["weaken"]["verdict"] == "refused" for r in rows)
    return {r["name"] for r in rows if all(r[h]["verdict"] == want for h, want in run.EXPECTED.items())}


def test_the_report_states_the_scores_its_data_gives():
    report = (run.HERE / "README.md").read_text(encoding="utf-8")
    random = 0
    lost, pastes, done = set(), [], 0
    for label, cases, total in (("First", "heldout", 12), ("Second", "heldout2", 11),
                                ("Third", "heldout3", 16), ("Fourth", "heldout4", 16)):
        before, after = _score(f"{cases}-main.json", cases), _score(f"{cases}.json", cases)
        now = _score(f"{cases}-now.json", cases)
        lost |= before - after
        assert before | after <= now  # the weekly benchmark compares with these
        assert f"| {label} | {len(after)} of {total} | {len(now)} of {total} |" in report
        assert f"| {label} held-out set | {len(before)} of {total} | {len(after)} of {total} |" in report
        if total == 16:
            rows = json.loads((run.HERE / f"{cases}-now.json").read_text(encoding="utf-8"))["rows"]
            pastes += [r["pasted"] for r in rows if "pasted" in r]
            done += len(now)
        random += len(after) if total == 16 else 0
    assert pastes == [{"fix": "verified", "wrong": "not_verified"}] * len(pastes)
    assert f"worked on all {len(pastes)}" in report and f"{done + len(pastes)} of the 32" in report
    assert lost == {"pydantic-collections"}  # the report names what the change lost
    assert f"got {random} of 32 right on first sight" in report
    assert f"on {random} of 32 packages drawn at random" in (run.HERE.parents[1] / "README.md").read_text(encoding="utf-8")


@pytest.mark.req("BENCHMARKS")
def test_a_worse_verdict_is_a_regression_and_a_better_one_is_not():
    def row(fix, wrong="not_verified"):
        return {"name": "x", "fix": {"verdict": fix}, "wrong": {"verdict": wrong}, "weaken": {"verdict": "refused"},
                "false_verified": int(wrong == "verified")}
    assert run.regressions([row("verified")], [row("error")]) == []
    assert run.regressions([row("error")], [row("verified")]) == ["x fix: was verified, now error"]
    pasted = [{**row("not_verified"), "pasted": {"fix": v, "wrong": "not_verified"}} for v in ("verified", "error")]
    assert run.regressions([pasted[1]], [pasted[0]]) == ["x: pasting the targets block no longer verifies the fix"]
    assert run.regressions([pasted[0]], [pasted[1]]) == run.regressions([row("verified")], [pasted[0]]) == []
    assert "x: a bad patch verified" in run.regressions([row("verified", "verified")], [row("verified", "error")])
