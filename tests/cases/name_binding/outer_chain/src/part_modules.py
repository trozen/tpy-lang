# Module names: two aliases of one module, each in annotations and calls, a
# generic type of `tpy` the module only imports, own types named like a class or
# protocol of it, and a name importing the module leaves although a branch deletes it.
from enum import Enum
from typing import Protocol
import kept as one
import kept as two
from kept import maybe
from fixtures import *
from tpy import dynamic, int32, take_ptr


# `kept` has a class `Box`, and the star brings a class `Guard`.
class Box(Enum):
    ROUND = 1
    FLAT = 2


# The star brings a class `TimeoutError`.
class TimeoutError(Enum):
    SHORT = 1
    LONG = 2


def extend(t: TimeoutError) -> TimeoutError:
    return TimeoutError.LONG if t == TimeoutError.SHORT else t


@dynamic
class Guard(Protocol):
    def step(self) -> int32: ...


class Post(Guard):
    def __init__(self, n: int32) -> None:
        self.n = n

    def step(self) -> int32:
        self.n += 1
        return self.n


class Watch:
    guard: one.Ptr[Guard]

    def __init__(self, guard: one.Ptr[Guard]) -> None:
        self.guard = guard


# `kept` has a generic `@dynamic` protocol of this name.
@dynamic
class Meter(Protocol):
    def read(self) -> int32: ...


class Dial(Meter):
    def __init__(self, n: int32) -> None:
        self.n = n

    def read(self) -> int32:
        self.n += 1
        return self.n


class Clock(one.Meter[int32]):
    def __init__(self, n: int32) -> None:
        self.n = n

    def tick(self) -> int32:
        self.n += 10
        return self.n


def run(clocks: list[one.Ptr[one.Meter[int32]]], dials: list[one.Ptr[Meter]]) -> int32:
    total = 0
    for clock in clocks:
        total += clock.tick()
    for dial in dials:
        total += dial.read()
    return total


def bump(b: one.Box) -> None:
    b.n += 1


def bump_again(b: two.Box) -> None:
    b.n += 10


def bump_through(p: one.Ptr[one.Box], ps: list[two.Ptr[one.Box]]) -> None:
    p.n += 100
    ps[0].n += 1000


def flip(b: Box) -> Box:
    return Box.FLAT if b == Box.ROUND else Box.ROUND


def main() -> None:
    box = one.Box(1)
    bump(box)
    bump_again(box)
    other = two.Box(2)
    bump(other)
    print("two aliases of one module:", box.n, other.n)
    held: list[one.Ptr[one.Box]] = []
    held.append(take_ptr(box))
    bump_through(take_ptr(box), held)
    print("generic type through a module:", box.n)
    print("conditional del:", maybe)
    kinds = [Box.ROUND]
    kinds.append(flip(kinds[0]))
    print("own enum, class of a module:", kinds[1].name, len("ab"))
    waits = [TimeoutError.SHORT]
    waits.append(extend(waits[0]))
    print("own enum, class of the star:", waits[1].name)
    post = Post(4)
    watch = Watch(take_ptr(post))
    print("own protocol, class of the star:", watch.guard.step(), post.n)
    clock = Clock(1)
    dial = Dial(5)
    clocks: list[one.Ptr[one.Meter[int32]]] = []
    clocks.append(take_ptr(clock))
    dials: list[one.Ptr[Meter]] = []
    dials.append(take_ptr(dial))
    print("own protocol, generic one of a module:", run(clocks, dials), clock.n, dial.n)
