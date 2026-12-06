"""The signature walk a binding's call record reads (`param_signature_writes`):
linear in the nominal types it reaches while it opens no parameterized type
(a tuple, Optional or union is walked again at each path that reaches it,
BUGS.md#signature-walk-tuple-dag-exponential), the revisit walk once it
does, and the same answers either way. A record is pinned as (sealed, lent,
itself) of the binding's call."""

from __future__ import annotations
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Sequence

import pytest

from ..typesys import (CallArgWrites, FunctionInfo, NominalType, SendType,
                       TpyType, TypeParamRef, unwrap_ref_type)
from ..thir.testutil import _compile
from . import call_writes

if TYPE_CHECKING:
    from ..parse.nodes import TpyExpr
    from ..typesys import TypeRegistry
    from .context import SemanticContext

_Members = (tuple[tuple[tuple[bool, TpyType | None], ...], tuple[TpyType, ...]]
            | None)


class _Spy:
    """The records a compile commits, by callee name in call order, and
    per walked parameter type its answer, the protocols the walk opened,
    the nominal types it entered, whether it walked again and how many
    types the argument leg asked about."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.records: dict[str, list[CallArgWrites]] = {}
        self.opened: dict[str, int] = {}
        self.fallbacks: dict[str, int] = {}
        self.walked: dict[str, call_writes.ParamWrites] = {}
        self.entered: dict[str, set[str]] = {}
        self.argued: dict[str, int] = {}
        self._walking: str | None = None
        build = call_writes.call_arg_writes
        walk = call_writes.param_signature_writes
        members = call_writes._protocol_members
        revisit_init = call_writes._RevisitWalk.__init__
        linear_inside = call_writes._LinearWalk.inside
        revisit_inside = call_writes._RevisitWalk.inside
        argument = call_writes._argument

        def spy_build(ctx: SemanticContext, fi: FunctionInfo,
                      args: Sequence[TpyExpr | None],
                      declared_of: Callable[[TpyExpr | None], TpyType | None],
                      ) -> CallArgWrites:
            w = build(ctx, fi, args, declared_of)
            self.records.setdefault(fi.name, []).append(w)
            return w

        def spy_walk(t: TpyType, registry: TypeRegistry,
                     field_at: call_writes.FieldAt) -> call_writes.ParamWrites:
            held = unwrap_ref_type(t)
            name = held.name if isinstance(held, NominalType) else str(t)
            self._walking = name
            self.opened.setdefault(name, 0)
            self.fallbacks.setdefault(name, 0)
            self.entered.setdefault(name, set())
            self.argued.setdefault(name, 0)
            try:
                w = walk(t, registry, field_at)
                self.walked[name] = w
                return w
            finally:
                self._walking = None

        def spy_members(x: NominalType,
                        field_at: call_writes.FieldAt) -> _Members:
            if self._walking is not None:
                self.opened[self._walking] += 1
            return members(x, field_at)

        def spy_argument(x: TpyType) -> bool:
            if self._walking is not None:
                self.argued[self._walking] += 1
            return argument(x)

        def spy_revisit(walk_self: call_writes._RevisitWalk,
                        *args: object) -> None:
            if self._walking is not None:
                self.fallbacks[self._walking] += 1
            revisit_init(walk_self, *args)

        def spy_inside(inside: Callable[..., bool]) -> Callable[..., bool]:
            def entered(walk_self: call_writes._SignatureWalk, x: NominalType,
                        walk: Callable[[], bool]) -> bool:
                if self._walking is not None:
                    self.entered[self._walking].add(x.qualified_name())
                return inside(walk_self, x, walk)
            return entered

        monkeypatch.setattr(call_writes, "call_arg_writes", spy_build)
        monkeypatch.setattr(call_writes, "param_signature_writes", spy_walk)
        monkeypatch.setattr(call_writes, "_protocol_members", spy_members)
        monkeypatch.setattr(call_writes, "_argument", spy_argument)
        monkeypatch.setattr(call_writes._RevisitWalk, "__init__", spy_revisit)
        monkeypatch.setattr(call_writes._LinearWalk, "inside",
                            spy_inside(linear_inside))
        monkeypatch.setattr(call_writes._RevisitWalk, "inside",
                            spy_inside(revisit_inside))

    def answers(self, callee: str) -> list[tuple[set[int], set[int], set[int]]]:
        return [(set(w.sealed), set(w.lent), set(w.itself))
                for w in self.records[callee]]

    def answer(self, callee: str) -> tuple[set[int], set[int], set[int]]:
        """The answer every call to `callee` the compile commits shares."""
        first, *rest = self.answers(callee)
        assert all(a == first for a in rest), (callee, self.answers(callee))
        return first


@pytest.fixture
def spy(monkeypatch: pytest.MonkeyPatch) -> _Spy:
    return _Spy(monkeypatch)


_HEAD = ("from typing import Protocol\nfrom tpy import int32, readonly\n"
         "from tpy.extern import cpp_template\n\n")
_BIND = ('@cpp_template("(static_cast<void>({0}), 1)")\n'
         "def use(a: P0) -> int32: ...\n\n"
         "def forward(a: P0) -> int32:\n    return use(a)\n\nprint(1)\n")


def _diamond(depth: int) -> str:
    """Protocol pairs P_k / Q_k whose members both lead to the next pair,
    the last pair back to P0: every type is reached along two paths, and
    every answer meets the cycle."""
    out = [_HEAD]
    for k in range(depth):
        a = f"P{k + 1}" if k + 1 < depth else "P0"
        b = f"Q{k + 1}" if k + 1 < depth else "P0"
        for name in (f"P{k}", f"Q{k}"):
            out.append(f"class {name}(Protocol):\n"
                       f"    @readonly\n    def x(self) -> \"{a}\": ...\n"
                       f"    @readonly\n    def y(self) -> \"{b}\": ...\n\n")
    return "".join(out) + _BIND


def _ring(size: int) -> str:
    """P0 -> P1 -> ... -> P0, each member also returning P0."""
    out = [_HEAD]
    for k in range(size):
        nxt = f"P{k + 1}" if k + 1 < size else "P0"
        out.append(f"class P{k}(Protocol):\n"
                   f"    @readonly\n    def next(self) -> \"{nxt}\": ...\n"
                   f"    @readonly\n    def root(self) -> \"P0\": ...\n\n")
    return "".join(out) + _BIND


@pytest.mark.parametrize("depth", [8, 14, 20])
def test_diamond_opens_each_protocol_once(spy: _Spy, depth: int) -> None:
    _compile(_diamond(depth))
    # Each of the 2 * depth - 1 reachable protocols once: the argument
    # legs reuse the storage leg's read of the parameter's own protocol.
    assert spy.opened["P0"] == 2 * depth - 1
    assert spy.fallbacks["P0"] == 0
    assert spy.answer("use") == ({0}, set(), set())


@pytest.mark.parametrize("size", [16, 32])
def test_ring_opens_each_protocol_once(spy: _Spy, size: int) -> None:
    _compile(_ring(size))
    assert spy.opened["P0"] == size
    assert spy.fallbacks["P0"] == 0
    assert spy.answer("use") == ({0}, set(), set())


# A written leaf deep in a cycle: the group answers written.
_RING_WRITTEN = _HEAD + """
class P0(Protocol):
    @readonly
    def next(self) -> "P1": ...


class P1(Protocol):
    @readonly
    def back(self) -> "P0": ...
    @readonly
    def items(self) -> list[int32]: ...
""" + _BIND


def test_cycle_reaching_a_written_leaf_is_written(spy: _Spy) -> None:
    _compile(_RING_WRITTEN)
    assert spy.fallbacks["P0"] == 0
    assert spy.answer("use") == (set(), {0}, set())


# A cycle reached through a generic protocol. The query opens `Cell[int32]`,
# so it walks again as the revisit walk, whose polymorphic test (`Cell` met
# at `Head` while open at `int32`) answers written; a group memo would
# publish the cycle's unwritten answer. The C++ it shapes runs in
# tests/cases/native/binding_spellings_protocols (`part_recursive.py`,
# "cycle through generic").
_CYCLE_THROUGH_GENERIC = """
from typing import Protocol
from tpy import int32, readonly
from tpy.extern import cpp_template


class Cell[T](Protocol):
    @readonly
    def get(self) -> T: ...
    @readonly
    def link(self) -> "Head": ...


class Head(Protocol):
    @readonly
    def read(self) -> Cell[int32]: ...


class Root(Protocol):
    @readonly
    def prime(self) -> Head: ...
    @readonly
    def later(self) -> Cell[Head]: ...


@cpp_template("int32_t(std::is_const_v<std::remove_reference_t<decltype(({0}))>>)")
def check_root(a: Root) -> int32: ...


def forward(a: Root) -> int32:
    return check_root(a)


print(1)
"""


def test_parameterized_query_walks_again(spy: _Spy) -> None:
    _compile(_CYCLE_THROUGH_GENERIC)
    assert spy.fallbacks["Root"] == 1
    assert spy.answer("check_root") == (set(), {0}, set())


# The same members in the other order answer differently
# (BUGS.md#signature-walk-order-dependent), pinned as today.
_MEMBER_ORDER = """
from typing import Protocol
from tpy import int32, readonly
from tpy.extern import cpp_template


class Alpha[T](Protocol):
    @readonly
    def read(self) -> T: ...


class Bridge(Protocol):
    @readonly
    def again(self) -> Alpha[int32]: ...


class BridgeFirst(Protocol):
    @readonly
    def plain(self) -> Bridge: ...
    @readonly
    def nested(self) -> Alpha[Bridge]: ...


class NestedFirst(Protocol):
    @readonly
    def nested(self) -> Alpha[Bridge]: ...
    @readonly
    def plain(self) -> Bridge: ...


@cpp_template("(static_cast<void>({0}), 1)")
def check_bridge_first(a: BridgeFirst) -> int32: ...


@cpp_template("(static_cast<void>({0}), 1)")
def check_nested_first(a: NestedFirst) -> int32: ...


def bridge_first(a: BridgeFirst) -> int32:
    return check_bridge_first(a)


def nested_first(a: NestedFirst) -> int32:
    return check_nested_first(a)


print(1)
"""


def test_member_order_pinned_as_today(spy: _Spy) -> None:
    _compile(_MEMBER_ORDER)
    assert spy.answer("check_bridge_first") == ({0}, set(), set())
    assert spy.answer("check_nested_first") == (set(), {0}, set())


# R1 and R2 hold the same two fields in the other order and answer
# differently (BUGS.md#signature-walk-order-dependent), pinned as
# today.
_FIELD_ORDER = """
from tpy import int32, int64, ValueType
from tpy.extern import native


class M[T: ValueType](ValueType):
    y: T

    def __init__(self, y: T) -> None:
        self.y = y


class B2(ValueType):
    x: M[int64]

    def __init__(self) -> None:
        self.x = M(int64(1))


class R1(ValueType):
    b: B2
    m: M[B2]

    def __init__(self) -> None:
        self.b = B2()
        self.m = M(B2())


class R2(ValueType):
    m: M[B2]
    b: B2

    def __init__(self) -> None:
        self.m = M(B2())
        self.b = B2()


@native("g1")
def g1(p: R1) -> int32: ...


@native("g2")
def g2(p: R2) -> int32: ...


def main() -> None:
    print(g1(R1()))
    print(g2(R2()))


main()
"""


def test_field_order_pinned_as_today(spy: _Spy) -> None:
    _compile(_FIELD_ORDER)
    assert spy.answer("g1") == ({0}, set(), set())
    assert spy.answer("g2") == (set(), {0}, set())


# Polymorphic recursion `Alpha[int32]` ->
# `Beta[int32]` -> `Alpha[bool]` answers written; the settled `Alpha[bool]`
# and a deep non-recursive generic do not.
_POLYMORPHIC = """
from typing import Protocol
from tpy import int32, readonly
from tpy.extern import cpp_template


class Alpha[T](Protocol):
    @readonly
    def step(self) -> "Beta[T]": ...


class Beta[T](Protocol):
    @readonly
    def back(self) -> "Alpha[bool]": ...


class Sink[T](Protocol):
    @readonly
    def read(self) -> int32: ...


class Deep(Protocol):
    @readonly
    def deep(self) -> "Sink[list[list[list[int32]]]]": ...


@cpp_template("(static_cast<void>({0}), 1)")
def check_alpha(a: Alpha[int32]) -> int32: ...


@cpp_template("(static_cast<void>({0}), 1)")
def check_settled(a: Alpha[bool]) -> int32: ...


@cpp_template("(static_cast<void>({0}), 1)")
def check_deep(a: Deep) -> int32: ...


def forward(a: Alpha[int32]) -> int32:
    return check_alpha(a)


def stable(a: Alpha[bool]) -> int32:
    return check_settled(a)


def deep(a: Deep) -> int32:
    return check_deep(a)


print(1)
"""


def test_polymorphic_recursion_pinned_as_today(spy: _Spy) -> None:
    _compile(_POLYMORPHIC)
    assert spy.answer("check_alpha") == (set(), {0}, set())
    assert spy.answer("check_settled") == ({0}, set(), set())
    assert spy.answer("check_deep") == ({0}, set(), set())


# Shapes the linear and the revisit walk answer alike, per binding
# (sealed, lent, itself) of its call. A `lent {0}` where every field and
# member result is unwritten (`polyrec_*`, `shrinking_wrap`,
# `record_indirect`) is today's conservative answer
# (BUGS.md#signature-walk-order-dependent).
_PRELUDE = ("from typing import Protocol, Self, Sized\n"
            "from tpy import (Copyable, Send, ValueType, dynamic, float64, int32,\n"
            "                 int64, pure, readonly, Own)\n"
            "from tpy.extern import cpp_template, native\n\n")
_PEEK = '@cpp_template("(static_cast<void>({0}), 1)")\n'


def _wrappers(depth: int) -> str:
    """Value records W1 .. W<depth>, each holding one `T`."""
    return "".join(f"class W{k}[T: ValueType](ValueType):\n    v: T\n"
                   f"    def __init__(self, v: T) -> None: self.v = v\n\n"
                   for k in range(1, depth + 1))


_W9 = "W1[W2[W3[W4[W5[W6[W7[W8[W9[int32]]]]]]]]]"

_PINNED_SHAPES = [
    pytest.param("""
class Cell[T](Protocol):
    @readonly
    def cycle(self) -> Self: ...
    @readonly
    def get(self) -> T: ...
class Bridge(Protocol):
    @readonly
    def back(self) -> Cell[int32]: ...
class Root(Protocol):
    @readonly
    def prime(self) -> Cell[int32]: ...
    @readonly
    def later(self) -> Cell[Bridge]: ...
""" + _PEEK + """def check_root(a: Root) -> int32: ...
def forward(a: Root) -> int32:
    return check_root(a)
""", {"check_root": (set(), {0}, set())}, id="closed_group"),
    pytest.param("""
class Cell[T](Protocol):
    @readonly
    def anchor(self) -> "Root": ...
    @readonly
    def get(self) -> T: ...
class Bridge(Protocol):
    @readonly
    def back(self) -> Cell[int32]: ...
class Root(Protocol):
    @readonly
    def prime(self) -> Cell[int32]: ...
    @readonly
    def later(self) -> Cell[Bridge]: ...
""" + _PEEK + """def check_root(a: Root) -> int32: ...
def forward(a: Root) -> int32:
    return check_root(a)
""", {"check_root": (set(), {0}, set())}, id="pending_group"),
    pytest.param(_PEEK + "def check_unbound[T](v: Send[T]) -> int32: ...\n"
                 + _PEEK + """def check_bound[T: ValueType](v: Send[T]) -> int32: ...
def unbound[T](v: Send[T]) -> int32:
    return check_unbound[T](v)
def bound[T: ValueType](v: Send[T]) -> int32:
    return check_bound[T](v)
""", {"check_unbound": (set(), {0}, {0}), "check_bound": (set(), {0}, {0})},
                 id="send_key"),
    pytest.param("""
class Again(Protocol):
    @readonly
    def again(self) -> Self: ...
""" + _PEEK + "def check_self(x: Again) -> int32: ...\n@pure\n" + _PEEK + """\
def check_marker(x: Copyable) -> int32: ...
class Box:
    n: int32
def recur(x: Again) -> int32:
    return check_self(x)
def marker(x: Box) -> int32:
    return check_marker(x)
""", {"check_self": ({0}, set(), set()), "check_marker": ({0}, set(), set())},
                 id="self_and_marker"),
    # `sneaky`'s bodied `Sized` slot is never sealed (its body answers it)
    # and the generic `nuke_any` slot it forwards to is sealed. A loop over
    # the list passed to `sneaky` is not warned, though `nuke_any` clears
    # it -- the open slot records no call edge whatever its record says
    # (BUGS.md#sized-forwarded-to-writing-generic-unwarned).
    pytest.param("""
@cpp_template("({0}.clear())")
def nuke_any[T](v: T) -> None: ...
def sneaky(x: Sized) -> int32:
    nuke_any(x)
    return len(x)
def caller(xs: list[str]) -> int32:
    return sneaky(xs)
""", {"sneaky": (set(), set(), set()), "nuke_any": ({0}, set(), set())},
                 id="bodied_sized"),
    pytest.param('@cpp_template("({0} + 1)")\n'
                 "def check_top(v: int32) -> int32: ...\nprint(check_top(3))\n",
                 {"check_top": ({0}, set(), set())}, id="top_level"),
    pytest.param(_wrappers(9) + f"""
class P0(Protocol):
    @readonly
    def get(self) -> {_W9}: ...
class Outer[T](Protocol):
    @readonly
    def inner(self) -> P0: ...
class Impl:
    v: int32
    def __init__(self, v: int32) -> None:
        self.v = v
    @readonly
    def get(self) -> {_W9}:
        return W1(W2(W3(W4(W5(W6(W7(W8(W9(self.v)))))))))
""" + _PEEK + "def peek_p0(p: P0) -> int32: ...\n" + _PEEK + """\
def peek_outer(p: Outer[W1[W2[int32]]]) -> int32: ...
""" + _PEEK + """def peek_deep(p: P0) -> int32: ...
def order_a(p: P0, o: Outer[W1[W2[int32]]]) -> int32:
    return peek_p0(p) + peek_outer(o)
def caller_deep(x: Impl) -> int32:
    return peek_deep(x)
""", {"peek_p0": ({0}, set(), set()), "peek_outer": ({0}, set(), set()),
      "peek_deep": ({0}, set(), set())}, id="deep_nonrecursive"),
    pytest.param("""
class P1(Protocol):
    @readonly
    def get(self) -> "P2": ...
@dynamic
class P2(Protocol):
    @readonly
    def read(self) -> int32: ...
""" + _PEEK + """def peek_p1(p: P1) -> int32: ...
def f(x: P1) -> int32:
    return peek_p1(x)
""", {"peek_p1": (set(), {0}, set())}, id="reaches_dynamic"),
    pytest.param("""
class P[T, U](Protocol):
    @readonly
    def next_q(self) -> "Q[U, T]": ...
class Q[T, U](Protocol):
    @readonly
    def next_p(self) -> P[T, U]: ...
""" + _PEEK + """def peek_p(p: P[int32, float64]) -> int32: ...
def caller_swap(x: P[int32, float64]) -> int32:
    return peek_p(x)
""", {"peek_p": (set(), {0}, set())}, id="polyrec_swap"),
    pytest.param("""
class P[T](Protocol):
    @readonly
    def next_p(self) -> "P[int32] | None": ...
""" + _PEEK + """def peek_p(p: P[float64]) -> int32: ...
def caller_wrap(x: P[float64]) -> int32:
    return peek_p(x)
""", {"peek_p": (set(), {0}, set())}, id="polyrec_wrap"),
    # The same R -> C -> X[int32] / X[C] graph, answered at a concrete
    # argument and at a forwarded protocol parameter, and with C closing
    # a cycle back to R.
    pytest.param("""
class R(Protocol):
    @readonly
    def m1(self) -> "C": ...
    @readonly
    def m2(self) -> "X[C]": ...
class C(Protocol):
    @readonly
    def c2(self) -> "X[int32]": ...
class X[T](Protocol):
    @readonly
    def get(self) -> T: ...
    @readonly
    def back(self) -> C: ...
class ImplXInt(ValueType):
    v: int32
    def __init__(self, v: int32) -> None:
        self.v = v
    @readonly
    def get(self) -> int32:
        return self.v
    @readonly
    def back(self) -> "ImplC":
        return ImplC(self.v)
class ImplC(ValueType):
    v: int32
    def __init__(self, v: int32) -> None:
        self.v = v
    @readonly
    def c2(self) -> ImplXInt:
        return ImplXInt(self.v)
class ImplXC(ValueType):
    v: int32
    def __init__(self, v: int32) -> None:
        self.v = v
    @readonly
    def get(self) -> ImplC:
        return ImplC(self.v)
    @readonly
    def back(self) -> ImplC:
        return ImplC(self.v)
class ImplR:
    v: int32
    def __init__(self, v: int32) -> None:
        self.v = v
    @readonly
    def m1(self) -> ImplC:
        return ImplC(self.v)
    @readonly
    def m2(self) -> ImplXC:
        return ImplXC(self.v)
""" + _PEEK + "def peek_r(p: R) -> int32: ...\n" + _PEEK + """\
def peek_rp(p: R) -> int32: ...
def caller_r(x: ImplR) -> int32:
    return peek_r(x)
def caller_rp(x: R) -> int32:
    return peek_rp(x)
""", {"peek_r": (set(), {0}, set()), "peek_rp": (set(), {0}, set())},
                 id="done_polymorphic"),
    pytest.param("""
class R(Protocol):
    @readonly
    def m1(self) -> "C": ...
    @readonly
    def m2(self) -> "X[C]": ...
class C(Protocol):
    @readonly
    def c1(self) -> R: ...
    @readonly
    def c2(self) -> "X[int32]": ...
class X[T](Protocol):
    @readonly
    def get(self) -> T: ...
    @readonly
    def back(self) -> R: ...
""" + _PEEK + """def peek_r(p: R) -> int32: ...
def caller_r(x: R) -> int32:
    return peek_r(x)
""", {"peek_r": (set(), {0}, set())}, id="pending_polymorphic"),
    pytest.param("""
class Box[T: ValueType](ValueType):
    v: T | None
    def __init__(self, v: T | None) -> None:
        self.v = v
class P0(Protocol):
    @readonly
    def get(self) -> Box[Box[int32]]: ...
class Impl:
    v: int32
    def __init__(self, v: int32) -> None:
        self.v = v
    @readonly
    def get(self) -> Box[Box[int32]]:
        return Box(Box(self.v))
""" + _PEEK + """def peek_box(p: P0) -> int32: ...
def caller_box(x: Impl) -> int32:
    return peek_box(x)
""", {"peek_box": (set(), {0}, set())}, id="shrinking_wrap"),
    pytest.param("""
class Src[T](Protocol):
    @readonly
    def get(self) -> T: ...
class Mid(Protocol):
    @readonly
    def inner(self) -> Src[int32]: ...
class Leaf(ValueType):
    n: int32
    def __init__(self) -> None:
        self.n = 7
    @readonly
    def get(self) -> int32:
        return self.n
class MidC(ValueType):
    k: int32
    def __init__(self) -> None:
        self.k = 1
    @readonly
    def inner(self) -> Leaf:
        return Leaf()
class Top:
    k: int32
    def __init__(self) -> None:
        self.k = 1
    @readonly
    def get(self) -> MidC:
        return MidC()
@native("peek_of")
def peek(p: Src[Mid]) -> int32: ...
@native("peek_flat_of")
def peek_flat(p: Src[int32]) -> int32: ...
def via(t: Top) -> int32:
    return peek(t)
def via_flat(t: Leaf) -> int32:
    return peek_flat(t)
""", {"peek": (set(), {0}, set()), "peek_flat": ({0}, set(), set())},
                 id="protocol_indirect"),
    pytest.param("""
class Pt[T: ValueType](ValueType):
    x: T
    def __init__(self, x: T) -> None:
        self.x = x
class Wrap[T: ValueType](ValueType):
    v: T
    def __init__(self, v: T) -> None:
        self.v = v
@native("f1")
def f1(p: Pt[Wrap[Pt[int32]]]) -> int32: ...
@native("f2")
def f2(p: Pt[tuple[Pt[int32], int32]]) -> int32: ...
@native("f3")
def f3(p: Pt[Pt[int32]]) -> int32: ...
def via1(p: Pt[Wrap[Pt[int32]]]) -> int32:
    return f1(p)
def via2(p: Pt[tuple[Pt[int32], int32]]) -> int32:
    return f2(p)
def via3(p: Pt[Pt[int32]]) -> int32:
    return f3(p)
""", {"f1": (set(), {0}, set()), "f2": (set(), {0}, set()),
      "f3": (set(), {0}, set())}, id="record_indirect"),
    pytest.param("""
class R[T](Protocol):
    @readonly
    def s(self) -> "S[T]": ...
class S[T](Protocol):
    @readonly
    def r(self) -> "R[int32]": ...
""" + _PEEK + """def use(a: R[int64]) -> int32: ...
def forward(a: R[int64]) -> int32:
    return use(a)
class Impl32:
    n: int32 = 0
    @readonly
    def s(self) -> "Own[SImpl]":
        return SImpl()
class SImpl:
    n: int32 = 0
    @readonly
    def r(self) -> "Own[Impl32]":
        return Impl32()
print(forward(Impl32()))
""", {"use": (set(), {0}, set())}, id="polyrec_two_hops"),
    pytest.param("""
class X(Protocol):
    @readonly
    def r(self) -> "R[int32]": ...
class R[T](Protocol):
    @readonly
    def s(self) -> "S[T]": ...
class S[T](Protocol):
    @readonly
    def x(self) -> "X": ...
""" + _PEEK + "def use_x(a: X) -> int32: ...\n" + _PEEK + """\
def use_r(a: R[int64]) -> int32: ...
def f1(a: X) -> int32:
    return use_x(a)
def f2(a: R[int64]) -> int32:
    return use_r(a)
""", {"use_x": ({0}, set(), set()), "use_r": (set(), {0}, set())},
                 id="polyrec_after_cycle"),
]


def test_send_answer_keys_on_the_bound() -> None:
    # `Send[T]` and `Send[T: ValueType]` compare equal as types, yet an
    # unbounded `T` may be a reference and a `ValueType` one is a copy.
    unbounded = SendType(TypeParamRef("T"))
    bounded = SendType(TypeParamRef("T", bound=NominalType(
        "ValueType", is_protocol=True, _module_qname="tpy.ValueType")))
    assert unbounded == bounded
    assert call_writes.param_signature_writes(unbounded, None, None) == \
        call_writes.ParamWrites(argument=True, twin_argument=True,
                                borrowed=True)
    assert call_writes.param_signature_writes(bounded, None, None) == \
        call_writes.ParamWrites(argument=False, twin_argument=False,
                                borrowed=False)


@pytest.mark.parametrize("source,answers", _PINNED_SHAPES)
def test_shapes_pinned_as_today(
        spy: _Spy, source: str,
        answers: dict[str, tuple[set[int], set[int], set[int]]]) -> None:
    _compile(_PRELUDE + source + "\nprint(1)\n")
    assert {callee: spy.answer(callee) for callee in answers} == answers


# The linear walk's own shapes: a reference and a value record (a value
# record is written through only by a field that borrows), a tuple and an
# Optional root, a concrete argument whose twin answers the protocol's
# writing member (`twin_argument`), and a written leaf reached after an
# open member of the same group (G1 closes back to G0 before G2 is walked).
_LINEAR = _PRELUDE + """
from tpy import Span
class Plain:
    n: int32
    def __init__(self) -> None:
        self.n = 0
class VPair(ValueType):
    a: int32
    b: int32
    def __init__(self) -> None:
        self.a = 0
        self.b = 0
class VSpan(ValueType):
    s: Span[int32]
    def __init__(self, s: Span[int32]) -> None:
        self.s = s
class Bumpable(Protocol):
    def bump(self) -> None: ...
class Counter:
    n: int32
    def __init__(self) -> None:
        self.n = 0
    def bump(self) -> None:
        self.n += 1
class G0(Protocol):
    @readonly
    def a(self) -> "G1": ...
    @readonly
    def b(self) -> "G2": ...
class G1(Protocol):
    @readonly
    def back(self) -> G0: ...
class G2(Protocol):
    @readonly
    def back(self) -> G0: ...
    @readonly
    def items(self) -> list[int32]: ...
""" + "".join(_PEEK + f"def use_{n}(a: {t}) -> int32: ...\n"
              f"def f_{n}(a: {t}) -> int32:\n    return use_{n}(a)\n"
              for n, t in (("plain", "Plain"), ("vpair", "VPair"),
                           ("vspan", "VSpan"), ("group", "G0"),
                           ("tuple_v", "tuple[int32, VPair]"),
                           ("tuple_s", "tuple[int32, VSpan]"),
                           ("opt_v", "VPair | None"), ("opt_s", "VSpan | None"),
                           ("opt_p", "Plain | None"))) + _PEEK + """\
def use_bump(a: Bumpable) -> int32: ...
def f_bump(c: Counter) -> int32:
    return use_bump(c)
print(1)
"""


def test_linear_walk_shapes(spy: _Spy) -> None:
    _compile(_LINEAR)
    assert {n: spy.answer(f"use_{n}") for n in (
        "plain", "vpair", "vspan", "group", "tuple_v", "tuple_s", "opt_v",
        "opt_s", "opt_p", "bump")} == {
        "plain": (set(), {0}, {0}),
        "vpair": ({0}, set(), set()),
        "vspan": (set(), {0}, set()),
        "group": (set(), {0}, set()),
        "tuple_v": ({0}, set(), set()),
        "tuple_s": (set(), {0}, set()),
        "opt_v": ({0}, set(), set()),
        "opt_s": (set(), {0}, set()),
        "opt_p": (set(), {0}, {0}),
        # The argument itself would count `bump`; its twin answers it.
        "bump": (set(), set(), set()),
    }
    twin = spy.records["use_bump"][0].twin_members[0]
    assert twin is not None
    assert [(m.owning_type_qname, m.name) for m in twin] == [
        ("__main__.Counter", "bump")]
    for name in ("Plain", "VPair", "VSpan", "G0", "tuple[int32, VPair]",
                 "tuple[int32, VSpan]", "VPair | None", "VSpan | None",
                 "Plain | None", "Bumpable"):
        assert spy.fallbacks[name] == 0, name


# A binding parameter `Outer` reaching a `Span` through `Inner`, both value
# records declared in another module, answers lent as the same records
# declared in the entry module do.
_XMOD_SHAPES = """from tpy import int32, ValueType, Span


class Inner(ValueType):
    s: Span[int32]

    def __init__(self, s: Span[int32]) -> None:
        self.s = s


class Outer(ValueType):
    i: Inner

    def __init__(self, i: Inner) -> None:
        self.i = i
"""

_XMOD_MAIN = """from tpy import int32
from tpy.extern import native
from shapes import Outer


@native("poke")
def poke(p: Outer) -> int32: ...


def via(o: Outer) -> int32:
    return poke(o)


print(1)
"""


_ONE_MODULE = _XMOD_SHAPES + "\n\n" + _XMOD_MAIN.replace(
    "from shapes import Outer\n", "")


# An import cycle whose binding parameter `Q | None` reaches `LateValue`,
# declared in the other cycle member.
_CYCLE_A = """from typing import Protocol
from tpy import int32, readonly
from tpy.extern import cpp_template
from zcycle import LateValue


class Q(Protocol):
    @readonly
    def read(self) -> LateValue: ...


@cpp_template("(static_cast<void>({0}), 1)")
def check_early(p: Q | None = None) -> int32: ...


def again() -> int32:
    return check_early()
"""

_CYCLE_Z = """import acycle
from tpy import int32, ValueType


class LateValue(ValueType):
    n: int32

    def __init__(self) -> None:
        self.n = 0
"""


# Per case, beside the call's record, the walked parameter's own answer and
# a record the walk must enter through a field or member result.
@pytest.mark.parametrize("modules,main,callee,answer,walked", [
    pytest.param({"shapes.py": _XMOD_SHAPES}, _XMOD_MAIN, "poke",
                 (set(), {0}, set()), ("Outer", True, "shapes.Inner"),
                 id="cross_module_field"),
    pytest.param({}, _ONE_MODULE, "poke", (set(), {0}, set()),
                 ("Outer", True, "__main__.Inner"), id="one_module_field"),
    pytest.param({"acycle.py": _CYCLE_A, "zcycle.py": _CYCLE_Z},
                 "from acycle import again\n\nprint(again())\n",
                 "check_early", (set(), {0}, {0}),
                 ("Q | None", False, "zcycle.LateValue"), id="import_cycle"),
])
def test_walk_across_modules(spy: _Spy, tmp_path: Path,
                             modules: dict[str, str], main: str, callee: str,
                             answer: tuple[set[int], set[int], set[int]],
                             walked: tuple[str, bool, str]) -> None:
    for name, text in modules.items():
        (tmp_path / name).write_text(text)
    _compile(main, extra_lib_dirs=[tmp_path])
    assert spy.answer(callee) == answer
    param, borrowed, reached = walked
    assert spy.walked[param].borrowed is borrowed
    assert reached in spy.entered[param]


# One generic binding called at a value and at a list: each call commits
# its own record.
_MIXED_INSTANTIATIONS = """
from tpy import int32
from tpy.extern import cpp_template


@cpp_template("(static_cast<void>({0}), 1)")
def observe[T](x: T) -> int32: ...


def via(i: int32, xs: list[int32]) -> int32:
    return observe(i) + observe(xs)


print(via(7, [3]))
"""


def test_each_call_keeps_its_record(spy: _Spy) -> None:
    _compile(_MIXED_INSTANTIATIONS)
    assert spy.answers("observe") == [({0}, set(), set()),
                                      (set(), {0}, {0})]


# A bodied function's tuple slot is asked only whether it is sealed: the
# argument leg asks once about each of the tuple's five types.
_BODIED_TUPLE = """
from tpy import int32


def consume(p: tuple[tuple[int32, int32], int32]) -> int32:
    return 17


def forward(p: tuple[tuple[int32, int32], int32]) -> int32:
    return consume(p)


print(1)
"""


def test_sealed_only_query_walks_the_argument_once(spy: _Spy) -> None:
    _compile(_BODIED_TUPLE)
    assert spy.answer("consume") == ({0}, set(), set())
    assert spy.argued["tuple[tuple[int32, int32], int32]"] == 5


# The shapes tests/cases/native/binding_protocol_member_order forwards to a
# binding, in both member orders where there are two: a protocol reaching
# itself (Cyc*), a diamond (Dia*), two members reaching one generic protocol
# at two instantiations (AB / BA), and an `Iterable` over a list. The
# records agree across the orders of each shape; a writing member is the
# control. (Only these shapes: other member orders still answer
# differently, BUGS.md#signature-walk-order-dependent.)
_ORDER_SHAPES = """
from typing import Iterable, Protocol
from tpy import int32, readonly
from tpy.extern import cpp_template


class P[T](Protocol):
    @readonly
    def again(self) -> "P[int32]": ...


class AB(Protocol):
    @readonly
    def a(self) -> P[int32]: ...
    @readonly
    def b(self) -> P[str]: ...


class BA(Protocol):
    @readonly
    def b(self) -> P[str]: ...
    @readonly
    def a(self) -> P[int32]: ...


class CycAB(Protocol):
    @readonly
    def a(self) -> "CycAB": ...
    @readonly
    def b(self) -> int32: ...


class CycBA(Protocol):
    @readonly
    def b(self) -> int32: ...
    @readonly
    def a(self) -> "CycBA": ...


class D(Protocol):
    @readonly
    def n(self) -> int32: ...


class L(Protocol):
    @readonly
    def x(self) -> D: ...


class R(Protocol):
    @readonly
    def x(self) -> D: ...


class DiaAB(Protocol):
    @readonly
    def a(self) -> L: ...
    @readonly
    def b(self) -> R: ...


class DiaBA(Protocol):
    @readonly
    def b(self) -> R: ...
    @readonly
    def a(self) -> L: ...


class Poke(Protocol):
    def poke(self) -> None: ...
"""
for _name in ("AB", "BA", "CycAB", "CycBA", "DiaAB", "DiaBA", "Poke"):
    _ORDER_SHAPES += (
        f'\n\n@cpp_template("(static_cast<void>({{0}}), 1)")\n'
        f"def use_{_name.lower()}(x: {_name}) -> int32: ...\n\n\n"
        f"def fwd_{_name.lower()}(x: {_name}) -> int32:\n"
        f"    return use_{_name.lower()}(x)\n")
_ORDER_SHAPES += (
    '\n\n@cpp_template("(static_cast<void>({0}), 1)")\n'
    "def use_iterable(it: Iterable[int32]) -> int32: ...\n\n\n"
    "def fwd_iterable(xs: list[int32]) -> int32:\n"
    "    return use_iterable(xs)\n\n\nprint(1)\n")


def test_member_order_shapes_answer_alike(spy: _Spy) -> None:
    _compile(_ORDER_SHAPES)
    unwritten = ({0}, set(), set())
    for ab, ba in (("use_cycab", "use_cycba"), ("use_diaab", "use_diaba")):
        assert spy.answer(ab) == spy.answer(ba) == unwritten, (ab, ba)
    # P reached again at other type arguments is read conservatively,
    # whichever instantiation the walk enters first.
    assert spy.answer("use_ab") == spy.answer("use_ba") == (set(), {0}, set())
    # A list's own members its iteration runs write nothing.
    iterable, = spy.records["use_iterable"]
    assert dict(iterable.twin_members) == {0: ()}
    # The control: a protocol member not declared readonly seals nothing.
    assert spy.answer("use_poke") == (set(), set(), set())
