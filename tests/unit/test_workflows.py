"""The CI configuration itself: nothing is left out of the gate, a file the tests read
is never "docs only", and no paid model key is used without the opt-in. The security
rules (pinned actions, kept tokens, injection) are zizmor's, in CI's workflows job."""

import pathlib
import shutil
import subprocess
import sys

import pytest
import yaml

WORKFLOWS = pathlib.Path(__file__).resolve().parents[2] / ".github" / "workflows"
pytestmark = pytest.mark.req("CI-WORKFLOWS")


def _load(name):
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def test_ci_ok_waits_for_every_job():
    jobs = _load("test-cidra.yml")["jobs"]
    assert set(jobs["ci-ok"]["needs"]) == set(jobs) - {"ci-ok", "nightly-report"}
    assert set(jobs["requirements"]["needs"]) == set(jobs["ci-ok"]["needs"]) - {"requirements"}
    assert jobs["nightly-report"]["needs"] == jobs["ci-ok"]["needs"]


def test_a_paid_key_needs_the_opt_in_and_never_serves_a_fork():
    paid = {(f.name, name): job for f in WORKFLOWS.glob("*.yml")
            for name, job in yaml.safe_load(f.read_text(encoding="utf-8"))["jobs"].items()
            if "_API_KEY }}" in yaml.safe_dump(job, width=10_000)}
    assert set(paid) == {("cidra-bot.yml", "debug"), ("real-model.yml", "measure")}
    assert all("vars.CIDRA_PAID_RUNS == 'true'" in job["if"] for job in paid.values())
    assert "head_repository.full_name == github.repository" in paid["cidra-bot.yml", "debug"]["if"]
    assert "pull_request" not in _load("real-model.yml")[True]  # YAML reads the key `on` as true


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="CI runs it under Linux bash")
@pytest.mark.parametrize("path, code", [
    ("docs/ROADMAP.md", "false"), ("CONTRIBUTING.md", "false"), ("LICENSE", "false"),
    ("README.md", "true"), ("SECURITY.md", "true"), ("eval/results/run.json", "true"), ("docs/requirements.yml", "true"),
    ("cidra/gate.py", "true"), (".github/workflows/test-cidra.yml", "true"), ("new-kind-of-file", "true")])
def test_only_files_no_test_reads_count_as_docs(tmp_path, path, code):
    step, = [s for s in _load("test-cidra.yml")["jobs"]["changes"]["steps"] if s.get("id") == "tiers"]
    git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a],  # noqa: E731
                                    cwd=tmp_path, check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", "base")
    base = git("rev-parse", "HEAD")
    (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / path).write_text("x")
    git("add", "-A")
    git("commit", "-q", "-m", "change")
    out = tmp_path / "output"
    subprocess.run(["bash", "-e", "-c", step["run"]], cwd=tmp_path, check=True, capture_output=True,
                   env={"PATH": "/usr/bin:/bin", "EVENT": "pull_request", "BASE": base, "GITHUB_OUTPUT": str(out)})
    assert out.read_text().strip() == f"code={code}"


def test_dependabot_updates_every_file_that_pins_an_action():
    root = WORKFLOWS.parents[1]
    config = yaml.safe_load((root / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    entry, = [u for u in config["updates"] if u["package-ecosystem"] == "github-actions"]
    covered = [path for d in entry["directories"] for path in root.glob(f"{d.strip('/')}/action.y*ml".lstrip("/"))]
    assert "/" in entry["directories"]  # GitHub reads .github/workflows for it too
    assert set(covered) == {root / "action.yml", *(root / ".github" / "actions").glob("**/action.y*ml")}
