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


# The result checks of the truth test the compiler builds as the call CPython
# makes (`x.__len__()` / `x.__bool__()`); the compiler calls them, never a
# program.
@native("tpy::len_truth")
@pure
def len_truth[T](n: readonly[T], /) -> bool: ...


@native("tpy::index_truth")
@pure
def index_truth[T](n: readonly[T], /) -> bool: ...


@native("tpy::bool_result_truth")
@pure
def bool_result[T](r: readonly[T], /) -> bool: ...


# The TypeError of a truth test CPython's call raises (a `__bool__`
# returning None, an uncallable `__bool__`, a call a boxed value's class
# refuses).
@native("tpy::truth_raise")
@pure
def truth_raise(message: str, /) -> bool: ...
