__tpy__ = {"mod": "native",
           "cpp_namespace": "tpystd::builtins"}
from .._typing import Self, Iterator, Iterable
from .._bootstrap._decorators import readonly, pure, Own, auto_readonly, dispatch
from .._core._types import int32, Equatable, NativeIterable
from .._bootstrap._extern import native, cpp_template, builtin_type


@builtin_type("builtins.dict_keys")
@native("tpy::dict_keys_view", borrowing_view=True)
class dict_keys[K, V](Iterable[K], NativeIterable[K]):
    @native("tpy::__len__", function=True)
    @pure
    @readonly
    def __len__(self) -> int32: ...

    @native("tpy::__iter__", function=True)
    @pure
    @readonly
    def __iter__(self) -> Iterator[K]: ...

    @native("contains", args={"key": "compared"})
    @pure
    @readonly
    def __contains__(self, key: K) -> bool: ...


@builtin_type("builtins.dict_values")
@native("tpy::dict_values_view", borrowing_view=True)
class dict_values[K, V](Iterable[V], NativeIterable[V]):
    @native("tpy::__len__", function=True)
    @pure
    @readonly
    def __len__(self) -> int32: ...

    @native("tpy::__iter__", function=True)
    @pure
    @readonly
    def __iter__(self) -> Iterator[V]: ...

    @native("contains", args={"value": "compared"})
    @pure
    @readonly
    def __contains__(self, value: V) -> bool: ...


@builtin_type("builtins.dict_items")
@native("tpy::dict_items_view", borrowing_view=True,
        _iter_yields_ref_tuple_proxies=True)
class dict_items[K, V](Iterable[tuple[K, V]], NativeIterable[tuple[K, V]]):
    @native("tpy::__len__", function=True)
    @pure
    @readonly
    def __len__(self) -> int32: ...

    @native("tpy::__iter__", function=True)
    @pure
    @readonly
    def __iter__(self) -> Iterator[tuple[K, V]]: ...

    @native("contains")
    @pure
    @readonly
    def __contains__(self, item: tuple[K, V]) -> bool: ...


@builtin_type("builtins.dict")
@native("tpy::ordered_map", indirecting=True, elements=True)
class dict[K, V](Iterable[K], NativeIterable[K]):
    @dispatch
    @pure
    @readonly
    @cpp_template("::tpy::ordered_map<{K}, {V}>()")
    def __init__(self) -> None: ...

    @dispatch
    @pure
    @readonly
    @cpp_template("::tpy::dict_construct<{K}, {V}>({0})")
    def __init__(self, iterable: Iterable[Own[tuple[K, V]]], /) -> None: ...

    # A mutable dict lends its keys mutably, as CPython does; a readonly one
    # lends them readonly.
    @dispatch
    @native("tpy::__iter__", function=True)
    @pure
    @auto_readonly
    def __iter__(self) -> Iterator[auto_readonly[K]]: ...

    @dispatch
    @native("tpy::own_iter", function=True)
    def __iter__(self: Own[Self]) -> Iterator[Own[K]]: ...

    @native("tpy::__len__", function=True)
    @pure
    @readonly
    def __len__(self) -> int32: ...

    # Pure-READ methods take readonly[K]: the key is only hashed/compared, never
    # stored, so a readonly key is safe. __setitem__/setdefault store K (mutable).
    @native("tpy::__getitem__", function=True, args={"key": "compared"}, element_access=True)
    @pure
    @auto_readonly
    def __getitem__(self, key: readonly[K]) -> auto_readonly[V]: ...

    @native("tpy::__setitem__", function=True, element_access=True,
            args={"self": "writes", "key": "stored", "value": "stored"})
    def __setitem__(self, key: K, value: Own[V]) -> None: ...

    @native("tpy::__delitem__", function=True, args={"key": "compared"}, element_access=True)
    def __delitem__(self, key: readonly[K]) -> None: ...

    @native("contains", args={"key": "compared"})
    @pure
    @readonly
    def __contains__(self, key: readonly[K]) -> bool: ...

    @native("tpy::__repr__", function=True)
    @pure
    @readonly
    def __repr__(self) -> str: ...

    @cpp_template("{self} == {0}")
    @pure
    @readonly
    def __eq__[V: Equatable](self, other: readonly[dict[K, V]]) -> bool: ...

    @native("tpy::container_ne", function=True)
    @pure
    @readonly
    def __ne__[V: Equatable](self, other: readonly[dict[K, V]]) -> bool: ...

    @dispatch
    @native("tpy::dict_get", function=True, args={"key": "compared"})
    @pure
    @auto_readonly
    def get(self, key: readonly[K], /) -> auto_readonly[V] | None: ...

    @dispatch
    @native("tpy::dict_get_default", function=True, args={"key": "compared"},
            result={"default": "borrow", "self": "element", "key": "none"})
    @pure
    @readonly
    def get(self, key: readonly[K], default: V, /) -> V: ...

    @dispatch
    @native("tpy::dict_pop", function=True, args={"key": "compared"})
    def pop(self, key: readonly[K], /) -> Own[V]: ...

    @dispatch
    @native("tpy::dict_pop_default", function=True, args={"key": "compared"})
    def pop(self, key: readonly[K], default: Own[V], /) -> Own[V]: ...

    @native
    def clear(self) -> None: ...

    @native("tpy::dict_update", function=True, args={"other": "stored"})
    def update(self, other: dict[K, Own[V]], /) -> None: ...

    @native("tpy::dict_update", function=True, args={"other": "stored"})
    def __ior__(self, other: dict[K, Own[V]]) -> dict[K, V]: ...

    # Returns a borrow of the stored value (CPython returns the stored
    # object), so `d.setdefault(k, []).append(x)` mutates the dict. The
    # bare `-> V` (not `Own[V]`) is what makes the result alias.
    @native("tpy::dict_setdefault", function=True, args={"key": "stored", "default": "stored"})
    def setdefault(self, key: K, default: Own[V], /) -> V: ...

    @native("tpy::dict_keys", function=True)
    @pure
    @auto_readonly
    def keys(self) -> dict_keys[auto_readonly[K], V]: ...

    @native("tpy::dict_values", function=True)
    @pure
    @auto_readonly
    def values(self) -> dict_values[K, auto_readonly[V]]: ...

    @native("tpy::dict_items", function=True)
    @pure
    @auto_readonly
    def items(self) -> dict_items[auto_readonly[K], auto_readonly[V]]: ...
