# A `Callable` holds a copy of the object it calls, which one holding a union
# with an object that cannot be copied does not allow.
from typing import Callable
from tpy import int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


class Calls:
    u: N | int32
    k: int32

    def __init__(self, k: int32) -> None:
        self.u = k
        self.k = k

    def __call__(self) -> int32:
        return self.k


def main() -> None:
    c = Calls(1)
    f: Callable[[], int32] = c  # tpyc: error(/Calls/)
    print(f(), c.k)


main()
