"""Sandbox environment setup. See docs/4_architecture.md §5 nodes 5-7.

The Session outlives these three nodes, so it cannot live in DebugState (which
must stay serialisable). It is held in a module-level registry keyed by run_id
and torn down by publish.cleanup.
"""

import configparser
import pathlib
import sys
import re
import shlex
import subprocess

import yaml
from packaging.requirements import Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from cidra import config
from cidra.config import PRACTICE_REPO_DIR
from cidra.git_ops import git
from cidra.sandbox import declared_deps, declared_tests, limits
from cidra.sandbox.runner import Session
from cidra.state import DebugState, SandboxResult

# run_id -> live Session. cleanup() is the only remover.
# ponytail: a dict is enough for one process; revisit if the server goes multi-worker.
_SESSIONS: dict[str, Session] = {}


def session_for(run_id: str) -> Session | None:
    return _SESSIONS.get(run_id)


def close_session(run_id: str) -> None:
    session = _SESSIONS.pop(run_id, None)
    if session is not None:
        session.__exit__(None, None, None)


def checkout_commit(state: DebugState) -> dict:
    """Isolated per-run checkout via the hardened git wrapper (Phase 9).

    Runs BEFORE prepare_sandbox. Clones the source into
    worktrees/cidra-patch-{run_id}, checks out the target commit, strips .git,
    and points `source_dir` at that tree. All git runs hardened (SR-16), and the
    tree has no .git (SR-17), so a poisoned repo can neither run a hook on the
    host nor smuggle a .git into the container.
    """
    from cidra.nodes.checkout import fetch_commit, prepare_checkout

    run_id = state["run_id"]
    raw_source: str | pathlib.Path | None = state.get("source_dir")
    try:
        if not raw_source:
            # Webhook mode: nothing local holds the failing commit, so fetch it
            # with the read-only token.
            raw_source = fetch_commit(run_id, state["repo"], state["commit_sha"], config.read_token())
        tree = prepare_checkout(run_id, raw_source, state.get("commit_sha"))
    except Exception as e:
        return {"env_ready": False, "analysis_error": f"checkout failed: {e}"[:500]}
    # source_dir now points at the .git-free sandbox tree, so remember the real
    # repo separately: the PR path needs a clone it can commit and push from.
    out: dict = {"source_dir": str(tree), "repo_dir": str(raw_source)}
    if "ci_env" not in state:  # a caller-supplied env (tests, eval) wins
        out["ci_env"] = workflow_env(tree, state.get("workflow_file"))
    if "python_version" not in state:
        out["python_version"] = workflow_python(tree, state.get("workflow_file"))
    return out


_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_SETUP_PYTHON = ("actions/setup-python", "astral-sh/setup-uv")
_MATRIX_REF = re.compile(r"^\$\{\{\s*matrix\.([\w-]+)\s*\}\}$")


def _workflow_files(tree: pathlib.Path, workflow_file: str | None) -> list[pathlib.Path]:
    root = pathlib.Path(tree)
    if workflow_file and (root / workflow_file).is_file():
        return [root / workflow_file]
    folder = root / ".github" / "workflows"
    return sorted([*folder.glob("*.yml"), *folder.glob("*.yaml")])


def _python_minor(value) -> str | None:
    """'3.8.10' -> '3.8'. An unquoted YAML 3.10 arrives as the float 3.1."""
    text = "3.10" if value == 3.1 and isinstance(value, float) else str(value).strip()
    m = re.match(r"^(3\.\d+)(\.\d+)?$", text)
    return m.group(1) if m else None


def workflow_python(tree: pathlib.Path, workflow_file: str | None = None) -> str:
    """The Python version the repo's CI runs on, so the sandbox matches it.

    Read from `actions/setup-python` or `astral-sh/setup-uv` in the workflow at the
    failing commit, then from a `.python-version` file. A version without a sandbox
    image, or one the project's `requires-python` excludes, is skipped. With none
    left: the default, or the oldest version `requires-python` accepts.
    """
    # ponytail: for a version matrix the first entry is used, not the one whose
    # job failed. Pick it from the failing job's name if that ever misdiagnoses.
    found: list = []
    for path in _workflow_files(tree, workflow_file):
        try:
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        jobs = doc.get("jobs") if isinstance(doc, dict) else None
        for job in (jobs.values() if isinstance(jobs, dict) else []):
            if not isinstance(job, dict):
                continue
            strategy = job.get("strategy")
            matrix = strategy.get("matrix") if isinstance(strategy, dict) else None
            for step in job.get("steps") or []:
                if not (isinstance(step, dict) and str(step.get("uses", "")).startswith(_SETUP_PYTHON)):
                    continue
                value = (step.get("with") or {}).get("python-version")
                ref = _MATRIX_REF.match(str(value))
                if ref and isinstance(matrix, dict):
                    value = matrix.get(ref.group(1))
                found.extend(value if isinstance(value, list) else [value])
    pin = pathlib.Path(tree) / ".python-version"
    if pin.is_file():
        found.append(pin.read_text(encoding="utf-8", errors="replace").strip())
    available = sorted([limits.DEFAULT_PYTHON, *limits.PYTHON_IMAGES], key=Version)
    accepted = _accepted_pythons(tree, available)
    return next((m for m in [*map(_python_minor, found), limits.DEFAULT_PYTHON, *accepted] if m in accepted),
                limits.DEFAULT_PYTHON)


def _accepted_pythons(tree: pathlib.Path, available: list[str]) -> list[str]:
    """The available versions the project's `requires-python` allows; all of them
    when it says nothing usable or allows none."""
    project = _pyproject(tree).get("project")
    try:
        spec = SpecifierSet(project.get("requires-python") or "")  # type: ignore[union-attr]
    except (InvalidSpecifier, AttributeError, TypeError):
        return available
    # .99: the image has the newest patch release, so ">=3.10.2" accepts 3.10.
    return [v for v in available if spec.contains(f"{v}.99")] or available


def workflow_env(tree: pathlib.Path, workflow_file: str | None = None) -> dict[str, str]:
    """Literal `env:` values the repo's CI workflow sets, so the sandbox sees them.

    Without this a test that reads a CI-provided variable fails in the sandbox on
    every commit, and no fix can ever verify green. Read from the checked-out
    tree, i.e. the failing commit. Values holding a `${{ }}` expression (secrets,
    contexts) are skipped: CIDRA cannot and must not resolve them.
    """
    # ponytail: with no workflow_file, every workflow's env is merged (sorted,
    # later wins). Narrow to the failing workflow's path if that ever misfires.
    files = _workflow_files(tree, workflow_file)

    env = declared_tests.tox_env(tree)  # often what CI runs; the workflow's own values win

    def take(block) -> None:
        if not isinstance(block, dict):
            return
        for name, value in block.items():
            if isinstance(value, bool):
                value = "true" if value else "false"
            if (isinstance(name, str) and _ENV_NAME.match(name)
                    and isinstance(value, (str, int, float)) and "${{" not in str(value)):
                env[name] = str(value)

    for path in files:
        try:
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        except Exception:
            continue  # an unreadable workflow just contributes nothing
        if not isinstance(doc, dict):
            continue
        take(doc.get("env"))
        jobs = doc.get("jobs")
        for job in (jobs.values() if isinstance(jobs, dict) else []):
            if not isinstance(job, dict):
                continue
            take(job.get("env"))
            for step in job.get("steps") or []:
                if isinstance(step, dict):
                    take(step.get("env"))
    return env


def env_prefix(state: DebugState, skip: frozenset = frozenset()) -> str:
    """`export K=V ...; ` to put in front of the test command. Exported, not inline:
    an inline `K=V cd sub && pytest` sets K for `cd` only (KNOWN_GAPS G-24).
    CIDRA-authored: names are validated and values quoted, so repo-supplied text is
    data, never shell syntax."""
    env = state.get("ci_env") or {}
    # PYTHONPATH is added to: the sandbox's own is where the installed packages are.
    pairs = [("PYTHONPATH=\"$PYTHONPATH\":" if k == "PYTHONPATH" else f"{k}=") + shlex.quote(str(v))
             for k, v in sorted(env.items()) if _ENV_NAME.match(k) and k not in skip]
    return f"export {' '.join(pairs)}; " if pairs else ""


_EXTRA_REQUIREMENTS = ("requirements-dev.txt", "requirements-test.txt", "dev-requirements.txt", "test-requirements.txt")
_TEST_EXTRAS = ("test", "tests", "testing", "dev")


def _pyproject(tree: pathlib.Path) -> dict:
    """pyproject.toml, or {} when there is none or it does not parse."""
    if sys.version_info >= (3, 11):
        import tomllib
    else:  # CIDRA runs on Python 3.10, which has no tomllib
        import tomli as tomllib
    try:
        with open(pathlib.Path(tree) / "pyproject.toml", "rb") as f:
            return tomllib.load(f)
    except (OSError, ValueError):
        return {}


# Writes [project] dependencies to a file pip can read, for a project that is not a
# package. Read in the sandbox at install time, so a patched pyproject.toml counts.
_PROJECT_DEPS = ("python -c 'from pip._vendor import tomli; "
                 "print(*tomli.load(open(\"pyproject.toml\", \"rb\"))[\"project\"].get(\"dependencies\", []), sep=\"\\n\")' "
                 "> /tmp/cidra-deps.txt && ")


# Plugins that own a pytest option. A project can put the option in its pytest settings and
# declare the plugin only in tox or its docs; pytest then stops before any test runs.
_PLUGIN_OPTIONS = {"pytest-cov": re.compile(r"--(no-)?cov\b"), "pytest-timeout": re.compile(r"--timeout\b"),
                   "pytest-xdist": re.compile(r"-n(\d+|auto|logical)?$|--(dist|numprocesses)\b")}


def _pytest_plugins(tree: pathlib.Path) -> list[str]:
    """The plugins the project's own `addopts` needs, from the first file pytest would read."""
    addopts: object = None
    for name, section in (("pytest.ini", "pytest"), (".pytest.ini", "pytest"), ("pyproject.toml", ""),
                          ("tox.ini", "pytest"), ("setup.cfg", "tool:pytest")):
        if not section:
            table = ((_pyproject(tree).get("tool") or {}).get("pytest") or {}).get("ini_options")
            if table is None:
                continue
            addopts = table.get("addopts")
            break
        ini = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            ini.read(tree / name, encoding="utf-8")
        except (configparser.Error, ValueError):
            continue
        if ini.has_section(section):
            addopts = ini.get(section, "addopts", fallback=None)
            break
    words = [str(w) for w in addopts] if isinstance(addopts, list) else str(addopts or "").split()
    return [plugin for plugin, option in _PLUGIN_OPTIONS.items() if any(option.match(w) for w in words)]


def detect_install(tree: pathlib.Path, python: str | None = None) -> str:
    """The project's own install (_project_install), plus the pytest plugins its settings use."""
    command = _project_install(tree, python)
    plugins = " ".join(_pytest_plugins(tree))
    # A requirements file with hashes refuses any package given without one.
    if not plugins or any("--hash" in p.read_text(encoding="utf-8", errors="replace") for p in tree.glob("*requirements*.txt")):
        return command
    return f"pip install --quiet {plugins}" if command == "true" else f"{command} {plugins}"


def install_candidates(tree: pathlib.Path, python: str | None = None) -> list[str]:
    """The installs to try for a repository nobody configured, best first.

    1. The project with every test package it names anywhere (declared_deps.collect), at the
       versions its lock file pins, if it has one.
    2. The same at the newest versions, for a lock file that does not fit this Python.
    3. The same packages without building the project, for one that does not build.
    4. detect_install alone, in case the packages found do not fit together.
    """
    simple = detect_install(tree, python)
    project = declared_deps.runtime(tree)
    package = "build-system" in _pyproject(tree) or (tree / "setup.py").is_file()
    full = simple
    if simple == "true" and project:  # a Pipfile, or Poetry with no build system
        full = f"pip install --quiet -r {limits.PROJECT_DEPS}"
    if (tree / "requirements.txt").is_file():
        # Installed as well as listed: its tests may run its command or read its version.
        if package and not re.search(r" \.( |$)", full):
            full += " ."
        if re.search(r"--hash|(?m:^\s*(-e|--editable)\b)", (tree / "requirements.txt").read_text(encoding="utf-8", errors="replace")):
            # pip takes hashes only on their own, and no editable project with --target.
            # The file's packages and versions are kept.
            full = f"pip install --quiet{' .' if package else ''} -r {limits.PROJECT_DEPS}"
    tests = f" -r {limits.TEST_DEPS}" if declared_deps.collect(tree) else ""
    if tests:
        full = f"pip install --quiet{tests}" if full == "true" else full + tests
    unbuilt = [f"pip install --quiet -r {limits.PROJECT_DEPS}{tests}"] if project and re.search(r" '?\.(\[|'| |$)", full) else []
    pinned = [f"{full} -c {limits.LOCKED}"] if full != "true" and declared_deps.locked(tree) else []
    return list(dict.fromkeys([*pinned, full, *unbuilt, simple]))


def _project_install(tree: pathlib.Path, python: str | None) -> str:
    """One `pip install` for a repository nobody configured (ROADMAP M4): its
    requirements files, else the package itself with its test extra or dependency
    group, else nothing. The sandbox appends `--target`, so this ends in a single
    pip call. No text from the repository goes into it: the names are ours."""
    doc = _pyproject(tree)
    has_setup = (tree / "setup.py").is_file()
    if (tree / "requirements.txt").is_file():
        files = ["requirements.txt", *(f for f in _EXTRA_REQUIREMENTS if (tree / f).is_file())]
        # A src/ package is importable only once installed; a flat one is found at the root.
        package = " ." if (tree / "src").is_dir() and ("build-system" in doc or has_setup) else ""
        return "pip install --quiet " + " ".join(f"-r {f}" for f in files) + package
    if not has_setup and not (tree / "pyproject.toml").is_file():
        return "true"  # nothing to install; `true` ignores the --target the sandbox appends
    project = doc.get("project") or {}
    extras = project.get("optional-dependencies") or {}
    groups = {} if python in limits.NO_DEPENDENCY_GROUPS else doc.get("dependency-groups") or {}
    name = next((n for n in _TEST_EXTRAS if n in extras or n in groups), None)
    group = f" --group {name}" if name and name not in extras else ""
    uv = "uv" in (doc.get("tool") or {}) or (tree / "uv.lock").is_file() or "dependency-groups" in doc
    if uv and project and "build-system" not in doc and not has_setup:
        # uv's rule: with no build system the project is an application, not a package.
        # Building it would fail on the first repository with two top-level folders.
        chosen = [d for d in extras.get(name) or [] if isinstance(d, str)] if name in extras else []
        if not chosen:
            return f"{_PROJECT_DEPS}pip install --quiet -r /tmp/cidra-deps.txt{group}"
    return f"pip install --quiet '.[{name}]'" if name in extras else f"pip install --quiet .{group}"


# Build plugins that read the version from git, and how each is told it without git.
_VERSION_FROM_GIT = (
    (r"setuptools[-_]scm|hatch[-_]vcs|flit[-_]scm", "SETUPTOOLS_SCM_PRETEND_VERSION"),
    (r"setuptools[-_]git[-_]versioning|versioningit", "PKG-INFO"),
    (r"poetry[-_]dynamic[-_]versioning", "POETRY_DYNAMIC_VERSIONING_BYPASS"),
    (r"(?m)^\s*source\s*=\s*[\"']scm[\"']", "PDM_BUILD_SCM_VERSION"),
    (r"\bpbr\b", "PBR_VERSION"),
)


def _next_dev(version: str, distance: str) -> str:
    """The version `distance` commits after a release, as setuptools-scm names it: 1.2.3 -> 1.2.4.dev5.
    A "1.2.3+5" would be no version a build produces, and some projects parse their own."""
    if ".dev" in version:
        return f"{version.split('.dev')[0]}.dev{distance}"
    return re.sub(r"(\d+)$", lambda m: str(int(m.group()) + 1), version) + f".dev{distance}"


def scm_version(tree: pathlib.Path, source: str | pathlib.Path | None, sha: str | None) -> str:
    """`VARIABLE=version ` for a project whose build reads its version from git tags
    (_VERSION_FROM_GIT), or "". The sandbox has no .git (SR-17), so the
    build cannot; the tags are read here, by the hardened git. The version is the
    nearest tag, or the next development version when there are commits after it.
    With no usable tag (a shallow clone) nothing is guessed: the install says what to set."""
    text = "".join(p.read_text(encoding="utf-8", errors="replace")
                   for name in ("pyproject.toml", "setup.py", "setup.cfg") if (p := pathlib.Path(tree) / name).is_file())
    variable = next((v for pattern, v in _VERSION_FROM_GIT if re.search(pattern, text)), None)
    if not source or variable is None:
        return ""
    try:
        described = git("describe", "--tags", "--long", "--match", "*[0-9]*", sha or "HEAD", cwd=source).stdout.strip()
        tag, distance, _ = described.rsplit("-", 2)
        # "v1.2.3", "release-1.2.3" and "pkg/v1.2.3" all name 1.2.3.
        found = re.search(r"\d+(\.\d.*|$)", tag)
        version = str(Version(found.group() if found else tag))
    except (subprocess.SubprocessError, OSError, ValueError, InvalidVersion):
        return ""
    if distance != "0" and "+" not in version:
        version = _next_dev(version, distance)
    if variable == "PKG-INFO":  # what an unpacked release has; written in the install container only
        return f"echo Version: {shlex.quote(version)} > PKG-INFO && "
    if variable != "SETUPTOOLS_SCM_PRETEND_VERSION":
        return f"{variable}={shlex.quote(version)} "
    doc = _pyproject(tree)
    name = str((doc.get("project") or {}).get("name") or "")
    # Named, so a dependency built from source keeps its own version. Only setuptools passes
    # the project's name on: hatch-vcs, flit-scm and others read the general variable.
    backend = str((doc.get("build-system") or {}).get("build-backend") or "setuptools")
    dist = re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_") if backend.startswith("setuptools") else ""
    return f"SETUPTOOLS_SCM_PRETEND_VERSION{'_FOR_' + dist if dist else ''}={shlex.quote(version)} "


def sandbox_install_commands(state: DebugState) -> list[str]:
    """The run's install command: the operator's, else those to try for this checkout, best first."""
    if command := state.get("install_command") or config.INSTALL_COMMAND:
        return [command]
    tree = pathlib.Path(state.get("source_dir") or PRACTICE_REPO_DIR)
    version = scm_version(tree, state.get("repo_dir"), state.get("commit_sha"))
    return [(version if re.search(r" '?\.(\[|'| |$)", command) else "") + command
            for command in install_candidates(tree, state.get("python_version"))]


def sandbox_install_command(state: DebugState) -> str:
    """The one that ran (install_deps records it), or before that the first choice."""
    return sandbox_install_commands(state)[0]


def install_first_working(session: Session, commands: list[str]) -> tuple[str, SandboxResult]:
    """(the command that ran, its result): the first that installs, else the first one's failure,
    which is the most complete."""
    first = None
    for command in commands:
        result = session.install(command)
        first = first or (command, result)
        if result.timed_out:
            return command, result  # the others are as large: say so now, not after three timeouts
        # One test package that cannot be installed here must not cost the others.
        while not result.passed and limits.TEST_DEPS in command and (bad := _uninstallable(session, command, result)):
            session.without |= bad
            result = session.install(command)
        # A missing version has one clear remedy; running on without the package would hide it.
        if result.passed or _NO_VERSION in (result.stderr_tail + "\n" + result.stdout_tail).lower().replace("setuptools_scm", "setuptools-scm"):
            return command, result
    if first is None:
        raise ValueError("no install command")
    return first


def _uninstallable(session: Session, command: str, result: SandboxResult) -> set[str]:
    """The test packages (never the project's own) that pip's errors blame for this failure."""
    log = result.stderr_tail + "\n" + result.stdout_tail
    if "metadata-generation-failed" in log:
        # pip does not say whose metadata failed. Run aloud, it is the last package it collected.
        aloud = session.install(command.replace(" --quiet", ""))
        if last := re.findall(r"(?m)^\s*Collecting ([A-Za-z0-9][\w.-]*)", aloud.stdout_tail):
            log += f"\nFailed to build {last[-1]}"
    blamed: set[str] = {canonicalize_name(n) for n in re.findall(
        r"(?:Failed building wheel for|No matching distribution found for|Failed to build|\u2570\u2500>) '?([A-Za-z0-9][\w.-]*)", log)}
    wanted = {canonicalize_name(Requirement(r).name) for r in declared_deps.collect(session.source_dir)} if blamed else set()
    return (blamed & wanted) - session.without


_NO_VERSION = "setuptools-scm was unable to detect version"


def sandbox_test_command(state: DebugState) -> str:
    """The run's test command behind its CI env. Operator-set; the LLM never contributes."""
    # Every run asks pytest for a per-test JUnit report (cidra/junit.py), on top of any
    # PYTEST_ADDOPTS the repo's CI sets. Exported, so it reaches pytest even behind
    # `cd sub && ...`; the old report is removed first so a run that writes none
    # cannot be read as the previous one's.
    addopts = f"{(state.get('ci_env') or {}).get('PYTEST_ADDOPTS', '')} --junitxml={limits.JUNIT}".strip()
    return (f"rm -f {limits.JUNIT}; export PYTEST_ADDOPTS={shlex.quote(addopts)}; "
            + env_prefix(state, skip=frozenset({"PYTEST_ADDOPTS"}))
            + (state.get("test_command") or config.TEST_COMMAND))


def declared_test_command(tree: pathlib.Path, state: DebugState) -> str | None:
    """The default test command with the folders the project's own CI names, or None to keep the
    default: when the operator set one, or a test this run is about lies outside them."""
    if config.TEST_COMMAND != config.DEFAULT_TEST_COMMAND or not (arguments := declared_tests.arguments(tree)):
        return None
    paths = [a.removesuffix(".py").replace("/", ".") for a in arguments if a != "-m" and (tree / a).exists()]
    about = [*(state.get("ci_failing_tests") or []),
             *(p for p in re.findall(r"(?m)^\+\+\+ b/(\S+)", state.get("fix_diff") or "") if re.search(r"(^|/)(test_[^/]*|[^/]*_test)\.py$", p))]
    dotted = [t.partition("::")[0].removesuffix(".py").replace("/", ".") for t in about]
    if paths and not all(any(f"{t}.".startswith(f"{p}.") for p in paths) for t in dotted):
        return None
    return f"pytest -q {shlex.join(arguments)} 2>&1"


def prepare_sandbox(state: DebugState) -> dict:
    """Create the container from the run's isolated checkout (Phase 9).

    Consumes `source_dir` (the .git-free per-run tree checkout_commit produced),
    so concurrent runs never share a working tree. Nothing has network from here
    on except install.
    """
    if state.get("env_ready") is False:
        return {}  # a prior node (checkout) already failed; don't mask its error
    run_id = state["run_id"]
    close_session(run_id)  # idempotency: a retried run must not leak the old one
    source = pathlib.Path(state.get("source_dir") or PRACTICE_REPO_DIR)
    if not source.exists():
        return {"env_ready": False, "analysis_error": f"source not found: {source}"}
    try:
        session = _SESSIONS[run_id] = Session(source, state.get("python_version")).__enter__()
    except Exception as e:
        return {"env_ready": False, "analysis_error": f"sandbox unavailable: {e}"[:500]}
    out = {"image_tag": f"{session.image}@{session.image_id}"}
    if not state.get("test_command") and (command := declared_test_command(source, state)):
        out["test_command"] = command
    return out


def install_deps(state: DebugState) -> dict:
    """The ONLY step with network access. See docs/6_sandbox_spec.md §5."""
    session = session_for(state["run_id"])
    if session is None:
        return {"env_ready": False}
    commands = sandbox_install_commands(state)
    command, result = install_first_working(session, commands)
    # Recorded: a detected command cannot be detected again once the checkout is gone,
    # and the rerun command shown later (report, dashboard) must be the one that ran.
    out = {"env_ready": result.passed, "repro_results": [*state.get("repro_results", []), result],
           "install_command": command}
    if limits.TEST_DEPS in command:
        out["test_packages"] = {r: where for r, where in declared_deps.collect(
            pathlib.Path(state.get("source_dir") or PRACTICE_REPO_DIR)).items() if canonicalize_name(Requirement(r).name) not in session.without}
        if session.without:
            out["setup_note"] = f"could not be installed, so tests that need them fail: {', '.join(sorted(session.without))}"
    if result.passed and command != commands[0] and "setup_note" not in out:
        out["setup_note"] = "the first install CIDRA chose failed, so a simpler one ran; set the install command if tests lack a package"
    if not result.passed:
        # The most likely first failure on a new repository: say what went wrong (G-18).
        tail = (result.stderr_tail.strip() or result.stdout_tail.strip())[-600:]
        error = f"install failed (exit {result.exit_code}): "
        # Pip's closing boilerplate often pushes the actual build error out of the excerpt.
        log = (result.stderr_tail + "\n" + result.stdout_tail).lower().replace("setuptools_scm", "setuptools-scm")
        if _NO_VERSION in log:
            error += (
                "The sandbox checkout excludes .git. If you know the project version, "
                "prefix the pip command with SETUPTOOLS_SCM_PRETEND_VERSION set to that version "
                "in the Action's install_command or the CLI's CIDRA_INSTALL_COMMAND.\n\n"
            )
            # The repair comment displays only the first 600 characters.
            tail = tail[-(600 - len(error)):]
        out["analysis_error"] = error + tail
    return out
