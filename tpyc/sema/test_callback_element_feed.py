"""A function named where a callee hands it the elements of an iterable
(BUGS.md#callback-formal-storage-element-form): refused where its
parameter, at the instantiation the reference commits, takes an Optional
or union of records; a generic one over value elements compiles."""
from __future__ import annotations

import pytest

from ..diagnostics import SemanticError
from ..thir.testutil import _compile

_HEADER = """
from typing import Iterable
from tpy import Fn, int32


class A:
    def __init__(self, v: int32) -> None:
        self.v = v


class B:
    def __init__(self, v: int32) -> None:
        self.v = v
"""


@pytest.mark.parametrize("body, callee, fn", [
    # a user generic pairing Fn[[T], bool] with Iterable[T]
    ("""
def count[T](f: Fn[[T], bool], xs: Iterable[T]) -> int32:
    n = 0
    for x in xs:
        if f(x):
            n += 1
    return n
def is_some(x: A | None) -> bool:
    return x is not None
def run() -> None:
    xs: list[A | None] = [A(1), None]
    print(count(is_some, xs))
""", "count", "is_some"),
    # map's callback over a list of a union of records
    ("""
def take(x: A | B) -> int32:
    return 1
def run() -> None:
    xs: list[A | B] = [A(1), B(2)]
    print(list(map(take, xs)))
""", "map", "take"),
    # a generic callback instantiated at a record
    ("""
def is_some[T](x: T | None) -> bool:
    return x is not None
def run() -> None:
    xs: list[A | None] = [A(1), None]
    print(len(list(filter(is_some, xs))))
""", "filter", "is_some"),
])
def test_named_callback_fed_record_elements_refused(
        body: str, callee: str, fn: str) -> None:
    with pytest.raises(
            SemanticError,
            match=f"passing function '{fn}' to '{callee}' is not supported "
                  f"yet"):
        _compile(_HEADER + body)


def test_generic_callback_over_value_elements_compiles() -> None:
    _compile(_HEADER + """
def is_some[T](x: T | None) -> bool:
    return x is not None
def run() -> None:
    xs: list[int32 | None] = [1, None, 3]
    print(len(list(filter(is_some, xs))), list(map(is_some, xs)))
""")
