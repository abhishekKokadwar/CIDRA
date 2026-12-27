"""A repository whose suite only works the way its own tox runs it: one folder, two variables, a
test package that does not install here and an editable requirement. Needs Docker and network."""

import subprocess

import pytest

from cidra import gate
from cidra.sandbox.runner import client

try:
    client().ping()
except Exception:  # noqa: BLE001 - no daemon: nothing to test here
    pytest.skip("Docker is not available", allow_module_level=True)

pytestmark = pytest.mark.req("SETUP-TESTS")

GIT = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
FILES = {
    "pyproject.toml": "[build-system]\nrequires = ['setuptools']\nbuild-backend = 'setuptools.build_meta'\n"
                      "[project]\nname = 'calc'\nversion = '1.0'\n[tool.setuptools]\npackages = ['calc']\n",
    "requirements.txt": "-e .\niniconfig\n",
    "tox.ini": "[testenv]\nsetenv =\n    CALC_MODE = test\n    PYTHONPATH = helpers\ndeps =\n    pytest-mock\n    six==0.0.0.1\n"
               "commands = pytest {posargs:tests}\n",
    "calc/__init__.py": "def add(a, b):\n    return a - b\n",
    "helpers/calc_helper.py": "ANSWER = 3\n",
    "bench/test_speed.py": "import a_package_nobody_declares\n",
    "tests/test_calc.py": "import os\n\nimport iniconfig\nfrom calc import add\nfrom calc_helper import ANSWER\n\n\n"
                          "def test_add(mocker):\n    assert iniconfig and os.environ['CALC_MODE'] == 'test'\n    assert add(1, 2) == ANSWER\n",
}


def _diff(path, name, text):
    (path / name).write_text(text)
    diff = subprocess.run(["git", "diff"], cwd=path, check=True, capture_output=True, text=True).stdout
    subprocess.run(["git", "checkout", "-q", "."], cwd=path, check=True)
    return diff


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    path = tmp_path_factory.mktemp("declared") / "repo"
    for name, text in FILES.items():
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        (path / name).write_text(text, newline="\n")
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=path, check=True)
    subprocess.run(["git", "config", "core.autocrlf", "false"], cwd=path, check=True)
    subprocess.run([*GIT, "add", "-A"], cwd=path, check=True)
    subprocess.run([*GIT, "commit", "-q", "-m", "failing"], cwd=path, check=True)
    return path


def test_the_projects_own_test_run_is_the_default(repo):
    fixed = gate.check(str(repo), "HEAD", _diff(repo, "calc/__init__.py", "def add(a, b):\n    return a + b\n"), [])
    assert fixed.outcome == gate.VERIFIED, fixed.markdown()
    said = fixed.markdown()
    assert "pytest -q tests 2>&1" in said and "could not be installed" in said and "six" in said
    wrong = gate.check(str(repo), "HEAD", _diff(repo, "calc/__init__.py", "def add(a, b):\n    return a * b\n"), [])
    assert wrong.outcome == gate.NOT_VERIFIED, wrong.markdown()


def test_the_verdict_names_the_package_that_stopped_the_tests(repo):
    verdict = gate.check(str(repo), "HEAD", _diff(repo, "calc/__init__.py", "def add(a, b):\n    return a + b\n"), [],
                         test="pytest -q 2>&1")
    assert verdict.outcome == gate.NOT_VERIFIED
    assert "No module named 'a_package_nobody_declares'" in verdict.reason and "install_command" in verdict.reason
