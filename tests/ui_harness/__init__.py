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

"""Python wrapper around the dependency-free Node DOM harness (``harness.js``).

Usage from a test::

    from ui_harness import run_dom

    run = run_dom("h.click('#tab-models'); return h.tabs();")
    assert run.result["selectedKeys"] == ["models"]

``run_dom`` boots the REAL ``index.html`` + ``app.js`` inside a Node ``vm``
context with a DOM shim, runs the scenario (an async JS function body that
receives the helper object ``h``) and returns the single JSON result object the
harness prints.  Uncaught errors / unhandled rejections raised by application
code are captured and - by default - fail the calling test.

Test-support code only; NOT part of the application.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]
STATIC_DIR = REPO_ROOT / "src" / "devbench" / "ui" / "web" / "static"
HARNESS_JS = Path(__file__).resolve().with_name("harness.js")

_NODE_FALLBACKS = ("/opt/homebrew/bin/node", "/usr/local/bin/node", "/usr/bin/node")


class HarnessFailure(RuntimeError):
    """The harness infrastructure itself failed (not an application defect)."""


def find_node() -> Optional[str]:
    """Locate a Node.js binary (``shutil.which`` first, then common install paths)."""
    found = shutil.which("node")
    if found:
        return found
    for candidate in _NODE_FALLBACKS:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def require_node() -> str:
    """Return the node binary or ``pytest.skip`` the calling test with a clear reason."""
    node = find_node()
    if node is None:
        import pytest

        pytest.skip("Node.js is not installed (shutil.which('node') is None): DOM-harness UI tests need node")
    return node  # type: ignore[return-value]


@dataclass
class DomRun:
    """Result of one harness invocation."""

    raw: Dict[str, Any]

    @property
    def result(self) -> Any:
        return self.raw.get("result")

    @property
    def app_errors(self) -> List[Dict[str, Any]]:
        return self.raw.get("appErrors") or []

    @property
    def scenario_error(self) -> Optional[Dict[str, Any]]:
        return self.raw.get("scenarioError")

    @property
    def fetches(self) -> List[Dict[str, Any]]:
        return self.raw.get("fetches") or []

    @property
    def dialogs(self) -> List[Dict[str, Any]]:
        return self.raw.get("dialogs") or []

    @property
    def downloads(self) -> List[Dict[str, Any]]:
        return self.raw.get("downloads") or []

    @property
    def console(self) -> List[Dict[str, Any]]:
        return self.raw.get("console") or []

    @property
    def console_errors(self) -> List[str]:
        return [c["message"] for c in self.console if c.get("level") == "error"]

    @property
    def blocked_fetches(self) -> List[Dict[str, Any]]:
        return [f for f in self.fetches if f.get("blocked")]

    @property
    def unmatched_fetches(self) -> List[Dict[str, Any]]:
        return [f for f in self.fetches if f.get("unmatched")]

    def describe_app_errors(self) -> str:
        lines = []
        for err in self.app_errors:
            lines.append(f"[{err.get('kind')} @ {err.get('where')}] {err.get('name') or 'Error'}: {err.get('message')}")
            if err.get("stack"):
                lines.append("    " + "\n    ".join(str(err["stack"]).splitlines()[:6]))
        return "\n".join(lines)

    def assert_no_app_errors(self) -> None:
        assert not self.app_errors, (
            "Uncaught error(s) / unhandled rejection(s) were raised by application code (app.js):\n"
            + self.describe_app_errors()
        )


def run_dom(
    script: str = "return null;",
    *,
    hash: str = "",  # noqa: A002 - mirrors location.hash
    session_storage: Optional[Dict[str, str]] = None,
    local_storage: Optional[Dict[str, str]] = None,
    fixtures: Optional[Dict[str, Any]] = None,
    base_url: Optional[str] = None,
    args: Any = None,
    timeout: float = 60.0,
    run_scripts: bool = True,
    auto_init: bool = True,
    allow_post: Optional[List[str]] = None,
    static_dir: Optional[Path] = None,
    check: bool = True,
) -> DomRun:
    """Run a UI scenario against the real static bundle inside the Node DOM harness.

    * ``base_url`` given  -> proxy mode: relative ``/api/...`` fetches go to that local server
      (``http://127.0.0.1:<port>`` only).
    * otherwise           -> canned mode: ``fixtures`` (default: :func:`ui_harness.fixtures.default_fixtures`).
    * ``check=True``      -> scenario failures and uncaught application errors raise ``AssertionError``.
    """
    node = require_node()
    if hash and not hash.startswith("#"):
        hash = "#" + hash
    if base_url is not None:
        mode = "proxy"
        page_url = base_url.rstrip("/") + "/" + hash
    else:
        mode = "canned"
        page_url = "http://127.0.0.1/" + hash
        if fixtures is None:
            from .fixtures import default_fixtures

            fixtures = default_fixtures()
    cfg = {
        "staticDir": str(static_dir or STATIC_DIR),
        "url": page_url,
        "sessionStorage": session_storage or {},
        "localStorage": local_storage or {},
        "mode": mode,
        "baseUrl": base_url,
        "fixtures": fixtures or {},
        "allowPost": allow_post or [],
        "runScripts": run_scripts,
        "autoInit": auto_init,
        "script": script,
        "args": args,
        "timeoutMs": int(timeout * 1000),
    }
    env = {k: v for k, v in os.environ.items() if k.upper() not in {
        "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NODE_USE_ENV_PROXY", "NODE_OPTIONS",
    }}
    env["NO_PROXY"] = "127.0.0.1,localhost"
    # deterministic number formatting (toLocaleString) regardless of the developer locale
    env["LANG"] = "en_US.UTF-8"
    env["LC_ALL"] = "en_US.UTF-8"
    try:
        proc = subprocess.run(
            [node, str(HARNESS_JS)],
            input=json.dumps(cfg),
            capture_output=True,
            text=True,
            timeout=timeout + 20.0,
            env=env,
            cwd=str(HARNESS_JS.parent),
        )
    except subprocess.TimeoutExpired as exc:  # pragma: no cover - watchdog inside node fires first
        raise HarnessFailure(f"node harness did not exit within {timeout + 20.0:.0f}s") from exc

    payload: Optional[Dict[str, Any]] = None
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                payload = None
            break
    if payload is None:
        raise HarnessFailure(
            f"node harness produced no JSON result (exit code {proc.returncode}).\n"
            f"stdout: {proc.stdout[-2000:]}\nstderr: {proc.stderr[-4000:]}"
        )
    run = DomRun(payload)
    if payload.get("harnessError"):
        err = payload["harnessError"]
        raise HarnessFailure(
            f"node harness error: {err.get('message')}\n{err.get('stack') or ''}\n"
            f"pending fetches: {err.get('pendingFetches')}\napp errors so far:\n{run.describe_app_errors()}"
        )
    if check:
        if run.scenario_error:
            err = run.scenario_error
            raise AssertionError(
                f"UI scenario could not be completed: {err.get('message')}\n{err.get('stack') or ''}\n"
                + (f"application errors:\n{run.describe_app_errors()}" if run.app_errors else "")
            )
        run.assert_no_app_errors()
    return run


__all__ = [
    "DomRun",
    "HARNESS_JS",
    "HarnessFailure",
    "REPO_ROOT",
    "STATIC_DIR",
    "find_node",
    "require_node",
    "run_dom",
]
