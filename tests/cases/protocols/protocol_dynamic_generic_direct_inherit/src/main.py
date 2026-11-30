# Generic @dynamic protocol with direct inheritance: the C++ struct
# inherits Container<int32_t> directly, so no adapter wrap is emitted.
from typing import Protocol
from tpy import int32, dynamic
import part_own


@dynamic
class Container[T](Protocol):
    def get(self) -> T:
        ...


class IntBox(Container[int32]):
    def get(self) -> int32:
        return 42


def show(c: Container[int32]) -> None:
    print(c.get())


def main() -> None:
    b = IntBox()
    show(b)
    c: Container[int32] = IntBox()
    print(c.get())
    part_own.main()


main()
