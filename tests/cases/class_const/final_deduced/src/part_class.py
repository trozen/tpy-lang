# Class-body `Final` / `ClassVar` constants taking their type from the value.
from typing import ClassVar, Final

from tpy import int32

A: Final = 1


class Limits:
    LIMIT: Final = 10
    # Reads the earlier deduced LIMIT of the same body.
    NEXT: Final = LIMIT + 1
    # A mutable class attribute: `static inline int32_t`.
    N: ClassVar = 10
    NAME: Final = "lim"

    # A method default naming a deduced class constant.
    def scaled(self, x: int32 = LIMIT) -> int32:  # tpyc: ok
        return x * 2


# A subclass shadowing a deduced ClassVar with a deduced ClassVar of the
# same type: its own slot.
class Wider(Limits):
    N: ClassVar = 20


# A spelled shadow of the deduced ClassVar: the types are compared once the
# base's is deduced.
class Narrow(Limits):
    N: ClassVar[int32] = 30


# A ClassVar (a mutable static) may be initialized from an earlier ClassVar,
# bare and spelled alike.
class Counters:
    START: ClassVar = 3
    NEXT: ClassVar = START + 1  # tpyc: ok
    BASE: ClassVar[int32] = 5
    AFTER: ClassVar[int32] = BASE + 1  # tpyc: ok


# A T-independent constant on a generic class.
class Holder[T]:
    K: Final = 7

    def __init__(self) -> None:
        pass


# An instance field default naming a deduced class constant.
class Window:
    size: int32 = Limits.LIMIT

    def __init__(self) -> None:
        pass


# A class constant shadowing the module's A does not hide A from a later
# class body.
class Shadow:
    A: Final = 5


class Reader:
    K: Final = A + 2


def main() -> None:
    print("class:", Limits.LIMIT, Limits.NEXT, Limits.NAME, Limits().scaled())
    # The ClassVar is one slot: a write through the class is seen by a read.
    Limits.N += 1
    print("classvar:", Limits.N, Wider.N, Narrow.N)
    print("classvar reads classvar:", Counters.NEXT, Counters.AFTER)
    print("generic:", Holder[int32]().K)
    print("field default:", Window().size)
    print("scope:", Shadow.A, Reader.K)
