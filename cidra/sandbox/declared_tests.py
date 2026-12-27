"""Which tests a repository's own CI runs, and the variables tox sets for them.

`pytest -q` at the root also collects benchmarks, examples and vendored suites that the
project never runs that way, and one of them failing to load stops the whole run. The
folders and marker its own test commands name are read here, from tox, nox, Hatch or PDM
scripts and the CI workflow. As in declared_deps, files are parsed and never run. Only a path
that exists in the checkout and a plain marker expression pass, never another option.
"""

import ast
import pathlib
import re
import shlex
from typing import Optional

import yaml

from cidra.sandbox import limits
from cidra.sandbox.declared_deps import _TEST_ENV, _ini, _Repo, _strings, _table

_PATH = re.compile(r"\w[\w.-]*(/[\w.-]+)*")
_MARKER = re.compile(r"[\w() ]+")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Options that take the next word as their value. Any other word that is not a folder makes the
# command one CIDRA does not understand, and the default is kept.
_TAKES_VALUE = {"-k", "-n", "-p", "-c", "-o", "-W", "-r", "--cov", "--cov-config", "--cov-report", "--ignore", "--deselect",
                "--rootdir", "--confcutdir", "--durations", "--timeout", "--junitxml", "--basetemp", "--maxfail", "--tb", "--dist"}
_ENV_SKIP = re.compile(r"(PATH|HOME|PIP_.*|UV_.*|TOX.*|COV.*|VIRTUAL_ENV|PYTEST_ADDOPTS)$")


def arguments(root: pathlib.Path) -> list[str]:
    """What to add to `pytest -q`: the folders the project's own test commands name, and the
    marker expression they share. [] keeps the default. Every place that runs pytest must name
    folders: one run of the whole suite, or of anything CIDRA cannot read, means the default."""
    repo = _Repo(root, {})
    runs = [_named(root, run) for source in (_tox, _nox, _scripts, _workflows) for command in source(repo)
            for run in _pytest_runs(command)]
    # A run of single files is an extra check beside the suite.
    known = [run for run in runs if run is not None]
    suites = [(found, marker) for found, marker in known if not found or not all(p.endswith(".py") for p in found)]
    if not suites or len(known) < len(runs):
        return []
    markers = {marker for _, marker in suites}
    marker = markers.pop() if len(markers) == 1 else ""
    paths = list(dict.fromkeys(p for found, _ in suites for p in found)) if all(found for found, _ in suites) else []
    return ["-m", marker, *paths] if marker else paths


def _pytest_runs(command: str) -> list[Optional[list[str]]]:
    """The words after `pytest` in each run in one shell line. None: a run CIDRA cannot read."""
    runs: list[Optional[list[str]]] = []
    command = re.sub(r"\{(?:posargs|args):?([^{}]*)\}", r"\1", command)
    command = re.sub(r"\{(?:toxinidir|tox_root)\}/", "", command)
    parts = re.split(r"&&|\|\||;|\||\n", command.replace("\\\n", " "))
    for part in parts:
        try:
            words = shlex.split(part, comments=True)
        except ValueError:
            words = part.split()
        at = [i for i, w in enumerate(words) if re.fullmatch(r"(.*/)?(pytest|py\.test)", w)]
        if at and not {"install", "add"} & set(words[:at[-1]]):
            runs.append(None if any(p.split()[:1] in (["cd"], ["pushd"]) for p in parts) else words[at[-1] + 1:])
    return runs


def _named(root: pathlib.Path, words: Optional[list[str]]) -> Optional[tuple[list[str], str]]:
    """(the folders and files these arguments name, [] for the whole suite; the marker
    expression or ""). None: a word CIDRA cannot read."""
    if words is None:
        return None
    out: list[str] = []
    marker, rest = "", iter(words)
    for word in rest:
        if re.match(r"\d?>|\d+(\.\d+)?$", word):  # a redirection, or an option's number
            continue
        if word == "-m":
            marker = next(rest, "")
            if not _MARKER.fullmatch(marker):
                return None
        elif word in _TAKES_VALUE:
            next(rest, "")
        elif not word.startswith("-") and word not in (".", "./"):
            path = word.removeprefix("./").rstrip("/")
            real = (root / path).resolve()
            if (not _PATH.fullmatch(path) or ".." in path.split("/") or not real.is_relative_to(root.resolve())
                    or not (real.is_dir() or path.endswith(".py") and real.is_file())):
                return None
            out.append(path)
    return out, marker


def _tox(repo: _Repo) -> list[str]:
    native = _table(repo.toml, "tool", "tox")
    out = []
    for doc in (native, repo._toml("tox.toml")):
        commands = _table(doc, "env_run_base").get("commands")
        out += [shlex.join(_strings(c)) for c in commands if isinstance(c, list)] if isinstance(commands, list) else []
    env = tox_env(repo.root)
    for ini in _tox_ini(repo, native):
        out += [(ini.get(s, "commands", fallback=None) or "").replace("\\\n", " ") for s in filter(_TEST_ENV.match, ini.sections())]
    return [re.sub(r"\{env:(\w+):?([^{}]*)\}", lambda m: env.get(m.group(1), m.group(2)), c) for c in out]


def _tox_ini(repo: _Repo, native: dict) -> list:
    legacy = native.get("legacy_tox_ini")
    return [_ini(repo.read("tox.ini")), _ini(legacy if isinstance(legacy, str) else None)]


def _nox(repo: _Repo) -> list[str]:
    try:
        tree = ast.parse(repo.read("noxfile.py") or "")
    except (SyntaxError, ValueError):
        return []
    out = []
    for func in (n for n in tree.body if isinstance(n, ast.FunctionDef) and "test" in n.name):
        for call in (n for n in ast.walk(func) if isinstance(n, ast.Call)):
            if isinstance(call.func, ast.Attribute) and call.func.attr == "run":
                # *session.posargs is empty unless someone passes some; any other expression is unknown.
                words = [a.value if isinstance(a, ast.Constant) and isinstance(a.value, str) else "?"
                         for a in call.args if not isinstance(a, ast.Starred)]
                out.append(shlex.join(words))
    return out


def _scripts(repo: _Repo) -> list[str]:
    """Hatch and PDM scripts named like a test run."""
    tables = [_table(repo.toml, "tool", "pdm", "scripts")]
    tables += [_table(env, "scripts") for env in _table(repo.toml, "tool", "hatch", "envs").values() if isinstance(env, dict)]
    out = []
    for table in tables:
        for name in ("test", "tests", "unit"):
            script = table.get(name)
            script = script.get("cmd", script.get("shell")) if isinstance(script, dict) else script
            out += [script] if isinstance(script, str) else _strings(script)
    return out


def _workflows(repo: _Repo) -> list[str]:
    out = []
    for path in (p for p in repo.files(".github/workflows") if p.endswith((".yml", ".yaml"))):
        try:
            jobs = _table(yaml.safe_load(repo.read(path) or ""), "jobs")
        except (yaml.YAMLError, ValueError, RecursionError):
            continue
        for job in jobs.values():
            steps = job.get("steps") if isinstance(job, dict) else None
            for step in steps if isinstance(steps, list) else []:
                if isinstance(step, dict) and isinstance(step.get("run"), str):
                    moved = step.get("working-directory") or _table(job, "defaults", "run").get("working-directory")
                    out.append(("cd elsewhere\n" if moved else "") + step["run"])
    return out


def tox_env(root: pathlib.Path) -> dict[str, str]:
    """The literal variables tox sets for the test environment, such as DJANGO_SETTINGS_MODULE."""
    repo = _Repo(root, {})
    native = _table(repo.toml, "tool", "tox")
    pairs: list[tuple[str, str]] = []
    for doc in (native, repo._toml("tox.toml")):
        pairs += [(k, v) for k, v in _table(doc, "env_run_base", "set_env").items() if isinstance(v, str)]
    for ini in _tox_ini(repo, native):
        for key in ("setenv", "set_env"):
            lines = (ini.get("testenv", key, fallback=None) or "").splitlines()
            pairs += [(k.strip(), v.strip()) for k, eq, v in (line.partition("=") for line in lines) if eq]
    out = {}
    for name, value in pairs:
        value = re.sub(r"\{(toxinidir|tox_root)\}", limits.WORKDIR, value)
        # tox would replace the braces with something the sandbox does not have.
        if _NAME.fullmatch(name) and not _ENV_SKIP.match(name) and "{" not in value:
            out[name] = value
    return out
