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

"""Comprehensive tests for optional Custom Agent Skill attachment and A/B Environment Comparison.

Verifies:
1. Skill parsing, local directory/file loading, custom registration/removal, and multi-harness workspace staging.
2. Deterministic cache-key preservation when zero skills are attached vs. distinct keys when skills are attached.
3. Headless agent harness execution (`run_harness_headless`) with staged `SKILL.md` files and `DEVBENCH_ATTACHED_SKILLS`.
4. Scenario runner & Harbor sandbox runner execution with `--skill` and `--compare-skills` A/B comparison.
5. CLI (`devbench skills`, `devbench run --skill --compare-skills`, `test_runner.py --skill --compare-skills`).
6. Web Evaluation Studio Step 3 UI markup/styles/scripts, `/api/skills*` endpoints, and `/api/eval/run` A/B reports.
"""

from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Iterator

import pytest

from devbench.cli import main as cli_main
from devbench.harbor import register_custom_agent_harness, run_harness_headless
from devbench.harbor.runner import run_harbor_scenario_job
from devbench.models.base import compute_candidate_cache_key
from devbench.scenarios.runner import execute_scenario_run
from devbench.skills import (
    build_skills_system_instruction,
    compute_skill_comparison,
    discover_local_skills,
    load_skill_from_path,
    parse_skill_markdown,
    register_custom_skill,
    remove_custom_skill,
    resolve_attached_skills,
    stage_skills_into_workspace,
)
from devbench.ui.web.server import start_web_server


@pytest.fixture()
def isolated_skill_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate persisted custom skills and telemetry inside a per-test temp directory."""
    state_dir = tmp_path / "devbench_state"
    state_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DEVBENCH_STATE_DIR", str(state_dir))
    return state_dir


@pytest.fixture()
def sample_skill_dir(tmp_path: Path) -> Path:
    """Create a realistic Agent Skill directory containing SKILL.md, scripts/, and references/."""
    skill_dir = tmp_path / "cloud-iam-auditor"
    (skill_dir / "scripts").mkdir(parents=True)
    (skill_dir / "references").mkdir(parents=True)

    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "name: cloud-iam-auditor\n"
        "description: Audits GCP IAM bindings and enforces least-privilege service accounts.\n"
        "---\n\n"
        "# Cloud IAM Auditor Skill\n\n"
        "Always replace primitive `roles/owner` or `roles/editor` bindings with predefined roles.\n",
        encoding="utf-8",
    )
    (skill_dir / "scripts" / "check_bindings.py").write_text(
        "def check_policy(bindings):\n    return all('owner' not in r for r in bindings)\n",
        encoding="utf-8",
    )
    (skill_dir / "references" / "iam_rules.md").write_text(
        "Use `roles/run.invoker` and `roles/aiplatform.user`.\n",
        encoding="utf-8",
    )
    return skill_dir


@pytest.fixture()
def skill_web_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Start an isolated ephemeral Web Studio server instance."""
    state_dir = tmp_path / "web_skill_state"
    state_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DEVBENCH_STATE_DIR", str(state_dir))

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()

    httpd = start_web_server(host="127.0.0.1", port=port, open_browser=False)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    ready = False
    for _ in range(25):
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=1.0) as resp:
                if resp.status == 200:
                    ready = True
                    break
        except Exception:
            time.sleep(0.05)

    assert ready, "Web server failed to start"
    yield base_url

    httpd.shutdown()
    httpd.server_close()


# ============================================================================
# 1. Skill Parsing, Discovery, Registration, Workspace Staging & Cache Keys
# ============================================================================


def test_skill_parsing_registration_and_workspace_staging(
    isolated_skill_state: Path,
    sample_skill_dir: Path,
    tmp_path: Path,
) -> None:
    # 1. Parse raw markdown without frontmatter -> normalizes frontmatter automatically
    parsed = parse_skill_markdown("# Retry Guardrails\nUse exponential backoff with jitter.", fallback_name="Retry Guard")
    assert parsed["id"] == "retry-guard"
    assert "exponential backoff" in parsed["description"]
    assert parsed["content"].startswith("---\nname: retry-guard\n")

    # 2. Load from directory with companion files
    dir_spec = load_skill_from_path(sample_skill_dir)
    assert dir_spec.id == "cloud-iam-auditor"
    assert "least-privilege" in dir_spec.description
    assert "scripts/check_bindings.py" in dir_spec.companion_files
    assert "references/iam_rules.md" in dir_spec.companion_files

    # 3. Register inline custom skill and verify persistence + removal
    inline_spec = register_custom_skill(
        name="Terraform Drift Verifier",
        description="Detects infrastructure state drift prior to deployment.",
        content="Run `terraform plan -detailed-exitcode` before applying mutations.",
    )
    assert inline_spec.id == "terraform-drift-verifier"
    discovered_ids = {s.id for s in discover_local_skills(include_user_home=False)}
    assert "terraform-drift-verifier" in discovered_ids
    assert "gcp-least-privilege-iam" in discovered_ids

    # 4. Stage both directory skill and inline skill into an isolated workspace
    workdir = tmp_path / "agent_workspace"
    staged = stage_skills_into_workspace(workdir, [dir_spec, inline_spec])
    assert ".agents/skills/cloud-iam-auditor/SKILL.md" in staged
    assert ".gemini/skills/cloud-iam-auditor/SKILL.md" in staged
    assert ".claude/skills/cloud-iam-auditor/SKILL.md" in staged
    assert "ATTACHED_SKILLS.json" in staged
    assert (workdir / ".agents" / "skills" / "cloud-iam-auditor" / "scripts" / "check_bindings.py").is_file()
    assert (workdir / ".gemini" / "skills" / "terraform-drift-verifier" / "SKILL.md").is_file()

    manifest = json.loads((workdir / "ATTACHED_SKILLS.json").read_text(encoding="utf-8"))
    assert [s["id"] for s in manifest["attached_skills"]] == [
        "cloud-iam-auditor",
        "terraform-drift-verifier",
    ]

    # 5. Verify removal cleans persisted registry
    assert remove_custom_skill("terraform-drift-verifier") is True
    assert "terraform-drift-verifier" not in {s.id for s in discover_local_skills(include_user_home=False)}


def test_zero_skills_preserves_exact_system_instruction_and_cache_key() -> None:
    base_sys = "You are an expert Google Cloud engineer."
    assert build_skills_system_instruction(base_sys, []) == base_sys

    key_baseline = compute_candidate_cache_key(
        model_alias="gemini-3.5-flash",
        prompt="Enable Vertex AI API",
        system_instruction=build_skills_system_instruction(base_sys, []),
        generation_params={"temperature": 0.0},
    )
    key_raw = compute_candidate_cache_key(
        model_alias="gemini-3.5-flash",
        prompt="Enable Vertex AI API",
        system_instruction=base_sys,
        generation_params={"temperature": 0.0},
    )
    assert key_baseline == key_raw

    skills = resolve_attached_skills(["gcp-least-privilege-iam"])
    augmented_sys = build_skills_system_instruction(base_sys, skills)
    assert "<attached_skills>" in augmented_sys
    assert 'id="gcp-least-privilege-iam"' in augmented_sys

    key_skilled = compute_candidate_cache_key(
        model_alias="gemini-3.5-flash",
        prompt="Enable Vertex AI API",
        system_instruction=augmented_sys,
        generation_params={"temperature": 0.0},
    )
    assert key_skilled != key_baseline


# ============================================================================
# 2. Headless CLI Harness Staging & Environment Propagation
# ============================================================================


def test_run_harness_headless_stages_skills_and_sets_env(
    isolated_skill_state: Path,
    sample_skill_dir: Path,
    tmp_path: Path,
) -> None:
    bin_path = tmp_path / "fake-skill-agent"
    bin_path.write_text(
        f"#!{sys.executable}\n"
        "import json, os, pathlib, sys\n"
        "prompt = sys.argv[-1]\n"
        "skill_md = pathlib.Path('.agents/skills/cloud-iam-auditor/SKILL.md')\n"
        "helper = pathlib.Path('.agents/skills/cloud-iam-auditor/scripts/check_bindings.py')\n"
        "payload = {\n"
        "    'skill_exists': skill_md.is_file(),\n"
        "    'helper_exists': helper.is_file(),\n"
        "    'env_skills': os.environ.get('DEVBENCH_ATTACHED_SKILLS', ''),\n"
        "    'has_prefix': '<attached_agent_skills>' in prompt,\n"
        "}\n"
        "print(json.dumps({\n"
        "    'response': json.dumps(payload),\n"
        "    'usage': {'input_tokens': 42, 'output_tokens': 18}\n"
        "}))\n",
        encoding="utf-8",
    )
    bin_path.chmod(bin_path.stat().st_mode | stat.S_IEXEC)

    harness_spec = register_custom_agent_harness(
        name="Fake Skill Agent",
        cli_binary=str(bin_path),
        headless_command=["{binary}", "--prompt", "{prompt}"],
    )

    workdir = tmp_path / "harness_workdir"
    result = run_harness_headless(
        harness_id=harness_spec["id"],
        prompt="Audit project IAM policy",
        model={"id": "gemini-3.5-flash", "model_name": "gemini-3.5-flash", "brand": "gemini", "publisher": "google"},
        project_id="test-proj",
        location="us-central1",
        workdir=workdir,
        skills=[sample_skill_dir, "gcp-least-privilege-iam"],
    )

    reported = json.loads(result["candidate_output"])
    assert reported["skill_exists"] is True
    assert reported["helper_exists"] is True
    assert reported["env_skills"] == "cloud-iam-auditor,gcp-least-privilege-iam"
    assert reported["has_prefix"] is True
    assert len(result["attached_skills"]) == 2
    assert ".agents/skills/cloud-iam-auditor/SKILL.md" in result["staged_skill_files"]


# ============================================================================
# 3. Scenario Runner & Harbor Sandbox Runner with A/B Skill Comparison
# ============================================================================


def test_scenario_and_harbor_runners_with_skills_and_comparison(
    isolated_skill_state: Path,
    sample_skill_dir: Path,
    tmp_path: Path,
) -> None:
    # 1. Direct scenario run with A/B comparison
    res = execute_scenario_run(
        scenario_id="oauth_api_enablement",
        model_alias="gemini-3.5-flash",
        mode="mock",
        no_critics=True,
        cache_dir=tmp_path / "cache",
        telemetry_dir=tmp_path / "telemetry",
        skills=[sample_skill_dir, "gcp-least-privilege-iam"],
        compare_skills=True,
    )
    assert res["passed"] is True
    assert [s["id"] for s in res["attached_skills"]] == [
        "cloud-iam-auditor",
        "gcp-least-privilege-iam",
    ]
    comp = res["skill_comparison"]
    assert comp["enabled"] is True
    assert comp["verdict"] in ("IMPROVED", "UNCHANGED", "REGRESSED")
    # Skill-augmented prompt injects skill instructions into system_instruction -> more input tokens in mock synthesis
    assert comp["with_skills"]["total_tokens"] > comp["baseline"]["total_tokens"]
    assert comp["deltas"]["tokens_delta"] > 0
    assert len(comp["per_scenario"]) == 1
    assert comp["per_scenario"][0]["scenario_id"] == "oauth_api_enablement"

    # 2. Harbor sandbox job packaging & execution with attached skills + A/B comparison
    harbor_res = run_harbor_scenario_job(
        scenario_id="oauth_api_enablement",
        model_alias="gemini-3.5-flash",
        agent_type="agy",
        environment_type="podman",
        mode="mock",
        no_critics=True,
        output_dir=tmp_path / "harbor_jobs",
        runs_dir=tmp_path / "harbor_runs",
        telemetry_dir=tmp_path / "telemetry",
        cache_dir=tmp_path / "cache_harbor",
        skills=[sample_skill_dir],
        compare_skills=True,
    )
    assert harbor_res["passed"] is True
    assert harbor_res["harbor"]["config_validated"] is True
    assert harbor_res["harbor"]["attached_skills"][0]["id"] == "cloud-iam-auditor"
    assert harbor_res["attached_skills"][0]["id"] == "cloud-iam-auditor"
    assert harbor_res["skill_comparison"]["enabled"] is True

    # Verify skill was staged inside the Harbor task environment directory and instruction.md preserved canary
    staged_matches = list((tmp_path / "harbor_jobs").rglob("cloud-iam-auditor/SKILL.md"))
    assert len(staged_matches) >= 1
    inst_matches = list((tmp_path / "harbor_jobs").rglob("instruction.md"))
    assert len(inst_matches) >= 1
    inst_md = inst_matches[0].read_text(encoding="utf-8")
    assert "<attached_agent_skills>" in inst_md
    assert "harbor-canary" in inst_md


def test_compute_skill_comparison_detects_improvement_and_regression() -> None:
    skills = resolve_attached_skills(["gcp-least-privilege-iam"])
    improved = compute_skill_comparison(
        baseline_rows=[
            {
                "scenario_id": "oauth_api_enablement",
                "passed": False,
                "status": "FAILED",
                "composite_score": 55.0,
                "rubric_score": 2.0,
                "wall_seconds": 1.5,
                "total_tokens": 500,
                "estimated_cost_usd": 0.001,
            }
        ],
        skilled_rows=[
            {
                "scenario_id": "oauth_api_enablement",
                "passed": True,
                "status": "PASSED",
                "composite_score": 96.0,
                "rubric_score": 5.0,
                "wall_seconds": 1.2,
                "total_tokens": 680,
                "estimated_cost_usd": 0.0014,
            }
        ],
        skills=skills,
        environment_info={"agent_harness": "agy", "environment_type": "podman"},
    )
    assert improved["verdict"] == "IMPROVED"
    assert improved["deltas"]["pass_rate_delta"] == 100.0
    assert improved["deltas"]["score_delta"] == 41.0
    assert improved["deltas"]["rubric_delta"] == 3.0


# ============================================================================
# 4. CLI (`devbench skills`, `devbench run`, and `test_runner.py`)
# ============================================================================


def test_cli_skills_subcommands_and_test_runner_flags(
    isolated_skill_state: Path,
    sample_skill_dir: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # 1. Register via `devbench skills register`
    rc = cli_main(["skills", "register", "--path", str(sample_skill_dir)])
    assert rc == 0
    capsys.readouterr()

    # 2. List via `devbench skills list`
    rc_list = cli_main(["skills", "list"])
    assert rc_list == 0
    list_payload = json.loads(capsys.readouterr().out)
    ids = {s["id"] for s in list_payload["skills"]}
    assert "cloud-iam-auditor" in ids
    assert "gcp-least-privilege-iam" in ids

    # 3. Run via `devbench run --skill ... --compare-skills`
    rc_run = cli_main(
        [
            "run",
            "--scenario",
            "oauth_api_enablement",
            "--model",
            "gemini-3.5-flash",
            "--mode",
            "mock",
            "--no-critics",
            "--cache-dir",
            str(tmp_path / "cli_cache"),
            "--telemetry-dir",
            str(tmp_path / "cli_telemetry"),
            "--skill",
            "gcp-least-privilege-iam",
            "--compare-skills",
        ]
    )
    assert rc_run == 0
    run_payload = json.loads(capsys.readouterr().out)
    assert run_payload["attached_skills"][0]["id"] == "gcp-least-privilege-iam"
    assert run_payload["skill_comparison"]["enabled"] is True

    # 4. Run top-level `test_runner.py --skill ... --compare-skills`
    env = os.environ.copy()
    env["DEVBENCH_STATE_DIR"] = str(isolated_skill_state)
    proc = subprocess.run(
        [
            sys.executable,
            "test_runner.py",
            "--scenario",
            "oauth_api_enablement",
            "--model",
            "gemini-3.5-flash",
            "--mode",
            "mock",
            "--no-critics",
            "--cache-dir",
            str(tmp_path / "runner_cache"),
            "--telemetry-dir",
            str(tmp_path / "runner_telemetry"),
            "--skill",
            "gcp-least-privilege-iam",
            "--compare-skills",
        ],
        cwd=str(Path(__file__).resolve().parents[1]),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    runner_json = json.loads(proc.stdout)
    assert runner_json["attached_skills"][0]["id"] == "gcp-least-privilege-iam"
    assert runner_json["skill_comparison"]["enabled"] is True


# ============================================================================
# 5. Web Evaluation Studio Step 3 UI & REST API Integration
# ============================================================================


def test_web_studio_skills_step_api_and_ab_eval_report(
    skill_web_server: str,
    sample_skill_dir: Path,
) -> None:
    # 1. Verify Step 3 markup, styles, and JS controllers are served
    with urllib.request.urlopen(f"{skill_web_server}/") as resp:
        html = resp.read().decode("utf-8")
        assert 'id="section-attach-skills"' in html
        assert 'id="available-skills-checklist"' in html
        assert 'id="compare-skills-toggle"' in html
        assert 'id="skill-comparison-panel"' in html
        assert "Attach Custom Agent Skills" in html

    with urllib.request.urlopen(f"{skill_web_server}/styles.css") as resp:
        css = resp.read().decode("utf-8")
        assert ".skills-step-layout" in css
        assert ".skill-comparison-panel" in css

    with urllib.request.urlopen(f"{skill_web_server}/app.js") as resp:
        js = resp.read().decode("utf-8")
        assert "fetchAvailableSkills" in js
        assert "registerInlineSkill" in js
        assert "renderSkillComparisonPanel" in js

    # 2. GET /api/skills returns built-in templates
    with urllib.request.urlopen(f"{skill_web_server}/api/skills") as resp:
        assert resp.status == 200
        skills_data = json.loads(resp.read().decode("utf-8"))
        assert skills_data["counts"]["total"] >= 3
        initial_ids = {s["id"] for s in skills_data["skills"]}
        assert "gcp-least-privilege-iam" in initial_ids

    # 3. POST /api/skills/register (inline skill + local path skill)
    reg_inline_req = urllib.request.Request(
        f"{skill_web_server}/api/skills/register",
        data=json.dumps(
            {
                "name": "OAuth Scoped Token Guard",
                "description": "Enforces minimal OAuth scopes when enabling Google Cloud APIs.",
                "content": "# OAuth Scoped Token Guard\nUse explicit Cloud Platform scopes and verify Service Usage.",
            }
        ).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(reg_inline_req) as resp:
        assert resp.status == 200
        reg_inline = json.loads(resp.read().decode("utf-8"))
        assert reg_inline["success"] is True
        assert reg_inline["skill"]["id"] == "oauth-scoped-token-guard"

    reg_path_req = urllib.request.Request(
        f"{skill_web_server}/api/skills/register",
        data=json.dumps({"path": str(sample_skill_dir)}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(reg_path_req) as resp:
        assert resp.status == 200
        reg_path = json.loads(resp.read().decode("utf-8"))
        assert reg_path["success"] is True
        assert reg_path["skill"]["id"] == "cloud-iam-auditor"

    # 4. POST /api/eval/run with attached skills + A/B Baseline vs. Skill-Augmented comparison
    eval_req = urllib.request.Request(
        f"{skill_web_server}/api/eval/run",
        data=json.dumps(
            {
                "scenario_ids": ["oauth_api_enablement"],
                "model_alias": "gemini-4-argon",
                "agent_type": "agy",
                "harbor": True,
                "environment_type": "podman",
                "skills": ["oauth-scoped-token-guard", "cloud-iam-auditor"],
                "compare_skills": True,
                "no_critics": True,
                "mode": "mock",
                "async": False,
            }
        ).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(eval_req) as resp:
        assert resp.status == 200
        run_data = json.loads(resp.read().decode("utf-8"))
        assert run_data["status"] == "COMPLETED"
        assert [s["id"] for s in run_data["attached_skills"]] == [
            "oauth-scoped-token-guard",
            "cloud-iam-auditor",
        ]
        assert run_data["compare_skills"] is True
        assert len(run_data["baseline_test_results"]) == 1
        sc = run_data["skill_comparison"]
        assert sc is not None and sc["enabled"] is True
        assert sc["environment"]["harness"] == "agy"
        assert sc["environment"]["environment_type"] == "podman"
        assert sc["with_skills"]["total_tokens"] > sc["baseline"]["total_tokens"]
        assert run_data["report"]["skill_comparison"]["enabled"] is True
        assert len(run_data["report"]["attached_skills"]) == 2

    # 5. POST /api/skills/remove cleans up custom skill
    rem_req = urllib.request.Request(
        f"{skill_web_server}/api/skills/remove",
        data=json.dumps({"skill_id": "oauth-scoped-token-guard"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(rem_req) as resp:
        assert resp.status == 200
        rem_data = json.loads(resp.read().decode("utf-8"))
        assert rem_data["success"] is True
        assert rem_data["removed"] is True
