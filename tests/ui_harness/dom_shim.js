/**
 * @license
 * Copyright 2026-2027 Google LLC
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */

'use strict';
/**
 * Dependency-free DOM shim for the DevBench Evaluation Studio UI tests.
 *
 * Plain Node (no jsdom / playwright).  Provides:
 *   - a tolerant HTML tokenizer + tree builder (also used for innerHTML /
 *     insertAdjacentHTML so dynamically rendered markup is queryable),
 *   - Node / Text / Comment / Element / DocumentFragment / Document classes,
 *   - reflected form state (value / checked / selected / disabled / hidden),
 *   - classList / style / dataset,
 *   - a CSS selector engine (tag, #id, .class, [attr] with = ~= |= ^= $= *=,
 *     compound selectors, descendant / child / sibling combinators, comma
 *     lists, :checked, :disabled, :enabled, :not(), :is(), structural pseudos),
 *   - DOM events with capture / target / bubble phases, preventDefault,
 *     stopPropagation, inline `on*="..."` attribute handlers,
 *   - focus management (document.activeElement) and click() activation
 *     behaviour for checkboxes, radios and labels.
 *
 * This file is test-support code only; it is NOT part of the application.
 */

const HTML_NS = 'http://www.w3.org/1999/xhtml';
const SVG_NS = 'http://www.w3.org/2000/svg';

const VOID_ELEMENTS = new Set([
  'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr',
]);
const RAW_TEXT_ELEMENTS = new Set(['script', 'style']);
const RCDATA_ELEMENTS = new Set(['textarea', 'title']);

// Elements whose start tag implicitly closes an open <p>.
const P_CLOSERS = new Set([
  'address', 'article', 'aside', 'blockquote', 'details', 'dialog', 'div', 'dl', 'fieldset', 'figcaption', 'figure',
  'footer', 'form', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'header', 'hgroup', 'hr', 'main', 'menu', 'nav', 'ol', 'p',
  'pre', 'section', 'summary', 'table', 'ul',
]);
// "Special" elements (HTML spec): a stray inline end tag never closes through one of these.
const SPECIAL_ELEMENTS = new Set([
  'address', 'article', 'aside', 'blockquote', 'body', 'button', 'caption', 'center', 'col', 'colgroup', 'dd',
  'details', 'dir', 'div', 'dl', 'dt', 'fieldset', 'figcaption', 'figure', 'footer', 'form', 'h1', 'h2', 'h3', 'h4',
  'h5', 'h6', 'head', 'header', 'hgroup', 'hr', 'html', 'iframe', 'li', 'main', 'menu', 'nav', 'ol', 'p', 'pre',
  'section', 'select', 'summary', 'table', 'tbody', 'td', 'tfoot', 'th', 'thead', 'tr', 'ul',
]);
const SCOPE_BOUNDARIES = new Set(['html', 'table', 'td', 'th', 'caption', 'template', 'object', 'marquee', 'applet']);

const NAMED_ENTITIES = {
  amp: '&', lt: '<', gt: '>', quot: '"', apos: "'", nbsp: '\u00a0', copy: '\u00a9', reg: '\u00ae', trade: '\u2122',
  hellip: '\u2026', mdash: '\u2014', ndash: '\u2013', lsquo: '\u2018', rsquo: '\u2019', ldquo: '\u201c',
  rdquo: '\u201d', laquo: '\u00ab', raquo: '\u00bb', lsaquo: '\u2039', rsaquo: '\u203a', bull: '\u2022',
  middot: '\u00b7', times: '\u00d7', divide: '\u00f7', larr: '\u2190', rarr: '\u2192', uarr: '\u2191',
  darr: '\u2193', harr: '\u2194', nearr: '\u2197', searr: '\u2198', nwarr: '\u2196', swarr: '\u2199',
  check: '\u2713', cross: '\u2717', deg: '\u00b0', plusmn: '\u00b1', micro: '\u00b5', para: '\u00b6',
  sect: '\u00a7', euro: '\u20ac', pound: '\u00a3', yen: '\u00a5', cent: '\u00a2', Delta: '\u0394',
  delta: '\u03b4', rarrhk: '\u21aa', zwj: '\u200d', zwnj: '\u200c', ensp: '\u2002', emsp: '\u2003',
  thinsp: '\u2009', le: '\u2264', ge: '\u2265', ne: '\u2260', infin: '\u221e', minus: '\u2212',
};

function decodeEntities(text) {
  if (text.indexOf('&') === -1) return text;
  return text.replace(/&(?:#[xX]([0-9a-fA-F]+);?|#([0-9]+);?|([a-zA-Z][a-zA-Z0-9]*);)/g, (m, hex, dec, name) => {
    if (hex !== undefined || dec !== undefined) {
      const cp = hex !== undefined ? parseInt(hex, 16) : parseInt(dec, 10);
      if (!Number.isFinite(cp) || cp <= 0 || cp > 0x10ffff) return '\ufffd';
      try {
        return String.fromCodePoint(cp);
      } catch (e) {
        return '\ufffd';
      }
    }
    return Object.prototype.hasOwnProperty.call(NAMED_ENTITIES, name) ? NAMED_ENTITIES[name] : m;
  });
}

function escapeText(s) {
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

function escapeAttr(s) {
  return String(s).replace(/&/g, '&amp;').replace(/"/g, '&quot;');
}

class DOMException_ extends Error {
  constructor(message, name) {
    super(message);
    this.name = name || 'Error';
  }
}

// ============================================================================
// Events
// ============================================================================

class Event_ {
  constructor(type, init) {
    const o = init || {};
    this.type = String(type);
    this.bubbles = Boolean(o.bubbles);
    this.cancelable = Boolean(o.cancelable);
    this.composed = Boolean(o.composed);
    this.defaultPrevented = false;
    this.target = null;
    this.currentTarget = null;
    this.eventPhase = 0;
    this.isTrusted = false;
    this.timeStamp = Date.now();
    this._stop = false;
    this._stopImmediate = false;
    this._path = [];
  }
  preventDefault() {
    if (this.cancelable) this.defaultPrevented = true;
  }
  stopPropagation() {
    this._stop = true;
  }
  stopImmediatePropagation() {
    this._stop = true;
    this._stopImmediate = true;
  }
  composedPath() {
    return this._path.slice();
  }
  get srcElement() {
    return this.target;
  }
  get returnValue() {
    return !this.defaultPrevented;
  }
  set returnValue(v) {
    if (v === false) this.preventDefault();
  }
  get cancelBubble() {
    return this._stop;
  }
  set cancelBubble(v) {
    if (v) this._stop = true;
  }
}
Event_.NONE = 0;
Event_.CAPTURING_PHASE = 1;
Event_.AT_TARGET = 2;
Event_.BUBBLING_PHASE = 3;

class UIEvent_ extends Event_ {
  constructor(type, init) {
    super(type, init);
    const o = init || {};
    this.detail = o.detail || 0;
    this.view = o.view || null;
  }
}

class MouseEvent_ extends UIEvent_ {
  constructor(type, init) {
    super(type, init);
    const o = init || {};
    this.button = o.button || 0;
    this.buttons = o.buttons || 0;
    this.clientX = o.clientX || 0;
    this.clientY = o.clientY || 0;
    this.ctrlKey = Boolean(o.ctrlKey);
    this.shiftKey = Boolean(o.shiftKey);
    this.altKey = Boolean(o.altKey);
    this.metaKey = Boolean(o.metaKey);
    this.relatedTarget = o.relatedTarget || null;
  }
}

class KeyboardEvent_ extends UIEvent_ {
  constructor(type, init) {
    super(type, init);
    const o = init || {};
    this.key = o.key === undefined ? '' : String(o.key);
    this.code = o.code === undefined ? '' : String(o.code);
    this.keyCode = o.keyCode || 0;
    this.which = o.which || this.keyCode;
    this.ctrlKey = Boolean(o.ctrlKey);
    this.shiftKey = Boolean(o.shiftKey);
    this.altKey = Boolean(o.altKey);
    this.metaKey = Boolean(o.metaKey);
    this.repeat = Boolean(o.repeat);
    this.isComposing = false;
  }
  getModifierState(k) {
    return Boolean({ Control: this.ctrlKey, Shift: this.shiftKey, Alt: this.altKey, Meta: this.metaKey }[k]);
  }
}

class FocusEvent_ extends UIEvent_ {
  constructor(type, init) {
    super(type, init);
    this.relatedTarget = (init && init.relatedTarget) || null;
  }
}

class InputEvent_ extends UIEvent_ {
  constructor(type, init) {
    super(type, init);
    const o = init || {};
    this.data = o.data === undefined ? null : o.data;
    this.inputType = o.inputType || '';
  }
}

class CustomEvent_ extends Event_ {
  constructor(type, init) {
    super(type, init);
    this.detail = init && init.detail !== undefined ? init.detail : null;
  }
}

class HashChangeEvent_ extends Event_ {
  constructor(type, init) {
    super(type, init);
    const o = init || {};
    this.oldURL = o.oldURL || '';
    this.newURL = o.newURL || '';
  }
}

class EventTarget_ {
  constructor() {
    this._listeners = null;
  }

  addEventListener(type, callback, options) {
    if (callback === null || callback === undefined) return;
    const capture = typeof options === 'boolean' ? options : Boolean(options && options.capture);
    const once = Boolean(options && typeof options === 'object' && options.once);
    if (!this._listeners) this._listeners = new Map();
    const key = String(type);
    let list = this._listeners.get(key);
    if (!list) {
      list = [];
      this._listeners.set(key, list);
    }
    if (list.some((l) => l.callback === callback && l.capture === capture)) return;
    list.push({ callback, capture, once });
  }

  removeEventListener(type, callback, options) {
    if (!this._listeners) return;
    const capture = typeof options === 'boolean' ? options : Boolean(options && options.capture);
    const list = this._listeners.get(String(type));
    if (!list) return;
    const idx = list.findIndex((l) => l.callback === callback && l.capture === capture);
    if (idx !== -1) list.splice(idx, 1);
  }

  /** Event path parent (overridden by nodes / document). */
  _eventParent() {
    return null;
  }

  _errorSink() {
    return null;
  }

  _reportListenerError(err, where) {
    const sink = this._errorSink();
    if (sink) sink(err, where);
    else throw err;
  }

  /** Inline / property event handler (`onclick="..."` or `el.onclick = fn`). */
  _eventHandlerFor(type) {
    const prop = 'on' + type;
    if (Object.prototype.hasOwnProperty.call(this, prop)) {
      return typeof this[prop] === 'function' ? this[prop] : null;
    }
    return null;
  }

  _invoke(event, phase) {
    event.currentTarget = this;
    event.eventPhase = phase;
    if (phase !== Event_.CAPTURING_PHASE) {
      const handler = this._eventHandlerFor(event.type);
      if (handler) {
        try {
          const ret = handler.call(this, event);
          if (ret === false) event.preventDefault();
        } catch (err) {
          this._reportListenerError(err, `on${event.type} handler`);
        }
      }
    }
    if (event._stopImmediate) return;
    const list = this._listeners && this._listeners.get(event.type);
    if (!list || list.length === 0) return;
    for (const l of list.slice()) {
      if (event._stopImmediate) break;
      if (phase === Event_.CAPTURING_PHASE && !l.capture) continue;
      if (phase === Event_.BUBBLING_PHASE && l.capture) continue;
      if (!list.includes(l)) continue;
      if (l.once) {
        const i = list.indexOf(l);
        if (i !== -1) list.splice(i, 1);
      }
      try {
        if (typeof l.callback === 'function') l.callback.call(this, event);
        else if (l.callback && typeof l.callback.handleEvent === 'function') l.callback.handleEvent(event);
      } catch (err) {
        this._reportListenerError(err, `${event.type} listener`);
      }
    }
  }

  dispatchEvent(event) {
    if (!event || typeof event.type !== 'string') {
      throw new TypeError("Failed to execute 'dispatchEvent': parameter 1 is not of type 'Event'.");
    }
    const path = [];
    for (let t = this._eventParent(); t; t = t._eventParent()) path.push(t);
    event.target = this;
    event._path = [this, ...path];
    event._stop = false;
    event._stopImmediate = false;
    // capture phase (outermost first)
    for (let i = path.length - 1; i >= 0 && !event._stop; i--) path[i]._invoke(event, Event_.CAPTURING_PHASE);
    if (!event._stop) this._invoke(event, Event_.AT_TARGET);
    if (event.bubbles) {
      for (let i = 0; i < path.length && !event._stop; i++) path[i]._invoke(event, Event_.BUBBLING_PHASE);
    }
    event.currentTarget = null;
    event.eventPhase = Event_.NONE;
    return !event.defaultPrevented;
  }
}

// ============================================================================
// Selector engine
// ============================================================================

const IDENT_RE = /^-?(?:[_a-zA-Z\u00a0-\uffff]|\\.)(?:[-_a-zA-Z0-9\u00a0-\uffff]|\\.)*/;
const selectorCache = new Map();

function selectorError(src, detail) {
  return new DOMException_(`'${src}' is not a valid selector${detail ? ` (${detail})` : ''}`, 'SyntaxError');
}

function unescapeIdent(s) {
  return s.replace(/\\([0-9a-fA-F]{1,6}\s?|.)/g, (m, g) => {
    if (/^[0-9a-fA-F]/.test(g)) return String.fromCodePoint(parseInt(g.trim(), 16));
    return g;
  });
}

function splitTopLevel(src, sep) {
  const out = [];
  let depth = 0;
  let quote = null;
  let cur = '';
  for (let i = 0; i < src.length; i++) {
    const ch = src[i];
    if (quote) {
      cur += ch;
      if (ch === '\\' && i + 1 < src.length) {
        cur += src[++i];
      } else if (ch === quote) quote = null;
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      cur += ch;
    } else if (ch === '(' || ch === '[') {
      depth++;
      cur += ch;
    } else if (ch === ')' || ch === ']') {
      depth--;
      cur += ch;
    } else if (ch === sep && depth === 0) {
      out.push(cur);
      cur = '';
    } else cur += ch;
  }
  out.push(cur);
  return out;
}

function parseCompound(src, pos, full) {
  const c = { tag: null, id: null, classes: [], attrs: [], pseudos: [], pseudoElement: null };
  let i = pos;
  let consumed = false;
  for (;;) {
    const ch = src[i];
    if (ch === undefined) break;
    if (ch === '*') {
      c.tag = '*';
      i++;
    } else if (ch === '#') {
      const m = IDENT_RE.exec(src.slice(i + 1));
      if (!m) throw selectorError(full, 'bad #id');
      c.id = unescapeIdent(m[0]);
      i += 1 + m[0].length;
    } else if (ch === '.') {
      const m = IDENT_RE.exec(src.slice(i + 1));
      if (!m) throw selectorError(full, 'bad .class');
      c.classes.push(unescapeIdent(m[0]));
      i += 1 + m[0].length;
    } else if (ch === '[') {
      const end = (() => {
        let q = null;
        for (let j = i + 1; j < src.length; j++) {
          const cj = src[j];
          if (q) {
            if (cj === '\\') j++;
            else if (cj === q) q = null;
          } else if (cj === '"' || cj === "'") q = cj;
          else if (cj === ']') return j;
        }
        return -1;
      })();
      if (end === -1) throw selectorError(full, 'unterminated [');
      const body = src.slice(i + 1, end).trim();
      const m = /^([^\s~|^$*=]+)\s*(?:([~|^$*]?=)\s*(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)'|([^\s"']+))\s*([iIsS])?)?$/.exec(body);
      if (!m) throw selectorError(full, 'bad attribute selector');
      let value = null;
      if (m[2]) {
        value = m[3] !== undefined ? m[3] : m[4] !== undefined ? m[4] : m[5];
        value = unescapeIdent(value);
      }
      c.attrs.push({ name: m[1], op: m[2] || null, value, ci: Boolean(m[6] && /i/i.test(m[6])) });
      i = end + 1;
    } else if (ch === ':') {
      const isElem = src[i + 1] === ':';
      const start = i + (isElem ? 2 : 1);
      const m = IDENT_RE.exec(src.slice(start));
      if (!m) throw selectorError(full, 'bad pseudo');
      const name = m[0].toLowerCase();
      i = start + m[0].length;
      let arg = null;
      if (src[i] === '(') {
        let depth = 1;
        let j = i + 1;
        let q = null;
        for (; j < src.length && depth > 0; j++) {
          const cj = src[j];
          if (q) {
            if (cj === '\\') j++;
            else if (cj === q) q = null;
          } else if (cj === '"' || cj === "'") q = cj;
          else if (cj === '(') depth++;
          else if (cj === ')') depth--;
        }
        if (depth !== 0) throw selectorError(full, 'unterminated (');
        arg = src.slice(i + 1, j - 1);
        i = j;
      }
      if (isElem || name === 'before' || name === 'after' || name === 'first-line' || name === 'first-letter') {
        c.pseudoElement = name;
      } else {
        c.pseudos.push(compilePseudo(name, arg, full));
      }
    } else {
      const m = IDENT_RE.exec(src.slice(i));
      if (!m || consumed) break;
      c.tag = unescapeIdent(m[0]);
      i += m[0].length;
    }
    consumed = true;
  }
  if (!consumed) throw selectorError(full, `unexpected '${src.slice(pos, pos + 10)}'`);
  return { compound: c, pos: i };
}

function parseNth(arg, full) {
  const s = arg.replace(/\s+/g, '').toLowerCase();
  if (s === 'odd') return { a: 2, b: 1 };
  if (s === 'even') return { a: 2, b: 0 };
  const m = /^([+-]?\d*)n([+-]\d+)?$/.exec(s);
  if (m) {
    const a = m[1] === '' || m[1] === '+' ? 1 : m[1] === '-' ? -1 : parseInt(m[1], 10);
    return { a, b: m[2] ? parseInt(m[2], 10) : 0 };
  }
  if (/^[+-]?\d+$/.test(s)) return { a: 0, b: parseInt(s, 10) };
  throw selectorError(full, 'bad nth expression');
}

const SIMPLE_PSEUDOS = new Set([
  'checked', 'disabled', 'enabled', 'first-child', 'last-child', 'only-child', 'first-of-type', 'last-of-type',
  'only-of-type', 'empty', 'root', 'focus', 'focus-within', 'focus-visible', 'hover', 'active', 'visited', 'link',
  'any-link', 'required', 'optional', 'read-only', 'read-write', 'placeholder-shown', 'target', 'scope', 'indeterminate',
  'default', 'valid', 'invalid',
]);

function compilePseudo(name, arg, full) {
  if (name === 'not' || name === 'is' || name === 'where' || name === 'matches') {
    if (arg === null) throw selectorError(full, `:${name} requires an argument`);
    return { name: name === 'matches' ? 'is' : name, list: parseSelectorList(arg) };
  }
  if (name === 'has') {
    if (arg === null) throw selectorError(full, ':has requires an argument');
    return { name, relative: splitTopLevel(arg, ',').map((s) => s.trim()) };
  }
  if (name === 'nth-child' || name === 'nth-last-child' || name === 'nth-of-type' || name === 'nth-last-of-type') {
    if (arg === null) throw selectorError(full, `:${name} requires an argument`);
    return { name, nth: parseNth(arg, full) };
  }
  if (SIMPLE_PSEUDOS.has(name)) {
    if (arg !== null) throw selectorError(full, `:${name} takes no argument`);
    return { name };
  }
  throw selectorError(full, `unsupported pseudo-class :${name}`);
}

function parseComplex(src, full) {
  const parts = [];
  let i = 0;
  const n = src.length;
  let pendingComb = null;
  while (i < n) {
    while (i < n && /\s/.test(src[i])) i++;
    if (i >= n) break;
    if (src[i] === '>' || src[i] === '+' || src[i] === '~') {
      if (pendingComb && pendingComb !== ' ') throw selectorError(full, 'double combinator');
      pendingComb = src[i];
      i++;
      continue;
    }
    const { compound, pos } = parseCompound(src, i, full);
    parts.push({ combinator: parts.length === 0 ? pendingComb : pendingComb || ' ', compound });
    pendingComb = null;
    i = pos;
    if (i < n && /\s/.test(src[i])) pendingComb = ' ';
  }
  if (parts.length === 0) throw selectorError(full, 'empty selector');
  if (pendingComb && pendingComb !== ' ') throw selectorError(full, 'dangling combinator');
  return parts;
}

function parseSelectorList(src) {
  const key = String(src);
  let cached = selectorCache.get(key);
  if (cached) return cached;
  const pieces = splitTopLevel(key, ',').map((s) => s.trim());
  if (pieces.some((p) => p === '')) throw selectorError(key, 'empty selector in list');
  cached = pieces.map((p) => parseComplex(p, key));
  selectorCache.set(key, cached);
  return cached;
}

function specificityOfCompound(c) {
  let a = c.id ? 1 : 0;
  let b = c.classes.length + c.attrs.length;
  let t = c.tag && c.tag !== '*' ? 1 : 0;
  if (c.pseudoElement) t += 1;
  for (const p of c.pseudos) {
    if (p.name === 'where') continue;
    if (p.list) {
      let best = [0, 0, 0];
      for (const complex of p.list) {
        const s = specificityOfComplex(complex);
        if (s[0] > best[0] || (s[0] === best[0] && (s[1] > best[1] || (s[1] === best[1] && s[2] > best[2])))) best = s;
      }
      a += best[0];
      b += best[1];
      t += best[2];
    } else b += 1;
  }
  return [a, b, t];
}

function specificityOfComplex(parts) {
  const out = [0, 0, 0];
  for (const p of parts) {
    const s = specificityOfCompound(p.compound);
    out[0] += s[0];
    out[1] += s[1];
    out[2] += s[2];
  }
  return out;
}

function isFormControl(el) {
  return ['button', 'input', 'select', 'textarea', 'option', 'optgroup', 'fieldset'].includes(el.localName);
}

function isActuallyDisabled(el) {
  if (!isFormControl(el)) return false;
  if (el.hasAttribute('disabled')) return true;
  if (el.localName === 'option') {
    const p = el.parentNode;
    if (p && p.nodeType === 1 && p.localName === 'optgroup' && p.hasAttribute('disabled')) return true;
    return false;
  }
  for (let p = el.parentNode; p && p.nodeType === 1; p = p.parentNode) {
    if (p.localName === 'fieldset' && p.hasAttribute('disabled')) {
      const legend = p.children.find((c) => c.localName === 'legend');
      if (!legend || !legend.contains(el)) return true;
    }
  }
  return false;
}

function elementIndex(el, ofType, fromEnd) {
  const parent = el.parentNode;
  if (!parent) return 1;
  let sibs = parent.children;
  if (ofType) sibs = sibs.filter((s) => s.localName === el.localName);
  const idx = sibs.indexOf(el);
  return fromEnd ? sibs.length - idx : idx + 1;
}

function nthMatches(nth, index) {
  const { a, b } = nth;
  if (a === 0) return index === b;
  const k = (index - b) / a;
  return Number.isInteger(k) && k >= 0;
}

function matchPseudo(el, p, scope) {
  switch (p.name) {
    case 'not':
      return !p.list.some((complex) => matchComplex(el, complex, complex.length - 1, scope));
    case 'is':
    case 'where':
      return p.list.some((complex) => matchComplex(el, complex, complex.length - 1, scope));
    case 'has':
      return p.relative.some((rel) => {
        if (/^[>+~]/.test(rel)) {
          const comb = rel[0];
          const rest = rel.slice(1).trim();
          if (comb === '>') return el.children.some((c) => c.matches(rest));
          const sibs = el.parentNode ? el.parentNode.children : [];
          const idx = sibs.indexOf(el);
          if (comb === '+') return Boolean(sibs[idx + 1] && sibs[idx + 1].matches(rest));
          return sibs.slice(idx + 1).some((s) => s.matches(rest));
        }
        return el.querySelector(rel) !== null;
      });
    case 'checked':
      if (el.localName === 'input') {
        const t = (el.getAttribute('type') || '').toLowerCase();
        return (t === 'checkbox' || t === 'radio') && el.checked === true;
      }
      if (el.localName === 'option') return el.selected === true;
      return false;
    case 'disabled':
      return isActuallyDisabled(el);
    case 'enabled':
      return isFormControl(el) && !isActuallyDisabled(el);
    case 'first-child':
      return elementIndex(el, false, false) === 1;
    case 'last-child':
      return elementIndex(el, false, true) === 1;
    case 'only-child':
      return elementIndex(el, false, false) === 1 && elementIndex(el, false, true) === 1;
    case 'first-of-type':
      return elementIndex(el, true, false) === 1;
    case 'last-of-type':
      return elementIndex(el, true, true) === 1;
    case 'only-of-type':
      return elementIndex(el, true, false) === 1 && elementIndex(el, true, true) === 1;
    case 'nth-child':
      return nthMatches(p.nth, elementIndex(el, false, false));
    case 'nth-last-child':
      return nthMatches(p.nth, elementIndex(el, false, true));
    case 'nth-of-type':
      return nthMatches(p.nth, elementIndex(el, true, false));
    case 'nth-last-of-type':
      return nthMatches(p.nth, elementIndex(el, true, true));
    case 'empty':
      return !el.childNodes.some((n) => n.nodeType === 1 || (n.nodeType === 3 && n.data.length > 0));
    case 'root':
      return Boolean(el.ownerDocument && el.ownerDocument.documentElement === el);
    case 'focus':
    case 'focus-visible':
      return Boolean(el.ownerDocument && el.ownerDocument.activeElement === el && el.localName !== 'body');
    case 'focus-within': {
      const active = el.ownerDocument && el.ownerDocument.activeElement;
      return Boolean(active && active.localName !== 'body' && el.contains(active));
    }
    case 'scope':
      return scope ? el === scope : Boolean(el.ownerDocument && el.ownerDocument.documentElement === el);
    case 'required':
      return ['input', 'select', 'textarea'].includes(el.localName) && el.hasAttribute('required');
    case 'optional':
      return ['input', 'select', 'textarea'].includes(el.localName) && !el.hasAttribute('required');
    case 'read-only':
      return !(['input', 'textarea'].includes(el.localName) && !el.hasAttribute('readonly') && !isActuallyDisabled(el));
    case 'read-write':
      return ['input', 'textarea'].includes(el.localName) && !el.hasAttribute('readonly') && !isActuallyDisabled(el);
    case 'placeholder-shown':
      return ['input', 'textarea'].includes(el.localName) && el.hasAttribute('placeholder') && el.value === '';
    case 'link':
    case 'any-link':
      return ['a', 'area'].includes(el.localName) && el.hasAttribute('href');
    case 'default':
      return (el.localName === 'option' && el.hasAttribute('selected')) || (el.localName === 'input' && el.hasAttribute('checked'));
    case 'valid':
      return ['input', 'select', 'textarea', 'form'].includes(el.localName);
    // Dynamic user-interaction states never apply in this static shim.
    case 'hover':
    case 'active':
    case 'visited':
    case 'target':
    case 'indeterminate':
    case 'invalid':
      return false;
    default:
      return false;
  }
}

function matchCompound(el, c, scope) {
  if (c.pseudoElement) return false;
  if (c.tag && c.tag !== '*') {
    if (el.namespaceURI === HTML_NS) {
      if (el.localName !== c.tag.toLowerCase()) return false;
    } else if (el.localName !== c.tag && el.localName.toLowerCase() !== c.tag.toLowerCase()) return false;
  }
  if (c.id !== null && el.getAttribute('id') !== c.id) return false;
  if (c.classes.length) {
    const cls = (el.getAttribute('class') || '').split(/\s+/);
    for (const k of c.classes) if (!cls.includes(k)) return false;
  }
  for (const a of c.attrs) {
    let actual = el.getAttribute(a.name);
    if (actual === null) return false;
    if (a.op === null) continue;
    let expected = a.value;
    if (a.ci) {
      actual = actual.toLowerCase();
      expected = expected.toLowerCase();
    }
    switch (a.op) {
      case '=':
        if (actual !== expected) return false;
        break;
      case '~=':
        if (expected === '' || !actual.split(/\s+/).includes(expected)) return false;
        break;
      case '|=':
        if (!(actual === expected || actual.startsWith(expected + '-'))) return false;
        break;
      case '^=':
        if (expected === '' || !actual.startsWith(expected)) return false;
        break;
      case '$=':
        if (expected === '' || !actual.endsWith(expected)) return false;
        break;
      case '*=':
        if (expected === '' || !actual.includes(expected)) return false;
        break;
      default:
        return false;
    }
  }
  for (const p of c.pseudos) if (!matchPseudo(el, p, scope)) return false;
  return true;
}

function matchComplex(el, parts, idx, scope) {
  if (!matchCompound(el, parts[idx].compound, scope)) return false;
  if (idx === 0) return true;
  const comb = parts[idx].combinator;
  if (comb === ' ') {
    for (let p = el.parentNode; p && p.nodeType === 1; p = p.parentNode) {
      if (matchComplex(p, parts, idx - 1, scope)) return true;
    }
    return false;
  }
  if (comb === '>') {
    const p = el.parentNode;
    return Boolean(p && p.nodeType === 1 && matchComplex(p, parts, idx - 1, scope));
  }
  if (comb === '+') {
    const prev = el.previousElementSibling;
    return Boolean(prev && matchComplex(prev, parts, idx - 1, scope));
  }
  if (comb === '~') {
    for (let s = el.previousElementSibling; s; s = s.previousElementSibling) {
      if (matchComplex(s, parts, idx - 1, scope)) return true;
    }
    return false;
  }
  return false;
}

function matchesSelector(el, selector, scope) {
  const list = parseSelectorList(selector);
  return list.some((complex) => matchComplex(el, complex, complex.length - 1, scope || null));
}

/**
 * For CSS cascade computations: returns the highest specificity among the
 * complex selectors in `selector` that match `el` (optionally for a
 * pseudo-element such as "after"), or null when none match.
 */
function matchSpecificity(el, selector, pseudoElement) {
  let list;
  try {
    list = parseSelectorList(selector);
  } catch (e) {
    return null;
  }
  let best = null;
  for (const complex of list) {
    const last = complex[complex.length - 1].compound;
    const wanted = pseudoElement || null;
    if ((last.pseudoElement || null) !== wanted) continue;
    let ok;
    if (last.pseudoElement) {
      const stripped = complex.slice(0, -1).concat([
        { combinator: complex[complex.length - 1].combinator, compound: { ...last, pseudoElement: null } },
      ]);
      ok = matchComplex(el, stripped, stripped.length - 1, null);
    } else ok = matchComplex(el, complex, complex.length - 1, null);
    if (!ok) continue;
    const s = specificityOfComplex(complex);
    if (!best || s[0] > best[0] || (s[0] === best[0] && (s[1] > best[1] || (s[1] === best[1] && s[2] > best[2])))) best = s;
  }
  return best;
}

// ============================================================================
// Nodes
// ============================================================================

let UID_COUNTER = 0;

class Node_ extends EventTarget_ {
  constructor(doc, nodeType) {
    super();
    this.ownerDocument = doc;
    this.nodeType = nodeType;
    this.parentNode = null;
    this.childNodes = [];
    this.__uid = ++UID_COUNTER;
  }

  _eventParent() {
    if (this.parentNode) return this.parentNode;
    return null;
  }

  _errorSink() {
    const doc = this.nodeType === 9 ? this : this.ownerDocument;
    return doc && doc._errorSinkFn ? doc._errorSinkFn : null;
  }

  get parentElement() {
    return this.parentNode && this.parentNode.nodeType === 1 ? this.parentNode : null;
  }
  get firstChild() {
    return this.childNodes[0] || null;
  }
  get lastChild() {
    return this.childNodes[this.childNodes.length - 1] || null;
  }
  get nextSibling() {
    if (!this.parentNode) return null;
    const s = this.parentNode.childNodes;
    return s[s.indexOf(this) + 1] || null;
  }
  get previousSibling() {
    if (!this.parentNode) return null;
    const s = this.parentNode.childNodes;
    return s[s.indexOf(this) - 1] || null;
  }
  get children() {
    return this.childNodes.filter((n) => n.nodeType === 1);
  }
  get childElementCount() {
    return this.children.length;
  }
  get firstElementChild() {
    return this.children[0] || null;
  }
  get lastElementChild() {
    const c = this.children;
    return c[c.length - 1] || null;
  }
  get nextElementSibling() {
    for (let n = this.nextSibling; n; n = n.nextSibling) if (n.nodeType === 1) return n;
    return null;
  }
  get previousElementSibling() {
    for (let n = this.previousSibling; n; n = n.previousSibling) if (n.nodeType === 1) return n;
    return null;
  }
  get isConnected() {
    let n = this;
    while (n.parentNode) n = n.parentNode;
    return n.nodeType === 9;
  }
  getRootNode() {
    let n = this;
    while (n.parentNode) n = n.parentNode;
    return n;
  }
  hasChildNodes() {
    return this.childNodes.length > 0;
  }
  contains(other) {
    for (let n = other; n; n = n.parentNode) if (n === this) return true;
    return false;
  }

  get textContent() {
    if (this.nodeType === 3 || this.nodeType === 8) return this.data;
    let out = '';
    const walk = (node) => {
      for (const c of node.childNodes) {
        if (c.nodeType === 3) out += c.data;
        else if (c.nodeType === 1 || c.nodeType === 11) walk(c);
      }
    };
    walk(this);
    return out;
  }
  set textContent(value) {
    if (this.nodeType === 3 || this.nodeType === 8) {
      this.data = String(value);
      return;
    }
    this._removeAllChildren();
    const s = value === null || value === undefined ? '' : String(value);
    if (s !== '') this._insert(new Text_(this._doc(), s), null);
  }

  _doc() {
    return this.nodeType === 9 ? this : this.ownerDocument;
  }

  _removeAllChildren() {
    for (const c of this.childNodes) c.parentNode = null;
    this.childNodes = [];
    this._childListChanged();
  }

  _childListChanged() {
    // Selects re-evaluate their selectedness when their option list changes.
    for (let n = this; n && n.nodeType === 1; n = n.parentNode) {
      if (n.localName === 'select') {
        n._noneSelected = false;
        break;
      }
    }
  }

  _insert(node, ref) {
    if (!node || typeof node !== 'object' || !('nodeType' in node)) {
      throw new TypeError("Failed to execute 'appendChild' on 'Node': parameter 1 is not of type 'Node'.");
    }
    if (node.nodeType === 11) {
      for (const c of node.childNodes.slice()) this._insert(c, ref);
      return node;
    }
    if (node.nodeType === 9) throw new DOMException_('Cannot insert a document', 'HierarchyRequestError');
    if (node.contains(this)) {
      throw new DOMException_('The new child element contains the parent.', 'HierarchyRequestError');
    }
    if (ref && ref.parentNode !== this) {
      throw new DOMException_('The node before which the new node is to be inserted is not a child of this node.', 'NotFoundError');
    }
    if (node === ref) ref = node.nextSibling;
    if (node.parentNode) node.parentNode._detach(node);
    if (node.ownerDocument !== this._doc()) node._adopt(this._doc());
    if (ref) this.childNodes.splice(this.childNodes.indexOf(ref), 0, node);
    else this.childNodes.push(node);
    node.parentNode = this;
    this._childListChanged();
    if (node.nodeType === 1) node._afterInsert();
    return node;
  }

  _adopt(doc) {
    this.ownerDocument = doc;
    for (const c of this.childNodes) c._adopt(doc);
  }

  _detach(child) {
    const idx = this.childNodes.indexOf(child);
    if (idx === -1) throw new DOMException_('The node to be removed is not a child of this node.', 'NotFoundError');
    this.childNodes.splice(idx, 1);
    child.parentNode = null;
    this._childListChanged();
    return child;
  }

  appendChild(node) {
    return this._insert(node, null);
  }
  insertBefore(node, ref) {
    return this._insert(node, ref || null);
  }
  removeChild(child) {
    return this._detach(child);
  }
  replaceChild(newChild, oldChild) {
    if (!oldChild || oldChild.parentNode !== this) {
      throw new DOMException_('The node to be replaced is not a child of this node.', 'NotFoundError');
    }
    const next = oldChild.nextSibling === newChild ? newChild.nextSibling : oldChild.nextSibling;
    this._detach(oldChild);
    this._insert(newChild, next);
    return oldChild;
  }
  _toNodes(items) {
    return items.map((it) => (it && typeof it === 'object' && 'nodeType' in it ? it : new Text_(this._doc(), String(it))));
  }
  append(...items) {
    for (const n of this._toNodes(items)) this._insert(n, null);
  }
  prepend(...items) {
    const first = this.firstChild;
    for (const n of this._toNodes(items)) this._insert(n, first);
  }
  replaceChildren(...items) {
    this._removeAllChildren();
    this.append(...items);
  }
  remove() {
    if (this.parentNode) this.parentNode._detach(this);
  }
  before(...items) {
    if (!this.parentNode) return;
    for (const n of this._toNodes(items)) this.parentNode._insert(n, this);
  }
  after(...items) {
    if (!this.parentNode) return;
    const next = this.nextSibling;
    for (const n of this._toNodes(items)) this.parentNode._insert(n, next);
  }
  replaceWith(...items) {
    if (!this.parentNode) return;
    const parent = this.parentNode;
    const next = this.nextSibling;
    parent._detach(this);
    for (const n of this._toNodes(items)) parent._insert(n, next);
  }

  /** Depth-first, document-order iteration over descendant elements. */
  *_descendants() {
    const stack = [];
    for (let i = this.childNodes.length - 1; i >= 0; i--) stack.push(this.childNodes[i]);
    while (stack.length) {
      const n = stack.pop();
      if (n.nodeType !== 1) continue;
      yield n;
      for (let i = n.childNodes.length - 1; i >= 0; i--) stack.push(n.childNodes[i]);
    }
  }

  querySelectorAll(selector) {
    const list = parseSelectorList(selector);
    const scope = this.nodeType === 1 ? this : null;
    const out = [];
    for (const el of this._descendants()) {
      if (list.some((complex) => matchComplex(el, complex, complex.length - 1, scope))) out.push(el);
    }
    return makeNodeList(out);
  }
  querySelector(selector) {
    const list = parseSelectorList(selector);
    const scope = this.nodeType === 1 ? this : null;
    for (const el of this._descendants()) {
      if (list.some((complex) => matchComplex(el, complex, complex.length - 1, scope))) return el;
    }
    return null;
  }
  getElementsByTagName(name) {
    const want = String(name).toLowerCase();
    const out = [];
    for (const el of this._descendants()) if (want === '*' || el.localName.toLowerCase() === want) out.push(el);
    return makeNodeList(out);
  }
  getElementsByClassName(names) {
    const want = String(names).split(/\s+/).filter(Boolean);
    const out = [];
    for (const el of this._descendants()) {
      const cls = (el.getAttribute('class') || '').split(/\s+/);
      if (want.every((w) => cls.includes(w))) out.push(el);
    }
    return makeNodeList(out);
  }

  cloneNode(deep) {
    const copy = this._shallowClone();
    if (deep) for (const c of this.childNodes) copy._insert(c.cloneNode(true), null);
    return copy;
  }

  isSameNode(other) {
    return this === other;
  }
  compareDocumentPosition(other) {
    if (this === other) return 0;
    if (this.contains(other)) return 16 | 4;
    if (other.contains(this)) return 8 | 2;
    return 4;
  }
  normalize() {}
}
Node_.ELEMENT_NODE = 1;
Node_.TEXT_NODE = 3;
Node_.COMMENT_NODE = 8;
Node_.DOCUMENT_NODE = 9;
Node_.DOCUMENT_FRAGMENT_NODE = 11;
for (const [k, v] of Object.entries({ ELEMENT_NODE: 1, TEXT_NODE: 3, COMMENT_NODE: 8, DOCUMENT_NODE: 9, DOCUMENT_FRAGMENT_NODE: 11 })) {
  Node_.prototype[k] = v;
}

function makeNodeList(arr) {
  arr.item = (i) => arr[i] || null;
  return arr;
}

class CharacterData_ extends Node_ {
  constructor(doc, nodeType, data) {
    super(doc, nodeType);
    this.data = String(data);
  }
  get nodeValue() {
    return this.data;
  }
  set nodeValue(v) {
    this.data = String(v);
  }
  get length() {
    return this.data.length;
  }
}

class Text_ extends CharacterData_ {
  constructor(doc, data) {
    super(doc, 3, data);
  }
  get nodeName() {
    return '#text';
  }
  get wholeText() {
    return this.data;
  }
  _shallowClone() {
    return new Text_(this.ownerDocument, this.data);
  }
}

class Comment_ extends CharacterData_ {
  constructor(doc, data) {
    super(doc, 8, data);
  }
  get nodeName() {
    return '#comment';
  }
  _shallowClone() {
    return new Comment_(this.ownerDocument, this.data);
  }
}

class DocumentFragment_ extends Node_ {
  constructor(doc) {
    super(doc, 11);
  }
  get nodeName() {
    return '#document-fragment';
  }
  getElementById(id) {
    for (const el of this._descendants()) if (el.getAttribute('id') === String(id)) return el;
    return null;
  }
  _shallowClone() {
    return new DocumentFragment_(this.ownerDocument);
  }
}

// ---------------------------------------------------------------------------
// classList / style / dataset helpers
// ---------------------------------------------------------------------------

class DOMTokenList_ {
  constructor(el, attr) {
    this._el = el;
    this._attr = attr;
  }
  _tokens() {
    return (this._el.getAttribute(this._attr) || '').split(/\s+/).filter(Boolean);
  }
  _write(tokens) {
    this._el.setAttribute(this._attr, tokens.join(' '));
  }
  _check(token) {
    const t = String(token);
    if (t === '') throw new DOMException_('The token provided must not be empty.', 'SyntaxError');
    if (/\s/.test(t)) throw new DOMException_(`The token provided ('${t}') contains HTML space characters.`, 'InvalidCharacterError');
    return t;
  }
  get length() {
    return this._tokens().length;
  }
  get value() {
    return this._el.getAttribute(this._attr) || '';
  }
  set value(v) {
    this._el.setAttribute(this._attr, String(v));
  }
  item(i) {
    return this._tokens()[i] || null;
  }
  contains(token) {
    return this._tokens().includes(String(token));
  }
  add(...tokens) {
    const cur = this._tokens();
    for (const t of tokens.map((x) => this._check(x))) if (!cur.includes(t)) cur.push(t);
    this._write(cur);
  }
  remove(...tokens) {
    const drop = tokens.map((x) => this._check(x));
    if (!this._el.hasAttribute(this._attr)) return;
    this._write(this._tokens().filter((t) => !drop.includes(t)));
  }
  toggle(token, force) {
    const t = this._check(token);
    const has = this.contains(t);
    if (force === undefined ? !has : Boolean(force)) {
      if (!has) this.add(t);
      return true;
    }
    if (has) this.remove(t);
    return false;
  }
  replace(oldToken, newToken) {
    const cur = this._tokens();
    const idx = cur.indexOf(String(oldToken));
    if (idx === -1) return false;
    cur[idx] = this._check(newToken);
    this._write(Array.from(new Set(cur)));
    return true;
  }
  forEach(cb, thisArg) {
    this._tokens().forEach((t, i) => cb.call(thisArg, t, i, this));
  }
  toString() {
    return this.value;
  }
  [Symbol.iterator]() {
    return this._tokens()[Symbol.iterator]();
  }
}

function camelToKebab(name) {
  if (name.startsWith('--')) return name;
  if (name === 'cssFloat') return 'float';
  return name.replace(/[A-Z]/g, (m) => '-' + m.toLowerCase());
}

function parseStyleText(text) {
  const map = new Map();
  for (const decl of splitTopLevel(String(text || ''), ';')) {
    const idx = decl.indexOf(':');
    if (idx === -1) continue;
    const name = decl.slice(0, idx).trim();
    const value = decl.slice(idx + 1).trim();
    if (!name || value === '') continue;
    const key = name.startsWith('--') ? name : name.toLowerCase();
    const important = /!\s*important\s*$/i.test(value);
    map.delete(key);
    map.set(key, { value: value.replace(/\s*!\s*important\s*$/i, ''), important });
  }
  return map;
}

function createStyle(el) {
  const read = () => parseStyleText(el.getAttribute('style'));
  const write = (map) => {
    const text = Array.from(map.entries())
      .map(([k, v]) => `${k}: ${v.value}${v.important ? ' !important' : ''};`)
      .join(' ');
    el._setAttrRaw('style', text);
  };
  const api = {
    getPropertyValue(name) {
      const e = read().get(camelToKebab(String(name)));
      return e ? e.value : '';
    },
    getPropertyPriority(name) {
      const e = read().get(camelToKebab(String(name)));
      return e && e.important ? 'important' : '';
    },
    setProperty(name, value, priority) {
      const map = read();
      const key = camelToKebab(String(name));
      if (value === null || value === undefined || String(value) === '') map.delete(key);
      else map.set(key, { value: String(value), important: priority === 'important' });
      write(map);
    },
    removeProperty(name) {
      const map = read();
      const key = camelToKebab(String(name));
      const old = map.get(key);
      map.delete(key);
      write(map);
      return old ? old.value : '';
    },
    item(i) {
      return Array.from(read().keys())[i] || '';
    },
  };
  return new Proxy(api, {
    get(target, prop) {
      if (typeof prop === 'symbol') return undefined;
      if (prop in target) return target[prop];
      if (prop === 'cssText') return el.getAttribute('style') || '';
      if (prop === 'length') return read().size;
      if (prop === 'toJSON' || prop === 'then') return undefined;
      const e = read().get(camelToKebab(prop));
      return e ? e.value : '';
    },
    set(target, prop, value) {
      if (typeof prop === 'symbol') return true;
      if (prop === 'cssText') {
        el._setAttrRaw('style', String(value));
        return true;
      }
      target.setProperty(prop, value);
      return true;
    },
    has(target, prop) {
      return typeof prop === 'string';
    },
  });
}

function datasetKeyToAttr(key) {
  return 'data-' + key.replace(/[A-Z]/g, (m) => '-' + m.toLowerCase());
}

function createDataset(el) {
  return new Proxy(
    {},
    {
      get(_t, prop) {
        if (typeof prop !== 'string') return undefined;
        const v = el.getAttribute(datasetKeyToAttr(prop));
        return v === null ? undefined : v;
      },
      set(_t, prop, value) {
        el.setAttribute(datasetKeyToAttr(String(prop)), String(value));
        return true;
      },
      deleteProperty(_t, prop) {
        el.removeAttribute(datasetKeyToAttr(String(prop)));
        return true;
      },
      has(_t, prop) {
        return typeof prop === 'string' && el.hasAttribute(datasetKeyToAttr(prop));
      },
      ownKeys() {
        return el
          .getAttributeNames()
          .filter((n) => n.startsWith('data-'))
          .map((n) => n.slice(5).replace(/-([a-z])/g, (m, c) => c.toUpperCase()));
      },
      getOwnPropertyDescriptor(_t, prop) {
        const v = el.getAttribute(datasetKeyToAttr(String(prop)));
        return v === null ? undefined : { value: v, writable: true, enumerable: true, configurable: true };
      },
    }
  );
}

// ---------------------------------------------------------------------------
// Element
// ---------------------------------------------------------------------------

const NATIVELY_FOCUSABLE = new Set(['button', 'input', 'select', 'textarea', 'summary', 'iframe']);

class Element_ extends Node_ {
  constructor(doc, localName, namespaceURI) {
    super(doc, 1);
    this.namespaceURI = namespaceURI || HTML_NS;
    this.localName = this.namespaceURI === HTML_NS ? String(localName).toLowerCase() : String(localName);
    this._attrs = new Map();
    this._classList = null;
    this._style = null;
    this._dataset = null;
    this._inlineHandlerCache = null;
    // dirty form state
    this._value = undefined;
    this._checked = undefined;
    this._selected = undefined;
    this._noneSelected = false;
    this._files = null;
    this.scrollTop = 0;
    this.scrollLeft = 0;
  }

  get tagName() {
    return this.namespaceURI === HTML_NS ? this.localName.toUpperCase() : this.localName;
  }
  get nodeName() {
    return this.tagName;
  }

  // ---- attributes ---------------------------------------------------------
  _attrKey(name) {
    return this.namespaceURI === HTML_NS ? String(name).toLowerCase() : String(name);
  }
  getAttribute(name) {
    const e = this._attrs.get(this._attrKey(name));
    return e === undefined ? null : e;
  }
  hasAttribute(name) {
    return this._attrs.has(this._attrKey(name));
  }
  _setAttrRaw(name, value) {
    this._attrs.set(this._attrKey(name), String(value));
  }
  setAttribute(name, value) {
    const key = this._attrKey(name);
    if (!/^[^\s"'<>/=]+$/.test(key)) {
      throw new DOMException_(`'${name}' is not a valid attribute name.`, 'InvalidCharacterError');
    }
    this._attrs.set(key, String(value));
  }
  removeAttribute(name) {
    this._attrs.delete(this._attrKey(name));
  }
  toggleAttribute(name, force) {
    const has = this.hasAttribute(name);
    if (force === undefined ? !has : Boolean(force)) {
      if (!has) this.setAttribute(name, '');
      return true;
    }
    this.removeAttribute(name);
    return false;
  }
  getAttributeNames() {
    return Array.from(this._attrs.keys());
  }
  hasAttributes() {
    return this._attrs.size > 0;
  }
  get attributes() {
    const list = Array.from(this._attrs.entries()).map(([name, value]) => ({ name, value, localName: name }));
    list.getNamedItem = (n) => list.find((a) => a.name === this._attrKey(n)) || null;
    return list;
  }

  get id() {
    return this.getAttribute('id') || '';
  }
  set id(v) {
    this.setAttribute('id', v);
  }
  get className() {
    return this.getAttribute('class') || '';
  }
  set className(v) {
    this.setAttribute('class', v);
  }
  get classList() {
    if (!this._classList) this._classList = new DOMTokenList_(this, 'class');
    return this._classList;
  }
  get style() {
    if (!this._style) this._style = createStyle(this);
    return this._style;
  }
  set style(v) {
    this._setAttrRaw('style', String(v));
  }
  get dataset() {
    if (!this._dataset) this._dataset = createDataset(this);
    return this._dataset;
  }

  get hidden() {
    return this.hasAttribute('hidden');
  }
  set hidden(v) {
    if (v) this.setAttribute('hidden', '');
    else this.removeAttribute('hidden');
  }
  get disabled() {
    return this.hasAttribute('disabled');
  }
  set disabled(v) {
    if (v) this.setAttribute('disabled', '');
    else this.removeAttribute('disabled');
  }
  get tabIndex() {
    const raw = this.getAttribute('tabindex');
    if (raw !== null && /^\s*-?\d+/.test(raw)) return parseInt(raw, 10);
    if (NATIVELY_FOCUSABLE.has(this.localName)) return 0;
    if ((this.localName === 'a' || this.localName === 'area') && this.hasAttribute('href')) return 0;
    return -1;
  }
  set tabIndex(v) {
    this.setAttribute('tabindex', String(v));
  }
  get type() {
    const raw = this.getAttribute('type');
    if (this.localName === 'input') return (raw || 'text').toLowerCase();
    if (this.localName === 'button') return (raw || 'submit').toLowerCase();
    if (this.localName === 'select') return this.hasAttribute('multiple') ? 'select-multiple' : 'select-one';
    if (this.localName === 'textarea') return 'textarea';
    return raw || '';
  }
  set type(v) {
    this.setAttribute('type', v);
  }

  // ---- form state ---------------------------------------------------------
  get options() {
    if (this.localName !== 'select' && this.localName !== 'datalist') return undefined;
    const out = [];
    for (const el of this._descendants()) if (el.localName === 'option') out.push(el);
    return makeNodeList(out);
  }
  _selectedOptionSingle() {
    const opts = this.options;
    const selected = opts.filter((o) => o._isSelectedRaw());
    if (selected.length > 0) {
      const winner = selected[selected.length - 1];
      for (const o of selected) if (o !== winner) o._selected = false;
      return winner;
    }
    if (this._noneSelected) return null;
    return opts.find((o) => !isActuallyDisabled(o)) || null;
  }
  get selectedOptions() {
    if (this.localName !== 'select') return undefined;
    if (this.hasAttribute('multiple')) return makeNodeList(this.options.filter((o) => o._isSelectedRaw()));
    const one = this._selectedOptionSingle();
    return makeNodeList(one ? [one] : []);
  }
  get selectedIndex() {
    if (this.localName !== 'select') return undefined;
    const sel = this.selectedOptions[0];
    return sel ? this.options.indexOf(sel) : -1;
  }
  set selectedIndex(i) {
    if (this.localName !== 'select') return;
    const opts = this.options;
    for (const o of opts) o._selected = false;
    if (opts[i]) {
      opts[i]._selected = true;
      this._noneSelected = false;
    } else this._noneSelected = true;
  }
  _isSelectedRaw() {
    return this._selected === undefined ? this.hasAttribute('selected') : this._selected;
  }
  _ownerSelect() {
    for (let p = this.parentNode; p && p.nodeType === 1; p = p.parentNode) {
      if (p.localName === 'select') return p;
      if (p.localName !== 'optgroup') return null;
    }
    return null;
  }
  get selected() {
    if (this.localName !== 'option') return undefined;
    const select = this._ownerSelect();
    if (!select) return this._isSelectedRaw();
    return select.selectedOptions.includes(this);
  }
  set selected(v) {
    if (this.localName !== 'option') {
      Object.defineProperty(this, 'selected', { value: v, writable: true, configurable: true, enumerable: true });
      return;
    }
    this._selected = Boolean(v);
    const select = this._ownerSelect();
    if (select) {
      if (this._selected && !select.hasAttribute('multiple')) {
        for (const o of select.options) if (o !== this) o._selected = false;
      }
      select._noneSelected = false;
    }
  }
  get defaultSelected() {
    return this.hasAttribute('selected');
  }
  get index() {
    const select = this._ownerSelect();
    return select ? select.options.indexOf(this) : 0;
  }
  get text() {
    return this.textContent.replace(/\s+/g, ' ').trim();
  }
  set text(v) {
    this.textContent = v;
  }
  get label() {
    const l = this.getAttribute('label');
    if (l !== null) return l;
    return this.localName === 'option' ? this.text : '';
  }
  set label(v) {
    this.setAttribute('label', v);
  }

  get value() {
    switch (this.localName) {
      case 'input': {
        if (this._value !== undefined) return this._value;
        const attr = this.getAttribute('value');
        if (attr !== null) return attr;
        const t = this.type;
        return t === 'checkbox' || t === 'radio' ? 'on' : '';
      }
      case 'textarea':
        return this._value !== undefined ? this._value : this.textContent;
      case 'select': {
        const sel = this.selectedOptions[0];
        return sel ? sel.value : '';
      }
      case 'option': {
        const attr = this.getAttribute('value');
        return attr !== null ? attr : this.text;
      }
      case 'button':
      case 'data':
      case 'param':
        return this.getAttribute('value') || '';
      case 'li':
      case 'meter':
      case 'progress':
        return Number(this.getAttribute('value') || 0);
      default:
        return this._value;
    }
  }
  set value(v) {
    const s = v === null || v === undefined ? '' : String(v);
    switch (this.localName) {
      case 'input': {
        const t = this.type;
        if (t === 'checkbox' || t === 'radio' || t === 'hidden' || t === 'submit' || t === 'button') {
          this.setAttribute('value', s);
        } else this._value = s.replace(/\r?\n/g, t === 'text' || t === 'password' || t === 'search' ? '' : '\n');
        break;
      }
      case 'textarea':
        this._value = s;
        break;
      case 'select': {
        const opts = this.options;
        for (const o of opts) o._selected = false;
        const match = opts.find((o) => o.value === s);
        if (match) {
          match._selected = true;
          this._noneSelected = false;
        } else this._noneSelected = true;
        break;
      }
      case 'option':
      case 'button':
      case 'data':
      case 'param':
      case 'li':
      case 'meter':
      case 'progress':
        this.setAttribute('value', s);
        break;
      default:
        this._value = v;
    }
  }
  get defaultValue() {
    if (this.localName === 'textarea') return this.textContent;
    return this.getAttribute('value') || '';
  }
  set defaultValue(v) {
    if (this.localName === 'textarea') this.textContent = v;
    else this.setAttribute('value', v);
  }

  get checked() {
    if (this.localName !== 'input') return undefined;
    return this._checked === undefined ? this.hasAttribute('checked') : this._checked;
  }
  set checked(v) {
    if (this.localName !== 'input') {
      Object.defineProperty(this, 'checked', { value: v, writable: true, configurable: true, enumerable: true });
      return;
    }
    this._checked = Boolean(v);
    if (this._checked && this.type === 'radio') this._uncheckRadioGroup();
  }
  get defaultChecked() {
    return this.hasAttribute('checked');
  }
  _radioGroup() {
    const name = this.getAttribute('name');
    if (!name) return [];
    const form = this.closest('form');
    const root = form || this.getRootNode();
    const out = [];
    for (const el of root._descendants()) {
      if (el !== this && el.localName === 'input' && el.type === 'radio' && el.getAttribute('name') === name) {
        if ((el.closest('form') || null) === (form || null)) out.push(el);
      }
    }
    return out;
  }
  _uncheckRadioGroup() {
    for (const other of this._radioGroup()) other._checked = false;
  }
  get files() {
    if (this.localName !== 'input') return undefined;
    return this._files || [];
  }
  set files(v) {
    this._files = v;
  }
  get form() {
    return this.closest('form');
  }
  get labels() {
    const doc = this.ownerDocument;
    const out = [];
    if (!doc) return out;
    for (const l of doc._descendants()) if (l.localName === 'label' && l.control === this) out.push(l);
    return makeNodeList(out);
  }
  get control() {
    if (this.localName !== 'label') return undefined;
    const forId = this.getAttribute('for');
    if (forId !== null) {
      const root = this.getRootNode();
      for (const el of root._descendants()) if (el.getAttribute('id') === forId) return el;
      return null;
    }
    for (const el of this._descendants()) {
      if (['button', 'input', 'meter', 'output', 'progress', 'select', 'textarea'].includes(el.localName)) {
        if (!(el.localName === 'input' && el.type === 'hidden')) return el;
      }
    }
    return null;
  }
  get open() {
    return this.hasAttribute('open');
  }
  set open(v) {
    if (v) this.setAttribute('open', '');
    else this.removeAttribute('open');
  }
  select() {}
  setSelectionRange() {}
  checkValidity() {
    return true;
  }
  reportValidity() {
    return true;
  }
  setCustomValidity() {}
  showModal() {
    this.setAttribute('open', '');
  }
  show() {
    this.setAttribute('open', '');
  }
  close() {
    this.removeAttribute('open');
  }

  _afterInsert() {
    // An inserted option that is already selected deselects its siblings (single select).
    const visit = (el) => {
      if (el.localName === 'option') {
        if (el._isSelectedRaw()) {
          const select = el._ownerSelect();
          if (select && !select.hasAttribute('multiple')) {
            for (const o of select.options) if (o !== el && o._isSelectedRaw()) o._selected = false;
          }
        }
        return;
      }
      for (const c of el.childNodes) if (c.nodeType === 1) visit(c);
    };
    if (this.localName === 'option' || this.localName === 'optgroup') visit(this);
  }

  // ---- markup -------------------------------------------------------------
  get innerHTML() {
    return this.childNodes.map((c) => serializeNode(c, this)).join('');
  }
  set innerHTML(html) {
    const frag = parseFragment(this._doc(), html === null ? '' : String(html), this);
    this._removeAllChildren();
    if (this.localName === 'textarea') this._value = undefined;
    for (const c of frag.childNodes.slice()) this._insert(c, null);
  }
  get outerHTML() {
    return serializeNode(this, this.parentNode);
  }
  set outerHTML(html) {
    if (!this.parentNode) return;
    const frag = parseFragment(this._doc(), String(html), this.parentNode);
    this.replaceWith(...frag.childNodes.slice());
  }
  get innerText() {
    return this.textContent;
  }
  set innerText(v) {
    this.textContent = v;
  }
  insertAdjacentHTML(position, html) {
    const pos = String(position).toLowerCase();
    const context = pos === 'beforebegin' || pos === 'afterend' ? this.parentNode : this;
    if (!context) throw new DOMException_('The element has no parent.', 'NoModificationAllowedError');
    const frag = parseFragment(this._doc(), String(html), context);
    this._insertAdjacent(pos, frag);
  }
  insertAdjacentElement(position, el) {
    this._insertAdjacent(String(position).toLowerCase(), el);
    return el;
  }
  insertAdjacentText(position, text) {
    this._insertAdjacent(String(position).toLowerCase(), new Text_(this._doc(), String(text)));
  }
  _insertAdjacent(pos, node) {
    switch (pos) {
      case 'beforebegin':
        if (this.parentNode) this.parentNode._insert(node, this);
        break;
      case 'afterbegin':
        this._insert(node, this.firstChild);
        break;
      case 'beforeend':
        this._insert(node, null);
        break;
      case 'afterend':
        if (this.parentNode) this.parentNode._insert(node, this.nextSibling);
        break;
      default:
        throw new DOMException_(`The value provided ('${pos}') is not one of 'beforebegin', 'afterbegin', 'beforeend', or 'afterend'.`, 'SyntaxError');
    }
  }

  _shallowClone() {
    const copy = new Element_(this.ownerDocument, this.localName, this.namespaceURI);
    for (const [k, v] of this._attrs) copy._attrs.set(k, v);
    copy._value = this._value;
    copy._checked = this._checked;
    copy._selected = this._selected;
    return copy;
  }

  // ---- selectors ----------------------------------------------------------
  matches(selector) {
    return matchesSelector(this, selector, this);
  }
  webkitMatchesSelector(selector) {
    return this.matches(selector);
  }
  closest(selector) {
    const list = parseSelectorList(selector);
    for (let n = this; n && n.nodeType === 1; n = n.parentNode) {
      if (list.some((complex) => matchComplex(n, complex, complex.length - 1, this))) return n;
    }
    return null;
  }

  // ---- events / interaction ----------------------------------------------
  _eventHandlerFor(type) {
    const prop = 'on' + type;
    if (Object.prototype.hasOwnProperty.call(this, prop)) {
      return typeof this[prop] === 'function' ? this[prop] : null;
    }
    const code = this.getAttribute(prop);
    if (code === null) return null;
    if (!this._inlineHandlerCache) this._inlineHandlerCache = new Map();
    const cached = this._inlineHandlerCache.get(prop);
    if (cached && cached.code === code) return cached.fn;
    const doc = this.ownerDocument;
    let fn = null;
    if (doc && typeof doc._compileInlineHandler === 'function') {
      try {
        fn = doc._compileInlineHandler(code, prop, this);
      } catch (err) {
        this._reportListenerError(err, `compiling inline ${prop}="${code}"`);
        fn = null;
      }
    }
    this._inlineHandlerCache.set(prop, { code, fn });
    return fn;
  }

  _isRendered() {
    for (let n = this; n && n.nodeType === 1; n = n.parentNode) {
      if (n.hasAttribute('hidden')) return false;
      const disp = parseStyleText(n.getAttribute('style')).get('display');
      if (disp && disp.value.trim().toLowerCase() === 'none') return false;
      if (n.localName === 'details' && !n.hasAttribute('open') && n !== this) {
        const summary = n.children.find((c) => c.localName === 'summary');
        if (!summary || !summary.contains(this)) return false;
      }
    }
    return this.isConnected;
  }

  _isFocusable() {
    if (!this.isConnected) return false;
    if (isActuallyDisabled(this)) return false;
    if (!this._isRendered()) return false;
    if (this.localName === 'input' && this.type === 'hidden') return false;
    if (NATIVELY_FOCUSABLE.has(this.localName)) return true;
    if ((this.localName === 'a' || this.localName === 'area') && this.hasAttribute('href')) return true;
    if (this.hasAttribute('tabindex') && /^\s*-?\d+/.test(this.getAttribute('tabindex'))) return true;
    const ce = this.getAttribute('contenteditable');
    if (ce !== null && ce.toLowerCase() !== 'false') return true;
    return false;
  }

  focus() {
    const doc = this.ownerDocument;
    if (!doc || !this._isFocusable()) return;
    const prev = doc.activeElement;
    if (prev === this) return;
    if (prev && prev !== doc.body && prev.isConnected) {
      prev.dispatchEvent(new FocusEvent_('blur', { relatedTarget: this }));
      prev.dispatchEvent(new FocusEvent_('focusout', { bubbles: true, relatedTarget: this }));
    }
    doc._activeElement = this;
    this.dispatchEvent(new FocusEvent_('focus', { relatedTarget: prev || null }));
    this.dispatchEvent(new FocusEvent_('focusin', { bubbles: true, relatedTarget: prev || null }));
  }
  blur() {
    const doc = this.ownerDocument;
    if (!doc || doc._activeElement !== this) return;
    doc._activeElement = null;
    this.dispatchEvent(new FocusEvent_('blur', {}));
    this.dispatchEvent(new FocusEvent_('focusout', { bubbles: true }));
  }

  click() {
    if (isActuallyDisabled(this)) return;
    const doc = this.ownerDocument;
    const isInput = this.localName === 'input';
    const type = isInput ? this.type : null;
    // Legacy pre-activation: checkboxes / radios flip before the click event is dispatched.
    let undo = null;
    if (type === 'checkbox') {
      const before = this.checked;
      this._checked = !before;
      undo = () => {
        this._checked = before;
      };
    } else if (type === 'radio') {
      const before = this.checked;
      const others = this._radioGroup().filter((r) => r.checked);
      this._checked = true;
      this._uncheckRadioGroup();
      undo = () => {
        this._checked = before;
        for (const o of others) o._checked = true;
      };
      if (before) undo.unchanged = true;
    }
    const ev = new MouseEvent_('click', { bubbles: true, cancelable: true, composed: true, view: doc ? doc.defaultView : null });
    const notCanceled = this.dispatchEvent(ev);
    if (!notCanceled) {
      if (undo) undo();
      return;
    }
    if (type === 'checkbox' || (type === 'radio' && !(undo && undo.unchanged))) {
      this.dispatchEvent(new Event_('input', { bubbles: true }));
      this.dispatchEvent(new Event_('change', { bubbles: true }));
      return;
    }
    if (type === 'file' && doc && typeof doc._onActivation === 'function') doc._onActivation('file-input', this);
    // Label activation: clicking a label (or non-interactive content in it) clicks its control.
    const label = this.closest('label');
    if (label) {
      const control = label.control;
      const interactive = this.closest('button, input, select, textarea, a[href]');
      if (control && control !== this && !(interactive && label.contains(interactive))) control.click();
    }
    if (this.localName === 'a' && doc && typeof doc._onActivation === 'function') doc._onActivation('anchor', this);
    if (this.localName === 'summary') {
      const details = this.parentNode;
      if (details && details.nodeType === 1 && details.localName === 'details') {
        details.toggleAttribute('open');
        details.dispatchEvent(new Event_('toggle', {}));
      }
    }
  }

  // ---- layout stubs -------------------------------------------------------
  getBoundingClientRect() {
    return { x: 0, y: 0, top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0, toJSON() {} };
  }
  getClientRects() {
    return [];
  }
  scrollIntoView() {}
  scrollTo() {}
  scroll() {}
  scrollBy() {}
  get offsetWidth() {
    return 0;
  }
  get offsetHeight() {
    return 0;
  }
  get offsetTop() {
    return 0;
  }
  get offsetLeft() {
    return 0;
  }
  get offsetParent() {
    return this._isRendered() ? this.parentElement : null;
  }
  get clientWidth() {
    return 0;
  }
  get clientHeight() {
    return 0;
  }
  get scrollWidth() {
    return 0;
  }
  get scrollHeight() {
    return 0;
  }
  animate() {
    return { cancel() {}, finish() {}, finished: Promise.resolve() };
  }
  attachShadow() {
    throw new DOMException_('attachShadow is not supported by the test DOM shim', 'NotSupportedError');
  }
}

function reflectString(prop, attr) {
  Object.defineProperty(Element_.prototype, prop, {
    get() {
      return this.getAttribute(attr) || '';
    },
    set(v) {
      this.setAttribute(attr, v === null || v === undefined ? '' : String(v));
    },
    configurable: true,
    enumerable: true,
  });
}
function reflectBoolean(prop, attr) {
  Object.defineProperty(Element_.prototype, prop, {
    get() {
      return this.hasAttribute(attr);
    },
    set(v) {
      if (v) this.setAttribute(attr, '');
      else this.removeAttribute(attr);
    },
    configurable: true,
    enumerable: true,
  });
}
for (const [prop, attr] of [
  ['title', 'title'], ['href', 'href'], ['src', 'src'], ['name', 'name'], ['placeholder', 'placeholder'],
  ['download', 'download'], ['target', 'target'], ['rel', 'rel'], ['alt', 'alt'], ['htmlFor', 'for'],
  ['lang', 'lang'], ['dir', 'dir'], ['role', 'role'], ['ariaLabel', 'aria-label'], ['ariaSelected', 'aria-selected'],
  ['ariaExpanded', 'aria-expanded'], ['ariaHidden', 'aria-hidden'], ['ariaChecked', 'aria-checked'],
  ['ariaControls', 'aria-controls'], ['accept', 'accept'], ['pattern', 'pattern'], ['min', 'min'], ['max', 'max'],
  ['step', 'step'], ['autocomplete', 'autocomplete'], ['slot', 'slot'], ['media', 'media'], ['content', 'content'],
]) {
  reflectString(prop, attr);
}
for (const [prop, attr] of [
  ['readOnly', 'readonly'], ['required', 'required'], ['multiple', 'multiple'], ['autofocus', 'autofocus'],
  ['draggable', 'draggable'], ['inert', 'inert'], ['noValidate', 'novalidate'],
]) {
  reflectBoolean(prop, attr);
}

// ---------------------------------------------------------------------------
// Serialization
// ---------------------------------------------------------------------------

function serializeNode(node, parent) {
  if (node.nodeType === 3) {
    if (parent && parent.nodeType === 1 && RAW_TEXT_ELEMENTS.has(parent.localName)) return node.data;
    return escapeText(node.data);
  }
  if (node.nodeType === 8) return `<!--${node.data}-->`;
  if (node.nodeType === 11) return node.childNodes.map((c) => serializeNode(c, node)).join('');
  if (node.nodeType !== 1) return '';
  let out = `<${node.localName}`;
  for (const [k, v] of node._attrs) out += ` ${k}="${escapeAttr(v)}"`;
  out += '>';
  if (node.namespaceURI === HTML_NS && VOID_ELEMENTS.has(node.localName)) return out;
  out += node.childNodes.map((c) => serializeNode(c, node)).join('');
  out += `</${node.localName}>`;
  return out;
}

// ---------------------------------------------------------------------------
// HTML parser
// ---------------------------------------------------------------------------

const WS = /[\t\n\f\r ]/;

function parseAttributes(src, start) {
  // Returns { attrs: [[name, value]...], end: index after '>', selfClosing }
  const attrs = [];
  let i = start;
  const n = src.length;
  let selfClosing = false;
  for (;;) {
    while (i < n && (WS.test(src[i]) || src[i] === '/')) {
      if (src[i] === '/' && src[i + 1] === '>') selfClosing = true;
      i++;
    }
    if (i >= n) return { attrs, end: n, selfClosing };
    if (src[i] === '>') return { attrs, end: i + 1, selfClosing };
    selfClosing = false;
    let nameStart = i;
    // a leading '=' is part of the attribute name per the HTML spec
    if (src[i] === '=') i++;
    while (i < n && !WS.test(src[i]) && src[i] !== '=' && src[i] !== '>' && src[i] !== '/') i++;
    const name = src.slice(nameStart, i);
    while (i < n && WS.test(src[i])) i++;
    let value = '';
    if (src[i] === '=') {
      i++;
      while (i < n && WS.test(src[i])) i++;
      const q = src[i];
      if (q === '"' || q === "'") {
        const close = src.indexOf(q, i + 1);
        const stop = close === -1 ? n : close;
        value = src.slice(i + 1, stop);
        i = close === -1 ? n : close + 1;
      } else {
        const vs = i;
        while (i < n && !WS.test(src[i]) && src[i] !== '>') i++;
        value = src.slice(vs, i);
      }
      value = decodeEntities(value);
    }
    if (name) attrs.push([name, value]);
  }
}

function hasInScope(stack, name, extraBoundaries) {
  for (let i = stack.length - 1; i >= 0; i--) {
    const el = stack[i];
    if (el.nodeType !== 1) return false;
    if (el.namespaceURI === HTML_NS) {
      if (el.localName === name) return true;
      if (SCOPE_BOUNDARIES.has(el.localName)) return false;
      if (extraBoundaries && extraBoundaries.has(el.localName)) return false;
    }
  }
  return false;
}

function popUntil(stack, name) {
  while (stack.length > 1) {
    const el = stack.pop();
    if (el.nodeType === 1 && el.namespaceURI === HTML_NS && el.localName === name) return;
  }
}

const LIST_SCOPE = new Set(['ol', 'ul']);
const BUTTON_SCOPE = new Set(['button']);
const TABLE_SECTIONS = new Set(['tbody', 'thead', 'tfoot']);
const TABLE_END_TAGS = new Set(['table', 'tbody', 'thead', 'tfoot', 'tr', 'td', 'th', 'caption']);

function parseInto(doc, html, root, contextElement, isFragment) {
  const src = String(html);
  const n = src.length;
  // stack[0] is the insertion root (document, fragment); never popped.
  const stack = [root];
  const current = () => stack[stack.length - 1];
  const inForeign = () => {
    const c = current();
    if (c.nodeType === 1) return c.namespaceURI !== HTML_NS && c.localName !== 'foreignObject';
    return Boolean(isFragment && stack.length === 1 && contextElement && contextElement.namespaceURI !== HTML_NS && contextElement.localName !== 'foreignObject');
  };
  const appendText = (text) => {
    if (text === '') return;
    const cur = current();
    const last = cur.childNodes[cur.childNodes.length - 1];
    if (last && last.nodeType === 3) last.data += text;
    else {
      const t = new Text_(doc, text);
      cur.childNodes.push(t);
      t.parentNode = cur;
    }
  };
  const appendNode = (node) => {
    const cur = current();
    cur.childNodes.push(node);
    node.parentNode = cur;
  };

  let i = 0;
  while (i < n) {
    const lt = src.indexOf('<', i);
    if (lt === -1) {
      appendText(decodeEntities(src.slice(i)));
      break;
    }
    if (lt > i) appendText(decodeEntities(src.slice(i, lt)));
    i = lt;
    const next = src[i + 1];

    if (src.startsWith('<!--', i)) {
      const end = src.indexOf('-->', i + 4);
      const data = src.slice(i + 4, end === -1 ? n : end);
      appendNode(new Comment_(doc, data));
      i = end === -1 ? n : end + 3;
      continue;
    }
    if (next === '!' || next === '?') {
      const end = src.indexOf('>', i + 2);
      i = end === -1 ? n : end + 1;
      continue;
    }
    if (next === '/') {
      const m = /^<\/([a-zA-Z][^\t\n\f\r />]*)/.exec(src.slice(i, i + 80));
      if (!m) {
        // "</" not followed by a tag name: bogus comment per spec -> dropped
        const end = src.indexOf('>', i + 2);
        i = end === -1 ? n : end + 1;
        continue;
      }
      const end = src.indexOf('>', i + m[0].length);
      i = end === -1 ? n : end + 1;
      const rawName = m[1];
      const name = rawName.toLowerCase();
      // </body> and </html> never pop: trailing content still belongs to <body>.
      if (name === 'body' || name === 'html') continue;
      // Find the nearest matching open element.
      let matchIdx = -1;
      const tableEnd = TABLE_END_TAGS.has(name);
      for (let s = stack.length - 1; s >= 1; s--) {
        const el = stack[s];
        const elName = el.namespaceURI === HTML_NS ? el.localName : el.localName.toLowerCase();
        if (elName === name) {
          matchIdx = s;
          break;
        }
        if (el.namespaceURI !== HTML_NS) continue;
        // A stray *inline* end tag never closes through a "special" element.
        if (SPECIAL_ELEMENTS.has(el.localName) && !SPECIAL_ELEMENTS.has(name)) break;
        if (tableEnd) {
          // table-structure end tags close open cells / rows but never cross a nested table
          if (el.localName === 'table' || el.localName === 'template') break;
        } else if (SCOPE_BOUNDARIES.has(el.localName)) break;
      }
      if (matchIdx !== -1) stack.length = matchIdx;
      continue;
    }
    if (!next || !/[a-zA-Z]/.test(next)) {
      appendText('<');
      i += 1;
      continue;
    }

    // ---- start tag --------------------------------------------------------
    const m = /^<([a-zA-Z][^\t\n\f\r />]*)/.exec(src.slice(i, i + 80));
    const rawName = m[1];
    const { attrs, end, selfClosing } = parseAttributes(src, i + m[0].length);
    i = end;
    const foreign = inForeign();
    const lower = rawName.toLowerCase();
    let ns = HTML_NS;
    let localName = lower;
    if (lower === 'svg' || lower === 'math') {
      ns = lower === 'svg' ? SVG_NS : 'http://www.w3.org/1998/Math/MathML';
    } else if (foreign) {
      const cur = current();
      ns = cur.nodeType === 1 ? cur.namespaceURI : contextElement.namespaceURI;
      localName = rawName;
    }

    if (ns === HTML_NS) {
      if (lower === 'html' || lower === 'head' || lower === 'body') {
        if (isFragment) continue;
        const existing = lower === 'html' ? doc.documentElement : doc.documentElement && doc.documentElement.children.find((c) => c.localName === lower);
        if (existing) {
          for (const [k, v] of attrs) if (!existing.hasAttribute(k)) existing._setAttrRaw(k, v);
          continue;
        }
        if (lower === 'body') {
          // an open <head> is implicitly closed by <body>
          for (let s = stack.length - 1; s >= 1; s--) {
            if (stack[s].localName === 'head') {
              stack.length = s;
              break;
            }
          }
        }
      }
      // implied end tags
      if (P_CLOSERS.has(lower) && hasInScope(stack, 'p', BUTTON_SCOPE)) popUntil(stack, 'p');
      if (lower === 'li' && hasInScope(stack, 'li', LIST_SCOPE)) popUntil(stack, 'li');
      if ((lower === 'dd' || lower === 'dt') && (hasInScope(stack, 'dd') || hasInScope(stack, 'dt'))) {
        while (stack.length > 1) {
          const el = stack.pop();
          if (el.localName === 'dd' || el.localName === 'dt') break;
        }
      }
      if (lower === 'option' && current().nodeType === 1 && current().localName === 'option') stack.pop();
      if (lower === 'optgroup') {
        if (current().nodeType === 1 && current().localName === 'option') stack.pop();
        if (current().nodeType === 1 && current().localName === 'optgroup') stack.pop();
      }
      if (/^h[1-6]$/.test(lower) && current().nodeType === 1 && /^h[1-6]$/.test(current().localName)) stack.pop();
      if (lower === 'button' && hasInScope(stack, 'button')) popUntil(stack, 'button');
      if (lower === 'a') {
        for (let s = stack.length - 1; s >= 1; s--) {
          const el = stack[s];
          if (el.localName === 'a' && el.namespaceURI === HTML_NS) {
            stack.length = s;
            break;
          }
          if (SPECIAL_ELEMENTS.has(el.localName)) break;
        }
      }
      if (lower === 'tr') {
        for (let s = stack.length - 1; s >= 1; s--) {
          const nm = stack[s].localName;
          if (nm === 'tr') {
            stack.length = s;
            break;
          }
          if (nm === 'table' || TABLE_SECTIONS.has(nm) || nm === 'template') break;
        }
      }
      if (lower === 'td' || lower === 'th') {
        for (let s = stack.length - 1; s >= 1; s--) {
          const nm = stack[s].localName;
          if (nm === 'td' || nm === 'th') {
            stack.length = s;
            break;
          }
          if (nm === 'tr' || nm === 'table' || nm === 'template') break;
        }
      }
      if (TABLE_SECTIONS.has(lower) || lower === 'caption' || lower === 'colgroup') {
        for (let s = stack.length - 1; s >= 1; s--) {
          const nm = stack[s].localName;
          if (TABLE_SECTIONS.has(nm) || nm === 'caption' || nm === 'colgroup') {
            stack.length = s;
            break;
          }
          if (nm === 'table' || nm === 'template') break;
        }
      }
    }

    const el = new Element_(doc, localName, ns);
    for (const [k, v] of attrs) {
      const key = el._attrKey(k);
      if (!el._attrs.has(key)) el._attrs.set(key, v);
    }
    appendNode(el);

    if (ns === HTML_NS && VOID_ELEMENTS.has(lower)) continue;
    if (ns !== HTML_NS && selfClosing) continue;

    if (ns === HTML_NS && (RAW_TEXT_ELEMENTS.has(lower) || RCDATA_ELEMENTS.has(lower))) {
      const closeRe = new RegExp(`</${lower}(?=[\\t\\n\\f\\r />])`, 'i');
      const rest = src.slice(i);
      const cm = closeRe.exec(rest);
      let body = cm ? rest.slice(0, cm.index) : rest;
      if (RCDATA_ELEMENTS.has(lower)) {
        body = decodeEntities(body);
        if (lower === 'textarea' && body.startsWith('\n')) body = body.slice(1);
        else if (lower === 'textarea' && body.startsWith('\r\n')) body = body.slice(2);
      }
      if (body !== '') {
        const t = new Text_(doc, body);
        el.childNodes.push(t);
        t.parentNode = el;
      }
      if (cm) {
        const gt = src.indexOf('>', i + cm.index);
        i = gt === -1 ? n : gt + 1;
      } else i = n;
      continue;
    }
    stack.push(el);
  }
}

function parseFragment(doc, html, contextElement) {
  const frag = new DocumentFragment_(doc);
  const ctx = contextElement && contextElement.nodeType === 1 ? contextElement : null;
  if (ctx && ctx.namespaceURI === HTML_NS && (RAW_TEXT_ELEMENTS.has(ctx.localName) || RCDATA_ELEMENTS.has(ctx.localName))) {
    const text = RCDATA_ELEMENTS.has(ctx.localName) ? decodeEntities(html) : html;
    if (text !== '') frag._insert(new Text_(doc, text), null);
    return frag;
  }
  parseInto(doc, html, frag, ctx, true);
  return frag;
}

// ---------------------------------------------------------------------------
// Document
// ---------------------------------------------------------------------------

class Document_ extends Node_ {
  constructor() {
    super(null, 9);
    this.readyState = 'loading';
    this._activeElement = null;
    this._errorSinkFn = null;
    this._compileInlineHandler = null;
    this._onActivation = null;
    this.defaultView = null;
    this.cookie = '';
    this.visibilityState = 'visible';
    this.hidden = false;
    this.referrer = '';
    this.contentType = 'text/html';
    this.characterSet = 'UTF-8';
    this.compatMode = 'CSS1Compat';
    this.currentScript = null;
  }
  get nodeName() {
    return '#document';
  }
  _eventParent() {
    return this.defaultView || null;
  }
  get documentElement() {
    return this.childNodes.find((n) => n.nodeType === 1) || null;
  }
  get head() {
    const html = this.documentElement;
    return html ? html.children.find((c) => c.localName === 'head') || null : null;
  }
  get body() {
    const html = this.documentElement;
    return html ? html.children.find((c) => c.localName === 'body') || null : null;
  }
  get title() {
    const head = this.head;
    const t = head && head.children.find((c) => c.localName === 'title');
    return t ? t.textContent.replace(/\s+/g, ' ').trim() : '';
  }
  set title(v) {
    const head = this.head;
    if (!head) return;
    let t = head.children.find((c) => c.localName === 'title');
    if (!t) {
      t = this.createElement('title');
      head.appendChild(t);
    }
    t.textContent = String(v);
  }
  get activeElement() {
    const a = this._activeElement;
    if (a && a.isConnected) return a;
    return this.body;
  }
  get location() {
    return this.defaultView ? this.defaultView.location : null;
  }
  get URL() {
    return this.defaultView ? this.defaultView.location.href : 'about:blank';
  }
  get scrollingElement() {
    return this.documentElement;
  }
  get forms() {
    return this.getElementsByTagName('form');
  }
  get scripts() {
    return this.getElementsByTagName('script');
  }
  get styleSheets() {
    return [];
  }
  get fonts() {
    return { ready: Promise.resolve(), load: () => Promise.resolve([]), check: () => true };
  }
  hasFocus() {
    return true;
  }
  getElementById(id) {
    const want = String(id);
    for (const el of this._descendants()) if (el._attrs.get('id') === want) return el;
    return null;
  }
  getElementsByName(name) {
    const want = String(name);
    const out = [];
    for (const el of this._descendants()) if (el.getAttribute('name') === want) out.push(el);
    return makeNodeList(out);
  }
  createElement(name) {
    const s = String(name);
    if (!/^[a-zA-Z][^\s/>\0]*$/.test(s)) {
      throw new DOMException_(`The tag name provided ('${s}') is not a valid name.`, 'InvalidCharacterError');
    }
    return new Element_(this, s.toLowerCase(), HTML_NS);
  }
  createElementNS(ns, name) {
    const local = String(name).includes(':') ? String(name).split(':').pop() : String(name);
    return new Element_(this, local, ns || HTML_NS);
  }
  createTextNode(data) {
    return new Text_(this, String(data));
  }
  createComment(data) {
    return new Comment_(this, String(data));
  }
  createDocumentFragment() {
    return new DocumentFragment_(this);
  }
  createEvent() {
    const ev = new Event_('', {});
    ev.initEvent = (type, bubbles, cancelable) => {
      ev.type = String(type);
      ev.bubbles = Boolean(bubbles);
      ev.cancelable = Boolean(cancelable);
    };
    return ev;
  }
  createRange() {
    return {
      setStart() {}, setEnd() {}, selectNodeContents() {}, collapse() {},
      createContextualFragment: (html) => parseFragment(this, String(html), this.body),
      getBoundingClientRect: () => ({ x: 0, y: 0, top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0 }),
    };
  }
  importNode(node, deep) {
    return node.cloneNode(deep);
  }
  adoptNode(node) {
    if (node.parentNode) node.parentNode._detach(node);
    node._adopt(this);
    return node;
  }
  execCommand() {
    return false;
  }
  getSelection() {
    return { removeAllRanges() {}, addRange() {}, toString: () => '', rangeCount: 0 };
  }
  elementFromPoint() {
    return null;
  }
  write() {
    throw new DOMException_('document.write is not supported by the test DOM shim', 'NotSupportedError');
  }
  open() {}
  close() {}
  _shallowClone() {
    return new Document_();
  }
}

function parseDocument(html) {
  const doc = new Document_();
  parseInto(doc, html, doc, null, false);
  // Fix-ups for documents lacking explicit <html>/<head>/<body>.
  let htmlEl = doc.documentElement;
  if (!htmlEl || htmlEl.localName !== 'html') {
    const wrapper = new Element_(doc, 'html', HTML_NS);
    const body = new Element_(doc, 'body', HTML_NS);
    for (const c of doc.childNodes.slice()) {
      if (c.nodeType === 1 || c.nodeType === 3) {
        doc.childNodes.splice(doc.childNodes.indexOf(c), 1);
        body.childNodes.push(c);
        c.parentNode = body;
      }
    }
    wrapper.childNodes.push(body);
    body.parentNode = wrapper;
    doc.childNodes.push(wrapper);
    wrapper.parentNode = doc;
    htmlEl = wrapper;
  }
  if (!doc.head) {
    const head = new Element_(doc, 'head', HTML_NS);
    htmlEl.childNodes.unshift(head);
    head.parentNode = htmlEl;
  }
  if (!doc.body) {
    const body = new Element_(doc, 'body', HTML_NS);
    for (const c of htmlEl.childNodes.slice()) {
      if (c.nodeType === 1 && c.localName === 'head') continue;
      htmlEl.childNodes.splice(htmlEl.childNodes.indexOf(c), 1);
      body.childNodes.push(c);
      c.parentNode = body;
    }
    htmlEl.childNodes.push(body);
    body.parentNode = htmlEl;
  }
  return doc;
}

module.exports = {
  HTML_NS,
  SVG_NS,
  DOMException: DOMException_,
  Event: Event_,
  UIEvent: UIEvent_,
  MouseEvent: MouseEvent_,
  KeyboardEvent: KeyboardEvent_,
  FocusEvent: FocusEvent_,
  InputEvent: InputEvent_,
  CustomEvent: CustomEvent_,
  HashChangeEvent: HashChangeEvent_,
  EventTarget: EventTarget_,
  Node: Node_,
  Text: Text_,
  Comment: Comment_,
  Element: Element_,
  DocumentFragment: DocumentFragment_,
  Document: Document_,
  DOMTokenList: DOMTokenList_,
  parseDocument,
  parseFragment,
  parseSelectorList,
  matchesSelector,
  matchSpecificity,
  parseStyleText,
  splitTopLevel,
  decodeEntities,
  serializeNode,
  isActuallyDisabled,
};
