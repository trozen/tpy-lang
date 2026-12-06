"""`@pure` / `@readonly` makes every parameter readonly -- fixed, `*args`
elements, `**kwargs` values -- on free functions and methods alike, decided
from the declaration: a body that writes one is refused where it writes."""

from __future__ import annotations

import pytest

from ..diagnostics import SemanticError
from ..thir.testutil import _compile

_HEADER = """
from typing import TypedDict, Unpack
from tpy import pure, readonly
class P:
    def __init__(self, x: int) -> None:
        self.x = x
    def get(self) -> int:
        return self.x
class Opt(TypedDict):
    n: int
class Held(TypedDict, total=False):
    p: P
"""

_MUTATE = r"Cannot mutate readonly reference"


@pytest.mark.parametrize("body", [
    pytest.param("""
@pure
def bump_all(*ps: P) -> int:
    ps[0].x += 1
    return ps[0].x
""", id="pure-free-args"),
    pytest.param("""
@readonly
def bump_all(*ps: P) -> int:
    ps[0].x += 1
    return ps[0].x
""", id="readonly-free-args"),
    pytest.param("""
class H:
    @readonly
    def poke_all(self, *ps: P) -> None:
        ps[0].x += 1
""", id="readonly-method-args"),
    pytest.param("""
class H:
    @pure
    def poke(self, p: P) -> int:
        p.x += 10
        return p.x
""", id="pure-method-fixed"),
    pytest.param("""
@pure
def kw(**o: Unpack[Opt]) -> int:
    o["n"] = 3
    return 0
""", id="pure-free-kwargs"),
    pytest.param("""
class H:
    @readonly
    def kw(self, **o: Unpack[Opt]) -> int:
        o["n"] = 3
        return 0
""", id="readonly-method-kwargs"),
    pytest.param("""
@pure
def kw(**o: Unpack[Held]) -> int:
    fb = P(0)
    got = o.get("p", fb)
    got.x = 3
    return got.x
""", id="pure-free-kwargs-get-default"),
    pytest.param("""
@pure
def kw(**o: Unpack[Held]) -> int:
    got = o.get("p")
    if got is None:
        return 0
    got.x = 3
    return got.x
""", id="pure-free-kwargs-get"),
])
def test_a_write_through_a_whole_readonly_parameter_is_refused(body: str) -> None:
    with pytest.raises(SemanticError, match=_MUTATE):
        _compile(_HEADER + body)


def test_an_undeclared_method_on_a_pure_parameter_is_refused() -> None:
    with pytest.raises(SemanticError,
                       match=r"Cannot call non-readonly method 'get' on "
                             r"readonly reference"):
        _compile(_HEADER + """
@pure
def via(p: P) -> int:
    return p.get()
""")


@pytest.mark.parametrize("decorator", ["pure", "readonly"])
def test_returning_a_whole_readonly_parameter_must_say_so(decorator: str) -> None:
    with pytest.raises(SemanticError,
                       match=r"Cannot return readonly\[P\] at mutable return "
                             r"type 'P'; declare the return as 'readonly\[P\]'"):
        _compile(_HEADER + f"""
@{decorator}
def ident(p: P) -> P:
    return p
""")


@pytest.mark.parametrize("decorator", ["pure", "readonly"])
def test_a_whole_readonly_function_returns_a_fresh_value(decorator: str) -> None:
    # The return stays as written: a fresh list is handed over owned.
    _compile(_HEADER + f"""
from tpy import Own
@{decorator}
def fresh(p: P) -> Own[list[int]]:
    return [p.x]
""")
