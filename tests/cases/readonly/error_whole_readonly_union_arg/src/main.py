# A union other than an Optional is not on the concrete allow-list: a
# readonly `P | int32` at a @readonly callee's `P | int32` parameter is
# still refused (BUGS.md#readonly-arg-at-whole-readonly-callee-refused).
from tpy import readonly, int32


class P:
    def __init__(self, w: int32) -> None:
        self.w = w


@readonly
def size(x: P | int32) -> int32:
    if isinstance(x, P):
        return x.w
    return x


@readonly
def report(x: P | int32) -> int32:
    return size(x)  # tpyc: error(/Cannot pass readonly\[P \| int32\] as mutable P \| int32 in argument 'x'/)


def main() -> None:
    print(report(P(1)), report(2))


main()
