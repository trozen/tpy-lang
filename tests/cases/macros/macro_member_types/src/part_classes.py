# Which class and which declaration answer: renamed and forwarded type
# parameters, a size parameter, a same-named class, a redeclared field.
from typing import Iterator
from tpy import Array, Own, ValueType, int32

from fixtures import Box
from member_mac import check_members, through_field, value_bound
from other import Holder


# Not the `Item` that `Holder.item` names.
class Item:
    code: int32

    def __init__(self, code: int32) -> None:
        self.code = code

    def tag(self) -> int32:
        return self.code


class Two[A, T](Box[A]):
    other: T

    def __init__(self, v: Own[A], w: Own[A], o: Own[T]) -> None:
        super().__init__(v, w)
        self.other = o

    # Box's T is this class's A, not its T.
    @check_members
    def inside(self) -> int32:
        return len(self.data)


@check_members
def renamed(t: Two[str, float]) -> str:
    return t.first()


class Cell[T: ValueType]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def __iter__(self) -> Iterator[T]:
        yield self.v

    # Asked from inside, T is still a value type.
    @value_bound
    def peek(self) -> T:
        return self.v


class Ring[T, N: int]:
    buf: Array[T, N]

    def __init__(self, buf: Own[Array[T, N]]) -> None:
        self.buf = buf

    def arr(self) -> Array[T, N]:
        return self.buf


class Ring4(Ring[int32, 4]):
    pass


class Fwd[A, K: int](Ring[A, K]):
    def __init__(self, buf: Own[Array[A, K]]) -> None:
        super().__init__(buf)


@check_members
def sized(r: Ring[int32, 4]) -> int32:
    return r.arr()[0]


@check_members
def sized_subclass(r: Ring4) -> int32:
    return r.arr()[0]


# The size reaches Ring through Fwd's own parameter.
@check_members
def sized_forwarded(r: Fwd[int32, 4]) -> int32:
    return r.buf[0]


@through_field
def same_name(h: Holder) -> str:
    return h.item.tag()


class Base:
    val: int32
    base: int32

    def __init__(self) -> None:
        self.val = 1
        self.base = 2


# Python has one attribute here, TPy two fields: hence the warning.
class Near(Base):
    val: str  # tpyc: warning(/shadows inherited field/)

    def __init__(self) -> None:
        super().__init__()
        self.val = "near"


# The nearest declaration of the field answers.
@check_members
def shadowed(n: Near) -> str:
    return n.val


def main() -> None:
    t = Two("a", "b", 1.5)
    print("inside", t.inside())
    print("renamed", renamed(t))
    print("value_bound", Cell(4).peek())
    print("sized", sized(Ring([1, 2, 3, 4])))
    print("sized_subclass", sized_subclass(Ring4([5, 6, 7, 8])))
    print("sized_forwarded",
          sized_forwarded(Fwd([9, 10, 11, 12])))
    print("same_name", same_name(Holder()), Item(3).tag())
    print("shadowed", shadowed(Near()))
