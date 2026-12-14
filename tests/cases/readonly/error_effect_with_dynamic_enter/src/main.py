# An imported `@dynamic` override of `__enter__` may be any override of the slot, so `with m`
# writes `m` though this body writes nothing (loop rule: docs/LANGUAGE_FEATURES.md "Generators").
from typing import Iterator
from part_manager import M


def walk(xs: list[int]) -> Iterator[int]:
    for x in xs:
        yield x


def use(m: M) -> None:
    with m as n:
        print("in", n)


def frame(m: M) -> Iterator[int]:
    for i in range(2):
        it = walk(m.xs)  # tpyc: error(/the loop calls 'use', which may write 'm'/)
        use(m)
        yield i


def main() -> None:
    for x in frame(M()):
        print(x)


main()
