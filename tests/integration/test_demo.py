"""The demo in examples/ as its README says to run it. Needs bash, git and Docker."""

import os
import pathlib
import subprocess
import sys

import pytest

from cidra.sandbox.runner import client

if os.name == "nt":
    pytest.skip("`bash` may be WSL on Windows; CI runs this on Linux", allow_module_level=True)
try:
    client().ping()
except Exception:  # noqa: BLE001 - no daemon: nothing to test here
    pytest.skip("Docker is not available", allow_module_level=True)

ROOT = pathlib.Path(__file__).parents[2]


@pytest.mark.req("M4-QUICKSTART")
def test_the_demo_tells_a_fix_from_a_wrong_fix_and_a_weakened_test(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CIDRA_", "GITHUB_")) and "API_KEY" not in k}
    env |= {"PATH": f"{pathlib.Path(sys.executable).parent}:{env['PATH']}", "CIDRA_ENV_FILE": os.devnull}
    run = subprocess.run(["bash", str(ROOT / "examples" / "demo.sh")], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=900)
    assert run.returncode == 0, run.stdout + run.stderr
    assert [line for line in run.stdout.splitlines() if line.startswith("verdict=")] == [
        "verdict=verified, exit 0", "verdict=not_verified, exit 1", "verdict=refused, exit 1"]
    assert "| `test_calc::test_add` (target) | failed | passed |" in run.stdout
    assert "| `test_calc::test_add` (target) | failed | failed |" in run.stdout
