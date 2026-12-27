"""A repository nobody configured gets an install that fits it (ROADMAP M4)."""

import pathlib
import re
import subprocess
from types import SimpleNamespace

import pytest

from cidra import config
from cidra.nodes.environment import detect_install, sandbox_install_command, scm_version, workflow_python
from cidra.sandbox import limits, runner

pytestmark = pytest.mark.req("M4-INSTALL")


def _tree(tmp_path, **files):
    for name, text in files.items():
        (tmp_path / name.replace("__", "/")).write_text(text)
    return tmp_path


def test_requirements_files_come_first_with_their_dev_and_test_companions(tmp_path):
    tree = _tree(tmp_path, **{"requirements.txt": "", "requirements-dev.txt": "", "test-requirements.txt": "",
                              "pyproject.toml": "[project]\nname='x'\n"})
    assert detect_install(tree) == "pip install --quiet -r requirements.txt -r requirements-dev.txt -r test-requirements.txt"


def test_a_pyproject_package_installs_itself_with_its_test_extra(tmp_path):
    tree = _tree(tmp_path, **{"pyproject.toml": "[project]\nname='x'\n[project.optional-dependencies]\n"
                                                "docs=['sphinx']\ntesting=['hypothesis']\n"})
    assert detect_install(tree) == "pip install --quiet '.[testing]'"


def test_setup_py_or_a_pyproject_without_extras_installs_the_package(tmp_path):
    assert detect_install(_tree(tmp_path, **{"setup.py": "from setuptools import setup\nsetup()\n"})) == "pip install --quiet ."
    (tmp_path / "pyproject.toml").write_text("this is not toml [[[")
    assert detect_install(tmp_path) == "pip install --quiet ."  # unparseable: the package alone


def test_nothing_to_install_is_a_no_op(tmp_path):
    assert detect_install(tmp_path) == "true"


def test_an_explicit_command_always_wins(tmp_path, monkeypatch):
    tree = _tree(tmp_path, **{"requirements.txt": ""})
    monkeypatch.setattr(config, "INSTALL_COMMAND", None)
    assert sandbox_install_command({"source_dir": str(tree), "install_command": "pip install -e ."}) == "pip install -e ."
    monkeypatch.setattr(config, "INSTALL_COMMAND", "pip install poetry")
    assert sandbox_install_command({"source_dir": str(tree)}) == "pip install poetry"


GROUPS = "[dependency-groups]\nlint=['ruff']\ntests=['freezegun']\ndev=['tox']\n"
COV = "--cov=x --cov-report=term"
PACKAGE = "[build-system]\nrequires=['flit_core']\nbuild-backend='flit_core.buildapi'\n[project]\nname='x'\n"


@pytest.mark.req("SETUP-AUTO")
def test_a_test_dependency_group_is_installed_with_the_package(tmp_path):
    tree = _tree(tmp_path, **{"pyproject.toml": PACKAGE + GROUPS})
    assert detect_install(tree, "3.11") == "pip install --quiet . --group tests"
    assert detect_install(tree, "3.8") == "pip install --quiet ."  # its last pip has no --group


@pytest.mark.req("SETUP-AUTO")
def test_a_test_extra_wins_over_a_group_of_the_same_rank(tmp_path):
    tree = _tree(tmp_path, **{"pyproject.toml": PACKAGE + "[project.optional-dependencies]\ntest=['pytest']\n" + GROUPS})
    assert detect_install(tree) == "pip install --quiet '.[test]'"


@pytest.mark.req("SETUP-AUTO")
def test_requirements_beside_a_src_package_install_the_package_too(tmp_path):
    tree = _tree(tmp_path, **{"requirements.txt": "", "pyproject.toml": PACKAGE})
    assert detect_install(tree) == "pip install --quiet -r requirements.txt"  # flat: found at the root
    (tree / "src").mkdir()
    assert detect_install(tree) == "pip install --quiet -r requirements.txt ."


@pytest.mark.req("SETUP-AUTO")
def test_an_application_with_no_build_system_is_not_built(tmp_path):
    tree = _tree(tmp_path, **{"pyproject.toml": "[project]\nname='x'\nversion='1'\ndependencies=['six']\n" + GROUPS})
    command = detect_install(tree)
    assert command.endswith("pip install --quiet -r /tmp/cidra-deps.txt --group tests") and " ." not in command


@pytest.mark.req("SETUP-AUTO")
def test_no_text_from_the_repository_reaches_the_command(tmp_path):
    evil = "x; touch /tmp/pwned"
    tree = _tree(tmp_path, **{"pyproject.toml": PACKAGE.replace("'x'", f"'{evil}'")
                              + f"[project.optional-dependencies]\n'{evil}'=['a']\n[dependency-groups]\n'{evil}'=['b']\n"})
    assert detect_install(tree) == "pip install --quiet ."


def _tagged(tmp_path, pyproject, tag=None, later=False):
    def git(*args):
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=tmp_path, check=True)
    _tree(tmp_path, **{"pyproject.toml": pyproject})
    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "one")
    if tag:
        git("tag", tag)
    if later:
        git("commit", "-q", "--allow-empty", "-m", "two")
    return tmp_path


SCM = (PACKAGE.replace("flit_core'", "setuptools-scm'", 1).replace("flit_core.buildapi", "setuptools.build_meta")
       .replace("name='x'", "name='my.pkg'"))


@pytest.mark.req("SETUP-AUTO")
@pytest.mark.parametrize("tag, later, expected", [
    ("v1.2.3", False, r"1\.2\.3"),
    ("my-pkg-1.2.3", False, r"1\.2\.3"),
    ("2.0rc1", False, r"2\.0rc1"),
    ("v1.2.3", True, r"1\.2\.4\.dev1"),
])
def test_a_version_kept_in_git_tags_is_read_from_them(tmp_path, tag, later, expected):
    found = scm_version(_tagged(tmp_path, SCM, tag, later), tmp_path, "HEAD")
    assert re.fullmatch(rf"SETUPTOOLS_SCM_PRETEND_VERSION_FOR_MY_PKG={expected} ", found), found


@pytest.mark.req("SETUP-AUTO")
def test_no_version_is_invented(tmp_path):
    (tmp_path / "none").mkdir()
    (tmp_path / "words").mkdir()
    (tmp_path / "plain").mkdir()
    assert scm_version(_tagged(tmp_path / "none", SCM), tmp_path / "none", "HEAD") == ""  # no tags
    assert scm_version(_tagged(tmp_path / "words", SCM, "1;reboot"), tmp_path / "words", "HEAD") == ""  # not a version
    assert scm_version(_tagged(tmp_path / "plain", PACKAGE, "v1.0"), tmp_path / "plain", "HEAD") == ""  # not used by the build


@pytest.mark.req("SETUP-AUTO")
@pytest.mark.parametrize("backend", ["hatchling.build", "flit_scm:buildapi"])  # neither passes the name on
def test_the_detected_command_carries_the_version_and_an_explicit_one_does_not(tmp_path, monkeypatch, backend):
    monkeypatch.setattr(config, "INSTALL_COMMAND", None)
    tree = _tagged(tmp_path, SCM.replace("setuptools.build_meta", backend), "v4.0")
    state = {"source_dir": str(tree), "repo_dir": str(tree), "commit_sha": "HEAD"}
    assert sandbox_install_command(state) == "SETUPTOOLS_SCM_PRETEND_VERSION=4.0 pip install --quiet ."
    assert sandbox_install_command({**state, "install_command": "pip install ."}) == "pip install ."


@pytest.mark.req("SETUP-AUTO")
@pytest.mark.parametrize("requires, workflow, expected", [
    ("", None, "3.11"),
    (">=3.12", None, "3.12"),
    (">=3.8,<3.11", None, "3.8"),
    (">=3.10.2", "3.10", "3.10"),
    (">=3.12", "3.9", "3.12"),  # a lint job on an old Python does not decide
    ("nonsense", None, "3.11"),
    (">=4", None, "3.11"),
])
def test_the_python_satisfies_requires_python(tmp_path, requires, workflow, expected):
    _tree(tmp_path, **{"pyproject.toml": f"[project]\nname='x'\nrequires-python='{requires}'\n"})
    if workflow:
        (tmp_path / ".github" / "workflows").mkdir(parents=True)
        (tmp_path / ".github" / "workflows" / "ci.yml").write_text(
            f"jobs:\n  t:\n    steps:\n      - uses: astral-sh/setup-uv@v7\n        with:\n          python-version: '{workflow}'\n")
    assert workflow_python(tmp_path) == expected


@pytest.mark.req("SETUP-AUTO")
def test_the_dockerfile_and_the_code_agree_on_the_image_revision():
    dockerfile = (pathlib.Path(runner.__file__).parent / "Dockerfile").read_text(encoding="utf-8")
    assert f'LABEL {limits.REVISION_LABEL}="{limits.IMAGE_REVISION}"' in dockerfile


@pytest.mark.req("SETUP-AUTO")
@pytest.mark.parametrize("labels, builds", [(None, 1), ({}, 1), ({limits.REVISION_LABEL: limits.IMAGE_REVISION}, 0)])
def test_a_missing_or_outdated_image_is_built(monkeypatch, labels, builds):
    built = []

    def get(tag):
        if labels is None:
            raise runner.ImageNotFound("none")
        return SimpleNamespace(labels=labels)

    monkeypatch.setattr(runner, "client", lambda: SimpleNamespace(
        images=SimpleNamespace(get=get, build=lambda **kwargs: built.append(kwargs["tag"]))))
    assert runner.ensure_image() == limits.IMAGE and built == [limits.IMAGE] * builds


@pytest.mark.req("SETUP-AUTO")
@pytest.mark.parametrize("files, wanted", [
    ({"pyproject.toml": PACKAGE + f"[tool.pytest.ini_options]\naddopts='-q {COV}'\n"}, "pip install --quiet . pytest-cov"),
    ({"pyproject.toml": PACKAGE + "[tool.pytest.ini_options]\naddopts=['-n', 'auto', '--timeout=5']\n"},
     "pip install --quiet . pytest-timeout pytest-xdist"),
    ({"pytest.ini": f"[pytest]\naddopts = -ra\n  {COV}\n"}, "pip install --quiet pytest-cov"),
    ({"requirements.txt": "", "setup.cfg": f"[tool:pytest]\naddopts={COV} %(x)s\n"}, "pip install --quiet -r requirements.txt pytest-cov"),
    # pytest reads one file: the one it ignores asks for nothing.
    ({"pytest.ini": "[pytest]\n", "tox.ini": f"[pytest]\naddopts={COV}\n"}, "true"),
    # Not the plugin's option, though it looks alike.
    ({"pytest.ini": "[pytest]\naddopts = -p no:cacheprovider --covers -name\n"}, "true"),
    # --hash mode refuses an unhashed package, so nothing is added.
    ({"requirements.txt": "six==1.17.0 --hash=sha256:00\n", "pytest.ini": f"[pytest]\naddopts={COV}\n"},
     "pip install --quiet -r requirements.txt"),
    ({"pytest.ini": "not an ini file"}, "true"),
])
def test_a_pytest_plugin_the_settings_use_is_installed(tmp_path, files, wanted):
    assert detect_install(_tree(tmp_path, **files), "3.11") == wanted
