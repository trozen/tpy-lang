# A value read of an integer constant generic `N` is a value of the default
# int (int32 here), converted once where it is read; a widening sink converts
# straight from `N`. Positions: method, nested def, lambda (module level does
# not apply: `N` is class-scoped); constructor in part_ctor, generator / async
# / genexpr bodies in part_resumable, template headers in part_headers and
# part_covariant, a shadowed module global in part_shadow, an operator of a
# class with an integer parameter in part_operator.
from tpy import Array, Fn, dispatch, int32, int64, uint8

import part_ctor
import part_covariant
import part_headers
import part_operator
import part_resumable
import part_shadow


@dispatch
def pick(x: int32) -> str:
    return "int32"


@dispatch
def pick(x: int) -> str:
    return "int"


@dispatch
def take(x: uint8) -> str:
    return "uint8"


@dispatch
def take(x: int64) -> str:
    return "int64"


class Holder[T]:
    def __init__(self, x: T) -> None:
        # A bare `T` field may hold a reference type: the store warns.
        self.x = x  # tpyc: warning(/may copy T into field/)


def call(f: Fn[[], int32]) -> int32:
    return f()


class Box[N: int]:
    def run(self) -> None:
        # Operators compute in int32.
        print("ops", -N, ~N, N + 1, N < 5)  # tpyc: ok
        x = 0
        # The augmented operand is an int32.
        x += N  # tpyc: ok
        print("aug", x)
        # A generic record's `T` binds to int32.
        h = Holder(N)  # tpyc: ok
        print("holder", h.x)
        # The constructors take the int32 variant.
        print("ctor", float(N), str(N), int32(N))  # tpyc: ok
        # A wider declaration converts from `N` itself.
        c: int64 = N  # tpyc: ok
        print("decl", c)
        # Overloads rank `N` as an int32: it widens to int64, not to uint8.
        print("fn", pick(N), take(N))  # tpyc: ok

    def nested(self) -> None:
        def inner() -> int64:
            # A return at int64 converts from `N` itself.
            return N  # tpyc: ok

        print("nested", inner())
        # A lambda's body reads `N` as an int32.
        print("lambda", call(lambda: N * 2))  # tpyc: ok


class Small[M: int]:
    def run(self) -> None:
        # A narrowing constructor checks the int32 value.
        print("small", uint8(M))  # tpyc: ok


class Base[N: int]:
    @staticmethod
    def first(xs: Array[int32, N]) -> int32:
        return xs[0]


class Child[K: int](Base[K]):
    pass


def inherited_static() -> None:
    xs = Array[int32, 3]([4, 5, 6])
    # A static inherited through `Base[K]` binds the base's `N` to the
    # argument's extent.
    print("inherited static", Child.first(xs))  # tpyc: ok


def main() -> None:
    Box[3]().run()
    Box[3]().nested()
    Box[16777217]().run()
    Small[200]().run()
    inherited_static()
    part_ctor.main()
    part_resumable.main()
    part_headers.main()
    part_covariant.main()
    part_shadow.main()
    part_operator.main()


main()
