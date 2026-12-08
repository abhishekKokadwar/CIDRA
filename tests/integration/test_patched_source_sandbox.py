"""The sandbox runs the checkout's code, not an installed copy of it (ROADMAP M4).

With no install command, a pyproject.toml project is installed into the sandbox
(`pip install '.[extra]'`) to get its dependencies. That installed copy is the base
commit's code; if the tests import it, a patch to the checkout never runs and every
genuine fix reads as "still failing". Here, for a flat and a src/ layout that both
need a dependency, through check-pr (gate.check) and repair mode (the graph), the
reproduction must run the base code and fail the target, and the verification must
run the patched code and pass it. A second test in each project asserts the module
was imported from /work, before and after. Needs Docker, the sandbox image and PyPI
for the install step (CI has all three). No model and no key: repair mode's
diagnosis and patch are stubbed.
"""

import subprocess
from unittest.mock import patch as mockpatch

import pytest

from cidra import cli, config, gate
from cidra.graph import build_graph
from cidra.nodes import fix
from cidra.sandbox.runner import client
from cidra.state import Analysis

try:
    client().ping()
except Exception:  # noqa: BLE001 - no daemon: nothing to test here
    pytest.skip("Docker is not available", allow_module_level=True)

pytestmark = pytest.mark.req("M4-INSTALL")

GIT = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
MODULE = "import six\n\n\ndef add(a, b):\n    return a - b\n\n\ndef ready():\n    return six.PY3\n"
TESTS = ("import pathlib\n\nimport calcpkg\n\n\n"
         "def test_add():\n    assert calcpkg.add(1, 2) == 3\n\n\n"
         "def test_imported_from_the_checkout():\n"
         "    assert str(pathlib.Path(calcpkg.__file__).resolve()).startswith('/work/'), calcpkg.__file__\n\n\n"
         "def test_dependency_installed():\n    assert calcpkg.ready()\n")
PYPROJECT = ("[build-system]\nrequires = ['setuptools>=61']\nbuild-backend = 'setuptools.build_meta'\n\n"
             "[project]\nname = 'calcpkg'\nversion = '0.1.0'\ndependencies = ['six']\n\n"
             "[project.optional-dependencies]\ntest = ['pytest']\n")
LAYOUTS = {
    "flat": {"pyproject.toml": PYPROJECT + "\n[tool.setuptools]\npackages = ['calcpkg']\n",
             "calcpkg/__init__.py": MODULE},
    "src": {"pyproject.toml": PYPROJECT, "src/calcpkg/__init__.py": MODULE},
}


@pytest.fixture(params=list(LAYOUTS))
def project(request, tmp_path, monkeypatch):
    """A pyproject.toml project whose main commit fails test_add, and the fix as model edits.
    No install or test command is configured: the defaults are what is under test."""
    monkeypatch.setattr(config, "INSTALL_COMMAND", None)
    monkeypatch.setattr(config, "TEST_COMMAND", "pytest -q 2>&1")
    monkeypatch.setattr(config, "WORKTREE_ROOT", str(tmp_path / "worktrees"))
    path = tmp_path / request.param
    for name, text in {**LAYOUTS[request.param], "tests/test_calc.py": TESTS}.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=path, check=True)
    subprocess.run([*GIT, "add", "-A"], cwd=path, check=True)
    subprocess.run([*GIT, "commit", "-q", "-m", "failing"], cwd=path, check=True)
    module = next(n for n in LAYOUTS[request.param] if n.endswith("__init__.py"))
    edit = fix.Edit(path=module, old="    return a - b\n", new="    return a + b\n")
    return path, fix.Patch(edits=[edit], rationale="add must add")


def _outcomes(junit, name):
    [(test, outcome)] = [(t, o) for t, o in (junit or {}).items() if t.endswith(f"::{name}")]
    return outcome


def _assert_base_then_patched(state):
    """The failure reproduced on the base code, and the patched code made the target pass."""
    assert state.get("reproduced") is True, state.get("analysis_error")
    before, after = state.get("repro_junit"), state.get("verify_junit")
    assert _outcomes(before, "test_add") == "failed", before    # the base code ran
    assert _outcomes(after, "test_add") == "passed", after      # the patched code ran
    for junit in (before, after):  # both runs imported the package from the checkout
        assert _outcomes(junit, "test_imported_from_the_checkout") == "passed", junit
        assert _outcomes(junit, "test_dependency_installed") == "passed", junit
    assert state["install_command"].startswith("pip install --quiet '.[test]'")


def test_check_pr_runs_the_base_code_then_the_patched_code(project):
    path, patch = project
    verdict = gate.check(str(path), "main", fix.edits_to_diff(patch.edits, path), [])
    _assert_base_then_patched(verdict.state)
    assert verdict.outcome == gate.VERIFIED, verdict.markdown()


def test_repair_mode_runs_the_base_code_then_the_patched_code(project):
    # The repair pipeline as `cidra fix` runs it: the failure log comes from the sandbox,
    # then the graph reproduces, patches and verifies. Only the model is stubbed.
    path, patch = project
    run_id = f"it-src-{path.name}"
    raw_log = cli._sandbox_log(run_id, str(path), "HEAD")
    assert "test_add" in raw_log and "1 failed" in raw_log, raw_log[-1500:]
    analysis = Analysis(category="assertion_error", confidence=0.95, evidence="assert -1 == 3",
                        proposed_action="add must return a + b")
    with mockpatch("cidra.nodes.analyze.analyze_region", return_value=analysis), \
         mockpatch("cidra.nodes.fix.structured") as model, \
         mockpatch("cidra.nodes.fix_cache.get", return_value=None), \
         mockpatch("cidra.nodes.fix_cache.put", return_value=True):
        model.return_value = patch  # the model's edits; CIDRA builds the diff
        state = build_graph().invoke({"run_id": run_id, "repo": "local/dev", "commit_sha": "HEAD",
                                      "source_dir": str(path), "dry_run": True, "raw_log": raw_log})
    _assert_base_then_patched(state)
    assert state["outcome"] == "verified_fix", state.get("outcome")
