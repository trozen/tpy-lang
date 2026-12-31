# `print` does not unpack an argument yet.
from typing import Iterator


def countdown(n: int) -> Iterator[int]:
    while n > 0:
        yield n
        n -= 1


def main() -> None:
    print(*countdown(3))  # tpyc: error(/argument in a call of 'print' is not supported yet/)


main()
