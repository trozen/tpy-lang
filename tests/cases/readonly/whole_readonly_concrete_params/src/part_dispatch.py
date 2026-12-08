# @dispatch overload selection: a readonly argument picks the overload
# whose concrete parameter a @readonly variant declares.
from tpy import readonly, int32, dispatch
from fixtures import P, Cell


@dispatch
@readonly
def size(p: P) -> int32:
    return p.w * p.h


@dispatch
@readonly
def size(c: Cell) -> int32:
    return c.v


@readonly
def sizes(p: P, c: Cell) -> int32:
    return size(p) * 100 + size(c)  # tpyc: ok


def main() -> None:
    p = P(1, 2)
    c = Cell(3)
    print("dispatch:", sizes(p, c))
    p.w = 2
    c.v = 4
    print("dispatch:", sizes(p, c))
