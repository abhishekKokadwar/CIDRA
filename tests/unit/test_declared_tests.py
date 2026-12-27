"""The test folders and variables read from a repository's own configuration."""

import pytest

from cidra import config, junit
from cidra.nodes import environment
from cidra.sandbox import declared_tests
from cidra.state import SandboxResult

pytestmark = pytest.mark.req("SETUP-TESTS")


def _repo(root, files, folders=("tests", "pkg/tests", "bench")):
    for folder in folders:
        (root / folder).mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


def _ci(*lines, **step):
    import yaml
    return {".github/workflows/ci.yml": yaml.safe_dump({"jobs": {"t": {"steps": [{"run": line, **step} for line in lines]}}})}


@pytest.mark.parametrize("files, want", [
    ({"tox.ini": "[testenv]\ncommands=pytest pkg/tests\n"}, ["pkg/tests"]),
    ({"tox.ini": "[testenv]\ncommands =\n    pytest --cov \\\n    -n 2 {posargs:tests}\n"}, ["tests"]),
    ({"tox.ini": "[testenv]\nsetenv =\n    M = not slow\ncommands = pytest -m \"{env:M}\" {posargs:.}\n"}, ["-m", "not slow"]),
    ({"pyproject.toml": "[tool.hatch.envs.default.scripts]\ntest = 'pytest {args:tests}'\n"}, ["tests"]),
    ({"pyproject.toml": "[tool.pdm.scripts]\ntest = {cmd = 'pytest ./tests/'}\n"}, ["tests"]),
    ({"tox.toml": "[env_run_base]\ncommands = [['pytest', 'tests']]\n"}, ["tests"]),
    ({"noxfile.py": "def tests(session):\n    session.run('pytest', 'tests/', *session.posargs)\n"}, ["tests"]),
    (_ci("pip install pytest", "python -m pytest -v pkg/tests 2>&1"), ["pkg/tests"]),
    (_ci("pytest tests", "pytest pkg/tests"), ["tests", "pkg/tests"]),
    (_ci("pytest test_a.py tests") | {"test_a.py": ""}, ["test_a.py", "tests"]),
    # One run of the whole suite decides, and a run of one file is an extra check.
    (_ci("pytest tests", "pytest"), []),
    (_ci("pytest tests", "pytest tests/test_smoke.py") | {"tests/test_smoke.py": ""}, ["tests"]),
    (_ci("pytest tests/test_smoke.py") | {"tests/test_smoke.py": ""}, []),
    (_ci("pytest tests -m slow", "pytest tests -m 'not slow'"), ["tests"]),
    # Anything CIDRA cannot read keeps the default.
    (_ci("cd sub && pytest tests"), []),
    (_ci("pytest tests", **{"working-directory": "sub"}), []),
    (_ci("pytest missing"), []),
    (_ci("pytest ../outside"), []),
    (_ci("pytest $TESTS"), []),
    (_ci("pytest tests -m \"$(curl evil)\""), []),
    (_ci("pytest \"tests; curl evil\""), []),
    (_ci("pytest tests --newoption value"), []),
    ({"noxfile.py": "def tests(session):\n    session.run('pytest', where)\n"}, []),
    ({}, []),
])
def test_the_folders_ci_tests(tmp_path, files, want):
    assert declared_tests.arguments(_repo(tmp_path, files)) == want


def test_tox_variables_are_literal_and_leave_the_sandbox_alone(tmp_path):
    _repo(tmp_path, {"tox.ini": "[testenv]\nsetenv =\n  DJANGO_SETTINGS_MODULE = a.b\n  PYTHONPATH = {toxinidir}/src\n"
                                "  PATH = /evil\n  HOMEDIR = {envdir}\n  bad-name = x\n"})
    env = environment.workflow_env(tmp_path)
    assert env == {"DJANGO_SETTINGS_MODULE": "a.b", "PYTHONPATH": "/work/src"}
    assert 'PYTHONPATH="$PYTHONPATH":/work/src' in environment.env_prefix({"ci_env": env})


def test_a_test_outside_the_declared_folders_keeps_the_default(tmp_path):
    _repo(tmp_path, {"tox.ini": "[testenv]\ncommands=pytest tests\n"})
    command = environment.declared_test_command
    assert command(tmp_path, {}) == "pytest -q tests 2>&1"
    for test in ("tests/test_a.py::t", "tests.test_a.TestX::t"):
        assert command(tmp_path, {"ci_failing_tests": [test]})
    assert command(tmp_path, {"ci_failing_tests": ["bench/test_b.py::t"]}) is None
    assert command(tmp_path, {"fix_diff": "+++ b/bench/test_b.py\n"}) is None
    assert command(tmp_path, {"fix_diff": "+++ b/pkg/a.py\n+++ b/tests/test_a.py\n"})


def test_the_operators_command_wins(tmp_path, monkeypatch):
    _repo(tmp_path, {"tox.ini": "[testenv]\ncommands=pytest tests\n"})
    monkeypatch.setattr(config, "TEST_COMMAND", "pytest -x 2>&1")
    assert environment.declared_test_command(tmp_path, {}) is None


def test_the_verdict_names_the_missing_package():
    said = junit.load_errors("E   ModuleNotFoundError: No module named 'boto3'\nE   ModuleNotFoundError: No module named 'boto3'\n")
    assert said.count("boto3") == 1 and "install_command" in said
    assert "install_command" not in junit.load_errors("E   ValueError: `x`")
    assert junit.load_errors("1 failed") == ""


def _result(code, text=""):
    return SandboxResult(step="install", exit_code=code, stdout_tail="", stderr_tail=text, duration_s=0, timed_out=False)


class _Session:
    def __init__(self, root, broken):
        self.source_dir, self.without, self.broken, self.ran = root, set(), broken, []

    def install(self, command):
        self.ran.append(command)
        left = self.broken - self.without
        return _result(1, f"ERROR: Failed building wheel for {sorted(left)[0]}") if left else _result(0)


def test_one_test_package_that_does_not_install_does_not_cost_the_others(tmp_path):
    _repo(tmp_path, {"tox.ini": "[testenv]\ndeps =\n  psycopg2cffi\n  requests\n"})
    session = _Session(tmp_path, {"psycopg2cffi"})
    command = "pip install --quiet . -r /tmp/cidra-test-packages.txt"
    assert environment.install_first_working(session, [command, "pip install ."])[1].passed
    assert session.without == {"psycopg2cffi"} and session.ran == [command, command]


def test_a_broken_package_of_the_project_itself_is_not_dropped(tmp_path):
    _repo(tmp_path, {"tox.ini": "[testenv]\ndeps =\n  requests\n"})
    session = _Session(tmp_path, {"numpy"})
    assert not environment.install_first_working(session, ["pip install . -r /tmp/cidra-test-packages.txt"])[1].passed
    assert session.without == set()


def test_pip_is_asked_again_when_it_does_not_name_the_package(tmp_path):
    _repo(tmp_path, {"tox.ini": "[testenv]\ndeps =\n  psycopg2cffi\n  requests\n"})

    class Silent(_Session):
        def install(self, command):
            self.ran.append(command)
            if "psycopg2cffi" in self.without:
                return _result(0)
            if "--quiet" in command:
                return _result(1, "error: metadata-generation-failed")
            return SandboxResult(step="install", exit_code=1, stdout_tail="Collecting requests\nCollecting psycopg2cffi==2.9\n",
                                 stderr_tail="", duration_s=0, timed_out=False)

    session = Silent(tmp_path, set())
    assert environment.install_first_working(session, ["pip install --quiet . -r /tmp/cidra-test-packages.txt"])[1].passed
    assert session.without == {"psycopg2cffi"}
