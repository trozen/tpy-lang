"""The parameter contract (`param_contract`): one worked example per fact,
asked of the callees a compiled program resolves."""

import pytest

from ..compilation_context import activate_compiler
from ..type_def_registry import ParamPassing
from ..typesys import FunctionInfo, param_may_be_written
from ..value_category import param_written
from .param_contract import (
    Adapts, Materializer, PointerKind, Retention, bound_passing, param_const, param_contract, published_passing,
    retention,
)
from .lower.callables import resolved_callee
from .nodes import THIRParam
from .testutil import passed_param
from .testutil import _compile, _entry

SOURCE = """\
from typing import Iterator, Protocol
from tpy import int32, Own, Ptr, readonly, dynamic, take_ptr
from tpy.extern import native

class A:
    v: int32
    def __init__(self, v: int32):
        self.v = v

class B:
    v: int32
    def __init__(self, v: int32):
        self.v = v

class Shape(Protocol):
    def area(self) -> int32: ...

@dynamic
class Pet(Protocol):
    def name(self) -> int32: ...

class Cat(Pet):
    def name(self) -> int32:
        return 7

class Sq:
    side: int32
    def __init__(self, side: int32):
        self.side = side
    def area(self) -> int32:
        return self.side * self.side

def eat(a: Own[A]) -> int32:
    return a.v

def first(a: A, b: readonly[A]) -> A:
    return a

def count(a: A) -> Iterator[int32]:
    yield a.v

def pick(u: readonly[A | B]) -> int32:
    return 1

def poke(p: Ptr[A]) -> int32:
    return 1

def measure(s: Shape) -> int32:
    return s.area()

def call(p: Pet) -> int32:
    return p.name()

@readonly
def maybe_read(b: A, flag: bool) -> int32:
    x: readonly[A] | None = None
    if flag:
        x = b
    if x is not None:
        return x.v
    return 0

@native("probe_peek")
def probe_peek(a: readonly[A]) -> int32: ...

@native("probe_keep")
def probe_keep(n: Own[int32]) -> None: ...

def main() -> None:
    xs: list[A] = []
    a = A(1)
    xs.append(a)
    print(eat(A(2)), first(a, a).v, sum(count(a)), pick(a), poke(take_ptr(a)), measure(Sq(3)), call(Cat()), probe_peek(a), maybe_read(a, True))

main()
"""


@pytest.fixture(scope="module")
def analyzer():
    _, modules = _compile(SOURCE)
    return _entry(modules).analyzer


@pytest.fixture
def registry(analyzer):
    return analyzer.registry


def _fn(registry, name: str) -> FunctionInfo:
    fi, = registry.get_function(name)
    return fi


def _list_append(registry) -> FunctionInfo:
    info = registry.find_record_by_qname("builtins.list")
    fi, = info.get_method_overloads("append")
    return fi


def test_body_own_parameter_is_materialized_by_the_caller(registry, analyzer) -> None:
    # `def eat(a: Own[A])` renders `A&&`: no lvalue binds it, so the caller copies.
    fi = _fn(registry, "eat")
    c = param_contract(fi, 0, fi.params[0].type, analyzer=analyzer)
    assert c.materializes is Materializer.CALLER
    assert c.passing is ParamPassing.OWN
    assert c.retention is None and not c.frame_captured


def test_binding_own_reference_is_materialized_by_the_caller(registry, analyzer) -> None:
    # `xs.append(a)` binds `T&&` as the TPy twin's `Own[T]` does: the caller copies `a`.
    fi = _list_append(registry)
    assert param_contract(fi, 0, fi.params[0].type, analyzer=analyzer).materializes is Materializer.CALLER


def test_binding_own_value_is_materialized_by_the_callee(registry, analyzer) -> None:
    # A binding's `Own[int32]` takes the value itself: the callee binds the lvalue.
    fi = _fn(registry, "probe_keep")
    assert param_contract(fi, 0, fi.params[0].type, analyzer=analyzer).materializes is Materializer.CALLEE


def test_generator_factory_captures_its_arguments(registry, analyzer) -> None:
    fi = _fn(registry, "count")
    assert param_contract(fi, 0, fi.params[0].type, analyzer=analyzer).frame_captured


def test_result_borrowing_a_parameter_is_retained(registry, analyzer) -> None:
    # `first` returns a borrow of parameter 0; parameter 1 is only read.
    fi = _fn(registry, "first")
    assert 0 in fi.root.return_borrows_from
    assert param_contract(fi, 0, fi.params[0].type, analyzer=analyzer).retention == (
        Retention.MEASURED | Retention.MEASURED_RESULT)
    assert param_contract(fi, 1, fi.params[1].type, analyzer=analyzer).retention is None


def test_binding_retention_reads_its_signature(registry, analyzer) -> None:
    # A body-less insert stub may keep a copy of what it is handed
    # (`xs.append(a)` keeps it, in fact).
    fi = _list_append(registry)
    assert retention(fi, 0) & Retention.COPIES
    # A free stub returning no borrow keeps nothing of a pointer-free record.
    peek = _fn(registry, "probe_peek")
    assert retention(peek, 0) is None
    # No parameter index: unknown, so it is retained.
    assert retention(_fn(registry, "first"), -1) is Retention.MEASURED


def test_readonly_union_parameter_has_a_const_pointee(registry, analyzer) -> None:
    # `pick(u: readonly[A | B])` takes `Union<const A*, const B*>`.
    fi = _fn(registry, "pick")
    c = param_contract(fi, 0, fi.params[0].type, analyzer=analyzer)
    assert c.pointer is PointerKind.BORROW and c.const_pointee and c.const


def test_ptr_parameter_is_a_by_value_pointer(registry, analyzer) -> None:
    fi = _fn(registry, "poke")
    c = param_contract(fi, 0, fi.params[0].type, analyzer=analyzer)
    assert c.pointer is PointerKind.BY_VALUE and not c.const_pointee


def test_protocol_parameter_adapts(registry, analyzer) -> None:
    # A structural protocol deduces the argument's type; a @dynamic one adapts it.
    measure = _fn(registry, "measure")
    assert param_contract(measure, 0, measure.params[0].type, analyzer=analyzer).adapts is Adapts.STRUCTURAL
    call = _fn(registry, "call")
    assert param_contract(call, 0, call.params[0].type, analyzer=analyzer).adapts is Adapts.DYNAMIC
    first = _fn(registry, "first")
    assert param_contract(first, 0, first.params[0].type, analyzer=analyzer).adapts is None


def test_const_verdict_and_stub_passing(registry, analyzer) -> None:
    # `first` declares parameter 1 readonly: the verdict makes it a const borrow.
    first = _fn(registry, "first")
    assert param_contract(first, 1, first.params[1].type, analyzer=analyzer).const
    # A free stub publishes nothing of its own: the contract derives its
    # passing from the declared `readonly[A]`.
    peek = _fn(registry, "probe_peek")
    assert param_contract(peek, 0, peek.params[0].type, analyzer=analyzer).passing is ParamPassing.CONST_REF


def test_published_passing_wins(registry, analyzer) -> None:
    # `first`'s definition publishes `const A&` for its readonly parameter.
    fi = _fn(registry, "first")
    sig = resolved_callee(fi, analyzer).signature
    assert published_passing(sig, 1) is ParamPassing.CONST_REF
    assert param_contract(fi, 1, fi.params[1].type, signature=sig, analyzer=analyzer).passing is sig.passings[1]
    assert published_passing(sig, 5) is None
    assert bound_passing(THIRParam("a", fi.params[0].type)) is None
    assert bound_passing(passed_param("a", fi.params[0].type, passing=ParamPassing.MUT_REF)) is ParamPassing.MUT_REF


def test_published_const_ref_is_const(registry, analyzer) -> None:
    # An explicit `@readonly` free function renders `const A& b`: the
    # stored verdict, the published passing and the contract all read the
    # declaration, though the body binds `b` to a local.
    fi = _fn(registry, "maybe_read")
    sig = resolved_callee(fi, analyzer).signature
    assert sig.passings[0] is ParamPassing.CONST_REF
    assert param_const(fi, 0)
    assert param_contract(fi, 0, fi.params[0].type, signature=sig, analyzer=analyzer).const


WRITTEN_SOURCE = """\
from typing import Protocol
from tpy import int32, readonly, Ptr, Span
from tpy.extern import native

class Feeder(Protocol):
    def feed(self, xs: list[int32]) -> None: ...
    def mix(self, n: int32, t: tuple[list[int32], int32]) -> None: ...

class Peeker(Protocol):
    @readonly
    def peek(self, xs: list[int32]) -> None: ...

def length(xs: list[int32]) -> int32:
    return len(xs)

@readonly
@native("probe_count")
def probe_count(xs: list[int32]) -> int32: ...

@native("probe_open")
def probe_open[T](x: T) -> None: ...

@native("probe_poke")
def probe_poke(p: Ptr[int32], q: Ptr[readonly[int32]]) -> None: ...

@native("probe_fill")
def probe_fill(s: Span[int32], r: Span[readonly[int32]]) -> None: ...

def subject(f: Feeder, p: Peeker, xs: list[int32]) -> None:
    f.feed(xs)
    p.peek(xs)
    print(length(xs), probe_count(xs))
    t = (xs, 2)
    f.mix(1, t)
"""


def test_param_written_reads_the_declaration_where_no_facts_exist() -> None:
    compiler, modules = _compile(WRITTEN_SOURCE)
    entry = _entry(modules)
    registry = entry.analyzer.registry
    fn = next(f for f in entry.ast.functions if f.name == "subject")
    feed = fn.body[0].expr.resolved_function_info
    peek = fn.body[1].expr.resolved_function_info
    with activate_compiler(compiler):
        # A protocol method has no body to analyze: a non-readonly one may
        # write `xs`, as `param_may_be_written` already answers.
        assert param_written(feed, 0) and param_may_be_written(feed, 0)
        assert not param_written(peek, 0)
        # Without facts, a write reaches the caller only through a
        # reference leaf: none in an `int32`, one inside a tuple, and an
        # open `T` may be one.
        mix = fn.body[4].expr.resolved_function_info
        assert not param_written(mix, 0)
        assert param_written(mix, 1)
        assert param_written(_fn(registry, "probe_open"), 0)
        # A handle with a mutable referent carries a write to the caller;
        # a readonly one does not.
        poke = _fn(registry, "probe_poke")
        fill = _fn(registry, "probe_fill")
        assert param_written(poke, 0) and not param_written(poke, 1)
        assert param_written(fill, 0) and not param_written(fill, 1)
        # A bodied callee answers from its mutation set.
        assert not param_written(_fn(registry, "length"), 0)
        # A bodyless `@readonly` stub writes nothing by declaration.
        assert not param_written(_fn(registry, "probe_count"), 0)
        assert not param_written(None, 0)


CONST_SOURCE = """\
from typing import Self
from tpy import int32, pure, readonly
from tpy.extern import native

class P:
    n: int32
    def __init__(self, n: int32):
        self.n = n

class Box[T]:
    def __init__(self) -> None:
        pass
    def see(self, x: T) -> int32:
        return 1

@native
class NBox:
    def __init__(self) -> None: ...
    @readonly
    def look(self, x: P) -> int32: ...
    def peek(self, x: readonly[P], y: P) -> int32: ...
    def only(self: readonly[Self], x: P) -> int32: ...

@pure
def weigh(x: P) -> int32:
    return x.n

def subject(p: P) -> None:
    b = Box[readonly[P]]()
    b.see(p)
    n = NBox()
    n.look(p)
    n.peek(p, p)
    n.only(p)
    weigh(p)
"""


def test_param_const_reads_the_root_declaration() -> None:
    compiler, modules = _compile(CONST_SOURCE)
    entry = _entry(modules)
    fn = next(f for f in entry.ast.functions if f.name == "subject")
    see, look, peek, only, weigh = (
        fn.body[i].expr.resolved_function_info for i in (1, 3, 4, 5, 6))
    with activate_compiler(compiler):
        # `Box[readonly[P]].see` is substituted at `T := readonly[P]`, but its
        # root declares `x: T`: the substitution does not make it readonly.
        assert see is not see.root and see.params[0].type != see.root.params[0].type
        assert not param_const(see, 0)
        # A stub has no Phase-2 facts; its declaration answers: `@readonly`
        # makes every parameter readonly, `readonly[...]` only its own.
        assert look.root.direct_mutated_params is None
        assert param_const(look, 0)
        assert param_const(peek, 0) and not param_const(peek, 1)
        # A readonly receiver alone leaves the parameters mutable; `@pure`
        # promises every parameter, as `@readonly` does.
        assert not param_const(only, 0)
        assert param_const(weigh, 0)
        assert not param_const(peek, -1) and not param_const(peek, len(peek.params))
        assert not param_const(None, 0)
