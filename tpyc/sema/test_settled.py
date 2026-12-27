"""Each literal's settled type (`settled`): recorded where sema decides its
slot, published as `TpyModule.settled_types`, read through `final_type`."""

import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from ..diagnostics import SemanticError
from ..facts import FactNotFinal
from ..parse import TpyExpr, TpyIntLiteral, TpyModule
from ..parse.nodes import (TpyBinOp, TpyBoolLiteral, TpyCall, TpyCoerce,
                           TpyIfExpr, TpyName, TpyTupleLiteral, TpyUnaryOp,
                           field_nodes)
from ..thir.testutil import _compile, _entry, count_calls, whole_stack
from ..identity_map import IdentityMap
from ..typesys import BIGINT, BOOL, FLOAT, INT8, INT32, INT64, TpyType
from . import settled as S
from .context import SemanticContext
from .landings import Boundary, boundary_of, param_boundary, peek_member


def _walk(module: TpyModule) -> IdentityMap:
    """Every node under the module's functions -> its parent."""
    parents: IdentityMap = IdentityMap()
    stack: list = [(f, None) for f in module.functions]
    while stack:
        n, parent = stack.pop()
        if n in parents:
            continue
        parents[n] = parent
        stack.extend((x, n) for _f, x in field_nodes(n))
    return parents


def _literals(module: TpyModule, value: int) -> list[TpyIntLiteral]:
    return [n for n in _walk(module).keys()
            if isinstance(n, TpyIntLiteral) and n.value == value]


def _one(module: TpyModule, value: int) -> TpyIntLiteral:
    found = {id(n): n for n in _literals(module, value)}
    assert len(found) == 1, (value, len(found))
    return next(iter(found.values()))


def _module(source: str) -> TpyModule:
    _compiler, modules = _compile(source)
    return _entry(modules).ast


def test_final_type_reads_each_slot() -> None:
    m = _module(
        "from tpy import int8, int64\n"
        "def f(x8: int8) -> int64:\n"
        "    y: int64 = 5\n"
        "    z = x8 + 6\n"
        "    print(z)\n"
        "    return y\n")
    assert S.final_type(m, _one(m, 5)) == INT64
    assert S.final_type(m, _one(m, 6)) == INT8


def test_disagreeing_boundaries_raise() -> None:
    m = _module(
        "from tpy import int8\n"
        "def f(a: int, k8: int8) -> bool:\n"
        "    return a < 6 < k8\n")
    six = _one(m, 6)
    with pytest.raises(S.SettledDisagree):
        S.final_type(m, six)
    op = next(e[0] for e in m.settled_types.by_source[six]
              if isinstance(e[0], TpyBinOp) and e[1] == ("right", None))
    # Read per boundary: each comparison's own other side.
    assert S.settled_at(m, six, boundary_of(op, "right")) == BIGINT
    op = next(e[0] for e in m.settled_types.by_source[six]
              if isinstance(e[0], TpyBinOp) and e[1] == ("left", None))
    assert S.settled_at(m, six, boundary_of(op, "left")) == INT8


def test_undecided_element_is_missing() -> None:
    m = _module(
        "from tpy import int8, int64\n"
        "def take(xs: list[int8 | int64]) -> int:\n"
        "    return len(xs)\n"
        "def f(n: int) -> int:\n"
        "    return take([22] * n)\n")
    with pytest.raises(S.SettledMissing):
        S.final_type(m, _one(m, 22))


def test_fold_part_raises_with_its_root() -> None:
    m = _module(
        "from tpy import int64\n"
        "def f() -> int64:\n"
        "    y = int64(2 ** 40)\n"
        "    return y\n")
    two = _one(m, 2)
    parents = _walk(m)
    with pytest.raises(S.SettledFolded) as caught:
        S.final_type(m, two, parents.get)
    assert isinstance(caught.value.root, TpyBinOp)
    assert S.final_type(m, caught.value.root) == INT64


def test_written_default_reads_its_landing() -> None:
    m = _module(
        "from tpy import int8\n"
        "def g(x: int8 = 5) -> int8:\n"
        "    return x\n"
        "def f() -> int8:\n"
        "    return g()\n")
    written = m.functions[0].defaults[0]
    assert S.final_type(m, written) == INT8


def test_read_before_publish_is_not_final() -> None:
    m = _module("x = 1\n")
    fresh = object.__new__(type(m))
    with pytest.raises(FactNotFinal):
        fresh.settled_types  # noqa: B018


def test_a_losing_overload_writes_nothing() -> None:
    m = _module(
        "from tpy import int8, int64, dispatch\n"
        "@dispatch\n"
        "def h(x: int8) -> int:\n"
        "    return 1\n"
        "@dispatch\n"
        "def h(x: str) -> int:\n"
        "    return 2\n"
        "def f() -> int:\n"
        "    return h(7)\n")
    entries = m.settled_types.by_source[_one(m, 7)]
    assert [str(e[3].type) for e in entries] == ["int8"]


def test_last_commit_wins() -> None:
    table: IdentityMap = IdentityMap()
    lit = TpyIntLiteral(3)
    S.merge_settled(table, IdentityMap([(lit, {("v", None): {
        (): S.Settled(lit, INT8, "A", S.Kind.CHECK)}})]))
    S.merge_settled(table, IdentityMap([(lit, {("v", None): {
        (): S.Settled(lit, INT32, "A", S.Kind.CHECK)}})]))
    assert table[lit][("v", None)][()].slot == INT32


def test_no_frozen_file_reads_the_tables() -> None:
    """The record is write-only for the frozen lowering and sema verdicts:
    nothing there reads it (the new lowering is its reader)."""
    root = Path(__file__).resolve().parents[1]
    frozen = [*(root / "thir" / "lower").rglob("*.py"),
              *(root / "sema" / n for n in ("own_copy.py", "value_category.py",
                                            "iter_loans.py"))]
    frozen.append(root / "value_category.py")
    pattern = re.compile(r"settled_types|module_settled|body_settled"
                         r"|\bfinal_type\b|sema\.settled|from \.settled")
    readers = [str(p.relative_to(root)) for p in frozen
               if p.exists() and pattern.search(p.read_text())]
    assert readers == []


def test_compatibility_only_writes() -> None:
    """The frozen compatibility.py calls the write side only."""
    root = Path(__file__).resolve().parent
    text = (root / "compatibility.py").read_text()
    used = set(re.findall(r"\b(note_literal|note_elements|note_into_any|"
                          r"register_settled|move_settled|settled_snapshot|"
                          r"settled_restore|final_type|settled_at|"
                          r"operand_types|literal_at)\b", text))
    assert used <= {"note_literal", "note_elements", "note_into_any",
                    "register_settled", "move_settled", "settled_snapshot",
                    "settled_restore"}


def test_boundary_carrier_is_not_a_key() -> None:
    lit = TpyIntLiteral(1)
    b1, b2 = Boundary(lit, ("v", None)), Boundary(lit, ("v", None))
    table: IdentityMap = IdentityMap()
    for b in (b1, b2):
        S.merge_settled(table, IdentityMap([(b.holder, {b.role: {
            (): S.Settled(lit, INT64, "A", S.Kind.CHECK)}})]))
    assert len(table) == 1 and len(table[lit]) == 1


def _ctx_module(source: str) -> tuple[SemanticContext, TpyModule]:
    _compiler, modules = _compile(source)
    e = _entry(modules)
    return e.analyzer.ctx, e.ast


def test_a_losing_trial_leaves_no_read() -> None:
    """A generator expression settled inside a losing overload trial (a
    lambda analyzed per candidate) leaves none of its reads behind: the
    tuple it builds reads its winning types."""
    m = _module(
        "from tpy import Fn, dispatch, int32\n"
        "@dispatch\n"
        "def run_fn[U](fn: Fn[[str], U]) -> U:\n"
        "    return fn('a')\n"
        "@dispatch\n"
        "def run_fn[U](fn: Fn[[int32], U]) -> U:\n"
        "    return fn(2)\n"
        "def score[T](v: tuple[T, int32]) -> int32:\n"
        "    return v[1]\n"
        "def f() -> None:\n"
        "    print(run_fn(lambda x: sum(score((x, 7)) for i in range(3))"
        " + (x + 1)))\n")
    tuples = [n for n in _walk(m).keys() if isinstance(n, TpyTupleLiteral)]
    assert tuples
    assert {str(S.final_type(m, t)) for t in tuples} == {"tuple[int32, int32]"}


def test_trial_and_default_scopes_keep_their_records_apart() -> None:
    ctx, _m = _ctx_module("def f() -> None:\n    pass\n")
    lit = TpyIntLiteral(3)
    record = {("v", None): {(): S.Settled(lit, INT8, "A", S.Kind.CHECK)}}
    before = len(ctx.module_settled)
    with ctx.trial_scope():
        ctx.module_settled[lit] = record
    assert lit not in ctx.module_settled
    with ctx.default_check_scope(query=True):
        ctx.module_settled[lit] = record
    assert lit not in ctx.module_settled
    with pytest.raises(RuntimeError):
        with ctx.default_check_scope():
            ctx.module_settled[lit] = record
            raise RuntimeError
    assert lit not in ctx.module_settled and len(ctx.module_settled) == before
    # An error the analysis only reported fails the check as a raise does.
    with pytest.raises(SemanticError):
        with ctx.default_check_scope():
            ctx.module_settled[lit] = record
            ctx.emit_error("refused")
    assert lit not in ctx.module_settled and len(ctx.module_settled) == before
    # Its landings are held for no declaration either.
    saved, ctx.held_default_landings = ctx.held_default_landings, []
    with pytest.raises(SemanticError):
        with ctx.default_check_scope():
            ctx.emit_error("refused")
    assert ctx.held_default_landings == []
    with ctx.default_check_scope():
        pass
    assert len(ctx.held_default_landings) == 1
    ctx.held_default_landings = saved
    with ctx.default_check_scope():
        ctx.module_settled[lit] = record
    assert ctx.module_settled[lit] == record


def test_a_pending_view_read_settles() -> None:
    m = _module(
        "def mk() -> str:\n"
        "    return 'ab'\n"
        "def f() -> int:\n"
        "    s = mk()\n"
        "    return len(s)\n")
    reads = [n for n in _walk(m).keys()
             if isinstance(n, TpyName) and n.name == "s"]
    assert reads
    assert all(str(S.final_type(m, r)) in ("str", "StrView") for r in reads)


def test_a_tuple_read_is_its_elements() -> None:
    m = _module(
        "from tpy import int8, int64\n"
        "def f() -> int:\n"
        "    xs: list[tuple[int64, int8]] = [(24, 25)]\n"
        "    return len(xs)\n")
    t = next(n for n in _walk(m).keys() if isinstance(n, TpyTupleLiteral))
    assert str(S.final_type(m, t)) == "tuple[int64, int8]"


def test_a_received_needle_reads_at_its_call() -> None:
    m = _module(
        "from tpy import int8, int64, Array\n"
        "def f(arr: Array[int8 | int64, 2]) -> bool:\n"
        "    return 17 in arr\n")
    op = next(n for n in _walk(m).keys()
              if isinstance(n, TpyBinOp) and n.op == "in")
    assert S.operand_types(m, op).left == INT64


def test_a_tuple_needle_reads_its_element_pairs() -> None:
    m = _module(
        "from tpy import int8, int64\n"
        "def f(a: int8, b: int8, c: int64) -> bool:\n"
        "    return 17 in (a, b) or 18 in (a, c)\n")
    ops = {n.left.value: n for n in _walk(m).keys()
           if isinstance(n, TpyBinOp) and n.op == "in"}
    assert S.operand_types(m, ops[17]).left == INT8
    with pytest.raises(S.SettledDisagree):
        S.operand_types(m, ops[18])


def test_operand_types_of_arithmetic_and_comparisons() -> None:
    """Each literal operand at the method the operator runs; an operand with
    no record (a parameter's read) is None."""
    m = _module(
        "from tpy import int8, int64\n"
        "def f(x8: int8, x64: int64, k: int, xs: list[int8]) -> bool:\n"
        "    print(x8 + 1, 2 * x64, x8 - x8)\n"
        "    return x8 < 6 or 300 > x8 or 7 not in (x8, x8)\n")
    got = {}
    for n in _walk(m).keys():
        if isinstance(n, TpyBinOp) and n.op != "||":
            left, right = S.operand_types(m, n)
            got[n.op] = (str(left), str(right))
    assert got == {"+": ("None", "int8"), "*": ("int64", "None"),
                   "-": ("None", "None"), "<": ("None", "int8"),
                   ">": ("int32", "None"), "not in": ("int8", "None")}


def test_a_folded_default_part_raises_its_root() -> None:
    m = _module(
        "from tpy import int8\n"
        "def h(x: int8 = int8(5)) -> int8:\n"
        "    return x\n"
        "def f() -> int8:\n"
        "    return h()\n")
    parents = _walk(m)
    written = m.functions[0].defaults[0]
    five = next(n for n in parents.keys() if isinstance(n, TpyIntLiteral)
                and n.value == 5 and n is not written
                and _under(parents, n, written))
    with pytest.raises(S.SettledFolded) as caught:
        S.final_type(m, five, parents.get)
    assert caught.value.root is written
    assert S.final_type(m, written) == INT8


def _under(parents: IdentityMap, n: object, root: object) -> bool:
    while n is not None:
        if n is root:
            return True
        n = parents.get(n)
    return False


def test_a_filled_default_reads_at_its_call() -> None:
    """A default a call fills (a later argument passed by keyword) is read
    at that call's parameter through its written node."""
    m = _module(
        "from tpy import int8, int64\n"
        "def g(x: int, y: int8 = 6, z: int64 = 7) -> int:\n"
        "    return x + y + z\n"
        "def f() -> None:\n"
        "    print(g(1, z=8))\n")
    written = m.functions[0].defaults[1]
    call = next(n for n in _walk(m).keys() if isinstance(n, TpyCall)
                and getattr(n.func, "name", None) == "g")
    assert S.final_type(m, written) == INT8
    assert S.settled_at(m, written, param_boundary(call, 1)) == INT8


def test_a_generic_composite_default_names_its_slots() -> None:
    m = _module(
        "from tpy import int8, int64\n"
        "def g[T](y: T, x: tuple[T, int8] = (1, 2)) -> int8:\n"
        "    return x[1]\n"
        "def f() -> int8:\n"
        "    return g(int64(3))\n")
    written = m.functions[0].defaults[1]
    assert str(S.final_type(m, written.elements[0])) == "T"
    assert S.final_type(m, written.elements[1]) == INT8
    assert str(S.final_type(m, written)) == "tuple[T, int8]"


def test_any_construct_boxes_an_int_literal_as_int() -> None:
    m = _module(
        "from typing import Any\n"
        "def f() -> None:\n"
        "    a: Any = Any(9)\n"
        "    b = Any(10)\n"
        "    print(a, b)\n")
    assert S.final_type(m, _one(m, 9)) == BIGINT
    assert S.final_type(m, _one(m, 10)) == BIGINT


def test_each_landing_of_an_export_default_is_a_twin() -> None:
    """An `@export` default lands twice, at the parameter and at the glue's
    boundary local: both copies are its twins and agree."""
    m = _module(
        "__tpy__ = {'mod': 'ext'}\n"
        "from tpy import int8\n"
        "from tpy.extern import export\n"
        "@export\n"
        "def add_one(x: int8 = 5) -> int8:\n"
        "    return x + 1\n")
    written = m.functions[0].defaults[0]
    assert len(m.settled_types.twins[written]) == 2
    assert S.final_type(m, written) == INT8


def test_a_truth_tested_tuple_keeps_its_own_types() -> None:
    """`if (13, 14):` (refused by the lowering today, so no case runs it):
    its elements are recorded at their own types."""
    m = _module(
        "def f() -> None:\n"
        "    if (13, 14):\n"
        "        print(1)\n")
    assert S.final_type(m, _one(m, 13)) == INT32
    assert S.final_type(m, _one(m, 14)) == INT32


def test_a_float32_compare_keeps_an_inexact_int() -> None:
    """`a32 == 16777217` (no case builds it: the C++ comparison is refused
    under -Werror, BUGS.md#float32-compare-int-literal-rounds): the literal
    is not exact at float32, so it keeps its own type."""
    m = _module(
        "from tpy import float32\n"
        "def f(a32: float32) -> bool:\n"
        "    return a32 == 16777217\n")
    assert S.final_type(m, _one(m, 16777217)) == INT32


def test_a_default_at_a_union_naming_t_keeps_the_declared_slot() -> None:
    """`x: int8 | T = 5` (no case builds a call omitting it:
    BUGS.md#generic-union-default-member-gpp): the written default's record
    is the declared slot, its member depending on T."""
    m = _module(
        "from tpy import int8\n"
        "def member[T](y: T, x: int8 | T = 5) -> int:\n"
        "    return 1\n")
    assert str(S.final_type(m, m.functions[0].defaults[1])) == "T | int8"


def test_a_subscripted_tuple_literal_keeps_its_own_types() -> None:
    """`(21, 22)[0]` (refused by the lowering today, so no case runs it):
    the tuple's elements keep their own types."""
    m = _module(
        "def f() -> int:\n"
        "    return (21, 22)[0]\n")
    assert S.final_type(m, _one(m, 21)) == INT32
    assert S.final_type(m, _one(m, 22)) == INT32


def _expr_type(ctx: SemanticContext, m: TpyModule, e: TpyExpr) -> TpyType:
    parents = _walk(m)
    return S.expr_type(m, e, parents.get, ctx.expr_types.get)


def test_expr_type_reads_a_literal_by_its_record() -> None:
    ctx, m = _ctx_module(
        "from tpy import int8, int64\n"
        "def f(c: bool) -> int64:\n"
        "    y: int64 = 5\n"
        "    z: int8 = 6 if c else 7\n"
        "    print(z)\n"
        "    return y\n")
    assert _expr_type(ctx, m, _one(m, 5)) == INT64
    select = next(n for n in _walk(m).keys() if isinstance(n, TpyIfExpr))
    assert _expr_type(ctx, m, select) == INT8


def test_expr_type_reads_an_unsettled_type_by_its_record() -> None:
    ctx, m = _ctx_module(
        "def mk() -> str:\n"
        "    return 'ab'\n"
        "def f() -> int:\n"
        "    s = mk()\n"
        "    return len(s)\n")
    reads = [n for n in _walk(m).keys()
             if isinstance(n, TpyName) and n.name == "s"
             and S.unsettled(ctx.expr_types.get(n))]
    assert reads
    for r in reads:
        assert _expr_type(ctx, m, r) is m.settled_types.reads[r]


def test_expr_type_reads_any_other_by_its_analyzed_type() -> None:
    ctx, m = _ctx_module(
        "from tpy import int8\n"
        "def f(x8: int8) -> int8:\n"
        "    return x8\n")
    read = next(n for n in _walk(m).keys()
                if isinstance(n, TpyName) and n.name == "x8")
    assert _expr_type(ctx, m, read) == INT8
    assert read not in m.settled_types.reads


def test_expr_type_propagates_a_hole() -> None:
    ctx, m = _ctx_module(
        "from tpy import int8, int64\n"
        "def take(xs: list[int8 | int64]) -> int:\n"
        "    return len(xs)\n"
        "def f(n: int) -> int:\n"
        "    return take([22] * n)\n")
    with pytest.raises(S.SettledMissing):
        _expr_type(ctx, m, _one(m, 22))


@pytest.mark.parametrize("loser_first", [True, False])
def test_a_union_argument_of_an_overloaded_call_agrees_with_its_landing(
        loser_first: bool) -> None:
    loser = ("@dispatch\n"
             "def take(x: int8 | float, s: str) -> int:\n"
             "    return 1\n")
    winner = ("@dispatch\n"
              "def take(x: int16 | int64, s: bytes) -> int:\n"
              "    return 2\n")
    ctx, m = _ctx_module(
        "from tpy import int8, int16, int64, dispatch\n"
        + (loser + winner if loser_first else winner + loser)
        + "def f(c: bool) -> int:\n"
        "    return take(5, b's') + take(6 if c else 7, b't')\n")
    calls = {n.args[1].value: n for n in _walk(m).keys()
             if isinstance(n, TpyCall) and getattr(n, "func_name", "") == "take"}
    landed = peek_member(ctx.union_landings, param_boundary(calls[b"s"], 0))
    assert str(landed) == "int64"
    assert S.final_type(m, _one(m, 5)) == landed
    # At a union slot a select enters whole, at the type its arms join at.
    landed = peek_member(ctx.union_landings, param_boundary(calls[b"t"], 0))
    assert str(landed) == "int64"
    assert S.final_type(m, _one(m, 6)) == S.final_type(m, _one(m, 7)) == INT32


def test_a_fold_under_a_cast_is_the_root() -> None:
    m = _module(
        "from typing import cast\n"
        "from tpy import int64\n"
        "def f() -> int64:\n"
        "    a: int64 = cast(int64, -5)\n"
        "    return a + cast(int64, 3 + 4)\n")
    parents = _walk(m)
    neg = parents[_one(m, 5)]
    assert isinstance(neg, TpyUnaryOp) and S.final_type(m, neg) == INT64
    with pytest.raises(S.SettledFolded) as root:
        S.final_type(m, _one(m, 3), parents.get)
    assert S.final_type(m, root.value.root) == INT64


def test_a_tuple_with_a_name_element_reads_at_its_slot() -> None:
    m = _module(
        "from tpy import int8, int64\n"
        "def f(a: int8) -> int:\n"
        "    xs: list[tuple[int64, int8]] = [(23, a)]\n"
        "    return len(xs)\n")
    t = next(n for n in _walk(m).keys() if isinstance(n, TpyTupleLiteral))
    assert str(S.final_type(m, t)) == "tuple[int64, int8]"
    assert S.final_type(m, _one(m, 23)) == INT64


def test_a_captured_view_read_agrees_with_its_own() -> None:
    m = _module(
        "def f(n: int) -> int:\n"
        "    s = 'abc'\n"
        "    b = b'xy'\n"
        "    def inner() -> int:\n"
        "        return len(s) + len(b)\n"
        "    return inner() + len(s) + len(b)"
        " + sum(len(s) for _ in range(n))\n")
    for name in ("s", "b"):
        reads = [n for n in _walk(m).keys()
                 if isinstance(n, TpyName) and n.name == name
                 and n in m.settled_types.reads]
        assert len(reads) >= 2, name
        assert len({str(S.final_type(m, r)) for r in reads}) == 1, name


def _write_ctx(*, commits: bool = True, query: bool = False
               ) -> SimpleNamespace:
    return SimpleNamespace(func=None, module_settled=IdentityMap(),
                           at_query=query, trial_depth=0, commits=commits,
                           slot_step_commits=lambda: commits)


def test_a_query_writes_no_record() -> None:
    lit = TpyIntLiteral(3)
    b = Boundary(lit, ("v", None))
    ctx = _write_ctx(query=True)
    ctx.slot_step_commits = lambda: False
    st = S.Settled(lit, INT8, "A", S.Kind.CHECK)
    S.write(ctx, b, (), st, standing=True)
    assert S.recorded(ctx, b) is None
    # A settled body's reads are no slot step: written whatever slot it is at.
    S.write(ctx, b, (), st, standing=True, gated=False)
    assert S.recorded(ctx, b) is not None


@pytest.mark.parametrize("check_commits", [True, False])
@pytest.mark.parametrize("step_commits", [True, False])
def test_a_probes_check_yields_to_a_committing_step(
        check_commits: bool, step_commits: bool) -> None:
    """The one rule `write` and `landed` share: a gap write yields to a
    check's record, but not to one a probe wrote once the step commits."""
    lit = TpyIntLiteral(3)
    b = Boundary(lit, ("v", None))
    ctx = _write_ctx()
    ctx.slot_step_commits = lambda: ctx.commits
    ctx.commits = check_commits
    S.write(ctx, b, (), S.Settled(lit, INT8, "A", S.Kind.CHECK), standing=True)
    ctx.commits = step_commits
    stands = check_commits or not step_commits
    assert S.landed(ctx, b) is stands
    S.write(ctx, b, (), S.Settled(lit, INT32, "F", S.Kind.GAP), standing=False)
    assert S.recorded(ctx, b).slot == (INT8 if stands else INT32)


def test_an_isinstance_subject_keeps_its_own_type() -> None:
    """The test folds away before the harness walks the subject."""
    m = _module(
        "def f() -> None:\n"
        "    print(isinstance(5, int), isinstance((15, 16), int))\n")
    for v in (5, 15, 16):
        found = [src for src in m.settled_types.by_source.keys()
                 if getattr(src, "value", None) == v]
        assert len(found) == 1, v
        assert S.final_type(m, found[0]) == INT32


def test_expr_type_answers_a_cast_by_its_own_type() -> None:
    """The type of the value a cast hands back is not the cast's; a literal
    under a cast still reads by its record."""
    ctx, m = _ctx_module(
        "from typing import cast\n"
        "from tpy import int8, int64\n"
        "class Base:\n"
        "    n: int64 = 1\n"
        "class Sub(Base):\n"
        "    pass\n"
        "def f(x: int8, b: Base, s: str) -> None:\n"
        "    n = 5\n"
        "    print(cast(int64, x), cast(Sub, b).n, cast(int64, cast(int8, x)))\n"
        "    print(cast(int64, n))\n"
        "    y: int8 = cast(int64, 7)\n"
        "    print(y)\n")
    got = [str(_expr_type(ctx, m, n)) for n in _walk(m).keys()
           if isinstance(n, TpyCall) and getattr(n, "func_name", "") == "cast"]
    assert sorted(got) == ["Sub", "int64", "int64", "int64", "int8", "int8"]


def test_a_part_of_a_default_folded_through_constructors_names_it() -> None:
    m = _module("from tpy import int32, int64\n"
                "def f(x: int64 = -int64(5), y: int64 = int64(int32(7)),\n"
                "      z: int64 = int64(3 + 4)) -> None:\n"
                "    print(x, y, z)\n"
                "f()\n")
    parents = _walk(m)
    for value, written in zip((5, 7, 3), m.functions[0].defaults):
        assert written in m.settled_types.folded
        assert S.folded_into(m, _one(m, value), parents.get) is written


def test_expr_type_answers_a_replaced_call_by_its_own_type() -> None:
    """The expansion of a folded `isinstance` is a node sema never types."""
    ctx, m = _ctx_module(
        "def f(x: int) -> bool:\n"
        "    return x == 1\n")
    call = TpyCall(TpyName("isinstance"), [])
    call.macro_expansion = TpyBoolLiteral(value=True)
    ctx.expr_types[call] = BOOL
    assert S.expr_type(m, call, None, ctx.expr_types.get) == BOOL


def test_expr_type_answers_a_written_default() -> None:
    ctx, m = _ctx_module(
        "from tpy import int8, int32, int64\n"
        "def f(x: int8 = 2 + 3, y: int64 = int64(7),"
        " z: tuple[int8, int32] = (8, 9), s: str = 'a', w: int8 = 4) -> None:\n"
        "    print(x, y, z, s, w)\n")
    got = [str(_expr_type(ctx, m, d)) for d in m.functions[0].defaults]
    assert got == ["int8", "int64", "tuple[int8, int32]", "str", "int8"]


def test_expr_type_never_answers_none() -> None:
    ctx, m = _ctx_module("def f() -> None:\n    pass\n")
    with pytest.raises(S.SettledMissing):
        S.expr_type(m, TpyName("nowhere"), None, ctx.expr_types.get)


def test_a_cast_literal_with_no_number_slot_takes_the_cast() -> None:
    m = _module(
        "from typing import cast\n"
        "from tpy import int8, int64\n"
        "def f() -> None:\n"
        "    print(cast(float, 46), cast(int64, 47), cast(int8, 300))\n"
        "    print(hash(cast(int64, 48)))\n")
    assert S.final_type(m, _one(m, 46)) == FLOAT
    # print reads the bare token; a cast that cannot hold the value is none.
    assert S.final_type(m, _one(m, 47)) == INT32
    assert S.final_type(m, _one(m, 300)) == INT32
    assert S.final_type(m, _one(m, 48)) == INT64


def test_a_tuple_of_a_cast_literal_reads_at_its_slot() -> None:
    ctx, m = _ctx_module(
        "from typing import cast\n"
        "from tpy import int8, int64\n"
        "def f(a: int8) -> None:\n"
        "    t: tuple[int64, int64] = (cast(int8, 13), a)\n"
        "    print(t)\n")
    t = next(n for n in _walk(m).keys() if isinstance(n, TpyTupleLiteral))
    assert str(_expr_type(ctx, m, t)) == "tuple[int64, int64]"


def test_a_compared_tuple_reads_its_literals_at_their_own_types() -> None:
    ctx, m = _ctx_module(
        "class Box:\n"
        "    def __init__(self, v: int) -> None:\n"
        "        self.v = v\n"
        "    def __eq__(self, o: 'Box') -> bool:\n"
        "        return self.v == o.v\n"
        "def f(a: Box, b: Box) -> bool:\n"
        "    ts = [(1, a), (2, b)]\n"
        "    return (3, b) in ts\n")
    needle = next(n for n in _walk(m).keys() if isinstance(n, TpyTupleLiteral)
                  and getattr(n.elements[0], "value", None) == 3)
    assert str(_expr_type(ctx, m, needle)) == "tuple[int32, Box]"


_CHAIN = "list(filter(lambda q: 5 < q < 10, xs))"


@pytest.mark.parametrize("source", [
    f"def f(xs: list[int64]) -> None:\n    print({_CHAIN})\n",
    "class C:\n    def m(self, xs: list[int64]) -> None:\n"
    f"        print({_CHAIN})\n",
    f"xs: list[int64] = [7]\nprint({_CHAIN})\n"],
    ids=["function", "method", "top level"])
def test_a_reanalyzed_lambda_keeps_the_holders_in_the_program(
        source: str) -> None:
    """The generic call analyzes the lambda twice and desugars its chained
    comparison anew each time: the first ones' records are in no table."""
    m = _module("from tpy import int64\n" + source)
    st = m.settled_types
    for value in (5, 10):
        lit, = (n for n in st.by_source.keys()
                if getattr(n, "value", None) == value)
        (holder, role, path, entry), = st.by_source[lit]
        assert [(id(h), r, p) for h, roles in st.entries.items()
                for r, paths in roles.items() for p, e in paths.items()
                if e.source is lit] == [(id(holder), role, path)]
        assert entry.type == INT64


def test_folded_into_stops_at_the_expression_it_is_asked_in() -> None:
    """With a folded default in the module a climb still ends at the
    statement: an `elif` chain is as deep as it is long."""
    m = _module("from tpy import int64\n"
                "def d(a: int64 = 3 + 4) -> None:\n"
                "    print(a)\n"
                "def g(x: int64) -> None:\n"
                "    if x == 0:\n"
                "        pass\n"
                + "".join(f"    elif x == {i}:\n        print({i})\n"
                          for i in range(10, 40)))
    parents = _walk(m)
    climbed: list[object] = []

    def parent_of(n: object) -> object:
        climbed.append(n)
        return parents.get(n)
    last = next(n for n in _literals(m, 39)
                if isinstance(parents[n], TpyBinOp))
    assert m.settled_types.folded
    assert S.folded_into(m, last, parent_of) is None
    assert len(climbed) == 2


def test_expr_type_answers_a_coercion_by_the_value_under_it() -> None:
    ctx, m = _ctx_module(
        "from tpy import int8, int64\n"
        "def f(x: int8) -> int64:\n"
        "    y: int64 = x\n"
        "    return y\n")
    e = next(n for n in _walk(m).keys() if isinstance(n, TpyCoerce))
    assert ctx.expr_types.get(e) != INT8
    assert _expr_type(ctx, m, e) == INT8


@pytest.mark.parametrize("body", [
    pytest.param(lambda n: "x = " + " + ".join(["1"] * n), id="sum"),
    pytest.param(lambda n: "x = " + "- " * n + "1", id="signs"),
    pytest.param(lambda n: "x = k + " + " + ".join(["1"] * n), id="named"),
])
def test_long_constant_costs_its_length(body) -> None:
    """Each operator of a constant asks whether it folds; the answers for
    its operands are kept, so the cost is not length times depth."""
    def cost(terms: int) -> int:
        source = (f"def f(k: int) -> None:\n    {body(terms)}\n"
                  "    print(x)\nf(1)\n")
        return count_calls(lambda: _compile(source))

    cost(1)  # what the process builds once
    few, half, whole = cost(10), cost(80), cost(150)
    assert whole - half < 1.05 * (half - few)


def test_folding_takes_one_frame_per_operator() -> None:
    """A long constant in a branch never analyzed is folded by the prescan
    alone, as deep as Python's recursion allows."""
    with whole_stack():
        _compile("def f() -> None:\n    if False:\n        x = "
                 + " + ".join(["1"] * 700) + "\n        print(x)\nf()\n")
