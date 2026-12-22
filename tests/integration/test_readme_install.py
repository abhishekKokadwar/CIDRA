"""README quick start, step 3, as a stranger runs it (ROADMAP M4): the install line,
exactly as written, into a fresh venv, run from a directory outside this checkout, so
the source tree cannot stand in for a command the installed package lacks. Then the
README's `cidra check-pr` on a small repository must give a verdict. Needs network
(the install is from GitHub), Docker and the sandbox image (CI's sandbox job has all
three). No model and no key."""

import os
import pathlib
import re
import shlex
import subprocess
import sys

import pytest

from cidra.sandbox.runner import client

try:
    client().ping()
except Exception:  # noqa: BLE001 - no daemon: nothing to test here
    pytest.skip("Docker is not available", allow_module_level=True)

pytestmark = pytest.mark.req("M4-QUICKSTART")

ROOT = pathlib.Path(__file__).parents[2]
GIT = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]


def _readme_commands():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = readme.split("\n## Quick start", 1)[1].split("\n## ", 1)[0]
    lines = re.findall(r"(?m)^\S.*$", "".join(re.findall(r"```bash\n(.*?)```", section, re.S)))
    return {line.split()[0] + " " + line.split()[1]: line for line in lines}


def _stranger_env(tmp_path):
    """No PYTHONPATH, no developer .env, no model key, and nothing from this checkout."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CIDRA_", "PYTHON")) and "API_KEY" not in k}
    return {**env, "CIDRA_ENV_FILE": str(tmp_path / ".env"), "CIDRA_WORKTREE_ROOT": str(tmp_path / "worktrees"),
            "GITHUB_OUTPUT": str(tmp_path / "output.txt")}


def test_the_readme_install_has_the_commands_it_documents_and_gives_a_verdict(tmp_path):
    commands = _readme_commands()
    venv = tmp_path / "venv"
    subprocess.run([sys.executable, "-m", "venv", str(venv)], check=True)
    bin_dir = venv / ("Scripts" if os.name == "nt" else "bin")
    python = bin_dir / "python"
    env = _stranger_env(tmp_path)
    away = tmp_path / "elsewhere"
    away.mkdir()

    # The README's install line, run with the venv's pip, from outside the checkout.
    install = shlex.split(commands["pip install"])
    assert install[:2] == ["pip", "install"]
    subprocess.run([str(python), "-m", *install, "--quiet"], cwd=away, env=env, check=True, timeout=900)

    where = subprocess.run([str(python), "-c", "import cidra; print(cidra.__file__)"], cwd=away, env=env,
                           capture_output=True, text=True, check=True).stdout.strip()
    assert pathlib.Path(where).resolve().is_relative_to(venv.resolve()), where  # the installed package, not ROOT
    cidra = str(bin_dir / "cidra")
    usage = subprocess.run([cidra, "--help"], cwd=away, env=env, capture_output=True, text=True, check=True).stdout
    for name in ("check-pr", "verify"):
        assert name in usage, usage  # every command the quick start shows
    # The image build line points at a Dockerfile inside the installed package.
    sandbox = re.search(r'"\$\((python -c .*)\)"', commands["docker build"]).group(1)
    sandbox_dir = subprocess.run([str(python), *shlex.split(sandbox)[1:]], cwd=away, env=env,
                                 capture_output=True, text=True, check=True).stdout.strip()
    assert (pathlib.Path(sandbox_dir) / "Dockerfile").is_file(), sandbox_dir

    # The README's local check, word for word, on a repository with a failing test and a fix.
    check = shlex.split(commands["cidra check-pr"])
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "requirements.txt").write_text("")
    (repo / "calc.py").write_text("def add(a, b):\n    return a - b\n")
    (repo / "test_calc.py").write_text("from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n")
    base, head = check[check.index("--base") + 1], check[check.index("--head") + 1]
    subprocess.run(["git", "init", "-q", "-b", base], cwd=repo, check=True)
    subprocess.run([*GIT, "add", "-A"], cwd=repo, check=True)
    subprocess.run([*GIT, "commit", "-q", "-m", "failing"], cwd=repo, check=True)
    subprocess.run(["git", "checkout", "-q", "-b", head], cwd=repo, check=True)
    (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n")
    subprocess.run([*GIT, "commit", "-q", "-am", "fix"], cwd=repo, check=True)
    run = subprocess.run([cidra, *check[1:]], cwd=repo, env=env, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=900)
    assert run.returncode == 0, run.stdout[-3000:] + run.stderr[-3000:]
    assert (tmp_path / "output.txt").read_text() == "verdict=verified\n"
    assert "| `test_calc::test_add` (target) | failed | passed |" in run.stdout  # reproduced, then fixed

    # Replay the local example exactly as documented, without invoking a shell.
    diff, redirect, filename = commands["git diff"].partition(" > ")
    assert redirect and filename == "fix.diff"
    with (repo / filename).open("wb") as patch:
        subprocess.run(shlex.split(diff), cwd=repo, env=env, stdout=patch, check=True)
    verify = shlex.split(commands["cidra verify"])
    replay = subprocess.run([cidra, *verify[1:]], cwd=repo, env=env, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=900)
    assert replay.returncode == 0, replay.stdout[-3000:] + replay.stderr[-3000:]
    assert "| `test_calc::test_add` (target) | failed | passed |" in replay.stdout
