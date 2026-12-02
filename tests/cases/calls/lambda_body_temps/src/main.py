# A lambda body is the closure's own statement: a temporary its expression
# needs is declared inside the closure, ahead of its `return`, and lives for
# the body's evaluation -- as the same body's temporaries do in a nested def.
from typing import Callable, Iterator
from tpy import int32, Own


def pick(x: int32) -> int32:
    return x * 2


def apply(f: Callable[[int32], int32], a: int32) -> int32:
    return f(a)


class C:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def get(self) -> int32:
        return self.n


def make() -> Own[C]:
    return C(10)


class A:
    def __init__(self, v: int) -> None:
        self.v = v


def one(a: A) -> Iterator[int]:
    yield a.v


def pair(p: tuple[A, A]) -> Iterator[int]:
    yield p[0].v
    yield p[1].v


def ap(f: Callable[[int], int]) -> int:
    return f(3)


def select_operand() -> None:
    # The `or` holds its left operand `pick(a)` once, in the closure.
    print("or operand", apply(lambda a: pick(a) or pick(1), 3))  # tpyc: ok
    print("or operand zero", apply(lambda a: pick(a) or pick(1), 0))  # tpyc: ok
    # The `and` twin holds its left operand the same way.
    print("and operand", apply(lambda a: pick(a) and pick(1), 3))  # tpyc: ok
    print("and operand zero", apply(lambda a: pick(a) and pick(1), 0))  # tpyc: ok

    # The nested def twin.
    def twin(a: int32) -> int32:
        return pick(a) or pick(1)
    print("nested def", apply(twin, 3))


def ternary_slot(a: C) -> None:
    # The fresh arm of a mixed ternary receiver takes its slot in the closure.
    # The lambda captures `a` by value (a copy of the object), which the
    # warning names: a Python closure would see later changes to it.
    f: Callable[[bool], int32] = lambda c: (a if c else make()).get()  # tpyc: warning(/copies the object 'a' refers to/)
    print("ternary slot", f(True), f(False))


def frame_args() -> None:
    # A generator frame fed a temporary: the temporary is a named local of
    # the closure, alive until the frame is drained.
    print("frame arg", ap(lambda q: sum(one(A(q)))))  # tpyc: ok
    print("frame tuple element", ap(lambda q: sum(pair((A(q), A(0))))))  # tpyc: ok


def main() -> None:
    select_operand()
    ternary_slot(C(1))
    frame_args()


main()
