# Readonly stubs over an @overload implementation's `readonly[P]` parameter:
# each copy binds `p` readonly, so a body writing it is refused at the write.
# A designed restriction: docs/READONLY_DESIGN.md "`@readonly` decorator (shorthand)".
from typing import overload
from tpy import readonly, int32


class P:
    def __init__(self, n: int32) -> None:
        self.n = n


@overload
def total(p: readonly[P]) -> int32: ...
@overload
def total(p: readonly[P], k: int32) -> int32: ...
def total(p: readonly[P], k: int32 = 0) -> int32:
    p.n += 1  # tpyc: error(/Cannot mutate readonly reference/)
    return p.n + k


def main() -> None:
    p = P(1)
    print(total(p), total(p, 1))


main()
