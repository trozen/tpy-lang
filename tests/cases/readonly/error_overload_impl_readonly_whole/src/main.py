# A `@readonly` @overload implementation declares every parameter readonly,
# so a plain stub over its reference parameter is refused at that stub, here
# the second (a readonly first stub passes). Pins the refusal of valid Python
# BUGS.md#overload-impl-readonly-unchecked: the body only reads `p`.
from typing import overload
from tpy import readonly, int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


@overload
@readonly
def total(p: P) -> int32: ...
@overload
def total(p: P, k: int32) -> int32: ...  # tpyc: error(/stub parameter 'p' is not readonly, but the implementation declares it readonly/)
@readonly
def total(p: P, k: int32 = 0) -> int32:
    return p.n + k


def main() -> None:
    p = P(1)
    print(total(p), total(p, 1))


main()
