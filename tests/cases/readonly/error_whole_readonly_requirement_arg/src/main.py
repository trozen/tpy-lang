# A @readonly protocol requirement has no TPy body: its C++ signature
# (the concept's) takes `P&`, so a readonly argument there is still
# refused (BUGS.md#readonly-arg-at-whole-readonly-callee-refused).
from typing import Protocol
from tpy import readonly, int32


class P:
    def __init__(self, w: int32) -> None:
        self.w = w


class Looker(Protocol):
    @readonly
    def look(self, p: P) -> int32: ...


class Impl:
    def __init__(self) -> None:
        pass

    @readonly
    def look(self, p: P) -> int32:
        return p.w


@readonly
def via[L: Looker](lk: L, p: P) -> int32:
    return lk.look(p)  # tpyc: error(/Cannot pass readonly\[P\] as mutable P in argument 'p'/)


def main() -> None:
    print(via(Impl(), P(1)))


main()
