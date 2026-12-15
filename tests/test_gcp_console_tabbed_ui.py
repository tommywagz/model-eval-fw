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

"""Contract tests for the GCP Console tabbed Evaluation Studio UI.

Source of truth (NOT the implementation):
  * ``jobs/skills/gcp-console-tabbed-ui/SKILL.md``                (design system + tab UX contract)
  * ``jobs/handoff/frontend_to_tester/handoff.json``              (DOM map from the Frontend agent)
  * ``jobs/handoff/system1_to_frontend/handoff.json``             (System 1 / Gemini Decision 1 contract)

Part 1 parses ``index.html`` / ``styles.css`` / ``app.js`` statically (stdlib only, no server).
Part 2 drives the REAL ``index.html`` + ``app.js`` inside the dependency-free Node DOM harness
(``tests/ui_harness``) with canned ``/api/*`` fixtures; those tests skip when Node is missing.

Everything is hermetic: no network, no live GCP, no fixed sleeps.
"""

from __future__ import annotations

import csv
import io
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest

_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))

from ui_harness import STATIC_DIR, DomRun, require_node, run_dom  # noqa: E402
from ui_harness import contract as C  # noqa: E402
from ui_harness import fixtures as fx  # noqa: E402
from ui_harness.snippets import (  # noqa: E402
    JEV_SCAN_JS,
    NAV_HELPERS_JS,
    RESULTS_SNAPSHOT_JS,
    RUN_HELPERS_JS,
)
from ui_harness.static_parse import (  # noqa: E402
    Element,
    js_lex,
    js_strip_comments,
    normalize_color,
    normalize_selector,
    parse_css,
    parse_html,
    resolve_css_vars,
    root_custom_properties,
    strip_css_comments,
)

INDEX_HTML = STATIC_DIR / "index.html"
STYLES_CSS = STATIC_DIR / "styles.css"
APP_JS = STATIC_DIR / "app.js"

# "Jev" as a word of its own (so the deprecated `jev_evaluation` API alias is not flagged).
JEV_RE = re.compile(r"(?<![A-Za-z_])jev(?![A-Za-z_])", re.IGNORECASE)
SCROLL_SPY_TOKEN_RE = re.compile(r"(?<![\w-])(?:quick-nav-dock|nav-step-dot|dot-top|dot-[0-6])(?![\w-])")


# ============================================================================
# Shared static fixtures / helpers
# ============================================================================


@pytest.fixture(scope="module")
def html_text() -> str:
    return INDEX_HTML.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def doc(html_text: str) -> Element:
    return parse_html(html_text)


@pytest.fixture(scope="module")
def css_text() -> str:
    return STYLES_CSS.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def css_rules(css_text: str):
    return parse_css(css_text)


@pytest.fixture(scope="module")
def root_vars(css_rules) -> Dict[str, str]:
    return root_custom_properties(css_rules)


@pytest.fixture(scope="module")
def js_text() -> str:
    return APP_JS.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def js_tokens(js_text: str):
    return js_lex(js_text)


def _tabs(doc: Element) -> List[Element]:
    return doc.by_attr("role", "tab")


def _panels(doc: Element) -> List[Element]:
    return doc.by_attr("role", "tabpanel")


def _panel_of(el: Element) -> Optional[Element]:
    return el.closest(lambda e: e.get("role") == "tabpanel")


def _accessible_text(el: Element) -> str:
    """Text content without ``aria-hidden="true"`` subtrees (what assistive tech announces)."""
    parts: List[str] = []

    def walk(node: Element) -> None:
        for child in node.children:
            if isinstance(child, str):
                parts.append(child)
            elif child.get("aria-hidden") != "true" and child.tag not in ("script", "style"):
                walk(child)

    walk(el)
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def _nav_controls(panel: Element, direction: str) -> List[Element]:
    """Footer step controls of a panel: handoff classes / data-nav first, visible label as fallback."""
    word = "Previous" if direction == "prev" else "Next"
    clickable = panel.find_all(lambda e: e.tag in ("button", "a") or e.get("role") == "button")
    structured = [e for e in clickable if f"tab-nav-{direction}" in e.classes or e.get("data-nav") == direction]
    if structured:
        return structured
    return [e for e in clickable if re.search(rf"\b{word}\b", e.text)]


def _document_order(doc: Element) -> Dict[int, int]:
    return {id(el): idx for idx, el in enumerate(doc.iter())}


def _digits(text: Any) -> str:
    """Digits only - makes integer comparisons independent of thousands separators."""
    return re.sub(r"\D", "", str(text))


def _shows_int(text: str, number: int) -> bool:
    """``text`` shows ``number`` as a standalone integer (with or without thousands separators)."""
    spellings = {str(number), f"{number:,}"}
    return any(re.search(rf"(?<![\d.,]){re.escape(sp)}(?![\d]|[.,]\d)", text) for sp in spellings)


def _assert_shows_usd(text: str, expected: float, what: str) -> None:
    """``text`` shows ``expected`` as a ``$`` amount, at whatever precision the UI renders."""
    amounts = re.findall(r"\$\s*(\d+(?:\.(\d+))?)", text)
    assert amounts, f"{what}: no $ amount rendered in {text!r}"
    for shown, decimals in amounts:
        if abs(float(shown) - expected) <= 0.5 * 10 ** -len(decimals) + 1e-12:
            return
    raise AssertionError(f"{what}: {text!r} does not show ${expected:.6f}")


# ============================================================================
# PART 1 - STATIC CONTRACT
# ============================================================================

# ---- 1.1 Tablist ----------------------------------------------------------------


def test_exactly_one_tablist_with_contract_aria_label(doc: Element) -> None:
    tablists = doc.by_attr("role", "tablist")
    assert len(tablists) == 1, f"expected exactly one role=tablist, found {len(tablists)}"
    assert tablists[0].get("aria-label") == C.TABLIST_ARIA_LABEL


def test_tablist_owns_exactly_seven_tabs_in_contract_order(doc: Element) -> None:
    tablists = doc.by_attr("role", "tablist")
    assert tablists, "no role=tablist in index.html"
    tabs = _tabs(doc)
    assert [t.get("data-tab") for t in tabs] == C.TAB_KEYS
    outside = [t.id for t in tabs if not tablists[0].contains(t)]
    assert not outside, f"role=tab elements outside the tablist: {outside}"


@pytest.mark.parametrize("index,key", list(enumerate(C.TAB_KEYS)))
def test_tab_carries_contract_aria_attributes_and_label(doc: Element, index: int, key: str) -> None:
    tab = doc.by_id(f"tab-{key}")
    assert tab is not None, f"missing element id=tab-{key}"
    assert tab.get("role") == "tab"
    assert tab.get("data-tab") == key
    assert tab.get("aria-controls") == f"panel-{key}"
    assert tab.get("aria-selected") in ("true", "false"), f"aria-selected={tab.get('aria-selected')!r}"
    assert _accessible_text(tab) == C.TAB_LABELS[key], "tab label (accessible text) must be the contract label"
    tabs = _tabs(doc)
    assert index < len(tabs) and tabs[index] is tab, f"tab-{key} must be tab number {index + 1}"


def test_exactly_one_tab_is_selected_in_static_markup(doc: Element) -> None:
    selected = [t.id for t in _tabs(doc) if t.get("aria-selected") == "true"]
    assert len(selected) == 1, f"exactly one tab must have aria-selected=true, got {selected}"


# ---- 1.2 Panels -----------------------------------------------------------------


def test_exactly_seven_tabpanels_in_contract_order(doc: Element) -> None:
    assert [p.id for p in _panels(doc)] == [f"panel-{k}" for k in C.TAB_KEYS]


@pytest.mark.parametrize("key", C.TAB_KEYS)
def test_panel_carries_contract_aria_attributes(doc: Element, key: str) -> None:
    panel = doc.by_id(f"panel-{key}")
    assert panel is not None, f"missing element id=panel-{key}"
    assert panel.get("role") == "tabpanel"
    assert panel.get("aria-labelledby") == f"tab-{key}"


def test_aria_controls_and_labelledby_reference_each_other(doc: Element) -> None:
    problems: List[str] = []
    for tab in _tabs(doc):
        target = doc.by_id(tab.get("aria-controls") or "")
        if target is None:
            problems.append(f"{tab.id}: aria-controls={tab.get('aria-controls')!r} references no element")
        elif target.get("role") != "tabpanel":
            problems.append(f"{tab.id}: aria-controls target #{target.id} is not role=tabpanel")
        elif target.get("aria-labelledby") != tab.id:
            problems.append(f"{tab.id} controls #{target.id} but that panel is labelled by {target.get('aria-labelledby')!r}")
    for panel in _panels(doc):
        label = doc.by_id(panel.get("aria-labelledby") or "")
        if label is None:
            problems.append(f"{panel.id}: aria-labelledby={panel.get('aria-labelledby')!r} references no element")
        elif label.get("role") != "tab":
            problems.append(f"{panel.id}: aria-labelledby target #{label.id} is not role=tab")
        elif label.get("aria-controls") != panel.id:
            problems.append(f"{panel.id} is labelled by #{label.id} but that tab controls {label.get('aria-controls')!r}")
    assert not problems, "\n".join(problems)


def test_exactly_one_panel_is_visible_and_it_belongs_to_the_selected_tab(doc: Element) -> None:
    visible = [p.id for p in _panels(doc) if not p.has("hidden")]
    assert len(visible) == 1, f"exactly one tabpanel may omit `hidden` in the static markup, got {visible}"
    selected = [t for t in _tabs(doc) if t.get("aria-selected") == "true"]
    assert len(selected) == 1
    assert visible[0] == selected[0].get("aria-controls")


def test_only_the_visible_panel_carries_is_active(doc: Element) -> None:
    for panel in _panels(doc):
        if panel.has("hidden"):
            assert "is-active" not in panel.classes, f"{panel.id} is hidden but has .is-active"
        else:
            assert "is-active" in panel.classes, f"{panel.id} is the visible panel but lacks .is-active"


def test_tabpanels_are_not_nested(doc: Element) -> None:
    nested = [p.id for p in _panels(doc) if p.parent is not None and _panel_of(p.parent) is not None]
    assert not nested, f"tabpanels nested inside another tabpanel: {nested}"


# ---- 1.3 Section -> tab mapping ---------------------------------------------------

_SECTION_CASES = sorted({**C.SECTION_TO_TAB, **C.HANDOFF_EXTRA_SECTIONS}.items())


@pytest.mark.parametrize("section_id,key", _SECTION_CASES)
def test_mapped_section_lives_in_exactly_its_tab_panel(doc: Element, section_id: str, key: str) -> None:
    matches = doc.by_attr("id", section_id)
    assert len(matches) == 1, f"expected exactly one element id={section_id}, found {len(matches)}"
    panel = _panel_of(matches[0])
    assert panel is not None, f"#{section_id} is not inside any role=tabpanel"
    assert panel.id == f"panel-{key}", f"#{section_id} must live in panel-{key}, found in {panel.id}"


# ---- 1.4 Step footer controls -----------------------------------------------------


@pytest.mark.parametrize("key", C.TAB_KEYS)
def test_every_panel_has_previous_and_next_controls_at_the_bottom(doc: Element, key: str) -> None:
    panel = doc.by_id(f"panel-{key}")
    assert panel is not None
    order = _document_order(doc)
    sections = [doc.by_id(s) for s, k in C.SECTION_TO_TAB.items() if k == key]
    last_section_pos = max(order[id(s)] for s in sections if s is not None)
    for direction in ("prev", "next"):
        controls = _nav_controls(panel, direction)
        assert controls, f"panel-{key} has no {'Previous' if direction == 'prev' else 'Next'} step control"
        assert any(order[id(c)] > last_section_pos for c in controls), (
            f"panel-{key}: the {direction} control is not placed below the panel's mapped sections"
        )


def test_first_previous_and_last_next_are_disabled(doc: Element) -> None:
    first, last = doc.by_id(f"panel-{C.TAB_KEYS[0]}"), doc.by_id(f"panel-{C.TAB_KEYS[-1]}")
    assert first is not None and last is not None
    prev = _nav_controls(first, "prev")
    nxt = _nav_controls(last, "next")
    assert prev and all(c.has("disabled") for c in prev), "Previous on the first tab must be disabled"
    assert nxt and all(c.has("disabled") for c in nxt), "Next on the last tab must be disabled"


@pytest.mark.parametrize("key", C.TAB_KEYS)
def test_inner_step_controls_are_enabled_and_labelled(doc: Element, key: str) -> None:
    panel = doc.by_id(f"panel-{key}")
    assert panel is not None
    idx = C.TAB_KEYS.index(key)
    if idx > 0:
        prev = _nav_controls(panel, "prev")
        assert prev and not any(c.has("disabled") for c in prev), f"panel-{key}: Previous must be enabled"
        assert all(re.search(r"\bPrevious\b", c.text) for c in prev), [c.text for c in prev]
    if idx < len(C.TAB_KEYS) - 1:
        nxt = _nav_controls(panel, "next")
        assert nxt and not any(c.has("disabled") for c in nxt), f"panel-{key}: Next must be enabled"
        assert all(re.search(r"\bNext\b", c.text) for c in nxt), [c.text for c in nxt]


# ---- 1.5 Scroll-spy removal -------------------------------------------------------


def test_scroll_spy_elements_removed_from_index_html(doc: Element, html_text: str) -> None:
    by_id = [e.id for e in doc.iter() if e.id in C.SCROLL_SPY_IDS]
    by_class = [(e.tag, e.get("class")) for e in doc.iter() if set(e.classes) & set(C.SCROLL_SPY_CLASSES)]
    assert not by_id, f"legacy scroll-spy ids still in index.html: {by_id}"
    assert not by_class, f"legacy scroll-spy classes still in index.html: {by_class}"
    without_comments = re.sub(r"<!--.*?-->", "", html_text, flags=re.S)
    leftovers = sorted(set(SCROLL_SPY_TOKEN_RE.findall(without_comments)))
    assert not leftovers, f"legacy scroll-spy tokens referenced in index.html: {leftovers}"
    assert C.SCROLL_SPY_FUNCTION not in without_comments


def test_scroll_spy_selectors_removed_from_styles_css(css_rules) -> None:
    offenders = sorted({r.selector for r in css_rules if SCROLL_SPY_TOKEN_RE.search(r.selector)})
    assert not offenders, f"legacy scroll-spy selectors still in styles.css: {offenders}"


def test_scroll_spy_code_removed_from_app_js(js_text: str) -> None:
    code = js_strip_comments(js_text)
    leftovers = sorted(set(SCROLL_SPY_TOKEN_RE.findall(code)))
    assert not leftovers, f"legacy scroll-spy ids/classes still referenced by app.js: {leftovers}"
    assert C.SCROLL_SPY_FUNCTION not in code, f"{C.SCROLL_SPY_FUNCTION} must be removed from app.js"


# ---- 1.6 Unique ids ----------------------------------------------------------------


def test_no_duplicate_element_ids_in_index_html(doc: Element) -> None:
    seen: Dict[str, int] = {}
    for el in doc.iter():
        if el.id:
            seen[el.id] = seen.get(el.id, 0) + 1
    duplicates = {i: n for i, n in seen.items() if n > 1}
    assert not duplicates, f"duplicate element ids: {duplicates}"


# ---- 1.7 Jev removal / Gemini Decision 1 branding ----------------------------------


def test_no_jev_in_index_html_text_or_attributes(doc: Element) -> None:
    offenders: List[str] = []
    for el in doc.iter():
        for name, value in el.attrs.items():
            if JEV_RE.search(value) or JEV_RE.search(name):
                offenders.append(f"line {el.line}: <{el.tag} {name}={value[:80]!r}>")
    for text, parent in doc.iter_text():
        if parent.tag not in ("script", "style") and JEV_RE.search(text):
            offenders.append(f"line {parent.line}: text in <{parent.tag}>: {text.strip()[:80]!r}")
    assert not offenders, "Jev branding still present in index.html:\n" + "\n".join(offenders)


def test_no_jev_in_app_js_user_facing_strings(js_tokens) -> None:
    offenders = [
        f"app.js:{t.line}: {t.text.strip()[:90]!r}"
        for t in js_tokens
        if t.kind in ("string", "template") and JEV_RE.search(t.text)
    ]
    assert not offenders, "Jev branding still present in app.js string literals:\n" + "\n".join(offenders)


def test_no_jev_selectors_in_styles_css(css_rules) -> None:
    offenders = sorted({r.selector for r in css_rules if JEV_RE.search(r.selector)})
    assert not offenders, f"Jev badge styles still in styles.css: {offenders}"


def test_gemini_decision_1_badge_replaces_jev_badge(doc: Element, html_text: str, js_text: str, css_text: str) -> None:
    badge = doc.by_id(C.SYSTEM1_BADGE_ID)
    assert badge is not None, f"header badge #{C.SYSTEM1_BADGE_ID} is missing"
    assert C.SYSTEM1_SHORT_NAME in badge.text, f"badge must visibly name {C.SYSTEM1_SHORT_NAME!r}, shows {badge.text!r}"
    assert _panel_of(badge) is None, "the System 1 badge belongs to the header, not to a tab panel"
    assert doc.by_id(C.LEGACY_JEV_BADGE_ID) is None
    for name, source in (("index.html", html_text), ("app.js", js_text), ("styles.css", css_text)):
        assert C.LEGACY_JEV_BADGE_ID not in source, f"{C.LEGACY_JEV_BADGE_ID} still referenced in {name}"


def test_system1_critic_card_in_critic_panel(doc: Element) -> None:
    card = doc.by_id(C.SYSTEM1_CARD_ID)
    assert card is not None, f"#{C.SYSTEM1_CARD_ID} is missing"
    assert card.get("data-critic-model") == C.SYSTEM1_MODEL_ID
    panel = _panel_of(card)
    assert panel is not None and panel.id == "panel-critic"
    assert "Gemini Decision 1" in card.text and "Vertex AI" in card.text, card.text[:200]


@pytest.mark.parametrize("field_id", C.SYSTEM1_CARD_FIELDS)
def test_system1_critic_card_field_exists_inside_card(doc: Element, field_id: str) -> None:
    card = doc.by_id(C.SYSTEM1_CARD_ID)
    assert card is not None
    field = doc.by_id(field_id)
    assert field is not None, f"System 1 card field #{field_id} is missing"
    assert card.contains(field), f"#{field_id} must be inside #{C.SYSTEM1_CARD_ID}"


def test_none_critic_option_is_relabelled_in_markup_and_script(doc: Element, js_tokens) -> None:
    dropdown = doc.by_id("critic-models-dropdown")
    assert dropdown is not None
    none_options = [o for o in dropdown.by_tag("option") if o.get("value") == "none"]
    assert len(none_options) == 1, "System 2 critic dropdown must offer exactly one `none` option"
    assert none_options[0].text == C.SYSTEM2_NONE_LABEL
    literals = {t.text for t in js_tokens if t.kind in ("string", "template")}
    assert C.SYSTEM2_NONE_LABEL in literals, f"app.js critic options must name {C.SYSTEM2_NONE_LABEL!r}"


def test_results_panel_contains_system1_results_panel(doc: Element) -> None:
    panel = doc.by_id(C.SYSTEM1_RESULTS_PANEL_ID)
    assert panel is not None
    assert _panel_of(panel) is not None and _panel_of(panel).id == "panel-results"  # type: ignore[union-attr]


def _report_table(doc: Element) -> Element:
    tbody = doc.by_id("eval-report-tbody")
    assert tbody is not None, "#eval-report-tbody is missing"
    table = tbody.closest(lambda e: e.tag == "table")
    assert table is not None
    return table


def test_report_table_header_has_system1_columns(doc: Element) -> None:
    headers = [th.text for th in _report_table(doc).by_tag("th")]
    assert "System 1 (Decision 1)" in headers, headers
    assert "System 1 Tok / Cost" in headers, headers


def test_report_table_header_matches_handoff_column_list(doc: Element) -> None:
    headers = [th.text for th in _report_table(doc).by_tag("th")]
    assert headers == C.REPORT_TABLE_COLUMNS


@pytest.mark.parametrize("element_id", C.TELEMETRY_SYSTEM1_IDS)
def test_run_panel_has_system1_telemetry_element(doc: Element, element_id: str) -> None:
    el = doc.by_id(element_id)
    assert el is not None, f"telemetry element #{element_id} is missing"
    panel = _panel_of(el)
    assert panel is not None and panel.id == "panel-run", f"#{element_id} must live in the Run & Telemetry panel"


def test_system1_phase_timer_is_labelled_gemini_decision_1(doc: Element) -> None:
    ms = doc.by_id("timing-system1-ms")
    assert ms is not None and ms.parent is not None
    label = ms.parent.text
    assert "System 1" in label and "Gemini Decision 1" in label, f"phase label reads {label!r}"


# ---- 1.8 GCP design tokens (styles.css) ---------------------------------------------


@pytest.mark.parametrize("name,value", sorted(C.DESIGN_TOKEN_VALUES.items()))
def test_root_declares_contract_design_token_value(root_vars: Dict[str, str], name: str, value: str) -> None:
    declared = {normalize_color(resolve_css_vars(v, root_vars)) for v in root_vars.values()}
    assert normalize_color(value) in declared, f":root declares no custom property with the {name} value {value}"


@pytest.mark.parametrize("variable,value", sorted(C.HANDOFF_CSS_TOKENS.items()))
def test_handoff_named_css_token_has_contract_value(root_vars: Dict[str, str], variable: str, value: str) -> None:
    assert variable in root_vars, f":root does not declare {variable}"
    actual = normalize_color(resolve_css_vars(root_vars[variable], root_vars))
    assert actual == normalize_color(value), f"{variable} is {root_vars[variable]!r}, contract says {value}"


def _font_families(value: str) -> List[str]:
    return [part.strip().strip("\"'") for part in value.split(",") if part.strip()]


def _declared_font_stacks(css_rules, root_vars: Dict[str, str]) -> List[List[str]]:
    stacks: List[List[str]] = []
    for value in root_vars.values():
        if "," in value and ("serif" in value or "monospace" in value):
            stacks.append(_font_families(resolve_css_vars(value, root_vars)))
    for rule in css_rules:
        family = rule.declarations.get("font-family")
        if family:
            stacks.append(_font_families(resolve_css_vars(family, root_vars)))
    return stacks


def test_ui_font_stack_is_google_sans_then_roboto(css_rules, root_vars: Dict[str, str]) -> None:
    stacks = _declared_font_stacks(css_rules, root_vars)
    assert any(s[: len(C.UI_FONT_STACK)] == C.UI_FONT_STACK for s in stacks), (
        f"no font stack matches the contract UI font {C.UI_FONT_STACK}; declared: {sorted(set(map(tuple, stacks)))}"
    )
    used = [
        _font_families(resolve_css_vars(r.declarations["font-family"], root_vars))
        for r in css_rules
        if "font-family" in r.declarations
    ]
    assert any(s[:2] == C.UI_FONT_STACK[:2] for s in used), "the Google Sans / Roboto UI stack is declared but never applied"


def test_monospace_font_stack_is_roboto_mono(css_rules, root_vars: Dict[str, str]) -> None:
    stacks = _declared_font_stacks(css_rules, root_vars)
    assert any(s[: len(C.MONO_FONT_STACK)] == C.MONO_FONT_STACK for s in stacks), (
        f"no font stack matches the contract monospace font {C.MONO_FONT_STACK}"
    )


def test_hidden_tabpanel_rule_forces_display_none(css_rules) -> None:
    target = normalize_selector('[role="tabpanel"][hidden]')
    rules = [r for r in css_rules if not r.media and target in r.selectors]
    assert rules, 'styles.css has no `[role="tabpanel"][hidden]` rule'
    display = rules[-1].declarations.get("display", "")
    assert display.replace("!important", "").strip() == "none", f"display is {display!r}"


def test_styles_css_has_no_syntax_damage(css_text: str) -> None:
    stripped = strip_css_comments(css_text)
    assert stripped.count("{") == stripped.count("}"), "unbalanced braces in styles.css"


# ---- 1.9 DOM id / handler preservation -----------------------------------------------


def test_every_element_id_looked_up_by_app_js_exists(doc: Element, js_text: str, js_tokens) -> None:
    code = js_strip_comments(js_text)
    looked_up = sorted({m.group(2) for m in re.finditer(r"getElementById\(\s*([\"'])([^\"'`$]+)\1\s*\)", code)})
    assert len(looked_up) > 50, "sanity: expected app.js to look up many element ids"
    static_ids = {e.id for e in doc.iter() if e.id}
    literals = [t.text for t in js_tokens if t.kind in ("string", "template")]

    def created_dynamically(element_id: str) -> bool:
        quoted = re.escape(element_id)
        if any(re.search(rf"""\bid\s*=\s*["']{quoted}["']""", lit) for lit in literals):
            return True
        return bool(
            re.search(rf"""\.id\s*=\s*["']{quoted}["']""", code)
            or re.search(rf"""setAttribute\(\s*["']id["']\s*,\s*["']{quoted}["']""", code)
        )

    missing = [i for i in looked_up if i not in static_ids and not created_dynamically(i)]
    assert not missing, f"app.js looks up element ids that exist neither in index.html nor in generated markup: {missing}"


def test_legacy_form_control_and_button_ids_are_preserved(doc: Element) -> None:
    missing = [i for i in C.LEGACY_CONTROL_IDS if doc.by_id(i) is None]
    assert not missing, f"pre-overhaul control ids were dropped from index.html: {missing}"


@pytest.mark.parametrize(
    "control_id,legacy_section",
    sorted((i, s) for i, s in C.LEGACY_CONTROL_IDS.items() if s is not None),
)
def test_legacy_control_stays_inside_its_section_tab_panel(doc: Element, control_id: str, legacy_section: str) -> None:
    control = doc.by_id(control_id)
    assert control is not None, f"#{control_id} is missing"
    expected_panel = f"panel-{C.SECTION_TO_TAB[legacy_section]}"
    panel = _panel_of(control)
    assert panel is not None and panel.id == expected_panel, (
        f"#{control_id} (legacy section #{legacy_section}) must live in {expected_panel}, "
        f"found in {panel.id if panel is not None else 'no tabpanel'}"
    )


# ---- 1.10 app.js contract --------------------------------------------------------------


def test_app_js_passes_node_syntax_check() -> None:
    node = require_node()
    proc = subprocess.run([node, "--check", str(APP_JS)], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, f"`node --check app.js` failed:\n{proc.stderr}"


def test_app_js_declares_the_seven_tabs_in_contract_order(js_text: str) -> None:
    code = js_strip_comments(js_text)
    array = r"\[\s*" + r"\s*,\s*".join(rf"""["']{k}["']""" for k in C.TAB_KEYS) + r"\s*,?\s*\]"
    assert re.search(array, code), f"app.js has no tab-order array equal to {C.TAB_KEYS}"
    m = re.search(r"\bSTUDIO_TABS\s*=\s*\[([^\]]*)\]", code)
    if m:
        assert re.findall(r"""["']([^"']+)["']""", m.group(1)) == C.TAB_KEYS


@pytest.mark.parametrize("key_name", ["ArrowRight", "ArrowLeft", "Home", "End"])
def test_app_js_keyboard_handler_names_contract_key(js_tokens, key_name: str) -> None:
    literals = {t.text for t in js_tokens if t.kind == "string"}
    assert key_name in literals, f"app.js never compares against the {key_name!r} key"
    assert "keydown" in literals, "app.js registers no keydown listener"


def test_app_js_persists_active_tab_via_hash_or_session_storage(js_text: str, js_tokens) -> None:
    code = js_strip_comments(js_text)
    literals = [t.text for t in js_tokens if t.kind in ("string", "template")]
    uses_session = "sessionStorage" in code
    uses_hash = bool(re.search(r"location\.hash|replaceState|pushState", code)) and any("#tab-" in lit for lit in literals)
    assert uses_session or uses_hash, "active tab is persisted neither in the URL hash (#tab-<key>) nor in sessionStorage"


# ============================================================================
# PART 2 - BEHAVIOUR (real index.html + app.js in the Node DOM harness)
# ============================================================================

def _assert_single_active(snapshot: Dict[str, Any], key: str, *, context: str = "") -> None:
    """The WAI-ARIA single-selection invariants for tab ``key``."""
    where = f" ({context})" if context else ""
    assert snapshot["selectedKeys"] == [key], f"aria-selected=true tabs are {snapshot['selectedKeys']}, expected [{key}]{where}"
    assert snapshot["visiblePanels"] == [f"panel-{key}"], (
        f"panels without `hidden` are {snapshot['visiblePanels']}, expected [panel-{key}]{where}"
    )
    assert snapshot["displayedPanels"] == [f"panel-{key}"], (
        f"panels actually displayed per styles.css are {snapshot['displayedPanels']}, expected [panel-{key}]{where}"
    )
    for tab in snapshot["tabs"]:
        active = tab["key"] == key
        assert tab["selected"] == ("true" if active else "false"), f"{tab['id']} aria-selected={tab['selected']}{where}"
        assert tab["isActive"] is active, f"{tab['id']} .is-active={tab['isActive']}{where}"
    for panel in snapshot["panels"]:
        active = panel["id"] == f"panel-{key}"
        assert panel["hidden"] is (not active), f"{panel['id']} hidden={panel['hidden']}{where}"
        assert panel["isActive"] is active, f"{panel['id']} .is-active={panel['isActive']}{where}"
    assert len(snapshot["panels"]) == 7 and len(snapshot["tabs"]) == 7


def _assert_persisted(snapshot: Dict[str, Any], key: str, *, context: str = "") -> None:
    """Handoff: the active tab persists via the URL hash ``#tab-<key>`` and ``sessionStorage['devbench_active_tab']``."""
    where = f" ({context})" if context else ""
    assert snapshot["hash"] == f"#tab-{key}", f"location.hash is {snapshot['hash']!r}, expected '#tab-{key}'{where}"
    # the stored value must identify the tab; its exact spelling (key / tab id / hash) is not part of the contract
    assert snapshot["stored"] in (key, f"tab-{key}", f"#tab-{key}"), (
        f"sessionStorage[{C.ACTIVE_TAB_STORAGE_KEY!r}] is {snapshot['stored']!r}, expected it to identify {key!r}{where}"
    )


_STORED_VALUE_CACHE: Dict[str, str] = {}


def _stored_value_for(key: str) -> str:
    """The value the app itself stores in sessionStorage when the user opens tab ``key`` (round-trip source)."""
    if key not in _STORED_VALUE_CACHE:
        other = "results" if key != "results" else "setup"
        run = run_dom("h.click('#tab-' + args.other); h.click('#tab-' + args.key); return h.tabs();", args={"key": key, "other": other})
        _assert_persisted(run.result, key, context=f"after clicking tab-{key}")
        _STORED_VALUE_CACHE[key] = run.result["stored"]
    return _STORED_VALUE_CACHE[key]


# ---- 2.0 Harness self-checks (a harness defect must never look like an app defect) -------


def test_harness_dom_agrees_with_python_parser_on_static_markup(doc: Element) -> None:
    run = run_dom(
        """
        return {
          ids: h.$$('[id]').map((e) => e.id),
          count: h.$$('*').length,
          tabs: h.$$('[role="tab"]').map((e) => e.id),
          hidden: h.$$('[role="tabpanel"][hidden]').map((e) => e.id),
        };
        """,
        run_scripts=False,
        auto_init=False,
    )
    py_ids = [e.id for e in doc.iter() if e.id]
    assert run.result["ids"] == py_ids, "the JS DOM shim and html.parser disagree on the element ids of index.html"
    assert run.result["count"] == sum(1 for _ in doc.iter())
    assert run.result["tabs"] == [t.id for t in _tabs(doc)]
    assert run.result["hidden"] == [p.id for p in _panels(doc) if p.has("hidden")]


def test_harness_selector_engine_and_form_semantics() -> None:
    run = run_dom(
        """
        const box = document.createElement('div');
        box.innerHTML = `
          <ul id="hx"><li class="a b" data-k="one">1</li><li class="b" data-k="two-x">2</li><li>3 &amp; &lt;4&gt;</li></ul>
          <select id="hs"><option value="p">P<option value="q" selected>Q<option value="r">R</select>
          <label id="hl"><input type="checkbox" id="hc"><span id="hsp">lbl</span></label>
          <input type="radio" name="hr" value="1" checked><input type="radio" name="hr" value="2" id="hr2">
          <button id="hb" disabled onclick="window.__clicked = true">x</button>
          <table><tbody id="htb"></tbody></table>`;
        document.body.appendChild(box);
        const q = (s) => box.querySelectorAll(s).length;
        const sel = h.byId('hs');
        const before = sel.value;
        sel.value = 'nope';
        const afterBad = sel.value;
        sel.value = 'r';
        h.click('hsp');
        const labelToggles = h.byId('hc').checked;
        h.click('hr2');
        h.click('hb');
        h.byId('htb').innerHTML = '<tr><td colspan="2">a</td><td>b</td></tr><tr class="x"><td>c</td></tr>';
        let bubbled = 0;
        box.addEventListener('ping', () => { bubbled += 1; });
        h.byId('hc').dispatchEvent(new window.CustomEvent('ping', { bubbles: true }));
        h.byId('hc').dispatchEvent(new window.CustomEvent('ping', { bubbles: false }));
        return {
          counts: [q('li'), q('li.b'), q('li.a.b'), q('#hx > li:not(.a)'), q('[data-k^="two"]'), q('[data-k$="x"]'),
                   q('[data-k*="wo-"]'), q('ul li + li'), q('li, option'), q('input:checked'), q('button:disabled'),
                   q('li:first-child'), q('li:last-child'), q('#htb tr'), q('#htb tr.x td')],
          text: box.querySelector('li:last-child').textContent,
          selectBefore: before, selectAfterBad: afterBad, selectNow: sel.value,
          optionCount: sel.options.length,
          labelToggles,
          radio: box.querySelector('input[name="hr"]:checked').value,
          disabledClicked: window.__clicked === true,
          bubbled,
          serialized: h.byId('hx').firstElementChild.outerHTML,
        };
        """,
        run_scripts=False,
        auto_init=False,
    )
    r = run.result
    assert r["counts"] == [3, 2, 1, 2, 1, 1, 1, 2, 6, 2, 1, 1, 1, 2, 1], r["counts"]
    assert r["text"] == "3 & <4>"
    assert (r["selectBefore"], r["selectAfterBad"], r["selectNow"], r["optionCount"]) == ("q", "", "r", 3)
    assert r["labelToggles"] is True and r["radio"] == "2" and r["disabledClicked"] is False
    assert r["bubbled"] == 1
    assert r["serialized"] == '<li class="a b" data-k="one">1</li>'


def test_harness_reports_uncaught_application_errors() -> None:
    run = run_dom(
        """
        const b = document.createElement('button');
        b.setAttribute('onclick', 'definitelyNotDefinedAnywhere()');
        document.body.appendChild(b);
        b.click();
        window.setTimeout(() => { throw new Error('boom-from-timer'); }, 0);
        Promise.reject(new Error('boom-from-promise'));
        await h.waitFor(() => h.report.appErrors.length >= 3, { message: 'errors to be captured' });
        return true;
        """,
        run_scripts=False,
        auto_init=False,
        check=False,
    )
    messages = " | ".join(e["message"] for e in run.app_errors)
    assert "definitelyNotDefinedAnywhere" in messages and "boom-from-timer" in messages and "boom-from-promise" in messages
    with pytest.raises(AssertionError):
        run.assert_no_app_errors()


def test_harness_refuses_non_loopback_requests() -> None:
    run = run_dom(
        """
        const outcomes = [];
        for (const url of ['https://example.com/api/x', 'http://10.0.0.1/api/y', '//metadata.google.internal/z']) {
          try { await window.fetch(url); outcomes.push('ALLOWED ' + url); } catch (e) { outcomes.push('blocked'); }
        }
        return outcomes;
        """,
        run_scripts=False,
        auto_init=False,
    )
    assert run.result == ["blocked", "blocked", "blocked"]
    assert len(run.blocked_fetches) == 3


# ---- 2.1 Init on a clean URL -----------------------------------------------------------


@pytest.fixture(scope="module")
def init_run() -> DomRun:
    """One app boot on a clean URL with canned fixtures; inspected by several tests."""
    return run_dom(
        JEV_SCAN_JS
        + """
        const dropdown = h.maybe('critic-models-dropdown');
        const handlerProblems = [];
        const KEYWORDS = new Set(['if', 'for', 'while', 'switch', 'return', 'function', 'typeof', 'new', 'catch', 'void', 'delete']);
        for (const el of h.$$('*')) {
          for (const name of el.getAttributeNames()) {
            if (!name.startsWith('on')) continue;
            const code = el.getAttribute(name);
            try { h.eval(`(function(event) {\n${code}\n})`); } catch (e) { handlerProblems.push(`${name}="${code}" does not compile: ${e.message}`); continue; }
            const re = /(?<![.\\w$])([A-Za-z_$][\\w$]*)\\s*\\(/g;
            let m;
            while ((m = re.exec(code))) {
              if (KEYWORDS.has(m[1])) continue;
              if (h.eval(`typeof ${m[1]}`) !== 'function') handlerProblems.push(`${name}="${code}" calls undefined function ${m[1]}()`);
            }
          }
        }
        const indicatorStyle = (key) => {
          const el = h.maybe('tab-status-' + key);
          if (!el) return null;
          const props = ['content', 'color', 'background-color', 'border-top-color', 'border-top-style', 'opacity', 'visibility', 'display'];
          return { own: h.css(el, props), after: h.css(el, props, 'after'), before: h.css(el, props, 'before'), text: h.norm(el.textContent) };
        };
        return {
          tabs: h.tabs(),
          tabOrder: h.pageValue('STUDIO_TABS'),
          system1: Object.fromEntries(args.fields.map((id) => [id, h.text(id)])),
          cardText: h.text(args.cardId),
          cardModel: h.maybe(args.cardId) ? h.el(args.cardId).getAttribute('data-critic-model') : null,
          badgeText: h.text(args.badgeId),
          criticOptions: dropdown ? dropdown.options.map((o) => ({ value: o.value, text: o.text })) : null,
          criticCards: h.$$('#critic-cards-container [data-critic-id]').map((c) => ({
            id: c.getAttribute('data-critic-id'),
            title: h.norm((c.querySelector('.model-card-title') || c).textContent),
          })),
          jev: jevScan(),
          handlerProblems,
          indicators: Object.fromEntries(h.tabs().tabs.map((t) => [t.key, { complete: t.complete, style: indicatorStyle(t.key) }])),
          state: h.pageValue('state'),
          modeText: h.text('header-exec-mode-text'),
        };
        """,
        args={"fields": C.SYSTEM1_CARD_FIELDS, "cardId": C.SYSTEM1_CARD_ID, "badgeId": C.SYSTEM1_BADGE_ID},
    )


def test_init_issues_only_local_api_requests_and_all_are_answered(init_run: DomRun) -> None:
    assert init_run.fetches, "the app issued no /api request during init"
    assert not init_run.blocked_fetches, init_run.blocked_fetches
    assert not init_run.unmatched_fetches, f"requests without canned fixture: {[(f['method'], f['path']) for f in init_run.unmatched_fetches]}"
    assert all(f["path"].startswith("/api/") for f in init_run.fetches)
    assert not init_run.console_errors, init_run.console_errors


def test_init_on_clean_url_activates_setup_tab(init_run: DomRun) -> None:
    snap = init_run.result["tabs"]
    assert snap["tablistCount"] == 1
    _assert_single_active(snap, "setup", context="after init on a clean URL")
    assert len([p for p in snap["panels"] if p["hidden"]]) == 6


def test_init_applies_roving_tabindex(init_run: DomRun) -> None:
    tabindex = {t["key"]: t["tabindex"] for t in init_run.result["tabs"]["tabs"]}
    assert tabindex == {k: ("0" if k == "setup" else "-1") for k in C.TAB_KEYS}


def test_runtime_tab_order_matches_contract(init_run: DomRun) -> None:
    assert [t["key"] for t in init_run.result["tabs"]["tabs"]] == C.TAB_KEYS
    assert [t["label"] for t in init_run.result["tabs"]["tabs"]] == [C.TAB_LABELS[k] for k in C.TAB_KEYS]
    if init_run.result["tabOrder"] is not None:
        assert init_run.result["tabOrder"] == C.TAB_KEYS


def test_every_inline_handler_compiles_and_calls_defined_functions(init_run: DomRun) -> None:
    problems = init_run.result["handlerProblems"]
    assert not problems, "inline on* handlers reference missing code:\n" + "\n".join(sorted(set(problems)))


# ---- 2.2 Clicking tabs -------------------------------------------------------------------


@pytest.mark.parametrize("key", C.TAB_KEYS)
def test_clicking_a_tab_activates_exactly_that_tab_and_panel(key: str) -> None:
    other = "results" if key != "results" else "setup"
    run = run_dom(
        """
        h.click('#tab-' + args.other);
        const before = h.tabs();
        h.click('#tab-' + args.key);
        return { before, after: h.tabs() };
        """,
        args={"key": key, "other": other},
    )
    _assert_single_active(run.result["before"], other, context=f"after clicking tab-{other}")
    snap = run.result["after"]
    _assert_single_active(snap, key, context=f"after clicking tab-{key}")
    _assert_persisted(snap, key, context=f"after clicking tab-{key}")
    tabindex = {t["key"]: t["tabindex"] for t in snap["tabs"]}
    assert tabindex == {k: ("0" if k == key else "-1") for k in C.TAB_KEYS}, "roving tabindex must follow the active tab"
    if snap["stateActiveTab"] is not None:
        assert snap["stateActiveTab"] == key


# ---- 2.3 Keyboard navigation ---------------------------------------------------------------

_KEY_SEQUENCE = (
    ["ArrowRight"] * 7  # walk forward through all tabs and wrap to the first
    + ["ArrowLeft", "ArrowLeft"]  # wrap backwards to the last, then one more back
    + ["Home", "End", "ArrowRight", "End", "Home", "ArrowLeft"]
)
_EXPECTED_AFTER_KEY = [
    "models", "harness", "critic", "scenarios", "run", "results", "setup",
    "results", "run",
    "setup", "results", "setup", "results", "setup", "results",
]


@pytest.fixture(scope="module")
def keyboard_log() -> List[Dict[str, Any]]:
    run = run_dom(
        """
        const tablist = h.el('[role="tablist"]');
        h.focus('#tab-setup');
        const log = [{ key: null, start: true, ...h.tabs() }];
        for (const key of args.keys) {
          const active = document.activeElement;
          const target = active && tablist.contains(active) ? active : tablist;
          const res = h.key(target, key);
          log.push({ key, defaultPrevented: res.defaultPrevented, ...h.tabs() });
        }
        return log;
        """,
        args={"keys": _KEY_SEQUENCE},
    )
    return run.result


def test_keyboard_sequence_precondition_focus_starts_on_setup_tab(keyboard_log) -> None:
    assert keyboard_log[0]["activeElementId"] == "tab-setup", "the active tab must be focusable"
    assert len(keyboard_log) == len(_KEY_SEQUENCE) + 1


@pytest.mark.parametrize(
    "step",
    range(len(_KEY_SEQUENCE)),
    ids=[f"{i:02d}-{k}-to-{_EXPECTED_AFTER_KEY[i]}" for i, k in enumerate(_KEY_SEQUENCE)],
)
def test_keyboard_key_moves_selection_and_focus(keyboard_log, step: int) -> None:
    key, expected = _KEY_SEQUENCE[step], _EXPECTED_AFTER_KEY[step]
    entry = keyboard_log[step + 1]
    previous = keyboard_log[step]["selectedKeys"]
    context = f"{key} pressed while {previous} was active"
    _assert_single_active(entry, expected, context=context)
    assert entry["activeElementId"] == f"tab-{expected}", (
        f"focus must move to the newly active tab; document.activeElement is {entry['activeElementId']!r} ({context})"
    )
    assert entry["defaultPrevented"] is True, f"{key} must call preventDefault() ({context})"
    tabindex = {t["key"]: t["tabindex"] for t in entry["tabs"]}
    assert tabindex == {k: ("0" if k == expected else "-1") for k in C.TAB_KEYS}, f"roving tabindex wrong ({context})"


def test_keyboard_navigation_wraps_at_both_ends(keyboard_log) -> None:
    after = {i: keyboard_log[i + 1]["selectedKeys"] for i in range(len(_KEY_SEQUENCE))}
    assert after[5] == ["results"] and after[6] == ["setup"], "ArrowRight on the last tab must wrap to the first"
    assert after[7] == ["results"], "ArrowLeft on the first tab must wrap to the last"


def test_keyboard_navigation_persists_active_tab(keyboard_log) -> None:
    for step, expected in enumerate(_EXPECTED_AFTER_KEY):
        _assert_persisted(keyboard_log[step + 1], expected, context=f"after key #{step} {_KEY_SEQUENCE[step]}")


@pytest.mark.parametrize("key_name", ["a", "Tab", "x", "1", "Escape"])
def test_other_keys_do_not_switch_tabs(key_name: str) -> None:
    run = run_dom(
        """
        h.click('#tab-critic');
        h.focus('#tab-critic');
        const res = h.key(document.activeElement, args.key);
        return { defaultPrevented: res.defaultPrevented, ...h.tabs() };
        """,
        args={"key": key_name},
    )
    _assert_single_active(run.result, "critic", context=f"after pressing {key_name!r}")
    if key_name == "Tab":
        assert run.result["defaultPrevented"] is False, "Tab must keep its default action (no keyboard trap)"


# ---- 2.4 Previous / Next footer controls ----------------------------------------------------

@pytest.fixture(scope="module")
def footer_walk() -> Dict[str, Any]:
    run = run_dom(
        NAV_HELPERS_JS
        + """
        const record = (label) => ({ label, prevDisabled: navControl('prev').disabled, nextDisabled: navControl('next').disabled, ...h.tabs() });
        const forward = [record('start')];
        for (let i = 0; i < 6; i++) { navControl('next').click(); forward.push(record('next#' + (i + 1))); }
        navControl('next').click();
        const afterLastNext = record('next on last');
        const backward = [];
        for (let i = 0; i < 6; i++) { navControl('prev').click(); backward.push(record('prev#' + (i + 1))); }
        navControl('prev').click();
        const afterFirstPrev = record('prev on first');
        return { forward, afterLastNext, backward, afterFirstPrev };
        """
    )
    return run.result


@pytest.mark.parametrize("step", range(7), ids=[f"forward-{k}" for k in C.TAB_KEYS])
def test_next_walks_sequentially_through_all_tabs(footer_walk, step: int) -> None:
    key = C.TAB_KEYS[step]
    entry = footer_walk["forward"][step]
    _assert_single_active(entry, key, context=f"Next walk step {step}")
    if step > 0:
        _assert_persisted(entry, key, context=f"Next walk step {step}")
    assert entry["prevDisabled"] is (step == 0), f"Previous disabled={entry['prevDisabled']} on {key}"
    assert entry["nextDisabled"] is (step == 6), f"Next disabled={entry['nextDisabled']} on {key}"


def test_next_on_last_tab_does_nothing(footer_walk) -> None:
    _assert_single_active(footer_walk["afterLastNext"], "results", context="Next clicked on the last tab")


@pytest.mark.parametrize("step", range(6), ids=[f"back-to-{k}" for k in reversed(C.TAB_KEYS[:-1])])
def test_previous_walks_back_through_all_tabs(footer_walk, step: int) -> None:
    key = list(reversed(C.TAB_KEYS[:-1]))[step]
    entry = footer_walk["backward"][step]
    _assert_single_active(entry, key, context=f"Previous walk step {step}")
    _assert_persisted(entry, key, context=f"Previous walk step {step}")


def test_previous_on_first_tab_does_nothing(footer_walk) -> None:
    _assert_single_active(footer_walk["afterFirstPrev"], "setup", context="Previous clicked on the first tab")


# ---- 2.5 Deep links & persistence -------------------------------------------------------------


@pytest.mark.parametrize("key", C.TAB_KEYS)
def test_deep_link_hash_activates_tab_on_load(key: str) -> None:
    run = run_dom("return h.tabs();", hash=f"#tab-{key}")
    _assert_single_active(run.result, key, context=f"loaded with #tab-{key}")
    assert run.result["hash"] == f"#tab-{key}", "a deep link must not be rewritten on load"


@pytest.mark.parametrize("key", C.TAB_KEYS)
def test_session_storage_restores_tab_on_load(key: str) -> None:
    stored = _stored_value_for(key)
    run = run_dom("return h.tabs();", session_storage={C.ACTIVE_TAB_STORAGE_KEY: stored})
    _assert_single_active(run.result, key, context=f"loaded with sessionStorage={stored!r}")


def test_hash_wins_over_session_storage() -> None:
    stored = _stored_value_for("run")
    control = run_dom("return h.tabs();", session_storage={C.ACTIVE_TAB_STORAGE_KEY: stored})
    _assert_single_active(control.result, "run", context="precondition: sessionStorage alone restores `run`")
    run = run_dom("return h.tabs();", hash="#tab-models", session_storage={C.ACTIVE_TAB_STORAGE_KEY: stored})
    _assert_single_active(run.result, "models", context="hash=#tab-models, sessionStorage=run")


@pytest.mark.parametrize(
    "hash_value,stored",
    [
        ("#tab-bogus", None),
        ("#tab-", None),
        ("#nonsense", None),
        ("#tab-SETUP-x", None),
        ("", "bogus"),
        ("", "tab-bogus"),
        ("#tab-bogus", "also-bogus"),
        ("#panel-models", "__proto__"),
    ],
)
def test_invalid_hash_or_stored_value_falls_back_to_setup(hash_value: str, stored: Optional[str]) -> None:
    session = {C.ACTIVE_TAB_STORAGE_KEY: stored} if stored is not None else None
    run = run_dom("return h.tabs();", hash=hash_value, session_storage=session)
    _assert_single_active(run.result, "setup", context=f"hash={hash_value!r}, sessionStorage={stored!r}")


def test_invalid_hash_falls_back_to_valid_stored_tab() -> None:
    run = run_dom("return h.tabs();", hash="#tab-bogus", session_storage={C.ACTIVE_TAB_STORAGE_KEY: _stored_value_for("critic")})
    _assert_single_active(run.result, "critic", context="hash invalid, sessionStorage=critic")


@pytest.mark.parametrize("key", ["critic", "results", "setup"])
def test_hashchange_event_switches_tab(key: str) -> None:
    run = run_dom(
        """
        h.click('#tab-models');
        h.setHash('#tab-' + args.key);
        return h.tabs();
        """,
        args={"key": key},
    )
    _assert_single_active(run.result, key, context=f"hashchange to #tab-{key}")
    assert run.result["stored"] == _stored_value_for(key), "a hashchange navigation must be remembered like a click"


def test_hashchange_to_unknown_tab_keeps_exactly_one_panel_visible() -> None:
    run = run_dom(
        """
        h.click('#tab-harness');
        h.setHash('#tab-does-not-exist');
        return h.tabs();
        """
    )
    assert len(run.result["visiblePanels"]) == 1 and len(run.result["selectedKeys"]) == 1, run.result["visiblePanels"]


def test_active_tab_survives_a_simulated_refresh() -> None:
    first = run_dom("h.click('#tab-scenarios'); return h.tabs();")
    snap = first.result
    _assert_persisted(snap, "scenarios")
    via_hash = run_dom("return h.tabs();", hash=snap["hash"])
    _assert_single_active(via_hash.result, "scenarios", context="reload with the persisted hash")
    via_storage = run_dom("return h.tabs();", session_storage={C.ACTIVE_TAB_STORAGE_KEY: snap["stored"]})
    _assert_single_active(via_storage.result, "scenarios", context="reload with the persisted sessionStorage")


# ---- 2.6 State persistence across tab switches -------------------------------------------------

_STATE_KEYS = [
    "gcpProject", "gcpLocation", "assessmentMode", "selectedModelId", "selectedCriticModelId", "selectedCriticLocation",
    "selectedHarnessId", "selectedSkillIds", "compareSkills", "customSuiteItems", "activeScenarioId", "isEvaluating",
    "activeRunData", "lastReportData", "miqPage", "miqPageSize",
]


@pytest.fixture(scope="module")
def persistence_run(doc: Element) -> DomRun:
    """Fill controls in every panel, select a model/skill/scenario, tour all tabs three ways, come back."""
    static_controls: Dict[str, List[str]] = {"text": [], "select": [], "checkbox": []}
    for panel in _panels(doc):
        for el in panel.iter():
            if not el.id or el.has("disabled") or el.has("readonly"):
                continue
            kind = (el.get("type") or "text").lower()
            if el.tag == "textarea" or (el.tag == "input" and kind in ("text", "search", "url", "email", "password", "tel")):
                static_controls["text"].append(el.id)
            elif el.tag == "select":
                static_controls["select"].append(el.id)
            elif el.tag == "input" and kind == "checkbox":
                static_controls["checkbox"].append(el.id)
    assert len(static_controls["text"]) >= 10 and static_controls["select"] and static_controls["checkbox"]
    return run_dom(
        NAV_HELPERS_JS
        + """
        const typed = {};
        args.controls.text.forEach((id, i) => {
          // live list filters get a query that keeps the canned rows listed; everything else a unique value
          typed[id] = args.liveFilters[id] !== undefined ? args.liveFilters[id] : `harness value ${i + 1} <${id}>`;
          h.type(id, typed[id]);
        });
        const chosen = {};
        for (const id of args.controls.select) {
          const el = h.el(id);
          const options = el.options.filter((o) => !o.disabled && o.value !== '' && o.value !== el.value);
          if (options.length) { chosen[id] = options[options.length - 1].value; h.choose(el, chosen[id]); }
        }
        const flipped = {};
        for (const id of args.controls.checkbox) { const el = h.el(id); h.click(el); flipped[id] = el.checked; }
        h.check('input[name="exec-mode"][value="mock"]', true);
        // dynamic selections: a model card, an attached skill, a second scenario
        const card = h.$$('#model-cards-container [data-model-id]').find((c) => !c.classList.contains('selected'));
        if (!card) throw new Error('no unselected model card rendered in #model-cards-container');
        const modelId = card.getAttribute('data-model-id');
        card.click();
        const skillBox = h.$('#available-skills-checklist input[type="checkbox"]');
        if (skillBox) h.check(skillBox, true);
        const scenarioBox = h.$$('#standard-scenarios-checklist input[type="checkbox"]').find((c) => !c.checked);
        if (scenarioBox) scenarioBox.click();
        await h.settle();

        const pick = () => {
          const s = h.pageValue('state');
          if (!s) return null;
          const out = {};
          for (const k of args.stateKeys) out[k] = s[k] === undefined ? null : s[k];
          return out;
        };
        const selections = () => ({
          models: h.$$('#model-cards-container .selected[data-model-id]').map((c) => c.getAttribute('data-model-id')),
          harnesses: h.$$('#harness-cards-container .selected[data-harness-id]').map((c) => c.getAttribute('data-harness-id')),
          critics: h.$$('#critic-cards-container .selected[data-critic-id]').map((c) => c.getAttribute('data-critic-id')),
          suite: h.$$('#custom-suite-items-list .suite-item-name').map((e) => h.norm(e.textContent)),
          skillsBadge: h.text('active-skills-indicator'),
        });
        const snapshot = () => ({ form: h.formSnapshot(), identity: h.panelIdentity(), state: pick(), selections: selections(), tabs: h.tabs() });

        const start = h.tabs().selectedKeys[0];
        const before = snapshot();
        const fetchesBefore = h.fetchLog.length;
        const tour = [];
        for (const key of args.keys) { h.click('#tab-' + key); tour.push(h.tabs().selectedKeys[0]); }
        for (let i = 0; i < 6; i++) { navControl('prev').click(); tour.push(h.tabs().selectedKeys[0]); }
        h.focus('#tab-' + h.tabs().selectedKeys[0]);
        for (let i = 0; i < 7; i++) { h.key(document.activeElement, 'ArrowRight'); tour.push(h.tabs().selectedKeys[0]); }
        h.setHash('#tab-critic'); tour.push(h.tabs().selectedKeys[0]);
        h.click('#tab-' + start);
        await h.settle();
        const after = snapshot();
        return {
          typed, chosen, flipped, modelId, start, tour, before, after,
          checkedSkill: Boolean(skillBox), checkedScenario: Boolean(scenarioBox),
          fetchesDuringTour: h.fetchLog.slice(fetchesBefore).map((f) => ({ method: f.method, path: f.path })),
        };
        """,
        args={
            "controls": static_controls,
            "keys": C.TAB_KEYS,
            "stateKeys": _STATE_KEYS,
            "liveFilters": {"skills-filter-input": "fixture-skill"},
        },
    )


def test_persistence_scenario_really_entered_state(persistence_run: DomRun) -> None:
    r = persistence_run.result
    form = r["before"]["form"]
    assert r["typed"], "sanity: no text control was filled"
    wrong = {i: form[f"#{i}"]["value"] for i, v in r["typed"].items() if form[f"#{i}"]["value"] != v}
    assert not wrong, f"typed values did not stick before any tab switch: {wrong}"
    assert set(r["tour"]) == set(C.TAB_KEYS), f"the tour must visit every tab, visited {sorted(set(r['tour']))}"
    assert r["before"]["selections"]["models"] == [r["modelId"]], "clicking a model card must select that model"
    assert r["checkedSkill"] and r["checkedScenario"], "fixtures must render skills and scenarios to select"
    assert len(r["before"]["selections"]["suite"]) >= 2


def test_tab_switching_keeps_every_form_value(persistence_run: DomRun) -> None:
    before, after = persistence_run.result["before"]["form"], persistence_run.result["after"]["form"]
    assert sorted(after) == sorted(before), (
        f"form controls appeared/disappeared while switching tabs: {sorted(set(before) ^ set(after))}"
    )
    changed = {
        key: {"before": (before[key]["value"], before[key]["checked"]), "after": (after[key]["value"], after[key]["checked"])}
        for key in before
        if (before[key]["value"], before[key]["checked"]) != (after[key]["value"], after[key]["checked"])
    }
    assert not changed, f"switching tabs changed form inputs: {changed}"


def test_tab_switching_keeps_typed_text_in_every_panel(persistence_run: DomRun) -> None:
    r = persistence_run.result
    after = r["after"]["form"]
    lost = {i: after[f"#{i}"]["value"] for i, v in r["typed"].items() if after[f"#{i}"]["value"] != v}
    assert not lost, f"typed text was cleared/reset by tab switching: {lost}"
    panels = {after[f"#{i}"]["panel"] for i in r["typed"]}
    assert len(panels) >= 4, f"sanity: typed controls should span several panels, got {panels}"


def test_tab_switching_does_not_recreate_panel_content(persistence_run: DomRun) -> None:
    before, after = persistence_run.result["before"]["identity"], persistence_run.result["after"]["identity"]
    recreated = [pid for pid in before if before[pid] != after.get(pid)]
    assert not recreated, f"tab switching re-created DOM nodes inside: {recreated}"
    form_before, form_after = persistence_run.result["before"]["form"], persistence_run.result["after"]["form"]
    replaced = [k for k in form_before if k in form_after and form_before[k]["uid"] != form_after[k]["uid"]]
    assert not replaced, f"form controls were replaced by new elements: {replaced}"


def test_tab_switching_keeps_selected_models_skills_and_suite(persistence_run: DomRun) -> None:
    r = persistence_run.result
    assert r["after"]["selections"] == r["before"]["selections"]
    if r["before"]["state"] is None:
        pytest.skip("app.js does not expose its `state` object; DOM-level selections were verified instead")
    assert r["after"]["state"] == r["before"]["state"], "tab switching mutated the application state"
    assert r["after"]["state"]["selectedModelId"] == r["modelId"]
    assert len(r["after"]["state"]["selectedSkillIds"]) == 1
    assert len(r["after"]["state"]["customSuiteItems"]) >= 2


def test_tab_switching_issues_no_mutating_api_requests(persistence_run: DomRun) -> None:
    mutating = [f for f in persistence_run.result["fetchesDuringTour"] if f["method"] not in ("GET", "HEAD")]
    assert not mutating, f"switching tabs issued state-mutating requests: {mutating}"


def test_tab_switching_returns_to_the_start_tab(persistence_run: DomRun) -> None:
    r = persistence_run.result
    _assert_single_active(r["after"]["tabs"], r["start"], context="after the tour")


# ---- 2.7 Completion indicators -----------------------------------------------------------------


def test_every_tab_gets_a_data_complete_flag_after_init(init_run: DomRun) -> None:
    flags = {t["key"]: t["complete"] for t in init_run.result["tabs"]["tabs"]}
    assert set(flags) == set(C.TAB_KEYS)
    assert all(v in ("true", "false") for v in flags.values()), flags


def test_completion_flags_reflect_configuration_after_init(init_run: DomRun) -> None:
    flags = {t["key"]: t["complete"] for t in init_run.result["tabs"]["tabs"]}
    assert flags["models"] == "true", "a MIQ is selected -> Model Selection must be complete"
    assert flags["scenarios"] == "true", "the default suite holds a scenario -> Scenario Suite must be complete"
    assert flags["run"] == "false" and flags["results"] == "false", "nothing ran yet -> Run / Results are not complete"


def test_scenario_tab_completion_follows_the_suite_content() -> None:
    run = run_dom(
        """
        const flag = () => h.el('tab-scenarios').getAttribute('data-complete');
        const start = flag();
        h.click('clear-custom-suite-btn');
        const cleared = flag();
        const box = h.$('#standard-scenarios-checklist input[type="checkbox"]');
        if (!box) throw new Error('no standard scenario checkbox rendered');
        h.check(box, true);
        return { start, cleared, readded: flag(), suite: h.pageValue('state.customSuiteItems') };
        """
    )
    assert run.result["start"] == "true"
    assert run.result["cleared"] == "false", "an empty suite must clear the Scenario Suite completion indicator"
    assert run.result["readded"] == "true"


def test_model_tab_is_incomplete_when_no_model_is_enabled() -> None:
    fixtures = fx.default_fixtures()
    models = fixtures["GET /api/models"]["json"]
    for model in models["models"]:
        model["enabled"] = False
    models["default_models"], models["enabled_models"], models["dropdown_models"] = [], [], []
    run = run_dom("return { flag: h.el('tab-models').getAttribute('data-complete'), tabs: h.tabs() };", fixtures=fixtures)
    assert run.result["flag"] == "false", "no MIQ can be selected -> Model Selection must not be marked complete"
    _assert_single_active(run.result["tabs"], "setup")


def _visible_indicator_signals(style: Dict[str, Any]) -> List[str]:
    """What a sighted user can actually see of a tab status indicator (glyph / filled dot / ring)."""

    def painted(colour: Optional[str]) -> bool:
        return bool(colour) and normalize_color(colour) not in ("transparent", "rgba(0, 0, 0, 0)", "rgba(0,0,0,0)")

    signals: List[str] = []
    own = style["own"]
    if own.get("display") == "none" or own.get("visibility") == "hidden" or own.get("opacity") in ("0", "0.0"):
        return signals
    if style.get("text") and painted(own.get("color")):
        signals.append("text")
    if painted(own.get("background-color")):
        signals.append("fill")
    if own.get("border-top-style") not in (None, "none", "hidden") and painted(own.get("border-top-color")):
        signals.append("ring")
    for pseudo in ("before", "after"):
        content = (style[pseudo].get("content") or "").strip()
        if content not in ("", "none", "normal", '""', "''") and painted(style[pseudo].get("color")):
            signals.append(f"::{pseudo} glyph")
    return signals


def test_complete_tabs_show_a_visible_status_indicator(init_run: DomRun) -> None:
    indicators = init_run.result["indicators"]
    done, todo = indicators["models"], indicators["results"]
    assert done["complete"] == "true" and todo["complete"] == "false"
    assert done["style"] is not None and todo["style"] is not None, "tab-status-<key> indicator elements are missing"
    assert _visible_indicator_signals(done["style"]), (
        f"a completed tab shows no visible status dot / checkmark; computed indicator style: {done['style']}"
    )
    assert done["style"] != todo["style"], "complete and incomplete tabs render an identical status indicator"


# ---- 2.8 Gemini Decision 1 (System 1) after init -------------------------------------------------


def test_system1_card_shows_gemini_decision_1_descriptor(init_run: DomRun) -> None:
    s1 = init_run.result["system1"]
    assert init_run.result["cardModel"] == C.SYSTEM1_MODEL_ID
    assert s1["system1-model-id"] == C.SYSTEM1_MODEL_ID
    assert C.SYSTEM1_DISPLAY_NAME in (s1["system1-critic-name"] or "")
    assert "temp=0.0" in (s1["system1-invariance-label"] or "") and "seed=42" in (s1["system1-invariance-label"] or "")
    assert s1["system1-always-on-badge"], "the always-on badge must be visible text"
    assert "Vertex AI" in init_run.result["cardText"]


def test_system1_card_shows_project_and_location_from_api_config(init_run: DomRun) -> None:
    s1 = init_run.result["system1"]
    assert s1["system1-project-label"] == fx.FIXTURE_PROJECT, "must render /api/config system1_critic.project_id"
    assert s1["system1-location-label"] == fx.FIXTURE_LOCATION, "must render /api/config system1_critic.location"


def test_system1_card_pricing_follows_api_descriptor() -> None:
    fixtures = fx.default_fixtures()
    for key in ("GET /api/config", "GET /api/models", "GET /api/critics"):
        fixtures[key]["json"]["system1_critic"]["pricing"] = {"cost_per_1k_input_usd": 0.00125, "cost_per_1k_output_usd": 0.01}
    run = run_dom("return h.text('system1-pricing-label');", fixtures=fixtures)
    baseline = run_dom("return h.text('system1-pricing-label');")
    assert run.result and baseline.result, "the System 1 pricing label is empty"
    assert run.result != baseline.result, (
        f"pricing label {run.result!r} ignores system1_critic.pricing reported by the API"
    )


def test_header_badge_names_gemini_decision_1_after_init(init_run: DomRun) -> None:
    assert C.SYSTEM1_SHORT_NAME in (init_run.result["badgeText"] or "")


def test_system2_selector_offers_relabelled_none_option(init_run: DomRun) -> None:
    options = init_run.result["criticOptions"]
    assert options is not None, "#critic-models-dropdown is missing"
    none_options = [o for o in options if o["value"] == "none"]
    assert len(none_options) == 1, f"expected exactly one `none` critic option, got {none_options}"
    assert C.SYSTEM2_NONE_LABEL in none_options[0]["text"], none_options[0]["text"]
    cards = {c["id"]: c["title"] for c in init_run.result["criticCards"]}
    if cards:
        assert cards.get("none") == C.SYSTEM2_NONE_LABEL, f"critic cards: {cards}"


def test_system2_selector_and_rendered_dom_never_mention_jev(init_run: DomRun) -> None:
    option_hits = [o for o in init_run.result["criticOptions"] or [] if JEV_RE.search(o["text"]) or JEV_RE.search(o["value"])]
    assert not option_hits, f"critic options mention Jev: {option_hits}"
    assert not init_run.result["jev"], "rendered DOM still mentions Jev:\n" + "\n".join(init_run.result["jev"])


def test_selecting_none_critic_keeps_system1_and_is_sent_as_no_critics() -> None:
    run = run_dom(
        RUN_HELPERS_JS
        + """
        h.choose('critic-models-dropdown', 'none');
        h.check('input[name="exec-mode"][value="mock"]', true);
        h.click('#tab-run');
        h.click('run-eval-btn');
        await waitForRunToFinish(20000);
        return { preflight: h.text('preflight-system2'), s1: h.text('system1-model-id') };
        """,
        fixtures=fx.run_fixtures(),
    )
    post = [f for f in run.fetches if f["method"] == "POST" and f["path"] == "/api/eval/run"]
    assert len(post) == 1
    body = post[0]["body"]
    assert body["critic_model"] == "none" and body["no_critics"] is True
    assert body["mode"] == "mock"
    assert run.result["s1"] == C.SYSTEM1_MODEL_ID, "System 1 stays active when the System 2 panel is skipped"


# ---- 2.9 GCP Console shell behaviour ---------------------------------------------------------------


def test_header_mode_indicator_follows_execution_mode() -> None:
    run = run_dom(
        """
        const text = () => h.text('header-exec-mode-text');
        h.check('input[name="exec-mode"][value="mock"]', true);
        const mock = text();
        h.check('input[name="exec-mode"][value="live"]', true);
        const live = text();
        h.check('input[name="exec-mode"][value="mock"]', true);
        return { mock, live, again: text(), inHeader: Boolean(h.el('header-exec-mode-badge').closest('header')) };
        """
    )
    assert "Mock" in run.result["mock"], run.result
    assert "Live Vertex" in run.result["live"], run.result
    assert run.result["again"] == run.result["mock"]
    assert run.result["inHeader"], "the mode indicator belongs to the top header bar"


def test_left_navigation_rail_collapses_and_expands() -> None:
    run = run_dom(
        """
        const btn = h.el('sidebar-toggle-btn');
        const rail = h.el(btn.getAttribute('aria-controls'));
        const read = () => ({ expanded: btn.getAttribute('aria-expanded'), collapsed: rail.classList.contains('is-collapsed') });
        const start = read();
        btn.click();
        const once = read();
        btn.click();
        return { start, once, twice: read(), tabs: h.tabs() };
        """
    )
    assert run.result["start"] == {"expanded": "true", "collapsed": False}
    assert run.result["once"] == {"expanded": "false", "collapsed": True}
    assert run.result["twice"] == {"expanded": "true", "collapsed": False}
    _assert_single_active(run.result["tabs"], "setup", context="toggling the rail must not switch tabs")


def test_harness_skills_subfilter_toggles_sections_inside_the_harness_panel() -> None:
    run = run_dom(
        """
        h.click('#tab-harness');
        const shown = () => ({ harness: h.isDisplayed('section-select-harness'), skills: h.isDisplayed('section-attach-skills') });
        const out = { all0: shown() };
        for (const view of ['harness', 'skills', 'all']) {
          h.click(`#panel-harness [data-subfilter="${view}"]`);
          out[view] = shown();
        }
        out.tabs = h.tabs();
        return out;
        """
    )
    assert run.result["all0"] == {"harness": True, "skills": True}
    assert run.result["harness"] == {"harness": True, "skills": False}
    assert run.result["skills"] == {"harness": False, "skills": True}
    assert run.result["all"] == {"harness": True, "skills": True}
    _assert_single_active(run.result["tabs"], "harness")


# ---- 2.10 Computed GCP design language (real styles.css cascade) -------------------------------------


@pytest.fixture(scope="module")
def computed() -> Dict[str, Any]:
    run = run_dom(
        """
        const B = (side) => [`border-${side}-width`, `border-${side}-style`, `border-${side}-color`];
        const tablist = h.el('[role="tablist"]');
        const tabs = h.$$('[role="tab"]');
        const active = tabs.find((t) => t.getAttribute('aria-selected') === 'true');
        const inactive = tabs.find((t) => t.getAttribute('aria-selected') !== 'true');
        const labelOf = (tab) => Array.from(tab.children).find((c) => c.getAttribute('aria-hidden') !== 'true') || tab;
        const tabStyle = (tab) => ({
          ...h.css(tab, [...B('bottom'), 'color', 'font-weight', 'font-family', 'box-shadow']),
          label: h.css(labelOf(tab), ['color', 'font-weight']),
          after: h.css(tab, ['height', 'background-color', 'background', 'content'], 'after'),
          before: h.css(tab, ['height', 'background-color', 'background', 'content'], 'before'),
        });
        const wrapper = tablist.parentElement && tablist.parentElement.lastElementChild === tablist ? tablist.parentElement : null;
        const appBar = h.$('.gcp-app-bar') || h.$('header[role="banner"]') || h.$('header');
        const tbody = h.el('eval-report-tbody');
        tbody.innerHTML = '<tr><td>cell</td><td>cell</td></tr><tr><td>cell</td><td>cell</td></tr>';
        const table = tbody.closest('table');
        const btn = (e) => ({ label: h.norm(e.textContent).slice(0, 40) || e.id, id: e.id,
                              ...h.css(e, ['background-color', 'color', ...B('top')]) });
        return {
          appBar: appBar ? h.css(appBar, ['height', 'background-color', ...B('bottom')]) : null,
          body: h.css('body', ['background-color', 'color']),
          tablist: h.css(tablist, B('bottom')),
          tablistWrapper: wrapper ? h.css(wrapper, B('bottom')) : null,
          activeTab: tabStyle(active),
          inactiveTab: tabStyle(inactive),
          panels: h.$$('[role="tabpanel"]').map((p) => ({ id: p.id, hidden: p.hasAttribute('hidden'), display: h.css(p, ['display']).display })),
          primary: h.$$('.primary-btn').filter((e) => !e.disabled).map(btn),
          secondary: h.$$('.secondary-btn').filter((e) => !e.disabled).map(btn),
          th: Array.from(table.querySelectorAll('thead th')).map((e) => h.css(e, ['background-color'])),
          theadRow: h.css(table.querySelector('thead tr'), ['background-color']),
          thead: h.css(table.querySelector('thead'), ['background-color']),
          td: h.css(table.querySelector('tbody tr td'), B('bottom')),
          tr: h.css(table.querySelector('tbody tr'), B('bottom')),
          banners: h.$$('.gcp-callout-banner').map((e) => ({ id: e.id, cls: e.className, ...h.css(e, ['background-color', ...B('left')]) })),
          code: h.css(h.el('system1-model-id'), ['font-family']),
        };
        """,
        run_scripts=False,
        auto_init=False,
    )
    return run.result


def _border(style: Dict[str, Any], side: str) -> tuple:
    return (style[f"border-{side}-width"], style[f"border-{side}-style"], normalize_color(style[f"border-{side}-color"]))


def test_top_app_bar_is_48px_white_with_hairline(computed) -> None:
    bar = computed["appBar"]
    assert bar is not None, "no top app bar (<header>) found"
    assert bar["height"] == "48px", f"top app bar height is {bar['height']!r}"
    assert normalize_color(bar["background-color"]) == C.SURFACE_WHITE
    assert _border(bar, "bottom") == ("1px", "solid", C.HAIRLINE)


def test_canvas_background_and_primary_text_colour(computed) -> None:
    assert normalize_color(computed["body"]["background-color"]) == C.CANVAS
    assert normalize_color(computed["body"]["color"]) == C.TEXT_PRIMARY


def test_tab_bar_has_1px_hairline_bottom_border(computed) -> None:
    # The hairline may be drawn by the tablist itself or by the header block whose last child is the tablist.
    candidates = [("tablist", computed["tablist"]), ("tablist wrapper", computed["tablistWrapper"])]
    borders = {name: _border(style, "bottom") for name, style in candidates if style is not None}
    assert ("1px", "solid", C.HAIRLINE) in borders.values(), (
        f"the underline tab bar needs `border-bottom: 1px solid {C.HAIRLINE}`; computed: {borders}"
    )


def test_active_tab_has_2px_brand_blue_bottom_indicator(computed) -> None:
    tab = computed["activeTab"]
    via_border = _border(tab, "bottom") == ("2px", "solid", C.BRAND_BLUE)
    shadow = (tab.get("box-shadow") or "").lower()
    via_shadow = "-2px" in shadow and C.BRAND_BLUE in shadow
    via_pseudo = any(
        (tab[p].get("height") == "2px")
        and C.BRAND_BLUE in {normalize_color(tab[p].get("background-color")), normalize_color(tab[p].get("background"))}
        for p in ("after", "before")
    )
    assert via_border or via_shadow or via_pseudo, f"active tab lacks a `2px solid {C.BRAND_BLUE}` bottom indicator: {tab}"


def test_active_tab_label_is_brand_blue_and_medium_weight(computed) -> None:
    label = computed["activeTab"]["label"]
    assert normalize_color(label["color"]) == C.BRAND_BLUE, f"active tab label colour is {label['color']!r}"
    weight = {"normal": 400, "bold": 700}.get(str(label["font-weight"]), None)
    weight = weight if weight is not None else int(label["font-weight"])
    assert weight >= 500, f"active tab label weight is {label['font-weight']!r}, contract says medium"


def test_inactive_tab_has_no_blue_indicator(computed) -> None:
    tab = computed["inactiveTab"]
    assert normalize_color(tab["border-bottom-color"]) != C.BRAND_BLUE or tab["border-bottom-style"] in (None, "none")
    assert normalize_color(tab["label"]["color"]) != C.BRAND_BLUE, "inactive tab labels must not use the active blue"


def test_tabs_use_the_google_sans_ui_font(computed) -> None:
    families = _font_families(computed["activeTab"]["font-family"] or "")
    assert families[:2] == C.UI_FONT_STACK[:2], f"tab font-family is {families}"


def test_model_ids_use_the_roboto_mono_stack(computed) -> None:
    families = _font_families(computed["code"]["font-family"] or "")
    assert families[:1] == C.MONO_FONT_STACK[:1], f"<code> font-family is {families}"


def test_hidden_panels_compute_to_display_none_and_active_panel_is_displayed(computed) -> None:
    for panel in computed["panels"]:
        if panel["hidden"]:
            assert panel["display"] == "none", f"{panel['id']} is hidden but computes to display:{panel['display']}"
        else:
            assert panel["display"] != "none", f"{panel['id']} is the active panel but computes to display:none"


def test_primary_buttons_are_flat_brand_blue_with_white_text(computed) -> None:
    assert computed["primary"], "no primary buttons found"
    wrong = [
        b for b in computed["primary"]
        if normalize_color(b["background-color"]) != C.BRAND_BLUE or normalize_color(b["color"]) != C.SURFACE_WHITE
    ]
    assert not wrong, f"primary buttons not `{C.BRAND_BLUE}` / white: {wrong}"


def test_secondary_buttons_are_outlined_with_blue_text(computed) -> None:
    assert computed["secondary"], "no secondary buttons found"
    wrong = [
        b for b in computed["secondary"]
        if _border(b, "top") != ("1px", "solid", C.HAIRLINE) or normalize_color(b["color"]) != C.BRAND_BLUE
    ]
    assert not wrong, f"secondary buttons not `1px solid {C.HAIRLINE}` with {C.BRAND_BLUE} text: {wrong}"


def test_data_table_header_row_and_dividers(computed) -> None:
    header_bgs = {normalize_color(th["background-color"]) for th in computed["th"]}
    row_bg = normalize_color(computed["theadRow"]["background-color"]) or normalize_color(computed["thead"]["background-color"])
    assert header_bgs == {C.TABLE_HEADER_BG} or (header_bgs == {None} and row_bg == C.TABLE_HEADER_BG), (
        f"report table header background is {header_bgs} / row {row_bg}, contract says {C.TABLE_HEADER_BG}"
    )
    dividers = {_border(computed["td"], "bottom"), _border(computed["tr"], "bottom")}
    assert ("1px", "solid", C.TABLE_DIVIDER) in dividers, f"report table row dividers are {dividers}"


def test_info_banners_have_4px_blue_left_border_on_tinted_surface(computed) -> None:
    banners = computed["banners"]
    assert banners, "no .gcp-callout-banner elements found"
    assert all(b["border-left-width"] == "4px" and b["border-left-style"] == "solid" for b in banners), banners
    info = [
        b for b in banners
        if normalize_color(b["border-left-color"]) == C.BRAND_BLUE and normalize_color(b["background-color"]) == C.INFO_SURFACE
    ]
    assert info, f"no info banner with `border-left: 4px solid {C.BRAND_BLUE}` on {C.INFO_SURFACE}: {banners}"


# ---- 2.11 Run -> results rendering with a canned run (hermetic) -------------------------------------


@pytest.fixture(scope="module")
def canned_results() -> DomRun:
    """Drive the real Run button against canned POST /api/eval/run + GET /api/runs/<id> fixtures."""
    return run_dom(
        JEV_SCAN_JS
        + RUN_HELPERS_JS
        + RESULTS_SNAPSHOT_JS
        + """
        h.type('custom-suite-name-input', 'Persisted Suite Name');
        h.type('repo-address-input', '/tmp/persisted-repo');
        h.check('input[name="exec-mode"][value="mock"]', true);
        h.click('#tab-run');
        const before = { run: h.el('tab-run').getAttribute('data-complete'), results: h.el('tab-results').getAttribute('data-complete') };
        h.click('run-eval-btn');
        await waitForRunToFinish(20000);
        h.click('#tab-results');
        return {
          before,
          ...resultsSnapshot(args.s1Panel),
          form: { suite: h.el('custom-suite-name-input').value, repo: h.el('repo-address-input').value,
                  mode: h.$('input[name="exec-mode"]:checked').value },
        };
        """,
        fixtures=fx.run_fixtures(),
        args={"s1Panel": C.SYSTEM1_RESULTS_PANEL_ID},
        timeout=60,
    )


def _column(result: Dict[str, Any], header: str) -> int:
    assert header in result["headers"], f"report table has no {header!r} column: {result['headers']}"
    return result["headers"].index(header)


def _cell(row: List[Dict[str, Any]], column: int) -> str:
    """Text of the cell covering ``column`` (honours colspan)."""
    position = 0
    for cell in row:
        if position <= column < position + cell["span"]:
            return cell["text"]
        position += cell["span"]
    raise AssertionError(f"row has no cell for column {column}: {row}")


def test_run_button_posts_the_composed_configuration(canned_results: DomRun) -> None:
    posts = [f for f in canned_results.fetches if f["method"] == "POST" and f["path"] == "/api/eval/run"]
    assert len(posts) == 1, f"expected exactly one POST /api/eval/run, got {len(posts)}"
    body = posts[0]["body"]
    assert body["mode"] == "mock" and body["scenario_ids"] == ["storage_operations"]
    assert body["suite_name"] == "Persisted Suite Name"
    assert body["model_alias"] and body["harness"] == "agy"
    assert body["no_critics"] is False


def test_completed_run_shows_report_in_results_tab(canned_results: DomRun) -> None:
    r = canned_results.result
    _assert_single_active(r["tabs"], "results")
    assert r["reportShown"] is True, "the evaluation report section must be displayed after a run"
    assert r["emptyStateShown"] is False, "the 'no results yet' empty state must disappear after a run"
    assert not canned_results.dialogs, f"unexpected dialogs: {canned_results.dialogs}"
    assert not canned_results.console_errors, canned_results.console_errors


def test_report_rows_align_with_header_columns(canned_results: DomRun) -> None:
    r = canned_results.result
    assert r["headers"] == C.REPORT_TABLE_COLUMNS
    assert len(r["rows"]) == 2, f"expected one row per test, got {len(r['rows'])}"
    for row in r["rows"]:
        assert sum(c["span"] for c in row) == len(r["headers"]), f"row has {sum(c['span'] for c in row)} cells: {row}"


def test_report_renders_system1_rubric_scores(canned_results: DomRun) -> None:
    r = canned_results.result
    col = _column(r, "System 1 (Decision 1)")
    first, second = _cell(r["rows"][0], col), _cell(r["rows"][1], col)
    assert re.search(r"(?<![\d.])5(\.0)?\s*/\s*5\b", first), f"test 1 System 1 cell shows {first!r}, payload score is 5"
    assert re.search(r"(?<![\d.])2(\.0)?\s*/\s*5\b", second), f"test 2 System 1 cell shows {second!r}, payload score is 2"
    assert any("storage_operations" in c["text"] for c in r["rows"][0]) and any("easy_deployment" in c["text"] for c in r["rows"][1])


def test_report_renders_system1_tokens_and_cost(canned_results: DomRun) -> None:
    r = canned_results.result
    col = _column(r, "System 1 Tok / Cost")
    first, second = _cell(r["rows"][0], col), _cell(r["rows"][1], col)
    assert _shows_int(first, 583), f"test 1 System 1 tokens cell shows {first!r}, payload has 583"
    _assert_shows_usd(first, 0.000418, "System 1 cost of test 1")
    assert _shows_int(second, 1204), f"test 2 System 1 tokens cell shows {second!r}, payload has 1204"
    _assert_shows_usd(second, 0.000861, "System 1 cost of test 2")


def test_report_shows_system1_token_and_cost_totals(canned_results: DomRun) -> None:
    r = canned_results.result
    places = {"table footer": _cell(r["footer"][0], _column(r, "System 1 Tok / Cost")) if r["footer"] else "", "summary": r["summary"]}
    assert any(_shows_int(text, 1787) for text in places.values()), f"report.total_system1_tokens (1787) is not shown: {places}"
    shown = False
    for text in places.values():
        try:
            _assert_shows_usd(text, 0.001279, "total")
            shown = True
        except AssertionError:
            continue
    assert shown, f"report.total_system1_cost_usd ($0.001279) is not shown: {places}"


def test_system1_results_panel_breaks_down_every_scenario(canned_results: DomRun) -> None:
    r = canned_results.result
    text = r["s1PanelText"]
    assert r["s1PanelShown"] is True
    assert C.SYSTEM1_SHORT_NAME in text
    for needle in (
        "storage_operations", "easy_deployment",  # one breakdown per test
        "Exceptional / Optimal", "Poor / Flawed",  # rubric rating
        "Canned System 1 reasoning for storage_operations.",  # reasoning
        "storage_operations_health_check", "easy_deployment_iam_check",  # checks_evaluated
        "fixture_anomaly_latency_spike",  # detected_anomalies
    ):
        assert needle in text, f"System 1 breakdown is missing {needle!r}"
    assert re.search(r"(?<![\d.])5\s*/\s*5\b", text) and re.search(r"(?<![\d.])2\s*/\s*5\b", text), "rubric scores missing"
    assert _shows_int(text, 583) and _shows_int(text, 1204), "per-test System 1 token counts missing"


def test_system1_results_panel_flags_deterministic_fallback_with_remediation(canned_results: DomRun) -> None:
    r = canned_results.result
    assert re.search(r"fallback", r["s1PanelText"], re.IGNORECASE), "deterministic_fallback grading needs a warning badge"
    assert fx.FALLBACK_REMEDIATION in r["s1PanelText"], "error.remediation must be shown for deterministic_fallback"


def test_system1_results_panel_has_no_fallback_warning_for_normal_grading() -> None:
    run = run_dom(
        RUN_HELPERS_JS
        + """
        h.check('input[name="exec-mode"][value="mock"]', true);
        h.click('#tab-run');
        h.click('run-eval-btn');
        await waitForRunToFinish(20000);
        const panel = h.el(args.s1Panel);
        return { shown: h.isDisplayed(panel), text: h.norm(panel.textContent) };
        """,
        fixtures=fx.run_fixtures(fallback=False),
        args={"s1Panel": C.SYSTEM1_RESULTS_PANEL_ID},
    )
    assert "easy_deployment" in run.result["text"]
    assert not re.search(r"fallback", run.result["text"], re.IGNORECASE), "fallback warning shown for a normally graded run"
    assert fx.FALLBACK_REMEDIATION not in run.result["text"]


def test_report_names_gemini_decision_1_and_average_rubric(canned_results: DomRun) -> None:
    r = canned_results.result
    report_text = f"{r['subtitle']} {r['summary']}"
    assert C.SYSTEM1_SHORT_NAME in report_text, report_text
    shown = [float(v) for v in re.findall(r"(\d+(?:\.\d+)?)\s*/\s*5(?![\d.])", report_text)]
    assert 3.5 in shown, f"report.avg_system1_rubric_score (3.5) is not shown; rubric values shown: {shown}"


def test_run_tab_telemetry_shows_system1_phase_and_tokens(canned_results: DomRun) -> None:
    t = canned_results.result["telemetry"]
    assert re.fullmatch(r"40\s*ms", t["ms"]), f"System 1 phase timer shows {t['ms']!r} (timing.phase_timings_ms.system1_evaluation = 40)"
    assert _digits(t["tokens"]) == "1787", f"System 1 token stat shows {t['tokens']!r} (token_usage.system1.total_tokens = 1787)"
    bar = re.fullmatch(r"(\d+(?:\.\d+)?)%", t["bar"] or "")
    assert bar and 0 < float(bar.group(1)) <= 100, f"System 1 phase bar width is {t['bar']!r} for a 40 ms phase"


def test_completed_run_marks_run_and_results_tabs_complete(canned_results: DomRun) -> None:
    r = canned_results.result
    assert r["before"] == {"run": "false", "results": "false"}
    flags = {t["key"]: t["complete"] for t in r["tabs"]["tabs"]}
    assert flags["run"] == "true" and flags["results"] == "true", flags


def test_inputs_entered_before_the_run_survive_it(canned_results: DomRun) -> None:
    assert canned_results.result["form"] == {"suite": "Persisted Suite Name", "repo": "/tmp/persisted-repo", "mode": "mock"}


def test_results_never_mention_jev(canned_results: DomRun) -> None:
    assert not canned_results.result["jev"], "\n".join(canned_results.result["jev"])


def test_csv_export_contains_system1_columns(canned_results: DomRun) -> None:
    assert canned_results.result["exportFound"], "no CSV export control in the Results & Export panel"
    downloads = [d for d in canned_results.downloads if (d.get("filename") or "").endswith(".csv")]
    assert len(downloads) == 1, f"expected one CSV download, got {canned_results.downloads}"
    rows = list(csv.DictReader(io.StringIO(downloads[0]["text"])))
    assert len(rows) == 2
    missing = [c for c in C.CSV_SYSTEM1_COLUMNS if c not in rows[0]]
    assert not missing, f"CSV export lacks System 1 columns: {missing}"
    assert rows[0]["system1_critic_model"] == C.SYSTEM1_MODEL_ID
    assert rows[0]["system1_rubric_score"] == "5" and rows[0]["system1_tokens"] == "583"
    assert rows[1]["system1_grading_source"] == "deterministic_fallback"
    assert float(rows[1]["system1_cost_usd"]) == pytest.approx(0.000861)
