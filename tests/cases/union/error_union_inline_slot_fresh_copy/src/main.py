# A union local first bound to None and reassigned in a block from copy(...)
# stays refused: that write would declare its storage inside the block
# (BUGS.md#union-inline-slot-block-scoped-reseat), so it keeps only the
# sources the union form itself admits.
from tpy import int32, copy


class A:
    def __init__(self, x: int32) -> None:
        self.x = x


class H:
    def __init__(self, n: int32) -> None:
        self.n = n


def cp(c: bool, a: A) -> None:
    u: A | H | None = None
    if c:
        # the subject: a copy() source into the slotless union local
        u = copy(a)  # tpyc: error(/not yet supported/)
    if isinstance(u, A):
        print(u.x)


cp(True, A(9))
