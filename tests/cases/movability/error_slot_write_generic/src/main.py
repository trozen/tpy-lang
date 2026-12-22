# A generic body's owned open value moving into hoisted storage is refused at
# the @nomove instantiation, naming the call ("Movability").
from tpy import int32, Own, nomove


@nomove
class P:
    def __init__(self, n: int32) -> None:
        self.n = n


class Wrap[T]:
    def __init__(self, x: Own[T]) -> None:
        self.x = x


# The warnings are false: each arm forwards its parameter
# (BUGS.md#own-param-forwarded-in-arm-uncredited).
def choose[T](a: Own[T], b: Own[T], c: bool) -> int32:  # tpyc: warning(/param 'a' is never consumed/) warning(/param 'b' is never consumed/)
    if c:
        z = Wrap[T](a)
    else:
        z = Wrap[T](b)  # tpyc: error(/cannot move a Wrap.P. into 'z' here: at .choose.P.. .called at main.py:28.*not movable/)
    return 1


def main() -> None:
    print(choose(P(1), P(2), True))


main()
