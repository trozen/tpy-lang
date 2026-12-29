# A local annotated `A | None` set to None by a nested def, or rebound to the
# new object one returns: a capture live across the call keeps the old object.
from typing import Iterator

from tpy import Own, int32, readonly


class A:
    n: int32
    s: str

    def __init__(self, n: int32) -> None:
        self.n = n
        self.s = "a string too long for the inline buffer " + str(n)


def find(n: int32) -> Own[A] | None:
    if n > 0:
        return A(n)
    return None


def find_ro(n: int32) -> Own[readonly[A]] | None:
    if n > 0:
        return A(n)
    return None


# none: the nested def sets the local to None while `x` is live.
def set_none() -> None:
    m: A | None = find(2)

    def reset() -> None:
        nonlocal m
        m = None  # tpyc: ok

    match m:
        case A() as x:
            reset()
            x.n += 1
            print("none", x.n, x.s)
        case _:
            print("none other")
    print("none", m is None)


# new: the nested def returns the object and the outer function assigns it.
def set_new() -> None:
    m: A | None = find(2)

    def renew() -> Own[A] | None:
        return find(7)

    match m:
        case A() as x:
            m = renew()  # tpyc: ok
            x.n += 1
            print("new", x.n, x.s)
        case _:
            print("new other")
    if m is not None:
        print("new", m.n, m.s)


# param: an owned parameter is held in an annotated local first.
def param(p: Own[A] | None) -> None:
    m: A | None = p

    def reset() -> None:
        nonlocal m
        m = None  # tpyc: ok

    if m is not None:
        x = m
        reset()
        x.n += 1
        print("param", x.n, x.s)
    print("param", m is None)


# readonly: a readonly object.
def set_readonly() -> None:
    m: readonly[A] | None = find_ro(4)

    def reset() -> None:
        nonlocal m
        m = None  # tpyc: ok

    match m:
        case A() as x:
            reset()
            print("readonly", x.n, x.s)
        case _:
            print("readonly other")


# generator: the local lives in the generator across the yield.
def gen() -> Iterator[int32]:
    m: A | None = find(5)

    def reset() -> None:
        nonlocal m
        m = None  # tpyc: ok

    if m is not None:
        x = m
        yield x.n
        reset()
        x.n += 1
        yield x.n
    print("generator", m is None)


# delete: `del` only unbinds the name, on an owned local too.
def delete() -> None:
    m = find(6)

    def drop() -> None:
        nonlocal m
        del m  # tpyc: ok

    match m:
        case A() as x:
            drop()
            print("delete", x.n, x.s)
        case _:
            print("delete other")


def main() -> None:
    set_none()
    set_new()
    param(find(3))
    set_readonly()
    for n in gen():
        print("generator", n)
    delete()


main()
