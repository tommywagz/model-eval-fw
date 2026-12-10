"""Thinking-model output: tokens billed, output caps, and truncated answers flagged."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

import pytest
import yaml

import devbench.models.vertex_rest as vertex_rest
import devbench.scenarios.runner as runner
from devbench.models.base import ModelResponse

REPO_ROOT = Path(__file__).resolve().parents[1]
GEMINI_THINKING_MODELS = [
    "gemini-3.5-flash",
    "gemini-3.8-flash",
    "gemini-4-argon",
    "gemini-3.5-pro",
    "gemini-3.1-pro",
    "gemini-3-flash",
]


def test_rest_output_tokens_include_thinking_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    body = {
        "candidates": [
            {"content": {"parts": [{"text": "```python\ndef mount("}]}, "finishReason": "MAX_TOKENS"}
        ],
        "usageMetadata": {
            "promptTokenCount": 1778,
            "candidatesTokenCount": 1179,
            "thoughtsTokenCount": 7009,
        },
    }
    monkeypatch.setattr(vertex_rest, "_urlopen_with_retry", lambda req, timeout: body)
    resp = vertex_rest.execute_vertex_rest_prompt(
        model_name="gemini-3.5-flash",
        prompt="task",
        project_id="test-project",
        location="global",
        access_token="test-token",
    )
    assert resp.input_tokens == 1778
    assert resp.output_tokens == 1179 + 7009
    assert resp.finish_reason == "MAX_TOKENS"


@pytest.mark.parametrize("alias", GEMINI_THINKING_MODELS)
def test_gemini_thinking_models_leave_room_for_the_answer(alias: str) -> None:
    config = yaml.safe_load((REPO_ROOT / "configs" / "models.yaml").read_text(encoding="utf-8"))
    models = config.get("models", config)
    assert models[alias]["generation_defaults"]["max_output_tokens"] >= 32768


class _FixedClient:
    def __init__(self, finish_reason: str) -> None:
        self.finish_reason = finish_reason

    def generate(self, prompt: str, system_instruction: Any = None) -> ModelResponse:
        return ModelResponse(
            text="def handler(payload):\n    return payload\n",
            raw_response={},
            input_tokens=10,
            output_tokens=20,
            latency_ms=1.0,
            finish_reason=self.finish_reason,
        )

    def estimate_cost(self, input_tokens: int, output_tokens: int) -> float:
        return 0.0


@pytest.mark.parametrize(
    ("finish_reason", "truncated"),
    [("MAX_TOKENS", True), ("max_tokens", True), ("length", True), ("STOP", False), ("end_turn", False)],
)
def test_truncated_answers_are_flagged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, finish_reason: str, truncated: bool
) -> None:
    monkeypatch.setattr(runner, "get_model_client", lambda **kwargs: _FixedClient(finish_reason))
    res = runner.execute_scenario_run(
        scenario_id="backend_rewrite",
        mode="mock",
        no_critics=True,
        cache_dir=tmp_path / "cache",
        critic_cache_dir=tmp_path / "critic_cache",
        telemetry_dir=tmp_path / "telemetry",
        reports_dir=tmp_path / "reports",
        assess_provider_tokens=False,
    )
    assert res["grading"]["candidate_finish_reason"] == finish_reason
    assert res["grading"]["candidate_truncated"] is truncated


def test_live_requests_wait_long_enough_for_thinking_models(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(vertex_rest.REQUEST_TIMEOUT_ENV, raising=False)
    assert vertex_rest.resolve_request_timeout() >= 300
    seen = {}

    def fake_urlopen(req: Any, timeout: float) -> Dict[str, Any]:
        seen["timeout"] = timeout
        return {"candidates": [{"content": {"parts": [{"text": "ok"}]}, "finishReason": "STOP"}], "usageMetadata": {}}

    monkeypatch.setattr(vertex_rest, "_urlopen_with_retry", fake_urlopen)
    vertex_rest.execute_vertex_rest_prompt(
        model_name="gemini-3.5-flash", prompt="task", project_id="p", location="global", access_token="t"
    )
    assert seen["timeout"] == vertex_rest.DEFAULT_REQUEST_TIMEOUT_SECONDS


def test_request_timeout_can_be_overridden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(vertex_rest.REQUEST_TIMEOUT_ENV, "900")
    assert vertex_rest.resolve_request_timeout() == 900.0
    assert vertex_rest.resolve_request_timeout(30) == 30.0
    monkeypatch.setenv(vertex_rest.REQUEST_TIMEOUT_ENV, "not-a-number")
    assert vertex_rest.resolve_request_timeout() == vertex_rest.DEFAULT_REQUEST_TIMEOUT_SECONDS
