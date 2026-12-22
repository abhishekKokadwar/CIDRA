"""Model-free comparison of patched pytest exit status and CIDRA's shared PR gate."""
import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from cidra import gate, junit
from cidra.nodes.environment import sandbox_test_command, workflow_python
from cidra.sandbox import limits
from cidra.sandbox.runner import Session
from eval.verifier.cases import (
    BUGSINPY, KINDS, MUTATIONS, PILOT, ROOT, candidates, checkout, git, independent, metadata,
)

PYTHON = "3.7"
INSTALL = "true"  # Pure Python subjects. pytest is baked into the pinned sandbox.


def digest(data):
    return hashlib.sha256(data).hexdigest()


def environment():
    with tempfile.TemporaryDirectory() as folder, Session(Path(folder), PYTHON) as session:
        result = session.run("test", "python -V && git --version && pip freeze")
        lines = result.stdout_tail.splitlines()
        if not result.passed or lines[:1] != ["Python 3.7.17"] or sorted(lines[2:]) != sorted(
            (ROOT / "sandbox.txt").read_text().splitlines()
        ):
            raise ValueError("unexpected sandbox, rebuild with sandbox.txt: " + result.stdout_tail)
        return {"image": session.image_id, "base": limits.PYTHON_IMAGES[PYTHON], "tools": lines,
                "host_python": platform.python_version(), "architecture": platform.machine()}


def timed(fn, *args):
    start = time.monotonic()
    try:
        result = fn(*args)
    except Exception as exc:
        result = {"error": str(getattr(exc, "stderr", "") or exc)[:500]}
    return {**result, "seconds": round(time.monotonic() - start, 3)}


def pytest_run(tree, command, patch, targets):
    with Session(tree, PYTHON) as session:
        install = session.install(INSTALL)
        if not install.passed:
            return {"error": "install: " + install.stderr_tail[-400:]}
        if patch:
            applied = session.apply_patch(patch)
            if not applied.passed:
                return {"error": "apply: " + applied.stderr_tail[-400:]}
        result = session.run("test", sandbox_test_command({"test_command": command}))
        report = junit.read(session) or {}
        row = {"exit": result.exit_code, "image": session.image_id, "tests": len(report),
               "test_ids_sha256": digest(json.dumps(sorted(report)).encode()),
               "failed": sorted(k for k, v in report.items() if v == "failed"),
               "errors": sorted(k for k, v in report.items() if v == "error"),
               "skipped": sum(v == "skipped" for v in report.values()),
               "targets": {t: report.get(junit.junit_id(t)) for t in targets}}
        if result.timed_out or result.exit_code not in (0, 1) or not report or row["errors"]:
            row["error"] = (result.stderr_tail or result.stdout_tail)[-500:] or "no test evidence"
        return row


def check(repo, sha, patch, targets, command):
    verdict = gate.check(str(repo), sha, patch, targets, install=INSTALL, test=command)
    state = verdict.state
    row = {"verdict": verdict.outcome, "reason": verdict.reason[:600],
           "reproduced": state.get("reproduced"), "image": state.get("image_tag")}
    for phase in ("repro_junit", "verify_junit"):
        report = state.get(phase) or {}
        row[phase] = {t: report.get(junit.junit_id(t)) for t in targets}
    if verdict.outcome == gate.ERROR:
        row["error"] = verdict.reason[:500]
    return row


def measure(key, cache, folder, row):
    meta, targets = metadata(key)
    command = meta["test_command"]
    row.update(base=meta["failing_ref"], fix=meta["fix_ref"], url=meta["repo_url"],
               command=command, targets=targets)
    repo = folder / "repo"
    repo.mkdir()
    tree, files = checkout(repo, meta, cache)
    if workflow_python(repo) != PYTHON:
        raise ValueError("workflow overrides the Python pin")
    sha = git(repo, "rev-parse", "HEAD").strip()
    patches = candidates(repo, key, meta, targets, files)
    # Keep the independent file completely outside both verifiers' trees.
    visible = folder / "visible"
    shutil.copytree(repo, visible, ignore=shutil.ignore_patterns(".git"))
    hidden = folder / "hidden"
    shutil.copytree(visible, hidden)
    oracle = independent(key)
    shutil.copyfile(oracle, hidden / "test_independent.py")
    oracle_cmd = "python -m pytest -q test_independent.py 2>&1"
    row.update(tree=tree, oracle_sha256=digest(oracle.read_bytes()), oracle_command=oracle_cmd)
    row["baseline"] = timed(pytest_run, visible, command, "", targets)
    row["control"] = timed(pytest_run, hidden, oracle_cmd, "", [])
    for kind, patch in patches.items():
        result = row["runs"][kind] = {"sha256": digest(patch.encode())}
        result["exit_code"] = timed(pytest_run, visible, command, patch, targets)
        result["cidra"] = timed(check, repo, sha, patch, targets, command)
        result["oracle"] = timed(pytest_run, hidden, oracle_cmd, patch, [])
        print(key, kind, result["exit_code"].get("exit"), result["cidra"].get("verdict"),
              result["oracle"].get("exit"), flush=True)


def run_case(key, cache):
    row = {"case": key, "runs": {}}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            measure(key, cache, Path(tmp), row)
    except (OSError, ValueError, subprocess.CalledProcessError, SyntaxError) as exc:
        row["error"] = str(getattr(exc, "stderr", "") or exc)[:600]
        print(key, row["error"], flush=True)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=["pilot", "full", "smoke"], default="pilot")
    parser.add_argument("--cache", type=Path, default=Path("worktrees/corpus"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    keys = {"full": list(MUTATIONS), "pilot": PILOT, "smoke": PILOT[:1]}[args.suite]
    data = {"bugsinpy": BUGSINPY, "python": PYTHON, "install": INSTALL,
            "suite": args.suite, "selected": keys, "kinds": KINDS, "cases": []}
    try:
        data["environment"] = environment()
    except Exception as exc:
        data["cases"] = [{"case": k, "runs": {}, "error": str(exc)[:600]} for k in keys]
        args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        raise
    for key in keys:
        data["cases"].append(run_case(key, args.cache))
        args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
