# BenchMaxxer Agent Instructions & Autonomous Pipeline

This directory contains the operational instructions and execution protocols for the four autonomous workflow agents powering the **BenchMaxxer** evaluation framework generation and verification pipeline.

These agents implement the **Collaborative Generation & Evaluation Pipeline** (`Ideator` -> `Creator` -> `Tester`, maintained by `Orchestrator`), generating hermetic, repeatable blackbox test suites that feed directly into the **Execution & Evaluation Engine** and the **Jev Evaluation Critic Suite** (`Jev-Noul`, `Jev-Classification`, `Jev-Confidence Vector`).

---

## Autonomous Agent Squad Overview

### 1. [`orchestrator.md`](./orchestrator.md)
* **Model**: `gemini-3.8-flash-high` (Repo Root / Main Branch, `worktree: false`)
* **Role**: Workflow Coordinator, Dispatcher & Lifecycle Maintainer.
* **Key Responsibilities**:
  - Manages the entire lifecycle and maintains the living master to-do list (`jobs/TODO.md`) and backlog (`jobs/BACKLOG.md`).
  - Manages worker git worktrees (`<session>-worker-ideator/`, `<session>-worker-creator/`, `<session>-worker-tester/`).
  - Coordinates tasks exclusively through the `.gitignored` `jobs/` coordination directory using atomic symbolic links (`ln -sfn`), eliminating git lock contention and merge conflicts.
  - **Default Single-Scenario Invariant**: Enforces that the pipeline processes **one user story scenario at a time by default**, unless the user explicitly instructs the orchestrator otherwise (e.g. batch or multi-scenario mode).
  - Ensures all test suites are placed into the canonical `tests/` folder (`tests/suites/<pillar_slug>/<scenario_slug>/`) so they are selectable by the frontend user in the Web Studio (`benchmaxxer web`).
  - **Git Commits Developing Suites**: Actively commits each individual test suite as it develops (initial creation milestone, tester in-place refinements, and final verified integration) for granular version control.
  - Merges verified test suites (including any in-place refinements made by the Tester) from worker branches into `main` and integrates them into the runtime catalog and CLI.

### 2. [`ideator.md`](./ideator.md)
* **Model**: `gemini-3.8-flash-high` (Isolated Worktree: `<session>-worker-ideator/`, `worktree: true`)
* **Role**: Use Case & Developer User Story Ideator.
* **Key Responsibilities**:
  - Conceptualizes and authors original, realistic developer user stories and scenarios in the Google Cloud / modern software ecosystem.
  - Formulates scenarios across the 3 core pillars:
    - **Pillar 1**: Software Architecture and Implementation Synthesis (`cloud_tool_writing`)
    - **Pillar 2**: Software Improvement and Expansion (`codebase_translation`)
    - **Pillar 3**: Automated Software Maintenance (`automated_maintenance`)
  - Enforces progressive complexity tiers: Easy tasks are a portion of Medium tasks, and Medium tasks are components of Hard tasks.
  - **Strict Metric Assessability**: Guarantees that every user story is objectively assessable with mathematical formulas, observable execution oracles (exit codes, API mutations, schema adherence, latency/complexity deltas), rubric mappings, and Jev Critic Suite bindings.
  - Authors canonical manifests in `jobs/manifests/<job_id>.json` and publishes symlinks into `jobs/pending/<job_id>.json` to feed the Test Creator.

### 3. [`creator.md`](./creator.md)
* **Model**: `opus-5.5-high` (Isolated Worktree: `<session>-worker-creator/`, `worktree: true`)
* **Role**: Test Suite Creator & Implementation Engine.
* **Key Responsibilities**:
  - Receives ideated user stories and use case manifests from `jobs/active/creator/current_job.json`.
  - Creates and implements the complete, multi-layered blackbox evaluation test suite under `tests/suites/<pillar_slug>/<scenario_slug>/`:
    - `README.md`: Suite documentation, user story contracts, and rubric criteria.
    - `test_spec.json`: Benchmark specification, harness configurations, and Jev hooks.
    - `coverage_matrix.json`: Blackbox evaluation matrix mapping lifecycle phases (`normal_use`, `failure`, `shutdown`).
    - `metrics.py`: Exact mathematical formulas, normalized 1–5 rubric mappings (`map_to_rubric`), and difficulty weights.
    - `candidate_host.py`: Sandboxed child-process runner with security audit guards (`sys.addaudithook`) and re-arming execution timers.
    - `test_runner.py`: Blackbox candidate runner with `--fixtures`, `--expect`, `--self-check`, and telemetry.
    - `fixtures/`: Dual validation fixtures (`ground_truth/`, `positive/`, `negative/`).
  - Proactively activates and leverages installed agent skills (`black-box-evaluation-suite-builder`, `evaluate-skill`, `write-skill`, `harborframework`).
  - Verifies suites locally (pytest, positive pass, negative clean fail, self-check pass) and queues suites to `jobs/verification_queue/<job_id>.json`.

### 4. [`tester.md`](./tester.md)
* **Model**: `gemini-4-carbon-high` (Gemini 4 Carbon, Isolated Worktree: `<session>-worker-tester/`, `worktree: true`)
* **Role**: Test Suite Evaluator, Quality Assurance & Invariance Gatekeeper.
* **Key Responsibilities**:
  - Evaluates the tests created by the Test Creator (which were designed around the Ideator's user stories).
  - **Direct Test Editing & In-Place Remediation (Max 3 Loops)**: When discovering issues, broken mocks, syntax errors, or assertion flaws in a test authored by Creator, the Tester has direct authority to edit the test suite files in `tests/suites/<pillar_slug>/<scenario_slug>/` to assess and verify the scenario. To avoid infinite token-consuming loops, the Tester attempts a maximum of three (3) consecutive edit/re-evaluation cycles on the same test before pausing to ask the user whether to continue refining that test or advance to the next scenario.
  - Picks up suites from `jobs/active/tester/current_job.json` and executes multi-pass evaluation:
    - **Pass 1 (Positive Verification)**: Valid candidate fixtures meeting user story acceptance criteria pass all assertions, exit code `0`, return `True`, verify zero leaked resources on teardown (`sandbox_teardown_verified: True`), and achieve passing rubric ratings (`4: Good / Robust` or `5: Exceptional / Optimal`).
    - **Pass 2 (Negative Verification)**: Deliberately defective candidate fixtures fail cleanly (`False`), exit non-zero without `--expect fail` (or exit `0` with `--expect fail`), catch errors gracefully without unhandled exceptions or crashes, verify clean teardown, and produce failing rubric ratings (`1: Failing / Unusable` or `2: Poor / Fragile`).
    - **Pass 3 (Self-Check, Coverage Matrix & Framework Guardrail Audit)**: Runs `--self-check`, validates `coverage_matrix.json` completeness against user story lifecycle phases, and verifies Harbor Podman execution.
  - Audits metric calculation logic against RFC Section 4 & 5, verifies deterministic Jev critic wiring, and emits structured reports to `reports/verification/<job_id>_report.md` (documenting any direct test edits applied).
  - Marks completed (`jobs/completed/<job_id>.json`) or routes defects to `jobs/failed/<job_id>.json` if fundamental specification contradictions require Ideator intervention.

---

## Collaborative Generation Pipeline & Worktree Architecture

```
[ Primary Repo Root ] (Orchestrator: gemini-3.8-flash-high / Main Branch Coordinator)
        │
        ├── .gitignore  --> includes /jobs, jobs, jobs/, and .worktrees/
        │
        ├── jobs/ (Shared coordination blackboard - Strict Single Active Scenario)
        │   ├── TODO.md                 <-- Master living to-do list tracking all lifecycle states
        │   ├── BACKLOG.md              <-- Human/agent-readable backlog of scenario definitions
        │   ├── backlog.json            <-- Machine-readable backlog of canonical manifests
        │   ├── manifests/              <-- Canonical scenario definitions
        │   ├── pending_ideation/       <-- Themes/prompts queued for Ideator
        │   ├── pending/                <-- Ideated scenario manifests awaiting Creator
        │   ├── active/
        │   │   ├── ideator/            <-- Active scenario symlink for Ideator (current_job.json)
        │   │   ├── creator/            <-- Active scenario symlink for Creator (current_job.json)
        │   │   └── tester/             <-- Active scenario symlink for Tester (current_job.json)
        │   ├── verification_queue/     <-- Implemented suites awaiting Tester evaluation
        │   ├── completed/              <-- Fully verified scenarios (never re-queued)
        │   ├── failed/                 <-- Diagnostic logs & failed scenarios for rework
        │   ├── inbox/                  <-- Agent mailboxes (ideator.json, creator.json, tester.json)
        │   └── status/                 <-- Real-time heartbeats (ideator.json, creator.json, tester.json)
        │
        ├── <session>-worker-ideator/   (Ideator: gemini-3.8-flash-high / Use Case Blueprint Author)
        │   ├── jobs -> ../model-eval-fw/jobs (symlink to shared blackboard)
        │   └── Ideates user stories, progressive tiers (Easy/Med/Hard), & assessable metrics
        │
        ├── <session>-worker-creator/   (Creator: opus-5.5-high / Test Suite Implementation Engine)
        │   ├── jobs -> ../model-eval-fw/jobs (symlink to shared blackboard)
        │   └── tests/suites/<pillar>/<scenario>/
        │       ├── README.md & test_spec.json (Spec & Jev Config)
        │       ├── coverage_matrix.json (Blackbox Matrix)
        │       ├── metrics.py (RFC Math, 1-5 Rubric & Weights)
        │       ├── candidate_host.py (Hermetic Sandboxing & Teardown)
        │       ├── test_runner.py (CLI, Telemetry & Jev Hooks)
        │       └── fixtures/ (ground_truth/, positive/, negative/)
        │
        └── <session>-worker-tester/    (Tester: gemini-4-carbon-high / Test Suite Evaluator)
            ├── jobs -> ../model-eval-fw/jobs (symlink to shared blackboard)
            ├── Multi-Pass Evaluation (Pass 1 Pos, Pass 2 Neg, Pass 3 Self-Check)
            └── reports/verification/<job_id>_report.md
```

### Jev Critic & Evaluation Engine Integration
Every scenario generated and verified by the squad integrates directly with the 3 tiers of BenchMaxxer:
1. **Tier 1: Collaborative Generation & Evaluation Pipeline**: Ideator, Creator, and Tester collaborate under Orchestrator leadership to deliver fully verified blackbox suites.
2. **Tier 2: Execution & Evaluation Engine**: Sandboxed runtime executing candidates against hermetic mocks (`--mode mock`) or live GCP infrastructure (`--mode live`), optional custom Agent Skill attachment (`--skill`) and Baseline vs. With-Skills A/B comparison (`--compare-skills`), automatic SHA256 response caching (`artifacts/cache/`), and zero-token replay (`--replay`).
3. **Tier 3: Jev Evaluation Critic Suite**: Standardized scoring via `Jev-Noul`, `Jev-Classification`, and `Jev-Confidence Vector`, normalized to a 1–5 rubric and weighted by difficulty ($20\%$ Easy, $30\%$ Medium, $50\%$ Hard).
