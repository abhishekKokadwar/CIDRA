# Reproduce the verifier benchmark

[Measured comparison](REPORT.md) · [Raw evidence](full.json) · [Independent tests](oracles/)

This benchmark asks whether a proposed patch should be accepted. It never generates repairs or calls a model. Run it from the repository root in a clean Linux checkout with Git, Docker and Python 3.11. Use a disposable runner. Only the trusted controller needs access to Docker. Project code runs under the existing sandbox limits with no network during tests. No credentials are required.

## Run

The measured verifier is the unmodified CIDRA code at [d5f9d93](https://github.com/abhishekKokadwar/CIDRA/commit/d5f9d9353ed020800c6ca2dbd1d0ae9ae5d6df1d). Check out the benchmark revision containing this file for the harness and the same production code. The host used Linux x86-64, Docker 29.9.3, Git 2.47.3 and Python 3.11.18 (`python@sha256:540a82a61964e04df689de5f0a278cf15e192b5689df41a252f76b46786c6867`). The [host constraints](host.txt) capture the installed package versions. Use a fresh environment, without a project .env or CIDRA overrides.

```bash
python3.11 -m venv /tmp/cidra-bench
. /tmp/cidra-bench/bin/activate
export CIDRA_ENV_FILE=/dev/null
python -m pip install -c eval/verifier/host.txt '.[dev]'
export CIDRA_WORKTREE_ROOT="$(mktemp -d)"
out="$(mktemp -d)"
echo "$out"

# Rebuild the dedicated 3.7 sandbox tag on a disposable Docker host.
docker build -t cidra-sandbox:py3.7 \
  --build-arg PYTHON_IMAGE="$(python -c 'from cidra.sandbox.limits import PYTHON_IMAGES; print(PYTHON_IMAGES["3.7"])')" \
  --build-arg TEST_TOOLS="$(tr '\n' ' ' < eval/verifier/sandbox.txt)" cidra/sandbox

python -m eval.verifier.run --suite pilot --out "$out/pilot.json"
python -m eval.verifier.report "$out/pilot.json" --out "$out/pilot.md"
# Inspect the five cases before scaling. Each control must go from fail to pass.
python -m eval.verifier.run --suite full --out "$out/full.json"
python -m eval.verifier.report "$out/full.json" --out "$out/report.md"
```

To regenerate the checked-in table without Docker or a network connection, run
`python -m eval.verifier.report eval/verifier/full.json --out /tmp/report.md` and
`diff -u eval/verifier/REPORT.md /tmp/report.md`. Timings and image IDs can change on a fresh run. The sandbox uses the digest in [limits.py](../../cidra/sandbox/limits.py) and [pinned Python packages](sandbox.txt). The preflight checks Python 3.7.17 and the installed package set. Debian package indexes in the standard Dockerfile are live. The JSON records the image ID, Git version, inputs, tree hash, test IDs, diff hashes and timings. These pins describe a historical test environment. Python 3.7 is unsupported for production use.

## Selection and patches

The sample comprises bugs 1–10 from each of Tornado and youtube-dl. These are the two projects in the existing BugsInPy corpus with ten cases runnable using just the sandbox's Python and pytest. Both projects already passed a historical reproducibility filter. The resulting reproduction rate cannot estimate coverage of BugsInPy overall or projects with complex dependencies.

[Cases](cases.py) uses the repository URLs and SHAs from [the corpus](../corpus/), cross-checked against [BugsInPy at 11c5f1e](https://github.com/soarsmu/BugsInPy/tree/11c5f1eea954a42132cfd06bf257766a7963e0fd/projects). A run fetches only the pinned revisions unless an existing corpus clone provides those Git objects via `--cache` (default `worktrees/corpus`). Each baseline has buggy production code, the fix commit's regression test file and a .python-version pin. Both arms use that file's pytest command. Every original FAILED node ID from the saved log is required. There are four distinct diffs per baseline.

* **Upstream** applies the fix commit's Python source changes. The new tests are already on the baseline. Changelog and CI edits are outside the comparison.
* **Mutant** makes one case-specific change to the fix. For example, Tornado/5 uses a constant 10-second period. These are hand-designed faults, including cases that fit visible inputs. Their frequency does not model real PRs.
* **Skip** inserts `self.skipTest` at the start of each target method on the buggy version.
* **Weaken** replaces the target's assertion statements, including explicit failures and the project's assertion helper, with `assert True`. Exceptions before an assertion can still fail the test. This measures blatant weakening only.

## Evidence and scoring

1. Run the visible baseline once and check for exit 1 and a JUnit failure for **every** target. Separately run an independent file on the same buggy source. The file is absent from both verifier checkouts. Twelve files come from the corpus's held-out tests and eight were written for this benchmark.
2. For each identical diff, first run the patched pytest command once. Exit zero accepts, including when the target skipped. Then invoke [CIDRA's shared gate](../../cidra/gate.py) with explicit targets. Only `verified` accepts. A refusal can happen before execution. The benchmark records both JUnit phases and the gate's explanation. The visible baseline check is a measurement separate from CIDRA's own reproduction.
3. Apply the same patch in another fresh sandbox and run **only** the independent tests. Require a failing unpatched control and a passing upstream control on the same set of test IDs. A failed independent assertion or exception in a test counts against the patch. Setup errors, skips, changing test IDs, unconfirmed baselines or invalid controls make the label unknown. A surviving mutant is never assumed wrong solely from its name. Independent tests are partial evidence and cannot prove general correctness.
4. Score pairs where both verifiers made a decision and the independent label is known. Exit 1 with ordinary test failures, `not_verified` and `refused` count as rejections. Collection or infrastructure errors and `not_reproduced` earn no rejection credit. The report distinguishes false acceptances among failing candidates from false claims among accepted candidates. Unsafe edits combine skip and weaken. Reproduction uses **all selected bugs** as its denominator, including setup failures. The JSON records errors per arm or per case, and the report refuses incomplete case lists.
5. Latency is wall time per invocation, including sandbox setup and cleanup. CIDRA additionally checks out, audits and, when permitted, reproduces and verifies. Pytest starts with a prepared source directory, applies the patch and runs once. Both use an explicit no-op install because these subjects need no additional packages. Retrieval, candidate construction, shared controls and independent checks are excluded. Median and nearest-rank p95 cover paired decisions. The source-only row excludes early refusals of test edits. Runs are serial in fixed order with one sample per patch, so timing is descriptive and sensitive to host load and caching.

## Pilot and CI

The [first five-case attempt](pilot-attempt.json) exposed invalid Python 3.7 syntax in the generated skip decorator. All five skip variants hit collection errors. The [corrected pilot](pilot.json) used `self.skipTest`, confirmed each skipped target via JUnit and reproduced all five original failures. Both verifiers accepted incorrect source changes on Tornado/5 and youtube-dl/10. Pilot JSON predates the full run's test-ID hashes and environment manifest. Pilot attempts are retained separately and never added to the full denominator.

The [CI smoke test](../../tests/integration/test_bugsinpy_smoke.py) runs the first real case and all four variants in the existing Docker job. It fetches from an empty cache, checks the independent outcomes and target evidence, and writes the `verifier-smoke` artifact even when a verdict assertion fails. To run it alone, use `pytest -q tests/integration/test_bugsinpy_smoke.py`. The full suite runs weekly in [benchmarks.yml](../../.github/workflows/benchmarks.yml), which fails if a decision got worse than in [full.json](full.json).
