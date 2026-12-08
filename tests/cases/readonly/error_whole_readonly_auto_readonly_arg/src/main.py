# The mutable half of an @auto_readonly pair (a mutable receiver) is not
# whole-readonly: its parameters keep their written access, so a readonly
# argument there is still refused, where the readonly half admits it
# (BUGS.md#auto-readonly-param-access-follows-receiver).
from tpy import readonly, int32, auto_readonly


class P:
    def __init__(self, w: int32) -> None:
        self.w = w


class C:
    k: int32

    def __init__(self) -> None:
        self.k = 1

    @auto_readonly
    def take(self, p: P) -> int32:
        return p.w + self.k


@readonly
def via(p: P) -> int32:
    return C().take(p)  # tpyc: error(/Cannot pass readonly\[P\] as mutable P in argument 'p'/)


def main() -> None:
    print(via(P(1)))


main()
