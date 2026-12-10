# Reordered constructors in classes whose layout has more to it: a
# destructor (the move constructor's init list), a base class, a generic
# class; constructors a macro leaves alone keep working; a dataclass keeps
# its declared field order for repr / astuple / match.
import builtins as b
from dataclasses import astuple, dataclass
from tpy import Covariant, Own, ReturnException, int32
from ctormac import drop_first, swap


def mark(tag: str, n: int32) -> int32:
    print(tag, "mark", n)
    return n


class WithDel:
    a: list[int32]
    b: list[int32]

    # The move constructor initializes members in the same order.
    @swap
    def __init__(self) -> None:
        self.a = [mark("with_del", 1)]
        self.b = [mark("with_del", 2)]

    def __del__(self) -> None:
        print("with_del del", self.a[0], self.b[0])


class Base:
    base: int32

    def __init__(self) -> None:
        self.base = mark("derived", 0)


class Derived(Base):
    a: int32
    b: int32

    # Own members after the base, in the reordered constructor's order.
    @swap
    def __init__(self) -> None:
        self.a = mark("derived", 1)
        self.b = mark("derived", 2)
        super().__init__()


class Pair[T]:
    a: T
    b: T

    # A generic class's constructor reordered the same way.
    @swap
    def __init__(self, x: T, y: T) -> None:
        # Warned rightly: a reference-type T is copied where CPython aliases.
        self.a = x  # tpyc: warning(/may copy T into field/)
        self.b = y  # tpyc: warning(/may copy T into field/)


class CustomMove:
    a: int32
    b: int32

    # A written `__move__` builds its move constructor's init list in the
    # same order.
    @swap
    def __init__(self) -> None:
        self.a = mark("custom_move", 1)
        self.b = mark("custom_move", 2)

    def __move__(self, other: Own[CustomMove]) -> None:
        self.b = other.b
        self.a = other.a

    def __del__(self) -> None:
        print("custom_move del", self.a, self.b)


class CovBase:
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


class CovSub(CovBase):
    def __init__(self, v: int32) -> None:
        super().__init__(v)


class Boxed[T](Covariant[T]):
    a: int32
    b: T

    # The covariant converting move constructor follows the same order.
    @swap
    def __init__(self, a: int32, b: Own[T]) -> None:
        self.a = mark("covariant", a)
        self.b = b


class Clamp:
    lo: int32
    hi: int32

    def __init__(self, lo: int32, hi: int32) -> None:
        self.lo = min(lo, hi)
        self.hi = max(lo, hi) + 1
        try:
            self.lo = self.lo + 0
        except ValueError:
            pass


@dataclass
class Point:
    x: int32
    y: int32


def text(tag: str) -> str:
    print(tag, "text")
    return "failed"


class Aliased(Exception, ReturnException):
    message: str
    code: int32

    # The parent initializer spelled through a module alias is the parent
    # call: `message` is initialized at it, before `code`.
    @drop_first
    def __init__(self, code: int32) -> None:
        self.message = "first"
        b.Exception.__init__(self, text("aliased"))
        self.code = mark("aliased", code)


def make_custom() -> Own[CustomMove]:
    return CustomMove()


def as_base(x: Own[Boxed[CovBase]]) -> Own[Boxed[CovBase]]:
    return x


def take() -> Own[WithDel]:
    return WithDel()


def main() -> None:
    w = take()
    print("with_del", w.a[0], w.b[0])
    d = Derived()
    print("derived", d.base, d.a, d.b)
    x = mark("generic", 3)
    g = Pair(x, mark("generic", 4))
    print("generic", g.a, g.b)
    al = Aliased(10)
    print("aliased", al.message, al.code)
    cm = make_custom()
    print("custom_move", cm.a, cm.b)
    sub_box = Boxed(10, CovSub(5))
    based = as_base(sub_box)
    print("covariant", based.a, based.b.v)
    c = Clamp(9, 2)
    print("clamp", c.lo, c.hi)
    # The declared order stands for the dataclass views.
    pt = Point(1, 2)
    print("dataclass", pt, astuple(pt))
    match pt:
        case Point(a, b):
            print("dataclass match", a, b)
