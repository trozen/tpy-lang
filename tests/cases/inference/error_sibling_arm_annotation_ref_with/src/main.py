# `with ... as x` into a local a sibling arm declares `Guard | None` is
# refused with a located message: re-pointing the declared Optional at the
# entered object has no lowering yet (BUGS.md#ref-head-into-declared-optional).
from tpy import int32


class Guard:
    code: int32

    def __init__(self) -> None:
        self.code = 7

    def __enter__(self) -> "Guard":
        return self

    def __exit__(self, et, ev, tb) -> None:
        pass


def f(c: bool) -> None:
    g = Guard()
    if c:
        with g as x:  # tpyc: error(/with-statement rebind of reference-type variable 'x' is not yet supported/)
            x.code += 1
    else:
        x: Guard | None = g
    print(g.code)


f(True)
