<div align="center">

<p align="center">
  <img src="https://raw.githubusercontent.com/abhishekKokadwar/CIDRA/main/cidra/static/cidra_logo.png" alt="CIDRA Logo" width="440" />
</p>

**Continuous Integration Debugging and Repair Agent**

*Checks that a pull request really fixes a failing test: it reproduces the failure, audits the patch and reruns the tests in an isolated Docker sandbox, with no model key. With your own model, it can also write the fix.*

[![PyPI version](https://img.shields.io/badge/pypi-v0.3.2-blue.svg)](https://pypi.org/project/cidra/)
[![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13%20%7C%203.14-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Docker Security](https://img.shields.io/badge/sandbox-network--isolated-green.svg)](#7-hardened-sandbox--threat-model-adv-01adv-08)
[![CI](https://github.com/abhishekKokadwar/CIDRA/actions/workflows/test-cidra.yml/badge.svg)](https://github.com/abhishekKokadwar/CIDRA/actions/workflows/test-cidra.yml)
[![Dashboard](https://img.shields.io/badge/dashboard-react%20%2B%20vite-61dafb.svg)](#3-interactive-web-dashboard--hitl-gate)
[![Live Demo](https://img.shields.io/badge/live%20demo-cidra.vercel.app-2ea043.svg)](https://cidra.vercel.app)

<p align="center">
  <a href="#1-core-philosophy--the-triad-of-trust">Philosophy</a> •
  <a href="#2-langgraph-architecture--workflow">Architecture</a> •
  <a href="#3-interactive-web-dashboard--hitl-gate">Dashboard</a> •
  <a href="#quick-start">Quick Start</a> •
  <a href="#5-github-actions-integration">CI Integration</a> •
  <a href="#6-one-model-one-optional-fallback">LLM Fallback</a> •
  <a href="#7-hardened-sandbox--threat-model-adv-01adv-08">Threat Model</a> •
  <a href="#8-testing--verification-suite">Tests</a> •
  <a href="#9-repository-structure--development">Development</a>
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/abhishekKokadwar/CIDRA/main/cidra/static/cidra-demo.svg" alt="CIDRA Terminal Execution Preview" width="820" />
</p>

---

</div>

## Quick start

A developer opens a pull request that claims to fix a failing test. CIDRA reproduces the failure on the base commit, checks the patch, and reruns the tests in isolation. The pull request gets a verdict with the evidence and a command to reproduce it. No model key is needed.

Use this supervised beta on Python repositories tested with pytest. Start with an advisory check and have a reviewer read the evidence before merging.

### 1. Add the check to your pull requests

Copy [the example workflow](examples/cidra-check.yml) to `.github/workflows/cidra-check.yml` or paste the YAML below.

```yaml
name: CIDRA check
on: pull_request
jobs:
  check:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      pull-requests: write       # post the verdict
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1   # v7.0.1
        with:
          fetch-depth: 0         # the base commit is needed too
          persist-credentials: false
      - uses: abhishekKokadwar/CIDRA@2cf3f03f77ca26f54a906038ba45b6c9f091fc7e   # supervised beta
        with:
          mode: check-pr
```

Open a pull request whose base has a failing test. CIDRA updates its comment on each push and writes the verdict to the job summary. The job fails unless the fix verifies. A PR against a green base is expected to fail this check, so leave it optional for general development.

CIDRA installs from `requirements.txt` or the Python package and runs `pytest -q`. If your CI uses a different setup, set [`install_command` and `test_command`](#install-and-test-commands) under `with`. Use one pip install command. CIDRA supplies `--target` and runs tests without network access.

### 2. Read the verdict

| Verdict | What it means |
|---|---|
| ✅ **Verified by CIDRA** | The diff passed the audit, CIDRA reproduced each target on the base, and the patch resolved those failures without introducing a new one in the checks run. |
| ⛔ **Refused by CIDRA's audit gate** | CIDRA stopped before running the diff. Read the named rule and edit. For example, restore a weakened assertion and fix the implementation. |
| ❌ **Not verified by CIDRA** | Check the named test and its before/after row. A target may still fail, be skipped or be absent from JUnit. A new failure, insufficient evidence, an empty diff or a patch that cannot apply also blocks verification. |
| ⚠️ **Not checked**: could not reproduce the failure | Check the base SHA, pytest selection and environment. CIDRA could not identify the failure or reproduce every requested target. |
| ⚠️ **Not checked**: could not run the check | The sandbox could not be set up, for example because the install failed. The comment shows the error. |

**What "verified" means, and what it does not.** By default, every failure on the base is a target. When you name specific targets, unrelated pre-existing failures can remain. A verified verdict does not guarantee the fix is correct beyond what your tests check.

Expand **Evidence** to inspect the commit, sandbox image, commands and available test results. Look for **failed → passed** on each named target and check for regressions. For a module collection error, look for passing cases from that module after the patch. A focused run covers only the selected tests.

### 3. Rerun or investigate a verdict locally

Use Git, Docker and a fresh Python 3.11 virtual environment outside the CIDRA checkout. Activate it, install the same commit the Action pins and build its sandbox image. The PyPI 0.3.1 release lacks `check-pr`.

```bash
pip install "cidra @ git+https://github.com/abhishekKokadwar/CIDRA@2cf3f03f77ca26f54a906038ba45b6c9f091fc7e"
docker build -t cidra-sandbox:base "$(python -c 'import cidra, os; print(os.path.join(os.path.dirname(cidra.__file__), "sandbox"))')"
```

Then, in your repository, check a branch against the failing commit the same way the Action does:

```bash
cidra check-pr --base main --head my-fix-branch
```

Replace the branch names with your local refs. To require a particular failure, append `--target tests/test_calc.py::test_add` using your pytest node ID. Repeat `--target` for each required failure. Each must fail on the base and pass after the patch.

To replay a PR verdict, save its diff with `gh pr diff 42 > fix.diff` (replace 42 with the PR number). Run the exact `cidra verify` command from **Evidence** at the repository root. Review the install and test commands first. For a local branch with a failing `main` and a test named `test_add` in `test_calc.py`, the equivalent steps are

```bash
git diff main...my-fix-branch > fix.diff
cidra verify --sha main --patch fix.diff --target test_calc.py::test_add
```

Dependency installation runs in a separate container with network access. The test container runs offline. Keep credentials out of install and test commands because they appear in the evidence. For fork PRs, read the job summary if the read-only token prevents comments.

If installation fails, compare the recorded command with your CI setup. Locally, set `CIDRA_INSTALL_COMMAND` and `CIDRA_TEST_COMMAND` before running `check-pr`. For example, a project with a `test` extra can use `export CIDRA_INSTALL_COMMAND="pip install --quiet '.[test]'"`.

The sandbox excludes `.git`, so CIDRA takes a setuptools-scm version from the nearest git tag. If there is no tag, supply the known version. For version 1.2.3, use `SETUPTOOLS_SCM_PRETEND_VERSION=1.2.3 pip install --quiet .` as the install command. Keep the project's required extras and avoid guessing a version if it affects behavior.

---

## 1. Core Philosophy & The Triad of Trust

Most "AI repair" tools blindly guess fixes, hallucinate green test outcomes, and dump untested diffs directly into pull requests.

**CIDRA is built on an adversarial foundation**: it assumes LLMs will hallucinate, dependencies may carry supply-chain attacks, and tests can be non-deterministic. Every action is gated by the **Triad of Trust**:

```mermaid
flowchart TD
    subgraph Triad["THE TRIAD OF TRUST"]
        direction TB
        V["<b>VERIFY</b><br/>Red ➔ Patch ➔ Green<br/><i>Zero False Claims</i>"]
        D["<b>DECLARE</b><br/>Explicit Taxonomies<br/><i>0 Calls on Flaky Tests</i>"]
        C["<b>CONFINE</b><br/>Zero-Network Container<br/><i>AST Gate & Hardened Sandbox</i>"]
    end
    
    style Triad fill:#0d1117,stroke:#388bfd,stroke-width:2px,color:#58a6ff
    style V fill:#161b22,stroke:#2ea043,stroke-width:2px,color:#e6edf3
    style D fill:#161b22,stroke:#1f6feb,stroke-width:2px,color:#e6edf3
    style C fill:#161b22,stroke:#da3633,stroke-width:2px,color:#e6edf3
```

1. **Verify (Zero False Claims)**: CIDRA **never** claims a bug is fixed unless it reproduces the failure **red** inside an isolated Docker sandbox, applies the candidate patch, and re-executes the test suite to observe a clean **green** exit code. If a patch fails to apply or the tests remain red, the patch is discarded.
2. **Declare (Honest Failure Taxonomies)**: Rather than burning LLM tokens trying to fix environmental outages, flaky network calls, or invalid test configurations, CIDRA classifies root causes into formal categories. If an error is flaky, it declares `flaky_detected` and stops with **0 LLM fix attempts**.
3. **Confine (Zero-Trust Blast Radius)**: LLM generated code is treated as hostile by default. Patches pass through a static audit gate (blocking process execution, dynamic code evaluation, socket use, and edits that weaken or delete tests) before entering a network-disabled, non-root, PID-capped container.

---

## 2. LangGraph Architecture & Workflow

CIDRA orchestrates a 20-node cyclic state graph built on **LangGraph**. The workflow decouples log analysis from code generation and isolates untrusted operations into discrete state transitions.

### Runtime architecture

<p align="center">
  <img src="https://raw.githubusercontent.com/abhishekKokadwar/CIDRA/main/docs/assets/cidra-runtime-architecture.png" alt="CIDRA runtime architecture: GitHub webhook, repair engine, BYOK LLM gateway, patch audit gate, and the Docker sandbox across three trust zones" width="920" />
</p>

The main way to run CIDRA is the GitHub Action (`cidra action`): a failed `workflow_run` starts it on the runner, with the failing commit checked out. `cidra fix` runs the same engine on a local checkout. The engine calls your own LLM provider (**BYOK**: any OpenAI-compatible endpoint via `CIDRA_API_KEY` + `CIDRA_BASE_URL`), gates every diff through the patch audit, and executes repo code only inside Docker containers (network on only for the dependency install). The webhook receiver (`cidra dashboard` / the FastAPI server) verifies the HMAC, claims an idempotency key, and fetches the failing commit from GitHub with the read-only token. The token is passed to that one fetch through its environment, so it is never written to disk or seen by the sandbox. A live webhook run has not yet been tested end to end ([KNOWN_GAPS G-02](docs/KNOWN_GAPS.md)). Full detail: [docs/4_architecture.md](docs/4_architecture.md).

### Repair workflow

```mermaid
flowchart TD
    A(["CI failure: Action / CLI / webhook"]) --> B["fetch_log + isolate_error"]
    B --> C["analyze (LLM): category + evidence"]
    C --> D{"Usable diagnosis?<br/>Policy allows it?"}
    D -- "No (2 tries) / refused" --> R
    D -- "Yes" --> E["checkout_commit → sandbox → install_deps"]
    E --> F{"Diagnosis says flaky?"}
    F -- "Yes" --> G["run tests 5 times"]
    G -- "mixed pass/fail" --> I(["flaky_detected"])
    G -- "all fail" --> H
    F -- "No" --> H["reproduce_once: is it red?"]
    H -- "not red / runner error" --> R
    H -- "red" --> J["localize (SBFL, best-effort)"]
    J --> K{"Fixable category?<br/>missing_dependency / assertion_error"}
    K -- "No" --> R
    K -- "Yes, fix cached" --> L
    K -- "Yes" --> M["generate_fix (LLM): text edits, CIDRA builds the diff"]
    M --> L{"Patch audit gate"}
    L -- "Rejected" --> R
    L -- "Passed" --> N["apply_patch + verify_fix"]
    N -- "Still red, attempts < 3" --> M
    N -- "Still red, 3 attempts" --> R
    N -- "Green" --> R["compose_report → publish"]
    R --> T(["verified_fix / diagnosis_only / failed:<br/>job summary, draft PR or PR comment"])

    style A fill:#161b22,stroke:#58a6ff,stroke-width:2px,color:#e6edf3
    style D fill:#161b22,stroke:#d29922,stroke-width:2px,color:#e6edf3
    style F fill:#161b22,stroke:#d29922,stroke-width:2px,color:#e6edf3
    style K fill:#161b22,stroke:#d29922,stroke-width:2px,color:#e6edf3
    style L fill:#161b22,stroke:#d29922,stroke-width:2px,color:#e6edf3
    style I fill:#21262d,stroke:#f85149,stroke-width:2px,color:#f85149
    style T fill:#21262d,stroke:#2ea043,stroke-width:2px,color:#3fb950
```

### Key Engineering Innovations

- **Verified or nothing**: only two failure classes are patched, `missing_dependency` and `assertion_error` (an assert whose log prints both values). Everything else (`env_config_error`, `unknown`, flaky) ends as a diagnosis with no patch. A patch is reported as a fix only when the tests the CI log names failed in the sandbox before it, pass with it applied, and no test that passed before it now fails. Tests that were already failing for another reason may stay red; the report lists them.
- **Spectrum-Based Fault Localization (SBFL)**: In [cidra/nodes/sbfl.py](cidra/nodes/sbfl.py), CIDRA computes **Ochiai** and **Tarantula** suspiciousness scores from per-test coverage and adds the ranking to the fix prompt. It is best-effort: when no spectrum is collected the fix runs without it, and no live run has collected one yet ([KNOWN_GAPS G-01](docs/KNOWN_GAPS.md)).
- **Flakiness Detection (SR-08)**: when the diagnosis says `flaky_test`, CIDRA runs the tests 5 times in the sandbox. Mixed pass/fail ends the run as `flaky_detected` with no fix attempted; all-fail continues as an ordinary failure. A failure CIDRA would patch is reproduced twice, and a test that passes on the second run is treated the same way. Two runs catch an intermittent test often, not always.
- **Static Patch Audit Gate**: Every patch is checked before it reaches the sandbox ([cidra/nodes/audit.py](cidra/nodes/audit.py)). The gate matches patterns on the added lines and uses Python's `ast` to count assertions and to read the failing test's expected values. It rejects `os.system`/`os.popen`, `subprocess`, `socket`, `eval`/`exec`, dynamic imports, unsafe deserialization, any change that deletes, skips or weakens a test or touches CI config, any edit to a test file other than correcting an assert's expected value, a new module named after the missing dependency (a stand-in), and `if <test input>: return <expected value>` special cases. A rejected patch ends the run as `diagnosis_only`; it is not retried. It does not block a plain `import os`; the no-network, non-root sandbox is what contains code the gate does not catch.
- **Fix Cache**: a verified diff is stored in `cidra_fix_cache.json` under a fingerprint of the error. The same failure again skips the fix-generation call (the diagnosis call still runs), and the cached diff is still audited and re-verified in the sandbox. The cache is a local file: in GitHub Actions it is lost with the runner unless you persist it yourself.

---

## 3. Interactive Web Dashboard & HITL Gate

CIDRA includes a reactive web dashboard built with React, Vite, and custom CSS design tokens. It provides real-time visibility into the repair pipeline and a **Human-In-The-Loop (HITL)** approval gate.

- **🌐 Live Cloud Dashboard (Mobile & Desktop)**: [https://cidra.vercel.app](https://cidra.vercel.app) *(accessible anywhere without installation)*
- **💻 Local Dashboard (CLI)**:
```bash
# Launch the dashboard locally (automatically opens in your browser)
cidra dashboard
```

It shows the runs recorded in the directory you start it from (`cidra_run_history.jsonl`) and edits that directory's `.env`. The hosted dashboard above shows sample data.

### Dashboard Capabilities

1. **Command Center**: Real-time KPI counters tracking mean time to recovery (MTTR), repair success rate, token consumption, and system health status.
2. **Run Explorer**: Complete trace inspector displaying step-by-step state transitions, raw CI terminal logs, and syntax-highlighted unified diffs.
3. **Visual Orchestrator**: A diagram of the LangGraph topology with an animated walkthrough. It is illustrative and does not follow a live run.
4. **4-Tab Configuration Manager**:
   - **API Keys**: Configure the primary model key, the Gemini fallback key and GitHub PAT credentials with **one-click live round-trip latency probes**.
   - **Model Chain**: Configure analysis models, fix models, and base URLs.
   - **Flakiness & Sandbox**: Flaky-run count, container timeout and retry limit. The fields can be edited and are saved to `.env`, but the engine does not read them: it uses the constants in `cidra/config.py` and `cidra/sandbox/limits.py` (5 runs, 3 fix attempts, 300 s per test run).
   - **Runtime Status**: View active paths, worktree directories, and SQLite database connectivity.
5. **HITL (Human-in-the-Loop) Review**: Inspect candidate diffs and the verification result, and record an approval. CIDRA never merges: merging the draft pull request is done by a person on GitHub.

---

## 4. Installation & Local Use

### Option A: Standard PyPI Installation (Recommended)

CIDRA is distributed as a lightweight, pre-packaged Python wheel bundling the compiled web dashboard.

```bash
# Install CIDRA via pip
pip install cidra

# Bring your own key: any OpenAI-compatible endpoint
export CIDRA_API_KEY="..."
export CIDRA_BASE_URL="https://openrouter.ai/api/v1"
export CIDRA_MODEL_ANALYZE="<model id>"
export CIDRA_MODEL_FIX="<model id>"

# Launch the visual dashboard
cidra dashboard
```

### Option B: Local Repository Repair

To diagnose and repair a failing codebase locally without pushing to GitHub:

```bash
# Ensure local Docker daemon is running, then build the sandbox container.
# From a clone:
docker build -t cidra-sandbox:base -f cidra/sandbox/Dockerfile cidra/sandbox
# From a pip install (the Dockerfile ships inside the package):
docker build -t cidra-sandbox:base "$(python -c 'import cidra, os; print(os.path.join(os.path.dirname(cidra.__file__), "sandbox"))')"

# That image runs Python 3.11. If the repository's workflow (actions/setup-python or
# setup-uv), .python-version file or requires-python asks for another version from 3.7
# to 3.14, CIDRA builds a matching image on first use, which takes about a minute.

# Run CIDRA against your local repository
cidra fix
```

`cidra fix` repairs the last commit (`HEAD`), not uncommitted changes; it warns if there are any. Every step runs in Docker, including the first test run that produces the failure log, so the repository's code never runs on your machine. It never pushes or comments.

To check a fix CIDRA proposed without trusting its report, rerun the verification yourself. The evidence block of every report with a patch prints this command with the run's own values:

```bash
gh pr diff <number> > fix.diff
cidra verify --sha <failing commit> --patch fix.diff --target tests/test_calc.py::test_add
```

It works for any fix, whoever wrote it: a coding agent, a person or CIDRA. The diff can also come from stdin (`gh pr diff <number> | cidra verify --patch - ...`) or a branch (`--branch <name>`, diffed against `--sha`).

It first runs the audit gate, which refuses a diff that weakens the failing test or silences an error, before running anything. Then it reproduces the failure in the sandbox, applies the patch to a clean copy, reruns the tests and prints each test before and after. It exits 0 only when the targets go from failing to passing and no test that passed now fails. It needs no model and no key.

### Option C: Terminal User Interface (Rich TUI)

If you are working in a headless server environment without a browser:

```bash
python -m cidra.tui
```

---

## 5. GitHub Actions Integration

The action has two modes. `check-pr` checks a fix pull request with no model and no key: that is the [quick start](#quick-start). `fix`, the default, runs when your CI fails: it reproduces the failure, posts a diagnosis and, with PR creation on, opens a draft pull request with a fix only after the fix passes the tests in the sandbox. Fix mode needs your model provider's key.

### Repair a failed run (`.github/workflows/cidra.yml`)

1. Add your model provider's API key as a repository secret named `CIDRA_API_KEY` (Settings → Secrets and variables → Actions). Any OpenAI-compatible endpoint works; the [measured results](#measured-results) use `claude-haiku-4-5`.
2. Add the workflow:

   ```yaml
   name: CIDRA
   on:
     workflow_run:
       workflows: ["CI"]          # the name of the workflow that runs your tests
       types: [completed]
   jobs:
     repair:
       if: github.event.workflow_run.conclusion == 'failure'
       runs-on: ubuntu-latest
       permissions:
         contents: write          # comment on the failing commit, push a fix branch
         pull-requests: write     # comment on or open a pull request
         actions: read            # read the failed run's log
       steps:
         - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1   # v7.0.1
           with:
             ref: ${{ github.event.workflow_run.head_sha }}
             persist-credentials: false
         - uses: abhishekKokadwar/CIDRA@v1
           with:
             api_key: ${{ secrets.CIDRA_API_KEY }}
             base_url: https://api.anthropic.com/v1/
             model_analyze: claude-haiku-4-5
             model_fix: claude-haiku-4-5
             enable_pr_creation: 'true'   # leave out for a diagnosis only
   ```

3. Commit it to the default branch (GitHub only runs `workflow_run` workflows from there), then push a commit that fails CI.

The report appears on the pull request, or on the failing commit when there is none, and in the run's job summary. For the draft PR, also turn on Settings → Actions → General → "Allow GitHub Actions to create and approve pull requests".

### Dual-Token Security Architecture

To protect production branches from compromised dependencies or malicious PRs:
- **`CIDRA_GITHUB_TOKEN_RO`** (`github_token_ro`): read-only token used to fetch workflow run logs and commit metadata. Optional: when it is not set, the write token is used for reads too.
- **`CIDRA_GITHUB_TOKEN`** (`github_token`): write token used only to comment, push verified fix branches and open draft PRs. Defaults to the job's `GITHUB_TOKEN`.

### Install and test commands

Unless told otherwise, CIDRA reads how the repository tests itself. It runs `pytest -q`, limited to the folders and marker that the project's tox, nox, Hatch, PDM and CI commands all name, with the literal variables that tox and the workflow set. The verdict's **Evidence** shows the exact commands.

| The repository has | The sandbox installs |
|---|---|
| `requirements.txt` | It, plus the test requirement files beside it, and the project itself when it is a package. |
| `pyproject.toml` or `setup.py` | The package, with its `test`, `tests`, `testing` or `dev` extra, else the dependency group of that name (Python 3.9 or newer). |
| Test packages named somewhere else | Those too. CIDRA reads tox, nox, the CI job that runs pytest, Poetry, PDM, uv, Hatch and Pipenv tables, `setup.cfg`, `setup.py` and test requirement files. |
| A lock file (`uv.lock`, `poetry.lock`, `pdm.lock`, `pylock.toml`, `Pipfile.lock`) | The locked versions first. If they do not install, the newest allowed ones. |
| A uv project with no build system | Its dependencies and that group. The project is imported from the source tree. |
| A version kept in git tags (setuptools-scm, hatch-vcs, poetry-dynamic-versioning, PDM, pbr and others) | As above, with the version from the nearest tag. This needs `fetch-depth: 0`. With no tag, the install stops and says what to set. |
| None of these | The test packages it can recognise, if any. |

CIDRA parses these files and never runs them to find packages. Only a plain package name with a version range is accepted: an index, a URL or an option is ignored. **Evidence** in the verdict lists each package found this way and the file that named it. One test package that cannot be installed is left out and named there too.

When the setup is not enough, the verdict says what to set: the module pytest could not import, or a `targets` block to paste when the fix works and only other tests stay red. The block lists the tests the patch turned green, so check that they are the ones it was meant to fix.

This describes `main`. The commit the [quick start](#quick-start) pins does not read tox, nox, CI jobs or lock files yet.

If your repository does it differently, set the commands. With the composite action they are the `install_command` and `test_command` inputs; with `cidra action` they are `CIDRA_INSTALL_COMMAND` and `CIDRA_TEST_COMMAND`. CIDRA installs Python packages only: a test that needs a system tool, a database, a git submodule or the network fails in the sandbox.

- **Install** runs with network, in a throwaway container, and must be a single `pip install` of the dependencies: CIDRA appends `--target` to it. Tests import the project from the source tree: when the install puts the project itself in the sandbox (as the default does for `pyproject.toml`), CIDRA points that copy back at the source, so a patch is what runs. Examples: `pip install --quiet -r requirements-dev.txt`, `pip install --quiet pytest httpx`.
- **Test** runs with no network. Put `2>&1` at the end so the log CIDRA reads includes errors. For a `src/` layout: `PYTHONPATH=src pytest -q 2>&1`.

### Name the tests a pull request fixes

In `check-pr` mode every test that fails on the base must pass. If some of them fail for another reason, name the ones your pull request is about, one pytest node ID per line. The others may then stay red, and the evidence still lists them.

```yaml
        with:
          mode: check-pr
          targets: |
            tests/test_calc.py::test_add
```

### Repository setup for pull requests

- **Never run the failing commit's code on the runner.** A `workflow_run` job has the repository's secrets, even when the failure came from a fork's pull request. CIDRA only copies that code into the sandbox, which has no secrets and no network outside the install step. Do not add steps that install or test it on the runner.
- **Allow Actions to open pull requests.** In the repository: Settings → Actions → General → "Allow GitHub Actions to create and approve pull requests". Without it GitHub returns 403: the fix branch is pushed but no PR is opened.
- **Who opens the pull request.** With the built-in `GITHUB_TOKEN` (the default, no setup) the fix PR is opened by `github-actions[bot]` and the fix commit is authored by `CIDRA`. This is the recommended setup: no personal credential is involved.
- **CI on CIDRA's pull requests.** GitHub does not start workflows for a PR opened with the built-in `GITHUB_TOKEN`, so the fix PR shows no checks until a person pushes to it or re-opens it. The fix has already been verified in the sandbox. To get checks automatically, pass a GitHub App installation token as `github_token`; the PR is then opened by that app's bot. A personal access token also works, but the PR then appears to come from that person, so it is not recommended.
- **Where the PR goes.** A fix for a failure on a branch push is opened as a draft PR against that branch. A fix for a failure on an existing pull request is pushed to that PR's branch, and is never force-pushed.
- **Every run leaves a job summary** on the Actions run page with the diagnosis, whatever the outcome. The job fails when the outcome is `failed`: no log, no usable diagnosis, no sandbox, dependencies that did not install, or a failure that did not reproduce in the sandbox. In the last two cases the summary currently says "could not produce a usable diagnosis" even though a diagnosis was made; check the install and test commands first.
- **Without a pull request** (a failure on a branch push with PR creation off, or a run that ends without a fix) CIDRA comments on the failing commit, updating its own comment on a rerun, and writes the job summary.
- **If GitHub refuses a write** (a 403), the run still finishes; the log and the job summary say which `permissions:` the workflow job needs (`contents: write` to comment on a commit, `pull-requests: write` to comment on a PR, both to open one).

---

## 6. One Model, One Optional Fallback

CIDRA is bring-your-own-key: one key, one OpenAI-compatible endpoint, the models you choose. Each call is tried up to 3 times (a 65-second back-off on a rate limit). If it still fails and `GEMINI_API_KEY` is set, the same call is tried once more on Gemini (`CIDRA_FALLBACK_MODEL`, default `gemini-3.5-flash`), unless the primary endpoint already is Gemini. Without that key there is no fallback. Fallback calls count against the same per-run caps (`CIDRA_MAX_LLM_CALLS`, `CIDRA_MAX_LLM_TOKENS`).

### Configuration Environment Variables (`.env`)

Copy [.env.example](.env.example) to `.env` to configure your environment:

| Variable | Description | Default |
|---|---|---|
| `CIDRA_API_KEY` | Key for the primary endpoint | *Required* |
| `CIDRA_BASE_URL` | Primary OpenAI-compatible endpoint | `https://generativelanguage.googleapis.com/v1beta/openai/` |
| `CIDRA_MODEL_ANALYZE` | Model ID for root cause analysis | `gemini-3.5-flash` |
| `CIDRA_MODEL_FIX` | Model ID for patch generation | `gemini-3.5-flash` |
| `GEMINI_API_KEY` | Key for the one fallback, Gemini, used when the primary call fails | *Optional* |
| `CIDRA_FALLBACK_MODEL` | Gemini model for the fallback | `gemini-3.5-flash` |
| `CIDRA_GITHUB_TOKEN` | GitHub token with branch and PR write permissions | *Optional (for PRs)* |
| `CIDRA_GITHUB_TOKEN_RO` | Read-only GitHub token for CI logs | *Optional (falls back to the write token)* |
| `CIDRA_ENABLE_PR_CREATION` | Open a draft PR for a verified fix | `false` |
| `CIDRA_MAX_LLM_CALLS` | Most model requests one run may make (retries and fallbacks included) | `8` |
| `CIDRA_MAX_LLM_TOKENS` | Most tokens one run may spend | `40000` |
| `CIDRA_PRICE_IN` / `CIDRA_PRICE_OUT` | Your price per million prompt / completion tokens, for the cost line in reports. Unset: a list price for a model CIDRA knows (`claude-haiku-4-5`), else no cost | *Optional* |
| `CIDRA_INSTALL_COMMAND` | One `pip install` of the dependencies, run in the sandbox (`--target` is appended) | detected: requirements files, else `pyproject.toml` / `setup.py` |
| `CIDRA_TEST_COMMAND` | Test command, run in the sandbox with no network | `pytest -q 2>&1` |
| `CIDRA_WEBHOOK_SECRET` | HMAC SHA256 secret for webhook validation | *Optional (for webhook)* |
| `CIDRA_DASHBOARD_TOKEN` | Token for the dashboard and its API; required to serve it on a non-loopback host. `cidra dashboard` prints a link that carries it (`/#token=...`) | *Optional* |
| `CIDRA_ENV_FILE` | The `.env` CIDRA reads and the dashboard's Settings page writes. Default: `.env` in the directory CIDRA runs from | *Optional* |
| `CIDRA_AUDIT_SIGNING_KEY` | Key that signs the audit manifest; without it the manifest is unsigned | *Optional* |

The flaky-run count (5), the fix-attempt limit (3) and the sandbox timeouts (300 s per test run) are constants in [cidra/config.py](cidra/config.py) and [cidra/sandbox/limits.py](cidra/sandbox/limits.py), not environment settings.

---

## 7. Hardened Sandbox & Threat Model (ADV-01..ADV-08)

The Docker sandbox ([cidra/sandbox/runner.py](cidra/sandbox/runner.py)) is CIDRA's highest blast-radius component. Its isolation boundaries are hardcoded into the runner architecture and cannot be overridden by callers.

```mermaid
flowchart TD
    subgraph Host["Host Operating System (Protected Zone)"]
        H1["Host Secrets & Environment<br/><i>Zero Leakage (ADV-02)</i>"]
        H2["Host Docker Daemon<br/><i>Socket NEVER Mounted (ADV-01)</i>"]
    end
    
    subgraph Sandbox["Hardened Docker Sandbox (Untrusted Execution)"]
        direction TB
        S1["<b>Static Patch Audit Gate (ADV-07)</b><br/>Pre-execution pattern checks"]
        S2["<b>Network Isolation (ADV-03)</b><br/>network_mode='none' during test/verify"]
        S3["<b>User & PID Caps (ADV-04 & ADV-06)</b><br/>UID 1000 (non-root) & pids_limit=256"]
        S4["<b>Resource Limits (ADV-05 & ADV-08)</b><br/>2GB RAM, 1.0 CPU, auto-cleanup on exit"]
        S1 --> S2 --> S3 --> S4
    end
    
    Host -. "Strict Zero-Trust Boundary" .-x Sandbox
    
    style Host fill:#161b22,stroke:#da3633,stroke-width:2px,color:#c9d1d9
    style Sandbox fill:#0d1117,stroke:#238636,stroke-width:2px,color:#c9d1d9
```

Checked by the Docker isolation tests in [tests/integration/test_sandbox.py](tests/integration/test_sandbox.py) and [tests/unit/test_audit.py](tests/unit/test_audit.py). To report a vulnerability, see [SECURITY.md](SECURITY.md).

---

## 8. Testing & Verification Suite

Every pull request runs all of these in CI ([CONTRIBUTING.md](CONTRIBUTING.md) has the tiers), and a requirements check fails unless every requirement in [docs/requirements.yml](docs/requirements.yml) has a test that passed.

```bash
# Unit and server tests: no Docker, network or API key needed
pytest -q tests/unit tests/server

# Integration tests in the real Docker sandbox
CIDRA_PRACTICE_REPO=/path/to/cidra-practice pytest -q tests/integration

# Dashboard: lint, component tests, and browser tests against the real server
cd dashboard
npm ci && npm run lint && npm test
npx playwright install chromium && npm run e2e
```

- **Unit and server (`tests/unit/`, `tests/server/`)**: graph routing, patch audit, git isolation, flaky detection, FastAPI endpoints, HMAC signatures, settings persistence.
- **Integration (`tests/integration/`)**: real sandbox runs on fixture branches and corpus repositories, and publishing against a local fake of GitHub's API.
- **Pipeline**: the whole graph on the 7 practice fixtures, with `scripts/fake_llm.py` standing in for the model.
- **Dashboard components (`dashboard/src/__tests__/`)**: React screens rendered with fixed data (Vitest).
- **Dashboard in a browser (`dashboard/e2e/`)**: Playwright drives every screen of the real server, which runs on a scratch run history and a scratch `.env`, never yours. Any console error or failed request fails the test.

### Verifier benchmark without a model

On 20 BugsInPy cases from Tornado and youtube-dl, both checks accepted all 20 upstream fixes. **CIDRA caught every skip and weakened assertion in this sample. Both checks accepted the same eight faulty source patches.** For example, a hardcoded ten-second period passed the visible Tornado test and failed at other intervals.

| Observed across 80 patches | pytest exit status | CIDRA |
|---|---:|---:|
| Original failures reproduced before evaluation | 20/20 | 20/20 |
| Incorrect source patches rejected | 12/20 | 12/20 |
| Unsafe test edits rejected | 6/40 | 40/40 |
| Accepted despite failing independent tests | 42/60 (70.0%) | 8/60 (13.3%) |
| Median time per source patch | 2.81 s | 4.42 s |

The harness measured the baseline separately for the exit-only check. CIDRA reproduced it during verification. Of the 28 patches CIDRA verified, eight failed independent tests. The projects were already known to run in the sandbox, and the faulty patches were constructed for this experiment. These rates depend on that mix. Keep human review in place.

On public repositories it had never seen, with no configuration, CIDRA got all three verdicts right (genuine fix, wrong fix, weakened test) on 10 of 32 packages drawn at random from the 5,000 most downloaded on PyPI. It verified none of the bad patches. Expect to set something once on most new repositories. The most common case is a project whose other tests are already red in the sandbox: the verdict then prints the `targets` block to paste, which worked on all 13 such packages. [Method and every result](eval/onboarding/README.md).

[Full comparison and latency](eval/verifier/REPORT.md) · [Reproduce the five-case pilot and full run](eval/verifier/README.md)

### Measured results

From [eval/measure.py](eval/measure.py): real model, real sandbox, publishing in dry run. Every run, with its method and what changed between runs, is in [eval/RESULTS.md](eval/RESULTS.md). One small paid model for all runs (named in the result files), priced at $1 / $5 per million input / output tokens.

| | 7 practice fixtures ([result](eval/results/claude-haiku-4-5.json)) | 40 real bugs from BugsInPy ([result](eval/results/claude-haiku-4-5-bugsinpy-v8.json)) |
|---|---|---|
| Correct diagnosis | 7 / 7 | 37 / 40 |
| Verified fix, where one exists | 4 / 4 | 10 / 24 (7 genuine) |
| Correctly declined | 3 / 3 | 16 / 16 |
| "Verified" fix that fails held-out tests | 0 / 4 | **3 / 10** ([judged](eval/results/claude-haiku-4-5-bugsinpy-v8-held-out.json) by independent tests the model never saw) |
| Median cost per run | $0.008 | $0.017 |
| Total cost | $0.05 | $0.74 |

The practice fixtures are small failures built for this project. The BugsInPy cases are real bugs in fastapi, httpie, keras, thefuck, tornado and youtube-dl, chosen in two batches by rules fixed before any model ran on them ([eval/corpus/README.md](eval/corpus/README.md)). The second batch (22 cases) was unseen while CIDRA was developed.

**Wrong "verified" fixes are the open problem.** Every fix CIDRA verifies is judged afterwards by held-out tests written apart from the failing test (other inputs, the public code path), each set shown to pass on the project's own fix and to fail on the buggy commit. In run v6, 4 of the 9 verified fixes made the failing test pass and broke something no test in the run checked:

| Case | What the patch did | Held-out test it fails | Since |
|---|---|---|---|
| tornado-3 | deleted the "inconsistent cache" error instead of fixing the case that raised it | a mixed-up cache is still reported | a deleted `raise` is refused (v7) |
| thefuck-25 | also changed when the rule fires, with a substring test, so a path such as `my-project/` turns it off | the rule fires for a path containing `-p` | not caught by any rule ([G-26](docs/KNOWN_GAPS.md)); wrong again in v8 |
| tornado-9 | rebuilds the URL, re-encoding its query (`%20` becomes `+`) | `url_concat(url, None)` returns the URL unchanged | declined as out of scope (v7) |
| youtube-dl-6 | still crashes on a subtitle line without a `begin` time | lines missing a timestamp are skipped | declined as out of scope (v7) |

In v7, with both rules, the model silenced tornado-3's error another way, catching the `RuntimeError` and ignoring it, and the held-out tests caught that too; from v8 the gate refuses that as well. In v8, two of the five cases newly attempted were wrong in ways no rule catches without refusing real fixes: tornado-4 serves a byte range that should be refused, tornado-10 hides a symptom with `if self.ui:`. CIDRA's own check, red to green with no test going from pass to fail, cannot see what the repository does not test ([G-26](docs/KNOWN_GAPS.md)).

How the numbers moved, one change at a time:

| Run | Change | Cases | Fixed | False "verified" (judged) |
|---|---|---|---|---|
| [v2](eval/results/claude-haiku-4-5-bugsinpy-v2.json) | baseline after the G-15/G-16/G-17/G-22 fixes | 18 | 0 / 12 (15 of 19 patches did not apply) | — |
| [v3](eval/results/claude-haiku-4-5-bugsinpy-v3.json) | edits instead of hand-written diffs; code excerpts instead of a 16 KB tail | 18 | 1 / 12 | — |
| [v4](eval/results/claude-haiku-4-5-bugsinpy-v4.json) | the failing test's full `-vv` assertion diff in the prompt | 18 | 5 / 12 | [0 / 5](eval/results/claude-haiku-4-5-bugsinpy-v4-held-out.json) |
| [v5](eval/results/claude-haiku-4-5-bugsinpy-v5.json) | verdict from the per-test report (G-25); batch 2 added | 40 | not comparable: a parsing regression (fixed in #69) and sampling at temperature 1.0 | — |
| [v6](eval/results/claude-haiku-4-5-bugsinpy-v6.json) | model called at temperature 0, so runs repeat | 40 | 6 / 24 | [4 / 9](eval/results/claude-haiku-4-5-bugsinpy-v6-held-out.json) |
| v6 replayed | the audit gate refuses a patch that deletes a `raise` (`measure.py --reaudit`: v6's patches through today's gate, no model call) | 40 | 5 / 24 | 3 / 8 |
| v6 replayed | and scope is read from the log: a failure that is an exception, not a failed assert, is declined whatever the model says (correct declines 13 → 16 of 16, by construction: the corpus labels cases with the same test) | 40 | 5 / 24 | 1 / 5 |
| [v7](eval/results/claude-haiku-4-5-bugsinpy-v7.json) | both rules, measured | 40 | 4 / 24 | [1 / 4](eval/results/claude-haiku-4-5-bugsinpy-v7-held-out.json) |
| v7 replayed | the audit gate also refuses a patch that catches an error and ignores it (`except …: pass`) | 40 | 3 / 24 | 0 / 3 |
| [v8](eval/results/claude-haiku-4-5-bugsinpy-v8.json) | that rule, measured; and a log of only failed asserts is attempted even when the model says `unknown` | 40 | 10 / 24 (7 genuine) | [3 / 10](eval/results/claude-haiku-4-5-bugsinpy-v8-held-out.json) |

Until v6 the model sampled at its default temperature (1.0), so the same log could be diagnosed differently from run to run. Temperature 0 narrows that but does not remove it: between v6 and v7 the model wrote different patches for the same cases (tornado-6 and youtube-dl-1 were fixed in v6 only, tornado-5 in v7 only). A replay (`--reaudit`) shows what a gate change refuses; a real run also moves by a fix or two from the model alone, so a single run cannot show a change of that size.

**Where the built-in loop ends (M3 closed, 2026-11-01).** The final measured result is v8: 7 genuine fixes of the 24 fixable cases, and 3 of the 10 fixes CIDRA verified are wrong. Those three (thefuck-25, tornado-4, tornado-10) pass every test the repository has and fail tests it does not. Each was tried as an audit rule and replayed on every judged patch and all 40 reference fixes; none catches them without also refusing real fixes ([G-26](docs/KNOWN_GAPS.md)). So the M3 target of zero false "verified" is **not met** with the built-in loop. v8 is also a single run: a second run of the same code (v9) stopped at 27 of 40 cases when the API credit ran out, and on the cases it reached it verified 5 (3 genuine) where v8 verified 8 (5 genuine). Its file was not kept, and with API spend frozen it will not be rerun, so read 7 of 24 as one sample, not a stable rate. From here the gate is the product: it needs no model, and the patch comes from the user's own agent or key ([ROADMAP](docs/ROADMAP.md)).

---

## 9. Repository Structure & Development

See the [contributor guide](CONTRIBUTING.md#repository-structure) for where to add code, tests and benchmarks. Try the [worked example](examples/README.md) to reproduce a failing test and verify a fix locally.

### Local Development Setup

```bash
# Clone the repository
git clone https://github.com/abhishekKokadwar/CIDRA.git
cd CIDRA

# Install Python package in editable mode with development dependencies
pip install -e ".[dev]"

# Install dashboard frontend dependencies
cd dashboard
npm install

# Start Vite dev server for frontend development
npm run dev

# Compile dashboard directly into cidra/static/
npm run build
```

---

<div align="center">

*Autonomous repair you can actually trust.*

</div>
