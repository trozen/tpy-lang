# A `Callable` copies the object it holds whenever it is copied itself, so an
# object that cannot be copied is refused there, a new one included.
from typing import Callable
from tpy import int32, nocopy


@nocopy
class Counter:
    n: int32

    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> int32:
        self.n += 1
        return self.n


def main() -> None:
    f: Callable[[], int32] = Counter()  # tpyc: error(/'Counter' cannot be passed as Callable\[\[\], int32\] in variable 'f': a Callable can only hold an object that can be copied, and 'Counter' cannot be copied/)
    print(f())


main()
