# A slot declared before its first value is built `T x{}`, running the
# type's side-effect-free zero-argument `__init__`, at every placeholder
# position: a walrus (a rebound borrow tuple's too), an annotation-only
# local, a tuple or union holding one (an array local is a reference type,
# a pointer over slots its arms fill), a generator's frame field, an
# @error_return body and a generic's hoist (the module global is main.py's).
# A value type a field of which has no default constructor still compiles
# where no slot of it is declared ahead.
from typing import Iterator
from tpy import (Array, Span, SpanIter, int32, ValueType, Own, error_return,
                 ReturnException)
from fixtures import P


class Bad(Exception, ReturnException):
    pass


class Noisy(ValueType):
    n: int32

    # side-effect free: a placeholder may run it once more than CPython
    def __init__(self, n: int32 = 0) -> None:
        self.n = n


class VBox[T: ValueType](ValueType):
    item: T

    def __init__(self, item: T) -> None:
        self.item = item


class OBox[T: ValueType](ValueType):
    item: T

    def __init__(self, item: Own[T]) -> None:
        self.item = item


def walrus(c: bool) -> None:
    # walrus: the name is declared ahead of the condition
    if c and (w := Noisy(1)).n > 0:  # tpyc: ok
        print("walrus", w.n)


def make_noisy_pair(a: int32) -> tuple[Noisy, Own[P]]:
    return (Noisy(a), P(a))


def walrus_rebound(c: bool, p: P) -> None:
    # a walrus binding a borrow tuple the arm rebinds
    if c and (t := make_noisy_pair(14))[0].n > 0:  # tpyc: ok
        t = (Noisy(15), p)
        print("walrus rebound", t[0].n, t[1].v)


def holders(c: bool) -> None:
    # a tuple, a union and an array holding one, each bound in arms
    if c:
        t = (Noisy(16), 1)  # tpyc: ok
        u: Noisy | int32 = Noisy(17)  # tpyc: ok
        arr: Array[Noisy, 2] = [Noisy(18), Noisy(19)]  # tpyc: ok
    else:
        t = (Noisy(20), 2)
        u = 3
        arr = [Noisy(21), Noisy(22)]
    un = u.n if isinstance(u, Noisy) else u
    print("holders", t[0].n, un, arr[1].n)


def annotated(c: bool) -> None:
    # annotation-only: the declaration waits for an arm's value
    a: Noisy
    if c:
        a = Noisy(2)  # tpyc: ok
    else:
        a = Noisy(3)
    print("annotated", a.n)


def frame(c: bool) -> Iterator[int32]:
    # generator: the hoist is a frame field
    if c:
        z = Noisy(4)  # tpyc: ok
    else:
        z = Noisy(5)
    yield z.n


@error_return(Bad)
def er(c: bool) -> int32:
    # @error_return body
    if c:
        z = Noisy(6)  # tpyc: ok
    else:
        z = Noisy(7)
    if z.n < 0:
        raise Bad
    return z.n


def pick[T: ValueType](c: bool, a: VBox[T], b: VBox[T]) -> VBox[T]:
    # a generic's hoist behaves as its concrete instantiation's
    if c:
        z = a  # tpyc: ok
    else:
        z = b
    return z


class Cursor(ValueType):
    it: SpanIter[int32]

    def __init__(self, it: Own[SpanIter[int32]]) -> None:
        self.it = it


class CursorWrap(ValueType):
    box: OBox[Cursor]
    n: int32

    def __init__(self, box: Own[OBox[Cursor]], n: int32) -> None:
        self.box = box
        self.n = n


def cursor() -> None:
    # a field with no default constructor (`SpanIter`), directly and
    # through a generic's field: a program that declares none ahead still
    # compiles
    data: Array[int32, 2] = [4, 5]
    s: Span[int32] = data
    cur = Cursor(SpanIter(s))  # tpyc: ok
    for n in cur.it:
        print("cursor", n)
    w = CursorWrap(OBox(Cursor(SpanIter(s))), 7)  # tpyc: ok
    print("cursor wrap", w.n)


def main(c: bool) -> None:
    walrus(c)
    walrus_rebound(c, P(23))
    holders(c)
    annotated(c)
    for v in frame(c):
        print("frame", v)
    try:
        v = er(c)
        print("error_return", v)
    except Bad:
        print("error_return bad")
    a = VBox(Noisy(8))
    b = VBox(Noisy(9))
    r = pick(c, a, b)
    print("generic", r.item.n)
    cursor()


# imported by part_shadow, whose local is named like it
NoisyOr = Noisy | int32
