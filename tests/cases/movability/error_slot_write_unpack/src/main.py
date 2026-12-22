# Unpacking an owned @nomove element out of a tuple moves it into the target:
# refused; `t[0]` read where it is used is not ("Movability").
from tpy import Own, int32, nomove


@nomove
class P:
    def __init__(self, x: int32) -> None:
        self.x = x


def take(t: tuple[Own[P], int32]) -> int32:  # tpyc: warning(/element 0 of tuple param 't' is never consumed/)
    a, b = t  # tpyc: error(/cannot move a P into 'a' here: P is not movable .marked @nomove./)
    return a.x + b


def main() -> None:
    print(take((P(7), 1)))


main()
