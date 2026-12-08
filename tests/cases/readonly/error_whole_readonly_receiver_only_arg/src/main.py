# A receiver-only readonly method (`self: readonly[Self]`) is not
# whole-readonly: its parameter keeps its written access (here it writes
# it), so a readonly argument there is still refused.
from typing import Self
from tpy import readonly, int32


class P:
    def __init__(self, w: int32) -> None:
        self.w = w


class C:
    k: int32

    def __init__(self) -> None:
        self.k = 1

    def bump(self: readonly[Self], p: P) -> int32:
        p.w += 1
        return p.w + self.k


@readonly
def via(c: C, p: P) -> int32:
    return c.bump(p)  # tpyc: error(/Cannot pass readonly\[P\] as mutable P in argument 'p'/)


def main() -> None:
    print(via(C(), P(5)))


main()
