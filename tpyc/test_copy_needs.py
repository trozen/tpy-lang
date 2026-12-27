"""The copy question over every kind of storage (`copy_needs`): its verdict,
that a cause is named exactly where the verdict is "never", and that the
`readonly` / `Own` spellings of one type answer alike."""

from __future__ import annotations

from typing import Iterator

import pytest

from . import get_lib_dir
from .compilation_context import activate_compiler
from .compiler import Compiler
from .typesys import (StepKind, TpyType, copy_cause, copy_needs,
                      make_concrete_gen, stored_parts)

_PRELUDE = '''from __future__ import annotations
from typing import Any, Callable, Iterator, Protocol
from tpy import (Array, Fn, Own, Ptr, Span, dynamic, int32, nocopy,
                 readonly)
from tplib.array_list import ArrayList
from tplib.box import Box

type Tree[X] = X | list[Tree[X]]
type Nested = N | list[Nested]
type Numbers = int32 | list[Numbers]


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class D:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __del__(self) -> None:
        self.k = 0


class A:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


@dynamic
class Dyn(Protocol):
    def go(self) -> int32: ...


class HasGo(Protocol):
    def go(self) -> int32: ...


class Phantom[X]:
    k: int32


class Stores[X]:
    x: X


class Both[X, Y]:
    x: X
    p: Ptr[Y]


# An open extent is taken to hold its element, whatever the instance's is.
class Slots[K: int]:
    xs: Array[N, K]


class Kids[X]:
    kids: list[Kids[X]]
    x: X | None


'''

_NEVER = None
_YES: frozenset[str] = frozenset()

# (annotation, verdict); `T` is the open parameter of the function around it.
_VERDICTS: list[tuple[str, frozenset[str] | None]] = [
    ("int32", _YES), ("str", _YES), ("Any", _YES),
    ("Ptr[N]", _YES), ("Span[N]", _YES), ("Callable[[N], int32]", _YES),
    ("Fn[[int32], int32]", _YES), ("HasGo", _YES),
    ("Iterator[int32]", _YES), ("<frame>", _NEVER),
    ("A", _YES), ("N", _NEVER), ("D", _NEVER), ("Dyn", _NEVER),
    ("T", frozenset({"T"})),
    ("N | None", _NEVER), ("A | None", _YES), ("T | None", frozenset({"T"})),
    ("N | int32", _NEVER), ("A | int32", _YES),
    ("tuple[int32, N]", _NEVER), ("tuple[int32, A]", _YES),
    ("tuple[int32, T]", frozenset({"T"})),
    ("list[N]", _NEVER), ("list[D]", _NEVER), ("list[A]", _YES),
    ("dict[int32, N]", _NEVER), ("list[T]", frozenset({"T"})),
    ("Array[N, 2]", _NEVER), ("Array[N, 0]", _YES), ("Array[A, 2]", _YES),
    ("Tree[N]", _NEVER), ("Tree[int32]", _YES), ("Tree[T]", frozenset({"T"})),
    ("Nested", _NEVER), ("list[Nested]", _NEVER), ("Numbers", _YES),
    ("Box[A]", _NEVER),
    ("ArrayList[N, 2]", _NEVER), ("ArrayList[A, 2]", _YES),
    ("ArrayList[T, 2]", frozenset({"T"})),
    ("Phantom[N]", _YES), ("Phantom[T]", _YES),
    ("Stores[N]", _NEVER), ("Stores[A]", _YES),
    ("Stores[T]", frozenset({"T"})), ("Stores[Phantom[N]]", _YES),
    ("Both[N, A]", _NEVER), ("Both[A, N]", _YES),
    ("Slots[2]", _NEVER), ("Slots[0]", _NEVER),
    ("Kids[N]", _NEVER), ("Kids[A]", _YES), ("Kids[T]", frozenset({"T"})),
]

# Spellings of one type, which `readonly` and `Own` do not change.
_ALIKE: list[list[str]] = [
    [f.replace("X", x) for f in (
        "X | None", "readonly[X | None]", "readonly[X] | None",
        "Own[X | None]", "Own[X] | None")]
    for x in ("N", "D", "A", "T")
] + [
    [f.replace("X", x) for f in ("X", "readonly[X]", "Own[X]",
                                 "readonly[Own[X]]", "Own[readonly[X]]")]
    for x in ("N", "A")
] + [
    ["N | A", "readonly[N | A]", "readonly[N] | readonly[A]"],
    ["list[N]", "readonly[list[N]]", "list[readonly[N]]"],
]


@pytest.fixture
def param_types() -> Iterator[dict[str, TpyType]]:
    spellings = [s for s, _ in _VERDICTS if s != "<frame>"] + [s for g in _ALIKE for s in g]
    spellings = list(dict.fromkeys(spellings))
    source = _PRELUDE + "\n\n".join(
        f"def f{i}[T](x: {s}, t: T) -> None:\n    pass\n"
        for i, s in enumerate(spellings))
    compiler = Compiler.from_source(source, lib_dirs=[get_lib_dir() / "tpy"])
    funcs = {f.name: f for f in compiler.compile()[-1].ast.functions}
    types = {s: funcs[f"f{i}"].params[0][1] for i, s in enumerate(spellings)}
    types["<frame>"] = make_concrete_gen(types["Iterator[int32]"], "gen")
    # The walk reads the type definitions of the active compiler.
    with activate_compiler(compiler):
        yield types


def test_verdicts(param_types: dict[str, TpyType]) -> None:
    got = {s: copy_needs(param_types[s]) for s, _ in _VERDICTS}
    assert got == dict(_VERDICTS)


def test_cause_exists_exactly_where_never_copyable(param_types: dict[str, TpyType]) -> None:
    for spelling, typ in param_types.items():
        cause = copy_cause(typ)
        assert (cause is None) == (copy_needs(typ) is not None), spelling
        # The bare answer of an import-cycle peer names nothing.
        assert cause != ("nocopy",), spelling


def test_a_recursive_class_is_no_cause_of_its_own(param_types: dict[str, TpyType]) -> None:
    cause = copy_cause(param_types["Kids[N]"])
    assert cause is not None and cause[:2] == ("field", "x")


def test_qualifiers_change_no_answer(param_types: dict[str, TpyType]) -> None:
    for group in _ALIKE:
        answers = {s: copy_needs(param_types[s]) for s in group}
        assert len(set(answers.values())) == 1, answers


def test_the_verdicts_reach_every_kind_of_storage(param_types: dict[str, TpyType]) -> None:
    kinds = {stored_parts(t).kind for t in param_types.values()}
    assert set(StepKind) - kinds == set()
