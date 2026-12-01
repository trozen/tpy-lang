# Bindings that write their argument, one that reads it, and one whose
# `Sized` parameter no binding can write through.
__tpy__ = {"includes": ["native_types.hpp"]}
from typing import Sized
from tpy import int32, readonly
from tpy.extern import cpp_template, native


@cpp_template("({0}.clear())")
def clear_any[T](v: T) -> None: ...


@native("clear_native")
def clear_native[T](v: T) -> None: ...


@readonly
@cpp_template("(static_cast<void>({0}))")
def look[T](v: T) -> None: ...


@native("size_of")
def size_of(x: Sized) -> int32: ...
