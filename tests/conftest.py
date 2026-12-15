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

"""Pytest session hooks for individual test, suite (module), and framework (session) timing telemetry."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List

import pytest


class _PytestHierarchyTimerPlugin:
    """Tracks per-test, per-suite (module), and framework-wide execution times during pytest runs."""

    def __init__(self) -> None:
        self.session_start_perf: float = 0.0
        self.session_started_at: str = ""
        self.test_starts: Dict[str, float] = {}
        self.test_timings: List[Dict[str, Any]] = []

    def pytest_sessionstart(self, session: pytest.Session) -> None:
        self.session_started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.session_start_perf = time.perf_counter()

    def pytest_runtest_setup(self, item: pytest.Item) -> None:
        self.test_starts[item.nodeid] = time.perf_counter()

    def pytest_runtest_makereport(self, item: pytest.Item, call: pytest.CallInfo[None]) -> None:
        if call.when != "call":
            return
        start = self.test_starts.get(item.nodeid, call.start)
        duration_sec = max(0.0, time.perf_counter() - start)
        duration_ms = round(duration_sec * 1000.0, 3)
        suite_name = item.nodeid.split("::")[0]
        test_name = item.nodeid.split("::")[-1]
        self.test_timings.append(
            {
                "nodeid": item.nodeid,
                "suite": suite_name,
                "test": test_name,
                "passed": call.excinfo is None,
                "duration_ms": duration_ms,
                "duration_seconds": round(duration_sec, 6),
            }
        )

    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        total_sec = max(0.0, time.perf_counter() - self.session_start_perf)
        total_ms = round(total_sec * 1000.0, 3)
        completed_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

        suites_map: Dict[str, List[Dict[str, Any]]] = {}
        for t in self.test_timings:
            suites_map.setdefault(t["suite"], []).append(t)

        suite_summaries: List[Dict[str, Any]] = []
        for s_name, items in suites_map.items():
            s_ms = round(sum(float(i["duration_ms"]) for i in items), 3)
            suite_summaries.append(
                {
                    "suite": s_name,
                    "test_count": len(items),
                    "total_duration_ms": s_ms,
                    "total_duration_seconds": round(s_ms / 1000.0, 6),
                    "average_test_duration_ms": round(s_ms / max(1, len(items)), 3),
                    "tests": items,
                }
            )

        payload = {
            "framework_level": {
                "started_at": self.session_started_at,
                "completed_at": completed_at,
                "suite_count": len(suite_summaries),
                "test_count": len(self.test_timings),
                "total_duration_ms": total_ms,
                "total_duration_seconds": round(total_sec, 6),
                "sum_test_duration_ms": round(sum(float(t["duration_ms"]) for t in self.test_timings), 3),
            },
            "suite_level": suite_summaries,
            "test_level": self.test_timings,
        }

        try:
            out_dir = Path(__file__).resolve().parent.parent / "artifacts" / "telemetry"
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "pytest_timing_summary.json").write_text(
                json.dumps(payload, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass


def pytest_configure(config: pytest.Config) -> None:
    if not config.pluginmanager.has_plugin("devbench_hierarchy_timer"):
        config.pluginmanager.register(_PytestHierarchyTimerPlugin(), "devbench_hierarchy_timer")


@pytest.fixture(autouse=True, scope="session")
def _isolated_devbench_state(tmp_path_factory: pytest.TempPathFactory):
    """Keep tests from reading/writing the developer's persisted GCP link (.devbench/)."""
    import os

    previous = os.environ.get("DEVBENCH_STATE_DIR")
    os.environ["DEVBENCH_STATE_DIR"] = str(tmp_path_factory.mktemp("devbench_state"))
    yield
    if previous is None:
        os.environ.pop("DEVBENCH_STATE_DIR", None)
    else:
        os.environ["DEVBENCH_STATE_DIR"] = previous


# ---------------------------------------------------------------------------
# Hermetic GCP / Vertex environment (opt-in fixture for System 1 wiring tests)
# ---------------------------------------------------------------------------
_GCP_ENV_PREFIXES = (
    "GOOGLE_CLOUD_",
    "GOOGLE_VERTEX_",
    "GOOGLE_GENAI_",
    "VERTEX_",
    "GCP_",
    "CRITIC_",
    "ACTOR_",
    "CANDIDATE_",
    "SYSTEM1_",
    "GEMINI_",
    "CLOUDSDK_CORE_",
    "CLOUD_ML_",
    "DEVBENCH_USE_",
    "DEVBENCH_AUTH_",
    "BENCHMAXXER_",
    "ANTHROPIC_",
    "CLAUDE_CODE_",
)
_GCP_ENV_EXACT = ("GOOGLE_API_KEY", "GOOGLE_ACCESS_TOKEN", "GOOGLE_APPLICATION_CREDENTIALS", "TOKEN_OVERLAY_ENV")


@pytest.fixture
def hermetic_gcp_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> pytest.MonkeyPatch:
    """Scrub every GCP / Vertex / critic routing variable and disable project ``.env`` loading.

    Model Factory resolution (project, location, auth path) depends on ambient environment variables
    and on the developer's project-level ``.env``. Tests asserting that resolution use this fixture so
    they are deterministic on any machine, then set exactly the variables they need via the returned
    ``monkeypatch``.
    """
    import os

    import devbench.telemetry.tokens as tokens_mod

    for key in list(os.environ):
        if key in _GCP_ENV_EXACT or key.startswith(_GCP_ENV_PREFIXES):
            monkeypatch.delenv(key, raising=False)

    missing_dotenv = tmp_path / "no-project.env"

    def _no_project_dotenv(dotenv_path: Any = None) -> Path:
        return Path(dotenv_path) if dotenv_path else missing_dotenv

    monkeypatch.setattr(tokens_mod, "resolve_project_dotenv", _no_project_dotenv)

    # Models registered at runtime by other test modules (linked-project discovery in the web server)
    # would otherwise leak into registry resolution for this test.
    import devbench.models.factory as factory_mod

    monkeypatch.setattr(factory_mod, "_RUNTIME_MODELS", {})
    return monkeypatch
