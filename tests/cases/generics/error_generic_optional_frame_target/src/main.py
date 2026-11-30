# A generator's `for` target over generic `T | None` elements keeps the frame
# form and is refused there (BUGS.md#generic-optional-loop-target-refused):
# the target has no conversion into the trait form, whose field a declared
# local beside it takes.
from typing import Iterator


def gen_for[T](xs: list[T | None]) -> Iterator[bool]:  # tpyc: error(/res.local_storage/)
    _d: T | None = None  # the declared local, a trait-form field
    for x in xs:  # the target, no trait-form field
        yield x is None


def main() -> None:
    bs: list[bool | None] = [False, None]
    print(list(gen_for(bs)))


main()
