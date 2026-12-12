# Resolver operands: keywords forwarded as written, operands typed only by
# their slot (an empty literal, a lambda, a generic call), a slot-typed
# answer, a pending-number operand.
from typing import Callable

from tpy import Own
from rq import q_apply, q_empty, q_first, q_inc, q_kw, q_put


def affine_i(a: int, scale: int, bias: int) -> int:
    return a * scale + bias


def affine_f(a: float, scale: float, bias: float) -> float:
    return a * scale + bias


class Box:
    items: list[int]

    def __init__(self) -> None:
        self.items = [9]

    def put(self, v: Own[list[int]]) -> int:
        # `len(v)` reads `v` after the store, so the store copies (warned)
        self.items = v  # tpyc: warning(/copies list\[int\] into field/)
        return len(v)


class FBox:
    f: Callable[[int], int]

    def __init__(self) -> None:
        self.f = lambda x: x

    def put(self, f: Callable[[int], int]) -> int:
        self.f = f
        return f(20)


def make_empty[T]() -> Own[list[T]]:
    return []


def first[T](xs: list[T]) -> T:
    return xs[0]


def apply_i(f: Callable[[int], int], x: int) -> int:
    return f(x)


def apply_s(f: Callable[[str], str], x: str) -> str:
    return f(x)


def inc_int(x: int) -> int:
    return x + 1


def main() -> None:
    # keyword operands
    print("kw int", q_kw(3, scale=4, bias=5))  # tpyc: ok
    print("kw float", q_kw(1.5, bias=0.5, scale=2.0))  # tpyc: ok
    b = Box()
    # operands typed by their slot
    print("ctx list", q_put(b, []), b.items)  # tpyc: ok
    print("ctx generic", q_put(b, make_empty()), b.items)  # tpyc: ok
    fb = FBox()
    print("ctx lambda", q_put(fb, lambda x: x * 2), fb.f(4))  # tpyc: ok
    print("lambda by type", q_apply(lambda v: v + 1, 41), q_apply(lambda v: v + "!", "hi"))  # tpyc: ok
    # an answer typed by its slot
    xs: list[int] = q_empty()  # tpyc: ok
    xs.append(4)
    print("slot typed", xs, q_first(xs))  # tpyc: ok
    # a pending-number operand: read without deciding it, the committed call
    # widens it as the written call does
    i = 0
    i = q_inc(i)  # tpyc: ok
    print("pending", i)
