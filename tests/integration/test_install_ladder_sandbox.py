"""The install ladder in the real sandbox (ROADMAP M4): a pyproject-only package
gets its dependencies with no install command configured, and a repository with
nothing to install still runs. Needs Docker, the sandbox image and PyPI access
for the install step (CI has all three)."""

import subprocess

import pytest

from cidra import config
from cidra.nodes.environment import checkout_commit, close_session, install_deps, prepare_sandbox, sandbox_test_command, session_for
from cidra.sandbox.runner import Session, client

try:
    client().ping()
except Exception:  # noqa: BLE001 - no daemon, no image: nothing to test here
    pytest.skip("Docker is not available", allow_module_level=True)

pytestmark = pytest.mark.req("M4-INSTALL")


def test_install_generated_module_is_available_alongside_checkout_source(tmp_path):
    (tmp_path / "calc.py").write_text("from _version import version\n")
    (tmp_path / "setup.py").write_text(
        "from setuptools import setup\n"
        "from pathlib import Path\n"
        "Path('_version.py').write_text('version = 42')\n"
        "setup(name='calc', version='1', py_modules=['calc', '_version'])\n"
    )
    with Session(tmp_path) as session:
        result = session.install("pip install --quiet .")
        assert result.passed, result.stderr_tail
        check = session.run("test", "test ! -e _version.py && python -c 'import calc; assert calc.version == 42'")
        assert check.passed, check.stderr_tail
        assert "linked to the checkout: calc.py" in result.stdout_tail


def test_install_helper_runs_on_python_37(tmp_path):
    (tmp_path / "requirements.txt").write_text("")
    with Session(tmp_path, python="3.7") as session:
        result = session.install("python -V && pip install --no-index -r requirements.txt")
        assert result.passed, result.stderr_tail
        assert "Python 3.7" in result.stdout_tail


def _run(tmp_path, monkeypatch, run_id, files, test_command="python -m pytest -q 2>&1"):
    monkeypatch.setattr(config, "INSTALL_COMMAND", None)
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text)
    state = {"run_id": run_id, "source_dir": str(tmp_path), "test_command": test_command}
    try:
        state.update(prepare_sandbox(state))
        state.update(install_deps(state))
        tests = session_for(run_id).run("test", sandbox_test_command(state)) if state["env_ready"] else None
    finally:
        close_session(run_id)
    return state, tests


def test_a_pyproject_package_gets_its_dependencies_without_configuration(tmp_path, monkeypatch):
    state, tests = _run(tmp_path, monkeypatch, "it-ladder-pyproject", {
        "pyproject.toml": "[build-system]\nrequires=['setuptools>=61']\nbuild-backend='setuptools.build_meta'\n"
                          "[project]\nname='ladder_demo'\nversion='0.1'\ndependencies=['six']\n",
        "ladder_demo/__init__.py": "",
        "tests/test_dep.py": "import six\n\n\ndef test_dependency_installed():\n    assert six.PY3\n"})
    assert state["env_ready"], state.get("analysis_error")
    assert tests.passed, tests.stdout_tail[-500:]
    # The detected command is recorded: the rerun command shown later needs it,
    # and cannot detect it again once the checkout is gone.
    assert state["install_command"] == "pip install --quiet ."


def test_a_repo_with_nothing_to_install_still_runs(tmp_path, monkeypatch):
    state, tests = _run(tmp_path, monkeypatch, "it-ladder-none",
                        {"test_ok.py": "def test_ok():\n    assert True\n"})
    assert state["env_ready"], state.get("analysis_error")
    assert tests.passed


@pytest.mark.req("SETUP-AUTO")
def test_an_application_gets_its_dependencies_and_its_group_without_being_built(tmp_path, monkeypatch):
    # Two top-level folders: `pip install .` refuses to build this.
    state, tests = _run(tmp_path, monkeypatch, "it-ladder-app", {
        "pyproject.toml": "[project]\nname='app'\nversion='0.1'\ndependencies=['six; python_version > \"3\"']\n"
                          "[dependency-groups]\ndev=['iniconfig', {include-group='more'}]\nmore=['toml']\n",
        "app/__init__.py": "", "web/__init__.py": "",
        "tests/test_dep.py": "import iniconfig, six, toml\n\n\ndef test_installed():\n    assert six.PY3\n"})
    assert state["env_ready"], state.get("analysis_error")
    assert tests.passed, tests.stdout_tail[-500:]


@pytest.mark.req("SETUP-AUTO")
def test_a_version_from_git_tags_reaches_the_build(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / "src" / "tagged").mkdir(parents=True)
    (repo / "pyproject.toml").write_text(
        "[build-system]\nrequires=['setuptools>=80', 'setuptools-scm>=8']\nbuild-backend='setuptools.build_meta'\n"
        "[project]\nname='tagged'\ndynamic=['version']\n[tool.setuptools_scm]\nversion_file='src/tagged/_version.py'\n")
    # The build writes this file into the package; the checkout never has it.
    (repo / "src" / "tagged" / "__init__.py").write_text("from ._version import version\n")
    (repo / "test_v.py").write_text("from importlib.metadata import version\nimport tagged\n\n\n"
                                    "def test_v():\n    assert version('tagged') == tagged.version == '3.1.4'\n")
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"], ["tag", "v3.1.4"]):
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=repo, check=True)
    monkeypatch.setattr(config, "INSTALL_COMMAND", None)
    monkeypatch.setattr(config, "WORKTREE_ROOT", str(tmp_path / "worktrees"))
    state = {"run_id": "it-ladder-scm", "source_dir": str(repo), "commit_sha": "HEAD"}
    try:
        state.update(checkout_commit(state))
        state.update(prepare_sandbox(state))
        state.update(install_deps(state))
        assert state["env_ready"], state.get("analysis_error")
        tests = session_for("it-ladder-scm").run("test", sandbox_test_command(state))
    finally:
        close_session("it-ladder-scm")
    assert tests.passed, tests.stdout_tail[-500:]


@pytest.mark.req("SETUP-DECLARED")
def test_a_project_beside_requirements_txt_has_its_command_and_its_test_packages(tmp_path, monkeypatch):
    state, tests = _run(tmp_path, monkeypatch, "ladder-command", {
        "requirements.txt": "", "app/__init__.py": "", "app/cli.py": "def main():\n    print('hello')\n",
        "setup.py": "from setuptools import setup\nsetup(name='app', version='1', packages=['app'],\n"
                    "      entry_points={'console_scripts': ['app-hello=app.cli:main']})\n",
        ".github/workflows/ci.yml": "jobs:\n  t:\n    steps:\n      - run: |\n          pip install six\n          pytest\n",
        "tests/test_cli.py": "import subprocess\n\nimport six\n\n\ndef test_hello():\n"
                             "    assert six.PY3 and subprocess.check_output(['app-hello'], text=True) == 'hello\\n'\n"})
    assert tests is not None and tests.passed, state.get("analysis_error") or tests.stdout_tail
    assert state["test_packages"] == {"six": "the CI workflow"}


@pytest.mark.req("SETUP-DECLARED")
def test_a_project_that_does_not_build_still_gets_its_packages_and_is_imported(tmp_path, monkeypatch):
    # Two top-level folders: setuptools refuses to guess which one is the package.
    monkeypatch.setattr(config, "TEST_COMMAND", "pytest -q 2>&1")
    state, tests = _run(tmp_path, monkeypatch, "ladder-unbuilt", {
        "pyproject.toml": "[build-system]\nrequires=['setuptools']\nbuild-backend='setuptools.build_meta'\n"
                          "[project]\nname='shop'\nversion='1'\ndependencies=['six']\n",
        "shop/__init__.py": "import six\nOK = six.PY3\n", "data/__init__.py": "",
        "tests/test_shop.py": "from shop import OK\n\n\ndef test_ok():\n    assert OK\n"}, test_command=None)
    assert tests is not None and tests.passed, state.get("analysis_error") or tests.stdout_tail
    assert state["setup_note"]


@pytest.mark.req("SETUP-DECLARED")
def test_test_packages_that_clash_with_the_project_do_not_stop_the_install(tmp_path, monkeypatch):
    state, tests = _run(tmp_path, monkeypatch, "ladder-clash", {
        "setup.py": "from setuptools import setup\nsetup(name='app', version='1', py_modules=['app'], install_requires=['six==1.16.0'])\n",
        "app.py": "import six\n", "tox.ini": "[testenv]\ndeps = six==1.17.0\n",
        "test_app.py": "import app\n\n\ndef test_ok():\n    assert app.six.__version__ == '1.16.0'\n"})
    assert tests is not None and tests.passed, state.get("analysis_error") or tests.stdout_tail
    assert state["setup_note"] and "test_packages" not in state
