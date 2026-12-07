# Template headers of every kind render an `N: int` parameter as a value
# (`std::size_t N`): mixed-kind classes, free functions and forward
# declarations.
from typing import Iterator, Protocol

from tpy import Array, Own, int32

from checker import Checker


class Base[K]:
    def __init__(self) -> None:
        pass


# Mixed kinds: a type parameter beside an `N: int` one.
class Fixed[K, N: int](Base[K]):
    cap: int32

    def __init__(self) -> None:
        super().__init__()
        self.cap = N  # tpyc: ok

    def gs(self) -> int32:
        return sum(N for _ in range(2))  # tpyc: ok

    def gen(self) -> Iterator[int32]:
        yield N  # tpyc: ok

    # A method's own type parameter beside the class's, in a nested genexpr.
    def m[T](self, xs: list[T]) -> int32:
        return sum(sum(N for _ in range(i)) for i in range(len(xs)))  # tpyc: ok


# Free functions declaring `N: int` (headers only: a call is not supported yet,
# TODO.md "Integer type parameters of a generic function").
def sync_len[N: int](xs: Array[int32, N]) -> int32:  # tpyc: ok
    return len(xs)


def gen_len[N: int](xs: Array[int32, N]) -> Iterator[int32]:  # tpyc: ok
    yield len(xs)


async def coro_len[N: int](xs: Array[int32, N]) -> int32:  # tpyc: ok
    return len(xs)


# A record a prerequisite protocol names is forward-declared with its kinds
# (the protocol chain makes `InnerProto` a prerequisite of `TopProto`). The
# chain stays uninstantiated (BUGS.md#prereq-protocol-int-tparam-record-param)
# and `Cell` unbounded (BUGS.md#prereq-forward-decl-drops-bounds).
class Cell[N: int]:
    def cap(self) -> int32:
        return N


class InnerProto(Protocol):
    def use(self, x: Cell[4]) -> int32: ...


class Mid[U: InnerProto]:
    def count(self) -> int32:
        return 2


class OuterProto(Protocol):
    def use(self, x: Mid[Checker[Cell[4]]]) -> int32: ...


class Holder[T: OuterProto]:
    def count(self) -> int32:
        return 3


class TopProto(Protocol):
    def use(self, x: Holder[Checker[Mid[Checker[Cell[4]]]]]) -> int32: ...


# The same forward declaration through a protocol method returning the record,
# with the chain instantiated so its concepts are checked.
class Slot[N: int]:
    cap: int32

    def __init__(self) -> None:
        self.cap = N


class MakesSlot(Protocol):
    def make(self) -> Own[Slot[4]]: ...


class SlotMid[U: MakesSlot]:
    u: U

    def __init__(self, u: Own[U]) -> None:
        self.u = u


class SlotMaker:
    def make(self) -> Own[Slot[4]]:
        return Slot[4]()


class MakesMid(Protocol):
    def get(self) -> Own[SlotMid[SlotMaker]]: ...


class SlotHolder[T: MakesMid]:
    m: T

    def __init__(self, m: Own[T]) -> None:
        self.m = m


class MidMaker:
    def get(self) -> Own[SlotMid[SlotMaker]]:
        return SlotMid[SlotMaker](SlotMaker())


def main() -> None:
    f = Fixed[int32, 8]()
    print("mixed", f.cap, f.gs(), list(f.gen()), f.m([1, 2, 3]))
    print("forward decl", Cell[4]().cap())
    h = SlotHolder[MidMaker](MidMaker())
    print("forward decl return", h.m.get().u.make().cap)
