# A name that is given something readonly first and an object that may be changed
# then: nothing is changed through it, so it refers to both.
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
    j = h.peek_ro().jar  # tpyc: ok
    h.jar.x = 5
    first = j.x
    j = d
    d.x += 10
    return j.x + first * 100


print(mixed(H(), Jar(2)))
