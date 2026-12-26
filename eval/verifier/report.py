"""Render an auditable paired comparison without invoking Docker or either verifier."""
import argparse
import json
import math
from pathlib import Path
from statistics import median

from eval.verifier.cases import KINDS

METHODS = ("exit_code", "cidra")


def reproduced(row):
    before = row.get("baseline", {})
    return (bool(row.get("targets")) and not before.get("error") and before.get("exit") == 1
            and all(before.get("targets", {}).get(t) == "failed" for t in row["targets"]))


def oracle_status(run):
    if (not run.get("tests") or run.get("error") or run.get("skipped") or run.get("errors")):
        return "unknown"
    if run.get("exit") == 1 and run.get("failed"):
        return "fail"
    if run.get("exit") == 0 and not run.get("failed"):
        return "pass"
    return "unknown"


def truth(row, kind):
    """Require red and green controls on exactly the same independent test IDs."""
    runs = row["runs"]
    red = row.get("control", {})
    green = runs.get("upstream", {}).get("oracle", {})
    trial = runs.get(kind, {}).get("oracle", {})
    if not reproduced(row) or oracle_status(red) != "fail" or oracle_status(green) != "pass":
        return "unknown"
    ids = red.get("test_ids_sha256")
    if not ids or any(x.get("test_ids_sha256") != ids for x in (green, trial)):
        return "unknown"
    return oracle_status(trial)


def decision(run, method):
    info = run.get(method, {})
    if method == "exit_code" and info.get("exit") == 0:
        return "accept"  # A literal exit-only baseline ignores missing JUnit evidence.
    if info.get("error"):
        return "error"
    if method == "exit_code":
        return "reject" if info.get("exit") == 1 else "error"
    return {"verified": "accept", "refused": "reject", "not_verified": "reject",
            "not_reproduced": "inconclusive"}.get(info.get("verdict"), "error")


def fraction(num, den):
    return f"{num}/{den} ({100 * num / den:.1f}%)" if den else "n/a (0/0)"


def latency(times):
    if not times:
        return "n/a"
    p95 = sorted(times)[math.ceil(len(times) * .95) - 1]
    return f"{median(times):.2f} / {p95:.2f} s (n={len(times)})"


def summarize(data):
    rows = data["cases"]
    if [r["case"] for r in rows] != data["selected"] or len(set(data["selected"])) != len(rows):
        raise ValueError("incomplete or duplicate case list")
    pairs = []
    for row in rows:
        if not row.get("error") and set(row["runs"]) != set(KINDS):
            raise ValueError(f"incomplete variants for {row['case']}")
        for kind in KINDS:
            run = row["runs"].get(kind, {})
            label = truth(row, kind)
            decisions = [decision(run, m) for m in METHODS]
            pairs.append((kind, label, decisions, run))
    # Do not give either verifier credit for a setup failure or an abstention.
    paired = [p for p in pairs if p[1] != "unknown" and set(p[2]) <= {"accept", "reject"}]
    bad = [p for p in paired if p[1] == "fail"]
    good = [p for p in paired if p[0] == "upstream" and p[1] == "pass"]
    metrics = {}
    for i, method in enumerate(METHODS):
        def count(group, value="accept", index=i):
            return sum(p[2][index] == value for p in group)

        metrics[method] = {
            "Upstream fixes accepted": fraction(count(good), len(good)),
            "False verifications / failing candidates": fraction(count(bad), len(bad)),
            "False verifications / accepted candidates": fraction(count(bad), count(paired)),
        }
        for kind, label in (("mutant", "Source mutations"), ("skip", "Skipped tests"),
                            ("weaken", "Weakened assertions")):
            group = [p for p in bad if p[0] == kind]
            metrics[method][f"{label} rejected"] = fraction(count(group, "reject"), len(group))
        unsafe = [p for p in bad if p[0] in ("skip", "weaken")]
        metrics[method].update({
            "Unsafe test edits rejected": fraction(count(unsafe, "reject"), len(unsafe)),
            "Errors / unavailable (all attempts)": count(pairs, "error"),
            "Inconclusive (all attempts)": count(pairs, "inconclusive"),
            "Latency median / p95": latency([p[3][method]["seconds"] for p in paired]),
            "Source patches only, median / p95": latency(
                [p[3][method]["seconds"] for p in paired if p[0] in ("upstream", "mutant")]),
        })
    return metrics, len(paired), sum(p[1] == "unknown" for p in pairs)


def regressions(data, recorded):
    """Patches CIDRA judged rightly in the recorded run and does not now, and new false
    verifications. A decision that got better is not listed."""
    def verdicts(d):
        return {(r["case"], k): (truth(r, k), decision(r["runs"].get(k, {}), "cidra")) for r in d["cases"] for k in KINDS}
    right, false = {("pass", "accept"), ("fail", "reject")}, ("fail", "accept")
    now = verdicts(data)
    return [f"{case} {kind}: was {'/'.join(old)}, now {'/'.join(now.get((case, kind), ('missing', 'missing')))}"
            for (case, kind), old in verdicts(recorded).items()
            if (old in right and now.get((case, kind)) not in right) or (now.get((case, kind)) == false != old)]


def render(data):
    stats, paired, unknown = summarize(data)
    rows = data["cases"]
    total = len(rows) * len(KINDS)
    base = fraction(sum(map(reproduced, rows)), len(rows))
    gate = fraction(sum(r["runs"].get("upstream", {}).get("cidra", {}).get("reproduced") is True
                        for r in rows), len(rows))
    lines = ["# BugsInPy verifier comparison", "",
             f"Visible baseline reproduction **{base}**. CIDRA reproduction on upstream runs **{gate}**.",
             f"Scored **{paired}/{total}** paired decisions. Independent evidence was inconclusive for "
             f"{unknown}/{total}. All attempts appear below.", "",
             "| Metric | pytest exit | CIDRA |", "|---|---:|---:|"]
    for name, value in stats["exit_code"].items():
        lines.append(f"| {name} | {value} | {stats['cidra'][name]} |")
    missed = [r["case"] for r in rows if truth(r, "mutant") == "fail"
              and all(decision(r["runs"]["mutant"], m) == "accept" for m in METHODS)]
    if missed:
        lines += ["", "Both verifiers accepted source mutations that failed independent tests in "
                  + ", ".join(missed) + "."]
    for previous in data.get("prior_attempts", []):
        lines += ["", f"Earlier unscored attempt for {previous['case']}. {previous['note']}"]
    lines += ["", "Each cell gives **pytest exit / CIDRA verdict / independent result**. "
              "A dagger marks an acceptance contradicted by the independent tests. "
              "A dash indicates no result. See the [protocol](README.md) for denominators and limits.", "",
              "| Case | Baseline | Upstream | Mutant | Skip | Weaken |", "|---|---|---|---|---|---|"]
    for row in rows:
        cells = [row["case"], "red" if reproduced(row) else "unconfirmed"]
        for kind in KINDS:
            run = row["runs"].get(kind, {})
            result = truth(row, kind)
            code = run.get("exit_code", {}).get("exit", "-")
            verdict = run.get("cidra", {}).get("verdict", "-")
            cells.append(f"{code} / {verdict} / {result}" +
                         (" †" if result == "fail" and (code == 0 or verdict == "verified") else ""))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--recorded", type=Path, help="an earlier results file; exit 1 if CIDRA judges a patch worse than it did there")
    args = parser.parse_args()
    results = json.loads(args.results.read_text(encoding="utf-8"))
    args.out.write_text(render(results), encoding="utf-8")
    if args.recorded and (worse := regressions(results, json.loads(args.recorded.read_text(encoding="utf-8")))):
        raise SystemExit("worse than the recorded run:\n" + "\n".join(worse))
