# An `__init__` is inert only when nothing it evaluates can run user code:
# a dunder a builtin conversion or an operator dispatches to, a field it
# leaves to default construction, a type argument's `__init__`. Each section
# warns beside its nearest silent shape.
from tpy import ValueType, int32
from fixtures import Noisy


class Talks(ValueType):
    n: int32

    def __init__(self, n: int32 = 0) -> None:
        self.n = n

    def __str__(self) -> str:
        print("talks str", self.n)
        return "talks"

    def __neg__(self) -> int32:
        print("talks neg", self.n)
        return -self.n


class Shown(ValueType):
    s: str

    def __init__(self, k: Talks = Talks()) -> None:
        self.s = str(k)


class ShownInt(ValueType):
    s: str

    def __init__(self, k: int32 = 0) -> None:
        self.s = str(k)


class Negated(ValueType):
    x: int32

    def __init__(self, a: Talks = Talks(2)) -> None:
        self.x = -a


class NegatedInt(ValueType):
    x: int32

    def __init__(self, a: int32 = 2) -> None:
        self.x = -a


class Unstored(ValueType):
    n: Noisy
    y: int32

    def __init__(self, y: int32 = 0) -> None:  # tpyc: warning(/field 'n' is not initialized before the constructor body/)
        self.y = y


class UnstoredInt(ValueType):
    n: int32
    y: int32

    def __init__(self, y: int32 = 0) -> None:  # tpyc: warning(/field 'n' is not initialized before the constructor body/)
        self.y = y


class Early(ValueType):
    late: "Late"

    def __init__(self, v: int32 = 0) -> None:
        self.late = Late(v)


class Late(ValueType):
    v: int32

    def __init__(self, v: int32) -> None:
        print("late init", v)
        self.v = v


class Leaves[T: ValueType](ValueType):
    x: T
    y: int32

    def __init__(self, y: int32 = 0) -> None:
        self.y = y


def conversion(c: bool) -> None:
    # `str(k)` of a class runs its `__str__`; of an int32 it does not.
    if c:  # tpyc: warning(/runs `Shown.__init__\(\)`/)
        w = Shown(Talks(1))
    else:
        w = Shown(Talks(2))
    if c:  # tpyc: ok
        i = ShownInt(1)
    else:
        i = ShownInt(2)
    print("conversion", w.s, i.s)


def operator(c: bool) -> None:
    # `-a` of a class runs its `__neg__`; of an int32 it does not.
    if c:  # tpyc: warning(/runs `Negated.__init__\(\)`/)
        b = Negated(Talks(1))
    else:
        b = Negated(Talks(3))
    if c:  # tpyc: ok
        n = NegatedInt(1)
    else:
        n = NegatedInt(3)
    print("operator", b.x, n.x)


def unstored(c: bool) -> None:
    # a field the `__init__` leaves is default-built.
    if c:  # tpyc: warning(/runs `Unstored.__init__\(\)`/)
        u = Unstored(1)
    else:
        u = Unstored(2)
    if c:  # tpyc: ok
        v = UnstoredInt(1)
    else:
        v = UnstoredInt(2)
    print("unstored", u.y, v.y)


def generic_record(c: bool) -> None:
    # a generic record's `__init__` at its type argument.
    if c:  # tpyc: warning(/runs `Leaves.__init__\(\)`/)
        g = Leaves[Noisy](1)
    else:
        g = Leaves[Noisy](2)
    if c:  # tpyc: ok
        h = Leaves[int32](1)
    else:
        h = Leaves[int32](2)
    print("generic record", g.y, h.y)


def source_order(c: bool) -> None:
    # A body building a class defined after it: the same verdict.
    if c:  # tpyc: warning(/runs `Early.__init__\(\)`/)
        e = Early(1)
    else:
        e = Early(2)
    print("source order", e.late.v)


def main() -> None:
    conversion(True)
    operator(True)
    unstored(True)
    generic_record(True)
    source_order(True)
