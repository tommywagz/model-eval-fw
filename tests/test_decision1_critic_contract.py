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

"""Unit tests: grading contract of the System 1 baseline critic (Gemini Decision 1).

Contract under test (``vertex-decision1-critic`` skill, section 3):

1. Deterministic invariance: ``temperature=0.0`` and ``seed=42`` on every grading call.
2. Structured, Pydantic-validated output with canonical 1-5 rubric normalisation.
3. Difficulty weights Easy / Medium / Hard = 0.20 / 0.30 / 0.50 and ``weighted_score = score * weight``.
4. ``CriticCache`` replay (zero redundant model calls) unless ``no_cache=True``.
5. Token / cost / latency telemetry.
6. Graceful failure handling: malformed output or transport errors yield structured diagnostics.
7. Mock-mode parity: ``mode="mock"`` exercises the same parse / validate / cache / telemetry pipeline.

All tests are hermetic (mock mode or stub clients; caches live under ``tmp_path``).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from pydantic import ValidationError

from devbench.critics import (
    DIFFICULTY_WEIGHTS,
    INVARIANCE_SEED,
    INVARIANCE_TEMPERATURE,
    RUBRIC_RATINGS,
    SCENARIO_EVALUATION_SPECS,
    SYSTEM1_CONTRACT_MARKER,
    SYSTEM1_CRITIC_ALIAS,
    SYSTEM1_PROMPT_VERSION,
    Decision1Critic,
    Decision1ParseError,
    Decision1Verdict,
    System1AggregateEvaluation,
    System1Evaluation,
    System1Orchestrator,
    System1Telemetry,
    aggregate_system1_evaluations,
    collect_observable_evidence,
    compute_composite_score,
    load_rubric_weights,
    parse_decision1_response,
)
from devbench.critics.decision1 import build_decision1_prompt, build_system_instruction, get_system1_scenario_spec
from devbench.models.base import ModelResponse, VertexModelAccessError
from devbench.models.providers import VertexGenAIClient
from devbench.scenarios.runner import SCENARIO_CATALOG
from devbench.telemetry.cache import CriticCache

EXPECTED_WEIGHTS = {"Easy": 0.20, "Medium": 0.30, "Hard": 0.50}

ALL_PASS = [
    {"name": "cloud_run_health_check", "passed": True, "detail": "healthy"},
    {"name": "iam_least_privilege_check", "passed": True, "detail": "ok"},
]
ALL_FAIL = [
    {"name": "cloud_run_health_check", "passed": False, "detail": "503"},
    {"name": "iam_least_privilege_check", "passed": False, "detail": "wildcard role"},
]

#: Keys mandated by the skill for the structured System 1 grading output.
REQUIRED_EVALUATION_KEYS = {
    "scenario_id",
    "critic_model",
    "rubric_score",
    "rubric_rating",
    "normalized_score",
    "difficulty",
    "difficulty_weight",
    "weighted_score",
    "reasoning",
    "checks_evaluated",
    "detected_anomalies",
    "telemetry",
}
REQUIRED_TELEMETRY_KEYS = {"input_tokens", "output_tokens", "total_tokens", "estimated_cost_usd", "latency_ms", "cached"}


def _checks(passed: int, total: int) -> List[Dict[str, Any]]:
    return [{"name": f"check_{i}", "passed": i < passed, "detail": "ok" if i < passed else "failed"} for i in range(total)]


def _mock_orchestrator(tmp_path: Path, **kwargs: Any) -> System1Orchestrator:
    kwargs.setdefault("critic_cache", CriticCache(base_dir=tmp_path / "critic_cache"))
    return System1Orchestrator(mode="mock", cache_dir=tmp_path / "response_cache", **kwargs)


def _verdict(score: Any = 4, **extra: Any) -> str:
    payload: Dict[str, Any] = {
        "rubric_score": score,
        "rubric_rating": "Good / Proficient",
        "reasoning": "Evidence-backed justification.",
        "checks_evaluated": [{"name": "cloud_run_health_check", "passed": True, "detail": "healthy"}],
        "detected_anomalies": [],
    }
    payload.update(extra)
    return json.dumps(payload)


class StubClient:
    """Scripted stand-in for the Vertex client: each call returns the next text or raises the next exception."""

    alias = SYSTEM1_CRITIC_ALIAS
    model_name = "gemini-decision-1"
    provider = "vertex_genai"
    mode = "live"
    project_id = "stub-project"
    location = "global"

    def __init__(self, *script: Any, input_tokens: int = 1200, output_tokens: int = 300) -> None:
        self.script = list(script)
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.calls: List[Dict[str, Any]] = []

    def generate(self, prompt: str, system_instruction: Optional[str] = None, **kwargs: Any) -> ModelResponse:
        self.calls.append({"prompt": prompt, "system_instruction": system_instruction, "kwargs": dict(kwargs)})
        item = self.script[min(len(self.calls) - 1, len(self.script) - 1)]
        if isinstance(item, BaseException):
            raise item
        return ModelResponse(
            text=item, raw_response={}, input_tokens=self.input_tokens, output_tokens=self.output_tokens, latency_ms=12.5
        )

    def estimate_cost(self, input_tokens: int, output_tokens: int) -> float:
        return round(input_tokens / 1000.0 * 0.0005 + output_tokens / 1000.0 * 0.002, 6)


def _stub_critic(client: StubClient, tmp_path: Optional[Path] = None, **kwargs: Any) -> Decision1Critic:
    if tmp_path is not None:
        kwargs.setdefault("critic_cache", CriticCache(base_dir=tmp_path / "critic_cache"))
    else:
        kwargs.setdefault("no_cache", True)
    return Decision1Critic(mode="live", model_client=client, **kwargs)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# 1. Deterministic invariance controls
# ---------------------------------------------------------------------------
def test_invariance_constants() -> None:
    assert INVARIANCE_TEMPERATURE == 0.0
    assert INVARIANCE_SEED == 42


@pytest.mark.parametrize("scenario_id", ["oauth_api_enablement", "model_training", "complex_skill_synthesis", "unknown_scenario"])
def test_every_grading_call_enforces_temperature_and_seed(scenario_id: str) -> None:
    client = StubClient(_verdict(4))
    critic = _stub_critic(client)
    critic.evaluate(scenario_id=scenario_id, candidate_output="{}", assertions=ALL_PASS)
    assert len(client.calls) == 1
    kwargs = client.calls[0]["kwargs"]
    assert kwargs["temperature"] == 0.0
    assert kwargs["seed"] == 42
    assert critic.last_call_params["temperature"] == 0.0
    assert critic.last_call_params["seed"] == 42


def test_invariance_controls_survive_non_deterministic_generation_defaults(hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Even if the client's own defaults drift, the critic must pin temperature=0.0 / seed=42 per call."""
    from devbench.models.factory import get_model_client

    client = get_model_client(SYSTEM1_CRITIC_ALIAS, mode="mock", no_cache=True, cache_dir=tmp_path / "rc")
    client.generation_defaults.update({"temperature": 0.9, "seed": 7})
    critic = Decision1Critic(mode="mock", model_client=client, no_cache=True)
    critic.evaluate(scenario_id="oauth_api_enablement", candidate_output="{}", assertions=ALL_PASS)
    assert client.last_generation_params["temperature"] == 0.0
    assert client.last_generation_params["seed"] == 42


def test_evaluation_reports_invariance_controls(tmp_path: Path) -> None:
    ev = _mock_orchestrator(tmp_path).evaluate_scenario("oauth_api_enablement", "{}", assertions=ALL_PASS)
    assert ev.invariance_controls == {"temperature": 0.0, "seed": 42}
    assert ev.to_dict()["invariance_controls"] == {"temperature": 0.0, "seed": 42}


def test_mock_grading_is_reproducible_across_independent_orchestrators(tmp_path: Path) -> None:
    kwargs = dict(scenario_id="storage_operations", candidate_output="def store(c, r):\n    return r\n", assertions=_checks(3, 4))
    a = System1Orchestrator(mode="mock", no_cache=True).evaluate_scenario(**kwargs)
    b = System1Orchestrator(mode="mock", no_cache=True).evaluate_scenario(**kwargs)
    da, db = a.to_dict(), b.to_dict()
    for volatile in ("latency_ms",):
        da["telemetry"].pop(volatile)
        db["telemetry"].pop(volatile)
    assert da == db


def test_prompt_and_artifact_hash_are_deterministic_and_content_sensitive(tmp_path: Path) -> None:
    orch = _mock_orchestrator(tmp_path, no_cache=True)
    first = orch.evaluate_scenario("oauth_api_enablement", "candidate A", assertions=ALL_PASS)
    prompt_a = orch.critic.last_prompt
    again = orch.evaluate_scenario("oauth_api_enablement", "candidate A", assertions=ALL_PASS)
    assert orch.critic.last_prompt == prompt_a
    assert again.telemetry.artifact_hash == first.telemetry.artifact_hash

    other_output = orch.evaluate_scenario("oauth_api_enablement", "candidate B", assertions=ALL_PASS)
    other_state = orch.evaluate_scenario("oauth_api_enablement", "candidate A", assertions=ALL_FAIL)
    assert other_output.telemetry.artifact_hash != first.telemetry.artifact_hash
    assert other_state.telemetry.artifact_hash != first.telemetry.artifact_hash


# ---------------------------------------------------------------------------
# 2. Structured Pydantic output + canonical 1-5 rubric normalisation
# ---------------------------------------------------------------------------
def test_evaluation_dict_contains_every_contract_field(tmp_path: Path) -> None:
    d = _mock_orchestrator(tmp_path).evaluate_scenario("model_training", "class P:\n    pass\n", assertions=ALL_PASS).to_dict()
    assert REQUIRED_EVALUATION_KEYS <= set(d)
    assert REQUIRED_TELEMETRY_KEYS <= set(d["telemetry"])
    assert d["scenario_id"] == "model_training"
    assert d["critic_model"] == "gemini-decision-1"
    assert isinstance(d["rubric_score"], int) and 1 <= d["rubric_score"] <= 5
    assert isinstance(d["reasoning"], str) and d["reasoning"].strip()
    assert isinstance(d["checks_evaluated"], list)
    assert isinstance(d["detected_anomalies"], list)
    json.dumps(d)  # payload must be JSON-serialisable for telemetry / API responses


@pytest.mark.parametrize("score", [1, 2, 3, 4, 5])
def test_rubric_normalisation_for_every_score(score: int) -> None:
    critic = _stub_critic(StubClient(_verdict(score, rubric_rating="intentionally wrong label")))
    ev = critic.evaluate(scenario_id="model_training", candidate_output="{}", assertions=ALL_PASS)
    assert ev.rubric_score == score
    assert ev.rubric_rating == RUBRIC_RATINGS[score], "rating label must be canonical, not the model's free text"
    assert ev.normalized_score == pytest.approx(score * 20.0)
    assert 0.0 <= ev.normalized_score <= 100.0
    assert ev.weighted_score == pytest.approx(score * 0.30)
    assert ev.passed is (score >= 3)


def test_rubric_ratings_cover_exactly_one_to_five() -> None:
    assert sorted(RUBRIC_RATINGS) == [1, 2, 3, 4, 5]
    assert len(set(RUBRIC_RATINGS.values())) == 5


@pytest.mark.parametrize("bad_score", [0, 6, -1, 99])
def test_evaluation_model_rejects_out_of_range_scores(bad_score: int) -> None:
    with pytest.raises(ValidationError):
        System1Evaluation(scenario_id="x", rubric_score=bad_score)


def test_evaluation_model_rejects_unknown_difficulty() -> None:
    with pytest.raises(ValidationError):
        System1Evaluation(scenario_id="x", rubric_score=3, difficulty="Impossible")


def test_evaluation_model_canonicalises_inconsistent_derived_fields() -> None:
    ev = System1Evaluation(
        scenario_id="x",
        rubric_score=2,
        rubric_rating="Exceptional / Optimal",
        normalized_score=100.0,
        difficulty="Hard",
        difficulty_weight=0.50,
        weighted_score=99.0,
    )
    assert ev.rubric_rating == RUBRIC_RATINGS[2]
    assert ev.normalized_score == 40.0
    assert ev.weighted_score == pytest.approx(1.0)


def test_telemetry_model_keeps_total_tokens_consistent() -> None:
    tel = System1Telemetry(input_tokens=100, output_tokens=25, total_tokens=999)
    assert tel.total_tokens == 125


@pytest.mark.parametrize(
    "raw,expected",
    [
        pytest.param(_verdict(4), 4, id="plain_json"),
        pytest.param("```json\n" + _verdict(3) + "\n```", 3, id="fenced_json"),
        pytest.param("```\n" + _verdict(2) + "\n```", 2, id="fenced_no_language"),
        pytest.param("Here is my verdict:\n" + _verdict(5) + "\nThanks.", 5, id="embedded_object"),
        pytest.param('{"rubric_score": 4, "reasoning": "trailing comma",}', 4, id="trailing_comma"),
        pytest.param('{"score": 2, "reasoning": "legacy key"}', 2, id="score_alias"),
        pytest.param('{"rubric_score": "3", "reasoning": "string digit"}', 3, id="string_score"),
        pytest.param('{"rubric_score": "4/5", "reasoning": "fraction"}', 4, id="fraction_string"),
        pytest.param('{"rubric_score": 4.0, "reasoning": "float"}', 4, id="float_score"),
    ],
)
def test_parser_accepts_and_repairs_common_response_shapes(raw: str, expected: int) -> None:
    verdict = parse_decision1_response(raw)
    assert isinstance(verdict, Decision1Verdict)
    assert verdict.rubric_score == expected


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param("", id="empty"),
        pytest.param("   \n  ", id="whitespace"),
        pytest.param("I cannot grade this submission.", id="prose_only"),
        pytest.param("<html><body>502 Bad Gateway</body></html>", id="html_error_page"),
        pytest.param('{"rubric_score": 0}', id="score_zero"),
        pytest.param('{"rubric_score": 6}', id="score_six"),
        pytest.param('{"rubric_score": 9}', id="score_nine"),
        pytest.param('{"rubric_score": -3}', id="score_negative"),
        pytest.param('{"rubric_score": null}', id="score_null"),
        pytest.param('{"reasoning": "no score at all"}', id="missing_score"),
        pytest.param('{"rubric_score": "excellent"}', id="non_numeric_string"),
        pytest.param('{"rubric_score": "15"}', id="out_of_range_numeric_string"),
        pytest.param('{"rubric_score": 4', id="truncated_json"),
        pytest.param('"just a string"', id="json_string"),
        pytest.param("42", id="json_number"),
    ],
)
def test_parser_rejects_invalid_verdicts(raw: str) -> None:
    with pytest.raises(Decision1ParseError):
        parse_decision1_response(raw)


def test_parser_normalises_check_and_anomaly_shapes() -> None:
    verdict = parse_decision1_response(
        json.dumps(
            {
                "rubric_score": 2,
                "checks_evaluated": [
                    {"name": "a", "passed": True, "detail": "ok"},
                    {"check_name": "b", "passed": False, "details": "bad"},
                    {"check": "c", "status": "pass", "evidence": "seen"},
                    {"name": "d", "status": "FAIL"},
                ],
                "detected_anomalies": "single anomaly as string",
            }
        )
    )
    assert verdict.checks_evaluated == [
        {"name": "a", "passed": True, "detail": "ok"},
        {"name": "b", "passed": False, "detail": "bad"},
        {"name": "c", "passed": True, "detail": "seen"},
        {"name": "d", "passed": False, "detail": ""},
    ]
    assert verdict.detected_anomalies == ["single anomaly as string"]


@pytest.mark.parametrize("falsy", ["false", "False", "FAIL", "no", "0"])
def test_parser_never_reports_a_string_encoded_failed_check_as_passed(falsy: str) -> None:
    """LLMs frequently emit booleans as strings; a failed check must not flip to passed."""
    verdict = parse_decision1_response(
        json.dumps({"rubric_score": 2, "checks_evaluated": [{"name": "teardown", "passed": falsy, "detail": "leaked"}]})
    )
    assert verdict.checks_evaluated[0]["passed"] is False


def test_checks_fall_back_to_observed_evidence_when_model_omits_them() -> None:
    critic = _stub_critic(StubClient(json.dumps({"rubric_score": 3, "reasoning": "partial"})))
    ev = critic.evaluate(scenario_id="oauth_api_enablement", candidate_output="{}", assertions=_checks(2, 3))
    assert [c["name"] for c in ev.checks_evaluated] == ["check_0", "check_1", "check_2"]
    assert [c["passed"] for c in ev.checks_evaluated] == [True, True, False]
    assert all(set(c) == {"name", "passed", "detail"} for c in ev.checks_evaluated)


# ---------------------------------------------------------------------------
# 3. Difficulty weights
# ---------------------------------------------------------------------------
def test_difficulty_weight_table() -> None:
    assert DIFFICULTY_WEIGHTS == EXPECTED_WEIGHTS
    assert load_rubric_weights() == EXPECTED_WEIGHTS
    assert sum(EXPECTED_WEIGHTS.values()) == pytest.approx(1.0)


@pytest.mark.parametrize("scenario_id", sorted(SCENARIO_EVALUATION_SPECS))
def test_scenario_difficulty_and_weight_are_applied(scenario_id: str) -> None:
    difficulty = SCENARIO_EVALUATION_SPECS[scenario_id]["difficulty"]
    critic = _stub_critic(StubClient(_verdict(4)))
    ev = critic.evaluate(scenario_id=scenario_id, candidate_output="{}", assertions=ALL_PASS)
    assert ev.difficulty == difficulty
    assert ev.difficulty_weight == EXPECTED_WEIGHTS[difficulty]
    assert ev.weighted_score == pytest.approx(4 * EXPECTED_WEIGHTS[difficulty])


@pytest.mark.parametrize("scenario_id", sorted(SCENARIO_EVALUATION_SPECS))
def test_system1_difficulty_tier_matches_scenario_catalog(scenario_id: str) -> None:
    assert scenario_id in SCENARIO_CATALOG
    assert SCENARIO_EVALUATION_SPECS[scenario_id]["difficulty"] == SCENARIO_CATALOG[scenario_id]["difficulty"]


def test_every_catalog_scenario_has_a_system1_spec() -> None:
    assert set(SCENARIO_CATALOG) <= set(SCENARIO_EVALUATION_SPECS)


def test_unknown_scenario_defaults_to_medium_weight() -> None:
    ev = _stub_critic(StubClient(_verdict(5))).evaluate(scenario_id="not_in_catalog", candidate_output="{}")
    assert ev.difficulty == "Medium"
    assert ev.difficulty_weight == 0.30
    assert ev.weighted_score == pytest.approx(1.5)
    assert get_system1_scenario_spec("not_in_catalog")["difficulty"] == "Medium"


def test_custom_rubric_weights_file_is_honoured(tmp_path: Path) -> None:
    weights_file = tmp_path / "rubric_weights.json"
    weights_file.write_text(json.dumps({"difficulty_weights": {"Easy": 0.1, "Medium": 0.2, "Hard": 0.7}}), encoding="utf-8")
    critic = Decision1Critic(mode="live", model_client=StubClient(_verdict(5)), no_cache=True, weights_config_path=weights_file)  # type: ignore[arg-type]
    ev = critic.evaluate(scenario_id="complex_skill_synthesis", candidate_output="{}", assertions=ALL_PASS)
    assert ev.difficulty_weight == 0.7
    assert ev.weighted_score == pytest.approx(3.5)


def _evaluation(scenario_id: str, score: int, difficulty: str, **tel: Any) -> System1Evaluation:
    return System1Evaluation(
        scenario_id=scenario_id,
        rubric_score=score,
        difficulty=difficulty,
        difficulty_weight=EXPECTED_WEIGHTS[difficulty],
        passed=score >= 3,
        telemetry=System1Telemetry(**tel),
    )


def test_aggregate_composite_uses_difficulty_weights() -> None:
    evaluations = [
        _evaluation("oauth_api_enablement", 5, "Easy", input_tokens=100, output_tokens=10, estimated_cost_usd=0.001),
        _evaluation("storage_operations", 5, "Easy", input_tokens=100, output_tokens=10, estimated_cost_usd=0.001),
        _evaluation("model_training", 4, "Medium", input_tokens=200, output_tokens=20, estimated_cost_usd=0.002),
        _evaluation("agent_swarm", 3, "Hard", input_tokens=300, output_tokens=30, estimated_cost_usd=0.003),
        _evaluation("complex_skill_synthesis", 3, "Hard", cached=True),
    ]
    agg = aggregate_system1_evaluations(evaluations, level="framework", model_alias="gemini-3.5-flash")
    assert isinstance(agg, System1AggregateEvaluation)
    # 5*0.20 + 4*0.30 + 3*0.50 = 3.7 (weights sum to 1.0)
    assert agg.composite_score == pytest.approx(3.7, abs=1e-3)
    assert agg.composite_normalized_score == pytest.approx(74.0, abs=1e-2)
    assert agg.composite_rubric_rating == RUBRIC_RATINGS[4]
    assert agg.difficulty_weights == EXPECTED_WEIGHTS
    assert agg.difficulty_scores["Easy"] == {"weight": 0.20, "count": 2, "average_rubric_score": 5.0, "average_normalized_score": 100.0}
    assert agg.difficulty_scores["Hard"]["count"] == 2
    assert agg.total_scenarios == 5 and agg.passed_scenarios == 5 and agg.all_passed is True
    assert agg.critic_model == "gemini-decision-1"
    assert agg.telemetry["input_tokens"] == 700
    assert agg.telemetry["output_tokens"] == 70
    assert agg.telemetry["total_tokens"] == 770
    assert agg.telemetry["estimated_cost_usd"] == pytest.approx(0.007)
    assert agg.telemetry["cached_evaluations"] == 1
    assert agg.telemetry["fallback_evaluations"] == 0
    assert compute_composite_score({"Easy": [5, 5], "Medium": [4], "Hard": [3, 3]}) == pytest.approx(3.7, abs=1e-3)


def test_aggregate_renormalises_when_a_tier_is_missing() -> None:
    agg = aggregate_system1_evaluations(
        [_evaluation("oauth_api_enablement", 5, "Easy"), _evaluation("agent_swarm", 2, "Hard")], level="suite"
    )
    # (5*0.20 + 2*0.50) / (0.20 + 0.50)
    assert agg.composite_score == pytest.approx(2.857, abs=1e-3)
    assert set(agg.difficulty_scores) == {"Easy", "Hard"}
    assert agg.passed_scenarios == 1 and agg.all_passed is False


def test_aggregate_rejects_empty_input_and_counts_fallbacks() -> None:
    with pytest.raises(ValueError):
        aggregate_system1_evaluations([])
    fallback = System1Evaluation(scenario_id="x", rubric_score=3, grading_source="deterministic_fallback", error={"stage": "invoke"})
    agg = aggregate_system1_evaluations([fallback, _evaluation("model_training", 4, "Medium")])
    assert agg.telemetry["fallback_evaluations"] == 1


def test_orchestrator_aggregate_accepts_serialised_evaluations(tmp_path: Path) -> None:
    orch = _mock_orchestrator(tmp_path)
    ev = orch.evaluate_scenario("oauth_api_enablement", "{}", assertions=ALL_PASS)
    agg = orch.aggregate_evaluations([ev, ev.to_dict()], level="suite", model_alias="gemini-3.5-flash")
    out = agg.to_dict()
    assert out["total_scenarios"] == 2
    assert out["critic_model"] == "gemini-decision-1"
    assert [s["scenario_id"] for s in out["scenarios"]] == ["oauth_api_enablement"] * 2
    assert out["difficulty_weights"] == EXPECTED_WEIGHTS


# ---------------------------------------------------------------------------
# 4. CriticCache replay
# ---------------------------------------------------------------------------
def test_repeat_evaluation_is_served_from_critic_cache_without_model_call(tmp_path: Path) -> None:
    client = StubClient(_verdict(4))
    critic = _stub_critic(client, tmp_path)
    first = critic.evaluate(scenario_id="storage_operations", candidate_output="body", assertions=ALL_PASS)
    second = critic.evaluate(scenario_id="storage_operations", candidate_output="body", assertions=ALL_PASS)
    assert len(client.calls) == 1, "identical candidate + sandbox state must not trigger a second Vertex call"
    assert first.telemetry.cached is False
    assert second.telemetry.cached is True
    assert (second.telemetry.input_tokens, second.telemetry.output_tokens, second.telemetry.total_tokens) == (0, 0, 0)
    assert second.telemetry.estimated_cost_usd == 0.0
    for field in ("rubric_score", "rubric_rating", "normalized_score", "weighted_score", "reasoning", "checks_evaluated", "detected_anomalies", "passed"):
        assert getattr(second, field) == getattr(first, field)
    assert second.telemetry.artifact_hash == first.telemetry.artifact_hash


def test_cache_is_shared_across_critic_instances_via_cache_directory(tmp_path: Path) -> None:
    first_client, second_client = StubClient(_verdict(5)), StubClient(_verdict(1))
    _stub_critic(first_client, tmp_path).evaluate(scenario_id="easy_deployment", candidate_output="body", assertions=ALL_PASS)
    replayed = _stub_critic(second_client, tmp_path).evaluate(scenario_id="easy_deployment", candidate_output="body", assertions=ALL_PASS)
    assert second_client.calls == []
    assert replayed.rubric_score == 5 and replayed.telemetry.cached is True
    cache_files = list((tmp_path / "critic_cache" / SYSTEM1_CRITIC_ALIAS).glob("*.json"))
    assert len(cache_files) == 1


def test_cache_replay_reports_the_connection_of_the_current_client(tmp_path: Path) -> None:
    """A replayed verdict must not claim it was served by a project/region other than the one now linked."""
    original = StubClient(_verdict(4))
    original.project_id, original.location = "project-a", "global"
    _stub_critic(original, tmp_path).evaluate(scenario_id="easy_deployment", candidate_output="body", assertions=ALL_PASS)

    relinked = StubClient(_verdict(4))
    relinked.project_id, relinked.location = "project-b", "europe-west4"
    replayed = _stub_critic(relinked, tmp_path).evaluate(scenario_id="easy_deployment", candidate_output="body", assertions=ALL_PASS)

    assert relinked.calls == [] and replayed.telemetry.cached is True
    assert (replayed.telemetry.project_id, replayed.telemetry.location) == ("project-b", "europe-west4")


@pytest.mark.parametrize(
    "change",
    [
        pytest.param({"candidate_output": "different body"}, id="candidate_output"),
        pytest.param({"assertions": ALL_FAIL}, id="sandbox_state"),
        pytest.param({"scenario_id": "easy_deployment"}, id="scenario"),
        pytest.param({"test_context": {"has_critical_errors": True}}, id="harness_flags"),
    ],
)
def test_cache_misses_when_candidate_or_sandbox_state_changes(tmp_path: Path, change: Dict[str, Any]) -> None:
    client = StubClient(_verdict(4))
    critic = _stub_critic(client, tmp_path)
    base: Dict[str, Any] = dict(scenario_id="storage_operations", candidate_output="body", assertions=ALL_PASS)
    critic.evaluate(**base)
    ev = critic.evaluate(**{**base, **change})
    assert len(client.calls) == 2
    assert ev.telemetry.cached is False


def test_no_cache_always_invokes_the_model_and_writes_nothing(tmp_path: Path) -> None:
    client = StubClient(_verdict(4))
    cache = CriticCache(base_dir=tmp_path / "critic_cache", no_cache=True)
    critic = Decision1Critic(mode="live", model_client=client, no_cache=True, critic_cache=cache)  # type: ignore[arg-type]
    for _ in range(3):
        ev = critic.evaluate(scenario_id="storage_operations", candidate_output="body", assertions=ALL_PASS)
        assert ev.telemetry.cached is False
        assert ev.telemetry.total_tokens == 1500
    assert len(client.calls) == 3
    assert not (tmp_path / "critic_cache").exists() or not list((tmp_path / "critic_cache").rglob("*.json"))


def test_mock_mode_uses_the_same_cache_pipeline(tmp_path: Path) -> None:
    orch = _mock_orchestrator(tmp_path)
    kwargs = dict(scenario_id="oauth_api_enablement", candidate_output="{}", assertions=ALL_PASS)
    first = orch.evaluate_scenario(**kwargs)
    calls = orch.client.call_count
    second = orch.evaluate_scenario(**kwargs)
    assert calls == 1 and orch.client.call_count == 1
    assert first.telemetry.cached is False and second.telemetry.cached is True
    assert second.telemetry.total_tokens == 0 and second.telemetry.estimated_cost_usd == 0.0
    assert second.rubric_score == first.rubric_score


def test_failed_gradings_are_never_cached(tmp_path: Path) -> None:
    client = StubClient(RuntimeError("503 backend unavailable"), _verdict(5))
    critic = _stub_critic(client, tmp_path)
    kwargs = dict(scenario_id="storage_operations", candidate_output="body", assertions=ALL_PASS)
    failed = critic.evaluate(**kwargs)
    recovered = critic.evaluate(**kwargs)
    assert failed.grading_source == "deterministic_fallback"
    assert recovered.grading_source == "gemini-decision-1"
    assert recovered.rubric_score == 5 and recovered.telemetry.cached is False
    assert len(client.calls) == 2, "a transient failure must be retried on the next evaluation, not replayed from cache"


# ---------------------------------------------------------------------------
# 5. Token / cost / latency telemetry
# ---------------------------------------------------------------------------
def test_telemetry_reports_tokens_cost_and_latency_from_the_model_response() -> None:
    critic = _stub_critic(StubClient(_verdict(4), input_tokens=2000, output_tokens=500))
    tel = critic.evaluate(scenario_id="model_training", candidate_output="{}", assertions=ALL_PASS).telemetry
    assert (tel.input_tokens, tel.output_tokens, tel.total_tokens) == (2000, 500, 2500)
    assert tel.estimated_cost_usd == pytest.approx(2000 / 1000 * 0.0005 + 500 / 1000 * 0.002)
    assert tel.latency_ms == 12.5
    assert tel.cached is False
    assert tel.model_alias == "gemini-decision-1"
    assert tel.model_name == "gemini-decision-1"
    assert tel.provider == "vertex_genai"
    assert tel.execution_mode == "live"
    assert (tel.project_id, tel.location) == ("stub-project", "global")
    assert tel.prompt_version == SYSTEM1_PROMPT_VERSION
    assert isinstance(tel.artifact_hash, str) and len(tel.artifact_hash) == 64


def test_mock_telemetry_uses_registry_pricing(hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ev = _mock_orchestrator(tmp_path, no_cache=True).evaluate_scenario("oauth_api_enablement", "{}", assertions=ALL_PASS)
    tel = ev.telemetry
    assert tel.input_tokens > 0 and tel.output_tokens > 0
    assert tel.total_tokens == tel.input_tokens + tel.output_tokens
    expected = round(tel.input_tokens / 1000 * 0.0005 + tel.output_tokens / 1000 * 0.002, 6)
    assert tel.estimated_cost_usd == pytest.approx(expected)
    assert tel.estimated_cost_usd > 0
    assert tel.latency_ms >= 0
    assert tel.execution_mode == "mock"


# ---------------------------------------------------------------------------
# 6. Graceful failure handling
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "bad_text",
    ["", "<html>502 Bad Gateway</html>", "Sorry, I can't help with that.", '{"rubric_score": 11}', '{"rubric_score": 4'],
    ids=["empty", "html", "refusal", "out_of_range", "truncated"],
)
def test_malformed_response_yields_structured_parse_error_not_exception(bad_text: str) -> None:
    critic = _stub_critic(StubClient(bad_text, input_tokens=900, output_tokens=40))
    ev = critic.evaluate(scenario_id="oauth_api_enablement", candidate_output="{}", assertions=ALL_PASS)
    assert isinstance(ev, System1Evaluation)
    assert ev.grading_source == "deterministic_fallback"
    assert ev.error is not None
    assert ev.error["stage"] == "parse"
    assert ev.error["error_type"] == "Decision1ParseError"
    assert ev.error["message"]
    assert 1 <= ev.rubric_score <= 5
    assert ev.rubric_rating == RUBRIC_RATINGS[ev.rubric_score]
    assert ev.critic_model == "gemini-decision-1"
    assert any("System 1 grading unavailable" in a for a in ev.detected_anomalies)
    # Tokens were spent on the unusable response and must still be accounted for.
    assert (ev.telemetry.input_tokens, ev.telemetry.output_tokens) == (900, 40)
    d = ev.to_dict()
    assert d["error"]["stage"] == "parse"
    json.dumps(d)


@pytest.mark.parametrize(
    "exc",
    [RuntimeError("503 Service Unavailable"), TimeoutError("deadline exceeded"), ConnectionError("connection reset"), ValueError("bad request")],
    ids=["runtime", "timeout", "connection", "value"],
)
def test_transport_errors_yield_structured_invoke_error_not_exception(exc: Exception) -> None:
    critic = _stub_critic(StubClient(exc))
    ev = critic.evaluate(scenario_id="model_training", candidate_output="{}", assertions=_checks(3, 4))
    assert ev.grading_source == "deterministic_fallback"
    assert ev.error is not None
    assert ev.error["stage"] == "invoke"
    assert ev.error["error_type"] == type(exc).__name__
    assert str(exc) in ev.error["message"]
    assert ev.telemetry.total_tokens == 0 and ev.telemetry.estimated_cost_usd == 0.0
    assert "Failed check: check_3" in ev.detected_anomalies
    assert [c["passed"] for c in ev.checks_evaluated] == [True, True, True, False]


def test_vertex_access_denied_error_surfaces_remediation() -> None:
    exc = VertexModelAccessError(
        model_id="gemini-decision-1", project_id="linked-project-123", location="global", message="Publisher model not enabled"
    )
    ev = _stub_critic(StubClient(exc)).evaluate(scenario_id="oauth_api_enablement", candidate_output="{}", assertions=ALL_PASS)
    assert ev.grading_source == "deterministic_fallback"
    assert ev.error is not None and ev.error["stage"] == "invoke"
    assert ev.error["model_id"] == "gemini-decision-1"
    assert ev.error["project_id"] == "linked-project-123"
    assert ev.error["status_code"] == 403
    assert "roles/aiplatform.user" in ev.error["remediation"]
    assert ev.error["model_garden_url"].endswith("project=linked-project-123")


@pytest.mark.parametrize(
    "passed,total,critical,expected_score,expected_pass",
    [
        (4, 4, False, 5, True),
        (9, 10, False, 4, True),
        (3, 4, False, 3, True),
        (2, 4, False, 2, False),
        (1, 4, False, 1, False),
        (4, 4, True, 1, False),
    ],
)
def test_fallback_score_is_derived_from_observed_pass_rate(
    passed: int, total: int, critical: bool, expected_score: int, expected_pass: bool
) -> None:
    critic = _stub_critic(StubClient(RuntimeError("boom")))
    ev = critic.evaluate(
        scenario_id="model_training",
        candidate_output="{}",
        assertions=_checks(passed, total),
        test_context={"has_critical_errors": critical},
    )
    assert ev.grading_source == "deterministic_fallback"
    assert ev.rubric_score == expected_score
    assert ev.passed is expected_pass
    assert ev.normalized_score == expected_score * 20.0
    assert ev.weighted_score == pytest.approx(expected_score * 0.30)


def test_error_field_is_absent_from_successful_evaluations(tmp_path: Path) -> None:
    ev = _mock_orchestrator(tmp_path).evaluate_scenario("oauth_api_enablement", "{}", assertions=ALL_PASS)
    assert ev.error is None
    assert "error" not in ev.to_dict()
    assert ev.grading_source == "gemini-decision-1"


def test_invoke_error_diagnostics_do_not_contain_a_previous_scenarios_response() -> None:
    """Diagnostics of a failed call must describe that call, not a stale response from an earlier one."""
    earlier_response = _verdict(5, reasoning="UNIQUE-MARKER-FROM-EARLIER-SCENARIO")
    critic = _stub_critic(StubClient(earlier_response, RuntimeError("503 Service Unavailable")))
    ok = critic.evaluate(scenario_id="oauth_api_enablement", candidate_output="first", assertions=ALL_PASS)
    failed = critic.evaluate(scenario_id="storage_operations", candidate_output="second", assertions=ALL_PASS)
    assert ok.grading_source == "gemini-decision-1"
    assert failed.grading_source == "deterministic_fallback" and failed.error is not None
    assert failed.error["stage"] == "invoke"
    assert "UNIQUE-MARKER-FROM-EARLIER-SCENARIO" not in json.dumps(failed.error)


def test_parse_error_diagnostics_include_the_offending_response_excerpt() -> None:
    critic = _stub_critic(StubClient("<html>502 Bad Gateway UNIQUE-BAD-PAYLOAD</html>"))
    ev = critic.evaluate(scenario_id="oauth_api_enablement", candidate_output="{}", assertions=ALL_PASS)
    assert ev.error is not None
    assert "UNIQUE-BAD-PAYLOAD" in ev.error["raw_response_excerpt"]
    assert len(ev.error["raw_response_excerpt"]) <= 500


# ---------------------------------------------------------------------------
# 7. Mock-mode parity + evidence / prompt construction
# ---------------------------------------------------------------------------
def test_mock_mode_routes_through_vertex_genai_client_and_real_parser(hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    orch = _mock_orchestrator(tmp_path, no_cache=True)
    ev = orch.evaluate_scenario("oauth_api_enablement", "{}", assertions=ALL_PASS)
    assert isinstance(orch.client, VertexGenAIClient)
    assert orch.client.mode == "mock"
    assert orch.client.call_count == 1
    raw = orch.critic.last_raw_response
    verdict = parse_decision1_response(raw)  # the mock response honours the live JSON contract
    assert set(json.loads(raw)) == {"rubric_score", "rubric_rating", "reasoning", "checks_evaluated", "detected_anomalies"}
    assert verdict.rubric_score == ev.rubric_score
    assert ev.grading_source == "gemini-decision-1"
    assert orch.client.last_generation_params["response_mime_type"] == "application/json"


@pytest.mark.parametrize(
    "passed,total,context,expected",
    [
        (4, 4, {}, 5),
        (9, 10, {}, 4),
        (3, 4, {}, 3),
        (2, 4, {}, 2),
        (1, 4, {}, 1),
        (4, 4, {"has_critical_errors": True}, 1),
        (4, 4, {"has_minor_schema_violations": True}, 2),
    ],
)
def test_mock_verdict_follows_the_rubric_bands(tmp_path: Path, passed: int, total: int, context: Dict[str, Any], expected: int) -> None:
    orch = _mock_orchestrator(tmp_path, no_cache=True)
    ev = orch.evaluate_scenario("model_training", "{}", assertions=_checks(passed, total), test_context=context)
    assert ev.rubric_score == expected
    assert ev.rubric_rating == RUBRIC_RATINGS[expected]
    assert ev.passed is (expected >= 3 and not context.get("has_critical_errors"))


def test_critical_harness_errors_fail_the_scenario_even_with_a_generous_verdict() -> None:
    critic = _stub_critic(StubClient(_verdict(5)))
    ev = critic.evaluate(scenario_id="model_training", candidate_output="{}", assertions=ALL_PASS, test_context={"has_critical_errors": True})
    assert ev.rubric_score == 5
    assert ev.passed is False


def test_system_instruction_declares_the_contract_and_rubric() -> None:
    sys_inst = build_system_instruction()
    assert SYSTEM1_CONTRACT_MARKER in sys_inst
    assert SYSTEM1_PROMPT_VERSION in sys_inst
    assert "Gemini Decision 1" in sys_inst
    for score, label in RUBRIC_RATINGS.items():
        assert f"{score} = {label}" in sys_inst
    for key in ("rubric_score", "rubric_rating", "reasoning", "checks_evaluated", "detected_anomalies"):
        assert f'"{key}"' in sys_inst
    assert "jev" not in sys_inst.lower()


def test_prompt_embeds_scenario_criteria_candidate_and_evidence() -> None:
    client = StubClient(_verdict(4))
    critic = _stub_critic(client)
    critic.evaluate(
        scenario_id="complex_skill_synthesis",
        candidate_output="CANDIDATE-BODY-123",
        scenario_prompt="SCENARIO-PROMPT-456",
        baseline_code="BASELINE-789",
        acceptance_criteria=["CUSTOM-CRITERION-000"],
        assertions=ALL_PASS,
    )
    prompt = client.calls[0]["prompt"]
    assert prompt == critic.last_prompt
    for needle in (
        "scenario_id: complex_skill_synthesis",
        "difficulty: Hard (weight 0.50)",
        "SCENARIO-PROMPT-456",
        "BASELINE-789",
        "CUSTOM-CRITERION-000",
        "CANDIDATE-BODY-123",
        "cloud_run_health_check",
    ):
        assert needle in prompt
    evidence = json.loads(prompt.split("<<<EVIDENCE_JSON", 1)[1].split("EVIDENCE_JSON>>>", 1)[0])
    assert evidence["checks_total"] == 2 and evidence["checks_passed"] == 2
    assert evidence["observed_pass_rate"] == 100.0
    assert client.calls[0]["system_instruction"] == build_system_instruction()


def test_oversized_candidate_output_is_truncated_deterministically() -> None:
    spec = get_system1_scenario_spec("oauth_api_enablement")
    evidence = collect_observable_evidence("oauth_api_enablement", "x", assertions=ALL_PASS)
    huge = "A" * 100_000
    p1 = build_decision1_prompt("oauth_api_enablement", spec, 0.20, huge, evidence)
    p2 = build_decision1_prompt("oauth_api_enablement", spec, 0.20, huge, evidence)
    assert p1 == p2
    assert len(p1) < 40_000
    assert "[truncated" in p1


def test_evidence_collection_reports_only_observable_state() -> None:
    evidence = collect_observable_evidence(
        "storage_operations",
        "def broken(:\n    pass\n",
        assertions=_checks(1, 2),
        test_context={
            "state_checks": [{"check_name": "bq_rows_inserted", "passed": True, "details": "3 rows"}],
            "has_critical_errors": False,
            "metrics": {"storage_success_rate": 50.0, "ignored_flag": True},
        },
    )
    assert evidence["checks_total"] == 3 and evidence["checks_passed"] == 2
    assert evidence["observed_pass_rate"] == pytest.approx(66.67)
    assert {c["source"] for c in evidence["checks"]} == {"blackbox_assertion", "harness_state_check"}
    assert evidence["static_signals"]["python_compiles"] is False
    assert evidence["observed_metrics"] == {"storage_success_rate": 50.0}
    assert evidence["harness_flags"] == {"has_critical_errors": False, "has_minor_schema_violations": False}
    json.dumps(evidence)


def test_system2_panel_scores_do_not_influence_system1(tmp_path: Path) -> None:
    orch = _mock_orchestrator(tmp_path, no_cache=True)
    base = dict(scenario_id="oauth_api_enablement", candidate_output="{}", assertions=ALL_PASS)
    without = orch.evaluate_scenario(**base)
    prompt_without = orch.critic.last_prompt
    with_panel = orch.evaluate_scenario(**base, actor_critic_scores={"composite_score": 1.0, "critics": {"qwen": {"score": 1}}})
    assert orch.critic.last_prompt == prompt_without
    assert with_panel.rubric_score == without.rubric_score
    assert with_panel.telemetry.artifact_hash == without.telemetry.artifact_hash
