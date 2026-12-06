# A generic slot at `T = Ptr[C]` takes the pointer by value, as the
# monomorphic `Ptr[C]` parameter does (constructor and escaping closure).
from typing import Callable
from tpy import Ptr, int32


class C:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __str__(self) -> str:
        return "C(" + str(self.n) + ")"


class Holder[T]:
    p: T

    def __init__(self, p: T) -> None:
        self.p = p  # tpyc: warning(/may copy T into field/)

    def get(self) -> T:
        return self.p


def take_ptr(c: C) -> Ptr[C]:
    return c


def gen[T](x: T) -> Callable[[str], None]:
    def g(tag: str) -> None:
        print(tag, x)
    return g


def helper(c: C) -> Callable[[str], None]:
    p: Ptr[C] = take_ptr(c)
    return gen(p)  # the closure holds the pointer value  # tpyc: ok


def main() -> None:
    cs = [C(1), C(2)]
    h = Holder[Ptr[C]](cs[1])  # a fresh pointer at the constructor's T  # tpyc: ok
    cs[1].n = 5
    print("ptr ctor", h.get().n)
    c = C(3)
    f = helper(c)
    f("ptr capture")
