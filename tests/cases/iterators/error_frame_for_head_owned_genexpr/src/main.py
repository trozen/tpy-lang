# A generator expression that builds its source in place (a fresh list) is
# refused as a generator body's `for` head, before the C++ build: the frame
# cannot spell the source's factory at class scope
# (BUGS.md#frame-for-head-owned-genexpr-ill-formed).
from typing import Iterator
from tpy import int32, Own


def mklist(n: int32) -> Own[list[int32]]:
    return [i for i in range(n)]


def g() -> Iterator[int32]:
    for v in (x * 2 for x in mklist(3)):  # tpyc: error(/genexpr.iterable_shape/)
        yield v


def main() -> None:
    print(list(g()))


main()
