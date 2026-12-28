'use strict';
// tpy-inspect page: the modules and functions of one recording, their source
// and their THIR. Every string from the recording reaches the DOM through
// textContent (el()), never as markup: sources are full of '<' and '&'.

const $ = (id) => document.getElementById(id);
const SETTINGS_KEY = 'tpy-inspect';
const FONT_MIN = 9, FONT_MAX = 24;

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = String(text);
  return e;
}
function clear(node) { node.replaceChildren(); return node; }

let prefs = {};
try { prefs = JSON.parse(localStorage.getItem(SETTINGS_KEY)) || {}; } catch (e) { /* blocked or bad */ }
function savePrefs() { try { localStorage.setItem(SETTINGS_KEY, JSON.stringify(prefs)); } catch (e) { /* */ } }

const state = {
  program: null,
  mod: null,          // the module shown
  fn: null,           // the function shown; null: all of the module
};

/* ------------------------------------------------------ Python tokenizer */

const PY_KW = new Set(('False None True and as assert async await break class continue def del elif else ' +
  'except finally for from global if import in is lambda nonlocal not or pass raise return try while with ' +
  'yield match case type').split(' '));
const PY_BI = new Set(('print len range int str float bool list dict set tuple bytes bytearray object super ' +
  'isinstance issubclass min max sum abs any all enumerate zip map filter sorted reversed iter next open ' +
  'repr hash id type ord chr round divmod pow hex oct bin format getattr setattr hasattr callable ' +
  'Exception ValueError TypeError KeyError IndexError RuntimeError StopIteration NotImplemented').split(' '));
const STR_START = /^[rRbBuUfFtT]{0,2}("""|'''|"|')/;
const NUM = /^(0[xXoObB][0-9a-fA-F_]+|(\d[\d_]*\.?[\d_]*|\.\d[\d_]*)([eE][+-]?\d+)?[jJ]?)/;
const IDENT = /^[\p{L}_][\p{L}\p{N}_]*/u;

// The end of a string whose text goes on at `from`; -1: it is still open.
function stringEnd(text, from, quote) {
  for (let i = from; i < text.length; i++) {
    if (text[i] === '\\') i++;
    else if (text.startsWith(quote, i)) return i + quote.length;
  }
  return -1;
}

// Whether a string still open at the end of a line goes on in the next one.
function goesOn(text, quote) { return quote.length === 3 || /(^|[^\\])(\\\\)*\\$/.test(text); }

// One token list per line: [{s, e, c}] with char offsets and a class.
function tokenizePython(lines) {
  const out = [];
  let open = null;   // the closing quote of a string still open at line end
  for (const text of lines) {
    const toks = [];
    let i = 0, prevWord = null;
    if (open) {
      const end = stringEnd(text, 0, open);
      const stop = end < 0 ? text.length : end;
      toks.push({ s: 0, e: stop, c: 't-str' });
      i = stop;
      if (end >= 0 || !goesOn(text, open)) open = null;
    }
    while (i < text.length) {
      const rest = text.slice(i);
      const ch = text[i];
      if (ch === ' ' || ch === '\t') { i++; continue; }
      if (ch === '#') { toks.push({ s: i, e: text.length, c: 't-com' }); break; }
      let m = STR_START.exec(rest);
      if (m) {
        const q = m[1], start = i + m[0].length;
        const end = stringEnd(text, start, q), stop = end < 0 ? text.length : end;
        toks.push({ s: i, e: stop, c: 't-str' });
        if (end < 0 && goesOn(text, q)) open = q;
        i = stop;
        prevWord = null;
        continue;
      }
      if (ch === '@' && toks.length === 0) {
        m = /^@[\p{L}_][\p{L}\p{N}_.]*/u.exec(rest);
        if (m) { toks.push({ s: i, e: i + m[0].length, c: 't-dec' }); i += m[0].length; continue; }
      }
      m = NUM.exec(rest);
      if (m && m[0].length && !(i > 0 && /[\p{L}\p{N}_]/u.test(text[i - 1]))) {
        toks.push({ s: i, e: i + m[0].length, c: 't-num' }); i += m[0].length; prevWord = null; continue;
      }
      m = IDENT.exec(rest);
      if (m) {
        const w = m[0];
        let c = '';
        if (prevWord === 'def') c = 't-def';
        else if (prevWord === 'class') c = 't-cls';
        else if (PY_KW.has(w)) c = 't-kw';
        else if (w === 'self' || w === 'cls') c = 't-self';
        else if (PY_BI.has(w)) c = 't-bi';
        toks.push({ s: i, e: i + w.length, c });
        prevWord = w; i += w.length; continue;
      }
      toks.push({ s: i, e: i + 1, c: /[=+\-*/%<>!&|^~]/.test(ch) ? 't-op' : '' });
      prevWord = null; i++;
    }
    out.push(toks);
  }
  return out;
}

/* ---------------------------------------------- the functions of a module */

function row(name) {
  const r = el('div', 'row');
  r.appendChild(el('span', 'name', name));
  return r;
}

function renderItems() {
  const box = clear($('item-list'));
  const { mod, fn } = state;
  const all = row('whole module');
  all.classList.add('all');
  all.classList.toggle('active', !fn);
  all.addEventListener('click', () => select(mod, null));
  box.appendChild(all);
  for (const f of mod.functions) {
    const r = row(f.label);
    r.classList.toggle('active', fn === f);
    r.classList.toggle('none', f.thir === null);
    if (f.ranges.length) r.appendChild(el('span', 'num', f.ranges[0][0]));
    r.title = f.thir === null ? 'No THIR: ' + f.why : f.label;
    r.addEventListener('click', () => select(mod, f));
    box.appendChild(r);
  }
}

/* --------------------------------------------------- the list of modules */

// Every character of the query in order (spaces ignored). Runs of characters and
// the starts of words count, and more so in the last part of a dotted name.
// Returns the score and the matched positions, or null.
function fuzzyMatch(query, name) {
  const q = query.toLowerCase().replace(/\s+/g, '');
  if (!q) return { score: 0, hits: [] };
  const text = name.toLowerCase();
  const lastPart = name.lastIndexOf('.') + 1;
  const wordStart = (i) => i === 0 || '._'.includes(name[i - 1]);
  // whether the query from k on still occurs, in order, after position j
  const fits = (k, j) => {
    for (; k < q.length && j !== -1; k++) j = text.indexOf(q[k], j + 1);
    return j !== -1;
  };
  let best = null;
  for (let start = text.indexOf(q[0]); start !== -1; start = text.indexOf(q[0], start + 1)) {
    if (!fits(1, start)) break;
    const hits = [start];
    for (let k = 1; k < q.length; k++) {
      const next = hits[k - 1] + 1;
      let at = text.indexOf(q[k], next);
      // the start of a word before the middle of one, if the rest still fits after it
      for (let j = at; at !== next && j !== -1; j = text.indexOf(q[k], j + 1)) {
        if (wordStart(j) && fits(k + 1, j)) { at = j; break; }
      }
      hits.push(at);
    }
    let score = hits[0] === lastPart ? 6 : 0;
    hits.forEach((h, n) => {
      score += 1 + (n && h === hits[n - 1] + 1 ? 5 : 0) + (wordStart(h) ? 3 : 0) + (h >= lastPart ? 2 : 0);
    });
    score -= (hits[hits.length - 1] - hits[0]) * 0.05;
    if (!best || score > best.score) best = { score, hits };
  }
  return best;
}

// The modules that match by where they come from: the program's own, then each
// library's, by name; for a query the best first.
function matchingModules(query) {
  const groups = [null, ...state.program.libraries].map((library) => {
    const found = state.program.modules.filter((m) => m.library === library)
      .sort((a, b) => (a.name < b.name ? -1 : 1)).map((m) => ({ m, ...fuzzyMatch(query, m.name) })).filter((x) => x.hits);
    return { library, found: found.sort((a, b) => b.score - a.score) };
  }).filter((g) => g.found.length);
  return groups.sort((a, b) => b.found[0].score - a.found[0].score);
}

function highlighted(name, hits) {
  const out = el('span', 'name');
  [...name].forEach((c, i) => out.append(hits.includes(i) ? el('span', 'hl', c) : c));
  return out;
}

const moduleRows = () => [...$('module-list').querySelectorAll('.row')];

function renderModules() {
  const box = clear($('module-list'));
  const query = $('module-filter').value;
  const groups = matchingModules(query);
  for (const { library, found } of groups) {
    box.appendChild(el('h2', '', library ?? 'program'));
    for (const { m, hits } of found) {
      const r = el('div', 'row' + (m.errors.length ? ' failed' : '') + (m === state.mod ? ' current' : ''));
      r.appendChild(highlighted(m.name, hits));
      if (m.errors.length) r.appendChild(el('span', 'num bad', `${m.errors.length} error${m.errors.length === 1 ? '' : 's'}`));
      r.title = m.path;
      r.setAttribute('role', 'option');
      r.addEventListener('click', () => { showModules(false); select(m, null); });
      box.appendChild(r);
    }
  }
  if (!groups.length) box.appendChild(el('div', 'none', 'no matching module'));
  const rows = moduleRows();
  markModule((!query.trim() && rows.find((r) => r.classList.contains('current'))) || rows[0]);
}

function markModule(r) {
  for (const x of moduleRows()) x.classList.toggle('sel', x === r);
  r?.scrollIntoView({ block: 'nearest' });
}

// Arrows wrap around, pages stop at the ends.
function moveModule(by, page) {
  const rows = moduleRows();
  if (!rows.length) return;
  const at = rows.findIndex((r) => r.classList.contains('sel'));
  const per = Math.max(1, Math.floor($('module-list').clientHeight / rows[0].offsetHeight) - 1);
  markModule(rows[page ? Math.max(0, Math.min(rows.length - 1, at + by * per))
    : (at + by + rows.length) % rows.length]);
}

function showModules(on) {
  $('modules').hidden = !on;
  $('crumb').classList.toggle('on', on);
  if (!on) return;
  const r = $('crumb').getBoundingClientRect();
  $('modules').style.left = r.left + 4 + 'px';
  $('modules').style.top = r.bottom + 2 + 'px';
  $('module-filter').value = '';
  renderModules();
  $('module-filter').focus();
}

const MODULE_KEYS = {
  ArrowUp: () => moveModule(-1), ArrowDown: () => moveModule(1),
  PageUp: () => moveModule(-1, true), PageDown: () => moveModule(1, true),
  Enter: () => $('module-list').querySelector('.sel')?.click(),
};

function initModules() {
  $('crumb').addEventListener('click', () => showModules($('modules').hidden));
  $('module-filter').addEventListener('input', renderModules);
  $('module-filter').addEventListener('keydown', (e) => {
    if (!MODULE_KEYS[e.key]) return;
    e.preventDefault();
    MODULE_KEYS[e.key]();
  });
  addEventListener('mousedown', (e) => {
    if (!e.target.closest('#modules, #crumb')) showModules(false);
  });
  addEventListener('keydown', (e) => {
    if (e.key === 'Escape') showModules(false);
    // The browser's own, which opens a file, is of no use here.
    if (e.key.toLowerCase() === 'o' && e.ctrlKey && !e.shiftKey && !e.altKey && !e.metaKey) {
      e.preventDefault();
      showModules($('modules').hidden);
    }
  });
}

/* --------------------------------------------------------------- source */

function renderSource() {
  const box = clear($('source'));
  const { mod, fn } = state;
  $('source-path').textContent = mod.path;
  for (const e of mod.errors) {
    // Also a line that the file does not have.
    if (e.line === null || e.line > mod.source.length) box.appendChild(errorNode(e));
  }
  const ranges = fn ? fn.ranges : [[1, mod.source.length]];
  if (!ranges.length) box.appendChild(el('div', 'note', 'It has no lines in the source.'));
  ranges.forEach(([first, last], i) => {
    if (i && first > ranges[i - 1][1] + 1) box.appendChild(el('div', 'gap', '...'));
    for (let line = first; line <= last; line++) {
      const errors = mod.errors.filter((e) => e.line === line);
      box.appendChild(lineNode(mod, line, errors.length > 0));
      for (const e of errors) box.appendChild(errorNode(e));
    }
  });
  box.scrollTop = 0;
}

function errorNode(e) { return el('div', 'diag', 'error: ' + e.message); }

function lineNode(mod, line, failed) {
  const r = el('div', 'ln' + (failed ? ' failed' : ''));
  r.appendChild(el('span', 'no', line));
  const tx = el('span', 'tx');
  const text = mod.source[line - 1];
  let pos = 0;
  for (const t of mod.tokens[line - 1]) {
    if (t.s > pos) tx.append(text.slice(pos, t.s));
    tx.appendChild(el('span', t.c, text.slice(t.s, t.e)));
    pos = t.e;
  }
  // An empty line keeps its height; any other is copied as it is written.
  tx.append(text ? text.slice(pos) : ' ');
  r.appendChild(tx);
  return r;
}

/* ----------------------------------------------------------------- THIR */

function renderThir() {
  const box = clear($('thir'));
  const { mod, fn } = state;
  $('thir-hint').textContent = fn ? '' : 'functions only: globals and classes are not shown yet';
  box.scrollTop = 0;
  if (fn) {
    box.appendChild(fn.thir === null ? el('div', 'note', `No THIR: ${fn.why}.`) : thirText(fn.thir));
    return;
  }
  if (mod.thir !== null) box.appendChild(thirText(mod.thir));
  const without = mod.functions.filter((f) => f.thir === null);
  if (without.length) {
    const what = mod.thir === null ? 'No THIR' : without.length === 1 ? '1 function has no THIR'
      : `${without.length} functions have no THIR`;
    box.appendChild(el('div', 'note', `${what}: ${without[0].why}.`));
  } else if (mod.thir === null) box.appendChild(el('div', 'note', 'This module has no functions.'));
}

const THIR_TOKEN = /^(  lines .*)$|(#\d+)|\b(fn|locals|if|else|while|foreach|return|call|read|break|continue|native)\b|(\b\d+\b)/gm;

function thirText(text) {
  const pre = el('pre', 'text code');
  let last = 0;
  for (const m of text.matchAll(THIR_TOKEN)) {
    pre.append(text.slice(last, m.index));
    pre.appendChild(el('span', m[1] || m[2] ? 't-com' : m[3] ? 't-kw' : 't-num', m[0]));
    last = m.index + m[0].length;
  }
  pre.append(text.slice(last));
  return pre;
}

/* ------------------------------------------------------------ selection */

function select(mod, fn) {
  if (state.mod !== mod) $('item-list').scrollTop = 0;
  state.mod = mod;
  state.fn = fn;
  mod.tokens ??= tokenizePython(mod.source);
  history.replaceState(null, '', '#' + encodeURIComponent(mod.name) + (fn ? '/' + mod.functions.indexOf(fn) : ''));
  $('crumb-text').textContent = mod.name;
  $('selected').textContent = fn ? fn.label : '';
  renderItems();
  renderSource();
  renderThir();
}

function selectFromHash() {
  const [name, index] = location.hash.slice(1).split('/');
  const { modules, entry } = state.program;
  const mod = modules.find((m) => encodeURIComponent(m.name) === name);
  if (mod) select(mod, mod.functions[index] ?? null);
  else select(modules.find((m) => m.name === entry), null);
}

function showStatus(text, failed) {
  $('status').textContent = text;
  $('status').className = 'chip ' + (failed ? 'error' : 'ok');
}
function showError(err) { showStatus('page error: ' + (err && err.message ? err.message : err), true); }

/* --------------------------------------------------------------- layout */

function initSashes() {
  const drag = (sash, apply) => sash.addEventListener('mousedown', (e) => {
    e.preventDefault();
    sash.classList.add('drag');
    const move = (ev) => apply(ev.clientX);
    const up = () => {
      sash.classList.remove('drag');
      removeEventListener('mousemove', move); removeEventListener('mouseup', up);
      savePrefs();
    };
    addEventListener('mousemove', move);
    addEventListener('mouseup', up);
  });
  const root = document.documentElement.style;
  drag($('sash'), (x) => {
    prefs.sideW = Math.max(180, x - $('sidebar').getBoundingClientRect().left);
    root.setProperty('--side-w', prefs.sideW + 'px');
  });
  drag($('sash2'), (x) => {
    const r = $('panes').getBoundingClientRect();
    prefs.srcW = Math.min(90, Math.max(10, (x - r.left) / r.width * 100));
    root.setProperty('--src-w', prefs.srcW + '%');
  });
  if (prefs.sideW) root.setProperty('--side-w', prefs.sideW + 'px');
  if (prefs.srcW) root.setProperty('--src-w', prefs.srcW + '%');
}

function applyFonts() {
  const ui = Math.min(FONT_MAX, Math.max(FONT_MIN, prefs.ui || 13));
  const code = Math.min(FONT_MAX, Math.max(FONT_MIN, prefs.code || 13));
  document.documentElement.style.setProperty('--ui-px', ui + 'px');
  document.documentElement.style.setProperty('--code-px', code + 'px');
  $('size-ui').textContent = ui + 'px';
  $('size-code').textContent = code + 'px';
}

function initSettings() {
  applyFonts();
  $('settings-btn').addEventListener('click', (ev) => {
    ev.stopPropagation();
    $('settings').hidden = !$('settings').hidden;
    $('settings-btn').classList.toggle('on', !$('settings').hidden);
  });
  document.addEventListener('click', (ev) => {
    if (!$('settings').hidden && !ev.target.closest('#settings')) {
      $('settings').hidden = true;
      $('settings-btn').classList.remove('on');
    }
  });
  for (const b of document.querySelectorAll('#settings [data-font]')) {
    b.addEventListener('click', () => {
      const k = b.dataset.font;
      prefs[k] = Math.min(FONT_MAX, Math.max(FONT_MIN, (prefs[k] || 13) + +b.dataset.d));
      savePrefs();
      applyFonts();
    });
  }
}

/* ----------------------------------------------------------------- start */

async function start() {
  initSashes();
  initSettings();
  const r = await fetch('/api/program' + location.search, { cache: 'no-store' });
  if (!r.ok) throw new Error((await r.json()).error);
  const program = state.program = await r.json();
  for (const m of program.modules) m.errors = program.errors.filter((e) => e.module === m.name);
  document.title = 'tpy-inspect - ' + program.entry;
  const n = program.errors.length;
  showStatus(n ? `${n} error${n === 1 ? '' : 's'}` : 'OK', n > 0);
  selectFromHash();
  initModules();
  addEventListener('hashchange', selectFromHash);
}

addEventListener('error', (e) => showError(e.error || e.message));
addEventListener('unhandledrejection', (e) => showError(e.reason));
start().catch(showError);
