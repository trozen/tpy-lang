# An overload copy of a generator binds omitted parameters at its first
# resume, too late for a default computed at each call: refused.
from typing import Iterator, overload
from tpy import ValueType, int32


class N(ValueType):
    v: int32

    def __init__(self, v: int32) -> None:
        self.v = v


@overload
def g(x: int32) -> Iterator[int32]: ...
@overload
def g(x: int32, n: N) -> Iterator[int32]: ...
def g(x: int32, n: N = N(7)) -> Iterator[int32]:  # tpyc: error(/Parameter 'n' of 'g' has a default computed at each call; an overloaded generator cannot take one: give it a constant default/)
    yield x + n.v


def main() -> None:
    for n in g(0):
        print(n)


main()
