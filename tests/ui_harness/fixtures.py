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

"""Canned ``/api/*`` fixtures for hermetic DOM-harness runs (no server, no network).

The payload shapes mirror the System 1 API contract
(``jobs/handoff/system1_to_frontend/handoff.json`` -> ``api_contract``) and the
responses of the real local server, trimmed to a small deterministic catalogue.
Project / location are deliberately *not* the application defaults so tests can
prove the UI renders what the API reports.

Test-support code only; NOT part of the application.
"""

from __future__ import annotations

import copy
from typing import Any, Dict, List

FIXTURE_PROJECT = "fixture-project-4711"
FIXTURE_LOCATION = "europe-west4"

SYSTEM1_CRITIC: Dict[str, Any] = {
    "id": "gemini-decision-1",
    "alias": "gemini-decision-1",
    "model_name": "gemini-decision-1",
    "name": "Gemini Decision 1",
    "display_name": "Gemini Decision 1 (Vertex AI)",
    "short_name": "Gemini Decision 1",
    "provider": "vertex_genai",
    "provider_label": "Google Cloud Vertex AI",
    "brand": "gemini",
    "role": "System 1 Baseline Critic",
    "system": "system1",
    "badge": "System 1 Baseline Critic",
    "is_default": True,
    "prompt_version": "decision1-v1",
    "invariance_controls": {"temperature": 0.0, "seed": 42},
    "pricing": {"cost_per_1k_input_usd": 0.0005, "cost_per_1k_output_usd": 0.002},
    "project_id": FIXTURE_PROJECT,
    "location": FIXTURE_LOCATION,
    "connection": "Vertex AI via devbench Model Factory (same path as MIQs)",
    "always_on": True,
}

CRITIC_OPTIONS: List[Dict[str, Any]] = [
    {
        "id": "auto",
        "name": "Auto Cross-Evaluator",
        "system": "system2",
        "description": "System 2 panel served by a frontier model different from the MIQ.",
        "is_default": True,
    },
    {"id": "gemini-3.8-flash", "name": "Gemini 3.8 Flash", "system": "system2", "is_default": False},
    {"id": "claude-sonnet-4-6", "name": "Claude Sonnet 4.6", "system": "system2", "is_default": False},
    {
        "id": "none",
        "name": "No System 2 Panel (Gemini Decision 1 Only)",
        "system": "system2",
        "description": "Skips the System 2 Actor-Critic panel; Gemini Decision 1 (System 1) still grades.",
        "is_default": False,
    },
]


def _model(model_id: str, name: str, brand: str, provider: str, *, default: bool, enabled: bool = True) -> Dict[str, Any]:
    return {
        "id": model_id,
        "name": name,
        "brand": brand,
        "provider": provider,
        "badge": "Frontier MIQ",
        "tags": ["Fixture", "Deterministic"],
        "description": f"Canned fixture model {name}.",
        "cost_per_1k_input_usd": 0.00015,
        "cost_per_1k_output_usd": 0.0006,
        "location": FIXTURE_LOCATION,
        "is_default": default,
        "enabled": enabled,
        "selected": False,
        "source": "offline_catalog",
        "enablement": "catalog",
        "project_id": FIXTURE_PROJECT,
    }


MODELS: List[Dict[str, Any]] = [
    _model("gemini-4-argon", "Gemini 4 Argon", "gemini", "Google DeepMind (Agent Platform Model Garden)", default=True),
    _model("gemini-3.8-flash", "Gemini 3.8 Flash", "gemini", "Google DeepMind (Agent Platform Model Garden)", default=True),
    _model("gemini-3.5-flash", "Gemini 3.5 Flash", "gemini", "Google DeepMind (Agent Platform Model Garden)", default=False),
    _model("claude-sonnet-5.5", "Claude Sonnet 5.5", "anthropic", "Anthropic (Agent Platform Partner Model)", default=True),
    _model("mistral-large-3", "Mistral Large 3", "mistral", "Mistral AI (Agent Platform Partner Model)", default=False),
    _model("deepseek-r2", "DeepSeek R2", "deepseek", "DeepSeek (Agent Platform Partner Model)", default=False, enabled=False),
]


def _harness(hid: str, name: str, brand: str, *, default: bool, installed: bool = True) -> Dict[str, Any]:
    return {
        "id": hid,
        "name": name,
        "brand": brand,
        "provider": f"{name} CLI",
        "badge": "Default Harness" if hid == "agy" else "Harbor Harness",
        "cli_binary": hid,
        "cli_binaries": [hid],
        "harbor_agent_name": f"{hid}-cli",
        "headless_command": ["{binary}", "-p"],
        "supported_brands": [],
        "description": f"Canned fixture harness {name}.",
        "tags": ["Fixture"],
        "supports_internal_google_permissions": True,
        "is_default": default,
        "selected": hid == "agy",
        "installed": installed,
        "binary_path": f"/usr/local/bin/{hid}" if installed else None,
        "install_status": f"Installed: /usr/local/bin/{hid}" if installed else f"'{hid}' not found on PATH",
        "runs_headless": True,
    }


HARNESSES: List[Dict[str, Any]] = [
    _harness("agy", "Antigravity (AGY)", "google", default=True),
    _harness("jetski", "Jetski", "jetski", default=True),
    _harness("claude-code", "Claude Code", "anthropic", default=True),
    _harness("opencode", "OpenCode", "opencode", default=False, installed=False),
]

SKILLS: List[Dict[str, Any]] = [
    {
        "id": "fixture-skill-alpha",
        "name": "fixture-skill-alpha",
        "description": "Canned starter skill alpha.",
        "content": "---\nname: fixture-skill-alpha\n---\nAlpha instructions.",
        "source": "builtin_template",
        "companion_files": [],
    },
    {
        "id": "fixture-skill-beta",
        "name": "fixture-skill-beta",
        "description": "Canned workspace skill beta.",
        "content": "---\nname: fixture-skill-beta\n---\nBeta instructions.",
        "source": "workspace",
        "companion_files": ["scripts/run.py"],
    },
]


def _scenario(scenario_id: str, difficulty: str) -> Dict[str, Any]:
    return {
        "scenario_id": scenario_id,
        "scenario_name": scenario_id,
        "pillar": "Google Cloud Platform (GCP) Operations",
        "suite_slug": "cloud_tool_writing",
        "suite_name": "Cloud Tool Writing Proficiency",
        "difficulty": difficulty,
        "prompt": f"Scenario: {scenario_id}\nCanned fixture scenario.",
        "primary_metrics": ["average_pass_rate"],
        "is_custom": False,
    }


SCENARIOS: List[Dict[str, Any]] = [
    _scenario("oauth_api_enablement", "Easy"),
    _scenario("storage_operations", "Easy"),
    _scenario("easy_deployment", "Medium"),
    _scenario("model_training", "Hard"),
]


def default_fixtures() -> Dict[str, Any]:
    """Fresh copy of the canned fixture table (``"<METHOD> <path>"`` or ``"<path>"`` keys)."""
    link_status = {
        "verified": False,
        "source": "offline_catalog",
        "message": "Offline demo catalog — link a GCP project to discover the models enabled in it.",
        "errors": [],
    }
    critic_cfg = {
        "system1_critic": SYSTEM1_CRITIC,
        "default_system1_critic_model": "gemini-decision-1",
        "critic_options": CRITIC_OPTIONS,
        "critic_models": ["gemini-decision-1", "gemini-3.8-flash", "claude-sonnet-4-6"],
    }
    enabled = [m for m in MODELS if m["enabled"]]
    fixtures: Dict[str, Any] = {
        "GET /api/health": {"json": {"status": "ok"}},
        "GET /api/config": {
            "json": {
                "app": {
                    "title": "devbench Evaluation Studio",
                    "version": "2.1.0",
                    "powered_by": [
                        {"name": "Harbor", "role": "Hermetic Container & Agent Execution Harness"},
                        {"name": "Gemini Decision 1", "role": "System 1 Baseline Critic (Vertex AI)"},
                    ],
                },
                "gcp_project": {"project_id": FIXTURE_PROJECT, "location": FIXTURE_LOCATION, "linked": True},
                "model_garden": MODELS,
                "gcp_runtime": {"project_id": FIXTURE_PROJECT, "location": FIXTURE_LOCATION, "link_status": link_status},
                **critic_cfg,
            }
        },
        "GET /api/critics": {"json": critic_cfg},
        "GET /api/models": {
            "json": {
                "project_id": FIXTURE_PROJECT,
                "location": FIXTURE_LOCATION,
                "linked": True,
                "link_status": link_status,
                "models": MODELS,
                "default_models": [m for m in enabled if m["is_default"]],
                "enabled_models": enabled,
                "dropdown_models": [m for m in enabled if not m["is_default"]],
                "system1_critic": SYSTEM1_CRITIC,
            }
        },
        "GET /api/harnesses": {
            "json": {
                "harnesses": HARNESSES,
                "default_harness": "agy",
                "supported_harnesses": [h["id"] for h in HARNESSES],
                "installed_harnesses": [h["id"] for h in HARNESSES if h["installed"]],
                "internal_google_default_permissions": {
                    "enabled": True,
                    "project_id": FIXTURE_PROJECT,
                    "location": FIXTURE_LOCATION,
                    "service_account": f"devbench-sa@{FIXTURE_PROJECT}.iam.gserviceaccount.com",
                },
            }
        },
        "GET /api/skills": {"json": {"skills": SKILLS, "counts": {"total": len(SKILLS), "custom": 0}}},
        "GET /api/scenarios": {"json": {"scenarios": SCENARIOS}},
        "GET /api/telemetry/tokens": {"json": {"total_cost_usd": 0.0, "total_tokens": 0}},
        "GET /api/auth/status": {
            "json": {
                "mode": "gcp",
                "gcp_project": FIXTURE_PROJECT,
                "gcp_location": FIXTURE_LOCATION,
                "keys_configured": {"gemini": False, "anthropic": False, "openai": False},
                "adc_authenticated": True,
            }
        },
        "POST /api/auth/mode": {"json": {"success": True, "mode": "gcp"}},
    }
    return copy.deepcopy(fixtures)


# ---------------------------------------------------------------------------
# Canned evaluation run (POST /api/eval/run + GET /api/runs/<id>)
# ---------------------------------------------------------------------------

FIXTURE_RUN_ID = "fixture-run-20260101-000000-abcdef01"
FALLBACK_REMEDIATION = "Enable the gemini-decision-1 publisher model in Vertex AI Model Garden for this project."
FALLBACK_MODEL_GARDEN_URL = "https://console.cloud.google.com/vertex-ai/model-garden?project=" + FIXTURE_PROJECT


def _system1_evaluation(scenario_id: str, *, score: int, rating: str, tokens: int, cost: float, fallback: bool) -> Dict[str, Any]:
    evaluation: Dict[str, Any] = {
        "scenario_id": scenario_id,
        "critic_model": "gemini-decision-1",
        "critic_display_name": "Gemini Decision 1 (Vertex AI)",
        "critic_provider": "vertex_genai",
        "system": "system1",
        "rubric_score": score,
        "rubric_rating": rating,
        "normalized_score": score * 20.0,
        "difficulty": "Easy",
        "difficulty_weight": 0.2,
        "weighted_score": round(score / 5.0, 2),
        "passed": score >= 3,
        "reasoning": f"Canned System 1 reasoning for {scenario_id}.",
        "checks_evaluated": [
            {"name": f"{scenario_id}_health_check", "passed": True, "detail": "Service healthy"},
            {"name": f"{scenario_id}_iam_check", "passed": not fallback, "detail": "Least-privilege IAM verified"},
        ],
        "detected_anomalies": ["fixture_anomaly_latency_spike"] if fallback else [],
        "eval_methods": ["Gemini Decision 1 (System 1)"],
        "evaluation_focus": ["state_blackbox"],
        "target_metrics": {},
        "telemetry": {
            "input_tokens": tokens - 100 if tokens else 0,
            "output_tokens": 100 if tokens else 0,
            "total_tokens": tokens,
            "estimated_cost_usd": cost,
            "latency_ms": 12.6,
            "cached": False,
            "model_alias": "gemini-decision-1",
            "model_name": "gemini-decision-1",
            "provider": "vertex_genai",
            "execution_mode": "mock",
            "project_id": FIXTURE_PROJECT,
            "location": FIXTURE_LOCATION,
            "prompt_version": "decision1-v1",
        },
        "invariance_controls": {"temperature": 0.0, "seed": 42},
        "grading_source": "deterministic_fallback" if fallback else "gemini-decision-1",
        "prompt_version": "decision1-v1",
        "details": f"System 1 graded '{scenario_id}'.",
    }
    if fallback:
        evaluation["error"] = {
            "error_type": "MODEL_ACCESS_DENIED",
            "message": "Vertex AI denied access to gemini-decision-1.",
            "remediation": FALLBACK_REMEDIATION,
            "model_garden_url": FALLBACK_MODEL_GARDEN_URL,
        }
    return evaluation


def _test_result(scenario_id: str, evaluation: Dict[str, Any], *, status: str, input_tokens: int, output_tokens: int,
                 critic_tokens: int, wall: float) -> Dict[str, Any]:
    s1_tokens = evaluation["telemetry"]["total_tokens"]
    s1_cost = evaluation["telemetry"]["estimated_cost_usd"]
    candidate_cost = 0.000034
    critic_cost = 0.003726
    return {
        "scenario_id": scenario_id,
        "scenario_name": scenario_id,
        "suite_slug": "cloud_tool_writing",
        "difficulty": "Easy",
        "is_custom": False,
        "agent_harness": "agy",
        "wall_seconds": wall,
        "status": status,
        "passed": status == "PASSED",
        "error": None,
        "rubric_score": float(evaluation["rubric_score"]),
        "composite_score": 100.0 if status == "PASSED" else 40.0,
        "composite_normalized_score": 100.0 if status == "PASSED" else 40.0,
        "duration_seconds": 0.042,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "critic_tokens": critic_tokens,
        "total_tokens": input_tokens + output_tokens + critic_tokens + s1_tokens,
        "candidate_cost_usd": candidate_cost,
        "critic_cost_usd": critic_cost,
        "estimated_cost_usd": round(candidate_cost + critic_cost + s1_cost, 6),
        "token_source": "simulated (mock)",
        "harbor_tasks_passed": 12,
        "harbor_tasks_total": 12,
        "attached_skills": [],
        "system1_critic_model": "gemini-decision-1",
        "system1_rubric_score": evaluation["rubric_score"],
        "system1_rubric_rating": evaluation["rubric_rating"],
        "system1_normalized_score": evaluation["normalized_score"],
        "system1_weighted_score": evaluation["weighted_score"],
        "system1_passed": evaluation["passed"],
        "system1_grading_source": evaluation["grading_source"],
        "system1_tokens": s1_tokens,
        "system1_cost_usd": s1_cost,
        "system1_latency_ms": 12.6,
        "system1_evaluation": evaluation,
    }


def canned_run(model_alias: str = "gemini-3.8-flash", fallback: bool = True) -> Dict[str, Any]:
    """A COMPLETED two-test run shaped like ``GET /api/runs/<id>``.

    With ``fallback=True`` the 2nd test was graded by the System 1 deterministic fallback
    (``grading_source == "deterministic_fallback"`` plus an ``error`` carrying remediation).
    """
    ev_ok = _system1_evaluation("storage_operations", score=5, rating="Exceptional / Optimal", tokens=583, cost=0.000418, fallback=False)
    ev_fb = _system1_evaluation("easy_deployment", score=2, rating="Poor / Flawed", tokens=1204, cost=0.000861, fallback=fallback)
    rows = [
        _test_result("storage_operations", ev_ok, status="PASSED", input_tokens=28, output_tokens=49, critic_tokens=702, wall=1.25),
        _test_result("easy_deployment", ev_fb, status="FAILED", input_tokens=31, output_tokens=57, critic_tokens=699, wall=2.5),
    ]
    total_s1_tokens = sum(r["system1_tokens"] for r in rows)
    total_s1_cost = round(sum(r["system1_cost_usd"] for r in rows), 6)
    summary = {
        "critic_model": "gemini-decision-1",
        "critic_display_name": "Gemini Decision 1 (Vertex AI)",
        "project_id": FIXTURE_PROJECT,
        "location": FIXTURE_LOCATION,
        "evaluated_tests": 2,
        "average_rubric_score": 3.5,
        "average_normalized_score": 70.0,
        "passed_tests": 1,
        "fallback_tests": 1 if fallback else 0,
        "total_tokens": total_s1_tokens,
        "estimated_cost_usd": total_s1_cost,
        "scenarios": [ev_ok, ev_fb],
    }
    return {
        "run_id": FIXTURE_RUN_ID,
        "scenario_id": "storage_operations",
        "scenario_ids": ["storage_operations", "easy_deployment"],
        "suite_name": "Fixture Suite",
        "suite_slug": "cloud_tool_writing",
        "model_alias": model_alias,
        "gcp_project_id": FIXTURE_PROJECT,
        "gcp_location": FIXTURE_LOCATION,
        "execution_mode": "mock",
        "harbor": {"enabled": True, "environment_type": "podman", "tasks_total": 24, "tasks_passed": 24},
        "environment_type": "podman",
        "harness": "agy",
        "agent_harness": "agy",
        "critic_model": "gemini-3.8-flash",
        "critic_location": "us-central1",
        "no_critics": False,
        "system1_critic_model": "gemini-decision-1",
        "system1_critic": SYSTEM1_CRITIC,
        "system1_project_id": FIXTURE_PROJECT,
        "system1_location": FIXTURE_LOCATION,
        "attached_skills": [],
        "compare_skills": False,
        "skill_comparison": None,
        "warnings": [],
        "status": "COMPLETED",
        "completed_tests": 2,
        "total_tests": 2,
        "test_results": rows,
        "passed": False,
        "exit_code": 1,
        "report": {
            "total_tests": 2,
            "passed_tests": 1,
            "failed_tests": 1,
            "errored_tests": 0,
            "model_alias": model_alias,
            "model_name": "Gemini 3.8 Flash",
            "harness": "agy",
            "harness_name": "Antigravity (AGY)",
            "gcp_project_id": FIXTURE_PROJECT,
            "gcp_location": FIXTURE_LOCATION,
            "execution_mode": "mock",
            "harbor": True,
            "environment_type": "podman",
            "critic_model": "gemini-3.8-flash",
            "system2_critic_model": "gemini-3.8-flash",
            "system1_critic_model": "gemini-decision-1",
            "system1_critic_display_name": "Gemini Decision 1 (Vertex AI)",
            "system1_project_id": FIXTURE_PROJECT,
            "system1_location": FIXTURE_LOCATION,
            "avg_system1_rubric_score": 3.5,
            "total_system1_tokens": total_s1_tokens,
            "total_system1_cost_usd": total_s1_cost,
            "system1_fallback_tests": 1 if fallback else 0,
            "attached_skills": [],
            "compare_skills": False,
            "warnings": [],
        },
        "duration_seconds": 0.074,
        "wall_seconds": 3.75,
        "input_tokens": 59,
        "output_tokens": 106,
        "total_tokens": sum(r["total_tokens"] for r in rows),
        "estimated_cost_usd": round(sum(r["estimated_cost_usd"] for r in rows), 6),
        "candidate_output": "# canned candidate output\nprint('hello devbench')\n",
        "timing": {
            "duration_ms": 74.39,
            "duration_seconds": 0.074,
            "wall_seconds": 3.75,
            "phase_timings_ms": {
                "candidate_generation": 40.0,
                "sandbox_execution": 20.0,
                "actor_critic_evaluation": 100.0,
                "system1_evaluation": 40.0,
            },
        },
        "token_usage": {
            "input_tokens": 59,
            "output_tokens": 106,
            "candidate_input_tokens": 59,
            "candidate_output_tokens": 106,
            "candidate_cost_usd": 0.000068,
            "critic_cost_usd": 0.007452,
            "actor_critic_scores": {"total_tokens": 1401},
            "system1": {"critic_model": "gemini-decision-1", "total_tokens": total_s1_tokens},
        },
        "system1_evaluation": summary,
        "system1_summary": summary,
        "actor_critic_scores": {"composite_normalized_score": 70.0, "evaluations": {}},
    }


def run_fixtures(model_alias: str = "gemini-3.8-flash", fallback: bool = True) -> Dict[str, Any]:
    """``default_fixtures()`` plus a canned evaluation run reachable through the real Run button."""
    fixtures = default_fixtures()
    run = canned_run(model_alias, fallback=fallback)
    fixtures["POST /api/eval/run"] = {
        "json": {
            "run_id": FIXTURE_RUN_ID,
            "scenario_id": run["scenario_id"],
            "scenario_ids": run["scenario_ids"],
            "model_alias": model_alias,
            "harness": "agy",
            "agent_harness": "agy",
            "harbor": True,
            "environment_type": "podman",
            "attached_skills": [],
            "compare_skills": False,
            "gcp_project_id": FIXTURE_PROJECT,
            "gcp_location": FIXTURE_LOCATION,
            "warnings": [],
            "status": "RUNNING",
            "message": "Evaluation started in background",
        }
    }
    fixtures[f"GET /api/runs/{FIXTURE_RUN_ID}"] = {"json": run}
    return fixtures
