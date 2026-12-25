# A parameter, a result, a field and a class of every kind there is; what the
# declarations of this program look like is in expected.txt.
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Iterable, Iterator, Protocol, TypedDict, Unpack

from tpy.extern import native
from tpy import (
    Array, Equatable, Own, ReferenceType, ValueType, char, dynamic, float32, int32, noalloc,
    nocopy, readonly, uint8,
)


class Color(Enum):
    RED = 1
    BLUE = 2

    def code(self) -> int32:
        return 1


class P:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    @property
    def twice(self) -> int32:
        return self.n * 2

    @twice.setter
    def twice(self, x: int32) -> None:
        self.n = x

    @classmethod
    def make(cls, n: int32) -> Own["P"]:
        return P(n)

    @staticmethod
    def zero() -> int32:
        return 0

    @readonly
    def look(self, o: "P") -> int32:
        return self.n + o.n

    @readonly
    def total(self, xs: Iterable[int32], ys: Iterable[Own[int32]]) -> int32:
        return 1

    def change(self) -> None:
        self.n = 1


class Copies:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __copy__(self) -> Own["Copies"]:
        return Copies(self.n)


@nocopy
class Only:
    names: list[str]

    def __init__(self) -> None:
        self.names = []


class HoldsOnly:
    only: Only

    def __init__(self, only: Own[Only]) -> None:
        self.only = only


class Point(ValueType):
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x

    def left(self) -> int32:
        return self.x

    @readonly
    def right(self) -> int32:
        return self.x


class Pair[T]:
    a: T
    b: list[T]

    def __init__(self, a: Own[T], b: Own[list[T]]) -> None:
        self.a = a
        self.b = b

    @staticmethod
    def count() -> int32:
        return 2

    def only[T: ValueType](self) -> int32:
        return 2


class Copier[T]:
    a: list[T]

    def __init__(self) -> None:
        self.a = []

    def __copy__(self) -> Own["Copier[T]"]:
        return Copier[T]()


class Cell[T: ValueType]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def same[T: Equatable](self, v: T) -> bool:
        return self.v == v


class Box[T: ReferenceType]:
    v: list[T]

    def __init__(self) -> None:
        self.v = []


class Grid[T, N: int]:
    cells: list[Array[T, N]]


class Plain:
    n: int32
    name: str


class WithDefault:
    n: int32 = 5


class HoldsDefault:
    w: WithDefault

    def __init__(self, w: Own[WithDefault]) -> None:
        self.w = w


class NotFromNothing:
    p: P


class OneOfTwo:
    n: int32

    def __init__(self, t: tuple[int32, int32]) -> None:
        self.n = t[0]

    def get(self) -> int32:
        return self.n


class HoldsPair:
    t: tuple[int32, int32]

    def __init__(self) -> None:
        self.t = (1, 2)

    @staticmethod
    def two() -> int32:
        return 2


class Child(P):
    @staticmethod
    def one() -> int32:
        return 1


class HoldsChild:
    c: Child

    def __init__(self, c: Own[Child]) -> None:
        self.c = c

    @staticmethod
    def three() -> int32:
        return 3


class Fields(TypedDict):
    a: int32


class HasN(Protocol):
    n: int32


class Shape(Protocol):
    @readonly
    def area(self) -> int32: ...

    def grow(self, by: P) -> None: ...


@dynamic
class Later(Protocol):
    def run(self) -> None: ...


class Shape2(Shape, Protocol):
    def more(self) -> int32: ...


@dataclass
class Data:
    a: int32
    xs: list[int32] = field(default_factory=list)


def of_every_type(i: int32, u: uint8, n: int, f: float, f32: float32, b: bool, c: char, s: str,
                  bs: bytes) -> float32:
    return f32


def lent(p: P, xs: list[P], a: Array[P, 3], v: Point) -> P:
    return p


def lent_readonly(p: readonly[P], xs: readonly[list[P]]) -> readonly[P]:
    return p


def handed_over_readonly(p: Own[readonly[P]]) -> None:
    pass


def lent_inside(xs: list[readonly[P]]) -> None:
    pass


def handed_over(p: Own[P], s: Own[str], xs: Own[list[P]]) -> Own[P]:
    return p


def of_any[T](a: T, b: readonly[T], c: Own[T]) -> T:
    return a


def of_any_owned[T](c: Own[T]) -> Own[T]:
    return c


def of_values[T: ValueType](a: T) -> T:
    return a


def of_objects[T: ReferenceType](a: T) -> int32:
    return 0


def of_lengths[N: int](a: Array[int32, N]) -> int32:
    return 0


def shaped(a: Shape, b: readonly[Shape], c: Own[Shape]) -> int32:
    return b.area()


def with_fields(h: HasN) -> int32:
    return 1


def taking(xs: Iterable[P], ys: Iterable[Own[P]]) -> None:
    pass


def taking_readonly(xs: readonly[Iterable[Own[P]]]) -> None:
    pass


def many_of(xs: Iterable[P], more: Later) -> None:
    pass


@native("shapes::unknown")
def unknown(xs: list[P], ys: readonly[list[P]]) -> int32: ...


@native("shapes::only_its_arguments", transient=True)
def only_its_arguments(xs: list[P], ys: readonly[list[P]], zs: Own[list[P]], us: Iterable[P],
                       ws: Iterable[Own[P]], n: int32) -> int32: ...


@noalloc
def never_allocates(n: int32) -> int32:
    return n


def many(*xs: int32) -> int32:
    return 1


def named(**xs: Unpack[Fields]) -> int32:
    return 1


async def later(n: int32) -> int32:
    return n


def counting(n: int32) -> Iterator[int32]:
    yield n


def color(c: Color) -> int32:
    return 1


def may_be(p: P | None) -> int32:
    return 1


def either(x: int32 | str) -> int32:
    return 1


def of_holder(h: HoldsChild) -> int32:
    return 1


def pairs(xs: list[tuple[int32, int32]]) -> int32:
    return 1


def calls(f: Callable[[int32], int32]) -> int32:
    return f(1)


def main() -> None:
    print(P(1).n, Plain().n)


main()
