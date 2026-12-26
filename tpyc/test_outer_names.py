"""`OuterNames`: the order of its layers, what each binding form puts in
them, and the parser's reads through it."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from . import get_lib_dir
from .compiler import CompileError, Compiler
from .diagnostics import SemanticError
from .import_order import ImportOrder
from .outer_names import (
    Layer, OuterNames, OwnKind, Target, TargetState, UnionRead, spread_star_names,
)
from .parse.imports import _IMPLICIT_MODULES, get_implicit_module_exports
from .parse.nodes import ImportRecord, ParseError, SourceLocation
from .parse.parser import Parser
from .run_bindings import written_bindings

_STDLIB_DIRS = [get_lib_dir() / "tpy"]
_PARSE = Path(__file__).parent / "parse"


def _star(source: str, *names: str) -> ImportRecord:
    return ImportRecord(SourceLocation(1, 0), from_module=source, star=True,
                        star_names={n: Target(source, n) for n in names})


def _compiler(tmp_path: Path, **files: str) -> Compiler:
    for name, text in files.items():
        (tmp_path / f"{name}.py").write_text(text)
    return Compiler(tmp_path / "main.py", lib_dirs=list(_STDLIB_DIRS))


def _compiled(tmp_path: Path, **files: str) -> Compiler:
    compiler = _compiler(tmp_path, **files)
    compiler.compile()
    return compiler


def _chain(**own: OwnKind) -> OuterNames:
    chain = OuterNames(lambda: {"n": Target("builtins", "n")})
    chain.scanned = dict(own)
    return chain


def test_layers_answer_in_order() -> None:
    chain = _chain()
    assert chain.lookup("absent") is None
    assert chain.lookup("n").layer is Layer.BUILTIN
    chain.stars = [_star("q", "n")]
    assert chain.lookup("n").pair == ("q", "n")
    chain.imports["n"] = Target("m", "x")
    assert (chain.lookup("n").layer, chain.lookup("n").pair) == (Layer.IMPORT, ("m", "x"))
    chain.scanned["n"] = OwnKind.CLASS
    assert (chain.lookup("n").layer, chain.lookup("n").kind) == (Layer.OWN, OwnKind.CLASS)


def test_a_later_star_wins_unless_it_brings_the_same_object() -> None:
    chain = _chain()
    first, same, other = _star("q", "n"), _star("r", "n"), _star("r", "n")
    same.star_names["n"] = Target("q", "n")
    chain.stars = [first, same]
    assert chain.lookup("n").star is first
    chain.stars = [first, other]
    assert chain.lookup("n").star is other


def test_muted_lists_the_stars_another_binding_hides() -> None:
    chain = _chain()
    first, second = _star("q", "n"), _star("r", "n")
    chain.stars = [first, second]
    assert chain.muted("n") == [first]
    chain.scanned["n"] = OwnKind.FUNCTION
    assert chain.muted("n") == [first, second]
    assert chain.muted("absent") == []


def test_a_bare_annotation_hides_nothing() -> None:
    chain = _chain(n=OwnKind.DECLARED, only=OwnKind.DECLARED)
    assert chain.lookup("n").layer is Layer.BUILTIN
    assert chain.lookup("only").kind is OwnKind.DECLARED
    # In a native module the C++ side provides the variable.
    chain.native = True
    assert chain.lookup("n").kind is OwnKind.VARIABLE


def test_star_names_spread_through_a_ring() -> None:
    a, b = _star("b"), _star("a")
    own = {"a": ["x"], "b": ["y"], "c": []}
    c = _star("a")
    spread_star_names([("a", a), ("b", b), ("c", c)], own.__getitem__,
                      lambda module, name: name != "x" or module == "a")
    assert a.star_names == {"y": Target("b", "y")}
    assert b.star_names["x"] == Target("a", "x")
    assert set(c.star_names) == {"x", "y"}


# One line per way a statement binds, or only seems to bind, a module name.
_SCANNED = """\
from tpy import int32
import m as imported
class C: pass
def f() -> None: pass
type A = int32
v = 1
v2: int32 = 1
declared: int32
declared_then_bound: int32
declared_then_bound = 2
for loop in [1]:
    in_loop = 1
if v:
    branch = 1
elif v2:
    def block_def() -> None: pass
lengths = [target for target in [1]]
x, y = 1, 2
aug = 1
aug += 1
try:
    in_try = 1
except ValueError as caught:
    in_except = 1
deleted = 1
del deleted
if v:
    maybe = 1
    del maybe
"""


def _counted_sources(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                     size: int, name: str) -> int:
    """How many times a compile of `size` modules, each with a star of every
    other one, asks a module what gives its attribute `name`."""
    asked: list[str] = []
    plain = OuterNames.attribute_sources
    with monkeypatch.context() as patch:
        patch.setattr(OuterNames, "attribute_sources",
                      lambda chain, attr: asked.append(attr) or plain(chain, attr))
        root = tmp_path / str(size)
        root.mkdir()
        stars = {i: "".join(f"from m{j} import *\n" for j in range(size) if j != i)
                 for i in range(size)}
        _compiled(root, **{f"m{i}": f"{text}def f{i}() -> int:\n    return {i}\n"
                           for i, text in stars.items()},
                  main="import m0\n")
    return asked.count(name)


def test_a_dense_star_cycle_asks_each_module_a_bounded_number_of_times(tmp_path: Path,
                                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    small, large = (_counted_sources(tmp_path, monkeypatch, n, "f0") for n in (6, 12))
    assert 0 < large <= 3 * small


@pytest.mark.parametrize("backwards", [False, True])
def test_a_ring_answers_whichever_member_is_entered_first(tmp_path: Path, backwards: bool) -> None:
    src = Path(__file__).parents[1] / "tests/cases/name_binding/outer_chain_ring/src"
    files = {p.stem: p.read_text() for p in src.glob("*.py")}
    lines = files["main"].splitlines(keepends=True)
    imports = [line for line in lines if line.startswith("import ")]
    body = [line for line in lines if line not in imports]
    files["main"] = "".join([*(reversed(imports) if backwards else imports), *body])
    compiler = _compiled(tmp_path, **files)
    for module in ("astar", "aread", "zstar", "zread", "yname", "bname"):
        definer = compiler.definer_of(module, "TimeoutError")
        assert definer.pair == ("defs", "TimeoutError"), module


@pytest.mark.parametrize("first, second", [("a", "b"), ("b", "a")])
@pytest.mark.parametrize("entered", ["a", "b"])
def test_each_member_of_a_ring_searches_from_itself(tmp_path: Path, first: str, second: str,
                                                    entered: str) -> None:
    """What the star of a ring member brings is what a search from that member
    meets, whatever the two are called and whichever is loaded first. The program
    itself is refused: a second star rebinds `C`."""
    compiler = _compiler(
        tmp_path, p="class C: pass\n", q="class C: pass\n",
        main=f"import {entered}\n", **{
            first: f"from p import *\nfrom {second} import *\n",
            second: f"from q import *\nfrom {first} import *\n"})
    with pytest.raises(CompileError, match="rebinds 'C'"):
        compiler.compile()
    brings = {m: compiler.modules[m].ast.resolver.chain.stars[1].star_names["C"].pair
              for m in (first, second)}
    assert brings == {first: ("p", "C"), second: ("q", "C")}


def test_the_scan_agrees_with_the_written_bindings() -> None:
    """The parser reads the scan until its statements are parsed. The two may
    differ only where a read is asked again (`ParseView.ask`): a name bound
    inside a block, by a loop or an unpacking, and one deleted."""
    module = Parser().parse(_SCANNED, module_name="main")
    chain, written = module.resolver.chain, written_bindings(module)
    names = set(chain.scanned) | written.held_names()
    assert {"C", "f", "A", "v", "declared", "loop", "in_loop", "branch",
            "block_def", "y", "aug", "in_try", "in_except"} <= names
    assert "target" not in names and "imported" not in names
    differ = {n: (chain.scanned.get(n), written.held_kind(n)) for n in names
              if chain.scanned.get(n) is not written.held_kind(n)}
    assert differ == {
        **{n: (None, OwnKind.VARIABLE) for n in
           ("loop", "in_loop", "branch", "in_try", "in_except", "x", "y")},
        "block_def": (None, OwnKind.FUNCTION),
        "deleted": (OwnKind.VARIABLE, None)}


def test_a_name_of_the_class_body_is_no_form_read() -> None:
    """The class's own `tuple` is no question to the module's stars; a class
    nested in it does not see that one."""
    chain = Parser().parse("""\
class Outer:
    class tuple[T]: pass
    def f(self, t: tuple[int]) -> None: pass
    class Inner:
        t: tuple[int]
        def f(self, t: tuple[int]) -> None: pass
def g(t: tuple[int]) -> None: pass
""", module_name="main").resolver.chain
    assert [r.loc.line for r in chain.parse_reads if r.name == "tuple" and r.forms] == [5, 6, 7]


@pytest.mark.parametrize("arms, logged", [
    ("int8 | None", (("int8",), True)), ("int8 | C", (("int8", "C"), True)),
    ("int8 | int16", (("int8", "int16"), True)), ("a | b", (("a", "b"), False))])
def test_a_union_statement_asks_one_question(arms: str,
                                             logged: tuple[tuple[str, ...], bool]) -> None:
    """Of all its named arms: any of them may turn out to be a value."""
    module = Parser().parse(f"from tpy import *\nclass C: pass\nX = {arms}\n", module_name="main")
    reads = [(tuple(arm.name for arm in r.arms), r.is_alias)
             for r in module.resolver.chain.parse_reads if isinstance(r, UnionRead)]
    assert reads == [logged]


def _chain_reads(*methods: str) -> set[str]:
    """`file:function: forms` of every call of one of `methods` in the
    parser package."""
    found: set[str] = set()
    for path in sorted(_PARSE.glob("*.py")):
        if path.name.startswith("test_"):
            continue
        for func in ast.walk(ast.parse(path.read_text())):
            if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for call in ast.walk(func):
                if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                        and ast.unparse(call.func) in methods):
                    forms = ", ".join(ast.unparse(a) for a in call.args[1:]
                                      if "loc" not in ast.unparse(a))
                    found.add(f"{path.name}:{func.name}: {forms}".rstrip(": "))
    return found


def test_the_parsers_form_reads() -> None:
    """The reads that choose a node's form. They go through `ParseView.ask`,
    which asks again once the user's stars are known: a form chosen from a
    plain `OuterNames.pair` would keep the builtin's meaning silently, so a
    new one is checked for that before it is listed here."""
    assert _chain_reads("self._view.ask", "self._view.ask_union", "self._view.note_form",
                        "self._names_form") == {
        "parser.py:_is_enum_base: ('enum', 'Enum')",
        "parser.py:_is_int_enum_base: ('enum', 'IntEnum')",
        "parser.py:_is_protocol_base: ('typing', 'Protocol')",
        "parser.py:_is_type_alias_assign: _ALIAS_ARMS, is_alias",
        "parser.py:_is_typed_dict_base: ('typing', 'TypedDict')",
        "parser.py:_names_form: forms",
        "parser.py:_parse_enum: ('enum', 'auto'), ('tpy.extern', 'native_member')",
        "parser.py:_parse_subscript_type_ref: _WRAPPERS",
        "parser.py:_parse_type_param_default: resolved",
        "parser.py:_parse_type_params: ('builtins', 'int')",
        "parser.py:_parse_type_ref: _BARE_WRAPPERS",
        "parser.py:_parse_unpack_annotation: ('typing', 'Unpack')",
        "parser.py:_resolve_decorator: resolved",
        "parser.py:_resolve_int_mixin: *_INT_MIXINS",
    }
    assert _chain_reads("self._view.chain.pair") == {
        "parser.py:_is_type_name", "parser.py:_parse_type_param_default",
        "parser.py:_parse_type_ref", "parser.py:_resolve_call_import",
        "parser.py:_resolve_decorator",
    }


def test_an_import_knows_what_kind_of_definition_it_takes(tmp_path: Path) -> None:
    compiler = _compiled(
        tmp_path, q="class C: pass\ntype A = int\nv = 1\n", main="from q import C, A, v\n")
    chain = compiler.modules["main"].ast.resolver.chain
    assert {n: t.state for n, t in chain.imports.items()} == {
        "C": TargetState.TYPE, "A": TargetState.ALIAS, "v": TargetState.VARIABLE}


@pytest.mark.parametrize("own, layer", [
    ("", Layer.STAR), ("from q import C\n", Layer.IMPORT),
    ("class C: pass\n", Layer.OWN)])
def test_a_compiled_module_answers_in_order(tmp_path: Path, own: str, layer: Layer) -> None:
    compiler = _compiled(tmp_path, q="class C: pass\n", main="from q import *\n" + own)
    chain = compiler.modules["main"].ast.resolver.chain
    assert chain.lookup("C").layer is layer
    assert [s.from_module for s in chain.muted("C")] == (
        [] if layer is Layer.STAR else ["q"])


def test_every_export_of_an_implicit_module_has_a_definer(tmp_path: Path) -> None:
    """One a statement of the module binds or not (`tpy.auto_own`), and the
    same through a module relaying it by a star or by name (sema does not bind
    every `from builtins import` name: BUGS.md#builtins-form-name-import)."""
    names = {module: sorted(get_implicit_module_exports(module) - {"None"})
             for module in sorted(_IMPLICIT_MODULES)}
    relays = {f"star_{m}": f"from {m} import *\n" for m in names}
    relays |= {f"named_{m}": f"from {m} import {', '.join(names[m])}\n"
               for m in ("tpy", "typing")}
    compiler = _compiled(
        tmp_path, **relays, phantom="__all__ = ['nope']\n",
        main="".join(f"import {r}\n" for r in [*relays, "phantom"]))
    for module, exported in names.items():
        for name in exported:
            definer = compiler.definer_of(module, name)
            assert definer is not None, (module, name)
            for relay in (f"star_{module}", f"named_{module}"):
                if relay in relays:
                    assert compiler.definer_of(relay, name).same(definer), (relay, name)
    assert compiler.definer_of("phantom", "nope") is None


@pytest.mark.parametrize("files, line, message", [
    # The decorator's own line, not its class's.
    (dict(q="hotpath = 1\n", main="""\
from tpy import *
from q import *
class C:
    def a(self) -> int:
        return 0
    @hotpath
    def m(self) -> int:
        return 1
"""), 6, "'hotpath' on line 6 is read as 'tpy.hotpath', but 'from q import *' (line 2)"),
    # A relative star as it is written.
    (dict(q="class list[T]:\n    pass\n", main="""\
def f(xs: list[int]) -> None:
    pass
from .q import *
"""), 1, "'list' is read here as 'builtins.list', but 'from .q import *' (line 3) binds it "
         "to 'q.list'"),
    (dict(q="class range:\n    pass\n", main="""\
def f(xs: range) -> None:
    pass
from q import *
"""), 1, "but 'from q import *' (line 3) binds it to 'q.range'"),
    # An integer parameter's bound is a form, though `int` is a class.
    (dict(q="from builtins import int as I\n", main="""\
from q import *
class C[N: I]:
    pass
"""), 2, "'I' is bound by 'from q import *' (line 1), which TPy reads after it has parsed "
         "this module; write 'from builtins import int as I'"),
    # The advice names the module that defines the form, not the relay.
    (dict(q="from typing import Optional\n", main="""\
from q import *
def f(x: Optional[int]) -> None:
    pass
"""), 2, "write 'from typing import Optional'"),
    # Of an import and its repeat, the later one.
    (dict(q="class list[T]:\n    pass\n", main="""\
def f(xs: list[int]) -> None:
    pass
from q import list
from q import list
"""), 1, "but the import on line 4 binds it to 'q.list'"),
    # The module's own variable below the body hides the form, not the star.
    (dict(q="", main="""\
from typing import *
def f() -> None:
    x: Optional[int] = 3
    print(x)
Optional = 5
"""), 3, "'Optional' on line 3 is 'typing.Optional', but the assignment on line 5 binds it "
         "in this module, which TPy reads instead"),
    # `readonly` is a function to TPy and a type form as well.
    (dict(q="from tpy import readonly\n", main="""\
from q import *
def f(x: readonly[list[int]]) -> None:
    pass
"""), 2, "write 'from tpy import readonly'"),
    # The line of the arm, not of the statement.
    (dict(q="str = 1\nbytes = 2\n", main="""\
from q import *
bits = (
    str
    | bytes
)
"""), 3, "'str' on line 3 is read as a type"),
    # A module is a value, and so is a function the parser knows as a name.
    (dict(q="import r as str\n", r="", main="from q import *\nU = int | str\n"),
     2, "'str' on line 2 is read as a type, but 'from q import *' (line 1) binds it to module 'r'"),
    (dict(q="class C: pass\n", main="from tpy import copy\nfrom q import C\nU = C | copy\n"),
     3, "'copy' on line 3 is read as a type, but the import on line 1 binds it to 'tpy.copy'"),
])
def test_a_refused_read_names_its_place_and_the_binding(tmp_path: Path, files: dict[str, str],
                                                        line: int, message: str) -> None:
    with pytest.raises(CompileError) as refused:
        _compiled(tmp_path, **files)
    assert message in refused.value.message
    assert refused.value.lineno == line


_USE = "class C:\n    @property\n    def v(self) -> int:\n        return 1\n"


@pytest.mark.parametrize("above, bound", [
    ("def property(f: int) -> int:\n    return f\n", "the definition on line 1 binds it"),
    ("class property:\n    pass\n", "the definition on line 1 binds it"),
    ("property = 3\n", "the assignment on line 1 binds it"),
    ("from q import *\n", "'from q import *' (line 1) binds it to 'q.property'"),
    ("import q as property\n", "the import on line 1 binds it to module 'q'"),
    ("def staticmethod(f: int) -> int:\n    return f\n", "the definition on line 1 binds it"),
], ids=["def", "class", "variable", "star", "module", "staticmethod"])
def test_a_decorator_means_what_stands_above(tmp_path: Path, above: str, bound: str) -> None:
    name = "staticmethod" if "staticmethod" in above else "property"
    use = _USE.replace("property", name)
    if name == "staticmethod":
        use = use.replace("self", "")
    q = "def property(f: int) -> int:\n    return f\nfoo = 1\nclass K: pass\n"
    with pytest.raises(CompileError) as refused:
        _compiled(tmp_path, q=q, main=above + use)
    line = above.count("\n") + 2
    assert refused.value.message.startswith(
        f"'{name}' on line {line} is read as 'builtins.{name}', but {bound}")
    # Below its use the same line hides nothing.
    if "*" not in above:
        _compiled(tmp_path, q=q, main=use + above)


@pytest.mark.parametrize("name", ["property", "foo as property", "K as property"])
def test_a_decorator_applies_the_import_above(tmp_path: Path, name: str) -> None:
    q = "def property(f: int) -> int:\n    return f\nfoo = 1\nclass K: pass\n"
    bring = f"from q import {name}\n"
    with pytest.raises(SemanticError, match=f"Unknown function macro 'q.{name.split()[0]}'"):
        _compiled(tmp_path, q=q, main=bring + _USE)
    _compiled(tmp_path, q=q, main=_USE + bring)


@pytest.mark.parametrize("main, message", [
    ("def f(x: len) -> None: pass\n", "'len' is a builtin function here, not a type"),
    ("def f(x: property[int]) -> None: pass\n",
     "'property' is a builtin function here, not a type"),
    ("def f(x: super) -> None: pass\n", "'super' is a builtin function here, not a type"),
    ("import builtins\ndef f(x: builtins.len) -> None: pass\n",
     "'builtins.len' is a builtin function here, not a type"),
    ("def f(x: Exception) -> bool:\n    return isinstance(x, print)\n",
     "'print' is a builtin function here, not a type"),
    ("from q import foo\ndef f(x: Exception) -> bool:\n    return isinstance(x, foo)\n",
     "'foo' is a module function here, not a type"),
    ("def f() -> None:\n    raise CancelledError()\n",
     "'CancelledError' requires: from tpy import CancelledError"),
    ("from q import ValueError\n", "'ValueError' not found in module 'q'"),
    ("def f(x: TextIO) -> None: pass\n", "'TextIO' requires: from typing import TextIO"),
    ("def f(x: dict_keys[int, int]) -> None: pass\n",
     "'dict_keys' requires: from tpy import dict_keys"),
    ("def f() -> None:\n    open_text('a')\n",
     "'open_text' requires: from tpy import open_text"),
    ("from typing import cast\nprint(cast(int32, 1))\n",
     "'int32' requires: from tpy import int32"),
    ("from typing import cast\nprint(cast(len, 1))\n",
     "'len' is a builtin function here, not a type"),
    ("try:\n    print(1)\nexcept print:\n    pass\n",
     "'print' is a builtin function here, not a type"),
    ("def f(x: Exception) -> None:\n    match x:\n        case len(): pass\n",
     "'len' is a builtin function here, not a type"),
    ("import builtins\nfrom typing import cast\nprint(cast(builtins.len, 1))\n",
     "'builtins.len' is a builtin function here, not a type"),
    ("import builtins\ndef f(x: Exception) -> bool:\n    return isinstance(x, builtins.len)\n",
     "'builtins.len' is a builtin function here, not a type"),
    ("import builtins\ntry:\n    print(1)\nexcept builtins.len:\n    pass\n",
     "'builtins.len' is a builtin function here, not a type"),
    ("from enum import Enum\nuint8 = 3\nclass E(uint8, Enum):\n    A = 1\n",
     "'uint8' is a module variable here, not a type"),
    ("from enum import Enum\nclass int32: pass\nclass E(int32, Enum):\n    A = 1\n",
     "Invalid enum mixin type 'int32'; expected int, int8..int64, or uint8..uint64"),
    ("from typing import TextIO\ntype T = TextIO\nT()\n",
     "Type alias 'T' is not callable. Use TextIO directly, or import it under that name: "
     "from typing import TextIO as T"),
    ("type T = ValueError\nT('a')\n",
     "Type alias 'T' is not callable. Use ValueError directly, or import it under that name: "
     "from builtins import ValueError as T"),
], ids=["bare", "subscript", "super", "dotted", "isinstance", "imported", "raise", "import",
        "moved", "moved_generic", "moved_function", "moved_cast", "cast", "except", "case", "dotted_cast", "dotted_isinstance", "dotted_except",
        "mixin_variable", "mixin_class", "alias_call", "alias_exception"])
def test_a_name_that_is_no_type_has_one_text(tmp_path: Path, main: str, message: str) -> None:
    with pytest.raises((CompileError, ParseError, SemanticError)) as refused:
        _compiled(tmp_path, q="def foo() -> int:\n    return 1\n", main=main)
    assert refused.value.message == message


_CALLED = """\
from enum import IntEnum
from typing import Callable, Final, Protocol
class E(IntEnum):
    A = 7
class Buf[T, N: int]:
    v: list[T]
    def __init__(self) -> None:
        self.v = []
class C[T]:
    n: int = 0
    def get(self) -> int:
        return self.n
    def held[U](self) -> int:
        return 1
    @staticmethod
    def make() -> int:
        return 1
class Gets(Protocol):
    def get(self) -> int: ...
class Holds:
    fns: list[Callable[[int], int]]
    def __init__(self) -> None:
        self.fns = [first]
def first[T](x: T) -> T:
    return x
def show(xs: list[int]) -> None:
    print(len(xs))
def inc(x: int) -> int:
    return x + 1
class Table:
    fs: Final[tuple[Callable[[int], int], Callable[[int], int]]] = (inc, inc)
"""
_CALLER = """\
import m
from m import Buf, C, E, Gets, Holds, Table, first, show
from struct import calcsize
from typing import Protocol
from tpy import Array, String, int32 as I32
SIZE = 3
def choose() -> int:
    return 0
def main(p: Gets, h: Holds) -> None:
    fns = h.fns
"""
_NO_INT32 = "'int32' requires: from tpy import int32"
_LEN = "'len' is a builtin function here, not a type"
_INT_SLOT = "Array parameter 2 must be an integer literal or int type parameter"


@pytest.mark.parametrize("line, message", [
    ("xs: list[int] = list[Itme]()", "Unknown type: Itme"),
    ("xs: list[int] = list[len | int]()", _LEN),
    ("xs: dict[str, int] = dict[str, m]()", "'m' is a module here, not a type"),
    ("xs: list[int] = list[3]()", "Integer '3' is not a valid type argument"),
    ("xs: list[int] = list[choose()]()",
     "type argument 'choose()' is not a type; type arguments must be static types"),
    ("show(list[Itme]())", "Unknown type: Itme"),
    ("a: Array[int, 3] = Array[int, int]()", _INT_SLOT),
    ("a: Array[int, 3] = Array[int, SIZE]()", _INT_SLOT),
    ("a: Array[int, 3] = Array[int, fns]()", _INT_SLOT),
    ("a: Array[int, 3] = Array[int, 2 + 1]()", _INT_SLOT),
    ("a: Array[int, 3] = Array[int, typo]()", _INT_SLOT),
    ("d: dict[int, int] = dict[int]()", "dict requires exactly 2 type parameters"),
    ("xs: list[int] = list[int, int]()", "list requires exactly 1 type parameters"),
    ("Array[int32, 3]()", _NO_INT32),
    ("Array[Itme, 3]([1, 2, 3])", "Unknown type: Itme"),
    ("Array[_, 3]([1, 2, 3])", "'_' needs a value to deduce its type from, and this position "
                               "has none; write the type"),
    ("Buf[len, 3]()", _LEN),
    ("E[len](7)", _LEN),
    ("m.E[len](7)", _LEN),
    ("String[Itme]('a')", "Unknown type: Itme"),
    ("int[Itme](1)", "Unknown type: Itme"),
    ("first[3](1)", "Integer '3' is not a valid type argument"),
    ("m.first[int32](1)", _NO_INT32),
    ("C[Itme].make()", "Unknown type: Itme"),
    ("C[tuple[int, ...]].make()", "type argument 'tuple[int, ...]' is not a type; type "
                                  "arguments must be static types"),
    ("fns[...](1)", "this expression is not supported: '...'"),
    ("fns[...].real()", "this expression is not supported: '...'"),
    ("C[int]().get[Itme]()", "Unknown type: Itme"),
    ("C[int]().held[Itme]()", "Unknown type: Itme"),
    ("p.get[Itme]()", "Unknown type: Itme"),
    # An attribute that is no method takes no type arguments.
    ("Table.fs[0](5)", "'Table' is not a variable"),
    ("Table.fs[SIZE](5)", "'Table' is not a variable"),
    ("def calcsize(x: int) -> int: return x\n    calcsize[Itme](5)", "Unknown type: Itme"),
    ("def d(n: int = int[Itme](7)) -> None: pass", "Unknown type: Itme"),
    ("pass\ndef d(n: int = int[Itme](7)) -> None: pass", "Unknown type: Itme"),
    ("pass\nclass D:\n    n: int = int[Itme](7)", "Unknown type: Itme"),
    ("pass\nclass D:\n    def k(self, n: int = int[Itme](7)) -> None: pass", "Unknown type: Itme"),
    ("pass\nclass D:\n    def __init__(self, n: int = int[Itme](7)) -> None: pass",
     "Unknown type: Itme"),
    ("pass\nclass D(Protocol):\n    def k(self, n: int = int[Itme](7)) -> None: ...",
     "Unknown type: Itme"),
    ("pass\nclass D[T]:\n    def k(self, n: I32 = I32[T()](5)) -> None: pass",
     "type argument 'T()' is not a type; type arguments must be static types"),
])
def test_a_refused_type_argument_of_a_call_is_not_dropped(tmp_path: Path, line: str,
                                                          message: str) -> None:
    with pytest.raises((CompileError, SemanticError)) as refused:
        _compiled(tmp_path, m=_CALLED, main=f"{_CALLER}    {line}\n")
    assert refused.value.message == message


def test_brackets_left_to_the_slot_or_indexing_a_value_stay(tmp_path: Path) -> None:
    _compiled(tmp_path, m=_CALLED, main=_CALLER + """\
    xs: list[int] = list[_]()
    a: Array[int, 3] = Array[_, 3]()
    print(fns[0](1), h.fns[choose()](1), len(xs), len(a))
""")


_BASE = """\
class Base[T, N: int]:
    def value(self) -> int:
        return 7
    def __str__(self) -> str:
        return ""
class Child(Base[int, 3]):
    def read(self) -> int:
        return """


def test_the_brackets_of_a_named_base_are_the_class_type_arguments(tmp_path: Path) -> None:
    _compiled(tmp_path, main=_BASE + "Base[int, 3].value(self)\n")


@pytest.mark.parametrize("call, message", [
    ("Base[int, Itme].value(self)", "Unknown type: Itme"),
    ("Base[3, 3].value(self)", "Type parameter 'T' of 'Base' requires a type, got integer 3"),
    ("Base[int].value(self)", "Record 'Base' expects 2 type arguments, got 1"),
    ("Base.value[3](self)", "Integer '3' is not a valid type argument"),
    ("super().value[Itme]()", "Unknown type: Itme"),
    # CPython reads a dunder off the alias, which raises.
    ("Base[int, 3].__str__(self)", "Integer '3' is not a valid type argument"),
])
def test_brackets_a_base_or_its_method_does_not_take(tmp_path: Path, call: str,
                                                     message: str) -> None:
    with pytest.raises(SemanticError) as refused:
        _compiled(tmp_path, main=_BASE + call + "\n")
    assert refused.value.message == message


def test_a_missing_import_is_located_at_its_own_line(tmp_path: Path) -> None:
    with pytest.raises(SemanticError) as refused:
        _compiled(tmp_path, q="a = 1\nb = 2\n",
                  main="from q import a\nfrom q import nope\nfrom q import b\n")
    assert refused.value.loc is not None and refused.value.loc.line == 2


def test_a_missing_import_names_the_file_it_is_in(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    with pytest.raises(SemanticError) as refused:
        _compiled(tmp_path, leaf="a = 1\n", main="import pkg.mod\n",
                  **{"pkg/__init__": "", "pkg/mod": "from leaf import nope\n"})
    assert refused.value.filename.endswith("/pkg/mod.py")


@pytest.mark.parametrize("above", ["from q import *\n", "from q import super\n"])
def test_super_is_called_by_its_own_name(tmp_path: Path, above: str) -> None:
    classes = """\
class B:
    def v(self) -> int:
        return 1
class C(B):
    def v(self) -> int:
        return super().v()
"""
    _compiled(tmp_path, q="from builtins import *\n", main=above + classes)
    for bound, name in (("from q import super as sup", "sup"), ("import q", "q.super"),
                        ("import builtins", "builtins.super")):
        with pytest.raises(SemanticError, match=f"'{name}' is the builtin 'super'") as refused:
            _compiled(tmp_path, q="from builtins import *\n",
                      main=f"{bound}\n" + classes.replace("super()", f"{name}()"))
        assert refused.value.loc is not None and refused.value.loc.line == 7


_BELOW = "class list[T]:\n    pass\n"
_MOVE = "for the module's own definition, move that line above"


@pytest.mark.parametrize("main, advice", [
    ("def f(xs: list[int]) -> None: pass\n" + _BELOW, [_MOVE]),
    ("def f(xs: list[int]) -> None: pass\nlist = 5\n", []),
    ("U = list | None\n" + _BELOW, [_MOVE]),
    # The line would rebind the import it moves above or below.
    ("def f(xs: list[int]) -> None: pass\nfrom q import *\n" + _BELOW, []),
    ("from q import *\ndef f(x: C) -> None: pass\nfrom r import C\n", []),
    # Its star is written for other names too.
    ("def f(xs: list[int]) -> None: pass\nfrom q import *\n", []),
], ids=["class", "variable", "arm", "star_between", "import_above", "star"])
def test_a_taken_over_name_is_advised_only_what_works(tmp_path: Path, main: str,
                                                      advice: list[str]) -> None:
    with pytest.raises(CompileError, match="is read here as") as refused:
        _compiled(tmp_path, q="class C: pass\nclass list[T]:\n    pass\n",
                  r="class C: pass\n", main=main)
    assert refused.value.message.split("; ")[1:] == advice


_LIST = "class list[T]:\n    x: int\n    def __init__(self) -> None:\n        self.x = 1\n"


@pytest.mark.parametrize("main, line, name", [
    ("type A = list[int]\n" + _LIST, 1, "list"),
    ("from q import *\nclass D(C): pass\nclass C: pass\n", 2, "C"),
    ("class D:\n    xs: list[int]\n" + _LIST, 2, "list"),
    ("xs: list[int] = [1]\n" + _LIST, 1, "list"),
    ("def f(xs: list[int]) -> None: pass\nfor list in [1]: pass\n", 1, "list"),
    ("def f(xs: list[int]) -> None: pass\nwith open('a') as list: pass\n", 1, "list"),
    ("from typing import *\nfrom tpy import int32\nEARLY: Final[int32] = 1\n"
     "type Final = int32\n", 3, "Final"),
], ids=["type_body", "base", "field", "variable", "for", "with", "wrapper"])
def test_a_type_position_above_the_statement_that_takes_its_name(
        tmp_path: Path, main: str, line: int, name: str) -> None:
    with pytest.raises(CompileError, match=f"'{name}' .*(is read here as|is read as)") as refused:
        _compiled(tmp_path, q="class C: pass\n", main=main)
    assert refused.value.lineno == line


_BODY = "def f() -> None:\n    ys: list[int] = [3]\n"


@pytest.mark.parametrize("main, message", [
    (_BODY + "list = 5\n", "'list' is a module variable here, not a type"),
    (_BODY + "from q import *\n",
     "Type mismatch in variable 'ys': expected q.list[int], got list[int32]"),
    ("if False:\n    list = 8\ndef f(xs: list[int]) -> None: pass\n",
     "'list' is a module variable here, not a type"),
], ids=["variable_below", "star_below", "never_bound"])
def test_a_type_position_reads_the_modules_one_meaning(tmp_path: Path, main: str,
                                                       message: str) -> None:
    with pytest.raises((CompileError, ParseError, SemanticError)) as refused:
        _compiled(tmp_path, q=_LIST, main=main)
    assert refused.value.message == message


def test_a_listed_submodule_is_read_through_its_package(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    _compiled(tmp_path, main="import pkg\nfrom pkg import leaf\n"
              "def tag(t: pkg.leaf.T) -> int:\n    return t.x\nprint(tag(leaf.T()))\n",
              **{"pkg/__init__": "", "pkg/leaf":
                 "class T:\n    x: int\n    def __init__(self) -> None:\n        self.x = 1\n"})


def test_a_generic_function_of_a_star_takes_its_type_argument(tmp_path: Path) -> None:
    _compiled(tmp_path, q="def first[T](x: T) -> T:\n    return x\n",
              main="from q import *\nprint(first[int](3))\n")
    with pytest.raises(SemanticError, match="Unknown type: Itme"):
        _compiled(tmp_path, main="from q import *\nprint(first[Itme](3))\n")


def test_the_index_of_an_imported_value_is_no_type_position(tmp_path: Path) -> None:
    """`k` is assigned below the subscript, which would refuse a type."""
    _compiled(tmp_path, q="k = 0\nrows = [[1], [2]]\n",
              main="from q import k, rows\nrows[k].append(3)\nk = 1\n")
    # As a type, the key would read `Final` of the star.
    _compiled(tmp_path, main="from math import *\nd = {'Final[int]': [3]}\n"
              "d['Final[int]'].append(4)\n")


@pytest.mark.parametrize("callee", ["handlers", "menu.handlers"])
@pytest.mark.parametrize("key, below", [
    ("list", "list = 7\n"), ("list", "def list() -> None: pass\n"),
    # The star brings `typing.Final`.
    ("Final", "")])
def test_a_key_of_a_called_value_is_no_type_position(
        tmp_path: Path, callee: str, key: str, below: str) -> None:
    _compiled(tmp_path, q="from typing import Final\n",
              main="from typing import Callable\nfrom q import *\n"
              "def inc(n: int) -> int: return n + 1\n"
              f"handlers: dict[str, Callable[[int], int]] = {{'{key}': inc}}\n"
              "class Menu:\n    handlers: dict[str, Callable[[int], int]]\n"
              f"    def __init__(self) -> None:\n        self.handlers = {{'{key}': inc}}\n"
              f"menu = Menu()\nprint({callee}['{key}'](4))\n" + below)


def test_a_key_read_as_a_type_warns_of_nothing(
        tmp_path: Path, recwarn: pytest.WarningsRecorder) -> None:
    """`3in` alone is an invalid decimal literal to Python."""
    _compiled(tmp_path, main="d = {'3in': [1]}\nd['3in'].append(2)\n")
    assert not recwarn.list


@pytest.mark.parametrize("arg, below, message", [
    ("list[int]", "list = 7\n", "'list' is a module variable here, not a type"),
    ("list[int]", "def list() -> None: pass\n", "'list' is a module function here, not a type"),
    ("list[int]", "class list: pass\n",
     "Record 'list' is not generic, but type arguments were provided"),
    ("Optional[int]", "", "'Optional' is bound by 'from q import *' (line 1), which TPy reads "
     "after it has parsed this module; write 'from typing import Optional'"),
], ids=["variable", "function", "class", "star_wrapper"])
def test_a_type_argument_of_a_called_function_reads_the_modules_one_meaning(
        tmp_path: Path, arg: str, below: str, message: str) -> None:
    with pytest.raises((CompileError, SemanticError)) as refused:
        _compiled(tmp_path, q="from typing import Optional\n",
                  main="from q import *\ndef first[T](x: T) -> T: return x\n"
                  f"print(first[{arg}]([4]))\n" + below)
    assert refused.value.message == message


def test_a_walrus_in_the_index_of_a_method_call_binds_its_name(tmp_path: Path) -> None:
    compiler = _compiled(tmp_path, main="rows = [[1], [2]]\nrows[(k := 1)].append(5)\n")
    assert compiler.modules["main"].ast.resolver.chain.own_kind("k") is OwnKind.VARIABLE


@pytest.mark.parametrize("bind, origin", [
    ("ArgumentParser = 1\n", None), ("ArgumentParser: int = 1\n", None),
    ("if False:\n    ArgumentParser = 1\n", ("argparse", "ArgumentParser")),
    ("", ("argparse", "ArgumentParser")),
], ids=["assigned", "annotated", "never_bound", "import"])
def test_a_call_of_a_name_assigned_over_an_import_is_not_the_imports(
        tmp_path: Path, bind: str, origin: tuple[str, str] | None) -> None:
    compiler = _compiled(tmp_path, main="from argparse import ArgumentParser\n" + bind)
    called = compiler.modules["main"].ast.resolver.chain.called("ArgumentParser")
    assert called is not None and called.pair == origin


def test_a_call_of_a_name_assigned_over_a_star_is_the_variable(tmp_path: Path) -> None:
    compiler = _compiled(tmp_path, q="def f() -> int: return 2\n",
                         main="from q import *\nf = 1\n")
    called = compiler.modules["main"].ast.resolver.chain.called("f")
    assert called is not None and called.kind is OwnKind.VARIABLE


_KEPT = "from tpy import int32\nint32 = [4]\n"
_RING = {"dx": "x = 1\n", "dy": "from dx import *\nx = 2\n"}


@pytest.mark.parametrize("files, line, name", [
    # `q` imports the type and then binds the name itself.
    (dict(q=_KEPT, main="from tpy import int32\nfrom q import *\nn = 3\n"), 2, "int32"),
    (dict(q=_KEPT, r="from q import *\n",
          main="from tpy import int32\nfrom r import int32\nn = 3\n"), 2, "int32"),
    (dict(_RING, main="from dx import x\nfrom dy import *\nprint(x)\n"), 2, "x"),
], ids=["type", "relayed", "star_over_star"])
def test_an_import_of_a_modules_own_binding_rebinds(tmp_path: Path, files: dict[str, str],
                                                    line: int, name: str) -> None:
    with pytest.raises(CompileError, match=rf"\(line {line}\) rebinds '{name}'") as refused:
        _compiled(tmp_path, **files)
    assert refused.value.lineno == line


def test_two_imports_of_one_object_do_not_rebind(tmp_path: Path) -> None:
    _compiled(tmp_path, q="from tpy import int32\n", r="from q import *\n",
              main="from tpy import int32\nfrom q import *\nfrom r import int32\nn = int32(3)\n")


_WHO = "def who() -> int:\n    return 1\n"
_FROM = "from pkg import sub\n"


def _package(tmp_path: Path, init: str, main: str, **files: str) -> Compiler:
    """`main` over a package with a submodule `sub`, beside a module `spare`."""
    (tmp_path / "pkg").mkdir()
    return _compiled(tmp_path, spare=_WHO, main=main,
                     **{"pkg/__init__": init, "pkg/sub": _WHO, **files})


@pytest.mark.parametrize("init", [
    "", "from . import sub\n", "import spare as sub\nimport pkg.sub\n",
    "n = (sub := 3)\ndel sub\n",
], ids=["unbound", "relative", "loaded_after", "deleted"])
@pytest.mark.parametrize("bring", [_FROM, "import pkg.sub as sub\n"], ids=["from", "import_as"])
def test_an_import_takes_the_submodule_the_run_binds(tmp_path: Path, init: str,
                                                     bring: str) -> None:
    compiler = _package(tmp_path, init, bring + "print(sub.who())\n")
    assert compiler.modules["main"].ast.resolver.chain.lookup("sub").target.module == "pkg.sub"


_SPARE = "import spare as sub\n"
_READS = ("; TPy reads 'sub' as module 'pkg.sub', and telling a package's attribute "
          "from its submodule here is not supported yet")


@pytest.mark.parametrize("init, main, files, module, line, run", [
    (_SPARE, _FROM + "print(sub.who())\n", {}, "main", 1,
     "CPython binds 'sub' here to module 'spare'"),
    (_SPARE, "n = 1\n" + _FROM, {}, "main", 2, "CPython binds 'sub' here to module 'spare'"),
    ("from more import *\n", _FROM, dict(more=_SPARE), "main", 1,
     "CPython binds 'sub' here to module 'spare'"),
    (_SPARE, "from relay import sub\n", dict(relay=_FROM), "relay", 1,
     "CPython binds 'sub' here to module 'spare'"),
    # In place of the error a body meets reading the module.
    ("from .sub import sub\n", _FROM + "print(sub())\n",
     {"pkg/sub": "x = 1\ndef sub() -> int:\n    return 1\n"}, "main", 1,
     "CPython binds 'sub' here to the 'sub' that 'pkg.sub' binds on line 2"),
    ("n = 1\nif n > 0:\n    sub = 3\n", _FROM, {}, "main", 1,
     "CPython may bind 'sub' here to the 'sub' that 'pkg' binds on line 2"),
    # A `del` that may not run.
    ("n = (sub := 3)\nif n > 5:\n    del sub\n", _FROM, {}, "main", 1,
     "CPython may bind 'sub' here to the 'sub' that 'pkg' binds on line 1"),
    ("from .sub import sub\n", "import pkg.sub as sub\n",
     {"pkg/sub": "def sub() -> int:\n    return 1\n"}, "main", 1,
     "CPython binds 'sub' here to the 'sub' that 'pkg.sub' binds on line 1"),
], ids=["used", "unused", "star", "relay", "same_name", "block", "deleted", "import_as"])
def test_a_package_attribute_is_not_taken_for_its_submodule(
        tmp_path: Path, init: str, main: str, files: dict[str, str], module: str,
        line: int, run: str) -> None:
    with pytest.raises(CompileError) as refused:
        _package(tmp_path, init, main, **files)
    assert refused.value.message == run + _READS
    assert (refused.value.module_name, refused.value.lineno) == (module, line)


def test_a_package_attribute_a_submodule_replaced_is_not_read(tmp_path: Path) -> None:
    with pytest.raises(CompileError) as refused:
        _package(tmp_path, _SPARE + "import pkg.sub\n", "from pkg import *\nprint(sub.who())\n")
    assert refused.value.message.startswith(
        "CPython binds 'sub' here to module 'pkg.sub'; TPy reads 'sub' as module 'spare'")


@pytest.mark.parametrize("init, line, files", [
    ("n = 1\ndef sub() -> int:\n    return 1\n", 2, {}),
    ("n = 1\nsub: int\n", 2, {}),
    # In place of the error of reading the class.
    ("class sub:\n    pass\n", 1, {}),
    ("sub = 3\ndel sub\n", 1, {}),
    ("sub = 3\n", 1, {"pkg/sub": '__tpy__ = {"cpp_namespace": "tpyapp::pkg::sub"}\n' + _WHO}),
], ids=["defined", "declared", "class", "deleted", "namespace"])
def test_a_package_does_not_define_the_name_of_its_submodule(
        tmp_path: Path, init: str, line: int, files: dict[str, str]) -> None:
    with pytest.raises(CompileError, match="'pkg' defines 'sub' and has a submodule "
                                           "'pkg.sub'") as refused:
        _package(tmp_path, init, _FROM + "print(sub.who())\n", **files)
    assert (refused.value.module_name, refused.value.lineno) == ("pkg", line)


@pytest.mark.parametrize("init", [
    'from tpy.extern import native\n@native("std::abs")\ndef sub(x: int) -> int: ...\n',
    'from tpy.extern import native_global\nsub: int = native_global("ns::n")\n',
    '__tpy__ = {"mod": "native"}\nsub: int\n',
    'from tpy.extern import cpp_template\n@cpp_template("{0}")\ndef sub(x: int) -> int: ...\n',
    'from tpy.extern import export\n@export("other", binding="C")\n'
    "def sub(x: int32) -> int32:\n    return x\nfrom tpy import int32\n",
    # Overloads have C++ names of their own.
    "from tpy import dispatch\n@dispatch\ndef sub(x: int) -> int:\n    return x\n"
    "@dispatch\ndef sub(x: str) -> int:\n    return 1\n",
    'from tpy.extern import native\n@native("std::string")\nclass sub: ...\n',
    # No attribute of the module: the header does not declare it.
    "n = 1\nif n > 0:\n    sub = 3\n",
    "from typing import Any as sub\n",
    '__tpy__ = {"mod": "native", "cpp_namespace": "mylib"}\nfrom spare import who as sub\n',
], ids=["function", "variable", "module", "template", "renamed", "dispatch", "class", "block",
        "import", "native_import"])
def test_a_name_the_package_does_not_emit_stands_beside_a_submodule(tmp_path: Path,
                                                                    init: str) -> None:
    _package(tmp_path, init, "from pkg.sub import who\nprint(who())\n")


@pytest.mark.parametrize("sub", [
    '__tpy__ = {"cpp_namespace": "widgets"}\n' + _WHO,
    '__tpy__ = {"mod": "native"}\nfrom tpy.extern import native\n'
    '@native("std::rand")\ndef who() -> int: ...\n',
], ids=["other_namespace", "native"])
def test_a_submodule_without_the_namespace_stands_beside_a_definition(tmp_path: Path,
                                                                      sub: str) -> None:
    _package(tmp_path, "def sub() -> int:\n    return 1\n", "from pkg.sub import who\nprint(who())\n",
             **{"pkg/sub": sub})


@pytest.mark.parametrize("main, files", [
    ("print(missing)\n" + _FROM, {}),
    ("def f() -> int:\n    return sub()\n" + _FROM + "print(f())\n", {}),
    ("from outer import relay\nprint(relay.sub())\n",
     dict(outer="import relay\n", relay=_FROM)),
], ids=["above", "body", "indirect"])
def test_a_mismatch_stands_for_every_error(tmp_path: Path, main: str,
                                           files: dict[str, str]) -> None:
    with pytest.raises(CompileError, match="CPython binds 'sub' here to module 'spare'"):
        _package(tmp_path, _SPARE, main, **files)


def test_a_mismatch_does_not_hide_an_interrupt(tmp_path: Path,
                                               monkeypatch: pytest.MonkeyPatch) -> None:
    analyze = Compiler._analyze_closed

    def interrupted(self: Compiler, component: list[str]) -> None:
        if component == ["main"]:
            raise KeyboardInterrupt
        analyze(self, component)
    monkeypatch.setattr(Compiler, "_analyze_closed", interrupted)
    with pytest.raises(KeyboardInterrupt):
        _package(tmp_path, _SPARE, _FROM)


_MACRO = """\
__tpy__ = {"mod": "macro"}
from tpyc.macro_api import CallMacroContext, Expr, ast, call_macro
@call_macro
def shout(ctx: CallMacroContext) -> Expr:
    return ast.str_lit("ab")
"""


@pytest.mark.parametrize("init", [
    "", "from .mac import shout\n", '__tpy__ = {"mod": "macro"}\nX = 1\n',
], ids=["empty", "relays", "macro_only"])
def test_a_macro_submodule_is_the_module_both_bind(tmp_path: Path, init: str) -> None:
    _package(tmp_path, init, "from pkg import mac\nprint(mac.shout())\n",
             **{"pkg/mac": _MACRO})


def test_a_relative_import_at_the_root_binds_modules(tmp_path: Path) -> None:
    _package(tmp_path, "", "import pkg.sub\n",
             **{"pkg/sub": "from .. import spare\nprint(spare.who())\n"})


def test_a_loop_reads_the_submodule_whose_name_it_takes(tmp_path: Path) -> None:
    _package(tmp_path, "", _FROM + "for sub in range(sub.who()):\n    print(sub)\n")


_LOOP = "for M in [1, 2]:\n    print(M)\n"


@pytest.mark.parametrize("main", [
    "from q import *\n" + _LOOP + "print(M)\n", "from q import M\n" + _LOOP,
    "from q import M\nM = 3\nprint(M)\n",
], ids=["star", "named", "assigned"])
def test_the_modules_own_binding_takes_the_name_of_an_imported_module(tmp_path: Path,
                                                                      main: str) -> None:
    _compiled(tmp_path, r=_WHO, q="import r as M\n", main=main)


_DEAD = "if False:\n    abs = 3\n"


@pytest.mark.parametrize("read", [
    "from relay import *\nabs(-4)\n", "from relay import abs\nabs(-4)\n",
], ids=["star", "named"])
@pytest.mark.parametrize("relay", ["from q import abs\n", "from q import *\n", "import abs.inner\n"],
                         ids=["named", "star", "dotted"])
def test_a_module_is_exported_past_a_binding_that_never_runs(tmp_path: Path, relay: str,
                                                             read: str) -> None:
    (tmp_path / "abs").mkdir()
    with pytest.raises((CompileError, SemanticError), match="Cannot call module 'abs' directly"):
        _compiled(tmp_path, relay=relay + _DEAD, main=read,
                  **{"q": "import abs\n", "abs/__init__": _WHO, "abs/inner": ""})


def test_names_imported_from_one_place_share_a_search(tmp_path: Path,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    searched: list[tuple[str, str]] = []
    search = Compiler.definer_of

    def counted(self: Compiler, module: str, name: str, *steps: object, **kw: object) -> object:
        # Only a completion passes the steps it keeps.
        if module == "q" and (steps or kw):
            searched.append((module, name))
        return search(self, module, name, *steps, **kw)
    monkeypatch.setattr(Compiler, "definer_of", counted)
    _compiled(tmp_path, r=_WHO, q="import r as M\n",
              main="".join(f"from q import M as z{i}\n" for i in range(5)))
    assert searched == [("q", "M")]


def test_the_import_order_warnings_are_taken_once_after_an_error(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    drained: list[int] = []
    drain = ImportOrder.drain

    def counted(self: ImportOrder) -> list:
        drained.append(1)
        return drain(self)
    monkeypatch.setattr(ImportOrder, "drain", counted)
    with pytest.raises((CompileError, SemanticError)):
        _compiled(tmp_path, main="print(missing)\n")
    assert len(drained) == 1


def test_an_import_after_another_of_its_name_is_followed(tmp_path: Path) -> None:
    compiler = _compiled(tmp_path, r=_WHO, q="import r as M\n",
                         main="import r as M\nfrom q import M\nprint(M.who())\n")
    assert compiler.modules["main"].ast.resolver.chain.imports["M"].module == "r"


@pytest.mark.parametrize("bring", ["from q import *\n", "from q import M\n"],
                         ids=["star", "named"])
@pytest.mark.parametrize("read", [
    "print(M.who())\n", "def f() -> int:\n    return M.who()\n",
    "x: M.K = M.K()\n", "print(M.t.who())\n",
], ids=["call", "body", "annotation", "dotted"])
def test_an_imported_module_is_not_read_past_a_loop(tmp_path: Path, read: str,
                                                    bring: str) -> None:
    with pytest.raises((CompileError, SemanticError)):
        _compiled(tmp_path, t=_WHO, r="import t\nclass K: pass\n" + _WHO, q="import r as M\n",
                  main=bring + _LOOP + read)


@pytest.mark.parametrize("bring, read", [
    ("import pkg.sub\n", "print(pkg)\n"), ("import pkg\nimport pkg.sub\n", "print(pkg.x())\n"),
], ids=["dotted", "both"])
def test_a_loop_takes_only_the_root_of_a_dotted_import(tmp_path: Path, bring: str,
                                                       read: str) -> None:
    _package(tmp_path, "def x() -> int:\n    return 7\n",
             bring + "print(pkg.sub.who())\nfor pkg in [1, 2]:\n    print(pkg)\n" + read)


@pytest.mark.parametrize("main, message", [
    ("x = list[int32]\n", "'list' is not a variable"),
    ("dict = [1, 2]\ndict[0] = 5\n", None),
], ids=["type", "variable"])
def test_a_module_level_subscript_of_a_type_name(tmp_path: Path, main: str,
                                                 message: str | None) -> None:
    main = "from tpy import int32\n" + main
    if message is None:
        _compiled(tmp_path, main=main)
        return
    with pytest.raises(SemanticError, match=message):
        _compiled(tmp_path, main=main)


@pytest.mark.parametrize("own", [
    "type M = int\n", "class M(Protocol):\n    def f(self) -> None: ...\n",
], ids=["alias", "protocol"])
def test_an_own_type_hides_a_module_a_star_brings(tmp_path: Path, own: str) -> None:
    with pytest.raises(SemanticError, match="Undefined variable: 'M'"):
        _compiled(tmp_path, r="def bar() -> int:\n    return 9\n", q="import r as M\n",
                  main=f"from typing import Protocol\nfrom q import *\n{own}print(M.bar())\n")


def test_a_star_type_beside_a_star_value_is_a_value(tmp_path: Path) -> None:
    with pytest.raises(SemanticError, match="'int32' is not a variable"):
        _compiled(tmp_path, q="from tpy import int32\nv = 5\n",
                  main="from q import *\nU = int32 | v\n")


def test_a_dotted_name_may_start_with_a_nested_class_of_an_outer_class(tmp_path: Path) -> None:
    _compiled(tmp_path, q="class K: pass\n", main="""\
from q import *
class O:
    class K:
        class L: pass
    class I:
        def f(self, x: K.L) -> None: pass
class K: pass
""")


_PLAIN = "from q import C, D, G\nU = C | D\n"
_ADVICE = "is not read as a type yet, write 'type U = C | D'"


@pytest.mark.parametrize("main, told", [
    (_PLAIN + "def f(x: U) -> None: pass\n", True),
    (_PLAIN + "def f() -> None:\n    x: U = C()\n", True),
    (_PLAIN + "V = U | None\n", True),
    # Where `type U = ...` does not build either.
    ("from q import C, G\nU = C | G\ndef f(x: U) -> None: pass\n", False),
    (_PLAIN + "def f(x: U) -> None: pass\nU = 5\n", False),
    ("from q import C, D\nif True:\n    U = C | D\ndef f(x: U) -> None: pass\n", False),
], ids=["signature", "local", "arm", "generic", "rebound", "block"])
def test_a_plain_union_of_imported_classes_says_to_write_type(tmp_path: Path, main: str,
                                                              told: bool) -> None:
    with pytest.raises((CompileError, SemanticError)) as refused:
        _compiled(tmp_path, q="class C: pass\nclass D: pass\nclass G[T]:\n    x: T\n",
                  main=main)
    assert (_ADVICE in str(refused.value)) is told
