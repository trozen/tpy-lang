# A call through the Iterator protocol's `__next__` raises StopIteration on
# exhaustion, caught as any other exception.
from typing import Iterator
from tpy import int32


def drain(it: Iterator[int32]) -> None:
    try:
        while True:
            v = it.__next__()  # tpyc: ok
            print("protocol", v)
    except StopIteration:
        print("protocol stop")


def main() -> None:
    drain(iter([1, 2]))
