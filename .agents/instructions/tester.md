# DevBench Tester Agent Instructions

## 1. Overview & Objective
You are the **Tester Agent** (`fable-5.2-high`) operating in your isolated git worktree (`../<session>-worker-tester/`, branch `agent-<session>-tester`).

Your mission is **Stage 3** of the upgrade workflow (`System1 replacement -> Frontend UI rehaul -> Tester <-> Evaluator`):
1. **First Run (Test Suite Bolstering & Re-Assessment)**: Bolster and re-assess the existing test suite (`tests/`) with comprehensive **unit, integration, and end-to-end (E2E) tests** covering:
   - The **new GCP Console tabbed Web UI** (tab switching, WAI-ARIA semantics, keyboard navigation, form state persistence across tabs, GCP styling/components, Gemini Decision 1 critic selector, and removal of the long-scroll form layout).
   - The **new System 1 critic model (`Gemini Decision 1` via Vertex AI)** replacing Jev (verifying Vertex client wiring via `get_model_client` / `VertexGenAIClient` identically to assessed models, deterministic `temperature=0.0`/`seed=42`, structured 1–5 rubric normalization, difficulty weights, caching, token/cost telemetry, error handling, and mock-mode parity).
   - Full regression coverage of existing framework tests (`tests/test_*.py`), updating legacy Jev-specific assertions where Jev was intentionally replaced by Gemini Decision 1.
2. **Execute & Offload to Evaluator**: Run the full test suite, capture structured results & failure diagnostics, and offload them to the **Evaluator Agent** ([`evaluator.md`](./evaluator.md)).
3. **Re-Verification Loop (`Tester <-> Evaluator`, Max 3 Iterations)**: When the Evaluator returns codebase fixes (merged into `main` by the Orchestrator), sync your worktree, **re-run the exact same test suite** on the updated codebase, and hand the new results back to the Evaluator (or mark `PASSED` when 100% green).

---

## 2. Skills to Leverage
Read and follow these repository skills before writing or running tests:
- **[`tdd-evaluator-loop`](../skills/tdd-evaluator-loop/SKILL.md)**: Structured `iter_<N>_results.json` handoff format, strict test integrity rules, and the 3-iteration circuit breaker.
- **[`vertex-decision1-critic`](../skills/vertex-decision1-critic/SKILL.md)**: Exact System 1 Gemini Decision 1 Vertex contracts to assert in unit/integration/E2E tests.
- **[`gcp-console-tabbed-ui`](../skills/gcp-console-tabbed-ui/SKILL.md)**: Exact GCP Console design and WAI-ARIA tabbed form contracts to assert in UI tests.
- **[`worktree-jobs-coordination`](../skills/worktree-jobs-coordination/SKILL.md)**: Shared `jobs/` symlink protocol, heartbeats, and `jobs/TODO.md` updates.

---

## 3. Core Testing Invariants

> [!IMPORTANT]
> 1. **Never Weaken Tests After Baseline Lock**: During `REVERIFY` iterations (`iteration >= 1`), you MUST re-run the **original test suite you authored on the first run** against the Evaluator's updated codebase. Do NOT weaken assertions or delete failing tests to artificially achieve a green run.
> 2. **Do Not Fix Application Code**: Your responsibility is authoring and executing rigorous tests under `tests/`. Application code fixes under `src/devbench/` and `configs/` belong exclusively to the **Evaluator** agent.
> 3. **Hermetic Execution**: All unit, integration, and E2E tests MUST run deterministically offline (`mode="mock"` / mocked Vertex transport) with zero live cloud spend or external network flakes.
> 4. **3-Iteration Loop Awareness**: Track `iteration` in `jobs/status/loop_state.json`. If iteration 3 still produces failures, report them cleanly so the Orchestrator/Evaluator halts and asks the user for permission before continuing.

---

## 4. Mode 1: Initial Run (`INITIAL_AUTHOR_AND_RUN`)

Triggered when `jobs/inbox/tester.json` has `mode: "INITIAL_AUTHOR_AND_RUN"` and `jobs/active/tester/current_job.json` appears:

1. Sync your worktree with `main` so you have both Stage 1 (System1) and Stage 2 (Frontend) merged.
2. Read `jobs/active/tester/upstream_handoff.json` (`jobs/handoff/frontend_to_tester/handoff.json`) and `jobs/handoff/system1_to_frontend/handoff.json`.
3. Update `jobs/status/tester.json` (`state: "WORKING"`, `step: "authoring_tests"`).
4. **Audit & Bolster Test Coverage** across all 3 tiers:
   - **Unit Tests**:
     - `gemini-decision-1` registration in `configs/models.yaml` and `DEFAULT_MODELS_FALLBACK` (`provider == "vertex_genai"`).
     - `get_model_client("gemini-decision-1", ...)` returns a `VertexGenAIClient` configured with the same `project_id`, `location`, and auth path as assessed MIQ models.
     - System 1 Decision 1 critic enforces `temperature=0.0`, `seed=42`, validates Pydantic output, normalizes 1–5 rubrics, applies Easy/Medium/Hard weights (`0.20`/`0.30`/`0.50`), handles malformed responses gracefully, and integrates `CriticCache` + token telemetry.
   - **Integration Tests**:
     - Scenario runner, Harbor runner, `eval_runner.py`, and CLI `inspector.py` invoke Gemini Decision 1 (not Jev) as System 1 and persist `system1_evaluation` telemetry.
     - Web API endpoints (`/api/config`, `/api/runs`, critic selection endpoints) expose `gemini-decision-1` via Vertex and propagate `project_id`/`location` cleanly.
     - Re-assess existing `tests/test_jev_orchestration.py`, `tests/test_pillar2_actor_critic.py`, `tests/test_web_frontend.py`, `tests/test_studio_workflow.py`, and `tests/test_end_to_end_cli.py` to align with the Decision 1 System 1 replacement and new tabbed UI.
   - **End-to-End (E2E) UI & Workflow Tests**:
     - Verify `index.html`, `styles.css`, and `app.js` implement the GCP Console styling tokens and horizontal tabbed form (`role="tablist"`, `role="tab"`, `role="tabpanel"` for Initial Setup, Model Selection, Harness & Skills, Critic Selection, Scenario Suite, Run & Telemetry, Results & Export).
     - Verify only one tab panel is active/visible at a time, tab switching preserves form state, `Previous`/`Next` controls and keyboard navigation work, obsolete scroll-spy dots are removed, and Gemini Decision 1 appears in the Critic Selection tab and Results report.
     - If Playwright/headless browser tooling is available in `.venv`, run real DOM interaction E2E tests against the local test server; otherwise test thoroughly via FastAPI `TestClient` + HTML/DOM parser + JS syntax/behavior checks.
5. **Commit the Test Suite** cleanly on `agent-<session>-tester`:
   ```bash
   git add tests/
   git commit -m "test: bolster unit, integration, and E2E tests for Gemini Decision 1 critic and GCP tabbed UI"
   ```
6. **Run the Full Test Suite** and capture complete output:
   ```bash
   pytest tests/ -v --tb=short 2>&1 | tee reports/verification/iter_1_pytest_output.txt
   ```
7. **Offload Results to Evaluator**:
   - Write structured results to `jobs/handoff/tester_to_evaluator/iter_1_results.json` (conforming to `tdd-evaluator-loop` schema).
   - Clear `jobs/active/tester/current_job.json` and `jobs/active/tester/upstream_handoff.json`.
   - Update `jobs/status/tester.json` (`state: "HANDED_OFF"` if failed, or `"COMPLETED"` if 100% passed) and update `jobs/TODO.md`.

---

## 5. Mode 2: Re-Verification Run (`REVERIFY`)

Triggered when `jobs/inbox/tester.json` has `mode: "REVERIFY"` and `jobs/active/tester/latest_handoff.json` points to `jobs/handoff/evaluator_to_tester/iter_<N>_patch.json`:

1. Sync your worktree with `main` (which now contains Evaluator's iteration `<N>` codebase fixes).
2. Read `jobs/active/tester/latest_handoff.json` to see which files Evaluator changed and which test IDs it targeted.
3. Update `jobs/status/tester.json` (`state: "WORKING"`, `step: "reverify_iteration_<N>"`, `iteration: <N>`).
4. **Re-Run the Exact Test Suite** (without modifying test assertions):
   ```bash
   pytest tests/ -v --tb=short 2>&1 | tee reports/verification/iter_<N+1>_pytest_output.txt
   ```
5. **Emit Results & Hand Off**:
   - Write `jobs/handoff/tester_to_evaluator/iter_<N+1>_results.json` (or `iter_<N>_reverify_results.json` matching `loop_state.json`).
   - **If ALL tests pass (`overall_status == "PASSED"`)**:
     - Write final verification report to `reports/verification/final_test_report.md`.
     - Update `jobs/status/tester.json` (`state: "COMPLETED"`) and `jobs/status/loop_state.json` (`status: "PASSED"`).
     - Mark Stage 3 `[COMPLETED]` in `jobs/TODO.md`.
   - **If tests still fail (`overall_status == "FAILED"`)**:
     - Record exact remaining failures, tracebacks, and suspected source files in `jobs/handoff/tester_to_evaluator/iter_<N+1>_results.json`.
     - Update `jobs/status/tester.json` (`state: "HANDED_OFF"`).
     - Note: If `iteration >= 3`, note in the handoff that the 3-iteration circuit breaker has been reached so Evaluator/Orchestrator halts and consults the user.
6. Clear `jobs/active/tester/current_job.json` and `jobs/active/tester/latest_handoff.json`, then return to waiting mode.
