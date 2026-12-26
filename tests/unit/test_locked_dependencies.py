"""The lock files hold what pyproject.toml asks for, and CI and the Action install from
them. pip checks the hashes themselves (--require-hashes) in every CI job."""

import pathlib
import re

import pytest
import yaml
from packaging.requirements import Requirement

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

ROOT = pathlib.Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.req("LOCKED-DEPS")
ENVIRONMENTS = [{"python_version": f"3.{n}", "python_full_version": f"3.{n}.0", "sys_platform": system, "extra": ""}
                for n in range(10, 15) for system in ("linux", "win32", "darwin")]


def _locked(name):
    """The pinned requirements; a pin without a hash fails here."""
    text = (ROOT / name).read_text(encoding="utf-8").replace("\\\n", " ")
    lines = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    assert all("--hash=sha256:" in line for line in lines)
    return [Requirement(line.split(" --hash")[0].strip()) for line in lines]


@pytest.mark.parametrize("name, groups", [("requirements.txt", []), ("requirements-dev.txt", ["dev", "ci"])])
def test_every_declared_dependency_is_locked_to_an_allowed_version(name, groups):
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    declared = config["project"]["dependencies"] + [
        d for g in groups for d in (config["project"]["optional-dependencies"] | config["dependency-groups"])[g]]
    locked = _locked(name)
    for wanted in map(Requirement, declared):
        for env in ENVIRONMENTS:
            if wanted.marker and not wanted.marker.evaluate(env):
                continue
            pins = [p for p in locked if p.name == wanted.name and (not p.marker or p.marker.evaluate(env))]
            assert len(pins) == 1, f"{wanted} on {env}: {pins}; run scripts/lock.sh"
            version = re.fullmatch(r"==(.+)", str(pins[0].specifier))[1]
            assert wanted.specifier.contains(version, prereleases=True), f"{wanted} is locked to {version}"


def test_ci_tests_the_versions_the_action_installs():
    action, ci = ({(r.name, str(r.specifier)) for r in _locked(f)} for f in ("requirements.txt", "requirements-dev.txt"))
    assert action <= ci


def test_nothing_is_installed_unlocked_except_the_nightly_newest_versions():
    installs = []
    for f in [*(ROOT / ".github").rglob("*.yml"), ROOT / "action.yml"]:
        config = yaml.safe_load(f.read_text(encoding="utf-8"))
        for job in config.get("jobs", {"": config.get("runs", {})}).values():
            installs += [(line.strip(), step.get("if")) for step in job.get("steps", [])
                         for line in step.get("run", "").splitlines() if re.search(r'pip"? install', line)]
    assert len(installs) >= 6
    unlocked = [i for i in installs if not re.search(r"--require-hashes|--no-deps|dist/\*\.whl", i[0])]
    assert {when for _, when in unlocked} == {"inputs.latest == 'true'"}, unlocked
