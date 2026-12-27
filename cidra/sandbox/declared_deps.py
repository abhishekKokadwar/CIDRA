"""The test packages a repository already names somewhere, for the install step.

The packages a test suite needs are often missing from the project's own metadata: they
are in tox.ini, in the CI workflow's `pip install` line, in tests/requirements.txt, in a
Poetry or Hatch table or in noxfile.py. collect() reads those files and Session.install
gives pip the result as a requirements file (limits.TEST_DEPS).

Nothing from the repository runs here. Files are parsed, never executed, and only a plain
`name[extra] version-range; marker` passes: no option, index, URL or path. The list is a
file pip reads, so it never becomes part of a shell command.
"""

import ast
import configparser
import json
import pathlib
import re
import shlex
import sys
from collections.abc import Iterable, Mapping
from typing import Any, Optional

import yaml
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

if sys.version_info >= (3, 11):
    import tomllib
else:  # CIDRA runs on Python 3.10, which has no tomllib
    import tomli as tomllib

TEST_NAMES = ("test", "tests", "testing", "dev")
_MAX_FILE = 1_000_000
# Build, lint, type and documentation tools: installed only when the test files mention them.
# Never installed: pytest plugins that add lint checks to a test run or shuffle its order.
_NOT_FOR_TESTS = re.compile(
    r"(pip|setuptools|wheel|build|twine|uv|poetry|pdm|pre-commit|prek|codecov|coveralls|mypy|pyright|pyrefly|ty|ruff|black|isort"
    r"|pylint|pycodestyle|bandit|safety|pip-audit|virtualenv|furo|reno|asv|poethepoet"
    r"|(tox|nox|hatch|flit|flake8|sphinx|mkdocs|types)([-_].*)?)$")
_NEVER = re.compile(r"pytest-(ruff|mypy|flake8|black|pylint|isort|checkdocs|enabler|randomly|random-order|codspeed)$")
_IMPORT = re.compile(r"(?m)^\s*(?:from|import)\s+([A-Za-z_]\w*)")
_TEST_FILE = re.compile(r"((requirements?[-_.])?(tests?|testing|dev|develop|development|ci)([-_.]requirements?)?|requirements?)\.(txt|in)$", re.I)
_RUNS_TESTS = re.compile(r"\b(pytest|py\.test|unittest)\b")
_TEST_ENV = re.compile(r"testenv(:(tests?|unit|pytest|py|py3))?$")
# Test tools whose import or marker in the test files shows they are needed even when
# nothing declares them. The names are ours: guessing a package from an import is unsafe.
_KNOWN = {"hypothesis": "hypothesis", "pytest_mock": "pytest-mock", "freezegun": "freezegun", "time_machine": "time-machine",
          "responses": "responses", "requests_mock": "requests-mock", "respx": "respx", "parameterized": "parameterized",
          "mock": "mock", "faker": "faker", "factory": "factory-boy", "pytest_asyncio": "pytest-asyncio",
          "pytest_httpx": "pytest-httpx", "testfixtures": "testfixtures", "syrupy": "syrupy", "psutil": "psutil",
          "flake8": "flake8", "mypy": "mypy"}
_KNOWN_IMPORT = re.compile(rf"(?m)^\s*(?:from|import)\s+({'|'.join(_KNOWN)})\b")
_KNOWN_USE = {"pytest-asyncio": re.compile(r"@pytest\.mark\.asyncio\b|pytestmark\s*=\s*pytest\.mark\.asyncio\b"),
              "pytest-mock": re.compile(r"(?m)^\s*(?:async\s+)?def test\w*\([^)]*\bmocker\b")}


class _Repo:
    """The checkout, with the files a patch changed in place of the originals."""

    def __init__(self, root: pathlib.Path, changed: Mapping[str, Optional[bytes]]):
        self.root, self.changed = pathlib.Path(root), changed
        self.toml = self._toml("pyproject.toml")
        self.tests = _test_files(self.root)
        self.imports = {canonicalize_name(m) for m in _IMPORT.findall(self.tests)}
        self.name = canonicalize_name(str(_table(self.toml, "project").get("name")
                                          or _table(self.toml, "tool", "poetry").get("name") or ""))

    def read(self, path: str) -> Optional[str]:
        if path in self.changed:
            data = self.changed[path]
            return None if data is None else data.decode("utf-8", errors="replace")
        try:
            real = (self.root / path).resolve()
            if not real.is_relative_to(self.root.resolve()) or not real.is_file() or real.stat().st_size > _MAX_FILE:
                return None
            return real.read_text(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            return None

    def files(self, *folders: str) -> list[str]:
        found = {p.relative_to(self.root).as_posix() for f in folders for p in (self.root / f).glob("*") if p.is_file()}
        found |= {p for p, data in self.changed.items() if data is not None
                  and pathlib.PurePosixPath(p).parent.as_posix() in folders}
        return sorted(found)

    def _toml(self, path: str) -> dict:
        try:
            return tomllib.loads(self.read(path) or "")
        except ValueError:
            return {}


def _table(doc: Any, *keys: str) -> dict:
    for key in keys:
        doc = doc.get(key) if isinstance(doc, dict) else None
    return doc if isinstance(doc, dict) else {}


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return value.splitlines()
    return [v for v in value if isinstance(v, str)] if isinstance(value, (list, tuple)) else []


def _requirement(repo: _Repo, text: str, every: bool = False) -> list[str]:
    """[the requirement in its normal form], or [] for anything that is not plainly one."""
    try:
        req = Requirement(re.split(r"\s+--|\s+#", text.strip(), maxsplit=1)[0])
    except InvalidRequirement:
        return []
    name = canonicalize_name(req.name)
    if req.url or _NEVER.match(name) or not every and _NOT_FOR_TESTS.match(name) and not _mentioned(repo, name):
        return []
    if name == repo.name:  # "pkg[test]": the project's own extra
        return [line for extra in sorted(req.extras) for line in _extra(repo, extra)]
    return [str(req)]


def _mentioned(repo: _Repo, name: str) -> bool:
    """The test files import this package or run it as a command."""
    return name in repo.imports or bool(re.search(rf"[\"'\s]{re.escape(name)}[\"'\s]", repo.tests))


def _file(repo: _Repo, path: str, seen: tuple[str, ...] = (), every: bool = False) -> list[str]:
    """A requirements file, with the files it includes. Hashes and options are dropped."""
    path = _normal(path)
    if path in seen or len(seen) > 5 or (text := repo.read(path)) is None:
        return []
    out = []
    for line in text.replace("\\\n", " ").splitlines():
        if include := re.match(r"\s*(?:-r|--requirement)[\s=]*(\S+)", line):
            out += _file(repo, (pathlib.PurePosixPath(path).parent / include.group(1)).as_posix(), (*seen, path), every)
        else:
            out += _requirement(repo, line, every)
    return out


def _normal(path: str) -> str:
    parts: list[str] = []
    for part in path.replace("\\", "/").split("/"):
        if part == "..":
            if not parts:
                return ""  # above the checkout
            parts.pop()
        elif part not in ("", "."):
            parts.append(part)
    return "/".join(parts)


def _extra(repo: _Repo, name: str, depth: int = 0, every: bool = False) -> list[str]:
    """An optional-dependency list, from pyproject.toml, setup.cfg or a literal in setup.py.
    `every`: with the lint and build tools in it, for a list the test environment asks for."""
    if depth > 5:
        return []
    want = canonicalize_name(name)
    for table in (_table(repo.toml, "project", "optional-dependencies"), _setup_extras(repo)):
        for key, value in table.items():
            if canonicalize_name(str(key)) == want:
                own = re.compile(rf"\s*{re.escape(repo.name)}\s*\[([^\]]+)\]", re.I) if repo.name else None
                out: list[str] = []
                for line in _strings(value):
                    if own and (ref := own.match(line)):
                        out += [r for n in ref.group(1).split(",") for r in _extra(repo, n.strip(), depth + 1, every)]
                    else:
                        out += _requirement(repo, line, every)
                return out
    return []


def _setup_extras(repo: _Repo) -> dict:
    cfg = _ini(repo.read("setup.cfg"))
    if cfg.has_section("options.extras_require"):
        return dict(cfg.items("options.extras_require"))
    try:
        tree = ast.parse(repo.read("setup.py") or "")
    except (SyntaxError, ValueError):
        return {}
    names = {t.id: n.value for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
    found: dict[str, Any] = {}
    for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
        for kw in call.keywords:
            if kw.arg not in ("extras_require", "tests_require"):
                continue
            value: ast.AST = names.get(kw.value.id, kw.value) if isinstance(kw.value, ast.Name) else kw.value
            try:
                literal = ast.literal_eval(value)  # type: ignore[arg-type]
            except (ValueError, TypeError, SyntaxError):
                if not isinstance(value, ast.Dict):
                    continue
                literal = {}  # keep the entries that are literals
                for k, v in zip(value.keys, value.values, strict=True):
                    v = names.get(v.id, v) if isinstance(v, ast.Name) else v
                    try:
                        literal[ast.literal_eval(k)] = ast.literal_eval(v)  # type: ignore[arg-type]
                    except (ValueError, TypeError, SyntaxError):
                        continue
            found.update(literal if isinstance(literal, dict) else {"test": literal})
    return found


def _group(repo: _Repo, name: str, depth: int = 0) -> list[str]:
    """A PEP 735 dependency group, or Poetry's, PDM's or uv's older form of one."""
    if depth > 5:
        return []
    want = canonicalize_name(name)
    for table in (_table(repo.toml, "dependency-groups"), _table(repo.toml, "tool", "pdm", "dev-dependencies")):
        for key, value in table.items():
            if canonicalize_name(str(key)) == want and isinstance(value, list):
                out: list[str] = []
                for item in value:
                    if isinstance(item, dict):
                        out += _group(repo, str(item.get("include-group", "")), depth + 1)
                    elif isinstance(item, str):
                        out += _requirement(repo, item)
                return out
    poetry = _table(repo.toml, "tool", "poetry")
    for key, value in _table(poetry, "group").items():
        if canonicalize_name(str(key)) == want:
            return _poetry(repo, _table(value, "dependencies"))
    if want == "dev":
        return _poetry(repo, _table(poetry, "dev-dependencies")) + [
            r for line in _strings(_table(repo.toml, "tool", "uv").get("dev-dependencies")) for r in _requirement(repo, line)]
    return []


def _poetry(repo: _Repo, table: dict, every: bool = False) -> list[str]:
    """Poetry's `name = "^1.2"` tables as requirements."""
    out = []
    for name, spec in table.items():
        if name == "python":
            continue
        extras = ""
        if isinstance(spec, dict):
            if not isinstance(spec.get("version"), str):
                continue  # a path, git or URL dependency
            extras = f"[{','.join(_strings(spec.get('extras')))}]" if spec.get("extras") else ""
            spec = spec["version"]
        if not isinstance(spec, str):
            continue
        out += _requirement(repo, f"{name}{extras}{','.join(_poetry_range(p) for p in spec.split(','))}".strip(","), every)
    return out


def _poetry_range(spec: str) -> str:
    spec = spec.strip()
    if spec in ("", "*"):
        return ""
    if m := re.match(r"([\^~])\s*v?([\d.]+)(.*)$", spec):
        numbers = [int(n) for n in m.group(2).strip(".").split(".")]
        # ^ keeps the first number that is not zero, ~ keeps the first two.
        keep = min(2, len(numbers)) if m.group(1) == "~" else next((i + 1 for i, n in enumerate(numbers) if n), len(numbers))
        top = [*numbers[:keep - 1], numbers[keep - 1] + 1]
        return f">={m.group(2)}{m.group(3)},<{'.'.join(map(str, top))}"
    return spec if re.match(r"[<>=!~]", spec) else f"=={spec}"


def _ini(text: Optional[str]) -> configparser.RawConfigParser:
    parser = configparser.RawConfigParser(strict=False, allow_no_value=True)
    try:
        parser.read_string(text or "")
    except (configparser.Error, ValueError):
        return configparser.RawConfigParser()
    return parser


def _pip_args(repo: _Repo, words: Iterable[str]) -> list[str]:
    """What the arguments of a `pip install` name, without its options."""
    out, words = [], iter(words)
    for word in words:
        if word in ("-r", "--requirement"):
            out += _file(repo, next(words, ""))
        elif m := re.match(r"(?:-r|--requirement=)(.+)$", word):
            out += _file(repo, m.group(1))
        elif m := re.match(r"\.(?:/)?\[([^\]]+)\]$", word):
            out += [r for n in m.group(1).split(",") for r in _extra(repo, n.strip(), every=True)]
        elif word in ("--group", "--extra"):
            out += (_group if word == "--group" else _extra)(repo, next(words, ""))
        elif word in ("-c", "--constraint", "-i", "--index-url", "--extra-index-url", "-f", "--find-links", "-t", "--target",
                      "--python", "--prefix", "--platform", "--no-binary", "--only-binary"):
            next(words, "")
        elif "$" not in word:
            out += _requirement(repo, word)
    return out


def _tox(repo: _Repo) -> list[str]:
    native = _table(repo.toml, "tool", "tox")
    legacy = native.get("legacy_tox_ini")
    out = []
    for doc in (native, repo._toml("tox.toml")):
        base = _table(doc, "env_run_base")
        out += _pip_args(repo, _strings(base.get("deps")))
        out += [r for n in _strings(base.get("extras")) for r in _extra(repo, n)]
        out += [r for n in _strings(base.get("dependency_groups")) for r in _group(repo, n)]
    for text in (repo.read("tox.ini"), legacy if isinstance(legacy, str) else None):
        ini = _ini(text)
        for section in filter(_TEST_ENV.match, ini.sections()):
            out += [r for line in _tox_lines(ini, section, "deps") for r in _pip_args(repo, _words(line))]
            for key, read in (("extras", _extra), ("dependency_groups", _group)):
                out += [r for line in _tox_lines(ini, section, key) for n in re.split(r"[,\s]+", line) for r in read(repo, n)]
    return out


def _tox_lines(ini: configparser.RawConfigParser, section: str, key: str, depth: int = 0) -> list[str]:
    out = []
    for raw in (ini.get(section, key, fallback=None) or "").splitlines():
        line = re.sub(r"\{(toxinidir|tox_root)\}/?", "", raw.strip())
        if ref := re.fullmatch(r"\{\[([^\]]+)\](\w+)\}", line):
            out += _tox_lines(ini, ref.group(1), ref.group(2), depth + 1) if depth < 5 else []
            continue
        if factor := re.match(r"([\w!{},.\- ]+):\s+(.+)$", line):
            if not re.fullmatch(r"(tests?|testing|unit|py|py3)", factor.group(1).strip()):
                continue  # for some environments only
            line = factor.group(2)
        # "pytest >= 7" is one requirement; as shell words it would be three.
        out.append(line)
    return out


def _words(line: str) -> list[str]:
    line = line.split(" #", 1)[0].strip()
    if not line.startswith("-"):
        return [line] if line and not line.startswith("#") else []
    return line.split()


def _workflows(repo: _Repo) -> list[str]:
    """The packages installed by CI jobs that run pytest or unittest themselves."""
    out = []
    for path in (p for p in repo.files(".github/workflows") if p.endswith((".yml", ".yaml"))):
        try:
            jobs = _table(yaml.safe_load(repo.read(path) or ""), "jobs")
        except (yaml.YAMLError, ValueError, RecursionError):
            continue
        for job in jobs.values():
            steps = job.get("steps") if isinstance(job, dict) else None
            # A step for some matrix entries only may pin one of several supported versions.
            runs = [s["run"] for s in steps if isinstance(s, dict) and isinstance(s.get("run"), str)
                    and "matrix." not in str(s.get("if"))] if isinstance(steps, list) else []
            if not any(_RUNS_TESTS.search(r) for r in runs):
                continue
            for line in "\n".join(runs).replace("\\\n", " ").splitlines():
                for known in _matrix_extras(line, job):
                    # What GitHub would fill in is unknown here: `$` makes the word one that is skipped.
                    out += _command(repo, re.sub(r"\$\{\{.*?\}\}", "$", known))
    return out


def _matrix_extras(line: str, job: dict) -> list[str]:
    """The line, once per literal value when it installs `.[${{ matrix.name }}]`."""
    if not (ref := re.search(r"\[\$\{\{\s*matrix\.([\w-]+)\s*\}\}\]", line)):
        return [line]
    matrix = _table(job, "strategy", "matrix")
    values = _strings(matrix.get(ref.group(1))) + [v for i in _list(matrix.get("include")) if isinstance(v := i.get(ref.group(1)), str)]
    return [line.replace(ref.group(), f"[{v}]") for v in dict.fromkeys(values) if re.fullmatch(r"[\w,.-]+", v)] or [line]


def _command(repo: _Repo, line: str) -> list[str]:
    """What one shell line installs, for pip, uv and Poetry."""
    out = []
    for part in re.split(r"&&|\|\||;|\|", line):
        try:
            words = shlex.split(part, comments=True)
        except ValueError:
            continue
        for i, word in enumerate(words):
            if word == "install" and i and re.search(r"(^|/)pip[\d.]*$", words[i - 1]):
                out += _pip_args(repo, words[i + 1:])
                break
        else:
            tool = next((w for w in words if w in ("uv", "poetry", "pdm")), None)
            for flag, value in zip(words, words[1:], strict=False) if tool else ():
                if flag in ("--group", "--with", "-G"):
                    out += [r for n in value.split(",") for r in _group(repo, n)]
                    if flag == "--with" and tool == "uv":
                        out += _requirement(repo, value) if "$" not in value else []
                elif flag in ("--extra", "--extras", "-E"):
                    out += [r for n in re.split(r"[,\s]+", value) for r in _extra(repo, n)]
    return out


def _requirement_files(repo: _Repo) -> list[str]:
    """tests/requirements.txt, requirements/test.txt, requirements-ci.txt and the like."""
    out = []
    folders = ("requirements", "tests", "test", "tests/requirements", ".github/requirements")
    found = [p for p in repo.files(".", *folders) if _TEST_FILE.search(pathlib.PurePosixPath(p).name)]
    for path in found:
        plain = re.fullmatch(r"requirements?\.(txt|in)", pathlib.PurePosixPath(path).name, re.I)
        if plain and not path.startswith(("tests/", "test/")):
            continue  # the project's own packages: detect_install names that file
        if path.endswith(".in") and f"{path[:-3]}.txt" in found:
            continue
        out += _file(repo, path)
    return out


def _metadata(repo: _Repo) -> list[str]:
    out: list[str] = []
    names = [*TEST_NAMES]
    for table in (_table(repo.toml, "project", "optional-dependencies"), _table(repo.toml, "dependency-groups")):
        names += [n for n in table if re.search(r"test", n, re.I) and not re.search(r"mypy|typing|lint|docs?", n, re.I)]
    for name in sorted(dict.fromkeys(names), key="dev".__eq__):
        if name != "dev" or not out:  # often everything a maintainer uses, so only when no test list exists
            out += _extra(repo, name) + _group(repo, name)
    out += _poetry(repo, _table(repo._toml("Pipfile"), "dev-packages"))
    envs = _table(repo.toml, "tool", "hatch", "envs") or _table(repo._toml("hatch.toml"), "envs")
    for name in ("default", "test", "tests", "hatch-test"):
        env = _table(envs, name)
        for key in ("dependencies", "extra-dependencies"):
            out += [r for line in _strings(env.get(key)) for r in _requirement(repo, line)]
        for key, read in (("features", _extra), ("dependency-groups", _group)):
            out += [r for n in _strings(env.get(key)) for r in read(repo, n)]
    return out


def _nox(repo: _Repo) -> list[str]:
    """The literal arguments of session.install() in the sessions that run tests."""
    try:
        tree = ast.parse(repo.read("noxfile.py") or "")
    except (SyntaxError, ValueError):
        return []
    out = []
    for func in (n for n in tree.body if isinstance(n, ast.FunctionDef) and "test" in n.name):
        for call in (n for n in ast.walk(func) if isinstance(n, ast.Call)):
            if isinstance(call.func, ast.Attribute) and call.func.attr == "install":
                out += _pip_args(repo, [a.value for a in call.args if isinstance(a, ast.Constant) and isinstance(a.value, str)])
    return out


def runtime(root: pathlib.Path, changed: Optional[Mapping[str, Optional[bytes]]] = None) -> list[str]:
    """The project's own packages, for a project pip cannot build."""
    repo = _Repo(root, changed or {})
    out = [r for line in _strings(_table(repo.toml, "project").get("dependencies")) for r in _requirement(repo, line, every=True)]
    out += _poetry(repo, _table(repo.toml, "tool", "poetry", "dependencies"), every=True)
    out += _poetry(repo, _table(repo._toml("Pipfile"), "packages"), every=True)
    return list(dict.fromkeys(out + _file(repo, "requirements.txt", every=True)))


def locked(root: pathlib.Path, changed: Optional[Mapping[str, Optional[bytes]]] = None) -> list[str]:
    """`name==version` for each package the repository's lock file pins to one version: what
    its own CI installs. A package locked to several versions (one per platform) is left out."""
    repo = _Repo(root, changed or {})
    pins: dict[str, set[str]] = {}
    for path in ("uv.lock", "poetry.lock", "pdm.lock", "pylock.toml"):
        doc = repo._toml(path)
        for package in _list(doc.get("package")) + _list(doc.get("packages")):
            if isinstance(package.get("version"), str) and isinstance(package.get("name"), str):
                local = {"editable", "virtual", "directory"} & set(_table(package, "source"))
                pins.setdefault(package["name"], set()).update(() if local else (package["version"],))
        if pins:
            break
    try:
        pipfile = json.loads(repo.read("Pipfile.lock") or "{}")
    except ValueError:
        pipfile = {}
    for name, pin in ({**_table(pipfile, "develop"), **_table(pipfile, "default")} if not pins else {}).items():
        if isinstance(pin, dict) and str(pin.get("version", "")).startswith("=="):
            pins[name] = {pin["version"][2:]}
    lines = [f"{name}=={next(iter(versions))}" for name, versions in pins.items() if len(versions) == 1]
    # A constraint may not have extras, and the project itself is not a dependency.
    return [line for line in lines if canonicalize_name(line.partition("==")[0]) != repo.name and _requirement(repo, line, every=True)]


def _list(value: Any) -> list[dict]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _test_files(root: pathlib.Path) -> str:
    """The text of the test files, and of anything in a test folder, to see what they import and run."""
    root = pathlib.Path(root)
    paths = [p for p in root.rglob("*.py") if p.stem.endswith("_test") or p.name == "conftest.py"
             or any(part.startswith("test") for part in p.relative_to(root).parts)]
    texts = []
    for path in sorted(paths)[:2000]:
        try:
            if not path.is_symlink() and path.stat().st_size <= _MAX_FILE:
                texts.append(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return "\n".join(texts)


def _used(tests: str) -> set[str]:
    """The known test tools the test files use."""
    return {_KNOWN[m] for m in _KNOWN_IMPORT.findall(tests)} | {package for package, use in _KNOWN_USE.items() if use.search(tests)}


def _imported(repo: _Repo) -> list[str]:
    """What the test files import, or run, from any list the project declares."""
    out: list[str] = []
    lists = [r for table, read in ((_table(repo.toml, "project", "optional-dependencies"), _extra), (_setup_extras(repo), _extra),
                                   (_table(repo.toml, "dependency-groups"), _group), (_table(repo.toml, "tool", "poetry", "group"), _group))
             for name in table for r in read(repo, str(name))]
    for line in lists:
        name = canonicalize_name(Requirement(line).name)
        if name in repo.imports or _NOT_FOR_TESTS.match(name) or name.startswith("pytest-"):
            out.append(line)
    return out


def collect(root: pathlib.Path, changed: Optional[Mapping[str, Optional[bytes]]] = None) -> dict[str, str]:
    """{requirement: where it was found}, one per package: the first place wins.

    `changed` holds the files a patch changed (None: deleted). A package the base commit
    declared and the patch no longer does is then missing, as it would be in the
    project's CI. A known tool is added only when the base commit never declared it.
    """
    repo = _Repo(root, {})
    base = _declared(repo)
    now = _declared(_Repo(root, changed)) if changed else base
    names = {canonicalize_name(Requirement(r).name) for r in [*base, *runtime(root)]}
    return {**now, **{tool: "used by the tests" for tool in sorted(_used(repo.tests)) if tool not in names}}


def _declared(repo: _Repo) -> dict[str, str]:
    found: dict[str, str] = {}
    seen: dict[str, str] = {}
    for where, read in (("the project's metadata", _metadata), ("tox", _tox), ("noxfile.py", _nox),
                        ("the CI workflow", _workflows), ("a requirements file", _requirement_files), ("imported by the tests", _imported)):
        for line in read(repo):
            req = Requirement(line)
            key = canonicalize_name(req.name)
            # Two lines of one source may split a package by marker; another source may not add to it.
            if seen.setdefault(key, where) == where and (req.marker is not None or not any(
                    canonicalize_name(Requirement(r).name) == key for r in found)):
                found[line] = where
    return found
