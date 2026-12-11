# A generator recursive-alias local aliasing a parameter, rebound to None:
# refused (BUGS.md#frame-local-mixed-rebind-rejects).
from typing import Iterator
from tpy import int32, Own

type Json = None | bool | int32 | str | list[Json]


def mk() -> Own[Json]:
    j: Json = [1, 2]
    return j


def seq(p: Json) -> Iterator[int32]:
    x = p
    yield 0
    x = None  # tpyc: error(/reseat\.borrow_source/)
    yield 1


def main() -> None:
    for n in seq(mk()):
        print(n)


main()
