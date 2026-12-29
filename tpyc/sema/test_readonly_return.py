"""What a method with a readonly `self` may return: the return type is as
written, so a value lent from `self` or an operand is refused at a mutable
part of it. Sema stops at its first error, so the shapes beside the
`error_*_returns_*` cases (tests/cases/readonly) are held here."""

from __future__ import annotations

import pytest

from ..diagnostics import SemanticError
from ..thir.testutil import _compile

HEAD = """\
from __future__ import annotations
from dataclasses import dataclass
from typing import Protocol, Self
from tpy import Own, Span, auto_readonly, int32, pure, readonly

class P:
    def __init__(self, n: int32) -> None:
        self.n = n
    def __eq__(self, o: P) -> bool:
        return self.n == o.n
    def __hash__(self) -> int:
        return hash(self.n)

G: readonly[P] = P(1)
MUT = P(2)

def lend() -> readonly[P]:
    return G

"""

CLASS = """\
class C:
    p: P
    ps: list[P]
    ns: list[int32]
    t: tuple[P, int32]
    two: tuple[P, P]
    o: tuple[P, int32] | None
    nested: tuple[tuple[P, int32], int32]
    ro: readonly[P]
    ros: list[readonly[P]]
    def __init__(self) -> None:
        self.p = P(1)
        self.ps = [P(1)]
        self.ns = [1]
        self.t = (P(1), 1)
        self.two = (P(1), P(2))
        self.o = None
        self.nested = ((P(1), 1), 1)
        self.ro = P(1)
        self.ros = [P(1)]
"""

FROZEN = """\
@dataclass(frozen=True)
class C:
    p: P
    t: tuple[P, int32]
"""

OPERATOR = "'__add__' is implicitly readonly"
PURE = "'m' is readonly as @pure"
IN_FROZEN = "'m' is readonly in a frozen class"


def _refusal(cls: str, method: str) -> str:
    body = "".join(f"    {line}\n" for line in method.strip().splitlines())
    with pytest.raises(SemanticError) as e:
        _compile(HEAD + cls + body)
    return e.value.message


def _whole(ret: str, why: str) -> str:
    return (f"Cannot return readonly[P] at mutable return type '{ret}'{why}; "
            f"declare the return as 'readonly[{ret}]'")


def _element(i: str, ret: str, why: str, fix: str) -> str:
    return (f"Cannot return readonly[P] as tuple element {i} at mutable "
            f"return type '{ret}'{why}; declare the return as '{fix}'")


PAIR, PAIR_FIX = "tuple[P, int32]", "tuple[readonly[P], int32]"


@pytest.mark.parametrize("cls, method, message", [
    # a tuple field, by each way `self` is readonly
    (CLASS, "def __add__(self, o: C) -> tuple[P, int32]:\n    return self.t",
     _element("0", PAIR, f": {OPERATOR}", PAIR_FIX)),
    (CLASS, "@pure\ndef m(self) -> tuple[P, int32]:\n    return self.t",
     _element("0", PAIR, f": {PURE}", PAIR_FIX)),
    (FROZEN, "def m(self) -> tuple[P, int32]:\n    return self.t",
     _element("0", PAIR, f": {IN_FROZEN}", PAIR_FIX)),
    (CLASS, "@readonly\ndef m(self) -> tuple[P, int32]:\n    return self.t",
     _element("0", PAIR, "", PAIR_FIX)),
    # the declaration named covers every refused element
    (CLASS, "@pure\ndef m(self) -> tuple[P, P]:\n    return self.two",
     _element("0", "tuple[P, P]", f": {PURE}",
              "tuple[readonly[P], readonly[P]]")),
    # an element that takes the value over is not refused
    (CLASS, "@pure\ndef m(self) -> tuple[Own[P], P]:\n    return self.two",
     _element("1", "tuple[Own[P], P]", f": {PURE}",
              "tuple[Own[P], readonly[P]]")),
    (CLASS, "@pure\ndef m(self) -> tuple[P, int32] | None:\n    return self.o",
     _element("0", f"{PAIR} | None", f": {PURE}", f"{PAIR_FIX} | None")),
    # a tuple literal, and a local holding the tuple
    (CLASS, "@pure\ndef m(self) -> tuple[P, int32]:\n    return (self.p, 1)",
     _element("0", PAIR, f": {PURE}", PAIR_FIX)),
    (CLASS, "@pure\ndef m(self) -> tuple[P, int32]:\n    x = self.t\n"
            "    return x",
     _element("0", PAIR, "", PAIR_FIX)),
    # a literal is judged as its scalar returns are: every refused element
    # is marked, a walrus around it changes nothing, an element of its own
    # storage keeps its declaration
    (CLASS, "@pure\ndef m(self) -> tuple[P, P]:\n    return (self.p, self.p)",
     _element("0", "tuple[P, P]", f": {PURE}",
              "tuple[readonly[P], readonly[P]]")),
    (CLASS, "@pure\ndef m(self) -> tuple[P, P]:\n"
            "    return (u := (self.p, self.p))",
     _element("0", "tuple[P, P]", "", "tuple[readonly[P], readonly[P]]")),
    (CLASS, "@pure\ndef m(self) -> tuple[P, P]:\n    return (MUT, self.p)",
     _element("1", "tuple[P, P]", f": {PURE}", "tuple[P, readonly[P]]")),
    # the reason is the named element's, not its neighbour's
    (CLASS, "@pure\ndef m(self) -> tuple[P, P]:\n    return (G, self.p)",
     _element("0", "tuple[P, P]", "", "tuple[readonly[P], readonly[P]]")),
    (CLASS, "@pure\ndef m(self) -> tuple[P, readonly[P]]:\n"
            "    t = (G, self.p)\n    return t",
     _element("0", "tuple[P, readonly[P]]", "",
              "tuple[readonly[P], readonly[P]]")),
    (CLASS, "@pure\ndef m(self) -> tuple[tuple[P, int32], int32]:\n"
            "    return self.nested",
     _element("0.0", "tuple[tuple[P, int32], int32]", f": {PURE}",
              "tuple[tuple[readonly[P], int32], int32]")),
    (CLASS, "@pure\ndef m(self) -> tuple[tuple[P, int32], int32]:\n"
            "    return ((self.p, 1), 1)",
     _element("0.0", "tuple[tuple[P, int32], int32]", "",
              "tuple[tuple[readonly[P], int32], int32]")),
    (CLASS, "@pure\ndef m(self) -> tuple[P, int32] | None:\n"
            "    return (self.p, 1)",
     _element("0", f"{PAIR} | None", f": {PURE}", f"{PAIR_FIX} | None")),
    # a tuple gets no mutable / readonly pair
    (CLASS, "def __getitem__(self, i: int32) -> tuple[P, int32]:\n"
            "    return (self.p, i)",
     _element("0", PAIR, ": '__getitem__' is implicitly readonly", PAIR_FIX)),
    (CLASS, "def __deref__(self) -> tuple[P, int32]:\n    return self.t",
     _element("0", PAIR, ": '__deref__' is implicitly readonly", PAIR_FIX)),
], ids=["operator", "pure", "frozen", "readonly", "both", "own_beside",
        "optional", "literal", "local", "both_literal", "walrus_literal",
        "second_literal", "global_beside", "global_beside_local", "nested",
        "nested_literal", "optional_literal", "getitem", "deref"])
def test_a_lent_tuple_element_is_refused(
        cls: str, method: str, message: str) -> None:
    assert _refusal(cls, method) == message


@pytest.mark.parametrize("cls, method, message", [
    (CLASS, "def __add__(self, o: C) -> P:\n    return self.p",
     _whole("P", f": {OPERATOR}")),
    (CLASS, "def __add__(self, o: P) -> P:\n    return o",
     _whole("P", f": {OPERATOR}")),
    (CLASS, "def __add__(self, o: C) -> P | None:\n    return self.p",
     _whole("P | None", f": {OPERATOR}")),
    (CLASS, "@pure\ndef m(self) -> P:\n    return self.ps[0]",
     _whole("P", f": {PURE}")),
    (FROZEN, "async def m(self) -> P:\n    return self.p",
     _whole("P", f": {IN_FROZEN}")),
    # @pure in a frozen class: the class is named, as in the write refusal
    (FROZEN, "@pure\ndef m(self) -> P:\n    return self.p",
     _whole("P", f": {IN_FROZEN}")),
], ids=["field", "operand", "optional", "element", "async",
        "pure_in_frozen"])
def test_the_refusal_says_why_self_is_readonly(
        cls: str, method: str, message: str) -> None:
    assert _refusal(cls, method) == message


@pytest.mark.parametrize("method", [
    "@readonly\ndef m(self) -> P:\n    return self.p",
    "def m(self: readonly[Self]) -> P:\n    return self.p",
    "@staticmethod\ndef m(p: readonly[P]) -> P:\n    return p",
    "def __add__(self, o: C) -> P:\n    return G",
    "def __add__(self, o: C) -> P:\n    return lend()",
    "def __add__(self, o: C) -> P:\n    x = lend()\n    return x",
    "def __add__(self, o: readonly[P]) -> P:\n    return o",
    "def __add__(self, o: C) -> P:\n    return self.ro",
    "def __add__(self, o: C) -> P:\n    return o.ros[0]",
    "def __add__(self, o: list[readonly[P]]) -> P:\n    return o[0]",
    "def __add__(self, o: C) -> P:\n    return (v := self.ro)",
    # what a local holds may be readonly on its own account
    "def __add__(self, o: C) -> P:\n    x = self.ro\n    return x",
    "def __add__(self, o: C) -> P:\n    for p in self.ros:\n"
    "        return p\n    return MUT",
    "def __add__(self, o: C) -> P:\n    for p in self.ps:\n"
    "        return p\n    return MUT",
    # a select is no one place
    "@pure\ndef m(self, c: bool) -> P:\n    return G if c else self.p",
    "@pure\ndef m(self, c: bool, s: Span[P]) -> P:\n"
    "    return G if c else s[0]",
], ids=["spelled", "spelled_self", "static", "readonly_global",
        "readonly_call", "readonly_call_local", "readonly_operand",
        "readonly_field", "readonly_element", "readonly_operand_element",
        "readonly_field_walrus", "local", "readonly_loop_variable",
        "loop_variable", "select", "select_span"])
def test_a_value_readonly_on_its_own_account_gets_no_reason(method: str) -> None:
    assert _refusal(CLASS, method) == _whole("P", "")


GENERIC = """\
class C[T{bound}]:
    def __init__(self, v: T) -> None:
        self.v = v
"""


def test_an_open_type_parameter_is_refused_unless_a_value_type() -> None:
    method = "@pure\ndef m(self) -> T:\n    return self.v"
    assert _refusal(GENERIC.format(bound=""), method) == (
        "Cannot return readonly[T] at mutable return type 'T': "
        f"{PURE}; declare the return as 'readonly[T]'")
    _compile(HEAD.replace("import Own,", "import Own, ValueType,")
             + GENERIC.format(bound=": ValueType")
             + "".join(f"    {line}\n" for line in method.splitlines()))


@pytest.mark.parametrize("dec", ["@readonly", "@property", "@auto_readonly"])
def test_an_open_element_of_a_tuple_is_the_type_arguments_to_judge(
        dec: str) -> None:
    _compile(HEAD + GENERIC.format(bound="") + f"    {dec}\n"
             "    def m(self) -> tuple[T, int32]:\n        return (self.v, 1)\n")


def test_a_property_tuple_names_the_marker() -> None:
    assert _refusal(
        CLASS, "@property\ndef m(self) -> tuple[P, int32]:\n    return self.t"
    ) == ("Cannot return readonly[P] as tuple element 0 at a mutable part of "
          "return type 'tuple[P, int32]' of an @auto_readonly method; mark "
          "that part 'auto_readonly[P]'")


def test_a_returned_span_says_why_self_is_readonly() -> None:
    message = _refusal(
        CLASS, "@pure\ndef m(self) -> Span[int32]:\n    return self.ns")
    assert message.startswith("Cannot return readonly[list[int32]] as mutable "
                              f"Span[int32]: {PURE}; use Span[readonly[T]]")


SLOT = """\
class Start(Protocol):
    @readonly
    def m(self) -> {slot}: ...

{decl}
    {dec}
    def m(self) -> {ret}:
        return {value}

def use(s: Start) -> None:
    print("x")

def main(c: C) -> None:
    use(c)
"""


@pytest.mark.parametrize("decl, dec", [
    (CLASS, "@pure"), (FROZEN, ""), (CLASS, "@readonly"),
], ids=["pure", "frozen", "readonly"])
def test_a_protocol_slot_reads_the_return_type_as_written(
        decl: str, dec: str) -> None:
    _compile(HEAD + SLOT.format(slot="readonly[P]", decl=decl, dec=dec,
                                ret="readonly[P]", value="self.p"))
    # A mutable result where the slot declares a readonly one.
    with pytest.raises(SemanticError, match="Start"):
        _compile(HEAD + "H = P(2)\n" + SLOT.format(
            slot="readonly[P]", decl=decl, dec=dec, ret="P", value="H"))
