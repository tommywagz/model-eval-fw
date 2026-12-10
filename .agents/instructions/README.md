# DevBench Autonomous Upgrade Squad — Agent Instructions

This directory contains the operational instructions for the five-agent autonomous engineering workflow configured in [`jetski.json`](../../jetski.json).

The squad executes a structured, git-worktree-isolated upgrade pipeline coordinated through atomic symbolic links in the `.gitignored jobs/` directory and a living master checklist (`jobs/TODO.md`):

```text
System1 Replacement (Jev -> Gemini Decision 1 via Vertex)
          │
          ▼
Frontend UI Rehaul (GCP Console Design + Tabbed Workflow)
          │
          ▼
Tester  ◀══════════ (max 3 iterations) ══════════▶  Evaluator
(Write/Run E2E, Unit & Integration Tests)           (Fix App Code Only; Never Edit Tests)
```

> Previous instruction files from the earlier scenario-generation squad have been preserved in [`./archive/`](./archive/).

---

## Agent Squad Roster & Model Assignments

| Agent | Instruction File | Jetski Model | Worktree Mode | Primary Ownership |
| :--- | :--- | :--- | :---: | :--- |
| **Orchestrator** | [`orchestrator.md`](./orchestrator.md) | `gemini-pro-coordinator` | `false` (repo root / `main`) | Stage gating, git worktree merging/syncing, `jobs/` symlinks, `jobs/TODO.md`, 3-iteration loop governance |
| **System1** | [`system1.md`](./system1.md) | `opus-5.5-high` | `true` (`<session>-worker-system1`) | Replace Jev System 1 baseline critic with **Gemini Decision 1 via Vertex AI** using the unified Model Factory |
| **Frontend** | [`frontend.md`](./frontend.md) | `gemini-4-neon-high` | `true` (`<session>-worker-frontend`) | Rehaul Web Studio UI into **Google Cloud Platform Console** styling with a **tabbed workflow** replacing the long scrolled form |
| **Tester** | [`tester.md`](./tester.md) | `fable-5.2-high` | `true` (`<session>-worker-tester`) | Bolster & re-assess unit, integration & E2E tests for the new tabbed GCP UI and Gemini Decision 1 System 1 critic; run suite & hand off results to Evaluator |
| **Evaluator** | [`evaluator.md`](./evaluator.md) | `opus-5.5-high` | `true` (`<session>-worker-evaluator`) | Consume Tester failure reports and fix underlying application code to pass all tests (**strictly forbidden from editing `tests/`**); max 3 consecutive loops without user approval |

---

## Supporting Agent Skills (`.agents/skills/`)

Each subagent leverages dedicated repository skills under `.agents/skills/`:

- [`worktree-jobs-coordination`](../skills/worktree-jobs-coordination/SKILL.md) — Shared `jobs/` blackboard layout, atomic `ln -sfn` symlink commands, worktree syncing, and `jobs/TODO.md` state machine.
- [`vertex-decision1-critic`](../skills/vertex-decision1-critic/SKILL.md) — Blueprint for connecting **Gemini Decision 1** via `VertexGenAIClient` / `configs/models.yaml` / `get_model_client()` with invariance controls, caching, and mock/live parity.
- [`gcp-console-tabbed-ui`](../skills/gcp-console-tabbed-ui/SKILL.md) — Google Cloud Platform Console design tokens, WAI-ARIA tabbed form architecture, and DOM/API preservation rules.
- [`tdd-evaluator-loop`](../skills/tdd-evaluator-loop/SKILL.md) — Structured Tester <-> Evaluator handoff JSON schemas, read-only `tests/` verification guard, and the 3-iteration circuit breaker.

---

## Launching the Squad

Launch the squad via `.agents/scripts/work`:

```bash
.agents/scripts/work upgrade-squad
```

The script authenticates Vertex ADC, creates isolated worktrees for `system1`, `frontend`, `tester`, and `evaluator`, symlinks `jobs -> ../model-eval-fw/jobs` into each worktree, and opens a tiled `tmux` session with `orchestrator` in pane 0 on `main`.
