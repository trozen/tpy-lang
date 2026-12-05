# `is` on a reference-bounded type parameter at each position: a map that
# finds and removes entries by the identity of their value, a generic class,
# generator, async, closure, ctor, try/finally, match arm and a comprehension.
from __future__ import annotations

import asyncio
from typing import Iterator

from tpy import Own, ReferenceType, int32


class Level:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    # every Level is equal, so only identity tells two apart
    def __eq__(self, other: Level) -> bool:
        return True


class Entry[V]:
    key: str
    level: V

    def __init__(self, key: str, level: Own[V]) -> None:
        self.key = key
        self.level = level


class Map[V: ReferenceType]:
    entries: list[Entry[V]]

    def __init__(self) -> None:
        self.entries = []

    def add(self, key: str, level: Own[V]) -> None:
        self.entries.append(Entry(key, level))

    def find(self, key: str) -> V | None:
        for e in self.entries:
            if e.key == key:
                return e.level
        return None

    # generic class method: a field read against a parameter
    def remove(self, v: V) -> int32:
        i = 0
        while i < len(self.entries):
            if self.entries[i].level is v:  # tpyc: ok
                del self.entries[i]
                return i
            i += 1
        return -1


class Slot[T: ReferenceType]:
    item: T | None
    hit: bool

    # ctor: a parameter against a parameter
    def __init__(self, a: T, b: T) -> None:
        self.hit = a is b  # tpyc: ok
        self.item = None

    def fill(self, v: Own[T]) -> None:
        self.item = v

    # method: a narrowed `T | None` field against a parameter
    def holds(self, v: T) -> bool:
        if self.item is not None:
            return self.item is v  # tpyc: ok
        return False


# generator: each yield compares against the probe
def marks[T: ReferenceType](xs: list[T], v: T) -> Iterator[bool]:
    for x in xs:
        yield x is v  # tpyc: ok


# async: the operands live across an await
async def after_wait[T: ReferenceType](a: T, b: T) -> bool:
    await asyncio.sleep(0)
    return a is b  # tpyc: ok


# closure: two captured `T` operands
def matcher[T: ReferenceType](v: T, xs: list[T]) -> int32:
    def hit(i: int32) -> bool:
        return xs[i] is v  # tpyc: ok
    n = 0
    for i in range(len(xs)):
        if hit(i):
            n += 1
    return n


# try/finally: the test inside the try body
def guarded[T: ReferenceType](a: T, b: T) -> bool:
    r = False
    try:
        r = a is b  # tpyc: ok
    finally:
        print("positions finally")
    return r


# match arm: the test in a guard
def classify[T: ReferenceType](a: T, b: T, k: int32) -> str:
    match k:
        case 0 if a is b:  # tpyc: ok
            return "same"
        case _:
            return "other"


# comprehension: identity per element, bound to a local
def count_same[T: ReferenceType](xs: list[T], v: T) -> int32:
    flags = [x is v for x in xs]  # tpyc: ok
    n = 0
    for f in flags:
        if f:
            n += 1
    return n


def main() -> None:
    m = Map[Level]()
    m.add("x", Level("a"))
    m.add("y", Level("b"))
    got = m.find("y")
    if got is not None:
        got.name = "b2"  # mutate through the read-back object
        again = m.find("y")
        if again is not None:
            print("positions map find:", again.name)
        # warns here but not at the concrete twin
        # (BUGS.md#loan-outlives-holder-last-use-warns, second face)
        print("positions map remove:", m.remove(got))  # tpyc: warning(/Mutation of 'm' while borrowed/)
    stranger = Level("z")
    # warns though 'got' is dead here (BUGS.md#loan-outlives-holder-last-use-warns)
    print("positions map stranger:", m.remove(stranger), len(m.entries))  # tpyc: warning(/Mutation of 'm' while borrowed/)
    ls = [Level("a"), Level("b"), Level("a")]
    a = ls[0]
    b = ls[1]
    s = Slot(a, a)
    print("positions ctor:", s.hit, Slot(a, b).hit)
    s.fill(Level("f"))
    f = s.item
    if f is not None:
        print("positions narrowed:", s.holds(f), s.holds(a))
    print("positions gen:", list(marks(ls, a)))
    print("positions async:", asyncio.run(after_wait(a, a)),
          asyncio.run(after_wait(a, b)))
    print("positions closure:", matcher(a, ls))
    t1 = guarded(a, a)
    t2 = guarded(a, b)
    print("positions try:", t1, t2)
    print("positions match:", classify(a, a, 0), classify(a, b, 0))
    print("positions comp:", count_same(ls, b))
