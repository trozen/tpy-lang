__tpy__ = {"mod": "native",
           "cpp_namespace": "tpystd::builtins"}
from .._typing import Self, Iterator, Iterable
from .._bootstrap._decorators import readonly, pure, Own, auto_readonly, dispatch
from .._core._types import int32, Equatable, NativeIterable
from .._bootstrap._extern import native, cpp_template, builtin_type


@builtin_type("builtins.set")
@native("tpy::ordered_set", indirecting=True, elements=True)
class set[T](Iterable[T], NativeIterable[T]):
    @dispatch
    @pure
    @readonly
    @cpp_template("::tpy::ordered_set<{T}>()")
    def __init__(self) -> None: ...

    @dispatch
    @pure
    @readonly
    @cpp_template("::tpy::set_construct<{T}>({0})")
    def __init__(self, iterable: Iterable[Own[T]], /) -> None: ...

    # A mutable set lends its elements mutably, as CPython does; a readonly
    # one lends them readonly.
    @dispatch
    @native("tpy::__iter__", function=True)
    @pure
    @auto_readonly
    def __iter__(self) -> Iterator[auto_readonly[T]]: ...

    @dispatch
    @native("tpy::own_iter", function=True)
    def __iter__(self: Own[Self]) -> Iterator[Own[T]]: ...

    @native("tpy::__len__", function=True)
    @pure
    @readonly
    def __len__(self) -> int32: ...

    @native("contains", args={"value": "compared"})
    @pure
    @readonly
    def __contains__(self, value: T) -> bool: ...

    @native("insert", args={"elem": "stored"})
    def add(self, elem: Own[T], /) -> None: ...

    @native("erase", args={"elem": "compared"})
    def discard(self, elem: T, /) -> None: ...

    @native("tpy::set_remove", function=True, args={"elem": "compared"})
    def remove(self, elem: T, /) -> None: ...

    @native("tpy::set_pop", function=True)
    def pop(self) -> Own[T]: ...

    @native
    def clear(self) -> None: ...

    @native("tpy::set_copy", function=True)
    @pure
    @readonly
    def copy(self) -> Own[set[T]]: ...

    # Set algebra (return new set)
    @native("tpy::set_union", function=True)
    @pure
    @readonly
    def union(self, other: set[T], /) -> Own[set[T]]: ...

    @native("tpy::set_intersection", function=True)
    @pure
    @readonly
    def intersection(self, other: set[T], /) -> Own[set[T]]: ...

    @native("tpy::set_difference", function=True)
    @pure
    @readonly
    def difference(self, other: set[T], /) -> Own[set[T]]: ...

    @native("tpy::set_symmetric_difference", function=True)
    @pure
    @readonly
    def symmetric_difference(self, other: set[T], /) -> Own[set[T]]: ...

    # Set predicates
    @native("tpy::set_issubset", function=True)
    @pure
    @readonly
    def issubset(self, other: set[T], /) -> bool: ...

    @native("tpy::set_issuperset", function=True)
    @pure
    @readonly
    def issuperset(self, other: set[T], /) -> bool: ...

    @native("tpy::set_isdisjoint", function=True)
    @pure
    @readonly
    def isdisjoint(self, other: set[T], /) -> bool: ...

    # In-place set algebra
    @native("tpy::set_update", function=True, args={"other": "stored"})
    def update(self, other: set[T], /) -> None: ...

    @native("tpy::set_intersection_update", function=True)
    def intersection_update(self, other: set[T], /) -> None: ...

    @native("tpy::set_difference_update", function=True)
    def difference_update(self, other: set[T], /) -> None: ...

    @native("tpy::set_symmetric_difference_update", function=True, args={"other": "stored"})
    def symmetric_difference_update(self, other: set[T], /) -> None: ...

    @native("tpy::__repr__", function=True)
    @pure
    @readonly
    def __repr__(self) -> str: ...

    @cpp_template("{self} == {0}")
    @pure
    @readonly
    def __eq__[T: Equatable](self, other: readonly[set[T]]) -> bool: ...

    @native("tpy::container_ne", function=True)
    @pure
    @readonly
    def __ne__[T: Equatable](self, other: readonly[set[T]]) -> bool: ...

    # Operators (same as named methods)
    @native("tpy::set_union", function=True)
    @pure
    @readonly
    def __or__(self, other: set[T]) -> Own[set[T]]: ...

    @native("tpy::set_intersection", function=True)
    @pure
    @readonly
    def __and__(self, other: set[T]) -> Own[set[T]]: ...

    @native("tpy::set_difference", function=True)
    @pure
    @readonly
    def __sub__(self, other: set[T]) -> Own[set[T]]: ...

    @native("tpy::set_symmetric_difference", function=True)
    @pure
    @readonly
    def __xor__(self, other: set[T]) -> Own[set[T]]: ...

    # In-place operators
    @native("tpy::set_update", function=True, args={"other": "stored"})
    def __ior__(self, other: set[T]) -> set[T]: ...

    @native("tpy::set_intersection_update", function=True, args={"other": "compared"})
    def __iand__(self, other: set[T]) -> set[T]: ...

    @native("tpy::set_difference_update", function=True, args={"other": "compared"})
    def __isub__(self, other: set[T]) -> set[T]: ...

    @native("tpy::set_symmetric_difference_update", function=True, args={"other": "stored"})
    def __ixor__(self, other: set[T]) -> set[T]: ...
