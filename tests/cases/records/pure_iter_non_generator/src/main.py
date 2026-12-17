# A `@pure` / `@auto_readonly` `__iter__` returning `iter(...)`: its Iterator result is not
# readonly, so the class iterates as its generator twin does.
from typing import Iterator
from tpy import Own, auto_readonly, int32, pure


class Pure:
    ns: list[int32]

    def __init__(self) -> None:
        self.ns = [1, 2, 3]

    @pure
    def __iter__(self) -> Iterator[int32]:  # tpyc: ok
        return iter(self.ns)


class PureGen:
    ns: list[int32]

    def __init__(self) -> None:
        self.ns = [1, 2, 3]

    # The generator twin of `Pure.__iter__`.
    @pure
    def __iter__(self) -> Iterator[int32]:  # tpyc: ok
        for n in self.ns:
            yield n


class Auto:
    ns: list[int32]

    def __init__(self) -> None:
        self.ns = [4, 5]

    @auto_readonly
    def __iter__(self) -> Iterator[int32]:  # tpyc: ok
        return iter(self.ns)


def mk() -> Own[list[int32]]:
    return [10, 11, 12]


def main() -> None:
    p = Pure()
    # The subject: `for` and `next` over the non-generator `@pure __iter__`.
    for x in p:
        print("pure_for", x)
    it = p.__iter__()
    print("pure_next", next(it, -1))
    print("pure_list", list(p))
    # A comprehension over the explicit call.
    print("pure_comp", [x + 1 for x in p.__iter__()])
    # A generator expression over the explicit call.
    print("pure_genexpr", sum(x for x in p.__iter__()))
    for x in PureGen():
        print("twin_for", x)
    a = Auto()
    for x in a:
        print("auto_for", x)
    # The list behind the iterator is the object's own: a later append shows.
    a.ns.append(6)
    print("auto_list", list(a))
    # A nested def handing out an iterator over a temporary argument: the
    # list lives while the iterator does (read after the statement).
    def view(xs: list[int32]) -> Iterator[int32]:
        return iter(xs)

    v = view([7, 8, 9])  # tpyc: ok
    print("nested_view", next(v, -1), next(v, -1))
    # The nested def as a comprehension's source over a temporary list.
    print("nested_view_comp", [x for x in view(mk())])  # tpyc: ok
    # The non-generator `__iter__` of a temporary object: the object lives
    # while the iterator does (read after the statement).
    t = iter(Pure())  # tpyc: ok
    print("temp_iter", next(t, -1), list(t))


main()
