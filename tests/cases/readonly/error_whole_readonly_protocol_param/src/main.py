# A @readonly callable takes a readonly argument only at a concrete
# parameter: at a protocol-typed one, passing on its own parameter is still
# refused (BUGS.md#readonly-arg-at-whole-readonly-callee-refused).
from typing import Protocol
from tpy import readonly, int32


class Shape(Protocol):
    @readonly
    def area(self) -> int32: ...


class Sq:
    def __init__(self, s: int32) -> None:
        self.s = s

    @readonly
    def area(self) -> int32:
        return self.s * self.s


@readonly
def get_area(x: Shape) -> int32:
    return x.area()


@readonly
def report(x: Shape) -> int32:
    return get_area(x)  # tpyc: error(/Cannot pass readonly\[Shape\] as mutable Shape in argument 'x'/)


def main() -> None:
    print(report(Sq(3)))


main()
