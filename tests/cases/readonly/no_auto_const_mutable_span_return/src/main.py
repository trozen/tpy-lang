# A method returning a mutable Span[T] from self.field keeps a non-const
# receiver and the C++ return type std::span<int32_t> (a const receiver
# would force std::span<const int32_t>), so the declared mutable Span
# stays usable for caller-side mutation.
# Guards the conservative branch in view_is_inherently_const.

from tpy import int32, Span


class Buffer:
    _items: list[int32]

    def __init__(self) -> None:
        self._items = [int32(1), int32(2), int32(3)]

    def items(self) -> Span[int32]:
        return self._items


def main() -> None:
    b = Buffer()
    s = b.items()
    s[int32(0)] = int32(99)
    print(b._items[0])


main()
