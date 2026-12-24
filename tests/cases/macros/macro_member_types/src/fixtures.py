# A generic class the parts of this case share.
from typing import Iterator
from tpy import Own, int32

from member_mac import check_members


class Box[T]:
    data: list[T]
    val: T

    def __init__(self, v: Own[T], w: Own[T]) -> None:
        self.data = [w]
        self.val = v

    def items(self) -> list[T]:
        return self.data

    def first(self) -> T:
        return self.data[0]

    def opt(self) -> T | None:
        return self.data[0]

    def own(self) -> Own[list[T]]:
        return []

    def many(self) -> Own[dict[str, list[T]]]:
        return {}

    def keyed[U](self, u: U) -> Own[dict[U, list[T]]]:
        return {}

    # Asked from inside, the class answers in its own parameter.
    @check_members
    def size(self) -> int32:
        return len(self.data)

    def pair(self) -> tuple[T, int32]:
        return (self.val, 1)

    def __iter__(self) -> Iterator[T]:
        for d in self.data:
            yield d


class IntBox(Box[int32]):
    pass
