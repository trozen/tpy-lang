# Value-shaped parameters: each spelling of a readonly Fn / Callable
# parameter accepts the same arguments and calls them the same way.
from typing import Callable, Iterable
from tpy import readonly, int32, Fn, Send, nocopy


# c20: an Fn parameter spelled readonly[...], free function.
def apply_ex(f: readonly[Fn[[int32], int32]], x: int32) -> int32:  # tpyc: ok
    return f(x)


@readonly
def apply_ro(f: Fn[[int32], int32], x: int32) -> int32:
    return f(x)


# c20: a readonly Callable parameter, both spellings.
def call_ex(f: readonly[Callable[[int32], int32]], x: int32) -> int32:  # tpyc: ok
    return f(x)


@readonly
def call_ro(f: Callable[[int32], int32], x: int32) -> int32:
    return f(x)


# Stateful callable: a call through a copy would leave the caller's count behind.
class Counter:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> int32:
        self.n += 1
        return self.n


# Both spellings call the caller's callable, not a copy of it.
def bump_ex(f: readonly[Callable[[], int32]]) -> int32:  # tpyc: ok
    return f()


@readonly
def bump_ro(f: Callable[[], int32]) -> int32:
    return f()


# A readonly Callable under a Send bound is still called as a Callable.
def send_ex(f: readonly[Send[Callable[[int32], int32]]]) -> int32:  # tpyc: ok
    return f(4)


@readonly
def send_ro(f: Send[Callable[[int32], int32]]) -> int32:
    return f(4)


class Scale:
    def __init__(self, k: int32) -> None:
        self.k = k

    # c20: an Fn parameter spelled readonly[...], method.
    def apply_ex(self, f: readonly[Fn[[int32], int32]]) -> int32:  # tpyc: ok
        return f(self.k)

    @readonly
    def apply_ro(self, f: Fn[[int32], int32]) -> int32:
        return f(self.k)

    # A stateful Callable through a method: both spellings, no copy.
    def bump_ex(self, f: readonly[Callable[[], int32]]) -> int32:  # tpyc: ok
        return f()

    @readonly
    def bump_ro(self, f: Callable[[], int32]) -> int32:
        return f()


# c5: a readonly iterable parameter and its `@readonly` twin over the bare
# `Iterable[T]`, both called with a callback that takes the element form.
def count_ex[T](pred: Fn[[readonly[T]], bool], xs: readonly[Iterable[T]]) -> int32:  # tpyc: ok
    n = 0
    for x in xs:
        if pred(x):
            n += 1
    return n


@readonly
def count_ro[T](pred: Fn[[readonly[T]], bool], xs: Iterable[T]) -> int32:
    n = 0
    for x in xs:
        if pred(x):
            n += 1
    return n


# A copy of an element would not compile.
@nocopy
class Cell:
    def __init__(self, v: int32) -> None:
        self.v = v

    def __str__(self) -> str:
        return f"<{self.v}>"


@readonly
def positive(c: Cell) -> bool:
    return c.v > 0


def inc(x: int32) -> int32:
    return x + 1


# At a `readonly[T]` slot a generic callback's own type parameter is
# instantiated at the element as the iterable holds it, so it takes Optional
# and union elements too, in each spelling of its parameter.
def rank[U](x: readonly[U]) -> int32:
    return 7


def plain[U](x: U) -> int32:
    return 5


@readonly
def rank_ro[U](x: U) -> int32:
    return 3


# A generic callback reading the caller's element at the readonly slot.
def show[U](x: readonly[U]) -> int32:
    print("show", x)
    return 1


def rank_sum[T](f: Fn[[readonly[T]], int32], xs: Iterable[T]) -> int32:
    n = 0
    for x in xs:
        n += f(x)
    return n


def rank_sum_pack[T](f: Callable[[readonly[T]], int32], xs: readonly[Iterable[T]],
                     *extra: int32) -> int32:
    n = 0
    for x in xs:
        n += f(x)
    for e in extra:
        n += e
    return n


# A `*args` callee over a readonly iterable takes an element-fed callback as
# the callee without the pack does.
def count_pack[T](pred: Fn[[readonly[T]], bool], xs: readonly[Iterable[T]],
                  *extra: int32) -> int32:
    n = 0
    for x in xs:
        if pred(x):
            n += 1
    for e in extra:
        n += e
    return n


class Tag:
    def __init__(self, v: int32) -> None:
        self.v = v


def main() -> None:
    k = 10
    print("c20: free", apply_ex(inc, 1), apply_ro(inc, 1))
    print("c20: lambda", apply_ex(lambda y: y * 3, 2), apply_ro(lambda y: y * 3, 2))
    print("c20: callable", call_ex(inc, 4), call_ro(inc, 4))
    s = Scale(4)
    print("c20: method", s.apply_ex(inc), s.apply_ro(inc))
    print("c20: capture", s.apply_ex(lambda y: y + k), s.apply_ro(lambda y: y + k))
    f: Callable[[], int32] = Counter()
    a = bump_ex(f)
    print("stateful: free ex", a, f())
    g: Callable[[], int32] = Counter()
    b = bump_ro(g)
    print("stateful: free ro", b, g())
    h: Callable[[], int32] = Counter()
    c = s.bump_ex(h)
    print("stateful: method ex", c, h())
    m: Callable[[], int32] = Counter()
    d = s.bump_ro(m)
    print("stateful: method ro", d, m())
    print("send: lambda", send_ex(lambda y: y + 1), send_ro(lambda y: y + 1))
    cells = [Cell(0), Cell(3)]
    print("c5: count", count_ex(positive, cells), count_ro(positive, cells))
    # The callback reads the caller's elements: a later write shows.
    cells[0].v = 5
    print("c5: after write", count_ex(positive, cells), count_ro(positive, cells))
    print("c5: pack", count_pack(positive, cells, 100), count_pack(positive, cells))  # tpyc: ok
    print("generic callback: readonly pack", rank_sum_pack(rank, cells, 1))  # tpyc: ok
    opts: list[Cell | None] = [Cell(1), None]
    both: list[Cell | Tag] = [Cell(2), Tag(3)]
    # The generic callback at Optional and union elements, without and with a pack.
    print("generic callback: optional", rank_sum(rank, opts), rank_sum_pack(rank, opts))  # tpyc: ok
    print("generic callback: union", rank_sum(rank, both), rank_sum_pack(rank, both, 1))  # tpyc: ok
    # A bare and a `@readonly` generic callback at the readonly slot.
    print("generic callback: plain", rank_sum(plain, opts), rank_sum(plain, both))  # tpyc: ok
    print("generic callback: @readonly", rank_sum(rank_ro, opts), rank_sum(rank_ro, both))  # tpyc: ok
    # A write after building the list shows in what the callback reads.
    cells[1].v = 8
    read = rank_sum(show, cells)  # tpyc: ok
    print("generic callback: reads", read)
