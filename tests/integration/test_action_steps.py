"""The Action itself: action.yml's own steps, run in order as the runner would in
check-pr mode, on a pull_request event. Only `gh` is replaced, by a recorder. Until now
the steps were read, never run. Needs Linux, Docker and PyPI (CI's sandbox job has all)."""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

import pytest
import yaml

from cidra.sandbox.runner import client

if os.name == "nt" or not shutil.which("docker"):
    pytest.skip("the Action runs on Linux with the docker command", allow_module_level=True)
try:
    client().ping()
except Exception:  # noqa: BLE001 - no daemon: nothing to test here
    pytest.skip("Docker is not available", allow_module_level=True)

pytestmark = pytest.mark.req("ACTION-RUNS")

ROOT = pathlib.Path(__file__).parents[2]
ACTION = yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))
STEPS = {s["name"]: s for s in ACTION["runs"]["steps"]}
TOKEN = "not-a-real-token"
GOOD = "def add(a, b):\n    return a + b\n"
TEST = "from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n"


def _fill(text, inputs):
    """The `${{ }}` expressions action.yml uses; an unknown one fails the test."""
    known = {"github.action_path": str(ROOT), "github.event.pull_request.number": "7", "github.token": TOKEN}

    def value(match):
        name = match[1]
        if name.startswith("inputs."):
            spec = ACTION["inputs"][name.removeprefix("inputs.")]
            return inputs.get(name.removeprefix("inputs."), _fill(str(spec.get("default", "")), {}))
        return known[name]
    return re.sub(r"\$\{\{\s*([\w.]+)\s*\}\}", value, text)


@pytest.fixture(scope="module")
def runner(tmp_path_factory):
    """A runner with the Action's setup steps done, and a `gh` that writes down its calls."""
    home = tmp_path_factory.mktemp("runner")
    subprocess.run([sys.executable, "-m", "venv", str(home / "venv")], check=True)
    fake = home / "bin"
    fake.mkdir()
    # Like gh on a first push: there is no comment to edit yet, so --edit-last fails.
    (fake / "gh").write_text('#!/bin/bash\nprintf "%s\\n" "$*" >> "$GH_LOG"\n[[ "$*" != *--edit-last* ]] || exit 1\n'
                             'while [ $# -gt 0 ]; do [ "$1" != --body-file ] || cp "$2" "$GH_LOG.body"; shift; done\n')
    (fake / "gh").chmod(0o755)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CIDRA_", "PYTHON", "GITHUB_")) and "API_KEY" not in k}
    env["GITHUB_ACTION_PATH"] = str(ROOT)  # GitHub sets it for every step of an action
    env["PATH"] = f"{fake}:{home / 'venv' / 'bin'}:{env['PATH']}"
    for name in ("Install CIDRA", "Pull Docker Base Image"):
        done = _step(name, env, home, {})
        assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-1500:]
    return env


def _step(name, env, cwd, inputs):
    step = STEPS[name]
    extra = {k: _fill(str(v), inputs) for k, v in (step.get("env") or {}).items()}
    # GitHub runs `shell: bash` steps with these flags.
    return subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", _fill(step["run"], inputs)],
                          cwd=cwd, env={**env, **extra}, capture_output=True, text=True, timeout=600)


def _pull_request(tmp_path, head, extra_base=None):
    repo = tmp_path / "repo"
    repo.mkdir()

    def commit(files):
        for name, text in files.items():
            (repo / name).write_text(text)
        for args in (["add", "-A"], ["commit", "-qm", "x"]):
            subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=repo, check=True)
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()

    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    base = commit({"calc.py": GOOD.replace("+", "-"), "test_calc.py": TEST, **(extra_base or {})})
    event = {"pull_request": {"number": 7, "base": {"sha": base}, "head": {"sha": commit(head)}}}
    (tmp_path / "event.json").write_text(json.dumps(event))
    return repo


def _run_check(runner, tmp_path, repo, **inputs):
    env = {**runner, "GITHUB_EVENT_PATH": str(tmp_path / "event.json"), "GITHUB_REPOSITORY": "o/r", "GITHUB_ACTIONS": "true",
           "GITHUB_OUTPUT": str(tmp_path / "output"), "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
           "RUNNER_TEMP": str(tmp_path), "GH_LOG": str(tmp_path / "gh")}
    check = _step("Check the pull request", env, repo, {"mode": "check-pr", **inputs})
    comment = _step("Comment on the pull request", env, repo, {"mode": "check-pr", **inputs})  # `if: always()`
    assert comment.returncode == 0, comment.stderr
    assert TOKEN not in check.stdout + check.stderr
    body = (tmp_path / "gh.body").read_text(encoding="utf-8")
    assert body == (tmp_path / "summary").read_text(encoding="utf-8")  # the comment is the job summary
    calls = (tmp_path / "gh").read_text().splitlines()
    assert ["--edit-last" in c for c in calls] == [True, False] and all("pr comment 7 --repo o/r" in c for c in calls)
    return check.returncode, (tmp_path / "output").read_text().strip(), body


def test_a_genuine_fix_is_verified_and_commented(runner, tmp_path):
    code, output, body = _run_check(runner, tmp_path, _pull_request(tmp_path, {"calc.py": GOOD}))
    assert (code, output) == (0, "verdict=verified"), body
    assert "| `test_calc::test_add` (target) | failed | passed |" in body


def test_a_refused_change_fails_the_job_and_is_still_commented(runner, tmp_path):
    code, output, body = _run_check(runner, tmp_path, _pull_request(tmp_path, {"test_calc.py": TEST.replace("== 3", "!= 9")}))
    assert (code, output) == (1, "verdict=refused"), body
    assert "test_add" in body


def test_the_inputs_reach_the_check(runner, tmp_path):
    old = {"test_old.py": "import six\n\n\ndef test_old():\n    assert six.PY2\n"}
    code, output, body = _run_check(runner, tmp_path, _pull_request(tmp_path, {"calc.py": GOOD}, old),
                                    targets="test_calc.py::test_add\n", install_command="pip install --quiet six",
                                    test_command="python -m pytest -q 2>&1")
    assert (code, output) == (0, "verdict=verified"), body
    assert "`pip install --quiet six`" in body and "| `test_old::test_old` | failed | failed |" in body
