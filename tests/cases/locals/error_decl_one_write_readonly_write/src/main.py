# A field off a `readonly[...]` result binds const (docs/READONLY_DESIGN.md):
# a write through the local is refused.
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


def write(h: H) -> None:
    j = h.peek_ro().jar
    j.x = 5  # tpyc: error(/Cannot mutate readonly reference/)


write(H())
