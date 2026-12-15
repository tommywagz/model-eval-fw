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

"""Reusable JavaScript snippets for DOM-harness scenarios (prepended to scenario scripts).

Each snippet only *reads* the DOM or performs real user-level interactions
through the harness helper ``h``; assertions always happen on the Python side.

Test-support code only; NOT part of the application.
"""

from __future__ import annotations

# jevScan(): every attribute value / text node that still mentions "Jev" as a word.
JEV_SCAN_JS = r"""
function jevScan() {
  const re = /(?<![A-Za-z_])jev(?![A-Za-z_])/i;
  const hits = [];
  for (const el of document.querySelectorAll('*')) {
    if (el.localName === 'script' || el.localName === 'style') continue;
    for (const name of el.getAttributeNames()) {
      const v = el.getAttribute(name);
      if (re.test(v)) hits.push(`<${el.localName}${el.id ? '#' + el.id : ''} ${name}="${v.slice(0, 80)}">`);
    }
    for (const n of el.childNodes) {
      if (n.nodeType === 3 && re.test(n.data)) hits.push(`text in <${el.localName}${el.id ? '#' + el.id : ''}>: ${n.data.trim().slice(0, 80)}`);
    }
  }
  return hits;
}
"""

# navControl('prev'|'next'): the step-footer control of the currently visible tab panel.
NAV_HELPERS_JS = r"""
function navControl(direction) {
  const word = direction === 'prev' ? 'Previous' : 'Next';
  const panel = h.$$('[role="tabpanel"]').find((p) => !p.hasAttribute('hidden'));
  if (!panel) throw new Error('no visible tabpanel');
  const clickable = Array.from(panel.querySelectorAll('button, a, [role="button"]'));
  let found = clickable.filter((e) => e.classList.contains('tab-nav-' + direction) || e.getAttribute('data-nav') === direction);
  if (!found.length) found = clickable.filter((e) => new RegExp('\\b' + word + '\\b').test(e.textContent));
  if (!found.length) throw new Error(`no ${word} control in #${panel.id}`);
  return found[found.length - 1];
}
"""

# waitForRunToFinish(timeoutMs): resolves once a /api/runs/<id> poll succeeded and the Run button is enabled again.
RUN_HELPERS_JS = r"""
async function waitForRunToFinish(timeoutMs) {
  await h.waitFor(
    () => h.fetchLog.some((f) => f.path && f.path.startsWith('/api/runs/') && f.status === 200) && !h.el('run-eval-btn').disabled,
    {
      message: 'the evaluation run to finish (run button re-enabled after a successful /api/runs poll)',
      timeoutMs,
      intervalMs: 50,
      describe: () => JSON.stringify(h.fetchLog.slice(-3)) + ' appErrors=' + JSON.stringify(h.report.appErrors),
    }
  );
  await h.settle();
}
function runIdFromFetchLog() {
  const poll = h.fetchLog.find((f) => f.path && f.path.startsWith('/api/runs/'));
  return poll ? decodeURIComponent(poll.path.slice('/api/runs/'.length).split('?')[0]) : null;
}
"""

# resultsSnapshot(system1PanelId): everything the Results & Export / Run & Telemetry tabs render for a run.
# Also clicks the CSV export control (the download is captured by the harness, nothing touches the disk).
RESULTS_SNAPSHOT_JS = r"""
function resultsSnapshot(system1PanelId) {
  const tbody = h.el('eval-report-tbody');
  const table = tbody.closest('table');
  const cells = (tr) => Array.from(tr.children).map((td) => ({ text: h.norm(td.textContent), span: Number(td.getAttribute('colspan') || 1) }));
  const exportBtn = h.$$('#panel-results button').find((b) => /csv/i.test(b.textContent) || /Csv/.test(b.getAttribute('onclick') || ''));
  if (exportBtn) exportBtn.click();
  const s1Panel = h.el(system1PanelId);
  const checked = h.$('input[name="exec-mode"]:checked');
  return {
    tabs: h.tabs(),
    reportShown: h.isDisplayed('eval-report-section'),
    emptyStateShown: h.maybe('results-empty-state') ? h.isDisplayed('results-empty-state') : false,
    headers: Array.from(table.querySelectorAll('thead th')).map((th) => h.norm(th.textContent)),
    rows: Array.from(tbody.children).map(cells),
    footer: Array.from(h.el('eval-report-tfoot').children).map(cells),
    statusBadge: h.text('eval-report-status-badge'),
    summary: h.text('eval-report-summary'),
    subtitle: h.text('eval-report-subtitle'),
    warnings: h.text('eval-report-warnings'),
    warningsShown: h.isDisplayed('eval-report-warnings'),
    s1PanelShown: h.isDisplayed(s1Panel),
    s1PanelText: h.norm(s1Panel.textContent),
    s1Links: Array.from(s1Panel.querySelectorAll('a[href]')).map((a) => a.getAttribute('href')),
    telemetry: {
      ms: h.text('timing-system1-ms'),
      tokens: h.text('stat-system1-tokens'),
      bar: h.el('bar-system1').style.width,
      totalTokens: h.text('stat-total-tokens'),
      timerBadge: h.text('timer-status-badge'),
    },
    execMode: checked ? checked.value : null,
    exportFound: Boolean(exportBtn),
    jev: jevScan(),
  };
}
"""
