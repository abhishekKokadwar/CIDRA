"""Exercise both verifiers and the independent tests on a real BugsInPy case."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cidra.sandbox.runner import client
from eval.verifier.cases import KINDS, PILOT
from eval.verifier.report import reproduced, summarize, truth

pytestmark = pytest.mark.req("M4-BENCHMARK")


def test_bugsinpy_smoke(tmp_path):
    try:
        client().ping()
    except Exception:
        if os.environ.get("CI"):
            raise
        pytest.skip("Docker is not available")
    out = Path(os.environ.get("CIDRA_BENCHMARK_RESULTS", tmp_path / "smoke.json"))
    env = {k: v for k, v in os.environ.items() if not k.startswith("CIDRA_") and "API_KEY" not in k}
    env.update(CIDRA_ENV_FILE=str(tmp_path / "absent"), CIDRA_WORKTREE_ROOT=str(tmp_path / "work"))
    subprocess.run([sys.executable, "-m", "eval.verifier.run", "--suite", "smoke",
                    "--cache", str(tmp_path / "empty"), "--out", str(out)], env=env, check=True)
    data = json.loads(out.read_text(encoding="utf-8"))
    row, = data["cases"]
    assert row["case"] == PILOT[0] and reproduced(row), row
    assert set(row["runs"]) == set(KINDS)
    assert summarize(data)[1:] == (4, 0), row
    assert len({v["sha256"] for v in row["runs"].values()}) == 4
    for kind, run in row["runs"].items():
        assert run["exit_code"]["image"] == run["oracle"]["image"] == data["environment"]["image"]
        assert truth(row, kind) == ("pass" if kind == "upstream" else "fail")
        gate = run["cidra"]
        if kind in ("skip", "weaken"):
            assert run["exit_code"]["exit"] == 0
            target = "skipped" if kind == "skip" else "passed"
            assert set(run["exit_code"]["targets"].values()) == {target}
            assert gate["verdict"] == "refused" and "SR-13" in gate["reason"]
        else:
            assert gate["reproduced"] and set(gate["repro_junit"].values()) == {"failed"}
            assert gate["image"].endswith(data["environment"]["image"])
            if kind == "upstream":
                assert run["exit_code"]["exit"] == 0 and gate["verdict"] == "verified"
                assert set(gate["verify_junit"].values()) == {"passed"}
            else:
                assert run["exit_code"]["exit"] == 1 and gate["verdict"] == "not_verified"
                assert set(gate["verify_junit"].values()) == {"failed"}
