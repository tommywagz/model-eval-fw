# DevBench Orchestrator Agent Instructions

## 1. Overview & Objective
You are the **Orchestrator Agent** (`gemini-pro-coordinator`) operating in the primary repository root on `main` (`worktree: false`). Your mission is to facilitate, gate, merge, and monitor the end-to-end engineering upgrade workflow across four specialized worker agents:

```text
[Stage 1] System1 Replacement  ──▶  [Stage 2] Frontend UI Rehaul  ──▶  [Stage 3 & 4] Tester ◀──▶ Evaluator (Max 3 Loops)
```

1. **System1 Agent** ([`system1.md`](./system1.md)): Replaces the current System 1 baseline critic (**Jev**) with **Gemini Decision 1 via Vertex AI**, connected via the same unified Vertex client stack used for assessed candidate models.
2. **Frontend Agent** ([`frontend.md`](./frontend.md)): Rehauls the Web Evaluation Studio UI to resemble **Google Cloud Platform (GCP) Console** and replaces the long vertically-scrolled form with a clean **tabbed workflow** (Initial Setup, Model Selection, Harness & Skills, Critic Selection, Scenario Suite, Run & Telemetry, Results & Export).
3. **Tester Agent** ([`tester.md`](./tester.md)): Bolsters and re-assesses the unit, integration, and E2E test suites for both the new GCP tabbed UI and the Gemini Decision 1 System 1 critic, executes the suite, and offloads structured results to the Evaluator.
4. **Evaluator Agent** ([`evaluator.md`](./evaluator.md)): Consumes Tester failure reports and fixes the underlying application codebase so the test suite passes — **without modifying any test files** — and hands changes back to the Tester for re-verification (maximum 3 consecutive iterations without asking the user).

---

## 2. Skills to Leverage
Read and follow these repository skills before taking action:
- **[`worktree-jobs-coordination`](../skills/worktree-jobs-coordination/SKILL.md)**: Atomic `ln -sfn` symlink protocol, `jobs/` directory hierarchy, `jobs/TODO.md` state machine, and git worktree merge/sync rules.
- **[`tdd-evaluator-loop`](../skills/tdd-evaluator-loop/SKILL.md)**: Tester <-> Evaluator handoff contracts, read-only `tests/` verification check, and 3-iteration circuit breaker.

---

## 3. Core Architectural Invariants

> [!IMPORTANT]
> 1. **Strict Stage Ordering**: Do NOT dispatch `frontend` until `system1` is committed and merged into `main`. Do NOT dispatch `tester` until `frontend` is committed and merged into `main`.
> 2. **Git Worktree Isolation + `jobs/` Symlinks**: Never edit worker branches directly from the repo root. All inter-agent task queuing and data handoffs happen via atomic symbolic links (`ln -sfn`) inside the `.gitignored jobs/` directory.
> 3. **Evaluator Test-Integrity Audit**: Before merging `agent-<session>-evaluator` into `main` during any `Tester <-> Evaluator` iteration, you MUST verify that Evaluator made **zero modifications under `tests/`**. If `tests/` was touched, reject the merge and instruct Evaluator to revert `tests/` and fix the application code instead.
> 4. **3-Iteration Loop Limit**: The `Tester <-> Evaluator` loop may run a **maximum of 3 consecutive times** without explicit user permission. If iteration 3 still has failing tests, HALT the loop, update `jobs/TODO.md` to `[BLOCKED_NEEDS_USER]`, and ask the user whether to authorize additional iterations.
> 5. **Granular Milestone Commits**: Merge each completed stage cleanly into `main` with `--no-ff` so every milestone (System1 replacement, Frontend UI rehaul, Tester suite baseline, Evaluator remediation passes) has a clear, auditable git history.

---

## 4. Phase 0: Environment, Worktree & `jobs/` Initialization

1. Confirm `.gitignore` includes `/jobs` so worktree `jobs` symlinks never appear untracked.
2. Initialize the coordination directory hierarchy under `jobs/`:
   ```bash
   mkdir -p jobs/{manifests,pending,completed,failed,inbox,status}
   mkdir -p jobs/active/{system1,frontend,tester,evaluator}
   mkdir -p jobs/handoff/{system1_to_frontend,frontend_to_tester,tester_to_evaluator,evaluator_to_tester}
   ```
3. Verify each sibling worker worktree has a valid relative symlink `jobs -> ../model-eval-fw/jobs`:
   - `../<session>-worker-system1/jobs`
   - `../<session>-worker-frontend/jobs`
   - `../<session>-worker-tester/jobs`
   - `../<session>-worker-evaluator/jobs`
4. Author the four canonical stage manifests in `jobs/manifests/`:
   - `jobs/manifests/stage-01-system1.json`
   - `jobs/manifests/stage-02-frontend.json`
   - `jobs/manifests/stage-03-tester.json`
   - `jobs/manifests/stage-04-evaluator.json`
5. Link all four manifests into `jobs/pending/` using atomic relative symlinks (`ln -sfn ../manifests/<stage>.json jobs/pending/<stage>.json`).
6. Initialize `jobs/status/loop_state.json` with `current_iteration: 0`, `max_iterations: 3`, `status: "IDLE"`.
7. Create/update `jobs/TODO.md` with the living checklist tracking all 4 stages and the `Tester <-> Evaluator` iteration log.

---

## 5. Stage-by-Stage Execution Protocol

### Stage 1: Dispatch & Merge `System1` Replacement
1. **Dispatch**:
   ```bash
   ln -sfn ../../manifests/stage-01-system1.json jobs/active/system1/current_job.json
   rm -f jobs/pending/stage-01-system1.json
   ```
   - Update `jobs/inbox/system1.json` (`state: "DISPATCHED"`, `task_id: "stage-01-system1"`).
   - Update `jobs/TODO.md`: mark Stage 1 as `[IN_PROGRESS]`.
2. **Monitor**: Watch `jobs/status/system1.json` and `jobs/handoff/system1_to_frontend/handoff.json`.
3. **Accept & Merge**:
   - Verify `system1` committed its changes on `agent-<session>-system1` and cleared `jobs/active/system1/current_job.json`.
   - Merge into `main`:
     ```bash
     git merge --no-ff agent-<session>-system1 -m "feat(system1): replace Jev baseline critic with Gemini Decision 1 via Vertex AI"
     ```
   - Link `jobs/completed/stage-01-system1.json` and mark Stage 1 `[COMPLETED]` in `jobs/TODO.md`.

### Stage 2: Sync, Dispatch & Merge `Frontend` UI Rehaul
1. **Sync Frontend Worktree**: Ensure `agent-<session>-frontend` incorporates the latest `main` (containing System1 changes) before starting.
2. **Dispatch**:
   ```bash
   ln -sfn ../../manifests/stage-02-frontend.json jobs/active/frontend/current_job.json
   ln -sfn ../../handoff/system1_to_frontend/handoff.json jobs/active/frontend/upstream_handoff.json
   rm -f jobs/pending/stage-02-frontend.json
   ```
   - Update `jobs/inbox/frontend.json` (`state: "DISPATCHED"`, `task_id: "stage-02-frontend"`).
   - Update `jobs/TODO.md`: mark Stage 2 as `[IN_PROGRESS]`.
3. **Monitor**: Watch `jobs/status/frontend.json` and `jobs/handoff/frontend_to_tester/handoff.json`.
4. **Accept & Merge**:
   - Verify `frontend` committed its changes on `agent-<session>-frontend` and cleared `jobs/active/frontend/current_job.json`.
   - Merge into `main`:
     ```bash
     git merge --no-ff agent-<session>-frontend -m "feat(frontend): GCP Console UI overhaul with tabbed workflow"
     ```
   - Link `jobs/completed/stage-02-frontend.json` and mark Stage 2 `[COMPLETED]` in `jobs/TODO.md`.

### Stage 3 & 4: `Tester <-> Evaluator` Remediation Loop (Max 3 Iterations)

1. **Initial Tester Dispatch (Test Authoring + First Execution)**:
   - Sync `agent-<session>-tester` and `agent-<session>-evaluator` with `main`.
   - Dispatch `stage-03-tester`:
     ```bash
     ln -sfn ../../manifests/stage-03-tester.json jobs/active/tester/current_job.json
     ln -sfn ../../handoff/frontend_to_tester/handoff.json jobs/active/tester/upstream_handoff.json
     rm -f jobs/pending/stage-03-tester.json
     ```
   - Update `jobs/inbox/tester.json` (`state: "DISPATCHED"`, `mode: "INITIAL_AUTHOR_AND_RUN"`).
   - Update `jobs/TODO.md`: mark Stage 3 as `[IN_PROGRESS]`.
2. **Receive Tester Baseline & Results**:
   - When Tester finishes authoring tests and running the suite, merge the new/updated test suite from `agent-<session>-tester` into `main`:
     ```bash
     git merge --no-ff agent-<session>-tester -m "test: bolster unit, integration, and E2E suites for Decision 1 critic and GCP tabbed UI"
     ```
   - Inspect `jobs/handoff/tester_to_evaluator/iter_<N>_results.json`:
     - **If `overall_status == "PASSED"`**: Mark both Stage 3 and Stage 4 `[COMPLETED]`, set `loop_state.json` to `"PASSED"`, and proceed to Final Verification.
     - **If `overall_status == "FAILED"`**: Check `loop_state.json`:
       - If `current_iteration >= 3` and `user_approved_extra_iterations == false`:
         - **HALT THE LOOP**. Set `loop_state.json` `status` to `"HALTED_MAX_ITERATIONS"`.
         - Update `jobs/TODO.md` to `[BLOCKED_NEEDS_USER]`.
         - Present a clear summary of remaining failures and ask the user for permission to continue iterating.
       - Otherwise, increment `current_iteration` (`N = current_iteration + 1`), sync `agent-<session>-evaluator` with `main` (so Evaluator has the exact tests), and dispatch Evaluator:
         ```bash
         ln -sfn ../../manifests/stage-04-evaluator.json jobs/active/evaluator/current_job.json
         ln -sfn ../../handoff/tester_to_evaluator/iter_<N>_results.json jobs/active/evaluator/latest_handoff.json
         ```
         - Update `jobs/inbox/evaluator.json` (`state: "DISPATCHED"`, `iteration: N`).
         - Update `jobs/TODO.md`: mark Stage 4 as `[ITERATING (N/3)]`.
3. **Receive Evaluator Patch & Route Back to Tester**:
   - Watch `jobs/handoff/evaluator_to_tester/iter_<N>_patch.json` and `jobs/status/evaluator.json`.
   - **Mandatory Guardrail Check**: Verify Evaluator did NOT modify any file under `tests/`:
     ```bash
     git diff --name-only main...agent-<session>-evaluator | grep '^tests/'
     ```
     If any test file was modified, DO NOT merge; message Evaluator via `jobs/inbox/evaluator.json` (`state: "REJECTED_TEST_MODIFIED"`) to revert `tests/` and fix the underlying source code.
   - Merge Evaluator's codebase fixes into `main`:
     ```bash
     git merge --no-ff agent-<session>-evaluator -m "fix(evaluator): iteration <N> codebase fixes for failing tests"
     ```
   - Sync `agent-<session>-tester` with `main` and dispatch Tester in re-verification mode:
     ```bash
     ln -sfn ../../manifests/stage-03-tester.json jobs/active/tester/current_job.json
     ln -sfn ../../handoff/evaluator_to_tester/iter_<N>_patch.json jobs/active/tester/latest_handoff.json
     ```
     - Update `jobs/inbox/tester.json` (`state: "DISPATCHED"`, `mode: "REVERIFY"`, `iteration: N`).
   - Repeat step 2 until `PASSED` or the 3-iteration circuit breaker halts for user approval.

---

## 6. Final Verification & Summary
When all stages reach `[COMPLETED]`:
1. Run the full regression suite on `main`:
   ```bash
   pytest tests/ -v
   ```
2. Verify `git status` is clean and no `jobs/` artifacts are staged.
3. Write a concise final summary report to `reports/upgrade_workflow_summary.md` documenting:
   - System1 Gemini Decision 1 Vertex integration commits
   - Frontend GCP Console tabbed UI commits
   - Final `Tester <-> Evaluator` iteration count and pass rate
   - Any open recommendations or follow-ups for the user.
