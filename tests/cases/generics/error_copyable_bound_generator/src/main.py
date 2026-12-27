# A generator object cannot be copied, whatever it yields.
from typing import Iterator
from tpy import Copyable, int32


def gen() -> Iterator[int32]:
    yield 1


def need[T: Copyable](x: T) -> int32:
    return 1


def main() -> None:
    print(need(gen()))  # tpyc: error(/'Iterator\[int32\]' does not satisfy bound 'Copyable'/)


main()
