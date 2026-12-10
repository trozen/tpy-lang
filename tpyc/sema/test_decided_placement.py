"""A decided expression placed through its holder's direct slots
(`dead_arms.replace_direct_child`) leaves no copy of itself anywhere in the
holder: the nodes analysis built from the holder's operands (a desugared
`__contains__` call, a chained compare's pairs, a `__getattr__` call, a
method call's indexed callee) are rewritten in the same pass. A node held
only beneath an ordinary syntax child is left to the whole-subtree walk."""

from __future__ import annotations

import dataclasses

import pytest

from ..parse import (
    TpyBinOp, TpyCoerce, TpyComprehensionGenerator, TpyGeneratorExpression,
    TpyName, TpySlice, TpyStmt, TpySubscript, TpyUnaryOp,
)
from ..parse.nodes import is_parse_node
from ..thir.testutil import _compile
from ..typesys import INT32
from . import expressions
from .dead_arms import replace_child, replace_direct_child

PRELUDE = """\
from typing import Callable
from tpy import dispatch, int32

class Bag:
    def __contains__(self, x: int32) -> bool:
        return x == 3

class Dyn:
    def __getattr__(self, name: str) -> int32:
        return 7

def inc(x: int32) -> int32:
    return x + 1

class App:
    callbacks: list[Callable[[int32], int32]]
    def __init__(self) -> None:
        self.callbacks = [inc]
    def gmeth[T](self, x: T) -> T:
        return x

class Ctx:
    def __enter__(self) -> int32:
        return 1
    def __exit__(self, t: None, v: None, tb: None) -> None:
        pass

class C:
    def __bool__(self) -> bool:
        return True

@dispatch
def shown(v: bool) -> str:
    return "bool"

@dispatch
def shown(v: int32) -> str:
    return "int"

@dispatch
def shown(v: C) -> str:
    return "C"

@dispatch
def shown(v: str) -> str:
    return "str"

def keep(x: int32) -> bool:
    return x > 0

def main(n: int32, bag: Bag, d: Dyn, app: App, c: C) -> None:
"""

SHAPES = {
    "contains_right": 'shown(n in (bag if True else "dead"))',
    "contains_left": 'shown((n if True else "dead") in [1, 2])',
    "chained": "shown(0 < (1 if True else 99) < 2)",
    "dyn_getattr": 'shown((d if True else "dead").foo)',
    "indexed_callee": '(app if True else "dead").callbacks[0](2)',
    "generic_method": '(app if True else "dead").gmeth[int32](2)',
    "truth_operand": 'shown((c if True else "dead") and c)',
    "fstring": "print(f\"{n if True else 'dead'}\")",
    "with_item": ("with (Ctx() if True else Ctx()) as t:\n"
                  "        print(t)"),
    "match_arm": ("match n:\n"
                  "        case 3 if (n > 0 if True else False):\n"
                  "            print(n)"),
    "filters": "print([x for x in [1, 2] if not False if keep(x) "
               "if not False])",
}


def _holds(root: object, old: object) -> bool:
    """`old` sits anywhere in `root`, nested statements aside."""
    seen: set[int] = set()
    stack = [root]
    while stack:
        v = stack.pop()
        if v is old:
            return True
        if isinstance(v, (list, tuple)):
            stack.extend(v)
        elif isinstance(v, dict):
            stack.extend(v.values())
        elif (is_parse_node(v) and id(v) not in seen
              and (v is root or not isinstance(v, TpyStmt))):
            seen.add(id(v))
            stack.extend(getattr(v, f.name) for f in dataclasses.fields(v))
    return False


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_direct_placement_leaves_no_copy(
        shape: str, monkeypatch: pytest.MonkeyPatch) -> None:
    placed: list[object] = []

    def checked(parent: object, old: object, new: object) -> int:
        written = replace_direct_child(parent, old, new)  # type: ignore[arg-type]
        if written:
            placed.append(old)
            assert not _holds(parent, old), (
                f"{type(old).__name__} left in {type(parent).__name__}")
        return written

    def no_fallback(parent: object, old: object, new: object) -> bool:
        raise AssertionError(
            f"placement into {type(parent).__name__} fell back")

    monkeypatch.setattr(expressions, "replace_direct_child", checked)
    monkeypatch.setattr(expressions, "replace_child", no_fallback)
    _compile(PRELUDE + "    " + SHAPES[shape] + "\n")
    assert placed, "no decided expression was placed"


def test_direct_placement_rewrites_tuple_and_list_slots() -> None:
    old = TpyName(name="old")
    new = TpyName(name="new")
    gen = TpyComprehensionGenerator(var="x", iterable=TpyName(name="xs"),
                                    conditions=[old])
    holder = TpyGeneratorExpression(element_expr=TpyName(name="x"),
                                    generators=[gen])
    other = TpyName(name="n")
    holder.frame_range_args = (other, old)

    assert replace_direct_child(holder, old, new) == 2
    assert gen.conditions == [new] and gen.conditions[0] is new
    assert type(holder.frame_range_args) is tuple
    assert holder.frame_range_args[0] is other
    assert holder.frame_range_args[1] is new


def test_node_beneath_a_syntax_child_is_left_to_the_full_walk() -> None:
    # `xs[(n if True else 0):]`: the select sits in the slice, an ordinary
    # syntax child of the subscript.
    old = TpyName(name="old")
    new = TpyName(name="new")
    piece = TpySlice(lower=old)
    holder = TpySubscript(obj=TpyName(name="xs"), index=piece)

    assert replace_direct_child(holder, old, new) == 0
    assert piece.lower is old
    assert replace_child(holder, old, new)
    assert piece.lower is new


def _coerce(e: TpyName | TpyUnaryOp) -> TpyCoerce:
    return TpyCoerce(expr=e, actual_type=INT32, expected_type=INT32,
                     coercion=None, context_kind="arg",  # type: ignore[arg-type]
                     context_msg="")


def test_coerced_slot_is_rewritten_and_coerced_sibling_not_searched() -> None:
    old = TpyName(name="old")
    new = TpyName(name="new")
    left = _coerce(old)
    deep = TpyUnaryOp(op="-", operand=old)
    holder = TpyBinOp(left=left, op="+", right=_coerce(deep))

    assert replace_direct_child(holder, old, new) == 1
    assert left.expr is new
    assert deep.operand is old
