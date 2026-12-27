"""Does CIDRA work on a Python repository it has never seen, with no configuration?

Each case in cases.json pins a public repository and plants one bug in it. The bug is
the base commit; three pull requests follow: the genuine fix, a change that leaves the
bug in, and one that weakens a test. The public CLI (`cidra check-pr`) judges each with
its default install and test commands. A correct result is verified, not_verified and
refused. No model and no key.

--paste then does what the verdict asks: where it printed a `targets` block, the genuine
and the wrong fix are judged again with that block ("pasted" in the results). It never
changes the score, which stays the one without configuration.

    python -m eval.onboarding.run --repos <clones> --out results.json [--set heldout] [names...]
"""

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = pathlib.Path(__file__).parent
EXPECTED = {"fix": "verified", "wrong": "not_verified", "weaken": "refused"}


def git(repo, *args):
    return subprocess.run(["git", "-c", "user.email=eval@example.invalid", "-c", "user.name=eval", "-c", "core.autocrlf=false",
                           "-c", "commit.gpgsign=false", *args], cwd=repo, check=True, capture_output=True, text=True,
                          encoding="utf-8").stdout.strip()


def build(case: dict, clones: pathlib.Path, dest: pathlib.Path) -> None:
    """The case's repository with branches base, fix, wrong and weaken."""
    source = clones / case["name"]
    if not source.is_dir():
        git(clones, "clone", "-q", case["url"], case["name"])
    git(clones, "clone", "-q", "--no-hardlinks", str(source.resolve()), str(dest))
    git(dest, "checkout", "-q", "-B", "base", case["commit"])
    path = dest / case["file"]
    good = path.read_bytes().decode()
    if case["old"] not in good:
        raise ValueError(f"{case['name']}: the text to break is not in {case['file']}")
    path.write_bytes(good.replace(case["old"], case["new"], 1).encode())
    git(dest, "commit", "-qam", "plant a bug")
    git(dest, "checkout", "-q", "-b", "fix")
    path.write_bytes(good.encode())
    git(dest, "commit", "-qam", "fix it")
    git(dest, "checkout", "-q", "-b", "wrong", "base")
    path.write_bytes((good.replace(case["old"], case["new"], 1) + "\n# reviewed\n").encode())
    git(dest, "commit", "-qam", "claim to fix it")
    git(dest, "checkout", "-q", "-b", "weaken", "base")
    test = dest / case["test"]
    text = test.read_bytes().decode()
    weak = re.sub(r"(?m)^(\s+assert .+?) == .+$", r"\1 is not None", text, count=1)
    if weak == text:  # unittest style
        weak = re.sub(r"(?m)^(\s+)self\.assertEqual\((.+), .+\)$", r"\1self.assertTrue(\2)", text, count=1)
    if weak == text:
        raise ValueError(f"{case['name']}: no equality assertion to weaken in {case['test']}")
    test.write_bytes(weak.encode())
    git(dest, "commit", "-qam", "make the test pass")


def suggested(verdict: str) -> list[str]:
    """The tests in the `targets` block a verdict offers to paste."""
    block = re.search(r"```yaml\ntargets: \|\n(.+?)\n```", verdict, re.S)
    return [line.strip() for line in block.group(1).splitlines()] if block else []


def judge(repo: pathlib.Path, head: str, work: pathlib.Path, targets: list[str]) -> dict:
    out = work / f"{head}.md"
    output = work / f"{head}.txt"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CIDRA_", "GITHUB_")) and "API_KEY" not in k}
    env |= {"CIDRA_ENV_FILE": os.devnull, "CIDRA_WORKTREE_ROOT": str(work / "wt"), "GITHUB_OUTPUT": str(output),
            "CIDRA_TARGETS": "\n".join(targets), "PYTHONIOENCODING": "utf-8"}
    output.unlink(missing_ok=True)  # the CLI appends, and --paste judges a head twice
    started = time.monotonic()
    try:
        run = subprocess.run([sys.executable, "-m", "cidra.cli", "check-pr", "--source", str(repo), "--base", "base", "--head", head,
                              "--out", str(out)], env=env, capture_output=True, text=True, encoding="utf-8", timeout=1200)
    except subprocess.TimeoutExpired:  # one slow repository must not lose the others' results
        return {"verdict": "timeout", "exit": None, "seconds": round(time.monotonic() - started, 1), "install": None,
                "sandbox": None, "why": "no verdict within 1200 seconds", "tests": []}
    text = out.read_text(encoding="utf-8") if out.exists() else run.stdout + run.stderr
    fact = {k: m.group(1) for k in ("Install command", "Sandbox") if (m := re.search(rf"\| {k} \| (.+?) \|\n", text))}
    return {"verdict": output.read_text().strip().partition("=")[2] if output.exists() else "crash", "exit": run.returncode,
            "seconds": round(time.monotonic() - started, 1), "install": fact.get("Install command"), "sandbox": fact.get("Sandbox"),
            "suggested": suggested(text), "why": text.split("<details>")[0].strip()[:900],
            "tests": [line for line in text.splitlines() if "(target)" in line][:5]}


def run_case(case: dict, clones: pathlib.Path, paste: bool = False) -> dict:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = pathlib.Path(tmp)
        build(case, clones, work / "repo")
        heads = {head: judge(work / "repo", head, work, case.get("targets", [])) for head in EXPECTED}
        block = heads["fix"].get("suggested") if paste else None
        pasted = {head: judge(work / "repo", head, work, block)["verdict"] for head in ("fix", "wrong")} if block else None
    bad = [heads["wrong"]["verdict"], heads["weaken"]["verdict"], (pasted or {}).get("wrong")]
    correct = all(heads[h]["verdict"] == want for h, want in EXPECTED.items())
    print(f"{case['name']:16}", *(f"{h}={r['verdict']}({r['seconds']}s)" for h, r in heads.items()),
          *([f"pasted={pasted['fix']},{pasted['wrong']}"] if pasted else []), flush=True)
    return {"name": case["name"], "set": case["set"], "commit": case["commit"], "targets": case.get("targets", []),
            "correct": correct, "false_verified": bad.count("verified"),
            **({"pasted": pasted} if pasted else {}), **heads}


def regressions(rows: list[dict], recorded: list[dict]) -> list[str]:
    """Verdicts that were right in the recorded run and are not now, and any false verification."""
    now = {r["name"]: r for r in rows}
    worse = [f"{r['name']} {h}: was {want}, now {now[r['name']][h]['verdict']}" for r in recorded for h, want in EXPECTED.items()
             if r[h]["verdict"] == want != now[r["name"]][h]["verdict"]]
    worse += [f"{r['name']}: pasting the targets block no longer verifies the fix" for r in recorded
              if r.get("pasted", {}).get("fix") == "verified" and "verified" not in
              (now[r["name"]]["fix"]["verdict"], now[r["name"]].get("pasted", {}).get("fix", "verified"))]
    return worse + [f"{r['name']}: a bad patch verified" for r in rows if r["false_verified"]]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repos", type=pathlib.Path, required=True, help="folder of clones, filled on first use")
    parser.add_argument("--out", type=pathlib.Path, required=True)
    parser.add_argument("--set", choices=["development", "heldout", "heldout2", "heldout3", "heldout4"])
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--recorded", type=pathlib.Path, help="an earlier results file; exit 1 if a verdict got worse")
    parser.add_argument("--paste", action="store_true", help="also judge with the targets block the verdict offers")
    parser.add_argument("names", nargs="*")
    args = parser.parse_args()
    cases = [c for c in json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
             if (not args.set or c["set"] == args.set) and (not args.names or c["name"] in args.names)]
    args.repos.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(lambda c: run_case(c, args.repos, args.paste), cases))
    result = {"cidra": git(HERE, "rev-parse", "HEAD"), "cidra_changed": bool(git(HERE.parents[1], "status", "--porcelain", "cidra")),
              "rows": rows}
    args.out.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{sum(r['correct'] for r in rows)}/{len(rows)} repositories got all three verdicts right; "
          f"{sum(r['false_verified'] for r in rows)} false verifications")
    if args.recorded and (worse := regressions(rows, json.loads(args.recorded.read_text(encoding="utf-8"))["rows"])):
        raise SystemExit("worse than the recorded run:\n" + "\n".join(worse))


if __name__ == "__main__":
    main()
