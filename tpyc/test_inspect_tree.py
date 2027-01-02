"""The THIR of a function as the tree that tpy-inspect shows."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import pytest
from tpy_thir import (
    Argument, Binding, BindingKind, Bool, Change, Effects, Element, Failure, Field, FixedInt, Float,
    FuncId, FunctionDecl, Literal, Local, LocalDecl, LocalKind, NativeFunction, ParamDecl, Path as Way,
    Pointee, Program, Read, Return, Str, Unit, number,
)

from tpyc import backend, inspect_record
from tpyc.compiler import Compiler
from tpyc.inspect_tree import DEEPEST, TOO_DEEP, tree_of

_LIBRARY = Path(__file__).parents[1] / "tests" / "new_thir" / "lib"
_I32 = FixedInt(32, True)
_NONE = Program((), (), (), (), (), "")


def _tree(f: FunctionDecl) -> dict:
    return json.loads(json.dumps(backend._thir_tree(f, _NONE)))


def _field(node: dict, name: str) -> list:
    [found] = [rest for n, *rest in node["fields"] if n == name]
    return found


def _function(*body, lines=None, **more) -> FunctionDecl:
    f = FunctionDecl(FuncId("m", None, "f"), (), Unit(), body, **more, may_interrupt=False)
    return number(f, lines)


def _nodes(x: object) -> list[dict]:
    if isinstance(x, list):
        return [n for e in x for n in _nodes(e)]
    return [x, *_nodes([f[1] for f in x["fields"]])] if isinstance(x, dict) else []


def test_a_node_has_its_fields_number_and_line() -> None:
    f = _tree(_function(Return(Read(Local("n"))), lines=lambda x: 7))
    assert _field(f, "body") == [[{
        "kind": "Return", "number": 1, "line": 7, "fields": [["value", {
            "kind": "Read", "number": 0, "line": 7, "fields": [["place", {
                "kind": "Local", "text": "n", "fields": [["name", "n"]]}]]}]]}]]
    assert "lines" not in {name for name, *_ in f["fields"]} and "number" not in f


def test_each_number_has_the_line_of_its_own_node() -> None:
    f = _function(Return(Read(Local("n"))), Return(Read(Local("m"))),
                  lines=lambda x: {"Return": 3, "Read": 4}[type(x).__name__])
    nodes = [n for n in _nodes(_tree(f)) if "number" in n]
    assert [(n["kind"], n["number"], n["line"]) for n in nodes] == [
        ("Return", 1, 3), ("Read", 0, 4), ("Return", 3, 3), ("Read", 2, 4)]


def test_what_says_nothing_is_marked() -> None:
    f = _tree(_function(Return(), locals=(LocalDecl("a", _I32), LocalDecl("b", _I32, LocalKind.FLAG))))
    assert _field(f, "params") == [[], True] and _field(f, "noalloc") == [False, True]
    assert _field(f, "kind") == ["function", True]
    assert _field(_field(f, "body")[0][0], "value") == ["None", True]
    assert [_field(v, "kind") for v in _field(f, "locals")[0]] == [["named", True], ["flag"]]


@pytest.mark.parametrize("value, type, text", [
    (0, _I32, "0"), (False, Bool(), "False"), (True, Bool(), "True"), (None, Unit(), "None"), ("", Str(), '""'),
    ("a:i32", Str(), '"a:i32"'), (-0.0, Float(64), "-0.0"), (1 << 20000, _I32, hex(1 << 20000)),
], ids=["0", "False", "True", "None", "empty", "a type in it", "-0.0", "a long one"])
def test_a_constant_always_says_something(value, type, text) -> None:
    [returned] = _field(_tree(_function(Return(Literal(value, type)))), "body")[0]
    assert _field(_field(returned, "value")[0], "value") == [text]


def test_a_place_has_a_short_form_where_nothing_is_worked_out() -> None:
    f = _tree(_function(Return(Read(Field(Local("p"), "x"))),
                        Return(Read(Field(Pointee(Read(Local("p"))), "x")))))
    plain, through = (_field(_field(r, "value")[0], "place")[0] for r in _field(f, "body")[0])
    assert plain["text"] == "p.x" and _field(plain, "place")[0]["kind"] == "Local"
    assert "text" not in through and _field(through, "place")[0]["kind"] == "Pointee"


def test_a_native_function() -> None:
    native = NativeFunction(
        Effects(known=True, reads=frozenset({Way(1), Way(0, (Element(Argument(1)),))}),
                writes=frozenset({(Way(0), Change.RESIZES)}), fails=frozenset({Failure.CHECK, "check"})),
        {"cpp": Binding(BindingKind.METHOD, "push_back")})
    f = FunctionDecl(FuncId("m", None, "f"), (ParamDecl("xs", _I32), ParamDecl("i", _I32)),
                     Unit(), native, may_interrupt=False)
    [body] = _field(_tree(f), "body")
    [effects] = _field(body, "effects")
    assert _field(effects, "reads") == [["i", "xs[i]"]]
    assert _field(effects, "writes") == [[["xs", "resizes"]]]
    assert _field(effects, "fails") == [['"check"', "check"]]
    [[[output, binding]]] = _field(body, "bindings")
    assert output == "cpp" and _field(binding, "text") == ["push_back"]


@dataclass
class _Any:
    flag: bool | None
    names: frozenset[str]


@pytest.mark.parametrize("flag, shown", [(False, False), (None, "None")])
def test_fields_without_a_default(flag, shown) -> None:
    names = [f"n{k}" for k in range(10, 30)]
    assert tree_of(_Any(flag, frozenset(names)), (), {}, lambda owner, x: None, lambda x: None) == {
        "kind": "_Any", "fields": [["flag", shown, True], ["names", names]]}


@dataclass
class _Inside:
    number: int
    inner: _Inside | None = None


def test_a_number_is_that_of_the_node_only_where_the_caller_says_so() -> None:
    def made(*numbered: type) -> object:
        return tree_of(_Inside(1), numbered, {1: 7}, lambda owner, x: None, lambda x: None)
    inner = ["inner", "None", True]
    assert made() == {"kind": "_Inside", "fields": [["number", "1"], inner]}
    assert made(_Inside) == {"kind": "_Inside", "number": 1, "line": 7, "fields": [inner]}


def test_a_tree_ends_before_it_is_too_deep_to_be_written() -> None:
    item = _Inside(0)
    for k in range(5000):
        item = _Inside(k, item)
    tree = tree_of(item, (), {}, lambda owner, x: None, lambda x: None)
    json.dumps(tree)
    for _ in range(DEEPEST - 1):
        tree = _field(tree, "inner")[0]
    assert _field(tree, "inner") == [TOO_DEEP]
    # What stands beside something deep is as deep as before.
    whole, cut = (_Inside(0) for _ in range(2))
    for _ in range(DEEPEST - 2):
        whole = _Inside(0, whole)
    for _ in range(DEEPEST):
        cut = _Inside(0, cut)
    found = json.dumps(tree_of([cut, whole], (), {}, lambda owner, x: None, lambda x: None))
    assert found.count(TOO_DEEP) == 1


def test_the_tree_of_a_program_has_every_number_of_its_text(tmp_path) -> None:
    (tmp_path / "prog.py").write_text("""\
from tpy import int32
def f(n: int32) -> int32:
    for i in range(0, n, 3):
        if i * i > n and i != 4:
            return i // 2
        elif not i == 2:
            continue
    while n < 0:
        n += f(n)
    return -n
limit = f(100)
print(limit)
""")
    compiler = Compiler(tmp_path / "prog.py", lib_dirs=[_LIBRARY])
    modules = compiler.compile()
    recorded = inspect_record.recording(compiler, modules, compiler.describe_program(modules))
    [prog] = [m for m in recorded["modules"] if m["name"] == "prog"]
    assert len(prog["trees"]) == 2 and [f["trees"] for f in prog["functions"]] != [[], []]
    for f in prog["functions"]:
        [k] = f["trees"]
        nodes = _nodes(prog["trees"][k])
        numbers = [n["number"] for n in nodes if "number" in n]
        assert sorted(numbers) == sorted(map(int, re.findall(r"#(\d+)", f["thir"]))) != []
        # Every number has a line, which is one of its function.
        assert all(any(a <= n["line"] <= b for a, b in f["ranges"]) for n in nodes if "number" in n)
