# Non-mutating *args not declared readonly: the pack renders `varargs<Box>`
# and the caller's params forwarding into it stay `Box& b, Box& c`; C++
# const follows the declaration only. Box is @nocopy, so a copy into the
# pack would not compile.
from tpy import int32, nocopy


@nocopy
class Box:
    val: int32

    def __init__(self, v: int32) -> None:
        self.val = v


def sum_all(*items: Box) -> int32:  # tpyc: ok
    n: int32 = 0
    for b in items:
        n += b.val
    return n


def via_param(b: Box, c: Box) -> int32:
    return sum_all(b, c)


def main() -> None:
    x = Box(3)
    y = Box(4)
    print(via_param(x, y))


main()
