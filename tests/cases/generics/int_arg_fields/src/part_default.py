# Default construction read at the instance's arguments: a generic body
# constructs generics over an open extent whose element default-constructs.
from tpy import Array, Default, int32


class Ext[N: int]:
    a: Array[int32, N]


class ExtT[T, N: int]:
    a: Array[T, N]


# An __init__ leaving an open-extent field unset warns like its written-out
# twin over Array[int32, 2] (CPython has no attribute `a` there).
class Unset[N: int]:
    a: Array[int32, N]

    def __init__(self) -> None:  # tpyc: warning(/field 'a' is not initialized before the constructor body/)
        self.tag = 1

    tag: int32


# A generic parent read at the child's arguments for the Default bound.
class Base[T, N: int]:
    a: Array[T, N]


class Child[T, N: int](Base[T, N]):
    x: int32


def check[T: Default](v: T) -> None:
    print("default: ok")


class Nest[N: int]:
    o: Ext[N]


class Runner[N: int]:
    def run(self) -> None:
        # Open extent N over an int32 element: each constructs.
        Ext[N]()  # tpyc: ok
        ExtT[int32, N]()  # tpyc: ok
        Nest[N]()  # tpyc: ok
        print("open extent: ok")


class RunT[T, N: int]:
    def run(self) -> None:
        ExtT[T, N]()  # tpyc: ok
        print("open T: ok")


def main() -> None:
    Runner[2]().run()
    RunT[int32, 3]().run()
    print("unset:", Unset[2]().tag)
    check(Child[int32, 2]())  # tpyc: ok
