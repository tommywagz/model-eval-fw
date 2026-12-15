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

"""Integration tests: Gemini Decision 1 (Vertex AI) as the System 1 critic across every runner surface.

Covers the scenario runner, Harbor runner, Web ``eval_runner``, Web API endpoints, the ``devbench``
CLI and the CLI inspector. Each surface must

* grade with Gemini Decision 1 (never the legacy Jev heuristics),
* connect it exactly like the assessed model (same project / location / auth path), and
* persist ``system1_evaluation`` telemetry (rubric, tokens, cost, grading source).

Hermetic: ``mode="mock"`` everywhere, stub clients for failure injection, loopback-only HTTP.
Runs that go through code paths without an injectable critic-cache directory use ``no_cache`` or a
unique candidate so a warm ``artifacts/`` cache from earlier runs can never change the outcome.
"""

from __future__ import annotations

import copy
import json
import os
import socket
import threading
import time
import urllib.error
import urllib.request
import uuid
from io import StringIO
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

import pytest
from rich.console import Console

import devbench.critics.decision1 as decision1_mod
import devbench.scenarios.runner as runner_mod
from devbench.cli import main as cli_main
from devbench.critics import RUBRIC_RATINGS, SYSTEM1_CRITIC_ALIAS
from devbench.harbor import run_harbor_scenario_job
from devbench.models.base import ModelResponse
from devbench.models.factory import get_model_client
from devbench.models.providers import VertexGenAIClient
from devbench.scenarios.runner import execute_scenario_run, execute_suite_run
from devbench.ui.inspector import main as inspector_main
from devbench.ui.inspector import render_run_inspection
from devbench.ui.web.eval_runner import resolve_eval_request, run_evaluation

REPO_ROOT = Path(__file__).resolve().parent.parent
MIQ_ALIAS = "gemini-3.5-flash"
EXPECTED_WEIGHTS = {"Easy": 0.20, "Medium": 0.30, "Hard": 0.50}

SYSTEM1_EVALUATION_KEYS = {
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
SYSTEM1_TELEMETRY_KEYS = {"input_tokens", "output_tokens", "total_tokens", "estimated_cost_usd", "latency_ms", "cached"}

#: Per-test row keys the Web report must carry for the System 1 columns.
SYSTEM1_ROW_KEYS = {
    "system1_critic_model",
    "system1_rubric_score",
    "system1_rubric_rating",
    "system1_normalized_score",
    "system1_weighted_score",
    "system1_passed",
    "system1_grading_source",
    "system1_tokens",
    "system1_cost_usd",
    "system1_latency_ms",
    "system1_evaluation",
}


def _assert_system1_contract(s1: Dict[str, Any], scenario_id: Optional[str] = None) -> None:
    assert SYSTEM1_EVALUATION_KEYS <= set(s1), f"missing keys: {SYSTEM1_EVALUATION_KEYS - set(s1)}"
    assert SYSTEM1_TELEMETRY_KEYS <= set(s1["telemetry"])
    assert s1["critic_model"] == "gemini-decision-1"
    assert s1["critic_provider"] == "vertex_genai"
    if scenario_id is not None:
        assert s1["scenario_id"] == scenario_id
    assert isinstance(s1["rubric_score"], int) and 1 <= s1["rubric_score"] <= 5
    assert s1["rubric_rating"] == RUBRIC_RATINGS[s1["rubric_score"]]
    assert s1["normalized_score"] == pytest.approx(s1["rubric_score"] * 20.0)
    assert s1["difficulty_weight"] == EXPECTED_WEIGHTS[s1["difficulty"]]
    assert s1["weighted_score"] == pytest.approx(s1["rubric_score"] * s1["difficulty_weight"])
    assert s1["invariance_controls"] == {"temperature": 0.0, "seed": 42}
    tel = s1["telemetry"]
    assert tel["total_tokens"] == tel["input_tokens"] + tel["output_tokens"]


def _run_scenario(tmp_path: Path, **kwargs: Any) -> Dict[str, Any]:
    kwargs.setdefault("scenario_id", "oauth_api_enablement")
    kwargs.setdefault("model_alias", MIQ_ALIAS)
    kwargs.setdefault("mode", "mock")
    kwargs.setdefault("cache_dir", tmp_path / "cache")
    kwargs.setdefault("critic_cache_dir", tmp_path / "critic_cache")
    kwargs.setdefault("telemetry_dir", tmp_path / "telemetry")
    kwargs.setdefault("assess_provider_tokens", False)
    return execute_scenario_run(**kwargs)


class _ClientSpy:
    """Records every client the scenario runner / System 1 critic obtains from the Model Factory."""

    def __init__(self) -> None:
        self.clients: Dict[str, Any] = {}

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        client = get_model_client(*args, **kwargs)
        self.clients[client.alias] = client
        return client

    def install(self, monkeypatch: pytest.MonkeyPatch) -> "_ClientSpy":
        monkeypatch.setattr(runner_mod, "get_model_client", self)
        monkeypatch.setattr(decision1_mod, "get_model_client", self)
        return self

    def connection(self, alias: str) -> Tuple[Any, ...]:
        c = self.clients[alias]
        return (type(c).__name__, c.mode, c.project_id, c.location, c.auth_mode, c.use_vertex, c.resolve_use_vertex())


class _FailingSystem1Client:
    """Stand-in Vertex client whose grading call fails (transport error) or returns garbage."""

    alias = SYSTEM1_CRITIC_ALIAS
    model_name = "gemini-decision-1"
    provider = "vertex_genai"
    mode = "mock"
    project_id = "failing-project"
    location = "global"

    def __init__(self, text: Optional[str] = None, exc: Optional[BaseException] = None) -> None:
        self.text, self.exc = text, exc
        self.calls = 0

    def generate(self, prompt: str, system_instruction: Optional[str] = None, **kwargs: Any) -> ModelResponse:
        self.calls += 1
        if self.exc is not None:
            raise self.exc
        return ModelResponse(text=self.text or "", raw_response={}, input_tokens=111, output_tokens=22, latency_ms=3.0)

    def estimate_cost(self, input_tokens: int, output_tokens: int) -> float:
        return round(input_tokens / 1000.0 * 0.0005 + output_tokens / 1000.0 * 0.002, 6)


def _inject_failing_system1(monkeypatch: pytest.MonkeyPatch, failing: _FailingSystem1Client) -> None:
    def _factory(*args: Any, **kwargs: Any) -> Any:
        alias = kwargs.get("alias", args[0] if args else None)
        if alias == SYSTEM1_CRITIC_ALIAS:
            return failing
        return get_model_client(*args, **kwargs)

    monkeypatch.setattr(decision1_mod, "get_model_client", _factory)


def _unique_candidate() -> str:
    """A candidate body no cache has ever seen, so System 1 always grades it fresh."""
    return json.dumps({"granted_roles": ["roles/aiplatform.user"], "nonce": uuid.uuid4().hex})


# ===========================================================================
# 1. Scenario runner
# ===========================================================================
@pytest.mark.parametrize(
    "scenario_id,difficulty",
    [("oauth_api_enablement", "Easy"), ("model_training", "Medium"), ("complex_skill_synthesis", "Hard")],
)
def test_scenario_run_persists_system1_evaluation(
    hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path, scenario_id: str, difficulty: str
) -> None:
    res = _run_scenario(tmp_path, scenario_id=scenario_id)
    s1 = res["system1_evaluation"]
    _assert_system1_contract(s1, scenario_id)
    assert s1["difficulty"] == difficulty
    assert s1["grading_source"] == "gemini-decision-1"
    assert s1["telemetry"]["cached"] is False
    assert s1["telemetry"]["total_tokens"] > 0
    assert s1["telemetry"]["estimated_cost_usd"] > 0

    # Run-level fields are driven by the System 1 verdict
    assert res["system1_critic_model"] == "gemini-decision-1"
    assert res["rubric_score"] == s1["rubric_score"]
    assert res["rubric_rating"] == s1["rubric_rating"]
    assert res["composite_score"] == float(s1["rubric_score"])
    for key in ("rubric_score", "rubric_rating", "normalized_score", "difficulty_weight", "weighted_score"):
        assert res["metrics_dict"][key] == s1[key]
    assert res["jev_evaluation"] == s1, "deprecated alias must mirror the System 1 payload"

    # Timing + token telemetry
    assert res["timing"]["phase_timings_ms"]["system1_evaluation"] > 0
    usage = res["token_usage"]
    assert usage["system1"]["critic_model"] == "gemini-decision-1"
    for key in ("input_tokens", "output_tokens", "total_tokens", "estimated_cost_usd"):
        assert usage["system1"][key] == s1["telemetry"][key]
    assert usage["total_tokens"] == (
        usage["candidate"]["total_tokens"] + usage["critics"]["total_tokens"] + usage["system1"]["total_tokens"]
    )
    assert res["total_tokens"] == usage["total_tokens"]
    assert usage["total_estimated_cost_usd"] == pytest.approx(
        usage["candidate_cost_usd"] + usage["critic_cost_usd"] + usage["system1_cost_usd"], abs=1e-6
    )
    assert usage["system1_cost_usd"] == pytest.approx(s1["telemetry"]["estimated_cost_usd"])

    # Persisted telemetry: trace file + runs.jsonl
    trace = json.loads(Path(res["trace_path"]).read_text(encoding="utf-8"))
    assert trace["system1_evaluation"] == s1
    last_row = json.loads((tmp_path / "telemetry" / "runs.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert last_row["run_id"] == res["run_id"]
    assert last_row["system1_evaluation"]["critic_model"] == "gemini-decision-1"
    assert last_row["system1_evaluation"]["rubric_score"] == s1["rubric_score"]


@pytest.mark.parametrize("no_critics", [True, False], ids=["system1_only", "with_system2_panel"])
def test_scenario_run_never_grades_with_legacy_jev_critics(
    hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path, no_critics: bool
) -> None:
    import devbench.critics.jev_classification as jev_classification
    import devbench.critics.jev_confidence_vector as jev_confidence
    import devbench.critics.jev_noul as jev_noul

    def _forbidden(self: Any, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("legacy Jev critic invoked during a scenario run")

    hermetic_gcp_env.setattr(jev_noul.JevNoulCritic, "evaluate_state_and_assertions", _forbidden)
    hermetic_gcp_env.setattr(jev_classification.JevClassificationCritic, "evaluate_dispatch", _forbidden)
    hermetic_gcp_env.setattr(jev_classification.JevClassificationCritic, "evaluate_codebase_structure", _forbidden)
    hermetic_gcp_env.setattr(jev_confidence.JevConfidenceVectorCritic, "evaluate_compliance", _forbidden)

    spy = _ClientSpy().install(hermetic_gcp_env)
    res = _run_scenario(tmp_path, no_critics=no_critics)
    assert res["system1_evaluation"]["grading_source"] == "gemini-decision-1"
    assert isinstance(spy.clients[SYSTEM1_CRITIC_ALIAS], VertexGenAIClient)
    assert spy.clients[SYSTEM1_CRITIC_ALIAS].call_count == 1


def test_system1_grades_independently_of_the_system2_panel(hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    only_s1 = _run_scenario(tmp_path / "a", no_critics=True)
    with_panel = _run_scenario(tmp_path / "b", no_critics=False)

    assert not only_s1["actor_critic_scores"]
    assert only_s1["system2_critic_model"] is None
    assert only_s1["token_usage"]["critics"]["total_tokens"] == 0
    assert only_s1["system1_evaluation"]["telemetry"]["total_tokens"] > 0, "System 1 still grades without System 2"

    assert with_panel["actor_critic_scores"]
    assert with_panel["system2_critic_model"] not in (None, SYSTEM1_CRITIC_ALIAS, MIQ_ALIAS)
    assert with_panel["token_usage"]["critics"]["total_tokens"] > 0
    assert "actor_critic_evaluation" in with_panel["timing"]["phase_timings_ms"]

    for key in ("rubric_score", "rubric_rating", "weighted_score", "checks_evaluated", "detected_anomalies"):
        assert with_panel["system1_evaluation"][key] == only_s1["system1_evaluation"][key]
    assert with_panel["system1_critic_model"] == only_s1["system1_critic_model"] == "gemini-decision-1"


@pytest.mark.parametrize(
    "run_kwargs,expected_project,expected_location",
    [
        pytest.param(
            dict(project_id="linked-project", location="europe-west4", use_vertex=True, auth_mode="vertex_rest"),
            "linked-project",
            "europe-west4",
            id="linked_project_rest_auth",
        ),
        pytest.param(dict(project_id="linked-project", location="us-central1"), "linked-project", "us-central1", id="linked_project_default_auth"),
        pytest.param(
            dict(project_id="linked-project", location="europe-west4", actor_project_id="actor-project", actor_location="us-central1"),
            "actor-project",
            "us-central1",
            id="dedicated_actor_project",
        ),
        pytest.param(dict(), "devbench-eval-sandbox", "global", id="registry_defaults"),
    ],
)
def test_runner_connects_system1_exactly_like_the_assessed_model(
    hermetic_gcp_env: pytest.MonkeyPatch,
    tmp_path: Path,
    run_kwargs: Dict[str, Any],
    expected_project: str,
    expected_location: str,
) -> None:
    spy = _ClientSpy().install(hermetic_gcp_env)
    res = _run_scenario(tmp_path, no_critics=True, **run_kwargs)
    assert spy.connection(SYSTEM1_CRITIC_ALIAS) == spy.connection(MIQ_ALIAS)
    s1_client = spy.clients[SYSTEM1_CRITIC_ALIAS]
    assert (s1_client.project_id, s1_client.location) == (expected_project, expected_location)
    tel = res["system1_evaluation"]["telemetry"]
    assert (tel["project_id"], tel["location"]) == (expected_project, expected_location)
    assert tel["execution_mode"] == "mock"
    assert tel["provider"] == "vertex_genai"


@pytest.mark.parametrize(
    "env",
    [
        pytest.param({"GOOGLE_CLOUD_PROJECT": "env-project", "VERTEX_LOCATION": "europe-west4"}, id="project+vertex_location"),
        pytest.param({"ACTOR_PROJECT_ID": "actor-env-project", "ACTOR_LOCATION": "us-central1"}, id="actor_env"),
        pytest.param({"GOOGLE_CLOUD_PROJECT": "env-project", "CRITIC_PROJECT_ID": "system2-critic-project"}, id="system2_critic_project_env"),
        pytest.param({"GOOGLE_CLOUD_PROJECT": "env-project", "CRITIC_LOCATION": "us-east5"}, id="system2_critic_location_env"),
        pytest.param({"GOOGLE_CLOUD_PROJECT": "env-project", "VERTEX_LOCATION_ANTHROPIC": "us-east5"}, id="anthropic_partner_region_env"),
    ],
)
def test_runner_connects_system1_like_the_miq_under_ambient_environment(
    hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path, env: Dict[str, str]
) -> None:
    """``.env.example``: "By default it is connected exactly like the MIQ (same ACTOR project / location / auth mode)".

    System 2 routing variables (``CRITIC_*``) and the Claude partner region must not divert System 1.
    """
    for key, value in env.items():
        hermetic_gcp_env.setenv(key, value)
    spy = _ClientSpy().install(hermetic_gcp_env)
    _run_scenario(tmp_path, no_critics=True)
    assert spy.connection(SYSTEM1_CRITIC_ALIAS) == spy.connection(MIQ_ALIAS), (
        f"System 1 connected as {spy.connection(SYSTEM1_CRITIC_ALIAS)} but the MIQ as {spy.connection(MIQ_ALIAS)} under env {env}"
    )


@pytest.mark.parametrize(
    "run_kwargs,extra_env",
    [
        pytest.param(dict(project_id="linked-project", location="europe-west4"), {}, id="linked_project_passed_explicitly"),
        pytest.param(dict(), {"GOOGLE_CLOUD_PROJECT": "env-project", "VERTEX_LOCATION": "europe-west4"}, id="linked_project_from_environment"),
    ],
)
def test_documented_system1_project_and_location_override_is_honoured_by_the_runner(
    hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path, run_kwargs: Dict[str, Any], extra_env: Dict[str, str]
) -> None:
    """``.env.example``: "SYSTEM1_PROJECT_ID / SYSTEM1_LOCATION -> serve System 1 from another project/region"."""
    hermetic_gcp_env.setenv("SYSTEM1_PROJECT_ID", "system1-dedicated-project")
    hermetic_gcp_env.setenv("SYSTEM1_LOCATION", "us-west1")
    for key, value in extra_env.items():
        hermetic_gcp_env.setenv(key, value)
    spy = _ClientSpy().install(hermetic_gcp_env)
    res = _run_scenario(tmp_path, no_critics=True, **run_kwargs)

    s1_client, miq_client = spy.clients[SYSTEM1_CRITIC_ALIAS], spy.clients[MIQ_ALIAS]
    assert (s1_client.project_id, s1_client.location) == ("system1-dedicated-project", "us-west1")
    assert miq_client.project_id != "system1-dedicated-project", "the override must not leak into the assessed model"
    assert miq_client.location == "europe-west4"
    tel = res["system1_evaluation"]["telemetry"]
    assert (tel["project_id"], tel["location"]) == ("system1-dedicated-project", "us-west1")


def test_negative_fixture_is_failed_by_system1(hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    res = _run_scenario(tmp_path, scenario_id="complex_skill_synthesis", fixtures_path=REPO_ROOT / "fixtures" / "negative")
    s1 = res["system1_evaluation"]
    _assert_system1_contract(s1, "complex_skill_synthesis")
    assert s1["rubric_score"] == 1
    assert s1["passed"] is False
    assert s1["weighted_score"] == pytest.approx(0.5)
    assert s1["detected_anomalies"], "decisive negative evidence must be reported"
    assert any(not c["passed"] for c in s1["checks_evaluated"])
    assert res["passed"] is False and res["exit_code"] == 1


@pytest.mark.parametrize(
    "failing,stage",
    [
        pytest.param(_FailingSystem1Client(exc=RuntimeError("503 Service Unavailable")), "invoke", id="transport_error"),
        pytest.param(_FailingSystem1Client(text="<html>502 Bad Gateway</html>"), "parse", id="malformed_response"),
    ],
)
def test_vertex_failure_does_not_crash_the_runner_and_is_recorded(
    hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path, failing: _FailingSystem1Client, stage: str
) -> None:
    failing.calls = 0
    _inject_failing_system1(hermetic_gcp_env, failing)
    res = _run_scenario(tmp_path, no_critics=True)

    assert failing.calls == 1
    s1 = res["system1_evaluation"]
    _assert_system1_contract(s1, "oauth_api_enablement")
    assert s1["grading_source"] == "deterministic_fallback"
    assert s1["error"]["stage"] == stage
    assert s1["error"]["error_type"] and s1["error"]["message"]
    assert any("System 1 grading unavailable" in a for a in s1["detected_anomalies"])
    assert res["rubric_score"] == s1["rubric_score"]

    trace = json.loads(Path(res["trace_path"]).read_text(encoding="utf-8"))
    assert trace["system1_evaluation"]["grading_source"] == "deterministic_fallback"
    assert trace["system1_evaluation"]["error"]["stage"] == stage


def test_runner_replays_system1_from_critic_cache(hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    first = _run_scenario(tmp_path, no_critics=True)
    second = _run_scenario(tmp_path, no_critics=True)
    replayed = _run_scenario(tmp_path, no_critics=True, replay=True)

    t1, t2 = first["system1_evaluation"]["telemetry"], second["system1_evaluation"]["telemetry"]
    assert t1["cached"] is False and t1["total_tokens"] > 0
    assert t2["cached"] is True
    assert (t2["input_tokens"], t2["output_tokens"], t2["total_tokens"], t2["estimated_cost_usd"]) == (0, 0, 0, 0.0)
    assert second["token_usage"]["system1"]["total_tokens"] == 0
    assert second["token_usage"]["system1_cost_usd"] == 0.0
    assert replayed["system1_evaluation"]["telemetry"]["cached"] is True
    for run in (second, replayed):
        for key in ("rubric_score", "rubric_rating", "reasoning", "checks_evaluated", "grading_source"):
            assert run["system1_evaluation"][key] == first["system1_evaluation"][key]
    assert list((tmp_path / "critic_cache" / SYSTEM1_CRITIC_ALIAS).glob("*.json")), "System 1 verdict must be stored in the CriticCache"


def test_runner_no_cache_always_regrades(hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    runs = [_run_scenario(tmp_path, no_critics=True, no_cache=True) for _ in range(2)]
    for run in runs:
        tel = run["system1_evaluation"]["telemetry"]
        assert tel["cached"] is False
        assert tel["total_tokens"] > 0
    assert runs[0]["system1_evaluation"]["rubric_score"] == runs[1]["system1_evaluation"]["rubric_score"]


def test_suite_run_aggregates_system1_with_difficulty_weights(hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    suite = execute_suite_run(
        suite_id="cloud_tool_writing",
        model_alias=MIQ_ALIAS,
        mode="mock",
        no_cache=True,
        cache_dir=tmp_path / "cache",
        telemetry_dir=tmp_path / "telemetry",
    )
    assert suite["system1_critic_model"] == "gemini-decision-1"
    agg = suite["system1_evaluation"]
    assert agg["critic_model"] == "gemini-decision-1"
    assert agg["difficulty_weights"] == EXPECTED_WEIGHTS
    assert agg["total_scenarios"] == len(suite["tests"]) == len(agg["scenarios"])
    assert suite["jev_evaluation"] == agg

    tiers: Dict[str, List[int]] = {}
    for scenario in agg["scenarios"]:
        _assert_system1_contract(scenario)
        assert scenario["grading_source"] == "gemini-decision-1"
        tiers.setdefault(scenario["difficulty"], []).append(scenario["rubric_score"])
    expected = sum(sum(v) / len(v) * EXPECTED_WEIGHTS[k] for k, v in tiers.items()) / sum(EXPECTED_WEIGHTS[k] for k in tiers)
    assert agg["composite_score"] == pytest.approx(expected, abs=1e-3)
    assert agg["telemetry"]["total_tokens"] == sum(s["telemetry"]["total_tokens"] for s in agg["scenarios"]) > 0
    assert agg["telemetry"]["fallback_evaluations"] == 0

    for row in suite["tests"]:
        assert row["system1_critic_model"] == "gemini-decision-1"
        assert row["system1_evaluation"]["critic_model"] == "gemini-decision-1"


# ===========================================================================
# 2. Harbor runner
# ===========================================================================
def test_harbor_job_grades_with_gemini_decision_1_on_the_linked_project(
    hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    spy = _ClientSpy().install(hermetic_gcp_env)
    res = run_harbor_scenario_job(
        scenario_id="oauth_api_enablement",
        model_alias=MIQ_ALIAS,
        mode="mock",
        agent_type="oracle",
        output_dir=tmp_path / "jobs",
        runs_dir=tmp_path / "runs",
        telemetry_dir=tmp_path / "telemetry",
        cache_dir=tmp_path / "cache",
        no_cache=True,
        no_critics=True,
        project_id="harbor-linked-project",
        location="europe-west4",
        use_vertex=True,
        auth_mode="vertex_rest",
    )
    assert res["harbor"]["enabled"] is True
    s1 = res["system1_evaluation"]
    _assert_system1_contract(s1, "oauth_api_enablement")
    assert res["system1_critic_model"] == "gemini-decision-1"
    assert s1["grading_source"] == "gemini-decision-1"
    assert s1["telemetry"]["total_tokens"] > 0
    assert (s1["telemetry"]["project_id"], s1["telemetry"]["location"]) == ("harbor-linked-project", "europe-west4")
    assert spy.connection(SYSTEM1_CRITIC_ALIAS) == spy.connection(MIQ_ALIAS)
    assert spy.clients[SYSTEM1_CRITIC_ALIAS].auth_mode == "vertex_rest"
    assert res["jev_evaluation"] == s1
    assert "system1_evaluation" in res["timing"]["phase_timings_ms"]


# ===========================================================================
# 3. Web eval_runner (request resolution + run execution)
# ===========================================================================
def _snapshot(project_id: str = "studio-linked-project", location: str = "europe-west4") -> Dict[str, Any]:
    return {
        "project_id": project_id,
        "location": location,
        "linked": True,
        "link_status": {"verified": False, "source": "offline_catalog", "errors": []},
        "models": [{"id": MIQ_ALIAS, "name": "Gemini 3.5 Flash", "brand": "gemini", "enabled": True, "location": location}],
    }


def _eval_payload(**overrides: Any) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "scenario_id": "oauth_api_enablement",
        "model_alias": MIQ_ALIAS,
        "agent_type": "agy",
        "harbor": False,
        "mode": "mock",
        "candidate_override": _unique_candidate(),
    }
    payload.update(overrides)
    return payload


def _execute_web_run(req: Dict[str, Any]) -> Dict[str, Any]:
    runs: Dict[str, Dict[str, Any]] = {}
    run_id = f"test_run_{uuid.uuid4().hex[:8]}"
    run_evaluation(run_id, req, runs, threading.Lock())
    return runs[run_id]


def test_eval_request_mirrors_linked_project_for_system1(hermetic_gcp_env: pytest.MonkeyPatch) -> None:
    req = resolve_eval_request(_eval_payload(), _snapshot())
    assert req["system1_critic_model"] == "gemini-decision-1"
    assert req["system1_critic"]["id"] == "gemini-decision-1"
    assert req["system1_critic"]["provider"] == "vertex_genai"
    assert (req["system1_project_id"], req["system1_location"]) == ("studio-linked-project", "europe-west4")
    assert (req["system1_project_id"], req["system1_location"]) == (req["actor_project_id"], req["actor_location"])
    assert (req["gcp_project_id"], req["gcp_location"]) == ("studio-linked-project", "europe-west4")


def test_eval_request_system1_follows_dedicated_actor_project(hermetic_gcp_env: pytest.MonkeyPatch) -> None:
    req = resolve_eval_request(_eval_payload(actor_project_id="actor-project", actor_location="us-central1"), _snapshot())
    assert (req["system1_project_id"], req["system1_location"]) == ("actor-project", "us-central1")


@pytest.mark.parametrize(
    "critic,expect_no_critics,expect_model",
    [
        ("none", True, None),
        ("auto", False, None),
        (None, False, None),
        ("gemini-3.8-flash", False, "gemini-3.8-flash"),
        ("claude-sonnet-4-6", False, "claude-sonnet-4-6"),
    ],
)
def test_critic_selection_only_controls_system2(
    hermetic_gcp_env: pytest.MonkeyPatch, critic: Optional[str], expect_no_critics: bool, expect_model: Optional[str]
) -> None:
    payload = _eval_payload()
    if critic is not None:
        payload["critic_model"] = critic
    req = resolve_eval_request(payload, _snapshot())
    assert req["no_critics"] is expect_no_critics
    assert req["critic_model"] == expect_model
    assert req["system1_critic_model"] == "gemini-decision-1", "System 1 is always Gemini Decision 1"


def test_web_run_surfaces_system1_evaluation_tokens_and_cost(hermetic_gcp_env: pytest.MonkeyPatch) -> None:
    spy = _ClientSpy().install(hermetic_gcp_env)
    run = _execute_web_run(resolve_eval_request(_eval_payload(critic_model="none"), _snapshot()))

    assert run["status"] == "COMPLETED"
    assert run["system1_critic_model"] == "gemini-decision-1"
    assert run["system1_critic"]["id"] == "gemini-decision-1"
    assert (run["system1_project_id"], run["system1_location"]) == ("studio-linked-project", "europe-west4")
    assert run["no_critics"] is True

    s1 = run["system1_evaluation"]
    _assert_system1_contract(s1, "oauth_api_enablement")
    assert s1["telemetry"]["cached"] is False and s1["telemetry"]["total_tokens"] > 0
    # The project/location reported to the UI are the ones the critic client was really configured with
    assert (s1["telemetry"]["project_id"], s1["telemetry"]["location"]) == (run["system1_project_id"], run["system1_location"])
    assert spy.connection(SYSTEM1_CRITIC_ALIAS) == spy.connection(MIQ_ALIAS)

    summary = run["system1_summary"]
    assert summary["critic_model"] == "gemini-decision-1"
    assert summary["critic_display_name"] == "Gemini Decision 1 (Vertex AI)"
    assert (summary["project_id"], summary["location"]) == ("studio-linked-project", "europe-west4")
    assert summary["evaluated_tests"] == 1
    assert summary["average_rubric_score"] == s1["rubric_score"]
    assert summary["total_tokens"] == s1["telemetry"]["total_tokens"]
    assert summary["estimated_cost_usd"] == pytest.approx(s1["telemetry"]["estimated_cost_usd"])
    assert summary["fallback_tests"] == 0
    assert summary["scenarios"] == [s1]

    assert run["timing"]["phase_timings_ms"]["system1_evaluation"] > 0
    assert run["token_usage"]["system1"] == {"critic_model": "gemini-decision-1", "total_tokens": s1["telemetry"]["total_tokens"]}

    (row,) = run["test_results"]
    assert SYSTEM1_ROW_KEYS <= set(row)
    assert row["system1_critic_model"] == "gemini-decision-1"
    assert row["system1_rubric_score"] == s1["rubric_score"]
    assert row["system1_rubric_rating"] == s1["rubric_rating"]
    assert row["system1_normalized_score"] == s1["normalized_score"]
    assert row["system1_weighted_score"] == pytest.approx(s1["weighted_score"])
    assert row["system1_passed"] is s1["passed"]
    assert row["system1_grading_source"] == "gemini-decision-1"
    assert row["system1_tokens"] == s1["telemetry"]["total_tokens"]
    assert row["system1_cost_usd"] == pytest.approx(s1["telemetry"]["estimated_cost_usd"])
    assert row["system1_evaluation"] == s1
    assert row["rubric_score"] == s1["rubric_score"]

    report = run["report"]
    assert report["system1_critic_model"] == "gemini-decision-1"
    assert report["system1_critic_display_name"] == "Gemini Decision 1 (Vertex AI)"
    assert (report["system1_project_id"], report["system1_location"]) == ("studio-linked-project", "europe-west4")
    assert report["avg_system1_rubric_score"] == s1["rubric_score"]
    assert report["total_system1_tokens"] == s1["telemetry"]["total_tokens"]
    assert report["total_system1_cost_usd"] == pytest.approx(s1["telemetry"]["estimated_cost_usd"])
    assert report["system1_fallback_tests"] == 0
    json.dumps(run)  # the whole run payload is served as JSON by /api/runs/<id>


def test_web_multi_test_run_reports_system1_summary(hermetic_gcp_env: pytest.MonkeyPatch) -> None:
    payload = _eval_payload(scenario_ids=["oauth_api_enablement", "storage_operations"], critic_model="none")
    payload.pop("scenario_id")
    payload.pop("candidate_override")
    run = _execute_web_run(resolve_eval_request(payload, _snapshot()))

    assert run["status"] == "COMPLETED"
    rows = run["test_results"]
    assert [r["scenario_id"] for r in rows] == ["oauth_api_enablement", "storage_operations"]
    summary = run["system1_summary"]
    assert run["system1_evaluation"] == summary, "multi-test runs expose the aggregate as system1_evaluation"
    assert summary["evaluated_tests"] == 2
    assert summary["average_rubric_score"] == pytest.approx(sum(r["system1_rubric_score"] for r in rows) / 2, abs=1e-3)
    assert summary["average_normalized_score"] == pytest.approx(sum(r["system1_normalized_score"] for r in rows) / 2, abs=1e-2)
    assert summary["passed_tests"] == sum(1 for r in rows if r["system1_passed"])
    assert summary["total_tokens"] == sum(r["system1_tokens"] for r in rows)
    assert [s["scenario_id"] for s in summary["scenarios"]] == ["oauth_api_enablement", "storage_operations"]
    for scenario in summary["scenarios"]:
        _assert_system1_contract(scenario)
    report = run["report"]
    assert report["total_system1_tokens"] == summary["total_tokens"]
    assert report["avg_system1_rubric_score"] == pytest.approx(summary["average_rubric_score"], abs=1e-3)


def test_web_run_reports_system1_fallback_when_vertex_fails(hermetic_gcp_env: pytest.MonkeyPatch) -> None:
    failing = _FailingSystem1Client(exc=RuntimeError("403 Publisher model gemini-decision-1 is not enabled"))
    _inject_failing_system1(hermetic_gcp_env, failing)
    run = _execute_web_run(resolve_eval_request(_eval_payload(critic_model="none"), _snapshot()))

    assert failing.calls == 1
    assert run["status"] == "COMPLETED", "a System 1 outage must not abort the run"
    (row,) = run["test_results"]
    assert row["status"] != "ERROR"
    assert row["system1_grading_source"] == "deterministic_fallback"
    assert row["system1_evaluation"]["error"]["stage"] == "invoke"
    assert row["system1_tokens"] == 0
    assert run["report"]["system1_fallback_tests"] == 1
    assert run["system1_summary"]["fallback_tests"] == 1
    assert run["system1_evaluation"]["grading_source"] == "deterministic_fallback"


# ===========================================================================
# 4. Web API endpoints (real ThreadingHTTPServer on loopback)
# ===========================================================================
_SERVER_ENV_PREFIXES = (
    "GOOGLE_CLOUD_", "GOOGLE_VERTEX_", "GOOGLE_GENAI_", "VERTEX_", "GCP_", "CRITIC_", "ACTOR_", "CANDIDATE_",
    "SYSTEM1_", "GEMINI_", "CLOUDSDK_CORE_", "CLOUD_ML_", "DEVBENCH_USE_", "DEVBENCH_AUTH_", "BENCHMAXXER_",
)  # fmt: skip


@pytest.fixture(scope="module")
def studio_api(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Boot the Studio server on an ephemeral loopback port with fully isolated process-global state."""
    import devbench.models.factory as factory_mod
    import devbench.telemetry.tokens as tokens_mod
    import devbench.ui.web.server as server_mod

    saved_env = dict(os.environ)
    saved_state = copy.deepcopy(server_mod.GCP_RUNTIME_STATE)
    saved_runtime_models = factory_mod.get_runtime_models()
    saved_resolver = tokens_mod.resolve_project_dotenv

    for key in list(os.environ):
        if key.startswith(_SERVER_ENV_PREFIXES) or key in ("GOOGLE_API_KEY", "TOKEN_OVERLAY_ENV"):
            del os.environ[key]
    os.environ["DEVBENCH_STATE_DIR"] = str(tmp_path_factory.mktemp("studio_api_state"))
    missing_dotenv = tmp_path_factory.mktemp("studio_api_env") / "no-project.env"
    tokens_mod.resolve_project_dotenv = lambda dotenv_path=None: Path(dotenv_path) if dotenv_path else missing_dotenv
    server_mod.GCP_RUNTIME_STATE = None
    factory_mod.register_runtime_models({}, replace=True)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    httpd = server_mod.start_web_server(host="127.0.0.1", port=port, open_browser=False)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    try:
        deadline = time.monotonic() + 15.0
        while True:
            try:
                with urllib.request.urlopen(f"{base_url}/api/health", timeout=2.0) as resp:
                    if resp.status == 200:
                        break
            except OSError:
                if time.monotonic() > deadline:
                    raise AssertionError("Studio web server did not become ready within 15s")
                time.sleep(0.05)
        _http(base_url, "POST", "/api/gcp/config", {"project_id": "studio-linked-project", "location": "europe-west4", "enabled_model_ids": [MIQ_ALIAS, "gemini-3.8-flash"]})
        yield base_url
    finally:
        httpd.shutdown()
        httpd.server_close()
        thread.join(timeout=10)
        os.environ.clear()
        os.environ.update(saved_env)
        tokens_mod.resolve_project_dotenv = saved_resolver
        server_mod.GCP_RUNTIME_STATE = saved_state
        factory_mod.register_runtime_models(saved_runtime_models, replace=True)


def _http(base_url: str, method: str, path: str, payload: Optional[Dict[str, Any]] = None, timeout: float = 120.0) -> Dict[str, Any]:
    assert base_url.startswith("http://127.0.0.1:"), "tests may only talk to the loopback test server"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(f"{base_url}{path}", data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        assert resp.status == 200
        return json.loads(resp.read().decode("utf-8"))


def _assert_system1_descriptor(desc: Dict[str, Any]) -> None:
    assert desc["id"] == "gemini-decision-1"
    assert desc["model_name"] == "gemini-decision-1"
    assert desc["provider"] == "vertex_genai"
    assert desc["display_name"] == "Gemini Decision 1 (Vertex AI)"
    assert desc["always_on"] is True
    assert desc["invariance_controls"] == {"temperature": 0.0, "seed": 42}


@pytest.mark.parametrize("path", ["/api/config", "/api/critics"])
def test_api_exposes_gemini_decision_1_as_default_system1_critic(studio_api: str, path: str) -> None:
    data = _http(studio_api, "GET", path)
    _assert_system1_descriptor(data["system1_critic"])
    assert data["default_system1_critic_model"] == "gemini-decision-1"
    assert data["critic_models"][0] == "gemini-decision-1"
    options = {opt["id"]: opt for opt in data["critic_options"]}
    assert {"auto", "none"} <= set(options)
    assert options["none"]["name"] == "No System 2 Panel (Gemini Decision 1 Only)"
    assert all(opt.get("system") == "system2" for opt in options.values()), "selectable critics are System 2 only"
    assert "jev" not in json.dumps(data["critic_options"]).lower()
    assert "jev" not in json.dumps(data["system1_critic"]["display_name"]).lower()


def test_api_config_branding_replaces_jev(studio_api: str) -> None:
    cfg = _http(studio_api, "GET", "/api/config")
    powered_by = [p["name"] for p in cfg["app"]["powered_by"]]
    assert "Gemini Decision 1" in powered_by
    assert "Jev" not in powered_by


def test_api_models_exposes_system1_critic(studio_api: str) -> None:
    data = _http(studio_api, "GET", "/api/models")
    _assert_system1_descriptor(data["system1_critic"])
    assert data["system1_critic"]["project_id"] == data["project_id"] if "project_id" in data else True


def test_api_system1_connection_mirrors_the_linked_gcp_project(studio_api: str) -> None:
    for path in ("/api/config", "/api/critics", "/api/models"):
        s1 = _http(studio_api, "GET", path)["system1_critic"]
        assert (s1["project_id"], s1["location"]) == ("studio-linked-project", "europe-west4"), path

    try:
        updated = _http(studio_api, "POST", "/api/gcp/config", {"project_id": "relinked-project", "location": "us-central1"})
        assert (updated["project_id"], updated["location"]) == ("relinked-project", "us-central1")
        for path in ("/api/config", "/api/critics", "/api/models"):
            s1 = _http(studio_api, "GET", path)["system1_critic"]
            assert (s1["project_id"], s1["location"]) == ("relinked-project", "us-central1"), path
        assert _http(studio_api, "GET", "/api/config")["gcp_runtime"]["project_id"] == "relinked-project"
    finally:
        _http(studio_api, "POST", "/api/gcp/config", {"project_id": "studio-linked-project", "location": "europe-west4"})


@pytest.mark.parametrize(
    "critic_payload,expected_critic_echo,expected_no_critics",
    [
        pytest.param({"critic_model": "none"}, "None (System 1 Only)", True, id="system1_only"),
        pytest.param({}, "Auto Cross-Evaluator", False, id="auto_system2"),
        pytest.param({"critic_model": "gemini-3.8-flash", "critic_location": "us-central1"}, "gemini-3.8-flash", False, id="explicit_system2"),
    ],
)
def test_api_eval_run_grades_with_system1_for_every_critic_selection(
    studio_api: str, critic_payload: Dict[str, Any], expected_critic_echo: str, expected_no_critics: bool
) -> None:
    payload = _eval_payload(**critic_payload)
    payload["async"] = False
    run = _http(studio_api, "POST", "/api/eval/run", payload)

    assert run["status"] == "COMPLETED"
    assert run["critic_model"] == expected_critic_echo
    assert run["no_critics"] is expected_no_critics
    assert run["system1_critic_model"] == "gemini-decision-1"
    _assert_system1_descriptor({**run["system1_critic"], "always_on": True})
    assert (run["system1_project_id"], run["system1_location"]) == ("studio-linked-project", "europe-west4")
    assert (run["gcp_project_id"], run["gcp_location"]) == ("studio-linked-project", "europe-west4")

    s1 = run["system1_evaluation"]
    _assert_system1_contract(s1, "oauth_api_enablement")
    assert s1["grading_source"] == "gemini-decision-1"
    assert s1["telemetry"]["total_tokens"] > 0
    assert (s1["telemetry"]["project_id"], s1["telemetry"]["location"]) == ("studio-linked-project", "europe-west4")
    (row,) = run["test_results"]
    assert SYSTEM1_ROW_KEYS <= set(row)
    assert row["system1_tokens"] == s1["telemetry"]["total_tokens"]
    assert run["report"]["total_system1_tokens"] == s1["telemetry"]["total_tokens"]
    assert run["report"]["system1_critic_model"] == "gemini-decision-1"
    critic_tokens = sum(int(r.get("critic_tokens", 0) or 0) for r in run["test_results"])
    assert (critic_tokens == 0) is expected_no_critics

    # The stored run is retrievable and identical for the System 1 payload
    fetched = _http(studio_api, "GET", f"/api/runs/{run['run_id']}")
    assert fetched["system1_critic_model"] == "gemini-decision-1"
    assert fetched["system1_evaluation"] == s1
    assert fetched["system1_summary"] == run["system1_summary"]


def test_api_runs_listing_includes_system1_graded_runs(studio_api: str) -> None:
    """``GET /api/runs`` lists active + recent runs, each advertising the System 1 critic."""
    payload = {**_eval_payload(critic_model="none"), "async": False}
    run = _http(studio_api, "POST", "/api/eval/run", payload)
    assert run["status"] == "COMPLETED"

    listing = _http(studio_api, "GET", "/api/runs", timeout=30.0)
    assert isinstance(listing["active_runs"], list) and isinstance(listing["recent_runs"], list)
    by_id = {r["run_id"]: r for r in listing["active_runs"]}
    assert run["run_id"] in by_id
    listed = by_id[run["run_id"]]
    assert listed["system1_critic_model"] == "gemini-decision-1"
    assert listed["system1_evaluation"]["critic_model"] == "gemini-decision-1"
    assert listed["system1_evaluation"]["rubric_score"] == run["system1_evaluation"]["rubric_score"]


def test_api_async_eval_run_completes_with_system1_payload(studio_api: str) -> None:
    started = _http(studio_api, "POST", "/api/eval/run", {**_eval_payload(critic_model="none"), "async": True})
    assert started["status"] == "RUNNING"
    run_id = started["run_id"]

    deadline = time.monotonic() + 120.0
    while True:
        run = _http(studio_api, "GET", f"/api/runs/{run_id}")
        if run.get("status") in ("COMPLETED", "FAILED"):
            break
        assert run["system1_critic_model"] == "gemini-decision-1", "in-flight runs already advertise the System 1 critic"
        assert time.monotonic() < deadline, f"run {run_id} did not finish within 120s (phase={run.get('current_phase')})"
        time.sleep(0.1)

    assert run["status"] == "COMPLETED"
    _assert_system1_contract(run["system1_evaluation"], "oauth_api_enablement")
    assert run["report"]["total_system1_tokens"] > 0


def test_api_rejects_unknown_scenario_without_running_system1(studio_api: str) -> None:
    payload = {**_eval_payload(scenario_id="definitely_not_a_scenario"), "async": False}
    req = urllib.request.Request(
        f"{studio_api}/api/eval/run", data=json.dumps(payload).encode("utf-8"), method="POST", headers={"Content-Type": "application/json"}
    )
    with pytest.raises(urllib.error.HTTPError) as excinfo:
        urllib.request.urlopen(req, timeout=30.0)
    assert excinfo.value.code == 400
    body = json.loads(excinfo.value.read().decode("utf-8"))
    assert body["success"] is False and "definitely_not_a_scenario" in body["error"]


# ===========================================================================
# 5. devbench CLI
# ===========================================================================
@pytest.mark.parametrize("flag", ["--system1-only", "--no-critics", "--jev-only"])
def test_cli_run_reports_system1_evaluation(
    hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str], flag: str
) -> None:
    rc = cli_main(
        [
            "run",
            "--scenario", "oauth_api_enablement",
            "--model", MIQ_ALIAS,
            "--mode", "mock",
            "--no-cache",
            flag,
            "--project", "cli-linked-project",
            "--location", "europe-west4",
            "--cache-dir", str(tmp_path / "cache"),
            "--telemetry-dir", str(tmp_path / "telemetry"),
        ]
    )  # fmt: skip
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 == out["exit_code"]
    assert out["passed"] is True
    assert out["system1_critic_model"] == "gemini-decision-1"
    s1 = out["system1_evaluation"]
    _assert_system1_contract(s1, "oauth_api_enablement")
    assert s1["grading_source"] == "gemini-decision-1"
    assert s1["telemetry"]["cached"] is False and s1["telemetry"]["total_tokens"] > 0
    assert (s1["telemetry"]["project_id"], s1["telemetry"]["location"]) == ("cli-linked-project", "europe-west4")
    assert out["rubric_score"] == s1["rubric_score"]
    assert out["actor_critic_composite"] is None, f"{flag} must skip the System 2 panel"
    assert out["token_usage"]["system1"]["total_tokens"] == s1["telemetry"]["total_tokens"]
    assert "system1_evaluation" in out["timing"]["phase_timings_ms"]


def test_cli_run_with_system2_panel_still_reports_system1(
    hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = cli_main(
        [
            "run",
            "--scenario", "oauth_api_enablement",
            "--model", MIQ_ALIAS,
            "--mode", "mock",
            "--no-cache",
            "--cache-dir", str(tmp_path / "cache"),
            "--telemetry-dir", str(tmp_path / "telemetry"),
        ]
    )  # fmt: skip
    out = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert out["actor_critic_composite"] is not None
    assert out["system1_critic_model"] == "gemini-decision-1"
    _assert_system1_contract(out["system1_evaluation"], "oauth_api_enablement")


# ===========================================================================
# 6. CLI inspector
# ===========================================================================
def _render(run_data: Dict[str, Any]) -> str:
    buf = StringIO()
    render_run_inspection(run_data, console=Console(file=buf, force_terminal=False, width=200, color_system=None))
    return buf.getvalue()


def test_inspector_renders_gemini_decision_1_breakdown(hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    res = _run_scenario(tmp_path, scenario_id="complex_skill_synthesis")
    output = _render(res)
    s1 = res["system1_evaluation"]

    assert "System 1 Baseline Critic" in output
    assert "Gemini Decision 1 (Vertex AI)" in output
    assert "gemini-decision-1" in output
    assert "vertex_genai" in output
    assert f"Rubric Score: {s1['rubric_score']}/5" in output
    assert s1["rubric_rating"] in output
    assert "Checks Evaluated" in output
    assert "Detected Anomalies" in output
    for legacy in ("Jev-Noul", "Jev-Classification", "Jev-Confidence", "Jev Evaluation"):
        assert legacy not in output
    assert "Actor-Critic Panel Breakdown" in output, "System 2 panel rendering must be preserved"


def test_inspector_flags_deterministic_fallback(hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _inject_failing_system1(hermetic_gcp_env, _FailingSystem1Client(exc=RuntimeError("503 Service Unavailable")))
    res = _run_scenario(tmp_path, no_critics=True)
    output = _render(res)
    assert "System 1 Baseline Critic" in output
    assert "deterministic_fallback" in output


def test_inspector_cli_reads_system1_from_persisted_telemetry(
    hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    res = _run_scenario(tmp_path, no_critics=True)
    telemetry_dir = str(tmp_path / "telemetry")
    assert inspector_main(["--latest", "--telemetry-dir", telemetry_dir]) == 0
    latest_out = capsys.readouterr().out
    assert inspector_main(["--run-id", res["run_id"], "--telemetry-dir", telemetry_dir]) == 0
    by_id_out = capsys.readouterr().out
    for out in (latest_out, by_id_out):
        assert "System 1 Baseline Critic" in out
        assert "Gemini Decision 1" in out


def test_manual_calibration_report_records_system1_baseline(hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    responses = iter(["4", "Reviewed System 1 verdict.", "n"])
    res = _run_scenario(
        tmp_path,
        scenario_id="complex_skill_synthesis",
        manual_eval=True,
        reports_dir=tmp_path / "manual_evals",
        manual_input_fn=lambda _prompt: next(responses),
    )
    report = json.loads((tmp_path / "manual_evals" / f"{res['run_id']}.json").read_text(encoding="utf-8"))
    baseline = report["system1_baseline"]
    s1 = res["system1_evaluation"]
    assert baseline["critic_model"] == "gemini-decision-1"
    assert baseline["rubric_score"] == s1["rubric_score"]
    assert baseline["rubric_rating"] == s1["rubric_rating"]
    assert baseline["grading_source"] == "gemini-decision-1"
    assert baseline["absolute_score_delta_vs_human"] == pytest.approx(abs(4 - s1["rubric_score"]))
