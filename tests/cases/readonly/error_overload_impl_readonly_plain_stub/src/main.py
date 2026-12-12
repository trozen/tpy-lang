# An @overload implementation's `readonly[P]` parameter under a plain stub is
# refused at the stub, though the body only reads `p`. Pins the refusal of
# valid Python BUGS.md#overload-impl-readonly-unchecked.
from typing import overload
from tpy import readonly, int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


@overload
def total(p: P) -> int32: ...  # tpyc: error(/stub parameter 'p' is not readonly, but the implementation declares it readonly/)
@overload
def total(p: P, k: int32) -> int32: ...
def total(p: readonly[P], k: int32 = 0) -> int32:
    return p.n + k


def main() -> None:
    p = P(1)
    print(total(p), total(p, 1))


main()
