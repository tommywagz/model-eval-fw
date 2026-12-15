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

"""Stdlib-only static HTML / CSS / JS helpers for the DevBench UI contract tests.

``parse_html`` builds a small element tree with :mod:`html.parser` (tolerant of
void elements, implied end tags and stray end tags, roughly like a browser).
``parse_css`` flattens a stylesheet into ``CssRule`` objects.  The JS helpers
strip comments / extract string literals so tests can reason about user-facing
strings and looked-up element ids without executing the script.

Test-support code only; NOT part of the application.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Callable, Dict, Iterator, List, Optional, Tuple, Union

VOID_ELEMENTS = frozenset(
    "area base br col embed hr img input link meta param source track wbr".split()
)
_P_CLOSERS = frozenset(
    (
        "address article aside blockquote details dialog div dl fieldset figcaption figure footer form "
        "h1 h2 h3 h4 h5 h6 header hgroup hr main menu nav ol p pre section summary table ul"
    ).split()
)
_SPECIAL = frozenset(
    (
        "address article aside blockquote body button caption center col colgroup dd details dir div dl dt "
        "fieldset figcaption figure footer form h1 h2 h3 h4 h5 h6 head header hgroup hr html iframe li main "
        "menu nav ol p pre section select summary table tbody td tfoot th thead tr ul"
    ).split()
)
_SCOPE_BOUNDARIES = frozenset("html table td th caption template object marquee applet".split())
_TABLE_END_TAGS = frozenset("table tbody thead tfoot tr td th caption".split())


class Element:
    """A parsed HTML element (or the synthetic ``#document`` root)."""

    __slots__ = ("tag", "attrs", "children", "parent", "line")

    def __init__(self, tag: str, attrs: Optional[Dict[str, str]] = None, line: int = 0) -> None:
        self.tag = tag
        self.attrs: Dict[str, str] = attrs or {}
        self.children: List[Union["Element", str]] = []
        self.parent: Optional["Element"] = None
        self.line = line

    # -- attributes -----------------------------------------------------
    def get(self, name: str, default: Optional[str] = None) -> Optional[str]:
        return self.attrs.get(name, default)

    def has(self, name: str) -> bool:
        return name in self.attrs

    @property
    def id(self) -> Optional[str]:
        return self.attrs.get("id")

    @property
    def classes(self) -> List[str]:
        return (self.attrs.get("class") or "").split()

    # -- traversal ------------------------------------------------------
    def iter(self) -> Iterator["Element"]:
        """Descendant elements in document order (excluding ``self``)."""
        stack = [c for c in reversed(self.children) if isinstance(c, Element)]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(c for c in reversed(node.children) if isinstance(c, Element))

    def find_all(self, pred: Callable[["Element"], bool]) -> List["Element"]:
        return [e for e in self.iter() if pred(e)]

    def find(self, pred: Callable[["Element"], bool]) -> Optional["Element"]:
        for e in self.iter():
            if pred(e):
                return e
        return None

    def by_id(self, element_id: str) -> Optional["Element"]:
        return self.find(lambda e: e.attrs.get("id") == element_id)

    def by_attr(self, name: str, value: Optional[str] = None) -> List["Element"]:
        if value is None:
            return self.find_all(lambda e: name in e.attrs)
        return self.find_all(lambda e: e.attrs.get(name) == value)

    def by_class(self, cls: str) -> List["Element"]:
        return self.find_all(lambda e: cls in e.classes)

    def by_tag(self, tag: str) -> List["Element"]:
        return self.find_all(lambda e: e.tag == tag)

    @property
    def element_children(self) -> List["Element"]:
        return [c for c in self.children if isinstance(c, Element)]

    def ancestors(self) -> Iterator["Element"]:
        node = self.parent
        while node is not None:
            yield node
            node = node.parent

    def closest(self, pred: Callable[["Element"], bool]) -> Optional["Element"]:
        node: Optional[Element] = self
        while node is not None:
            if pred(node):
                return node
            node = node.parent
        return None

    def contains(self, other: "Element") -> bool:
        return other is self or any(a is self for a in other.ancestors())

    # -- text -----------------------------------------------------------
    def iter_text(self) -> Iterator[Tuple[str, "Element"]]:
        """Yield ``(text, parent_element)`` for every descendant text node."""
        for child in self.children:
            if isinstance(child, str):
                yield child, self
            else:
                yield from child.iter_text()

    @property
    def text(self) -> str:
        """Whitespace-normalised text content (script/style contents excluded)."""
        parts = [t for t, parent in self.iter_text() if parent.tag not in ("script", "style")]
        return re.sub(r"\s+", " ", "".join(parts)).strip()

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        ident = f"#{self.id}" if self.id else ""
        return f"<{self.tag}{ident} line={self.line}>"


class _TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Element("#document")
        self.stack: List[Element] = [self.root]
        self.anomalies: List[str] = []

    # -- helpers --------------------------------------------------------
    def _in_scope(self, name: str, extra: frozenset = frozenset()) -> bool:
        for el in reversed(self.stack[1:]):
            if el.tag == name:
                return True
            if el.tag in _SCOPE_BOUNDARIES or el.tag in extra:
                return False
        return False

    def _pop_until(self, name: str) -> None:
        while len(self.stack) > 1:
            if self.stack.pop().tag == name:
                return

    def _truncate_at(self, names: frozenset, stop: frozenset) -> None:
        for idx in range(len(self.stack) - 1, 0, -1):
            tag = self.stack[idx].tag
            if tag in names:
                del self.stack[idx:]
                return
            if tag in stop:
                return

    # -- HTMLParser callbacks -------------------------------------------
    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        attr_map: Dict[str, str] = {}
        for key, value in attrs:
            if key not in attr_map:  # first occurrence wins, like browsers
                attr_map[key] = "" if value is None else value
        in_svg = any(el.tag == "svg" for el in self.stack)
        if not in_svg:
            if tag in _P_CLOSERS and self._in_scope("p", frozenset({"button"})):
                self._pop_until("p")
            if tag == "li" and self._in_scope("li", frozenset({"ol", "ul"})):
                self._pop_until("li")
            if tag == "option" and self.stack[-1].tag == "option":
                self.stack.pop()
            if tag == "optgroup":
                if self.stack[-1].tag == "option":
                    self.stack.pop()
                if self.stack[-1].tag == "optgroup":
                    self.stack.pop()
            if tag == "button" and self._in_scope("button"):
                self._pop_until("button")
            if tag == "tr":
                self._truncate_at(frozenset({"tr"}), frozenset({"table", "tbody", "thead", "tfoot", "template"}))
            if tag in ("td", "th"):
                self._truncate_at(frozenset({"td", "th"}), frozenset({"tr", "table", "template"}))
            if tag in ("tbody", "thead", "tfoot"):
                self._truncate_at(frozenset({"tbody", "thead", "tfoot"}), frozenset({"table", "template"}))
        el = Element(tag, attr_map, self.getpos()[0])
        el.parent = self.stack[-1]
        self.stack[-1].children.append(el)
        if tag in VOID_ELEMENTS and not in_svg:
            return
        self.stack.append(el)

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        in_svg = tag == "svg" or any(el.tag == "svg" for el in self.stack)
        self.handle_starttag(tag, attrs)
        # `<x/>` only self-closes foreign (SVG) elements and void elements.
        if in_svg and self.stack[-1].tag == tag:
            self.stack.pop()

    def handle_endtag(self, tag: str) -> None:
        if tag in ("body", "html"):
            return
        if tag in VOID_ELEMENTS:
            return
        table_end = tag in _TABLE_END_TAGS
        for idx in range(len(self.stack) - 1, 0, -1):
            el = self.stack[idx]
            if el.tag == tag:
                if idx != len(self.stack) - 1:
                    unclosed = ", ".join(f"<{e.tag}> (line {e.line})" for e in self.stack[idx + 1 :])
                    self.anomalies.append(f"line {self.getpos()[0]}: </{tag}> implicitly closed {unclosed}")
                del self.stack[idx:]
                return
            if el.tag in _SPECIAL and tag not in _SPECIAL:
                break
            if table_end:
                if el.tag in ("table", "template"):
                    break
            elif el.tag in _SCOPE_BOUNDARIES:
                break
        self.anomalies.append(f"line {self.getpos()[0]}: stray end tag </{tag}> ignored")

    def handle_data(self, data: str) -> None:
        if data:
            self.stack[-1].children.append(data)


def parse_html(text: str) -> Element:
    """Parse an HTML document into an :class:`Element` tree rooted at ``#document``."""
    builder = _TreeBuilder()
    builder.feed(text)
    builder.close()
    root = builder.root
    # stash diagnostics on the root for optional inspection
    root.attrs["__anomalies__"] = "\n".join(builder.anomalies)
    return root


# ---------------------------------------------------------------------------
# CSS
# ---------------------------------------------------------------------------


@dataclass
class CssRule:
    selector: str
    declarations: Dict[str, str]
    media: Tuple[str, ...] = field(default_factory=tuple)

    @property
    def selectors(self) -> List[str]:
        return [normalize_selector(s) for s in _split_top_level(self.selector, ",")]


def strip_css_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def _split_top_level(text: str, sep: str) -> List[str]:
    out: List[str] = []
    depth = 0
    quote: Optional[str] = None
    cur: List[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if quote:
            cur.append(ch)
            if ch == "\\" and i + 1 < len(text):
                i += 1
                cur.append(text[i])
            elif ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
            cur.append(ch)
        elif ch in "([":
            depth += 1
            cur.append(ch)
        elif ch in ")]":
            depth -= 1
            cur.append(ch)
        elif ch == sep and depth == 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    out.append("".join(cur))
    return [part.strip() for part in out if part.strip()]


def normalize_selector(selector: str) -> str:
    """Collapse whitespace and normalise attribute-selector quoting."""
    s = re.sub(r"\s+", " ", selector.strip())
    s = re.sub(r"\[\s*([^\]=~|^$*\s]+)\s*([~|^$*]?=)\s*'([^']*)'\s*\]", r'[\1\2"\3"]', s)
    s = re.sub(r"\[\s*([^\]=~|^$*\s]+)\s*([~|^$*]?=)\s*\"([^\"]*)\"\s*\]", r'[\1\2"\3"]', s)
    s = re.sub(r"\[\s*([^\]=~|^$*\s]+)\s*([~|^$*]?=)\s*([^\]\"'\s]+)\s*\]", r'[\1\2"\3"]', s)
    s = re.sub(r"\s*([>+~])\s*", r" \1 ", s)
    return s


def _parse_declarations(body: str) -> Dict[str, str]:
    decls: Dict[str, str] = {}
    for part in _split_top_level(body, ";"):
        if ":" not in part:
            continue
        name, value = part.split(":", 1)
        name = name.strip()
        key = name if name.startswith("--") else name.lower()
        decls.pop(key, None)
        decls[key] = re.sub(r"\s+", " ", value.strip())
    return decls


def _block_end(text: str, open_idx: int) -> int:
    depth = 0
    quote: Optional[str] = None
    i = open_idx
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return len(text)


def parse_css(text: str) -> List[CssRule]:
    """Flatten a stylesheet into style rules (recursing into @media / @supports)."""
    rules: List[CssRule] = []

    def walk(src: str, media: Tuple[str, ...]) -> None:
        i = 0
        while i < len(src):
            m = re.compile(r"[{;}]").search(src, i)
            if not m:
                break
            prelude = src[i : m.start()].strip()
            if m.group() != "{":
                i = m.end()
                continue
            end = _block_end(src, m.start())
            body = src[m.start() + 1 : end]
            i = end + 1
            if prelude.startswith("@"):
                name = re.match(r"@([a-zA-Z-]+)", prelude).group(1).lower()  # type: ignore[union-attr]
                if name == "media":
                    walk(body, media + (prelude[len("@media") :].strip(),))
                elif name in ("supports", "layer", "container"):
                    walk(body, media)
                continue
            if prelude:
                rules.append(CssRule(re.sub(r"\s+", " ", prelude), _parse_declarations(body), media))

    walk(strip_css_comments(text), ())
    return rules


def root_custom_properties(rules: List[CssRule]) -> Dict[str, str]:
    """Custom properties declared in top-level (non-@media) ``:root`` rules; later wins."""
    props: Dict[str, str] = {}
    for rule in rules:
        if rule.media:
            continue
        if any(sel in (":root", "html", ":root, html") for sel in rule.selectors):
            for key, value in rule.declarations.items():
                if key.startswith("--"):
                    props[key] = value
    return props


def resolve_css_vars(value: str, custom: Dict[str, str], _depth: int = 0) -> str:
    if "var(" not in value or _depth > 20:
        return value

    def repl(match: "re.Match[str]") -> str:
        name = match.group(1).strip()
        fallback = match.group(2)
        if name in custom:
            return resolve_css_vars(custom[name], custom, _depth + 1)
        return resolve_css_vars(fallback.strip(), custom, _depth + 1) if fallback else ""

    return re.sub(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*(?:\([^()]*\)[^()]*)*))?\)", repl, value)


def normalize_color(value: Optional[str]) -> Optional[str]:
    """Lower-case hex form for hex / rgb() colours (``#fff`` -> ``#ffffff``)."""
    if value is None:
        return None
    v = value.strip().lower()
    m = re.fullmatch(r"#([0-9a-f]{3})", v)
    if m:
        return "#" + "".join(ch * 2 for ch in m.group(1))
    if re.fullmatch(r"#[0-9a-f]{6}", v):
        return v
    m = re.fullmatch(r"rgba?\(\s*(\d+)\s*[, ]\s*(\d+)\s*[, ]\s*(\d+)\s*(?:[,/]\s*(1|1\.0+|100%)\s*)?\)", v)
    if m:
        return "#" + "".join(f"{int(m.group(i)):02x}" for i in (1, 2, 3))
    if v == "white":
        return "#ffffff"
    if v == "black":
        return "#000000"
    return v


# ---------------------------------------------------------------------------
# JavaScript (lexical helpers only - nothing is executed)
# ---------------------------------------------------------------------------

_REGEX_PRECEDING_KEYWORDS = frozenset(
    "return typeof instanceof in of new delete void throw case do else yield await".split()
)
_REGEX_PRECEDING_CHARS = frozenset("(,=:[!&|?{;+-*%<>~^")


@dataclass
class JsToken:
    kind: str  # "comment" | "string" | "template" | "regex" | "code"
    text: str  # raw source text (strings / template chunks: contents without the quotes)
    line: int


def js_lex(source: str) -> List[JsToken]:
    """Tokenise JavaScript into comments, string literals, template chunks, regex literals and code.

    Handles nested template literals (``${ ... `inner` ... }``) and tells regex
    literals from division with the usual "previous significant token" heuristic.
    """
    tokens: List[JsToken] = []
    n = len(source)

    def line_of(pos: int) -> int:
        return source.count("\n", 0, pos) + 1

    def lex_code(i: int, stop_at_brace: bool) -> int:
        depth = 0
        prev_sig = ""  # last significant char / identifier word
        code_start = i

        def flush(end: int) -> None:
            if end > code_start:
                tokens.append(JsToken("code", source[code_start:end], line_of(code_start)))

        while i < n:
            ch = source[i]
            nxt = source[i + 1] if i + 1 < n else ""
            if ch == "/" and nxt == "/":
                flush(i)
                end = source.find("\n", i)
                end = n if end == -1 else end
                tokens.append(JsToken("comment", source[i:end], line_of(i)))
                i = code_start = end
                continue
            if ch == "/" and nxt == "*":
                flush(i)
                end = source.find("*/", i + 2)
                end = n if end == -1 else end + 2
                tokens.append(JsToken("comment", source[i:end], line_of(i)))
                i = code_start = end
                continue
            if ch in "\"'":
                flush(i)
                j = i + 1
                while j < n and source[j] != ch and source[j] != "\n":
                    j += 2 if source[j] == "\\" else 1
                tokens.append(JsToken("string", source[i + 1 : j], line_of(i)))
                i = code_start = min(n, j + 1)
                prev_sig = "str"
                continue
            if ch == "`":
                flush(i)
                i = lex_template(i + 1)
                code_start = i
                prev_sig = "str"
                continue
            if ch == "/":
                regex_ok = prev_sig == "" or prev_sig in _REGEX_PRECEDING_KEYWORDS or (
                    len(prev_sig) == 1 and prev_sig in _REGEX_PRECEDING_CHARS
                )
                if regex_ok:
                    j = i + 1
                    in_class = False
                    closed = False
                    while j < n and source[j] != "\n":
                        cj = source[j]
                        if cj == "\\":
                            j += 2
                            continue
                        if cj == "[":
                            in_class = True
                        elif cj == "]":
                            in_class = False
                        elif cj == "/" and not in_class:
                            closed = True
                            break
                        j += 1
                    if closed:
                        flush(i)
                        j += 1
                        while j < n and source[j].isalpha():
                            j += 1
                        tokens.append(JsToken("regex", source[i:j], line_of(i)))
                        i = code_start = j
                        prev_sig = "regex"
                        continue
                prev_sig = "/"
                i += 1
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                if stop_at_brace and depth == 0:
                    flush(i)
                    return i
                depth -= 1
            if ch.isalnum() or ch in "_$":
                j = i
                while j < n and (source[j].isalnum() or source[j] in "_$"):
                    j += 1
                prev_sig = source[i:j]
                i = j
                continue
            if not ch.isspace():
                prev_sig = ch
            i += 1
        flush(n)
        return n

    def lex_template(i: int) -> int:
        chunk_start = i
        while i < n:
            ch = source[i]
            if ch == "\\":
                i += 2
                continue
            if ch == "`":
                tokens.append(JsToken("template", source[chunk_start:i], line_of(chunk_start)))
                return i + 1
            if ch == "$" and i + 1 < n and source[i + 1] == "{":
                tokens.append(JsToken("template", source[chunk_start:i], line_of(chunk_start)))
                i = lex_code(i + 2, True)
                i = min(n, i + 1)  # skip the closing brace
                chunk_start = i
                continue
            i += 1
        tokens.append(JsToken("template", source[chunk_start:n], line_of(chunk_start)))
        return n

    lex_code(0, False)
    return tokens


def js_strip_comments(source: str) -> str:
    """Source with comments blanked out (string / template / regex literals are kept verbatim)."""
    out: List[str] = []
    pos = 0
    for match_start, match_end in _comment_spans(source):
        out.append(source[pos:match_start])
        out.append(" ")
        pos = match_end
    out.append(source[pos:])
    return "".join(out)


def _comment_spans(source: str) -> List[Tuple[int, int]]:
    spans: List[Tuple[int, int]] = []
    cursor = 0
    for tok in js_lex(source):
        if tok.kind != "comment":
            continue
        start = source.index(tok.text, cursor)
        spans.append((start, start + len(tok.text)))
        cursor = start + len(tok.text)
    return spans


def js_string_literals(source: str) -> List[Tuple[str, int]]:
    """``(text, line)`` for every string literal and template-literal text chunk."""
    return [(t.text, t.line) for t in js_lex(source) if t.kind in ("string", "template") and t.text]


def js_code_only(source: str) -> str:
    """Only executable code: comments, strings, templates and regex literals removed."""
    return " ".join(t.text for t in js_lex(source) if t.kind == "code")
