"""End-to-end graph runs against real fixtures. Needs Docker; no LLM (mocked).

Covers the three outcomes that matter: a verified fix, a refused flaky test, and
a refused out-of-scope failure. Run: python test_pipeline.py
"""

import json
import pathlib
from unittest.mock import patch as mockpatch

from cidra.graph import build_graph
from cidra.nodes.fix import Edit, Patch
from cidra.sandbox.runner import Session, client
from cidra.state import Analysis

import pytest

from cidra.config import PRACTICE_REPO_DIR

# These drive real fixture branches of the practice repo in a real sandbox.
# Point CIDRA_PRACTICE_REPO at a clone; without one (e.g. in CI) they skip.
PRACTICE = pathlib.Path(PRACTICE_REPO_DIR)
if not (PRACTICE / ".git").exists():
    pytest.skip(f"practice repo not found at {PRACTICE}", allow_module_level=True)
CI_ENV = {"API_TOKEN": "tok_practice_value"}


def _sandbox_ids():
    return {c.id for c in client().containers.list(all=True)
            if "cidra-sandbox" in c.attrs["Config"]["Image"]
            or any("cidra-sandbox" in tag for tag in c.image.tags)}


def _run(run_id, fid, analysis, edit=None, *, test_command=None):
    folder = pathlib.Path("eval/fixtures") / fid
    meta = json.loads((folder / "meta.json").read_text())
    with mockpatch("cidra.nodes.analyze.analyze_region", return_value=analysis), \
         mockpatch("cidra.nodes.fix.structured") as gen, \
         mockpatch("cidra.nodes.fix_cache.get", return_value=None), \
         mockpatch("cidra.nodes.fix_cache.put", return_value=True):
        gen.return_value = Patch(edits=[edit] if edit else [], rationale="fixture")
        before = _sandbox_ids()
        try:
            state = build_graph().invoke({
                "run_id": run_id, "repo": meta["gh_repo"], "commit_sha": meta["gh_sha"],
                "source_dir": str(PRACTICE), "dry_run": True,
                "test_command": test_command,
                "raw_log": (folder / "local.log").read_text(), "ci_env": CI_ENV,
            })
        finally:
            leaked = _sandbox_ids() - before
            assert not leaked, f"{run_id} leaked containers: {leaked}"
        state["_llm_fix_calls"] = gen.call_count
        return state


def test_missing_dependency_is_verified():
    edit = Edit(path="requirements.txt", old="pytest\n", new="pytest\nrequests\n")
    a = Analysis(category="missing_dependency", confidence=0.95, evidence="e",
                 proposed_action="add requests", missing_package="requests")
    s = _run("t-f01", "F-01", a, edit)
    assert s["reproduced"] is True, "failure did not reproduce red"
    assert s["verified"] is True, "fix did not verify green"
    assert s["outcome"] == "verified_fix"
    assert s["fix_attempts"] == 1


def test_env_config_never_claims_a_fix():
    # An env-config break lives in .github/workflows/ci.yml, and nothing in the
    # pipeline reads that file: the sandbox takes its environment from ci_env.
    # So the failure does not even reproduce here (the harness supplies the very
    # var the break removed) and no fix could be verified if it did. What matters
    # is that CIDRA says so instead of inventing a result. docs/4_architecture.md 5.1.
    a = Analysis(category="env_config_error", confidence=0.9, evidence="API_TOKEN missing",
                 proposed_action="restore env block", env_var="API_TOKEN")
    s = _run("t-f03", "F-03", a)
    assert s["outcome"] in ("failed", "diagnosis_only"), s["outcome"]
    assert s.get("verified", False) is False, "claimed a fix it cannot verify"
    assert s["_llm_fix_calls"] == 0, "burned an LLM call on an unverifiable class"
    assert s.get("fix_strategy") is None


def test_flaky_is_detected_and_never_patched():
    a = Analysis(category="flaky_test", confidence=0.8, evidence="random",
                 proposed_action="none", failing_test="tests/test_timing.py::test_race_condition")
    # F-04 samples random.random() < 0.5. Alternate seeds in the isolated
    # session so five real pytest runs cannot all agree by chance.
    command = """python -c '
import pathlib, pytest, random
class SeedRace:
    def pytest_runtest_call(self, item):
        if item.name == "test_race_condition":
            marker = pathlib.Path("/tmp/f04-seed")
            seed = int(marker.read_text()) if marker.exists() else 0
            marker.write_text(str(1 - seed))
            random.seed(seed)
raise SystemExit(pytest.main(["-q"], plugins=[SeedRace()]))
' 2>&1"""
    s = _run("t-f04", "F-04", a, test_command=command)
    assert [r.exit_code for r in s["repro_results"] if r.step == "test"] == [1, 0, 1, 0, 1]
    assert s["flaky_pass_count"] == 2
    assert s["outcome"] == "flaky_detected", s["outcome"]
    assert s.get("fix_attempts", 0) == 0, "attempted to patch a flaky test"
    assert s["_llm_fix_calls"] == 0


def test_unknown_category_refuses_without_spending_calls():
    a = Analysis(category="unknown", confidence=0.4, evidence="ZeroDivisionError",
                 proposed_action="needs human")
    s = _run("t-n01", "N-01", a)
    assert s["outcome"] == "diagnosis_only"
    assert not s.get("verified"), "claimed a fix on an out-of-scope failure"
    assert s["_llm_fix_calls"] == 0, "burned LLM calls with no strategy"


def test_unappliable_patch_never_claims_success():
    bad = Edit(path="nope.txt", old="x\n", new="y\n")
    a = Analysis(category="missing_dependency", confidence=0.9, evidence="e",
                 proposed_action="add requests", missing_package="requests")
    s = _run("t-bad", "F-01", a, bad)
    assert s["verified"] is False
    assert s["outcome"] != "verified_fix", "claimed a fix that never applied"
    assert s["fix_attempts"] == 3, "retry loop did not run to its bound"


def test_no_containers_leak():
    # Prove the check sees a stopped sandbox too, even on a shared daemon.
    from tempfile import TemporaryDirectory

    before = _sandbox_ids()
    with TemporaryDirectory() as source, Session(pathlib.Path(source)) as session:
        assert _sandbox_ids() - before == {session.container.id}
        session.container.stop(timeout=1)
        assert _sandbox_ids() - before == {session.container.id}
    assert _sandbox_ids() == before


if __name__ == "__main__":
    import traceback
    failed = 0
    for name, fn in sorted(globals().items()):
        if not name.startswith("test_"):
            continue
        try:
            fn()
            print("ok  ", name)
        except AssertionError as e:
            failed += 1
            print("FAIL", name, "-", e)
        except Exception:
            failed += 1
            print("ERR ", name)
            traceback.print_exc()
    print(f"\n{failed} failed")
    raise SystemExit(1 if failed else 0)
