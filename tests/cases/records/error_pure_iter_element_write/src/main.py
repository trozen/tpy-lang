# A non-generator `@pure __iter__` whose elements are readonly by
# declaration: a write through the loop variable stays refused.
from typing import Iterator
from tpy import int32, pure, readonly


class Box:
    def __init__(self, v: int32) -> None:
        self.v = v


class Boxes:
    items: list[Box]

    def __init__(self) -> None:
        self.items = [Box(1)]

    @pure
    def __iter__(self) -> Iterator[readonly[Box]]:
        return iter(self.items)


def main() -> None:
    for b in Boxes():
        b.v += 1  # tpyc: error(/readonly/)
    print("done")


main()
