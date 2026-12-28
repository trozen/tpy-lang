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
    this.classList = { contains: (n) => this.names.has(n), add: (n) => this.names.add(n), remove: (n) => this.names.delete(n),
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


def _node(kind: str, *fields: list, **more: object) -> dict:
    return {"kind": kind, "fields": list(fields), **more}


def _read(name: str, number: int) -> dict:
    return _node("Read", ["place", _node("Local", ["name", name], text=name)], number=number, line=2)


_STORE = _node(
    "Store", ["place", _node("Local", ["name", "s"], text="s")],
    ["value", _node("Op", ["op", "add"], ["args", [_read("s", 0), _node(
        "Call", ["target", _node("Fixed", ["func", "P"], ["new", True])], ["type_args", [], True],
        ["args", [_read("i", 1)]], ["type", "i32"], ["elements", [["0", "copied"], ["1", "nothing"]]],
        ["order", "None", True], number=2, line=3)]],
                    ["checks", ["overflow", "range"]], ["type", "i32"], number=3, line=2)],
    number=4, line=2)
_FUNCTION = _node("FunctionDecl", ["id", "f"], ["params", [], True], ["result", "i32"],
                  ["body", [_STORE, _node("Break", number=5, line=2)]])

_TREE = _PAGE.split("const selected")[0] + """
globalThis.getSelection = () => ({ isCollapsed: true });
Node.prototype.append = function (...x) { this.children.push(...x); };
const rowsIn = (n, depth = 0) => (n.children ?? []).flatMap((c) =>
  (c.names?.has('trow') ? [{ row: c, depth }] : c.children ? rowsIn(c, depth + c.names.has('below')) : []));
const box = thirTree([given]);
const lines = () => rowsIn(box).map(({ row, depth }) => '  '.repeat(depth) + row.textContent.trimEnd());
const at = (text) => rowsIn(box).find(({ row }) => row.textContent.includes(text)).row;
const chosen = () => rowsIn(box).map(({ row }) => row).filter((r) => r.classList.contains('sel'));
$('thir').querySelectorAll = chosen;
const linesIn = (n, depth = 0) => n.children.flatMap((c) =>
  c.names.has('below') ? linesIn(c, depth + 1) : ['  '.repeat(depth) + c.textContent.trimEnd()]);
const details = () => linesIn($('details'));
"""


def test_the_tree_of_a_function() -> None:
    assert _run(_TREE + "answer(lines());", _FUNCTION) == [
        "\u25beFunctionDecl f  result: i32",
        "  body:",
        "    \u25beStore#4line 2",
        "      place: s",
        "      \u25bevalue: Op add: i32  checks: overflow, range#3",
        "        args[0]: Read s#0",
        "        \u25beargs[1]: Call P new: i32  elements: (0, copied), (1, nothing)#2line 3",
        "          args[0]: Read i#1line 2",
        "    Break#5line 2",
    ]


def test_a_click_selects_a_node_and_lists_its_fields() -> None:
    before, whole, after, chosen, call, chosen_next, op, store, function = _run(_TREE + """
renderDetails();
const seen = [details(), lines()];
const choose = (text) => { at(text).on.click(); return chosen().map((r) => r.textContent.trimEnd()); };
const first = choose('Call'); seen.push(lines(), first, details());
seen.push(choose('Op add'), details());
for (const text of ['Store', 'FunctionDecl']) { choose(text); seen.push(details()); }
answer(seen);""", _FUNCTION)
    assert before == ["Select a node to see all its fields."]
    assert after == whole
    assert chosen == ["\u25beargs[1]: Call P new: i32  elements: (0, copied), (1, nothing)#2line 3"]
    assert call == ["Call#2line 3", "  target: Fixed P  new", "  type_args: ()", "  args[0]: Read i#1",
                    "  type: i32", "  elements: (0, copied), (1, nothing)", "  order: None"]
    assert chosen_next == ["\u25bevalue: Op add: i32  checks: overflow, range#3"]
    assert op == ["Op#3line 2", "  op: add", "  args[0]: Read s#0",
                  "  args[1]: Call P new: i32  elements: (0, copied), (1, nothing)#2",
                  "  checks: overflow, range", "  type: i32"]
    assert store == ["Store#4line 2", "  place: Local s", "  value: Op add: i32  checks: overflow, range#3"]
    assert function == ["FunctionDecl", "  id: f", "  params: ()", "  result: i32",
                        "  body[0]: Store#4", "  body[1]: Break#5"]


def test_the_fields_of_a_node_inside_are_listed_where_a_line_leaves_some_out() -> None:
    node = _node("Outer", ["short", _node("Fixed", ["func", "P"], ["new", False, True])],
                 ["deep", _node("Wrap", ["inner", _node("Fixed", ["func", "Q"], ["new", False, True])])],
                 ["count", _node("Count", ["start", _read("i", 1)])],
                 ["list", _node("Some", ["of", [_node("Item", ["text", "y"])]])],
                 ["pairs", [["cpp", _node("Binding", ["text", "x"])]]])
    assert _run(_TREE + "state.node = given; renderDetails(); answer([details(),"
                "$('details').children[1].children[1].children[1].classList.contains('nothing')]);", node) == [[
        "Outer", "  short: Fixed", "    func: P", "    new: False",
        "  deep: Wrap", "    inner: Fixed", "      func: Q", "      new: False",
        "  count: Count", "    start: Read i#1",
        "  list: Some", "    of[0]: Item y",
        "  pairs[0][0]: cpp", "  pairs[0][1]: Binding x"], True]


def test_the_rows_of_other_nodes() -> None:
    test = _node("Read", ["place", _node("Global", ["module", "m"], ["owner", "None", True], ["name", "x"],
                                         text="@x")], number=0, line=2)
    given = _node(
        "If", ["test", test], ["then", [_node("Break", number=1, line=3)]],
        ["orelse", [_node("Return", ["value", _node("Literal", ["value", "True"], ["type", "bool"], number=2,
                                                    line=5)], number=3, line=5)]],
        ["bindings", [["cpp", _node("Binding", ["text", "x"])]]], number=4, line=2)
    assert _run(_TREE + "at('test:').on.click(); answer([lines(), details()]);", given) == [[
        "\u25beIf#4line 2", "  test: Read @x#0", "  then:", "    Break#1line 3", "  orelse:",
        "    \u25beReturn#3line 5", "      value: Literal True: bool#2",
        "  bindings[0][0]: cpp", "  bindings[0][1]: Binding x"], [
        "Read#0line 2", "  place: Global @x", "    module: m", "    owner: None", "    name: x"]]


def test_the_triangle_folds_and_the_selection_stays() -> None:
    whole, folded, chosen, kept, still, text_marked = _run(_TREE + """
const seen = [lines()];
at('Op add').on.click();
at('Op add').fold.on.click({ stopPropagation() {} }); seen.push(lines(), chosen().length);
// The tree is kept as it was left.
box.replaceChildren(); box.append(...thirTree([given]).children); seen.push(lines(), chosen().length);
getSelection = () => ({ isCollapsed: false });
at('Break').on.click(); seen.push(state.node.kind);
answer(seen);""", _FUNCTION)
    assert folded == kept == [*whole[:4], whole[4].replace("\u25be", "\u25b8"), whole[8]]
    assert (chosen, still, text_marked) == (1, 1, "Op")


def test_the_fields_are_there_for_a_tree_only() -> None:
    module = {"name": "m", "source": [], "thir": "fn g", "trees": [_FUNCTION], "functions": [
        {"label": "g", "ranges": [], "thir": "fn g", "trees": [0], "why": None},
        {"label": "h", "ranges": [], "thir": None, "trees": [], "why": "no"}]}
    assert _run("const parts = {}; clear = (x) => x;"
                "document = { getElementById: (id) => (parts[id] ??= { appendChild() {} }),"
                "             querySelectorAll: () => [] };"
                "el = () => null; thirText = thirTree = renderDetails = el;"
                "const shown = []; const show = (fn) => { state.fn = fn; renderThir();"
                "  shown.push([!parts.details.hidden, !parts.sash3.hidden]); };"
                "state.mod = given; show(null); prefs.thir = 'tree'; show(null);"
                "show(given.functions[0]); show(given.functions[1]); answer(shown);",
                module) == [[False, False], [True, True], [True, True], [False, False]]


def test_a_click_on_the_form_shows_it_and_is_kept() -> None:
    assert _run(_PAGE.split("const selected")[0] + """
const buttons = ['text', 'tree'].map((form) => Object.assign(new Node(), { dataset: { form } }));
document.querySelectorAll = () => buttons;
let stored = null; localStorage.setItem = (key, value) => { stored = JSON.parse(value).thir; };
state.mod = { functions: [], thir: 'fn f', trees: [given] };
initThirForms(); renderThir();
const seen = [];
const look = () => seen.push([buttons.map((b) => b.classList.contains('on')), stored, $('thir').children[0].names.has('tree')]);
look(); buttons[1].click(); look(); buttons[0].click(); look();
answer(seen);""", _FUNCTION) == [[[True, False], None, False], [[False, True], "tree", True],
                                 [[True, False], "text", False]]


def test_folding_does_not_select_and_unfolding_shows_the_selection_again() -> None:
    assert _run(_TREE + """
const seen = [];
const fold = () => { let up = true;
  at('Op add').fold.on.click({ stopPropagation() { up = false; } }); if (up) at('Op add').on.click();
  seen.push(chosen().map((r) => r.textContent.includes('Call')), state.node.kind, details().length); };
at('Call').on.click(); fold(); fold();
answer(seen);""", _FUNCTION) == [[], "Call", 7, [True], "Call", 7]


def test_the_border_above_the_fields() -> None:
    assert _run(_PAGE.split("const selected")[0] + """
const set = {}; document.documentElement = { style: { setProperty: (name, value) => { set[name] = value; } } };
globalThis.removeEventListener = (what) => { delete onPage[what]; };
let stored = null; localStorage.setItem = (key, value) => { stored = JSON.parse(value).detailsH; };
$('thir-pane').getBoundingClientRect = () => ({ top: 100, bottom: 500, height: 400 });
initSashes();
const seen = [set['--details-h'] ?? null];
$('sash3').on.mousedown({ preventDefault() {} });
for (const y of [300, 0, 499]) { onPage.mousemove({ clientY: y }); seen.push(set['--details-h']); }
onPage.mouseup({}); seen.push(stored, 'mousemove' in onPage);
delete set['--details-h']; initSashes(); seen.push(set['--details-h']);
answer(seen);""") == [None, "50%", "80%", "10%", 10, False, "10%"]


def test_another_function_drops_the_selected_node() -> None:
    assert _run("renderItems = renderSource = renderThir = () => {}; state.node = given;"
                "select({ name: 'm', source: [], functions: [] }, null); answer(state.node);", _FUNCTION) is None


def test_the_form_of_the_thir_is_kept() -> None:
    module = {"name": "m", "source": [], "thir": "fn f\nfn g", "trees": ["F", "G"], "functions": [
        {"label": "g", "init": False, "ranges": [], "thir": "fn g", "trees": [1], "why": None}]}
    assert _run("const shown = []; thirText = (x) => { shown.push(x); }; thirTree = thirText;"
                "state.mod = given; state.fn = null; renderThir(); prefs.thir = 'tree'; renderThir();"
                "state.fn = given.functions[0]; renderThir(); answer(shown);",
                module) == ["fn f\nfn g", ["F", "G"], ["G"]]
