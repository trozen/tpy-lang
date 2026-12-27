# A loop variable over a list whose tuples own their object names that stored
# tuple, so an escaping lambda would copy the object, whatever part it reads.
from typing import Callable
from tpy import int32, nocopy


@nocopy
class N:
    k: int32

    def __init__(self, k: int32) -> None:
        self.k = k


def main() -> None:
    xs = [(N(1), 1), (N(2), 2)]
    for t in xs:
        f: Callable[[], int32] = lambda: t[1]  # tpyc: error(/Lambda cannot capture 't': it holds @nocopy type 'N'/)
        print(f())


main()
