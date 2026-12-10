# A pointer local with a const and a mutable source is refused where the const
# one binds (BUGS.md#ptr-local-mixed-const-reseat-rejects).
from __future__ import annotations
from tpy import int32, readonly


class Jar:
    x: int32

    def __init__(self, x: int32) -> None:
        self.x = x


class H:
    jar: Jar

    def __init__(self) -> None:
        self.jar = Jar(1)

    def peek_ro(self) -> readonly[H]:
        return self


def mixed(h: H, d: Jar) -> int32:
    j = h.peek_ro().jar  # tpyc: error(/decl\.reseat_source/)
    j = d
    return j.x


print(mixed(H(), Jar(2)))
