# A subscript through a @native `__getitem__` returning a borrowed
# `Item | None` holds the pointer its explicit call does.
__tpy__ = {"includes": ["native_types.hpp"]}
from tpy import int32, readonly
from tpy.extern import native, native_field, cpp_template


@native("nb::Item")
class Item:
    n: int32 = native_field("n_")


@native("nb::Bag")
class Bag:
    def __init__(self) -> None: ...

    @cpp_template("{self}.find({0})")
    def __getitem__(self, i: int32) -> Item | None: ...

    @readonly
    @cpp_template("{self}.n_at({0})")
    def n_at(self, i: int32) -> int32: ...


def reseat(c: Bag) -> None:
    # The reassignment from the subscript.
    q: Item | None = None
    q = c[1]  # tpyc: ok
    if q is not None:
        q.n = 8
    print("reseat", c.n_at(1))


def decl(c: Bag) -> None:
    # The declaration from the subscript.
    q = c[0]  # tpyc: ok
    if q is not None:
        q.n = 7
    print("decl", c.n_at(0))


def ret(c: Bag, i: int32) -> Item | None:
    # The return of the subscript.
    return c[i]  # tpyc: ok


def explicit(c: Bag) -> None:
    # The explicit call, reassigned and declared, as the subscripts above.
    q: Item | None = None
    q = c.__getitem__(1)  # tpyc: ok
    if q is not None:
        q.n = 11
    r = c.__getitem__(0)  # tpyc: ok
    if r is not None:
        r.n = 10
    print("explicit", c.n_at(0), c.n_at(1))


def main() -> None:
    c = Bag()
    reseat(c)
    decl(c)
    r = ret(c, 1)
    if r is not None:
        r.n = 9
    print("ret", c.n_at(1), ret(c, 5) is None)
    explicit(c)


main()
