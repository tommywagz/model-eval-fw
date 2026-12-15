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

"""Unit tests: Vertex AI wiring of the System 1 baseline critic (Gemini Decision 1).

Contract under test (``vertex-decision1-critic`` skill, sections 1-3):

* ``gemini-decision-1`` is registered in ``configs/models.yaml`` AND ``DEFAULT_MODELS_FALLBACK``
  with ``provider == "vertex_genai"``.
* ``get_model_client("gemini-decision-1", ...)`` returns a ``VertexGenAIClient`` configured with the
  same ``project_id`` / ``location`` / auth path as an assessed (MIQ) Vertex Gemini model.
* The critic never bypasses the Model Factory, and every transport (injected SDK client, Vertex REST,
  curl preview) carries the invariance controls ``temperature=0.0`` / ``seed=42``.

Everything here is hermetic: no test performs a live network call. ``mode="live"`` clients are only
constructed, or are driven through an injected fake transport.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
import yaml

import devbench.critics.decision1 as decision1_mod
import devbench.models.factory as factory_mod
from devbench.critics import (
    INVARIANCE_SEED,
    INVARIANCE_TEMPERATURE,
    SYSTEM1_CONTRACT_MARKER,
    SYSTEM1_CRITIC_ALIAS,
    SYSTEM1_CRITIC_DISPLAY_NAME,
    SYSTEM1_CRITIC_PROVIDER,
    ActorCriticPanel,
    Decision1Critic,
    System1Orchestrator,
    resolve_system1_critic_alias,
    resolve_system1_critic_model,
    resolve_system1_model_name,
    system1_critic_descriptor,
)
from devbench.models.base import ModelResponse
from devbench.models.factory import DEFAULT_MODELS_FALLBACK, get_model_client, load_model_registry
from devbench.models.providers import VertexGenAIClient
from devbench.telemetry.cache import CriticCache

REPO_ROOT = Path(__file__).resolve().parent.parent
MODELS_YAML = REPO_ROOT / "configs" / "models.yaml"

#: An assessed Vertex Gemini model (MIQ) used as the reference for "wired identically".
MIQ_ALIAS = "gemini-3.5-flash"

PASSING_ASSERTIONS = [
    {"name": "cloud_run_health_check", "passed": True, "detail": "healthy"},
    {"name": "iam_least_privilege_check", "passed": True, "detail": "ok"},
]

VALID_VERDICT_JSON = json.dumps(
    {
        "rubric_score": 4,
        "rubric_rating": "Good / Proficient",
        "reasoning": "All blackbox assertions pass; minor quality gap.",
        "checks_evaluated": [{"name": "cloud_run_health_check", "passed": True, "detail": "healthy"}],
        "detected_anomalies": [],
    }
)


# ---------------------------------------------------------------------------
# 1. Model registry: configs/models.yaml + DEFAULT_MODELS_FALLBACK
# ---------------------------------------------------------------------------
def _yaml_entry() -> Dict[str, Any]:
    raw = yaml.safe_load(MODELS_YAML.read_text(encoding="utf-8"))
    assert SYSTEM1_CRITIC_ALIAS in raw["models"], "gemini-decision-1 must be registered in configs/models.yaml"
    return raw["models"][SYSTEM1_CRITIC_ALIAS]


def _assert_registry_contract(entry: Dict[str, Any]) -> None:
    assert entry["provider"] == "vertex_genai"
    assert entry["model_name"] == "gemini-decision-1"
    assert entry["location"] == "global"
    assert entry["role"] == "critic"
    assert entry["project_id"] == "devbench-eval-sandbox"
    assert entry["cost_per_1k_input_usd"] == pytest.approx(0.00050)
    assert entry["cost_per_1k_output_usd"] == pytest.approx(0.00200)
    gen = entry["generation_defaults"]
    assert gen["temperature"] == 0.0
    assert gen["seed"] == 42
    assert gen["max_output_tokens"] == 4096
    assert gen["top_p"] == pytest.approx(0.95)


def test_alias_constants_are_consistent_across_modules() -> None:
    assert SYSTEM1_CRITIC_ALIAS == "gemini-decision-1"
    assert factory_mod.SYSTEM1_CRITIC_ALIAS == SYSTEM1_CRITIC_ALIAS
    assert decision1_mod.SYSTEM1_CRITIC_ALIAS == SYSTEM1_CRITIC_ALIAS
    assert SYSTEM1_CRITIC_PROVIDER == "vertex_genai"
    assert SYSTEM1_CRITIC_DISPLAY_NAME == "Gemini Decision 1 (Vertex AI)"
    assert resolve_system1_critic_alias() == SYSTEM1_CRITIC_ALIAS
    assert resolve_system1_critic_model() == SYSTEM1_CRITIC_ALIAS
    assert ActorCriticPanel.system1_critic_model == SYSTEM1_CRITIC_ALIAS
    assert System1Orchestrator.critic_model == SYSTEM1_CRITIC_ALIAS
    assert Decision1Critic.critic_alias == SYSTEM1_CRITIC_ALIAS


def test_models_yaml_registers_gemini_decision_1_on_vertex_genai() -> None:
    _assert_registry_contract(_yaml_entry())


def test_default_models_fallback_registers_gemini_decision_1_on_vertex_genai() -> None:
    assert SYSTEM1_CRITIC_ALIAS in DEFAULT_MODELS_FALLBACK
    _assert_registry_contract(DEFAULT_MODELS_FALLBACK[SYSTEM1_CRITIC_ALIAS])


@pytest.mark.parametrize(
    "key",
    ["provider", "model_name", "project_id", "location", "role", "cost_per_1k_input_usd", "cost_per_1k_output_usd", "generation_defaults"],
)
def test_yaml_and_fallback_registry_entries_agree(key: str) -> None:
    assert _yaml_entry()[key] == DEFAULT_MODELS_FALLBACK[SYSTEM1_CRITIC_ALIAS][key]


def test_loaded_registry_exposes_gemini_decision_1(hermetic_gcp_env: pytest.MonkeyPatch) -> None:
    registry = load_model_registry()
    _assert_registry_contract(registry[SYSTEM1_CRITIC_ALIAS])


def test_factory_resolves_gemini_decision_1_from_fallback_when_yaml_is_unavailable(
    hermetic_gcp_env: pytest.MonkeyPatch,
) -> None:
    """Packaged installs without configs/models.yaml must still resolve the System 1 critic."""
    hermetic_gcp_env.setattr(factory_mod, "_resolve_registry_path", lambda config_path=None: None)
    registry = load_model_registry()
    _assert_registry_contract(registry[SYSTEM1_CRITIC_ALIAS])
    client = get_model_client(SYSTEM1_CRITIC_ALIAS, mode="mock", no_cache=True)
    assert isinstance(client, VertexGenAIClient)
    assert client.provider == "vertex_genai"
    assert client.model_name == "gemini-decision-1"


def test_system1_descriptor_describes_vertex_genai_critic(hermetic_gcp_env: pytest.MonkeyPatch) -> None:
    desc = system1_critic_descriptor()
    assert desc["id"] == SYSTEM1_CRITIC_ALIAS
    assert desc["model_name"] == "gemini-decision-1"
    assert desc["provider"] == "vertex_genai"
    assert desc["display_name"] == "Gemini Decision 1 (Vertex AI)"
    assert desc["invariance_controls"] == {"temperature": 0.0, "seed": 42}
    assert "Jev" in desc["replaces"]


# ---------------------------------------------------------------------------
# 2. get_model_client -> VertexGenAIClient, wired identically to an assessed MIQ
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("mode", ["mock", "live"])
def test_factory_returns_same_client_class_as_assessed_vertex_gemini_model(
    hermetic_gcp_env: pytest.MonkeyPatch, mode: str
) -> None:
    s1 = get_model_client(SYSTEM1_CRITIC_ALIAS, mode=mode, no_cache=True)
    miq = get_model_client(MIQ_ALIAS, mode=mode, no_cache=True)
    assert isinstance(s1, VertexGenAIClient)
    assert type(s1) is type(miq)
    assert s1.provider == miq.provider == "vertex_genai"
    assert s1.alias == SYSTEM1_CRITIC_ALIAS
    assert s1.model_name == "gemini-decision-1"
    assert s1.mode == mode


@pytest.mark.parametrize(
    "auth_mode,use_vertex",
    [(None, None), (None, True), ("vertex", None), ("vertex_rest", True), ("curl", True), ("api_key", False)],
)
def test_explicit_gcp_config_is_applied_identically_to_system1_and_miq(
    hermetic_gcp_env: pytest.MonkeyPatch, auth_mode: Optional[str], use_vertex: Optional[bool]
) -> None:
    kwargs: Dict[str, Any] = dict(
        mode="live", project_id="linked-project-123", location="europe-west4", use_vertex=use_vertex, auth_mode=auth_mode, no_cache=True
    )
    s1 = get_model_client(SYSTEM1_CRITIC_ALIAS, **kwargs)
    miq = get_model_client(MIQ_ALIAS, **kwargs)
    assert s1.project_id == miq.project_id == "linked-project-123"
    assert s1.location == miq.location == "europe-west4"
    assert s1.auth_mode == miq.auth_mode == auth_mode
    assert s1.use_vertex == miq.use_vertex
    assert s1.resolve_use_vertex() == miq.resolve_use_vertex()


def test_registry_defaults_match_assessed_vertex_gemini_model(hermetic_gcp_env: pytest.MonkeyPatch) -> None:
    s1 = get_model_client(SYSTEM1_CRITIC_ALIAS, mode="mock", no_cache=True)
    miq = get_model_client(MIQ_ALIAS, mode="mock", no_cache=True)
    assert (s1.project_id, s1.location) == (miq.project_id, miq.location) == ("devbench-eval-sandbox", "global")
    assert s1.resolve_use_vertex() is True and miq.resolve_use_vertex() is True


@pytest.mark.parametrize(
    "env",
    [
        pytest.param({"GOOGLE_CLOUD_PROJECT": "env-proj", "VERTEX_LOCATION": "europe-west4"}, id="project+vertex_location"),
        pytest.param({"GOOGLE_CLOUD_PROJECT": "env-proj", "GOOGLE_CLOUD_LOCATION": "us-central1"}, id="project+google_cloud_location"),
        pytest.param({"VERTEX_PROJECT_ID": "env-proj-2"}, id="vertex_project_only"),
        pytest.param(
            {"GOOGLE_CLOUD_PROJECT": "env-proj", "VERTEX_LOCATION": "global", "VERTEX_LOCATION_ANTHROPIC": "us-east5"},
            id="anthropic_partner_region_configured",
        ),
        pytest.param(
            {"GOOGLE_CLOUD_PROJECT": "env-proj", "VERTEX_LOCATION_ANTHROPIC": "us-east5"},
            id="anthropic_partner_region_only",
        ),
    ],
)
def test_ambient_gcp_environment_resolves_identically_for_system1_and_miq(
    hermetic_gcp_env: pytest.MonkeyPatch, env: Dict[str, str]
) -> None:
    """Gemini Decision 1 must land in the same project/region as an assessed Vertex Gemini model.

    ``VERTEX_LOCATION_ANTHROPIC`` is the Claude partner-model region; it must never re-route a Gemini
    publisher model such as the System 1 critic.
    """
    for key, value in env.items():
        hermetic_gcp_env.setenv(key, value)
    s1 = get_model_client(SYSTEM1_CRITIC_ALIAS, mode="live", no_cache=True)
    miq = get_model_client(MIQ_ALIAS, mode="live", no_cache=True)
    assert (s1.project_id, s1.location) == (miq.project_id, miq.location), (
        f"System 1 critic resolved to {(s1.project_id, s1.location)} but the assessed Gemini model resolved to "
        f"{(miq.project_id, miq.location)} under env {env}"
    )
    assert s1.resolve_use_vertex() == miq.resolve_use_vertex()


def test_pricing_is_wired_into_client_cost_estimation(hermetic_gcp_env: pytest.MonkeyPatch) -> None:
    client = get_model_client(SYSTEM1_CRITIC_ALIAS, mode="mock", no_cache=True)
    assert client.cost_per_1k_input_usd == pytest.approx(0.0005)
    assert client.cost_per_1k_output_usd == pytest.approx(0.002)
    assert client.estimate_cost(1000, 1000) == pytest.approx(0.0025)
    assert client.estimate_cost(0, 0) == 0.0


def test_generation_defaults_carry_invariance_controls(hermetic_gcp_env: pytest.MonkeyPatch) -> None:
    client = get_model_client(SYSTEM1_CRITIC_ALIAS, mode="mock", no_cache=True)
    assert client.generation_defaults["temperature"] == 0.0
    assert client.generation_defaults["seed"] == 42
    assert client.generation_defaults["max_output_tokens"] == 4096


# ---------------------------------------------------------------------------
# 3. Versioned Vertex publisher model ID overrides
# ---------------------------------------------------------------------------
def test_model_name_defaults_to_alias(hermetic_gcp_env: pytest.MonkeyPatch) -> None:
    assert resolve_system1_model_name() == "gemini-decision-1"
    assert get_model_client(SYSTEM1_CRITIC_ALIAS, mode="mock", no_cache=True).model_name == "gemini-decision-1"


@pytest.mark.parametrize("env_var", ["GEMINI_DECISION_1_MODEL_NAME", "SYSTEM1_CRITIC_MODEL"])
def test_model_name_env_override_keeps_alias_and_provider(hermetic_gcp_env: pytest.MonkeyPatch, env_var: str) -> None:
    hermetic_gcp_env.setenv(env_var, "gemini-decision-1-002")
    client = get_model_client(SYSTEM1_CRITIC_ALIAS, mode="mock", no_cache=True)
    assert isinstance(client, VertexGenAIClient)
    assert client.model_name == "gemini-decision-1-002"
    assert client.alias == SYSTEM1_CRITIC_ALIAS
    assert resolve_system1_model_name() == "gemini-decision-1-002"
    assert system1_critic_descriptor()["model_name"] == "gemini-decision-1-002"
    assert system1_critic_descriptor()["id"] == SYSTEM1_CRITIC_ALIAS


def test_gemini_decision_1_model_name_takes_precedence_over_system1_critic_model(
    hermetic_gcp_env: pytest.MonkeyPatch,
) -> None:
    hermetic_gcp_env.setenv("GEMINI_DECISION_1_MODEL_NAME", "gemini-decision-1-primary")
    hermetic_gcp_env.setenv("SYSTEM1_CRITIC_MODEL", "gemini-decision-1-secondary")
    assert get_model_client(SYSTEM1_CRITIC_ALIAS, mode="mock", no_cache=True).model_name == "gemini-decision-1-primary"
    assert resolve_system1_model_name() == "gemini-decision-1-primary"


def test_model_name_env_override_does_not_leak_into_assessed_models(hermetic_gcp_env: pytest.MonkeyPatch) -> None:
    before = get_model_client(MIQ_ALIAS, mode="mock", no_cache=True).model_name
    hermetic_gcp_env.setenv("GEMINI_DECISION_1_MODEL_NAME", "gemini-decision-1-002")
    assert get_model_client(MIQ_ALIAS, mode="mock", no_cache=True).model_name == before


# ---------------------------------------------------------------------------
# 4. The critic obtains its client through the Model Factory (never ad-hoc HTTP)
# ---------------------------------------------------------------------------
class _FactorySpy:
    def __init__(self) -> None:
        self.calls: List[Dict[str, Any]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append({"args": args, "kwargs": dict(kwargs)})
        return get_model_client(*args, **kwargs)


@pytest.mark.parametrize("mode", ["mock", "live"])
def test_decision1_critic_instantiates_client_via_model_factory(
    hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path, mode: str
) -> None:
    spy = _FactorySpy()
    hermetic_gcp_env.setattr(decision1_mod, "get_model_client", spy)
    critic = Decision1Critic(
        mode=mode,
        project_id="linked-project-123",
        location="europe-west4",
        use_vertex=True,
        auth_mode="vertex_rest",
        no_cache=True,
        cache_dir=tmp_path / "response_cache",
    )
    assert len(spy.calls) == 1
    call = spy.calls[0]
    alias = call["kwargs"].get("alias", call["args"][0] if call["args"] else None)
    assert alias == SYSTEM1_CRITIC_ALIAS
    assert call["kwargs"]["mode"] == mode
    assert call["kwargs"]["project_id"] == "linked-project-123"
    assert call["kwargs"]["location"] == "europe-west4"
    assert call["kwargs"]["use_vertex"] is True
    assert call["kwargs"]["auth_mode"] == "vertex_rest"
    assert isinstance(critic.client, VertexGenAIClient)
    assert (critic.client.project_id, critic.client.location, critic.client.auth_mode) == (
        "linked-project-123",
        "europe-west4",
        "vertex_rest",
    )


def test_orchestrator_forwards_gcp_config_to_the_factory(hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    spy = _FactorySpy()
    hermetic_gcp_env.setattr(decision1_mod, "get_model_client", spy)
    orch = System1Orchestrator(
        mode="mock",
        project_id="orch-project",
        location="us-central1",
        use_vertex=True,
        auth_mode="vertex",
        no_cache=True,
        cache_dir=tmp_path / "response_cache",
    )
    assert spy.calls == [], "client must be created lazily, on first use"
    client = orch.client
    assert len(spy.calls) == 1
    kwargs = spy.calls[0]["kwargs"]
    assert kwargs.get("alias", spy.calls[0]["args"][0] if spy.calls[0]["args"] else None) == SYSTEM1_CRITIC_ALIAS
    assert (kwargs["project_id"], kwargs["location"], kwargs["use_vertex"], kwargs["auth_mode"]) == (
        "orch-project",
        "us-central1",
        True,
        "vertex",
    )
    assert isinstance(client, VertexGenAIClient)
    assert orch.client is client, "the orchestrator must reuse one client instance"
    assert len(spy.calls) == 1


def test_injected_model_client_skips_the_factory(hermetic_gcp_env: pytest.MonkeyPatch) -> None:
    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("factory must not be called when a model_client is injected")

    injected = get_model_client(SYSTEM1_CRITIC_ALIAS, mode="mock", no_cache=True)
    hermetic_gcp_env.setattr(decision1_mod, "get_model_client", _boom)
    critic = Decision1Critic(mode="mock", model_client=injected, no_cache=True)
    assert critic.client is injected


def test_system1_project_and_location_env_overrides(hermetic_gcp_env: pytest.MonkeyPatch) -> None:
    hermetic_gcp_env.setenv("SYSTEM1_PROJECT_ID", "system1-dedicated-project")
    hermetic_gcp_env.setenv("SYSTEM1_LOCATION", "us-central1")
    critic = Decision1Critic(mode="mock", no_cache=True)
    assert critic.client.project_id == "system1-dedicated-project"
    assert critic.client.location == "us-central1"


def test_decision1_module_contains_no_adhoc_transport_imports() -> None:
    """The critic module must reach Vertex only through the Model Factory."""
    tree = ast.parse(Path(decision1_mod.__file__).read_text(encoding="utf-8"))
    imported: List[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.append(node.module)
    forbidden_roots = {"urllib", "http", "requests", "httpx", "aiohttp", "socket", "subprocess", "google", "vertexai"}
    offenders = sorted(m for m in imported if m.split(".")[0] in forbidden_roots)
    assert offenders == [], f"decision1.py must not import transport libraries directly: {offenders}"
    assert "devbench.models.factory" in imported


# ---------------------------------------------------------------------------
# 5. Mocked Vertex transports carry model id, project, location and invariance controls
# ---------------------------------------------------------------------------
class _FakeUsage:
    prompt_token_count = 321
    candidates_token_count = 45


class _FakeSdkResponse:
    def __init__(self, text: str) -> None:
        self.text = text
        self.usage_metadata = _FakeUsage()


class _FakeVertexSdk:
    """Stand-in for the google-genai SDK client injected into VertexGenAIClient (no network)."""

    def __init__(self, text: str = VALID_VERDICT_JSON) -> None:
        self.text = text
        self.calls: List[Dict[str, Any]] = []

    def generate_content(self, **kwargs: Any) -> _FakeSdkResponse:
        self.calls.append(kwargs)
        return _FakeSdkResponse(self.text)


def _live_critic_with_fake_sdk(sdk: _FakeVertexSdk, tmp_path: Path) -> Decision1Critic:
    client = get_model_client(
        SYSTEM1_CRITIC_ALIAS,
        mode="live",
        project_id="linked-project-123",
        location="europe-west4",
        use_vertex=True,
        no_cache=True,
        sdk_client=sdk,
    )
    return Decision1Critic(
        mode="live",
        model_client=client,
        no_cache=True,
        critic_cache=CriticCache(base_dir=tmp_path / "critic_cache", no_cache=True),
    )


def test_live_sdk_transport_receives_model_id_and_invariance_controls(
    hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sdk = _FakeVertexSdk()
    critic = _live_critic_with_fake_sdk(sdk, tmp_path)
    ev = critic.evaluate(scenario_id="oauth_api_enablement", candidate_output="{}", assertions=PASSING_ASSERTIONS)

    assert len(sdk.calls) == 1
    call = sdk.calls[0]
    assert call["model"] == "gemini-decision-1"
    assert call["contents"] == critic.last_prompt
    assert SYSTEM1_CONTRACT_MARKER in call["system_instruction"]
    gen_cfg = call["generation_config"]
    assert gen_cfg["temperature"] == INVARIANCE_TEMPERATURE == 0.0
    assert gen_cfg["seed"] == INVARIANCE_SEED == 42
    assert gen_cfg["response_mime_type"] == "application/json"

    assert ev.grading_source == "gemini-decision-1"
    assert ev.rubric_score == 4
    assert ev.telemetry.input_tokens == 321
    assert ev.telemetry.output_tokens == 45
    assert ev.telemetry.total_tokens == 366
    assert ev.telemetry.execution_mode == "live"
    assert ev.telemetry.project_id == "linked-project-123"
    assert ev.telemetry.location == "europe-west4"
    assert ev.telemetry.estimated_cost_usd == pytest.approx(round(321 / 1000 * 0.0005 + 45 / 1000 * 0.002, 6))


def test_live_rest_transport_receives_project_location_and_invariance_controls(
    hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import devbench.models.vertex_rest as vertex_rest_mod

    captured: List[Dict[str, Any]] = []

    def _fake_rest(**kwargs: Any) -> ModelResponse:
        captured.append(kwargs)
        return ModelResponse(text=VALID_VERDICT_JSON, raw_response={"sdk": "fake_rest"}, input_tokens=200, output_tokens=30, latency_ms=7.5)

    hermetic_gcp_env.setattr(vertex_rest_mod, "execute_vertex_rest_prompt", _fake_rest)
    critic = Decision1Critic(
        mode="live",
        project_id="linked-project-123",
        location="europe-west4",
        use_vertex=True,
        auth_mode="vertex_rest",
        no_cache=True,
        cache_dir=tmp_path / "response_cache",
        critic_cache=CriticCache(base_dir=tmp_path / "critic_cache", no_cache=True),
    )
    ev = critic.evaluate(scenario_id="model_training", candidate_output="class Pipeline:\n    pass\n", assertions=PASSING_ASSERTIONS)

    assert len(captured) == 1
    call = captured[0]
    assert call["model_name"] == "gemini-decision-1"
    assert call["project_id"] == "linked-project-123"
    assert call["location"] == "europe-west4"
    assert call["publisher"] == "google"
    assert call["prompt"] == critic.last_prompt
    assert SYSTEM1_CONTRACT_MARKER in call["system_instruction"]
    assert call["params"]["temperature"] == 0.0
    assert call["params"]["seed"] == 42
    assert call["params"]["response_mime_type"] == "application/json"
    assert ev.grading_source == "gemini-decision-1"
    assert (ev.telemetry.input_tokens, ev.telemetry.output_tokens, ev.telemetry.latency_ms) == (200, 30, 7.5)


def test_curl_preview_targets_same_vertex_endpoint_shape_as_miq(hermetic_gcp_env: pytest.MonkeyPatch) -> None:
    kwargs: Dict[str, Any] = dict(mode="live", project_id="linked-project-123", location="europe-west4", use_vertex=True, no_cache=True)
    s1 = get_model_client(SYSTEM1_CRITIC_ALIAS, **kwargs)
    miq = get_model_client(MIQ_ALIAS, **kwargs)

    s1_curl = s1.as_curl_command(
        "PROMPT", system_instruction="SYS", temperature=0.0, seed=42, response_mime_type="application/json"
    )
    miq_curl = miq.as_curl_command("PROMPT", system_instruction="SYS")

    expected_url = (
        "https://europe-west4-aiplatform.googleapis.com/v1/projects/linked-project-123/locations/europe-west4/"
        "publishers/google/models/gemini-decision-1:generateContent"
    )
    assert expected_url in s1_curl
    assert expected_url.replace("gemini-decision-1", miq.model_name) in miq_curl

    body = json.loads(s1_curl.split("-d '", 1)[1].rsplit("'", 1)[0])
    assert body["generationConfig"]["temperature"] == 0.0
    assert body["generationConfig"]["seed"] == 42
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert body["systemInstruction"]["parts"][0]["text"] == "SYS"


def test_mock_mode_never_touches_live_transport(hermetic_gcp_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """mode="mock" must be fully hermetic: the live invocation path is never entered."""

    def _boom(self: Any, *args: Any, **kwargs: Any) -> Any:
        raise AssertionError("live Vertex transport invoked in mock mode")

    hermetic_gcp_env.setattr(VertexGenAIClient, "_invoke_live", _boom)
    orch = System1Orchestrator(
        mode="mock",
        project_id="linked-project-123",
        location="europe-west4",
        use_vertex=True,
        auth_mode="vertex_rest",
        critic_cache=CriticCache(base_dir=tmp_path / "critic_cache"),
        cache_dir=tmp_path / "response_cache",
    )
    ev = orch.evaluate_scenario(scenario_id="oauth_api_enablement", candidate_output="{}", assertions=PASSING_ASSERTIONS)
    assert isinstance(orch.client, VertexGenAIClient)
    assert orch.client.mode == "mock"
    assert ev.grading_source == "gemini-decision-1"
    assert ev.telemetry.execution_mode == "mock"
    assert ev.telemetry.project_id == "linked-project-123"
    assert ev.telemetry.location == "europe-west4"
