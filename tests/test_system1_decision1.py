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

"""Tests for the System 1 baseline critic: Gemini Decision 1 via Vertex AI.

Validates:
1. Registry + Model Factory wiring (`gemini-decision-1` -> VertexGenAIClient, same path as MIQs)
2. Runtime project / location / auth_mode pass-through and model-name env override
3. Deterministic mock-mode grading with invariance controls (temperature=0.0, seed=42)
4. Strict Pydantic output contract, canonical rubric mapping and token telemetry
5. CriticCache zero-token replay
6. Graceful failure handling (malformed output / transport errors -> structured diagnostics)
7. Deprecated Jev aliases execute Gemini Decision 1
8. End-to-end scenario runner integration (`system1_evaluation` payloads)
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path
from typing import Any, Dict, List

import pytest

from devbench.critics import (
    INVARIANCE_SEED,
    INVARIANCE_TEMPERATURE,
    RUBRIC_RATINGS,
    SYSTEM1_CRITIC_ALIAS,
    Decision1Critic,
    Decision1ParseError,
    JevOrchestrator,
    JevScenarioEvaluation,
    System1Evaluation,
    System1Orchestrator,
    parse_decision1_response,
    resolve_system1_critic_model,
    system1_critic_descriptor,
)
from devbench.models.base import ModelResponse
from devbench.models.factory import get_model_client, load_model_registry
from devbench.models.providers import VertexGenAIClient
from devbench.telemetry.cache import CriticCache

POSITIVE_ASSERTIONS = [
    {"name": "cloud_run_health_check", "passed": True, "detail": "healthy"},
    {"name": "iam_least_privilege_check", "passed": True, "detail": "ok"},
]
NEGATIVE_ASSERTIONS = [
    {"name": "cloud_run_health_check", "passed": False, "detail": "503"},
    {"name": "iam_least_privilege_check", "passed": False, "detail": "wildcard role"},
]


def _orch(tmp_path: Path, **kwargs: Any) -> System1Orchestrator:
    return System1Orchestrator(
        mode="mock",
        critic_cache=CriticCache(base_dir=tmp_path / "critic_cache"),
        cache_dir=tmp_path / "response_cache",
        **kwargs,
    )


def test_registry_entry_matches_assessed_model_contract() -> None:
    registry = load_model_registry()
    entry = registry[SYSTEM1_CRITIC_ALIAS]
    assert entry["provider"] == "vertex_genai"
    assert entry["model_name"] == "gemini-decision-1"
    assert entry["role"] == "critic"
    assert entry["location"] == "global"
    assert entry["generation_defaults"]["temperature"] == 0.0
    assert entry["generation_defaults"]["seed"] == 42
    assert entry["generation_defaults"]["max_output_tokens"] == 4096
    assert entry["cost_per_1k_input_usd"] > 0 and entry["cost_per_1k_output_usd"] > 0
    assert resolve_system1_critic_model() == "gemini-decision-1"
    assert system1_critic_descriptor()["provider"] == "vertex_genai"


@pytest.mark.parametrize("mode", ["mock", "live"])
def test_factory_resolves_vertex_genai_client_with_runtime_gcp_config(mode: str) -> None:
    client = get_model_client(
        SYSTEM1_CRITIC_ALIAS,
        mode=mode,
        project_id="my-linked-project",
        location="us-central1",
        use_vertex=True,
        auth_mode="vertex_rest",
        no_cache=True,
    )
    assert isinstance(client, VertexGenAIClient)
    assert client.provider == "vertex_genai"
    assert client.mode == mode
    assert client.project_id == "my-linked-project"
    assert client.location == "us-central1"
    assert client.resolve_use_vertex() is True
    assert client.auth_mode == "vertex_rest"
    assert client.cost_per_1k_input_usd == pytest.approx(0.0005)


def test_model_name_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_DECISION_1_MODEL_NAME", "gemini-decision-1-001")
    client = get_model_client(SYSTEM1_CRITIC_ALIAS, mode="mock", no_cache=True)
    assert client.model_name == "gemini-decision-1-001"
    assert client.alias == SYSTEM1_CRITIC_ALIAS


def test_mock_grading_is_deterministic_with_invariance_controls(tmp_path: Path) -> None:
    orch = System1Orchestrator(mode="mock", no_cache=True)
    kwargs = dict(
        scenario_id="oauth_api_enablement",
        candidate_output='{"granted_roles": ["roles/aiplatform.user"]}',
        assertions=POSITIVE_ASSERTIONS,
    )
    a = orch.evaluate_scenario(**kwargs)
    b = orch.evaluate_scenario(**kwargs)
    assert a.rubric_score == b.rubric_score == 5
    assert a.reasoning == b.reasoning
    assert orch.critic.last_call_params["temperature"] == INVARIANCE_TEMPERATURE == 0.0
    assert orch.critic.last_call_params["seed"] == INVARIANCE_SEED == 42
    assert orch.client.last_generation_params["temperature"] == 0.0
    assert orch.client.last_generation_params["seed"] == 42


def test_structured_contract_and_telemetry(tmp_path: Path) -> None:
    ev = _orch(tmp_path).evaluate_scenario(
        scenario_id="model_training",
        candidate_output="class Pipeline:\n    pass\n",
        assertions=POSITIVE_ASSERTIONS,
    )
    assert isinstance(ev, System1Evaluation)
    d = ev.to_dict()
    assert d["critic_model"] == "gemini-decision-1"
    assert 1 <= d["rubric_score"] <= 5
    assert d["rubric_rating"] == RUBRIC_RATINGS[d["rubric_score"]]
    assert d["normalized_score"] == d["rubric_score"] * 20.0
    assert d["difficulty"] == "Medium" and d["difficulty_weight"] == 0.30
    assert d["weighted_score"] == pytest.approx(d["rubric_score"] * 0.30)
    assert d["grading_source"] == "gemini-decision-1"
    assert isinstance(d["checks_evaluated"], list) and d["checks_evaluated"]
    assert isinstance(d["detected_anomalies"], list)
    tel = d["telemetry"]
    for key in ("input_tokens", "output_tokens", "total_tokens", "estimated_cost_usd", "latency_ms", "cached"):
        assert key in tel
    assert tel["total_tokens"] == tel["input_tokens"] + tel["output_tokens"] > 0
    assert tel["estimated_cost_usd"] > 0
    assert tel["cached"] is False
    assert "error" not in d


def test_negative_evidence_scores_one(tmp_path: Path) -> None:
    ev = _orch(tmp_path).evaluate_scenario(
        scenario_id="complex_skill_synthesis",
        candidate_output="deliberate_failure: unhandled_crash",
        assertions=NEGATIVE_ASSERTIONS,
    )
    assert ev.rubric_score == 1
    assert ev.passed is False
    assert ev.difficulty == "Hard" and ev.weighted_score == pytest.approx(0.5)
    assert any("cloud_run_health_check" in a for a in ev.detected_anomalies)


def test_critic_cache_zero_token_replay(tmp_path: Path) -> None:
    orch = _orch(tmp_path)
    kwargs = dict(scenario_id="storage_operations", candidate_output="ok output body", assertions=POSITIVE_ASSERTIONS)
    first = orch.evaluate_scenario(**kwargs)
    calls_after_first = orch.client.call_count
    second = orch.evaluate_scenario(**kwargs)
    assert orch.client.call_count == calls_after_first  # no additional model invocation
    assert second.telemetry.cached is True
    assert second.telemetry.total_tokens == 0
    assert second.rubric_score == first.rubric_score


@pytest.mark.parametrize(
    "raw",
    [
        '{"rubric_score": 4, "reasoning": "ok", "checks_evaluated": [], "detected_anomalies": []}',
        '```json\n{"rubric_score": "3", "reasoning": "fenced"}\n```',
        'Verdict follows: {"score": 2, "reasoning": "embedded", "detected_anomalies": "x",}',
    ],
)
def test_parse_decision1_response_repairs_common_formats(raw: str) -> None:
    verdict = parse_decision1_response(raw)
    assert 1 <= verdict.rubric_score <= 5


@pytest.mark.parametrize("raw", ["", "not json at all", '{"rubric_score": 9}'])
def test_parse_decision1_response_rejects_invalid(raw: str) -> None:
    with pytest.raises(Decision1ParseError):
        parse_decision1_response(raw)


class _StubClient:
    """Minimal stand-in for a BaseModelClient used to simulate Vertex failure modes."""

    alias = SYSTEM1_CRITIC_ALIAS
    model_name = "gemini-decision-1"
    provider = "vertex_genai"
    mode = "live"
    project_id = "p"
    location = "global"

    def __init__(self, text: str = "", exc: Exception | None = None) -> None:
        self.text, self.exc = text, exc

    def generate(self, prompt: str, system_instruction: str | None = None, **kwargs: Any) -> ModelResponse:
        if self.exc:
            raise self.exc
        return ModelResponse(text=self.text, raw_response={}, input_tokens=10, output_tokens=5, latency_ms=1.0)

    def estimate_cost(self, i: int, o: int) -> float:
        return 0.0


@pytest.mark.parametrize(
    "client,stage",
    [
        (_StubClient(text="<html>oops</html>"), "parse"),
        (_StubClient(exc=RuntimeError("503 backend unavailable")), "invoke"),
    ],
)
def test_graceful_failure_records_structured_error(client: _StubClient, stage: str) -> None:
    critic = Decision1Critic(mode="live", model_client=client, no_cache=True)  # type: ignore[arg-type]
    ev = critic.evaluate(scenario_id="oauth_api_enablement", candidate_output="{}", assertions=POSITIVE_ASSERTIONS)
    assert ev.grading_source == "deterministic_fallback"
    assert ev.error is not None and ev.error["stage"] == stage
    assert 1 <= ev.rubric_score <= 5


def test_deprecated_jev_alias_executes_gemini_decision_1() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        orch = JevOrchestrator(mode="mock", no_cache=True)
    assert any(issubclass(w.category, DeprecationWarning) for w in caught)
    ev = orch.evaluate_scenario(scenario_id="oauth_api_enablement", candidate_output='{"ok": true}')
    assert isinstance(ev, JevScenarioEvaluation)
    assert ev.critic_model == "gemini-decision-1"
    assert isinstance(orch.client, VertexGenAIClient)


def test_scenario_runner_records_system1_evaluation(tmp_path: Path) -> None:
    from devbench.scenarios.runner import execute_scenario_run

    res = execute_scenario_run(
        scenario_id="oauth_api_enablement",
        model_alias="gemini-3.5-flash",
        mode="mock",
        cache_dir=tmp_path / "cache",
        critic_cache_dir=tmp_path / "critic_cache",
        telemetry_dir=tmp_path / "telemetry",
        no_critics=True,
        assess_provider_tokens=False,
    )
    s1: Dict[str, Any] = res["system1_evaluation"]
    assert s1["critic_model"] == "gemini-decision-1"
    assert s1["grading_source"] == "gemini-decision-1"
    assert res["system1_critic_model"] == "gemini-decision-1"
    assert res["jev_evaluation"] == s1  # deprecated alias mirrors the System 1 payload
    assert res["rubric_score"] == s1["rubric_score"]
    assert res["token_usage"]["system1"]["total_tokens"] == s1["telemetry"]["total_tokens"]
    assert "system1_evaluation" in res["timing"]["phase_timings_ms"]
    trace = json.loads(Path(res["trace_path"]).read_text(encoding="utf-8"))
    assert trace["system1_evaluation"]["critic_model"] == "gemini-decision-1"
