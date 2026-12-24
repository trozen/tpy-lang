# Loops over a class with both methods in a method, a constructor and a
# nested function; an inherited `__iter__`; one returning a type parameter.
import asyncio
from typing import Iterator
from tpy import int32


class Item:
    v: int32

    def __init__(self, v: int32):
        self.v = v


class Base:
    items: list[Item]

    def __init__(self):
        self.items = [Item(1), Item(2)]

    def __iter__(self) -> Iterator[Item]:
        for p in self.items:
            yield p

    # Never stepped.
    def __next__(self) -> Item:
        raise StopIteration

    def bump(self) -> None:
        for p in self:  # a method's own loop
            p.v += 1


class Derived(Base):
    pass


class Sum:
    total: int32

    def __init__(self, b: Base):
        self.total = 0
        for p in b:  # a constructor's loop
            self.total += p.v


class Once:
    i: int32

    def __init__(self):
        self.i = 0

    def __iter__(self) -> "Once":
        return self

    def __next__(self) -> int32:
        if self.i > 0:
            raise StopIteration
        self.i += 1
        return self.i


class Wrap[T]:
    it: T

    def __init__(self, it: T):
        self.it = it  # tpyc: warning(/may copy T into field/)

    # The class's own type argument is what a loop steps.
    def __iter__(self) -> T:
        return self.it


def wrapped(w: Wrap[Once]) -> int32:
    t = 0
    for n in w:
        t += n
    return t


# The loop variable is held over the `await`, then written through.
async def bump_all(b: Base) -> int32:
    t = 0
    for p in b:
        await asyncio.sleep(0)
        p.v += 1000
        t += p.v
    return t


def main() -> None:
    d = Derived()
    for p in d:  # an inherited `__iter__`
        p.v += 10
    d.bump()
    print("inherited", [p.v for p in d.items], Sum(d).total)

    def nested() -> int32:
        t = 0
        for p in d:
            p.v += 100
            t += p.v
        return t

    print("nested", nested(), [p.v for p in d.items])
    print("async", asyncio.run(bump_all(d)), [p.v for p in d.items])
    print("type argument", wrapped(Wrap(Once())))
