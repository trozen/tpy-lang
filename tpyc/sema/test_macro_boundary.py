"""What a macro is handed and what is taken back: the fields a hand-over
treats as the compiler's, the size of a copy, deep trees, and the refusals
at every macro kind."""

import copy
import re
import sys
import textwrap
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import MISSING, fields, is_dataclass
from pathlib import Path

import pytest

from .. import get_lib_dir, macro_api
from ..compiler import Compiler
from ..diagnostics import SemanticError
from ..parse import nodes
from ..parse.parser import Parser
from ..parse.nodes import (TpyExpr, TpyIf, TpyMethodCall, TpyName, TpyStmt,
                           TpyVarDecl)
from .name_alloc import NameAllocator

_LIB_DIRS = [get_lib_dir() / "tpy"]

_MAC_HEAD = ("__tpy__ = {'mod': 'macro'}\n"
             "from tpyc.macro_api import (MacroArgs, TypeInfo, ast, builder_macro,\n"
             "                            builder_method, builder_terminal, call_macro,\n"
             "                            class_macro, function_macro, resolver_macro, types)\n"
             "KEPT = []\n")


def _compiler(tmp_path: Path, main: str, mac: str, **modules: str) -> Compiler:
    files = {"mac": _MAC_HEAD + textwrap.dedent(mac), "main": main, **modules}
    for name, text in files.items():
        (tmp_path / f"{name}.py").write_text(textwrap.dedent(text))
    return Compiler(tmp_path / "main.py", lib_dirs=list(_LIB_DIRS))


# -- the fields of a node that are not the author's ---------------------------

_DEFAULTS = """\
    from dataclasses import dataclass, field
    from enum import Enum
    from typing import Final
    import consts
    import tpy
    from tpy import int32
    from mac import look

    VAL: Final[int32] = 7
    NAME: Final[str] = "n"


    class Color(Enum):
        RED = 1


    class Limits:
        TOP: Final[int32] = 9


    @look
    @dataclass
    class Every:
        literal: int32 = 1
        negative: int32 = -1
        real: float = 1.5
        text: str = "a"
        raw: bytes = b"a"
        flag: bool = True
        nothing: int32 | None = None
        name: int32 = VAL
        named_text: str = NAME
        module_name: int32 = consts.K
        member: Color = Color.RED
        module_member: consts.Shade = consts.Shade.DARK
        class_constant: int32 = Limits.TOP
        converted: int32 = int32(VAL)
        dotted: int32 = tpy.int32(VAL)
        folded: int32 = 1 + 2
        made: list[int32] = field(default_factory=list)
"""

_CONSTS = """\
    from enum import Enum
    from typing import Final
    from tpy import int32

    K: Final[int32] = 3


    class Shade(Enum):
        DARK = 1
"""


def _nodes_of(tree: object) -> list:
    """`tree`'s nodes in `rewrite_tree` order, the same for a copy of it."""
    out: list = []

    def visit(v: object) -> object:
        if nodes.is_parse_node(v):
            out.append(v)
        return v

    nodes.rewrite_tree(tree, visit)
    return out


def _fields_of(tree: object) -> list[tuple[str, dict[str, object]]]:
    return [(type(n).__name__, {f: nodes._held(getattr(n, f), [])
                                for f in type(n).__dataclass_fields__})
            for n in _nodes_of(tree) if isinstance(n, nodes._Handed)]


def test_compiler_fields_of_a_default_are_listed(tmp_path, monkeypatch):
    """Of a default as macros are handed it -- the class's own, then a
    child's in another module -- and the same default once the program is
    compiled, only the fields `_NOT_WRITTEN` lists differ. One it misses
    would read as a macro's edit, or be lost as a default is handed over."""
    # By field and class: the last macro's, after `@dataclass` unwrapped
    # `field(...)`.
    handed: dict[object, tuple[object, list]] = {}
    view_of = macro_api.FieldInfo.from_internal

    def recording(fld, views, fixed_on=None, **home):
        view = view_of(fld, views, fixed_on, **home)
        if fld.default_expr is not None:
            handed[fld.name, fixed_on] = fld, _fields_of(view.default_expr)
        return view

    monkeypatch.setattr(macro_api.FieldInfo, "from_internal",
                        staticmethod(recording))
    main = """\
        from dataclasses import dataclass
        from tpy import int32
        from dep import Every
        from mac import look


        @look
        @dataclass
        class Child(Every):
            own: int32 = 4


        print(Child().own)
    """
    _compiler(tmp_path, main, """\
        @class_macro
        def look(cls):
            cls.get_parent_fields()
    """, dep=_DEFAULTS, consts=_CONSTS).compile()
    assert {name for name, _ in handed} >= {"literal", "made", "own"}
    found: set[str] = set()
    for fld, before in handed.values():
        after = _fields_of(fld.default_expr)
        assert [kind for kind, _ in before] == [
            kind for kind, _ in after], fld.name
        for (kind, a), (_, b) in zip(before, after):
            changed = {f for f in a if a[f] != b[f]}
            assert changed <= nodes._NOT_WRITTEN, (fld.name, kind, changed)
            found |= changed
    # The program reads names of every kind: each way of naming is judged.
    assert found >= {"default_referent", "enum_member_of",
                     "class_constant_owner", "module_var_access"}


def test_handed_default_holds_only_what_is_written(tmp_path, monkeypatch):
    """A field sema sets on a node holds its default when a macro is handed
    the node: past `_NOT_WRITTEN`, only the fields the parser fills hold
    anything, also in a default of an analyzed parent."""
    written: dict[str, set[str]] = {}
    tree = Parser().parse(textwrap.dedent(_DEFAULTS), module_name="dep")
    for n in _nodes_of([f.default_expr for r in tree.records
                              for f in r.fields]):
        if isinstance(n, nodes._Handed):
            written.setdefault(type(n).__name__, set()).update(nodes._written(n))
    seen: set[str] = set()
    view_of = macro_api.FieldInfo.from_internal

    def checking(fld, views, fixed_on=None, **home):
        view = view_of(fld, views, fixed_on, **home)
        for n in _nodes_of(view.default_expr):
            if isinstance(n, nodes._Handed):
                kind = type(n).__name__
                assert nodes._written(n).keys() <= written[kind], fld.name
                seen.add(kind)
        return view

    monkeypatch.setattr(macro_api.FieldInfo, "from_internal",
                        staticmethod(checking))
    _compiler(tmp_path, """\
        from dataclasses import dataclass
        from dep import Every
        from mac import look
        @look
        @dataclass
        class Child(Every):
            pass
    """, """\
        @class_macro
        def look(cls):
            cls.get_parent_fields()
    """, dep=_DEFAULTS, consts=_CONSTS).compile()
    assert seen >= {"TpyName", "TpyCall", "TpyFieldAccess", "TpyBinOp"}


def test_copy_of_an_unset_field_is_no_edit():
    """A default such as `frozenset()` is another object in each copy of a
    node, and unset there still."""
    kinds = [c for c in vars(nodes).values()
             if isinstance(c, type) and is_dataclass(c)
             and issubclass(c, nodes._Handed)]
    copied = {f"{c.__name__}.{f.name}" for c in kinds for f in fields(c)
              if f.default is not MISSING
              and copy.deepcopy(f.default) is not f.default}
    # At least these: were none left, this test would check nothing.
    assert copied >= {"TpySubscript.dunders", "TpyLambda.owned_captures"}
    for kind in kinds:
        node = kind.__new__(kind)
        for f in fields(kind):
            setattr(node, f.name, None if f.default is MISSING
                    else copy.deepcopy(f.default))
        assert not nodes._written(node).keys() & {
            f.name for f in fields(kind) if f.default is not MISSING}, kind


# -- the size of a copy -------------------------------------------------------

def test_copy_of_an_annotation_hole_stays_in_the_statement(tmp_path,
                                                           monkeypatch):
    """A statement with a `_` refers to its module's resolver, and so to
    the whole module: a copy visits the same number of objects however much
    that module holds."""
    def visited(functions: int) -> int:
        at = tmp_path / f"{functions}"
        at.mkdir()
        dep = ("from tpy import int32\n\n\ndef holds() -> int32:\n"
               "    d: dict[int32, _] = {1: 2}\n    return len(d)\n")
        dep += "".join(f"\n\ndef f{i}() -> int32:\n    return {i}\n"
                       for i in range(functions))
        compiler = _compiler(at, "from dep import holds\nprint(holds())\n", "",
                             dep=dep)
        compiler.compile()
        stmt = next(f for f in compiler.modules["dep"].ast.functions
                    if f.name == "holds").body[0]
        assert isinstance(stmt, TpyVarDecl)
        walked: list[set[int]] = []
        seed = nodes.seed_identity

        def counting(value, memo, verdict, seen=None):
            walked.append(seen)
            seed(value, memo, verdict, seen)

        memo: dict[int, object] = {}
        with monkeypatch.context() as m:
            m.setattr(nodes, "seed_identity", counting)
            nodes._deep_copy(stmt, lambda defs: (), memo)
        return len(memo) + len(set().union(*walked))

    assert visited(10) == visited(100)


# -- deep trees ---------------------------------------------------------------

def _chain(depth: int) -> TpyExpr:
    out: TpyExpr = TpyName("q")
    for _ in range(depth):
        out = TpyMethodCall(obj=out, method="add", args=[])
    return out


def _elif_chain(depth: int) -> TpyStmt:
    out: list[TpyStmt] = []
    for _ in range(depth):
        out = [TpyIf(condition=TpyName("c"), then_body=[], else_body=out)]
    return out[0]


@pytest.mark.parametrize("build", [_chain, _elif_chain])
def test_hand_over_does_not_recurse_into_a_deep_tree(build):
    """A long method chain or `elif` chain is copied, marked and compared
    far past the depth Python's recursion allows."""
    depth = 3 * sys.getrecursionlimit()
    tree = build(depth)
    handed = nodes.mark_given(nodes.fresh_copy(tree))
    assert nodes.left_as_given(handed, deep=True)
    taken = nodes.take_over(handed)
    kinds = [type(n) for n in _nodes_of(tree)]
    assert [type(n) for n in _nodes_of(taken)] == kinds
    assert len(kinds) > depth


@contextmanager
def _whole_stack() -> Iterator[None]:
    """As much recursion as `tpyc` itself has, under the test runner."""
    limit, depth, frame = sys.getrecursionlimit(), 0, sys._getframe()
    while frame is not None:
        depth, frame = depth + 1, frame.f_back
    sys.setrecursionlimit(limit + depth)
    try:
        yield
    finally:
        sys.setrecursionlimit(limit)


def _work(tmp_path: Path, name: str, main: str, mac: str) -> int:
    """How many Python calls the copies, the macro phases and sema make to
    compile `main`."""
    at = tmp_path / name
    at.mkdir()
    compiler = _compiler(at, main, mac)
    calls = 0

    def count(frame, event, arg):
        nonlocal calls
        if event == "call":
            calls += 1

    with _whole_stack():
        sys.setprofile(count)
        try:
            compiler.compile()
        finally:
            sys.setprofile(None)
    return calls


def test_work_grows_with_the_argument_of_a_call_macro(tmp_path):
    """A chain of 17 calls, and one of 940, in a call macro's argument cost
    in proportion to their length, not to the number of their subsets."""
    mac = """\
        @call_macro
        def same(ctx, x):
            return x.expr

        @call_macro
        def seven(ctx, x):
            return ast.int_lit(7)
    """

    def chained(links: int) -> int:
        return _work(tmp_path, f"chain{links}", """\
            from mac import same
            class Sum:
                def add(self) -> Sum:
                    return self
            def main() -> None:
                s = same(Sum()%s)
                print(s is s)
            main()
        """ % (".add()" * links), mac)

    one, nine, seventeen = chained(1), chained(9), chained(17)
    assert seventeen - nine < 2 * (nine - one)

    def dropped(links: int) -> int:
        return _work(tmp_path, f"drop{links}", "from mac import seven\n"
                     "print(seven(q%s))\n" % (".add()" * links), mac)

    one, half, whole = dropped(1), dropped(470), dropped(940)
    assert whole - half < 2 * (half - one)


def test_work_grows_with_the_default_of_a_field(tmp_path):
    """A class macro's write-back of a default is in proportion to the
    default's size, not to its size times its depth."""
    def added(terms: int) -> int:
        return _work(tmp_path, f"sum{terms}", "from mac import noop\n"
                     "@noop\nclass P:\n    x: int = %s\nprint(P().x)\n"
                     % " + ".join(["1"] * terms), """\
            @class_macro
            def noop(cls):
                pass
        """)

    few, half, whole = added(10), added(80), added(150)
    assert whole - half < 1.2 * (half - few)


def test_function_macro_over_a_long_elif_chain(tmp_path):
    main = ("from tpy import int32\nfrom mac import keep\n@keep\n"
            "def f(n: int32) -> int32:\n    if n == 0: return 0\n")
    main += "".join(f"    elif n == {i}: return {i}\n" for i in range(1, 240))
    compiler = _compiler(tmp_path, main + "    return -1\n", """\
        @function_macro
        def keep(ctx):
            pass
    """)
    with _whole_stack():
        compiler.compile()
    body = compiler.modules["main"].ast.functions[0].body
    assert sum(isinstance(n, TpyIf) for n in _nodes_of(body)) == 240


def test_late_edit_of_a_location_moves_nothing(tmp_path):
    """A warning, and an error at a field, stay at the line they had while
    the macro that edits the location later was running."""
    message, line = _refusal(tmp_path, """\
        from tpy import int32
        from mac import late
        @late
        class A:
            n: int32 = nope
    """, """\
        @class_macro
        def late(cls):
            f = cls.fields[0]
            def later(c):
                f.loc.line = f.default_expr.loc.line = 777
            cls.defer_until_macros_complete(later)
    """)
    assert message.startswith("Default field value 'nope'") and line == 5
    compiler = _compiler(tmp_path, """\
        from tpy import int32
        from mac import late
        @late
        class A:
            n: int32 = 1
    """, """\
        @class_macro
        def late(cls):
            at = cls.fields[0].default_expr.loc
            cls.warning("noted", at)
            def later(c):
                at.line = 777
            cls.defer_until_macros_complete(later)
    """)
    compiler.compile()
    found = compiler.modules["main"].analyzer.ctx.diagnostics
    assert [d.loc.line for d in found if d.message == "noted"] == [5]


# -- what a default means where it is placed ----------------------------------

_KEEP = """\
    @class_macro
    def keep(cls):
        KEPT.append(cls.fields[0].default_expr)

    @class_macro
    def place(cls):
        cls.fields[0].set_default(KEPT[0])
"""


def _default_of(compiler: Compiler, cls: str, name: str) -> TpyExpr | None:
    record = next(r for r in compiler.modules["main"].ast.records
                  if r.name == cls)
    return next(f.default_expr for f in record.fields if f.name == name)


@pytest.mark.parametrize("after", [
    # Handed over in a method, before and after its field is written back.
    """cls.add_method(ast.function('m', [], types.int32,
                                   [ast.return_(KEPT[0])]))""",
    # A copy of its own put back on the field.
    "cls.fields[0].set_default(ast.clone(cls.fields[0].default_expr))",
    # Moved to another field, its own given another default or none.
    """cls.fields[1].set_default(KEPT[0])
        cls.fields[0].set_default(ast.int_lit(1))""",
    """cls.fields[1].set_default(cls.fields[0].default_expr)
        cls.fields[0].clear_default()""",
    # Part of the default, beside a new one.
    """d = cls.fields[0].default_expr
        cls.fields[0].set_default(ast.call('int32', [d]))""",
])
def test_kept_default_is_followed(tmp_path, after):
    """A default kept in `dep` means dep's `VAL` in `main`, whatever a later
    macro of its class did with its own copy, short of changing the name."""
    dep = """\
        from typing import Final
        from tpy import int32
        from mac import after, keep
        VAL: Final[int32] = 7
        @after
        @keep
        class P:
            x: int32 = VAL
            y: int32 = 0
    """
    compiler = _compiler(tmp_path, """\
        import dep
        from typing import Final
        from tpy import int32
        from mac import place
        VAL: Final[int32] = 100
        @place
        class C:
            x: int32
    """, textwrap.dedent(_KEEP) + f"""
@class_macro
def after(cls):
        {after}
""", dep=dep)
    compiler.compile()
    placed = _default_of(compiler, "C", "x")
    assert placed.default_referent.module_var == ("dep", "VAL")


def test_kept_default_moved_twice_is_followed_in_its_own_field(tmp_path):
    """The kept default of `y` is also set on `x`, which a third macro then
    resets: it stands for `y`'s still, and means dep's `VAL`."""
    compiler = _compiler(tmp_path, """\
        import dep
        from typing import Final
        from tpy import int32
        from mac import place
        VAL: Final[int32] = 100
        @place
        class C:
            x: int32
    """, """\
        @class_macro
        def keep(cls):
            KEPT.append(cls.fields[1].default_expr)

        @class_macro
        def share(cls):
            cls.fields[0].set_default(cls.fields[1].default_expr)

        @class_macro
        def reset(cls):
            cls.fields[0].set_default(ast.int_lit(1))

        @class_macro
        def place(cls):
            cls.fields[0].set_default(KEPT[0])
    """, dep="""\
        from typing import Final
        from tpy import int32
        from mac import keep, reset, share
        VAL: Final[int32] = 7
        @reset
        @share
        @keep
        class P:
            x: int32 = 0
            y: int32 = VAL
    """)
    compiler.compile()
    placed = _default_of(compiler, "C", "x")
    assert placed.default_referent.module_var == ("dep", "VAL")


def test_name_changed_and_put_back_means_what_it_did(tmp_path):
    """A name renamed in `dep` after a copy of it was set on another field,
    and named as written again in `main`: the same name of the same default
    throughout, dep's `VAL`."""
    compiler = _compiler(tmp_path, """\
        import dep
        from typing import Final
        from tpy import int32
        from mac import restore
        VAL: Final[int32] = 100
        @restore
        class C:
            x: int32
    """, """\
        @class_macro
        def rename(cls):
            x, y = cls.fields
            e = x.default_expr
            y.set_default(ast.clone(e))
            KEPT.append(e)
            e.name = "OTHER"

        @class_macro
        def restore(cls):
            KEPT[0].name = "VAL"
            cls.fields[0].set_default(KEPT[0])
    """, dep="""\
        from typing import Final
        from tpy import int32
        from mac import rename
        VAL: Final[int32] = 7
        OTHER: Final[int32] = 8
        @rename
        class P:
            x: int32 = VAL
            y: int32 = 0
    """)
    compiler.compile()
    placed = _default_of(compiler, "C", "x")
    assert placed.default_referent.module_var == ("dep", "VAL")


@pytest.mark.parametrize("between", [0, 1, 3])
def test_kept_inherited_default_set_back_is_no_change(tmp_path, between):
    """However many macros of the parent ran after the one that kept it."""
    compiler = _compiler(tmp_path, f"""\
        from tpy import int32
        from mac import keep, noop, same
        {"@noop" if between else ""}
        {"@noop" if between > 1 else ""}
        {"@noop" if between > 2 else ""}
        @keep
        class P:
            x: int32 = 1 + 2
        @same
        class C(P):
            y: int32 = 4
    """, """\
        @class_macro
        def keep(cls):
            KEPT.append(cls.fields[0].default_expr)

        @class_macro
        def noop(cls):
            pass

        @class_macro
        def same(cls):
            cls.get_parent_fields()[0].set_default(KEPT[0])
    """)
    compiler.compile()


@pytest.mark.parametrize("keep", ["{}", "ast.clone({})"])
@pytest.mark.parametrize("edit", ["args[0] = ast.int_lit(9)",
                                  "args[0].value = 9"])
def test_outdated_inherited_default_set_is_refused(tmp_path, keep, edit):
    """The kept default still names what the field's does, with another
    value in it: setting it is a change."""
    message, line = _refusal(tmp_path, """\
        from tpy import int32
        from mac import edit, keep, restore
        @edit
        @keep
        class P:
            x: int32 = int32(7)
        @restore
        class C(P):
            pass
    """, f"""\
        @class_macro
        def keep(cls):
            KEPT.append({keep.format("cls.fields[0].default_expr")})

        @class_macro
        def edit(cls):
            cls.fields[0].default_expr.{edit}

        @class_macro
        def restore(cls):
            cls.get_parent_fields()[0].set_default(KEPT[0])
    """)
    assert message == (
        "macro 'restore' cannot set the default of inherited field 'x' of "
        "'C'; redeclare 'x' on 'C' with that default")
    assert line == 8


def test_kept_default_never_means_what_a_macro_changed_it_to(tmp_path):
    """The name edited in the field is the field's, not the kept copy's. The
    kept one means dep's `VAL`."""
    compiler = _compiler(tmp_path, """\
        import dep
        from typing import Final
        from tpy import int32
        from mac import place
        VAL: Final[int32] = 100
        @place
        class C:
            x: int32
    """, textwrap.dedent(_KEEP) + textwrap.dedent("""
        @class_macro
        def rename(cls):
            cls.fields[0].default_expr.name = "OTHER"
    """), dep="""\
        from typing import Final
        from tpy import int32
        from mac import keep, rename
        VAL: Final[int32] = 7
        OTHER: Final[int32] = 8
        @rename
        @keep
        class P:
            x: int32 = VAL
    """)
    compiler.compile()
    placed = _default_of(compiler, "C", "x")
    assert placed.default_referent.module_var == ("dep", "VAL")


_MOVE = """\
    @class_macro
    def keep(cls):
        KEPT.append(cls.fields[0].default_expr)

    @class_macro
    def clear(cls):
        cls.fields[0].clear_default()

    @class_macro
    def place(cls):
        for f in cls.fields:
            f.set_default(KEPT[0])

    @class_macro
    def attach(cls):
        cls.fields[0].set_default(cls.get_parent_fields()[0].default_expr)

    @class_macro
    def make(cls):
        cls.fields[0].set_default(ast.method_call(ast.name("m"), "Item", []),
                                  is_factory=True)

    @class_macro
    def as_parameter(cls):
        cls.add_method(ast.function(
            "f", [("p", cls.fields[0].type.raw_type)], types.int32,
            [ast.return_(ast.int_lit(0))], is_method=True, defaults=[KEPT[-1]]))
"""


@pytest.mark.parametrize("head,default,message", [
    # `VAL`, `Missing` and `nope` all name something in main.
    ("P[VAL: int]", "VAL", "'VAL' is a type parameter of 'P' here"),
    ("P", "Missing(7)", "Unknown function or type: 'Missing'"),
    ("P", "nope.int32(7)", "Undefined variable: 'nope'"),
])
def test_name_refused_at_home_is_blamed_on_the_placing_field(
        tmp_path, head, default, message):
    found, line = _refusal(tmp_path, """\
        import tpy as nope
        from typing import Final
        from tpy import int32 as Missing
        from tpy import int32
        import dep
        from mac import place
        VAL: Final[int32] = 100
        @place
        class C:
            y: int32
    """, _MOVE, dep=f"""\
        from tpy import int32
        from mac import clear, keep



        # Far below the placing field's line.





        @clear
        @keep
        class {head}:
            x: int32 = {default}
    """)
    assert found.startswith(message) and line == 10


def _import_reads(compiler: Compiler) -> list[tuple[str, int]]:
    """Where the compile warned that CPython cannot read a default."""
    return [(name, d.loc.line) for name, m in compiler.modules.items()
            if m.analyzer is not None for d in m.analyzer.diagnostics
            if d.message.startswith("CPython cannot import this")]


def test_import_time_read_of_a_moved_default_is_warned_once(tmp_path):
    """At the line it is written on, however often it is placed."""
    compiler = _compiler(tmp_path, """\
        import early
        from late import P
        from mac import place
        @place
        class C:
            x: early.Tone
            y: early.Tone
    """, _MOVE, early="""\
        import late
        from enum import Enum
        class Tone(Enum):
            RED = 7
    """, late="""\
        from mac import keep
        import early
        @keep
        class P:
            color: "early.Tone" = early.Tone.RED
        class Unrelated:
            a: int = 0
            b: int = 0
    """)
    compiler.compile()
    assert _import_reads(compiler) == [("late", 5)]


def test_parents_default_is_read_in_the_parents_module(tmp_path):
    """`m.Item()` of `dep`, whose `m` is `item`; in `child`, which is handed
    it, `m` is a module still being imported."""
    compiler = _compiler(tmp_path, """\
        import peer
        import child
    """, _MOVE, peer="""\
        import child
        class Item:
            pass
    """, item="""\
        class Item:
            pass
    """, dep="""\
        import item as m
        from mac import make
        @make
        class P:
            x: m.Item
    """, child="""\
        import peer as m
        from dep import P
        from item import Item
        from mac import attach
        @attach
        class C(P):
            y: Item
    """)
    compiler.compile()
    assert _import_reads(compiler) == []


_PAIR = """\
    from dataclasses import dataclass
    from typing import Final
    from tpy import ValueType, int32
    from mac import as_parameter, keep
    {before}
    @dataclass
    class Pair(ValueType):
        a: int32 = 0
    {at}
    class P:
        x: Pair = Pair(VAL)
    {after}
"""


def test_binding_order_of_a_moved_default_is_its_homes(tmp_path):
    """A parameter's default placed above this module's `VAL`, and above the
    line dep binds its own on; and one whose own module binds it too late."""
    value = "VAL: Final[int32] = 7"
    # A field's default must be a constant: `clear` takes it away.
    above = [f"above_{i} = 0" for i in range(4)]
    dep = _PAIR.format(before="\n    ".join(["from mac import clear", *above, value]),
                       at="@clear\n    @keep", after="")
    _compiler(tmp_path, """\
        import dep
        from mac import as_parameter, clear, keep, place
        @as_parameter
        @clear
        @keep
        @place
        class C:
            y: dep.Pair
        from typing import Final
        from tpy import int32









        VAL: Final[int32] = 100
    """, _MOVE, dep=dep).compile()
    late = {"before": "from mac import clear", "after": value}
    message, line = _refusal(tmp_path, _PAIR.format(
        at="@as_parameter\n    @clear\n    @keep", **late), _MOVE)
    assert "'VAL' is bound by the assignment only after the def, on line 14" in message
    assert line == 12
    # The line of the binding is said to be dep's.
    message, line = _refusal(tmp_path, """\
        import dep
        from mac import as_parameter
        @as_parameter
        class C:
            y: dep.Pair
    """, _MOVE, dep=_PAIR.format(at="@clear\n    @keep", **late))
    assert ("'VAL' is bound by the assignment only after the default in module "
            "'dep', on line 13;") in message
    assert line == 4


@pytest.mark.parametrize("edit", [
    'd.args[0].name = "LATER"', 'd.args[0] = ast.name("LATER")'])
def test_changed_name_of_a_parameter_default_is_read_at_the_new_def(
        tmp_path, edit):
    """`LATER` is bound after the class the method is added to."""
    message, line = _refusal(tmp_path, """\
        import dep
        from typing import Final
        from tpy import int32
        from mac import rename
        @rename
        class C:
            y: dep.Pair
        LATER: Final[int32] = 100
    """, _MOVE + f"""
    @class_macro
    def rename(cls):
        d = KEPT[-1]
        {edit}
        cls.add_method(ast.function(
            "f", [("p", cls.fields[0].type.raw_type)], types.int32,
            [ast.return_(ast.int_lit(0))], is_method=True, defaults=[d]))
""", dep=_PAIR.format(before="from mac import clear\n    VAL: Final[int32] = 7",
                      at="@clear\n    @keep", after=""))
    assert message.startswith("Default value of parameter 'p' of 'C.f' reads "
                              "'LATER'; 'LATER' is bound by the assignment only "
                              "after the def, on line 8;")
    assert line == 6


def test_factory_calling_its_class_bodys_method_is_refused(tmp_path):
    """Not the module's function of that name."""
    message, line = _refusal(tmp_path, """\
        from dataclasses import dataclass
        from tpy import int32
        from mac import as_parameter, built, clear, keep
        @dataclass
        class Item:
            v: int32 = 0
        def size() -> int32:
            return 100
        @as_parameter
        @clear
        @keep
        @built
        class Template:
            @staticmethod
            def size() -> int32:
                return 7
            x: Item
    """, _MOVE + """
    @class_macro
    def built(cls):
        cls.fields[0].set_default(ast.quote_expr("Item(size())"), is_factory=True)
""")
    assert "the class body binds 'size' to a method" in message
    assert line == 13


@pytest.mark.parametrize("callee,message", [
    ("K.nope()", "class 'K' has no attribute 'nope'"),
    ("Tone.nope()", "Enum type 'Tone' has no method 'nope'")])
def test_missing_method_a_factory_calls_is_named(tmp_path, callee, message):
    found, line = _refusal(tmp_path, """\
        from dataclasses import dataclass
        from enum import Enum
        from tpy import int32
        from mac import built
        @dataclass
        class Item:
            v: int32 = 0
        class K:
            pass
        class Tone(Enum):
            RED = 1
        @dataclass
        @built
        class C:
            x: Item
    """, f"""\
        @class_macro
        def built(cls):
            cls.fields[0].set_default(ast.quote_expr("Item({callee})"), is_factory=True)
    """)
    assert found == message
    assert line == 15


def test_quoted_name_of_a_parameter_default_is_read_at_the_new_def(tmp_path):
    """The line the quote gives `LIM` is no line of the module."""
    _compiler(tmp_path, """\
        import dep
        from typing import Final
        from tpy import int32
        from mac import quoted
        LIM: Final[int32] = 13
        @quoted
        class C:
            y: dep.Pair
    """, _MOVE + """
    @class_macro
    def quoted(cls):
        d = KEPT[-1]
        d.args[0] = ast.quote_expr("LIM")
        cls.add_method(ast.function(
            "f", [("p", cls.fields[0].type.raw_type)], types.int32,
            [ast.return_(ast.int_lit(0))], is_method=True, defaults=[d]))
""", dep=_PAIR.format(before="from mac import clear\n    VAL: Final[int32] = 7",
                      at="@clear\n    @keep", after="")).compile()


def test_quoted_call_in_a_parameter_default_is_read_at_the_new_def(tmp_path):
    """`size` is the class's own method there, not the module's function."""
    message, line = _refusal(tmp_path, """\
        from dataclasses import dataclass
        from tpy import int32
        from mac import called, clear, factory, keep
        @dataclass
        class Item:
            v: int32 = 0
        def size() -> int32:
            return 100
        @clear
        @keep
        @factory
        class Template:
            x: Item = Item(7)
        @called
        class C:
            y: Item
            @staticmethod
            def size() -> int32:
                return 7
    """, _MOVE + """
    @class_macro
    def factory(cls):
        cls.fields[0].set_default(cls.fields[0].default_expr, is_factory=True)

    @class_macro
    def called(cls):
        d = KEPT[-1]
        d.args[0] = ast.quote_expr("size()")
        cls.add_method(ast.function(
            "f", [("p", cls.fields[0].type.raw_type)], types.int32,
            [ast.return_(ast.int_lit(0))], is_method=True, defaults=[d]))
""")
    assert "Default parameter value calls 'size'" in message
    assert line == 15


@pytest.mark.parametrize("imported", [
    "from os import path", "import os.path as path"])
def test_default_reads_no_package_its_module_does_not_bind(tmp_path, imported):
    """Only `import os.path` binds `os`."""
    program = """\
        {}
        def f(t: str = os.sep) -> str:
            return t
    """
    message, line = _refusal(tmp_path, program.format(imported), "")
    assert "'os.sep' is not a resolvable enum member" in message
    assert line == 2
    _compiler(tmp_path, program.format("import os.path"), "").compile()


def test_explicit_type_argument_of_a_moved_call_is_checked(tmp_path):
    """A module's function is called as one imported by name is."""
    message, line = _refusal(tmp_path, """\
        import dep
        from mac import place
        @place
        class C:
            y: dep.Item
    """, _MOVE + """
    @class_macro
    def build(cls):
        made = ast.method_call(ast.name("m"), "make", [ast.int_lit(7)],
                               type_args=[types.str])
        cls.fields[0].set_default(ast.call("Item", [made]), is_factory=True)
""", lib="""\
        from tpy import int32
        def make[T](v: T) -> int32:
            return 7
    """, dep="""\
        from dataclasses import dataclass
        from tpy import int32
        import lib as m
        from mac import build, clear, keep
        @dataclass
        class Item:
            v: int32 = 0
        @clear
        @keep
        @build
        class P:
            x: Item
    """)
    assert message == "Type mismatch in argument 'v': expected str, got int"
    assert line == 5


@pytest.mark.parametrize("default,message", [
    ("Missing", "Default parameter value 'Missing' must be a module-level"),
    ("count", "Default parameter value reads 'count', which is not Final"),
    ("NAME", "Type mismatch in parameter 'p': expected int32"),
    ('"a"', "Type mismatch in parameter 'p': expected int32"),
    ("make()", "Default parameter value calls 'make'"),
])
def test_refused_parameter_default_is_blamed_on_the_class_taking_it(
        tmp_path, default, message):
    """Where the macro adds the method, not on the line the default has in
    its own module."""
    found, line = _refusal(tmp_path, """\
        import dep
        from mac import as_int_parameter
        Missing = 1
        @as_int_parameter
        class C:
            pass
    """, _MOVE + """
    @class_macro
    def as_int_parameter(cls):
        cls.add_method(ast.function("f", [("p", types.int32)], types.int32,
                                    [ast.return_(ast.name("p"))],
                                    is_method=True, defaults=[KEPT[-1]]))
""", dep=f"""\
        from typing import Final
        from tpy import int32
        from mac import clear, keep
        count: int32 = 7
        NAME: Final[str] = "a"
        def make() -> int32:
            return 7
        @clear
        @keep
        class P:
            x: int32 = {default}
    """)
    assert found.startswith(message) and line == 5


def test_refused_parameter_default_a_macro_built_has_a_line(tmp_path):
    message, line = _refusal(tmp_path, """\
        from mac import add
        @add
        class C:
            pass
    """, """\
        @class_macro
        def add(cls):
            cls.add_method(ast.function("f", [("p", types.int32)], types.int32,
                                        [ast.return_(ast.name("p"))],
                                        is_method=True, defaults=[ast.name("nope")]))
    """)
    assert "'nope' must be a module-level Final" in message and line == 3


def test_generated_init_shares_the_judgment_of_its_fields(tmp_path):
    """Its defaults are the class's and its parent's still."""
    compiler = _compiler(tmp_path, """\
        from dataclasses import dataclass
        from tpy import int32
        @dataclass
        class P:
            x: int32 = 1 + 2
        @dataclass
        class C(P):
            y: int32 = 4
    """, "")
    compiler.compile()
    parent, child = compiler.modules["main"].ast.records
    init = next(m for m in child.methods if m.name == "__init__")
    assert [d.default_decl for d in init.defaults] == [
        r.fields[0].default_expr.default_decl for r in (parent, child)]


def test_default_written_on_a_nested_def_keeps_its_line(tmp_path):
    """In a body a function macro hands back; one the macro puts there is
    blamed on the function."""
    main = """\
        from tpy import int32
        from mac import keep, {macro}
        @keep
        class K:
            x: str = "a"
        @{macro}
        def f() -> int32:
            def g(a: int32,
                  b: int32 = {default}) -> int32:
                return a + b
            return g(1)
    """
    mac = _KEEP + """
    @function_macro
    def same(ctx):
        ctx.body[:] = list(ctx.body)

    @function_macro
    def swap(ctx):
        ctx.body[0].func.defaults[1] = KEPT[0]
"""
    _, line = _refusal(tmp_path, main.format(macro="same", default="nope"), mac)
    assert line == 9
    _, line = _refusal(tmp_path, main.format(macro="swap", default="5"), mac)
    assert line == 7


def test_default_read_back_from_a_body_means_what_it_did(tmp_path):
    """A name of dep's, placed in a function of `mid` and kept from there."""
    compiler = _compiler(tmp_path, """\
        import mid
        from tpy import int32
        from mac import place
        @place
        class C:
            x: int32 = 0
    """, _MOVE + """
    @function_macro
    def paste(ctx):
        ctx.body[:] = [ast.return_(KEPT[0])]

    @function_macro
    def grab(ctx):
        KEPT[0] = ctx.body[0].value
""", mid="""\
        import dep
        from typing import Final
        from tpy import int32
        from mac import grab, paste
        VAL: Final[int32] = 60
        @grab
        @paste
        def f() -> int32:
            return 0
    """, dep="""\
        from typing import Final
        from tpy import int32
        from mac import keep
        VAL: Final[int32] = 7
        @keep
        class P:
            x: int32 = VAL
    """)
    compiler.compile()
    placed = _default_of(compiler, "C", "x")
    assert placed.default_referent.module_var == ("dep", "VAL")


def test_same_spelling_is_no_inherited_default(tmp_path):
    """A new `VAL` is this module's, the parent's is dep's."""
    message, _ = _refusal(tmp_path, """\
        from typing import Final
        from tpy import int32
        from dep import P
        from mac import respell
        VAL: Final[int32] = 100
        @respell
        class C(P):
            pass
    """, """\
        @class_macro
        def respell(cls):
            cls.get_parent_fields()[0].set_default(ast.name("VAL"))
    """, dep="""\
        from typing import Final
        from tpy import int32
        VAL: Final[int32] = 7
        class P:
            x: int32 = VAL
    """)
    assert "cannot set the default of inherited field 'x' of 'C'" in message


def test_match_args_are_read_back(tmp_path):
    _compiler(tmp_path, """\
        from tpy import int32
        from mac import setup
        @setup
        class C:
            x: int32 = 7
    """, """\
        @class_macro
        def setup(cls):
            assert cls.get_match_args() is None
            cls.set_match_args(["x"])
            assert cls.get_match_args() == ("x",)
    """).compile()


@pytest.mark.parametrize("how,value", [
    # The edit of a default already set counts: it is taken as the callback
    # returns; an assignment to the view's attribute sets nothing.
    ("e = ast.int_lit(1); f.set_default(e); e.value = 5", 5),
    ("f.default_expr = ast.int_lit(5)", 17),
    # A view outlives its callback, and sets nothing then.
    ("KEPT.append(f); cls.defer_until_macros_complete("
     "lambda c: KEPT[0].set_default(ast.int_lit(5)))", 17),
    ("KEPT.append(f); cls.defer_until_macros_complete("
     "lambda c: c.fields[0].set_default(KEPT[0].default_expr))", 17),
])
def test_what_a_field_view_sets(tmp_path, how, value):
    compiler = _compiler(tmp_path, """\
        from tpy import int32
        from mac import change
        @change
        class A:
            x: int32 = 17
    """, f"""\
        @class_macro
        def change(cls):
            f = cls.fields[0]
            {how}
    """)
    compiler.compile()
    assert _default_of(compiler, "A", "x").value == value


def test_generated_name_leads_a_copy_nowhere():
    """A generated name refers to its module's names, as many as there are:
    a copy keeps it and does not walk them."""
    name = NameAllocator().token("b", "v")
    walked: set[int] = set()
    nodes.seed_identity([name], {}, nodes._shared_with_copy, walked)
    assert len(walked) == 1
    assert nodes.fresh_copy(TpyName(name)).name is name


# -- refusals -----------------------------------------------------------------

def _refusal(tmp_path: Path, main: str, mac: str,
             **modules: str) -> tuple[str, int]:
    with pytest.raises(SemanticError) as err:
        _compiler(tmp_path, main, mac, **modules).compile()
    return str(err.value), err.value.loc.line


_CLOSED = {
    # kind: macro module, program, the macro named, the subject, the line.
    "class": ("""\
        @class_macro
        def first(cls):
            KEPT.append(cls)

        @class_macro
        def second(cls):
            KEPT[0].is_frozen = True
    """, """\
        from mac import first, second
        @first
        class A:
            pass
        @second
        class B:
            pass
    """, "second", "A", 6),
    # The eager callback's `cls` in a deferred one, which has its own.
    "class deferred": ("""\
        @class_macro
        def first(cls):
            cls.defer_until_macros_complete(lambda c: cls.fields)
    """, """\
        from mac import first
        @first
        class A:
            pass
    """, "first", "A", 3),
    "function": ("""\
        @function_macro
        def first(ctx):
            KEPT.append(ctx)

        @function_macro
        def second(ctx):
            KEPT[0].body
    """, """\
        from mac import first, second
        @first
        def a() -> None:
            pass
        @second
        def b() -> None:
            pass
    """, "second", "a", 6),
    # A method kept from the context, not the context itself.
    "function method": ("""\
        @function_macro
        def first(ctx):
            KEPT.append(ctx.resolve_type)

        @function_macro
        def second(ctx):
            KEPT[0]("bool")
    """, """\
        from mac import first, second
        @first
        def a() -> None:
            pass
        @second
        def b() -> None:
            pass
    """, "second", "a", 6),
}


@pytest.mark.parametrize("shape", sorted(_CLOSED))
def test_context_used_after_its_callback_is_refused(tmp_path, shape):
    mac, main, macro, subject, line = _CLOSED[shape]
    kind = shape.split()[0]
    assert _refusal(tmp_path, main, mac) == (
        f"macro '{macro}' uses the {kind} context of '{subject}' after its "
        f"callback returned; use the context passed to this callback", line)


@pytest.mark.parametrize("kept", ["ctx.function", "ctx.method"])
def test_resolver_method_kept_after_its_callback_is_refused(tmp_path, kept):
    """The refusal arrives inside the wrapper a resolver's errors take."""
    use = "KEPT[0]('f')" if kept == "ctx.function" else "KEPT[0]('f', receiver=0)"
    message, line = _refusal(tmp_path, """\
        from tpy import int32
        from mac import pick
        def f(x: int32) -> int32:
            return x
        def main() -> None:
            print(pick(1))
            print(pick(2))
        main()
    """, f"""\
        @resolver_macro
        def pick(ctx, x):
            KEPT.append({kept})
            return {use} if len(KEPT) > 1 else ctx.function('f')
    """)
    assert message == (
        "resolver macro 'mac.pick' failed: macro 'pick' uses the resolver "
        "context of 'pick' after its callback returned; use the context "
        "passed to this callback")
    assert line == 7


@pytest.mark.parametrize("change,verb,how", [
    ("f.clear_default()", "clear", "without a default"),
    ("f.set_default(ast.int_lit(1))", "set", "with that default"),
    ("f.set_default(f.default_expr, is_factory=True)", "set",
     "with that default")])
def test_change_of_an_inherited_default_is_refused(tmp_path, change, verb, how):
    message, line = _refusal(tmp_path, """\
        from dataclasses import dataclass
        from tpy import int32
        from mac import adjust
        @dataclass
        class P:
            x: int32 = 17
        @adjust
        class C(P):
            pass
    """, f"""\
        @class_macro
        def adjust(cls):
            f = cls.get_parent_fields()[0]
            {change}
    """)
    assert message == (
        f"macro 'adjust' cannot {verb} the default of inherited field 'x' of "
        f"'C'; redeclare 'x' on 'C' {how}")
    assert line == 8


def test_edit_of_an_inherited_default_when_macros_are_done_is_refused(tmp_path):
    message, line = _refusal(tmp_path, """\
        from tpy import int32
        from mac import adjust
        class P:
            x: int32 = 17
        @adjust
        class C(P):
            pass
    """, """\
        @class_macro
        def adjust(cls):
            def later(c):
                c.get_parent_fields()[0].default_expr.value = 89
            cls.defer_until_macros_complete(later)
    """)
    assert message == (
        "macro 'adjust' cannot set the default of inherited field 'x' of "
        "'C'; redeclare 'x' on 'C' with that default")
    assert line == 6


def test_call_macro_clearing_a_default_is_refused(tmp_path):
    assert _refusal(tmp_path, """\
        from tpy import int32
        from dataclasses import dataclass
        from mac import drop
        @dataclass
        class P:
            x: int32 = 17
        print(drop())
    """, """\
        @call_macro
        def drop(ctx):
            ctx.get_record_fields("P")[0].clear_default()
            return ast.int_lit(0)
    """) == ("macro 'drop' cannot clear the default of field 'x' of 'P': a "
             "call macro reads fields and cannot change the class", 7)


def test_call_macro_setting_an_edited_default_is_refused(tmp_path):
    """An edited clone set on the field; the edit of its own copy is the
    macro's way to place a changed default."""
    assert _refusal(tmp_path, """\
        from tpy import int32
        from dataclasses import dataclass
        from mac import reset
        @dataclass
        class P:
            x: int32 = 17
        print(reset())
    """, """\
        @call_macro
        def reset(ctx):
            f = ctx.get_record_fields("P")[0]
            value = ast.clone(f.default_expr)
            value.value = 89
            f.set_default(value)
            return value
    """) == ("macro 'reset' cannot set the default of field 'x' of 'P': a "
             "call macro reads fields and cannot change the class", 7)


_OWN_ATTRIBUTE = {
    "class": ("@class_macro\ndef mark(cls):\n    cls.fields[0].default_expr.note = 1",
              "@mark\nclass C:\n    x: int32 = 7", 4),
    "part of an inherited default": (
        "@class_macro\ndef mark(cls):\n"
        "    cls.get_parent_fields()[0].default_expr.args[0].note = 1",
        "class P:\n    x: int32 = int32(7)\n@mark\nclass C(P):\n    pass", 6),
    "deferred": ("@class_macro\ndef mark(cls):\n    def later(c):\n"
                 "        c.fields[0].default_expr.note = 1\n"
                 "    cls.defer_until_macros_complete(later)",
                 "@mark\nclass C:\n    x: int32 = 7", 4),
    "built": ("@class_macro\ndef mark(cls):\n    ast.int_lit(1).note = 1",
              "@mark\nclass C:\n    x: int32 = 7", 4),
    "clone": ("@call_macro\ndef mark(ctx, x):\n    ast.clone(x.expr).note = 1\n"
              "    return x.expr", "print(mark(1))", 3),
    "call": ("@call_macro\ndef mark(ctx, x):\n    x.expr.note = 1\n"
             "    return x.expr", "print(mark(1))", 3),
    "resolver": ("@resolver_macro\ndef mark(ctx, x):\n    x.expr.note = 1\n"
                 "    return ctx.function('f')",
                 "def f(x: int32) -> int32:\n    return x\nprint(mark(1))", 5),
    "builder": ("@builder_macro\nclass mark:\n    def __init__(self, ctx, args):\n"
                "        args.positional[0].expr.note = 1",
                "def f() -> None:\n    m = mark(1)\nf()", 4),
    "function": ("@function_macro\ndef mark(ctx):\n    ctx.body[0].note = 1",
                 "@mark\ndef f() -> int32:\n    return 1", 4),
    # A field helper is named itself, not the class macro it runs for.
    "field helper": ("def mark(*, v):\n    v.note = 1\n    return v\n\n"
                     "@class_macro\ndef other(cls):\n    pass",
                     "from mac import other\n@other\nclass C:\n"
                     "    x: int32 = mark(v=int32(7))", 6),
}


@pytest.mark.parametrize("kind", sorted(_OWN_ATTRIBUTE))
def test_attribute_of_a_macro_is_refused(tmp_path, kind):
    """In every macro kind, on whatever node the macro holds."""
    mac, main, line = _OWN_ATTRIBUTE[kind]
    message, at = _refusal(
        tmp_path, "from tpy import int32\nfrom mac import mark\n" + main, mac)
    assert re.search(r"macro '(mac\.)?mark' sets 'note', "
                     r"which is no field of ", message)
    assert at == line


@pytest.mark.parametrize("node, kind", [
    ("ast.quote_fun('def g() -> int32:\\n    return 1')", "Function"),
    ("ctx.body[0].handlers[0]", "ExceptHandler"),
    ("ctx.body[1].items[0]", "WithItem"),
    ("ctx.body[2].cases[0]", "MatchCase"),
    ("ctx.body[2].cases[0].pattern", "LiteralPattern")])
def test_attribute_on_a_node_that_is_no_statement_or_expression_is_refused(
        tmp_path, node, kind):
    """Each of these has a base class of its own."""
    assert _refusal(tmp_path, """\
        from tpy import int32
        from mac import mark
        @mark
        def f(x: int32) -> int32:
            try:
                x = 1
            except ValueError:
                x = 2
            with open("a") as h:
                pass
            match x:
                case 1:
                    x = 3
            return x
    """, f"""\
        @function_macro
        def mark(ctx):
            {node}.note = 1
    """)[0] == (f"macro 'mark' sets 'note', which is no field of {kind}; keep "
                "a macro's own data in its module")


@pytest.mark.parametrize("node", [
    "ast.int_lit(9)", "ast.call('int32', [ast.int_lit(9)])"])
def test_attribute_set_while_a_macro_module_is_imported_is_refused(
        tmp_path, node):
    with pytest.raises(RuntimeError, match=(
            r"^Error executing macro module 'mac' .*: macro 'mac' sets "
            r"'note', which is no field of ")):
        _compiler(tmp_path, "from mac import mark", f"""\
            KEPT.append({node})
            KEPT[0].note = 1

            @class_macro
            def mark(cls):
                pass
        """).compile()


def test_changed_default_is_blamed_on_the_field_it_is_set_on(tmp_path):
    """A name the macro changed inside another field's default, and one in
    a field's own default, which keeps the line it is written on."""
    assert _refusal(tmp_path, """\
        from typing import Final
        from tpy import int32
        from mac import adjust
        VAL: Final[int32] = 7
        @adjust
        class C:
            source: int32 = int32(VAL)
            dest: int32 = 0
    """, """\
        @class_macro
        def adjust(cls):
            e = ast.clone(cls.fields[0].default_expr)
            e.args[0].name = "MISSING"
            cls.fields[1].set_default(e)
    """)[1] == 8
    assert _refusal(tmp_path, """\
        from tpy import int32
        from mac import adjust
        @adjust
        class C:
            own: int32 = int32(
                MISSING)
    """, """\
        @class_macro
        def adjust(cls):
            cls.fields[0].default_expr.func = ast.name("int32")
    """)[1] == 6
    # The default itself is the field's, also when it keeps its node.
    assert _refusal(tmp_path, """\
        from tpy import int32
        from mac import adjust
        @adjust
        class C:
            own: int32 = (
                int32(1))
    """, """\
        @class_macro
        def adjust(cls):
            cls.fields[0].default_expr.func = ast.name("nope")
    """)[1] == 5
    # A name changed in it and set back by a later macro stands where it was
    # written.
    message, line = _refusal(tmp_path, """\
        from typing import Final
        from tpy import int32
        from mac import again, edit
        VAL: Final[int32] = 7
        @again
        @edit
        class C:
            own: int32 = int32(
                VAL)
    """, """\
        @class_macro
        def edit(cls):
            KEPT.append(cls.fields[0].default_expr)
            KEPT[0].args[0].name = "MISSING"

        @class_macro
        def again(cls):
            cls.fields[0].set_default(KEPT[0])
    """)
    assert message.startswith("Default field value 'MISSING'") and line == 9


def test_closed_context_in_a_field_helper_is_refused_at_the_field(tmp_path):
    assert _refusal(tmp_path, """\
        from tpy import int32
        from mac import bad_field, keep, use
        @keep
        class A:
            x: int32 = 1
        @use
        class B:
            y: int32 = bad_field()
    """, """\
        @class_macro
        def keep(cls):
            KEPT.append(cls)

        def bad_field():
            KEPT[0].fields

        @class_macro
        def use(cls):
            pass
    """) == ("macro 'bad_field' uses the class context of 'A' after its callback "
             "returned; use the context passed to this callback", 8)


@pytest.mark.parametrize("second,message", [
    ("KEPT[0].function('tag')",
     "resolver macro 'mac.pick' failed: macro 'pick' uses the resolver "
     "context of 'pick' after its callback returned"),
    ("setattr(x.expr, 'note', 1)",
     "resolver macro 'mac.pick' failed: macro 'pick' sets 'note', which is "
     "no field of Name"),
    # Any other failure of the second run is a changed choice.
    ("1 / 0", "'pick()' chose tag for 'n' as int32, but 'n' is int")])
def test_failure_of_a_resolvers_second_run(tmp_path, second, message):
    """The resolver runs again once `n` settles as an int."""
    found, line = _refusal(tmp_path, """\
        from mac import pick
        def tag(x: int) -> int:
            return x
        def big() -> int:
            return 5
        def main() -> None:
            n = 1
            print(pick(n))
            n = big()
        main()
    """, f"""\
        @resolver_macro
        def pick(ctx, x):
            KEPT.append(ctx)
            return {second} if len(KEPT) > 1 else ctx.function("tag")
    """)
    assert found.startswith(message) and line == 8


def test_factory_taken_off_another_fields_default_is_refused(tmp_path):
    message, line = _refusal(tmp_path, """\
        from dataclasses import dataclass, field
        from mac import share
        class Item:
            pass
        @share
        @dataclass
        class Pair:
            b: Item
            a: Item = field(default_factory=Item)
    """, """\
        @class_macro
        def share(cls):
            b, a = cls.fields
            b.set_default(a.default_expr, is_factory=False)
    """)
    assert message.startswith("Default field value must be a constant expression")
    assert line == 8


def test_minus_zero_is_a_change_of_an_inherited_default(tmp_path):
    message, _ = _refusal(tmp_path, """\
        from mac import adjust
        class P:
            x: float = 0.0
        @adjust
        class C(P):
            pass
    """, """\
        @class_macro
        def adjust(cls):
            cls.get_parent_fields()[0].default_expr.value = -0.0
    """)
    assert message.startswith("macro 'adjust' cannot set the default of")


@pytest.mark.parametrize("flags,line", [((True, False), 10), ((False, True), 9)])
def test_factory_flag_is_the_fields_own(tmp_path, flags, line):
    """One expression set on two fields: the field it is no factory on is
    refused at its own line, whichever was set last."""
    message, at = _refusal(tmp_path, """\
        from tpy import int32
        from mac import share
        class Item:
            v: int32
            def __init__(self) -> None:
                self.v = 1
        @share
        class Pair:
            a: Item
            b: Item
    """, f"""\
        @class_macro
        def share(cls):
            d = ast.call("Item", [])
            for f, flag in zip(cls.fields, {flags}):
                f.set_default(d, is_factory=flag)
    """)
    assert message.startswith("Default field value must be a constant expression")
    assert at == line


# -- what a resolver is shown -------------------------------------------------

@pytest.mark.parametrize("operand", ["inner(1)", "helped()",
                                     "boom() if mode else 1"])
def test_resolver_is_shown_no_site_of_an_operand(tmp_path, operand):
    """An inner resolver call, an emitted helper's and one whose macro failed
    carry what the expander found there: an edit through it would reach the
    program. A resolver shown it picks a function that does not exist."""
    _compiler(tmp_path, f"""\
        from mac import boom, helped, inner, outer
        def tag(x: int) -> int:
            return x
        def main() -> None:
            mode = False
            print(outer({operand}), mode)
        main()
    """, """\
        @call_macro
        def boom(ctx):
            ctx.error("boom")

        @call_macro
        def helped(ctx):
            h = ctx.emit_function("six", [], types.int32,
                                  [ast.return_(ast.int_lit(6))])
            return ast.call(h, [])

        @resolver_macro
        def inner(ctx, x):
            return ctx.function("tag")

        @resolver_macro
        def outer(ctx, x):
            call = getattr(x.expr, "then_expr", x.expr)
            return ctx.function("tag" if call.site is None else "found")
    """).compile()


def test_resolver_operand_in_a_class_constant_reads_the_class_body(tmp_path):
    """`s` is the class's own string there, not the macro module the file
    imports under that name. A resolver shown `upper`'s expansion picks a
    function that does not exist."""
    _compiler(tmp_path, """\
        from typing import Final
        from tpy import int32, Own
        import mac as s
        from mac import pick
        class A:
            p: int32 = 1
        def text(x: str) -> Own[A]:
            return A()
        class C:
            s: Final[str] = "hello"
            X: Final[bool] = hasattr(pick(s.upper()), "p")
    """, """\
        @call_macro
        def upper(ctx):
            return ast.int_lit(6)

        @resolver_macro
        def pick(ctx, x):
            shown = type(x.expr).__name__
            return ctx.function("number" if shown == "TpyIntLiteral"
                                else "text")
    """).compile()


_KEEP_OPERAND = """\
    @call_macro
    def read_v(ctx):
        return ctx.caller_ref("V")

    @builder_macro
    class Plan:
        def __init__(self, ctx, args):
            pass

        @builder_terminal
        def save(self, ctx, args):
            KEPT.append(args.positional[0].expr)
            ctx.replace_call("zero", MacroArgs())
            return TypeInfo.from_tpy_type(types.int32)

    @class_macro
    def attach(cls):
        cls.add_method(ast.function(
            "read", [("n", cls.fields[0].type.raw_type)], types.int32,
            [ast.return_(ast.field_access(ast.name("n"), "v"))],
            is_staticmethod=True, defaults=[ast.call("Pair", [KEPT[-1]])]))
"""


def _kept_operand(operand: str) -> str:
    return textwrap.dedent(f"""\
        from typing import Final
        from tpy import int32
        from mac import Plan, read_v
        V: Final[int32] = 100
        def zero() -> int32:
            return 0
        def early() -> int32:
            b = Plan()
            a = b.save({operand})
            return a
    """)


@pytest.mark.parametrize("operand", ["V", "read_v()"])
def test_operand_a_builder_kept_is_a_default_of_the_def_it_is_placed_on(
        tmp_path, operand):
    """Its line, 9, is the other module's: `V` here is bound on line 12,
    before the class that reads it."""
    _compiler(tmp_path, """\
        from dataclasses import dataclass
        from typing import Final
        from tpy import int32, ValueType
        from prov import early
        from mac import attach

        @dataclass
        class Pair(ValueType):
            v: int32 = 0


        V: Final[int32] = 7
        @attach
        class C:
            sentinel: Pair
        print(C.read())
    """, _KEEP_OPERAND, prov=_kept_operand(operand)).compile()


def test_operand_a_builder_places_is_refused_at_its_own_line(tmp_path):
    """Not at the builder call that places it as a parameter's default."""
    message, line = _refusal(tmp_path, """\
        from tpy import int32
        from mac import Plan
        def main() -> None:
            b = Plan()
            b.keep(
                "text")
            a = b.place()
            print(a)
    """, """\
        @builder_macro
        class Plan:
            def __init__(self, ctx, args):
                pass

            @builder_method
            def keep(self, ctx, args):
                self.kept = args.positional[0].expr

            @builder_terminal
            def place(self, ctx, args):
                m = ast.function("value", [("n", types.int32)], types.int32,
                                 [ast.return_(ast.name("n"))],
                                 is_staticmethod=True, defaults=[self.kept])
                rec = ctx.emit_record(ctx.fresh_module_name("rec"), [], [m])
                f = ctx.fresh_module_name("read")
                ctx.emit_function(f, [], types.int32, [ast.return_(
                    ast.method_call(ast.name(rec.name), "value", []))])
                ctx.replace_call(f, MacroArgs())
                return TypeInfo.from_tpy_type(types.int32)
    """)
    assert (message, line) == (
        "Type mismatch in parameter 'n': expected int32, got str", 6)
