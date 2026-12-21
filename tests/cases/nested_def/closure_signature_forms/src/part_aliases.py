# The module's own union alias in a closure's signature, in every kind of
# body, some with a name of their own spelled like the alias.
from typing import Callable, Iterator
from tpy import int32, Fn


class A:
    def __init__(self, n: int32) -> None:
        self.n = n


class B:
    def __init__(self, n: int32) -> None:
        self.n = n


type Val = int32 | str
type Shape = A | B


def apply(f: Fn[[list[Val]], int32], v: list[Val]) -> int32:
    return f(v)


def apply_std(f: Callable[[list[Shape]], int32], v: list[Shape]) -> int32:
    return f(v)


def apply_any[T](f: Fn[[T], int32], v: T) -> int32:
    return f(v)


def push(v: list[Val]) -> int32:
    v.append("p")
    return len(v)


def grow(v: list[Shape]) -> int32:
    v.append(A(0))
    return len(v)


def show(v: Val) -> str:
    return f"str {v}" if isinstance(v, str) else f"int {v}"


def choose(n: int32) -> Val:
    if n > 0:
        return n
    return "none"


def source(k: int32, vs: list[Val], ss: list[Shape]) -> None:
    # A parameter and a result at the alias.
    def total(xs: list[Val], ys: list[Shape]) -> int32:
        xs.append("q")
        return len(xs) + len(ys)

    def make(n: int32) -> Val:
        if n > 3:
            return n
        return "x"

    v = make(k)
    print("alias nested", total(vs, ss), show(v), show(make(1)))
    # An `Fn` and a `Callable` parameter, and a lambda result.
    print("alias lambda", apply(lambda q: push(q), vs), apply_std(lambda q: grow(q), ss))
    pick: Callable[[int32], Val] = lambda n: make(n)
    print("alias result", show(pick(9)))


def hidden(x: Val) -> None:
    # The nested def's own parameter is named like its result's alias.
    def emit(Val: int32) -> Val:
        return Val

    cb: Callable[[], Val] = lambda: x  # tpyc: warning(/copies .x./)
    print("alias hidden", show(emit(4)), show(cb()))


def local(vs: list[Val]) -> int32:
    # A local named like the alias.
    Val = len(vs)
    return apply(lambda q: push(q), vs) + Val


def genexpr(ss: list[Shape]) -> int32:
    # The expression's variable is named like a member of the alias.
    return sum(apply_std(lambda q: grow(q), ss) + A for A in range(3))


def generic[T](x: T, vs: list[Val]) -> int32:
    def total(xs: list[Val]) -> int32:
        xs.append("g")
        return len(xs)

    # A nested def and a lambda returning the alias, printed in the header.
    def make(n: int32) -> Val:
        return n

    pick: Callable[[int32], Val] = lambda n: make(n + 1)
    print("alias generic result", show(make(1)), show(pick(1)))
    n = total(vs)
    return n + apply_any(lambda q: push(q), vs)


def generator(vs: list[Val], ss: list[Shape]) -> Iterator[int32]:
    def total(n: int32, xs: list[Val], ys: list[Shape]) -> int32:
        xs.append("i")
        return n + len(xs) + len(ys)

    def make(n: int32) -> Val:
        return n

    yield total(3, vs, ss)
    pick: Callable[[int32], Val] = lambda n: choose(n)
    print("alias member", show(make(5)), show(pick(6)), show(pick(0)))
    yield apply(lambda q: push(q), vs)


def staged(k: int32, log: list[str]) -> Iterator[str]:
    # A frame member's own names hide its result's alias: a value returned
    # through `finally` names no type.
    def by_param(Val: int32) -> Val:
        try:
            return Val
        finally:
            log.append("param")

    yield show(by_param(k))


def staged_field(Val: int32, log: list[str]) -> Iterator[str]:
    # The same, hidden by a field of the frame.
    def by_field(n: int32) -> Val:
        try:
            return n
        finally:
            log.append("field")

    yield show(by_field(Val + 1))
    yield str(Val)


def stop(n: int32, log: list[str]) -> int32:
    # A return from a `try` with a `finally` stages its value at the nested
    # def's result type.
    def make(n: int32) -> Val:
        try:
            if n > 0:
                return n
            return "low"
        finally:
            log.append("done")

    print("finally", show(make(n)), show(make(0)))
    return len(log)


def main() -> None:
    vs: list[Val] = [1, "a"]
    ss: list[Shape] = [A(1), B(2)]
    source(4, vs, ss)
    print("alias mutated", len(vs), len(ss))
    hidden("yes")
    print("alias local", local(vs), len(vs))
    print("alias genexpr", genexpr(ss), len(ss))
    n = generic(1, vs)
    print("alias generic", n, len(vs))
    ns = list(generator(vs, ss))
    print("alias generator", ns, len(vs))
    log: list[str] = []
    n = stop(3, log)
    print("finally log", n, log)
    print("finally hidden", list(staged(3, log)), list(staged_field(5, log)), log[2:])
