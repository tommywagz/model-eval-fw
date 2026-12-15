# Copyright 2026-2027 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""End-to-End Acceptance Tests for test_runner.py and devbench CLI."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def test_end_to_end_runner_and_replay_and_inspector(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    cache_dir = tmp_path / "cache"
    telemetry_dir = tmp_path / "telemetry"

    # 1. Execute test_runner.py in mock mode (using default model gemini-3.5-flash)
    cmd_run = [
        sys.executable,
        str(repo_root / "test_runner.py"),
        "--scenario",
        "complex_skill_synthesis",
        "--model",
        "gemini-3.5-flash",
        "--mode",
        "mock",
        "--cache-dir",
        str(cache_dir),
        "--telemetry-dir",
        str(telemetry_dir),
    ]
    proc1 = subprocess.run(cmd_run, capture_output=True, text=True, check=True)
    out1 = json.loads(proc1.stdout)
    assert out1["scenario_id"] == "complex_skill_synthesis"
    assert out1["model_alias"] == "gemini-3.5-flash"
    assert out1["passed"] is True
    assert out1["exit_code"] == 0
    assert out1["actor_critic_scores"]["composite_score"] == 5.0
    assert set(out1["actor_critic_scores"]["critics"].keys()) == {"qwen", "minimax", "kimi_k"}
    # System 1 baseline critic: Gemini Decision 1 via Vertex AI (replaced Jev)
    assert out1["system1_critic_model"] == "gemini-decision-1"
    s1 = out1["system1_evaluation"]
    assert s1["critic_model"] == "gemini-decision-1"
    assert s1["grading_source"] == "gemini-decision-1"
    assert s1["difficulty"] == "Hard" and s1["difficulty_weight"] == 0.50
    assert 1 <= s1["rubric_score"] <= 5
    assert s1["weighted_score"] == s1["rubric_score"] * 0.50
    assert out1["composite_score"] == s1["rubric_score"]
    assert out1["token_usage"]["system1"]["critic_model"] == "gemini-decision-1"
    trace = json.loads(Path(out1["trace_path"]).read_text(encoding="utf-8"))
    assert trace["system1_evaluation"]["critic_model"] == "gemini-decision-1"

    # 2. Execute test_runner.py with --replay against cached outputs
    cmd_replay = cmd_run + ["--replay"]
    proc2 = subprocess.run(cmd_replay, capture_output=True, text=True, check=True)
    out2 = json.loads(proc2.stdout)
    assert out2["replayed"] is True
    assert out2["cached"] is True
    assert out2["metrics_dict"] == out1["metrics_dict"]
    assert out2["system1_evaluation"]["rubric_score"] == s1["rubric_score"]
    assert out2["system1_evaluation"]["critic_model"] == "gemini-decision-1"

    # 3. Execute negative fixture verification (must return non-zero exit code and clean failure)
    cmd_neg = [
        sys.executable,
        str(repo_root / "test_runner.py"),
        "--scenario",
        "complex_skill_synthesis",
        "--model",
        "gemini-3.5-flash",
        "--mode",
        "mock",
        "--fixtures",
        str(repo_root / "fixtures" / "negative"),
        "--cache-dir",
        str(cache_dir),
        "--telemetry-dir",
        str(telemetry_dir),
    ]
    proc_neg = subprocess.run(cmd_neg, capture_output=True, text=True, check=False)
    assert proc_neg.returncode != 0
    out_neg = json.loads(proc_neg.stdout)
    assert out_neg["passed"] is False
    assert out_neg["actor_critic_scores"]["composite_score"] == 1.0
    assert out_neg["system1_evaluation"]["critic_model"] == "gemini-decision-1"
    assert out_neg["system1_evaluation"]["rubric_score"] == 1
    assert out_neg["system1_evaluation"]["passed"] is False
