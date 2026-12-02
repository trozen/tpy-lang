# A @dynamic protocol value carries only the methods its protocol declares:
# with no __bool__ there its truth is unknown (a conformer may define one
# above its __len__), so a truth test of it is refused at every position
# (docs/LANGUAGE_FEATURES.md "The truth test").
from typing import Protocol
from tpy import dynamic, int32, readonly


@dynamic
class Sized2(Protocol):
    @readonly
    def __len__(self) -> int32: ...


class Box:
    @readonly
    def __len__(self) -> int32:
        return 0

    @readonly
    def __bool__(self) -> bool:
        return True


def f(x: Sized2) -> str:
    if x:  # tpyc: error(/Cannot test the truth of a 'Sized2' value: its @dynamic protocol declares no __bool__/)
        return "T"
    return "F"


def main() -> None:
    print(f(Box()))


main()
