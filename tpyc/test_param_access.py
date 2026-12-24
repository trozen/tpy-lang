"""A parameter's declared access: `declared_param`, which callables a
parameter type is, and what `param_written` answers where no body was
analyzed."""

from .compilation_context import activate_compiler
from .testing import _compile, _entry
from .typesys import (
    CallableType, FunctionInfo, INT32, NominalType, OptionalType, ParamInfo,
    ReadonlyType, RefType, SendType, SyncType, TupleType, declared_param,
    callable_part, is_callable_type, is_fn_type,
    make_fn_type,
    make_varargs, param_access_core, param_may_be_written,
)
from .value_category import param_written


T = NominalType("T")
OPT_T = OptionalType(T)


class TestDeclaredParam:
    """`declared_param` peels the parameter's own `readonly[...]` and keeps
    the wrappers around it."""

    def test_core_peels_own_access(self):
        assert param_access_core(ReadonlyType(T)) == T
        assert param_access_core(RefType(SendType(ReadonlyType(T)))) == RefType(SendType(T))
        assert param_access_core(OptionalType(ReadonlyType(T))) == OPT_T
        assert param_access_core(OptionalType(SyncType(ReadonlyType(T)))) == OptionalType(SyncType(T))

    def test_core_keeps_inner_access(self):
        inner = TupleType((ReadonlyType(T), T))
        assert param_access_core(inner) is inner
        assert param_access_core(OPT_T) is OPT_T

    def test_spellings_agree(self):
        assert declared_param(T, True) == declared_param(ReadonlyType(T), False)
        assert declared_param(T, False).readonly is False

    def test_pack_access_is_on_its_elements(self):
        assert not declared_param(make_varargs(T, is_readonly=True), False).readonly
        assert declared_param(make_varargs(T), True).readonly

    def test_pure_callable_params_are_readonly(self):
        fi = FunctionInfo("f", [ParamInfo("a", T), ParamInfo("b", T)], INT32,
                          is_pure=True)
        assert fi.declared_param(0).readonly and fi.declared_param(1).readonly


class TestCallablePredicates:
    """`is_fn_type` peels only the parameter's own access: a readonly
    Optional or container of callables is no callable."""

    FN = make_fn_type((INT32,), INT32)
    CB = CallableType((INT32,), INT32)

    def test_own_access_peeled(self):
        assert is_fn_type(ReadonlyType(self.FN))

    def test_optional_of_readonly_is_no_callable(self):
        for fn in (self.FN, self.CB):
            assert not is_fn_type(OptionalType(ReadonlyType(fn)))
            assert not is_callable_type(OptionalType(ReadonlyType(fn)))

    def test_readonly_container_is_no_callable(self):
        for fn in (self.FN, self.CB):
            lst = ReadonlyType(NominalType("list", (fn,), _module_qname="builtins.list"))
            assert not is_fn_type(lst)
            assert not is_callable_type(lst)

    def test_callable_slot_peels_top_level_readonly(self):
        assert callable_part(ReadonlyType(self.CB)) == self.CB
        assert callable_part(SendType(ReadonlyType(self.CB))) == self.CB
        assert not is_callable_type(callable_part(OptionalType(ReadonlyType(self.CB))))


def _fn(registry, name: str) -> FunctionInfo:
    fi, = registry.get_function(name)
    return fi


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
