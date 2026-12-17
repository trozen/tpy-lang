# A readonly record into a @dynamic protocol local declared mutable is refused
# at the binding. (LANGUAGE_FEATURES "Readonly locals")
from typing import Protocol

from tpy import dynamic, int32, readonly


@dynamic
class Shape(Protocol):
    @readonly
    def area(self) -> int32: ...


class Sq:
    def __init__(self, s: int32) -> None:
        self.s = s

    @readonly
    def area(self) -> int32:
        return self.s * self.s


def f(q: readonly[Sq]) -> None:
    s: Shape = q  # tpyc: error(/Cannot pass readonly\[Sq\] as mutable Shape in variable 's' -- declare it 'readonly\[Shape\]' or drop the annotation/)
    print(s.area())


f(Sq(2))
