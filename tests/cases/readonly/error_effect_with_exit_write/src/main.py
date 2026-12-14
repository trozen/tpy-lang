# `with m` over an imported manager whose `__exit__` writes it writes `m`
# (loop rule: docs/LANGUAGE_FEATURES.md "Generators"), as `m.__exit__(...)` does.
from typing import Iterator
from part_manager import M


def walk(xs: list[int]) -> Iterator[int]:
    for x in xs:
        yield x


def use(m: M) -> None:
    with m:
        print("in")


def frame(m: M) -> Iterator[int]:
    for i in range(2):
        it = walk(m.xs)  # tpyc: error(/the loop calls 'use', which may write 'm'/)
        use(m)
        yield i


def main() -> None:
    for x in frame(M()):
        print(x)


main()
