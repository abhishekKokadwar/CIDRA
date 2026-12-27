"""The gate on its own (ROADMAP M8): judge a diff, whoever wrote it, with no model.

check() runs the same steps the repair pipeline runs after a patch exists, using
the same node functions: the audit, reproduction of the failure, the patch on a
clean copy, and verification. `cidra verify` and the check-PR Action mode call
it; the pipeline's graph calls those nodes one by one.
"""

import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

from cidra import config

VERIFIED, REFUSED, NOT_VERIFIED, NOT_REPRODUCED, ERROR = "verified", "refused", "not_verified", "not_reproduced", "error"

_HEADLINES = {
    VERIFIED: "✅ **Verified by CIDRA**: the failure was reproduced, this diff makes the failing tests pass, "
              "and no test that passed now fails.",
    REFUSED: "⛔ **Refused by CIDRA's audit gate**: this diff was not run.",
    NOT_VERIFIED: "❌ **Not verified by CIDRA**",
    NOT_REPRODUCED: "⚠️ **Not checked**: CIDRA could not reproduce the failure, so there is nothing to verify against.",
    ERROR: "⚠️ **Not checked**: CIDRA could not run the check.",
}


@dataclass
class Verdict:
    outcome: str
    reason: str = ""
    state: Any = field(default_factory=dict)  # a DebugState, built up as the check runs

    @property
    def verified(self) -> bool:
        return self.outcome == VERIFIED

    def markdown(self) -> str:
        """A PR comment or job summary: the verdict, why, and the evidence block."""
        from cidra.evidence import render
        lines = [_HEADLINES[self.outcome]]
        if self.outcome == NOT_VERIFIED and self.state.get("regressions"):
            lines[0] += " — the patch introduced a new failure."
        if self.outcome == REFUSED:
            lines += ["", *(f"- {r}" for r in self.state.get("patch_audit_reasons") or [])]
        elif self.reason and not self.verified:
            lines += ["", self.reason]
        return "\n".join(lines + render(self.state))


def check(source: str, sha: str, diff: str, targets: list[str],
          install: Optional[str] = None, test: Optional[str] = None) -> Verdict:
    """Judge `diff` against the failing commit `sha` of the repository at `source`.
    `targets` are the tests that must go from failing to passing."""
    from cidra.nodes.audit import audit_patch
    from cidra.nodes.checkout import prepare_checkout, remove_checkout
    from cidra.nodes.environment import close_session, install_deps, prepare_sandbox, session_for, workflow_env, workflow_python
    from cidra.nodes.fix import verify_fix
    from cidra.nodes.reproduce import reproduce_once

    run_id = f"verify-{uuid.uuid4().hex[:8]}"
    state: Any = {"run_id": run_id, "install_command": install, "test_command": test,
                  "ci_failing_tests": targets, "commit_sha": sha, "repo_dir": source, "fix_diff": diff}
    try:
        tree = prepare_checkout(run_id, source, sha)
        state.update(source_dir=str(tree), python_version=workflow_python(tree), ci_env=workflow_env(tree))
        # Before any sandbox work: a refused diff is never run, whatever wrote it.
        state.update(audit_patch(state))
        if not state.get("patch_audit_ok"):
            return Verdict(REFUSED, "; ".join(state.get("patch_audit_reasons") or []), state)
        state.update(prepare_sandbox(state))
        if state.get("env_ready") is not False:
            state.update(install_deps(state))
        if state.get("env_ready") is False:
            return Verdict(ERROR, f"Could not set up the sandbox: {state.get('analysis_error')}", state)
        state.update(reproduce_once(state))
        if any(run.timed_out for run in state.get("repro_results") or []):
            return Verdict(NOT_REPRODUCED, f"The tests did not finish within {config.CONTAINER_TIMEOUT} seconds. Set a shorter "
                                           "test command, such as `pytest -q tests/test_calc.py 2>&1`, in the Action's "
                                           "test_command or the CLI's CIDRA_TEST_COMMAND.", state)
        if not state.get("reproduced"):
            return Verdict(NOT_REPRODUCED, f"Not reproduced, so there is nothing to verify: {state.get('analysis_error')}", state)
        if not state.get("target_tests"):
            return Verdict(NOT_REPRODUCED, "CIDRA could not identify a failing test in the sandbox report or log.", state)
        session = session_for(run_id)
        if session is None:
            return Verdict(ERROR, "The sandbox session closed before the patch could be applied.", state)
        applied = session.apply_patch(diff)
        if not applied.passed:
            return Verdict(NOT_VERIFIED, f"The patch does not apply to {sha}:\n"
                                         f"{(applied.stdout_tail or applied.stderr_tail)[-1000:]}", state)
        state.update(verify_fix({**state, "patch_applied": True}))
    except Exception as e:  # noqa: BLE001 - no Docker, no image, not a git repo
        return Verdict(ERROR, f"Could not run the verification: {e}", state)
    finally:
        close_session(run_id)
        remove_checkout(run_id)
    if state.get("verified"):
        return Verdict(VERIFIED, "", state)
    return Verdict(NOT_VERIFIED, f"Not verified: {state.get('verify_note')}{_unrelated_hint(targets, state)}", state)


def _unrelated_hint(asked: list[str], state: Any) -> str:
    """What to do when the patch fixed some of the base's failures and nobody said
    which ones it was for: the rest may be old failures the sandbox cannot help."""
    every = state.get("target_tests") or []
    red = [t for t in every if t in (state.get("verify_failing_tests") or [])]
    now_pass = [t for t in every if t not in red]
    fixed = len(now_pass)
    if asked or not red or not fixed or state.get("regressions"):
        return ""
    # A block to paste. The ids are the repository's, so nothing in one may end the block.
    listed = "\n".join(f"  {t}" for t in now_pass[:20] if not re.search(r"[`\r\n]", t))
    return (f".\n\n{fixed} of the {fixed + len(red)} tests failing on the base now pass. If the others are unrelated to "
            "this change, name the tests it is meant to fix: the Action's `targets` input, or `--target`"
            + (f". The tests that now pass{' (the first 20)' if fixed > 20 else ''}:\n\n```yaml\ntargets: |\n{listed}\n```" if listed else ""))
