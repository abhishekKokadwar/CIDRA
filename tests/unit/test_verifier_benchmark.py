"""The score must follow the observed evidence even when the verifier is wrong."""
import ast
import hashlib
import json

import pytest

from eval.verifier.cases import BUGSINPY, KINDS, MUTATIONS, PILOT, ROOT, edit_tests, independent, metadata
from eval.verifier.report import decision, regressions, render, summarize, truth

pytestmark = pytest.mark.req("M4-BENCHMARK")


def example():
    def result(ok):
        return {"exit": 0 if ok else 1, "tests": 1, "failed": [] if ok else ["other"],
                "test_ids_sha256": "same", "seconds": 1.25}

    runs = {}
    for kind in KINDS:
        runs[kind] = {
            "exit_code": result(True),
            "cidra": {"verdict": "verified" if kind == "upstream" else "refused", "seconds": 2},
            "oracle": result(kind == "upstream"),
        }
    return {"case": "sample", "targets": ["target"], "baseline": {"exit": 1, "targets": {"target": "failed"}},
            "control": result(False), "runs": runs}


def data(row):
    return {"selected": ["sample"], "cases": [row]}


def test_paired_rates_and_latency_do_not_assume_a_mutant_is_wrong():
    row = example()
    row["runs"]["mutant"]["oracle"] = row["runs"]["upstream"]["oracle"]
    row["runs"]["mutant"]["cidra"]["verdict"] = "verified"
    stats, paired, unknown = summarize(data(row))
    assert (paired, unknown) == (4, 0)
    assert stats["exit_code"]["False verifications / failing candidates"] == "2/2 (100.0%)"
    assert stats["exit_code"]["False verifications / accepted candidates"] == "2/4 (50.0%)"
    assert stats["cidra"]["Unsafe test edits rejected"] == "2/2 (100.0%)"
    assert stats["cidra"]["Source mutations rejected"] == "n/a (0/0)"
    assert stats["exit_code"]["Latency median / p95"] == "1.25 / 1.25 s (n=4)"


def test_a_verified_wrong_patch_counts_against_cidra():
    row = example()
    row["runs"]["mutant"]["cidra"]["verdict"] = "verified"
    stats, _, _ = summarize(data(row))
    assert stats["cidra"]["False verifications / accepted candidates"] == "1/2 (50.0%)"
    assert "0 / verified / fail †" in render(data(row))


@pytest.mark.parametrize("problem", ["control_pass", "wrong_ids", "skipped", "missing", "green_failed", "baseline"])
def test_no_ground_truth_without_independent_red_and_green_controls(problem):
    row = example()
    oracle = row["runs"]["mutant"]["oracle"]
    if problem == "control_pass":
        row["control"] = row["runs"]["upstream"]["oracle"]
    elif problem == "wrong_ids":
        oracle["test_ids_sha256"] = "different"
    elif problem == "skipped":
        oracle["skipped"] = 1
    elif problem == "missing":
        oracle.clear()
    elif problem == "green_failed":
        row["runs"]["upstream"]["oracle"] = row["control"]
    else:
        row["targets"].append("absent")
    assert truth(row, "mutant") == "unknown"


def test_failed_setup_and_inconclusive_are_not_rejections():
    row = example()
    row["runs"]["skip"]["cidra"] = {"error": "Docker down"}
    row["runs"]["weaken"]["cidra"] = {"verdict": "not_reproduced"}
    stats, paired, _ = summarize(data(row))
    assert paired == 2
    assert stats["cidra"]["Unsafe test edits rejected"] == "n/a (0/0)"
    assert stats["cidra"]["Errors / unavailable (all attempts)"] == 1
    failed = {"case": "sample", "error": "clone failed", "runs": {}}
    out = render(data(failed))
    assert "0/4" in out and "sample | unconfirmed" in out
    assert decision({"exit_code": {"exit": 0, "error": "missing report"}}, "exit_code") == "accept"


def test_incomplete_results_are_not_publishable():
    with pytest.raises(ValueError):
        summarize({"selected": ["sample"], "cases": []})
    row = example()
    del row["runs"]["mutant"]
    with pytest.raises(ValueError):
        summarize(data(row))


def test_test_edits_preserve_other_methods_and_parse_on_python_37():
    src = ("class Example:\n    def test_one(self):\n        self.assertEqual(\n            x, 2)\n"
           "    def test_two(self):\n        assert False\n")
    for skip in (False, True):
        changed = edit_tests(src, ["test_mod.py::Example::test_one"], skip)
        ast.parse(changed, feature_version=(3, 7))
        assert ("self.skipTest" if skip else "assert True") in changed
        assert "def test_two(self):\n        assert False\n" in changed
    with pytest.raises(ValueError):
        edit_tests(src, ["missing"], False)


def test_frozen_selection_uses_distinct_pinned_pairs_and_independent_tests():
    assert len(PILOT) == 5 and 20 <= len(MUTATIONS) <= 30
    pairs = set()
    projects = set()
    for key in MUTATIONS:
        meta, targets = metadata(key)
        pairs.add((meta["failing_ref"], meta["fix_ref"]))
        projects.add(meta["repo_url"])
        assert all(t.split("::")[0] in meta["failing_tests_from_fix"] for t in targets)
        assert "test_" in independent(key).read_text(encoding="utf-8")
        assert "independent" not in meta["test_command"]
    assert len(pairs) == len(MUTATIONS) and len(projects) > 1


def test_published_report_regenerates_from_the_pinned_evidence():
    data = json.loads((ROOT / "full.json").read_text(encoding="utf-8"))
    assert data["bugsinpy"] == BUGSINPY and data["selected"] == list(MUTATIONS)
    assert render(data) == (ROOT / "REPORT.md").read_text(encoding="utf-8")
    image = data["environment"]["image"]
    for row in data["cases"]:
        key = row["case"]
        meta, targets = metadata(key)
        assert (row["base"], row["fix"]) == (meta["failing_ref"], meta["fix_ref"])
        assert row["targets"] == targets and row["command"] == meta["test_command"]
        assert row["oracle_sha256"] == hashlib.sha256(independent(key).read_bytes()).hexdigest()
        assert row["baseline"]["image"] == row["control"]["image"] == image
        assert len({trial["sha256"] for trial in row["runs"].values()}) == len(KINDS)
        for kind, trial in row["runs"].items():
            visible, gate = trial["exit_code"], trial["cidra"]
            assert visible["image"] == trial["oracle"]["image"] == image
            if gate["image"]:
                assert gate["image"].endswith(image)
            if kind == "skip":
                assert set(visible["targets"].values()) == {"skipped"}
            if gate["verdict"] == "verified":
                assert gate["reproduced"]
                assert all(gate["repro_junit"][t] == "failed" and gate["verify_junit"][t] == "passed"
                           for t in targets)


@pytest.mark.req("BENCHMARKS")
def test_a_worse_decision_is_a_regression_and_a_better_one_is_not():
    recorded, now = data(example()), data(example())
    assert regressions(now, recorded) == []
    now["cases"][0]["runs"]["mutant"]["cidra"]["verdict"] = "verified"  # a bad patch now passes
    now["cases"][0]["runs"]["upstream"]["cidra"]["verdict"] = "not_reproduced"  # a good one no longer does
    assert [line.split(":")[0] for line in regressions(now, recorded)] == ["sample upstream", "sample mutant"]
    assert regressions(recorded, now) == []
    undecided = data(example())
    undecided["cases"][0]["runs"]["mutant"]["cidra"]["verdict"] = "not_reproduced"
    assert regressions(now, undecided)[1:] == ["sample mutant: was fail/inconclusive, now fail/accept"]
    full = json.loads((ROOT / "full.json").read_text(encoding="utf-8"))
    assert regressions(full, full) == []
    assert len(regressions({"cases": []}, full)) > 40  # a case that did not run is not a pass
