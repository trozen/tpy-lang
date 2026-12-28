# An escaping closure keeps no readonly object with `__del__`; the text does
# not call its class `@nocopy`.
from typing import Callable
from tpy import int32, readonly


class Closes:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k

    def __del__(self) -> None:
        print("close", self.k)


def make() -> Callable[[], int32]:
    d: readonly[Closes] = Closes(5)
    def g() -> int32:  # tpyc: error(/it holds a readonly non-copyable object/)
        return d.k
    return g


def main() -> None:
    print(make()())


main()
