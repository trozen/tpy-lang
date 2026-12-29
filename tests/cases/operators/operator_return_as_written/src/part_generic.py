# `-> readonly[T]` from an operator or a @pure method of a generic
# class: a borrow at a reference type, the value itself at int32. A `T` element
# of a returned tuple is what the type argument makes it.
from __future__ import annotations
from tpy import Own, auto_readonly, int32, pure, readonly


class Item:
    def __init__(self, n: int32) -> None:
        self.n = n


class Cup[T]:
    def __init__(self, v: Own[T]) -> None:
        self.v = v

    def __pos__(self) -> readonly[T]:
        return self.v  # tpyc: ok

    @pure
    def get(self) -> readonly[T]:
        return self.v  # tpyc: ok

    # tuple_readonly: a readonly method, at a value type
    @readonly
    def entry(self) -> tuple[T, int32]:
        return (self.v, 1)  # tpyc: ok


class Mug[T]:
    def __init__(self, v: Own[T]) -> None:
        self.v = v

    # tuple_property: at a value type and at a class
    @property
    def pair(self) -> tuple[T, int32]:
        return (self.v, 1)  # tpyc: ok

    # tuple_auto: at a value type and at a class
    @auto_readonly
    def both(self) -> tuple[T, int32]:
        return (self.v, 2)  # tpyc: ok


# tuple_function: a readonly parameter's element, at a value type
def first[T](xs: readonly[list[T]]) -> tuple[T, int32]:
    return (xs[0], 1)  # tpyc: ok


def main() -> None:
    c = Cup(Item(1))
    a = +c
    b = c.get()
    c.v.n = 8
    print("borrow", a.n, b.n)
    k = Cup(4)
    n = +k
    n += 1  # tpyc: ok
    print("value", n, k.get() + 1, +k)
    print("tuple_readonly", k.entry())
    m = Mug(3)
    print("tuple_property", m.pair)
    print("tuple_auto", m.both())
    o = Mug(Item(5))
    q = o.pair
    q[0].n += 1
    print("tuple_property class", o.v.n)
    r = o.both()
    r[0].n += 1
    print("tuple_auto class", o.v.n)
    print("tuple_function", first([7, 8]))
