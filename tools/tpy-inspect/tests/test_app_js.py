"""The page's script, app.js, run by node."""

from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any

import pytest

from tpy_inspect import server

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not on PATH")

_RUN = """\
const fs = require('fs'), vm = require('vm');
const [app, given, then] = JSON.parse(fs.readFileSync(0, 'utf8'));
// Stands for all of the page that the script touches.
const any = new Proxy(function () {}, {
  get: (_, key) => key === Symbol.iterator ? [][key].bind([]) : key === Symbol.toPrimitive ? () => 0 : any,
  apply: () => any });
const page = { document: any, localStorage: { getItem: () => null, setItem() {} },
               history: any, location: { hash: '', search: '' }, addEventListener() {},
               fetch: () => new Promise(() => {}), given,
               answer: (found) => console.log(JSON.stringify(found)) };
vm.createContext(page);
vm.runInContext(app + '\\n;' + then, page);
"""


def _run(then: str, given: object = None) -> Any:
    """What the script `then`, run after app.js, gives to `answer`."""
    app = (server.STATIC_DIR / "app.js").read_text()
    done = subprocess.run(["node", "-e", _RUN], input=json.dumps([app, given, then]),
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize("lines, strings", [
    (['x = "a\\"b" + c'], [['"a\\"b"']]),
    (['x = """a\\"""b""" + c'], [['"""a\\"""b"""']]),
    (['x = """a', 'b\\"""c', 'd""" + e', 'f'], [['"""a'], ['b\\"""c'], ['d"""'], []]),
    (['x = """a\\\\""" + c'], [['"""a\\\\"""']]),
    (['x = """a\\', 'b""" + c'], [['"""a\\'], ['b"""']]),
    (["x = 'a", "b = 1"], [["'a"], []]),
    (["x = 'a\\", "#b' + c", "d"], [["'a\\"], ["#b'"], []]),
    (["x = 'a\\\\", "b = 1"], [["'a\\\\"], []]),
], ids=["short", "opening line", "later line", "escaped backslash", "at the line's end",
        "never closed", "short, continued", "never closed, escaped backslash"])
def test_strings(lines: list[str], strings: list[list[str]]) -> None:
    found = _run("answer(tokenizePython(given))", lines)
    assert [[line[t["s"]:t["e"]] for t in tokens if t["c"] == "t-str"]
            for line, tokens in zip(lines, found, strict=True)] == strings


def test_the_page_sends_its_token() -> None:
    assert _run("location.search = '?token=t'; fetch = async (url) => { answer(url); throw 0; };"
                "start().catch(() => {});") == "/api/program?token=t"


def test_the_thir_of_a_module_is_shown_as_recorded() -> None:
    functions = [{"label": x, "init": False, "ranges": [], "thir": f"fn {x}", "why": None}
                 for x in ("first", "second")]
    module = {"name": "m", "source": [], "functions": functions, "thir": "fn second\nfn first"}
    assert _run("const shown = []; thirText = (text) => { shown.push(text); };"
                "state.mod = given; state.fn = null; renderThir();"
                "state.fn = given.functions[0]; renderThir(); answer(shown);",
                module) == ["fn second\nfn first", "fn first"]


def test_errors_stand_at_their_lines() -> None:
    functions = [{"label": "f", "ranges": [[1, 2]]}, {"label": "g", "ranges": [[3, 4]]}]
    module = {"name": "m", "path": "m.py", "source": ["1", "2", "3", "4"], "functions": functions,
              "errors": [{"line": line, "message": text} for line, text in
                         ((2, "in f"), (4, "in g"), (None, "nowhere"), (9, "past the end"))]}
    shown = _run("const shown = []; lineNode = (mod, line, failed) => [line, failed];"
                 "errorNode = (e) => e.message;"
                 "clear = () => ({ appendChild(x) { shown[shown.length - 1].push(x); } });"
                 "for (const fn of [null, given.functions[1]]) {"
                 "  shown.push([]); state.mod = given; state.fn = fn; renderSource(); }"
                 "answer(shown);", module)
    top = ["nowhere", "past the end"]
    assert shown == [[*top, [1, False], [2, True], "in f", [3, False], [4, True], "in g"],
                     [*top, [3, False], [4, True], "in g"]]


def test_a_line_is_shown_as_it_is_written() -> None:
    lines = ["x = 'a\\", "b'", "", "y  "]
    assert _run("el = () => ({ text: '', append(x) { this.text += x; },"
                "  appendChild(x) { this.text += x.text || ''; } });"
                "const was = el; el = (tag, cls, text) => { const n = was(); n.text = text ?? ''; return n; };"
                "const mod = { source: given, tokens: tokenizePython(given) };"
                "answer(given.map((_, i) => lineNode(mod, i + 1, false).text));",
                lines) == ["1" + lines[0], "2" + lines[1], "3 ", "4" + lines[3]]


_LIBRARIES = ["my/lib", "unused/lib", "standard library"]
_MODULES = [{"name": name, "library": library} for name, library in (
    ("tpy.sync", _LIBRARIES[2]), ("app.shop_items", None), ("os.path", _LIBRARIES[2]),
    ("tpy", _LIBRARIES[2]), ("extra", _LIBRARIES[0]), ("app.shapes", None), ("app", None))]


@pytest.mark.parametrize("query, found", [
    ("", [[None, ["app", "app.shapes", "app.shop_items"]], ["my/lib", ["extra"]],
          ["standard library", ["os.path", "tpy", "tpy.sync"]]]),
    ("tpy", [["standard library", ["tpy", "tpy.sync"]]]),
    ("sh", [[None, ["app.shapes", "app.shop_items"]], ["standard library", ["os.path"]]]),
    ("shi", [[None, ["app.shop_items"]]]),
    ("a sha", [[None, ["app.shapes"]]]),
    ("p", [["standard library", ["os.path", "tpy", "tpy.sync"]], [None, ["app", "app.shapes", "app.shop_items"]]]),
    ("PATH", [["standard library", ["os.path"]]]),
    ("zz", []),
], ids=["all", "whole name", "start of the last part", "starts of words", "two parts",
        "the better group first", "case", "none"])
def test_the_filter_of_the_modules(query: str, found: list) -> None:
    assert _run("state.program = { modules: given[0], libraries: given[2] };"
                "answer(matchingModules(given[1]).map((g) => [g.library, g.found.map((x) => x.m.name)]));",
                [_MODULES, query, _LIBRARIES]) == found


def test_the_matched_characters() -> None:
    # The start of a word, not the first place; the run, not the first word.
    assert _run("answer([['si', 'app.shop_items'], ['sync', 'tpys.sync'], ['ab', 'a_b.ab']]"
                ".map(([q, name]) => fuzzyMatch(q, name).hits));") == [[4, 9], [5, 6, 7, 8], [4, 5]]


@pytest.mark.parametrize("query, names", [
    # What each rule of the order decides, everything else being equal.
    ("ab", ["x.ab", "x.c_ab"]),
    ("a", ["x.c_a", "c_a.x"]),
    ("ac", ["a_bb_c", "a_bbbb_c"]),
], ids=["the last part starts with it", "in the last part", "closer together"])
def test_the_better_match(query: str, names: list[str]) -> None:
    first, second = _run("answer(given[1].map((name) => fuzzyMatch(given[0], name).score));",
                         [query, names])
    assert first > second


# As much of a page as the list of modules needs.
_PAGE = """
class Node {
  constructor(cls = '') {
    this.names = new Set(cls.split(' ').filter(Boolean)); this.children = []; this.on = {};
    this.style = {}; this.text = ''; this.value = ''; this.clientHeight = 40; this.offsetHeight = 10;
    this.classList = { contains: (n) => this.names.has(n), add: (n) => this.names.add(n),
      toggle: (n, on) => (on ? this.names.add(n) : this.names.delete(n)) };
  }
  set className(c) { this.names.clear(); c.split(' ').forEach((n) => n && this.names.add(n)); }
  set textContent(t) { this.children = []; this.text = t; }
  get textContent() { return this.text + this.children.map((c) => c.textContent ?? c).join(''); }
  append(...x) { this.children.push(...x); }
  appendChild(x) { this.children.push(x); return x; }
  replaceChildren() { this.children = []; }
  querySelectorAll(sel) { return this.children.filter((c) => c.names?.has(sel.slice(1))); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] ?? null; }
  addEventListener(what, run) { this.on[what] = run; }
  click() { this.on.click(); }
  getBoundingClientRect() { return { left: 0, bottom: 0 }; }
  setAttribute() {} scrollIntoView() {} focus() { focused = this; }
}
let focused = null;
const nodes = {}, onPage = {};
document = { createElement: () => new Node(), getElementById: (id) => (nodes[id] ??= new Node()) };
addEventListener = (what, run) => { onPage[what] = run; };
const selected = [];
select = (mod) => { selected.push(mod.name); state.mod = mod; };
state.program = { modules: given.map((name) => ({ name, library: null, errors: [] })), libraries: [] };
state.mod = state.program.modules[2];
$('modules').hidden = true;
initModules();
const key = (k, more) => {
  const e = { key: k, preventDefault() { this.stopped = true; }, target: { closest: () => null }, ...more };
  if (focused && !$('modules').hidden) $('module-filter').on.keydown(e);
  onPage.keydown(e);
  return !!e.stopped;
};
const marked = () => moduleRows().filter((r) => r.classList.contains('sel')).map((r) => r.textContent).join();
const type = (text) => { $('module-filter').value = text; $('module-filter').on.input(); };
const shown = () => !$('modules').hidden;
"""
_NAMES = ["a", "b", "c", "d", "e", "f"]


def test_the_keys_of_the_module_list() -> None:
    assert _run(_PAGE + """
const at = [];
at.push(key('o'), shown(), key('o', { ctrlKey: true }), shown(), focused === $('module-filter'), marked());
for (const k of ['ArrowDown', 'ArrowUp', 'ArrowUp', 'PageDown', 'PageDown', 'ArrowDown', 'ArrowUp', 'PageUp', 'PageUp'])
  { key(k); at.push(marked()); }
key('Enter'); at.push(shown(), selected.join());
key('o', { ctrlKey: true }); key('Escape'); at.push(shown());
key('o', { ctrlKey: true }); key('o', { ctrlKey: true }); at.push(shown());
answer(at);""", _NAMES) == [
        False, False, True, True, True, "c",
        "d", "c", "b", "e", "f", "a", "f", "c", "a",
        False, "a", False, False]


def test_the_mouse_and_the_filter_of_the_module_list() -> None:
    assert _run(_PAGE + """
const at = [];
$('crumb').click(); at.push(shown());
onPage.mousedown({ target: { closest: () => $('modules') } }); at.push(shown());
onPage.mousedown({ target: { closest: () => null } }); at.push(shown());
$('crumb').click(); type('e');
at.push(marked(), moduleRows()[0].children[0].children.filter((c) => c.names?.has('hl')).length);
moduleRows()[0].click(); at.push(shown(), selected.join());
$('crumb').click(); at.push($('module-filter').value, marked());
type('zz'); key('Enter'); key('ArrowDown'); at.push(marked(), $('module-list').textContent);
answer(at);""", _NAMES) == [
        True, True, False, "e", 1, False, "e", "", "e", "", "no matching module"]
