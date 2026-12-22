# Two same-named classes from different modules are two instantiations: the
# @nomove one is refused, naming its call ("Movability").
from tpy import int32, Own
import part_bad
import part_good


class W[T]:
    def __init__(self, x: Own[T]) -> None:
        self.x = x


# The warnings are false: each arm forwards its parameter
# (BUGS.md#own-param-forwarded-in-arm-uncredited).
def choose[T](a: Own[T], b: Own[T], c: bool) -> int32:  # tpyc: warning(/param 'a' is never consumed/) warning(/param 'b' is never consumed/)
    if c:
        z = W[T](a)
    else:
        z = W[T](b)  # tpyc: error(/cannot move a W.P. into 'z' here: at .choose.P.. .called at main.py:25/)
    return 3


def main() -> None:
    print(choose(part_good.P(1), part_good.P(2), True))
    print(choose(part_bad.P(1), part_bad.P(2), True))


main()
