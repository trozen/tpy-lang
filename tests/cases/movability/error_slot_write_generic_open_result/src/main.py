# A generic open `T` local bound in both arms of an if: refused where the
# callable's result is an owned @nomove value, naming the call ("Movability").
from typing import Callable
from tpy import int32, Own, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


def make_p() -> Own[P]:
    return P(5)


def pick[T](c: bool, fn: Callable[[], T], a: T) -> int32:
    if c:
        z = fn()  # tpyc: error(/cannot move a P into 'z' here: at .pick.Own.P... .called at main.py:27.*P is not movable/)
    else:
        z = a
    return 1


def main() -> None:
    p = P(1)
    print(pick(True, make_p, p))


main()
