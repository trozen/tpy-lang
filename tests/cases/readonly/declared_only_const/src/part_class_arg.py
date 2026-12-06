# A generic class formed at a readonly argument keeps `readonly` in its
# identity, as a generic function does; its field owns a copy (warned).
from tpy import Own, copy, readonly


class Item:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class Keep[T]:
    def __init__(self, v: T) -> None:
        self.v = v  # tpyc: warning(/may copy T into field/)

    def get(self) -> T:
        return self.v

    def same(self, other: T) -> T:
        return other


class Wrap[T]:
    k: Keep[T]

    def __init__(self, v: T) -> None:
        # A forwarding constructor forms the class at its own `T`.
        self.k = Keep[T](v)


def ro(c: readonly[Item]) -> int:
    # The constructor and the method take `c` readonly, at its class's T.
    k = Keep[readonly[Item]](c)  # tpyc: ok
    w = Wrap[readonly[Item]](c)  # tpyc: ok
    return k.get().n + k.same(c).n + w.k.get().n


def main() -> None:
    c = Item(2)
    print("v ro", ro(c))
    k = Keep[readonly[Item]](c)
    c.n = 5
    # The method's result is the caller's object: the write is seen.
    print("v after", k.same(c).n)
    copy_main()


def keep_copy[T](x: T) -> Own[Keep[T]]:
    # An explicit copy handed to the class's open `T` parameter.
    return Keep[T](copy(x))  # tpyc: ok


def copy_main() -> None:
    c = Item(5)
    k = keep_copy(c)
    k.v.n = 9
    # The class holds the copy: the caller's object is unchanged.
    print("v copy", c.n, k.v.n)
