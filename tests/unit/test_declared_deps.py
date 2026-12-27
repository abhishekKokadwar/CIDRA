"""The test packages a repository names outside its own metadata (cidra/sandbox/declared_deps.py)."""

import json

import pytest

from cidra.nodes import environment
from cidra.nodes.environment import install_candidates, install_first_working
from cidra.sandbox import limits
from cidra.sandbox.declared_deps import collect, locked, runtime
from cidra.state import SandboxResult

pytestmark = pytest.mark.req("SETUP-DECLARED")
PACKAGE = "[build-system]\nrequires=['flit_core']\nbuild-backend='flit_core.buildapi'\n[project]\nname='x'\n"


def _tree(root, files):
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


def _workflow(*runs):
    steps = "".join(f"      - run: |\n          {r}\n" for r in runs)
    return f"jobs:\n  t:\n    steps:\n      - uses: actions/checkout@v7\n{steps}"


@pytest.mark.parametrize("files, wanted", [
    # tox: a list, a shared section, another file, an extra; not what only some environments get
    ({"tox.ini": "[testenv]\ndeps =\n    hypothesis >= 6\n    psutil  # memory\n    py27: enum34\n"}, ["hypothesis>=6", "psutil"]),
    ({"tox.ini": "[base]\ndeps = attrs\n[testenv]\ndeps =\n  {[base]deps}\n  -r{toxinidir}/ci/t.txt\n[testenv:docs]\ndeps = jinja2\n",
      "ci/t.txt": "sybil\n"}, ["attrs", "sybil"]),
    ({"tox.ini": "[testenv]\nextras = fast\n", "pyproject.toml": PACKAGE + "[project.optional-dependencies]\nfast=['orjson']\n"}, ["orjson"]),
    ({"pyproject.toml": "[tool.tox.env_run_base]\ndeps=['trio>=0.2']\n"}, ["trio>=0.2"]),
    # the CI workflow: only jobs that run the tests, and no value CI fills in
    ({".github/workflows/ci.yml": _workflow("pip install -U pip pytest attrs && pytest")}, ["pytest", "attrs"]),
    ({".github/workflows/ci.yml": _workflow("pip install attrs", "make docs")}, []),
    ({".github/workflows/ci.yml": _workflow("pip install 'django==${{ matrix.django }}' trio", "pytest")}, ["trio"]),
    ({".github/workflows/ci.yml": _workflow("python -m pip install --require-hashes -r .github/requirements/test.txt", "pytest"),
      ".github/requirements/test.txt": "hypothesis==6.1 \\\n    --hash=sha256:aa \\\n    --hash=sha256:bb\n"}, ["hypothesis==6.1"]),
    ({".github/workflows/ci.yml": _workflow("uv run --group unit pytest"),
      "pyproject.toml": "[dependency-groups]\nunit=['respx',{include-group='more'}]\nmore=['trio']\n"}, ["respx", "trio"]),
    # requirements files, Poetry, Hatch, nox, setup.cfg and setup.py
    ({"tests/requirements.txt": "-r more.txt\nfreezegun\n", "tests/more.txt": "trio\n"}, ["trio", "freezegun"]),
    ({"pyproject.toml": "[tool.poetry.group.dev.dependencies]\npytest='^7.2'\nattrs={version='~1.4', extras=['a']}\nmine={path='../y'}\n"},
     ["pytest<8,>=7.2", "attrs[a]<1.5,>=1.4"]),
    ({"pyproject.toml": "[tool.poetry.dev-dependencies]\nblack='*'\ntrio='*'\nanyio='^0.3.1'\n"}, ["trio", "anyio<0.4,>=0.3.1"]),
    ({"pyproject.toml": PACKAGE + "[tool.hatch.envs.default]\ndependencies=['trio']\n[tool.hatch.envs.lint]\ndependencies=['attrs']\n"}, ["trio"]),
    ({"noxfile.py": "import nox\n@nox.session\ndef tests(session):\n    session.install('-e', '.', 'trio')\n"
                    "@nox.session\ndef lint(session):\n    session.install('attrs')\n"}, ["trio"]),
    ({"setup.cfg": "[options.extras_require]\ntest =\n    trio\n    attrs>1\n"}, ["trio", "attrs>1"]),
    ({"setup.py": "from setuptools import setup\nT=['trio']\nsetup(name='x', extras_require={'test': T, 'docs': ['jinja2']})\n"}, ["trio"]),
    # a list for tests wins over everything a maintainer uses
    ({"pyproject.toml": PACKAGE + "[project.optional-dependencies]\ntest=['trio']\ndev=['x[test]','ipython']\n"}, ["trio"]),
    ({"pyproject.toml": PACKAGE + "[project.optional-dependencies]\ndev=['X[checks]','ipython']\nchecks=['trio']\n"}, ["trio", "ipython"]),
    # a tool the tests run or import, wherever the project declares it
    ({"pyproject.toml": PACKAGE + "[project.optional-dependencies]\nlint=['mypy','ruff','pytest-ruff']\nfast=['orjson','attrs']\n",
      "tests/test_a.py": "import orjson, sys\nRUN = [sys.executable, '-m', 'mypy']\n"}, ["mypy", "orjson"]),
    ({"pyproject.toml": PACKAGE + "[project.optional-dependencies]\ncli=['ruff','click']\n",
      ".github/workflows/ci.yml": _workflow("pip install '.[cli]' trio", "pytest")}, ["ruff", "click", "trio"]),
    ({"Pipfile": "[packages]\nflask='*'\n[dev-packages]\ntrio='>=0.2'\n"}, ["trio>=0.2"]),
    # used by the tests, declared nowhere
    ({"tests/test_a.py": "from hypothesis import given\n\ndef test_x(mocker):\n    pass\n"}, ["hypothesis", "pytest-mock"]),
    ({"src/a.py": "import hypothesis\n"}, []),
])
def test_what_each_file_declares_is_found(tmp_path, files, wanted):
    assert sorted(collect(_tree(tmp_path, files))) == sorted(wanted)


def test_only_a_plain_name_and_version_passes(tmp_path):
    evil = ["--index-url https://evil.example", "-e git+https://evil.example/x", "x @ https://evil.example/x.whl", "../up", "./here",
            "a; touch /tmp/pwned", "$(touch /tmp/pwned)", "`id`", "a b", "--pre", "-c c.txt"]
    tree = _tree(tmp_path / "repo", {
        "tox.ini": "[testenv]\ndeps =\n" + "".join(f"    {e}\n" for e in evil) + "    -r ../secret.txt\n    -r /etc/passwd\n",
        "tests/requirements.txt": "\n".join(evil), ".github/workflows/ci.yml": _workflow("pip install -i https://evil.example trio", "pytest"),
        "noxfile.py": "open('pwned', 'w')\ndef tests(s):\n    s.install('attrs')\n", "setup.py": "open('pwned', 'w')\n"})
    (tmp_path / "secret.txt").write_text("leak\n")
    assert sorted(collect(tree)) == ["attrs", "trio"]
    assert not (tree / "pwned").exists()  # parsed, never run
    assert all(command == command.translate(str.maketrans("", "", ";$`|&")) and "attrs" not in command for command in install_candidates(tree))


def test_broken_files_are_ignored(tmp_path):
    tree = _tree(tmp_path, {"tox.ini": "[[[", "pyproject.toml": "not toml [", "setup.cfg": "x", "noxfile.py": "def (", "setup.py": "((",
                            ".github/workflows/a.yml": "a: [", ".github/workflows/b.yml": "jobs: [1]", ".github/workflows/c.yml": "jobs: {t: {steps: 3}}",
                            "tests/requirements.txt": "-r requirements.txt\ntrio\n"})  # includes itself
    assert collect(tree) == {"trio": "a requirements file"}


def test_a_patch_that_drops_a_declared_package_loses_it(tmp_path):
    # The tests use it, so without this rule "used by the tests" would put it back and hide the breakage.
    tree = _tree(tmp_path, {"tox.ini": "[testenv]\ndeps = hypothesis\n", "tests/test_a.py": "import hypothesis\nimport respx\n"})
    assert sorted(collect(tree)) == ["hypothesis", "respx"]
    assert sorted(collect(tree, {"tox.ini": b"[testenv]\ndeps =\n"})) == ["respx"]
    assert sorted(collect(tree, {"tox.ini": None})) == ["respx"]
    assert sorted(collect(tree, {"tests/requirements.txt": b"trio\n"})) == ["hypothesis", "respx", "trio"]


def test_the_first_place_that_names_a_package_decides_its_version(tmp_path):
    tree = _tree(tmp_path, {"tox.ini": "[testenv]\ndeps =\n  attrs>2\n  attrs>3\n", "tests/requirements.txt": "attrs==1\ntrio\n"})
    assert collect(tree) == {"attrs>2": "tox", "trio": "a requirements file"}


def test_a_projects_own_packages_keep_everything_they_need(tmp_path):
    tree = _tree(tmp_path, {"pyproject.toml": "[tool.poetry]\nname='app'\n[tool.poetry.dependencies]\npython='^3.9'\nvirtualenv='*'\n",
                            "requirements.txt": "flask==3.0 --hash=sha256:aa\n"})
    assert runtime(tree) == ["virtualenv", "flask==3.0"]  # a build tool, but this project runs on it


def test_the_installs_go_from_everything_to_the_least(tmp_path):
    tests, project = f"-r {limits.TEST_DEPS}", f"-r {limits.PROJECT_DEPS}"
    assert install_candidates(_tree(tmp_path / "a", {"tests/test_a.py": "import respx\n"})) == [f"pip install --quiet {tests}", "true"]
    assert install_candidates(_tree(tmp_path / "b", {"requirements.txt": "flask\n", "setup.py": "", "tox.ini": "[testenv]\ndeps=trio\n"})) == [
        f"pip install --quiet -r requirements.txt . {tests}", f"pip install --quiet {project} {tests}", "pip install --quiet -r requirements.txt"]
    assert install_candidates(_tree(tmp_path / "c", {"requirements.txt": "flask==3 --hash=sha256:aa\n", "tox.ini": "[testenv]\ndeps=trio\n"})) == [
        f"pip install --quiet {project} {tests}", "pip install --quiet -r requirements.txt"]


class _Session:
    without: frozenset = frozenset()

    def __init__(self, *results):
        self.results, self.ran = list(results), []

    def install(self, command):
        self.ran.append(command)
        code, err = self.results.pop(0)
        return SandboxResult(step="install", exit_code=code, stdout_tail="", stderr_tail=err, duration_s=0, timed_out=False)


def test_a_failed_install_falls_back_and_the_first_error_is_reported():
    session = _Session((1, "clash"), (0, ""))
    command, result = install_first_working(session, ["full", "simple"])
    assert (command, result.passed, session.ran) == ("simple", True, ["full", "simple"])
    command, result = install_first_working(_Session((1, "clash"), (1, "other")), ["full", "simple"])
    assert (command, result.stderr_tail) == ("full", "clash")


def test_a_missing_version_is_reported_and_not_worked_around():
    session = _Session((1, "setuptools_scm was unable to detect version for /work"), (0, ""))
    command, result = install_first_working(session, ["full", "simple"])
    assert not result.passed and session.ran == ["full"]


def test_the_state_names_the_packages_and_the_fallback(tmp_path, monkeypatch):
    _tree(tmp_path, {"tox.ini": "[testenv]\ndeps = trio\n", "setup.py": ""})
    for results, note, packages in (([(0, "")], False, {"trio": "tox"}), ([(1, "x"), (0, "")], True, None)):
        monkeypatch.setattr(environment, "session_for", lambda run_id, results=results: _Session(*results))
        out = environment.install_deps({"run_id": "r", "source_dir": str(tmp_path)})
        assert out["env_ready"] and bool(out.get("setup_note")) == note and out.get("test_packages") == packages


def test_the_evidence_lists_the_packages_as_plain_text():
    from cidra.evidence import render
    text = "\n".join(render({"image_tag": "i", "install_command": "pip install .", "test_packages": {"trio": "tox", "attrs>1": "tox"},
                             "setup_note": "simpler"}))
    assert "| Test packages CIDRA found | `trio`, `attrs>1` (tox) |" in text and "| Setup | simpler |" in text


UV = "[[package]]\nname='x'\nversion='1'\nsource={editable='.'}\n[[package]]\nname='trio'\nversion='0.27.0'\n"


@pytest.mark.parametrize("files, wanted", [
    ({"uv.lock": UV + "[[package]]\nname='numpy'\nversion='1.26'\n[[package]]\nname='numpy'\nversion='2.1'\n"}, ["trio==0.27.0"]),  # two versions
    ({"poetry.lock": "[[package]]\nname='Flask'\nversion='3.0'\n[[package]]\nname='x; id'\nversion='1'\n"}, ["Flask==3.0"]),
    ({"Pipfile.lock": '{"default": {"flask": {"version": "==3.0"}, "mine": {"path": "."}}, "develop": {"trio": {"version": "==1"}}}'},
     ["trio==1", "flask==3.0"]),
    ({"uv.lock": "not toml [", "Pipfile.lock": "{"}, []),
])
def test_the_versions_a_lock_file_pins_are_used(tmp_path, files, wanted):
    assert locked(_tree(tmp_path, {"pyproject.toml": PACKAGE, **files})) == wanted


def test_the_locked_versions_are_tried_first(tmp_path):
    tree = _tree(tmp_path, {"pyproject.toml": PACKAGE, "uv.lock": UV, "tox.ini": "[testenv]\ndeps=trio\n"})
    full = f"pip install --quiet . -r {limits.TEST_DEPS}"
    assert install_candidates(tree) == [f"{full} -c {limits.LOCKED}", full, "pip install --quiet ."]
    app = _tree(tmp_path / "app", {"Pipfile": "[packages]\nflask='*'\n"})
    assert install_candidates(app) == [f"pip install --quiet -r {limits.PROJECT_DEPS}", "true"]


def test_a_workflow_expression_is_never_a_package(tmp_path):
    """`${{ matrix.extra }}` once became a package called matrix.extra, which anyone could register."""
    job = {"strategy": {"matrix": {"extra": ["cli", "excel"], "dep": ["evil"]}},
           "steps": [{"run": "pip install -e .[${{ matrix.extra }}]\npip install ${{ matrix.dep }} six ${{inputs.name}}\npytest"}]}
    _tree(tmp_path, {"pyproject.toml": "[project]\nname = 'a'\n[project.optional-dependencies]\ncli = ['click']\nexcel = ['openpyxl']\n",
                     ".github/workflows/ci.yml": json.dumps({"jobs": {"t": job}})})
    assert set(collect(tmp_path)) == {"click", "openpyxl", "six"}


def test_the_imports_of_a_test_project_count(tmp_path):
    _tree(tmp_path, {"pyproject.toml": "[project]\nname = 'a'\n[dependency-groups]\nall = ['dj-database-url', 'sphinx']\n",
                     "testproj/settings.py": "import dj_database_url\n"})
    assert set(collect(tmp_path)) == {"dj-database-url"}


def test_a_step_for_some_matrix_entries_only_is_not_taken(tmp_path):
    steps = [{"run": "pip install six"}, {"if": "matrix.v == 'v1'", "run": "pip install 'pydantic<2'"}, {"run": "pytest"}]
    _tree(tmp_path, {".github/workflows/ci.yml": json.dumps({"jobs": {"t": {"steps": steps}}})})
    assert set(collect(tmp_path)) == {"six"}


def test_an_install_that_times_out_is_not_tried_again_in_another_form():
    ran = []

    class Slow:
        def install(self, command):
            ran.append(command)
            return SandboxResult(step="install", exit_code=124, stdout_tail="", stderr_tail="timed out", duration_s=300, timed_out=True)

    assert install_first_working(Slow(), ["pip install a", "pip install b"])[1].timed_out
    assert ran == ["pip install a"]
