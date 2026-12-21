# A lambda's parameter forms: declared (`Fn`), the element an iterable hands
# it, and a `Callable`'s.
from typing import Any, Callable
from tpy import int32, Fn, Own, readonly
from fixtures import P


class Tested:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __bool__(self) -> bool:
        return self.n > 0

    def __eq__(self, other: "Tested") -> bool:
        return self.n == other.n


class Plain:
    def __init__(self, n: int32) -> None:
        self.n = n

    def __eq__(self, other: "Plain") -> bool:
        return self.n == other.n


type Either = Tested | Plain


def apply(f: Fn[[P], int32], p: P) -> int32:
    return f(p)


def apply_std(f: Callable[[P], int32], p: P) -> int32:
    return f(p)


def apply_std_ro(f: Callable[[readonly[P]], int32], p: P) -> int32:
    return f(p)


def apply_bytes(f: Callable[[bytearray], int32], b: bytearray) -> int32:
    return f(b)


def apply_bytes_ro(f: Callable[[readonly[bytearray]], int32], b: bytearray) -> int32:
    return f(b)


def set_to(p: P, n: int32) -> int32:
    p.n = n
    return n


def add(b: bytearray) -> int32:
    b.append(1)
    return len(b)


def same(p: P) -> P:
    return p


def element(ts: list[Tested | None], es: list[Either]) -> None:
    # The callback the compiler writes for an Optional element's truth test
    # binds the element's own storage, a union element's its borrow form. A
    # truth test only reads, so no write could show which object it is handed.
    print("element optional", bool(ts[0]), bool(ts[1]))
    print("element union", bool(es[0]), bool(es[1]))


def boxed(e: Own[Either]) -> Own[Either]:
    # An owned union is boxed as it is stored: the box's truth test binds
    # that storage.
    a: Any = e
    print("element boxed", bool(a))
    return e


def const_formal(ps: readonly[list[P]]) -> Own[list[int32]]:
    return list(map(lambda q: q.n, ps))


def declared(p: P) -> None:
    print("declared", apply(lambda q: set_to(q, 8), p), p.n)
    # Over a readonly list the element, and so the parameter, is const.
    print("const formal", const_formal([P(3), P(1)]))
    # A lambda over a view, with no result.
    show: Callable[[str], None] = lambda s: print("print lambda", s)
    show("x")


def std_function(p: P, b: bytearray) -> None:
    print("std", apply_std(lambda q: set_to(q, 9), p), p.n)
    print("std readonly", apply_std_ro(lambda q: q.n, p))
    print("std bytearray", apply_bytes(lambda q: add(q), b), apply_bytes_ro(lambda q: len(q), b))


def results(p: P) -> None:
    # A result lent, owned, and lent or absent.
    lent: Callable[[P], P] = lambda q: same(q)
    made: Callable[[], Own[P]] = lambda: P(4)
    lent(p).n += 1
    print("result", p.n, made().n)


def main() -> None:
    p = P(3)
    b = bytearray(b"abc")
    declared(p)
    std_function(p, b)
    print("std after", len(b))
    results(p)
    element([Tested(1), None], [Tested(0), Plain(4)])
    kept = boxed(Plain(1))
    print("element kept", bool(kept))
