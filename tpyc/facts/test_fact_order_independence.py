"""The record traits do not depend on the order classes are written in.

Each program is a list of class definitions and a `main`; every order of the
classes must publish the same copy (`is_nocopy`, `nocopy_params`) / Send /
Sync answers for every record and produce the same diagnostics -- the copy
refusal, the marker claim, the exception copy check. In-process compiles
only (no C++ build)."""

from __future__ import annotations

import pytest

from tpyc import get_lib_dir
from tpyc.compiler import Compiler
from tpyc.diagnostics import SemanticError, format_diagnostics
from tpyc.facts import FactLog
from tpyc.typesys import FieldInfo, RecordInfo

_LIB = [get_lib_dir() / "tpy"]
_PRELUDE = "from tpy import Own, Send, copy, nocopy, Ptr\n\n\n"

_RES = '''@nocopy
class Res:
    def __init__(self, v: int) -> None:
        self.v = v
'''
_HOLDER = '''class Holder:
    def __init__(self, m: Own["Mid"]) -> None:
        self.m = m
'''
_MID = '''class Mid:
    def __init__(self, r: Own["Res"]) -> None:
        self.r = r
'''
_TAIL = '''class Tail:
    def __init__(self, h: Own["Holder"], p: "Plain") -> None:
        self.h = h
        self.p = copy(p)
'''
_PLAIN = '''class Plain:
    def __init__(self, x: int) -> None:
        self.x = x
'''
_RAW = '''class Raw:
    def __init__(self, p: Ptr[int]) -> None:
        self.p = p
'''
_NOT_SEND = '''class Wrap:
    def __init__(self, r: Own["Raw"]) -> None:
        self.r = r
'''

PROGRAMS = {
    "traits": ([_RES, _HOLDER, _MID, _TAIL, _PLAIN, _RAW, _NOT_SEND],
               "def main() -> None:\n    print(Plain(1).x)\n\n\nmain()\n"),
    "copy_refused": ([_RES, _HOLDER, _MID],
                     "def main() -> None:\n    h = Holder(Mid(Res(1)))\n"
                     "    c = copy(h)\n    print(c.m.r.v)\n\n\nmain()\n"),
    "marker_claim": ([_RAW, _NOT_SEND, '''class Claim(Send):
    def __init__(self, w: Own["Wrap"]) -> None:
        self.w = w
'''], "def main() -> None:\n    print(1)\n\n\nmain()\n"),
    "exception_copy": ([_RES, _MID, '''class Failed(Exception):
    def __init__(self, m: Own["Mid"]) -> None:
        self.m = m
'''], "def main() -> None:\n    print(1)\n\n\nmain()\n"),
    "generic_params": (['''class Leaf[T]:
    def __init__(self, x: Own[T]) -> None:
        self.x = x
''', '''class Swap[A, B]:
    def __init__(self, b: Own["Leaf[B]"], a: Ptr[A]) -> None:
        self.b = b
        self.a = a
''', '''class Child[X, Y](Swap[Y, X]):
    pass
''', '''class Left[T]:
    r: list["Right[T]"]

    def __init__(self, x: Own[T]) -> None:
        self.x = x
        self.r = []
''', '''class Right[T]:
    l: list["Left[T]"]

    def __init__(self) -> None:
        self.l = []
'''],
        "def main() -> None:\n    print(1)\n\n\nmain()\n"),
}


def _orders(n: int) -> list[list[int]]:
    ident = list(range(n))
    return [ident, ident[::-1], ident[1:] + ident[:1]]


def _shown(value: object) -> str:
    # A member order by its field names: a field's repr carries its line.
    if isinstance(value, list) and all(isinstance(f, FieldInfo) for f in value):
        return repr([f.name for f in value])
    return repr(value)


def _compile(classes: list[str], main: str):
    source = _PRELUDE + "\n\n".join(classes) + "\n\n" + main
    compiler = Compiler.from_source(source, lib_dirs=_LIB)
    compiler.facts.log = FactLog()
    try:
        modules = compiler.compile()
        diags = sorted(d.message for d, _ in format_diagnostics(compiler, modules))
    except SemanticError as e:
        diags = [e.message]
    facts = sorted(
        (p.subject.name, p.fact.name, _shown(p.value))
        for p in compiler.facts.log.publishes
        if isinstance(p.subject, RecordInfo)
        and p.subject.defining_module == "__main__")
    return facts, diags


@pytest.mark.parametrize("name", sorted(PROGRAMS))
def test_fact_order_independence(name: str) -> None:
    classes, main = PROGRAMS[name]
    results = [_compile([classes[i] for i in order], main)
               for order in _orders(len(classes))]
    facts, diags = results[0]
    assert facts, "no record trait was published"
    for other_facts, other_diags in results[1:]:
        assert other_facts == facts
        assert other_diags == diags
    if name == "copy_refused":
        assert any("Cannot copy non-copyable type 'Holder'" in d for d in diags)
    if name == "generic_params":
        needs = {n: v for n, fact, v in facts if fact.endswith("nocopy_params")}
        assert needs == {
            "Leaf": "frozenset({'T'})", "Swap": "frozenset({'B'})",
            "Child": "frozenset({'X'})", "Left": "frozenset({'T'})",
            "Right": "frozenset({'T'})"}
    if name == "marker_claim":
        assert any("declares Send but field 'w: Wrap' is not Send" in d for d in diags)
    if name == "exception_copy":
        assert any("Exception class 'Failed' cannot be copied: field 'm' holds "
                   "non-copyable 'Mid'" in d for d in diags)


def _first_error(source: str) -> SemanticError:
    compiler = Compiler.from_source(source, lib_dirs=_LIB)
    with pytest.raises(SemanticError) as info:
        compiler.compile()
    return info.value


_VALUE_MAKER = '''class Maker(P):
    def pick(self, v: "V") -> "V":
        return v
'''
_VALUE_V = '''class V(ValueType):
    n: int

    def __init__(self, n: int) -> None:
        self.n = n
'''


@pytest.mark.parametrize("v_first", [False, True], ids=["forward", "defined_first"])
def test_value_type_return_for_reference_type_refused(v_first: bool) -> None:
    """A protocol method returning ReferenceType is not met by one returning
    a ValueType class, whether the class is defined before or after the
    implementation (the check reads the registered class in both orders)."""
    classes = [_VALUE_V, _VALUE_MAKER] if v_first else [_VALUE_MAKER, _VALUE_V]
    source = ("from typing import Protocol\nfrom tpy import ValueType, ReferenceType\n\n\n"
              "class P(Protocol):\n    def pick(self, v: \"V\") -> ReferenceType: ...\n\n\n"
              + "\n\n".join(classes) + "\n\nprint(1)\n")
    e = _first_error(source)
    assert e.message == (
        "Class 'Maker' does not conform to protocol 'P': method 'pick' has wrong "
        "signature: expected 'def pick(self, V) -> ReferenceType', got "
        "'def pick(self, V) -> V'")


def test_immediate_declaration_error_before_queued_conformance() -> None:
    """Queued checks run in the order they were queued; an error raised by
    registration work that is not queued (here a stray @override on a later
    class) is reported before them."""
    e = _first_error('''from typing import Protocol, override


class P(Protocol):
    def f(self) -> int: ...


class First(P):
    pass


class Later:
    @override
    def stray(self) -> int:
        return 1


print(1)
''')
    assert e.loc is not None and e.loc.line == 14
    assert "'Later.stray' is marked @override but does not override" in e.message
