"""What `Compiler.describe_program` says of a program, and the recording made of it."""

from __future__ import annotations

import os
import stat
from dataclasses import replace
from pathlib import Path

import pytest

from tpyc import backend, get_lib_dir, inspect_record
from tpyc.compiler import Compiler
from tpyc.frontend_plugin import FrontendRegistry, resolve_plugin_class
from tpy_thir import FuncId, Problem

_ROOT = Path(__file__).parents[1]
_SMALL_LIBRARY = _ROOT / "tests" / "new_thir" / "lib"

_PART = """\
from tpy import int32
def used(n: int32) -> int32:
    return n + 1
def unused(n: int32) -> int32:
    return n
"""
_PROG = """\
from tpy import int32
from part import used
import testlib
x = used(1)
# Still the same piece.
y = x

def __init__(n: int32) -> int32:
    return n

z = __init__(y)
"""


def _recorded(tmp_path: Path, source: str, library: Path = _SMALL_LIBRARY) -> dict:
    (tmp_path / "prog.py").write_text(source)
    compiler = Compiler(tmp_path / "prog.py", lib_dirs=[library])
    modules = compiler.compile()
    return inspect_record.recording(compiler, modules, compiler.describe_program(modules))


def _functions(recorded: dict, module: str = "prog") -> list[dict]:
    return next(m for m in recorded["modules"] if m["name"] == module)["functions"]


def _places(recorded: dict) -> list[tuple[str, list]]:
    return [(f["label"], f["ranges"]) for f in _functions(recorded)]


def test_two_modules(tmp_path) -> None:
    (tmp_path / "part.py").write_text(_PART)
    recorded = _recorded(tmp_path, _PROG)
    assert (recorded["schema"], recorded["entry"], recorded["errors"]) == (2, "prog", [])
    assert {m["name"] for m in recorded["modules"] if m["library"] is None} == {"part", "prog"}

    used, unused = _functions(recorded, "part")
    assert used["thir"].startswith("fn used(n: i32) -> i32\n") and used["why"] is None
    assert unused["thir"].startswith("fn unused(n: i32) -> i32\n") and unused["why"] is None
    # Of the library only what is used has any.
    assert {(f["thir"], f["why"]) for f in _functions(recorded, "testlib")
            } == {(None, "not used by this program")}

    # A function that is called like the code of a module is not that code.
    init, function = _functions(recorded)
    assert (function["label"], function["init"], function["ranges"]) == ("__init__", False, [[8, 9]])
    assert "return" in function["thir"] and "@x" not in function["thir"]
    assert (init["label"], init["init"], init["ranges"]) == ("(init)", True, [[4, 6], [11, 11]])
    assert "@x" in init["thir"]


def test_a_module_that_only_declares_has_no_code(tmp_path) -> None:
    (tmp_path / "part.py").write_text(_PART)
    assert _places(_recorded(tmp_path, '"""Text."""\nfrom part import used\n'
                             "def f() -> None:\n    pass\n")) == [("f", [[3, 4]])]
    assert _places(_recorded(tmp_path, "from tpy import int32\ny: int32\n")) == []


def test_a_function_stands_in_its_file(tmp_path) -> None:
    """The methods of `int32` are known as those of `tpy`, which only imports it."""
    (tmp_path / "prog.py").write_text("from testlib import *\nprint(1)\n")
    compiler = Compiler(tmp_path / "prog.py", lib_dirs=[_SMALL_LIBRARY])
    functions = compiler.describe_program(compiler.compile()).functions
    assert {f.module for f in functions if f.label == "int32.__add__"} == {"tpy._core._types"}
    assert [(f.module, f.label) for f in functions
            if f.thir is not None and not f.module_code] == [("testlib", "print")]


_FORMS = """\
from typing import overload, Protocol
from dataclasses import dataclass
from enum import Enum
from tpy import int32, auto_readonly

@overload
def f(x: int32) -> int32: ...
@overload
def f(x: str) -> str: ...
def f(x: int32 | str) -> int32 | str:
    return x

class P(Protocol):
    def run(self) -> int32: ...

@dataclass
class A:
    x: int32
    @auto_readonly
    def me(self) -> "auto_readonly[A]":
        return self
    class N:
        def q(self) -> int32:
            return 1

class E(Enum):
    X = 1
    def lab(self) -> int32:
        return 1

def total(xs: list[int32]) -> int32:
    return sum(v for v in xs)
"""


def test_the_functions_of_a_refused_program(tmp_path) -> None:
    recorded = _recorded(tmp_path, _FORMS, get_lib_dir() / "tpy")
    places = _places(recorded)
    assert [p for p in places if p[1]] == [
        ("f", [[6, 7], [10, 11]]), ("f", [[8, 9], [10, 11]]), ("P.run", [[14, 14]]),
        ("A.me", [[19, 21]]), ("A.N.q", [[23, 24]]), ("E.lab", [[28, 29]]),
        ("total", [[31, 32]])]
    # What a macro adds stands with its class.
    labels = [label for label, _ in places]
    assert {label for label, ranges in places if not ranges} >= {"A.__init__", "A.__repr__"}
    assert labels.index("A.N.q") < labels.index("A.__init__") < labels.index("E.lab")
    assert not [label for label in labels if "genexpr" in label]
    assert all((f["thir"], f["why"]) == (None, "the program was refused")
               for f in _functions(recorded))
    assert {"module": "prog", "line": 13,
            "message": "compiling a protocol is not supported yet"} in recorded["errors"]
    assert len(recorded["errors"]) > 3


def test_an_error_after_lowering_leaves_the_thir(tmp_path) -> None:
    recorded = _recorded(tmp_path, '__tpy__ = {"includes": ["a.h"]}\nx = 1\n')
    assert recorded["errors"] == [
        {"module": "prog", "line": 1,
         "message": "compiling a C++ header to include is not supported yet"}]
    [init] = _functions(recorded)
    assert "@x" in init["thir"]


@pytest.mark.parametrize("line", [2, None])
def test_an_internal_error_is_one_of_the_program(line, tmp_path, monkeypatch) -> None:
    (tmp_path / "part.py").write_text(_PART)
    problem = Problem("declared", "made up", FuncId("part", None, "used"), 1, line)
    monkeypatch.setattr(backend, "check", lambda program: (problem,))
    recorded = _recorded(tmp_path, _PROG)
    assert recorded["errors"] == [
        {"module": "part", "line": line, "message": "internal: made up (declared)"}]
    assert {f["why"] for f in _functions(recorded)} == {"the program was refused"}


def _recorded_by(plugin: Path, entry: Path) -> dict:
    registry = FrontendRegistry()
    registry.register(resolve_plugin_class(str(plugin))({}))
    compiler = Compiler(entry, lib_dirs=[
        *(Path(d) for d in registry.plugins[0].library_paths()), get_lib_dir() / "tpy"],
        frontend_registry=registry)
    modules = compiler.compile()
    return inspect_record.recording(compiler, modules, compiler.describe_program(modules))


def test_a_program_of_a_frontend_plugin(tmp_path) -> None:
    """Its source is not Python, and its nodes are all that says where things are."""
    (tmp_path / "prog.pas").write_text("""\
program Prog;
var x: integer;
function twice(n: integer): integer;
begin
  twice := 2 * n;
end;
begin
  x := twice(1);
end.
""")
    recorded = _recorded_by(_ROOT / "frontends" / "pascal" / "pascal_frontend.py",
                            tmp_path / "prog.pas")
    assert recorded["errors"] == []
    [init, twice] = _functions(recorded)
    assert (twice["label"], twice["ranges"][0][0]) == ("twice", 3) and twice["thir"]
    assert (init["label"], init["ranges"]) == ("(init)", [[8, 8]]) and init["thir"]


def test_statements_that_a_plugin_puts_in_another_order(tmp_path) -> None:
    (tmp_path / "prog.pas").write_text("""\
program Prog;
type
  Thing = record
    x: integer;
  end;
var
  r: Thing;
const
  K = 1;
begin
  r.x := K;
end.
""")
    recorded = _recorded_by(_ROOT / "frontends" / "pascal" / "pascal_frontend.py",
                            tmp_path / "prog.pas")
    init = _functions(recorded)[0]
    assert (init["label"], init["ranges"]) == ("(init)", [[7, 7], [9, 9], [11, 11]])


def test_a_plugin_that_hands_on_no_source() -> None:
    case = _ROOT / "tests" / "cases" / "name_shadowing" / "frontend_ir_local_type_names"
    entry = case / "src" / "main.lrn"
    recorded = _recorded_by(case / "lrn_plugin.py", entry)
    assert {"first", "builtin_list", "read_int32", "Range.__init__"} <= {
        f["label"] for f in _functions(recorded, "shapes")}
    main = next(m for m in recorded["modules"] if m["name"] == "main")
    assert main["source"] == entry.read_text().splitlines() != []


_PLUGIN = """\
from tpyc.frontend_ir.decorators import DecoratorEntry, DecoratorRoute
from tpyc.frontend_ir.nodes import (Decorator, FromImport, FrontendModule, Function, ImportName,
                                    Loc, Record, Return)
from tpyc.frontend_plugin import FrontendOutput, FrontendPlugin

class PLUGIN(FrontendPlugin):
    name = "dsl"
    extensions = (".dsl",)
    decorator_manifest = (DecoratorEntry("mac.add", DecoratorRoute.MACRO, ("record",)),)

    def parse(self, ctx, module_name, file_path):
        loc = Loc(file_path, 2, 1, 3, 5, "dsl")
        return FrontendOutput(FrontendModule(
            qname=module_name, source_language="dsl",
            functions=(Function(name="twice", loc=loc, body=(Return(loc=loc),)),),
            records=(Record(name="R", decorators=(Decorator(name="mac.add"),), loc=loc),),
            imports=(FromImport(module="mac", names=(ImportName("add", "add"),)),)))
"""
_ADDS = """\
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import class_macro
@class_macro
def add(cls):
    cls.add_method_from_source("def made(self) -> None: pass")
"""


def test_a_plugin_module_is_not_python_whatever_its_text(tmp_path) -> None:
    (tmp_path / "plugin.py").write_text(_PLUGIN)
    (tmp_path / "mac.py").write_text(_ADDS)
    # Python as well, but for the form feed that ends no line.
    (tmp_path / "prog.dsl").write_text("# one\ftwo\ntwice\ntwice\n")
    recorded = _recorded_by(tmp_path / "plugin.py", tmp_path / "prog.dsl")
    assert _places(recorded) == [("twice", [[2, 3]]), ("R.made", [])]
    assert next(m["source"] for m in recorded["modules"] if m["name"] == "prog") == [
        "# one\ftwo", "twice", "twice"]


def test_an_empty_python_module_shows_no_file(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "<stdin>").write_text("another\n")
    compiler = Compiler.from_source("", lib_dirs=[_SMALL_LIBRARY])
    modules = compiler.compile()
    recorded = inspect_record.recording(compiler, modules, compiler.describe_program(modules))
    assert [m["source"] for m in recorded["modules"] if m["library"] is None] == [[]]


def test_the_library_of_a_module(tmp_path, monkeypatch) -> None:
    work, far = tmp_path / "work", tmp_path / "far"
    for path, text in ((far / "one.py", ""), (far / "deep" / "two.py", ""),
                       (work / "near" / "pkg" / "__init__.py", ""),
                       (work / "near" / "pkg" / "three.py", ""),
                       (work / "app" / "own.py", ""), (work / "app" / "vendor" / "four.py", ""),
                       (work / "app" / "prog.py", "import own, four, one, two, pkg.three, math\n")):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    monkeypatch.chdir(work)
    compiler = Compiler(Path("app/prog.py"), lib_dirs=[
        work / "near", work / "app" / "vendor", far / "deep", far, far, get_lib_dir() / "tpy"])
    modules = compiler.compile()
    recorded = inspect_record.recording(compiler, modules, compiler.describe_program(modules))
    assert recorded["libraries"] == ["near", "app/vendor", str(far / "deep"), str(far), "standard library"]
    found = {m["name"]: m["library"] for m in recorded["modules"]}
    assert found == {"prog": None, "own": None, "four": "app/vendor", "pkg": "near", "pkg.three": "near",
                     "two": str(far / "deep"), "one": str(far)} | {
        name: "standard library" for name in found.keys() & set(
            m.name for m in modules if m.path.is_relative_to(get_lib_dir()))}
    assert found["math"] == found["tpy._builtins"] == "standard library"


def test_the_library_of_a_module_that_a_plugin_names(tmp_path, monkeypatch) -> None:
    """Its name says nothing about the directory it is in."""
    (tmp_path / "lib").mkdir()
    (tmp_path / "prog.py").touch()
    compiler = Compiler(tmp_path / "prog.py", lib_dirs=[tmp_path / "lib", _SMALL_LIBRARY])
    entry = next(m for m in compiler.compile() if m.is_entry_point)
    monkeypatch.setattr(compiler, "is_plugin_module", lambda m: m.path.suffix == ".fk")
    for path, name, library in (("lib/thing.fk", "plug.thing", str(tmp_path / "lib")),
                                ("thing.fk", "plug.thing", None),
                                ("lib/thing.fk", ".".join("x" * 50), str(tmp_path / "lib"))):
        m = replace(entry, name=name, path=tmp_path / path, is_entry_point=False)
        assert inspect_record._library_of(compiler, m) == library


def test_the_thir_of_a_module_is_in_program_order(tmp_path) -> None:
    (tmp_path / "a.py").write_text("from b import second\ndef third(n: bool) -> bool: return n\n")
    (tmp_path / "b.py").write_text("from a import third\ndef first(n: bool) -> bool: return n\n"
                                   "def second(n: bool) -> bool: return n\n")
    (tmp_path / "prog.py").write_text("from a import third\nfrom b import first, second\n"
                                      "def f(n: bool) -> bool: return n\n"
                                      "x = f(first(second(third(True))))\n")
    compiler = Compiler(tmp_path / "prog.py", lib_dirs=[_SMALL_LIBRARY])
    modules = compiler.compile()
    recorded = inspect_record.recording(compiler, modules, compiler.describe_program(modules))
    whole = compiler.dump_program(modules, backend.Dump.THIR)
    order = [line for line in whole.splitlines() if line.startswith("fn ")]
    for name, functions in (("b", {"first", "second"}), ("prog", {"__init__", "f"})):
        thir = next(m for m in recorded["modules"] if m["name"] == name)["thir"]
        heads = [line for line in thir.splitlines() if line.startswith("fn ")]
        assert {h[3:h.index("(")] for h in heads} == functions
        assert heads == [line for line in order if line in heads]
    assert [f["label"] for f in _functions(recorded, "b")] == ["first", "second"]
    assert [f["label"] for f in _functions(recorded)] == ["(init)", "f"]


def test_the_helper_of_a_macro_call_that_was_dropped(tmp_path) -> None:
    recorded = _recorded(tmp_path, """\
import struct
def f(data: bytes) -> None:
    dead = False
    if dead:
        print(struct.unpack("<hhh", data))
""", get_lib_dir() / "tpy")
    assert recorded["errors"] == []
    assert _places(recorded) == [("f", [[2, 5]])]


def test_a_function_that_a_macro_makes_has_no_lines(tmp_path) -> None:
    # Its name ends in that of the function whose line it was made for.
    places = _places(_recorded(tmp_path, 'import struct\ndef i162(data: bytes) -> None: '
                               'print(struct.unpack("<h", data))\n', get_lib_dir() / "tpy"))
    assert places[0] == ("i162", [[2, 2]])
    assert [(label.endswith("_i162"), ranges) for label, ranges in places[1:]] == [(True, [])]


def test_a_made_function_is_not_the_one_written_on_its_line(tmp_path) -> None:
    (tmp_path / "prog.py").write_text("def f() -> None: pass\n")
    compiler = Compiler(tmp_path / "prog.py", lib_dirs=[_SMALL_LIBRARY])
    modules = compiler.compile()
    [f] = next(m for m in modules if m.is_entry_point).ast.functions
    f.is_macro_generated = True
    recorded = inspect_record.recording(compiler, modules, backend.Description((), ()))
    assert _places(recorded) == [("f", [])]


def test_an_error_in_an_imported_module(tmp_path) -> None:
    (tmp_path / "part.py").write_text("from tpy import int32\ndef f(n: int32) -> int32:\n"
                                      "    xs = [n]\n    return n\n")
    recorded = _recorded(tmp_path, "from part import f\nx = f(1)\n", get_lib_dir() / "tpy")
    assert {(e["module"], e["line"]) for e in recorded["errors"]} == {("part", 3)}
    assert [f["why"] for f in _functions(recorded, "part")] == ["the program was refused"]


def test_a_decorator_of_several_lines(tmp_path) -> None:
    assert _places(_recorded(tmp_path, """\
from tpy import int32, pure
@(
    pure
)
def f(n: int32) -> int32: return n
""", get_lib_dir() / "tpy")) == [("f", [[2, 5]])]


def test_functions_of_one_name(tmp_path) -> None:
    assert _places(_recorded(tmp_path, """\
from tpy import int32, dispatch
class A:
    n: int32
    def __init__(self) -> None:
        self.n = 1
    @property
    def v(self) -> int32:
        return self.n
    @v.setter
    def v(self, n: int32) -> None:
        self.n = n
@dispatch
def f(x: int32) -> int32:
    return x
@dispatch
def f(x: str) -> int32:
    return 1
""", get_lib_dir() / "tpy")) == [
        ("A.__init__", [[4, 5]]), ("A.v", [[6, 8]]), ("A.v", [[9, 11]]),
        ("f", [[12, 14]]), ("f", [[15, 17]])]


def test_the_two_forms_of_an_auto_readonly_method_are_one_row(tmp_path) -> None:
    (tmp_path / "prog.py").write_text(_FORMS)
    compiler = Compiler(tmp_path / "prog.py", lib_dirs=[get_lib_dir() / "tpy"])
    modules = compiler.compile()
    [prog] = [m for m in modules if m.is_entry_point]
    pair = [f for c in prog.ast.all_records() for f in c.methods if f.name == "me"]
    assert len(pair) == 2
    functions = tuple(backend.SourceFunction("prog", f, "A.me", False, f"fn {n}")
                      for n, f in enumerate(pair))
    recorded = inspect_record.recording(compiler, modules, backend.Description(functions, ()))
    assert [(f["thir"], f["trees"]) for f in _functions(recorded) if f["label"] == "A.me"] == [
        ("fn 0\nfn 1", [0, 1])]


def test_a_program_is_lowered_once(tmp_path, monkeypatch) -> None:
    calls = []
    lower = backend._lowered
    monkeypatch.setattr(backend, "_lowered", lambda files: calls.append(1) or lower(files))
    assert _recorded(tmp_path, "x = 1\n")["errors"] == [] and calls == [1]


def test_a_function_without_a_node_keeps_its_row(tmp_path) -> None:
    (tmp_path / "prog.py").write_text("x = 1\n")
    compiler = Compiler(tmp_path / "prog.py", lib_dirs=[_SMALL_LIBRARY])
    modules = compiler.compile()
    made = backend.SourceFunction("prog", None, "made", False, "fn made")
    recorded = inspect_record.recording(compiler, modules, backend.Description((made,), ()))
    assert _functions(recorded)[-1] == {
        "label": "made", "init": False, "ranges": [], "thir": "fn made", "trees": [0], "why": None}


def test_others_may_read_a_recording(tmp_path) -> None:
    before = os.umask(0o022)
    try:
        path = inspect_record.write(tmp_path, {})
    finally:
        os.umask(before)
    assert stat.S_IMODE(path.stat().st_mode) == 0o644


def test_a_recording_that_fails_leaves_the_last_one(tmp_path) -> None:
    path = inspect_record.write(tmp_path, {"schema": 1})
    with pytest.raises(TypeError):
        inspect_record.write(tmp_path, {"schema": object()})
    assert path.read_text() == '{"schema": 1}'
    assert list(path.parent.iterdir()) == [path]
