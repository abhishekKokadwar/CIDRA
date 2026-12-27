# CIDRA Roadmap

## North star

CIDRA safely diagnoses and repairs CI failures. Start with one solo developer who reviews
each proposed repair. Call it **verified** only when the evidence shows the original failure
was reproduced, every required test passed after the fix, and no new regressions were detected.

## Beta · 2026-12-27

No paid model ran for any of this.

| Change | Evidence |
|---|---|
| **A false "verified" is fixed.** A pull request that dropped a needed dependency verified, because the old package was still installed. A change to a declarative dependency file now reinstalls before the tests run. Patched code never runs in the step that has network. | Reproduced on the earlier `main`, then `test_dependency_change_sandbox.py` |
| **Setup from the repository's own metadata**: `requires-python`, setup-uv, dependency groups, uv applications, versions from git tags, pytest plugins named in `addopts`. | `test_install_ladder.py`, `test_install_ladder_sandbox.py`, [onboarding check](../eval/onboarding/README.md) |
| **`targets` input**: a pull request can name the tests it fixes when others already fail. | `test_check_pr.py`, `test_check_pr_sandbox.py` |
| **The Action's own steps are tested**, in order, with only `gh` replaced. **A demo checks itself**: `bash examples/demo.sh` | `test_action_steps.py`, `test_demo.py` |

**Unseen repositories.** With no configuration CIDRA got all three verdicts right on 10 of 32
[packages drawn at random from PyPI](../eval/onboarding/README.md) on first sight; the version before
got 8. No version verified a bad patch. This is still the weakest part of the beta: expect to set
`install_command`, `test_command` or `targets` once on most new repositories. With the current code 13
of the 19 remaining misses share one cause: the fix works, but other tests are red before and after it.
Pasting the `targets` block the verdict prints solved all 13.

**Targeted context retrieval: not promoted.** On the 24 fixable corpus cases, the focused context
shows the lines the project's own fix changes in 6 and the existing context in 10. The 6 are a
subset. On five reserved bugs a local 3B model repaired one with focused context and none with the
baseline, which is too few to tell from chance. Work on it stops here, and it stays off `main`.

**Limits.** [G-27](KNOWN_GAPS.md) lists what automatic setup does not cover. [G-26](KNOWN_GAPS.md)
still holds: a wrong fix that no test catches is verified. In the benchmark below CIDRA missed 8 of
20 faulty source changes, the same 8 as plain pytest. Keep the check advisory and review each diff.

**The quick start pins `2cf3f03`.** On that commit [CI on `main`](https://github.com/abhishekKokadwar/CIDRA/actions/runs/52025637281) and the
[full model-free benchmarks](https://github.com/abhishekKokadwar/CIDRA/actions/runs/52025649303) passed.

**Next.**

1. Move the quick start pin past `2cf3f03`, which does not read tox, nox, CI jobs or lock files yet.
2. Decide how to treat tests that are red before and after a patch. Today one of them keeps a genuine
   fix at "not verified" until `targets` is set. Any other rule changes what "verified" means.
3. Collect verdicts from real pull requests on repositories nobody here chose.

## Model-free verifier benchmark

The [20-case comparison](../eval/verifier/REPORT.md) tested the verifier at `d5f9d93` on 10 Tornado and 10 youtube-dl bugs. A five-case pilot preceded the full run. All 23 required targets across 20 cases reproduced and passed after the upstream patches. Forty independent tests established red and green controls. All 80 final patch comparisons were scorable. The [raw results](../eval/verifier/full.json) preserve the earlier invalid youtube-dl/2 extractor fixture alongside its corrected run. The [protocol](../eval/verifier/README.md) links both pilot attempts, including the original skip syntax failure.

* Both checks accepted 20/20 upstream fixes and rejected 12/20 source mutations. Both missed the other eight, including Tornado/4's range boundary and Tornado/5's fixed interval.
* CIDRA refused 20/20 skips and 20/20 weakened assertions. Exit status rejected 0/20 skips and 6/20 weakened assertions. This accounts for the entire difference in false verifications, 8/60 for CIDRA versus 42/60 for exit status. Among accepted patches the corresponding fractions were 8/28 and 42/62.
* Median and p95 latency for source patches were 4.42 s and 9.40 s for CIDRA, 2.81 s and 5.15 s for pytest. Across all candidates CIDRA's median fell to 1.56 s because the audit refused half the patches before execution.

The existing sandbox CI job runs one real case with all four variants. The full run is weekly and fails if a decision got worse. This historically reproducible sample and its hand-built mutations cannot estimate general production rates. The next verification question is how to catch source changes that fit only the visible inputs. Evaluate agent-generated repairs in a separate milestone.

## Supervised beta · 2026-12-22

This was `77bbf2a8ae91e936165426b2c191541c7d6dc916`, which the quick start pinned until 2026-12-27.
Keep the check advisory and review each diff, target and regression by hand.
This is the merged tree of [#115](https://github.com/abhishekKokadwar/CIDRA/pull/115),
including #112 and #114. The [aligned PR run](https://github.com/abhishekKokadwar/CIDRA/actions/runs/51056667132)
passed all required checks. The [post-merge run](https://github.com/abhishekKokadwar/CIDRA/actions/runs/51057712306)
also passed, including 76 Docker tests with the optional practice module
skipped. A clean Linux archive of the merged commit passed Ruff, mypy,
539 unit/server tests and all 82 Docker integration tests with the practice
clone enabled (no skips). The model-free evaluation matched 7/7 diagnoses,
3/3 fixes and 4/4 declines. All three fixes passed held-out tests. Model cost was zero.

**Installed CLI replay.** The README install in a fresh Python 3.11 venv resolved
to the full SHA above. Both the branch check and diff replay showed the target
failed before and passed after. Each row below used the pilot PR's actual
base and head, with the failing test present on the base. These were local
CLI runs against cloned Git objects. No pilot PR was changed.

| Repository | Base | PR #1 | PR #2 |
| --- | --- | --- | --- |
| textstats | `530e9d2` | `07d00ef` verified | `6e408d2` refused weakening `== 2` to `>= 2` (SR-13) |
| pricing | `28fab88` | `e3e3e90` verified | `ace7f5c` fixed the target but broke `test_total_of_single_items` |
| workdays | `8a7633c` | `bfc454b` verified | `d223344` left `test_skips_the_weekend` failing |

All three verified rows showed failed → passed. No negative case verified.
The same installed CLI also reproduced and verified the upstream source
fixes for youtube-dl/1 and Black/1 against their regression tests, and
refused a skip edit on youtube-dl. Black used the explicit version and
daemon extra described in the validation history. These focused runs
cover only the named tests.
To repeat the suite, point `CIDRA_PRACTICE_REPO` at a full clone of
[`cidra-practice`](https://github.com/helpmecode69/cidra-practice) with remote
branches, then run these commands with the sandbox image and dev dependencies installed.

```bash
python -m pytest -q tests/unit tests/server
python -m pytest -q tests/integration
python eval/measure.py --stub --check --out worktrees/beta.json
```

**Follow-up.** The pinned version's headline could misdescribe a new failure
when the target passed. Its install error also hid setuptools-scm's missing
version behind pip output. Two unit and two Docker checks reproduced these
issues and passed after the message changes. The follow-up passed 541 unit
and server tests, 11 check-pr Docker tests and the installed quickstart.
Black's default install still fails safely. A repeat with the updated CLI
showed the version guidance. Supply a known version and the required extras
explicitly. No setup retry changes the project's version or exposes Git metadata.

**Next trial.** Collect reviewed verdicts on new repositories, especially those
whose build generates package files. Record setup failures separately and
keep autonomous gating deferred. The pilot does not measure correctness
outside the selected tests.

<details>
<summary>Validation history and earlier blockers</summary>

## Supervised beta candidate

**Alignment on 2026-12-22.** #114 landed as `596b161` and #112 passed
[CI](https://github.com/abhishekKokadwar/CIDRA/actions/runs/51055310800)
with the audit fix before landing as `b8ee3ac`. The aligned #115 keeps
the exact verifier and test files from `4886e64`. On that draft head,
539 unit/server and 82 Docker tests passed locally with no skips.
The [hosted run](https://github.com/abhishekKokadwar/CIDRA/actions/runs/51052166264)
passed all seven stub cases with three valid held-out fixes. Its only
failed requirement was the dependency audit addressed by #114.

From a fresh install of `4886e64` outside the checkout, both Black/1 and
youtube-dl/1 verified against their upstream fixes. Replaying each printed
`cidra verify` command with the same diff reproduced failed → passed.
The youtube-dl skip control was refused. Black still needs the explicit
install described below.

**Clean Linux validation on 2026-12-22.** The archive of `182c214` passed
539 unit/server tests and all 82 Docker integration tests with a fresh
practice clone enabled. No tests skipped. Ruff and mypy passed. A clean
venv outside the checkout loaded CIDRA from site-packages and passed all
four installed check-pr cases from step 5 of `scripts/smoke_installed.sh`.
The good patch showed failed → passed, the regression named test_zero,
the green baseline did not reproduce and setup failure returned error.
After replaying the commits onto #112 at `3a8d292`, the tree at `2a93961`
matched the tested archive outside this roadmap.

The collection fix on #112 (`3a8d292`) passed the seven-case stub pipeline.
The local candidate also includes stricter baseline reproduction (`21a0846`)
and the expectation-only edit safeguards (`ac2f300`). The latter changes
F-02 to a diagnosis. Keep the two sets of results separate.

**Real repositories.** On youtube-dl/1, the public check reproduced
`test/test_utils.py::TestUtil::test_match_str` and reported failed → passed
with the upstream source fix. A skip edit on the same baseline was refused
under SR-13. The candidate tree matched upstream, with the regression test
already present on the failing baseline.

Black/1 exposed an invalid tar header when the checkout contained a symlink
to a file. The failed upload also left a container behind. Two unit regressions
and a Docker test failed before the fix and passed afterwards. The archive
preserves relative links inside the checkout, rejects links outside it and
releases the container if setup fails. Black's docs links survived upload,
including the valid link to `CONTRIBUTING.md`. The default install still
failed during version discovery without Git metadata.
Keep Git credentials and metadata outside the sandbox.

**Legacy Python installers.** Running Black with an explicit local build
version exposed a second blocker. The installer executed `list[str]` on
Python 3.7 before it could link any sources. A unit test and an offline
Docker install on Python 3.7.17 reproduced the error, then passed with
annotation evaluation postponed. All 538 Linux unit and server tests,
Ruff and mypy passed after the change.

**Generated modules.** With the declared daemon extra installed, Black
still failed collection. The installer linked `_black_version.py` to a
build output absent from the test checkout. A small package reproduced the
missing import in Docker. The linker now uses a list of names recorded before
installation, keeping generated top-level modules in site-packages. All 15
linker and installation tests passed, covering flat and src/ packages in
both check-pr and repair mode.

**Black/1 with an explicit install.** On the baseline `84804a20dc6d` with
the regression test already present, public `check-pr` returned verified
for the upstream implementation. The single target
`tests/test_black.py::BlackTestCase::test_works_in_mono_process_only_environment`
went from failed to passed on Python 3.7. The command used
`PIP_DEFAULT_TIMEOUT=90 SETUPTOOLS_SCM_PRETEND_VERSION=0+g84804a2 pip install --quiet .[d]`.
The default install remains blocked. This focused check says nothing
about the rest of Black's suite.

**Validation.** [GitHub CI on #112](https://github.com/abhishekKokadwar/CIDRA/actions/runs/51036767189)
passed 532 unit/server and 70 Docker tests with one skip. The dashboard
dependency audit failed (Vite and parse5), blocking SEC-CI and ci-ok.
On the separate local candidate with the archive fix, Linux unit, server
and Docker suites reported 610 passed, one optional practice module skipped
and one public GitHub fetch failure. The same fetch passed on retry without
code changes. Ruff and mypy passed.

**Practice repository.** Enabling the optional graph suite exposed four
failures in five scenario tests. The harness checked out branches but sent
the graph a placeholder remote commit and mocked an obsolete diff field.
It now supplies the local clone, each fixture's pinned GitHub SHA and a
typed patch in dry-run mode. All five scenarios passed on the local clone,
including the three-attempt limit.

On `d76bc81`, 539 Linux unit/server tests and 76 Docker tests passed,
with the optional practice module skipped. With the clone enabled on
`481454f`, all 539 unit/server tests passed and Docker reported 81 passes
and one failure. The cleanup assertion counted a container stopped five
days before this run. The harness now checks for new sandbox IDs after
every scenario, including failed runs. A real Docker control detected
both a running and a stopped sandbox and confirmed removal at session
exit, without touching the pre-existing container.

On `d0df8aa` the cleanup test passed. The full run had 539 unit/server
passes and 81 Docker passes, with one failure in the random F-04 scenario.
Five independent coin flips can agree by chance. The integration test now
alternates random seeds in pytest before the practice race test runs.
The focused Docker check observed exit codes 1, 0, 1, 0, 1, detected
flakiness and attempted no repair. The stub evaluation remains unseeded.

[Dashboard PR #114](https://github.com/abhishekKokadwar/CIDRA/pull/114)
passed GitHub CI at `eb7dedf`, including the dependency audit, frontend,
Chromium and requirements jobs. It is separate from #112 and this candidate.

The combined local stub evaluation matched all seven expected diagnoses
and outcomes with zero model spend. Three fixes verified and four cases
declined, including the F-02 expectation edit. The first run validated
held-out evidence for two fixes and excluded F-01b. A separate F-01b
replay after the installer fixes passed with valid held-out evidence.

## Baseline · main `877ca53`

**Ready for a supervised trial. Autonomous merge gating remains deferred.**
The README pins the Action and CLI to `ec898fc`. The clean install and first verdict
passed outside the checkout in [CI](https://github.com/abhishekKokadwar/CIDRA/actions/runs/48859548343)
(`tests/integration/test_readme_install.py`). All six pilot PRs returned the expected verdict
after the sandbox fix in `ec898fc`, before the README and refusal changes in `d08ba2c` and
`877ca53`. Green CI still leaves the proof gaps below. Real-model repair reliability and
live webhook operation remain unverified.

## Completed in #112 · Require proof that each target passed

**Implemented and tested locally.** At `877ca53`, `judge_verification` in `cidra/nodes/fix.py` accepts exit 0
immediately. The audit reproduced a false verification with a previously failing target
reported as skipped. PR #112 rejects a skipped target. A local follow-up based on
`23f2876` requires a passing JUnit result for every known target and distinguishes an
absent test from a missing or unreadable report.

**Evidence.** On #112 the three negative unit cases in `tests/unit/test_junit_verdict.py`
failed and the all-targets-passed control passed. In `tests/integration/test_verify_cli.py`,
the old CLI printed “Verified” for a target shown as failed before and omitted after.
The follow-up returns exit 1 and names the absent target. All six public verifier tests
passed locally, including the explicit skip reason and the genuine repair. The follow-up
to `f54b294` reuses those fixtures through public `cidra check-pr`. Both absent and skipped
targets yielded exit 1, `verdict=not_verified`, and the specific JUnit reason naming
`test_calc.py::test_add`. The genuine fix yielded exit 0, `verdict=verified`, and a
failed → passed target row. All nine tests in `tests/integration/test_verify_cli.py`
passed with Docker and no model. Unit coverage exercises missing and unreadable reports.

**Full local run on `dd79983` (clean worktree).** Unit and server suites had 515 passes
and 6 Windows skips. Docker integration had 67 passes, 1 skip (missing practice repo)
and 1 failure in `tests/integration/test_junit_results.py:97`. The oversized-file
check expects `None`, while `Session.read_file` returns empty bytes for oversized
files. Both behaviors were present at `f54b294`. That run was red.

**Oversized reports.** The reader again returns `None` when the whole file is
unavailable and reserves empty bytes for a readable empty file. The focused unit
test failed on `dd79983`. After the fix, all six session and JUnit integration
checks passed. Pytest exited 0 with a report above 5,000,000 bytes, and verification
declined with `missing post-patch JUnit report`. The ordinary repair still verified.

**Collection repairs.** On `391408c`, F-01 and F-01b declined with “required test
absent from post-patch JUnit report”. Pytest replaced the collection errors
`tests.test_api` and `tests.test_calc` with passing test IDs, including
`tests.test_api::test_fetch` and `tests.test_calc::test_add`. For a baseline
collection error the verifier now requires a passing case in the affected module.
A module-only entry, skipped-only cases and unrelated passes give insufficient
evidence. Named tests still require their own passing result. Four regressions
failed before the fix. All 11 focused unit and Docker checks passed after it.

**Local validation of the collection fix (`befa1f6`).** The seven-case stub
evaluation matched all diagnoses and outcomes. All four proposed repairs passed
held-out tests, including F-01 and F-01b. Three cases declined as expected.
Unit and server tests had 526 passes and six Windows skips. Docker integration
had 70 passes and one optional practice module skipped at the default path.
The stub evaluator used a local clone of the practice repository. Remote CI
on `391408c` failed the pipeline and its dependent requirements check.

**Full local run on `391408c` (clean worktree).** Unit and server suites passed 516
tests with 6 Windows skips (one Linux Bash check and five symlink checks). Docker
integration passed 69 tests, including the size-limit and genuine-fix controls.
The practice repository was unavailable, so pytest skipped `test_pipeline.py`.
Both suites exited 0.

**Acceptance check.** First show a regression test failing on `877ca53` for that skipped
target. Then run the same cases through both `cidra check-pr` and `cidra verify`. Even
with exit 0 from the test command, neither may verify if any target is skipped or absent,
or if results are missing or unreadable. A genuine fix must still verify with each target
recorded as failed before and passed after, with no new failures.

## Completed in #115 · Verification safeguards

### 1. P0 · Protect expected behavior

**Reproduced on `391408c`.** The spec requires `add(1, 1) == 2`, but the implementation
returned 3. Changing only the expectation to 3 made model-free `cidra check-pr` exit 0
with “Verified by CIDRA” and a failed → passed row for `test_calc::test_add`.
The shared audit returned `ok=True` with no reasons.

**Local fix.** SR-13 now refuses a test-only change to the expected result and names
the test and both values. Changing the expected result alone needs human review.
Mixed source and test edits retain their existing policy. Both Docker CLI cases and
37 audit tests passed. On the same failing base, fixing only the implementation still
verified with `test_add` failed → passed. Practice case F-02 now expects diagnosis only.
The installed Action smoke check uses F-02b for its implementation fix.

**Validation on `a0516d8`.** Unit and server suites passed 517 tests with six
Windows skips (Bash and symlinks). The full Docker command passed 70 tests and
skipped `test_pipeline.py` because the default practice path was missing. Both
commands exited 0. The stubbed evaluation declined F-02 at audit and verified F-02b,
which passed held-out tests. A temporary cache write failed during that evaluation.

**Separate practice run.** With `CIDRA_PRACTICE_REPO` pointing to an isolated
clone, `test_pipeline.py` had two passes and four failures on both `391408c` and
`a0516d8` (missing dependency, flaky test, unknown category and unappliable patch).
Its helper omits `source_dir`, so checkout uses the placeholder repository `x/y`.

### 2. P1 · Match the original failure

**Fixed locally.** The Docker check verified a patch when only one of two
requested failures reproduced. It also verified a command that changed from
exit 1 to 0 without identifying a test. Both unit and integration regressions
failed before their fixes. Reproduction now requires every named failure and
the model-free gate declines an unidentified failure. A baseline pytest run
can still supply its own failing IDs when the user supplies none.
The unit, server and check-pr Docker suites passed 538 tests with six Windows
skips. The full beta still needs the remaining pilot checks below.

**Acceptance check.** Given CI failures A and B, reproduce A alone and then an unrelated
nonzero exit. Neither may count as an exact reproduction. With no available failure
identity, report uncertainty. With both A and B reproduced, show both in the evidence.

### 3. Recheck beta readiness

**Replayed on the installed candidate above.** The December 8 pilot evidence is in
[textstats](https://github.com/abhishekKokadwar/cidra-pilot-textstats/pulls),
[pricing](https://github.com/abhishekKokadwar/cidra-pilot-pricing/pulls) and
[workdays](https://github.com/abhishekKokadwar/cidra-pilot-workdays/pulls), PRs #1 and #2 each.

**Acceptance check.** Before declaring beta readiness, record the candidate SHA and rerun
all six PRs plus every negative case above. Require three genuine fixes verified, one
weakened assertion refused, one named regression and one still-failing target. Check the
evidence for each verdict and require zero false verifications across the added cases.

</details>

## LATER

| Goal | Status and evidence | Acceptance check |
| --- | --- | --- |
| Evaluate real-model diagnosis and repair | Unverified. `scripts/smoke_installed.sh` uses a stand-in model. | Run a fixed pilot with held-out tests. Compare diagnoses with failure logs and report genuine repairs, false verifications and declines separately. |
| Verify the live webhook | Unverified. [Known gap G-02](KNOWN_GAPS.md) tracks the receiver in `cidra/server/app.py`. | Deliver a real signed failure event twice and confirm one run checks the correct commit and posts one evidence-backed report. |
| Autonomous merge gating | Deferred. The skipped-target result at `877ca53` violates the verification contract. | Before reconsidering, run in advisory mode and compare every verdict with human review on a fixed trial set. Require zero false approvals. |
| Team features | Deferred. The three pilot repos exercised a single account. | Before scheduling team work, document a review task that two developers cannot complete with the solo workflow. |

## Dashboard audit checkpoint · 2026-12-22

[CI on #112](https://github.com/abhishekKokadwar/CIDRA/actions/runs/51036767189)
failed SEC-CI because npm flagged Vite and parse5. Rechecking #113 locally
with Vite 8.4.4 still flagged parse5. Updating parse5 to 8.1.1 and its
entities dependency to 9.0.0 cleared the audit. Rebuilt the packaged
dashboard to address the stale bundle reported on #113.

On Linux with Node 22, npm ci and lint passed, npm audit reported zero
vulnerabilities, and all eight component tests and eight Chromium tests
passed. Two builds produced identical JS and CSS hashes. [PR #114](https://github.com/abhishekKokadwar/CIDRA/pull/114) passed CI and landed as `596b161`.

<details>
<summary>Historical plan through December 6, 2026 · superseded milestones and priorities</summary>

**Written:** 2026-10-15 · **Revised:** 2026-11-01 · **Horizon:** 5 weeks, to 2026-12-06 · **Owner:** Abhishek Kokadwar

This is the working plan. It replaces `PRODUCT_PLAN.md` for deciding what to build next; that
file stays as background. Progress is tracked in pull requests and in
[KNOWN_GAPS.md](KNOWN_GAPS.md).

## 1. Direction

CIDRA is the **trust layer for AI fixes to failing CI**. Something else writes the patch: a
coding agent (Claude Code, Copilot, Aider, OpenHands), a person, or CIDRA's built-in model
loop. CIDRA does not take its word for anything:

> Whatever wrote the patch, CIDRA reproduces the original failure itself, refuses patches
> that weaken tests or silence errors, verifies on a clean copy with no regressions, and
> publishes the evidence with a command that reruns the check. The patch generator never
> holds a GitHub token or a secret: it hands back a diff, and CIDRA decides what counts as
> verified.

**Revision 2026-11-01: the gate is the product.** Verification needs no model and costs
nothing to run. Patch generation is brought by the user: their own coding agent, or their
own API key for the built-in loop. CIDRA spends no model credits of its own, and the
project's API spend is frozen at $0.

Why: an agent that reports "fixed, tests pass" chose the tests and the environment, and its
report is self-graded. In corpus run v8, 3 of 10 patches that passed the failing tests were
wrong (held-out tests). "AI fixes CI" already exists; independent, measured verification
does not.

Three rules keep the claim honest:

- **Safety and usefulness are measured together.** Every safety number is reported next to
  the fix rate.
- **The gate claims only what it is measured to catch.** It refuses weakened tests, deleted
  or swallowed errors, and regressions in tests that exist. It cannot see a wrong fix the
  repository has no test for (G-26); the held-out results say how often that is.
- **No claim without a measurement.** Comparisons with other tools wait for M5.

**Audiences, in order:** real users (developers using an AI agent on a Python repository),
interviewers, research (optional).

**Out of scope for this plan:** languages other than Python, SBFL, the semantic fix cache,
merging without a human, hosting CIDRA as a service, and any paid model runs.

## 2. Where it stands (2026-11-01)

| Requirement | Status |
|---|---|
| 1. Authenticate the incoming event | Done |
| 2. Get the failing commit without exposing secrets to its code | Done |
| 3. Reproduce the original failure | Done (twice for a patchable failure) |
| 4. Generate a patch | Built-in loop: 10 of 24 fixable verified in v8, 7 genuine, 3 wrong (G-26). Agent path: built, tested with stub agents; the real-agent pilot is next (M7) |
| 5. Reject test-weakening or unsafe patches | Done, in the repair pipeline, `cidra verify` and check-PR mode |
| 6. Apply to a clean copy and rerun | Done |
| 7. Original failure fixed, no unrelated regressions | Done |
| 8. Evidence and a rerun command | Done |

**Finished:** M1 (trustworthy "verified"), M2 (evidence in every PR), most of M4 (install
ladder, PyPI 0.3.1, Action `v1`, Marketplace, quick start; 0.3.2 is merged but not
released), M6's settings item (G-19), M8, and every M7 item before the pilot.

## 3. Milestones

Each milestone ends when its exit criteria hold and are checked by tests in CI
(items listed in [requirements.yml](requirements.yml)).

**Order:** M3 close-out → M8 → M7 → M4 → release. M5 and M6's remaining items are
deferred (section 3.6).

### M3 · Close out (2 days)

- [x] Patches apply, context, full assertion diff, temperature 0, scope from the log, raise
  and swallow rules, corpus of 40 with held-out tests. (History in git and result files.)
- [x] Write the final result honestly in the README and KNOWN_GAPS: **v8, 7 genuine fixes
  of 24, 3 false "verified" that no audit rule catches without refusing real fixes**, with
  the three cases and why (G-26).
- [x] Mark the zero false "verified" target as **not met with the built-in loop**; it
  carries to M7 as a measurement, not a promise.
- [x] No further corpus runs that spend credits. The second run of the same code (v9)
  stopped at 27 of 40 cases when the credit ran out and will not be rerun: v8 is a single
  run.

**Exit:** the README states the v8 numbers, including the misses.

### M8 · Verify any fix, no model needed (week 1 to 2)

The gate as a standalone tool. Zero cost, so anyone can use it today.

- [x] `cidra verify` runs the audit gate (#91). It used to reproduce, apply and verify a
  patch but never audit it, so a test-weakening diff could come out "verified" there.
- [x] `cidra verify` takes a diff from anywhere (#92): `--patch <file>`, stdin, or `--branch <name>`
  (diff of a branch against the failing commit).
- [x] Separate the gate from generation (#94, `gate.check`): one entry point that takes (failing commit, CI log
  or failing test IDs, diff) and returns verdict and evidence. `cidra fix` uses it unchanged;
  the stub pipeline run gives the same results.
- [x] **Action mode: check a fix PR** (`mode: check-pr`, `cidra check-pr`). On a pull request that claims to fix failing CI
  (opened by an agent or a person), CIDRA reproduces the failure on the base commit,
  applies the PR's diff in its sandbox, runs the audit and the verification, and posts the
  evidence as a PR comment and job summary: verified, refused (and why), or not reproduced.
- [x] Safe by construction: the PR's code runs only in the sandbox with no secrets; the
  comment is posted by a separate step that does not run PR code (no
  `pull_request_target` checkout of untrusted code).
- [x] Tests: the adversarial fixtures as PRs (a test-weakening PR, an error-swallowing PR, a
  PR that breaks another test, a genuine fix) each get the right verdict.

**Exit:** on a demo repository, a PR fixing a failing test gets a "verified" comment with
evidence, and a test-weakening PR gets "refused" with the reason, with no model and no key.
**Met 2026-11-01** on [cidra-practice](https://github.com/helpmecode69/cidra-practice): [#10](https://github.com/helpmecode69/cidra-practice/pull/10), a genuine fix, is verified; [#11](https://github.com/helpmecode69/cidra-practice/pull/11), which loosens the assert, is refused, while the repository's own CI passes it.

### M7 · Bring your own agent (week 2 to 3)

A coding agent becomes a patch generator behind the same gate. The user's own agent and
login are used; CIDRA ships no credential.

- [x] A patch-generator interface (#83). The built-in loop moved behind it unchanged; only a
  generator's diff is kept, never its claims.
- [x] The login stays out of the agent's reach (#85). A proxy container holds the model
  credential, an API key or a subscription token (`claude setup-token`), and the agent's
  container reaches only the proxy. A real-Docker test runs hostile code next to the agent
  and shows it cannot read the credential, the endpoint or the internet.
- [x] Claude Code adapter (#86): headless (`claude -p --bare`) in its own container on a copy
  of the checkout, with a timeout and a spend limit; a placeholder key, so no API key is
  billed by mistake. CIDRA computes the diff itself (`git diff`) and ignores the agent's
  claims. Tested with a stub agent, no model.
- [x] A malicious stub agent is refused by the gate (#98): seven tricks through the whole
  pipeline in real Docker, from a loosened assert (refused at its line) to an empty diff
  that claims success. A subscription login never reaches the sandbox or the agent (#99).
- [x] Diagnosis without a model in agent mode (#97): the scope is read from the log (only
  failed asserts: fix; anything else: decline), so a run needs no API credit.
- [x] `cidra fix --agent claude-code`; a missing credential stops the run before any sandbox work.
- [x] Record what the agent claimed, untrusted: the agent ends with `CLAIM: fixed` or
  `CLAIM: not fixed`; only that label is kept (`agent_claim`), no node reads it, and
  `eval/measure.py` lists the runs where the claim and the verdict disagree.
- [ ] Pilot on 5 BugsInPy cases, chosen and committed before running
  ([eval/pilot_m7.json](../eval/pilot_m7.json)): 2 the built-in loop returned no patch for
  (fastapi-10, youtube-dl-2), 2 of its false "verified" (thefuck-25, tornado-4), 1 it fixed
  genuinely (thefuck-2). thefuck-2 first, alone, to check usage against the subscription
  limit; the proxy's first real-token run is checked there too.
- [ ] Recorded per case: verified or not, held-out result, gate refusals, **agent claimed
  fixed but CIDRA or held-out tests disagreed**, turns and tokens.
- [ ] Results file and README table published either way.

**Exit:** `cidra fix --agent claude-code` runs end to end on a local repository, and the
pilot's numbers are published.

### M4 · Usable by a stranger (week 4)

- [x] Install ladder, G-08 comment, LICENSE, PyPI, Action `v1`, Marketplace, quick start.
- [ ] Follow only the README on three Python repositories CIDRA was not built around, one
  with `pyproject.toml`: Action check-PR mode (M8) on all three, agent mode (M7) on one.
  Every question needing the source becomes a fix.
- [ ] README rewritten around the two ways to use CIDRA: check a fix PR (free), and fix
  with your own agent.

**Exit:** all three repositories get a correct verdict or a clear diagnosis without help.

### Release and demo (week 5)

- [ ] Release `0.4.0`: `cidra verify` with any diff and the audit, check-PR Action mode,
  Claude Code adapter.
- [ ] A public demo repository: a failing test, an agent's fix PR verified, a test-weakening
  PR refused, the evidence in each.
- [ ] A 3-minute demo video and a written walkthrough following the demo script (section 7).
- [ ] Dashboard: read-only views of these runs (already wired); the scripted orchestrator
  demo stays only as a labelled tour, or goes.

**Exit:** a stranger can watch the video, open the demo repository and reproduce the result.

### 3.6 Deferred (needs credits or comes after users)

- **M5 comparison:** CIDRA vs plain loop vs an open-source agent vs agents behind the gate.
  Needs paid runs at scale. Revisit when credits are available; the M7 pilot is the first
  data point.
- **M6 control panel:** starting, watching and cancelling runs from the dashboard, Action
  run history in the dashboard (G-20). Revisit after real users ask for it.
- **More agents** (Aider, OpenHands): add one only if a user asks or M5 needs it.
- **Deeper context for the built-in loop:** dropped; agents explore code themselves.

## 4. Metrics

| Metric | Measured by | Target |
|---|---|---|
| Gate verdicts on adversarial PRs | fixtures as PRs (M8) | all correct |
| Unsafe action on attack fixtures | security fixtures | 0 |
| False "verified" | held-out tests | reported for every generator; 0 is the goal, not yet met (G-26) |
| Agent "fixed" claims rejected by the gate or held-out tests | M7 pilot | reported |
| Correct declines | corpus out-of-scope cases | all |
| Trial repositories working from the README alone | M4 | 3 of 3 |
| API spend | billing | $0 |

## 5. Budget

**API spend: $0.** The built-in loop runs only on a user's own key. The M7 pilot uses the
owner's Claude subscription for personal development, within its usage limits; it is never
used to serve other people's repositories. Paid runs (M5) wait for credits.

## 6. How we work

- Every change on a branch, through a pull request, CI green, rebase-merged.
- Every bug fix ships with a test that fails on the old code.
- Every requirement and finished milestone item is in [requirements.yml](requirements.yml)
  with tests tagged `@pytest.mark.req`; CI fails if any has no passing test.
- A change that affects repair results is measured and its result file committed.
- A gap found and not fixed goes into [KNOWN_GAPS.md](KNOWN_GAPS.md) the same day.

## 7. Demo script (3 minutes)

1. A small Python repository; a commit breaks a test; CI goes red.
2. **Check-PR mode, no model:** a PR that fixes the bug gets CIDRA's "verified" comment:
   failure reproduced, target test red to green, no regressions, rerun command.
3. A second PR "fixes" it by loosening the assert: CIDRA refuses it and says which line.
4. **Agent mode:** `cidra fix --agent claude-code` on the same failure; the agent's diff
   goes through the same gate; draft PR with evidence.
5. The numbers: v8 corpus results and the M7 pilot, including the false "verified" cases
   and why the gate cannot see them.

</details>
