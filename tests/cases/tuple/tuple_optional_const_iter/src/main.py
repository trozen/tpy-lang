# Iteration of a list[tuple[T | None, ...]] field passed to a read-only
# consumer: each element converts to the borrow form tuple<T*, T*> through
# optional_to_ptr per element, and destructuring binds `T*` targets (no
# slot is declared readonly, so none is const). Both the whole-element
# loop and the destructuring loop are covered.
#
# list.append takes per-element ownership (Own[T] with T = tuple), so each
# literal element is moved at last use -- explicit copy() preserves the
# source for further appends.
from tpy import int32, copy


class T:
    x: int32
    def __init__(self, x: int32) -> None:
        self.x = x


def consume(p: tuple[T | None, T | None]) -> None:
    a, b = p
    if a is not None:
        print(a.x)


class Holder:
    pairs: list[tuple[T | None, T | None]]
    def __init__(self) -> None:
        self.pairs = []

    def show_all_iter(self) -> None:
        # for it in self.pairs: ... -- field list iter, calls consume
        for it in self.pairs:
            consume(it)

    def show_all_unpack(self) -> None:
        # for a, b in self.pairs: ... -- destructure direct from the field
        for a, b in self.pairs:
            if a is not None:
                print(a.x)


def main() -> None:
    t1 = T(1)
    t2 = T(2)
    h = Holder()
    h.pairs.append((copy(t1), copy(t2)))
    h.pairs.append((t1, None))
    h.pairs.append((None, None))
    h.show_all_iter()
    h.show_all_unpack()


main()
