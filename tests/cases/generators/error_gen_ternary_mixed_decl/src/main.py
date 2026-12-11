# A generator local bound from a ternary of an existing and a fresh list:
# refused (BUGS.md#reference-ternary-position-gaps).
from typing import Iterator
from tpy import int32


def gen(b: list[int32], c: bool) -> Iterator[int32]:
    x = b if c else [9]  # tpyc: error(/expr\.ifexpr/)
    x.append(1)
    yield len(b)


def main() -> None:
    for v in gen([1], True):
        print(v)


main()
