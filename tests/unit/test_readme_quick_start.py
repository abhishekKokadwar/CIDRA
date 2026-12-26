"""The README quick start must keep working as action.yml and the CLI change (ROADMAP M4).
It leads with the check on pull requests (no model, no key); repair is in section 5."""

import pathlib
import re
import shlex
import sys
import textwrap

import pytest
import yaml

from cidra import cli, gate

ROOT = pathlib.Path(__file__).parents[2]
pytestmark = pytest.mark.req("M4-QUICKSTART")


def _action():
    return yaml.safe_load((ROOT / "action.yml").read_text(encoding="utf-8"))


def _section(heading):
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    return readme.split(f"\n{heading}", 1)[1].split("\n## ", 1)[0]


def _workflow(heading):
    block = re.search(r"```yaml\n(.*?)```", _section(heading), re.S).group(1)
    return yaml.safe_load(textwrap.dedent(block))  # a block inside a numbered list is indented


def _cidra_step(job):
    return next(s for s in job["steps"] if s.get("uses", "").startswith("abhishekKokadwar/CIDRA@"))


def test_the_quick_start_checks_pull_requests_with_no_model_and_no_key():
    workflow = _workflow("## Quick start")
    example = ROOT / "examples" / "cidra-check.yml"
    assert yaml.safe_load(example.read_text(encoding="utf-8")) == workflow
    job = workflow["jobs"]["check"]
    step = _cidra_step(job)
    assert workflow[True] == "pull_request"  # YAML reads the key `on` as True
    assert step["with"]["mode"] == "check-pr" and set(step["with"]) <= set(_action()["inputs"])
    assert job["permissions"] == {"contents": "read", "pull-requests": "write"}
    checkout = job["steps"][0]["with"]
    assert checkout["fetch-depth"] == 0 and checkout["persist-credentials"] is False
    text = _section("## Quick start")
    for absent in ("secrets.", "api_key", "CIDRA_API_KEY", "webhook", "enable_pr_creation", "cidra dashboard"):
        assert absent not in text, absent  # repair, keys and webhooks stay out of the onboarding path


def test_the_quick_start_shows_every_verdict_the_check_can_give():
    text = _section("## Quick start")
    for outcome, headline in gate._HEADLINES.items():
        label = re.search(r"\*\*.+?\*\*", headline).group(0)
        assert label in text, outcome
        if why := re.search(r"could not [a-z ]+", headline):  # the two kinds of "Not checked"
            assert why.group(0) in text, outcome
    assert "does not guarantee the fix is correct beyond what your tests check" in text
    assert "unrelated pre-existing failures can remain" in text
    assert "failed → passed" in text
    assert "SETUPTOOLS_SCM_PRETEND_VERSION" in text


def test_the_quick_starts_local_commands_are_ones_cidra_accepts(monkeypatch):
    text = _section("## Quick start")
    commands = re.findall(r"(?m)^cidra .*$", "".join(re.findall(r"```bash\n(.*?)```", text, re.S)))
    assert {c.split()[1] for c in commands} == {"check-pr", "verify"}
    seen = []
    monkeypatch.setattr(cli, "check_pr_run", lambda args: seen.append(args) or 0)
    monkeypatch.setattr(cli, "verify_run", lambda args: seen.append(args) or 0)
    for command in commands:
        monkeypatch.setattr(sys, "argv", shlex.split(re.sub(r"<[^>]*>", "x", command)))
        with pytest.raises(SystemExit) as exit:
            cli.main()
        assert exit.value.code == 0, command  # argparse exits 2 on a flag it does not know
    assert len(seen) == len(commands)
    check, verify = seen
    assert verify.sha == check.base
    assert verify.patch == "fix.diff" and verify.target == ["test_calc.py::test_add"]
    assert f"git diff {check.base}...{check.head} > {verify.patch}" in text


def test_the_repair_workflow_passes_only_inputs_the_action_has():
    job = _workflow("## 5. GitHub Actions Integration")["jobs"]["repair"]
    assert set(_cidra_step(job)["with"]) <= set(_action()["inputs"])
    assert {"contents": "write", "pull-requests": "write", "actions": "read"}.items() <= job["permissions"].items()


def test_every_action_input_reaches_cidra():
    action = _action()
    runs = yaml.safe_dump(action["runs"])
    assert [name for name in action["inputs"] if not re.search(rf"inputs\.{name}\b", runs)] == []


def test_the_action_and_the_cli_install_pin_the_same_commit():
    # Until a release has check-pr, both pin one commit: `pip install cidra` gets a release
    # without it, and @main would move under a reader between the workflow and the install.
    ref = _cidra_step(_workflow("## Quick start")["jobs"]["check"])["uses"].split("@", 1)[1]
    assert re.fullmatch(r"[0-9a-f]{40}", ref), ref
    text = _section("## Quick start")
    assert f'pip install "cidra @ git+https://github.com/abhishekKokadwar/CIDRA@{ref}"' in text
    assert "@main" not in text and not re.search(r"(?m)^pip install cidra\s*$", text)


def test_every_third_party_action_users_copy_is_pinned_to_a_commit():
    for name in ("README.md", "examples/cidra-check.yml"):
        uses = re.findall(r"uses: ([\w./-]+@\S+)", (ROOT / name).read_text(encoding="utf-8"))
        others = [u for u in uses if not u.startswith("abhishekKokadwar/CIDRA@")]
        assert others and all(re.search(r"@[0-9a-f]{40}$", u) for u in others), name
