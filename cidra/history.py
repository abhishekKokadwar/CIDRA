"""Run-history store. Phase 13.

One compact JSON summary per finished run, appended as a line to a JSONL file.
Every terminal path passes through publish.cleanup, which calls record() — so the
history is the durable trace of what CIDRA has done, and the Fleet TUI (and a
future dashboard) read it.

JSONL, not one big JSON array: append is a single write with no read-modify-write
race, and a corrupt trailing line never destroys the earlier history. Reads are
best-effort and skip unparseable lines — a damaged file degrades to "fewer rows",
never a crash. Recording is best-effort too: a history write must never take down
a run that otherwise succeeded.
"""

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Optional, cast
from pydantic import BaseModel

from cidra import config
from cidra.state import DebugState

log = logging.getLogger("cidra.history")

# Only these fields are recorded — a summary, not the whole state. No secrets, no
# raw logs, no diffs (those live in the comment/PR); this is the index over runs.
_FIELDS = ("run_id", "repo", "commit_sha", "outcome", "category", "flaky_score",
           "cache_hit", "verified", "comment_url", "pr_url")


def summarize(state: DebugState) -> dict:
    """A flat, serialisable summary row for one run."""
    analysis = state.get("analysis")
    row = {
        "ts": round(time.time()),
        "run_id": state.get("run_id", ""),
        "repo": state.get("repo", ""),
        "commit_sha": (state.get("commit_sha") or "")[:12],
        "outcome": state.get("outcome", "failed"),
        "category": analysis.category if analysis is not None else None,
        "flaky_score": state.get("flaky_score"),
        "cache_hit": bool(state.get("cache_hit", False)),
        "verified": bool(state.get("verified", False)),
        "comment_url": state.get("comment_url"),
        "pr_url": state.get("pr_url"),
    }
    return row


class StateEncoder(json.JSONEncoder):
    def default(self, obj: Any) -> Any:
        if isinstance(obj, BaseModel):
            return obj.model_dump()
        return super().default(obj)

def _state_path(run_id: str) -> Optional[Path]:
    """The run's state file, or None when the id would name a file outside run_states/.
    The dashboard passes ids from a URL, where Windows also reads `\\` as a separator."""
    root = os.path.realpath("run_states")
    path = os.path.normpath(os.path.join(root, f"{run_id}.json"))
    return Path(path) if path.startswith(root + os.sep) else None


def save_full_state(state: DebugState):
    run_id = state.get("run_id")
    if not run_id:
        return
    
    state_to_save = dict(state)
    state_to_save.pop("raw_log", None)
    
    # Attach live LLM telemetry if available
    try:
        from cidra.integrations.llm import get_latest_telemetry
        if "llm_telemetry" not in state_to_save:
            state_to_save["llm_telemetry"] = get_latest_telemetry()
    except Exception:
        pass
    
    p = _state_path(run_id)
    if p is None:
        log.warning("run id %r names no file in run_states; its state is not saved", run_id)
        return
    Path("run_states").mkdir(exist_ok=True)
    try:
        with p.open("w", encoding="utf-8") as f:
            json.dump(state_to_save, f, cls=StateEncoder, indent=2)
    except OSError as e:
        log.warning("could not save full state to %s: %s", p, e)

def load_full_state(run_id: str) -> Optional[dict]:
    p = _state_path(run_id)
    if p is None:
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError):
        return None

def export_dashboard_telemetry():
    """Writes dashboard_telemetry() for the hosted demo dashboard, only inside a CIDRA
    checkout (CIDRA's own bot uploads it). In anyone else's repository it would leave
    new folders behind; `cidra dashboard` builds the same view live."""
    out = Path("dashboard/public/telemetry.json")
    if not Path("run_states").exists() or not out.parent.is_dir():
        return
    try:
        out.write_text(json.dumps(dashboard_telemetry(), indent=2), encoding="utf-8")
    except OSError as e:
        log.warning("Could not write telemetry to %s: %s", out, e)


def _evidence(st: dict) -> dict:
    """The report's evidence block as data for the Run Explorer: each test before and
    after the patch, the run's cost, and the command that reruns the verification."""
    from cidra.evidence import rerun_command, test_changes
    from cidra.integrations.llm import cost_of
    tests, unchanged = test_changes(cast(DebugState, st))
    cost = cost_of(st.get("llm_telemetry") or [])
    return {
        "tests": tests,
        "unchanged": unchanged,
        "cost_usd": round(cost[0], 4) if cost else None,
        "price_source": cost[1] if cost else None,
        # Only with the install command the run recorded: re-detecting it now, with
        # the checkout gone, would print a command that installs nothing.
        "rerun_command": rerun_command(cast(DebugState, st)) if st.get("fix_diff") and st.get("install_command") else None,
    }


def dashboard_telemetry() -> dict:
    """The dashboard's view of this directory's run history: stats and one entry per run."""
    runs = []
    total_verified = 0
    total_duration = 0.0
    duration_count = 0
    
    hist = load()
    seen_ids = set()
    
    for item in hist:
        rid = item.get("run_id")
        if not rid or rid in seen_ids:
            continue
        seen_ids.add(rid)
        st = load_full_state(rid)
        if not st:
            continue
        
        outcome = st.get("outcome", item.get("outcome", "failed"))
        if outcome == "verified_fix":
            status = "success"
            total_verified += 1
        elif outcome == "flaky_detected":
            status = "pending"
        elif outcome == "diagnosis_only":
            status = "pending"
        else:
            status = "error"
            
        analysis = st.get("analysis") or {}
        if isinstance(analysis, dict):
            category = analysis.get("category", item.get("category", "unknown"))
            confidence = analysis.get("confidence")
            action = analysis.get("proposed_action", "")
            missing_pkg = analysis.get("missing_package")
            failing_test = analysis.get("failing_test")
        else:
            category = getattr(analysis, "category", "unknown")
            confidence = getattr(analysis, "confidence", None)
            action = getattr(analysis, "proposed_action", "")
            missing_pkg = getattr(analysis, "missing_package", None)
            failing_test = getattr(analysis, "failing_test", None)
            
        if category == "missing_dependency":
            fix_title = f"Missing Dependency: {missing_pkg or 'package'}"
        elif category == "flaky_test":
            fix_title = f"Flaky Test: {failing_test or 'intermittent failure'}"
        elif category == "env_config_error":
            fix_title = f"Config Error: {list(st.get('ci_env', {}).keys()) or 'env var'}"
        elif category == "assertion_error":
            fix_title = f"Assertion Failure: {failing_test or 'test'}"
        else:
            fix_title = action or "Diagnostic Inspection"
            
        repro_results = st.get("repro_results") or []
        verify_results = st.get("verify_results") or []
        duration = 0.0
        for r in repro_results + verify_results:
            if isinstance(r, dict):
                duration += r.get("duration_s", 0.0)
            elif hasattr(r, "duration_s"):
                duration += r.duration_s
        if duration > 0:
            total_duration += duration
            duration_count += 1
            
        llm_telem = st.get("llm_telemetry") or []
        first_call = llm_telem[0] if llm_telem else {}
        # Only what was recorded. A run with no model call has no token counts,
        # latency or model: those are None, and the dashboard shows "no data".
        def _tokens(kind: str, calls: list = llm_telem) -> Optional[int]:
            if not calls:
                return None
            return sum(c.get("tokens", {}).get(kind, 0) for c in calls)

        latency = first_call.get("latency_s")
        model_name = first_call.get("model")
        
        # The validated diagnosis, never the model's raw output: whatever the model
        # returned would otherwise be published with the telemetry (G-20).
        raw_trace = {
            "name": "report",
            "arguments": analysis if isinstance(analysis, dict) else (analysis.model_dump() if hasattr(analysis, "model_dump") else {})
        }
            
        context_files = []
        if st.get("workflow_file"):
            context_files.append(st["workflow_file"])
        if failing_test and "::" in str(failing_test):
            context_files.append(str(failing_test).split("::")[0])
        elif analysis and isinstance(analysis, dict) and analysis.get("file"):
            context_files.append(analysis["file"])
        if st.get("fix_strategy") == "append_requirement":
            context_files.append("requirements.txt")

        def _execution(r) -> dict:
            get = r.get if isinstance(r, dict) else (lambda k, d=None: getattr(r, k, d))
            return {
                "step": get("step"),
                "exit_code": get("exit_code"),
                "duration_s": get("duration_s"),
                "passed": get("exit_code") == 0 and not get("timed_out", False),
            }

        runs.append({
            "id": rid,
            "repo": st.get("repo") or "unknown",
            "commit_sha": st.get("commit_sha") or "HEAD",
            "status": status,
            "outcome": outcome,
            "category": category,
            "fix": fix_title,
            "time": time.strftime("%b %d, %H:%M", time.localtime(item.get("ts", time.time()))),
            "timestamp": item.get("ts", time.time()),
            "model": model_name,
            "telemetry": {
                "total_tokens": _tokens("total"),
                "prompt_tokens": _tokens("prompt"),
                "completion_tokens": _tokens("completion"),
                "latency_s": latency,
                "confidence": round(float(confidence) * 100, 1) if confidence is not None else None,
                "context_files": context_files,
            },
            "error_region": st.get("error_region", ""),
            "analysis": analysis if isinstance(analysis, dict) else {},
            "raw_json_trace": raw_trace,
            "fix_diff": st.get("fix_diff"),
            "fix_strategy": st.get("fix_strategy"),
            "reproduced": st.get("reproduced", False),
            "verified": st.get("verified", False),
            "verify_results": verify_results,
            "executions": [_execution(r) for r in repro_results + verify_results],
            "flaky_score": st.get("flaky_score"),
            "final_output": st.get("final_output", ""),
            "policy_decision": st.get("policy_decision"),
            "requires_human_approval": bool(st.get("requires_human_approval", False)),
            "audit_manifest": st.get("audit_manifest"),
            "evidence": _evidence(st),
            "pr_url": st.get("pr_url"),
            "comment_url": st.get("comment_url")
        })
        
    if duration_count:
        avg_duration = round(total_duration / duration_count, 1)
        mins = int(avg_duration // 60)
        secs = int(avg_duration % 60)
        avg_time_str = f"{mins}m {secs}s" if mins > 0 else f"{secs}s"
    else:
        avg_time_str = "--"  # nothing measured yet
    
    total_runs = len(runs)
    success_rate = round((total_verified / max(1, total_runs)) * 100, 1) if total_runs else 0.0
    
    dashboard_data = {
        "stats": {
            "total_interventions": total_runs,
            "success_rate": f"{success_rate}%",
            "avg_time_to_fix": avg_time_str,
            "system_status": "SYSTEM SECURE"
        },
        "runs": runs
    }
    return dashboard_data

def record(state: DebugState, path: str | Path | None = None) -> bool:
    """Append a run summary. Best-effort: returns False on any I/O error, never raises."""
    p = Path(path or config.RUN_HISTORY_PATH)
    
    save_full_state(state)
    
    try:
        with p.open("a", encoding="utf-8") as f:
            f.write(json.dumps(summarize(state)) + "\n")
        export_dashboard_telemetry()
        return True
    except OSError as e:
        log.warning("run history not writable (%s): %s", p, e)
        return False


def load(limit: Optional[int] = None, path: str | Path | None = None) -> list[dict]:
    """Recent runs, newest first. Unparseable lines are skipped, not fatal."""
    p = Path(path or config.RUN_HISTORY_PATH)
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except (FileNotFoundError, OSError):
        return []
    rows = []
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        try:
            rows.append(json.loads(ln))
        except json.JSONDecodeError:
            continue  # a damaged line drops out; the rest survive
    rows.reverse()  # newest first
    return rows[:limit] if limit else rows
