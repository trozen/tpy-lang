# The names a default reads are the scope's it is written in, and a
# narrowing default lands in the member its explicit argument does.
from typing import Any, Final
from tpy import int8, int16, int32, int64
from tuple_mod import PAIR

# A module constant named like a method's receiver.
self: Final[int32] = 17
KN: Final[int64] = 4


class Scope:
    # The class body reads the module's `self`, not the object built.
    x: int32 = self  # tpyc: ok
    # The C++ pins `make_any(int32_t(<module>::self))`; an `Any` field read
    # is refused by the lowering, so it is not printed.
    a: Any = self  # tpyc: ok

    def __init__(self) -> None:
        pass

    def get(self, x: int32 = self) -> int32:  # tpyc: ok
        return x


def twin_self() -> int32:
    v: int32 = self
    return v


# An imported tuple constant as a parameter default reads the import.
def pair(x: tuple[int32, int32] = PAIR, y: int32 = 0) -> int32:  # tpyc: ok
    return x[0] * 10 + x[1]


# A narrowing constant at an optional slot is checked against its payload.
def opt_nar(x: int32 | None = KN, y: int32 = 0) -> str:  # tpyc: ok
    return f"{x}"


# An `int` at a union of fixed widths lands in the member the argument does.
def un_nar(x: int16 | int8 = int(4), y: int32 = 0) -> str:  # tpyc: ok
    return f"{x}"


# A type parameter's slot, bound at the call, is judged as the landed one.
def gopt[T](a: T, x: T | None = KN) -> str:  # tpyc: ok
    return f"{x}"


def plain_nar(x: int32 = KN) -> int32:  # tpyc: ok
    return x


class OptNar:
    v: int32 | None = KN  # tpyc: ok
    w: int32 | None

    def __init__(self) -> None:
        self.w = KN


class Box[T]:
    K: Final[int32] = 4
    # A generic class's own constant at a concrete field and parameter:
    # the class scope reads it (`Box::K` inside the template).
    v: int32 = K  # tpyc: ok

    def __init__(self) -> None:
        pass

    def get(self, v: int32 = K) -> int32:  # tpyc: ok
        return v

    # A parameter named like the constant: its default is the constant.
    def same(self, K: int32 = K) -> int32:  # tpyc: ok
        return K


class Plain:
    K: Final[int32] = 5
    v: int32 = K  # tpyc: ok

    def __init__(self) -> None:
        pass

    def get(self, v: int32 = K) -> int32:  # tpyc: ok
        return v


def main() -> None:
    b = Box[int32]()
    print("own-const", b.v, b.get(), b.get(b.K), b.same(), b.same(b.K))
    p = Plain()
    print("own-plain", p.v, p.get(), p.get(Plain.K))
    c = Scope()
    print("scope", c.x, c.get(), twin_self())
    print("pair", pair(), pair(y=1), pair(PAIR))
    print("opt-nar", opt_nar(), opt_nar(y=1), opt_nar(KN), plain_nar())
    print("un-nar", un_nar(), un_nar(y=1), un_nar(int(4)))
    print("gopt", gopt(1), gopt(1, KN))
    o = OptNar()
    print("opt-field", o.v, o.w)
