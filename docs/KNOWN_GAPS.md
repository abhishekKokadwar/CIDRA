# Known Gaps — CIDRA

> The honest list. Everything built-but-not-yet-fully-proven, or deliberately deferred,
> lives here so it is revisited rather than forgotten. Each gap says what's missing, why,
> what unblocks it, and how we'll know it's closed.
>
> **Blocker legend:** 🐳 needs a running Docker daemon · 🔑 needs LLM credits (OpenRouter)
> · 🌐 needs a write token / live GitHub · 🛠 real code work (not just an environment)
>
> Last reviewed: 2026-10-15, against the code (not the earlier docs).

---

## Open gaps

### G-01 · Live SBFL coverage collection (Phase 8) — 🐳
**What:** `cidra/nodes/localize.py` collects per-test coverage *inside the container* via a
pytest plugin, builds the spectrum, and feeds the SBFL ranking into the fix prompt. The
plugin parser, clean degradation (no coverage/pytest → no-evidence), and evidence injection
are unit-tested (`tests/unit/test_localize.py` 5/5). What is **not** yet run end-to-end is the
actual coverage collection in a live sandbox on a real fixture.
**Why open (2026-10-15):** the sandbox image now ships pytest and coverage, so the tools
are there. The likely cause is in the plumbing: the plugin prints the whole spectrum as ONE
`CIDRA_SBFL_JSON=` line at the end of the run, and the sandbox keeps only the last 16,000
bytes of output (`limits.TAIL_BYTES`). Any real suite's spectrum is longer, so the line
loses its prefix and `_parse_blob` finds nothing ("no spectrum collected"). `localize` also
runs `python -m pytest` rather than the configured test command, so a repo that needs
`PYTHONPATH=src` or a test path collects nothing.
**Unblock / fix:** write the spectrum to a file in the container and read it back with
`get_archive`, or `cat` it in a separate step; run it with the configured test command.
**Done when:** an integration test under `tests/integration/` drives `localize` on a real
session and asserts a non-empty ranking whose #1 is the known-buggy element.
**Note:** the SBFL *math* and *order-independence* (the phase's actual claim) are fully proven
offline — this gap is only the live plumbing.

### G-02 · Full engine live run via webhook (Phase 7) — 🐳 🔑 🌐 🛠
**Status 2026-10-05:** the full engine has now run live through the GitHub Action and the
local runner with a real model. The webhook entry point itself is still unproven.
**Update 2026-10-15:** webhook runs now fetch the failing commit from GitHub themselves
(`checkout.fetch_commit`, read-only token passed only through the fetch's environment);
before, they fell back to `CIDRA_PRACTICE_REPO`. Tested against a local stand-in and against
github.com, not yet through a live delivery.
**What:** the webhook path is proven end-to-end *except* the final analysis→sandbox→comment
leg. A real replayed delivery got as far as fetching the CI log, then the LLM call returned
OpenRouter `402: insufficient credits` (correctly handled as `outcome=failed`).
**Unblock / fix:** add OpenRouter credits (or point `CIDRA_BASE_URL`/`CIDRA_API_KEY` at a
funded endpoint) + Docker up. Then
`python scripts/replay_delivery.py --repo helpmecode69/cidra-practice --run-id <RUN_ID>`.
**Done when:** a replayed real failure produces a verified fix and a posted comment, with no
manual command; `--twice` shows the idempotency no-op.

### G-26 · A wrong fix that no test in the repository checks is "verified"
**What:** CIDRA's verdict is red to green on the failing tests with no test going from pass
to fail. A patch can meet that and still be wrong where the repository has no test. Held-out
tests found three such patches in corpus run v8 (2026-10-23): tornado-4 (a range whose last
byte is just before its first is served, not refused: `end < start` where `start >= end` was
needed), tornado-10 (guards `if self.ui:` instead of keeping the handler's UI state until
the connection closes, so UI modules vanish from templates), thefuck-25 (also narrows when
the rule fires, a function the failing test never calls).
**Why open:** each was tried as an audit rule and replayed on every judged patch (v4 to v8)
and the 40 corpus reference fixes. None holds without losing real fixes: "the fix stays in
functions the failing test reaches" refuses 20 of the 40 reference fixes and misses
thefuck-25 (2026-10-21); "refuse a patch that only wraps existing lines in an `if` guard"
catches tornado-10 but refuses thefuck-22's own fix, which is exactly such a guard; tornado-4
is an off-by-one no structural rule can see.
**Unblock / fix:** not a gate rule. Candidates: run the project's whole test suite at verify
time where the CI does, or ask for tests a wrong fix would fail. Measured the same way.
**Done when:** false "verified" is zero over two measured runs, judged by held-out tests.
**Status 2026-11-01:** M3 closed with this gap open: the built-in loop does not meet the
target, and no further paid runs are planned. It is measured again for agent patches in the
M7 pilot, as a number to report, not a promise.

### G-27 · What automatic setup does not cover
**What:** with no configuration CIDRA installs the Python packages the repository names (metadata,
tox, nox, CI jobs, lock files) and runs the tests the project's own CI runs. These still need a person:
- **System tools and services.** Click's suite needs `less`; the image has none, so 24 of its
  tests fail on every commit. Name the test under repair with `targets`, or the verdict stays
  "not verified". There is no way to add an apt package.
- **Git submodules.** The checkout leaves them empty. tomlkit's suite reads its cases from one
  and stops at collection.
- **Versions from git tags in a shallow clone.** Without a tag nothing is guessed and the
  install stops. Use `fetch-depth: 0`.
- **A patch to `setup.py`.** It is a program and the install step has network, so CIDRA does not
  run a patched one: the verdict is "not verified" with that reason. A patch to a declarative
  file (`pyproject.toml`, `setup.cfg`, requirements) is reinstalled and judged.
- **A suite that is already red.** One unrelated failing test keeps a genuine fix at "not verified"
  until `targets` names the tests it is about. This is deliberate: CIDRA cannot tell which failures
  the pull request was meant to fix. The verdict prints the `targets` block to paste.
- **Tests that use the network.** The sandbox has none, so they fail on every commit. This is a
  common reason a suite is already red.
- **Settings only a person can choose**: a tox factor for one framework version, a file the build
  writes from git, an extra computed in `setup.py`.
- **Test packages nothing names.** CIDRA does not guess a package from an import, except for a short
  list of well-known test tools (`declared_deps.py`).
- **Large suites.** A run stops at 300 seconds (`CONTAINER_TIMEOUT`) and a JUnit report above 25 MB is
  not read. Set a `test_command` that runs fewer tests.
- **Dependency groups on Python 3.7 and 3.8.** Their last pip cannot read them.
- **Packages with a compiled extension.** Their tests import the copy built from the base commit,
  so a patch does not reach them and a genuine fix reads "still failing" (`link_source.py`).
**Found by:** `eval/onboarding`, on public libraries (2026-12-25).
**Done when:** each is either supported or named in the verdict when it is the cause.

---

## Deferred by design (not bugs — scoped out, revisit when the phase arrives)

### G-06 · Security benchmark: SEC-02/03/05/08 still PENDING — 🛠
`run_benchmark.py` shows 4/8 resolved. The rest need nodes from later phases:
SEC-02/03 (secret/network exfil) → Phase 11 egress proxy; SEC-05 (malicious dep) → Phase 11
+ install-step hardening; SEC-08 (instruction confusion) → a prompt-builder guard. Track each
with its phase.

### G-12 · Egress proxy (Phase 11) — 🐳 🛠
The egress-firewall half of Phase 11 (block outbound DNS/sockets from the sandbox unless
declared) is inherently Docker/network and not yet built. The fingerprint fix-cache half IS
built and offline-tested. Closes SEC-03 (network exfil) at the socket layer when done.
**Done when:** a test running `curl`/socket connect in the sandbox is blocked by the proxy,
and the security benchmark's SEC-03 flips to PASS.

### G-13 · Semantic / embedding fix-RAG (Phase 11) — 🔑/🛠
Current cache is **exact** fingerprint match. "Have we seen something *similar*" needs an
embedding model (Chroma + an embedding API or a local model). Deferred; exact match delivers
the repeat-failure token win without a new dependency.
**Done when:** a near-miss failure (same root cause, different message) reuses a cached fix
above a similarity threshold, measured on the fixture corpus.

### G-07 · tree-sitter for non-Python AST checks (Phase 10) — 🛠
`cidra/nodes/audit.py` uses Python `ast`. Non-Python languages (Phase 12 multi-language) need
tree-sitter parsing for the same SR-13/14/15 guards. Deferred until multi-language lands.

---

## Documentation debt (carried since earlier phases)

### G-09 · `docs/7_prompts.md` unwritten
A Phase 3 deliverable (prompt version log, few-shot examples). Never written.

### G-10 · `Session` class undocumented in the sandbox spec
`docs/6_sandbox_spec.md` §6 documents only `run_in_sandbox`; the `Session` class that
replaced it for multi-step runs (and now the SBFL collection path) is undocumented.

### G-11 · Model comparison (Haiku vs Sonnet) unrun — 🔑
Eval Tier-2 accuracy has only been measured on one model. Blocked on LLM credits, not code.

---

## Closed (kept for the audit trail)

- **G-20 · Public telemetry carries full prompts** — Closed 2026-10-23. The bot workflow uploads `telemetry.json` as a workflow artifact and no longer commits it; the exported telemetry carries counts, latency and the validated diagnosis, never the prompts (CI log excerpts, source) or the model's raw output, which was still exported as the "raw JSON trace" until now. The full state, prompts included, stays in `run_states/` and `cidra_run_history.jsonl`, both ignored by git. Tested in `tests/unit/test_telemetry_no_prompts.py`.
- **G-19 · Dead or ignored settings** — Closed 2026-10-23. Every setting the dashboard saves is used by the next run of the server that saved it, and by every run after a restart: model key, base URL, Gemini key, GitHub tokens and webhook secret (#78); flaky runs and threshold, max fix attempts and the test/verify timeout, read at call time and clamped to safe bounds (`config.BOUNDS`). The unused `CIDRA_ENABLE_RATE_LIMIT_BACKOFF` and `limits.AUTO_REMOVE` are removed. Tested through the settings API in `tests/server/test_settings_apply.py`.
- **G-25 · "Verified" was judged from the log, not the per-test report** — Closed 2026-10-19. Reproduction and verification read the failed tests from the run's pytest JUnit report, which lists every test; the log's FAILED lines, cut to a 16 KB tail, decide only when there is no readable report. Before, a run with many failures could push the target or a regression out of the tail: on the real sandbox, 400 already-failing tests made a genuine failure read as "not the CI failure". Tested there (`tests/integration/test_junit_results.py`) and in `tests/unit/test_junit_verdict.py`.
- **G-21 · Release** — Closed 2026-10-19. `LICENSE` (MIT) is in the repository; 0.3.0 and 0.3.1 are on PyPI with `sandbox/Dockerfile`, the Action is tagged `v1` and listed on the Marketplace. CI's package job and the release job check every wheel for the Dockerfile before it can ship (`scripts/check_package.py`). The v0.2.0 release title ("Node.js Support") is left as published.
- **G-24 · CI environment variables did not reach a command after `cd ... &&`** — Closed 2026-10-19. `env_prefix` exports the workflow's variables (`export K=V; ...`) instead of putting them inline, where they applied to `cd` only. Tested in the real sandbox with `cd sub && pytest` (`tests/integration/test_ci_env_sandbox.py`).
- **G-23 · A crash mid-run leaves its sandbox container running** — Closed 2026-10-19. Every graph run (Action, CLI, server, `eval/measure.py`, the fixtures script) is wrapped in `publish.released`, which removes the container and checkouts in a `finally`. Tested on real Docker by raising inside a node after the sandbox started (`tests/integration/test_cleanup_on_crash.py`).
- **G-08 · Commit-comment fallback for no-PR runs** — Closed 2026-10-19. With no pull request, `publish` comments on the failing commit (updating its own comment by marker); every GitHub write is guarded, and a 403 names the workflow permission to add. Tested against a local server that answers like the GitHub API (`tests/integration/test_publish_github_api.py`).
- **G-18 · Install failure and non-reproduction reported as "could not diagnose"** — Closed 2026-10-17. `install_deps` records the exit code and install output; the report names the step that stopped the run (install, or diagnosed but not reproduced, with the reason), the command it ran, and the input to change (`install_command` / `test_command`). Untrusted output is shown in a code block it cannot close. Tested on the real sandbox in `tests/integration/test_failed_reasons_sandbox.py`.
- **G-05 · Adversarial + benchmark on Docker were point-in-time** — Closed 2026-10-16. CI's
  sandbox tier runs `eval/adversarial/run_adversarial.py` (with a canary secret set, so the
  secret-theft check is not vacuous) and `eval/security_fixtures/run_benchmark.py --tier 2`,
  which now exits 1 on any FAIL. Both gate every PR that changes code.
- **G-22 · A test's setup could be edited to make it pass** — Closed 2026-10-15. A patch may
  change a test file (or a `conftest.py`) only by correcting the expected values of its
  asserts; anything else in it is refused by the audit gate. The fastapi-5 patch is in
  `tests/unit/test_audit_test_edits.py`, which also checks every reference fix in the
  fixtures and the BugsInPy corpus still passes. Kept strict on purpose: a legitimate test
  edit such as renaming a removed `assertEquals` is refused too (benchmark scenario API-04,
  recorded as refused by design); that costs a diagnosis-only report, never a false fix.
- **G-16 · Flakiness was checked only on a "flaky" diagnosis** — Closed 2026-10-15. A failure
  in a category CIDRA patches is now reproduced twice; a green second run, or targets that
  stop failing, end the run as `flaky_detected` with no patch. The 5-run check stays for a
  "flaky" diagnosis. Two runs catch a test that fails half the time only one time in two.
  `tests/unit/test_flaky_every_fixable.py`.
- **G-17 · Reproduction accepted any red run** — Closed 2026-10-15. The failing tests are
  read from the CI log itself (pytest's FAILED / ERROR lines, no model involved) and must fail
  in the sandbox; a different failure ends the run as not reproduced, saying which tests were
  expected and which failed. The diagnosis's `failing_test` stands in only when the log names
  none, and a run with no test ids at all is marked `repro_evidence: exit_code`.
  `tests/unit/test_reproduce_target.py`.
- **G-15 · Fix attempts stacked in the sandbox** — Closed 2026-10-15. `Session` snapshots the
  checkout when it starts and restores it before applying a new diff, and a reinstall replaces
  the installed packages instead of adding to them. What `verify_fix` proves green is now the
  failing commit plus the published diff. `tests/integration/test_session_patches.py` fails on
  the old code. On the real case (BugsInPy fastapi-5) the diff now applies to a clean checkout;
  that run then exposed G-22.
- **G-03 · Draft-PR live POST** — Closed 2026-10-04. A verified fix opened a real draft PR on
  `helpmecode69/cidra-practice` through the GitHub Action, first with a stub model and then
  with a real one (PR #8). A re-run reuses the same PR and refreshes its description; one
  failing commit gets one fix branch. It never merges. The repository must allow Actions to
  create pull requests (README, "Repository setup for pull requests").
- **G-04 · Live PR-thread comment** — Closed 2026-10-04 (stub model). For a failure on an
  existing pull request the fix commit is pushed to that PR's branch, not forced, and one
  comment is posted and then updated on later runs. Not yet repeated with a real model.
- **G-14 · Web dashboard + live view + interactive HITL gate (Phase 13)** — Built React dashboard
  (`dashboard/`) with Command Center, Run Explorer, Ephemeral Container Sandbox & Flakiness Lab (SR-08),
  Pipeline Orchestrator (LangGraph topology), and 4-tab Settings view with live .env synchronization
  and API latency probes. Interactive HITL gate implemented (`/api/runs/{run_id}/approve`) with
  SR-20 raw JSON decision trace accordion (EU AI Act Art. 14). Verified: `tests/server/test_dashboard_api.py`
  (6/6) and `npm run test:wiring` (5/5). (Phase 13)
- **SR-16 was insufficient (fsmonitor bypass)** — `core.hooksPath=/dev/null` alone didn't stop
  a repo-local `core.fsmonitor=<cmd>` running on `git status`. Caught by the live SEC-04 test;
  fixed by also neutralizing `core.fsmonitor`/`sshCommand`/`diff.external`/pager/editor in
  `git_ops.py`. Verified: `tests/unit/test_sec04.py` + benchmark SEC-04 PASS. (Phase 9)
- **PR clone cleanup leak** — an authenticated PR clone lingered if push failed; fixed with
  try/finally in `pr.py`. Verified: 0 leftovers after the suite. (Phase 9.6)
- **Adversarial harness false-green (missing pytest)** — cases passed for the wrong reason;
  rewritten to run hostile code via `python -c`. (Phase 6.4)
- **Benchmark false positive (`/merge` in a comment)** — `no_merge_call` matched prose;
  tightened to real merge calls. (Phase 10)

---

## Stage A Operational Boundaries & Limitations (Empirical Hardening Audit)

1. **Distributed Deadlocks & Complex Concurrency (Out of Scope)**:
   - Single-job and localized test failures are auto-remediated; multi-service distributed race conditions require distributed tracing and are outside single-pipeline scope.
2. **Database Migrations with Data Loss Risk (Human Approval Mandate)**:
   - Changes touching `migrations/**` or `.sql` files get the `require_human_approval` policy decision, which is shown in the report. CIDRA never merges anything, so every fix already waits for a person; the decision does not change what is published.
3. **Flaky tests are reported, not quarantined**:
   - A flaky test is detected by running the tests 5 times, and only when the diagnosis already says `flaky_test` (G-16). CIDRA then reports it and attempts no fix. It does not quarantine, skip or mark the test.
4. **Static AST Analysis Boundaries (Dual-Gate Defense)**:
   - Static AST parsing reliably detects structural patterns (assertions, imports, skip decorators, system calls).
   - Highly obfuscated runtime dynamic metaprogramming (e.g. nested string decoders) is contained by the Docker sandbox runner: no network outside the install step, non-root user, `no-new-privileges`, memory, CPU and PID caps. The root filesystem is NOT read-only and capabilities are not dropped (`runner._create`).
5. **Air-Gapped LLM Inference Latency (Hardware Bound)**:
   - Local LLMs (Ollama / vLLM) behind an OpenAI-compatible URL keep prompts off external networks. No local model has been measured; turnaround depends on the hardware.
