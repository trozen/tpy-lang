# `self: readonly[Self]` makes the receiver alone readonly: the caller sees
# what the method writes to a parameter, in every module and form.
from typing import Protocol, Self, Sized, overload
from tpy import dynamic, int32, pure, readonly
from provider import Meter
import part_cycle_left
import part_cycle_right


class Src:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    def fill(self: readonly[Self], out: list[int32]) -> None:
        out.append(self.n)  # tpyc: ok

    # Each stub declares its variant's receiver.
    @overload
    def put(self: readonly[Self], out: list[int32]) -> int32: ...
    @overload
    def put(self: readonly[Self], out: list[str]) -> int32: ...
    def put(self, out: list[int32] | list[str]) -> int32:
        return len(out)

    @pure
    def peek(self: readonly[Self], xs: list[int32]) -> int32:
        return self.n + len(xs)

    # A dunder keeps its implicit readonly; the parameter stays writable.
    def __getitem__(self: readonly[Self], log: list[int32]) -> int32:
        log.append(self.n)  # tpyc: ok
        return self.n


def local(s: readonly[Src], out: list[int32]) -> None:
    s.fill(out)  # tpyc: ok


def imported(m: readonly[Meter], out: list[int32]) -> None:
    m.fill(out)  # tpyc: ok


def stubs(s: readonly[Src], out: list[int32]) -> int32:
    return s.put(out)  # tpyc: ok


class Point:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n


# A protocol parameter beside a pack the body only reads (emitted const).
def total(prefix: Sized, *xs: Point) -> int32:
    return int32(len(prefix)) + xs[0].n  # tpyc: ok


@dynamic
class Measure(Protocol):
    @readonly
    def size(self) -> int32: ...


class Ruler:
    @readonly
    def size(self) -> int32:
        return 40


# A @dynamic protocol parameter beside the pack: the declaration and the
# definition agree on the pack's const.
def dyn_total(m: Measure, *xs: Point) -> int32:
    return m.size() + xs[0].n  # tpyc: ok


class Adder:
    def total(self, prefix: Sized, *xs: Point) -> int32:
        return int32(len(prefix)) + xs[0].n  # tpyc: ok


class Bag:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    # The `*args` remedy: the receiver alone readonly, the pack writable.
    def fill(self: readonly[Self], *outs: list[int32]) -> None:
        outs[0].append(self.n)  # tpyc: ok


class Box:
    n: int32

    def __init__(self, n: int32) -> None:
        self.n = n

    # Each stub keeps its own receiver form under a receiver-only
    # implementation.
    @overload
    @readonly
    def step(self, x: int32) -> int32: ...
    @overload
    @readonly(False)
    def step(self, x: str) -> int32: ...
    def step(self: readonly[Self], x: int32 | str) -> int32:
        return self.n


def fill_ro(b: readonly[Bag], out: list[int32]) -> None:
    b.fill(out)  # tpyc: ok


def step_ro(b: readonly[Box]) -> int32:
    return b.step(1)  # tpyc: ok


def main() -> None:
    out: list[int32] = []
    s = Src(5)
    local(s, out)
    print("self_ro local", out)
    imported(Meter(6), out)
    print("self_ro imported", out)
    part_cycle_left.through_right(part_cycle_right.Right(7), out)
    part_cycle_right.through_left(part_cycle_left.Left(8), out)
    print("self_ro cycle", out)
    print("self_ro overload", stubs(s, out))
    print("self_ro pure", s.peek(out))
    print("self_ro dunder", s[out], out)
    a: list[int32] = [0]
    p = Point(7)
    print("self_ro protocol pack", total(a, p), Adder().total(a, p))
    print("self_ro dynamic pack", dyn_total(Ruler(), Point(2)))
    filled: list[int32] = []
    fill_ro(Bag(5), filled)
    # The caller sees what the receiver-only method wrote through the pack.
    print("self_ro pack fill", filled)
    b = Box(3)
    print("self_ro stubs", step_ro(b), b.step("a"))
