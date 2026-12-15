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
 * Minimal CSS parser + cascade resolver used by the UI test harness.
 *
 * It is intentionally small: it understands style rules, @media (min/max
 * width & height on a fixed desktop viewport), @supports (assumed true),
 * `!important`, selector specificity, source order, inline styles, `var()`
 * substitution with inherited custom properties and the border / background
 * shorthands that the GCP Console design contract talks about.
 *
 * Test-support code only; NOT part of the application.
 */

const { matchSpecificity, parseStyleText, splitTopLevel } = require('./dom_shim.js');

const INHERITED = new Set([
  'color', 'font-family', 'font-size', 'font-weight', 'font-style', 'line-height', 'letter-spacing', 'text-align',
  'visibility', 'cursor', 'white-space', 'list-style', 'list-style-type', 'text-transform', 'word-break',
]);

const BORDER_STYLES = new Set(['none', 'hidden', 'dotted', 'dashed', 'solid', 'double', 'groove', 'ridge', 'inset', 'outset']);
const SIDES = ['top', 'right', 'bottom', 'left'];

function stripComments(text) {
  return String(text).replace(/\/\*[\s\S]*?\*\//g, '');
}

function findBlockEnd(text, openIdx) {
  let depth = 0;
  let quote = null;
  for (let i = openIdx; i < text.length; i++) {
    const ch = text[i];
    if (quote) {
      if (ch === '\\') i++;
      else if (ch === quote) quote = null;
      continue;
    }
    if (ch === '"' || ch === "'") quote = ch;
    else if (ch === '{') depth++;
    else if (ch === '}') {
      depth--;
      if (depth === 0) return i;
    }
  }
  return text.length;
}

function parseDeclarations(body) {
  const out = [];
  for (const [prop, entry] of parseStyleText(body)) out.push({ prop, value: entry.value, important: entry.important });
  return out;
}

/** Parses CSS text into a flat list of style rules: { selector, decls, media[], order }. */
function parseCss(text) {
  const rules = [];
  let order = 0;
  const walk = (src, media) => {
    let i = 0;
    while (i < src.length) {
      // skip whitespace
      while (i < src.length && /\s/.test(src[i])) i++;
      if (i >= src.length) break;
      let j = i;
      let quote = null;
      for (; j < src.length; j++) {
        const ch = src[j];
        if (quote) {
          if (ch === '\\') j++;
          else if (ch === quote) quote = null;
          continue;
        }
        if (ch === '"' || ch === "'") quote = ch;
        else if (ch === '{' || ch === ';' || ch === '}') break;
      }
      const prelude = src.slice(i, j).trim();
      if (j >= src.length) break;
      if (src[j] === ';' || src[j] === '}') {
        i = j + 1; // @import / @charset statements or stray tokens
        continue;
      }
      const end = findBlockEnd(src, j);
      const body = src.slice(j + 1, end);
      i = end + 1;
      if (prelude.startsWith('@')) {
        const m = /^@([a-zA-Z-]+)\s*(.*)$/s.exec(prelude);
        const name = m ? m[1].toLowerCase() : '';
        if (name === 'media') walk(body, media.concat([m[2].trim()]));
        else if (name === 'supports' || name === 'layer' || name === 'container') walk(body, media);
        // @keyframes, @font-face, @page ... carry no element style rules
        continue;
      }
      if (!prelude) continue;
      rules.push({ selector: prelude.replace(/\s+/g, ' '), decls: parseDeclarations(body), media, order: order++ });
    }
  };
  walk(stripComments(text), []);
  return rules;
}

function lengthPx(value) {
  const m = /^(-?[\d.]+)(px|em|rem)?$/.exec(String(value).trim());
  if (!m) return NaN;
  return parseFloat(m[1]) * (m[2] === 'em' || m[2] === 'rem' ? 16 : 1);
}

function mediaFeatureMatches(feature, env) {
  const m = /^\(\s*([a-z-]+)\s*(?::\s*([^)]+?))?\s*\)$/i.exec(feature);
  if (!m) return false;
  const name = m[1].toLowerCase();
  const value = m[2] === undefined ? null : m[2].trim().toLowerCase();
  switch (name) {
    case 'min-width':
      return env.width >= lengthPx(value);
    case 'max-width':
      return env.width <= lengthPx(value);
    case 'min-height':
      return env.height >= lengthPx(value);
    case 'max-height':
      return env.height <= lengthPx(value);
    case 'orientation':
      return value === (env.width >= env.height ? 'landscape' : 'portrait');
    case 'prefers-color-scheme':
      return value === 'light';
    case 'prefers-reduced-motion':
      return value === 'no-preference';
    case 'hover':
    case 'any-hover':
      return value === 'hover';
    case 'pointer':
    case 'any-pointer':
      return value === 'fine';
    default:
      return false;
  }
}

function mediaMatches(query, env) {
  return splitTopLevel(query, ',').some((alt) => {
    let q = alt.trim().toLowerCase();
    if (!q) return true;
    let negate = false;
    if (q.startsWith('not ')) {
      negate = true;
      q = q.slice(4).trim();
    }
    if (q.startsWith('only ')) q = q.slice(5).trim();
    const parts = q.split(/\s+and\s+/);
    const ok = parts.every((part) => {
      const p = part.trim();
      if (p === 'all' || p === 'screen') return true;
      if (p === 'print' || p === 'speech') return false;
      return mediaFeatureMatches(p, env);
    });
    return negate ? !ok : ok;
  });
}

function compareSpec(a, b) {
  for (let i = 0; i < 3; i++) if (a[i] !== b[i]) return a[i] - b[i];
  return 0;
}

function tokenize(value) {
  // split on top-level whitespace (keeps rgb(...) / var(...) / calc(...) together)
  const out = [];
  let depth = 0;
  let cur = '';
  for (const ch of String(value).trim()) {
    if (ch === '(') depth++;
    if (ch === ')') depth--;
    if (/\s/.test(ch) && depth === 0) {
      if (cur) out.push(cur);
      cur = '';
    } else cur += ch;
  }
  if (cur) out.push(cur);
  return out;
}

function isWidthToken(tok) {
  return /^(thin|medium|thick)$/i.test(tok) || /^-?[\d.]/.test(tok) || /^calc\(/i.test(tok);
}

function expandBorderSide(value) {
  // CSS: omitted components reset to their initial values.
  const out = { width: 'medium', style: 'none', color: 'currentcolor' };
  for (const tok of tokenize(value)) {
    const low = tok.toLowerCase();
    if (BORDER_STYLES.has(low)) out.style = low;
    else if (isWidthToken(tok)) out.width = low;
    else out.color = low;
  }
  return out;
}

function fourValues(value) {
  const t = tokenize(value);
  if (t.length === 1) return [t[0], t[0], t[0], t[0]];
  if (t.length === 2) return [t[0], t[1], t[0], t[1]];
  if (t.length === 3) return [t[0], t[1], t[2], t[1]];
  return [t[0], t[1], t[2], t[3]];
}

/** Expands the shorthands we care about into longhands (the shorthand itself is kept too). */
function expandShorthand(prop, value) {
  const out = [[prop, value]];
  if (prop === 'border') {
    const s = expandBorderSide(value);
    for (const side of SIDES) {
      out.push([`border-${side}-width`, s.width], [`border-${side}-style`, s.style], [`border-${side}-color`, s.color]);
    }
  } else if (/^border-(top|right|bottom|left)$/.test(prop)) {
    const side = prop.slice(7);
    const s = expandBorderSide(value);
    out.push([`border-${side}-width`, s.width], [`border-${side}-style`, s.style], [`border-${side}-color`, s.color]);
  } else if (prop === 'border-width' || prop === 'border-style' || prop === 'border-color') {
    const kind = prop.slice(7);
    const vals = fourValues(value);
    SIDES.forEach((side, i) => out.push([`border-${side}-${kind}`, vals[i].toLowerCase()]));
  } else if (prop === 'background') {
    const toks = tokenize(value);
    const colour = toks.find((t) => /^(#[0-9a-f]{3,8}|rgba?\(.*\)|hsla?\(.*\)|transparent|white|black|[a-z]+)$/i.test(t) && !/^(none|no-repeat|repeat|repeat-x|repeat-y|fixed|scroll|local|center|top|bottom|left|right|cover|contain|border-box|padding-box|content-box)$/i.test(t) && !/^(url|linear-gradient|radial-gradient|conic-gradient)\(/i.test(t));
    out.push(['background-color', colour ? colour.toLowerCase() : 'transparent']);
  } else if (prop === 'outline') {
    const s = expandBorderSide(value);
    out.push(['outline-width', s.width], ['outline-style', s.style], ['outline-color', s.color]);
  }
  return out;
}

class Stylesheet {
  constructor(cssText, env) {
    this.env = Object.assign({ width: 1440, height: 900 }, env || {});
    this.rules = parseCss(cssText).filter((r) => r.media.every((q) => mediaMatches(q, this.env)));
    this._customCache = new WeakMap();
    this._version = 0;
  }

  /** Winning raw declarations (before var() substitution) for el / pseudo-element. */
  _winners(el, pseudo, filter) {
    const winners = new Map();
    const consider = (prop, value, important, spec, order, inline) => {
      if (filter && !filter(prop)) return;
      const cand = { value, important, spec, order, inline };
      const cur = winners.get(prop);
      if (!cur) {
        winners.set(prop, cand);
        return;
      }
      let better;
      if (cand.important !== cur.important) better = cand.important;
      else if (cand.inline !== cur.inline) better = cand.inline;
      else {
        const c = compareSpec(cand.spec, cur.spec);
        better = c > 0 || (c === 0 && cand.order >= cur.order);
      }
      if (better) winners.set(prop, cand);
    };
    // UA default: [hidden] { display: none } (lowest priority)
    if (!pseudo && el.hasAttribute('hidden')) consider('display', 'none', false, [0, 0, -1], -1, false);
    for (const rule of this.rules) {
      const spec = matchSpecificity(el, rule.selector, pseudo || null);
      if (!spec) continue;
      rule.decls.forEach((d, i) => consider(d.prop, d.value, d.important, spec, rule.order + i / 10000, false));
    }
    if (!pseudo) {
      let i = 0;
      for (const [prop, entry] of parseStyleText(el.getAttribute('style'))) {
        consider(prop, entry.value, entry.important, [0, 0, 0], 1e9 + i++, true);
      }
    }
    return winners;
  }

  /** Custom properties visible on el (cascaded on the element, inherited from ancestors). */
  customProperties(el) {
    const own = new Map();
    for (const [prop, w] of this._winners(el, null, (p) => p.startsWith('--'))) own.set(prop, w.value);
    const parent = el.parentNode && el.parentNode.nodeType === 1 ? el.parentNode : null;
    if (!parent) return own;
    const merged = new Map(this.customProperties(parent));
    for (const [k, v] of own) merged.set(k, v);
    return merged;
  }

  resolveVars(value, custom, depth) {
    const d = depth || 0;
    if (d > 20 || String(value).indexOf('var(') === -1) return value;
    let out = '';
    const src = String(value);
    let i = 0;
    while (i < src.length) {
      const idx = src.indexOf('var(', i);
      if (idx === -1) {
        out += src.slice(i);
        break;
      }
      out += src.slice(i, idx);
      let depthParen = 1;
      let j = idx + 4;
      for (; j < src.length && depthParen > 0; j++) {
        if (src[j] === '(') depthParen++;
        else if (src[j] === ')') depthParen--;
      }
      const inner = src.slice(idx + 4, j - 1);
      const comma = splitTopLevel(inner, ',');
      const name = comma[0].trim();
      const fallback = comma.length > 1 ? comma.slice(1).join(',').trim() : null;
      let replacement;
      if (custom.has(name)) replacement = this.resolveVars(custom.get(name), custom, d + 1);
      else if (fallback !== null) replacement = this.resolveVars(fallback, custom, d + 1);
      else replacement = '';
      out += replacement;
      i = j;
    }
    return out.trim();
  }

  /**
   * Cascaded (specified) style of an element or one of its pseudo-elements,
   * with var() resolved and border/background shorthands expanded.
   */
  cascaded(el, pseudo) {
    const custom = this.customProperties(el);
    const raw = [];
    const push = (prop, value, important, spec, order, inline) => {
      const resolved = this.resolveVars(value, custom);
      for (const [p, v] of expandShorthand(prop, resolved)) raw.push({ prop: p, value: v, important, spec, order, inline });
    };
    if (!pseudo && el.hasAttribute('hidden')) push('display', 'none', false, [0, 0, -1], -1, false);
    for (const rule of this.rules) {
      const spec = matchSpecificity(el, rule.selector, pseudo || null);
      if (!spec) continue;
      rule.decls.forEach((d, i) => {
        if (!d.prop.startsWith('--')) push(d.prop, d.value, d.important, spec, rule.order + i / 10000, false);
      });
    }
    if (!pseudo) {
      let i = 0;
      for (const [prop, entry] of parseStyleText(el.getAttribute('style'))) {
        if (!prop.startsWith('--')) push(prop, entry.value, entry.important, [0, 0, 0], 1e9 + i++, true);
      }
    }
    const winners = new Map();
    for (const cand of raw) {
      const cur = winners.get(cand.prop);
      if (!cur) {
        winners.set(cand.prop, cand);
        continue;
      }
      let better;
      if (cand.important !== cur.important) better = cand.important;
      else if (cand.inline !== cur.inline) better = cand.inline;
      else {
        const c = compareSpec(cand.spec, cur.spec);
        better = c > 0 || (c === 0 && cand.order >= cur.order);
      }
      if (better) winners.set(cand.prop, cand);
    }
    const out = {};
    for (const [prop, w] of winners) out[prop] = w.value;
    return out;
  }

  /** Value of one property including inheritance for inherited properties. */
  computedValue(el, prop, pseudo) {
    const own = this.cascaded(el, pseudo);
    const v = own[prop];
    if (v !== undefined && v !== 'inherit') return v;
    if (INHERITED.has(prop) || v === 'inherit') {
      const parent = pseudo ? el : el.parentNode && el.parentNode.nodeType === 1 ? el.parentNode : null;
      if (parent) return this.computedValue(parent, prop, null);
    }
    return undefined;
  }

  computed(el, props, pseudo) {
    const out = {};
    for (const p of props) {
      const v = this.computedValue(el, p, pseudo);
      out[p] = v === undefined ? null : v;
    }
    return out;
  }

  /** True when neither the element nor any ancestor computes to display:none. */
  isDisplayed(el) {
    for (let n = el; n && n.nodeType === 1; n = n.parentNode) {
      const d = this.cascaded(n, null).display;
      if (d !== undefined && String(d).trim().toLowerCase() === 'none') return false;
    }
    return el.isConnected;
  }
}

module.exports = { Stylesheet, parseCss, mediaMatches, expandShorthand };
