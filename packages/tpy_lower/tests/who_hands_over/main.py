# Classes and parameters by what they hand over, lend, copy and may be made
# from; what the declarations of this program look like is in expected.txt.
from typing import ClassVar, Iterable, Iterator, Protocol, Self, Sequence

from tpy import (
    AnyFixedInt, Array, Comparable, Copyable, Default, Equatable, Hashable, Own, ReferenceType,
    Span, SpanIter, ValueType, auto_readonly, dispatch, int32, nocopy, pure, readonly,
)
from tpy.extern import native


class P:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    @auto_readonly
    def me(self) -> "P":
        return self


@nocopy
class Only:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class Dies:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __del__(self) -> None:
        pass


class DiesAndCopies:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def __del__(self) -> None:
        pass

    def __copy__(self) -> Own["DiesAndCopies"]:
        return DiesAndCopies(self.n)


# ------------------------------------------------ what steps hand over or lend

class HandsOver:
    left: int32

    def __init__(self, left: int32) -> None:
        self.left = left

    def __iter__(self) -> "HandsOver":
        return self

    def __next__(self) -> Own[P]:
        return P(self.left)


class Lends:
    p: P

    def __init__(self, p: Own[P]) -> None:
        self.p = p

    def __iter__(self) -> "Lends":
        return self

    def __next__(self) -> P:
        return self.p


class GivesAnother:
    def __iter__(self) -> Own[HandsOver]:
        return HandsOver(1)


fallback = P(42)


class Cursor:
    def __iter__(self) -> Self:
        return self

    @dispatch
    def __next__(self) -> Own[P]:
        return P(1)

    @dispatch
    def __next__(self, x: int32) -> P:
        return fallback


@native("Over")
class Over:
    @dispatch
    @native("owned")
    def __iter__(self) -> Iterator[Own[P]]: ...

    @dispatch
    @native("lent")
    def __iter__(self, mode: int32) -> Iterator[P]: ...


@native("Shelf")
class Shelf:
    @native("at", element_access=True)
    @pure
    @readonly
    def __getitem__(self, index: int32) -> P: ...

    @native("put", element_access=True, transient=True, args={"self": "writes"})
    def __setitem__(self, index: int32, value: P) -> None: ...

    @staticmethod
    @native("Shelf::same")
    def same(p: P) -> P: ...


class Counts(ValueType):
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    @readonly
    def __iter__(self) -> Self:
        return self

    @readonly
    def __next__(self) -> int32:
        return self.n


class Repeats[T]:
    item: T

    def __init__(self, item: Own[T]) -> None:
        self.item = item

    def __iter__(self) -> "Repeats[T]":
        return self

    def __next__(self) -> T:
        return self.item


class WithParameter[T]:
    item: T

    def __init__(self, item: Own[T]) -> None:
        self.item = item

    def __iter__[U](self) -> Own["Repeats[T]"]:
        return Repeats[T](self.item)


# ------------------------------------------------------------------- protocols

class AnyValue(ValueType, Protocol):
    @readonly
    def area(self) -> int32: ...


class AnyObject(ReferenceType, Protocol):
    @readonly
    def area(self) -> int32: ...


class Supplier[T: ValueType](Protocol):
    def get(self) -> T: ...


class Feed(Protocol):
    def __iter__(self) -> Iterator[Own[P]]: ...


class Sink[T](Protocol):
    def put(self, x: T) -> None: ...


class Entire(Protocol):
    @readonly
    def all(self, a: P) -> None: ...


class Public(Protocol):
    def take_all(self, a: Iterable[Own[P]]) -> None: ...

    def take_readonly(self, a: readonly[Iterable[Own[P]]]) -> None: ...

    def lend_all(self, a: Iterable[P], b: readonly[Iterable[P]]) -> Iterator[P]: ...

    def hand_over(self) -> Iterator[Own[P]]: ...


class Gives[T](Protocol):
    def taken(self) -> Own[T]: ...

    def lent(self) -> T: ...


# --------------------------------------------------------- classes of anything

class Holder[T]:
    x: T


class OfObjects[T: ReferenceType]:
    x: T


class OfValues[T: ValueType]:
    x: T


class OfDefaults[T: Default]:
    x: T


class OfCopies[T: Copyable]:
    x: T


class OfWhole[T: AnyFixedInt]:
    x: T


class OfSubValue[T: AnyValue]:
    x: T


class HoldsList[T: Comparable]:
    xs: list[T]


class HoldsDies:
    d: Dies

    def __init__(self, d: Own[Dies]) -> None:
        self.d = d


class HoldsP[T]:
    p: P
    x: T


class HoldsArray[T]:
    xs: Array[T, 2]


class HoldsNumbers[N: int]:
    xs: Array[int32, N]


class Nested[T]:
    x: Holder[T]


class Phantom[T]:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


class GenericDies[T]:
    x: T

    def __init__(self, x: Own[T]) -> None:
        self.x = x

    def __del__(self) -> None:
        pass


class MadeFrom[T]:
    n: int32

    @readonly
    def __init__(self, xs: Iterable[Own[T]]) -> None:
        pass


class Views[T](ValueType):
    s: Span[T]

    def __init__(self, s: Span[T]) -> None:
        self.s = s


class ValuePair[T: ValueType](ValueType):
    a: T
    b: int32

    def __init__(self, a: T, b: int32) -> None:
        self.a = a
        self.b = b


class Basic:
    a: bool
    b: bytes
    c: float
    d: str


class HoldsBasic:
    a: Basic


class HoldsNone:
    xs: Array[P, 0]


class HoldsView:
    s: Span[Only]

    def __init__(self, s: Span[Only]) -> None:
        self.s = s


class Tree:
    kids: list["Tree"]
    total: ClassVar[int32] = 3

    def __init__(self) -> None:
        self.kids = []


class TreeOfOnly:
    kids: list["TreeOfOnly"]
    held: list[Only]

    def __init__(self) -> None:
        self.kids = []
        self.held = []


class DiesByDefault:
    n: int32

    def __del__(self) -> None:
        pass


class Cell[T: ValueType]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def put[T: Equatable](self, v: T) -> bool:
        same = self.v == v
        self.v = v
        return same


# ------------------------------------------------------------------- functions

def take(xs: Iterable[Own[P]]) -> None:
    pass


def take_own(xs: Own[Iterable[Own[P]]]) -> None:
    pass


def forward(xs: Iterable[Own[P]]) -> None:
    take(xs)


def take_any[T](xs: Iterable[Own[T]]) -> None:
    pass


def run(c: Cursor) -> None:
    take(c)


def run_over(c: Over) -> None:
    take(c)


def run_feed(c: Feed) -> None:
    pass


def in_sequence(xs: Sequence[Own[P]]) -> None:
    pass


def use_sink(s: Sink[Own[P]]) -> None:
    s.put(P(1))


@readonly
def readonly_elements(xs: Iterable[Own[P]]) -> None:
    pass


@native("tests::promises", transient=True)
@readonly
def promises(xs: Iterable[P], ys: list[P]) -> None: ...


@native("tests::takes_over", transient=True)
def takes_over(xs: Own[Iterable[P]]) -> None: ...


def steps_readonly(xs: list[P]) -> readonly[Iterator[P]]:
    return iter(xs)


def owns_holder(h: Holder[Own[P]]) -> None:
    pass


def gives_owned() -> Own[Phantom[Own[P]]]:
    return Phantom[Own[P]](1)


def gives_plain() -> Own[Phantom[P]]:
    return Phantom[P](1)


def lends_holder(h: Holder[P]) -> None:
    pass


def update(a: dict[int32, P], b: dict[int32, P]) -> None:
    a.update(b)
    print(len(b))


def see(x: SpanIter[int32]) -> None:
    pass


def see_own(x: Own[SpanIter[int32]]) -> None:
    pass


def see_twice(x: SpanIter[int32]) -> None:
    see(x)
    see(x)


def two_views(s: Span[Only]) -> int32:
    t = s
    return len(t) + len(s)


def two_keys(d: dict[int32, Only]) -> int32:
    a = d.keys()
    b = a
    return len(a) + len(b)


def of_value[T: ValueType](x: T) -> T:
    return x


def of_sub_value[T: AnyValue](x: T, n: int32) -> int32:
    of_value(x)
    if n == 0:
        return x.area()
    return of_sub_value(x, n - 1)


def smallest[T: AnyValue](xs: list[T]) -> T:
    return xs[0]


def lowest[T: AnyValue](x: T) -> T:
    y = x
    return y


def of_object[T: ReferenceType](x: T) -> None:
    pass


def of_sub_object[T: AnyObject](x: T) -> None:
    of_object(x)


def of_another[T: ReferenceType, U: T](x: T, y: U) -> None:
    of_object(y)


def of_another_value[T: ValueType, U: T](x: T, y: U) -> T:
    return x


def of_whole[T: AnyFixedInt](x: T) -> T:
    return x


def of_class[T: P](x: T) -> T:
    return x


def of_number[T: int32](x: T) -> T:
    return x


def of_text[T: str](x: T) -> T:
    return x


def of_length[T, N: int](x: Array[T, N]) -> int32:
    return 0


def of_list[T: list[int32]](x: T) -> T:
    return x


def of_hashable[T: Hashable](x: T) -> T:
    return x


def first[T](xs: list[T]) -> T:
    return xs[0]


def first_readonly[T](xs: readonly[list[T]]) -> readonly[T]:
    return xs[0]


def texts(a: str, b: Own[str], c: readonly[str]) -> str:
    return a


def first_of_view(xs: Span[P]) -> P:
    return xs[0]


def first_of_readonly_view(xs: Span[readonly[P]]) -> readonly[P]:
    return xs[0]


def main() -> None:
    p = P(1)
    forward([P(1)])
    of_another(p, p)
    print(Cell(1).put(2), Cell(2).v)


main()
