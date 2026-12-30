# An overflow in the middle of a statement that hands over an object with a name, and a new one.
from tpy import *


class P:
    n: int32
    name: str

    def __init__(self, n: int32, name: str) -> None:
        self.n = n
        self.name = name

    def bump(self, by: int32) -> int32:
        self.n += by
        print(self.name)
        return self.n


# The warnings are right: nothing keeps the two objects, which end with the function.
def take(p: Own[P], new: Own[P], k: int32, q: P) -> int32:  # tpyc: warning(/'p' is never/) warning(/'new' is never/)
    print("never")
    return p.n + new.n + k + q.n


def main() -> None:
    a = P(1, "a, long enough for the heap")
    b = P(2147483646, "b, long enough for the heap")
    print(b.bump(1))
    c = P(3, "c, long enough for the heap")
    # The second `bump` overflows. `c`, which nothing reads any more, is handed over as it is, and
    # the new object is made before that. Each of the two ends once.
    print(take(c, P(4, "d, long enough for the heap"), b.bump(1), a))


main()
