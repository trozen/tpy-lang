# `self: readonly[Self]` declares the receiver alone readonly: callable on a
# readonly receiver, while the other parameters keep their own access.
from typing import Iterator, Self
from tpy import Own, readonly

import part_conformance
import part_positions


class Src:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    # The subject: a readonly receiver, a writable `out`.
    def fill(self: readonly[Self], out: list[int]) -> None:  # tpyc: ok
        out.append(self.n)


class Sub(Src):
    def __init__(self, n: int) -> None:
        super().__init__(n)


class Bundle:
    src: Src

    def __init__(self, src: Own[Src]) -> None:
        self.src = src

    # An implicitly readonly dunder runs it on its readonly `self.src`.
    def __len__(self) -> int:
        out: list[int] = []
        self.src.fill(out)
        return len(out) + out[0]


def through_readonly(s: readonly[Src], out: list[int]) -> None:
    s.fill(out)


def walk(s: readonly[Src], out: list[int]) -> Iterator[int]:
    s.fill(out)
    yield len(out)


def readonly_view(xs: readonly[list[Src]]) -> readonly[list[Src]]:
    return xs


def main() -> None:
    # free function: a readonly parameter receiver; the caller sees `out` grow
    out: list[int] = []
    s = Src(3)
    through_readonly(s, out)
    print("free:", out)
    # method on a mutable receiver: the same method runs
    s.fill(out)
    print("mutable:", out)
    # dunder: a readonly field receiver
    print("dunder:", len(Bundle(Src(4))))
    # generator: a readonly receiver held by the frame
    for k in walk(Sub(5), out):
        print("generator:", k, out)
    # loop: each readonly element runs it
    srcs = [Src(6), Src(7)]
    acc: list[int] = []
    for x in readonly_view(srcs):
        x.fill(acc)
    print("loop:", acc)
    part_positions.main()
    part_conformance.main()


main()
