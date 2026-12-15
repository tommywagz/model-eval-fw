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

"""The GCP Console tabbed-UI contract, as plain data shared by the UI test modules.

Source of truth:
  * skill   ``jobs/skills/gcp-console-tabbed-ui/SKILL.md``
  * handoff ``jobs/handoff/frontend_to_tester/handoff.json`` (DOM map)
  * handoff ``jobs/handoff/system1_to_frontend/handoff.json`` (System 1 API contract)

The values are copied here on purpose (the ``jobs/`` tree is not part of every
checkout), so the tests assert against the CONTRACT - never against whatever
the application currently happens to do.

Test-support code only; NOT part of the application.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

# --- Skill section 2: tab table -------------------------------------------------
# (key, label, mapped section ids from the skill table)
TAB_TABLE: List[Tuple[str, str, Tuple[str, ...]]] = [
    ("setup", "Initial Setup", ("gcp-config-panel",)),
    ("models", "Model Selection", ("section-select-models",)),
    ("harness", "Harness & Skills", ("section-select-harness", "section-attach-skills")),
    ("critic", "Critic Selection", ("section-select-critic",)),
    ("scenarios", "Scenario Suite", ("section-use-case-suite",)),
    ("run", "Run & Telemetry", ("section-run-eval",)),
    ("results", "Results & Export", ("eval-report-section", "repo-export-section")),
]
TAB_KEYS: List[str] = [key for key, _label, _sections in TAB_TABLE]
TAB_LABELS: Dict[str, str] = {key: label for key, label, _sections in TAB_TABLE}
TABLIST_ARIA_LABEL = "Evaluation Studio Workflow"
ACTIVE_TAB_STORAGE_KEY = "devbench_active_tab"  # handoff: sessionStorage['devbench_active_tab']

# section id -> tab key (skill table + the extra mapped sections named by the frontend handoff)
SECTION_TO_TAB: Dict[str, str] = {
    section: key for key, _label, sections in TAB_TABLE for section in sections
}
HANDOFF_EXTRA_SECTIONS: Dict[str, str] = {
    "system1-critic-card": "critic",
    "results-container": "results",
    "system1-results-panel": "results",
}
STATUS_INDICATOR_IDS: Dict[str, str] = {key: f"tab-status-{key}" for key in TAB_KEYS}

# --- Skill section 2.6 / handoff: removed scroll-spy ---------------------------------
SCROLL_SPY_IDS = ["quick-nav-dock", "dot-top"] + [f"dot-{i}" for i in range(7)]
SCROLL_SPY_CLASSES = ["quick-nav-dock", "nav-step-dot"]
SCROLL_SPY_FUNCTION = "initQuickNavScrollSpy"

# --- Skill section 1: design tokens ----------------------------------------------------
# contract name -> value that must be declared as a custom property in :root
DESIGN_TOKEN_VALUES: Dict[str, str] = {
    "primary brand blue": "#1a73e8",
    "primary blue hover": "#1557b0",
    "primary blue active tint": "#e8f0fe",
    "canvas background": "#f8f9fa",
    "card / panel surface": "#ffffff",
    "hairline border": "#dadce0",
    "text primary": "#202124",
    "text secondary": "#5f6368",
    "text muted / disabled": "#80868b",
    "semantic success": "#1e8e3e",
    "semantic warning": "#f9ab00",
    "semantic error": "#d93025",
    "top app bar height": "48px",
}
# handoff `gcp_console_design_tokens_and_classes.css_tokens`
HANDOFF_CSS_TOKENS: Dict[str, str] = {
    "--gcp-blue": "#1a73e8",
    "--google-blue": "#1a73e8",
    "--gcp-blue-hover": "#1557b0",
    "--gcp-blue-soft": "#e8f0fe",
    "--bg-primary": "#f8f9fa",
    "--bg-secondary": "#ffffff",
    "--bg-tertiary": "#f1f3f4",
    "--border-color": "#dadce0",
    "--text-primary": "#202124",
    "--text-secondary": "#5f6368",
    "--text-muted": "#80868b",
    "--google-green": "#1e8e3e",
    "--google-green-soft": "#e6f4ea",
    "--google-yellow": "#f9ab00",
    "--google-yellow-soft": "#fef7e0",
    "--google-red": "#d93025",
    "--google-red-soft": "#fce8e6",
    "--gcp-topbar-height": "48px",
    "--gcp-rail-width": "280px",
}
UI_FONT_STACK = ["Google Sans", "Roboto", "-apple-system", "BlinkMacSystemFont", "Segoe UI", "sans-serif"]
MONO_FONT_STACK = ["Roboto Mono", "ui-monospace", "SFMono-Regular", "Menlo", "monospace"]

BRAND_BLUE = "#1a73e8"
HAIRLINE = "#dadce0"
SURFACE_WHITE = "#ffffff"
CANVAS = "#f8f9fa"
TEXT_PRIMARY = "#202124"
TABLE_HEADER_BG = "#f1f3f4"
TABLE_DIVIDER = "#e0e0e0"
INFO_SURFACE = "#e8f0fe"

# --- Gemini Decision 1 (System 1) branding ------------------------------------------------
SYSTEM1_MODEL_ID = "gemini-decision-1"
SYSTEM1_DISPLAY_NAME = "Gemini Decision 1 (Vertex AI)"
SYSTEM1_SHORT_NAME = "Gemini Decision 1"
SYSTEM1_PROVIDER = "vertex_genai"
SYSTEM1_BADGE_ID = "gemini-decision-1-logo-badge"
LEGACY_JEV_BADGE_ID = "jev-logo-badge"
SYSTEM1_CARD_ID = "system1-critic-card"
SYSTEM1_CARD_FIELDS = [
    "system1-critic-name",
    "system1-always-on-badge",
    "system1-model-id",
    "system1-project-label",
    "system1-location-label",
    "system1-invariance-label",
    "system1-pricing-label",
]
SYSTEM2_NONE_LABEL = "No System 2 Panel (Gemini Decision 1 Only)"
SYSTEM1_RESULTS_PANEL_ID = "system1-results-panel"
TELEMETRY_SYSTEM1_IDS = ["timing-system1-ms", "bar-system1", "stat-system1-tokens"]
REPORT_TABLE_COLUMNS = [
    "#",
    "Test",
    "Type",
    "Result",
    "System 1 (Decision 1)",
    "System 2 Critics",
    "Harbor Tasks",
    "Time (wall)",
    "Input Tok",
    "Output Tok",
    "System 1 Tok / Cost",
    "Critic Tok",
    "MIQ Cost",
    "Total Cost",
]
CSV_SYSTEM1_COLUMNS = [
    "system1_critic_model",
    "system1_rubric_score",
    "system1_rubric_rating",
    "system1_normalized_score",
    "system1_grading_source",
    "system1_tokens",
    "system1_cost_usd",
]

# --- Skill section 3: DOM ID preservation ------------------------------------------------
# Every form control / button id of the pre-overhaul studio (main @ 48c0f55) and the legacy
# section that contained it (None = lived outside the workflow sections: header, sidebar, modal).
LEGACY_CONTROL_IDS: Dict[str, Optional[str]] = {
    "gcp-status-pill": None,
    "sidebar-gcp-project": None,
    "sidebar-gcp-location": None,
    "key-input-gemini": None,
    "key-input-anthropic": None,
    "key-input-openai": None,
    "save-api-keys-btn": None,
    "gcp-project-input": "gcp-config-panel",
    "gcp-location-select": "gcp-config-panel",
    "save-gcp-config-btn": "gcp-config-panel",
    "gcp-verify-partner-toggle": "gcp-config-panel",
    "toggle-miq-collapse-btn": "gcp-config-panel",
    "miq-page-size-select": "gcp-config-panel",
    "custom-model-type-select": "gcp-config-panel",
    "custom-endpoint-id-input": "gcp-config-panel",
    "custom-model-name-input": "gcp-config-panel",
    "add-custom-model-btn": "gcp-config-panel",
    "enabled-models-dropdown": "section-select-models",
    "refresh-harnesses-btn": "section-select-harness",
    "harbor-sandbox-toggle": "section-select-harness",
    "harbor-env-select": "section-select-harness",
    "additional-harnesses-dropdown": "section-select-harness",
    "custom-harness-name": "section-select-harness",
    "custom-harness-binary": "section-select-harness",
    "custom-harness-command": "section-select-harness",
    "register-harness-btn": "section-select-harness",
    "refresh-skills-btn": "section-attach-skills",
    "select-all-skills-btn": "section-attach-skills",
    "clear-skills-btn": "section-attach-skills",
    "skills-filter-input": "section-attach-skills",
    "custom-skill-path-input": "section-attach-skills",
    "load-skill-path-btn": "section-attach-skills",
    "custom-skill-name-input": "section-attach-skills",
    "custom-skill-file-input": "section-attach-skills",
    "custom-skill-desc-input": "section-attach-skills",
    "custom-skill-content-input": "section-attach-skills",
    "add-inline-skill-btn": "section-attach-skills",
    "compare-skills-toggle": "section-attach-skills",
    "critic-location-select": "section-select-critic",
    "critic-models-dropdown": "section-select-critic",
    "tab-presets-btn": "section-use-case-suite",
    "tab-custom-btn": "section-use-case-suite",
    "preset-scenario-select": "section-use-case-suite",
    "add-preset-to-suite-btn": "section-use-case-suite",
    "select-all-standard-btn": "section-use-case-suite",
    "clear-standard-btn": "section-use-case-suite",
    "custom-scenario-title-input": "section-use-case-suite",
    "scenario-prompt-input": "section-use-case-suite",
    "generate-suite-btn": "section-use-case-suite",
    "custom-suite-name-input": "section-use-case-suite",
    "clear-custom-suite-btn": "section-use-case-suite",
    "save-custom-suite-btn": "section-use-case-suite",
    "run-eval-btn": "section-run-eval",
    "repo-address-input": "repo-export-section",
    "repo-branch-input": "repo-export-section",
    "repo-subpath-input": "repo-export-section",
    "insert-repo-btn": "repo-export-section",
    "modal-reverify-btn": None,
}
