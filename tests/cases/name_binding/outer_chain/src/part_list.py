# The module's own generic `list` takes the name from the builtin in
# annotations, constructor calls and type arguments.
from tpy import copy, int32


class list[T]:
    first: T
    reads: int32

    def __init__(self, first: T) -> None:
        self.first = copy(first)
        self.reads = 0

    def get(self) -> T:
        self.reads += 1
        return self.first


def drain(xs: list[int32]) -> int32:
    return xs.get() + xs.get()


def main() -> None:
    own: list[int32] = list(5)
    print("own generic list:", drain(own), own.reads)
