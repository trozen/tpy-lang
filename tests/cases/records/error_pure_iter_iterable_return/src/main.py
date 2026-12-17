# A non-generator `@pure __iter__` declared `-> Iterable[T]` cannot be
# iterated (BUGS.md#iter-declared-iterable-not-iterable); `Iterator[T]` can.
from typing import Iterable
from tpy import int32, pure


class Seq:
    ns: list[int32]

    def __init__(self) -> None:
        self.ns = [1, 2]

    @pure
    def __iter__(self) -> Iterable[int32]:
        return iter(self.ns)


def main() -> None:
    for n in Seq():  # tpyc: error(/Cannot iterate over type Seq/)
        print(n)


main()
