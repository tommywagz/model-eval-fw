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

"""End-to-end tests of the tabbed Evaluation Studio against the REAL local web server.

* The stdlib ``ThreadingHTTPServer`` from ``devbench.ui.web.server`` is booted on an
  ephemeral ``127.0.0.1`` port (module-scoped, global state isolated and restored).
* HTTP-level tests check the served static bundle and the System 1 (Gemini Decision 1)
  API contract.
* The full UI workflow runs the REAL ``index.html`` + ``app.js`` inside the dependency-free
  Node DOM harness (``tests/ui_harness``) in server-proxy mode: every relative ``/api/...``
  fetch goes to the live local server, a mock evaluation is launched through the real Run
  button and the rendered results are compared with ``GET /api/runs/<id>``.

Hermetic: loopback only, mock execution mode only (the harness refuses anything else),
no fixed sleeps (polling with generous timeouts).
"""

from __future__ import annotations

import copy
import csv
import io
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

import pytest

_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))

from ui_harness import STATIC_DIR, DomRun, run_dom  # noqa: E402
from ui_harness import contract as C  # noqa: E402
from ui_harness.snippets import JEV_SCAN_JS, NAV_HELPERS_JS, RESULTS_SNAPSHOT_JS, RUN_HELPERS_JS  # noqa: E402
from ui_harness.static_parse import parse_html  # noqa: E402

E2E_PROJECT = "devbench-e2e-project"
E2E_LOCATION = "us-central1"
E2E_SCENARIO = "storage_operations"
RUN_TIMEOUT_S = 150

JEV_RE = re.compile(r"(?<![A-Za-z_])jev(?![A-Za-z_])", re.IGNORECASE)

# Environment that would change which project / System 1 model the server reports.
_ENV_TO_CLEAR = (
    "VERTEX_PROJECT_ID",
    "GOOGLE_CLOUD_LOCATION",
    "SYSTEM1_PROJECT_ID",
    "SYSTEM1_LOCATION",
    "SYSTEM1_CRITIC_MODEL",
    "GEMINI_DECISION_1_MODEL_NAME",
)


def _http(base_url: str, path: str, timeout: float = 30.0) -> Tuple[int, str, bytes]:
    with urllib.request.urlopen(base_url + path, timeout=timeout) as resp:  # noqa: S310 - loopback only
        return resp.status, resp.headers.get("Content-Type", ""), resp.read()


def _get_json(base_url: str, path: str) -> Any:
    status, content_type, body = _http(base_url, path)
    assert status == 200, f"GET {path} -> HTTP {status}"
    assert "application/json" in content_type, f"GET {path} content type is {content_type!r}"
    return json.loads(body.decode("utf-8"))


def _wait_until(predicate, *, timeout: float, what: str, interval: float = 0.05):
    """Poll ``predicate`` until it returns a truthy value (never a fixed sleep)."""
    deadline = time.monotonic() + timeout
    while True:
        value = predicate()
        if value:
            return value
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out after {timeout:.0f}s waiting for {what}")
        time.sleep(interval)


@pytest.fixture(scope="module")
def studio_server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    """Real devbench web server on an ephemeral loopback port, with global state isolated + restored."""
    from devbench.ui.web import server as web_server

    env_snapshot = dict(os.environ)
    state_snapshot = copy.deepcopy(web_server.GCP_RUNTIME_STATE)
    with web_server.RUNS_LOCK:
        runs_snapshot = set(web_server.ACTIVE_RUNS)

    httpd = None
    thread = None
    try:
        os.environ["DEVBENCH_STATE_DIR"] = str(tmp_path_factory.mktemp("studio_e2e_state"))
        os.environ["GOOGLE_CLOUD_PROJECT"] = E2E_PROJECT
        os.environ["VERTEX_LOCATION"] = E2E_LOCATION
        for name in _ENV_TO_CLEAR:
            os.environ.pop(name, None)
        # Force the runtime state to be rebuilt from the isolated state dir / sentinel project.
        web_server.GCP_RUNTIME_STATE = None

        probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()

        httpd = web_server.start_web_server(host="127.0.0.1", port=port, open_browser=False)
        thread = threading.Thread(target=httpd.serve_forever, name="studio-e2e-server", daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{port}"

        def healthy() -> bool:
            try:
                return _http(base_url, "/api/health", timeout=2.0)[0] == 200
            except (urllib.error.URLError, ConnectionError, OSError):
                return False

        _wait_until(healthy, timeout=30, what="the local web server to answer /api/health")
        yield base_url
    finally:
        # Let evaluation threads started by this module finish before global state is restored.
        def our_runs_done() -> bool:
            with web_server.RUNS_LOCK:
                ours = [r for rid, r in web_server.ACTIVE_RUNS.items() if rid not in runs_snapshot]
            return all(r.get("status") in ("COMPLETED", "FAILED") for r in ours)

        try:
            _wait_until(our_runs_done, timeout=RUN_TIMEOUT_S, what="background evaluation runs to finish")
        except AssertionError:
            pass
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
        if thread is not None:
            thread.join(timeout=10)
        with web_server.RUNS_LOCK:
            for run_id in [rid for rid in web_server.ACTIVE_RUNS if rid not in runs_snapshot]:
                del web_server.ACTIVE_RUNS[run_id]
        web_server.GCP_RUNTIME_STATE = state_snapshot
        os.environ.clear()
        os.environ.update(env_snapshot)


# ============================================================================
# Static bundle served by the real server
# ============================================================================


@pytest.mark.parametrize(
    "path,filename,content_types",
    [
        ("/", "index.html", ("text/html",)),
        ("/index.html", "index.html", ("text/html",)),
        ("/styles.css", "styles.css", ("text/css",)),
        ("/app.js", "app.js", ("text/javascript", "application/javascript")),
    ],
)
def test_static_file_is_served_verbatim(studio_server: str, path: str, filename: str, content_types: Tuple[str, ...]) -> None:
    status, content_type, body = _http(studio_server, path)
    assert status == 200
    assert content_type.split(";")[0].strip() in content_types, f"{path} served as {content_type!r}"
    assert body == (STATIC_DIR / filename).read_bytes(), f"{path} differs from {filename} on disk"


def test_served_html_contains_the_seven_tab_tablist(studio_server: str) -> None:
    _status, _ct, body = _http(studio_server, "/")
    doc = parse_html(body.decode("utf-8"))
    tablists = doc.by_attr("role", "tablist")
    assert len(tablists) == 1 and tablists[0].get("aria-label") == C.TABLIST_ARIA_LABEL
    tabs = doc.by_attr("role", "tab")
    assert [t.get("data-tab") for t in tabs] == C.TAB_KEYS
    assert [t.id for t in tabs] == [f"tab-{k}" for k in C.TAB_KEYS]
    assert [p.id for p in doc.by_attr("role", "tabpanel")] == [f"panel-{k}" for k in C.TAB_KEYS]


def test_served_html_has_no_scroll_spy_dock_or_jev_badge(studio_server: str) -> None:
    _status, _ct, body = _http(studio_server, "/")
    text = body.decode("utf-8")
    assert "quick-nav-dock" not in text
    assert C.LEGACY_JEV_BADGE_ID not in text
    assert f'id="{C.SYSTEM1_BADGE_ID}"' in text


# ============================================================================
# System 1 API contract (system1_to_frontend handoff -> api_contract)
# ============================================================================


@pytest.mark.parametrize("endpoint", ["/api/config", "/api/critics"])
def test_api_exposes_gemini_decision_1_as_system1_critic(studio_server: str, endpoint: str) -> None:
    data = _get_json(studio_server, endpoint)
    s1 = data["system1_critic"]
    assert s1["id"] == C.SYSTEM1_MODEL_ID
    assert s1["provider"] == C.SYSTEM1_PROVIDER
    assert s1["display_name"] == C.SYSTEM1_DISPLAY_NAME
    assert s1["always_on"] is True
    assert s1["invariance_controls"] == {"temperature": 0.0, "seed": 42}
    assert data["default_system1_critic_model"] == C.SYSTEM1_MODEL_ID
    assert C.SYSTEM1_MODEL_ID in data["critic_models"]


@pytest.mark.parametrize("endpoint", ["/api/config", "/api/critics"])
def test_api_system1_critic_mirrors_the_linked_project(studio_server: str, endpoint: str) -> None:
    s1 = _get_json(studio_server, endpoint)["system1_critic"]
    assert s1["project_id"] == E2E_PROJECT
    assert s1["location"] == E2E_LOCATION


@pytest.mark.parametrize("endpoint", ["/api/config", "/api/critics"])
def test_api_critic_options_relabel_the_none_option(studio_server: str, endpoint: str) -> None:
    options = {o["id"]: o for o in _get_json(studio_server, endpoint)["critic_options"]}
    assert "none" in options, f"critic_options ids: {sorted(options)}"
    assert options["none"]["name"] == C.SYSTEM2_NONE_LABEL
    mentions = [o for o in options.values() if JEV_RE.search(json.dumps(o))]
    assert not mentions, f"critic options still mention Jev: {mentions}"


def test_api_config_powered_by_names_gemini_decision_1_not_jev(studio_server: str) -> None:
    powered_by = _get_json(studio_server, "/api/config")["app"]["powered_by"]
    assert not JEV_RE.search(json.dumps(powered_by)), f"app.powered_by still mentions Jev: {powered_by}"
    assert any(C.SYSTEM1_SHORT_NAME in json.dumps(entry) for entry in powered_by), powered_by


def test_api_models_carries_system1_critic(studio_server: str) -> None:
    data = _get_json(studio_server, "/api/models")
    assert data["system1_critic"]["id"] == C.SYSTEM1_MODEL_ID
    assert data["project_id"] == E2E_PROJECT


# ============================================================================
# Full UI workflow through the DOM harness in server-proxy mode
# ============================================================================

_WORKFLOW_JS = (
    JEV_SCAN_JS
    + NAV_HELPERS_JS
    + RUN_HELPERS_JS
    + RESULTS_SNAPSHOT_JS
    + r"""
const flags = () => Object.fromEntries(h.tabs().tabs.map((t) => [t.key, t.complete]));
const out = {};

// (1) state right after init against the live server
out.init = {
  tabs: h.tabs(),
  system1: Object.fromEntries(args.fields.map((id) => [id, h.text(id)])),
  flags: flags(),
  jev: jevScan(),
  noneOption: (h.el('critic-models-dropdown').options.find((o) => o.value === 'none') || { text: null }).text,
};

// (2) walk the workflow with the Next footer control, configuring each step on the way
const typed = {
  'custom-harness-name': 'e2e-harness-name',
  'custom-skill-desc-input': 'e2e skill description',
  'custom-suite-name-input': 'E2E Tabbed Studio Suite',
  'repo-address-input': '/tmp/devbench-e2e-repo',
  'repo-branch-input': 'e2e-branch',
};
const walk = [h.tabs().selectedKeys[0]];
const visit = {
  models() {
    const card = h.$$('#model-cards-container [data-model-id]').find((c) => c.getAttribute('data-model-id') === args.modelId);
    if (!card) throw new Error(`model card for ${args.modelId} (enabled default MIQ of the offline catalog) is not rendered`);
    card.click();
  },
  harness() { h.type('custom-harness-name', typed['custom-harness-name']); h.type('custom-skill-desc-input', typed['custom-skill-desc-input']); },
  scenarios() {
    h.click('clear-custom-suite-btn');
    const label = h.$$('#standard-scenarios-checklist label').find((l) => l.textContent.includes(args.scenarioId));
    if (!label) throw new Error(`scenario ${args.scenarioId} is not offered in #standard-scenarios-checklist`);
    h.check(label.querySelector('input[type="checkbox"]'), true);
    h.type('custom-suite-name-input', typed['custom-suite-name-input']);
  },
  run() { h.check('input[name="exec-mode"][value="mock"]', true); },
  results() { h.type('repo-address-input', typed['repo-address-input']); h.type('repo-branch-input', typed['repo-branch-input']); },
};
for (let i = 0; i < 6; i++) {
  navControl('next').click();
  const key = h.tabs().selectedKeys[0];
  walk.push(key);
  if (visit[key]) visit[key]();
}
out.walk = walk;
out.configured = {
  suite: h.$$('#custom-suite-items-list .suite-item-name').map((e) => h.norm(e.textContent)),
  selectedModels: h.$$('#model-cards-container .selected[data-model-id]').map((c) => c.getAttribute('data-model-id')),
  modeText: h.text('header-exec-mode-text'),
  flags: flags(),
};

// (3) launch through the real Run button and tour the tabs while the run is live
h.click('#tab-run');
h.click('run-eval-btn');
await h.waitFor(() => h.fetchLog.some((f) => f.method === 'POST' && f.path === '/api/eval/run' && (f.status !== null || f.error)),
                { message: 'POST /api/eval/run to be answered', timeoutMs: 30000 });
out.whileRunning = { runButtonDisabled: h.el('run-eval-btn').disabled, toured: [] };
for (const key of ['models', 'critic', 'scenarios', 'setup']) {
  h.click('#tab-' + key);
  out.whileRunning.toured.push(h.tabs().selectedKeys[0]);
}
await waitForRunToFinish(args.runTimeoutMs);
out.runId = runIdFromFetchLog();
out.tabAfterRun = h.tabs().selectedKeys[0];

// (4) Results tab + Run tab telemetry
h.click('#tab-results');
out.results = resultsSnapshot(args.s1Panel);
out.flagsAfter = flags();
out.formAfter = Object.fromEntries(Object.keys(typed).map((id) => [id, h.el(id).value]));
out.typed = typed;
out.exportShown = h.isDisplayed('repo-export-section');
out.posts = h.fetchLog.filter((f) => f.method !== 'GET').map((f) => ({ method: f.method, path: f.path, status: f.status, body: f.body }));
return out;
"""
)


@pytest.fixture(scope="module")
def workflow(studio_server: str) -> Dict[str, Any]:
    """Run the complete tabbed workflow once (one real mock evaluation) and collect everything rendered."""
    models = _get_json(studio_server, "/api/models")
    enabled_defaults = [m["id"] for m in models["default_models"] if m.get("enabled")]
    assert enabled_defaults, "offline catalog exposes no enabled default model"
    scenarios = [s["scenario_id"] for s in _get_json(studio_server, "/api/scenarios")["scenarios"]]
    assert E2E_SCENARIO in scenarios, f"scenario {E2E_SCENARIO} missing from /api/scenarios: {scenarios}"

    run: DomRun = run_dom(
        _WORKFLOW_JS,
        base_url=studio_server,
        args={
            "fields": C.SYSTEM1_CARD_FIELDS,
            "modelId": enabled_defaults[0],
            "scenarioId": E2E_SCENARIO,
            "s1Panel": C.SYSTEM1_RESULTS_PANEL_ID,
            "runTimeoutMs": RUN_TIMEOUT_S * 1000,
        },
        timeout=RUN_TIMEOUT_S + 60,
        check=False,  # application errors are asserted by test_workflow_is_hermetic_and_error_free
    )
    if run.scenario_error:
        raise AssertionError(
            f"the UI workflow could not be completed: {run.scenario_error.get('message')}\n"
            f"application errors:\n{run.describe_app_errors() or '(none)'}\n"
            f"dialogs: {run.dialogs}\nlast requests: {[(f['method'], f['path'], f['status'], f['error']) for f in run.fetches[-6:]]}"
        )
    result = run.result
    assert result["runId"], "the UI never polled /api/runs/<id>"
    payload = _get_json(studio_server, "/api/runs/" + urllib.request.quote(result["runId"]))
    return {"dom": result, "run": run, "payload": payload, "model_id": enabled_defaults[0], "config": _get_json(studio_server, "/api/config")}


def _column(results: Dict[str, Any], header: str) -> int:
    assert header in results["headers"], f"report table has no {header!r} column: {results['headers']}"
    return results["headers"].index(header)


def _cell(row: List[Dict[str, Any]], column: int) -> str:
    position = 0
    for cell in row:
        if position <= column < position + cell["span"]:
            return cell["text"]
        position += cell["span"]
    raise AssertionError(f"row has no cell for column {column}: {row}")


def _digits(text: Any) -> str:
    return re.sub(r"\D", "", str(text))


def _shows_int(text: str, number: int) -> bool:
    """``text`` shows ``number`` as a standalone integer (with or without thousands separators)."""
    spellings = {str(number), f"{number:,}"}
    return any(re.search(rf"(?<![\d.,]){re.escape(sp)}(?![\d]|[.,]\d)", text) for sp in spellings)


def _shows_usd(text: str, expected: float) -> bool:
    try:
        _assert_shows_usd(text, expected, "amount")
    except AssertionError:
        return False
    return True


def _assert_shows_usd(text: str, expected: float, what: str) -> None:
    """``text`` shows ``expected`` as a ``$`` amount, at whatever precision the UI renders."""
    amounts = re.findall(r"\$\s*(\d+(?:\.(\d+))?)", text)
    assert amounts, f"{what}: no $ amount rendered in {text!r}"
    for shown, decimals in amounts:
        if abs(float(shown) - expected) <= 0.5 * 10 ** -len(decimals) + 1e-12:
            return
    raise AssertionError(f"{what}: {text!r} does not show ${expected:.6f}")


def test_workflow_is_hermetic_and_error_free(workflow) -> None:
    run: DomRun = workflow["run"]
    assert not run.app_errors, run.describe_app_errors()
    assert not run.blocked_fetches, f"the UI attempted requests the hermetic harness refused: {run.blocked_fetches}"
    assert all((f["path"] or "").startswith("/api/") for f in run.fetches), [f["url"] for f in run.fetches]
    failed = [(f["method"], f["path"], f["status"], f["error"]) for f in run.fetches if f["error"] or (f["status"] or 0) >= 400]
    assert not failed, f"API requests failed during the workflow: {failed}"
    assert not run.dialogs, f"unexpected alert/confirm dialogs: {run.dialogs}"
    assert not run.console_errors, run.console_errors


def test_workflow_init_shows_system1_from_live_api_config(workflow) -> None:
    init = workflow["dom"]["init"]
    s1_api = workflow["config"]["system1_critic"]
    assert init["tabs"]["selectedKeys"] == ["setup"] and init["tabs"]["visiblePanels"] == ["panel-setup"]
    assert init["system1"]["system1-model-id"] == C.SYSTEM1_MODEL_ID == s1_api["id"]
    assert C.SYSTEM1_DISPLAY_NAME in init["system1"]["system1-critic-name"]
    assert init["system1"]["system1-project-label"] == s1_api["project_id"] == E2E_PROJECT
    assert init["system1"]["system1-location-label"] == s1_api["location"]
    assert "temp=0.0" in init["system1"]["system1-invariance-label"] and "seed=42" in init["system1"]["system1-invariance-label"]
    assert C.SYSTEM2_NONE_LABEL in (init["noneOption"] or "")
    assert not init["jev"], "\n".join(init["jev"])


def test_workflow_next_button_walks_all_seven_tabs(workflow) -> None:
    assert workflow["dom"]["walk"] == C.TAB_KEYS


def test_workflow_configuration_is_applied_before_the_run(workflow) -> None:
    configured = workflow["dom"]["configured"]
    assert configured["selectedModels"] == [workflow["model_id"]]
    assert configured["suite"] == [E2E_SCENARIO]
    assert "Mock" in configured["modeText"]
    assert configured["flags"]["models"] == "true" and configured["flags"]["scenarios"] == "true"
    assert configured["flags"]["run"] == "false" and configured["flags"]["results"] == "false"


def test_workflow_run_request_is_the_only_mutation_and_uses_mock_mode(workflow) -> None:
    posts = workflow["dom"]["posts"]
    run_posts = [p for p in posts if p["path"] == "/api/eval/run"]
    assert len(run_posts) == 1 and run_posts[0]["status"] == 200, posts
    assert {p["path"] for p in posts} <= {"/api/eval/run", "/api/auth/mode"}, posts
    body = run_posts[0]["body"]
    assert body["mode"] == "mock"
    assert body["model_alias"] == workflow["model_id"]
    assert body["scenario_ids"] == [E2E_SCENARIO]
    assert body["suite_name"] == workflow["dom"]["typed"]["custom-suite-name-input"]
    assert body["no_critics"] is False


def test_workflow_live_run_survives_tab_switching(workflow) -> None:
    dom = workflow["dom"]
    assert dom["whileRunning"]["toured"] == ["models", "critic", "scenarios", "setup"]
    assert dom["whileRunning"]["runButtonDisabled"] is True, "the Run button must be locked while a run is live"
    assert workflow["payload"]["status"] == "COMPLETED", workflow["payload"].get("error")


def test_run_payload_reports_gemini_decision_1_system1_evaluation(workflow) -> None:
    payload = workflow["payload"]
    assert payload["system1_critic_model"] == C.SYSTEM1_MODEL_ID
    assert isinstance(payload.get("system1_evaluation"), dict) and payload["system1_evaluation"], "system1_evaluation missing"
    assert payload["execution_mode"] == "mock" and payload["gcp_project_id"] == E2E_PROJECT
    assert payload["model_alias"] == workflow["model_id"]
    rows = payload["test_results"]
    assert [r["scenario_id"] for r in rows] == [E2E_SCENARIO]
    assert rows[0]["system1_critic_model"] == C.SYSTEM1_MODEL_ID
    assert 1 <= rows[0]["system1_rubric_score"] <= 5
    assert isinstance(rows[0]["system1_evaluation"], dict) and rows[0]["system1_evaluation"]
    assert not JEV_RE.search(json.dumps(payload["report"])), "run.report still mentions Jev"


def test_results_tab_shows_the_report_section(workflow) -> None:
    results = workflow["dom"]["results"]
    assert results["tabs"]["selectedKeys"] == ["results"] and results["tabs"]["displayedPanels"] == ["panel-results"]
    assert results["reportShown"] is True
    assert results["emptyStateShown"] is False
    assert results["headers"] == C.REPORT_TABLE_COLUMNS
    assert len(results["rows"]) == len(workflow["payload"]["test_results"]) == 1
    for row in results["rows"]:
        assert sum(c["span"] for c in row) == len(results["headers"]), f"row cells do not line up with the header: {row}"


def test_report_table_renders_system1_rubric_score_from_payload(workflow) -> None:
    results, row = workflow["dom"]["results"], workflow["payload"]["test_results"][0]
    cell = _cell(results["rows"][0], _column(results, "System 1 (Decision 1)"))
    match = re.search(r"(?<![\d.])(\d(?:\.\d+)?)\s*/\s*5\b", cell)
    assert match, f"System 1 cell shows no 'N / 5' rubric score: {cell!r}"
    assert 1 <= float(match.group(1)) <= 5
    assert float(match.group(1)) == float(row["system1_rubric_score"]), f"cell {cell!r} vs payload {row['system1_rubric_score']}"
    assert any(row["scenario_id"] in c["text"] for c in results["rows"][0]), "the report row does not name its test"


def test_report_table_renders_system1_tokens_and_cost_from_payload(workflow) -> None:
    results, row = workflow["dom"]["results"], workflow["payload"]["test_results"][0]
    cell = _cell(results["rows"][0], _column(results, "System 1 Tok / Cost"))
    tokens = int(row.get("system1_tokens") or 0)
    cost = float(row.get("system1_cost_usd") or 0.0)
    assert _shows_int(cell, tokens), f"System 1 token cell {cell!r} does not show the payload value {tokens}"
    _assert_shows_usd(cell, cost, "System 1 cost cell")


def test_report_shows_system1_totals_from_payload(workflow) -> None:
    results, report = workflow["dom"]["results"], workflow["payload"]["report"]
    places = {
        "table footer": _cell(results["footer"][0], _column(results, "System 1 Tok / Cost")) if results["footer"] else "",
        "summary": results["summary"],
    }
    total_tokens, total_cost = int(report["total_system1_tokens"]), float(report["total_system1_cost_usd"])
    assert any(_shows_int(t, total_tokens) for t in places.values()), f"total_system1_tokens={total_tokens} not shown: {places}"
    assert any(_shows_usd(t, total_cost) for t in places.values()), f"total_system1_cost_usd={total_cost} not shown: {places}"


def test_system1_results_panel_renders_gemini_decision_1_breakdown(workflow) -> None:
    results, payload = workflow["dom"]["results"], workflow["payload"]
    evaluation = payload["test_results"][0]["system1_evaluation"]
    text = results["s1PanelText"]
    assert results["s1PanelShown"] is True
    assert C.SYSTEM1_SHORT_NAME in text
    assert E2E_SCENARIO in text
    assert re.search(rf"(?<![\d.]){int(evaluation['rubric_score'])}\s*/\s*5\b", text), text[:300]
    assert evaluation["rubric_rating"] in text
    reasoning = re.sub(r"\s+", " ", evaluation.get("reasoning") or "").strip()
    assert reasoning and reasoning in text, "the System 1 reasoning is not rendered"
    for check in evaluation.get("checks_evaluated") or []:
        assert check["name"] in text, f"check {check['name']!r} missing from the System 1 breakdown"
    if evaluation.get("grading_source") != "deterministic_fallback":
        assert not re.search(r"fallback", text, re.IGNORECASE), "fallback warning shown for a normally graded run"


def test_report_names_system1_and_average_rubric(workflow) -> None:
    results, report = workflow["dom"]["results"], workflow["payload"]["report"]
    report_text = f"{results['subtitle']} {results['summary']}"
    assert C.SYSTEM1_SHORT_NAME in report_text, report_text
    shown = [float(v) for v in re.findall(r"(\d+(?:\.\d+)?)\s*/\s*5(?![\d.])", report_text)]
    assert float(report["avg_system1_rubric_score"]) in shown, (
        f"report shows rubric scores {shown}, payload average is {report['avg_system1_rubric_score']}"
    )


def test_run_tab_telemetry_is_populated_from_payload(workflow) -> None:
    telemetry, payload = workflow["dom"]["results"]["telemetry"], workflow["payload"]
    phase_ms = float(payload["timing"]["phase_timings_ms"]["system1_evaluation"])
    shown_ms = re.fullmatch(r"(\d+(?:\.\d+)?)\s*ms", telemetry["ms"] or "")
    assert shown_ms, f"System 1 phase timer shows {telemetry['ms']!r}"
    assert abs(float(shown_ms.group(1)) - phase_ms) <= 1.0, f"System 1 timer shows {telemetry['ms']!r}, payload has {phase_ms} ms"
    s1_tokens = int(payload["token_usage"]["system1"]["total_tokens"])
    assert _digits(telemetry["tokens"]) == str(s1_tokens), f"System 1 token stat shows {telemetry['tokens']!r}, payload has {s1_tokens}"
    assert re.fullmatch(r"\d+(\.\d+)?%", telemetry["bar"] or ""), f"System 1 phase bar width is {telemetry['bar']!r}"


def test_completed_run_marks_run_and_results_tabs_complete(workflow) -> None:
    flags = workflow["dom"]["flagsAfter"]
    assert flags["run"] == "true" and flags["results"] == "true", flags
    assert workflow["dom"]["exportShown"] is True, "the Repo Inserter section must be offered after a completed run"


def test_form_inputs_entered_before_the_run_are_intact_afterwards(workflow) -> None:
    dom = workflow["dom"]
    assert dom["formAfter"] == dom["typed"]
    assert dom["results"]["execMode"] == "mock"


def test_rendered_results_never_mention_jev(workflow) -> None:
    assert not workflow["dom"]["results"]["jev"], "\n".join(workflow["dom"]["results"]["jev"])


def test_csv_export_matches_the_run_payload(workflow) -> None:
    run: DomRun = workflow["run"]
    assert workflow["dom"]["results"]["exportFound"], "no CSV export control in the Results & Export panel"
    downloads = [d for d in run.downloads if (d.get("filename") or "").endswith(".csv")]
    assert len(downloads) == 1, run.downloads
    rows = list(csv.DictReader(io.StringIO(downloads[0]["text"])))
    payload_row = workflow["payload"]["test_results"][0]
    assert len(rows) == 1
    missing = [c for c in C.CSV_SYSTEM1_COLUMNS if c not in rows[0]]
    assert not missing, f"CSV export lacks System 1 columns: {missing}"
    assert rows[0]["scenario_id"] == payload_row["scenario_id"]
    assert rows[0]["system1_critic_model"] == C.SYSTEM1_MODEL_ID
    assert float(rows[0]["system1_rubric_score"]) == float(payload_row["system1_rubric_score"])
    assert rows[0]["system1_grading_source"] == payload_row["system1_grading_source"]
    assert int(rows[0]["system1_tokens"] or 0) == int(payload_row.get("system1_tokens") or 0)
