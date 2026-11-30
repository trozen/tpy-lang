__tpy__ = {"mod": "native",
           "cpp_namespace": "tpystd::tpy"}
from tpy import Ptr
from .._bootstrap._decorators import readonly, pure, Own
from .._bootstrap._extern import native, cpp_template, value_ptr_coercion, builtin_function
from ._containers import Span
from ._types import Spannable, Deref, Default
from .._typing import Iterable, Iterator


@pure
@readonly
@native("tpy::as_span")
def span[T](x: readonly[Spannable[T]]) -> Span[readonly[T]]: ...

@pure
@readonly
@native("tpy::deref_check", result={"x": "borrow"})
def deref[T](x: readonly[Deref[T]]) -> T: ...

@value_ptr_coercion
@cpp_template("{0}")
def take_ptr[T](p: Ptr[T]) -> Ptr[T]: ...

@cpp_template("::tpy::storage_t<{T}>{{}}")
def make_default[T: Default]() -> Own[T]: ...

@readonly
@cpp_template("::tpy::copy_iter({0})", result={"iterable": "adopts"})
def copy_iter[T](iterable: readonly[Iterable[T]], /) -> Iterator[Own[T]]: ...


# -- Special-handling functions (custom sema/codegen, signatures are illustrative) --

@builtin_function("tpy.copy")
def copy[T](x: T) -> Own[T]: ...

@builtin_function("tpy.own_iter")
def own_iter[T](x: T) -> T: ...

@builtin_function("tpy.try_parse")
def try_parse(enum_type, name: str): ...


# Compile-time Send/Sync assertions: `assert_send[T]()` is a zero-cost static
# check that fails compilation (with a why-not chain) when T is not Send.
# Checked in sema, elided in codegen.
@builtin_function("tpy.assert_send")
def assert_send[T]() -> None: ...

@builtin_function("tpy.assert_sync")
def assert_sync[T]() -> None: ...
