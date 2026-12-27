"""check-pr on pull requests that change dependencies, in the real sandbox. Needs
Docker, the sandbox image and PyPI access for the install step (CI has all three)."""

import subprocess

import pytest

from cidra import config, gate
from cidra.sandbox.runner import Session, client

try:
    client().ping()
except Exception:  # noqa: BLE001 - no daemon: nothing to test here
    pytest.skip("Docker is not available", allow_module_level=True)

pytestmark = pytest.mark.req("VERIFY-DEPS")

TEST = "import six\nfrom calc import add\n\n\ndef test_add():\n    assert six.PY3 and add(1, 2) == 3\n"
GOOD, BAD = "def add(a, b):\n    return a + b\n", "def add(a, b):\n    return a - b\n"


def _check(tmp_path, monkeypatch, base, head):
    monkeypatch.setattr(config, "WORKTREE_ROOT", str(tmp_path / "worktrees"))
    monkeypatch.setattr(config, "INSTALL_COMMAND", None)
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)

    def git(*args):
        return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.autocrlf=false", *args],
                              cwd=repo, check=True, capture_output=True, text=True).stdout

    def commit(files):
        for name, text in files.items():
            (repo / name).write_bytes(text.encode())
        git("add", "-A")
        git("commit", "-q", "-m", "x")

    git("init", "-q")
    commit({"test_calc.py": TEST, **base})
    commit(head)
    return gate.check(str(repo), "HEAD~1", git("diff", "HEAD~1", "HEAD"), [])


def test_a_fix_that_drops_a_needed_dependency_is_not_verified(tmp_path, monkeypatch):
    # Before: judged against the environment built for the base, which still had six.
    verdict = _check(tmp_path, monkeypatch, {"requirements.txt": "six\n", "calc.py": BAD},
                     {"requirements.txt": "# none\n", "calc.py": GOOD})
    assert verdict.outcome == gate.NOT_VERIFIED, verdict.reason


def test_a_fix_that_adds_the_missing_dependency_is_verified(tmp_path, monkeypatch):
    verdict = _check(tmp_path, monkeypatch, {"requirements.txt": "# none\n", "calc.py": GOOD},
                     {"requirements.txt": "six\n"})
    assert verdict.outcome == gate.VERIFIED, verdict.reason


def test_an_install_never_sees_patched_code(tmp_path):
    (tmp_path / "requirements.txt").write_bytes(b"")
    (tmp_path / "build_hook.py").write_bytes(b"print('base')\n")
    diff = ("--- a/requirements.txt\n+++ b/requirements.txt\n@@ -0,0 +1 @@\n+six\n"
            "--- a/build_hook.py\n+++ b/build_hook.py\n@@ -1 +1 @@\n-print('base')\n+print('patched')\n")
    with Session(tmp_path) as session:
        assert session.apply_patch(diff).passed
        # The command runs in the networked container; `true` swallows the appended --target.
        seen = session.install("cat requirements.txt build_hook.py; true", patched=["requirements.txt"])
    assert seen.passed and "six" in seen.stdout_tail
    assert "base" in seen.stdout_tail and "patched" not in seen.stdout_tail


@pytest.mark.req("SETUP-DECLARED")
def test_a_fix_that_drops_a_test_package_named_in_tox_is_not_verified(tmp_path, monkeypatch):
    tox = "[testenv]\ndeps =\n    pytest\n    six\n"
    kept = _check(tmp_path / "kept", monkeypatch, {"tox.ini": tox, "calc.py": BAD}, {"calc.py": GOOD})
    assert kept.outcome == gate.VERIFIED, kept.reason
    dropped = _check(tmp_path / "dropped", monkeypatch, {"tox.ini": tox, "calc.py": BAD},
                     {"tox.ini": tox.replace("    six\n", ""), "calc.py": GOOD})
    assert dropped.outcome == gate.NOT_VERIFIED, dropped.reason
