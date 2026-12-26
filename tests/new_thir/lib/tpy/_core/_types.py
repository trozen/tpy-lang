__tpy__ = {"cpp_namespace": "tpystd::tpy"}
from .._typing import Protocol, Self
from .._bootstrap._decorators import readonly, pure
from .._bootstrap._extern import native, builtin_type


class Comparable(Protocol):
    @readonly
    def __lt__(self, other: Self) -> bool: ...


class Equatable(Protocol):
    @readonly
    def __eq__(self, other: Self) -> bool: ...


@builtin_type("tpy.int32")
@native("int32_t")
class int32(Comparable, Equatable):
    def __add__(self, other: int32) -> int32: ...
    def __sub__(self, other: int32) -> int32: ...
    def __mul__(self, other: int32) -> int32: ...
    def __neg__(self) -> int32: ...
    @readonly
    @pure
    def __eq__(self, other: int32) -> bool: ...
    @readonly
    @pure
    def __lt__(self, other: int32) -> bool: ...
