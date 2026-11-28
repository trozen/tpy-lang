# More fresh sources of the same writes: a list / set literal whose element
# needs a statement temporary, and an Own[list] call into a union local with
# a slot of its own.
from typing import Protocol
from tpy import int32, dynamic, Own


@dynamic
class Speaker(Protocol):
    def n(self) -> int32: ...


class Dog:
    def __init__(self, k: int32) -> None:
        self.k = k

    def n(self) -> int32:
        return self.k


def hear(s: Speaker) -> int32:
    return s.n()


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def make_list(n: int32) -> Own[list[int32]]:
    return [n, n + 1]


def literal_temps() -> None:
    # function: each element converts a temporary Dog to the @dynamic Speaker
    xs: list[int32] | None = [1]
    ys = xs
    xs = [hear(Dog(7)), hear(Dog(8))]  # tpyc: ok
    s: set[int32] | None = {1}
    s = {hear(Dog(9))}  # tpyc: ok
    if xs is not None:
        xs.append(0)
    print("literal temps", -1 if xs is None else len(xs),
          -1 if ys is None else len(ys), -1 if s is None else len(s))


def union_call() -> None:
    # function: an Own[list] call into a union local with a slot of its own
    u: list[int32] | P = P(1)
    u = make_list(4)  # tpyc: ok
    if isinstance(u, list):
        u.append(9)
        print("union call", len(u), u[0])


def main() -> None:
    literal_temps()
    union_call()
