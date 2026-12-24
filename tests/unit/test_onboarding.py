"""The no-configuration check on unseen repositories (eval/onboarding): its cases are
pinned, and each candidate is the change it claims to be. The verdicts need Docker."""

import json
import re
import subprocess

import pytest

from eval.onboarding import run

pytestmark = pytest.mark.req("SETUP-AUTO")
CASES = json.loads((run.HERE / "cases.json").read_text(encoding="utf-8"))


def test_the_cases_are_pinned_and_split_in_half():
    assert len({c["name"] for c in CASES}) == len(CASES) == 24
    assert [c["set"] for c in CASES].count("heldout") == 12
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


def test_the_report_states_the_held_out_score_it_has_data_for():
    rows = json.loads((run.HERE / "heldout.json").read_text(encoding="utf-8"))["rows"]
    assert {r["name"] for r in rows} == {c["name"] for c in CASES if c["set"] == "heldout"}
    right = sum(all(r[h]["verdict"] == want for h, want in run.EXPECTED.items()) for r in rows)
    report = (run.HERE / "README.md").read_text(encoding="utf-8")
    assert f"first run: {right} of {len(rows)} repositories" in report
    assert not any(r[h]["verdict"] == "verified" for r in rows for h in ("wrong", "weaken"))  # "None ... verified"
