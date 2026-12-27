# An escaping nested def over a tuple that owns its object would copy it, moved
# in or not: a `Callable` takes only a closure that can be copied.
from typing import Callable
from tpy import int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


def main() -> None:
    h = N(1)
    t = (h, N(2))

    def read() -> int32:  # tpyc: error(/Escaping closure 'read' cannot capture 't': it holds @nocopy type 'N'/)
        return t[0].k + t[1].k
    f: Callable[[], int32] = read
    print(f(), h.k)


main()
