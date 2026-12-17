# A type parameter binds its name in the generic's body: a read there finds
# the type parameter, never the module's binding of the same spelling.
from typing import cast
from tpy import Fn, copy, int32
import part_resumable
import part_flow
import part_defaults
import part_kinds
import part_frame


def T() -> int32:
    return 100


# free function: the cast target is the type parameter, not the module's def
def free[T](x: T) -> T:
    return cast(T, x)  # tpyc: ok


# method and ctor: a class's type parameter
class Box[T]:
    v: T
    same: bool

    def __init__(self, v: T) -> None:
        self.v = copy(v)
        self.same = cast(T, v) == v  # tpyc: ok

    def get(self) -> T:
        return cast(T, self.v)  # tpyc: ok


# nested def / closure: the enclosing generic's type parameter
def outer[T](x: T) -> int32:
    def inner() -> int32:
        return 1 if cast(T, x) == x else 0  # tpyc: ok
    return inner()


# lambda and comprehension: the enclosing generic's type parameter
def apply(f: Fn[[], int32]) -> int32:
    return f()


def scoped[T](xs: list[T]) -> int32:
    n = len([1 for y in xs if cast(T, y) == y])  # tpyc: ok
    for x in xs:
        n += apply(lambda: 1 if cast(T, x) == x else 0)  # tpyc: ok
    return n


def main() -> None:
    print("free", free(5))
    b = Box(6)
    print("ctor/method", b.same, b.get())
    print("nested", outer(8))
    print("lambda/comprehension", scoped([1, 2]))
    print("module", T())
    part_resumable.main()
    part_flow.main()
    part_defaults.main()
    part_kinds.main()
    part_frame.main()


main()
