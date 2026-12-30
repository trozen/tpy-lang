# `B | None` where a parameter `A | None` borrows, B a subclass of A: the same
# object, so what the callee writes the caller sees.
import asyncio
from typing import Callable, Iterator
from tpy import Own, int32, readonly


class A:
    n: int32

    def __init__(self, n: int32):
        self.n = n


class Side:
    s: int32

    def __init__(self, s: int32):
        self.s = s


class B(A):
    def __init__(self, n: int32):
        super().__init__(n)


class Two(A, Side):
    def __init__(self, n: int32, s: int32):
        A.__init__(self, n)
        Side.__init__(self, s)


def bump(v: A | None) -> None:
    if v is not None:
        v.n += 1


def look(v: readonly[A | None]) -> int32:
    return -1 if v is None else v.n


# function argument: the write reaches the caller's object
def function(b: B | None) -> None:
    bump(b)  # tpyc: ok
    print("function", look(b))  # tpyc: ok


# the object itself is passed, not a copy of its base part
def same(v: A | None, w: A | None) -> bool:
    return v is w


def identity(b: B | None, a: A | None) -> None:
    print("identity", same(b, a))  # tpyc: ok


# method and field: a read-only method passes the field on without a warning
class Holder:
    b: B | None
    k: int32

    def __init__(self, b: Own[B] | None):
        self.b = b
        self.k = 5

    def peek(self) -> int32:
        return look(self.b)  # tpyc: ok

    def add(self, v: A | None) -> None:
        bump(v)


def method(b: B | None) -> None:
    h = Holder(B(10))
    bump(h.b)  # tpyc: ok
    h.add(b)  # tpyc: ok
    print("field", h.peek(), Holder(None).peek())
    print("match", Outer(Holder(B(3))).held())


# a method that only passes its field on writes nothing: calling it while a match
# arm holds that object gives no "may be mutated" warning
class Outer:
    h: Holder | None

    def __init__(self, h: Own[Holder] | None):
        self.h = h

    def peek(self) -> int32:
        return look(self.h.b) if self.h is not None else 0  # tpyc: ok

    def held(self) -> int32:
        match self.h:
            case Holder(k=k) as h:
                t = self.peek()  # tpyc: ok
                return t + h.k + k
            case _:
                return 0


# a fresh result, passed on and held by a generator until it ends
def make(c: bool) -> Own[B] | None:
    if c:
        return B(20)
    return None


def steps(v: A | None) -> Iterator[int32]:
    bump(v)
    yield look(v)
    bump(v)
    yield look(v)


def fresh() -> None:
    print("fresh", look(make(True)), look(make(False)))  # tpyc: ok
    for x in steps(make(True)):  # tpyc: ok
        print("fresh generator", x)
    b = make(True)
    bump(b)  # tpyc: ok
    print("owned local", look(b))


# generator and coroutine arguments
def generator(b: B | None) -> None:
    for x in steps(b):  # tpyc: ok
        print("generator", x)


async def later(v: A | None) -> int32:
    bump(v)
    await asyncio.sleep(0)
    bump(v)
    return look(v)


async def coroutine(b: B | None) -> None:
    print("coroutine", await later(b))  # tpyc: ok


# constructor, static method, class method, a generic class's method whose
# parameter is written `A | None`
class Taker:
    k: int32

    def __init__(self, v: A | None):
        bump(v)
        self.k = look(v)

    @staticmethod
    def static(v: A | None) -> None:
        bump(v)

    @classmethod
    def of_class(cls, v: A | None) -> None:
        bump(v)


class Tagged[T]:
    t: T

    def __init__(self, t: Own[T]):
        self.t = t

    def take(self, v: A | None) -> None:
        bump(v)


def class_members(b: B | None) -> None:
    t = Taker(b)  # tpyc: ok
    Taker.static(b)  # tpyc: ok
    Taker.of_class(b)  # tpyc: ok
    Tagged("x").take(b)  # tpyc: ok
    print("members", t.k, look(b))


# a callable value's parameter
def through(cb: Callable[[A | None], None], b: B | None) -> None:
    cb(b)  # tpyc: ok


def callback(b: B | None) -> None:
    through(bump, b)
    print("callback", look(b))


# a second base is at another address in the object
def side(v: Side | None) -> None:
    if v is not None:
        v.s += 1


def second_base(t: Two | None) -> None:
    side(t)  # tpyc: ok
    print("second base", "none" if t is None else str(t.s))


def main() -> None:
    b = B(1)
    function(b)
    function(None)
    identity(b, b)
    identity(b, None)
    method(b)
    class_members(b)
    class_members(None)
    callback(b)
    callback(None)
    generator(b)
    asyncio.run(coroutine(b))
    print("caller", b.n)
    fresh()
    second_base(Two(1, 5))
    second_base(None)
