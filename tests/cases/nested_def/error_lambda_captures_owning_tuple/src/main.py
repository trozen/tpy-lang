# A tuple that owns an element holds the object itself, so an escaping lambda
# over it would copy that object; the element it only borrows asks nothing.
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
    f: Callable[[], int32] = lambda: t[0].k + t[1].k  # tpyc: error(/Lambda cannot capture 't': it holds @nocopy type 'N'/)
    print(f(), h.k)


main()
