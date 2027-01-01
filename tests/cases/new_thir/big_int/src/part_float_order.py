# An operator turns an `int` into a float when both of its operands are there: what the right one
# does is done before the left one is looked at again. That it may be too large is
# `panic_int_as_float_order`.
from typing import ClassVar
from tpy import *


class Box:
    total: ClassVar[int] = 7
    x: float = 1.0
    n: int = 5

    def __getitem__(self, k: int32) -> float:
        return self.x

    def __setitem__(self, k: int32, x: float) -> None:
        self.x = x


def say(x: float) -> float:
    print("say", x)
    return x


def made() -> int:
    print("made")
    return 3


def grown(b: Box) -> float:
    Box.total += 100
    b.n += 100
    return 0.5


def operator(n: int) -> float:
    return n + say(1.5)


def nested(n: int, x: float) -> float:
    return x * (n - x * say(2.0))


def name(n: int, x: float) -> float:
    x += n * say(0.5)
    return x


def places(n: int, b: Box) -> None:
    b.x += n + say(2.5)
    b[1] += n - say(3.5)


def quotient(n: int, x: float) -> float:
    # The division may fail, and does so first.
    return n + 1.0 / x


def quiet(n: int, m: int, x: float, b: Box) -> float:
    # Nobody can tell when these right operands run: what fails in them fails as the left one.
    return (n + x) * (n - b.x) + (n + m * x)


def whole(n: int) -> float:
    return n // say(2.0) + n % say(4.0)


class Numbers:
    n: int = 9

    def __getitem__(self, k: int32) -> int:
        return self.n + k

    def grown(self) -> float:
        self.n += 100
        return 0.5


def key(k: int32) -> int32:
    print("key", k)
    return k


def element(a: Numbers) -> float:
    return a[key(1)] + a.grown()


def class_variable() -> float:
    # The right operand changes what the left one has read.
    return Box.total + grown(Box())


def field(b: Box) -> float:
    return b.n + grown(b)


def kept(b: Box) -> float:
    # Nothing changes the number, so it is not copied.
    return b.n + say(4.5)


def both() -> float:
    return made() + say(5.5)


def written(n: int) -> float:
    # Here the operand is converted, before the other one runs.
    return float(n) + say(6.5)


def float_order() -> None:
    b = Box()
    x = operator(2)
    print("operator", x)
    x = nested(3, 0.5)
    print("nested", x)
    x = name(3, 0.25)
    print("name", x)
    places(3, b)
    print("places", b.x)
    print("quotient", quotient(3, 2.0))
    print("quiet", quiet(3, 4, 0.5, b))
    x = whole(7)
    print("whole", x)
    x = element(Numbers())
    print("element", x)
    print("class_variable", class_variable())
    print("field", field(b))
    x = kept(b)
    print("kept", x)
    x = both()
    print("both", x)
    x = written(4)
    print("written", x)
